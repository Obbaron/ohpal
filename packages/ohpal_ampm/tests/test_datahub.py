"""ohpal.ampm.datahub: builds as DataHUB sees them, from synthetic .DAT and
output folders written in the formats of JR331's logs and JR299's files."""
from __future__ import annotations

import csv
import io
import json
import os
import struct
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from ohpal.ampm import datahub as dh

GUID = "400cfb96-9105-485e-8047-f08b7588264c"
START = datetime(2026, 6, 12, 21, 14, 37, tzinfo=timezone.utc)   # 22:14:37 in London (BST)


def dhxml(folder: Path, *, serial="1QHY97", start=START, mtt="LNC_JR331_20260612.mtt",
          layers=10, parts=((0.0, 0.0), (20.0, 0.0), (0.0, 20.0)), name=None,
          heights=None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"version1": {
        "build": {
            "layerHeightsInMicrons": heights or [30 * (i + 1) for i in range(layers)],
            "material": "Maraging Steel",
            "mttFileName": mtt,
            "name": "",
            "parts": [{"boundingBox": f"{x - 5},{y - 5},0.03,{x + 5},{y + 5},{layers * 0.03}",
                       "name": str(i + 1)} for i, (x, y) in enumerate(parts)],
            "startTime": start.strftime("%Y-%m-%dT%H:%M:%S.000Z") if start else None,
        },
        "machine": {"model": "RenAM 500S", "name": serial, "serialNumber": serial},
    }}
    stamp = (start or START).strftime("%Y.%-m.%-d.%-H.%-M.%-S")
    path = folder / (name or f"BuildStarted {stamp}.dhxml")
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def dat_build(root: Path, folder="1QHY97/LNC_JR331_20260612.mtt_12_06_2026-22_14_37", *,
              printed=10, ended=True, first_stamp=None,
              skip=(), empty=(), **kw) -> Path:
    d = root / folder
    dhxml(d, **kw)
    if first_stamp is None:   # 9 s after the start, in local time (as the machine names them)
        first_stamp = (kw.get("start") or START).astimezone().replace(tzinfo=None) + timedelta(seconds=9)
    (d / "powder").mkdir(exist_ok=True)
    (d / "powder" / "00001_Powder.jpg").write_bytes(b"x")
    for n in range(1, printed + 1):
        if n in skip:
            continue
        t = first_stamp + timedelta(seconds=20 * (n - 1))
        f = d / f"AMPM_{n}_L4_100K_{t:%Y-%m-%d_%H-%M-%S}.dat"
        f.write_bytes(b"" if n in empty else b"d" * 100)
    if ended:
        (d / "BuildEnded 2026.6.13.2.29.39.dhxml").write_text("{}")
        (d / "terminated.txt").write_text("")
    return d


def status_log(folder: Path, layers, *, finished=False, when="2026-06-29T11:29:07.6428368+01:00",
               skipped=()):
    lines = [f"628       \t{when}\t{GUID}\tLayer: 0       \t[Processed       ]\tBuildStarted    \t<D:\\AMPM\\x>"]
    for n in layers:
        state = "*** SKIPPED *** " if n in skipped else "Processed       "
        lines.append(f"Layer: {n:<8}\t[{state}]\t{n:05d}           \t<D:\\AMPM\\x\\powder>")
        lines.append(f"Layer: {n:<8}\t[{state}]\tAMPM_{n}_L4       \t<D:\\AMPM\\x>")
    if finished:
        lines.append(f"Layer: {max(layers)}     \t[Processed       ]\tBuildEnded      \t<D:\\AMPM\\x>")
    (folder / dh.STATUS_LOG).write_text("\n".join(lines) + "\n", encoding="utf-8")


