"""OHPAL DataHUB Setup: where every build stands, from printing to ready for
AMPM Viewer, and the file work around Renishaw DataHUB."""

__version__ = "0.1.0"


def main() -> None:
    """Launch the app (the ``datahub-setup`` script and ``python -m``)."""
    import sys

    from PyQt6.QtWidgets import QApplication

    from . import theme
    from .window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("OHPAL DataHUB Setup")
    theme.apply(app, theme.initial_scheme(app))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


__all__ = ["__version__", "main"]
