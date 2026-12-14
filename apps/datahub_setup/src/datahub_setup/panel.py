"""The selected build, by where it is: printing (information only), not set
up (a setup page: its JobRef and name), then its information with the folders,
the QuantAM files and AMPM Viewer as they apply. The panel shows; the window
acts on its signals."""
from __future__ import annotations

import html
import time
from datetime import datetime, timezone
from pathlib import Path

from ohpal.ampm.datahub import (
    Build,
    Naming,
    exported_from,
    format_layers,
    format_size,
    format_span,
)
from PyQt6.QtCore import (
    QLineF,
    QObject,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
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
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import chrome, theme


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


def right(*widgets) -> QWidget:
    """Buttons on a line of their own, to the right (as in every card)."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(8)
    h.addStretch(1)
    for x in widgets:
        h.addWidget(x)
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


def section(title: str, body: QWidget | None = None, name: str = "", tools=()) -> QFrame:
    """A card: a title (``tools``, icon buttons, at its right) and what's
    under it."""
    card = QFrame()
    card.setObjectName("Section")
    card.setStyleSheet(f"#Section {{ background: palette(base); border: 1px solid {theme.C['border']};"
                       " border-radius: 8px; }")
    if name:
        card.setProperty("section", name)
    col = QVBoxLayout(card)
    col.setContentsMargins(14, 12, 14, 12)
    col.setSpacing(8)
    head = QLabel(title)
    head.setStyleSheet("font-size: 14px; font-weight: 600;")
    if tools:
        col.addWidget(row(head, *tools, stretch_at=0))
    else:
        col.addWidget(head)
    if body is not None:
        col.addWidget(body)
    return card


def _when(t: datetime | None) -> str:
    return t.astimezone().strftime("%d %b %H:%M") if t else ""


POP_OUT = ("Ready for DataHUB", "Exporting", "Stalled")   # when the Folders card offers its popup


def _divider() -> QFrame:
    """A card's divider, above the buttons at its foot."""
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"QFrame {{ background: {theme.C['border']}; }}")
    return line


def can_delete(b: Build) -> bool:
    """Whether its output folder may be deleted now: it has one, and DataHUB
    isn't exporting into it (then there's no Delete at all)."""
    return b.output_dir is not None and b.status != "Exporting"
CONFIRM_MS = 1650     # how long an action button says it's done before its next action
BREAK = "\u200b"      # zero-width space: where a long path may wrap


def breakable(text: str) -> str:
    """``text`` with places it may wrap after each separator (a QLabel only
    wraps at spaces and the like, so a Windows path would hold the panel
    wide). For showing only: the label copies the path without them."""
    for sep in ("\\", "/", "_"):
        text = text.replace(sep, sep + BREAK)
    return text


class PathLabel(QLabel):
    """A folder's name in bold (it tells builds apart), wrapping where it
    needs to; its full path in the tooltip and in :attr:`path`. Right-click
    (or Ctrl+C after a click) copies the path itself; ``actions`` (text,
    callback) add to that menu."""

    def __init__(self, path: Path, actions=()) -> None:
        super().__init__()
        self.path = str(path)
        self.actions_ = list(actions)
        self.setText(f"<b>{html.escape(breakable(path.name))}</b>")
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
        if self.actions_:
            menu.addSeparator()
            for text, fn in self.actions_:
                menu.addAction(text, fn)
        menu.exec(self.mapToGlobal(pos))

    def keyPressEvent(self, e) -> None:
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        else:
            super().keyPressEvent(e)


QUANTAM_EXTS = (".csv", ".stl")


def _tint(colour: str, alpha: float) -> str:
    c = QColor(colour)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


class DropArea(QLabel):
    """The QuantAM drop zone (the whole panel takes drops too). While files
    are held over the panel it lights up, saying what letting go does:
    accent outline and tint for a CSV or STL ("Release to add ..."), red
    for anything else ("Only a parts CSV or STL")."""

    browse = pyqtSignal()

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text_idle = f"{text}, or  <a href='#' style='color:{theme.C['accent']}'>Browse…</a>"
        self.armed = ""                  # "", "ok" or "bad"
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(46)
        # (no right-click menu: Qt's for the Browse link only offers to copy it)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.linkActivated.connect(lambda _l: self.browse.emit())
        self.arm(None)

    def arm(self, files: list[str] | None) -> None:
        """Show what dropping ``files`` would do (None: back to normal)."""
        C = theme.C
        if not files:
            self.armed = ""
            self.setText(self.text_idle)
            self.setStyleSheet(f"QLabel {{ border: 1.5px dashed {C['drop_line']}; border-radius: 8px;"
                               f" color: {C['muted']}; background: {C['drop_bg']}; }}")
            return
        ok = [f for f in files if f.lower().endswith(QUANTAM_EXTS)]
        self.armed = "ok" if ok else "bad"
        colour = C["accent"] if ok else C["bad"]
        if ok:
            what = Path(ok[0]).name if len(ok) == 1 else f"{len(ok)} files"
            self.setText(f"Release to add <b>{html.escape(what)}</b>")
        else:
            self.setText("Only a parts CSV or STL")
        self.setStyleSheet(f"QLabel {{ border: 2px solid {colour}; border-radius: 8px; color: {C['text']};"
                           f" background: {_tint(colour, 0.16)}; }}")


