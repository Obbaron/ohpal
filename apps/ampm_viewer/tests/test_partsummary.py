"""The per-group summary engine: every statistic combined layer by layer
equals the same statistic over all the rows at once."""
from __future__ import annotations

import math

import numpy as np
import polars as pl
import pytest
from ampm_viewer.shell import derive
from ampm_viewer.shell import partsummary as ps
from ampm_viewer.shell.plotdata import _stat_expr

INF = float("inf")


def frame(seed: int = 1, layers: int = 7, rows: int = 400, odd: bool = True) -> pl.DataFrame:
    """Rows over several layers: parts with very different sizes (one has a
    single row, one appears on a single layer), a null part, "noise", float32
    signals around 1e3 (cancellation), a column all null on some layers, and,
    with ``odd``, NaN / ±inf / nulls sprinkled in."""
    rng = np.random.default_rng(seed)
    out = []
    for lay in range(1, layers + 1):
        n = rows + lay * 13
        part = rng.choice(["Part(1)#1", "Part(1)#2", "Part(1)#10", "Part(2)", None, "noise"],
                          size=n, p=[0.3, 0.25, 0.2, 0.15, 0.05, 0.05]).tolist()
        if lay == 3:
            part[0] = "lonely"            # one row in one layer
        if lay >= 5:
            part[1] = "late"              # only in the top layers
        mp = (1000 + rng.normal(0, 25, n)).astype("float32")
        z = np.full(n, lay * 0.03)
        speed = rng.choice([500.0, 1000.0], size=n)
        if odd:
            mp = mp.astype("float64")
            idx = rng.choice(n, size=6, replace=False)
            mp[idx[:2]] = np.nan
            mp[idx[2]] = INF
            if lay % 3 == 0:
                mp[idx[3]] = -INF
        df = pl.DataFrame({
            "layer": np.full(n, lay, dtype="int64"),
            "part_id": part,
            "Meltpool": mp,
            "Z": z,
            "Hatch Speed": speed,
            "Scan": rng.choice(["Meander", "Stripe", None], size=n, p=[0.6, 0.35, 0.05]).tolist(),
            "Sparse": [None] * n if lay % 2 else rng.normal(0, 1, n).tolist(),
        }, schema_overrides={"Sparse": pl.Float64})
        if odd:
            df = df.with_columns(pl.when(pl.int_range(pl.len()) % 50 == 7)
                                 .then(None).otherwise(pl.col("Meltpool")).alias("Meltpool"))
        out.append(df)
    return pl.concat(out)


NUMERIC = ["Meltpool", "Z", "Hatch Speed", "Sparse"]


def summarised(df: pl.DataFrame, keys=("part_id",), text=("Scan",), by_layer=True):
    if not by_layer:
        return ps.summarise(df, keys, NUMERIC, text)
    acc = ps.Accumulator(keys, NUMERIC, text)
    for lay in df["layer"].unique().sort():
        acc.add(df.filter(pl.col("layer") == lay))
    return acc.summary()


def direct(df: pl.DataFrame, keys, exprs) -> pl.DataFrame:
    """The reference: one group_by over all the rows. Float32 columns are
    read as float64, as the engine reads them (Polars' own float32 mean is
    rounded to float32, ~1e-7 off)."""
    f32 = [c for c, d in df.schema.items() if d == pl.Float32]
    return df.with_columns(pl.col(f32).cast(pl.Float64)).group_by(list(keys)).agg(exprs)


def close(a, b, rel=1e-9, abs_=1e-9):
    """Equal as numbers, both null, or both NaN / the same infinity."""
    if a is None or b is None:
        return a is None and b is None
    if not isinstance(a, (int, float)):
        return a == b
    if isinstance(a, float) and math.isnan(a):
        return isinstance(b, float) and math.isnan(b)
    if math.isinf(a) or math.isinf(b):
        return a == b
    return a == pytest.approx(b, rel=rel, abs=abs_)


def compare(got: pl.DataFrame, want: pl.DataFrame, keys, names) -> None:
    joined = got.join(want, on=list(keys), how="full", nulls_equal=True, suffix="_want")
    assert joined.height == got.height == want.height, (got.height, want.height)
    for name in names:
        for a, b, *k in joined.select(name, f"{name}_want", *keys).iter_rows():
            assert close(a, b), (name, k, a, b)


