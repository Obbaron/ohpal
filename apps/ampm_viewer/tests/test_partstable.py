"""The Parts table: parts named as the app names them (per part assignment),
the .dhxml's design names and designed bounds at their positions, QuantAM
parameters, imports keyed on the part or on another import, summary columns
from every row, and rows across sheets."""
from __future__ import annotations

import numpy as np
import polars as pl
import pytest
from openpyxl import load_workbook

from ampm_viewer.shell import partstable as pt
from ampm_viewer.shell import partsummary as ps


@pytest.fixture(scope="module")
def files(source_build):
    dhxml = next(source_build.glob("*.dhxml"))
    quant = next(p for p in source_build.glob("*.csv"))
    return dhxml, quant


def test_ids_follow_the_part_assignment(files):
    from ohpal.ampm.parts import QuantAMParts
    from ohpal.core.build import BuildParts

    dhxml, quant = files
    build = BuildParts.from_dhxml(dhxml)
    csv_ids = QuantAMParts.from_path(quant).parent_parts()["part_id"].to_list()
    for method in ("direct", "dbscan"):
        t = pt.plain_table(build_id="B", method=method, dhxml=dhxml, quant=quant)
        assert sorted(t.frame["part_id"].to_list()) == sorted(csv_ids)
        assert t.frame.columns[:4] == ["build_id", "part_id", "alias", "design name"]
        # The design name is the .dhxml part at the part's position, and its
        # bounds are that part's designed bounds.
        boxes = build.parts_table()
        q = QuantAMParts.from_path(quant).parent_parts()
        for pid, name, xmin in t.frame.select("part_id", "design name", "x_min").iter_rows():
            x, y = q.filter(pl.col("part_id") == pid).select("x_center", "y_center").row(0)
            assert name == build.part_at(x, y)
            assert xmin == boxes.filter(pl.col("part_id") == name)["x_min"].item()
        assert {"Hatch Speed", "Hatches Power"} <= set(t.frame.columns)
    t = pt.plain_table(build_id="B", method="dhxml", dhxml=dhxml, quant=quant)
    assert sorted(t.frame["part_id"].to_list()) == sorted(build.part_ids)
    assert "design name" not in t.frame.columns, "the ids are the design names"
    # Natural order: Part(2) before Part(10).
    ids = pt.plain_table(build_id="B", method="direct", dhxml=dhxml,
                         quant=quant).frame["part_id"].to_list()
    from ampm_viewer.shell.plotdata import _natural_key
    assert ids == sorted(ids, key=_natural_key)


def test_one_file_or_the_other(files):
    dhxml, quant = files
    only_csv = pt.plain_table(build_id="B", method="direct", quant=quant)
    assert {"x", "y"} <= set(only_csv.frame.columns) and "x_min" not in only_csv.frame.columns
    assert only_csv.notes and "No BuildStarted" in only_csv.notes[0]
    only_dhxml = pt.plain_table(build_id="B", method="direct", dhxml=dhxml)
    assert "x_min" in only_dhxml.frame.columns and "Hatch Speed" not in only_dhxml.frame.columns
    with pytest.raises(ValueError):
        pt.plain_table(build_id="B", method="direct")


def _ids(files) -> list[str]:
    """The build's first three parts, as the table names them (any build)."""
    dhxml, quant = files
    return pt.plain_table(build_id="B", method="direct", dhxml=dhxml,
                          quant=quant).frame["part_id"].to_list()[:3]


def test_imports_keyed_on_the_part_or_another_import(files):
    from ampm_viewer.shell.derive import norm_key

    dhxml, quant = files
    p1, p2, p3 = _ids(files)
    k1, k2 = norm_key(p1), norm_key(p2)   # (as an import keeps its keys)
    joins = [
        {"kind": "join", "name": "alias", "key": "part_id",
         "map": {k1: "DoE1", k2: "DoE2"}, "dtype": "str"},
        {"kind": "join", "name": "Distortion", "key": "alias",
         "map": {"DoE1": 0.35, "DoE2": 0.4}, "dtype": "f64"},
        {"kind": "join", "name": "Hatch Speed", "key": "part_id",
         "map": {k1: 999.0}, "dtype": "f64"},
        {"kind": "join", "name": "by Z", "key": "Z", "map": {"1": 1.0}},  # not per part
        {"kind": "join", "name": "gone", "key": "part_id", "map": {k1: 1.0}},
    ]
    t = pt.plain_table(build_id="B", method="direct", dhxml=dhxml, quant=quant,
                       derivations=joins, removed=["gone"])
    row = {r["part_id"]: r for r in t.frame.iter_rows(named=True)}
    assert row[p1]["alias"] == "DoE1" and row[p1]["Distortion"] == 0.35
    assert row[p2]["Distortion"] == 0.4 and row[p3]["Distortion"] is None
    assert row[p1]["Hatch Speed"] == 999.0, "an import fills the column it is named like"
    assert "by Z" not in t.frame.columns and "gone" not in t.frame.columns
    assert "Hatch Speed" in t.inputs and "Hatch Speed" not in t.generated
    # A renamed part column.
    r = pt.plain_table(build_id="B", method="direct", dhxml=dhxml, quant=quant, key="Part",
                       derivations=[{**joins[0], "key": "Part"}])
    assert r.key == "Part" and r.frame["alias"].to_list()[0] == "DoE1"


