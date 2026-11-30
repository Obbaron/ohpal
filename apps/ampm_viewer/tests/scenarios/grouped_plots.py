"""Per-group plots from every row: One point per and Mean ± SD read their
layers one at a time (a summary job), never a plot's sample.

With the plot budget lowered far below the build's rows: every point (mean,
median, CoV, n) against the whole build at once; the progress shown on the
plot, Cancel and Read again; a column change that leaves the plot alone (no
new pass) and one it reads (a new pass, a renamed column followed); a text
colour that varies within parts (its most common value, the tooltip and the
status line say so); closing a plot mid-pass; pop out and dock back; saving
it to the plot library (its table, format 2) and opening it again."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import os, sys, time
BUILD = sys.argv[1]
import polars as pl
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication, QFileDialog
app = QApplication([])
from ampm_viewer.shell import controller as cmod, plot_library as pl_lib, plotdata
from ampm_viewer.shell.plotspec import MEAN_SD, SCATTER_2D, PlotSpec
from ampm_viewer.shell.window import MainWindow
cmod._tell = lambda *a, **k: None
cmod._PLOT_SAMPLE_ROWS = 50_000          # far below this build's rows
w = MainWindow(); w.resize(1300, 800); w.show(); c, s = w.controller, w.session


def drain():
    t0 = time.time()
    while time.time() - t0 < 300:
        app.processEvents()
        if not c._queue and c._current is None and not c._busy and not c._summary_jobs:
            for _ in range(20): app.processEvents(); time.sleep(0.002)
            if not c._queue and c._current is None and not c._busy and not c._summary_jobs:
                return
        time.sleep(0.01)
    raise SystemExit("queue never drained")


loop = QEventLoop(); s.queryReady.connect(lambda *_: loop.quit())
QTimer.singleShot(240000, loop.quit); c.open_recent(BUILD); loop.exec(); drain()
w._set_data_view("rows"); app.processEvents()  # (the plots alone: no Parts view job)
pid = c.part_id_display()
SRC = "MeltVIEW melt pool (mean)"
MP = s.renames.get(SRC, SRC)
full = (s.store.query(layers=list(s.store.layers), columns=[SRC, "part_id", "Z"], sample_to=None)
        .with_columns(pl.col("part_id").cast(pl.String), pl.col(SRC).cast(pl.Float64))
        .filter(pl.col("part_id").is_not_null()))
assert full.height > 10 * cmod._PLOT_SAMPLE_ROWS


def per_part(expr):
    return {k: v for k, v in full.group_by("part_id").agg(expr).iter_rows()}


# --- 1. every point from every row ---------------------------------------
loads = []
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Z", per=pid, x_stat="median", y_stat="max",
                      fit=True), ("all", None, None))
tab = w._active_plot
orig = tab.set_loading
tab.set_loading = lambda text, action=None: (loads.append((text, action and action[0])),
                                             orig(text, action))
drain()
assert isinstance(tab.raw, plotdata.Grouped) and tab.raw.rows >= full.height
rows = tab._hover_rows
med = per_part(pl.col(SRC).median())
zmax = per_part(pl.col("Z").max())
n = per_part(pl.len())
for g, x, y, k in rows.select(plotdata.PER_GROUP, plotdata.PER_X, plotdata.PER_Y,
                              plotdata.PER_N).iter_rows():
    assert abs(x - med[str(g)]) < 1e-9 * abs(med[str(g)]), ("median", g, x, med[str(g)])
    assert abs(y - zmax[str(g)]) < 1e-6, ("max", g, y)
    assert k == n[str(g)], ("rows", g, k, n[str(g)])
assert any("%" in t and a == "Cancel" for t, a in loads), loads[:5]
assert loads[-1] == (f"Reading every row of {tab.span_label}… 100%", "Cancel"), loads[-1]
assert tab._status is None or not tab._status.isVisible(), "drawn: the overlay is gone"
print(f"per part: median of {full.height:,} rows each, max, n; progress on the plot "
      f"({len(loads)} updates)")

# Mean ± SD, CoV
w._open_plot(PlotSpec(kind=MEAN_SD, x=MP, y="Z", group_by=pid, x_error=True),
             ("all", None, None)); drain()
ms = w._active_plot
mean = per_part(pl.col(SRC).mean())
for g, x in ms._hover_rows.select(plotdata.MS_GROUP, plotdata.MS_X).iter_rows():
    assert abs(x - mean[str(g)]) < 1e-9 * abs(mean[str(g)]), (g, x)
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Z", per=pid, x_stat="cov"),
             ("range", 3, 6)); drain()
cv = w._active_plot
part_layers = (s.store.query(layers=[3, 4, 5, 6], columns=[SRC, "part_id"], sample_to=None)
               .with_columns(pl.col("part_id").cast(pl.String), pl.col(SRC).cast(pl.Float64))
               .filter(pl.col("part_id").is_not_null()))
cov = {k: v for k, v in part_layers.group_by("part_id").agg(
    100 * pl.col(SRC).std() / pl.col(SRC).mean()).iter_rows()}
for g, x in cv._hover_rows.select(plotdata.PER_GROUP, plotdata.PER_X).iter_rows():
    assert abs(x - cov[str(g)]) < 1e-9 * abs(cov[str(g)]), (g, x, cov[str(g)])
assert cv.raw.layers == (3, 4, 5, 6)
print("Mean ± SD per part, CoV over layers 3-6: from every row of those layers")

# --- 2. Cancel, then Read again ----------------------------------------------
# (a column no plot has read yet: the others' numbers are kept, see partcache)
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Demand Y", per=pid), ("all", None, None))
t3 = w._active_plot
assert t3._job is not None and t3._status_button.text() == "Cancel"
t3._status_button.click(); drain()
assert t3._job is None and t3.raw is None
assert t3._status.text().startswith("Stopped before every row was read"), t3._status.text()
assert t3._status_button.text() == "Read again" and t3._status_button.isVisibleTo(t3)
t3._status_button.click(); drain()
assert isinstance(t3.raw, plotdata.Grouped) and t3._hover_rows.height == len(n)
print("Cancel: stopped, nothing drawn from part of the data; Read again draws it")

# --- 3. column changes: a new pass only when the plot reads the change ----------
started = []
real_start = c.start_summary
c.start_summary = lambda *a, **k: (started.append(k.get("layers")), real_start(*a, **k))[1]
w._run("derive", name="z2", expr="[Z] * 2"); drain()
assert started == [], "a column this plot doesn't read: no new pass"
w._run("derive", name="half", expr=f"[{MP}] / 2"); drain()
w._open_plot(PlotSpec(kind=SCATTER_2D, x="half", y="Z", per=pid), ("all", None, None)); drain()
th = w._active_plot
started.clear()
w._run("rename", old="half", new="halved"); drain()
assert th.spec.x == "halved" and len(started) == 1, (th.spec, started)
hx = dict(zip(map(str, th._hover_rows[plotdata.PER_GROUP]), th._hover_rows[plotdata.PER_X]))
assert all(abs(hx[g] - mean[g] / 2) < 1e-9 * mean[g] for g in hx)
c.start_summary = real_start
print("column changes: a new pass only for a column the plot reads (renamed: followed)")

# --- 4. a text colour that varies within parts -------------------------------------
w._run("label", name="hot", default="cold",
       rules=[{"cond": f"[{MP}] > mean([{MP}]) by [{pid}]", "label": "hot"}]); drain()
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Z", per=pid, color="hot"),
             ("all", None, None)); drain()
tc = w._active_plot
assert any("have mixed hot values" in n_ for n_ in tc.raw.notes), tc.raw.notes
assert "have mixed hot values" in w.log_bus.history(), w.log_bus.history()[-300:]
row = tc._hover_rows.row(0, named=True)
assert "(most common of 2 values)" in tc._per_text(row), tc._per_text(row)
hot_mode = (full.with_columns((pl.col(SRC) > pl.col(SRC).mean().over("part_id"))
                              .alias("h")).group_by("part_id")
            .agg((pl.col("h").sum() > pl.len() - pl.col("h").sum()).alias("hot_wins")))
wins = dict(hot_mode.iter_rows())
for g, v in tc._hover_rows.select(plotdata.PER_GROUP, "hot").iter_rows():
    assert v == ("hot" if wins[str(g)] else "cold"), (g, v)
print("mixed text values: the most common one, said in the tooltip and the status line")

# --- 5. closing a plot mid-pass --------------------------------------------------
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Z", per=pid), ("all", None, None))
tx = w._active_plot
job = tx._job
assert job is not None
w._close_plot(tx); drain()
assert job.finished and not c._summary_jobs
print("closing a plot mid-pass stops its job")

# --- 6. pop out, dock back; the library ----------------------------------------------
ms_rows = ms._hover_rows.clone()
w._select_widget(ms); app.processEvents(); w._popout_plot(); drain()
win = w._detached[-1]
assert isinstance(win._tab.raw, plotdata.Grouped) and win._tab._hover_rows.equals(ms_rows)
w._dock_plot(win); drain(); back = w._active_plot
assert isinstance(back.raw, plotdata.Grouped) and back._hover_rows.equals(ms_rows)
path = os.path.join(str(pl_lib.ensure_folder()), "per part.ampmplot")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (path, ""))
w._select_widget(tab); app.processEvents()
w._plot_control(tab, "save_library"); drain()
info = pl_lib.read_info(path)
assert info["version"] == 2 and info["grouped"] == "per" and info["rows"] == tab.raw.rows, info
w._open_from_library(path); drain()
fz = w._active_plot
assert fz.context and fz.context.get("frozen") and isinstance(fz.raw, plotdata.Grouped)
a = fz._hover_rows.select(plotdata.PER_GROUP, plotdata.PER_X, plotdata.PER_Y)
b = tab._hover_rows.select(plotdata.PER_GROUP, plotdata.PER_X, plotdata.PER_Y)
assert a.equals(b), (a, b)
assert fz._fit is not None and abs(fz._fit.slope - tab._fit.slope) < 1e-12
# A plot of rows is still written in format 1 (older apps open it).
w._open_plot(PlotSpec(kind=SCATTER_2D, x=MP, y="Z"), ("single", 2, 2)); drain()
rows_plot = w._active_plot
path1 = os.path.join(str(pl_lib.ensure_folder()), "rows.ampmplot")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (path1, ""))
w._plot_control(rows_plot, "save_library"); drain()
assert pl_lib.read_info(path1)["version"] == 1 and "grouped" not in pl_lib.read_info(path1)
print("pop out / dock back carry the table; the library keeps it (format 2), plots of rows stay 1")
c.shutdown()
print("ALL GROUPED PLOT CHECKS PASS")
os._exit(0)