@pytest.mark.parametrize("odd", [False, True])
def test_stats_over_finite_values_equal_all_rows_at_once(odd):
    df = frame(odd=odd)
    table = ps.combine(summarised(df))
    for stat in ("mean", "sd", "cov", "min", "max"):
        got = table.select("part_id", *[ps.stat(c, stat).alias(c) for c in NUMERIC])
        want = direct(df, ["part_id"], [_stat_expr(c, stat).alias(c) for c in NUMERIC])
        compare(got, want, ["part_id"], NUMERIC)
    fin = [pl.col(c).filter(pl.col(c).cast(pl.Float64).is_finite()) for c in NUMERIC]
    got = table.select("part_id", *[ps.stat(c, "n").alias(c) for c in NUMERIC],
                       *[ps.stat(c, "sum").alias(c + " sum") for c in NUMERIC])
    want = direct(df, ["part_id"], [f.len().cast(pl.Float64).alias(c) for f, c in zip(fin, NUMERIC)]
                  + [f.cast(pl.Float64).sum().alias(c + " sum") for f, c in zip(fin, NUMERIC)])
    compare(got.cast({c: pl.Float64 for c in NUMERIC}), want, ["part_id"],
            NUMERIC + [c + " sum" for c in NUMERIC])


def test_rows_layers_and_groups():
    df = frame()
    table = ps.combine(summarised(df))
    want = df.group_by("part_id").agg(pl.len().alias("rows"), pl.col("layer").min().alias("lo"),
                                      pl.col("layer").max().alias("hi"))
    compare(table.select("part_id", pl.col(ps.ROWS).cast(pl.Int64).alias("rows"),
                         pl.col(ps.FIRST).alias("lo"), pl.col(ps.LAST).alias("hi")),
            want.with_columns(pl.col("rows").cast(pl.Int64)), ["part_id"], ["rows", "lo", "hi"])
    parts = table["part_id"].to_list()
    assert parts[-1] is None, "no part: a group of its own, last"
    assert parts.index("Part(1)#2") < parts.index("Part(1)#10"), "natural order"
    lonely = table.filter(pl.col("part_id") == "lonely").row(0, named=True)
    assert lonely[ps.ROWS] == 1 and ps.combine(summarised(df)).filter(
        pl.col("part_id") == "lonely").select(ps.stat("Meltpool", "sd")).item() is None


def test_layer_ranges_recombine():
    df = frame()
    summary = summarised(df)
    for rng in [(2, 5), (None, 3), (6, None), (4, 4), [1, 3, 7]]:
        sub = (df.filter(pl.col("layer").is_in(rng)) if isinstance(rng, list) else
               df.filter((pl.col("layer") >= (rng[0] or 0)) & (pl.col("layer") <= (rng[1] or 99))))
        table = ps.combine(summary, layers=tuple(rng) if isinstance(rng, tuple) else rng)
        for stat in ("mean", "sd", "min", "max"):
            got = table.select("part_id", ps.stat("Meltpool", stat).alias("v"))
            want = direct(sub, ["part_id"], [_stat_expr("Meltpool", stat).alias("v")])
            compare(got, want, ["part_id"], ["v"])
    assert "late" not in ps.combine(summary, layers=(1, 4))["part_id"].to_list()


def test_one_frame_or_layer_by_layer_agree():
    df = frame()
    a = ps.combine(summarised(df))
    b = ps.combine(summarised(df, by_layer=False))
    names = [c for c in a.columns if c != "part_id"]
    compare(a, b.select(a.columns), ["part_id"], names)


def test_derive_reducers_equal_polars_on_raw_values():
    df = frame()
    table = ps.combine(summarised(df))
    fns = derive._functions()
    for fn in ps.REDUCERS:
        agg = fns[fn][1] if isinstance(fns[fn], tuple) else fns[fn]
        got = table.select("part_id", *[ps.reduce(c, fn).cast(pl.Float64).alias(c) for c in NUMERIC])
        want = direct(df, ["part_id"], [agg(pl.col(c)).cast(pl.Float64).alias(c) for c in NUMERIC])
        compare(got, want, ["part_id"], NUMERIC)


