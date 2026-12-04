"""The build list: a table model of :class:`ohpal.ampm.datahub.Build`, a proxy
that filters and sorts it, and the painters for its Job, Status and Packets
cells.

Sorting is stable, as in File Explorer: clicking a header sorts by that
column and keeps the previous order within ties, so earlier clicks become the
next keys. The clicks are kept (:attr:`SortProxy.chain`) and the comparison
uses them all, so the order is the same after every refresh."""
from __future__ import annotations

from ohpal.ampm.datahub import STATUSES, Build
from PyQt6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QRect,
    QRectF,
    QSortFilterProxyModel,
    Qt,
)
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate

from . import theme

COLS = ["Job", "Started", "Name", "Machine", "Status", "Packets", "Parts CSV", "STL", "DataStore"]
JOB, STARTED, NAME, MACHINE, STATUS, PACKETS, CSV, STL, DATASTORE = range(len(COLS))
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
BUILD_ROLE = Qt.ItemDataRole.UserRole + 2
BADGE_ROLE = Qt.ItemDataRole.UserRole + 3
TICK, CROSS, NONE = "✓", "✗", "-"


def started_text(b: Build) -> str:
    return b.info.start_local.strftime("%d %b %Y %H:%M")


def csv_state(b: Build) -> str:
    e = b.export
    if e is None or e.parts_csv is None:
        return NONE
    return TICK if (b.csv_check is None or b.csv_check.ok) else CROSS


class BuildsModel(QAbstractTableModel):
    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.builds: list[Build] = []

    def set_builds(self, builds: list[Build]) -> None:
        self.beginResetModel()
        self.builds = list(builds)
        self.endResetModel()

    def replace(self, b: Build) -> None:
        """One build re-read (same identity): its row updates in place."""
        for i, old in enumerate(self.builds):
            if old.key == b.key:
                self.builds[i] = b
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLS) - 1))
                return

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: B008 - Qt's signature
        return 0 if parent.isValid() else len(self.builds)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: B008 - Qt's signature
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLS[section]
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        b = self.builds[index.row()]
        c = index.column()
        if role == BUILD_ROLE:
            return b
        if role == Qt.ItemDataRole.DisplayRole:
            return self._text(b, c)
        if role == SORT_ROLE:
            return self._key(b, c)
        if role == BADGE_ROLE:
            return b.badges
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tip(b, c)
        if role == Qt.ItemDataRole.TextAlignmentRole and c in (CSV, STL, DATASTORE):
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ForegroundRole and c in (CSV, STL, DATASTORE):
            t = self._text(b, c)
            return QColor(theme.C["ok"] if t == TICK else theme.C["bad"] if t == CROSS else theme.C["muted"])
        if role == Qt.ItemDataRole.FontRole and c in (CSV, STL, DATASTORE):
            f = QFont()
            f.setBold(True)
            return f
        return None

    def _text(self, b: Build, c: int) -> str:
        e = b.export
        if c == JOB:
            return b.job or NONE
        if c == STARTED:
            return started_text(b)
        if c == NAME:
            return b.name
        if c == MACHINE:
            return self.settings.machine(b.info.serial)
        if c == STATUS:
            return b.status
        if c == PACKETS:
            return f"{b.done} / {b.total}"
        if c == CSV:
            return csv_state(b)
        if c == STL:
            return TICK if e is not None and e.stl is not None else NONE
        if c == DATASTORE:
            return TICK if e is not None and e.datastore else NONE
        return ""

    def _key(self, b: Build, c: int):
        if c == STARTED:
            return b.info.start.timestamp()
        if c == STATUS:
            return STATUSES.index(b.status)
        if c == PACKETS:
            return b.done / b.total if b.total else 0.0
        if c in (CSV, STL, DATASTORE):
            return {TICK: 2, CROSS: 1}.get(self._text(b, c), 0)
        return self._text(b, c).lower()

    def _tip(self, b: Build, c: int) -> str | None:
        if c == JOB and b.badges:
            return "\n".join(b.badges)
        if c == NAME:
            tip = b.info.mtt or "(no .mtt name)"
            return tip if b.input_dir is not None else tip + "\nThe build data folder wasn't found."
        if c == MACHINE:
            return b.info.serial
        if c == CSV and b.csv_check is not None and not b.csv_check.ok:
            return "Parts CSV mismatch: " + "; ".join(b.csv_check.problems)
        if c == STL and b.export is not None and b.export.stl is not None:
            return b.export.stl.name
        return None


