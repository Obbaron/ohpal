"""The Folders popup: a build's two folders in a small window that stays on
top, for copying them into DataHUB Generator (the Folders card's pop-out
icon; 2026-12-14).

It's pinned to the build it was opened for, whatever is selected in the
list, and follows that build: a renamed folder, and once DataHUB starts,
the export's progress under its title ("live"). Its buttons stay as they
are throughout: Open DataHUB Monitor (plain) on the left, Open DataHUB
Generator (accented) on the right, for as long as it's open. The output
folder has the Folders card's bin icon too (Delete output folder, for this
build; not while DataHUB is exporting into it). One at a time.
"""
from __future__ import annotations

import html

from ohpal.ampm.datahub import Build
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import chrome, theme, uistate
from .panel import PathRow, breakable, can_delete, status_bar


class FoldersPopup(chrome.DraggableCard, QWidget):
    """Always on top, frameless, dragged by its title or background."""

    generator = pyqtSignal()
    monitor = pyqtSignal()
    open_path = pyqtSignal(str)
    copied = pyqtSignal(str)
    delete = pyqtSignal(object)          # Delete output folder: this build's key

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # A tool window: on top of DataHUB Generator, no taskbar button of its
        # own, and not minimised with the main window.
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Folders")
        self.key = None
        self._shown = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("Card")
        self.frame.setStyleSheet("#Card { background: palette(window); border: 1px solid palette(mid);"
                                 " border-radius: 10px; }")
        outer.addWidget(self.frame)
        self.lay = QVBoxLayout(self.frame)
        self.lay.setContentsMargins(16, 12, 12, 14)
        self.lay.setSpacing(10)
        self.body: QWidget | None = None
        self.setFixedWidth(480)

    def closeEvent(self, e) -> None:
        """Where it was, for next time."""
        s = uistate.store()
        s.setValue("popup/pos", self.pos())
        s.sync()
        super().closeEvent(e)

    def state(self, b: Build):
        eta = round(b.eta.total_seconds() / 60) if b.eta else None
        return (b.key, b.status, b.done, b.total, eta, b.stall_note, b.input_dir, b.output_dir,
                b.jobref, b.folder_name)

    def show_build(self, b: Build) -> None:
        """Show ``b`` (rebuilt only when what it shows has changed)."""
        self.key = b.key
        state = self.state(b)
        if state == self._shown:
            return
        self._shown = state
        if self.body is not None:
            self.lay.removeWidget(self.body)
            self.body.setParent(None)      # (gone now, not just when deleted)
            self.body.deleteLater()
        self.body = w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        v.addWidget(self._title(b))
        bar = status_bar(b) if b.status != "Printing" else None
        if bar is not None:
            bar.setObjectName("PopupBar")
            v.addWidget(bar)
        for label, path, name in (("Build data folder", b.input_dir, "PopupData"),
                                  ("Output folder", b.output_dir, "PopupOutput")):
            if path is None:
                continue
            out = name == "PopupOutput"
            r = PathRow(label, path, "", name,
                        delete=(lambda _=False, k=b.key: self.delete.emit(k)) if out and can_delete(b) else None)
            r.open.connect(self.open_path)
            r.copied.connect(self.copied)
            v.addWidget(r)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"QFrame {{ background: {theme.C['border']}; }}")
        v.addWidget(line)
        gen = QPushButton("Open DataHUB Generator")
        gen.setObjectName("PopupGenerator")
        mon = QPushButton("Open DataHUB Monitor")
        mon.setObjectName("PopupMonitor")
        gen.clicked.connect(self.generator)
        mon.clicked.connect(self.monitor)
        # The same in every state: Monitor plain on the left, Generator accented
        # on the right (2026-12-14: nothing moves when the export starts).
        gen.setStyleSheet(chrome.PRIMARY_QSS)
        gen.setIcon(theme.icon("launch", "#ffffff"))
        mon.setIcon(theme.icon("launch", theme.C["text"]))
        buttons = QWidget()
        h = QHBoxLayout(buttons)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(mon)
        h.addStretch(1)
        h.addWidget(gen)
        v.addWidget(buttons)
        self.lay.addWidget(w)
        self.adjustSize()

    def _title(self, b: Build) -> QWidget:
        jobref, name = (b.jobref, b.folder_name) if b.set_up else (b.job, b.suggested_name())
        t = QLabel(f"<b>{html.escape(jobref or '-')}</b>&nbsp; {html.escape(breakable(name))}")
        t.setObjectName("PopupTitle")
        t.setStyleSheet("font-size: 16px;")
        t.setWordWrap(True)
        fg, bg = theme.PILL[b.status]
        pill = QLabel(b.status)
        pill.setObjectName("PopupPill")
        pill.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:2px 10px; font-weight:600;")
        close = QToolButton()
        close.setObjectName("PopupClose")
        close.setToolTip("Close")
        close.setAutoRaise(True)
        close.setIcon(theme.icon("close", theme.C["muted"]))
        close.setIconSize(QSize(16, 16))
        close.clicked.connect(self.close)
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.addWidget(t, 1)
        h.addWidget(pill, 0, Qt.AlignmentFlag.AlignTop)
        h.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        return w
