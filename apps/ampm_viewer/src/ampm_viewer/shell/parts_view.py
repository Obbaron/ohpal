"""The Data tab's Parts view: one row per part, from every row of the build.

Each part's row shows, left to right: the part; the columns that are one
value per part (imports, parts CSV parameters, a stacked build's step); its
checks (rows, first and last layer); the chosen statistics (``Meltpool ·
mean``); then the text columns that vary within parts, as their most common
value (``Meander (92%) +1``, tinted). Rows with no part (and DBSCAN's
"noise") are a row of their own, pinned last, so the totals add up.

The numbers come from every row the grid's shaping and filters keep, read a
layer at a time (``controller.start_summary``, kept per column in the
build's ``parts`` cache): never from a sample, never a mean of means. The
statistic columns are display only: formulas, filters and plots read the
rows.

``build_table`` (no Qt) makes the table; ``PartsModel`` / ``PartsView`` show
it; ``PartsFeed`` runs the summary jobs for the window and keeps the view's
settings (``parts_view.json`` in the build's cache folder).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
from PyQt6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import partsummary as ps

STATE_FILE = "parts_view.json"
SEP = " · "
STAT_LABEL = {"n": "n", "mean": "mean", "sd": "SD", "cov": "CoV %", "min": "min",
              "max": "max", "sum": "sum"}
STAT_TIP = {"n": "values (finite, not empty)", "mean": "mean", "sd": "standard deviation",
            "cov": "coefficient of variation (SD / mean, %)", "min": "smallest value",
            "max": "largest value", "sum": "sum"}
# How a statistic is offered (menus, the Add statistic dialog).
STAT_CHOICE = {"n": "n (values counted)", "mean": "Mean", "sd": "SD (standard deviation)",
               "cov": "CoV % (SD / mean)", "min": "Min", "max": "Max", "sum": "Sum"}
NO_PART = "(no part)"
NOISE = "noise"
ROWS, FIRST, LAST = "Rows", "First layer", "Last layer"
# Positions: their extents are offered (hidden), not their mean.
POSITION = ("Demand X", "Demand Y", "Z")
# Source columns the default statistics leave out (times, the layer, those the
# row grid hides by default).
NOT_DEFAULT = {"Start time", "Duration", "Demand focus", "layer", "LaserVIEW (mean)",
               *POSITION}
_TINT = QColor(240, 160, 40, 46)


def header_of(column: str, stat: str) -> str:
    return f"{column}{SEP}{STAT_LABEL.get(stat, stat)}"


def is_pinned(value) -> bool:
    """A group shown last whatever the order: no part, DBSCAN noise."""
    return value is None or str(value) == NOISE


def _natural_key(value) -> tuple:
    from .plotdata import _natural_key as nk

    return nk(value)


def _num(value, sigfigs: int = 4) -> str:
    if value is None:
        return ""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(v):
        return "NaN"
    if v.is_integer() and abs(v) < 1e15:
        return f"{int(v):,}" if abs(v) >= 10_000 else str(int(v))
    if 10 ** sigfigs <= abs(v) < 1e15:   # (13,587, not 1.359e+04)
        return f"{round(v):,}"
    return f"{v:.{sigfigs}g}"


def kind_of(dtype) -> str | None:
    """"num", "txt", or None (a column the view leaves out: times, lists)."""
    if dtype is None:
        return None
    if dtype == pl.Null:
        return "num"
    try:
        if dtype.is_numeric():
            return "num"
    except AttributeError:
        return None
    if dtype in (pl.String, pl.Boolean) or isinstance(dtype, (pl.Categorical, pl.Enum)):
        return "txt"
    return None


def request(schema: dict, key: str, layer: str) -> tuple[list[str], list[str]]:
    """The numeric and text columns of the grid (``schema``: name -> dtype,
    in grid order) a Parts view summarises: all of them but the part and the
    layer."""
    numeric, text = [], []
    for name, dtype in schema.items():
        if name in (key, layer):
            continue
        kind = kind_of(dtype)
        if kind == "num":
            numeric.append(name)
        elif kind == "txt":
            text.append(name)
    return numeric, text


def constant_columns(combined: pl.DataFrame, key: str, numeric, text) -> list[str]:
    """Columns that are one value in every part (unassigned rows aside) and
    have a value in at least one."""
    assigned = combined.filter(~pl.col(key).cast(pl.String).fill_null(NOISE).eq(NOISE)) \
        if key in combined.columns else combined
    if not assigned.height:
        return []
    out = []
    for c in numeric:
        if ps.col(c, "n") not in assigned.columns:
            continue
        row = assigned.select(ps.varies(c, numeric=True).any().alias("v"),
                              (pl.col(ps.col(c, "n")) > 0).any().alias("some")).row(0)
        if not row[0] and row[1]:
            out.append(c)
    for c in text:
        if ps.col(c, "distinct") not in assigned.columns:
            continue
        row = assigned.select(ps.varies(c, numeric=False).any().alias("v"),
                              (pl.col(ps.col(c, "count")) > 0).any().alias("some")).row(0)
        if not row[0] and row[1]:
            out.append(c)
    return out


def default_stats(numeric, constant, renames: dict | None = None) -> list[tuple[str, str]]:
    """The mean of each signal; the positions' extents (min, max)."""
    renames = renames or {}
    shown = {renames.get(c, c): c for c in NOT_DEFAULT}
    out = [(c, "mean") for c in numeric
           if c not in constant and c not in shown]
    for src in POSITION:
        name = renames.get(src, src)
        if name in numeric:
            out += [(name, "min"), (name, "max")]
    return out


