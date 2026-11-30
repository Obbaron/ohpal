"""Shaping a build layer by layer with whole-build meaning (no Qt).

The grid shapes one layer, a plot its (sampled) span: a calculated column with
an aggregate (``mean([x]) by [part_id]``, the Parts menu's per-part
calculations, a filter ``[x] > mean([x])``) takes its value over the rows it is
given. Reading a whole build one layer at a time, each layer would get its own
value. The Parts view and per-part plots need the value over every layer of
the span, so:

1. **Plan** (``SpanShaper.plan``): compile every derivation and the filters,
   noting each aggregate call (a *site*): its function, the columns it is
   grouped by, what it reads. A site **spans layers** unless it is grouped by
   the layer column. Its **level** says which pass can work it out: 1 if what
   it reads is plain row data, one more than the deepest spanning site its
   input depends on (a column made from another column's per-part mean).
2. **Passes** (``probe`` then ``settle``, once per level): every layer is
   shaped with the values known so far; each site of this level has its input
   (and group) summarised by ``partsummary``; at the end its whole-span value
   per group is reduced exactly (``partsummary.reduce``: ``derive``'s own
   meaning, NaN / inf included).
3. **Final** (``final``): each layer is shaped with every spanning aggregate
   replaced by its whole-span values (joined on the group), so every row of a
   layer reads as it would with the whole span shaped at once. The filters
   come last, as in the grid.

A spanning site whose function can't be combined across layers (median,
n_unique, first, last) is **refused**: its column, and every column made from
it, are ``tainted`` (per layer they would be wrong); a refused filter taints
everything. Most builds need no pass at all (``levels`` 0): no spanning
aggregate. The per-part calculations need one.

Usage::

    sh = SpanShaper(base, derivations, renames, removed, filters)
    plan = sh.plan(read(first))
    for level in range(1, plan.levels + 1):
        for layer in layers:
            sh.probe(level, read(layer))
        sh.settle(level)
    for layer in layers:
        frame = sh.final(read(layer))   # shaped and filtered, whole-span meaning
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import polars as pl

from . import derive
from . import partsummary as ps

# Columns added to a frame while it is shaped (never seen outside).
_SITE = "\x1fspan{}"
_KEY = "\x1fk{}"
_VALUE = "v"


@dataclass
class Site:
    """An aggregate call in a derivation or the filters."""

    owner: str
    index: int
    fn: str
    keys: tuple[str, ...]
    spans: bool             # not grouped by the layer column
    level: int              # pass that works it out (0: per layer is right)
    refused: bool           # spans layers but can't be combined across them
    column: str             # its values' column while shaping

    @property
    def ready(self) -> bool:
        """Worked out over the span by a pass (spans layers, can be
        combined, and reads nothing tainted)."""
        return self.spans and not self.refused and self.level > 0


@dataclass
class Plan:
    sites: list[Site] = field(default_factory=list)
    levels: int = 0                      # passes needed before the final one
    tainted: set[str] = field(default_factory=set)   # wrong layer by layer
    filters_refused: bool = False        # the filters themselves are tainted

    @property
    def refused(self) -> list[Site]:
        return [s for s in self.sites if s.refused]

    def describe(self) -> list[str]:
        """What can't be worked out layer by layer, for the user."""
        out = []
        for s in self.refused:
            where = "the filters" if s.owner == derive.FILTERS else repr(s.owner)
            by = f" by [{', '.join(s.keys)}]" if s.keys else ""
            out.append(f"{s.fn}(){by} in {where} needs every row at once")
        return out


@dataclass
class Result:
    """A finished summary pass: ``summary`` (``partsummary.Summary``, per layer
    and group, after shaping and filtering), the ``plan`` it was shaped with,
    the ``layers`` read and the ``unbuilt`` ones of the span (not in the
    DataStore yet: left out), the shaped rows' ``schema``, and ``values``: the
    keys and the columns asked to be gathered whole, every row kept."""

    summary: ps.Summary
    plan: Plan
    layers: list
    unbuilt: list = field(default_factory=list)
    schema: dict = field(default_factory=dict)   # the shaped rows' columns and types
    values: pl.DataFrame | None = None           # columns gathered whole (``collect``)


def _result_type(fn: str, dtype) -> pl.DataType:
    """The type ``derive``'s ``fn`` gives over a column of ``dtype`` (so a
    whole-span value reads exactly as Polars would give it: a float32 mean
    stays float32), found by asking Polars."""
    agg = derive._functions()[fn][1]
    try:
        return pl.DataFrame(schema={"v": dtype}).select(agg(pl.col("v"))).schema["v"]
    except Exception:  # noqa: BLE001 - an odd type: as the engine gives it
        return pl.UInt32 if fn == "count" else pl.Float64


