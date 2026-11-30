"""New ▸ Parts table, from a build folder without opening it: full (DHXML + parts CSV), reduced (CSV
only), and a folder with neither. After the build folder, a save dialog asks where the workbook goes
(the build folder, `<name>_parts.xlsx`, to start with; the dialog itself asks before replacing).
Nothing is written without it. Done: the folder is shown, the file selected."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import shutil, sys, tempfile, time
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QFileDialog
app = QApplication([])
from openpyxl import load_workbook
from ampm_viewer.shell import controller as cmod
from ampm_viewer.shell.window import MainWindow
SRC = Path(sys.argv[1]); TMP = Path(tempfile.mkdtemp())
def light_copy(name, *, dhxml=True, csv=True, config=True):
    d = TMP / name; d.mkdir()
    for f in SRC.iterdir():
        if f.is_dir(): continue
        if f.suffix == ".dhxml" and not dhxml: continue
        if f.suffix == ".csv" and not csv: continue
        if f.name == "config.toml" and not config: continue
        if f.suffix == ".stl": continue
        shutil.copy(f, d / f.name)
    return d
w = MainWindow(); w.show(); c = w.controller
told, asked, revealed = [], [], []
from ampm_viewer.shell import message_dialog as _md
_md.reveal = lambda p: revealed.append(Path(p))
# (the file shown on the card is its own line: kept here with the text)
cmod._tell = lambda parent, title, text, **k: told.append(
    (title, f"{k['path']} {text}" if k.get("path") else text))
cmod._ask = lambda parent, title, text, **k: (asked.append(title), True)[1]
saves = []          # (suggested path, filter) of each save dialog
def run(d, save_as=None):
    """Pick build folder d; the save dialog returns save_as (None: accept its
    suggestion, "": cancel)."""
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(d))
    def save(parent, caption, suggested, filt, *a, **k):
        saves.append((suggested, filt))
        return (suggested if save_as is None else str(save_as), filt)
    QFileDialog.getSaveFileName = staticmethod(save)
    told.clear(); saves.clear(); revealed.clear(); w.backstage.act_new_excel.trigger()
    t0 = time.time()
    while c._side_thread is not None and time.time() - t0 < 120: app.processEvents(); time.sleep(0.01)
    for _ in range(20): app.processEvents()
    if told:
        return told[-1]
    if revealed:   # (written: said in the status bar, the file shown)
        return "written", w._log.text()
    return (None, None)
def sheet(path):
    ws = load_workbook(path).active; rows = list(ws.iter_rows(values_only=True)); return rows

# 1. full build (dhxml + parts CSV), found via the folder: no config needed
d = light_copy("JR_full", config=False)
title, text = run(d); out = d / "JR_full_parts.xlsx"
assert saves == [(str(out), "Excel workbook (*.xlsx)")], saves     # suggested: in the build, named after it
assert title == "written" and out.is_file() and revealed == [out] and out.name in text, (title, text)
assert not (d / "exports").exists(), "no exports folder any more"
rows = sheet(out); hdr = [str(h) for h in rows[0]]
print("full   :", len(rows) - 1, "rows; columns:", hdr[:12])
assert len(rows) - 1 >= 20 and not asked
assert hdr[:4] == ["build_id", "part_id", "alias", "design name"], hdr
assert rows[1][1].startswith("Part("), "the app's ids (Direct: the parts CSV's)"
assert list(d.iterdir()) and not (d / "config.toml").exists(), "must not create a DataStore/config"
# 2. somewhere else, and without the extension typed: saved there as .xlsx
other = TMP / "elsewhere"; other.mkdir()
title, text = run(d, other / "my template")
assert title == "written" and (other / "my template.xlsx").is_file(), (title, text)
# 3. the save dialog cancelled: nothing written, nothing said
before = sorted(p.name for p in d.iterdir())
title, text = run(d, ""); assert (title, text) == (None, None) and sorted(p.name for p in d.iterdir()) == before
assert not asked, "replacing is the save dialog's question, not ours"
# 3. parts CSV only → reduced template, and the popup says so
d2 = light_copy("JR_csv_only", dhxml=False)
title, text = run(d2); out2 = d2 / "JR_csv_only_parts.xlsx"
assert title == "written" and out2.is_file() and "No BuildStarted .dhxml" in text, (title, text)
print("reduced:", len(sheet(out2)) - 1, "rows")
# 4. dhxml only → still a (bounds-only) template
d3 = light_copy("JR_dhxml_only", csv=False)
title, text = run(d3); assert title == "written" and (d3 / "JR_dhxml_only_parts.xlsx").is_file(), text
# 5. nothing to build from → clear message straight away, no save dialog, no file
d4 = TMP / "empty"; d4.mkdir()
title, text = run(d4); assert title == "Couldn't write the Parts table" and "no parts" in text, (title, text)
assert saves == [] and not any(d4.iterdir())
# 6. config.toml paths are honoured
d5 = light_copy("JR_cfg"); (d5 / "sub").mkdir(); shutil.move(str(next(d5.glob("*.csv"))), d5 / "sub" / "parts.csv")
(d5 / "config.toml").write_text("[paths]\nsource = 'x'\nparts_csv = 'sub/parts.csv'\n")
title, text = run(d5); r5 = sheet(d5 / "JR_cfg_parts.xlsx")
assert title == "written" and len(r5[0]) == len(rows[0]), (title, len(r5[0]), len(rows[0]))
# 7. the card: the file on one line however long (the card widens), Open folder
# beside OK showing it in its folder, the note (reduced template) under it
from PyQt6.QtGui import QFontMetrics
from ampm_viewer.shell import message_dialog
revealed = []
message_dialog.reveal = lambda path: revealed.append(Path(path))
room = int(w.screen().availableGeometry().width() * 0.85) - 40
deep = d / "JR351_20261109_Fares" / "JR351_20261109_Fares.xlsx"
card = message_dialog.CardMessage("Excel created", "", w, path=deep)
card.show(); app.processEvents()
lab = card.path_label
fm = QFontMetrics(lab.font())
assert fm.horizontalAdvance(lab.text()) < room, "(a path that fits this screen)"
assert not lab.wordWrap() and lab.text() == str(deep), lab.text()
assert lab.width() >= max(fm.horizontalAdvance(lab.text()), lab.sizeHint().width()), (
    lab.width(), lab.sizeHint().width())
huge = message_dialog.CardMessage("Excel created", "", w, path=d / ("x" * 400 + ".xlsx"))
assert huge.path_label.wordWrap() and huge.path_label.minimumWidth() == room, "wider than the screen: wraps"
ok = [b for b in card.findChildren(type(card.folder_button)) if b.text() == "OK"][0]
assert card.folder_button.text() == "Open folder"
assert card.folder_button.mapTo(card, card.folder_button.rect().topRight()).x() < ok.mapTo(card, ok.rect().topLeft()).x()
assert not card.folder_button.autoDefault() and ok.isDefault(), "Enter is still OK"
card.folder_button.click(); app.processEvents()
assert revealed == [deep] and card.result() == 1, (revealed, card.result())
note = message_dialog.CardMessage("Excel created", "the reduced template", w, path=deep)
bodies = [x for x in note.findChildren(type(lab)) if x.text() == "the reduced template"]
assert bodies and not bodies[0].isHidden()
plain = message_dialog.CardMessage("Notice", "Just text.", w)
assert plain.path_label is None and plain.folder_button is None
# 8. Help names the app with OHPAL and its version
import ampm_viewer
from ampm_viewer.shell.help_window import HelpWindow
assert HelpWindow(w).version.text() == f"OHPAL AMPM Viewer {ampm_viewer.__version__}"
print("CREATE-EXCEL CHECKS PASS"); c.shutdown()
