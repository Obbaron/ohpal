"""Per-group summaries of a build's rows, made layer by layer and combined
exactly (no Qt).

A build can be far too big to hold (100M+ rows), but a per-part number only
needs every row's contribution. Each layer's rows are reduced, per group
(a part, or any key), to a few numbers per column; any span of layers is then
the exact combination of its layers' numbers:

- numbers: the count, mean, sum, sum of squared deviations (M2), min and max
  of the **finite** values, plus counts of NaN, +inf and -inf;
- text: how many rows hold each value.

A part's mean is Σ sum / Σ n over all its rows, its SD comes from the pooled
M2 (Chan et al.'s parallel update), never an average of layer means. The
tests check every statistic against a direct ``group_by`` over all rows.
A statistic that can't be combined like this (the median) isn't offered.

Two sets of semantics come out of the same numbers:

- ``stat`` (the Parts view, per-part plots): over the finite values, as
  ``plotdata._stat_expr`` does (CoV in %);
- ``reduce`` (calculated columns grouped across layers): as Polars computes
  ``derive``'s aggregate functions over the raw values (NaN and infinities
  propagate, nulls skipped, CoV as a ratio).

The per-layer tables stay available (``Summary.num`` / ``Summary.txt``) for a
range change (recombine, no pass over the rows) and for a group's values layer
by layer (``per_layer``).

Usage::

    acc = Accumulator(keys=("part_id",), numeric=["Meltpool"], text=["alias"])
    for layer in layers:
        acc.add(read(layer))           # a shaped frame, one layer (or more)
    table = combine(acc.summary())     # one row per part
    table.select("part_id", stat("Meltpool", "mean"))
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

import polars as pl

# Per-layer columns: f"{column}{SEP}{part}". The unit separator can't occur
# in a column name typed in the app.
SEP = "\x1f"
ROWS = "__rows"        # rows in the group (any column null or not)
LAYER = "__layer"      # the layer a summary row is for (null: not by layer)
COLUMN, VALUE, COUNT = "__column", "__value", "__count"   # text, long format
FIRST, LAST = "__first_layer", "__last_layer"

# What is kept of a numeric column, per group and layer.
_NUM_PARTS = ("n", "mean", "sum", "m2", "min", "max", "nan", "pinf", "ninf")

# Statistics over the finite values (the Parts view, per-part plots).
STATS = ("n", "mean", "sd", "cov", "min", "max", "sum")
# Aggregate functions of ``derive`` that combine exactly across layers.
REDUCERS = ("mean", "std", "var", "sum", "min", "max", "count", "cov")


def col(column: str, part: str) -> str:
    """The name of one of a column's per-layer or combined numbers."""
    return f"{column}{SEP}{part}"


# -- one frame -> per-layer summary ----------------------------------------
@dataclass
class Summary:
    """Per-layer, per-group numbers. ``num``: one row per (layer, group) with
    ``ROWS`` and each numeric column's parts; ``txt``: one row per (layer,
    group, column, value) with its ``COUNT``."""

    keys: tuple[str, ...]
    numeric: tuple[str, ...]
    text: tuple[str, ...]
    num: pl.DataFrame
    txt: pl.DataFrame

    @property
    def layers(self) -> list:
        return sorted(v for v in self.num[LAYER].unique().to_list() if v is not None)


def _key_exprs(df: pl.DataFrame, keys: Sequence[str]) -> list[pl.Expr]:
    """The grouping columns, Categorical / Enum as text (a layer's Enum and
    the next one's needn't agree)."""
    out = []
    for k in keys:
        c = pl.col(k)
        dtype = df.schema.get(k)
        if isinstance(dtype, (pl.Categorical, pl.Enum)):
            c = c.cast(pl.String)
        out.append(c.alias(k))
    return out


