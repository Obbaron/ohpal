"""Shaping layer by layer with whole-build meaning: every row comes out as it
would with all the layers shaped at once."""
from __future__ import annotations

import math

import numpy as np
import polars as pl
import pytest
from ampm_viewer.shell import derive
from ampm_viewer.shell.spanshape import SpanShaper


def frame(seed: int = 3, layers: int = 6, nan: bool = False) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    out = []
    for lay in range(1, layers + 1):
        n = 300 + 17 * lay
        mp = 900 + 40 * lay + rng.normal(0, 30, n)
        if nan:
            mp[rng.choice(n, 2, replace=False)] = np.nan
        out.append(pl.DataFrame({
            "rid": np.arange(n) + 10_000 * lay,
            "layer": np.full(n, lay),
            "part_id": rng.choice(["Part(1)", "Part(2)", "Part(10)", None], n,
                                  p=[0.4, 0.3, 0.25, 0.05]).tolist(),
            "MeltVIEW melt pool (mean)": mp,
            "Z": np.full(n, 0.03 * lay),
            "Scan": rng.choice(["Meander", "Stripe"], n).tolist(),
        }))
    return pl.concat(out)


RENAMES = {"MeltVIEW melt pool (mean)": "Meltpool"}


def base(df: pl.DataFrame) -> pl.DataFrame:
    """The grid's steps before the calculations (here: the renames)."""
    return df.rename({o: n for o, n in RENAMES.items() if o in df.columns})


def F(name, expr, group=""):
    return {"name": name, "expr": expr, "group": group}


DERIVATIONS = [
    F("part mean", "mean([Meltpool]) by [part_id]"),
    F("dev", "[Meltpool] - mean([Meltpool]) by [part_id]"),
    F("part sd", "std([Meltpool])", group="part_id"),
    F("of max", "[Meltpool] / max([Meltpool])"),
    F("layer mean", "mean([Meltpool]) by [layer]"),
    F("part cov", "cov([Meltpool]) by [part_id]"),
    F("dev sq by scan", "mean([dev] * [dev]) by [Scan]"),              # level 2
    F("mean layer sd", "mean(std([Meltpool]) by [layer]) by [part_id]"),
    F("max part mean", "max(mean([Meltpool]) by [part_id])"),           # level 2
    {"name": "hot", "kind": "label", "default": "cold",
     "rules": [{"cond": "[Meltpool] > mean([Meltpool]) by [part_id]", "label": "hot"}]},
    F("meander mean", "mean([Meltpool] where [Scan] == 'Meander') by [part_id]"),
    F("n", "count([Meltpool]) by [part_id]"),
    F("z sum", "sum([Z]) by [part_id, Scan]"),
    F("nested by", "(mean([Meltpool]) by [Scan] - mean([Meltpool])) by [part_id]"),
    F("row", "[Meltpool] * 2 + [Z]"),
]
FILTERS = ["[Meltpool] > mean([Meltpool]) - 2 * std([Meltpool])",
           "[hot] == 'hot' or [Z] > 0.1"]


def at_once(df, derivations, filters):
    out = derive.apply(base(df), derivations, RENAMES)
    return derive.filter_rows(out, filters)


def by_layer(df, derivations, filters, renames=RENAMES):
    sh = SpanShaper(base, derivations, renames, (), filters)
    read = {lay: df.filter(pl.col("layer") == lay) for lay in df["layer"].unique().sort()}
    plan = sh.plan(next(iter(read.values())))
    for level in range(1, plan.levels + 1):
        for f in read.values():
            sh.probe(level, f)
        sh.settle(level)
    return plan, pl.concat([sh.final(f) for f in read.values()], how="diagonal_relaxed")


def close(a, b):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, str) or isinstance(b, str):
        return a == b
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return a == pytest.approx(b, rel=1e-9, abs=1e-9)