def test_summary_from_every_row(files):
    dhxml, quant = files
    p1, p2, p3 = _ids(files)
    rng = np.random.default_rng(3)
    rows = []
    for lay in range(1, 5):
        parts = rng.choice([p1, p2, p3, None], 300).tolist()
        rows.append(pl.DataFrame({"layer": [lay] * 300, "part_id": parts,
                                  "Meltpool": rng.normal(300, 20, 300),
                                  "per part": [{p1: 1.0, p2: 2.0}.get(p, 3.0)
                                               for p in parts]}))
    df = pl.concat(rows)
    combined = ps.combine(ps.summarise(df, ("part_id",), ["Meltpool", "per part"], []))
    sf = pt.summary_frame(combined, key="part_id", numeric=["Meltpool", "per part"], text=[],
                          stats=[("Meltpool", "mean"), ("Meltpool", "sd")])
    want = {k: (n, m, s) for k, n, m, s in df.group_by("part_id").agg(
        pl.len(), pl.col("Meltpool").mean().alias("m"),
        pl.col("Meltpool").std().alias("s")).iter_rows()}
    for r in sf.iter_rows(named=True):
        g = None if r["part_id"] == pt.NO_PART else r["part_id"]
        n, m, s = want[g]
        assert r[pt.ROWS] == n and r["Meltpool · mean"] == pytest.approx(m, rel=1e-12)
        assert r["Meltpool · SD"] == pytest.approx(s, rel=1e-12)
        assert r[pt.FIRST] == 1 and r[pt.LAST] == 4
    assert "per part" in sf.columns, "one value per part: a column of its own"
    t = pt.plain_table(build_id="B", method="direct", dhxml=dhxml, quant=quant)
    full = t.with_summary(sf)
    assert full.frame.height == t.frame.height + 1, "plus the rows with no part"
    assert full.frame["part_id"].to_list()[-1] == pt.NO_PART
    assert full.summary[:1] == ["per part"] and pt.ROWS in full.summary


def test_written_and_marked(files, tmp_path):
    from ampm_viewer.shell.derive import norm_key

    dhxml, quant = files
    p1 = _ids(files)[0]
    t = pt.plain_table(build_id="B", method="direct", dhxml=dhxml, quant=quant,
                       derivations=[{"kind": "join", "name": "Distortion", "key": "part_id",
                                     "map": {norm_key(p1): 0.3}}])
    out = pt.write(t.select([c for c in t.frame.columns if c != "y_max"]),
                   tmp_path / "[3] p.xlsx")
    ws = load_workbook(out).active
    head = [c.value for c in ws[1]]
    assert "y_max" not in head and head[:3] == ["build_id", "part_id", "alias"]
    fill = {c.value: c.fill.fgColor.rgb[-6:] for c in ws[1]}
    assert fill["part_id"] == pt.GENERATED_FILL and fill["alias"] == pt.INPUT_FILL
    assert fill["Distortion"] == pt.INPUT_FILL
    assert ws.max_row == t.frame.height + 1


def test_rows_go_on_new_sheets(tmp_path):
    w = pt.RowsWriter(tmp_path / "rows.xlsx", ["a", "b"], limit=7)
    for i in range(3):
        w.add(pl.DataFrame({"b": [str(i)] * 8, "a": list(range(8)), "extra": [0] * 8}))
    w.close()
    wb = load_workbook(tmp_path / "rows.xlsx", read_only=True)
    assert wb.sheetnames == ["Rows", "Rows (2)", "Rows (3)", "Rows (4)"]
    got = []
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        assert rows[0] == ("a", "b") and len(rows) - 1 <= 7
        got += rows[1:]
    assert len(got) == 24 and w.rows == 24 and w.sheets == 4
    empty = pt.RowsWriter(tmp_path / "none.xlsx", ["a"])
    empty.close()
    assert list(load_workbook(tmp_path / "none.xlsx").active.values) == [("a",)]
    assert pt.safe_sheet("a/b[c]:d*e?f\\g" * 3) == ("a_b_c__d_e_f_g" * 3)[:31]