class _Span:
    """The hooks ``derive`` calls while compiling and shaping (see
    ``derive._build_value``)."""

    def __init__(self, shaper: SpanShaper, mode: str, level: int = 0) -> None:
        self.sh = shaper
        self.mode = mode            # "plan" | "probe" | "final"
        self.level = level
        self._pending: dict[str, list] = {}

    # -- compile time -----------------------------------------------------
    def replace(self, owner: str, index: int, keys) -> pl.Expr | None:
        if self.mode == "plan":
            return None
        site = self.sh._sites.get((owner, index))
        if site is None or not site.ready:
            return None
        if self.mode == "final" or site.level < self.level:
            return pl.col(site.column)
        return None

    def seen(self, owner: str, index: int, fn: str, keys, arg, *, refs, inner) -> None:
        if self.mode == "plan":
            self.sh._note(owner, index, fn, tuple(keys), refs, inner)
            return
        site = self.sh._sites.get((owner, index))
        if (self.mode == "probe" and site is not None and site.ready
                and site.level == self.level):
            self._pending.setdefault(owner, []).append((site, arg))

    def ref(self, owner: str, column: str) -> None:
        if self.mode == "plan":
            self.sh._refs.setdefault(owner, set()).add(column)

    # -- shaping time -----------------------------------------------------
    def begin(self, owner: str, frame: pl.DataFrame) -> pl.DataFrame:
        if self.mode == "plan":
            return frame
        for site in self.sh._by_owner.get(owner, ()):
            if site.ready and (self.mode == "final" or site.level < self.level):
                frame = self.sh._join(frame, site)
        return frame

    def collect(self, owner: str, frame: pl.DataFrame) -> pl.DataFrame:
        for site, arg in self._pending.pop(owner, ()):
            keys = [pl.col(k).alias(_KEY.format(j)) for j, k in enumerate(site.keys)]
            sub = frame.select(*keys, arg.alias(_VALUE))
            self.sh._dtypes.setdefault(site.column, sub.schema[_VALUE])
            self.sh._acc[site.column].add(sub)
        return frame

    def end(self, owner: str, frame: pl.DataFrame) -> pl.DataFrame:
        if self.mode == "plan":
            self.sh._close(owner)
            return frame
        drop = [s.column for s in self.sh._by_owner.get(owner, ()) if s.column in frame.columns]
        return frame.drop(drop) if drop else frame


