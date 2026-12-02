"""Export to Excel on the real build: the Parts table and the rows.

The Parts table names the parts as the data does, so a filled-in copy comes
back through Columns ▸ Add ▸ Excel with every part matched (no remapping);
exported again it keeps what came back. With summary columns: rows, first /
last layer and the statistics from every row of each part (a range, the
filters). Rows: across sheets past the limit, every row the filters keep.
The dialog: what it starts on, the columns, remembering the choices, the
file name. Explorer shows the file (not for a macro's export). Cancel. A
macro records both and replays them. New ▸ Parts table (from the folder,
without opening it) writes the same table."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import json, os, shutil, sys, tempfile, time
from pathlib import Path
BUILD, TMP = sys.argv[1], Path(tempfile.mkdtemp())
import polars as pl
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog
app = QApplication([])
from openpyxl import load_workbook
from ampm_viewer.shell import controller as cmod, derive, excel_dialog, export, export_dialog
from ampm_viewer.shell import macro_dialog, message_dialog, partstable as pt
from ampm_viewer.shell.window import MainWindow
cmod._tell = lambda *a, **k: None
revealed = []
message_dialog.reveal = lambda p: revealed.append(Path(p))
w = MainWindow(); w.resize(1300, 800); w.show(); c, s = w.controller, w.session


def drain():
    t0 = time.time()
    while time.time() - t0 < 300:
        app.processEvents()
        busy = (c._queue or c._current is not None or c._busy or c._summary_jobs
                or c._side_thread is not None
                or (w._parts_feed is not None and w._parts_feed._timer.isActive()))
        if not busy:
            for _ in range(30): app.processEvents(); time.sleep(0.003)
            if not (c._summary_jobs or c._queue or c._current is not None):
                return
        time.sleep(0.01)
    raise SystemExit("never drained")


lp = QEventLoop(); s.queryReady.connect(lambda *_: lp.quit())
QTimer.singleShot(240000, lp.quit); c.open_recent(BUILD); lp.exec(); drain()
pid = c.part_id_display()
SRC = "MeltVIEW melt pool (mean)"
MP = s.renames.get(SRC, SRC)
layers = sorted(s.store.cached_layers())


def sheet_rows(path, name=None):
    wb = load_workbook(path, read_only=True)
    ws = wb[name] if name else wb.worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    return rows[0], rows[1:]


def as_dicts(path):
    head, body = sheet_rows(path)
    return [dict(zip(head, r)) for r in body]


def every_row(lo=None, hi=None, filtered=True):
    keep = [L for L in s.store.layers if (lo is None or L >= lo) and (hi is None or L <= hi)]
    out = c.shape(s.store.query(layers=keep, sample_to=None))
    if filtered:
        out = derive.filter_rows(out, c.filters())
    return out.with_columns(pl.col(pid).cast(pl.String))


# --- the dialog: what it starts on, the columns, the file -------------------------
dlgs = []
answer = {"ok": False}
def fake_exec(self):
    dlgs.append(self); self.show(); app.processEvents()
    if answer["ok"]:
        self._accept()
        return QDialog.DialogCode.Accepted if self.result_values() else QDialog.DialogCode.Rejected
    return QDialog.DialogCode.Rejected
export_dialog.ExcelExportDialog.exec = fake_exec
assert w._data_tab.view() == "parts"
w._export_excel(); d = dlgs[-1]
assert d.mode() == "parts" and not d.chk_summary.isChecked(), "from the Parts view: the Parts table"
assert not d._span_box.isEnabled() and not d.chk_filters.isEnabled(), "nothing from the rows"
root = c._build_root
assert d.path_edit.text() == str(root / f"{root.name}_parts.xlsx"), d.path_edit.text()
heads = d.cols_btn._names
assert heads[:4] == ["build_id", pid, "alias", "design name"] and "x_min" in heads, heads
assert d.preview.rowCount() == 6 and d.preview.columnCount() == len(heads)
d.chk_summary.setChecked(True)
assert d._span_box.isEnabled() and pt.ROWS in d.cols_btn._names
assert f"{SRC} · mean".replace(SRC, MP) in d.cols_btn._names
d.radio_rows.setChecked(True)
assert d.path_edit.text().endswith("_rows.xlsx") and d.scope_current.isVisible()
assert d.cols_btn._names == list(w._data_tab._columns)
d.close()
w._set_data_view("rows"); app.processEvents()
w._export_excel(); d = dlgs[-1]
assert d.mode() == "rows" and d.scope_current.isChecked(), "from the Layers view: its layer"
d.close(); w._set_data_view("parts"); app.processEvents()
print("dialog: starts on the view's export; columns, file name and preview follow the choice")

# --- 1. the Parts table, filled in, comes back with every part matched -------------------
answer["ok"] = True
out1 = TMP / "parts.xlsx"
dlg_path = lambda p: setattr(export_dialog.ExcelExportDialog, "_default_path", lambda self: str(p))
dlg_path(out1)
w._export_excel(); drain()
assert out1.is_file() and revealed[-1] == out1, revealed
table = as_dicts(out1)
data_parts = set(every_row(filtered=False)[pid].drop_nulls().unique().to_list())
assert {r[pid] for r in table} == data_parts, "the app's own ids, all of them"
assert all(r["design name"] and r["x_min"] is not None for r in table)
assert "Rows" not in table[0], "no summary columns unless asked"
# Fill it in: a measurement per part, by its alias.
wb = load_workbook(out1); ws = wb.active
head = [x.value for x in ws[1]]
ws.cell(1, len(head) + 1, "Distortion")
for i in range(2, ws.max_row + 1):
    ws.cell(i, head.index("alias") + 1, f"S{i - 1}")
    ws.cell(i, len(head) + 1, 0.3 + i / 100)
wb.save(out1)
for col in ("alias", "Distortion"):
    mapping, dtype, _n = excel_dialog.parse_mapping(str(out1), ws.title, pid, col)
    assert w._run("excel_import", name=col, key=pid, mapping=mapping, dtype=dtype).ok, col
drain()
full = every_row(filtered=False)
assert full["Distortion"].null_count() == full[pid].null_count(), \
    "every row of every part got its value: no remapping"
want = {r[pid]: r["Distortion"] for r in as_dicts(out1)}
got = dict(full.group_by(pid).agg(pl.col("Distortion").first()).drop_nulls().iter_rows())
assert got == want
# A job over every row shapes only what its columns are made from: the imports
# cost a join per layer, so one that reads neither leaves both out.
calcs = lambda *cols: [d["name"] for d in c._span_job({*cols, pid}, None, [], None)[-1].derivations]
assert "alias" in [d["name"] for d in s.derivations] and calcs(MP) == []
assert calcs(MP, "Distortion") == ["Distortion"], "only the import it reads"
out2 = TMP / "parts again.xlsx"; dlg_path(out2)
w._export_excel(); drain()
again = {r[pid]: r for r in as_dicts(out2)}
assert all(again[p]["Distortion"] == want[p] and again[p]["alias"] for p in want), \
    "what came back is in the next export"
print(f"Parts table: {len(table)} parts as the data names them; filled in and imported: "
      "every part matched; exported again with the values")

# --- 2. summary columns: every row of each part, a range, the filters -----------------------
w._run("filter_add", condition=f"[{MP}] > 200"); drain()
lo, hi = layers[1], layers[-2]
spec = {"mode": "parts", "summary": True, "columns": None, "parts_off": ["x", "y"],
        "scope": ("range", lo, hi), "respect_filters": True, "path": str(TMP / "sum.xlsx"),
        "sheet": "Parts"}
revealed.clear()
w._start_export(spec); drain()
rows = as_dicts(TMP / "sum.xlsx")
ref = every_row(lo, hi)
n = dict(ref.group_by(pid).agg(pl.len()).iter_rows())
mean = dict(ref.group_by(pid).agg(pl.col(MP).cast(pl.Float64).mean()).iter_rows())
first = dict(ref.group_by(pid).agg(pl.col("layer").min()).iter_rows())
for r in rows:
    p = None if r[pid] == pt.NO_PART else r[pid]
    if p not in n:
        assert not r["Rows"], (p, r["Rows"])
        continue
    assert r["Rows"] == n[p] and r["First layer"] == first[p], (p, r["Rows"], n[p])
    assert abs(r[f"{MP} · mean"] - mean[p]) < 1e-9 * abs(mean[p]), p
assert "Distortion" in rows[0] and rows[0]["Distortion"] is not None
assert revealed == [TMP / "sum.xlsx"], revealed
fills = {x.value: x.fill.fgColor.rgb[-6:] for x in load_workbook(TMP / "sum.xlsx").active[1]}
assert fills["Rows"] == pt.SUMMARY_FILL and fills["Distortion"] == pt.INPUT_FILL
print(f"summary columns: rows, layers and means over layers {lo}-{hi} after the filter, "
      "against every row")

# --- 3. rows: across sheets, every row the filters keep ---------------------------------------
export.EXCEL_MAX_ROWS = 100_000
spec = {"mode": "rows", "columns": [pid, "Z", MP], "scope": ("all", None, None),
        "respect_filters": True, "path": str(TMP / "rows.xlsx"), "sheet": "Rows"}
w._start_export(spec); drain()
ref = every_row()
wb = load_workbook(TMP / "rows.xlsx", read_only=True)
sheets = wb.sheetnames
assert len(sheets) == -(-ref.height // 100_000) and sheets[1] == "Rows (2)", sheets
total = 0
for name in sheets:
    head, body = sheet_rows(TMP / "rows.xlsx", name)
    assert head == [pid, "Z", MP]
    total += len(body)
assert total == ref.height, (total, ref.height)
print(f"rows: {total:,} rows (after the filter) on {len(sheets)} sheets of up to 100,000")
# Cancel: nothing written.
spec2 = {**spec, "path": str(TMP / "stopped.xlsx")}
w._start_export(spec2)
for _ in range(50):
    app.processEvents()
    if c._summary_jobs: break
    time.sleep(0.01)
for job in list(c._summary_jobs): job.cancel()
drain()
assert not (TMP / "stopped.xlsx").exists() and "cancelled" in w.log_bus.history()[-300:]
export.EXCEL_MAX_ROWS = 1_048_575
print("rows: Cancel writes nothing")

# --- 4. the dialog remembers -------------------------------------------------------------
answer["ok"] = False
w._export_excel(); d = dlgs[-1]
d.chk_summary.setChecked(True); d.scope_range.setChecked(True)
d.cols_btn._toggle("design name", False)
answer["ok"] = True; dlg_path(TMP / "remembered.xlsx")
d.close()
answer["ok"] = False
kept = json.loads((Path(s.store.cache_dir) / "parts_view.json").read_text()).get("export")
assert kept["mode"] == "parts", kept
print("dialog: its choices are kept with the build")

# --- 5. a macro records both and replays them ------------------------------------------------
from ampm_viewer.shell import macros
files = {"save": [], "open": []}
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (files["save"].pop(0), ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (files["open"].pop(0), ""))
macro_dialog.MacroPreviewDialog.exec = lambda self: QDialog.DialogCode.Accepted
macro_dialog.MacroSaveDialog.exec = lambda self: QDialog.DialogCode.Accepted
w._toggle_macro_recording()
w._start_export({"mode": "parts", "summary": False, "columns": None, "parts_off": [],
                 "scope": ("all", None, None), "respect_filters": False,
                 "path": str(TMP / "m1.xlsx"), "sheet": "Parts"}); drain()
w.actions.note("export_excel", mode="parts", scope=["all", None, None], sheet="Parts",
               respect_filters=False, summary=False, parts_off=[], columns=None,
               path=str(TMP / "m1.xlsx"), filename="m1.xlsx")
w.actions.note("export_excel", mode="rows", scope=["single", layers[2], layers[2]],
               sheet="Rows", respect_filters=True, summary=False, parts_off=[],
               columns=[pid, MP], path=str(TMP / "m2.xlsx"), filename="m2.xlsx")
files["save"] = [str(TMP / "exports")]; w._toggle_macro_recording()
doc = json.load(open(TMP / "exports.macro.json"))
assert [x["op"] for x in doc["steps"]] == ["export_excel", "export_excel"], doc["steps"]
assert "Parts table" in macros.describe("export_excel", doc["steps"][0]["params"])
revealed.clear()
files["open"] = [str(TMP / "exports.macro.json")]
files["save"] = [str(TMP / "r1.xlsx"), str(TMP / "r2.xlsx")]
w._run_macro(); drain()
assert {r[pid] for r in as_dicts(TMP / "r1.xlsx")} == data_parts
assert len(as_dicts(TMP / "r2.xlsx")) > 0
assert revealed == [], "a macro's exports don't open Explorer"
assert str(TMP / "r1.xlsx") in w.log_bus.history(), "it says where it wrote"
print("macro: the Parts table and rows recorded and replayed (no Explorer, the path said)")

# --- 6. New ▸ Parts table from the folder: the same table, without opening it ---------------
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(root))
files["save"] = [str(TMP / "folder.xlsx")]
revealed.clear()
w.backstage.act_new_excel.trigger(); drain()
assert revealed == [TMP / "folder.xlsx"], revealed
folder = as_dicts(TMP / "folder.xlsx")
inapp = as_dicts(out2)
assert [r[pid] for r in folder] == [r[pid] for r in inapp]
assert all(f.get("Distortion") == i.get("Distortion") for f, i in zip(folder, inapp)), \
    "the build's imports, read from its saved columns"
assert w.backstage.act_new_excel.text() == "Parts table"
print("New ▸ Parts table: the same parts, ids and imports from the build folder")
c.shutdown()
print("ALL EXPORT CHECKS PASS")
os._exit(0)
