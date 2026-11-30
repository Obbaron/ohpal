"""The Data tab's Parts view on the real build: one row per part, every
number from every row.

Opens in the Parts view (the build has parts). Its numbers against the whole
build read at once: rows, first / last layer, the default means and the
positions' extents. Then: statistics added (SD, CoV, n) without reading
anything; a layer range; a calculation (only its column is read, every
layer); a filter; reopening the build (numbers from the parts cache: one
layer read, for the plan); the settings kept (statistics, range, hidden
columns, sort, the view); a renamed column's statistics following it; the
ribbon of each view, Ctrl+R; Cancel and Read again; a rebuild forgetting the
kept numbers and settings."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import json, os, sys, time
from pathlib import Path
BUILD = sys.argv[1]
import polars as pl
from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QComboBox, QSpinBox
app = QApplication([])
from ampm_viewer.shell import controller as cmod, derive, parts_view as pv, toolbars, workers
from ampm_viewer.shell.window import MainWindow
cmod._tell = lambda *a, **k: None
OUT = os.environ.get("PARTS_VIEW_PNG")   # (previews, when set)

READS = []
_read = workers.SummaryWorker._read
workers.SummaryWorker._read = lambda self, layer: (READS.append(layer), _read(self, layer))[1]

w = MainWindow(); w.resize(1500, 850); w.show(); c, s = w.controller, w.session


def drain():
    t0 = time.time()
    while time.time() - t0 < 300:
        app.processEvents()
        busy = (c._queue or c._current is not None or c._busy or c._summary_jobs
                or (w._parts_feed is not None and w._parts_feed._timer.isActive()))
        if not busy:
            for _ in range(30): app.processEvents(); time.sleep(0.003)
            busy = (c._queue or c._current is not None or c._busy or c._summary_jobs
                    or w._parts_feed._timer.isActive())
            if not busy:
                return
        time.sleep(0.01)
    raise SystemExit("never drained")


def open_build():
    lp = QEventLoop(); s.queryReady.connect(lambda *_: lp.quit())
    QTimer.singleShot(240000, lp.quit); c.open_recent(BUILD); lp.exec(); drain()


def shot(name):
    if OUT:
        for _ in range(10): app.processEvents(); time.sleep(0.01)
        w.grab().save(os.path.join(OUT, f"{name}.png"))


open_build()
dt = w._data_tab
view, feed = dt.parts, w._parts_feed
pid = c.part_id_display()
SRC = "MeltVIEW melt pool (mean)"
MP = s.renames.get(SRC, SRC)
assert dt.view() == "parts", "a build with parts opens in the Parts view"
layers = sorted(s.store.cached_layers())


def every_row(lo=None, hi=None):
    """The reference: the span read at once, shaped and filtered as the grid."""
    keep = [L for L in s.store.layers if (lo is None or L >= lo) and (hi is None or L <= hi)]
    raw = s.store.query(layers=keep, sample_to=None)
    out = derive.filter_rows(c.shape(raw), c.filters())
    return out.with_columns(pl.col(pid).cast(pl.String))


def per_part(df, expr):
    return {k: v for k, v in df.group_by(pid).agg(expr).iter_rows()}


def shown(header):
    t = view.current
    col = t.column(header)
    assert col is not None, (header, [x.header for x in t.cols])
    return {g: v for g, v in zip(t.groups, col.sort)}


def close(a, b, rel=1e-9):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= rel * max(1.0, abs(b))


def check(df, headers):
    n = per_part(df, pl.len())
    assert shown(pv.ROWS) == n, (shown(pv.ROWS), n)
    assert shown(pv.FIRST) == per_part(df, pl.col("layer").min())
    assert shown(pv.LAST) == per_part(df, pl.col("layer").max())
    for h in headers:
        col, st = h.rsplit(pv.SEP, 1)
        x = pl.col(col).cast(pl.Float64)
        fin = x.filter(x.is_finite())
        expr = {"mean": fin.mean(), "SD": fin.std(), "CoV %": 100 * fin.std() / fin.mean(),
                "n": fin.len(), "min": fin.min(), "max": fin.max(), "sum": fin.sum()}[st]
        want = per_part(df, expr)
        got = shown(h)
        assert set(got) == set(want), (h, set(got) ^ set(want))
        bad = [(g, got[g], want[g]) for g in want if not close(got[g], want[g])]
        assert not bad, (h, bad[:3])


# --- 1. the default table, against every row -------------------------------------------
full = every_row()
heads = [x.header for x in view.current.cols]
assert heads[0] == pid and pv.ROWS in heads and pv.FIRST in heads
means = [h for h in heads if h.endswith(pv.SEP + "mean")]
assert pv.header_of(MP, "mean") in means, heads
extents = [h for h in heads if h.split(pv.SEP)[0] in ("Demand X", "Demand Y", "Z")]
assert sorted(extents) == sorted(pv.header_of(a, b) for a in ("Demand X", "Demand Y", "Z")
                                 for b in ("min", "max")), extents
assert all(view.is_hidden(h) for h in extents), "extents: on demand"
check(full, means + extents)
assert view.status_text().startswith(f"{sum(1 for p in view.current.pinned if not p)} parts, "
                                     f"{full.height:,} rows, layers {layers[0]} to "
                                     f"{layers[-1]}"), view.status_text()
print(f"default table: {view.current.rows} parts, {len(means)} means + extents, "
      f"from {full.height:,} rows")
shot("parts-default")

# The ribbon: Parts | Rows, From / To, Add statistic; no Layer, Rename, Remove, DBSCAN.
names = [a.text() for a in w.toolbar.actions()]
assert "Add statistic" in names and "Rename column" not in names
assert "Remove column" not in names and "DBSCAN clusters" not in names
assert w.toolbar.findChild(toolbars.LayerSpinBox) is None
assert w.toolbar.findChild(QSpinBox, "PartsFrom").value() == layers[0]
assert w.toolbar.findChild(QComboBox, "ViewChoice").currentText() == "Parts"

# --- 2. statistics: no reading ---------------------------------------------------------
READS.clear()
view.add_stats([(MP, "sd"), (MP, "cov"), (MP, "n"), ("Z", "max")])
drain()
assert READS == [] and not c._summary_jobs, "statistics only: drawn from what was read"
check(full, [pv.header_of(MP, s_) for s_ in ("sd", "cov", "n")] + [pv.header_of("Z", "max")])
assert not view.is_hidden(pv.header_of("Z", "max")), "added: shown"
col = view.current.column(pv.header_of(MP, "sd"))
view._change_stat(col, "max")
assert pv.header_of(MP, "max") in view.headers() and pv.header_of(MP, "sd") not in view.headers()
view._change_stat(view.current.column(pv.header_of(MP, "max")), "sd")
print("statistics added / changed: no rows read again, every number checked")

# --- 3. a layer range --------------------------------------------------------------------
lo, hi = layers[2], layers[5]
READS.clear()
w._set_parts_range((lo, hi)); drain()
assert READS == [lo], f"from the cache (the plan reads one layer): {READS}"
part = every_row(lo, hi)
check(part, [pv.header_of(MP, "mean"), pv.header_of(MP, "sd")])
assert f"layers {lo} to {hi}" in view.status_text(), view.status_text()
print(f"layers {lo}-{hi}: from the kept numbers, checked against those rows")
w._set_parts_range(None); drain()

# --- 4. a calculation: its column read, nothing else -------------------------------------
READS.clear()
assert w._run("derive", name="double", expr=f"[{MP}] * 2").ok
drain()
assert sorted(READS) == layers, f"every layer once, for the new column: {READS}"
full = every_row()
check(full, [pv.header_of("double", "mean"), pv.header_of(MP, "mean")])
print("a new calculation: every layer read once, for it alone")

# A per-part calculation is one value per part: shown as such, next to the part.
assert w._run("part_calc", signal=MP, reducer="mean", name="mp part mean").ok
drain()
t = view.current
assert t.column("mp part mean").kind == "ident", [(x.header, x.kind) for x in t.cols]
pm = per_part(full, pl.col(MP).mean())
got = shown("mp part mean")
assert all(close(got[g], pm[g], 1e-6) for g in pm), "one value per part: the part's mean"
print("a per-part calculation: an identity column")

# --- 5. a filter ---------------------------------------------------------------------------
w._run("filter_add", condition=f"[{MP}] > mean([{MP}])")
drain()
filtered = every_row()
assert filtered.height < full.height
check(filtered, [pv.header_of(MP, "mean"), pv.header_of(MP, "n")])
print(f"a filter with a whole-build mean: {filtered.height:,} rows, checked")
w._run("filter_reset"); drain()

# --- 6. sort, hide, then reopen: the settings and the kept numbers -------------------------
view.set_visible(pv.header_of(MP, "n"), False)
col_i = view.headers().index(pv.header_of(MP, "mean"))
view.table.sortByColumn(col_i, Qt.SortOrder.DescendingOrder)
app.processEvents()
order = [view.current.groups[r] for r in view.visible_order()]
vals = [shown(pv.header_of(MP, "mean"))[g] for g in order if not pv.is_pinned(g)]
assert vals == sorted(vals, reverse=True)
w._set_parts_range((layers[1], layers[-1])); drain()
saved = json.loads((Path(s.store.cache_dir) / pv.STATE_FILE).read_text())
assert saved["view"] == "parts" and saved["range"] == [layers[1], layers[-1]]
assert [MP, "cov"] in saved["stats"] and pv.header_of(MP, "n") in saved["hidden"]
assert saved["sort"][0] == pv.header_of(MP, "mean")
shot("parts-sorted")

READS.clear()
open_build()
view, feed = dt.parts, w._parts_feed
assert dt.view() == "parts" and feed.range == (layers[1], layers[-1])
assert READS == [layers[1]], f"reopened: from the cache, one layer for the plan ({READS})"
assert view.is_hidden(pv.header_of(MP, "n")) and pv.header_of(MP, "cov") in view.headers()
assert view.sort[0] == pv.header_of(MP, "mean")
check(every_row(layers[1], layers[-1]), [pv.header_of(MP, "mean"), pv.header_of(MP, "cov")])
print("reopened: settings back, numbers from the parts cache (1 layer read)")
w._set_parts_range(None); drain()
view.natural_order()

# --- 7. a renamed column's statistics follow it -------------------------------------------
assert w._run("rename", old=MP, new="Melt pool").ok
drain()
assert pv.header_of("Melt pool", "cov") in view.headers(), view.headers()
assert ("Melt pool", "cov") in view.stats
check(every_row(), [pv.header_of("Melt pool", "cov")])
MP = "Melt pool"
print("rename: the statistics follow")

# --- 8. Rows and back -------------------------------------------------------------------
combo = w.toolbar.findChild(QComboBox, "ViewChoice")
combo.setCurrentIndex(1); combo.activated.emit(1); app.processEvents()
assert dt.view() == "rows" and w.toolbar.findChild(toolbars.LayerSpinBox) is not None
names = [a.text() for a in w.toolbar.actions()]
assert "Rename column" in names and "DBSCAN clusters" in names and "Add statistic" not in names
shot("rows-view")
w._shortcuts["parts_rows"][0].activated.emit(); app.processEvents()
assert dt.view() == "parts"
assert json.loads((Path(s.store.cache_dir) / pv.STATE_FILE).read_text())["view"] == "parts"
print("View: Layers / Parts, each with its own layer boxes; Ctrl+R switches")

# --- 9. Cancel, Read again ---------------------------------------------------------------
w._run("derive", name="triple", expr=f"[{MP}] * 3")
for _ in range(400):
    app.processEvents()
    if feed.running():
        break
    time.sleep(0.005)
assert feed.running() and view._button.text() == "Cancel"
view._button.click(); drain()
assert view._button.text() == "Read again" and "Stopped" in view.status_text()
assert pv.header_of("triple", "mean") not in view.headers(), "nothing from part of the data"
view._button.click(); drain()
assert pv.header_of("triple", "mean") in view.headers()
check(every_row(), [pv.header_of("triple", "mean")])
print("Cancel: nothing shown from part of the data; Read again")
if OUT:
    view.add_stats([(MP, "sd")])
    menu = view._menu_for(view.headers().index(pv.header_of(MP, "mean")))
    menu.popup(view.table.mapToGlobal(view.table.rect().center()))
    shot("header-menu")
    menu.close()
    dlg = pv.AddStatisticDialog(feed.numeric_columns(), MP, have=view.current_stats(), parent=w)
    dlg.show(); app.processEvents()
    dlg.grab().save(os.path.join(OUT, "add-statistic.png")); dlg.close()

# --- 10. a rebuild forgets the kept numbers and settings ---------------------------------
parts_dir = Path(s.store.cache_dir) / "parts"
assert parts_dir.is_dir() and any(parts_dir.iterdir())
w._reset_build_state()
assert not parts_dir.exists() and not (Path(s.store.cache_dir) / pv.STATE_FILE).exists()
assert view.stats is None and feed.range is None
print("rebuild: the parts cache and the view's settings are gone")
c.shutdown()
print("ALL PARTS VIEW CHECKS PASS")
os._exit(0)
