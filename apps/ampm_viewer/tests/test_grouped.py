"""Per-group plots from every row, layer by layer (plotdata.group_request /
grouped_from, spanshape.summarise): the same points, colours, shapes, labels,
error bars and hover tables as from all the rows at once."""
from __future__ import annotations

import numpy as np
import polars as pl
import pytest
from ampm_viewer.shell import plotdata
from ampm_viewer.shell.plotspec import MEAN_SD, SCATTER_2D, PlotSpec
from ampm_viewer.shell.spanshape import SpanShaper, summarise

RNG = np.random.default_rng(11)


def rows(layers: int = 5) -> pl.DataFrame:
    """Specimens over several layers: a melt pool per point, per-part values
    (distortion, a rotation), a label that changes partway (mixed), a part
    on only some layers, rows in no part, noise, and a few NaN."""
    out = []
    for lay in range(1, layers + 1):
        for i in range(1, 9):
            name = f"SP{i}"
            if i == 8 and lay < 3:
                continue
            n = 50 + 7 * i + lay
            mp = RNG.normal(200 + 4 * i + lay, 10 + i, n)
            mp[0] = np.nan if (i + lay) % 4 == 0 else mp[0]
            out.append(pl.DataFrame({
                "layer": [lay] * n, "part_id": [f"Part({i})"] * n, "alias": [name] * n,
                "Meltpool": mp, "Distortion": [1000.0 - 20 * i] * n,
                "Rotation": [float((0, 67, 90)[i % 3])] * n,
                "Group": ["long" if i <= 4 else "short"] * n,
                "Scan": ["Meander" if lay <= 3 or i % 2 else "Stripe"] * n,
                "Density": [4.4 + 0.01 * i + (0.02 if lay % 2 else -0.02)] * n,
            }))
        out.append(pl.DataFrame({"layer": [lay] * 2, "part_id": [None, "noise"],
                                 "alias": [None, "noise"], "Meltpool": [1e6, 1e6],
                                 "Distortion": [0.0, 0.0], "Rotation": [0.0, 0.0],
                                 "Group": [None, None], "Scan": ["x", "x"],
                                 "Density": [1.0, 1.0]}))
    return pl.concat(out)


def by_engine(df, spec, sample="part_id"):
    req = plotdata.group_request(spec, sample=sample)
    layers = sorted(df["layer"].unique())
    result = summarise(lambda lay: df.filter(pl.col("layer") == lay), layers,
                       SpanShaper(lambda d: d, []), req["keys"], req["numeric"],
                       req["text"], collect=req["collect"])
    return plotdata.grouped_from(result, spec, sample=sample)


def _legend(leg):
    """A legend comparable to float rounding."""
    if isinstance(leg, list):
        return [(n, tuple(round(float(x), 5) for x in c)) for n, c in leg]
    if isinstance(leg, tuple):
        return tuple(round(x, 6) if isinstance(x, float) else x for x in leg)
    return leg


def same_render(a, b) -> None:
    assert a.n_drawn == b.n_drawn and a.labels == b.labels, (a.labels, b.labels)
    assert a.crange == b.crange or np.allclose(a.crange, b.crange)
    np.testing.assert_allclose(a.pos, b.pos, rtol=1e-6)
    np.testing.assert_allclose(a.colors, b.colors, atol=1e-6)
    assert _legend(a.legend) == _legend(b.legend)
    for f in ("symbols", "texts"):
        x, y = getattr(a, f), getattr(b, f)
        assert (x is None) == (y is None), f
        if x is not None:
            assert list(x) == list(y), f
    assert a.shape_legend == b.shape_legend
    for f in ("err", "err_x"):
        x, y = getattr(a, f), getattr(b, f)
        assert (x is None) == (y is None), f
        if x is not None:
            np.testing.assert_allclose(x, y, rtol=1e-6, equal_nan=True)
    assert (a.fit is None) == (b.fit is None)
    if a.fit is not None:
        assert a.fit.slope == pytest.approx(b.fit.slope, rel=1e-9)
        assert a.fit.r2 == pytest.approx(b.fit.r2, rel=1e-9)
    shared = [c for c in a.rows.columns if c in b.rows.columns]
    for c in shared:
        x, y = a.rows[c].to_list(), b.rows[c].to_list()
        for u, v in zip(x, y):
            if isinstance(u, float) or isinstance(v, float):
                assert (u is None and v is None) or u == pytest.approx(v, rel=1e-6, nan_ok=True), c
            else:
                assert u == v, (c, u, v)