def tool_button(icon: str, tip: str, name: str = "") -> QToolButton:
    b = QToolButton()
    b.setIcon(theme.icon(icon, theme.C["text"], 16))
    b.setIconSize(QSize(16, 16))
    b.setAutoRaise(True)
    b.setToolTip(tip)
    if name:
        b.setObjectName(name)
    return b


class ElidedLabel(QLabel):
    """One line of text, cut in the middle (…) to fit its width; the whole
    text in its tooltip. A path keeps its drive and its last folder."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.full = text
        self.setToolTip(text)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideMiddle,
                                                   max(self.width(), 40)))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()


class PathRow(QWidget):
    """A folder, name first: a folder icon; its label, its name in bold and
    its parent folder in grey beneath (cut in the middle when long, the full
    path in its tooltip); Copy and Open icons, and with ``delete`` a red bin
    left of them. Right-click anywhere on it: Copy path, then ``actions``
    (2026-12-14, design B)."""

    open = pyqtSignal(str)
    copied = pyqtSignal(str)

    def __init__(self, label: str, path: Path | None, missing: str = "", name: str = "",
                 actions=(), delete=None) -> None:
        super().__init__()
        if name:
            self.setObjectName(name)
        self.delete_b = None
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(1)
        icon = QLabel()
        icon.setPixmap(theme.icon("folder", theme.C["muted"], 18).pixmap(18, 18))
        g.addWidget(icon, 0, 0, 3, 1, Qt.AlignmentFlag.AlignVCenter)
        g.addWidget(_muted(label, wrap=False), 0, 1)
        what = label.lower() if label.lower().endswith("folder") else label.lower() + " folder"
        if path is None:
            lab = QLabel(missing)
            lab.setStyleSheet(f"color: {theme.C['warn']}; font-weight: 600;")
            lab.setWordWrap(True)
            g.addWidget(lab, 1, 1)
            g.setColumnStretch(1, 1)
            return
        self.path = PathLabel(path, actions)
        self.path.setObjectName((name or "Path") + "Text")
        where = str(path)[: -len(path.name)] if path.name else str(path)
        self.parent_label = ElidedLabel(where)
        self.parent_label.setObjectName((name or "Path") + "Parent")
        self.parent_label.setStyleSheet(f"QLabel {{ color: {theme.C['muted']}; font-size: 12px; }}")
        self.parent_label.setToolTip(str(path))
        copy_b = tool_button("copy", f"Copy the path ({what})", (name or "Path") + "Copy")
        open_b = tool_button("folder-open", "Open in Explorer", (name or "Path") + "Open")
        self.copy_b, self.open_b = copy_b, open_b
        copy_b.clicked.connect(lambda: (self.path.copy(), self._ticked(), self.copied.emit(what)))
        open_b.clicked.connect(lambda: self.open.emit(str(path)))
        g.addWidget(self.path, 1, 1)
        g.addWidget(self.parent_label, 2, 1)
        col = 2
        if delete is not None:
            d = self.delete_b = tool_button("trash-can", f"Delete {what}…", (name or "Path") + "Delete")
            d.setIcon(theme.icon("trash-can", theme.C["bad"], 16))
            d.setStyleSheet(f"QToolButton:hover {{ background: {theme.C['bad_bg']}; }}")
            d.clicked.connect(delete)
            g.addWidget(d, 0, col, 3, 1, Qt.AlignmentFlag.AlignVCenter)
            col += 1
        g.addWidget(copy_b, 0, col, 3, 1, Qt.AlignmentFlag.AlignVCenter)
        g.addWidget(open_b, 0, col + 1, 3, 1, Qt.AlignmentFlag.AlignVCenter)
        g.setColumnStretch(1, 1)

    TICK_MS = 1200

    def _ticked(self) -> None:
        """Copy says it's done: a green tick for a moment, then its icon."""
        b = self.copy_b
        b.setIcon(QIcon())
        b.setText("✓")
        b.setStyleSheet(f"QToolButton {{ background: {theme.C['done']}; color: white; border-radius: 4px;"
                        " font-weight: 700; padding: 2px 7px; }")

        def back() -> None:
            try:
                b.setText("")
                b.setStyleSheet("")
                b.setIcon(theme.icon("copy", theme.C["text"], 16))
            except RuntimeError:
                pass        # (the row went with a rebuilt panel)

        QTimer.singleShot(self.TICK_MS, back)

    def contextMenuEvent(self, e) -> None:
        """Right-click anywhere on the row: the path's menu."""
        if hasattr(self, "path"):
            self.path._menu(self.path.mapFromGlobal(e.globalPos()))


