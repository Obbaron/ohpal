"""The Parts view's table: every number from every row, the columns that are
one value per part, text that varies, rows with no part pinned last, and
the sort that keeps them there."""
from __future__ import annotations

import numpy as np
import polars as pl
import pytest
from ampm_viewer.shell import parts_view as pv
from ampm_viewer.shell import partsummary as ps

KEY = "part_id"


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def rows(seed: int = 5) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    out = []
    for lay in range(1, 7):
        n = 400
        part = rng.choice(["Part(1)", "Part(2)", "Part(10)", None, "noise"], n,
                          p=[0.3, 0.3, 0.3, 0.05, 0.05]).tolist()
        alias = {"Part(1)": "A", "Part(2)": "B", "Part(10)": "C"}
        power = {"Part(1)": 200.0, "Part(2)": 250.0, "Part(10)": 300.0}
        out.append(pl.DataFrame({
            "layer": np.full(n, lay),
            KEY: part,
            "Meltpool": 900 + 10 * lay + rng.normal(0, 30, n),
            "Z": np.full(n, 0.03 * lay),
            "Power": [power.get(p, rng.uniform(100, 400)) for p in part],
            "Alias": [alias.get(p, "x" if i % 2 else "y") for i, p in enumerate(part)],
            "Scan": rng.choice(["Meander", "Stripe", "Chess"], n, p=[0.7, 0.2, 0.1]).tolist(),
        }))
    return pl.concat(out)


def table(df, stats, numeric=("Meltpool", "Z", "Power"), text=("Alias", "Scan"), tainted=()):
    s = ps.summarise(df, (KEY,), numeric, text)
    combined = ps.combine(s)
    return combined, pv.build_table(combined, key=KEY, numeric=list(numeric), text=list(text),
                                    stats=stats, tainted=tainted)


def by_part(df, expr):
    return {k: v for k, v in df.group_by(KEY).agg(expr).iter_rows()}


def test_every_number_from_every_row():
    df = rows()
    stats = [("Meltpool", s) for s in pv.STAT_LABEL] + [("Z", "max")]
    _c, t = table(df, stats)
    heads = [c.header for c in t.cols]
    assert heads[:3] == [KEY, "Power", "Alias"], heads   # one value per part
    assert heads[3:6] == [pv.ROWS, pv.FIRST, pv.LAST]
    assert heads[-1] == "Scan"
    want = {
        "n": by_part(df, pl.col("Meltpool").count()),
        "mean": by_part(df, pl.col("Meltpool").mean()),
        "sd": by_part(df, pl.col("Meltpool").std()),
        "cov": by_part(df, 100 * pl.col("Meltpool").std() / pl.col("Meltpool").mean()),
        "min": by_part(df, pl.col("Meltpool").min()),
        "max": by_part(df, pl.col("Meltpool").max()),
        "sum": by_part(df, pl.col("Meltpool").sum()),
    }
    for st, ref in want.items():
        col = t.column(pv.header_of("Meltpool", st))
        for g, v in zip(t.groups, col.sort):
            assert v == pytest.approx(ref[g], rel=1e-12), (st, g)
    n = by_part(df, pl.len())
    assert t.column(pv.ROWS).sort == [n[g] for g in t.groups]
    assert t.column("Z" + pv.SEP + "max").display[0] == "0.18"
    assert t.column(pv.FIRST).display[0] == "1" and t.column(pv.LAST).display[0] == "6"


def test_no_part_and_noise_pinned_last_and_the_rest_in_natural_order():
    _c, t = table(rows(), [("Meltpool", "mean")])
    assert t.groups[:3] == ["Part(1)", "Part(2)", "Part(10)"]
    assert set(t.groups[3:]) == {None, "noise"} and t.pinned == [False] * 3 + [True] * 2
    assert pv.NO_PART in t.column(KEY).display
    # Their "one value per part" columns vary: said so, tinted.
    power = t.column("Power")
    i = t.groups.index(None)
    assert power.display[i] == "varies" and power.tint[i] and "from" in power.tip[i]
    assert power.display[0] == "200" and not power.tint[0]


def test_text_that_varies_shows_its_most_common_value():
    df = rows()
    _c, t = table(df, [])
    scan = t.column("Scan")
    counts = (df.filter(pl.col(KEY) == "Part(2)").group_by("Scan").len()
              .sort("len", descending=True))
    top, k = counts.row(0)
    share = k / counts["len"].sum()
    i = t.groups.index("Part(2)")
    assert scan.display[i] == f"{top} ({share * 100:.0f}%) +{counts.height - 1}"
    assert scan.tint[i] and "3 values in this part" in scan.tip[i]