PER = {"kind": SCATTER_2D, "x": "Meltpool", "y": "Distortion", "per": "alias"}


@pytest.mark.parametrize("kw", [
    {}, {"x_stat": "cov"}, {"x_stat": "sd", "y_stat": "max"}, {"x_stat": "min"},
    {"x_stat": "median"}, {"x_stat": "median", "y_stat": "median", "y": "Meltpool"},
    {"color": "Rotation"}, {"color": "Group"}, {"color": "Scan"},
    {"shape_by": "Rotation", "label_by": "alias", "fit": True},
    {"shape_by": "Scan", "label_by": "Scan"}, {"per": "Group", "color": "alias"},
    {"per": "Rotation", "x_stat": "mean"},
])
def test_one_point_per_group_from_every_row(kw):
    df = rows()
    spec = PlotSpec(**{**PER, **kw})
    same_render(plotdata.build_per(by_engine(df, spec), spec), plotdata.build_per(df, spec))


MS = {"kind": MEAN_SD, "x": "Meltpool", "y": "Distortion", "group_by": "Group"}


@pytest.mark.parametrize("kw", [
    {}, {"error": "se", "x_error": True}, {"error": "ci95"}, {"more_y": ("Density",)},
    {"color": "Rotation"}, {"color": "Scan", "shape_by": "Scan", "label_by": "Group"},
    {"group_by": "alias", "label_by": "alias", "fit": True}, {"color": "part_id"},
    {"label_by": "part_id", "shape_by": "part_id"},
    {"group_by": "Scan"}, {"group_by": "part_id", "x_error": True},
])
def test_mean_sd_from_every_row(kw):
    df = rows()
    spec = PlotSpec(**{**MS, **kw})
    got = plotdata.build_meansd(by_engine(df, spec), spec, sample="part_id")
    same_render(got, plotdata.build_meansd(df, spec, sample="part_id"))


def test_mean_sd_without_parts():
    df = rows().drop("part_id")
    spec = PlotSpec(**MS)
    got = plotdata.build_meansd(by_engine(df, spec, sample=None), spec, sample=None)
    same_render(got, plotdata.build_meansd(df, spec, sample=None))


def test_text_values_are_the_most_common_and_mixed_ones_are_noted():
    df = rows()
    spec = PlotSpec(**{**PER, "color": "Scan"})
    g = by_engine(df, spec)
    t = plotdata.build_per(g, spec).rows
    scan = dict(zip(t["alias"], t["Scan"]))
    want = (df.filter(pl.col("alias").str.starts_with("SP")).group_by(["alias", "Scan"]).len()
            .sort(["len", "Scan"], descending=[True, False]).group_by("alias", maintain_order=True)
            .first())
    assert scan == dict(want.select("alias", "Scan").iter_rows())
    assert any("mixed Scan values" in n for n in g.notes), g.notes
    assert t[f"Scan{plotdata.MIXED}"].max() == 2


def test_per_group_plot_counts_every_row():
    df = rows()
    spec = PlotSpec(**PER)
    g = by_engine(df, spec)
    t = plotdata.build_per(g, spec).rows
    assert dict(zip(t["alias"], t[plotdata.PER_N])) == dict(
        df.filter(pl.col("alias").str.starts_with("SP")).group_by("alias").len().iter_rows())
    assert g.rows == df.height and g.layers == (1, 2, 3, 4, 5)
