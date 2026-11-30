"""Per-part summaries in the background, one layer at a time.

``controller.start_summary`` on the real build, with the grid's shaping:
per-part calculations (mean / SD / CoV by part), a label and a filter that
compare each row with its part's or the build's mean, and a column made from
another one's per-part mean (two passes before the final one). Every number
is checked against the whole build shaped at once (every row, the store
unsampled): the means, SDs, mins and maxes of the columns, the labels' most
common value, the rows each part keeps. Then a layer range (the aggregates
over those layers only), progress, Cancel, layers not built yet (left out and
listed), and closing the app while a job runs."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import os, sys, time
BUILD = sys.argv[1]
import polars as pl
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication
app = QApplication([])
from ampm_viewer.shell import controller as cmod, derive, partsummary as ps
from ampm_viewer.shell.plotdata import _stat_expr
from ampm_viewer.shell.window import MainWindow
cmod._tell = lambda *a, **k: None
w = MainWindow(); w.resize(1300, 800); w.show(); c, s = w.controller, w.session


def drain():
    t0 = time.time()
    while time.time() - t0 < 300:
        app.processEvents()
        if not c._queue and c._current is None and not c._busy:
            for _ in range(20): app.processEvents(); time.sleep(0.002)
            if not c._queue and c._current is None and not c._busy: return
        time.sleep(0.01)
    raise SystemExit("queue never drained")


loop = QEventLoop(); s.queryReady.connect(lambda *_: loop.quit())
QTimer.singleShot(240000, loop.quit); c.open_recent(BUILD); loop.exec(); drain()
pid = c.part_id_display()
SRC = "MeltVIEW melt pool (mean)"
MP = s.renames.get(SRC, SRC)

# The grid's shaping: per-part calculations, a label, a level-2 column, filters.
before = {d["name"] for d in s.derivations}
assert w._run("part_calc", signal=MP, reducer="cov", name="mp cov").ok
assert w._run("derive", name="dev", expr=f"[{MP}] - mean([{MP}]) by [{pid}]").ok
assert w._run("label", name="hot", default="cold",
              rules=[{"cond": f"[{MP}] > mean([{MP}]) by [{pid}]", "label": "hot"}]).ok
assert w._run("derive", name="dev by hot", expr="mean([dev] * [dev]) by [hot]").ok
w._run("filter_add", condition=f"[{MP}] > mean([{MP}]) - 2 * std([{MP}])")
w._run("filter_add", condition="[Z] > 0.05")
drain()
derived = [d["name"] for d in s.derivations if d["name"] not in before]
assert {"dev", "hot", "dev by hot"} <= set(derived), derived
NUMERIC = [MP, *[n for n in derived if n != "hot"]]


def run(cancel_now=False, **kw):
    out, prog = {}, []
    lp = QEventLoop()

    def done(result):
        out["result"] = result
        lp.quit()

    def failed(message):
        out["error"] = message
        lp.quit()
    job = c.start_summary((pid,), NUMERIC, ["hot"], on_done=done, on_error=failed,
                          on_progress=lambda d, n: prog.append((d, n)), **kw)
    assert not isinstance(job, str), job
    if cancel_now:
        job.cancel()
    QTimer.singleShot(240000, lp.quit); lp.exec()
    assert "error" not in out, out["error"]
    return out.get("result"), prog, job


def at_once(lo=None, hi=None):
    """The reference: the whole span read at once (every row), shaped as the
    grid shapes, filtered."""
    layers = [L for L in s.store.layers if (lo is None or L >= lo) and (hi is None or L <= hi)]
    raw = s.store.query(layers=layers, sample_to=None)
    return derive.filter_rows(c.shape(raw), c.filters())


def check(result, want):
    table = ps.combine(result.summary)
    want = want.with_columns(pl.col(pid).cast(pl.String))
    for stat in ("mean", "sd", "min", "max", "n"):
        exprs = [(_stat_expr(n, stat) if stat != "n" else
                  pl.col(n).filter(pl.col(n).is_finite()).len().cast(pl.Float64)).alias(n)
                 for n in NUMERIC]
        ref = want.with_columns(pl.col(pl.Float32).cast(pl.Float64)).group_by(pid).agg(exprs)
        got = table.select(pid, *[ps.stat(n, stat).cast(pl.Float64).alias(n) for n in NUMERIC])
        j = got.join(ref, on=pid, how="full", nulls_equal=True, suffix="_w")
        assert j.height == got.height == ref.height, (stat, got.height, ref.height)
        for n in NUMERIC:
            for part, a, b in j.select(pid, n, f"{n}_w").iter_rows():
                if a is None or b is None:
                    assert a is None and b is None, (stat, n, part, a, b)
                else:
                    assert abs(a - b) <= 1e-7 * max(1.0, abs(b)), (stat, n, part, a, b)
    rows = dict(want.group_by(pid).len().iter_rows())
    assert dict(table.select(pid, ps.ROWS).iter_rows()) == rows
    modes = (want.group_by([pid, "hot"]).len().sort(["len", "hot"], descending=[True, False])
             .group_by(pid, maintain_order=True).first())
    assert dict(table.select(pid, ps.col("hot", "mode")).iter_rows()) == dict(
        modes.select(pid, "hot").iter_rows())


# 1. the whole build
t0 = time.time()
result, prog, job = run()
took = time.time() - t0
layers = sorted(s.store.cached_layers())
assert result.layers == layers and result.unbuilt == []
assert result.plan.levels == 2, [(x.owner, x.fn, x.level) for x in result.plan.sites]
assert not result.plan.tainted and not result.plan.filters_refused
assert prog[-1] == (3 * len(layers), 3 * len(layers)) and len(prog) == 3 * len(layers)
assert job.finished
ref = at_once()
check(result, ref)
naive = pl.concat([derive.filter_rows(c.shape(s.store.query(layers=[L], sample_to=None)), c.filters())
                   for L in layers], how="diagonal_relaxed")
assert naive.height != ref.height, "(shaped layer by layer without the passes, the filters differ)"
print(f"whole build: {len(layers)} layers x 3 passes in {took:.1f}s; "
      f"{ref.height:,} rows kept of the build, every part's numbers as shaped at once")

# 2. a layer range: the aggregates over those layers only
result, prog, _ = run(layers=(3, 6))
assert result.layers == [3, 4, 5, 6] and len(prog) == 12
check(result, at_once(3, 6))
print("layers 3-6: per-part means over those layers, as shaped at once")

# 3. Cancel: on_done(None), and the thread ends
result, _prog, job = run(cancel_now=True)
assert result is None and job.finished
for _ in range(200):
    app.processEvents()
    if not c._summary_jobs:
        break
    time.sleep(0.01)
assert not c._summary_jobs, "the job's thread ended and was let go"
print("cancel: stops between layers, reports None")

# 4. a layer not built yet: left out, listed
last = layers[-1]
os.remove(s.store._cache_path(last)) if hasattr(s.store, "_cache_path") else os.remove(
    s.store.cache_dir / f"layer={last:05d}.parquet")
result, _prog, _ = run()
assert result.unbuilt == [last] and last not in result.layers
assert last not in ps.combine(result.summary)[ps.LAST].to_list()
print(f"unbuilt layer {last}: left out and listed")

# 5. closing while a job runs: shutdown waits at most a layer
out = {}
job = c.start_summary((pid,), NUMERIC, ["hot"], on_done=lambda r: out.setdefault("r", r))
app.processEvents()
t0 = time.time(); c.shutdown()
assert time.time() - t0 < 10 and not c.threads_running()
print(f"shutdown with a job running: {time.time() - t0:.2f}s")
print("ALL SUMMARY JOB CHECKS PASS")
os._exit(0)
