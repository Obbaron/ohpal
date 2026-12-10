"""DataHUB Setup from the viewer (shell/datahub_setup.py): set in Settings
(General), not by default. Not set: nothing mentions it (no File tab entry,
no DataStore page link). Set: File tab > DataHUB Setup starts it, and a build
with no .dhxml offers it on the DataStore page."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import shutil
import time

from PyQt6.QtWidgets import QApplication

app = QApplication([])
from ampm_viewer.shell import datahub_setup  # noqa: E402
from ampm_viewer.shell.window import MainWindow  # noqa: E402


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.002)


w = MainWindow()
pump()
bs = w.backstage
form = bs.ds_form
assert datahub_setup.program() == "", "not set by default"
assert bs.btn_datahub.isHidden(), "not set: no File tab entry"
form.set_inputs({"SOURCE": "x"}, fresh=True)
assert form.btn_datahub.isHidden(), "not set: no link on the DataStore page, even with no .dhxml"
print("not set: nothing offers DataHUB Setup")

# Set in Settings (General).
dlg = w._settings_dialog("General")
assert dlg.datahub_row.value() == "" and dlg.datahub_row.path.text() == "Not set"
assert dlg.changes() == {}
program = shutil.which("true") or "/bin/true"     # (a program that starts and ends)
dlg.datahub_row.set_value(program)
changes = dlg.changes()
assert changes == {"datahub_setup": program}, changes
w._apply_settings(changes)
dlg.deleteLater()
assert datahub_setup.program() == program
assert not bs.btn_datahub.isHidden() and bs.btn_datahub.text() == "DataHUB Setup"
assert not bs.btn_datahub.icon().isNull(), "its launch icon"
sidebar = bs.btn_datahub.parentWidget().layout()
assert sidebar.indexOf(bs.btn_datahub) == sidebar.indexOf(bs.btn_close) - 1, "just above Close"
print("set: File tab > DataHUB Setup, just above Close")

# The DataStore page: offered beside a missing .dhxml only.
form.set_inputs({"SOURCE": "x"}, fresh=True)
assert not form.btn_datahub.isHidden(), "no .dhxml: Open DataHUB Setup"
form.set_inputs({"SOURCE": "x", "DHXML": "build.dhxml"}, fresh=True)
assert form.btn_datahub.isHidden(), "a .dhxml: not needed"
print("a build with no .dhxml: Open DataHUB Setup on its DataStore page")

# Starting it.
assert datahub_setup.start() == ""
bs.btn_datahub.click()
assert w._log.text() == "Opened DataHUB Setup."
assert "wasn't found" in datahub_setup.start(str(_harness.ROOT / "gone.exe"))
print("starts it; a program that's gone: says so")

# A new window: the setting is remembered.
w.close(); w.deleteLater(); pump()
w = MainWindow(); pump()
assert not w.backstage.btn_datahub.isHidden(), "remembered"

# Cleared: gone again.
dlg = w._settings_dialog("General")
dlg.datahub_row.btn_clear.click()
w._apply_settings(dlg.changes())
dlg.deleteLater()
assert datahub_setup.program() == "" and w.backstage.btn_datahub.isHidden()
form = w.backstage.ds_form
form.set_inputs({"SOURCE": "x"}, fresh=True)
assert form.btn_datahub.isHidden()
assert "isn't set" in datahub_setup.start()
w.close(); w.deleteLater(); pump()
print("cleared: nothing offers it again")
print("ALL OK")
