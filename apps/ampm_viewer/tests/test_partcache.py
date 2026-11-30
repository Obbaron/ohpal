"""The per-part summaries kept on disk: a second pass reads nothing, a new
column reads only that column, a cancelled pass carries on, and anything
that changes the numbers (a layer converted again, the span of an aggregate
over layers, a calculation) is never answered from what was kept."""
from __future__ import annotations

import os

import polars as pl
import pytest
from ampm_viewer.shell import partcache, spanshape
from ampm_viewer.shell import partsummary as ps
from ampm_viewer.shell.spanshape import SpanShaper
from test_spanshape import DERIVATIONS, FILTERS, RENAMES, F, base, close, frame

KEYS = ("part_id",)


class Build:
    """A build's layers, with a stamp per layer and a count of reads."""

    def __init__(self, df: pl.DataFrame) -> None:
        self.df = df
        self.layers = sorted(df["layer"].unique().to_list())
        self.stamps = {lay: f"v1-{lay}" for lay in self.layers}
        self.reads: list = []

    def read(self, lay):
        self.reads.append(lay)
        return self.df.filter(pl.col("layer") == lay)

    def stamp(self, lay):
        return self.stamps[lay]


def shaper(derivations=DERIVATIONS, filters=FILTERS):
    return SpanShaper(base, derivations, RENAMES, (), filters)


def spec(tmp_path, b: Build, span=None, derivations=DERIVATIONS, filters=FILTERS, every=2,
         recipe=None):
    ctx = {"derivations": derivations, "filters": filters, "renames": RENAMES,
           "recipe": recipe or {"method": "csv"}, "span": span or b.layers}
    return partcache.CacheSpec(partcache.PartCache(tmp_path / "parts"), b.stamp, ctx, every=every)


def run(b: Build, numeric, text=(), cache=None, layers=None, derivations=DERIVATIONS,
        filters=FILTERS, cancelled=None):
    return spanshape.summarise(b.read, layers or b.layers, shaper(derivations, filters), KEYS,
                               numeric, text, cache=cache, cancelled=cancelled)


def same(a: ps.Summary, b: ps.Summary) -> None:
    """The two summaries give the same numbers per part."""
    ca, cb = ps.combine(a), ps.combine(b)
    assert ca.height == cb.height and ca.columns == cb.columns, (ca.columns, cb.columns)
    ca, cb = ca.sort("part_id", nulls_last=True), cb.sort("part_id", nulls_last=True)
    for c in cb.columns:
        bad = [(x, y) for x, y in zip(ca[c], cb[c]) if not close(x, y)]
        assert not bad, (c, bad[:3])
    for c in a.numeric:
        for st in ps.STATS:
            x, y = ca.select(ps.stat(c, st)).to_series(), cb.select(ps.stat(c, st)).to_series()
            assert all(close(p, q) for p, q in zip(x, y)), (c, st)


NUM = ["Meltpool", "part mean", "dev", "row"]
TXT = ["Scan", "hot"]


def test_second_run_reads_nothing(tmp_path):
    b = Build(frame())
    plain = run(b, NUM, TXT)
    b.reads.clear()
    cs = spec(tmp_path, b)
    first = run(b, NUM, TXT, cache=cs)
    same(first.summary, plain.summary)
    assert b.reads, "nothing kept yet: read"
    b.reads.clear()
    again = run(b, NUM, TXT, cache=cs)
    assert b.reads == [b.layers[0]], b.reads   # (the plan: the first layer's columns)
    same(again.summary, plain.summary)
    assert again.summary.num.height == plain.summary.num.height
    assert set(again.schema) == set(plain.schema)


def test_new_column_reads_only_that_column(tmp_path):
    b = Build(frame())
    cs = spec(tmp_path, b, derivations=DERIVATIONS[:1] + [F("row", "[Meltpool] * 2 + [Z]")],
              filters=[])
    derivations = cs.context["derivations"]
    run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=derivations, filters=[])
    b.reads.clear()
    got = run(b, ["Meltpool", "row"], ["Scan"], cache=cs, derivations=derivations, filters=[])
    # 'row' is plain row data: no pass, just the final reads for it.
    assert b.reads == b.layers, b.reads
    same(got.summary, run(b, ["Meltpool", "row"], ["Scan"], derivations=derivations,
                          filters=[]).summary)
    # A column made with an aggregate over the layers: the pass reads them all,
    # then the final pass (the first layer is read once and kept for both).
    b.reads.clear()
    got = run(b, ["Meltpool", "row", "part mean"], ["Scan"], cache=cs,
              derivations=derivations, filters=[])
    assert len(b.reads) == 2 * len(b.layers) - 1, b.reads
    same(got.summary, run(b, ["Meltpool", "row", "part mean"], ["Scan"],
                          derivations=derivations, filters=[]).summary)