def _finite(column: str) -> pl.Expr:
    """The column's finite values (NaN, infinities and nulls as null), float64:
    worked out once per frame, so each statistic's aggregation skips nulls
    instead of filtering again."""
    x = pl.col(column).cast(pl.Float64, strict=False)   # (text: no numbers)
    return pl.when(x.is_finite()).then(x).alias(col(column, "_fin"))


def _num_aggs(column: str) -> list[pl.Expr]:
    x = pl.col(column).cast(pl.Float64, strict=False)
    fin = pl.col(col(column, "_fin"))
    n = fin.count()
    return [
        n.alias(col(column, "n")),
        fin.mean().alias(col(column, "mean")),
        fin.sum().alias(col(column, "sum")),
        (fin.var(ddof=0) * n).alias(col(column, "m2")),
        fin.min().alias(col(column, "min")),
        fin.max().alias(col(column, "max")),
        x.is_nan().sum().alias(col(column, "nan")),
        (x == float("inf")).sum().alias(col(column, "pinf")),
        (x == float("-inf")).sum().alias(col(column, "ninf")),
    ]


def _num_schema(keys: Sequence[str], numeric: Sequence[str], key_types: dict) -> dict:
    schema = {LAYER: pl.Int64, **{k: key_types.get(k, pl.String) for k in keys},
              ROWS: pl.UInt32}
    for c in numeric:
        for p in _NUM_PARTS:
            schema[col(c, p)] = pl.Float64
    return schema


def _txt_schema(keys: Sequence[str], key_types: dict) -> dict:
    return {LAYER: pl.Int64, **{k: key_types.get(k, pl.String) for k in keys},
            COLUMN: pl.String, VALUE: pl.String, COUNT: pl.UInt32}


def summarise(df: pl.DataFrame, keys: Sequence[str], numeric: Sequence[str] = (),
              text: Sequence[str] = (), *, layer: str | None = "layer") -> Summary:
    """One frame's summary per (layer, group). ``layer``: the layer column
    (None, or absent from ``df``: one bucket with a null layer). A column
    missing from ``df`` counts as null on these rows (a stacked build's steps
    needn't all have it)."""
    keys, numeric, text = tuple(keys), tuple(numeric), tuple(text)
    missing = [c for c in (*numeric, *text) if c not in df.columns]
    if missing:
        df = df.with_columns(pl.lit(None).alias(c) for c in missing)
    lay = (pl.col(layer).cast(pl.Int64) if layer and layer in df.columns
           else pl.lit(None, dtype=pl.Int64)).alias(LAYER)
    base = df.select(lay, *_key_exprs(df, keys),
                     *[pl.col(c) for c in dict.fromkeys((*numeric, *text))
                       if c not in keys],
                     *[_finite(c) for c in numeric])
    by = [LAYER, *keys]
    num = base.group_by(by).agg(
        pl.len().alias(ROWS), *[e for c in numeric for e in _num_aggs(c)])
    key_types = {k: num.schema[k] for k in keys}
    num = num.select(list(_num_schema(keys, numeric, key_types))).cast(
        _num_schema(keys, numeric, key_types))
    parts = []
    for c in text:
        t = (base.select(*by, pl.col(c).cast(pl.String).alias(VALUE))
             .drop_nulls(VALUE)
             .group_by([*by, VALUE]).agg(pl.len().alias(COUNT))
             .with_columns(pl.lit(c).alias(COLUMN)))
        parts.append(t.select(list(_txt_schema(keys, key_types))))
    txt = (pl.concat(parts) if parts
           else pl.DataFrame(schema=_txt_schema(keys, key_types)))
    txt = txt.cast(_txt_schema(keys, key_types))
    return Summary(keys, numeric, text, num, txt)


