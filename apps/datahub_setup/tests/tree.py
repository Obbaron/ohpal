"""A fake input root (.DAT folders) and output root (DataHUB exports) with a
build in every status, in the formats of JR331's logs and JR299's files. Used
by the tests and for screenshots (``python tests/tree.py OUT_DIR``)."""
from __future__ import annotations

import csv
import io
import json
import os
import struct
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

GUID = "400cfb96-9105-485e-8047-f08b7588264c"
PARTS = [(x, y) for x in (-40.0, -20.0, 0.0, 20.0) for y in (-20.0, 0.0, 20.0)]   # 12 parts


def write_dhxml(folder: Path, serial: str, start: datetime, mtt: str, layers: int,
                parts=PARTS, name: str | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"version1": {
        "build": {"layerHeightsInMicrons": [30 * (i + 1) for i in range(layers)],
                  "material": "Maraging Steel", "mttFileName": mtt, "name": "",
                  "parts": [{"boundingBox": f"{x - 5},{y - 5},0.03,{x + 5},{y + 5},{layers * 0.03:.2f}",
                             "name": str(i + 1)} for i, (x, y) in enumerate(parts)],
                  "startTime": start.strftime("%Y-%m-%dT%H:%M:%S.000Z")},
        "machine": {"model": "RenAM 500S", "name": serial, "serialNumber": serial}}}
    stamp = f"{start.year}.{start.month}.{start.day}.{start.hour}.{start.minute}.{start.second}"
    path = folder / (name or f"BuildStarted {stamp}.dhxml")
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def dat_folder(root: Path, serial: str, start: datetime, mtt: str, layers: int, printed: int,
               ended: bool = True, first_offset_h: float = 0.0) -> Path:
    local = start.astimezone().replace(tzinfo=None)
    d = root / serial / f"{mtt}_{local:%d_%m_%Y-%H_%M_%S}"
    write_dhxml(d, serial, start, mtt, layers)
    (d / "powder").mkdir(exist_ok=True)
    first = local + timedelta(seconds=9, hours=first_offset_h)
    for n in range(1, printed + 1):
        t = first + timedelta(seconds=20 * (n - 1))
        (d / f"AMPM_{n}_L4_100K_{t:%Y-%m-%d_%H-%M-%S}.dat").write_bytes(b"d" * 64)
    if ended:
        (d / "BuildEnded x.dhxml").write_text("{}")
        (d / "terminated.txt").write_text("")
    return d


def out_folder(root: Path, dat: Path, name: str) -> Path:
    """An output folder with the build's BuildStarted file, named
    ``<JR>_<startTime date>_<rest>`` from ``name`` (``JR350_Ti64_Coupons``)."""
    jr, _, rest = name.partition("_")
    start = _start_of(dat)
    o = root / f"{jr}_{start.astimezone():%Y%m%d}_{rest}"
    o.mkdir(parents=True, exist_ok=True)
    src = next(dat.glob("BuildStarted*"))
    (o / src.name).write_bytes(src.read_bytes())
    return o


def _start_of(dat: Path) -> datetime:
    raw = json.loads(next(dat.glob("BuildStarted*")).read_text(encoding="utf-8"))
    return datetime.fromisoformat(raw["version1"]["build"]["startTime"].replace("Z", "+00:00"))


def packets(o: Path, layers) -> Path:
    p = o / "[3] Export Packets"
    p.mkdir(exist_ok=True)
    for n in layers:
        (p / f"Packet data for layer {n}, laser 4.txt").write_text("x\ty\n")
    return p


def logs(o: Path, layers, *, finished: bool, started: datetime, last: datetime,
         age_s: float = 0.0, skipped=(), source: str = "D:\\AMPM\\build") -> None:
    def iso(t):
        return t.astimezone().isoformat(timespec="microseconds")
    lines = [f"{len(layers)}\t{iso(last)}\t{GUID}\tLayer: 0       \t[Processed       ]\tBuildStarted    \t<D:\\AMPM>"]
    for n in layers:
        state = "*** SKIPPED *** " if n in skipped else "Processed       "
        lines.append(f"Layer: {n:<8}\t[{state}]\tAMPM_{n}_L4       \t<D:\\AMPM>")
    if finished:
        lines.append(f"Layer: {max(layers)}     \t[Processed       ]\tBuildEnded      \t<D:\\AMPM>")
    (o / "BuildTokens - Status.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    tok = [f"0         \t{iso(started)}\t{GUID}\t{'*' * 64}",
           f"1         \t{iso(started)}\t{GUID}\tFrom <{source}>",
           f"2         \t{iso(last)}\t{GUID}\tFound <D:\\AMPM\\build\\AMPM_1_L4.dat>"]
    if finished:
        tok.append(f"3         \t{iso(last)}\t{GUID}\tFinished")
    name = f"BuildTokens_{started.astimezone():%Y%m%d-%H%M%S}.log"
    (o / name).write_text("\n".join(tok) + "\n", encoding="utf-8")
    when = time.time() - age_s
    for f in (o / "BuildTokens - Status.log", o / name):
        os.utime(f, (when, when))


