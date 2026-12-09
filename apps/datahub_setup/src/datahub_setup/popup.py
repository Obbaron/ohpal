"""DataHUB paths: the two folders to paste into DataHUB Generator, each with
Copy, and the values to check there. Non-modal and on top, so you can switch
to the Generator and back; it closes itself when the export starts."""
from __future__ import annotations

from ohpal.ampm.datahub import Build
from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import chrome, theme
from .panel import _muted, button, row

COPIED_MS = 2000


class PathsPopup(chrome.DraggableCard, QWidget):
    """A card with its own close button (no native title bar); drag it by
    its title or background."""

    generator = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("DataHUB paths")
        self.key = None
        self._copy: list[QPushButton] = []
        self.v, self.title = chrome.card(
            self, "DataHUB paths", closable=True,
            flags=Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(780, 440)

    def set_build(self, b: Build) -> None:
        self.key = b.key
        self.setWindowTitle(f"DataHUB paths - {b.job or b.name}")
        while self.v.count():
            item = self.v.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._copy = []
        self.title.setText(f"DataHUB paths  <span style='font-weight:400;color:{theme.C['muted']}'>"
                           f"{b.job} {b.name}</span>")
        self.v.addWidget(_muted("Paste these into DataHUB Generator. This window stays on top."))
        self.v.addWidget(self._path_row(1, "Build Data Folder", str(b.input_dir or "")))
        self.v.addWidget(self._path_row(2, "Output Folder", str(b.output_dir or "")))
        check = QFrame()
        check.setObjectName("CheckBox")
        c = QVBoxLayout(check)
        c.setContentsMargins(12, 10, 12, 10)
        c.setSpacing(4)
        c.addWidget(QLabel("<b>Check DataHUB shows</b>"))
        i = b.info
        c.addWidget(QLabel(f"Layer spacing <b>{i.spacing_mm:.3f} mm</b>   ·   Build height "
                           f"<b>{i.height_mm:.2f} mm</b>   ·   Number of lasers <b>1</b>"))
        c.addWidget(_muted("Then Configure ▸ tick Export Packets ▸ Review ▸ Start. "
                           "This window closes when the export starts."))
        self.v.addWidget(check)
        gen = button("Open DataHUB Generator", primary=True)
        gen.clicked.connect(self.generator)
        self.v.addWidget(row(QWidget(), gen, stretch_at=0))

    def _path_row(self, n: int, label: str, path: str) -> QFrame:
        box = QFrame()
        box.setObjectName("PathBox")
        g = QVBoxLayout(box)
        g.setContentsMargins(12, 10, 12, 10)
        g.setSpacing(6)
        g.addWidget(QLabel(f"<b>{n}.  {label}</b>"))
        field = QLineEdit(path)
        field.setReadOnly(True)
        field.setCursorPosition(0)
        field.setStyleSheet("QLineEdit { font-family: Consolas, 'DejaVu Sans Mono', monospace; font-size: 12px;"
                            f" border: 1px solid {theme.C['drop_line']}; border-radius: 5px; padding: 4px 6px; }}")
        copy = button("Copy", primary=True)
        copy.setObjectName(f"Copy{n}")
        copy.setFixedWidth(96)
        copy.clicked.connect(lambda _=False, p=path, b=copy: self._copied(p, b))
        copy.setEnabled(bool(path))
        folder = QToolButton()
        folder.setIcon(theme.icon("folder"))
        folder.setToolTip("Open in File Explorer")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
        folder.setEnabled(bool(path))
        self._copy.append(copy)
        g.addWidget(row(field, copy, folder, stretch_at=0))
        return box

    def _copied(self, path: str, b: QPushButton) -> None:
        QGuiApplication.clipboard().setText(path)
        for other in self._copy:
            self._style(other, False)
        self._style(b, True)
        QTimer.singleShot(COPIED_MS, lambda: self._style(b, False))

    def _style(self, b: QPushButton, copied: bool) -> None:
        try:
            b.setText("Copied ✓" if copied else "Copy")
            C = theme.C
            b.setStyleSheet(f"QPushButton {{ background:{C['ok_bg']}; color:{C['ok']}; border:1px solid "
                            f"{C['ok_line']}; border-radius:5px; padding:5px 14px; font-weight:600; }}"
                            if copied else "")
        except RuntimeError:   # closed meanwhile
            pass
