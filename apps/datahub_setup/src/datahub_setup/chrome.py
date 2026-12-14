"""The app's own window chrome, as AMPM Viewer's: no native title bars.

Adapted from AMPM Viewer (``shell/titlebar.py``, ``shell/card.py`` and
``shell/message_dialog.py``); this app doesn't depend on the viewer, so the
pieces it needs live here:

- ``TitleBar``      the main window's top row: drag its empty space to move the
                    window, double-click to maximise / restore.
- ``WindowButtons`` minimise, maximise / restore, close.
- ``ResizeGrips``   invisible strips along the window's edges and corners.
- ``DraggableCard`` frameless dialogs and tool windows: drag them by any part
                    that isn't a control.
- ``card``          the rounded card a frameless dialog is drawn in, with its
                    title and, for a tool window, a close button.
- ``ask`` / ``tell`` confirmations and notices as cards (no ``QMessageBox``).

Moving and resizing are handed to the system (``startSystemMove`` /
``startSystemResize``), so Windows' edge snapping keeps working.
"""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, QVariantAnimation
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


class SpinButton(QToolButton):
    """A title-bar icon button that turns its icon while something it
    started runs (Refresh): :meth:`spin` starts, :meth:`stop` lets the turn
    under way finish (so a quick refresh still shows one whole turn). With
    Windows' animations off it doesn't turn (the caller shows text instead)."""

    TURN_MS = 700

    def __init__(self, name: str, color: str, px: int = 18, parent=None) -> None:
        super().__init__(parent)
        self.px = px
        self.set_icon(name, color)
        self.anim = QVariantAnimation(self, startValue=0.0, endValue=360.0, duration=self.TURN_MS)
        self.anim.valueChanged.connect(self._turn)
        self.anim.finished.connect(lambda: self.setIcon(self._icon))

    def set_icon(self, name: str, color: str) -> None:
        self._icon = theme.icon(name, color, self.px)
        self._base = self._icon.pixmap(QSize(self.px, self.px), 2.0)
        self.setIcon(self._icon)
        self.setIconSize(QSize(self.px, self.px))

    @property
    def spinning(self) -> bool:
        return self.anim.state() == QVariantAnimation.State.Running

    def spin(self) -> None:
        if not theme.animations_on():
            return
        self.anim.setLoopCount(-1)
        if not self.spinning:
            self.anim.start()

    def stop(self) -> None:
        """Finish the turn under way, then stop."""
        if self.spinning:
            self.anim.setLoopCount(self.anim.currentLoop() + 1)

    def _turn(self, angle) -> None:
        base = self._base
        pm = QPixmap(base.size())
        pm.setDevicePixelRatio(base.devicePixelRatio())
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c = self.px / 2
        p.translate(c, c)
        p.rotate(float(angle))
        p.translate(-c, -c)
        p.drawPixmap(0, 0, base)
        p.end()
        self.setIcon(QIcon(pm))


BAR_HEIGHT = 40          # px; also the window buttons' height (the bar holds the search box)
_BUTTON_WIDTH = 46
_CLOSE_RED = "#e81123"   # the usual close-button hover colour
_EDGE = 4                # px: resize strip thickness
_CORNER = 8              # px: corner resize square

# The accent button (as panel.button(primary=True)), from palette roles.
PRIMARY_QSS = (
    "QPushButton { background: palette(highlight); color: palette(highlighted-text);"
    " border: none; padding: 6px 20px; border-radius: 6px; font-weight: 600; }"
    "QPushButton:hover { background: palette(link); }"
    "QPushButton:disabled { background: palette(midlight); color: palette(mid); }"
)


def toggle_maximized(window: QWidget) -> None:
    """Maximise the window, or restore it when it already is."""
    if window.isMaximized():
        window.showNormal()
    else:
        window.showMaximized()


