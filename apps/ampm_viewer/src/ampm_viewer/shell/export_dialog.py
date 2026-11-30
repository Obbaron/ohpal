"""Export to Excel: the one way to get a workbook out of the app.

Two things to export:

* **Parts table**: one row per part, named as the app names its parts, with
  the build's own columns about each part (``partstable``): the workbook to
  fill in and bring back with Columns ▸ Add ▸ Excel. **Include summary
  columns** adds what the rows say (rows, first and last layer, the Parts
  view's statistics), over the chosen layers and filters.
* **Rows**: the measured points, the columns chosen, over a layer, a range or
  the whole build (past Excel's limit, onto more sheets).

The dialog only collects the choice (``result_values``); the window runs it.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .card import DraggableCard
from .toolbars import LayerSpinBox

# Mirror of derive_dialog._PRIMARY_QSS: accent primary button via palette roles.
_PRIMARY_QSS = (
    "QPushButton { background: palette(highlight); color: palette(highlighted-text);"
    " border: none; padding: 6px 20px; border-radius: 6px; font-weight: 600; }"
    "QPushButton:hover { background: palette(link); }"
    "QPushButton:disabled { background: palette(midlight); color: palette(mid); }"
)
PREVIEW_ROWS = 6
SUMMARY_TIP = ("Adds Rows, First layer and Last layer, the columns worked out per "
               "part, and the statistics the Parts view shows, from every row of "
               "each part in the layers below, after the filters.")


def _muted(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("class", "Muted")
    return lab


class _Columns(QWidget):
    """The columns to write, as the DataStore page lists its columns: All /
    None, then a box of ticks (a locked column is always written)."""

    def __init__(self, on_change) -> None:
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.btn_all = QPushButton("All")
        self.btn_none = QPushButton("None")
        self.btn_all.setToolTip("Write every column")
        self.btn_none.setToolTip("Write only the part")
        self.btn_all.clicked.connect(lambda: self._set_all(True))
        self.btn_none.clicked.connect(lambda: self._set_all(False))
        self.count = _muted("")
        buttons.addWidget(self.btn_all)
        buttons.addWidget(self.btn_none)
        buttons.addSpacing(8)
        buttons.addWidget(self.count)
        buttons.addStretch(1)
        v.addLayout(buttons)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFixedHeight(150)
        v.addWidget(self.area)
        self._names: list[str] = []
        self._off: set[str] = set()
        self._locked: set[str] = set()
        self._boxes: dict[str, QCheckBox] = {}
        self._on_change = on_change
        self._quiet = False

    def set_columns(self, names, off=(), locked=()) -> None:
        self._names = list(names)
        self._off = {n for n in off if n in self._names}
        self._locked = set(locked)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(3)
        self._boxes = {}
        for i, n in enumerate(self._names):
            box = QCheckBox(n)
            box.setChecked(n not in self._off)
            if n in self._locked:
                box.setEnabled(False)
                box.setToolTip("Always written: the column parts are matched on")
            box.toggled.connect(lambda on, n=n: self._toggle(n, on))
            grid.addWidget(box, i, 0)
            self._boxes[n] = box
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(len(self._names), 1)
        self.area.setWidget(host)
        self._count()

    def _toggle(self, name: str, on: bool) -> None:
        (self._off.discard if on else self._off.add)(name)
        box = self._boxes.get(name)
        if box is not None and box.isChecked() != on:
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        self._count()
        if not self._quiet:
            self._on_change()

    def _set_all(self, on: bool) -> None:
        self._quiet = True
        try:
            for n in self._names:
                if n not in self._locked:
                    self._toggle(n, on)
        finally:
            self._quiet = False
        self._on_change()

    def _count(self) -> None:
        self.count.setText(f"{len(self.chosen())} of {len(self._names)}")

    def chosen(self) -> list[str]:
        return [n for n in self._names if n not in self._off]

    def off(self) -> set[str]:
        return set(self._off)


class ExcelExportDialog(DraggableCard, QDialog):
    """``columns``: the grid's columns (Rows). ``parts``: a callable giving
    the plain ``partstable.PartsTable`` (or a message why there is none);
    ``summary_columns``: a callable giving the headers summary columns add.
    ``row_count(scope)``: rows a scope holds (None: unknown). ``remembered``:
    the choices kept for this build (``remember()`` gives them back)."""

    def __init__(self, columns, parent=None, *, layers=None, current_layer=None,
                 start_dir=None, renames=None, build_name="export", view="rows",
                 parts=None, summary_columns=None, row_count=None, filters=(),
                 preview_rows=None, remembered=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export to Excel")
        self._columns = list(columns)
        self._renames = dict(renames or {})
        self._layers = list(layers or [])
        self._current = current_layer
        self._start_dir = start_dir or str(Path.home())
        self._build = build_name or "export"
        self._parts_fn = parts
        self._summary_fn = summary_columns
        self._row_count = row_count
        self._preview_rows = preview_rows
        self._filters = list(filters or ())
        self._mem = dict(remembered or {})
        self._result = None
        self._path_edited = False
        self._shown = None
        self._parts_table = None
        self._parts_error = None
        if parts is not None:
            got = parts()
            if isinstance(got, str):
                self._parts_error = got
            else:
                self._parts_table = got

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("ExportCard")
        card.setStyleSheet(
            "#ExportCard { background: palette(window); "
            "border: 1px solid palette(mid); border-radius: 10px; }")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        title = QLabel("Export to Excel")
        title.setStyleSheet("font-size: 14pt; font-weight: 600;")
        lay.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        lay.addLayout(grid)
        r = 0
        # -- what -----------------------------------------------------------
        grid.addWidget(_muted("Data"), r, 0)
        what = QHBoxLayout()
        self.radio_parts = QRadioButton("Parts table")
        self.radio_rows = QRadioButton("Rows")
        g = QButtonGroup(self)
        g.addButton(self.radio_parts)
        g.addButton(self.radio_rows)
        what.addWidget(self.radio_parts)
        what.addWidget(self.radio_rows)
        what.addStretch(1)
        grid.addLayout(what, r, 1)
        r += 1
        # -- parts: summary columns --------------------------------------------
        self.chk_summary = QCheckBox("Include summary columns")
        self.chk_summary.setToolTip(SUMMARY_TIP)
        grid.addWidget(self.chk_summary, r, 1)
        r += 1
        # -- columns -----------------------------------------------------------
        grid.addWidget(_muted("Columns"), r, 0, Qt.AlignmentFlag.AlignTop)
        self.cols_btn = _Columns(self._refresh)
        grid.addWidget(self.cols_btn, r, 1)
        r += 1
        # -- layers ------------------------------------------------------------
        self._layers_label = _muted("Layers")
        grid.addWidget(self._layers_label, r, 0, Qt.AlignmentFlag.AlignTop)
        span = QVBoxLayout()
        span.setSpacing(4)
        self.scope_all = QRadioButton("All layers")
        self.scope_range = QRadioButton("From")
        self.scope_current = QRadioButton(
            f"Layer on screen ({current_layer})" if current_layer is not None
            else "Layer on screen")
        sg = QButtonGroup(self)
        for b in (self.scope_all, self.scope_range, self.scope_current):
            sg.addButton(b)
        self.lo_spin, self.hi_spin = LayerSpinBox(), LayerSpinBox()
        for sb in (self.lo_spin, self.hi_spin):
            sb.setFixedWidth(80)
        if self._layers:
            self.lo_spin.set_layers(self._layers, self._layers[0])
            self.hi_spin.set_layers(self._layers, self._layers[-1])
        rng = QHBoxLayout()
        rng.addWidget(self.scope_range)
        rng.addWidget(self.lo_spin)
        rng.addWidget(QLabel("to"))
        rng.addWidget(self.hi_spin)
        rng.addStretch(1)
        span.addWidget(self.scope_all)
        span.addLayout(rng)
        span.addWidget(self.scope_current)
        self._span_box = QWidget()
        self._span_box.setLayout(span)
        span.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self._span_box, r, 1)
        r += 1
        # -- filters -----------------------------------------------------------
        self._filters_label = _muted("Filters")
        grid.addWidget(self._filters_label, r, 0)
        n = len(self._filters)
        self.chk_filters = QCheckBox(
            f"Apply the {n} filter{'s' if n != 1 else ''}" if n else "No filters")
        self.chk_filters.setChecked(bool(n))
        self.chk_filters.setEnabled(bool(n))
        if n:
            self.chk_filters.setToolTip("\n".join(self._filters))
        grid.addWidget(self.chk_filters, r, 1)
        r += 1
        grid.setColumnStretch(1, 1)

        # -- preview -----------------------------------------------------------
        self.preview = QTableWidget(0, 0)
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview.verticalHeader().setVisible(False)
        self.preview.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents)
        self.preview.setMinimumSize(620, 180)
        self.preview.setMaximumHeight(220)
        lay.addWidget(self.preview)
        self.size_label = _muted("")
        self.size_label.setWordWrap(True)
        lay.addWidget(self.size_label)

        # -- file --------------------------------------------------------------
        file_row = QHBoxLayout()
        file_row.addWidget(_muted("File"))
        self.path_edit = QLineEdit()
        self.path_edit.textEdited.connect(lambda _t: setattr(self, "_path_edited", True))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse)
        lay.addLayout(file_row)

        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color: #c0392b;")
        lay.addWidget(self.msg)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Export")
        self.ok.setIcon(QIcon())
        self.ok.setDefault(True)
        self.ok.setStyleSheet(_PRIMARY_QSS)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Close")
        cancel.setIcon(QIcon())
        lay.addWidget(buttons)

        # -- start where it was left (or where the Data tab is) ------------------
        parts_ok = self._parts_table is not None
        if not parts_ok:
            self.radio_parts.setEnabled(False)
            self.radio_parts.setToolTip(self._parts_error or "No parts.")
        mode = self._mem.get("mode") or ("parts" if view == "parts" else "rows")
        (self.radio_parts if mode == "parts" and parts_ok else self.radio_rows).setChecked(True)
        self.chk_summary.setChecked(bool(self._mem.get("summary")))
        scope = self._mem.get("scope")
        if view == "rows" and mode == "rows" and not scope:
            self.scope_current.setChecked(True)
        elif scope and scope[0] == "range" and self._layers:
            self.scope_range.setChecked(True)
            self.lo_spin.setValue(int(scope[1]))
            self.hi_spin.setValue(int(scope[2]))
        elif scope and scope[0] == "current":
            self.scope_current.setChecked(True)
        else:
            self.scope_all.setChecked(True)
        for w in (self.radio_parts, self.radio_rows, self.chk_summary, self.scope_all,
                  self.scope_range, self.scope_current, self.chk_filters):
            w.toggled.connect(lambda _on: self._refresh(columns_too=True))
        for sb in (self.lo_spin, self.hi_spin):
            sb.valueChanged.connect(lambda _v: self._refresh())
        self._refresh(columns_too=True)

    # -- state ----------------------------------------------------------------
    def mode(self) -> str:
        return "parts" if self.radio_parts.isChecked() else "rows"

    def _parts_headers(self) -> list[str]:
        t = self._parts_table
        heads = list(t.frame.columns) if t is not None else []
        if self.chk_summary.isChecked() and self._summary_fn is not None:
            heads += [h for h in self._summary_fn() if h not in heads]
        return heads

    def _scope(self) -> tuple:
        if self.scope_range.isChecked():
            lo, hi = sorted((self.lo_spin.value(), self.hi_spin.value()))
            return ("range", lo, hi)
        if self.scope_current.isChecked() and self.mode() == "rows":
            return ("current", self._current, self._current)
        return ("all", None, None)

    def _default_path(self) -> str:
        suffix = "parts" if self.mode() == "parts" else "rows"
        return str(Path(self._start_dir) / f"{self._build}_{suffix}.xlsx")

    def _refresh(self, columns_too: bool = False) -> None:
        parts = self.mode() == "parts"
        uses_rows = not parts or self.chk_summary.isChecked()
        self.chk_summary.setVisible(parts)
        self.scope_current.setVisible(not parts)
        if parts and self.scope_current.isChecked():
            self.scope_all.setChecked(True)
        for w in (self._span_box, self._layers_label, self._filters_label):
            w.setEnabled(uses_rows)
        self.chk_filters.setEnabled(uses_rows and bool(self._filters))
        rng = self.scope_range.isChecked()
        self.lo_spin.setEnabled(uses_rows and rng)
        self.hi_spin.setEnabled(uses_rows and rng)
        if columns_too:
            # (what was unticked for the view shown so far: kept)
            if self.cols_btn._names:
                self._mem["parts_off" if self._shown == "parts" else "rows_off"] = \
                    sorted(self.cols_btn.off() | (set(self._mem.get(
                        "parts_off" if self._shown == "parts" else "rows_off") or ())
                        - set(self.cols_btn._names)))
            self._shown = self.mode()
            key = self._parts_table.key if self._parts_table is not None else None
            if parts:
                off = set(self._mem.get("parts_off") or ())
                self.cols_btn.set_columns(self._parts_headers(), off,
                                          locked={key} if key else ())
            else:
                off = set(self._mem.get("rows_off") or ())
                self.cols_btn.set_columns(self._columns, off)
        if not self._path_edited:
            self.path_edit.setText(self._default_path())
        self._fill_preview(self.cols_btn.chosen())

    def _fill_preview(self, chosen: list[str]) -> None:
        rows, note = [], ""
        if self.mode() == "parts" and self._parts_table is not None:
            frame = self._parts_table.frame
            n_rows = frame.height
            have = [c for c in chosen if c in frame.columns]
            data = frame.select(have).head(PREVIEW_ROWS).rows() if have else []
            later = [c for c in chosen if c not in frame.columns]
            rows = [list(r) + ["…"] * len(later) for r in data]
            heads = have + later
            size = f"{n_rows:,} part{'s' if n_rows != 1 else ''} × {len(chosen)} columns"
            if later:
                note = ". The summary columns are worked out when you export"
        else:
            heads = chosen
            frame = self._preview_rows() if self._preview_rows is not None else None
            if frame is not None:
                have = [c for c in chosen if c in frame.columns]
                rows = [list(r) for r in frame.select(have).head(PREVIEW_ROWS).rows()] \
                    if have else []
                heads = have
            n_rows = self._row_count(self._scope()) if self._row_count else None
            size = (f"{n_rows:,} rows × {len(chosen)} columns" if n_rows is not None
                    else f"{len(chosen)} columns")
            from . import export

            if n_rows and n_rows > export.EXCEL_MAX_ROWS:
                sheets = -(-n_rows // export.EXCEL_MAX_ROWS)
                note = (f". More than a sheet holds: {sheets} sheets of up to "
                        f"{export.EXCEL_MAX_ROWS:,} rows")
            if n_rows is not None and self.chk_filters.isChecked() and self._filters:
                size = f"Up to {size}"
        self.preview.clear()
        self.preview.setColumnCount(len(heads))
        self.preview.setRowCount(len(rows))
        self.preview.setHorizontalHeaderLabels([str(h) for h in heads])
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                text = "" if v is None else (f"{v:.6g}" if isinstance(v, float) else str(v))
                self.preview.setItem(i, j, QTableWidgetItem(text))
        self.size_label.setText(size + note + ".")

    # -- output ------------------------------------------------------------------
    def _browse(self) -> None:
        start = self.path_edit.text().strip() or self._default_path()
        path, _ = QFileDialog.getSaveFileName(self, "Save Excel file", start,
                                              "Excel workbook (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        self.path_edit.setText(path)
        self._path_edited = True

    def _accept(self) -> None:
        path = self.path_edit.text().strip()
        if not path:
            self.msg.setText("Choose where to save the file.")
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        chosen = self.cols_btn.chosen()
        if not chosen:
            self.msg.setText("Tick at least one column.")
            return
        parts = self.mode() == "parts"
        uses_rows = not parts or self.chk_summary.isChecked()
        self._result = {
            "mode": self.mode(),
            "summary": parts and self.chk_summary.isChecked(),
            "columns": None if parts else chosen,
            "parts_off": sorted(self.cols_btn.off()) if parts else [],
            "scope": self._scope() if uses_rows else ("all", None, None),
            "respect_filters": uses_rows and self.chk_filters.isChecked(),
            "path": path,
            "sheet": "Parts" if parts else "Rows",
        }
        self.accept()

    def result_values(self):
        """The export spec (dict), after accept()."""
        return self._result

    def remember(self) -> dict:
        """The choices to start from next time (for this build)."""
        out = dict(self._mem)
        out["mode"] = self.mode()
        out["summary"] = self.chk_summary.isChecked()
        out["scope"] = list(self._scope())
        if self.mode() == "parts":
            out["parts_off"] = sorted(self.cols_btn.off())
        else:
            out["rows_off"] = sorted(self.cols_btn.off())
        return out