def test_layer_converted_again_is_read_again(tmp_path):
    b = Build(frame())
    cs = spec(tmp_path, b, derivations=[], filters=[])
    run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[])
    # Layer 4 changes on disk (and its stamp with it).
    b.df = b.df.with_columns(
        pl.when(pl.col("layer") == 4).then(pl.col("MeltVIEW melt pool (mean)") + 100)
        .otherwise(pl.col("MeltVIEW melt pool (mean)")).alias("MeltVIEW melt pool (mean)"))
    b.stamps[4] = "v2-4"
    b.reads.clear()
    got = run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[])
    assert sorted(set(b.reads)) == sorted({b.layers[0], 4}), b.reads
    same(got.summary, run(b, ["Meltpool"], ["Scan"], derivations=[], filters=[]).summary)


def test_span_is_part_of_an_aggregate_over_layers(tmp_path):
    b = Build(frame())
    full = spec(tmp_path, b)
    run(b, ["part mean", "row"], cache=full)
    # Layers 2-4 only: the part mean over those layers is not the build's.
    sub = [2, 3, 4]
    cs = spec(tmp_path, b, span=sub)
    b.reads.clear()
    got = run(b, ["part mean", "row"], cache=cs, layers=sub)
    assert b.reads, "made over another span: worked out again"
    same(got.summary, run(b, ["part mean", "row"], layers=sub).summary)
    # 'row' over the range alone, no filters, no spanning calculation: kept numbers do.
    cs0 = spec(tmp_path, b, derivations=[F("row", "[Meltpool] * 2 + [Z]")], filters=[])
    d0 = cs0.context["derivations"]
    run(b, ["row"], cache=cs0, derivations=d0, filters=[])
    cs1 = spec(tmp_path, b, span=sub, derivations=d0, filters=[])
    b.reads.clear()
    got = run(b, ["row"], cache=cs1, layers=sub, derivations=d0, filters=[])
    assert b.reads == [sub[0]], b.reads
    same(got.summary, run(b, ["row"], layers=sub, derivations=d0, filters=[]).summary)


def test_anything_else_changes_the_signature(tmp_path):
    b = Build(frame())
    cs = spec(tmp_path, b)
    plan = shaper().plan(b.read(1))
    sig = cs.sig("dev", "num", KEYS, plan)
    other = spec(tmp_path, b, derivations=[*DERIVATIONS[:2], F("dev", "[Meltpool] - 1"),
                                           *DERIVATIONS[3:]])
    assert other.sig("dev", "num", KEYS, plan) != sig, "its calculation"
    assert spec(tmp_path, b, filters=FILTERS[:1]).sig("dev", "num", KEYS, plan) != sig
    assert spec(tmp_path, b, recipe={"method": "dbscan"}).sig("dev", "num", KEYS, plan) != sig
    assert cs.sig("dev", "num", ("part_id", "Scan"), plan) != sig, "the grouping"
    assert cs.sig("dev", "txt", KEYS, plan) != sig
    # A calculation the column doesn't use: same numbers.
    more = spec(tmp_path, b, derivations=[*DERIVATIONS, F("unused", "[Z] + 1")])
    assert more.sig("dev", "num", KEYS, plan) == sig


def test_cancelled_pass_carries_on(tmp_path):
    b = Build(frame(layers=12))
    cs = spec(tmp_path, b, derivations=[], filters=[], every=2)
    stop_after = 5

    def cancelled():
        return len(b.reads) >= stop_after
    assert run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[],
               cancelled=cancelled) is None
    b.reads.clear()
    got = run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[])
    # (layer 1 for the plan, then what wasn't kept: 6 on)
    assert b.reads == [1, *range(6, 13)], b.reads
    same(got.summary, run(b, ["Meltpool"], ["Scan"], derivations=[], filters=[]).summary)
    # Done: each column's chunks become one.
    for sig in (tmp_path / "parts").iterdir():
        assert len(list(sig.glob("chunk-*.json"))) == 1, list(sig.iterdir())


