"""The Parts table (no Qt): one row per part, as the app names its parts.

What **Export to Excel ▸ Parts table** and **New ▸ Parts table** (from a build
folder) write. It is the workbook to fill in and bring back with Columns ▸
Add ▸ Excel, so its ``part_id`` is the app's own id for each part, from the
build's part assignment:

- Direct and DBSCAN: the QuantAM parts CSV's ids (``Part(1)``, or
  ``Part(1)#3`` when a name is placed several times);
- DHXML: the BuildStarted ``.dhxml``'s ids (``RS_Bar_HC2#1``).

Beside it: ``build_id``, ``alias``, the ``.dhxml`` part at the part's position
(``design name``, when the ids aren't the ``.dhxml``'s already), its designed
bounds, the QuantAM process parameters, and every imported column with one
value per part (an Excel or parts CSV import, keyed on the part or on another
such column), so a workbook that comes back and is exported again keeps what
was filled in. None of this reads the rows.

``summary_frame`` adds what does (the caller runs the summary): rows, first
and last layer, the columns constant within each part (per-part
calculations), and statistics, as the Parts view shows them.

``RowsWriter`` writes rows a layer at a time, onto new sheets past Excel's
limit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from . import derive
from . import partsummary as ps

PART_ID = "part_id"
BUILD_ID = "build_id"
ALIAS = "alias"
DESIGN = "design name"
BOUNDS = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
POINT = ("x", "y")                 # (no .dhxml: the part's position from QuantAM)
ROWS, FIRST, LAST = "Rows", "First layer", "Last layer"
NO_PART = "(no part)"

GENERATED_FILL = "D9D9D9"          # grey: from the build, don't edit
INPUT_FILL = "FFF2CC"              # yellow: yours (fill in, or imported)
SUMMARY_FILL = "DDEBF7"            # blue: worked out from the rows

_METHODS = ("direct", "dbscan", "dhxml")


@dataclass
class PartsTable:
    """The table and how its columns are marked in the workbook."""

    frame: pl.DataFrame
    generated: list = field(default_factory=list)   # from the build files
    inputs: list = field(default_factory=list)      # alias and imports
    summary: list = field(default_factory=list)     # from the rows
    notes: list = field(default_factory=list)       # said to the user
    key: str = PART_ID                              # the part column's name

    def _like(self, frame, **kw) -> PartsTable:
        out = {"generated": list(self.generated), "inputs": list(self.inputs),
               "summary": list(self.summary), "notes": list(self.notes), "key": self.key}
        out.update(kw)
        return PartsTable(frame, **out)

    def with_summary(self, frame: pl.DataFrame) -> PartsTable:
        """This table with ``summary_frame``'s columns (joined on the part;
        a row for rows with no part, last)."""
        key = self.key
        add = [c for c in frame.columns if c != key and c not in self.frame.columns]
        if not add:
            return self
        left = self.frame.with_columns(pl.col(key).cast(pl.String))
        right = frame.select(pl.col(key).cast(pl.String), *add)
        out = left.join(right, on=key, how="left", nulls_equal=False)
        extra = right.filter(~pl.col(key).is_in(left[key].drop_nulls().implode())
                             | pl.col(key).is_null())
        if extra.height:   # (parts in the data the build files don't list, no part)
            out = pl.concat([out, extra], how="diagonal_relaxed")
        return self._like(out, summary=[*self.summary, *add])

    def select(self, columns) -> PartsTable:
        """Only ``columns`` (in the table's order); the part is always kept."""
        keep = [c for c in self.frame.columns if c in set(columns) or c == self.key]
        return self._like(self.frame.select(keep))


# -- which parts, named as the app names them ------------------------------------
def method_of(config: dict | None, saved: dict | None = None) -> str:
    """The build's part assignment: the one chosen for it (saved with its
    DataStore), else config.toml's. "" when none."""
    m = (saved or {}).get("part_method") or (config or {}).get("METHOD") or ""
    m = str(m).lower()
    return m if m in _METHODS else ""


def folder_method(build_root) -> str:
    """``method_of`` for a build folder, read without opening the build."""
    root = Path(build_root)
    cfg = root / "config.toml"
    method, saved = "", {}
    if cfg.is_file():
        try:
            import tomllib

            toml = tomllib.loads(cfg.read_text(encoding="utf-8"))
            method = str((toml.get("assignment") or {}).get("method") or "")
            source = (toml.get("paths") or {}).get("source")
            if source:
                from . import uistate

                cache = root / source / ".cache"
                if cache.is_dir():
                    saved = uistate.load_state(cache)
        except Exception:  # noqa: BLE001 - unreadable: the files decide
            pass
    return method_of({"METHOD": method}, saved)


def saved_columns(build_root) -> tuple[list, list, dict]:
    """A build folder's saved columns, read without opening the build:
    (derivations, removed, renames). Empty when it has none."""
    root = Path(build_root)
    try:
        import tomllib

        toml = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
        source = (toml.get("paths") or {}).get("source")
        from . import uistate

        st = uistate.load_state(root / source / ".cache") if source else {}
    except Exception:  # noqa: BLE001
        return [], [], {}
    return (list(st.get("derivations") or []), list(st.get("removed") or []),
            dict(st.get("renames") or {}))


def _natural(values) -> list[int]:
    from .plotdata import _natural_key

    return sorted(range(len(values)), key=lambda i: _natural_key(values[i]))


def plain_table(*, build_id: str, method: str, dhxml=None, quant=None,
                key: str = PART_ID, derivations=(), removed=()) -> PartsTable:
    """The Parts table without anything from the rows. ``method``: the part
    assignment ("direct", "dbscan", "dhxml" or ""), ``key``: the app's name
    for the part column, ``derivations`` / ``removed``: the build's columns
    (their imports become columns)."""
    from ohpal.core.build import BuildParts, PartResolutionError

    notes: list[str] = []
    build = BuildParts.from_dhxml(dhxml) if dhxml else None
    qp = None
    if quant:
        from ohpal.ampm.parts import QuantAMParts

        qp = QuantAMParts.from_path(quant)
    if build is None and qp is None:
        raise ValueError("No BuildStarted .dhxml and no QuantAM parts CSV: "
                         "nothing to list the parts from.")
    by_dhxml = build is not None and (method == "dhxml" or qp is None)
    if by_dhxml:
        t = build.parts_table()
        ids = t["part_id"].to_list()
        cols = {key: ids, **{b: t[b].to_list() for b in BOUNDS}}
        design = None
    else:
        parent = qp.parent_parts()
        ids = parent["part_id"].cast(pl.String).to_list()
        xs = parent["x_center"].cast(pl.Float64, strict=False).to_list()
        ys = parent["y_center"].cast(pl.Float64, strict=False).to_list()
        cols = {key: ids}
        if build is not None:
            t = build.parts_table()
            index = {pid: i for i, pid in enumerate(t["part_id"].to_list())}
            design, unmatched = [], 0
            for x, y in zip(xs, ys):
                try:
                    design.append(build.part_at(float(x), float(y)))
                except (PartResolutionError, TypeError, ValueError):
                    design.append(None)
                    unmatched += 1
            cols[DESIGN] = design
            for b in BOUNDS:
                col = t[b].to_list()
                cols[b] = [col[index[d]] if d in index else None for d in design]
            if unmatched:
                notes.append(f"{unmatched} part(s) of the parts CSV are in no part of "
                             "the .dhxml: no design name or bounds for them.")
        else:
            cols[POINT[0]], cols[POINT[1]] = xs, ys
            notes.append("No BuildStarted .dhxml: no design names or bounds, the "
                         "parts' positions from the parts CSV instead.")
    frame = pl.DataFrame(cols, strict=False)
    frame = frame.with_columns(pl.lit(None, dtype=pl.String).alias(ALIAS))
    frame = frame.with_columns(pl.lit(str(build_id)).alias(BUILD_ID))
    # The QuantAM process parameters, keyed to these ids.
    params = _parameters(qp, build, by_dhxml, key, notes) if qp is not None else None
    pcols: list[str] = []
    if params is not None and params.height:
        pcols = [c for c in params.columns if c != key]
        frame = frame.join(params, on=key, how="left")
    order = [BUILD_ID, key, ALIAS,
             *([DESIGN] if DESIGN in frame.columns else []),
             *[b for b in BOUNDS if b in frame.columns],
             *[p for p in POINT if p in frame.columns], *pcols]
    frame = frame.select(order)
    frame = frame[_natural(frame[key].to_list())]
    generated = [c for c in order if c != ALIAS]
    table = PartsTable(frame, generated, [ALIAS], [], notes, key)
    return with_imports(table, key, derivations, removed)


def _parameters(qp, build, by_dhxml: bool, key: str, notes: list) -> pl.DataFrame | None:
    from ohpal.ampm.parameters import DEFAULT_PARAMETER_COLUMNS, part_parameters

    try:
        if by_dhxml:
            out = part_parameters(qp, build, columns=DEFAULT_PARAMETER_COLUMNS)
            return out.rename({"part_id": key}) if key != "part_id" else out
        p = qp.volume_parameters_with_speed()
        have = [c for c in DEFAULT_PARAMETER_COLUMNS if c in p.columns]
        return (p.select(pl.col("part_id").cast(pl.String).alias(key), *have)
                .unique(subset=[key], keep="first", maintain_order=True))
    except Exception as exc:  # noqa: BLE001 - a CSV without them: no parameters
        notes.append(f"No process parameters from the parts CSV ({exc}).")
        return None


def with_imports(table: PartsTable, key: str, derivations, removed=()) -> PartsTable:
    """``table`` with each imported column (an Excel or parts CSV import: a
    ``join`` derivation) whose key is the part, or another column already in
    the table: its value for each part. An import named like a column of the
    table (``alias``, a parameter) fills that column instead."""
    removed = set(removed or ())
    frame = table.frame
    inputs = list(table.inputs)
    generated = list(table.generated)
    for d in derivations or ():
        if d.get("kind") != "join" or d.get("name") in removed:
            continue
        name, k = d.get("name"), d.get("key")
        if not name or k not in frame.columns:
            continue
        mapping = d.get("map") or {}
        keys = [None if v is None else derive.norm_key(v) for v in frame[k].to_list()]
        values = [mapping.get(x) if x is not None else None for x in keys]
        if not any(v is not None for v in values):
            continue
        numeric = d.get("dtype", "f64") != "str" and all(
            isinstance(v, (int, float)) for v in values if v is not None)
        series = pl.Series(name, values, dtype=pl.Float64 if numeric else pl.String,
                           strict=False)
        if name in frame.columns:
            frame = frame.with_columns(series)
            if name in generated:
                generated.remove(name)
        else:
            frame = frame.with_columns(series)
        if name not in inputs:
            inputs.append(name)
    return table._like(frame, generated=generated, inputs=inputs)


# -- from the rows ----------------------------------------------------------------
def summary_frame(combined: pl.DataFrame, *, key: str, numeric, text, stats,
                  tainted=(), skip=()) -> pl.DataFrame:
    """Per part, from a ``partsummary.combine``d summary: the columns that
    are one value in every part (not in ``skip``), Rows, First and Last
    layer, and ``stats`` ((column, stat) pairs) as ``Parts view`` headers.
    The rows with no part are a row of their own (its part: ``NO_PART``)."""
    from . import parts_view as pv

    tainted, skip = set(tainted), set(skip)
    out = {key: [NO_PART if g is None else str(g) for g in combined[key].to_list()]}
    constant = [c for c in pv.constant_columns(combined, key, numeric, text)
                if c not in tainted and c not in skip]
    for c in constant:
        if c in numeric:
            out[c] = combined[ps.col(c, "min")].to_list()
        else:
            out[c] = combined[ps.col(c, "mode")].to_list()
    out[ROWS] = combined[ps.ROWS].to_list()
    out[FIRST] = combined[ps.FIRST].to_list()
    out[LAST] = combined[ps.LAST].to_list()
    for c, st in stats:
        if c not in numeric or c in tainted or st not in pv.STAT_LABEL:
            continue
        out[pv.header_of(c, st)] = combined.select(ps.stat(c, st)).to_series().to_list()
    return pl.DataFrame(out, strict=False)


# -- writing ------------------------------------------------------------------------
def write(table: PartsTable, path, *, sheet: str = "Parts") -> Path:
    """The table as a workbook: generated columns grey, yours yellow, the
    summary blue (each header's comment says which)."""
    from ohpal.samples.writer import write_xlsx

    fills, notes = {}, {}
    for c in table.generated:
        fills[c], notes[c] = GENERATED_FILL, "From the build's files."
    for c in table.inputs:
        fills[c], notes[c] = INPUT_FILL, "Yours: fill in, or imported into the app."
    for c in table.summary:
        fills[c], notes[c] = SUMMARY_FILL, "Worked out from every row of the part."
    cols = table.frame.columns
    fills = {c: v for c, v in fills.items() if c in cols}
    notes = {c: v for c, v in notes.items() if c in cols}
    frame = table.frame.with_columns(
        pl.col(c).cast(pl.String) for c, t in table.frame.schema.items()
        if not (t.is_numeric() or t in (pl.String, pl.Boolean, pl.Null)))
    return write_xlsx(frame, Path(path), sheet_name=safe_sheet(sheet),
                      column_fills=fills, column_notes=notes)


def safe_sheet(name: str) -> str:
    """A sheet name Excel takes: no ``[]:*?/\\``, at most 31 characters."""
    return (re.sub(r"[\[\]:*?/\\]", "_", str(name)).strip() or "Sheet")[:31]


class RowsWriter:
    """Rows into a workbook, a frame at a time, in constant memory: a new
    sheet (``Rows``, ``Rows (2)``, ...) each time one is full."""

    def __init__(self, path, columns, *, sheet: str = "Rows", limit: int | None = None) -> None:
        from openpyxl import Workbook

        from . import export

        self.path = Path(path)
        self.columns = list(columns)
        self.limit = int(limit or export.EXCEL_MAX_ROWS)
        self.base = safe_sheet(sheet)
        self._wb = Workbook(write_only=True)
        self._ws = None
        self._n = 0            # rows on the current sheet
        self.rows = 0
        self.sheets = 0

    def _new_sheet(self) -> None:
        self.sheets += 1
        name = self.base if self.sheets == 1 else safe_sheet(f"{self.base} ({self.sheets})")
        self._ws = self._wb.create_sheet(name)
        self._ws.append(self.columns)
        self._n = 0

    def add(self, frame: pl.DataFrame) -> None:
        from .export import _cell

        have = [c for c in self.columns if c in frame.columns]
        frame = frame.select(have) if have != frame.columns else frame
        missing = [c for c in self.columns if c not in frame.columns]
        if missing:
            frame = frame.with_columns(pl.lit(None).alias(c) for c in missing)
            frame = frame.select(self.columns)
        for row in frame.iter_rows():
            if self._ws is None or self._n >= self.limit:
                self._new_sheet()
            self._ws.append([_cell(v) for v in row])
            self._n += 1
            self.rows += 1

    def close(self) -> Path:
        if self._ws is None:
            self._new_sheet()   # (no rows: the header alone)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._wb.save(str(self.path))
        return self.path
