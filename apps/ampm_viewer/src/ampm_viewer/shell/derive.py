"""Derived columns.

Two kinds, both re-applied to every query result (so they survive layer
changes) and both referencing columns by name in square brackets, e.g.
``[MeltVIEW melt pool (mean)]``:

* **formula** — a numeric expression. Mixes *element-wise* functions (per row:
  abs, sqrt, …) and *aggregate* functions (reduce a column: mean, std, …). An
  aggregate on its own is the whole-frame value broadcast to every row; with a
  ``group`` column it is evaluated within each group and mapped back to its rows
  (Polars ``.over``), so ``cov([signal])`` grouped by ``part`` gives each row
  its part's CoV.

* **label** — ordered if/elif/else rules. Each rule is a boolean condition
  (comparisons with ``and`` / ``or`` / ``not``) and a text label; the first
  matching rule wins, and rows matching none get the default label. Good for
  tagging regions, e.g. ``[Demand X] > 30 and [Demand Y] < -21`` → "group1".

Everything is parsed to an AST and compiled to a Polars expression — never
``eval``-ed. Derivations apply in order, so a later one may reference an earlier.

Two more kinds are joined on rather than computed: **join** (a column from
Excel, matched on a key column) and **cluster** (the Data tab's DBSCAN: a
cluster per point, read from a file the clustering wrote, matched on
``layer`` and ``Start time``).
"""

from __future__ import annotations

import ast
import re
from typing import Any

_TOKEN_RE = re.compile(r"\[([^\[\]]+)\]")
# Inline per-aggregate grouping: `mean([mp]) by [part, side]`. Rewritten to a
# method call `.__over__('part', 'side')` so it binds to the preceding aggregate.
_BY_RE = re.compile(r"\bby\s*\[([^\[\]]+)\]")
# Masked value: `[x] where [cond]` -> __mask__([x], [cond]). The negative
# lookahead keeps the where(cond, a, b) ternary (where immediately before "(")
# separate from this infix mask.
_WHERE_RE = re.compile(r"\bwhere\b(?!\s*\()")

# Element-wise (per-row) functions.
_ELEMENTWISE = ("abs", "sqrt", "log", "log10", "exp", "sin", "cos")
# Aggregate (reduction) functions — one value per group (or whole frame).
_AGGREGATE = (
    "mean", "std", "var", "median", "sum",
    "min", "max", "count", "n_unique", "first", "last", "cov",
)


class DeriveError(ValueError):
    """A formula/condition that can't be compiled (bad syntax, unknown column…)."""


def _safe_div(num, den):
    """num / den, but null (not inf/NaN) when the denominator is zero."""
    import polars as pl

    return pl.when(den == 0).then(None).otherwise(num / den)


def _functions() -> dict[str, tuple[int, Any]]:
    import polars as pl

    agg = {
        "mean": lambda a: a.mean(),
        "std": lambda a: a.std(),
        "var": lambda a: a.var(),
        "median": lambda a: a.median(),
        "sum": lambda a: a.sum(),
        "min": lambda a: a.min(),
        "max": lambda a: a.max(),
        "count": lambda a: a.count(),
        "n_unique": lambda a: a.n_unique(),
        "first": lambda a: a.first(),
        "last": lambda a: a.last(),
        "cov": lambda a: _safe_div(a.std(), a.mean()),  # CoV (0 mean -> null)
    }
    elem = {
        "abs": lambda a: a.abs(),
        "sqrt": lambda a: a.sqrt(),
        "log": lambda a: a.log(),
        "log10": lambda a: a.log10(),
        "exp": lambda a: a.exp(),
        "sin": lambda a: a.sin(),
        "cos": lambda a: a.cos(),
    }
    funcs = {name: (1, fn) for name, fn in {**agg, **elem}.items()}
    # Multi-arg: where(cond, a, b) -> a where cond is true, else b.
    funcs["where"] = (3, lambda c, a, b: pl.when(c).then(a).otherwise(b))
    return funcs