class JobRefFields(QObject):
    """The JobRef (typed with or without its prefix), the date and the name
    an output folder is named from, as lines of the build's facts (see
    :meth:`place`), with a warning under them when the JobRef is already used
    in the output root, or the JobRef or date can't be used. With ``inspect``
    (setup only: folder name -> FolderCheck), a folder using the JobRef that
    has no BuildStarted file says so, and why it isn't this build's; when it
    could be, **Use this folder** offers to claim it (``use``)."""

    changed = pyqtSignal()
    submit = pyqtSignal()              # Enter in a field
    left = pyqtSignal()                # Enter, or a changed field left
    use = pyqtSignal(str)              # Use this folder: its name

    def __init__(self, b: Build, naming: Naming, users, jobref: str, date: str, name: str,
                 parent=None, inspect=None) -> None:
        super().__init__(parent)
        self.b, self.naming, self.users, self.inspect = b, naming, users, inspect
        self._checks: dict = {}        # folder name -> FolderCheck (read once)
        self.claimable = ""            # the folder Use this folder would claim
        self.use_btn = button("Use this folder")
        self.use_btn.setObjectName("UseFolder")
        self.use_btn.setToolTip("Copy this build's BuildStarted file into it")
        self.use_btn.clicked.connect(lambda: self.use.emit(self.claimable))
        self.jobref = self._edit(jobref, "JobRefEdit")
        self.jobref.setPlaceholderText(naming.blank_jobref)
        self.date = self._edit(date, "DateEdit")
        self.date.setPlaceholderText(naming.date)
        self.name = self._edit(name, "NameEdit")
        self.warning = QLabel()
        self.warning.setObjectName("JobRefWarning")
        self.warning.setWordWrap(True)
        self.warning_row = row(self.warning, self.use_btn, stretch_at=0)
        self._update()

    def _edit(self, text: str, obj: str) -> QLineEdit:
        e = QLineEdit(text)
        e.setObjectName(obj)
        e.textChanged.connect(self._update)
        e.returnPressed.connect(self.submit)
        e.editingFinished.connect(self.left)
        return e

    def edits(self) -> list[QLineEdit]:
        return [self.jobref, self.date, self.name]

    def setToolTip(self, tip: str) -> None:
        for e in self.edits():
            e.setToolTip(tip)

    def place(self, g: QGridLayout, row: int) -> None:
        """Into the facts grid: labels on ``row``, the fields under them
        (JobRef, Date, then Name across the rest), the warning under those."""
        g.addWidget(_muted("JobRef", wrap=False), row, 0)
        g.addWidget(_muted("Date", wrap=False), row, 1)
        g.addWidget(_muted("Name", wrap=False), row, 2, 1, 2)
        g.addWidget(self.jobref, row + 1, 0)
        g.addWidget(self.date, row + 1, 1)
        g.addWidget(self.name, row + 1, 2, 1, 2)
        g.addWidget(self.warning_row, row + 2, 0, 1, 4)

    def value(self) -> tuple[str, str, str]:
        """(JobRef as typed, name, date)."""
        return self.jobref.text(), self.name.text().strip(), self.date.text().strip()

    def _problems(self) -> tuple[str, str]:
        """Why the JobRef, and the date, can't be used ("" for fine)."""
        out = []
        for check, e in ((self.naming.normalise, self.jobref), (self.naming.normalise_date, self.date)):
            try:
                check(e.text())
                out.append("")
            except ValueError as exc:
                out.append(str(exc))
        return out[0], out[1]

    def problem(self) -> str:
        """Why these can't be used ("" if they can)."""
        return next((x for x in self._problems() if x), "")

    def repeats(self) -> list[str]:
        """The other output folders already using this JobRef."""
        try:
            jr = self.naming.normalise(self.jobref.text())
        except ValueError:
            return []
        own = self.b.output_dir.name if self.b.output_dir is not None else None
        return [n for n in self.users(jr) if n != own] if jr else []

    def _check(self, name: str):
        if self.inspect is None:
            return None
        if name not in self._checks:
            self._checks[name] = self.inspect(name)
        return self._checks[name]

    def _used_text(self, jr: str, used: list[str]) -> str:
        """The warning for a JobRef in use: plain for folders that are
        builds', and for an export with no BuildStarted file, what's in it
        (so a folder the app couldn't tie to a build says why)."""
        plain, notes, could_be = [], [], []
        for n in used:
            chk = self._check(n)
            if chk is None or chk.has_build_started:
                plain.append(n)
                continue
            if not chk.source:
                why = "and no DataHUB log"
            elif exported_from(self.b, chk.source):
                why = "; its DataHUB log is from this build"
            else:
                why = f"; exported from {html.escape(chk.source_name)}"
            notes.append(f"<b>{html.escape(n)}</b> has no BuildStarted file {why}".replace(" ;", ";"))
            if not chk.source or exported_from(self.b, chk.source):
                could_be.append(n)
        self.claimable = could_be[0] if len(could_be) == 1 else ""
        lines = notes + ([f"<b>{jr}</b> already in use by {html.escape(', '.join(plain))}"] if plain else [])
        return "<br>".join(f"⚠&nbsp; {x}" for x in lines)

    def folder_name(self) -> str:
        jr, name, date = self.value()
        try:
            return self.naming.output_name(self.b.info, jr, name, date=date)
        except ValueError:
            return ""

    def _update(self, *_a) -> None:
        C = theme.C
        bad_jr, bad_date = self._problems()
        used = self.repeats()
        for e, line in ((self.jobref, C["bad"] if bad_jr else C["warn_line"] if used else ""),
                        (self.date, C["bad"] if bad_date else ""), (self.name, "")):
            e.setStyleSheet(f"QLineEdit {{ border:1px solid {line or C['drop_line']}; border-radius:5px;"
                            " padding:4px 7px; background: palette(base); }")
        bad = bad_jr or bad_date
        self.claimable = ""
        if bad:
            self.warning.setText(f"<span style='color:{C['bad']}'>⚠&nbsp; {html.escape(bad)}</span>")
        elif used:
            jr = self.naming.normalise(self.jobref.text())
            self.warning.setText(f"<span style='color:{C['warn']}'>{self._used_text(jr, used)}</span>")
        else:
            self.warning.setText("")
        self.warning.setVisible(bool(bad or used))
        self.warning_row.setVisible(bool(bad or used))
        self.use_btn.setVisible(bool(self.claimable))
        self.changed.emit()


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    t = min(max(t, 0.0), 1.0)
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _ramp(ms: float, start: float, end: float) -> float:
    """0 before ``start``, 1 after ``end``, eased in between."""
    if ms <= start:
        return 0.0
    if ms >= end:
        return 1.0
    x = (ms - start) / (end - start)
    return x * x * (3 - 2 * x)