def default_hidden(stats, constant, renames: dict | None = None) -> set[str]:
    """Shown on demand: the positions' extents, and the columns the row grid
    hides by default."""
    renames = renames or {}
    pos = {renames.get(c, c) for c in POSITION}
    quiet = {renames.get(c, c) for c in NOT_DEFAULT - set(POSITION)}
    out = {header_of(c, s) for c, s in stats if c in pos and s in ("min", "max")}
    return out | {c for c in constant if c in quiet}


@dataclass
class PCol:
    """One column of the Parts table."""

    header: str
    kind: str              # key / ident / rows / first / last / stat / text
    column: str = ""       # the row column it is made from
    stat: str = ""
    display: list = field(default_factory=list)
    sort: list = field(default_factory=list)
    tip: list | None = None
    tint: list | None = None
    numeric: bool = False
    about: str = ""        # the header's tooltip


@dataclass
class PartsTable:
    cols: list
    groups: list           # each row's part (None: no part)
    pinned: list

    @property
    def rows(self) -> int:
        return len(self.groups)

    def column(self, header: str) -> PCol | None:
        return next((c for c in self.cols if c.header == header), None)


def _varying_text(c: str, mode, share, distinct, count) -> tuple[str, str]:
    """A text column's cell for a part whose values differ."""
    pct = f"{share * 100:.0f}%" if share is not None else ""
    more = distinct - 1
    tip = (f"{c}: {distinct} values in this part; the most common, {mode!s}, "
           f"in {pct} of its {count:,} rows")
    return f"{mode} ({pct}) +{more}", tip


