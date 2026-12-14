"""The main window: the build list and the selected build, and everything the
app does (scans, setting builds up and renaming them, the QuantAM files, opening
DataHUB Generator and the viewer)."""
from __future__ import annotations

import copy
import html
import time
from datetime import datetime
from pathlib import Path

from ohpal.ampm import datahub as dh
from PyQt6.QtCore import (
    QEvent,
    QItemSelectionModel,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QPainter,
    QPalette,
    QPen,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QSplitter,
    QStatusBar,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import chrome, launch, theme, uistate
from . import settings as settings_mod
from .model import (
    CSV,
    DATASTORE,
    DEFAULT_SORT,
    JOB,
    NAME,
    PACKETS,
    STATUS,
    STL,
    BuildsModel,
    JobDelegate,
    PacketsDelegate,
    PillDelegate,
    SortProxy,
    TickDelegate,
)
from .panel import DetailPanel, _muted
from .popup import FoldersPopup
from .settings_dialog import SettingsDialog

FULL_SCAN_MS = 60_000      # every build, every minute
QUICK_MS = 5_000           # exporting builds' logs, every few seconds
ACTIVE = ("Exporting", "Stalled")


class _Signals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    item = pyqtSignal(object)           # one result of several, as it comes


class Job(QRunnable):
    """``fn(progress)`` on the thread pool (``fn(progress, item)`` with
    ``items``); its result through ``signals.done``, each item through
    ``signals.item`` as it comes."""

    def __init__(self, fn, items: bool = False) -> None:
        super().__init__()
        self.fn = fn
        self.items = items
        self.signals = _Signals()

    def run(self) -> None:
        try:
            if self.items:
                result = self.fn(self.signals.progress.emit, self.signals.item.emit)
            else:
                result = self.fn(self.signals.progress.emit)
        except Exception as exc:  # noqa: BLE001 - shown, not raised on the pool
            self.signals.failed.emit(str(exc))
        else:
            self.signals.done.emit(result)


class BuildTable(QTableView):
    """The list; QuantAM files can be dropped on a row."""

    dropped_on = pyqtSignal(int, list)   # source row, files

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls() and self.indexAt(e.position().toPoint()).isValid():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e) -> None:
        idx = self.indexAt(e.position().toPoint())
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if idx.isValid() and files:
            self.dropped_on.emit(self.model().mapToSource(idx).row(), files)
            e.acceptProposedAction()


DEFAULT_SIZE = QSize(1460, 880)
FILL = 0.95    # a window restored from maximised: at most this much of the screen
PANEL = 530    # the selected build's panel, when there's room; never below PANEL_MIN
PANEL_MIN = 400
LIST_MIN = 480   # the list's least width when the panel takes the room it needs


def opening(free: QRect, minimum: QSize, default: QSize = DEFAULT_SIZE) -> tuple[QSize, bool]:
    """How the window opens on a screen whose free area (less the taskbar)
    is ``free``: its size, and whether maximised. The default size when it
    fits; on a smaller screen (a laptop with display scaling) maximised, to
    use all of it, the size (for when it's restored) being as much of the
    default as fits."""
    fits = free.width() >= default.width() and free.height() >= default.height()
    size = QSize(max(minimum.width(), min(default.width(), int(free.width() * FILL))),
                 max(minimum.height(), min(default.height(), int(free.height() * FILL))))
    return size, not fits


def panel_width(window_width: int) -> int:
    """The panel's share of a window this wide: its usual width, giving way
    (down to PANEL_MIN) on a narrow window so the list keeps its columns."""
    return max(PANEL_MIN, min(PANEL, window_width - 880))


class NameFill(QObject):
    """Gives one column the room the table gains or loses when the window or
    the splitter is resized, as a stretching column would, while it stays an
    ordinary column the user can drag. It fills the spare width when the
    table first appears; after that, a width the user drags it to is kept and
    only grows or shrinks with the table. Shrinking takes any empty space
    after the last column first, then the column (2026-12-14)."""

    MIN = 80

    def __init__(self, table: QTableView, column: int) -> None:
        super().__init__(table)
        self._table = table
        self._column = column
        self.fill_on_show = True        # False: widths restored from last time
        table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        table.viewport().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            head = self._table.horizontalHeader()
            old, new = event.oldSize().width(), event.size().width()
            if old <= 0:     # first shown: fill what the other columns leave
                if not self.fill_on_show:
                    return False
                others = sum(head.sectionSize(c) for c in range(head.count()) if c != self._column)
                width = new - others
            elif new < old:
                empty = max(0, old - head.length())     # past the last column
                width = head.sectionSize(self._column) - max(0, (old - new) - empty)
            else:
                width = head.sectionSize(self._column) + new - old
            head.resizeSection(self._column, max(self.MIN, width))
        return False


