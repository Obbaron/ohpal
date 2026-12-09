import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(scope="session")
def qapp():
    from datahub_setup import theme
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    theme.apply(app, "light")
    return app


@pytest.fixture(autouse=True)
def own_ui_state(tmp_path, monkeypatch):
    """Every test its own remembered UI (never the user's ui.ini)."""
    monkeypatch.setenv("DATAHUB_SETUP_UI", str(tmp_path / "ui.ini"))


@pytest.fixture
def roots(tmp_path, monkeypatch):
    import tree

    monkeypatch.setenv("DATAHUB_SETUP_SETTINGS", str(tmp_path / "settings.json"))
    return tree.make(tmp_path)


@pytest.fixture
def win(qapp, roots):
    from datahub_setup import settings as sm
    from datahub_setup.window import MainWindow

    inp, out = roots
    w = MainWindow(sm.Settings(input_root=str(inp), output_root=str(out)), threaded=False, auto=False)
    w.asked = []
    w.answer = True

    def ask(title, text, yes):
        w.asked.append(title)
        return w.answer

    w.ask = ask
    w.rescan()
    w.show()
    qapp.processEvents()
    yield w
    w.close()