def same(got: pl.DataFrame, want: pl.DataFrame, skip=()) -> None:
    assert sorted(got["rid"]) == sorted(want["rid"]), (got.height, want.height)
    got, want = got.sort("rid"), want.sort("rid")
    assert set(got.columns) == set(want.columns), set(got.columns) ^ set(want.columns)
    for c in want.columns:
        if c in skip:
            continue
        bad = [(r, a, b) for r, a, b in zip(want["rid"], got[c], want[c]) if not close(a, b)]
        assert not bad, (c, len(bad), bad[:3])


def test_every_row_as_if_shaped_at_once():
    df = frame()
    plan, got = by_layer(df, DERIVATIONS, FILTERS)
    same(got, at_once(df, DERIVATIONS, FILTERS))
    assert plan.levels == 2 and not plan.tainted and not plan.refused
    spans = {(s.owner, s.fn): (s.spans, s.level) for s in plan.sites}
    assert spans[("part mean", "mean")] == (True, 1)
    assert spans[("layer mean", "mean")] == (False, 0), "by layer: right as it is"
    assert spans[("dev sq by scan", "mean")] == (True, 2), "reads a column made from a part mean"
    assert spans[("max part mean", "max")] == (True, 2)


def test_without_filters_or_with_nan():
    df = frame(nan=True)
    _plan, got = by_layer(df, DERIVATIONS, [])
    same(got, at_once(df, DERIVATIONS, []))


def test_one_layer_per_pass_reads_only_what_it_must():
    """No aggregate across layers: no pass, and shaping is the grid's."""
    df = frame()
    rows = [F("row", "[Meltpool] * 2"), F("layer mean", "mean([Meltpool]) by [layer]")]
    plan, got = by_layer(df, rows, ["[row] > 1900"])
    assert plan.levels == 0
    same(got, at_once(df, rows, ["[row] > 1900"]))


def test_renamed_layer_column_still_counts_as_by_layer():
    df = frame()
    renames = {**RENAMES, "layer": "Layer"}

    def base2(d):
        return d.rename({o: n for o, n in renames.items() if o in d.columns})
    sh = SpanShaper(base2, [F("lm", "mean([Meltpool]) by [Layer]"),
                            F("pm", "mean([Meltpool]) by [part_id]")], renames)
    plan = sh.plan(df.head(5))
    assert [(s.owner, s.spans) for s in plan.sites] == [("lm", False), ("pm", True)]


def test_what_cant_be_combined_is_refused_and_taints():
    df = frame()
    rows = [F("med", "median([Meltpool]) by [part_id]"), F("med2", "[med] + 1"),
            F("ok", "mean([Meltpool]) by [part_id]"),
            F("layer med", "median([Meltpool]) by [layer]"),
            F("first", "first([Scan])")]
    plan, got = by_layer(df, rows, [])
    assert plan.tainted == {"med", "med2", "first"}
    assert [s.fn for s in plan.refused] == ["median", "first"]
    assert plan.describe() == ["median() by [part_id] in 'med' needs every row at once",
                               "first() in 'first' needs every row at once"]
    assert not plan.filters_refused
    same(got, at_once(df, rows, []), skip=plan.tainted)
    plan, _ = by_layer(df, [], ["[Meltpool] > median([Meltpool])"])
    assert plan.filters_refused


def test_enum_part_ids_and_unshaped_columns():
    df = frame().with_columns(pl.col("part_id").cast(pl.Enum(["Part(1)", "Part(2)", "Part(10)"])))
    rows = DERIVATIONS[:3]
    _plan, got = by_layer(df, rows, [])
    same(got, at_once(df, rows, []))


def test_no_rows_in_a_layer_after_the_filters():
    df = frame()
    flt = ["[layer] != 3", "[Meltpool] > mean([Meltpool])"]
    plan, got = by_layer(df, DERIVATIONS[:2], flt)
    assert 3 not in got["layer"].to_list() and plan.levels == 1
    same(got, at_once(df, DERIVATIONS[:2], flt))


def test_bad_derivation_is_skipped_as_at_once():
    df = frame()
    rows = [F("bad", "mean([Nope]) by [part_id]"), F("ok", "mean([Meltpool]) by [part_id]")]
    _plan, got = by_layer(df, rows, [])
    assert "bad" not in got.columns
    same(got, at_once(df, rows, []))