def ago_text(seconds: float) -> str:
    """How long ago, for the title bar: nothing within the minute, then
    "2m ago", "3h ago", "2d ago"."""
    m = int(seconds // 60)
    if m < 1:
        return ""
    if m < 60:
        return f"{m}m ago"
    if m < 24 * 60:
        return f"{m // 60}h ago"
    return f"{m // (24 * 60)}d ago"


class MainWindow(QMainWindow):
    def __init__(self, settings: settings_mod.Settings | None = None, *, threaded: bool = True,
                 auto: bool = True) -> None:
        super().__init__()
        self.settings = settings or settings_mod.load()
        self.threaded = threaded
        self.pool = QThreadPool.globalInstance()
        self._jobs: set[Job] = set()
        self._scanning = False
        self._rescan_again = False
        self._manual = False             # a Refresh click's scan is under way
        self.popup: FoldersPopup | None = None   # the Folders popup (one at a time)
        self.selected_key = None
        self._saved_machine = ""          # the machine filter from last time
        self._panel_user = False         # the panel's width was dragged: keep it
        self.free: int | None = None
        # Questions the user answers (the tests answer them instead).
        self.ask = self._ask
        self.setWindowTitle("OHPAL DataHUB Setup")
        # No native frame: the top row is the title bar (see chrome.py), as in
        # AMPM Viewer. The min / max / close hints keep the taskbar and the
        # system menu behaving.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint)
        self.setContentsMargins(1, 1, 1, 1)   # room for the 1 px window border
        self.resize(DEFAULT_SIZE)
        self._build_ui()
        self._restore_list_state()
        self._grips = chrome.ResizeGrips(self)
        self.start_maximized = False
        self.full = QTimer(self, interval=FULL_SCAN_MS, timeout=self.rescan)
        self.quick = QTimer(self, interval=QUICK_MS, timeout=self.refresh_active)
        self.checked_at: float | None = None      # time.monotonic() of the last full scan
        self.ago = QTimer(self, interval=15_000, timeout=self._show_checked)
        if auto:
            self.full.start()
            self.quick.start()
            self.ago.start()
            QTimer.singleShot(0, self.rescan)

    # -- layout ----------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # The title bar: the app's icon and name, search and machine filter;
        # the empty middle drags the window; when the folders were last
        # checked, Refresh and Settings (icons only), the window buttons.
        bar = chrome.TitleBar()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(chrome.BAR_HEIGHT)
        self.title_bar = bar
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 0, 0, 0)
        h.setSpacing(8)
        self._title_icon = QLabel()
        self._title_icon.setFixedSize(18, 18)
        self._title_icon.setScaledContents(True)
        self._title_icon.setPixmap(self.windowIcon().pixmap(36, 36))
        h.addWidget(self._title_icon)
        name = QLabel("OHPAL DataHUB Setup")
        name.setObjectName("AppName")
        h.addWidget(name)
        h.addSpacing(16)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search job or name")
        self.search.addAction(theme.icon("search", theme.C["muted"]), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setFixedWidth(240)
        self.search.textChanged.connect(lambda t: self.proxy.set_filter(text=t))
        h.addWidget(self.search)
        self.machine = QComboBox()
        self.machine.currentTextChanged.connect(
            lambda t: self.proxy.set_filter(machine="" if t == "All machines" else t))
        h.addWidget(self.machine)
        h.addStretch(1)
        # How long ago the folders were checked ("2m ago"; nothing within the
        # minute), the time itself in its tooltip.
        self.checked = _muted("", wrap=False)
        h.addWidget(self.checked)
        self.refresh_btn = chrome.SpinButton("renew", theme.C["text"])
        for key, btn, icon, tip, slot in (
                ("Refresh", self.refresh_btn, "renew", "Refresh: check the folders now", self.refresh_now),
                ("Settings", QToolButton(), "settings", "Settings", self.open_settings)):
            btn.setObjectName(key)
            btn.setToolTip(tip)
            btn.setAutoRaise(True)
            if btn is not self.refresh_btn:
                btn.setIcon(theme.icon(icon, theme.C["text"], 18))
                btn.setIconSize(QSize(18, 18))
            btn.clicked.connect(slot)
            h.addWidget(btn)
        h.addSpacing(6)
        self._win_btns = chrome.WindowButtons(self, theme.C["text"])
        h.addWidget(self._win_btns, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(bar)

        self.model = BuildsModel(self.settings, self)
        self.proxy = SortProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = BuildTable()
        self.table.setModel(self.proxy)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setItemDelegateForColumn(JOB, JobDelegate(self.table))
        self.table.setItemDelegateForColumn(STATUS, PillDelegate(self.table))
        self.table.setItemDelegateForColumn(PACKETS, PacketsDelegate(self.table))
        ticks = TickDelegate(self.table)
        for c in (CSV, STL, DATASTORE):
            self.table.setItemDelegateForColumn(c, ticks)
        head = self.table.horizontalHeader()
        for c, w in enumerate([84, 140, 150, 80, 150, 104, 84, 46, 84]):
            self.table.setColumnWidth(c, w)
        # Name fills the table's spare width but stays draggable (a Stretch
        # column can't be resized by hand): see NameFill.
        self._name_fill = NameFill(self.table, NAME)
        head.setSortIndicator(*DEFAULT_SORT[0])
        self.table.setSortingEnabled(True)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table.dropped_on.connect(self._dropped_on_row)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)

        self.panel = DetailPanel(self.settings)
        self.panel.users = self.jobref_users
        self.panel.inspect = self.inspect_output_folder
        self.panel.use_folder.connect(self.use_output_folder)
        self.panel.set_up.connect(self.set_up_build)
        self.panel.rename.connect(self.rename_build)
        self.panel.generator.connect(self.open_generator)
        self.panel.monitor.connect(self.open_monitor)
        self.panel.pop_out.connect(lambda: self.open_folders_popup())
        self.panel.delete_output.connect(self.delete_output_folder)
        self.panel.quantam_from = self.quantam_from
        self.panel.copy_quantam.connect(self.copy_shared_quantam)
        self.panel.remove_quantam.connect(self.remove_quantam)
        self.panel.viewer.connect(self.open_viewer)
        self.panel.open_path.connect(self.open_path)
        self.panel.copied.connect(lambda what: self.statusBar().showMessage(f"Copied the {what}'s path.", 5000))
        self.panel.copy_started.connect(self.copy_build_started)
        self.panel.browse.connect(self.browse_files)
        self.panel.dropped.connect(lambda files: self.add_files(self.current(), files))

        split = QSplitter()
        split.addWidget(self.table)
        split.addWidget(self.panel)
        split.setSizes([DEFAULT_SIZE.width() - PANEL, PANEL])   # place_on_screen fits it
        # Resizing the window widens or narrows the list (Name takes it up);
        # the panel keeps its width.
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.splitterMoved.connect(self._panel_dragged)
        self.split = split
        self.panel.shown.connect(self._give_panel_room)
        lay.addWidget(split, 1)
        self.setCentralWidget(central)
        sb = QStatusBar()
        sb.setSizeGripEnabled(False)   # the window's own grips resize it
        self.counts = QLabel("")
        sb.addWidget(self.counts)
        self.free_label = _muted("", wrap=False)
        sb.addPermanentWidget(self.free_label)
        self.setStatusBar(sb)
        self._fill_machines()

    def _fill_machines(self) -> None:
        current = self.machine.currentText()
        self.machine.blockSignals(True)
        self.machine.clear()
        names = sorted({self.settings.machine(b.info.serial) for b in self.model.builds}
                       | set(self.settings.machines.values()))
        self.machine.addItems(["All machines", *names])
        wanted = self._saved_machine or current or "All machines"
        if wanted not in names:
            wanted = "All machines"        # (last time's may not be scanned yet)
        elif wanted == self._saved_machine:
            self._saved_machine = ""
        self.machine.setCurrentText(wanted)
        self.machine.blockSignals(False)
        self.proxy.set_filter(machine="" if self.machine.currentText() == "All machines"
                              else self.machine.currentText())

    # -- scanning --------------------------------------------------------------
    def _run(self, fn, on_done, on_progress=None, on_failed=None, on_item=None) -> None:
        if not self.threaded:
            try:
                progress = on_progress or (lambda *_: None)
                result = fn(progress, on_item) if on_item is not None else fn(progress)
            except Exception as exc:  # noqa: BLE001
                (on_failed or self._failed)(str(exc))
            else:
                on_done(result)
            return
        job = Job(fn, items=on_item is not None)
        self._jobs.add(job)
        if on_item is not None:
            job.signals.item.connect(on_item)
        job.signals.done.connect(on_done)
        job.signals.failed.connect(on_failed or self._failed)
        if on_progress is not None:
            job.signals.progress.connect(on_progress)
        job.signals.done.connect(lambda _r, j=job: self._jobs.discard(j))
        job.signals.failed.connect(lambda _m, j=job: self._jobs.discard(j))
        self.pool.start(job)

    def _failed(self, message: str) -> None:
        self._scanning = False
        self._manual = False
        self.refresh_btn.stop()
        self._show_checked()
        self.statusBar().showMessage(f"Couldn't read the folders: {message}", 15000)

    def refresh_now(self) -> None:
        """The Refresh button: a full scan now, its icon turning until it's
        done ("Checking..." instead with Windows' animations off)."""
        self._manual = True
        self.refresh_btn.spin()
        if not theme.animations_on():
            self.checked.setText("Checking...")
        self.full.start()          # (the next automatic one a full interval from now)
        self.rescan()

    def _show_checked(self, now: float | None = None) -> None:
        if self.checked_at is None:
            self.checked.setText("")
            return
        self.checked.setText(ago_text((now if now is not None else time.monotonic()) - self.checked_at))

    def rescan(self) -> None:
        """Every build under both roots (in the background)."""
        if self._scanning:
            self._rescan_again = True
            return
        self._scanning = True
        s = self.settings
        # The first scan fills the list as it reads each build (newest first),
        # instead of all at once at the end; later ones update it when done.
        stream = not self.model.builds

        def work(_progress, item=None):
            free = dh.free_space(s.output_root)
            on_build = (lambda b, n, total: item((copy.copy(b), n, total))) if item else None
            builds = dh.scan(s.input_root, s.output_root, stall_minutes=s.stall_minutes,
                             naming=s.naming(), on_build=on_build)
            builds = [dh.refresh(copy.copy(b), stall_minutes=s.stall_minutes, free_bytes=free)
                      if b.status == "Stalled" else b for b in builds]
            return builds, free

        self._run(work, self._scanned, on_item=self._streamed if stream else None)

    def _streamed(self, item) -> None:
        """A build the first scan has just read: its row, straight away."""
        b, n, total = item
        self.model.add(b)
        if len(self.model.builds) == 1:
            self._fill_machines()
        # The build selected last time when it comes; with none, the first.
        if b.key == self.selected_key or (self.selected_key is None and n == 1):
            self._after_change()
        self.counts.setText(f"Reading builds: {n} of {total}")

    def _scanned(self, result) -> None:
        builds, free = result
        self._scanning = False
        self.free = free
        self._apply(builds)
        self.checked_at = time.monotonic()
        self.checked.setToolTip("Checked " + datetime.now().astimezone().strftime("%H:%M"))
        self._show_checked()
        if self._manual and not self._rescan_again:
            self._manual = False
            self.refresh_btn.stop()
        if self._rescan_again:
            self._rescan_again = False
            self.rescan()

    def refresh_active(self) -> None:
        """The exporting builds' logs (a few seconds apart)."""
        active = [b for b in self.model.builds if b.status in ACTIVE]
        if not active or self._scanning:
            return
        s = self.settings

        def work(_progress):
            return [dh.refresh(copy.copy(b), stall_minutes=s.stall_minutes, free_bytes=self.free)
                    for b in active]

        self._run(work, self._refreshed)

    def _refreshed(self, builds) -> None:
        by_key = {b.key: b for b in self.model.builds}
        for b in builds:
            old = by_key.get(b.key)
            if old is not None:
                self._notify(old, b)
                self.model.replace(b)
        self._after_change()

    def _apply(self, builds: list[dh.Build]) -> None:
        old = {b.key: b for b in self.model.builds}
        for b in builds:
            if b.key in old:
                self._notify(old[b.key], b)
        self.model.set_builds(builds)
        self._fill_machines()
        self._after_change()

    def _after_change(self) -> None:
        self._reselect()
        b = self.current()
        self.panel.show_build(b)
        self._sync_popup()
        builds = self.model.builds
        counts = [f"{len(builds)} build" + ("" if len(builds) == 1 else "s")]
        for status in ("Printing", "Exporting", "Stalled", "Incomplete"):
            n = sum(1 for x in builds if x.status == status)
            if n:
                counts.append(f"{n} {status.lower()}")
        self.counts.setText("  ·  ".join(counts))
        if self.free is not None:
            drive = Path(self.settings.output_root).drive or self.settings.output_root
            self.free_label.setText(f"{drive} {self.free / 1e9:,.0f} GB free  ")

    def _notify(self, old: dh.Build, new: dh.Build) -> None:
        name = (new.jobref or new.folder_name) if new.set_up else (new.job or new.suggested_name())
        msg = None
        if old.status == "Printing" and new.status != "Printing":
            msg = f"{name} finished printing"
        elif old.status in ACTIVE and new.status == "Exported":
            msg = f"{name} export finished"
        elif old.status in ACTIVE and new.status == "Incomplete":
            msg = f"{name} export finished with missing layers"
        elif old.status == "Exporting" and new.status == "Stalled":
            msg = f"{name} export has stalled"
        if msg:
            self.statusBar().showMessage(msg, 30000)
            QApplication.alert(self)

    # -- selection -------------------------------------------------------------
    def build_for(self, key) -> dh.Build | None:
        return next((b for b in self.model.builds if b.key == key), None)

    def current(self) -> dh.Build | None:
        return self.build_for(self.selected_key)

    def _selection_changed(self, *_a) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            b = self.model.builds[self.proxy.mapToSource(rows[0]).row()]
            self._set_selected(b.key)
            self.panel.show_build(b)

    def _set_selected(self, key) -> None:
        if key != self.selected_key:
            self.panel.refusal.pop(self.selected_key, None)   # a message lasts while it's selected
        self.selected_key = key

    def select(self, key) -> None:
        self._set_selected(key)
        self._reselect()
        self.panel.show_build(self.current())

    def _reselect(self) -> None:
        for i, b in enumerate(self.model.builds):
            if b.key == self.selected_key:
                idx = self.proxy.mapFromSource(self.model.index(i, 0))
                if idx.isValid():
                    self.table.selectionModel().blockSignals(True)
                    self.table.selectionModel().select(
                        idx, QItemSelectionModel.SelectionFlag.ClearAndSelect
                        | QItemSelectionModel.SelectionFlag.Rows)
                    self.table.selectionModel().blockSignals(False)
                    self.table.viewport().update()
                return
        if self.selected_key is not None and self.build_for(self.selected_key) is None:
            self.selected_key = None        # (remembered from last time, gone since)
        if self.selected_key is None and self.proxy.rowCount():
            first = self.model.builds[self.proxy.mapToSource(self.proxy.index(0, 0)).row()]
            self.selected_key = first.key
            self._reselect()

    def _rerun(self, b: dh.Build) -> dh.Build:
        """Re-read one build now (after the app changed its folder)."""
        nb = dh.refresh(copy.copy(b), stall_minutes=self.settings.stall_minutes, free_bytes=self.free)
        self.model.replace(nb)
        self._after_change()
        return nb

    # -- actions ---------------------------------------------------------------
    def jobref_users(self, jobref: str) -> list[str]:
        """The output folders using ``jobref`` (directly in the output root,
        or any build's)."""
        return dh.jobref_folders(self.settings.output_root, [b.output_dir for b in self.model.builds],
                                 self.settings.naming()).get(jobref, [])

    def quantam_from(self, b: dh.Build):
        """Another output folder with ``b``'s JobRef and ``.mtt`` that has
        the QuantAM files ``b`` lacks: (folder, files), or None."""
        if not b.set_up or not b.jobref:
            return None
        known = {o.name: o for o in (x.output_dir for x in self.model.builds) if o is not None}
        root = Path(self.settings.output_root)
        folders = [known.get(n, root / n) for n in self.jobref_users(b.jobref) if n != b.output_dir.name]
        return dh.shared_quantam_files(b, folders)

    def copy_shared_quantam(self) -> None:
        """Copy QuantAM files (the Repeated JobRef note): another folder's,
        added as dropped files are (checked, renamed for this folder)."""
        b = self.current()
        shared = self.quantam_from(b) if b is not None else None
        if shared is None:
            return
        folder, files = shared
        self.add_files(b, [str(f) for f in files])
        self.statusBar().showMessage(f"QuantAM files from {folder.name}", 8000)

    def inspect_output_folder(self, name: str) -> dh.FolderCheck | None:
        """What's in an output folder using a JobRef being set up; None for
        one that's already a build's (a plain repeat)."""
        if any(b.output_dir is not None and b.output_dir.name == name for b in self.model.builds):
            return None
        return dh.check_output_folder(Path(self.settings.output_root) / name)

    def _jobref_ok(self, b: dh.Build, typed: str) -> str | None:
        """The JobRef as typed, checked: None when it's refused (not a number)
        or it's a repeat and the user doesn't confirm it."""
        naming = self.settings.naming()
        try:
            jr = naming.normalise(typed)
        except ValueError as exc:
            chrome.tell(self, "JobRef", str(exc))
            return None
        own = b.output_dir.name if b.output_dir is not None else None
        used = [n for n in self.jobref_users(jr) if n != own] if jr else []
        if used and not self.ask("Use a repeated JobRef?",
                                 f"{jr} is already used by {', '.join(used)}. Use it anyway?",
                                 "Use it anyway"):
            return None
        return jr

    def set_up_build(self, typed: str, name: str, date: str = "") -> None:
        """Create output folder: make the output folder, named from its JobRef,
        date and name, with the BuildStarted file copied in."""
        b = self.current()
        if b is None or b.status != "Not set up":
            return
        jr = self._jobref_ok(b, typed)
        if jr is None:
            return
        root = Path(self.settings.output_root)
        try:
            folder_name = self.settings.naming().output_name(b.info, jr, name, date=date or None)
        except ValueError as exc:
            chrome.tell(self, "Output folder", str(exc))
            return
        try:
            folder = dh.create_output_folder(b, root, folder_name)
        except FileExistsError:
            chrome.tell(self, "Output folder", f"There's already a folder called {folder_name} in {root}.")
            return
        except (OSError, ValueError) as exc:
            chrome.tell(self, "Output folder", f"The folder couldn't be made: {exc}")
            return
        opened = self.settings.open_generator and self._launch(
            "generator", "DataHUB Generator", quiet=True)
        self.panel.confirming.pop(b.key, None)
        self.panel.confirm(b.key, "Output folder created" + ("  ·  DataHUB Generator opened" if opened else ""),
                           from_text="Create output folder")
        b = copy.copy(b)
        b.output_dir = folder
        nb = self._rerun(b)
        if opened:
            self.open_folders_popup(nb)     # (the folders to paste into it, on top)
        self.rescan()          # (repeated JobRefs are worked out across builds)

    def rename_build(self, typed: str, name: str, date: str = "") -> None:
        """A new JobRef or name for a build that's Ready for DataHUB: its
        output folder (and any QuantAM files in it) renamed."""
        b = self.current()
        if b is None or b.status != "Ready for DataHUB" or b.output_dir is None:
            return
        jr = self._jobref_ok(b, typed)
        if jr is None:
            self.panel.show_build(b, force=True, reset=True)   # back to its own
            return
        try:
            folder = dh.rename_output_folder(b, jr, name, date or None)
        except (dh.FolderInUse, FileExistsError, ValueError) as exc:
            chrome.tell(self, "Rename", str(exc))
            self.panel.show_build(b, force=True, reset=True)
            return
        except OSError:
            chrome.tell(self, "Rename", f"{b.output_dir.name} is open somewhere (an Explorer window?)")
            self.panel.show_build(b, force=True, reset=True)
            return
        if folder == b.output_dir:
            return
        b = copy.copy(b)
        b.output_dir = folder
        self._rerun(b)
        self.statusBar().showMessage(f"Renamed to {folder.name}", 60000)
        self.rescan()

    def copy_build_started(self) -> None:
        """Put the build's BuildStarted file into an output folder DataHUB was
        run into without it (AMPM Viewer needs it for the part layout)."""
        b = self.current()
        if b is None or b.output_dir is None or not b.no_build_started:
            return
        b = copy.copy(b)
        try:
            dest = dh.copy_build_started(b)
        except (OSError, ValueError) as exc:
            chrome.tell(self, "Output folder", f"The BuildStarted file couldn't be copied: {exc}")
            return
        self.panel.confirm(b.key, "BuildStarted file copied")
        self._rerun(b)
        self.statusBar().showMessage(f"Copied {dest.name} into {b.output_dir.name}.", 8000)

    def delete_output_folder(self, key=None) -> None:
        """Delete output folder... (the output folder's bin icon or right-click
        menu; ``key``: the Folders popup's build, else the selected one):
        after saying what goes with it (AMPM Viewer's DataStore and setup
        above all), deletes it, permanently. Not while DataHUB is exporting."""
        b = self.build_for(key) if key is not None else self.current()
        if b is None or b.output_dir is None:
            return
        folder = b.output_dir
        if b.status == "Exporting":
            chrome.tell(self._dialog_parent or self, "Delete output folder",
                        "DataHUB is exporting into it. Stop the export first.")
            return
        c = dh.output_folder_contents(folder)
        size = dh.format_size(c.size) if c.size else "empty"
        parts = [(f"<b>{html.escape(folder.name)}</b> and everything in it are deleted for good"
                  f" (not to the Recycle Bin): {c.files} files, {size}.")]
        if c.viewer:
            what = c.viewer[0] if len(c.viewer) == 1 else ", ".join(c.viewer[:-1]) + " and " + c.viewer[-1]
            verb = "goes" if len(c.viewer) == 1 else "go"
            parts.append(f"<span style='color:{theme.C['warn']}'>⚠&nbsp; AMPM Viewer has used it:"
                         f" {html.escape(what)} {verb} too.</span>")
        if c.quantam:
            parts.append("The QuantAM files go too: " + html.escape(", ".join(c.quantam)) + ".")
        if not self.ask("Delete output folder?", "<br><br>".join(parts), "Delete"):
            return
        self.statusBar().showMessage(f"Deleting {folder.name}…")

        def done(failed) -> None:
            if failed:
                chrome.tell(self._dialog_parent or self, "Delete output folder",
                            f"{len(failed)} files in {folder.name} couldn't be deleted"
                            " (open in another program?).")
            else:
                self.statusBar().showMessage(f"Deleted {folder.name}", 8000)
            self.rescan()

        self._run(lambda _p: dh.delete_output_folder(folder), done)

    def use_output_folder(self, name: str) -> None:
        """Use this folder: make an export with no BuildStarted file (one the
        app couldn't tie to the build by itself) the build's output folder."""
        b = self.current()
        if b is None or b.status != "Not set up" or not name:
            return
        b = copy.copy(b)
        try:
            dest = dh.use_output_folder(b, Path(self.settings.output_root) / name)
        except (OSError, ValueError) as exc:
            chrome.tell(self, "Use this folder", str(exc))
            return
        self.panel.confirming.pop(b.key, None)
        self.panel.confirm(b.key, "BuildStarted file copied", from_text="Create output folder")
        self._rerun(b)
        self.statusBar().showMessage(f"Copied {dest.name} into {name}.", 8000)
        self.rescan()

    # -- the row menu (right-click a build in the list) -------------------------
    def row_actions(self, b: dh.Build) -> list:
        """What a build's right-click menu offers, as (text, callback) with
        None (a divider) between groups: copy, open, its next step, its
        files and DataStore. Only what applies to it now."""
        e = b.export
        opens = []
        if b.output_dir is not None:
            opens.append(("Open output folder", lambda: self.open_path(str(b.output_dir))))
        opens.append(("Open build data folder", lambda: self.open_path(str(b.input_dir))))
        copies = []
        if b.output_dir is not None:
            copies.append(("Copy output folder path", lambda: self._copy(str(b.output_dir), "output folder path")))
        copies.append(("Copy build data folder path",
                       lambda: self._copy(str(b.input_dir), "build data folder path")))
        main = []
        if b.status == "Not set up":
            main.append(("Create output folder",
                         lambda: self.set_up_build(b.suggested_jobref(), b.suggested_name(), b.suggested_date())))
        if b.status == "Ready for DataHUB":
            main.append(("Open DataHUB Generator", self.open_generator))
        if b.status == "Exported" and not b.no_build_started:
            main.append(("Open in AMPM Viewer", self.open_viewer))
        files = []
        if e is not None and e.parts_csv is not None:
            files.append(("Remove parts CSV…", lambda: self.remove_quantam("csv")))
        if e is not None and e.stl is not None:
            files.append(("Remove STL…", lambda: self.remove_quantam("stl")))
        if b.output_dir is not None and dh.datastore_dirs(b.output_dir):
            files.append(("Clear DataStore…", self.clear_datastore))
        acts: list = []
        for group in (copies, opens, main, files):
            if group:
                acts += [None, *group] if acts else group
        return acts

    def _row_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        b = self.model.builds[self.proxy.mapToSource(idx).row()]
        self.select(b.key)
        menu = QMenu(self)
        for act in self.row_actions(b):
            if act is None:
                menu.addSeparator()
            else:
                menu.addAction(act[0], act[1])
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _copy(self, text: str, what: str) -> None:
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(f"Copied the {what}: {text}", 5000)

    def remove_quantam(self, kind: str) -> None:
        """Remove the parts CSV or STL from the output folder (the bin on its
        line in the QuantAM card, or the row menu), after asking."""
        b = self.current()
        e = b.export if b is not None else None
        path = None if e is None else e.parts_csv if kind == "csv" else e.stl
        if path is None:
            return
        what = "parts CSV" if kind == "csv" else "STL"
        text = f"<b>{html.escape(path.name)}</b> is deleted from {html.escape(b.output_dir.name)}."
        if dh.viewer_uses(b.output_dir, path.name):
            text += (f"<br><br><span style='color:{theme.C['warn']}'>⚠&nbsp; AMPM Viewer was set up with it"
                     " (its config.toml): it will need another.</span>")
        if not self.ask(f"Remove the {what}?", text, "Remove"):
            return
        try:
            dh.remove_quantam_file(path)
        except OSError as exc:
            chrome.tell(self, f"Remove the {what}", f"{path.name} couldn't be removed: {exc}")
            return
        self._rerun(b)
        self.statusBar().showMessage(f"Removed {path.name}", 8000)

    def clear_datastore(self) -> None:
        """Clear DataStore (the row menu): delete AMPM Viewer's DataStore,
        after asking; the viewer builds it again when the build is opened."""
        b = self.current()
        if b is None or b.output_dir is None or not dh.datastore_dirs(b.output_dir):
            return
        if not self.ask("Clear the DataStore?",
                        f"AMPM Viewer's DataStore for <b>{html.escape(b.output_dir.name)}</b> is deleted."
                        " The viewer builds it again the next time the build is opened there,"
                        " which can take a while.", "Clear"):
            return
        key = b.key

        def done(failed) -> None:
            if failed:
                chrome.tell(self, "Clear the DataStore",
                            f"{len(failed)} files couldn't be deleted (is AMPM Viewer open on it?).")
            else:
                self.statusBar().showMessage("DataStore cleared", 8000)
            nb = self.build_for(key)
            if nb is not None:
                self._rerun(nb)

        self._run(lambda _p: dh.clear_datastore(b.output_dir), done)

    def open_path(self, path: str) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_viewer(self) -> None:
        b = self.current()
        if b is not None and b.output_dir is not None \
                and self._launch("viewer", "AMPM Viewer", [str(b.output_dir)]):
            self.panel.confirm(b.key, "AMPM Viewer opened")

    def open_generator(self) -> None:
        b = self.current()
        if self._launch("generator", "DataHUB Generator") and b is not None:
            self.panel.confirm(b.key, "DataHUB Generator opened")
            if b.output_dir is not None:
                self.open_folders_popup(b)  # (the folders to paste into it, on top)

    def open_monitor(self) -> None:
        if self._launch("monitor", "DataHUB Monitor"):
            self.statusBar().showMessage("DataHUB Monitor opened", 5000)

    # -- the Folders popup -------------------------------------------------------
    def open_folders_popup(self, b: dh.Build | None = None) -> None:
        """The Folders popup for ``b`` (the selected build): its folders in a
        small window that stays on top, for DataHUB Generator. One at a
        time: opening another moves it to that build."""
        b = b or self.current()
        if b is None or b.output_dir is None:
            return
        if self.popup is None:
            p = self.popup = FoldersPopup()
            p.generator.connect(lambda: self._launch("generator", "DataHUB Generator"))
            p.monitor.connect(lambda: self._launch("monitor", "DataHUB Monitor"))
            p.open_path.connect(self.open_path)
            p.copied.connect(lambda what: self.statusBar().showMessage(f"Copied the {what}'s path.", 5000))
            p.delete.connect(self._delete_from_popup)
        was_open = self.popup.isVisible()
        self.popup.show_build(b)
        if not was_open:
            self.popup.move(self._popup_place())
        self.popup.show()
        self.popup.raise_()

    def _delete_from_popup(self, key) -> None:
        """The popup's bin: its build's output folder, the questions over the
        popup (it stays on top of the main window)."""
        self._dialog_parent = self.popup
        try:
            self.delete_output_folder(key)
        finally:
            self._dialog_parent = None

    def _popup_place(self) -> QPoint:
        """Where it was last, if that's on a screen; else the main window's
        top-right corner, inside it."""
        pos = uistate.store().value("popup/pos")
        if isinstance(pos, QPoint) and QGuiApplication.screenAt(pos) is not None:
            return pos
        g = self.frameGeometry()
        return QPoint(g.right() - self.popup.width() - 24, g.top() + 56)

    def _sync_popup(self) -> None:
        """The popup follows its build (not the selection): a renamed folder,
        the export's progress; it closes if the build or its output folder
        has gone."""
        p = self.popup
        if p is None or not p.isVisible():
            return
        b = self.build_for(p.key)
        if b is None or b.output_dir is None:
            p.close()
        else:
            p.show_build(b)

    def _launch(self, which: str, label: str, args: list[str] | None = None, quiet: bool = False) -> bool:
        """Start DataHUB Generator (where Settings says) or AMPM Viewer (where
        it's installed for whoever is signed in). Whether it started; if not,
        says why (``quiet``: in the status bar only)."""
        if which == "viewer":
            program = settings_mod.installed_viewer()
            if not program:
                need = ".".join(map(str, settings_mod.MIN_VIEWER))
                chrome.tell(self, label, f"AMPM Viewer {need} or later isn't installed")
                return False
        else:
            program = getattr(self.settings, which)
            if which == "monitor" and not program:
                program = settings_mod.find_monitor(self.settings.generator)
        if not program or not Path(program).exists():
            if quiet:
                self.statusBar().showMessage(f"{label} wasn't opened: set where it is installed "
                                             "in Settings.", 15000)
                return False
            chrome.tell(self, label, f"{label} wasn't found. Set where it is installed in Settings.")
            self.open_settings()
            return False
        if which == "viewer":
            problem = settings_mod.viewer_problem(program)
            if problem:
                chrome.tell(self, label, problem)
                return False
        if not launch.start(program, args or []):
            chrome.tell(self, label, f"{label} didn't start ({program}).")
            return False
        return True

    def open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        if not dlg.exec():
            return
        new = dlg.value()
        try:
            settings_mod.save(new)
        except OSError as exc:
            chrome.tell(self, "Settings", f"The settings couldn't be saved: {exc}")
            return
        self.settings.__dict__.update(new.__dict__)
        self.rescan()

    # -- QuantAM files -----------------------------------------------------------
    def browse_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "QuantAM files", "",
                                                "Parts CSV or STL (*.csv *.stl);;All files (*)")
        if files:
            self.add_files(self.current(), files)

    def _dropped_on_row(self, row: int, files: list) -> None:
        b = self.model.builds[row]
        self.select(b.key)
        self.add_files(b, files)

    _dialog_parent = None       # (the Folders popup, while its bin's question is asked)

    def _ask(self, title: str, text: str, yes: str) -> bool:
        return chrome.ask(self._dialog_parent or self, title, text, ok_text=yes)

    def add_files(self, b: dh.Build | None, files: list) -> None:
        """QuantAM files dropped or browsed for: sorted by content, checked
        against the build, copied in under the build's names."""
        if b is None:
            return
        if not b.set_up:
            self.statusBar().showMessage(
                "QuantAM files can be added once the build is set up for DataHUB" if b.status != "Printing"
                else "QuantAM files can be added once the build has finished printing and is set up", 10000)
            return
        self.panel.refusal.pop(b.key, None)
        chosen: dict[str, Path] = {}
        refused: list[str] = []
        for f in files:
            kind, why = dh.classify_file(f)
            if kind is None:
                refused.append(why)
            else:
                chosen[kind] = Path(f)
        if "stl" in chosen:
            chosen.pop("supports", None)        # both STLs at once: the parts one
        e = b.export
        if "csv" in chosen:
            src = chosen["csv"]
            chk = dh.check_parts_csv(src, b.info)
            if not chk.ok:
                self.panel.refusal[b.key] = ("Parts CSV mismatch", f"{src.name}: " + "; ".join(chk.problems))
            elif e is not None and e.parts_csv is not None and not self.ask(
                    "Replace the parts CSV?", f"{b.output_dir.name} already has {e.parts_csv.name}.", "Replace"):
                pass
            else:
                try:
                    dh.place_quantam_file(src, b.output_dir, b.info, "csv", naming=b.naming)
                except OSError as exc:
                    self.panel.refusal[b.key] = ("The parts CSV couldn't be copied", str(exc))
        stl_kind = "stl" if "stl" in chosen else "supports" if "supports" in chosen else None
        if stl_kind is not None:
            src = chosen[stl_kind]
            if stl_kind == "supports" and not self.ask(
                    "Use the supports STL?",
                    f"{src.name} is the supports STL.", "Use it") or e is not None and e.stl is not None and not self.ask(
                    "Replace the STL?", f"{b.output_dir.name} already has {e.stl.name}.", "Replace"):
                stl_kind = None
            if stl_kind is not None:
                self._copy_stl(b, src, stl_kind)
        if refused and b.key not in self.panel.refusal:
            self.panel.refusal[b.key] = ("Not added", "; ".join(refused))
        if b.status == "Ready for DataHUB" and b.key in self.panel.refusal:
            # (no QuantAM card until it's exporting: said in the status bar)
            title, text = self.panel.refusal.pop(b.key)
            self.statusBar().showMessage(f"{title}: {text}" if text else title, 15000)
        self._rerun(b)

    def _copy_stl(self, b: dh.Build, src: Path, kind: str) -> None:
        key, out, info, naming = b.key, b.output_dir, b.info, b.naming

        def work(progress):
            return dh.place_quantam_file(src, out, info, kind, progress=progress, naming=naming)

        def on_progress(done, total):
            self.panel.copying[key] = (done, total)
            if self.selected_key == key and (done == total or done % (16 << 20) < (4 << 20)):
                self.panel.show_build(self.current())

        def finished(_dest):
            self.panel.copying.pop(key, None)
            nb = self.build_for(key)
            if nb is not None:
                self._rerun(nb)

        def failed(message):
            self.panel.copying.pop(key, None)
            self.panel.refusal[key] = ("The STL couldn't be copied", message)
            nb = self.build_for(key)
            if nb is not None:
                self._rerun(nb)

        self.panel.copying[key] = (0, max(src.stat().st_size, 1))
        self._run(work, finished, on_progress, failed)

    # -- the frameless window ------------------------------------------------------
    def place_on_screen(self, screen=None) -> None:
        """Size and centre the window on ``screen`` (default: the one the mouse
        pointer is on) before it's shown. A laptop with display scaling has far
        less room than a desktop monitor, and with no native frame Windows
        doesn't place the window either."""
        screen = (screen or QGuiApplication.screenAt(QCursor.pos())
                  or QGuiApplication.primaryScreen())
        if screen is None:
            return
        free = screen.availableGeometry()
        size, self.start_maximized = opening(free, self.minimumSizeHint())
        self.resize(size)
        self.move(free.x() + (free.width() - size.width()) // 2,
                  free.y() + (free.height() - size.height()) // 2)
        width = free.width() if self.start_maximized else size.width()
        panel = panel_width(width)
        self.split.setSizes([width - panel, panel])

    def show_placed(self) -> None:
        """Show it as it was when last closed (its size and place, maximised
        or not); the first time, or when that no longer fits a screen (a
        laptop after a desktop monitor), placed to fit the screen it opens on
        (maximised when it can't)."""
        s = uistate.store()
        geo = uistate.get_bytes(s, "window/geometry")
        size = s.value("window/size")
        if (geo is not None and isinstance(size, QSize) and self.restoreGeometry(geo)
                and self._fits_a_screen(size)):
            maximized = bool(self.windowState() & Qt.WindowState.WindowMaximized)
            screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
            width = screen.availableGeometry().width() if maximized else self.width()
            self.split.setSizes([width - panel_width(width), panel_width(width)])
            self._use_saved_panel(s, width)
            self.show()
            self._give_panel_room()
            return
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.place_on_screen()
        width = sum(self.split.sizes())
        self._use_saved_panel(s, width)
        if self.start_maximized:
            self.showMaximized()
        else:
            self.show()
        self._give_panel_room()

    def _fits_a_screen(self, size: QSize) -> bool:
        """The restored window is on a screen, and its size as saved (Qt
        squeezes a restored window onto the screen, but not below its least
        size) fits there, maximised or not."""
        screen = QGuiApplication.screenAt(self.geometry().center())
        if screen is None:
            return False
        free = screen.availableGeometry().size()
        least = self.minimumSizeHint().expandedTo(self.minimumSize())
        return (size.width() <= free.width() and size.height() <= free.height()
                and least.width() <= free.width() and least.height() <= free.height())

    def _use_saved_panel(self, s, width: int) -> None:
        """The panel's width as you last dragged it (None saved: automatic)."""
        try:
            saved = int(s.value("panel/width") or 0)
        except (TypeError, ValueError):
            saved = 0
        if saved > 0 and width > 0:
            panel = max(120, min(saved, width - 120))
            self.split.setSizes([width - panel, panel])
            self._panel_user = True

    # -- the panel's width -------------------------------------------------------
    def _panel_dragged(self, *_a) -> None:
        self._panel_user = True

    def _give_panel_room(self) -> None:
        """The panel takes the width its build needs, so it doesn't scroll
        sideways, before the list takes the rest (down to LIST_MIN). It only
        grows, and not once you've dragged it: then it scrolls."""
        if self._panel_user:
            return
        sizes = self.split.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        need = self.panel.needed_width()
        if sizes[1] >= need:
            return
        panel = min(need, max(sizes[1], total - LIST_MIN))
        if panel > sizes[1]:
            self.split.setSizes([total - panel, panel])

    # -- remembered UI -------------------------------------------------------------
    def _restore_list_state(self) -> None:
        """The list as you left it: column widths, machine filter and the
        selected build (see uistate). Not the sort: it always opens in the
        default order (newest first; 2026-12-14)."""
        s = uistate.store()
        head = self.table.horizontalHeader()
        saved = uistate.get_bytes(s, "list/header")
        if saved is not None and head.restoreState(saved):
            self._name_fill.fill_on_show = False
        # (restoring the header brought back its sort indicator, which sorted)
        head.setSortIndicator(*DEFAULT_SORT[0])
        self.proxy.chain = list(DEFAULT_SORT)
        self.proxy.sort(*DEFAULT_SORT[0])
        self._saved_machine = str(s.value("list/machine", "") or "")
        key = uistate.get_json(s, "list/selected")
        if isinstance(key, list) and len(key) == 2:
            self.selected_key = tuple(key)

    def save_ui(self) -> None:
        """Remember how the window is, for next time (see uistate)."""
        s = uistate.store()
        s.setValue("window/geometry", self.saveGeometry())
        s.setValue("window/size", self.normalGeometry().size()
                   if self.isMaximized() or self.isFullScreen() else self.size())
        s.setValue("list/header", self.table.horizontalHeader().saveState())
        for old in ("list/sort", "list/order", "list/sorted"):    # (the sort isn't kept now)
            s.remove(old)
        s.setValue("list/machine", self.machine.currentText())
        uistate.set_json(s, "list/selected", list(self.selected_key) if self.selected_key else None)
        s.setValue("panel/width", self.split.sizes()[1] if self._panel_user else "")
        s.sync()

    def paintEvent(self, event) -> None:
        """A 1 px border, as the native frame had (none when maximised)."""
        super().paintEvent(event)
        if self.isMaximized() or self.isFullScreen():
            return
        painter = QPainter(self)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, "_grips", None) is not None:
            self._grips.place()
        if getattr(self, "split", None) is not None:
            QTimer.singleShot(0, self._give_panel_room)   # once the splitter has its new width

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            edge = 0 if (self.isMaximized() or self.isFullScreen()) else 1
            self.setContentsMargins(edge, edge, edge, edge)
            if getattr(self, "_win_btns", None) is not None:
                self._win_btns.sync()
            if getattr(self, "_grips", None) is not None:
                self._grips.place()
            self.update()

    def event(self, event) -> bool:
        # The window icon is shown on our own bar; follow it when it's set.
        if (event.type() == QEvent.Type.WindowIconChange
                and getattr(self, "_title_icon", None) is not None):
            self._title_icon.setPixmap(self.windowIcon().pixmap(36, 36))
        return super().event(event)

    def closeEvent(self, e) -> None:
        if self.popup is not None:
            self.popup.close()
        self.save_ui()
        self.full.stop()
        self.quick.stop()
        self.pool.waitForDone(5000)
        super().closeEvent(e)