def test_special_values_reduce_like_polars():
    nan = float("nan")
    cases = {"empty": [None, None], "nan": [nan, nan], "one": [3.0], "nan+fin": [nan, 1.0, 2.0],
             "+inf": [INF, 1.0], "-inf": [-INF, 1.0, None], "both": [INF, -INF],
             "+inf only": [INF], "zero mean": [-1.0, 1.0], "fin": [1.0, 2.0, 4.0]}
    rows = [(k, v, lay) for k, vs in cases.items() for i, v in enumerate(vs)
            for lay in [1 + i % 2]]
    df = pl.DataFrame({"g": [r[0] for r in rows], "x": [r[1] for r in rows],
                       "layer": [r[2] for r in rows]}, schema={"g": pl.String, "x": pl.Float64,
                                                             "layer": pl.Int64})
    acc = ps.Accumulator(["g"], ["x"])
    for lay in (1, 2):
        acc.add(df.filter(pl.col("layer") == lay))
    table = ps.combine(acc.summary())
    fns = derive._functions()
    for fn in ps.REDUCERS:
        agg = fns[fn][1] if isinstance(fns[fn], tuple) else fns[fn]
        got = table.select("g", ps.reduce("x", fn).cast(pl.Float64).alias("v"))
        want = direct(df, ["g"], [agg(pl.col("x")).cast(pl.Float64).alias("v")])
        compare(got, want, ["g"], ["v"])


def test_text_mode_share_distinct():
    df = frame()
    table = ps.combine(summarised(df))
    counts = (df.drop_nulls("Scan").group_by(["part_id", "Scan"]).len()
              .sort(["len", "Scan"], descending=[True, False]))
    for part, mode, share, distinct, count in table.select(
            "part_id", *[ps.col("Scan", p) for p in ("mode", "share", "distinct", "count")]).iter_rows():
        mine = counts.filter(pl.col("part_id").eq_missing(part))
        if not mine.height:
            assert (mode, distinct, count) == (None, 0, 0)
            continue
        assert mode == mine["Scan"][0] and distinct == mine.height
        assert count == mine["len"].sum() and share == pytest.approx(mine["len"][0] / count)


def test_text_ties_go_to_the_natural_first():
    df = pl.DataFrame({"layer": [1, 1, 2, 2], "part_id": ["a"] * 4,
                       "Label": ["x10", "x2", "x10", "x2"]})
    t = ps.combine(summarised(df, text=("Label",)))
    assert t[ps.col("Label", "mode")].item() == "x2" and t[ps.col("Label", "share")].item() == 0.5


def test_varies():
    df = pl.DataFrame({
        "layer": [1, 1, 2, 2, 1, 2, 1, 2],
        "part_id": ["a", "a", "a", "a", "b", "b", "c", "c"],
        "Const": [5.0, 5.0, 5.0, None, 7.0, 7.0, float("nan"), float("nan")],
        "Mixed": [1.0, 1.0, 1.0, 2.0, 3.0, 3.0, float("nan"), 1.0],
        "Alias": ["SP1", "SP1", None, "SP1", "SP2", "SP3", None, None],
    })
    s = ps.Accumulator(["part_id"], ["Const", "Mixed"], ["Alias"])
    s.add(df.filter(pl.col("layer") == 1)); s.add(df.filter(pl.col("layer") == 2))
    t = ps.combine(s.summary()).select(
        "part_id", ps.varies("Const", numeric=True).alias("const"),
        ps.varies("Mixed", numeric=True).alias("mixed"),
        ps.varies("Alias", numeric=False).alias("alias"))
    assert t.rows() == [("a", False, True, False), ("b", False, False, True),
                        ("c", False, True, False)]


def test_other_keys_and_no_key():
    df = frame()
    for keys in (["Hatch Speed"], ["part_id", "Hatch Speed"], ["Scan"]):
        t = ps.combine(summarised(df, keys=keys, text=()))
        got = t.select(*keys, ps.stat("Meltpool", "mean").alias("m"))
        want = direct(df, keys, [_stat_expr("Meltpool", "mean").alias("m")])
        compare(got, want, keys, ["m"])
    whole = ps.combine(summarised(df, keys=()))
    assert whole.height == 1
    assert close(whole.select(ps.stat("Meltpool", "sd")).item(),
                 df.select(_stat_expr("Meltpool", "sd")).item())
    assert whole[ps.col("Scan", "mode")].item() == "Meander"