def build_table(combined: pl.DataFrame, *, key: str, numeric, text, stats,
                tainted=(), layer: str = "layer") -> PartsTable:
    """The Parts table of a ``partsummary.combine``d summary: one row per
    part in its order (natural, no part last)."""
    tainted = set(tainted)
    groups = combined[key].to_list() if key in combined.columns else [None] * combined.height
    order = sorted(range(len(groups)), key=lambda i: is_pinned(groups[i]))  # (stable)
    combined = combined[order] if order != list(range(len(groups))) else combined
    groups = [groups[i] for i in order]
    pinned = [is_pinned(g) for g in groups]
    n = len(groups)
    cols: list[PCol] = [PCol(
        key, "key", key,
        display=[NO_PART if g is None else str(g) for g in groups],
        sort=[_natural_key(g) for g in groups],
        about="The part. Rows with no part are counted in the last row.")]
    constant = [c for c in constant_columns(combined, key, numeric, text) if c not in tainted]
    for c in constant:
        if c in numeric:
            lo = combined[ps.col(c, "min")].to_list()
            hi = combined[ps.col(c, "max")].to_list()
            vary = combined.select(ps.varies(c, numeric=True)).to_series().to_list()
            disp, tip, tint = [], [], []
            for a, b, v in zip(lo, hi, vary):
                if v:
                    disp.append("varies")
                    tip.append(f"{c}: from {_num(a)} to {_num(b)} in these rows")
                else:
                    disp.append(_num(a, 6))
                    tip.append(None)
                tint.append(bool(v))
            cols.append(PCol(c, "ident", c, display=disp, sort=lo, tip=tip, tint=tint,
                             numeric=True, about=f"{c}: one value per part"))
        else:
            cols.append(_text_col(combined, c, "ident", f"{c}: one value per part"))
    rows = combined[ps.ROWS].to_list()
    cols.append(PCol(ROWS, "rows", display=[_num(r) for r in rows], sort=rows, numeric=True,
                     about="Rows of the part kept by the filters, in these layers"))
    for name, kind, src in ((FIRST, "first", ps.FIRST), (LAST, "last", ps.LAST)):
        vals = combined[src].to_list()
        cols.append(PCol(name, kind, display=["" if v is None else str(v) for v in vals],
                         sort=vals, numeric=True,
                         about=f"The part's {kind} layer with rows"))
    seen = set()
    for c, st in stats:
        h = header_of(c, st)
        if h in seen or c not in numeric or st not in STAT_LABEL:
            continue
        seen.add(h)
        about = (f"{STAT_TIP[st].capitalize()} of {c} over every row of the part "
                 "(finite values). Display only: formulas, filters and plots read "
                 "the rows.")
        if c in tainted:
            cols.append(PCol(h, "stat", c, st, display=[""] * n, sort=[None] * n,
                             tip=[f"{c} needs every row at once: not shown"] * n,
                             numeric=True, about=about))
            continue
        vals = combined.select(ps.stat(c, st)).to_series().to_list()
        sig = 0 if st == "n" else 4
        cols.append(PCol(h, "stat", c, st,
                         display=[_num(v) if sig == 0 else _num(v, sig) for v in vals],
                         sort=vals, numeric=True, about=about))
    for c in text:
        if c in constant or c in tainted or ps.col(c, "mode") not in combined.columns:
            continue
        cols.append(_text_col(combined, c, "text",
                              f"{c}: the most common value in each part (share of its "
                              "rows) and how many other values it has"))
    for col_ in cols:   # (rows: n long)
        assert len(col_.display) == n
    return PartsTable(cols, groups, pinned)


def _text_col(combined, c, kind, about) -> PCol:
    modes = combined[ps.col(c, "mode")].to_list()
    shares = combined[ps.col(c, "share")].to_list()
    distinct = combined[ps.col(c, "distinct")].to_list()
    counts = combined[ps.col(c, "count")].to_list()
    disp, tip, tint, sort = [], [], [], []
    for m, s, d, k in zip(modes, shares, distinct, counts):
        if d and d > 1:
            text_, t = _varying_text(c, m, s, int(d), int(k))
            disp.append(text_)
            tip.append(t)
            tint.append(True)
        else:
            disp.append("" if m is None else str(m))
            tip.append(None)
            tint.append(False)
        sort.append(_natural_key(m) if m is not None else None)
    return PCol(c, kind, c, display=disp, sort=sort, tip=tip, tint=tint, about=about)


# -- Qt: the model, the sort, the view --------------------------------------
SORT_ROLE = Qt.ItemDataRole.UserRole
PINNED_ROLE = Qt.ItemDataRole.UserRole + 1


class PartsModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.table: PartsTable | None = None

    def set_table(self, table: PartsTable | None) -> None:
        self.beginResetModel()
        self.table = table
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() or self.table is None else self.table.rows

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() or self.table is None else len(self.table.cols)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.table is None:
            return None
        r, c = index.row(), index.column()
        col = self.table.cols[c]
        if role == Qt.ItemDataRole.DisplayRole:
            return col.display[r]
        if role == Qt.ItemDataRole.ToolTipRole:
            return col.tip[r] if col.tip else None
        if role == Qt.ItemDataRole.BackgroundRole:
            return _TINT if col.tint and col.tint[r] else None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col.numeric:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return None
        if role == Qt.ItemDataRole.FontRole and self.table.pinned[r]:
            f = QFont()
            f.setItalic(True)
            return f
        if role == SORT_ROLE:
            return col.sort[r]
        if role == PINNED_ROLE:
            return self.table.pinned[r]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if self.table is None or orientation != Qt.Orientation.Horizontal:
            return None
        if not 0 <= section < len(self.table.cols):
            return None
        col = self.table.cols[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return col.header
        if role == Qt.ItemDataRole.ToolTipRole:
            return col.about or None
        return None


class PartsSort(QSortFilterProxyModel):
    """Sorts by each column's sort value; empty values, then the pinned rows
    (no part), always last whichever way."""

    def lessThan(self, left, right) -> bool:
        src = self.sourceModel()
        desc = self.sortOrder() == Qt.SortOrder.DescendingOrder
        pl_, pr = src.data(left, PINNED_ROLE), src.data(right, PINNED_ROLE)
        if pl_ != pr:
            return bool(pr) != desc   # the pinned one is "greater" (last)
        a, b = src.data(left, SORT_ROLE), src.data(right, SORT_ROLE)
        if a is None or b is None:
            if a is None and b is None:
                return left.row() < right.row()
            return (a is not None) != desc
        try:
            if a == b:
                return left.row() < right.row()
            return a < b
        except TypeError:
            return str(a) < str(b)


class PartsView(QWidget):
    """The Parts table with its status line (progress, notes, Cancel)."""

    stateChanged = pyqtSignal()           # hidden / widths / sort: to be kept
    statsChanged = pyqtSignal()           # the statistics changed: redraw
    actionRequested = pyqtSignal(str)     # the status button: its text
    addStatisticRequested = pyqtSignal(str)  # the column to start from ("" any)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._bar = QFrame()
        self._bar.setObjectName("PartsStatus")
        h = QHBoxLayout(self._bar)
        h.setContentsMargins(10, 4, 10, 4)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self._status, 1)
        self._button = QPushButton("")
        self._button.setVisible(False)
        self._button.clicked.connect(lambda: self.actionRequested.emit(self._button.text()))
        h.addWidget(self._button)
        lay.addWidget(self._bar)

        self.model = PartsModel(self)
        self.proxy = PartsSort(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(False)
        header.setSortIndicatorShown(True)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._header_menu)
        header.sectionResized.connect(self._on_resized)
        header.sortIndicatorChanged.connect(self._on_sorted)
        lay.addWidget(self.table, 1)
        self._empty = QLabel("")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setWordWrap(True)
        self._empty.setVisible(False)
        lay.addWidget(self._empty, 1)

        # The settings kept per build (see PartsFeed.state).
        self.stats: list | None = None     # [(column, stat)]; None: the defaults
        self.hidden: set[str] = set()      # headers hidden by the user
        self.shown: set[str] = set()       # default-hidden headers shown
        self.widths: dict[str, int] = {}
        self.sort: tuple[str, int] | None = None   # (header, Qt order)
        # The numeric columns there were when the statistics were last
        # chosen: a column new since then gets its mean.
        self.known: set[str] | None = None
        self._defaults_hidden: set[str] = set()
        self._numeric: list[str] = []
        self._applying = False
        self.proxy.sort(-1)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

    # -- content ------------------------------------------------------------
    def set_status(self, text: str, action: str | None = None) -> None:
        self._status.setText(text)
        self._button.setText(action or "")
        self._button.setVisible(bool(action))
        self._bar.setVisible(bool(text or action))

    def status_text(self) -> str:
        return self._status.text()

    def show_message(self, text: str, action: str | None = None) -> None:
        """No table: ``text`` in its place (no parts, nothing read yet)."""
        self.model.set_table(None)
        self.table.setVisible(False)
        self._empty.setText(text)
        self._empty.setVisible(True)
        self.set_status("", action)

    def set_table(self, table: PartsTable, *, numeric=(), default_hidden=()) -> None:
        self._applying = True
        try:
            self._numeric = list(numeric)
            self._defaults_hidden = set(default_hidden)
            self.model.set_table(table)
            self.table.setVisible(True)
            self._empty.setVisible(False)
            self._apply_layout()
        finally:
            self._applying = False

    @property
    def current(self) -> PartsTable | None:
        return self.model.table

    def headers(self) -> list[str]:
        t = self.model.table
        return [c.header for c in t.cols] if t is not None else []

    def is_hidden(self, header: str) -> bool:
        if header in self.hidden:
            return True
        return header in self._defaults_hidden and header not in self.shown

    def set_visible(self, header: str, visible: bool) -> None:
        if visible:
            self.hidden.discard(header)
            if header in self._defaults_hidden:
                self.shown.add(header)
        else:
            self.shown.discard(header)
            self.hidden.add(header)
        t = self.model.table
        if t is not None:
            for i, c in enumerate(t.cols):
                if c.header == header:
                    self.table.setColumnHidden(i, not visible)
        self.stateChanged.emit()

    def _apply_layout(self) -> None:
        t = self.model.table
        if t is None:
            return
        header = self.table.horizontalHeader()
        fm = self.table.fontMetrics()
        for i, c in enumerate(t.cols):
            self.table.setColumnHidden(i, self.is_hidden(c.header) and c.kind != "key")
            w = self.widths.get(c.header)
            if not w:
                longest = max([fm.horizontalAdvance(c.header) + 34,
                               *[fm.horizontalAdvance(v) + 18 for v in c.display[:400]]])
                w = max(60, min(260, longest))
            header.resizeSection(i, int(w))
        if self.sort is not None and self.sort[0] in self.headers():
            i = self.headers().index(self.sort[0])
            order = Qt.SortOrder(self.sort[1])
            header.setSortIndicator(i, order)
            self.proxy.sort(i, order)
        else:
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
            self.proxy.sort(-1)

    def _on_resized(self, logical: int, _old: int, new: int) -> None:
        if self._applying or new <= 0:
            return
        heads = self.headers()
        if 0 <= logical < len(heads):
            self.widths[heads[logical]] = int(new)
            self.stateChanged.emit()

    def _on_sorted(self, logical: int, order) -> None:
        if self._applying:
            return
        heads = self.headers()
        self.sort = ((heads[logical], int(order.value)) if 0 <= logical < len(heads)
                     else None)
        self.stateChanged.emit()

    def natural_order(self) -> None:
        self.sort = None
        self._applying = True
        try:
            self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
            self.proxy.sort(-1)
            self.proxy.invalidate()
        finally:
            self._applying = False
        self.stateChanged.emit()

    def visible_order(self) -> list[int]:
        """The table's rows (source row numbers) as shown."""
        return [self.proxy.mapToSource(self.proxy.index(r, 0)).row()
                for r in range(self.proxy.rowCount())]

    # -- statistics -------------------------------------------------------------
    def set_stats(self, stats: list) -> None:
        self.stats = [tuple(s) for s in stats]
        self.statsChanged.emit()
        self.stateChanged.emit()

    def current_stats(self) -> list:
        t = self.model.table
        if self.stats is not None:
            return list(self.stats)
        return [(c.column, c.stat) for c in t.cols if c.kind == "stat"] if t else []

    def _header_menu(self, pos) -> None:
        t = self.model.table
        if t is None:
            return
        header = self.table.horizontalHeader()
        logical = header.logicalIndexAt(pos)
        menu = self._menu_for(logical)
        menu.exec(header.mapToGlobal(pos))

    def _menu_for(self, logical: int) -> QMenu:
        """The header menu of column ``logical`` (-1: none)."""
        t = self.model.table
        menu = QMenu(self)
        col = t.cols[logical] if t is not None and 0 <= logical < len(t.cols) else None
        if col is not None and col.kind != "key":
            menu.addAction("Hide column").triggered.connect(
                lambda _=False, h=col.header: self.set_visible(h, False))
        if col is not None and col.kind == "stat":
            change = menu.addMenu("Statistic")
            for st in STAT_LABEL:
                a = change.addAction(STAT_CHOICE[st])
                a.setCheckable(True)
                a.setChecked(st == col.stat)
                a.triggered.connect(lambda _=False, c=col, s=st: self._change_stat(c, s))
            menu.addAction(f"Add another statistic of {col.column}…").triggered.connect(
                lambda _=False, c=col.column: self.addStatisticRequested.emit(c))
            menu.addAction("Remove statistic").triggered.connect(
                lambda _=False, c=col: self._remove_stat(c))
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction("Add statistic…").triggered.connect(
            lambda: self.addStatisticRequested.emit(""))
        if self.sort is not None:
            menu.addAction("Back to parts order").triggered.connect(self.natural_order)
        return menu

    def _change_stat(self, col: PCol, stat: str) -> None:
        stats = self.current_stats()
        new = (col.column, stat)
        out = []
        for s in stats:
            if tuple(s) == (col.column, col.stat):
                if new not in out:
                    out.append(new)
            elif tuple(s) != new:
                out.append(tuple(s))
        old_h, new_h = col.header, header_of(col.column, stat)
        if old_h in self.widths:
            self.widths[new_h] = self.widths.pop(old_h)
        self.set_stats(out)

    def _remove_stat(self, col: PCol) -> None:
        self.set_stats([s for s in self.current_stats()
                        if tuple(s) != (col.column, col.stat)])

    def add_stats(self, pairs) -> None:
        stats = self.current_stats()
        for p in pairs:
            p = tuple(p)
            if p not in stats:
                stats.append(p)
            self.hidden.discard(header_of(*p))
            if header_of(*p) in self._defaults_hidden:
                self.shown.add(header_of(*p))
        self.set_stats(stats)

    def rename_column(self, old: str, new: str) -> None:
        """A row column was renamed: its statistics and settings follow."""
        def head(h: str) -> str:
            if h == old:
                return new
            if h.startswith(old + SEP):
                return new + h[len(old):]
            return h
        if self.stats is not None:
            self.stats = [(new if c == old else c, s) for c, s in self.stats]
        if self.known is not None:
            self.known = {new if c == old else c for c in self.known}
        self.hidden = {head(h) for h in self.hidden}
        self.shown = {head(h) for h in self.shown}
        self.widths = {head(h): w for h, w in self.widths.items()}
        if self.sort is not None:
            self.sort = (head(self.sort[0]), self.sort[1])

    # -- kept per build -----------------------------------------------------------
    def state(self) -> dict:
        return {"stats": [list(s) for s in self.stats] if self.stats is not None else None,
                "known": sorted(self.known) if self.known is not None else None,
                "hidden": sorted(self.hidden), "shown": sorted(self.shown),
                "widths": dict(self.widths),
                "sort": list(self.sort) if self.sort is not None else None}

    def set_state(self, state: dict | None) -> None:
        state = state or {}
        stats = state.get("stats")
        self.stats = [tuple(s) for s in stats] if isinstance(stats, list) else None
        known = state.get("known")
        self.known = set(known) if isinstance(known, list) else None
        self.hidden = set(state.get("hidden") or ())
        self.shown = set(state.get("shown") or ())
        self.widths = {str(k): int(v) for k, v in (state.get("widths") or {}).items()}
        sort = state.get("sort")
        self.sort = (str(sort[0]), int(sort[1])) if sort else None