def quantam_csv(path: Path, centres=PARTS, thickness: str = "0.03") -> Path:
    heads = ["Sr. No.", "Source Index", "Layer Thickness", "X Position", "Y Position", "Layers Count"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["#", "Renishaw", "Material", "Development"])
    w.writerow(["", "Version", "0.6.1"])
    w.writerow([])
    w.writerow(["#", "Tab - -1", "Parent Parts"])
    w.writerow(["#", *heads])
    w.writerow(["ID.", *[f"[T0C{i}]" for i in range(len(heads))]])
    for i, (x, y) in enumerate(centres, 1):
        w.writerow(["", str(i), f"Part({i})", thickness, str(x), str(y), "300"])
    w.writerow([])
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def stl(path: Path, triangles: int = 4) -> Path:
    path.write_bytes(b"\0" * 80 + struct.pack("<I", triangles) + b"\0" * 50 * triangles)
    return path


def make(base: Path) -> tuple[Path, Path]:
    """``base/in`` and ``base/out``, a build in every status. Returns both."""
    inp, out = base / "in", base / "out"
    now = datetime.now(timezone.utc)
    day = timedelta(days=1)

    def at(d):
        return (now - d * day).replace(second=0, microsecond=0)

    # Printing
    dat_folder(inp, "1QJ059", at(0.2), "JR352_IN718_Lattice.mtt", 120, 48, ended=False)
    # Not set up
    dat_folder(inp, "1QHY97", at(1), "JR351_SP_Walls.mtt", 60, 60)
    # Not set up: a reprint of JR350's .mtt (its JR is already used)
    dat_folder(inp, "1QJ059", at(0.6), "JR350_Ti64_Coupons.mtt", 50, 50)
    # Ready for DataHUB
    d = dat_folder(inp, "1QHY97", at(2), "JR350_Ti64_Coupons.mtt", 50, 50)
    out_folder(out, d, "JR350_Ti64_Coupons")
    # Stalled (no log update for 40 min)
    d = dat_folder(inp, "1QJ059", at(6), "JR349_AlSi10Mg_Bars.mtt", 90, 90)
    o = out_folder(out, d, "JR349_AlSi10Mg_Bars")
    packets(o, range(1, 41))
    logs(o, range(1, 41), finished=False, started=now - timedelta(hours=1),
         last=now - timedelta(minutes=40), age_s=40 * 60)
    quantam_csv(o / "JR349_parts.csv", [(x + 3, y) for x, y in PARTS])          # not this build's
    stl(o / "JR349_fullplate.stl")
    # Exported, with a DataStore
    d = dat_folder(inp, "1QHY97", at(8), "JR348_FELD_RS_Bars.mtt", 40, 40)
    o = out_folder(out, d, "JR348_FELD_RS_Bars")
    p = packets(o, range(1, 41))
    (p / ".cache").mkdir(exist_ok=True)
    (p / ".cache" / "layer=00001.parquet").write_bytes(b"x")
    logs(o, range(1, 41), finished=True, started=now - 3 * day, last=now - 3 * day + timedelta(minutes=9),
         age_s=3 * 86400)
    quantam_csv(o / "JR348_parts.csv")
    stl(o / "JR348_fullplate.stl")
    # Incomplete
    d = dat_folder(inp, "1QJ059", at(10), "JR347_OHP_CuCr.mtt", 60, 60)
    o = out_folder(out, d, "JR347_OHP_CuCr")
    have = [n for n in range(1, 61) if n not in (12, 13, 40, 41, 42, 43, 44)]
    packets(o, have)
    logs(o, range(1, 61), finished=True, started=now - 9 * day, last=now - 9 * day + timedelta(minutes=12),
         age_s=9 * 86400, skipped=(12, 13, 40, 41, 42, 43, 44))
    quantam_csv(o / "JR347_parts.csv")
    # Exporting; its layer files named 11 h from startTime (the machine's clock:
    # no badge)
    d = dat_folder(inp, "1QHY97", at(30), "LNC_JR331_20260612.mtt", 120, 120, first_offset_h=11)
    o = out_folder(out, d, "JR331_LNC")
    packets(o, range(1, 81))
    logs(o, range(1, 81), finished=False, started=now - timedelta(minutes=8), last=now)
    quantam_csv(o / "JR331_parts.csv")
    stl(o / "JR331_fullplate.stl")
    # Exported before the app: no logs; and a copy of its .DAT folder (a duplicate)
    d = dat_folder(inp, "1QJ059", at(60), "JR299_OHP_Ti-Sterling.mtt", 30, 30)
    o = out_folder(out, d, "JR299_OHP_Ti-Sterling")
    packets(o, range(1, 31))
    quantam_csv(o / "JR299_parts.csv")
    stl(o / "JR299_fullplate.stl")
    copy = inp / "old" / d.name
    copy.mkdir(parents=True)
    for f in d.iterdir():
        if f.is_file():
            (copy / f.name).write_bytes(f.read_bytes())
    # Only in the output root (its .DAT folder cleared out): not listed
    gone = dat_folder(base / "gone", "1QJ059", at(90), "JR288_Old_Build.mtt", 20, 20)
    o = out_folder(out, gone, "JR288_Old_Build")
    packets(o, range(1, 21))
    return inp, out


if __name__ == "__main__":
    print(make(Path(sys.argv[1])))