class SpanShaper:
    """Shapes frames of one build as the grid does (``base``: mask, part
    filter, correction, renames; then the derivations, the removed columns
    and the filters), with aggregates over the whole span (see the module)."""

    def __init__(self, base: Callable[[pl.DataFrame], pl.DataFrame], derivations,
                 renames: dict | None = None, removed: Sequence[str] = (),
                 filters: Sequence[str] = ()) -> None:
        self.base = base
        self.derivations = list(derivations or [])
        self.renames = dict(renames or {})
        self.removed = list(removed or [])
        self.filters = [f for f in (filters or []) if (f or "").strip()]
        self.layer = self.renames.get("layer", "layer")
        self._sites: dict[tuple[str, int], Site] = {}
        self._by_owner: dict[str, list[Site]] = {}
        self._refs: dict[str, set[str]] = {}
        self._col_level: dict[str, int] = {}
        self._acc: dict[str, ps.Accumulator] = {}
        self._values: dict[str, pl.DataFrame] = {}
        self._dtypes: dict[str, pl.DataType] = {}     # each site's input type
        self.plan_: Plan | None = None

    # -- shaping ------------------------------------------------------------
    def _shape(self, df: pl.DataFrame, span: _Span | None) -> pl.DataFrame:
        out = self.base(df)
        if self.derivations:
            out = derive.apply(out, self.derivations, self.renames, span=span)
        drop = [c for c in self.removed if c in out.columns]
        if drop:
            out = out.drop(drop)
        return derive.filter_rows(out, self.filters, span=span)

    def plan(self, sample: pl.DataFrame) -> Plan:
        """Find the aggregates and how many passes they need (``sample``: any
        frame of the build; only its columns are used)."""
        self._sites, self._by_owner, self._refs, self._col_level = {}, {}, {}, {}
        self._shape(sample.head(0), _Span(self, "plan"))
        plan = Plan(sites=list(self._sites.values()))   # in the order shaping meets them
        plan.levels = max((s.level for s in plan.sites if s.ready), default=0)
        plan.tainted = {o for o, lvl in self._col_level.items()
                        if lvl < 0 and o != derive.FILTERS}
        plan.filters_refused = self._col_level.get(derive.FILTERS, 0) < 0
        self.plan_ = plan
        for site in plan.sites:
            if site.ready:
                self._acc[site.column] = ps.Accumulator(
                    [_KEY.format(j) for j in range(len(site.keys))], [_VALUE], layer=None)
        return plan

    def probe(self, level: int, df: pl.DataFrame) -> None:
        """Pass ``level`` over one layer: summarise its sites' inputs."""
        self._shape(df, _Span(self, "probe", level))

    def settle(self, level: int) -> None:
        """End of pass ``level``: each of its sites' whole-span values."""
        for site in self.plan_.sites:
            if site.level != level or not site.ready:
                continue
            keys = [_KEY.format(j) for j in range(len(site.keys))]
            table = ps.combine(self._acc.pop(site.column).summary())
            value = ps.reduce(_VALUE, site.fn).cast(
                _result_type(site.fn, self._dtypes.get(site.column, pl.Float64)))
            self._values[site.column] = table.select(*keys, value.alias(site.column))

    def final(self, df: pl.DataFrame) -> pl.DataFrame:
        """One layer shaped and filtered, spanning aggregates over the span."""
        return self._shape(df, _Span(self, "final") if self.plan_ and self.plan_.sites else None)

    # -- plan bookkeeping (from the hooks) ---------------------------------------
    def _note(self, owner: str, index: int, fn: str, keys, refs, inner) -> None:
        spans = self.layer not in keys
        refused = spans and fn not in ps.REDUCERS
        deps = [self._col_level.get(c, 0) for c in (*refs, *keys)]
        deps += [self._sites[(owner, i)].level for i in inner if (owner, i) in self._sites]
        if any(d < 0 for d in deps) or refused:
            level = -1                                   # tainted
        else:
            level = max(deps, default=0) + (1 if spans else 0)
        site = Site(owner, index, fn, keys, spans, level, refused,
                    _SITE.format(len(self._sites)))
        self._sites[(owner, index)] = site
        self._by_owner.setdefault(owner, []).append(site)

    def _close(self, owner: str) -> None:
        """An owner compiled: the level of the column it makes."""
        levels = [s.level for s in self._by_owner.get(owner, ())]
        levels += [self._col_level.get(c, 0) for c in self._refs.get(owner, ())]
        self._col_level[owner] = -1 if any(lvl < 0 for lvl in levels) else max(levels, default=0)

    # -- values ------------------------------------------------------------------
    def _join(self, frame: pl.DataFrame, site: Site) -> pl.DataFrame:
        table = self._values.get(site.column)
        if table is None:
            return frame
        if not site.keys:
            return frame.with_columns(pl.lit(table[site.column][0] if table.height else None,
                                             dtype=table.schema[site.column]).alias(site.column))
        keys = []
        for j, k in enumerate(site.keys):
            want = table.schema[_KEY.format(j)]
            c = pl.col(k)
            if isinstance(frame.schema.get(k), (pl.Categorical, pl.Enum)):
                c = c.cast(pl.String)
            if frame.schema.get(k) != want:
                c = c.cast(want, strict=False)
            keys.append(c.alias(_KEY.format(j)))
        names = [_KEY.format(j) for j in range(len(site.keys))]
        return (frame.with_columns(keys)
                .join(table, on=names, how="left", nulls_equal=True, maintain_order="left")
                .drop(names))


def summarise(read: Callable[[object], pl.DataFrame], layers: Sequence, shaper: SpanShaper,
              keys: Sequence[str], numeric: Sequence[str] = (), text: Sequence[str] = (), *,
              layer: str = "layer", collect: Sequence[str] = (), unbuilt: Sequence = (),
              progress: Callable[[int, int], None] | None = None,
              cancelled: Callable[[], bool] | None = None) -> Result | None:
    """Summarise the rows of ``layers`` (``read(layer)``: one layer's raw
    frame) as ``shaper`` shapes them, per group of ``keys``: the plan, a pass
    per level, then the final pass into a ``partsummary.Accumulator`` (and
    ``collect``'s columns gathered whole). One layer's rows are held at a
    time. ``progress(done, total)`` counts layer reads over every pass;
    ``cancelled()`` is checked before each read: True returns None."""
    layers = list(layers)
    keys, collect = tuple(keys), [c for c in collect if c]
    acc = ps.Accumulator(keys, numeric, text, layer=layer)
    if not layers:  # nothing built in the span
        return Result(acc.summary(), shaper.plan(pl.DataFrame()), [], list(unbuilt))
    plan = shaper.plan(read(layers[0]))
    total, done = len(layers) * (plan.levels + 1), 0

    def step() -> None:
        nonlocal done
        done += 1
        if progress is not None:
            progress(done, total)

    for level in range(1, plan.levels + 1):
        for lay in layers:
            if cancelled is not None and cancelled():
                return None
            shaper.probe(level, read(lay))
            step()
        shaper.settle(level)
    schema, gathered = None, []
    for lay in layers:
        if cancelled is not None and cancelled():
            return None
        shaped = shaper.final(read(lay))
        if schema is None and shaped.width:
            schema = dict(shaped.schema)
        acc.add(shaped)
        if collect:  # (only what a median needs, whole)
            have = [c for c in (*keys, *collect) if c in shaped.columns]
            gathered.append(shaped.select(have))
        step()
    values = pl.concat(gathered, how="diagonal_relaxed") if gathered else None
    return Result(acc.summary(), plan, layers, list(unbuilt), schema=schema or {},
                  values=values)
