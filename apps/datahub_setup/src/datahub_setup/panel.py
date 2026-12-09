"""The selected build: title, badges, facts, and a card per step (output
folder, DataHUB export, QuantAM files, AMPM Viewer). The panel shows; the
window acts on its signals."""
from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path

from ohpal.ampm.datahub import Build, format_layers
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import theme


def _muted(text: str, wrap: bool = True) -> QLabel:
    lab = QLabel(text)
    lab.setStyleSheet(f"color: {theme.C['muted']};")
    lab.setWordWrap(wrap)
    return lab


def button(text: str, primary: bool = False, icon: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setProperty("primary", True)
    if icon:
        b.setIcon(theme.icon(icon, "#ffffff" if primary else None))
    return b


def row(*widgets, stretch_at: int | None = None) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    for i, x in enumerate(widgets):
        h.addWidget(x, 1 if i == stretch_at else 0)
    if stretch_at is None:
        h.addStretch(1)
    return w


def vbox(*widgets) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    for x in widgets:
        v.addWidget(x)
    return w


def callout(kind: str, title: str, text: str = "") -> QFrame:
    """A warning ("warn") or error ("bad") bar."""
    C = theme.C
    fg, bg, line = C[kind], C[kind + "_bg"], C[kind + "_line"]
    f = QFrame()
    f.setObjectName("Callout")
    f.setStyleSheet(f"#Callout {{ background:{bg}; border:1px solid {line}; border-left:4px solid {line};"
                    f" border-radius:6px; }}")
    v = QVBoxLayout(f)
    v.setContentsMargins(12, 8, 12, 8)
    v.setSpacing(2)
    t = QLabel(title)
    t.setStyleSheet(f"color:{fg}; font-weight:600;")
    t.setWordWrap(True)
    v.addWidget(t)
    if text:
        b = QLabel(text)
        b.setWordWrap(True)
        b.setStyleSheet(f"color:{C['text']};")
        v.addWidget(b)
    return f


def progress(done: int, total: int, colour: str) -> QProgressBar:
    bar = QProgressBar()
    bar.setRange(0, max(total, 1))
    bar.setValue(min(done, max(total, 1)))
    bar.setTextVisible(False)
    bar.setFixedHeight(10)
    bar.setStyleSheet(f"QProgressBar {{ background:{theme.C['track']}; border:none; border-radius:5px; }}"
                      f"QProgressBar::chunk {{ background:{colour}; border-radius:5px; }}")
    return bar


def step_card(n: int, title: str, state: str, body: QWidget | None = None,
              head: QWidget | None = None) -> QFrame:
    """A numbered step: done / current / waiting / optional / warn / bad.
    ``head`` (a button, say) takes the title's place."""
    C = theme.C
    card = QFrame()
    card.setObjectName("Step")
    border = {"current": C["accent"], "warn": C["warn_line"], "bad": C["bad_line"]}.get(state, C["border"])
    card.setStyleSheet(f"#Step {{ background: palette(base); border: 1px solid {border}; border-radius: 8px; }}")
    lay = QHBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(12)
    mark = QLabel({"done": "✓", "warn": "!", "bad": "!"}.get(state, str(n)))
    mark.setFixedSize(26, 26)
    mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
    fg, bg = {"done": (C["ok"], C["ok_bg"]), "current": ("#ffffff", C["accent"]),
              "warn": (C["warn"], C["warn_bg"]), "bad": (C["bad"], C["bad_bg"])}.get(
        state, (C["muted"], C["badge_bg"]))
    mark.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:13px; font-weight:600;")
    # Beside a lone button the number sits level with it; else at the top.
    lay.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter if head is not None and body is None
                  else Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(6)
    if head is None:
        head = QLabel(title)
        head.setStyleSheet("font-size: 14px; font-weight: 600;"
                           + (f"color: {C['muted']};" if state == "waiting" else ""))
    col.addWidget(head)
    if body is not None:
        col.addWidget(body)
    lay.addLayout(col, 1)
    card.setProperty("step_state", state)
    return card


def _when(t: datetime | None) -> str:
    return t.astimezone().strftime("%d %b %H:%M") if t else ""


BREAK = "\u200b"      # zero-width space: where a long path may wrap


def breakable(text: str) -> str:
    """``text`` with places it may wrap after each separator (a QLabel only
    wraps at spaces and the like, so a Windows path would hold the panel
    wide). For showing only: the label copies the path without them."""
    for sep in ("\\", "/", "_"):
        text = text.replace(sep, sep + BREAK)
    return text


class PathLabel(QLabel):
    """A folder's full path, its name in bold, wrapping where it needs to.
    Right-click (or Ctrl+C after a click) copies the path itself."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = str(path)
        parent, name = self.path[: -len(path.name)], path.name
        self.setText(f"{html.escape(breakable(parent))}<b>{html.escape(breakable(name))}</b>")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setToolTip(f"{self.path}\nRight-click to copy the path")
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def copy(self) -> None:
        QApplication.clipboard().setText(self.path)

    def _menu(self, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Copy path", self.copy)
        menu.exec(self.mapToGlobal(pos))

    def keyPressEvent(self, e) -> None:
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        else:
            super().keyPressEvent(e)


class DropArea(QLabel):
    """The QuantAM drop zone (the whole panel takes drops too)."""

    browse = pyqtSignal()

    def __init__(self, text: str) -> None:
        super().__init__(f"{text}, or  <a href='#' style='color:{theme.C['accent']}'>Browse…</a>")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(46)
        self.setStyleSheet(f"border: 1.5px dashed {theme.C['drop_line']}; border-radius: 8px;"
                           f" color: {theme.C['muted']}; background: {theme.C['drop_bg']};")
        self.linkActivated.connect(lambda _l: self.browse.emit())


class DetailPanel(QScrollArea):
    create = pyqtSignal(str)            # the folder name
    paths = pyqtSignal()
    generator = pyqtSignal()
    monitor = pyqtSignal()
    open_folder = pyqtSignal()
    copy_started = pyqtSignal()         # copy the BuildStarted file into the output folder
    open_log = pyqtSignal()
    viewer = pyqtSignal()
    browse = pyqtSignal()
    dropped = pyqtSignal(list)          # file paths
    shown = pyqtSignal()                # a build (or none) put in the panel

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptDrops(True)
        self.build: Build | None = None
        self.refusal: dict = {}         # build key -> (title, text): the last refused file
        self.copying: dict = {}         # build key -> (done, total): a file being copied in
        self.name_edit: QLineEdit | None = None
        self.show_build(None)

    # -- drops anywhere on the panel ----------------------------------------
    def dragEnterEvent(self, e) -> None:
        if self.build is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if self.build is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if files:
            self.dropped.emit(files)
            e.acceptProposedAction()

    # -- content ---------------------------------------------------------------
    def show_build(self, b: Build | None) -> None:
        keep_name = None
        if self.name_edit is not None and self.build is not None and b is not None and b.key == self.build.key:
            keep_name = self.name_edit.text()
        self.build = b
        self.name_edit = None
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(12)
        if b is None:
            v.addWidget(_muted("Select a build."))
            v.addStretch(1)
            self.setWidget(w)
            return
        fg, bg = theme.PILL[b.status]
        title = QLabel(f"{b.job or b.name}  <span style='font-weight:400'>{b.name if b.job else ''}</span>")
        title.setObjectName("BuildTitle")
        pill = QLabel(b.status)
        pill.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:2px 10px; font-weight:600;")
        v.addWidget(row(title, pill))
        sub = f"{self.settings.machine(b.info.serial)} ({b.info.serial})  ·  started " \
              f"{b.info.start_local.strftime('%d %b %Y %H:%M')}"
        if b.input_dir is None:
            sub += "  ·  build data folder not found"
        v.addWidget(_muted(sub))
        for badge in b.badges:
            head, _, rest = badge.partition(": ")
            v.addWidget(callout("warn", head, rest[:1].upper() + rest[1:] + "." if rest else ""))
        v.addWidget(self._facts(b))
        for card in self._steps(b, keep_name):
            v.addWidget(card)
        v.addStretch(1)
        self.setWidget(w)
        self.shown.emit()

    def needed_width(self) -> int:
        """The width the panel needs to show its build without scrolling
        sideways (room kept for the scroll bar down the side)."""
        w = self.widget()
        if w is None:
            return 0
        return (w.minimumSizeHint().width() + 2 * self.frameWidth()
                + self.verticalScrollBar().sizeHint().width())

    def _facts(self, b: Build) -> QFrame:
        facts = QFrame()
        facts.setObjectName("Facts")
        g = QGridLayout(facts)
        g.setContentsMargins(14, 10, 14, 10)
        g.setHorizontalSpacing(28)
        i = b.info
        for c, (k, val) in enumerate([("Layers", str(i.layers)), ("Layer spacing", f"{i.spacing_mm:.3f} mm"),
                                      ("Build height", f"{i.height_mm:.2f} mm"), ("Parts", str(i.parts))]):
            g.addWidget(_muted(k), 0, c)
            lab = QLabel(val)
            lab.setStyleSheet("font-weight: 600;")
            g.addWidget(lab, 1, c)
        return facts

    def _steps(self, b: Build, keep_name: str | None) -> list[QFrame]:
        steps = []
        # 1. Output folder
        if b.output_dir is not None:
            # Its full path; the buttons on their own line.
            name = PathLabel(b.output_dir)
            name.setObjectName("OutputName")
            open_b = button("Open folder", icon="folder")
            open_b.setObjectName("OpenFolder")
            open_b.clicked.connect(self.open_folder)
            if b.no_build_started:
                copy_b = button("Copy BuildStarted file", primary=True)
                copy_b.setObjectName("CopyBuildStarted")
                copy_b.setToolTip(f"Copy {b.info.path.name} from the build data folder into "
                                  "this output folder")
                copy_b.clicked.connect(self.copy_started)
                steps.append(step_card(1, "Output folder", "warn", vbox(name, row(copy_b, open_b))))
            else:
                steps.append(step_card(1, "Output folder", "done", vbox(name, row(open_b))))
        else:
            self.name_edit = QLineEdit(keep_name or b.proposed_output_name())
            self.name_edit.setObjectName("FolderName")
            self.name_edit.setStyleSheet(
                f"QLineEdit {{ border:1px solid {theme.C['drop_line']}; border-radius:5px; padding:4px 8px;"
                " background: palette(window); }")
            create = button("Create", primary=True)
            create.setObjectName("Create")
            create.clicked.connect(lambda: self.create.emit(self.name_edit.text()))
            self.name_edit.returnPressed.connect(create.click)
            steps.append(step_card(1, "Output folder", "current",
                                   row(self.name_edit, create, stretch_at=0)))
        # 2. DataHUB export
        steps.append(self._export_step(b))
        # 3. QuantAM files
        if b.output_dir is None:
            refused = self.refusal.get(b.key)
            steps.append(step_card(3, "QuantAM files (optional)", "waiting",
                                   callout("bad", *refused) if refused else None))
        else:
            steps.append(self._quantam_step(b))
        # 4. AMPM Viewer: when the build can be opened, the step's title is the
        # button itself (a big one); until then, the plain title. Not without
        # the BuildStarted file: the viewer needs it (step 1 copies it in).
        if b.status in ("Exported", "Incomplete") and not b.no_build_started:
            open_v = button("Open in AMPM Viewer", primary=True)
            open_v.setObjectName("OpenViewer")
            open_v.setMinimumHeight(38)
            open_v.setStyleSheet("font-size: 14px;")
            open_v.clicked.connect(self.viewer)
            note = (_muted(f"Opens without the {len(b.missing)} missing layers.")
                    if b.status == "Incomplete" else None)
            steps.append(step_card(4, "Open in AMPM Viewer", "current", note, head=open_v))
        else:
            steps.append(step_card(4, "Open in AMPM Viewer", "waiting"))   # not reached yet
        return steps

    def _export_step(self, b: Build) -> QFrame:
        e = b.export
        paths_b = button("DataHUB paths…", icon="folder")
        paths_b.setObjectName("Paths")
        paths_b.clicked.connect(self.paths)
        if b.status == "Printing":
            return step_card(2, "DataHUB export", "waiting",
                             _muted("Wait until the build has finished printing."))
        if b.output_dir is None:
            return step_card(2, "DataHUB export", "waiting")
        if b.status == "Ready for DataHUB":
            paths_b = button("DataHUB paths…", primary=True, icon="folder")
            paths_b.setObjectName("Paths")
            paths_b.clicked.connect(self.paths)
            gen = button("Open DataHUB Generator")
            gen.clicked.connect(self.generator)
            return step_card(2, "DataHUB export", "current",
                             vbox(QLabel("Waiting for DataHUB to start"), row(paths_b, gen)))
        if b.status == "Exporting":
            left = f"  ·  about {max(1, round(b.eta.total_seconds() / 60))} min left" if b.eta else ""
            mon = button("Open DataHUB Monitor")
            mon.clicked.connect(self.monitor)
            return step_card(2, "DataHUB export", "current", vbox(
                QLabel(f"<b>{b.done} of {b.total}</b> layers{left}"),
                progress(b.done, b.total, theme.C["accent"]), row(paths_b, mon)))
        if b.status == "Stalled":
            idle = ""
            if e is not None and e.last_update is not None:
                minutes = (datetime.now(timezone.utc) - e.last_update).total_seconds() / 60
                idle = f"  ·  no progress for {round(minutes)} min"
            head, _, rest = b.stall_note.partition(". ")
            mon = button("Open DataHUB Monitor", primary=True)
            mon.clicked.connect(self.monitor)
            return step_card(2, "DataHUB export", "warn", vbox(
                QLabel(f"<b>{b.done} of {b.total}</b> layers{idle}"),
                progress(b.done, b.total, theme.bar_colour("Stalled")),
                callout("warn", head, rest), row(mon, paths_b)))
        if b.status == "Incomplete":
            again = button("Run DataHUB again…", primary=True)
            again.setObjectName("RunAgain")
            again.clicked.connect(self.paths)
            log = button("Open DataHUB log")
            log.clicked.connect(self.open_log)
            log.setEnabled(bool(e is not None and e.has_logs))
            when = f"  ·  finished {_when(e.last_update)}" if e is not None and e.last_update else ""
            n = len(b.missing)
            return step_card(2, "DataHUB export", "bad", vbox(
                QLabel(f"<b>{b.done} of {b.total}</b> layers{when}"),
                progress(b.done, b.total, theme.bar_colour("Incomplete")),
                callout("bad", f"{n} layer{'s' if n != 1 else ''} with no packets", format_layers(b.missing)),
                row(again, log)))
        # Exported
        when = f"  ·  {_when(e.last_update)}" if e is not None and e.last_update else ""
        return step_card(2, "DataHUB export", "done", QLabel(f"<b>{b.done} of {b.total}</b> layers{when}"))

    def _quantam_step(self, b: Build) -> QFrame:
        e = b.export
        C = theme.C
        lines = []

        def line(mark, colour, name, info):
            lab = QLabel(f"<span style='color:{colour};font-weight:600'>{mark}</span>&nbsp; {name}"
                         f"&nbsp;&nbsp;<span style='color:{colour if mark == '✗' else C['muted']}'>{info}</span>")
            return lab

        chk = b.csv_check
        if e is None or e.parts_csv is None:
            lines.append(line("-", C["muted"], "Parts CSV", "none"))
        elif chk is not None and not chk.ok:
            csv_line = line("✗", C["bad"], "Parts CSV", f"{chk.passed}/{chk.total} parts")
            csv_line.setToolTip("Parts CSV mismatch: " + "; ".join(chk.problems))
            lines.append(csv_line)
        else:
            n = f"{chk.passed}/{chk.total} parts" if chk is not None else e.parts_csv.name
            lines.append(line("✓", C["ok"], "Parts CSV", n))
        if e is not None and e.stl is not None:
            supports = e.stl.stem.lower().endswith("_s")
            lines.append(line("✓", C["ok"], "STL", "supports" if supports else e.stl.name))
        else:
            lines.append(line("-", C["muted"], "STL", "none"))
        refused = self.refusal.get(b.key)
        if refused:
            lines.append(callout("bad", *refused))
        copying = self.copying.get(b.key)
        if copying:
            lines.append(_muted("Copying the STL…"))
            lines.append(progress(copying[0], copying[1], C["accent"]))
        want = [n for n, have in (("parts CSV", e is not None and e.parts_csv),
                                  ("STL", e is not None and e.stl)) if not have]
        drop = DropArea("Drop the " + " or ".join(want) + " here" if want else "Drop a file here to replace it")
        drop.setObjectName("DropArea")
        drop.browse.connect(self.browse)
        lines.append(drop)
        return step_card(3, "QuantAM files (optional)", "optional", vbox(*lines))