class ActionButton(QPushButton):
    """The panel's main action, full width. :meth:`confirm` says the action
    is done: the button blends to green as its label fades into the done
    text, a tick draws itself in, it holds, then it blends back to (maybe a
    new) action. Clicks wait till it's back. With Windows' animation effects
    turned off (theme.animations_on), it shows the done state, still, for
    the same time."""

    # The timeline (ms): colour in, old label out, done text in, tick drawn,
    # hold, then back.
    COLOUR_IN, OLD_OUT, DONE_IN, TICK = (0, 180), (0, 120), (90, 260), (140, 420)
    BACK = 250

    def __init__(self, text: str, compact: bool = False, icon: str = "launch") -> None:
        super().__init__(text)
        self.compact = compact
        self.setProperty("primary", True)
        if compact:
            # A button's size, as the Folders popup's (while it says it's
            # done it takes its whole row, then back)
            self.setStyleSheet(chrome.PRIMARY_QSS)
            self.setIcon(theme.icon(icon, "#ffffff"))
        else:
            self.setMinimumHeight(40)
            self.setStyleSheet("font-size: 14px;")
        self._min_w = self.minimumWidth()
        self._hid: list[QWidget] = []
        self.anim: QVariantAnimation | None = None
        self._from = self._done = self._next = ""

    def confirm(self, done: str, total_ms: int, elapsed_ms: float = 0, from_text: str = "") -> None:
        """Play the done state (``elapsed_ms`` in already: the panel was
        rebuilt part way), from ``from_text`` (the label before; default its
        own) back to its own label."""
        self._next = self.text()
        self._from = from_text or self._next
        self._done = done
        if self.compact:
            self._take_row(True)
        self.setText(f"✓  {done}")          # (what it says: tests, screen readers)
        self.setEnabled(False)
        self.anim = QVariantAnimation(self)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(float(total_ms))
        self.anim.setDuration(max(1, int(total_ms)))
        self.anim.valueChanged.connect(lambda _v: self.update())
        self.anim.finished.connect(self._finished)
        self.anim.start()
        if elapsed_ms > 0:
            self.anim.setCurrentTime(min(int(elapsed_ms), int(total_ms)))
        self.update()

    def _finished(self) -> None:
        self.anim = None
        self.setText(self._next)
        self.setEnabled(True)
        if self.compact:
            self._take_row(False)
        self.update()

    def _take_row(self, on: bool) -> None:
        """Compact: the whole row while it says it's done (the buttons beside
        it hidden meanwhile), so a long "done" fits without pushing the
        panel wider; then back."""
        row_w = self.parentWidget()
        if on:
            if row_w is None:
                return
            self._hid = [w for w in row_w.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                         if w is not self and w.isVisible()]
            for w in self._hid:
                w.hide()
            self.setMinimumWidth(max(self._min_w, row_w.width()))
        else:
            for w in self._hid:
                try:
                    w.show()
                except RuntimeError:
                    pass
            self._hid = []
            self.setMinimumWidth(self._min_w)

    def frame_at(self, ms: float) -> tuple[float, float, float, float, float]:
        """At ``ms`` in: (how green, the old label's, the done text's
        opacity, how much of the tick is drawn, the next label's opacity)."""
        if not theme.animations_on():
            return 1.0, 0.0, 1.0, 1.0, 0.0
        total = float(self.anim.endValue()) if self.anim is not None else float(CONFIRM_MS)
        back_at = total - self.BACK
        back = _ramp(ms, back_at, total)
        return (_ramp(ms, *self.COLOUR_IN) * (1 - back), 1 - _ramp(ms, *self.OLD_OUT),
                _ramp(ms, *self.DONE_IN) * (1 - _ramp(ms, back_at, back_at + 120)),
                _ramp(ms, *self.TICK), _ramp(ms, back_at + 80, total))

    def paintEvent(self, e) -> None:
        if self.anim is None:
            super().paintEvent(e)
            return
        colour_t, old_a, done_a, tick_t, next_a = self.frame_at(float(self.anim.currentValue() or 0.0))
        blue, green = self.palette().color(QPalette.ColorRole.Highlight), QColor(theme.C["done"])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(blue, green, colour_t))
        radius = 6 if self.compact else 4
        p.drawRoundedRect(r, radius, radius)
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        white = QColor("#ffffff")
        fm = p.fontMetrics()

        def label(text: str, alpha: float, dx: float = 0) -> None:
            if alpha <= 0:
                return
            c = QColor(white)
            c.setAlphaF(alpha)
            p.setPen(c)
            p.drawText(r.translated(dx, 0), Qt.AlignmentFlag.AlignCenter, text)

        label(self._from, old_a)
        label(self._next, next_a)
        if done_a > 0:
            tick_w = 14 + 8
            dx = tick_w / 2
            label(self._done, done_a, dx)
            x0 = r.center().x() - fm.horizontalAdvance(self._done) / 2 + dx - tick_w
            y = r.center().y()
            pts = [QPointF(x0, y), QPointF(x0 + 4.5, y + 4.5), QPointF(x0 + 13, y - 5)]
            path = QPainterPath(pts[0])
            first = QLineF(pts[0], pts[1]).length()
            second = QLineF(pts[1], pts[2]).length()
            drawn = tick_t * (first + second)
            if drawn <= first:
                path.lineTo(QLineF(pts[0], pts[1]).pointAt(drawn / first))
            else:
                path.lineTo(pts[1])
                path.lineTo(QLineF(pts[1], pts[2]).pointAt((drawn - first) / second))
            c = QColor(white)
            c.setAlphaF(done_a)
            pen = QPen(c, 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if drawn > 0:
                p.drawPath(path)
        p.end()


def status_bar(b: Build) -> QWidget | None:
    """Printing, Exporting, Stalled and Incomplete: how far, and what's wrong
    (the panel, under its title; the Folders popup, live)."""
    e = b.export
    if b.status == "Printing":
        return vbox(QLabel(f"<b>Printing: {b.done} of {b.total}</b> layers"),
                    progress(b.done, b.total, theme.bar_colour("Printing")))
    if b.status == "Exporting":
        left = f"  ·  about {max(1, round(b.eta.total_seconds() / 60))} min left" if b.eta else ""
        box = vbox(QLabel(f"<b>Exporting: {b.done} of {b.total}</b> layers{left}"),
                   progress(b.done, b.total, theme.C["accent"]))
        box.setProperty("bar", "exporting")
        return box
    if b.status == "Stalled":
        idle = ""
        if e is not None and e.last_update is not None:
            minutes = (datetime.now(timezone.utc) - e.last_update).total_seconds() / 60
            idle = f", no progress for {round(minutes)} min"
        head, _, rest = b.stall_note.partition(". ")
        box = callout("warn", f"Stalled at {b.done} of {b.total} layers{idle}",
                      f"{head}. {rest}" if rest else head)
        box.layout().addWidget(progress(b.done, b.total, theme.bar_colour("Stalled")))
        box.setProperty("bar", "stalled")
        return box
    if b.status == "Incomplete":
        n = len(b.missing)
        box = callout("bad", f"{n} layer{'s' if n != 1 else ''} with no packets",
                      f"Layers {format_layers(b.missing)}. {b.done} of {b.total} exported"
                      + (f", finished {_when(e.last_update)}" if e is not None and e.last_update else "")
                      + ".")
        box.setProperty("bar", "incomplete")
        return box
    return None


class DetailPanel(QScrollArea):
    """The selected build. Printing: what's printed so far, nothing to do yet.
    Not set up: a setup page (its JobRef and name, then Create output folder).
    From Ready for DataHUB on: its information, the folders, the QuantAM files
    once it's exporting, and Open in AMPM Viewer once it's exported."""

    set_up = pyqtSignal(str, str, str)  # JobRef as typed, name, date: make the output folder
    rename = pyqtSignal(str, str, str)  # JobRef as typed, name, date: rename it (Ready only)
    generator = pyqtSignal()
    open_path = pyqtSignal(str)
    copied = pyqtSignal(str)            # which path was copied
    delete_output = pyqtSignal()        # Delete output folder... (its right-click menu)
    copy_quantam = pyqtSignal()         # Copy QuantAM files (from a folder sharing its JobRef)
    pop_out = pyqtSignal()              # the Folders card's pop-out icon: the Folders popup
    monitor = pyqtSignal()              # the Folders card's Open DataHUB Monitor
    remove_quantam = pyqtSignal(str)    # the bin on a QuantAM line: "csv" or "stl"
    copy_started = pyqtSignal()         # copy the BuildStarted file into the output folder
    use_folder = pyqtSignal(str)        # make this output folder (no BuildStarted file) the build's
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
        self.users = lambda _jr: []     # JobRef -> the output folders using it (the window's)
        self.inspect = lambda _name: None   # output folder name -> FolderCheck (the window's)
        # build -> (folder, files) it could take its QuantAM files from (the window's)
        self.quantam_from = lambda _b: None
        self.fields: JobRefFields | None = None
        self.action: QPushButton | None = None     # the panel's main button, if it has one
        self.confirming: dict = {}      # build key -> (text, until): its action button says it's done
        self._renaming = False
        self._shown = None
        self.show_build(None)

    # -- drops anywhere on the panel ----------------------------------------
    def _drop_area(self):
        d = self.findChild(QLabel, "DropArea")
        return d if isinstance(d, DropArea) else None

    def dragEnterEvent(self, e) -> None:
        if self.build is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()
            d = self._drop_area()
            if d is not None:
                d.arm([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def dragMoveEvent(self, e) -> None:
        if self.build is not None and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:
        d = self._drop_area()
        if d is not None:
            d.arm(None)

    def dropEvent(self, e) -> None:
        d = self._drop_area()
        if d is not None:
            d.arm(None)
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if files:
            self.dropped.emit(files)
            e.acceptProposedAction()

    # -- content ---------------------------------------------------------------
    def _state(self, b: Build | None):
        """What the panel shows of ``b``: unchanged, it isn't rebuilt (so a
        refresh doesn't take away what's being typed)."""
        if b is None:
            return None
        e = b.export
        return (b.key, b.status, b.output_dir, b.input_dir, b.done, b.total, tuple(b.badges),
                tuple(b.missing), b.stall_note, b.eta and round(b.eta.total_seconds() / 60),
                b.no_build_started, e and (e.parts_csv, e.stl, e.datastore, e.last_update),
                b.csv_check, self.refusal.get(b.key), self.copying.get(b.key))

    def show_build(self, b: Build | None, force: bool = False, reset: bool = False) -> None:
        """Show ``b`` (rebuilt only when what's shown has changed, or
        ``force``); ``reset`` puts the JobRef fields back to the build's own."""
        state = self._state(b)
        if not force and state is not None and state == self._shown:
            self.build = b
            return
        keep = None
        same = self.build is not None and b is not None and b.key == self.build.key
        if self.fields is not None and same and not reset and b.output_dir == self.build.output_dir:
            keep = self.fields.value()
        # The field being typed in keeps the focus (Tab after a rename, say).
        focused = QApplication.focusWidget()
        refocus = (focused.objectName() if same and self.fields is not None and focused is not None
                   and focused in self.fields.edits() else "")
        self.build, self._shown, self.fields, self.action = b, state, None, None
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(12)
        if b is None:
            v.addWidget(_muted("Select a build."))
        else:
            self._header(v, b)
            if b.status == "Printing":
                self._printing(v, b)
            elif not b.set_up:
                self._setup(v, b, keep)
            else:
                self._info(v, b, keep)
        v.addStretch(1)
        self.setWidget(w)
        if refocus and self.fields is not None:
            again = next((e for e in self.fields.edits() if e.objectName() == refocus), None)
            if again is not None:
                again.setFocus()
                again.selectAll()
        self.shown.emit()

    def needed_width(self) -> int:
        """The width the panel needs to show its build without scrolling
        sideways (room kept for the scroll bar down the side)."""
        w = self.widget()
        if w is None:
            return 0
        return (w.minimumSizeHint().width() + 2 * self.frameWidth()
                + self.verticalScrollBar().sizeHint().width())

    # -- the parts -----------------------------------------------------------------
    def _header(self, v: QVBoxLayout, b: Build) -> None:
        """Title and status, machine and start, the status's bar, any badges."""
        fg, bg = theme.PILL[b.status]
        # Its JobRef and name: the output folder's once set up, the build data folder's before.
        jobref, name = (b.jobref, b.folder_name) if b.set_up else (b.job, b.suggested_name())
        text = (f"{html.escape(jobref or '-')}&nbsp; <span style='font-weight:400'>"
                f"{html.escape(breakable(name))}</span>")
        title = QLabel(text)
        title.setObjectName("BuildTitle")
        title.setWordWrap(True)
        pill = QLabel(b.status)
        pill.setObjectName("StatusPill")
        pill.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:2px 10px; font-weight:600;")
        top = QWidget()
        h = QHBoxLayout(top)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addWidget(title, 1)
        h.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
        v.addWidget(top)
        sub = f"{self.settings.machine(b.info.serial)} ({b.info.serial})  ·  started " \
              f"{b.info.start_local.strftime('%d %b %Y %H:%M')}"
        v.addWidget(_muted(sub))
        bar = self._status_bar(b)
        if bar is not None:
            v.addWidget(bar)
        for badge in b.badges:
            if b.status == "Not set up" and badge.startswith("Repeated JobRef"):
                continue        # (the JobRef field below says so, as it's typed)
            v.addWidget(self._badge(b, badge))

    def _status_bar(self, b: Build) -> QWidget | None:
        return status_bar(b)

    def _badge(self, b: Build, badge: str) -> QFrame:
        head, _, rest = badge.partition(": ")
        box = callout("warn", head, rest[:1].upper() + rest[1:] + "." if rest else "")
        if b.no_build_started and badge.startswith("The output folder has no BuildStarted"):
            copy_b = button("Copy BuildStarted file", primary=True)
            copy_b.setObjectName("CopyBuildStarted")
            copy_b.clicked.connect(self.copy_started)
            box.layout().addWidget(right(copy_b))
        if badge.startswith("Repeated JobRef") and b.set_up:
            shared = self.quantam_from(b)
            if shared is not None:
                folder, files = shared
                q = button("Copy QuantAM files")
                q.setObjectName("CopyQuantAM")
                q.setToolTip(f"From {folder.name} (the same .mtt): " + ", ".join(f.name for f in files))
                q.clicked.connect(self.copy_quantam)
                box.layout().addWidget(right(q))
        return box

    def _facts(self, b: Build, fields: JobRefFields | None = None, foot: QWidget | None = None) -> QFrame:
        """What the build is: its layers, spacing, height and parts, its
        .mtt with its print time and data size (export time once exported),
        and (once it's printed) its JobRef, date and name: ``fields`` to edit
        them, else as text. ``foot``: under a divider at its bottom (the
        setup page's Create output folder)."""
        facts = QFrame()
        facts.setObjectName("Facts")
        g = QGridLayout(facts)
        g.setContentsMargins(14, 10, 14, 10)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(2)
        i = b.info

        def value(text: str, obj: str = "") -> QLabel:
            lab = QLabel(text)
            lab.setStyleSheet("font-weight: 600;")
            lab.setWordWrap(True)
            if obj:
                lab.setObjectName(obj)
            return lab

        for c, (k, val) in enumerate([("Layers", str(i.layers)), ("Layer spacing", f"{i.spacing_mm:.3f} mm"),
                                      ("Build height", f"{i.height_mm:.2f} mm"), ("Parts", str(i.parts))]):
            g.addWidget(_muted(k), 0, c)
            g.addWidget(value(val), 1, c)
        g.setRowMinimumHeight(2, 8)
        g.addWidget(_muted(".mtt file"), 3, 0, 1, 2)
        g.addWidget(value(html.escape(breakable(i.mtt)) if i.mtt else "-", "MttName"), 4, 0, 1, 2)
        # Beside it: how long it printed, and how big its data is (until it's
        # exported: then how long the export took).
        printed = format_span(b.print_time)
        if b.status == "Printing" and b.print_time is not None:
            printed += " so far"
        second = (("Export time", format_span(b.export_time), "ExportTime")
                  if b.status in ("Incomplete", "Exported")
                  else ("Data size", format_size(b.data_size), "DataSize"))
        for c, (k, val, obj) in enumerate([("Print time", printed, "PrintTime"), second]):
            g.addWidget(_muted(k), 3, 2 + c)
            g.addWidget(value(val, obj), 4, 2 + c)
        if fields is not None or b.set_up:
            g.setRowMinimumHeight(5, 8)
        if fields is not None:
            g.setVerticalSpacing(4)
            fields.place(g, 6)
            fields.setParent(facts)         # (goes when the panel is rebuilt)
        elif b.set_up:
            g.addWidget(_muted("JobRef"), 6, 0)
            g.addWidget(_muted("Date"), 6, 1)
            g.addWidget(_muted("Name"), 6, 2, 1, 2)
            g.addWidget(value(b.jobref or "-", "JobRefText"), 7, 0)
            g.addWidget(value(b.folder_date or "-", "DateText"), 7, 1)
            g.addWidget(value(html.escape(breakable(b.folder_name)) or "-", "NameText"), 7, 2, 1, 2)
        if foot is not None:
            line = _divider()
            line.setStyleSheet(f"QFrame {{ background: {theme.C['drop_line']}; }}")   # (on the facts' grey)
            g.setRowMinimumHeight(9, 6)
            g.addWidget(line, 10, 0, 1, 4)
            g.setRowMinimumHeight(11, 4)
            g.addWidget(foot, 12, 0, 1, 4)
        for c in range(4):
            g.setColumnStretch(c, 1)
        return facts

    def _path_row(self, label: str, path: Path | None, missing: str, name: str, actions=(),
                  delete=None) -> PathRow:
        r = PathRow(label, path, missing, name, actions, delete)
        r.open.connect(self.open_path)
        r.copied.connect(self.copied)
        return r

    def _data_row(self, b: Build) -> PathRow:
        return self._path_row("Build data", b.input_dir, "", "DataFolder")

    def _big_button(self, v: QVBoxLayout, text: str, name: str) -> QPushButton:
        """The panel's one main action, full width at its bottom."""
        go = ActionButton(text)
        go.setObjectName(name)
        v.addSpacing(4)
        v.addWidget(go)
        self.action = go
        QTimer.singleShot(0, lambda key=self.build.key: self._show_confirm(key))
        return go

    # -- "done" on the action button -------------------------------------------------
    def confirm(self, key, text: str, from_text: str = "") -> None:
        """Say on the build's action button that what it did is done ("✓ Output
        folder created"), in green, for a moment (see :class:`ActionButton`);
        then the button is its next action again. Clicks wait till then (so a
        double click can't start the next action). Lasts through the panel
        being rebuilt; ``from_text``: the label it was clicked as, when the
        panel will have a new button by then (Create output folder)."""
        self.confirming[key] = (text, time.monotonic(), from_text)
        self._show_confirm(key)

    def _show_confirm(self, key) -> None:
        go = self.action
        item = self.confirming.get(key)
        if go is None or item is None or self.build is None or self.build.key != key:
            return
        try:
            go.objectName()
        except RuntimeError:            # (deleted with an old panel)
            return
        text, started, from_text = item
        elapsed = (time.monotonic() - started) * 1000
        if elapsed >= CONFIRM_MS:
            self.confirming.pop(key, None)
            return
        if go.anim is not None:
            return
        go.confirm(text, CONFIRM_MS, elapsed, from_text)

    def _printing(self, v: QVBoxLayout, b: Build) -> None:
        v.addWidget(self._facts(b))
        v.addWidget(section("Folders", self._data_row(b), "folders"))

    def _setup(self, v: QVBoxLayout, b: Build, keep) -> None:
        naming = self.settings.naming()
        jr, name, date = keep or (b.suggested_jobref(), b.suggested_name(), b.suggested_date())
        self.fields = JobRefFields(b, naming, self.users, jr, date, name, inspect=self.inspect)
        self.fields.use.connect(self.use_folder)
        # Create output folder at the facts card's foot, under the JobRef, Date
        # and Name it uses (2026-12-14, S2); its "done" plays on the Folders
        # card's Generator button that follows.
        go = ActionButton("Create output folder", compact=True, icon="folder")
        go.setObjectName("SetUp")
        self.action = go
        QTimer.singleShot(0, lambda key=b.key: self._show_confirm(key))
        v.addWidget(self._facts(b, self.fields, right(go)))
        v.addWidget(section("Folders", self._data_row(b), "folders"))
        go.clicked.connect(lambda: self.set_up.emit(*self.fields.value()))
        self.fields.submit.connect(go.click)
        self.fields.changed.connect(lambda: go.setEnabled(not self.fields.problem()))
        go.setEnabled(not self.fields.problem())

    def _info(self, v: QVBoxLayout, b: Build, keep) -> None:
        if b.status == "Ready for DataHUB":
            naming = self.settings.naming()
            jr, name, date = keep or (b.jobref, b.folder_name, b.folder_date or naming.date_text(b.info))
            self.fields = JobRefFields(b, naming, self.users, jr, date, name)
            # A change renames the output folder as soon as it's made: Enter,
            # or leaving the field (only until DataHUB exports into it).
            self.fields.setToolTip("Renames the folder")
            self.fields.left.connect(lambda f=self.fields, b=b: self._renamed(f, b))
        v.addWidget(self._facts(b, self.fields))
        rows = [self._data_row(b),
                self._path_row("Output", b.output_dir, "", "OutputFolder",
                               [("Delete output folder…", self.delete_output.emit)] if can_delete(b) else [],
                               delete=self.delete_output.emit if can_delete(b) else None)]
        body = vbox(*rows)
        body.layout().setSpacing(10)
        if b.status in POP_OUT:
            # DataHUB's two programs at the card's foot (as in the Folders
            # popup): Monitor plain, Generator the panel's main action (its
            # "done" shows there).
            mon = QPushButton("Open DataHUB Monitor")
            mon.setObjectName("Monitor")
            mon.setIcon(theme.icon("launch", theme.C["text"]))
            mon.clicked.connect(self.monitor)
            gen = ActionButton("Open DataHUB Generator", compact=True)
            gen.setObjectName("Generator")
            gen.clicked.connect(self.generator)
            self.action = gen
            QTimer.singleShot(0, lambda key=b.key: self._show_confirm(key))
            body.layout().addWidget(_divider())
            buttons = QWidget()
            h = QHBoxLayout(buttons)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(mon)
            h.addStretch(1)
            h.addWidget(gen)
            body.layout().addWidget(buttons)
        tools = []
        if b.status in POP_OUT:
            pop = tool_button("launch", "Pop out: the folders in a small window that stays on top,"
                              " for DataHUB Generator", "PopOut")
            pop.clicked.connect(self.pop_out)
            tools.append(pop)
        v.addWidget(section("Folders", body, "folders", tools))
        if b.status in ("Exporting", "Stalled", "Incomplete", "Exported"):
            v.addWidget(self._quantam(b))
        if b.status == "Exported" and not b.no_build_started:
            self._big_button(v, "Open in AMPM Viewer", "OpenViewer").clicked.connect(self.viewer)

    def _renamed(self, fields: JobRefFields, b: Build) -> None:
        if self.fields is not fields or self._renaming:
            return              # (an old panel's field, or already at it)
        if fields.problem() or fields.folder_name() in ("", b.output_dir.name):
            return
        self._renaming = True
        values = fields.value()

        def go():       # after the field's own signal: the rename rebuilds the panel
            try:
                self.rename.emit(*values)
            finally:
                self._renaming = False

        QTimer.singleShot(0, go)

    def _quantam(self, b: Build) -> QFrame:
        e = b.export
        C = theme.C
        lines = []

        def line(mark, colour, name, info, remove: str = "", file: Path | None = None):
            lab = QLabel(f"<span style='color:{colour};font-weight:600'>{mark}</span>&nbsp; {name}"
                         f"&nbsp;&nbsp;<span style='color:{colour if mark == '✗' else C['muted']}'>{info}</span>")
            if not remove:
                return lab
            # a red bin, as the output folder's Delete
            x = tool_button("trash-can", f"Remove {file.name}", "Remove" + remove.capitalize())
            x.setIcon(theme.icon("trash-can", theme.C["bad"], 16))
            x.setStyleSheet(f"QToolButton:hover {{ background: {theme.C['bad_bg']}; }}")
            x.clicked.connect(lambda: self.remove_quantam.emit(remove))
            r = row(lab, x, stretch_at=0)
            r.label = lab                     # (its text, for tests)
            return r

        chk = b.csv_check
        if e is None or e.parts_csv is None:
            lines.append(line("-", C["muted"], "Parts CSV", "none"))
        elif chk is not None and not chk.ok:
            csv_line = line("✗", C["bad"], "Parts CSV", f"{chk.passed}/{chk.total} parts", "csv", e.parts_csv)
            csv_line.label.setToolTip("Parts CSV mismatch: " + "; ".join(chk.problems))
            lines.append(csv_line)
        else:
            n = f"{chk.passed}/{chk.total} parts" if chk is not None else e.parts_csv.name
            lines.append(line("✓", C["ok"], "Parts CSV", n, "csv", e.parts_csv))
        if e is not None and e.stl is not None:
            supports = e.stl.stem.lower().endswith("_s")
            lines.append(line("✓", C["ok"], "STL", "supports" if supports else e.stl.name, "stl", e.stl))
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
        return section("QuantAM files (optional)", vbox(*lines), "quantam")