# -- the main window -----------------------------------------------------------
class TitleBar(QFrame):
    """A row that moves the window when its empty area is dragged and
    maximises / restores it on a double-click. Buttons and fields in it take
    their own clicks; only what reaches the bar itself counts."""

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            toggle_maximized(self.window())
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _CloseButton(QToolButton):
    """Close: red on hover, with a white icon while it is."""

    def __init__(self) -> None:
        super().__init__()
        self._color = "#000000"

    def retint(self, color: str) -> None:
        self._color = color
        self.setIcon(theme.icon("close", color))

    def enterEvent(self, event) -> None:
        self.setIcon(theme.icon("close", "#ffffff"))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.setIcon(theme.icon("close", self._color))
        super().leaveEvent(event)


class WindowButtons(QWidget):
    """Minimise, maximise / restore, close: flush to the bar's top-right."""

    def __init__(self, window: QWidget, color: str) -> None:
        super().__init__()
        self._window = window
        self._color = color
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setStyleSheet(
            "QToolButton { border: none; border-radius: 0; padding: 0;"
            " background: transparent; }"
            "QToolButton:hover { background: palette(midlight); }"
            "QToolButton:pressed { background: palette(mid); }"
            f"QToolButton#WinClose:hover {{ background: {_CLOSE_RED}; }}"
            "QToolButton#WinClose:pressed { background: #b50d1c; }")
        self.min_btn = QToolButton()
        self.max_btn = QToolButton()
        self.close_btn = _CloseButton()
        self.min_btn.setObjectName("WinMin")
        self.max_btn.setObjectName("WinMax")
        self.close_btn.setObjectName("WinClose")
        for btn in (self.min_btn, self.max_btn, self.close_btn):
            btn.setFixedSize(_BUTTON_WIDTH, BAR_HEIGHT)
            btn.setIconSize(QSize(16, 16))
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lay.addWidget(btn)
        self.min_btn.setToolTip("Minimise")
        self.close_btn.setToolTip("Close")
        self.min_btn.clicked.connect(window.showMinimized)
        self.max_btn.clicked.connect(lambda: toggle_maximized(window))
        self.close_btn.clicked.connect(window.close)
        self.retint(color)

    def retint(self, color: str) -> None:
        self._color = color
        self.min_btn.setIcon(theme.icon("win-minimize", color))
        self.close_btn.retint(color)
        self.sync()

    def sync(self) -> None:
        """Show maximise or restore, to match the window's state."""
        maximized = self._window.isMaximized()
        self.max_btn.setIcon(theme.icon("win-restore" if maximized else "win-maximize", self._color))
        self.max_btn.setToolTip("Restore" if maximized else "Maximise")


class _Grip(QWidget):
    """One invisible resize strip: pressing it starts a system resize."""

    def __init__(self, window: QWidget, edges, cursor) -> None:
        super().__init__(window)
        self._edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event) -> None:
        handle = self.window().windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemResize(self._edges)
            event.accept()
            return
        super().mousePressEvent(event)


class ResizeGrips:
    """Eight grips around a frameless window, on top of its content; hidden
    while it is maximised."""

    def __init__(self, window: QWidget) -> None:
        self._window = window
        e, c = Qt.Edge, Qt.CursorShape
        self._grips = {
            name: _Grip(window, edges, cursor) for name, edges, cursor in (
                ("left", e.LeftEdge, c.SizeHorCursor),
                ("right", e.RightEdge, c.SizeHorCursor),
                ("top", e.TopEdge, c.SizeVerCursor),
                ("bottom", e.BottomEdge, c.SizeVerCursor),
                ("top_left", e.TopEdge | e.LeftEdge, c.SizeFDiagCursor),
                ("bottom_right", e.BottomEdge | e.RightEdge, c.SizeFDiagCursor),
                ("top_right", e.TopEdge | e.RightEdge, c.SizeBDiagCursor),
                ("bottom_left", e.BottomEdge | e.LeftEdge, c.SizeBDiagCursor),
            )}
        self.place()

    def grips(self) -> dict:
        return dict(self._grips)

    def place(self) -> None:
        w, h = self._window.width(), self._window.height()
        t, k = _EDGE, _CORNER
        g = self._grips
        g["left"].setGeometry(0, k, t, max(0, h - 2 * k))
        g["right"].setGeometry(w - t, k, t, max(0, h - 2 * k))
        g["top"].setGeometry(k, 0, max(0, w - 2 * k), t)
        g["bottom"].setGeometry(k, h - t, max(0, w - 2 * k), t)
        g["top_left"].setGeometry(0, 0, k, k)
        g["top_right"].setGeometry(w - k, 0, k, k)
        g["bottom_left"].setGeometry(0, h - k, k, k)
        g["bottom_right"].setGeometry(w - k, h - k, k, k)
        show = not (self._window.isMaximized() or self._window.isFullScreen())
        for grip in g.values():
            grip.setVisible(show)
            if show:
                grip.raise_()