def test_enum_keys_and_missing_columns():
    enum = pl.Enum(["1", "2", "noise"])
    a = pl.DataFrame({"layer": [1, 1], "part_id": ["1", "2"], "x": [1.0, 2.0]},
                     schema_overrides={"part_id": enum})
    b = pl.DataFrame({"layer": [2, 2], "part_id": ["2", "noise"], "x": [4.0, 9.0], "t": ["u", "v"]},
                     schema_overrides={"part_id": pl.Enum(["2", "noise"])})
    acc = ps.Accumulator(["part_id"], ["x"], ["t"])
    acc.add(a); acc.add(b)
    t = ps.combine(acc.summary())
    assert t["part_id"].to_list() == ["1", "2", "noise"]
    assert t.select(ps.stat("x", "mean")).to_series().to_list() == [1.0, 3.0, 9.0]
    assert t[ps.col("t", "count")].to_list() == [0, 1, 1], "a column a layer lacks: null there"


def test_run_progress_and_cancel():
    df = frame(layers=4)
    seen = []
    s = ps.run(lambda lay: df.filter(pl.col("layer") == lay), [1, 2, 3, 4], ["part_id"],
               ["Meltpool"], progress=lambda d, n: seen.append((d, n)))
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)] and s.layers == [1, 2, 3, 4]
    calls = []

    def cancel():
        calls.append(1)
        return len(calls) > 2
    assert ps.run(lambda lay: df.filter(pl.col("layer") == lay), [1, 2, 3, 4], ["part_id"],
                  ["Meltpool"], cancelled=cancel) is None


def test_per_layer_series():
    df = frame()
    s = summarised(df)
    got = ps.per_layer(s, "Meltpool", "mean").filter(pl.col("part_id") == "Part(2)")
    want = (df.filter(pl.col("part_id") == "Part(2)").group_by("layer")
            .agg(_stat_expr("Meltpool", "mean").alias("value")).sort("layer"))
    assert got[ps.LAYER].to_list() == want["layer"].to_list()
    assert all(close(a, b) for a, b in zip(got["value"], want["value"]))


def test_median_is_refused():
    with pytest.raises(ValueError, match="can't be combined"):
        ps.stat("Meltpool", "median")
    with pytest.raises(ValueError, match="can't be combined"):
        ps.reduce("Meltpool", "median")


@pytest.fixture
def build_store(build_copy):
    """The scenarios' build (JR299), every layer, parts assigned as the app's
    Direct does from its parts CSV."""
    from ohpal.ampm import DataStore
    from ohpal.ampm.config import load_config
    from ohpal.ampm.parts import QuantAMParts

    config = load_config(build_copy)
    store = DataStore(config["SOURCE"], layer_thickness=float(config.get("LAYER_THICKNESS") or 0.03))
    if config.get("PARTS_CSV"):
        store.set_part_assignment(QuantAMParts.from_path(config["PARTS_CSV"]).parent_parts(),
                                  method="nearest")
    return store


def test_real_build_every_row(build_store):
    """JR299 (every row, every numeric column, Direct parts): the engine,
    layer by layer, equals one group_by over the whole build."""
    store = build_store
    whole = store.query(layers=list(store.layers)).with_columns(pl.col("part_id").cast(pl.String))
    numeric = [c for c, d in whole.schema.items() if d.is_numeric() and c != "layer"]
    acc = ps.Accumulator(["part_id"], numeric)
    for lay in store.layers:
        acc.add(store.query(layers=[lay]))
    table = ps.combine(acc.summary())
    for stat in ("mean", "sd", "cov", "min", "max"):
        got = table.select("part_id", *[ps.stat(c, stat).alias(c) for c in numeric])
        want = direct(whole, ["part_id"], [_stat_expr(c, stat).alias(c) for c in numeric])
        compare(got, want, ["part_id"], numeric)
    assert table[ps.ROWS].sum() == whole.height