class Accumulator:
    """Summaries of frame after frame (a layer at a time), kept together."""

    def __init__(self, keys: Sequence[str], numeric: Sequence[str] = (),
                 text: Sequence[str] = (), *, layer: str | None = "layer") -> None:
        self.keys, self.numeric, self.text = tuple(keys), tuple(numeric), tuple(text)
        self.layer = layer
        self._num: list[pl.DataFrame] = []
        self._txt: list[pl.DataFrame] = []

    def add(self, df: pl.DataFrame) -> None:
        if df is None or not df.height:
            return
        s = summarise(df, self.keys, self.numeric, self.text, layer=self.layer)
        self._num.append(s.num)
        self._txt.append(s.txt)

    def summary(self) -> Summary:
        return Summary(self.keys, self.numeric, self.text,
                       _concat(self._num, _num_schema(self.keys, self.numeric, {})),
                       _concat(self._txt, _txt_schema(self.keys, {})))


def _concat(frames: list[pl.DataFrame], empty: dict) -> pl.DataFrame:
    if not frames:
        return pl.DataFrame(schema=empty)
    # Key types may differ between layers (a key all null on one layer): the
    # widest wins, as Polars' relaxed concat does.
    return pl.concat(frames, how="vertical_relaxed")


def run(read: Callable[[object], pl.DataFrame], layers: Iterable, keys: Sequence[str],
        numeric: Sequence[str] = (), text: Sequence[str] = (), *,
        layer: str | None = "layer",
        progress: Callable[[int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None) -> Summary | None:
    """Read each layer (``read(layer) -> frame``) and summarise it; one layer's
    rows are held at a time. ``progress(done, total)`` after each layer;
    ``cancelled()`` checked before each: True stops and returns None."""
    layers = list(layers)
    acc = Accumulator(keys, numeric, text, layer=layer)
    for i, lay in enumerate(layers):
        if cancelled is not None and cancelled():
            return None
        acc.add(read(lay))
        if progress is not None:
            progress(i + 1, len(layers))
    return acc.summary()


# -- combining ---------------------------------------------------------------
def _in_range(frame: pl.DataFrame, layers) -> pl.DataFrame:
    """Rows of the layers ``layers`` covers: None (all), (lo, hi) inclusive
    (either may be None), or a collection of layers."""
    if layers is None:
        return frame
    c = pl.col(LAYER)
    if isinstance(layers, tuple) and len(layers) == 2:
        lo, hi = layers
        cond = pl.lit(True)
        if lo is not None:
            cond = cond & (c >= lo)
        if hi is not None:
            cond = cond & (c <= hi)
        return frame.filter(cond)
    return frame.filter(c.is_in(list(layers)))


def _over(expr: pl.Expr, keys: Sequence[str]) -> pl.Expr:
    return expr.over(list(keys)) if keys else expr


def combine(summary: Summary, layers=None) -> pl.DataFrame:
    """One row per group over ``layers`` (see ``_in_range``): the keys,
    ``ROWS``, ``FIRST`` / ``LAST`` layer, and per numeric column its combined
    parts (``col(c, p)`` for n, mean, sum, m2, min, max, nan, pinf, ninf), per
    text column ``col(c, "mode")``, ``"share"`` (of its non-null rows),
    ``"distinct"`` and ``"count"`` (non-null rows). Groups in the natural
    order of their keys. Rows with a null key are a group of their own."""
    if not summary.keys:  # (one group: everything)
        one = pl.lit(0, dtype=pl.Int8).alias("__all")
        keyed = Summary(("__all",), summary.numeric, summary.text,
                        summary.num.with_columns(one), summary.txt.with_columns(one))
        return combine(keyed, layers).drop("__all")
    keys = list(summary.keys)
    num = _in_range(summary.num, layers)
    aggs: list[pl.Expr] = [pl.col(ROWS).sum().alias(ROWS),
                           pl.col(LAYER).min().alias(FIRST),
                           pl.col(LAYER).max().alias(LAST)]
    if summary.numeric:
        # The pooled mean of each group first (a window), then each layer's
        # M2 plus its n times its mean's squared distance from it.
        pooled = {}
        for c in summary.numeric:
            n, s = pl.col(col(c, "n")), pl.col(col(c, "sum"))
            pooled[c] = _over(s.sum(), keys) / _over(n.sum(), keys)
        num = num.with_columns(v.alias(col(c, "_pooled")) for c, v in pooled.items())
        for c in summary.numeric:
            n = pl.col(col(c, "n"))
            mean = pl.col(col(c, "mean"))
            dev = (n * (mean - pl.col(col(c, "_pooled"))) ** 2).fill_null(0.0)
            m2 = pl.col(col(c, "m2")).fill_null(0.0)
            tot = n.sum()
            aggs += [
                tot.alias(col(c, "n")),
                pl.when(tot > 0).then(pl.col(col(c, "sum")).sum() / tot)
                  .otherwise(None).alias(col(c, "mean")),
                pl.when(tot > 0).then(pl.col(col(c, "sum")).sum())
                  .otherwise(0.0).alias(col(c, "sum")),
                pl.when(tot > 0).then((m2 + dev).sum()).otherwise(None)
                  .alias(col(c, "m2")),
                pl.col(col(c, "min")).min().alias(col(c, "min")),
                pl.col(col(c, "max")).max().alias(col(c, "max")),
                *[pl.col(col(c, p)).sum().alias(col(c, p))
                  for p in ("nan", "pinf", "ninf")],
            ]
    out = num.group_by(keys).agg(aggs)
    if summary.text:
        out = _join_text(out, summary, layers)
    return _natural(out, keys)


def _join_text(out: pl.DataFrame, summary: Summary, layers) -> pl.DataFrame:
    keys = list(summary.keys)
    txt = _in_range(summary.txt, layers)
    counts = txt.group_by([*keys, COLUMN, VALUE]).agg(pl.col(COUNT).sum())
    # Most rows first; a tie goes to the value first in natural order.
    counts = counts.with_columns(_natural_expr(VALUE).alias("__nat"))
    ranked = counts.sort([COUNT, "__nat"], descending=[True, False], nulls_last=True)
    per = ranked.group_by([*keys, COLUMN], maintain_order=True).agg(
        pl.col(VALUE).first().alias("mode"),
        pl.col(COUNT).first().alias("top"),
        pl.col(COUNT).sum().alias("count"),
        pl.len().alias("distinct"),
    )
    for c in summary.text:
        one = per.filter(pl.col(COLUMN) == c).select(
            *keys,
            pl.col("mode").alias(col(c, "mode")),
            (pl.col("top") / pl.col("count")).alias(col(c, "share")),
            pl.col("distinct").cast(pl.UInt32).alias(col(c, "distinct")),
            pl.col("count").cast(pl.UInt32).alias(col(c, "count")),
        )
        out = out.join(one, on=keys, how="left", nulls_equal=True)
        out = out.with_columns(pl.col(col(c, "distinct")).fill_null(0),
                               pl.col(col(c, "count")).fill_null(0))
    return out


def _natural_expr(column: str) -> pl.Expr:
    """A sort key putting ``Part(2)`` before ``Part(10)``: digits zero-padded."""
    return (pl.col(column).cast(pl.String)
            .str.replace_all(r"(\d+)", "0000000000$1")
            .str.replace_all(r"0*(\d{10})", "$1"))


def _natural(frame: pl.DataFrame, keys: Sequence[str]) -> pl.DataFrame:
    if not keys or not frame.height:
        return frame
    sort_cols, tmp = [], []
    for i, k in enumerate(keys):
        if frame.schema[k] == pl.String:
            name = f"__nat{i}"
            frame = frame.with_columns(_natural_expr(k).alias(name))
            sort_cols.append(name)
            tmp.append(name)
        else:
            sort_cols.append(k)
    return frame.sort(sort_cols, nulls_last=True).drop(tmp)


# -- statistics --------------------------------------------------------------
def stat(column: str, name: str) -> pl.Expr:
    """A statistic of ``column`` over its finite values, from a ``combine``d
    table (``plotdata._stat_expr``'s meaning: SD with ddof 1, CoV in %)."""
    n = pl.col(col(column, "n"))
    mean = pl.col(col(column, "mean"))
    sd = pl.when(n >= 2).then((pl.col(col(column, "m2")) / (n - 1)).sqrt())
    if name == "n":
        return n
    if name == "mean":
        return mean
    if name == "sd":
        return sd
    if name == "cov":
        return 100.0 * sd / mean
    if name in ("min", "max", "sum"):
        return pl.col(col(column, name))
    raise ValueError(f"{name!r} can't be combined across layers "
                     f"(one of {', '.join(STATS)})")


def reduce(column: str, fn: str) -> pl.Expr:
    """``derive``'s aggregate ``fn`` of ``column`` from a ``combine``d table,
    as Polars computes it over the raw values: nulls skipped; NaN propagates
    (except min / max, which pass over it); infinities as arithmetic gives
    them; ``std`` / ``var`` with ddof 1 (null for fewer than 2 values);
    ``cov`` = std / mean, null for a zero mean."""
    n = pl.col(col(column, "n"))
    nan, pinf, ninf = (pl.col(col(column, p)) for p in ("nan", "pinf", "ninf"))
    count = n + nan + pinf + ninf
    fsum = pl.col(col(column, "sum"))
    bad = (nan > 0) | ((pinf > 0) & (ninf > 0))
    nan_ = pl.lit(float("nan"))
    total = (pl.when(bad).then(nan_)
             .when(pinf > 0).then(pl.lit(float("inf")))
             .when(ninf > 0).then(pl.lit(float("-inf")))
             .otherwise(fsum))
    if fn == "count":
        return count
    if fn == "sum":
        return pl.when(count > 0).then(total).otherwise(0.0)
    if fn == "mean":
        return pl.when(count > 0).then(
            pl.when((nan + pinf + ninf) > 0).then(total).otherwise(fsum / n))
    if fn in ("std", "var", "cov"):
        var = pl.when(count < 2).then(None).when((nan + pinf + ninf) > 0).then(
            nan_).otherwise(pl.col(col(column, "m2")) / (n - 1))
        if fn == "var":
            return var
        std = var.sqrt()
        if fn == "std":
            return std
        mean = reduce(column, "mean")
        return pl.when(mean == 0).then(None).otherwise(std / mean)
    if fn == "min":
        return (pl.when(ninf > 0).then(pl.lit(float("-inf")))
                .when(n > 0).then(pl.col(col(column, "min")))
                .when(pinf > 0).then(pl.lit(float("inf")))
                .when(nan > 0).then(nan_))
    if fn == "max":
        return (pl.when(pinf > 0).then(pl.lit(float("inf")))
                .when(n > 0).then(pl.col(col(column, "max")))
                .when(ninf > 0).then(pl.lit(float("-inf")))
                .when(nan > 0).then(nan_))
    raise ValueError(f"{fn!r} can't be combined across layers "
                     f"(one of {', '.join(REDUCERS)})")


def varies(column: str, *, numeric: bool) -> pl.Expr:
    """True for a group whose non-null values of ``column`` aren't all the
    same (a column that should be one value per part but isn't)."""
    if numeric:
        n = pl.col(col(column, "n"))
        # Finite values that differ, or more than one kind of value among
        # finite / NaN / +inf / -inf.
        kinds = sum((pl.col(col(column, p)) > 0).cast(pl.Int32)
                    for p in ("n", "nan", "pinf", "ninf"))
        return ((n > 0) & (pl.col(col(column, "min")) != pl.col(col(column, "max")))) \
            | (kinds > 1)
    return pl.col(col(column, "distinct")) > 1


def per_layer(summary: Summary, column: str, name: str = "mean", layers=None) -> pl.DataFrame:
    """Each group's statistic layer by layer (``LAYER``, the keys,
    ``value``): a part's mean along the build."""
    num = _in_range(summary.num, layers)
    return num.select(LAYER, *summary.keys, stat(column, name).alias("value")) \
        .sort([LAYER, *summary.keys], nulls_last=True)
