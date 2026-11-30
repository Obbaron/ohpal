"""A frameless-card message box matching the app's dialog styling.

The native ``QMessageBox`` has its own window chrome and sits apart from the
in-app dialogs (calculation, filter, export, …). ``CardMessage`` mirrors their
look — a frameless rounded card, a bold title, and an accent primary button —
so confirmations and notices (new-build overwrite, "create a DataStore?", …)
read as part of the same family.

Use the module helpers rather than the class directly:

    if ask(parent, "DataStore", "Overwrite it?", ok_text="Overwrite"):
        ...
    tell(parent, "Part assignment", "Not implemented yet.")
    tell(parent, "Excel created", "", path=out)   # the file, and Open folder
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QFontMetrics, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from .card import DraggableCard

# Mirror of derive_dialog._PRIMARY_QSS — accent primary button via palette roles.
_PRIMARY_QSS = (
    "QPushButton { background: palette(highlight); color: palette(highlighted-text);"
    " border: none; padding: 6px 20px; border-radius: 6px; font-weight: 600; }"
    "QPushButton:hover { background: palette(link); }"
    "QPushButton:disabled { background: palette(midlight); color: palette(mid); }"
)


def reveal(path) -> None:
    """Open the folder holding ``path`` in Explorer / Finder, with the file
    selected where the system can do that (else just the folder)."""
    p = Path(path)
    try:
        if sys.platform == "win32" and p.exists():
            # (one string: Explorer wants /select,"path" exactly)
            subprocess.Popen(f'explorer /select,"{os.path.normpath(p)}"')
            return
        if sys.platform == "darwin" and p.exists():
            subprocess.Popen(["open", "-R", str(p)])
            return
    except OSError:
        pass
    folder = p if p.is_dir() else p.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class CardMessage(DraggableCard, QDialog):
    """A frameless-card confirm / notice dialog.

    ``confirm=True`` shows an accent primary button plus a secondary one and
    returns via ``exec()`` (Accepted / Rejected); otherwise it's a single-button
    acknowledgement. ``path``: a file shown on a line of its own (the card
    widens to keep it on one line) with **Open folder** beside the button.
    """

    def __init__(self, title: str, text: str, parent=None, *, confirm: bool = False,
                 ok_text: str | None = None, cancel_text: str = "Close",
                 path=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)

        # Frameless card (matches the calculation / filter / export dialogs).
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("MessageCard")
        card.setStyleSheet(
            "#MessageCard { background: palette(window); "
            "border: 1px solid palette(mid); border-radius: 10px; }"
        )
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("font-size: 14pt; font-weight: 600;")
        lay.addWidget(title_lbl)

        self.path_label = None
        if path is not None:
            shown = os.path.normpath(str(path))
            self.path_label = QLabel(shown)
            self.path_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(self.path_label)
            # One line, as wide as it needs, up to most of the screen (a
            # longer path wraps there). Measured in the font it will have.
            self.path_label.ensurePolished()
            screen = (parent.screen() if parent is not None else None) \
                or QGuiApplication.primaryScreen()
            room = int(screen.availableGeometry().width() * 0.85) - 40 if screen else 1200
            need = QFontMetrics(self.path_label.font()).horizontalAdvance(shown) + 8
            if need > room:
                self.path_label.setWordWrap(True)
                self.path_label.setMinimumWidth(room)
            else:
                self.path_label.setMinimumWidth(max(320, need))

        body = QLabel(text)
        body.setWordWrap(True)
        body.setMinimumWidth(320)
        body.setVisible(bool(text) or path is None)
        lay.addWidget(body)

        if confirm:
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok
                | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.rejected.connect(self.reject)
            cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
            cancel.setText(cancel_text)
            cancel.setIcon(QIcon())
        else:
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(ok_text or ("Yes" if confirm else "OK"))
        ok.setIcon(QIcon())
        ok.setDefault(True)
        ok.setStyleSheet(_PRIMARY_QSS)
        self.folder_button = None
        if path is not None:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addStretch(1)
            self.folder_button = QPushButton("Open folder")
            self.folder_button.setAutoDefault(False)
            self.folder_button.setToolTip("Show the file in its folder")
            self.folder_button.clicked.connect(lambda: (reveal(path), self.accept()))
            row.addWidget(self.folder_button)
            row.addWidget(buttons)
            lay.addLayout(row)
        else:
            lay.addWidget(buttons)


def ask(parent, title: str, text: str, *, ok_text: str = "Yes",
        cancel_text: str = "No") -> bool:
    """Show a confirm dialog; return True if the primary button was chosen."""
    dlg = CardMessage(title, text, parent, confirm=True,
                      ok_text=ok_text, cancel_text=cancel_text)
    return dlg.exec() == QDialog.DialogCode.Accepted


def tell(parent, title: str, text: str, *, ok_text: str = "OK", path=None) -> None:
    """Show a single-button acknowledgement dialog (with ``path``: the file on
    a line of its own and Open folder beside the button)."""
    CardMessage(title, text, parent, confirm=False, ok_text=ok_text,
                path=path).exec()