def tokens_log(folder: Path, *, start="2026-06-29T10:46:46.0728826+01:00",
               last="2026-06-29T11:29:07.6442053+01:00", finished=True,
               source="D:\\AMPM\\1QHY97\\LNC_JR331"):
    lines = [f"0         \t{start}\t{GUID}\t{'*' * 64}",
             f"1         \t{start}\t{GUID}\tFrom <{source}>",
             f"2         \t{last}\t{GUID}\tFound <D:\\AMPM\\x\\AMPM_1_L4.dat>"]
    if finished:
        lines += [f"3         \t{last}\t{GUID}\tFinished"]
    (folder / "BuildTokens_20260629-104646.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def packets(folder: Path, layers, empty=()):
    p = folder / "[3] Export Packets"
    p.mkdir(parents=True, exist_ok=True)
    for n in layers:
        (p / f"Packet data for layer {n}, laser 4.txt").write_text("" if n in empty else "x\ty\n")
    return p


def output(root: Path, build_dir: Path, name="JR331_20260612_LNC") -> Path:
    o = root / name
    o.mkdir(parents=True)
    src = next(f for f in build_dir.iterdir() if dh.is_build_started(f.name))
    (o / src.name).write_bytes(src.read_bytes())
    return o


def one(inp, out, **kw):
    builds = dh.scan(inp, out, **kw)
    assert len(builds) == 1, builds
    return builds[0]


NOW = datetime(2026, 6, 29, 10, 30, tzinfo=timezone.utc)   # 11:30 BST


# ---------------------------------------------------------------- the file
def test_reads_the_build_started_file(tmp_path):
    info = dh.read_build_started(dhxml(tmp_path, layers=434, mtt="JR299_OHP_Ti-Sterling.mtt"))
    assert info.serial == "1QHY97" and info.start == START and info.parts == 3
    assert info.layers == 434 and info.spacing_mm == 0.03 and info.height_mm == pytest.approx(13.02)
    assert not info.uneven and info.job == "JR299" and info.name == "OHP_Ti-Sterling"
    assert info.identity == ("1QHY97", "2026-06-12T21:14:37+00:00")
    uneven = dh.read_build_started(dhxml(tmp_path / "u", heights=[30, 60, 100, 130]))
    assert uneven.uneven and uneven.spacing_mm == 0.03
    # No startTime: the file name's time stamp.
    named = dh.read_build_started(dhxml(tmp_path / "n", start=None,
                                        name="BuildStarted_2025.12.2.13.37.55.dhxml"))
    assert named.start == datetime(2025, 12, 2, 13, 37, 55, tzinfo=timezone.utc)
    bad = tmp_path / "BuildStarted x.dhxml"
    bad.write_text("not json")
    with pytest.raises(ValueError):
        dh.read_build_started(bad)


@pytest.mark.parametrize("mtt, folder, want", [
    ("LNC_JR331_20260612.mtt", "", "JR331_20260612_LNC"),
    ("JR299_OHP_Ti-Sterling.mtt", "", "JR299_20260612_OHP_Ti-Sterling"),
    ("JR324_Ti0.5Cu_OHP.mtt", "", "JR324_20260612_Ti0.5Cu_OHP"),
    ("JR331_20250101_wrong_date.mtt", "", "JR331_20260612_wrong_date"),   # always startTime
    ("OHP_test.mtt", "", "JRXXX_20260612_OHP_test"),              # no JobRef: JRXXX
    ("", "Some build folder", "JRXXX_20260612_Some build folder"),
    ("jr12_a:b?.mtt", "", "JR12_20260612_a_b_"),
])
def test_output_name(tmp_path, mtt, folder, want):
    info = dh.read_build_started(dhxml(tmp_path, mtt=mtt))
    assert dh.output_name(info, folder_name=folder) == want


def test_jobrefs_as_typed():
    n = dh.NAMING
    for typed in ("324", "jr324", "JR324", "JR0324", "JRJR324", " jr 324 "):
        assert n.normalise(typed) == "JR324", typed
    assert n.normalise("") == "" and n.normalise("JRXXX") == "" and n.normalise("xxx") == ""
    with pytest.raises(ValueError):
        n.normalise("JR32a")


def test_jobref_and_name_from_the_folder():
    n = dh.NAMING
    assert n.jobref_of("JR324_20260514_Ti0.5Cu_OHP") == "JR324"
    assert n.name_of("JR324_20260514_Ti0.5Cu_OHP") == "Ti0.5Cu_OHP"
    assert n.jobref_of("JR0324_20260514_x") == "JR324"        # older names count as JR324
    assert n.jobref_of("JRXXX_20260514_x") == "" and n.name_of("JRXXX_20260514_x") == "x"
    assert n.jobref_of("JR331_LNC") == "JR331" and n.name_of("JR331_LNC") == "LNC"
    assert n.jobref_of("20260612_OHP_test") == "" and n.name_of("20260612_OHP_test") == "20260612_OHP_test"
    assert n.jobref_of("JR324abc") == ""


def test_naming_from_settings(tmp_path):
    info = dh.read_build_started(dhxml(tmp_path, mtt="J324_Ti.mtt"))
    n = dh.Naming(prefix="J", blank="000", date="YYYY-MM-DD")
    assert n.output_name(info) == "J324_2026-06-12_Ti"
    assert n.output_name(info, "") == "J000_2026-06-12_Ti"
    assert n.jobref_of("J324_2026-06-12_Ti") == "J324" and n.name_of("J324_2026-06-12_Ti") == "Ti"
    assert n.normalise("j0324") == "J324" and n.example() == "J324_2026-05-14_Ti0.5Cu_OHP"


def test_a_date_in_the_name_uses_local_time(tmp_path):
    # 23:30 UTC on the 12th is 00:30 on the 13th in London (BST).
    late = datetime(2026, 6, 12, 23, 30, tzinfo=timezone.utc)
    info = dh.read_build_started(dhxml(tmp_path, start=late))
    assert dh.file_prefix(info) == "JR331_" + late.astimezone().strftime("%Y%m%d")


def test_finds_one_file_per_build_folder(tmp_path):
    dat_build(tmp_path, "1QHY97/a")
    dat_build(tmp_path, "1QJ059/deep/b", start=START + timedelta(days=1),
              name="BuildStarted_2026.6.13.21.14.37.dhxml")
    # A BuildStarted inside a build folder's subfolder isn't another build.
    dhxml(tmp_path / "1QHY97/a/powder", start=START + timedelta(days=2))
    found = dh.find_build_files(tmp_path)
    assert [f.parent.name for f in found] == ["a", "b"]


# ---------------------------------------------------------------- statuses
def test_printing(tmp_path):
    dat_build(tmp_path / "in", printed=4, ended=False)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert (b.status, b.done, b.total) == ("Printing", 4, 10)


def test_not_set_up_and_ready(tmp_path):
    d = dat_build(tmp_path / "in")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert (b.status, b.total) == ("Not set up", 10)
    assert b.proposed_output_name() == "JR331_20260612_LNC"
    o = dh.create_output_folder(b, tmp_path / "out", b.proposed_output_name())
    assert (o / next(d.glob("BuildStarted*")).name).is_file()
    with pytest.raises(FileExistsError):
        dh.create_output_folder(b, tmp_path / "out", b.proposed_output_name())
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.status == "Ready for DataHUB" and b.output_dir == o


def test_exporting_with_rate(tmp_path):
    d = dat_build(tmp_path / "in", printed=10)
    o = output(tmp_path / "out", d)
    status_log(o, range(1, 5), when="2026-06-29T11:29:00+01:00")
    tokens_log(o, start="2026-06-29T11:26:00+01:00", last="2026-06-29T11:29:00+01:00",
               finished=False)
    packets(o, range(1, 5))
    now = datetime(2026, 6, 29, 10, 30, tzinfo=timezone.utc)   # 4 min after it started
    b = one(tmp_path / "in", tmp_path / "out", now=now)
    assert (b.status, b.done, b.total) == ("Exporting", 4, 10)
    assert b.rate == pytest.approx(1.0) and b.eta == timedelta(minutes=6)
    assert b.export.source.startswith("D:\\AMPM")


def test_stalled_and_why(tmp_path):
    d = dat_build(tmp_path / "in", printed=10, empty=(5,))
    o = output(tmp_path / "out", d)
    status_log(o, range(1, 5), when="2026-06-29T09:00:00+01:00")
    tokens_log(o, last="2026-06-29T09:00:00+01:00", finished=False)
    os.utime(o / dh.STATUS_LOG, (time.time() - 3 * 3600,) * 2)
    os.utime(next(o.glob("BuildTokens_*")), (time.time() - 3 * 3600,) * 2)
    b = one(tmp_path / "in", tmp_path / "out", now=datetime.now(timezone.utc))
    assert b.status == "Stalled" and b.done == 4
    assert b.stall_note.startswith("Stopped after layer 4") and "Layer 5's file is empty" in b.stall_note
    b = dh.refresh(b, stall_minutes=10 ** 6, now=datetime.now(timezone.utc))
    assert b.status == "Exporting", "a longer limit: still exporting"


def test_exported_incomplete_and_old_exports(tmp_path):
    d = dat_build(tmp_path / "in", printed=10)
    o = output(tmp_path / "out", d)
    status_log(o, range(1, 11), finished=True, skipped=(7,))
    tokens_log(o)
    packets(o, [n for n in range(1, 11) if n != 7], empty=(9,))
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.status == "Incomplete" and b.missing == [7, 9], "an empty packet is missing too"
    packets(o, [7, 9])
    assert one(tmp_path / "in", tmp_path / "out", now=NOW).status == "Exported"
    # Exported before the app: no logs, packets only.
    for f in list(o.glob("BuildTokens*")):
        f.unlink()
    assert one(tmp_path / "in", tmp_path / "out", now=NOW).status == "Exported"
    (o / "[3] Export Packets" / "Packet data for layer 10, laser 4.txt").unlink()
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.status == "Incomplete" and b.missing == [10]


def test_only_in_the_output_root_isnt_listed(tmp_path):
    """An output folder whose build data folder is gone isn't a build here,
    but its JobRef still counts as used."""
    d = dat_build(tmp_path / "gone", printed=10)
    o = output(tmp_path / "out", d)
    packets(o, range(1, 11))
    assert dh.scan(tmp_path / "in", tmp_path / "out", now=NOW) == []
    jr = dh.NAMING.jobref_of(o.name)
    assert jr and o.name in dh.jobref_folders(tmp_path / "out", [], dh.NAMING)[jr]


def test_matched_by_identity_not_by_name(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d, name="renamed by hand")
    packets(o, range(1, 11))
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and b.status == "Exported"


# ---------------------------------------------- exported, no BuildStarted in it
def bare_output(root: Path, name: str, *, source=None, layers=range(1, 11)) -> Path:
    """An output folder DataHUB exported into without the BuildStarted file."""
    o = root / name
    o.mkdir(parents=True)
    if source is not None:
        status_log(o, list(layers), finished=True)
        tokens_log(o, source=source)
    packets(o, layers)
    return o


def test_export_without_build_started_found_from_its_log(tmp_path):
    d = dat_build(tmp_path / "in")
    o = bare_output(tmp_path / "out", "JR331 export", source=str(d))
    assert dh.find_output_folders(tmp_path / "out") == ([], [o])
    assert dh.export_source(o) == str(d)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and b.no_build_started and (b.status, b.done) == ("Exported", 10)
    assert b.badges == ["The output folder has no BuildStarted file"]
    copy = dh.copy_build_started(b)
    assert copy.parent == o and copy.name == b.info.path.name and not b.no_build_started
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and not b.no_build_started and b.badges == []


def test_matched_by_the_dat_folder_name_when_the_roots_moved(tmp_path):
    d = dat_build(tmp_path / "in")
    o = bare_output(tmp_path / "out", "anything", source="D:\\AMPM\\1QHY97\\" + d.name.upper())
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and b.no_build_started


def test_no_log_matched_only_by_the_expected_name(tmp_path):
    d = dat_build(tmp_path / "in")
    other = bare_output(tmp_path / "out", "JR331 by hand")             # no log, other name
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir is None and b.status == "Not set up", "not guessed"
    other.rename(tmp_path / "out" / b.proposed_output_name())
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir.name == "JR331_20260612_LNC" and b.no_build_started
    assert d == b.input_dir


def test_not_guessed_when_two_builds_fit(tmp_path):
    a = dat_build(tmp_path / "in", folder="1QHY97/same_name")
    dat_build(tmp_path / "in", folder="1QJ059/same_name", serial="1QJ059")
    bare_output(tmp_path / "out", "x", source="E:\\elsewhere\\same_name")
    builds = dh.scan(tmp_path / "in", tmp_path / "out", now=NOW)
    assert len(builds) == 2 and all(b.output_dir is None for b in builds)
    assert a.name == "same_name"


def test_beside_a_proper_output_folder(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    packets(o, range(1, 11))
    bare_output(tmp_path / "out", "JR331 again", source=str(d))
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and not b.no_build_started
    assert b.badges == ["The same build has 2 output folders"]


def test_unmatched_export_not_listed_and_not_walked(tmp_path):
    dat_build(tmp_path / "in")
    o = bare_output(tmp_path / "out", "mystery", source="D:\\AMPM\\gone\\nothing")
    deeper = o / "[3] Export Packets" / "nested"
    dhxml(deeper)                         # inside an export: not searched
    assert dh.find_output_folders(tmp_path / "out") == ([], [o])
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir is None


def test_badges(tmp_path):
    inp = tmp_path / "in"
    dat_build(inp, "a", printed=6, ended=True)                        # stopped early
    dat_build(inp, "b", start=START + timedelta(days=1),
              first_stamp=datetime(2026, 6, 14, 9, 0))  # noqa: DTZ001     # 11 h off: no badge
    dat_build(inp, "c", start=START + timedelta(days=2))
    dat_build(inp, "c copy", start=START + timedelta(days=2))         # the same build twice
    dat_build(inp, "d", start=START + timedelta(days=3), heights=[30, 60, 100])
    builds = {b.input_dir.name: b for b in dh.scan(inp, tmp_path / "out", now=NOW)}
    assert len(builds) == 4
    assert builds["a"].badges == ["Stopped at layer 6 of 10"]
    assert builds["b"].badges == [], "the machine's clock can be hours out: not checked"
    assert builds["c"].badges == ["The same build is in 2 build data folders"]
    assert "Layer heights aren't evenly spaced" in builds["d"].badges
    assert [b.input_dir.name for b in dh.scan(inp, tmp_path / "out", now=NOW)] == ["d", "c", "b", "a"]


def test_datastore_and_quantam_files_seen(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    p = packets(o, range(1, 11))
    (p / ".cache").mkdir()
    (p / ".cache" / "layer=00001.parquet").write_bytes(b"x")
    stl(o / "x_fullplate_s.stl")
    stl(o / "x_fullplate.stl")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.export.datastore and b.export.stl.name == "x_fullplate.stl"


def test_format_layers():
    assert dh.format_layers([112, 113, 140, 141, 142, 143, 144]) == "112, 113, 140-144"
    assert dh.format_layers(list(range(1, 40, 2)), limit=3) == "1, 3, 5 and 17 more"


# ---------------------------------------------------------------- QuantAM
PARENT = ["Sr. No.", "Source Index", "Layer Thickness", "X Position", "Y Position", "Layers Count"]


def quantam_csv(path: Path, centres, thickness="0.03"):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["#", "Renishaw", "Material", "Development"])
    w.writerow(["", "Version", "0.6.1"])
    w.writerow([])
    w.writerow(["#", "Tab - -1", "Parent Parts"])
    w.writerow(["#", *PARENT])
    w.writerow(["ID.", *[f"[T0C{i}]" for i in range(len(PARENT))]])
    for i, (x, y) in enumerate(centres, 1):
        w.writerow(["", str(i), f"Part({i})", thickness, str(x), str(y), "333"])
    w.writerow([])
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def stl(path: Path, triangles=2):
    path.write_bytes(b"\0" * 80 + struct.pack("<I", triangles) + b"\0" * 50 * triangles)
    return path


def test_parts_csv_check(tmp_path):
    info = dh.read_build_started(dhxml(tmp_path / "b"))
    good = dh.check_parts_csv(quantam_csv(tmp_path / "good.csv",
                                          [(0.01, 0.0), (20.0, -0.01), (0.0, 20.0)]), info)
    assert good.ok and (good.passed, good.total) == (3, 3)
    shifted = dh.check_parts_csv(quantam_csv(tmp_path / "s.csv",
                                             [(4.0, 0.0), (24.0, 0.0), (4.0, 20.0)]), info)
    assert not shifted.ok and shifted.passed == 0
    assert shifted.problems == ("3 parts more than 0.5 mm from their box",)
    short = dh.check_parts_csv(quantam_csv(tmp_path / "m.csv", [(0, 0), (20, 0)]), info)
    assert short.problems == ("2 parts in the CSV, 3 in the build", "1 part box with no part")
    out = dh.check_parts_csv(quantam_csv(tmp_path / "o.csv", [(0, 0), (20, 0), (90, 90)]), info)
    assert "1 part outside every part box" in out.problems
    thick = dh.check_parts_csv(quantam_csv(tmp_path / "t.csv", [(0, 0), (20, 0), (0, 20)],
                                           thickness="0.04"), info)
    assert thick.problems == ("layer thickness 0.04 mm, build 0.03 mm",) and thick.passed == 3
    junk = tmp_path / "junk.csv"
    junk.write_text("#,Renishaw,Material,Development\nnothing\n")
    assert not dh.check_parts_csv(junk, info).ok


def test_classify_files(tmp_path):
    assert dh.classify_file(quantam_csv(tmp_path / "p.csv", [(0, 0)])) == ("csv", "")
    (tmp_path / "other.csv").write_text("a,b\n1,2\n")
    assert dh.classify_file(tmp_path / "other.csv") == (None, "other.csv isn't a QuantAM parts CSV")
    assert dh.classify_file(stl(tmp_path / "JR331.stl")) == ("stl", "")
    assert dh.classify_file(stl(tmp_path / "JR331_s.stl")) == ("supports", "")
    (tmp_path / "ascii.stl").write_text("solid x\n facet normal 0 0 1\n")
    assert dh.classify_file(tmp_path / "ascii.stl") == ("stl", "")
    (tmp_path / "bad.stl").write_text("nope")
    assert dh.classify_file(tmp_path / "bad.stl")[0] is None
    assert dh.classify_file(tmp_path / "x.txt")[0] is None


def test_place_quantam_files(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    info = dh.read_build_started(next(o.glob("BuildStarted*")))
    old = quantam_csv(o / "old_parts.csv", [(0, 0)])
    seen = []
    dest = dh.place_quantam_file(quantam_csv(tmp_path / "new.csv", [(0, 0), (20, 0), (0, 20)]),
                                 o, info, "csv", progress=lambda a, t: seen.append((a, t)), chunk=64)
    assert dest.name == "JR331_20260612_parts.csv" and not old.exists()
    assert seen and seen[-1][0] == seen[-1][1]
    src = stl(tmp_path / "plate_s.stl")
    assert dh.place_quantam_file(src, o, info, "supports").name == "JR331_20260612_fullplate_s.stl"
    assert src.exists(), "a copy: the original stays"
    dh.place_quantam_file(stl(tmp_path / "plate.stl"), o, info, "stl")
    assert sorted(p.name for p in o.glob("*.stl")) == ["JR331_20260612_fullplate.stl"]
    assert not list(o.glob("*.part"))


# ---------------------------------------------------------------- JobRefs
def test_a_reprint_is_its_own_build_and_a_repeated_jobref_is_flagged(tmp_path):
    """The same .mtt printed twice: two builds, each with its own folder; only
    a JobRef used by two output folders is flagged, on both."""
    a = dat_build(tmp_path / "in")
    b = dat_build(tmp_path / "in", "1QHY97/LNC_JR331_20260612.mtt_14_06_2026-09_00_00",
                  start=START + timedelta(days=2))
    output(tmp_path / "out", a)
    builds = dh.scan(tmp_path / "in", tmp_path / "out", now=NOW)
    assert len(builds) == 2
    by_dir = {x.input_dir: x for x in builds}
    assert by_dir[a].jobref == "JR331" and by_dir[b].jobref == ""
    assert not by_dir[a].badges and not by_dir[b].badges, "not set up: no note yet (setup says so)"
    assert by_dir[b].data_name == b.name and by_dir[b].suggested_jobref() == "JR331"
    output(tmp_path / "out", b, name="JR331_20260614_LNC")
    builds = dh.scan(tmp_path / "in", tmp_path / "out", now=NOW)
    for x in builds:
        assert any(m.startswith("Repeated JobRef: JR331 is also used by") for m in x.badges), x.badges
    # A folder with no build of its own counts too; a blank JobRef never does.
    (tmp_path / "out" / "JR331_20200101_old").mkdir()
    (tmp_path / "out" / "JR331_20260614_LNC").rename(tmp_path / "out" / "JRXXX_20260614_LNC")
    by_dir = {x.input_dir: x for x in dh.scan(tmp_path / "in", tmp_path / "out", now=NOW)}
    assert any("JR331_20200101_old" in m for m in by_dir[a].badges)
    assert by_dir[b].jobref == "" and not by_dir[b].badges


def test_renaming_an_output_folder(tmp_path):
    """A new JobRef and name rename the folder and its QuantAM files; refused
    once DataHUB or AMPM Viewer has used it."""
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    (o / "JR331_20260612_parts.csv").write_text("x")
    (o / "notes.txt").write_text("x")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    new = dh.rename_output_folder(b, "360", "LNC_repeat")
    assert new.name == "JR360_20260612_LNC_repeat" and not o.exists()
    assert sorted(p.name for p in new.iterdir() if not p.name.startswith("Build")) == [
        "JR360_20260612_parts.csv", "notes.txt"]
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert (b.jobref, b.folder_name, b.folder_date) == ("JR360", "LNC_repeat", "20260612")
    new = dh.rename_output_folder(b, "JR360", "LNC_repeat", "20260601")
    assert new.name == "JR360_20260601_LNC_repeat" and (new / "JR360_20260601_parts.csv").is_file()
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.folder_date == "20260601"
    with pytest.raises(ValueError, match="written YYYYMMDD"):
        dh.rename_output_folder(b, "JR360", "x", "2026-06-01")
    assert dh.rename_output_folder(b, "", "LNC").name == "JRXXX_20260612_LNC"
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    (tmp_path / "out" / "JR400_20260612_LNC").mkdir()
    with pytest.raises(FileExistsError):
        dh.rename_output_folder(b, "JR400", "LNC")
    (b.output_dir / "config.toml").write_text("")
    with pytest.raises(dh.FolderInUse, match="AMPM Viewer"):
        dh.rename_output_folder(b, "JR401", "LNC")
    (b.output_dir / "config.toml").unlink()
    packets(b.output_dir, [1])
    with pytest.raises(dh.FolderInUse, match="DataHUB"):
        dh.rename_output_folder(b, "JR401", "LNC")


def test_quantam_files_take_the_folders_jobref(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d, name="JR360_20260612_LNC")
    src = tmp_path / "a.csv"
    src.write_text("x")
    info = dh.read_build_started(next(d.glob("BuildStarted*")))
    assert dh.place_quantam_file(src, o, info, "csv").name == "JR360_20260612_parts.csv"
    o2 = output(tmp_path / "out", d, name="JR361_20260101_LNC")
    assert dh.place_quantam_file(src, o2, info, "csv").name == "JR361_20260101_parts.csv", "the folder's date"


# ---------------------------------------------------------------- times and sizes
def test_print_time_data_size_and_export_time(tmp_path):
    """Print time from the layer files' names (the machine's clock: only the
    difference counts), data size from their sizes, export time from
    DataHUB's log once it has finished."""
    d = dat_build(tmp_path / "in", printed=10)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.print_time == timedelta(seconds=20 * 9), "first to last layer file"
    assert b.data_size == 10 * 100 and b.export_time is None
    o = output(tmp_path / "out", d)
    packets(o, range(1, 11))
    tokens_log(o, start="2026-06-29T10:46:46+01:00", last="2026-06-29T11:28:46+01:00", finished=False)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.export_time is None, "not finished yet"
    tokens_log(o, start="2026-06-29T10:46:46+01:00", last="2026-06-29T11:28:46+01:00", finished=True)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.export_time == timedelta(minutes=42)
    # No times in the names: the files' own times.
    for f in d.glob("AMPM_*.dat"):
        n = int(f.name.split("_")[1])
        f.rename(f.with_name(f"AMPM_{n}_L4_100K.dat"))
        os.utime(f.with_name(f"AMPM_{n}_L4_100K.dat"), (1000 + 60 * n, 1000 + 60 * n))
    assert one(tmp_path / "in", tmp_path / "out", now=NOW).print_time == timedelta(minutes=9)


def test_spans_and_sizes_written():
    assert dh.format_span(None) == "-" and dh.format_span(timedelta(seconds=20)) == "under a minute"
    assert dh.format_span(timedelta(minutes=16)) == "16 min"
    assert dh.format_span(timedelta(hours=9, minutes=42, seconds=10)) == "9 h 42 min"
    assert dh.format_size(None) == "-" and dh.format_size(512) == "512 bytes"
    assert dh.format_size(12_400) == "12 KB" and dh.format_size(1_840_000_000) == "1.8 GB"
    assert dh.format_size(640_000_000) == "640 MB"


def test_a_whole_print_with_layer_files_missing(tmp_path):
    """Ended with BuildEnded at its last layer, but layer files missing in
    between (JR341: 2706 of 2772): not "stopped", the gaps named."""
    dat_build(tmp_path / "in", printed=10, skip=(3, 4, 5, 8))
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.badges == ["4 layers have no layer file: layers 3-5, 8"]
    assert b.total == 6, "the export expects the layer files there are"


def test_stopped_early_with_a_gap_too(tmp_path):
    dat_build(tmp_path / "in", printed=6, skip=(2,))
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.badges == ["Stopped at layer 6 of 10", "1 layer has no layer file: layer 2"]


def test_suggested_date_from_the_build_data_folder(tmp_path):
    """The date offered at setup is the one in the build data folder's name
    (as the machine named it), not startTime's; without one, startTime's."""
    dat_build(tmp_path / "in", "1QHY97/LNC_JR331_20260612.mtt_01_02_2026-10_00_00")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.suggested_date() == "20260201" and b.info.start_local.strftime("%Y%m%d") == "20260612"
    assert b.proposed_output_name() == "JR331_20260201_LNC"
    assert dh.Naming(date="YYYY-MM-DD").output_name(b.info, date="2026-02-01").startswith("JR331_2026-02-01")
    dat_build(tmp_path / "in2", "1QHY97/odd folder")
    assert one(tmp_path / "in2", tmp_path / "out", now=NOW).suggested_date() == "20260612", "startTime's"


def test_jobref_and_name_from_the_build_data_folder(tmp_path):
    """Until it's set up, a build's JobRef and name come from its build data
    folder's name (renamed to fix a JobRef: JR297 here), not the .mtt's
    (JR293); then from its output folder's name."""
    dat_build(tmp_path / "in", "1QJ059/JR297_OHP_Ti5Cu.mtt_26_11_2025-14_39_58",
              mtt="JR293_OHP_Ti5Cu.mtt")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.info.mtt == "JR293_OHP_Ti5Cu.mtt" and b.data_stem == "JR297_OHP_Ti5Cu"
    assert (b.job, b.suggested_jobref(), b.suggested_name()) == ("JR297", "JR297", "OHP_Ti5Cu")
    assert b.proposed_output_name() == "JR297_20251126_OHP_Ti5Cu"
    o = dh.create_output_folder(b, tmp_path / "out", "JR300_20251126_Renamed")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and (b.jobref, b.folder_name) == ("JR300", "Renamed")
    assert dh.data_folder_stem("JR324_Ti0.5Cu_OHP.mtt_14_05_2026-15_54_13") == "JR324_Ti0.5Cu_OHP"
    assert dh.data_folder_stem("odd folder") == "odd folder"


def test_check_and_use_an_output_folder(tmp_path):
    """An export with no BuildStarted file the scan couldn't tie to a build:
    what's in it, and claiming it (refused when its log is another build's,
    or it has a BuildStarted file already)."""
    d = dat_build(tmp_path / "in")
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    nolog = bare_output(tmp_path / "out", "no log here")
    other = bare_output(tmp_path / "out", "another build's", source="D:\\AMPM\\x\\elsewhere")
    ours = bare_output(tmp_path / "out", "ours, moved", source="E:\\old\\" + d.name)
    assert dh.check_output_folder(nolog) == dh.FolderCheck(False, "")
    chk = dh.check_output_folder(other)
    assert not chk.has_build_started and chk.source_name == "elsewhere"
    assert not dh.exported_from(b, chk.source) and dh.exported_from(b, str(d))
    assert dh.exported_from(b, dh.check_output_folder(ours).source), "by name: the roots moved"
    with pytest.raises(ValueError, match="exported from elsewhere"):
        dh.use_output_folder(b, other)
    dest = dh.use_output_folder(b, nolog)
    assert dest.parent == nolog and b.output_dir == nolog and dh.check_output_folder(nolog).has_build_started
    with pytest.raises(ValueError, match="already has a BuildStarted file"):
        dh.use_output_folder(b, nolog)


def test_output_folder_contents_and_delete(tmp_path):
    """What deleting an output folder takes with it; deleting it, read-only
    files too."""
    import stat

    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    packets(o, range(1, 4))
    (o / "config.toml").write_text("x")
    (o / "[3] Export Packets" / ".cache").mkdir()
    (o / "JR331_20260612_parts.csv").write_text("x")
    ro = o / "locked.txt"
    ro.write_text("x")
    ro.chmod(stat.S_IREAD)
    c = dh.output_folder_contents(o)
    assert c.packets == 3 and c.files == 7 and c.size > 0
    assert c.viewer == ("its setup (config.toml)", "its DataStore")
    assert c.quantam == ("JR331_20260612_parts.csv",)
    assert dh.delete_output_folder(o) == [] and not o.exists()


def test_datahub_log_named_with_a_space(tmp_path):
    """DataHUB on the AMPM PC names its log ``BuildTokens 20260602-141402.log``
    (a space, not ``_``: JR327). It's found all the same: the export with no
    BuildStarted file is tied to its build by the log's From line, and the
    finish time read from it. With both spellings, the newer stamp wins."""
    d = dat_build(tmp_path / "in", "1QHY97/JR327_AhmadiB20260522.mtt_23_05_2026-00_38_43",
                  printed=10, mtt="JR327_AhmadiB20260522.mtt")
    o = bare_output(tmp_path / "out", "JR327_02062026", source=str(d))
    (o / "BuildTokens_20260629-104646.log").rename(o / "BuildTokens 20260629-104646.log")
    assert dh.export_source(o) == str(d)
    b = one(tmp_path / "in", tmp_path / "out", now=NOW)
    assert b.output_dir == o and b.no_build_started and b.status == "Exported"
    assert b.export.finished_at is not None
    (o / "BuildTokens_20260101-000000.log").write_text("1\tt\tid\tFrom <D:\\elsewhere>\n")
    assert dh.export_source(o) == str(d), "by the stamp, not the name: the spaced one is newer"


def test_datastore_and_quantam_file_removal(tmp_path):
    d = dat_build(tmp_path / "in")
    o = output(tmp_path / "out", d)
    p = packets(o, range(1, 4))
    (p / ".cache").mkdir()
    (p / ".cache" / "layer=00001.parquet").write_bytes(b"x")
    assert dh.datastore_dirs(o) == [p / ".cache"]
    assert dh.clear_datastore(o) == [] and dh.datastore_dirs(o) == [] and p.is_dir()
    csv = o / "JR331_20260612_parts.csv"
    csv.write_text("x")
    (o / "config.toml").write_text("[paths]\nparts_csv = 'JR331_20260612_parts.csv'\n")
    assert dh.viewer_uses(o, csv.name) and not dh.viewer_uses(o, "other.stl")
    csv.chmod(0o444)
    dh.remove_quantam_file(csv)
    assert not csv.exists()