class SortProxy(QSortFilterProxyModel):
    """Search and machine filter; the stable sort chain."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSortRole(SORT_ROLE)
        self.chain: list[tuple[int, Qt.SortOrder]] = [(STARTED, Qt.SortOrder.DescendingOrder)]
        self.text = ""
        self.machine = ""   # a machine name, "" for all

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        if column >= 0:
            self.chain = [(column, order)] + [x for x in self.chain if x[0] != column][:4]
        super().sort(column, order)

    def lessThan(self, left, right) -> bool:
        # Qt reverses the comparison for a descending sort; the later keys keep
        # their own direction, so they're flipped here to cancel that.
        flip = self.sortOrder() == Qt.SortOrder.DescendingOrder
        model = self.sourceModel()
        primary = self.chain[0][0] if self.chain else -1
        keys = list(self.chain)
        if all(c != STARTED for c, _ in keys):
            keys.append((STARTED, Qt.SortOrder.DescendingOrder))
        for col, order in keys:
            a = model.index(left.row(), col).data(SORT_ROLE)
            b = model.index(right.row(), col).data(SORT_ROLE)
            if a == b:
                continue
            asc = True if col == primary else ((order == Qt.SortOrder.AscendingOrder) != flip)
            return (a < b) if asc else (a > b)
        return False

    def set_filter(self, text: str | None = None, machine: str | None = None) -> None:
        if text is not None:
            self.text = text.strip().lower()
        if machine is not None:
            self.machine = machine
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent) -> bool:
        b: Build = self.sourceModel().builds[row]
        if self.machine and self.sourceModel().settings.machine(b.info.serial) != self.machine:
            return False
        if self.text:
            hay = f"{b.job} {b.name} {b.info.mtt}".lower()
            return self.text in hay
        return True


def _selected_bg(p: QPainter, opt) -> None:
    opt.text = ""
    opt.widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, p, opt.widget)


def _font(base: QFont, factor: float = 1.0) -> QFont:
    f = QFont(base)
    if factor != 1.0 and f.pixelSize() > 0:
        f.setPixelSize(round(f.pixelSize() * factor))
    f.setWeight(QFont.Weight.DemiBold)
    return f


class PillDelegate(QStyledItemDelegate):
    def paint(self, p, opt, idx) -> None:
        self.initStyleOption(opt, idx)
        text = idx.data()
        fg, bg = theme.PILL.get(text, (theme.C["text"], theme.C["badge_bg"]))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _selected_bg(p, opt)
        p.setFont(_font(opt.font, 0.92))
        w = p.fontMetrics().horizontalAdvance(text) + 22
        r = QRectF(opt.rect.x() + 6, opt.rect.center().y() - 10, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor(fg))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()


class PacketsDelegate(QStyledItemDelegate):
    def paint(self, p, opt, idx) -> None:
        b: Build = idx.data(BUILD_ROLE)
        self.initStyleOption(opt, idx)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _selected_bg(p, opt)
        r = opt.rect.adjusted(8, 4, -10, -4)
        p.setPen(QColor(theme.C["text"] if b.done else theme.C["muted"]))
        p.drawText(QRect(r.x(), r.y(), r.width(), r.height() - 6),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{b.done} / {b.total}" if b.done else f"- / {b.total}")
        bar = QRectF(r.x(), r.bottom() - 4, r.width(), 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.C["track"]))
        p.drawRoundedRect(bar, 2, 2)
        if b.done and b.total:
            p.setBrush(QColor(theme.bar_colour(b.status)))
            p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * min(b.done / b.total, 1), 4), 2, 2)
        p.restore()


class TickDelegate(QStyledItemDelegate):
    """✓ / ✗ / - in their colours, selected or not."""

    def paint(self, p, opt, idx) -> None:
        self.initStyleOption(opt, idx)
        text = idx.data()
        p.save()
        _selected_bg(p, opt)
        p.setFont(_font(opt.font))
        p.setPen(QColor(theme.C["ok"] if text == TICK else theme.C["bad"] if text == CROSS
                        else theme.C["muted"]))
        p.drawText(opt.rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()


class JobDelegate(QStyledItemDelegate):
    """The job ref, bold, with a warning mark when the build has a badge."""

    def paint(self, p, opt, idx) -> None:
        self.initStyleOption(opt, idx)
        text, badges = idx.data(), idx.data(BADGE_ROLE)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _selected_bg(p, opt)
        p.setFont(_font(opt.font))
        p.setPen(QColor(theme.C["text"]))
        r = opt.rect.adjusted(8, 0, -4, 0)
        p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        if badges:
            x = r.x() + p.fontMetrics().horizontalAdvance(text) + 7
            mark = QRectF(x, opt.rect.center().y() - 8, 16, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.C["warn_bg"]))
            p.drawEllipse(mark)
            p.setPen(QColor(theme.C["warn"]))
            p.setFont(_font(opt.font, 0.85))
            p.drawText(mark, Qt.AlignmentFlag.AlignCenter, "!")
        p.restore()
