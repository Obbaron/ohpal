"""OHPAL DataHUB Setup: where every build stands, from printing to ready for
AMPM Viewer, and the file work around Renishaw DataHUB."""

from pathlib import Path

__version__ = "0.3.0"

# The app icon (every size in the .ico: title bar, taskbar, Alt+Tab). Drawn by
# icon/make_icon.py, in AMPM Viewer's icon style.
ICON = Path(__file__).resolve().parent / "assets" / "datahub-setup.ico"


def _windows_app_id() -> None:
    """On Windows, the process's own taskbar identity, so the taskbar shows
    this app's icon (not Python's, when run from source), apart from AMPM
    Viewer's."""
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OHPAL.DataHUBSetup")
    except Exception:  # noqa: BLE001, S110 - cosmetic
        pass


def main() -> None:
    """Launch the app (the ``datahub-setup`` script and ``python -m``)."""
    import sys

    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    from . import theme
    from .window import MainWindow

    _windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("OHPAL DataHUB Setup")
    if ICON.is_file():
        app.setWindowIcon(QIcon(str(ICON)))
    theme.apply(app, theme.initial_scheme(app))
    w = MainWindow()
    w.show_placed()      # sized and centred to fit the screen it opens on
    sys.exit(app.exec())


__all__ = ["__version__", "main"]
