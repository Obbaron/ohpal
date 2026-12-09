"""Where and how big the main window opens.

As it was when last closed: its size and place, maximised or not (kept in the
settings, ``window/geometry`` and ``window/size``). The first time, or when
that no longer fits the screen it would open on (saved on a desktop monitor,
opened on a laptop with display scaling, which gives Qt far fewer pixels),
it's fitted to the screen the mouse pointer is on: its default size, centred,
when that fits; otherwise maximised, its size for when it's restored being as
much of the default as fits.
"""

from __future__ import annotations

from PyQt6.QtCore import QByteArray, QRect, QSize, Qt
from PyQt6.QtGui import QCursor, QGuiApplication
from PyQt6.QtWidgets import QWidget

from .settings import app_settings

DEFAULT_SIZE = QSize(1300, 820)
FILL = 0.95          # of the screen, at most, when the default doesn't fit
GEOMETRY_KEY = "window/geometry"
SIZE_KEY = "window/size"


def opening(free: QRect, minimum: QSize, default: QSize = DEFAULT_SIZE) -> tuple[QSize, bool]:
    """How the window opens on a screen whose free area (less the taskbar)
    is ``free``: its size, and whether maximised."""
    fits = free.width() >= default.width() and free.height() >= default.height()
    size = QSize(max(minimum.width(), min(default.width(), int(free.width() * FILL))),
                 max(minimum.height(), min(default.height(), int(free.height() * FILL))))
    return size, not fits


def fit_to_screen(window: QWidget, screen=None) -> bool:
    """Size and centre ``window`` on ``screen`` (default: the one the mouse
    pointer is on). Returns whether it should be shown maximised."""
    screen = (screen or QGuiApplication.screenAt(QCursor.pos())
              or QGuiApplication.primaryScreen())
    if screen is None:
        return False
    free = screen.availableGeometry()
    least = window.minimumSizeHint().expandedTo(window.minimumSize())
    size, maximized = opening(free, least)
    window.resize(size)
    window.move(free.x() + (free.width() - size.width()) // 2,
                free.y() + (free.height() - size.height()) // 2)
    return maximized


def _fits(window: QWidget, size: QSize) -> bool:
    """The restored window is on a screen that its saved size (and its least
    size) fits; Qt squeezes a restored window onto the screen, so the size is
    checked as it was saved."""
    screen = QGuiApplication.screenAt(window.geometry().center())
    if screen is None:
        return False
    free = screen.availableGeometry().size()
    least = window.minimumSizeHint().expandedTo(window.minimumSize())
    return (size.width() <= free.width() and size.height() <= free.height()
            and least.width() <= free.width() and least.height() <= free.height())


def restore(window: QWidget) -> bool:
    """Put ``window`` back as it was last closed, if that fits a screen now.
    Returns whether it did (its maximised state is then set too)."""
    s = app_settings()
    geo, size = s.value(GEOMETRY_KEY), s.value(SIZE_KEY)
    if not isinstance(geo, QByteArray) or geo.isEmpty() or not isinstance(size, QSize):
        return False
    return window.restoreGeometry(geo) and _fits(window, size)


def show_placed(window: QWidget) -> None:
    """Show ``window`` as it was last closed, or fitted to the screen."""
    if restore(window):
        window.show()
        return
    window.setWindowState(Qt.WindowState.WindowNoState)
    if fit_to_screen(window):
        window.showMaximized()
    else:
        window.show()


def save(window: QWidget) -> None:
    """Remember how ``window`` is (on closing)."""
    s = app_settings()
    s.setValue(GEOMETRY_KEY, window.saveGeometry())
    restored = window.isMaximized() or window.isFullScreen()
    s.setValue(SIZE_KEY, window.normalGeometry().size() if restored else window.size())
    s.sync()