def test_median_is_never_cached(tmp_path):
    b = Build(frame())
    cs = spec(tmp_path, b, derivations=[], filters=[])
    for _ in range(2):
        b.reads.clear()
        got = spanshape.summarise(b.read, b.layers, shaper([], []), KEYS, ["Meltpool"],
                                  collect=["Meltpool"], cache=cs)
        assert len(b.reads) == len(b.layers)
        assert got.values.height == b.df.height
    assert not (tmp_path / "parts").exists()


def test_cache_files_and_limit(tmp_path):
    # (a build folder like "[3] Export Packets": not read as a pattern)
    tmp_path = tmp_path / "[3] Export"
    cache = partcache.PartCache(tmp_path / "p")
    frame_ = pl.DataFrame({ps.LAYER: [1, 2], "part_id": ["a", "b"], ps.ROWS: [3, 4]})
    cache.save("s1", frame_, None, {1: "x", 2: None})   # layer 2: no stamp, not kept
    num, txt, have = cache.load("s1", {1: "x", 2: None})
    assert have == {1} and num.height == 1 and txt is None
    assert cache.load("s1", {1: "y"})[2] == set(), "stale stamp"
    # A later chunk replaces an earlier one's layer.
    cache.save("s1", frame_.with_columns(pl.lit(9, dtype=pl.UInt32).alias(ps.ROWS)), None,
               {1: "x"})
    num, _t, have = cache.load("s1", {1: "x"})
    assert num[ps.ROWS].to_list() == [9]
    # A chunk without its json (cut off mid-write) is never read.
    (tmp_path / "p" / "s1" / "chunk-3.num.parquet").write_bytes(b"junk")
    assert cache.load("s1", {1: "x"})[2] == {1}
    # Least recently used out when over the limit.
    big = pl.DataFrame({ps.LAYER: list(range(2000)), "v": [float(i) for i in range(2000)]})
    cache.save("old", big, None, {i: "s" for i in range(2000)})
    cache.limit = cache.size() * 1.5    # (room for one of them)
    os.utime(tmp_path / "p" / "old", (1, 1))
    cache.save("new", big, None, {i: "s" for i in range(2000)})
    assert not (tmp_path / "p" / "old").exists() and (tmp_path / "p" / "new").exists()
    cache.clear()
    assert not (tmp_path / "p").exists()


@pytest.mark.parametrize("ids", ["text", "enum"])
def test_part_ids_keep_their_type(tmp_path, ids):
    df = frame()
    if ids == "enum":
        df = df.with_columns(pl.col("part_id").cast(pl.Enum(["Part(1)", "Part(2)", "Part(10)"])))
    b = Build(df)
    cs = spec(tmp_path, b, derivations=[], filters=[])
    plain = run(b, ["Meltpool"], ["Scan"], derivations=[], filters=[])
    run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[])
    got = run(b, ["Meltpool"], ["Scan"], cache=cs, derivations=[], filters=[])
    assert got.summary.num.schema["part_id"] == plain.summary.num.schema["part_id"]
    same(got.summary, plain.summary)


def test_a_column_as_a_number_and_as_text(tmp_path):
    """A colour column is read both ways (its mean, its most common value):
    one kept and the other not, in either order, still adds up."""
    b = Build(frame())
    cs = spec(tmp_path, b, derivations=[], filters=[])
    want = run(b, ["Meltpool"], ["Meltpool"], derivations=[], filters=[])
    run(b, ["Meltpool"], [], cache=cs, derivations=[], filters=[])        # the number kept
    got = run(b, ["Meltpool"], ["Meltpool"], cache=cs, derivations=[], filters=[])
    same(got.summary, want.summary)
    cs2 = spec(tmp_path / "other", b, derivations=[], filters=[])
    run(b, [], ["Scan", "Meltpool"], cache=cs2, derivations=[], filters=[])  # the text kept
    got = run(b, ["Meltpool"], ["Meltpool"], cache=cs2, derivations=[], filters=[])
    same(got.summary, want.summary)