class AddStatisticDialog(QDialog):
    """A column and the statistics of it to add (several at once)."""

    def __init__(self, columns, start: str = "", have=(), parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add statistic")
        self._have = {tuple(h) for h in have}
        form = QFormLayout(self)
        self.column = QComboBox()
        self.column.addItems(list(columns))
        if start in columns:
            self.column.setCurrentText(start)
        form.addRow("Column", self.column)
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        self.checks: dict[str, QCheckBox] = {}
        for st in STAT_LABEL:
            cb = QCheckBox(STAT_CHOICE[st])
            v.addWidget(cb)
            self.checks[st] = cb
        form.addRow("Statistics", box)
        note = QLabel("Over every row of each part the filters keep, in the "
                      "layers shown. For display: formulas, filters and plots "
                      "read the rows.")
        note.setWordWrap(True)
        note.setProperty("class", "Muted")
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.column.currentTextChanged.connect(self._sync)
        for cb in self.checks.values():
            cb.toggled.connect(lambda _=False: self._sync_ok())
        self._sync(self.column.currentText(), first=True)

    def _sync(self, column: str, first: bool = False) -> None:
        """The statistics ``column`` already has: ticked, greyed. The ones
        chosen stay chosen (the mean to start with)."""
        wanted = ({"mean"} if first else
                  {st for st, cb in self.checks.items() if cb.isChecked() and cb.isEnabled()}
                  or {"mean"})
        for st, cb in self.checks.items():
            had = (column, st) in self._have
            cb.blockSignals(True)
            cb.setEnabled(not had)
            cb.setChecked(had or st in wanted)
            cb.setToolTip("Already shown" if had else "")
            cb.blockSignals(False)
        self._sync_ok()

    def _sync_ok(self) -> None:
        self._ok.setEnabled(bool(self.pairs()))

    def pairs(self) -> list[tuple[str, str]]:
        c = self.column.currentText()
        return [(c, st) for st, cb in self.checks.items()
                if cb.isChecked() and cb.isEnabled()]


# -- kept per build -----------------------------------------------------------------
def load_state(cache_dir) -> dict:
    try:
        return json.loads((Path(cache_dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


def save_state(cache_dir, state: dict) -> None:
    try:
        (Path(cache_dir) / STATE_FILE).write_text(json.dumps(state, indent=1),
                                                  encoding="utf-8")
    except (OSError, TypeError):
        pass


def clear_state(cache_dir) -> None:
    try:
        (Path(cache_dir) / STATE_FILE).unlink(missing_ok=True)
    except OSError:
        pass


# -- the window's side: the summary jobs ---------------------------------------------
class PartsFeed(QObject):
    """Keeps a ``PartsView`` filled for the window: a summary job when what
    it reads changed (the shaping, the filters, the part assignment, the
    columns, the layers), a redraw when only the statistics did. Works only
    while the view is shown; otherwise it notes it's out of date."""

    def __init__(self, window, view: PartsView) -> None:
        super().__init__(view)
        self.w = window
        self.view = view
        self.range: tuple[int, int] | None = None   # (from, to); None: every layer
        self._job = None
        self._sig = None          # what the job (running or done) reads
        self._result = None
        self._combined = None
        self._req = None
        self._stale = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._refresh_now)
        view.actionRequested.connect(self._on_action)
        view.statsChanged.connect(self.redraw)

    # -- what to read -------------------------------------------------------
    def _schema(self) -> dict:
        res = self.w.session.result
        if res is None or res.df is None:
            return {}
        return dict(res.df.schema)

    def request(self) -> dict | None:
        c = self.w.controller
        if not c.has_part_assignment():
            return None
        key = c.part_id_display()
        schema = self._schema()
        if key not in schema:
            return None
        layer = self.w.session.renames.get("layer", "layer")
        numeric, text = request(schema, key, layer)
        return {"keys": (key,), "numeric": numeric, "text": text, "layers": self.range}

    def _signature(self, req: dict):
        from . import partcache

        c = self.w.controller
        store = self.w.session.store
        st = c._shape_state()
        mask = st["mask"]
        try:
            built = len(store.cached_layers())
        except Exception:  # noqa: BLE001
            built = None
        return (id(store), built, json.dumps(
            {"req": req, "derivations": st["derivations"], "removed": st["removed"],
             "renames": st["renames"], "excluded": st["excluded"],
             "correction": st["correction"], "filters": list(c.filters()),
             "parts": partcache.parts_fingerprint(store) if store is not None else None},
            sort_keys=True, default=str), id(mask) if mask is not None else None)

    # -- refreshing -----------------------------------------------------------
    def visible(self) -> bool:
        return self.view.isVisible()

    def refresh(self, *, force: bool = False) -> None:
        """Bring the view up to date (soon: several changes in a row make one
        job). Not shown: done when it is."""
        self._force = getattr(self, "_force", False) or force
        if not self.visible():
            self._stale = True
            return
        self._timer.start()

    def shown(self) -> None:
        """The view was just shown."""
        if self._stale or self._result is None:
            self.refresh()

    def _refresh_now(self) -> None:
        force, self._force = getattr(self, "_force", False), False
        if not self.visible():
            self._stale = True
            return
        if self.w.controller.building():
            # (layer files half written: read them once the build is done)
            self.cancel()
            self._stale, self._sig = True, None
            self.view.set_status("Waiting for the DataStore build to finish…")
            return
        self._stale = False
        req = self.request()
        if req is None:
            self.cancel()
            self._sig = self._result = self._combined = None
            self.view.show_message(
                "No parts: the Parts view needs a part assignment.\n"
                "Choose one in File ▸ DataStore ▸ Part assignment, then build.")
            return
        sig = self._signature(req)
        if sig == self._sig and not force:
            return
        self.start(req, sig)

    def start(self, req: dict, sig) -> None:
        self.cancel()
        self._sig, self._req = sig, req
        span = self.span_text()
        self.view.set_status(f"Reading every row of {span}…", "Cancel")
        if self._result is None:
            self.view.show_message(f"Reading every row of {span}…", "Cancel")
            self.view.set_status(f"Reading every row of {span}…", "Cancel")
        job = self.w.controller.start_summary(
            req["keys"], req["numeric"], req["text"], layers=req["layers"],
            on_done=lambda r, s=sig: self._done(r, s),
            on_error=lambda m, s=sig: self._failed(m, s),
            on_progress=lambda d, t, s=sig: self._progress(d, t, s))
        if isinstance(job, str):
            self._job = None
            self.view.set_status(job, "Try again")
            return
        self._job = job

    def cancel(self) -> None:
        job, self._job = self._job, None
        if job is not None and not job.finished:
            job.cancel()

    def running(self) -> bool:
        return self._job is not None and not self._job.finished

    def span_text(self) -> str:
        if self.range is None:
            return "the build"
        lo, hi = self.range
        return f"layer {lo}" if lo == hi else f"layers {lo} to {hi}"

    def _progress(self, done: int, total: int, sig) -> None:
        if sig != self._sig or not total:
            return
        text = f"Reading every row of {self.span_text()}… {100 * done // total}%"
        self.view.set_status(text, "Cancel")
        if self._result is None:
            self.view.show_message(text, "Cancel")
            self.view.set_status(text, "Cancel")

    def _done(self, result, sig) -> None:
        if sig != self._sig:
            return
        self._job = None
        if result is None:
            msg = "Stopped before every row was read: nothing shown from part of the data."
            if self._result is None:
                self.view.show_message(msg, "Read again")
            self.view.set_status(msg + (" (the table is from before)" if self._result
                                        is not None else ""), "Read again")
            self._sig = None
            return
        self._result = result
        self._combined = ps.combine(result.summary)
        self.redraw()

    def _failed(self, message: str, sig) -> None:
        if sig != self._sig:
            return
        self._job = None
        self._sig = None
        line = message.strip().splitlines()[-1] if message.strip() else "failed"
        self.view.set_status(f"Could not read the parts: {line}", "Try again")
        if hasattr(self.w, "log_bus"):
            self.w.log_bus.log_line(message)

    def _on_action(self, text: str) -> None:
        if text == "Cancel":
            self.cancel()
            self._done(None, self._sig)
        else:
            self._sig = None
            self.refresh(force=True)

    # -- drawing ---------------------------------------------------------------
    def numeric(self) -> list[str]:
        r = self._result
        return list(r.summary.numeric) if r is not None else []

    def redraw(self) -> None:
        r, combined, req = self._result, self._combined, self._req
        if r is None or combined is None or req is None:
            return
        key = req["keys"][0]
        numeric, text = list(r.summary.numeric), list(r.summary.text)
        tainted = set(getattr(r.plan, "tainted", ()) or ())
        constant = constant_columns(combined, key, numeric, text)
        renames = self.w.session.renames
        view = self.view
        if view.stats is not None and view.known is not None:
            # A column made since the statistics were chosen: its mean too.
            fresh = [c for c in default_stats(numeric, constant, renames)
                     if c[1] == "mean" and c[0] not in view.known and c not in view.stats]
            if fresh:
                view.stats = [*view.stats, *fresh]
        view.known = set(numeric)
        stats = (view.stats if view.stats is not None
                 else default_stats(numeric, constant, renames))
        table = build_table(combined, key=key, numeric=numeric, text=text, stats=stats,
                            tainted=tainted)
        self.view.set_table(table, numeric=[c for c in numeric if c not in constant],
                            default_hidden=default_hidden(stats, constant, renames))
        self.view.set_status(self.summary_line(table, r), None)
        if hasattr(self.w, "_parts_drawn"):
            self.w._parts_drawn()

    def summary_line(self, table: PartsTable, result) -> str:
        parts = sum(1 for p in table.pinned if not p)
        rows = int(result.summary.num[ps.ROWS].sum() or 0) if result.summary.num.height else 0
        lays = result.layers
        where = (f"layers {min(lays)} to {max(lays)}" if lays else "no layers")
        bits = [f"{parts:,} part{'s' if parts != 1 else ''}, {rows:,} rows, {where}"]
        if any(table.pinned):
            i = table.pinned.index(True)
            col = table.column(ROWS)
            bits.append(f"{col.display[i]} rows without a part (last row)")
        for note in (result.plan.describe() if hasattr(result.plan, "describe") else []):
            if " in the filters " in note:
                bits.append(f"{note}: it was worked out within each layer instead, so "
                            "these numbers are not exact")
            else:
                bits.append(f"{note}: not shown")
        if result.unbuilt:
            n = len(result.unbuilt)
            bits.append(f"{n} layer{'s' if n != 1 else ''} not built yet left out")
        return "; ".join(bits) + "."

    def numeric_columns(self) -> list[str]:
        """Columns a statistic can be added for."""
        r = self._result
        if r is None:
            return []
        tainted = set(getattr(r.plan, "tainted", ()) or ())
        return [c for c in r.summary.numeric if c not in tainted]

    # -- the view's settings -----------------------------------------------------------
    def state(self) -> dict:
        return {**self.view.state(), "range": list(self.range) if self.range else None}

    def set_state(self, state: dict | None) -> None:
        state = state or {}
        self.view.set_state(state)
        rng = state.get("range")
        self.range = (int(rng[0]), int(rng[1])) if rng else None

    def forget(self) -> None:
        """A new build: no job, no table."""
        self.cancel()
        self._sig = self._result = self._combined = self._req = None
        self._stale = True
        self.range = None
        self.view.set_state(None)
        self.view.model.set_table(None)