def _apply_where(text: str) -> str:
    """Rewrite each infix `VALUE where COND` to `__mask__(VALUE, COND)`.

    VALUE is the bracketed/parenthesised primary just before `where`; COND runs
    from after `where` to the enclosing `)`/`]`/`,` (bracket-depth aware). Applied
    left-to-right so nested masks resolve on later passes.
    """
    for _ in range(100):  # bounded; each pass removes one `where`
        m = _WHERE_RE.search(text)
        if not m:
            return text
        i = m.start() - 1
        while i >= 0 and text[i] == " ":
            i -= 1
        if i < 0:
            raise DeriveError("'where' needs a value on its left.")
        if text[i] in "])":
            close, openc = text[i], ("[" if text[i] == "]" else "(")
            depth, j = 0, i
            while j >= 0:
                if text[j] == close:
                    depth += 1
                elif text[j] == openc:
                    depth -= 1
                    if depth == 0:
                        break
                j -= 1
            if j < 0:
                raise DeriveError("Unbalanced brackets before 'where'.")
            left_start = j
        else:
            j = i
            while j >= 0 and (text[j].isalnum() or text[j] in "._"):
                j -= 1
            left_start = j + 1
        left = text[left_start:i + 1].strip()

        k = m.end()
        while k < len(text) and text[k] == " ":
            k += 1
        right_start, depth = k, 0
        while k < len(text):
            c = text[k]
            if c in "([":
                depth += 1
            elif c in ")]":
                if depth == 0:
                    break
                depth -= 1
            elif c == "," and depth == 0:
                break
            k += 1
        right = text[right_start:k].strip()
        if not left:
            raise DeriveError("'where' needs a value on its left.")
        if not right:
            raise DeriveError("'where' needs a condition on its right.")
        text = text[:left_start] + f"__mask__({left}, {right})" + text[k:]
    raise DeriveError("Too many 'where' clauses.")


# -- parsing ------------------------------------------------------------
def _parse(text: str, columns, what: str):
    """Bracket-substitute, parse to an AST, return (tree, mapping)."""
    text = (text or "").strip()
    if not text:
        raise DeriveError(f"{what} is empty.")
    # Multi-line formulas: treat line breaks as whitespace so a formula can be
    # split across lines anywhere (not only inside parentheses).
    text = text.replace("\r", " ").replace("\n", " ")

    known = set(columns)

    # 0. Masked values `… where …` -> __mask__(value, cond) (before anything).
    text = _apply_where(text)

    # 1. Inline grouping `… by [a, b]` -> `.__over__('a', 'b')` (validate names).
    def _by_sub(m: re.Match) -> str:
        cols = [c.strip() for c in m.group(1).split(",")]
        for c in cols:
            if not c:
                raise DeriveError("Empty column name in a 'by [...]' group.")
            if c not in known:
                raise DeriveError(f"Unknown column: {c!r}")
        return ".__over__(" + ", ".join(repr(c) for c in cols) + ")"

    text = _BY_RE.sub(_by_sub, text)

    # 2. Value columns `[Name]` -> placeholder identifiers.
    mapping: dict[str, str] = {}  # placeholder identifier -> column name

    def _sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in known:
            raise DeriveError(f"Unknown column: {name!r}")
        key = f"_col_{len(mapping)}"
        mapping[key] = name
        return key

    substituted = _TOKEN_RE.sub(_sub, text)
    if "[" in substituted or "]" in substituted:
        raise DeriveError(f"Unbalanced '[' / ']' in {what.lower()}.")

    try:
        tree = ast.parse(substituted, mode="eval")
    except SyntaxError as exc:
        raise DeriveError(f"Could not parse {what.lower()}: {exc.msg}") from exc
    return tree, mapping


_COMPARE_OPS = {
    ast.Lt: lambda a, b: a < b,
    ast.Gt: lambda a, b: a > b,
    ast.LtE: lambda a, b: a <= b,
    ast.GtE: lambda a, b: a >= b,
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
}


def _contains_agg(node) -> bool:
    """True if the AST subtree calls any aggregate function."""
    return _count_aggs(node) > 0


def _count_aggs(node) -> int:
    """How many aggregate calls the AST subtree (or list of them) holds."""
    nodes = node if isinstance(node, list) else [node]
    return sum(1 for root in nodes for n in ast.walk(root)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
               and n.func.id in _AGGREGATE)


def _refs(node, mapping) -> list[str]:
    """The columns an AST subtree reads."""
    return [mapping[n.id] for n in ast.walk(node)
            if isinstance(n, ast.Name) and n.id in mapping]