# -- dialogs and tool windows ---------------------------------------------------
class DraggableCard:
    """Mixin (first base class): drag a frameless card by its inert areas.
    Controls take their own presses; a press that reaches the card itself
    (its title, a label, the background) moves it."""

    _drag_offset = None

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


def card(window: QWidget, title: str, *, closable: bool = False,
         flags: Qt.WindowType = Qt.WindowType.Dialog) -> tuple[QVBoxLayout, QLabel]:
    """Make ``window`` a frameless rounded card with ``title`` at its top (and
    a close button there when ``closable``). Returns the layout to fill under
    the title, and the title label (for windows whose title changes)."""
    window.setWindowFlags(Qt.WindowType.FramelessWindowHint | flags)
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    outer = QVBoxLayout(window)
    outer.setContentsMargins(0, 0, 0, 0)
    frame = QFrame()
    frame.setObjectName("Card")
    frame.setStyleSheet("#Card { background: palette(window); border: 1px solid palette(mid);"
                        " border-radius: 10px; }")
    outer.addWidget(frame)
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(10)
    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 0, 0)
    title_lbl = QLabel(title)
    title_lbl.setObjectName("CardTitle")
    title_lbl.setStyleSheet("font-size: 14pt; font-weight: 600;")
    head.addWidget(title_lbl, 1)
    if closable:
        close = QToolButton()
        close.setObjectName("CardClose")
        close.setToolTip("Close")
        close.setAutoRaise(True)
        close.setIcon(theme.icon("close", theme.C.get("muted")))
        close.setIconSize(QSize(16, 16))
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(window.close)
        head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
    lay.addLayout(head)
    body = QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(10)
    lay.addLayout(body, 1)
    return body, title_lbl


class CardMessage(DraggableCard, QDialog):
    """A confirmation (``confirm=True``: an accent button and a second one) or
    a notice (one button), as a card."""

    def __init__(self, title: str, text: str, parent=None, *, confirm: bool = False,
                 ok_text: str | None = None, cancel_text: str = "Cancel") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        body, _ = card(self, title)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(360)
        label.setObjectName("CardText")
        body.addWidget(label)
        std = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(std.Ok | std.Cancel if confirm else std.Ok)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        ok = buttons.button(std.Ok)
        ok.setText(ok_text or ("Yes" if confirm else "OK"))
        ok.setDefault(True)
        ok.setStyleSheet(PRIMARY_QSS)
        if confirm:
            buttons.button(std.Cancel).setText(cancel_text)
        plain_buttons(buttons)
        body.addWidget(buttons)


def plain_buttons(box: QDialogButtonBox) -> None:
    """No stock icons on a button box's buttons (some styles add them)."""
    for b in box.buttons():
        b.setIcon(QIcon())


def ask(parent, title: str, text: str, *, ok_text: str = "Yes",
        cancel_text: str = "Cancel") -> bool:
    """A confirmation; True if the accent button was chosen."""
    dlg = CardMessage(title, text, parent, confirm=True, ok_text=ok_text, cancel_text=cancel_text)
    return dlg.exec() == QDialog.DialogCode.Accepted


def tell(parent, title: str, text: str, *, ok_text: str = "OK") -> None:
    """A notice with one button."""
    CardMessage(title, text, parent, ok_text=ok_text).exec()