def test_columns_that_cant_be_worked_out_layer_by_layer_are_blank():
    _c, t = table(rows(), [("Meltpool", "mean")], tainted={"Meltpool"})
    col = t.column(pv.header_of("Meltpool", "mean"))
    assert set(col.display) == {""} and "needs every row at once" in col.tip[0]


def test_defaults():
    numeric = ["Meltpool", "Power", "Z", "Demand X", "Demand Y", "Duration"]
    stats = pv.default_stats(numeric, constant=["Power"])
    assert ("Meltpool", "mean") in stats and ("Power", "mean") not in stats
    assert ("Z", "min") in stats and ("Demand X", "max") in stats
    assert ("Duration", "mean") not in stats
    hidden = pv.default_hidden(stats, ["Power", "Duration"])
    assert "Z · min" in hidden and "Duration" in hidden and "Meltpool · mean" not in hidden
    # Renamed positions are still positions.
    stats = pv.default_stats(["Height"], [], {"Z": "Height"})
    assert stats == [("Height", "min"), ("Height", "max")]


def test_numbers_read_easily():
    assert pv._num(13586.7) == "13,587" and pv._num(327.44) == "327.4"
    assert pv._num(42350) == "42,350" and pv._num(None) == "" and pv._num(float("nan")) == "NaN"
    assert pv._num(0.000123456) == "0.0001235"


def test_sort_keeps_the_unassigned_last(qapp):
    from PyQt6.QtCore import Qt

    _c, t = table(rows(), [("Meltpool", "mean")])
    view = pv.PartsView()
    view.set_table(t, numeric=["Meltpool"])
    col = [c.header for c in t.cols].index(pv.header_of("Meltpool", "mean"))
    for order in (Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder):
        view.proxy.sort(col, order)
        shown = [t.groups[r] for r in view.visible_order()]
        assert set(shown[-2:]) == {None, "noise"}, (order, shown)
        means = [t.cols[col].sort[t.groups.index(g)] for g in shown[:3]]
        assert means == sorted(means, reverse=order == Qt.SortOrder.DescendingOrder)
    view.natural_order()
    assert [t.groups[r] for r in view.visible_order()][:3] == ["Part(1)", "Part(2)", "Part(10)"]


def test_statistics_menu_and_settings(qapp):
    _c, t = table(rows(), [("Meltpool", "mean")])
    view = pv.PartsView()
    view.set_table(t, numeric=["Meltpool"], default_hidden={"Power"})
    assert view.is_hidden("Power") and view.table.isColumnHidden(1)
    view.set_visible("Power", True)
    assert not view.is_hidden("Power") and view.shown == {"Power"}
    col = t.column(pv.header_of("Meltpool", "mean"))
    view._change_stat(col, "sd")
    assert view.stats == [("Meltpool", "sd")]
    view.add_stats([("Meltpool", "cov"), ("Meltpool", "sd")])
    assert view.stats == [("Meltpool", "sd"), ("Meltpool", "cov")]
    view.rename_column("Meltpool", "MP")
    assert view.stats == [("MP", "sd"), ("MP", "cov")]
    state = view.state()
    other = pv.PartsView()
    other.set_state(state)
    assert other.stats == view.stats and other.shown == {"Power"}
    menu = view._menu_for([c.header for c in t.cols].index(col.header))
    texts = [a.text() for a in menu.actions()]
    assert "Remove statistic" in texts and "Add statistic…" in texts


def test_add_statistic_dialog(qapp):
    dlg = pv.AddStatisticDialog(["Meltpool", "Z"], "Z", have=[("Z", "mean")])
    assert dlg.column.currentText() == "Z"
    assert not dlg.checks["mean"].isEnabled() and dlg.checks["mean"].isChecked()
    assert dlg.pairs() == [] and not dlg._ok.isEnabled()
    dlg.checks["sd"].setChecked(True)
    dlg.checks["max"].setChecked(True)
    assert dlg.pairs() == [("Z", "sd"), ("Z", "max")]
    dlg.column.setCurrentText("Meltpool")   # (the choice stays)
    assert dlg.pairs() == [("Meltpool", "sd"), ("Meltpool", "max")]


def test_state_file(tmp_path):
    pv.save_state(tmp_path, {"view": "parts", "range": [2, 5]})
    assert pv.load_state(tmp_path)["range"] == [2, 5]
    pv.clear_state(tmp_path)
    assert pv.load_state(tmp_path) == {}