def _build_value(node, mapping, funcs, ctx=None):
    """Compile an AST node to a Polars expression.

    Handles arithmetic and functions *and* comparisons (< <= > >= == !=) with
    boolean ``and`` / ``or`` / ``not`` — so a derived column can be a number or a
    condition (a boolean column). Comparisons chain: ``0 < [x] < 10``.

    ``ctx`` (a dict with "stages" and "n") enables nested aggregation: when an
    aggregate's argument itself contains an aggregate, the inner part is
    materialised to a temp column first (its ``.over`` broadcast to rows), and
    the outer aggregate reduces that column. Inner materialisations are appended
    before outer ones, so the stages come out in dependency order.

    ``ctx["span"]`` (``spanshape``: shaping a build layer by layer) sees every
    aggregate call, numbered in compile order within ``ctx["owner"]`` (a
    derivation, or the filters), with the columns it is grouped by (every
    enclosing ``by`` / group, ``ctx["over"]``): it may replace the call by a
    column of whole-build values, or note it for a pass over the rows.
    ``ctx["stage"]`` False (conditions) compiles a nested aggregate inline.
    """
    import polars as pl

    if isinstance(node, ast.Expression):
        return _build_value(node.body, mapping, funcs, ctx)
    if isinstance(node, ast.BoolOp):
        parts = [_build_value(v, mapping, funcs, ctx) for v in node.values]
        out = parts[0]
        for p in parts[1:]:
            out = (out & p) if isinstance(node.op, ast.And) else (out | p)
        return out
    if isinstance(node, ast.Compare):
        operands = [node.left, *node.comparators]
        terms = []
        for i, op in enumerate(node.ops):
            builder = _COMPARE_OPS.get(type(op))
            if builder is None:
                raise DeriveError("Unsupported comparison.")
            terms.append(builder(_build_value(operands[i], mapping, funcs, ctx),
                                 _build_value(operands[i + 1], mapping, funcs, ctx)))
        out = terms[0]
        for t in terms[1:]:
            out = out & t
        return out
    if isinstance(node, ast.BinOp):
        left = _build_value(node.left, mapping, funcs, ctx)
        right = _build_value(node.right, mapping, funcs, ctx)
        op = node.op
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            return left * right
        if isinstance(op, ast.Div):
            return _safe_div(left, right)  # /0 -> null, not inf/NaN
        if isinstance(op, ast.Mod):
            return pl.when(right == 0).then(None).otherwise(left % right)
        if isinstance(op, ast.Pow):
            return left ** right
        raise DeriveError("Unsupported operator.")
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return ~_build_value(node.operand, mapping, funcs, ctx)
        if isinstance(node.op, ast.USub):
            return -_build_value(node.operand, mapping, funcs, ctx)
        if isinstance(node.op, ast.UAdd):
            return _build_value(node.operand, mapping, funcs, ctx)
        raise DeriveError("Unsupported unary operator.")
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "__over__":
            # `expr by [a, b]` -> expr.over([a, b]) — per-aggregate grouping.
            cols = [a.value for a in node.args
                    if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if not cols:
                raise DeriveError("'by' needs at least one column.")
            if ctx is not None:  # the aggregates inside know their group
                ctx.setdefault("over", []).append(cols)
            try:
                base = _build_value(node.func.value, mapping, funcs, ctx)
            finally:
                if ctx is not None:
                    ctx["over"].pop()
            return base.over(cols)
        if isinstance(node.func, ast.Name) and node.func.id == "__mask__":
            # `[x] where [cond]` -> keep x where cond, else null (so a reducer
            # like mean()/std() aggregates only the masked rows).
            val = _build_value(node.args[0], mapping, funcs, ctx)
            cond = _build_value(node.args[1], mapping, funcs, ctx)
            return pl.when(cond).then(val).otherwise(None)
        if not isinstance(node.func, ast.Name) or node.func.id not in funcs:
            raise DeriveError("Unknown function.")
        fname = node.func.id
        arity, fn = funcs[fname]
        if len(node.args) != arity or node.keywords:
            raise DeriveError(f"{fname}() takes {arity} argument(s).")
        span = ctx.get("span") if ctx is not None else None
        site = None
        if span is not None and fname in _AGGREGATE:
            site = ctx["agg_i"]
            ctx["agg_i"] += 1
            keys = tuple(dict.fromkeys(c for grp in ctx["over"] for c in grp))
            done = span.replace(ctx["owner"], site, keys)
            if done is not None:  # whole-build values, joined in beforehand
                ctx["agg_i"] += _count_aggs(list(node.args))
                return done
        # Nested aggregation: an aggregate over an argument that itself
        # aggregates. Materialise the inner argument first so this reduction
        # operates on a plain column (Polars can't nest .over() correctly).
        if (ctx is not None and ctx.get("stage", True) and fname in _AGGREGATE
                and _contains_agg(node.args[0])):
            # (a stage is evaluated on its own, outside any enclosing group)
            outer, ctx["over"] = ctx.get("over", []), []
            try:
                inner = _build_value(node.args[0], mapping, funcs, ctx)
            finally:
                ctx["over"] = outer
            tmp = f"__agg{ctx['n']}"
            ctx["n"] += 1
            ctx["stages"].append((tmp, inner))
            arg = pl.col(tmp)
        else:
            arg = None
        if site is not None:
            args = [arg] if arg is not None else [
                _build_value(a, mapping, funcs, ctx) for a in node.args]
            span.seen(ctx["owner"], site, fname, keys, args[0],
                      refs=_refs(node.args[0], mapping),
                      inner=range(site + 1, ctx["agg_i"]))
            return fn(*args)
        if arg is not None:
            return fn(arg)
        return fn(*[_build_value(a, mapping, funcs, ctx) for a in node.args])
    if isinstance(node, ast.Name):
        if node.id in mapping:
            if ctx is not None and ctx.get("span") is not None:
                ctx["span"].ref(ctx["owner"], mapping[node.id])
            return pl.col(mapping[node.id])
        raise DeriveError(
            f"Unknown name {node.id!r} — reference columns in [brackets]."
        )
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            raise DeriveError("Booleans aren't allowed here.")
        if isinstance(node.value, (int, float, str)):
            return pl.lit(node.value)
        raise DeriveError("Only numbers and quoted text are allowed.")
    raise DeriveError("Unsupported expression.")


def _build_predicate(node, mapping, funcs, ctx=None):
    """Compile a condition — like _build_value, but the top level must be a
    boolean (a comparison / and / or / not), as a Group-label rule requires."""
    body = node.body if isinstance(node, ast.Expression) else node
    is_bool = isinstance(body, (ast.Compare, ast.BoolOp)) or (
        isinstance(body, ast.UnaryOp) and isinstance(body.op, ast.Not)
    )
    if not is_bool:
        raise DeriveError(
            "Condition must be a comparison (use <, >, ==, and, or)."
        )
    return _build_value(node, mapping, funcs, ctx)


# -- public compile -----------------------------------------------------
def span_ctx(span, owner: str, *, stage: bool = True, over=None) -> dict:
    """A compile context for shaping layer by layer (see ``_build_value``):
    ``owner`` a derivation's name (or ``FILTERS``), ``over`` a group the
    whole formula is evaluated in, ``stage`` False for conditions."""
    return {"stages": [], "n": 0, "span": span, "owner": owner, "agg_i": 0,
            "stage": stage, "over": [list(over)] if over else []}


FILTERS = "\x1ffilters"   # the filters' owner name (not a column name)


def _compile_formula(text: str, columns, ctx=None):
    """Compile a formula to (stages, final_expr).

    ``stages`` are (temp_name, expr) materialisations to apply in order (for
    nested aggregation); empty for ordinary formulas. ``final_expr`` is the
    column expression, which may reference the staged temp columns.
    """
    tree, mapping = _parse(text, columns, "Expression")
    ctx = ctx if ctx is not None else {"stages": [], "n": 0}
    expr = _build_value(tree, mapping, _functions(), ctx)
    return ctx["stages"], expr


def compile_expr(text: str, columns) -> Any:
    """Compile a formula (numeric or condition) to a Polars expression."""
    return _compile_formula(text, columns)[1]


def compile_predicate(text: str, columns, ctx=None) -> Any:
    """Compile a boolean condition to a Polars expression. Raises DeriveError."""
    tree, mapping = _parse(text, columns, "Condition")
    return _build_predicate(tree, mapping, _functions(), ctx)


# -- application --------------------------------------------------------
def _apply_formula(out, d, span=None):
    """Add a formula column to ``out``, running any staged materialisations
    (for nested aggregation) first and cleaning up the temp columns after.
    ``span``: shaping a build layer by layer (``spanshape``)."""
    text = d["expr"]
    group = d.get("group")
    # The dropdown wraps the whole formula; skip it when the formula already
    # scopes grouping per-aggregate with inline `by [...]`.
    use_group = bool(group and group in out.columns and not _BY_RE.search(text or ""))
    ctx = None
    if span is not None:
        out = span.begin(d["name"], out)
        ctx = span_ctx(span, d["name"], over=[group] if use_group else None)
    stages, expr = _compile_formula(text, out.columns, ctx)
    if use_group:
        expr = expr.over(group)
    for tmp, stage_expr in stages:
        out = out.with_columns(stage_expr.alias(tmp))
    if span is not None:
        out = span.collect(d["name"], out)
    out = out.with_columns(expr.alias(d["name"]))
    if stages:
        out = out.drop([tmp for tmp, _ in stages])
    if span is not None:
        out = span.end(d["name"], out)
    return out


# QuantAM's part names: the grid's part_id is "Part(12)" (or "Part(12)#2" for a
# repeated name); the samples template writes the same part as "12" ("12#2").
_PART_NAME = r"^Part\((\d+)\)"


def norm_key(value) -> str:
    """Canonical string form for join-key matching.

    Strips surrounding whitespace and a trailing ``.0`` run so a key that reads
    as ``1``, ``1.0`` or ``"1"`` (Excel's loose typing vs an integer grid
    column) all collapse to the same token, and unwraps QuantAM's part names,
    so ``Part(12)`` (the grid's part_id) and ``12`` (the samples template's
    part_id) are the same part. Applied identically to the stored Excel keys
    and to the grid key column (``_apply_join``), so both sides stay in step.
    """
    text = re.sub(r"\.0+$", "", str(value).strip())
    return re.sub(_PART_NAME, r"\1", text)


def norm_key_expr(column: str):
    """``norm_key`` as a Polars expression over a grid column."""
    import polars as pl

    return (pl.col(column).cast(pl.Utf8).str.strip_chars()
            .str.replace(r"\.0+$", "").str.replace(_PART_NAME, "${1}"))


def key_matches(df, column: str, keys) -> tuple[int, float]:
    """Joining ``keys`` (already ``norm_key``-ed) on ``column`` of ``df``: how
    many of the keys are values of it, and the share of its rows (with a
    value) that would get one. The share tells the column the keys belong to
    from one that holds a few of them by chance (an X of 1.0 mm among part
    numbers 1 to 20)."""
    import polars as pl

    if df is None or column not in df.columns or not keys:
        return 0, 0.0
    expr = norm_key_expr(column)
    hit = expr.is_in(list(keys))
    try:
        row = df.select(
            expr.filter(hit).n_unique().alias("keys"),
            hit.sum().alias("rows"),
            pl.col(column).is_not_null().sum().alias("filled"),
        ).row(0)
    except (pl.exceptions.PolarsError, TypeError, ValueError):
        return 0, 0.0
    keys_hit, rows, filled = (int(v or 0) for v in row)
    return keys_hit, (rows / filled if filled else 0.0)


def _apply_join(out, d):
    """Left-join an inline key->value map (from an Excel import) as a column.

    Matching is on the canonical string form of both the grid key column and
    the stored keys (see ``norm_key``). Unmatched grid rows get null. Skipped
    (frame returned unchanged) if the key column isn't in this build or the map
    is empty — so a later-deselected key degrades gracefully, like a formula
    that no longer compiles.
    """
    key = d.get("key")
    if not key or key not in out.columns or not d.get("map"):
        return out
    kv = _join_map(d)
    if d["name"] != key:
        joined = _apply_joins(out, key, [kv])
        if joined is not None:
            return joined
    lk = norm_key_expr(key)
    out = out.with_columns(lk.alias("__join_lk"))
    out = out.join(kv, left_on="__join_lk", right_on="__join_k", how="left",
                   maintain_order="left")
    return out.drop("__join_lk")


def _join_map(d):
    """An import's map as a table: ``__join_k`` (its keys in canonical form)
    and the column it adds."""
    import polars as pl

    dtype = pl.Float64 if d.get("dtype") == "f64" else pl.Utf8
    # Stored keys again too: a column imported before the part-name rule was
    # added keeps matching (and two spellings of one key can't double rows).
    mapping = {norm_key(k): v for k, v in (d.get("map") or {}).items()}
    return pl.DataFrame({
        "__join_k": pl.Series(list(mapping.keys()), dtype=pl.Utf8),
        d["name"]: pl.Series(list(mapping.values()), dtype=dtype, strict=False),
    })


def _apply_joins(out, key: str, maps: list):
    """Imports keyed on ``key`` (``_join_map`` tables), joined to the rows at
    once. Each distinct key is put in canonical form once and matched there
    (a layer has tens of thousands of rows but a few hundred parts at most),
    then the rows join that small table on the column as it is: the same
    frame as joining each import on every row's canonical key, several times
    faster. None when the key column can't be joined on as it is."""
    import polars as pl

    try:
        table = out.select(pl.col(key).unique()).with_columns(
            norm_key_expr(key).alias("__join_lk"))
        for kv in maps:
            table = table.join(kv, left_on="__join_lk", right_on="__join_k", how="left")
        return out.join(table.drop("__join_lk"), on=key, how="left", maintain_order="left")
    except pl.exceptions.PolarsError:
        return None


def _join_run(out, derivations, start: int) -> tuple[list, int]:
    """From ``derivations[start]`` (an import): the imports in a row that can
    join together (``_apply_joins``): the same key column, a new column each
    (not the key, not one the frame has, not one an earlier import in the run
    adds). Returns their ``_join_map`` tables (ones with nothing to add left
    out, as ``_apply_join`` skips them) and the index after the run."""
    first = derivations[start]
    key = first.get("key")
    names: set = set()
    maps, i = [], start
    while i < len(derivations):
        d = derivations[i]
        name = d.get("name")
        if (d.get("kind") != "join" or d.get("key") != key or not name
                or name == key or name in out.columns or name in names):
            break
        names.add(name)
        i += 1
        try:
            maps += [_join_map(d)] if d.get("map") else []
        except Exception:  # noqa: BLE001 - skip a bad import, keep the rest
            continue
    return maps, i


# Cluster files read so far: path -> (modified time, table). A few at most:
# each is one row per clustered point.
_CLUSTER_TABLES: dict = {}
_CLUSTER_TABLES_MAX = 4
NOISE = "noise"


def cluster_labels(n: int) -> list[str]:
    """A cluster column's values: "1" (the largest cluster) to ``n``, then
    "noise"."""
    return [str(i + 1) for i in range(int(n))] + [NOISE]


def _cluster_table(path: str):
    import os

    import polars as pl

    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _CLUSTER_TABLES.get(path)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    table = pl.read_parquet(path, glob=False)
    if len(_CLUSTER_TABLES) >= _CLUSTER_TABLES_MAX:
        _CLUSTER_TABLES.pop(next(iter(_CLUSTER_TABLES)))
    _CLUSTER_TABLES[path] = (mtime, table)
    return table


def _apply_cluster(out, d, renames=None):
    """Left-join a DBSCAN result as a column: each point's cluster ("1" the
    largest ... "noise"), matched on ``layer`` and ``Start time`` (under their
    current names). Points that were not clustered (left out by a filter, or
    in a layer built since) get null. Skipped if the file is gone or the frame
    lacks the keys."""
    import polars as pl

    renames = renames or {}
    layer = renames.get("layer", "layer")
    start = renames.get("Start time", "Start time")
    if layer not in out.columns or start not in out.columns:
        return out
    table = _cluster_table(str(d.get("file") or ""))
    if table is None:
        return out
    layers = out.get_column(layer).unique()
    if layers.len() < 64:  # a layer or a few: join only their points
        table = table.filter(pl.col("layer").is_in(layers.cast(table["layer"].dtype)))
    right = table.select(
        pl.col("layer").cast(out.schema[layer]).alias("__cl_layer"),
        pl.col("Start time").cast(out.schema[start]).alias("__cl_start"),
        pl.col("cluster").alias("__cl"),
    )
    n = int(d.get("n") or 0)
    names = cluster_labels(n)
    out = out.join(right, left_on=[layer, start],
                   right_on=["__cl_layer", "__cl_start"], how="left",
                   maintain_order="left")
    value = pl.col("__cl").replace_strict(
        list(range(-1, n)), [NOISE] + names[:-1], default=None,
        return_dtype=pl.Enum(names))
    return out.with_columns(value.alias(d["name"])).drop("__cl")


def _label_expr(d, columns, ctx=None):
    import polars as pl

    when = None
    for rule in d.get("rules", []):
        cond = compile_predicate(rule["cond"], columns, ctx)
        label = pl.lit(rule["label"])
        when = pl.when(cond).then(label) if when is None else when.when(cond).then(label)
    default = pl.lit(d.get("default", ""))
    return default if when is None else when.otherwise(default)


def filter_rows(df, conditions, span=None):
    """Return ``df`` keeping only rows that satisfy every condition (AND).

    Each condition is a boolean predicate string in the same DSL as derived
    columns. A condition that no longer compiles/evaluates against this frame
    (e.g. it references a column not present) is skipped, not raised.
    ``span``: shaping a build layer by layer (``spanshape``).
    """
    if not conditions:
        return df
    names = df.columns
    cur, ctx = df, None
    if span is not None:
        cur = span.begin(FILTERS, df)
        ctx = span_ctx(span, FILTERS, stage=False)
    combined = None
    for cond in conditions:
        text = (cond or "").strip()
        if not text:
            continue
        try:
            pred = compile_predicate(text, names, ctx)
        except Exception:  # noqa: BLE001 — skip a condition this frame can't honour
            continue
        combined = pred if combined is None else (combined & pred)
    if combined is None:
        return df
    try:
        if span is not None:
            cur = span.collect(FILTERS, cur)
        out = cur.filter(combined)
        return span.end(FILTERS, out) if span is not None else out
    except Exception:  # noqa: BLE001
        return df


def apply(df, derivations, renames=None, span=None):
    """Return ``df`` with each derivation added as a column.

    Applied in order so a derivation may build on an earlier one. Any that no
    longer compiles or evaluates against this frame (e.g. a referenced column
    isn't in this build) is skipped rather than raising — add-time validation
    is where problems are reported. ``renames`` (original -> display) lets a
    cluster column find ``layer`` and ``Start time`` under their names.
    ``span``: shaping a build layer by layer, aggregates over every layer
    (``spanshape``).
    """
    out = df
    derivations = list(derivations or [])
    i = 0
    while i < len(derivations):
        d = derivations[i]
        i += 1
        if d.get("kind") == "join" and d.get("key") in out.columns:
            # Imports in a row keyed on the same column: one join of the rows.
            maps, end = _join_run(out, derivations, i - 1)
            if end - i >= 1:   # (two or more)
                joined = _apply_joins(out, d["key"], maps) if maps else out
                if joined is not None:
                    out, i = joined, end
                    continue
        try:
            kind = d.get("kind", "formula")
            if kind == "label" and span is not None:
                cur = span.begin(d["name"], out)
                expr = _label_expr(d, out.columns,
                                   span_ctx(span, d["name"], stage=False))
                cur = span.collect(d["name"], cur)
                out = span.end(d["name"], cur.with_columns(expr.alias(d["name"])))
            elif kind == "label":
                out = out.with_columns(_label_expr(d, out.columns).alias(d["name"]))
            elif kind == "formula" or kind not in ("join", "cluster"):
                out = _apply_formula(out, d, span)
            elif kind == "join":
                out = _apply_join(out, d)
            elif kind == "cluster":
                out = _apply_cluster(out, d, renames)
        except Exception:  # noqa: BLE001 — skip a bad derivation, keep the rest
            continue
    return out


def shape(df, derivations, removed, filters, renames=None):
    """Apply renames, then derivations, drop ``removed`` columns, then filter.

    The same pipeline the controller runs, but driven by explicit snapshots
    rather than the live session — so a detached plot can shape its own data.
    ``renames`` maps original datastore name -> current display name, applied
    first (like the controller) so a detached plot of a renamed column still
    resolves it.
    """
    if renames:
        rmap = {o: n for o, n in renames.items()
                if o in df.columns and n != o}
        if rmap:
            df = df.rename(rmap)
    out = apply(df, derivations, renames) if derivations else df
    if removed:
        drop = [c for c in removed if c in out.columns]
        if drop:
            out = out.drop(drop)
    return filter_rows(out, filters or [])
