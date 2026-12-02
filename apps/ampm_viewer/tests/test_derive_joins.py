"""Imports (join derivations) join each distinct key once, and imports in a row
keyed on the same column join the rows at once: the same frame, row for row,
as matching every row's key in canonical form one import at a time."""
from __future__ import annotations

import numpy as np
import polars as pl
import pytest
from ampm_viewer.shell import derive


def _reference(df: pl.DataFrame, derivations) -> pl.DataFrame:
    """Each import on its own, every row's key in canonical form (as before)."""
    out = df
    for d in derivations:
        if d.get("kind") != "join":
            out = derive.apply(out, [d])
            continue
        key, mapping, name = d.get("key"), d.get("map") or {}, d["name"]
        if not key or key not in out.columns or not mapping:
            continue
        dtype = pl.Float64 if d.get("dtype") == "f64" else pl.Utf8
        mapping = {derive.norm_key(k): v for k, v in mapping.items()}
        kv = pl.DataFrame({"__k": pl.Series(list(mapping), dtype=pl.Utf8),
                           name: pl.Series(list(mapping.values()), dtype=dtype, strict=False)})
        out = (out.with_columns(derive.norm_key_expr(key).alias("__lk"))
               .join(kv, left_on="__lk", right_on="__k", how="left", maintain_order="left")
               .drop("__lk"))
    return out


PARTS = [f"Part({i})" + (f"#{j}" if j else "") for i in range(1, 31) for j in range(3)]
NORM = [derive.norm_key(p) for p in PARTS]


def _layer(rng, n=5_000) -> pl.DataFrame:
    return pl.DataFrame({
        "part_id": pl.Series(rng.choice(PARTS + [None], n), dtype=pl.Enum(PARTS)),
        "Meltpool": rng.normal(300, 20, n),
        "Z": np.round(rng.integers(1, 6, n) * 0.03, 2),
    })


def _imports() -> list[dict]:
    joins = [{"kind": "join", "name": "alias", "key": "part_id",
              "map": {k: f"DoE{i % 9}" for i, k in enumerate(NORM)}, "dtype": "str"}]
    joins += [{"kind": "join", "name": f"p{c}", "key": "part_id",
               "map": {k: float(i * c) for i, k in enumerate(NORM) if i % 5}, "dtype": "f64"}
              for c in range(4)]
    joins += [
        {"kind": "join", "name": "by alias", "key": "alias",
         "map": {f"DoE{i}": i / 3 for i in range(9)}, "dtype": "f64"},
        {"kind": "join", "name": "by Z", "key": "Z", "map": {"0.03": 1.0, "0.06": 2.0}},
        # Loose keys: a number, spaces, a part written as the grid writes it.
        {"kind": "join", "name": "loose", "key": "part_id",
         "map": {"1.0": 9.0, " 2 ": 8.0, "Part(3)#1": 7.0, "zz": 1.0}, "dtype": "f64"},
    ]
    return joins


@pytest.mark.parametrize("dtype", [pl.Enum(PARTS), pl.String, pl.Categorical])
def test_same_frame_as_one_at_a_time(dtype):
    df = _layer(np.random.default_rng(1)).with_columns(pl.col("part_id").cast(dtype))
    joins = _imports()
    got = derive.apply(df, joins)
    assert got.equals(_reference(df, joins))
    assert got.height == df.height and got["part_id"].equals(df["part_id"]), "row for row"
    assert got.filter(pl.col("part_id") == "Part(2)")["p1"].unique().to_list() == [3.0]  # (4th)
    assert got.filter(pl.col("part_id") == "Part(1)")["loose"].unique().to_list() == [9.0]


def test_runs_break_where_they_must():
    """A name the frame has (it gets a suffix, as before), a name repeated,
    another key, an empty map, a missing key column, a formula between."""
    df = _layer(np.random.default_rng(2))
    j = _imports()
    edge = [j[1], {**j[2], "name": "Meltpool"}, j[3], {**j[4], "name": j[3]["name"]},
            j[5], j[2], {**j[3], "map": {}}, {**j[4], "key": "nope"}, j[4],
            {"kind": "formula", "name": "f", "expr": "[Meltpool] * 2"}, j[6], j[7]]
    got = derive.apply(df, edge)
    assert got.equals(_reference(df, edge))
    assert "Meltpool_right" in got.columns


def test_other_key_types():
    rng = np.random.default_rng(3)
    ints = pl.DataFrame({"part_id": rng.integers(1, 30, 3_000)})
    joins = [{"kind": "join", "name": "v", "key": "part_id",
              "map": {"1": 1.0, "2.0": 2.0, "3": "x"}, "dtype": "f64"},
             {"kind": "join", "name": "w", "key": "part_id", "map": {"4": "a"}}]
    for frame in (ints, ints.with_columns(pl.col("part_id").cast(pl.Float64)),
                  pl.DataFrame({"part_id": pl.Series([None, "Part(1)", None] * 50)}),
                  _layer(rng).head(0)):
        assert derive.apply(frame, joins).equals(_reference(frame, joins))
