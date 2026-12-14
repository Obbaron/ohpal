"""Builds as Renishaw DataHUB sees them, for OHPAL DataHUB Setup (no Qt).

A build is identified by its ``BuildStarted*.dhxml`` (JSON): the machine's
serial number plus the build's ``startTime``. Its ``.DAT`` folder (under the
input root, e.g. ``D:\\AMPM``) holds that file, one ``AMPM_<n>_L<laser>_*.dat``
per printed layer, and ``BuildEnded*.dhxml`` / ``terminated.txt`` once the print
is over. Its output folder (under the output root) holds a copy of the same
``BuildStarted`` file, DataHUB's ``BuildTokens`` logs and the exported packets
(``Packet data for layer N, laser M.txt``), and optionally the QuantAM parts CSV
and full-plate STL.

Everything here is worked out from those files; nothing is stored. A build's
JobRef is entered when it's set up and lives in its output folder's name
(``JR324_20260514_Ti0.5Cu_OHP``): a ``.mtt`` can be printed more than once, so
its own JR is only the suggestion. The pieces:

- :func:`read_build_started` -> :class:`BuildInfo`;
- :func:`normalise_jobref`, :func:`jobref_of`, :func:`output_name`,
  :func:`file_prefix`: JobRefs and the names made from them;
- :func:`scan`: every build in the input root, with its output folder ->
  :class:`Build` (status, counts, badges, files);
- :func:`classify_file`, :func:`check_parts_csv`, :func:`place_quantam_file`:
  the QuantAM files;
- :func:`create_output_folder`, :func:`rename_output_folder`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path

STATUSES = ("Printing", "Not set up", "Ready for DataHUB", "Exporting", "Stalled",
            "Incomplete", "Exported")

STATUS_LOG = "BuildTokens - Status.log"
TERMINATED = "terminated.txt"
DEFAULT_MACHINES = {"1QHY97": "MAIN", "1QJ059": "RBV"}

_DAT_RE = re.compile(r"^AMPM_(\d+)_L(\d+)_.*\.dat$", re.IGNORECASE)
# The date the machine puts at the end of a build data folder's name:
# JR341_LNC_20260916.mtt_16_09_2026-21_47_28 (its own clock).
_DATA_DATE_RE = re.compile(r"_(\d{2})_(\d{2})_(\d{4})-\d{2}_\d{2}_\d{2}$")
_DAT_STAMP_RE = re.compile(r"_(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})\.dat$", re.IGNORECASE)
_PACKET_RE = re.compile(r"^Packet data for layer (\d+), laser (\d+)\.txt$", re.IGNORECASE)
_TOKENS_LOG_RE = re.compile(r"^BuildTokens_\d{8}-\d{6}\.log$", re.IGNORECASE)
_STATUS_LINE_RE = re.compile(r"Layer:\s*(\d+)\s*\[\s*(Processed|\*+\s*SKIPPED\s*\*+)\s*\]\s*(\S+)")
_JOB_RE = re.compile(r"JR\d+", re.IGNORECASE)
_DATE_TOKEN_RE = re.compile(r"(?<!\d)(\d{8})(?!\d)")
_FILENAME_STAMP_RE = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})\.(\d{1,2})\.(\d{1,2})\.(\d{1,2})")
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

#: A CSV part further than this from its box's centre doesn't match it.
PART_TOLERANCE_MM = 0.5


# --------------------------------------------------------------------------
# The BuildStarted file
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class BuildInfo:
    """What a ``BuildStarted`` ``.dhxml`` says about its build."""

    path: Path
    serial: str
    start: datetime                 # timezone-aware (UTC in the file)
    mtt: str                        # "" when the file has none
    layer_heights_um: tuple[int, ...]
    parts: int

    @property
    def identity(self) -> tuple[str, str]:
        return (self.serial, self.start.astimezone(timezone.utc).isoformat())

    @property
    def start_local(self) -> datetime:
        """``startTime`` in the PC's local time (the AMPM PC is in the UK)."""
        return self.start.astimezone()

    @property
    def layers(self) -> int:
        return len(self.layer_heights_um)

    @property
    def spacing_mm(self) -> float:
        steps = self._steps()
        if not steps:
            return self.layer_heights_um[0] / 1000 if self.layer_heights_um else 0.0
        return max(set(steps), key=steps.count) / 1000

    @property
    def height_mm(self) -> float:
        return self.layer_heights_um[-1] / 1000 if self.layer_heights_um else 0.0

    @property
    def uneven(self) -> bool:
        return len(set(self._steps())) > 1

    def _steps(self) -> list[int]:
        h = self.layer_heights_um
        return [b - a for a, b in pairwise(h)]

    @property
    def job(self) -> str:
        """The job reference (``JR331``) from the ``.mtt`` name, or ""."""
        m = _JOB_RE.search(self.mtt)
        return m.group(0).upper() if m else ""

    @property
    def name(self) -> str:
        """The ``.mtt`` name without the job ref, date tokens or ``.mtt``."""
        return _rest_of_name(self.mtt)


def is_build_started(name: str) -> bool:
    low = name.lower()
    return low.startswith("buildstarted") and low.endswith(".dhxml")


def is_build_ended(name: str) -> bool:
    low = name.lower()
    return low.startswith("buildended") and low.endswith(".dhxml")


def read_build_started(path: str | Path) -> BuildInfo:
    """Read a ``BuildStarted`` ``.dhxml``. ``ValueError`` if it isn't one."""
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        root = raw["version1"]
        build = root["build"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Not a BuildStarted file: {path} ({exc})") from exc
    machine = root.get("machine") or {}
    serial = str(machine.get("serialNumber") or machine.get("name") or "")
    start = _parse_time(build.get("startTime")) or _time_from_name(path.name)
    if start is None:
        start = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    heights = tuple(round(float(h)) for h in build.get("layerHeightsInMicrons") or [])
    return BuildInfo(path=path, serial=serial, start=start,
                     mtt=str(build.get("mttFileName") or ""),
                     layer_heights_um=heights, parts=len(build.get("parts") or []))


def _parse_time(value) -> datetime | None:
    """An ISO time as DataHUB writes it (``Z``, or 7 fractional digits)."""
    if not value:
        return None
    text = re.sub(r"(\.\d{6})\d+", r"\1", str(value).strip()).replace("Z", "+00:00")
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _time_from_name(name: str) -> datetime | None:
    m = _FILENAME_STAMP_RE.search(name)
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------
def safe_name(text: str) -> str:
    """``text`` with the characters Windows refuses in a name replaced by ``_``."""
    return _BAD_CHARS.sub("_", text).strip(" .")


def _rest_of_name(mtt: str, prefix: str = "JR") -> str:
    stem = re.sub(r"\.mtt$", "", mtt.strip(), flags=re.IGNORECASE)
    stem = re.sub(rf"{re.escape(prefix)}\d+", "", stem, count=1, flags=re.IGNORECASE)
    stem = _DATE_TOKEN_RE.sub(lambda m: "" if _is_date(m.group(1)) else m.group(1), stem)
    stem = re.sub(r"[_\s]{2,}", "_", stem)
    return stem.strip("_ -.")


def data_folder_stem(folder_name: str) -> str:
    """A build data folder's name without what the machine adds to the
    ``.mtt`` name (``.mtt`` and its clock's stamp):
    ``JR297_OHP_Ti5Cu.mtt_26_11_2025-14_39_58`` -> ``JR297_OHP_Ti5Cu``."""
    stem = _DATA_DATE_RE.sub("", folder_name or "")
    return re.sub(r"\.mtt$", "", stem, flags=re.IGNORECASE)


def _is_date(token: str) -> bool:
    try:
        d = datetime.strptime(token, "%Y%m%d")  # noqa: DTZ007 - a date, no time
    except ValueError:
        return False
    return 2000 <= d.year <= 2100


DATE_FORMATS = {           # the choices in Settings -> strftime
    "YYYYMMDD": "%Y%m%d",
    "YYYY-MM-DD": "%Y-%m-%d",
    "YYMMDD": "%y%m%d",
    "DDMMYYYY": "%d%m%Y",
}


@dataclass(frozen=True)
class Naming:
    """How output folders (and the QuantAM files in them) are named:
    ``<prefix><n>_<date>_<name>``, ``<prefix><blank>`` for a build without a
    JobRef. Set in DataHUB Setup's Settings."""

    prefix: str = "JR"             # JR324
    blank: str = "XXX"             # JRXXX: no JobRef
    date: str = "YYYYMMDD"         # a key of DATE_FORMATS

    @property
    def blank_jobref(self) -> str:
        return self.prefix + self.blank

    @property
    def strftime(self) -> str:
        return DATE_FORMATS.get(self.date, "%Y%m%d")

    def _date_re(self) -> str:
        return re.escape(self.strftime).replace("%Y", r"\d{4}").replace("%y", r"\d{2}") \
            .replace("%m", r"\d{2}").replace("%d", r"\d{2}")

    def _folder_re(self) -> re.Pattern:
        return re.compile(rf"^{re.escape(self.prefix)}(\d+|{re.escape(self.blank)})"
                          rf"(?:_({self._date_re()}))?(?:_(.*))?$", re.IGNORECASE)

    def normalise(self, text: str) -> str:
        """A JobRef as typed (``324``, ``jr324``, ``JR0324``, ``JRJR324``) as
        it's kept: ``JR324``. "" for none (blank, or the blank text).
        ``ValueError`` when what's left after any prefix isn't a number."""
        t = re.sub(r"\s+", "", text or "").upper()
        pre = self.prefix.upper()
        while pre and t.startswith(pre):
            t = t[len(pre):]
        if t in ("", self.blank.upper()):
            return ""
        if not t.isdigit():
            raise ValueError(f"A JobRef is a number, with or without {self.prefix} in front "
                             f"({self.prefix}324).")
        return f"{self.prefix}{int(t)}"

    def jobref_of(self, folder_name: str) -> str:
        """The JobRef an output folder's name starts with, or "": a blank one,
        or a name that doesn't start ``<prefix><n>``."""
        m = self._folder_re().match(folder_name or "")
        if not m or not m.group(1).isdigit():
            return ""
        return f"{self.prefix}{int(m.group(1))}"

    def date_of(self, folder_name: str) -> str:
        """The date in an output folder's name ("" when it has none)."""
        m = self._folder_re().match(folder_name or "")
        return (m.group(2) or "") if m else ""

    def date_text(self, info: BuildInfo) -> str:
        """The build's ``startTime`` date as folder names write it."""
        return info.start_local.strftime(self.strftime)

    def normalise_date(self, text: str) -> str:
        """A date as typed, checked against the date format (``ValueError``
        if it isn't one)."""
        t = re.sub(r"\s+", "", text or "")
        try:
            return datetime.strptime(t, self.strftime).strftime(self.strftime)  # noqa: DTZ007 - a date
        except ValueError:
            raise ValueError(f"A date is written {self.date} (as {self.example().split('_')[1]}).") from None

    def name_of(self, folder_name: str) -> str:
        """The name part of an output folder's name (after the JobRef and
        date); the whole name when it isn't ``<JobRef>_<date>_<name>``."""
        m = self._folder_re().match(folder_name or "")
        return (m.group(3) or "") if m else folder_name

    def job_in(self, mtt: str) -> str:
        """The first ``<prefix><n>`` in a ``.mtt`` name (its suggested JobRef)."""
        m = re.search(rf"{re.escape(self.prefix)}\d+", mtt or "", re.IGNORECASE)
        return self.normalise(m.group(0)) if m else ""

    def file_prefix(self, info: BuildInfo, jobref: str | None = None, date: str | None = None) -> str:
        """``JR331_20260612``: the JobRef (the blank one when ""; the ``.mtt``'s
        when None) and the date (``startTime``'s when None)."""
        jobref = self.job_in(info.mtt) if jobref is None else jobref
        return f"{jobref or self.blank_jobref}_{date or self.date_text(info)}"

    def folder_prefix(self, info: BuildInfo, folder_name: str) -> str:
        """The ``<JobRef>_<date>`` an output folder's files are named with:
        from its name (the date ``startTime``'s when the name has none)."""
        return self.file_prefix(info, self.jobref_of(folder_name), self.date_of(folder_name) or None)

    def default_name(self, info: BuildInfo, folder_name: str = "") -> str:
        """The name a new output folder is offered: the ``.mtt`` name without
        its JobRef and any date; without a ``.mtt`` name, the build data
        folder's."""
        return _rest_of_name(info.mtt if info.mtt else folder_name, self.prefix)

    def output_name(self, info: BuildInfo, jobref: str | None = None, name: str | None = None,
                    folder_name: str = "", date: str | None = None) -> str:
        """The output folder's name: ``<JobRef>_<date>_<name>``. ``jobref``
        defaults to the ``.mtt``'s, ``name`` to :meth:`default_name`, ``date``
        to ``startTime``'s (never the ``.mtt``'s own date, often wrong)."""
        if name is None:
            name = self.default_name(info, folder_name)
        jr = self.job_in(info.mtt) if jobref is None else self.normalise(jobref)
        d = self.normalise_date(date) if date else None
        return safe_name("_".join(p for p in (self.file_prefix(info, jr, d), safe_name(name)) if p))

    def example(self) -> str:
        return f"{self.prefix}324_{datetime(2026, 5, 14, tzinfo=timezone.utc).strftime(self.strftime)}_Ti0.5Cu_OHP"


NAMING = Naming()      # the defaults (DataHUB Setup passes its Settings' own)


def normalise_jobref(text: str, naming: Naming = NAMING) -> str:
    return naming.normalise(text)


def jobref_of(folder_name: str, naming: Naming = NAMING) -> str:
    return naming.jobref_of(folder_name)


def file_prefix(info: BuildInfo, jobref: str | None = None, naming: Naming = NAMING) -> str:
    return naming.file_prefix(info, jobref)


def output_name(info: BuildInfo, jobref: str | None = None, name: str | None = None,
                folder_name: str = "", naming: Naming = NAMING) -> str:
    return naming.output_name(info, jobref, name, folder_name)


# --------------------------------------------------------------------------
# Folders
# --------------------------------------------------------------------------
def find_build_files(root: str | Path) -> list[Path]:
    """Every ``BuildStarted*.dhxml`` under ``root``: one per build folder; a build
    folder's own subfolders (camera images, exported packets) aren't searched."""
    out: list[Path] = []
    root = Path(root)
    if not root.is_dir():
        return out
    for here, dirs, files in os.walk(root, onerror=lambda _e: None):
        started = sorted(f for f in files if is_build_started(f))
        if started:
            out.append(Path(here) / started[0])
            dirs[:] = []
        else:
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
    return out


def _wrote_here(folder: Path, files, dirs) -> bool:
    """Whether DataHUB has written to ``folder``: its logs or packet files, in
    it or in a subfolder (where :func:`read_export` looks for them)."""
    def ours(name: str) -> bool:
        return name == STATUS_LOG or bool(_TOKENS_LOG_RE.match(name) or _PACKET_RE.match(name))

    if any(ours(f) for f in files):
        return True
    for d in dirs:
        try:
            with os.scandir(folder / d) as it:
                if any(ours(e.name) for e in it):
                    return True
        except OSError:
            continue
    return False


def find_output_folders(root: str | Path) -> tuple[list[Path], list[Path]]:
    """The output root's ``BuildStarted*.dhxml`` files (one per output folder,
    as :func:`find_build_files`), and the folders DataHUB has written to that
    have none: an export whose BuildStarted file was never copied in. Neither
    kind of folder is searched further (their packets aren't listed)."""
    started: list[Path] = []
    bare: list[Path] = []
    root = Path(root)
    if not root.is_dir():
        return started, bare
    for here, dirs, files in os.walk(root, onerror=lambda _e: None):
        names = sorted(f for f in files if is_build_started(f))
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        if names:
            started.append(Path(here) / names[0])
            dirs[:] = []
        elif Path(here) != root and _wrote_here(Path(here), files, dirs):
            bare.append(Path(here))
            dirs[:] = []
    return started, bare


def export_source(folder: Path) -> str:
    """The ``.DAT`` folder DataHUB exported ``folder`` from: the ``From <...>``
    line of its newest timestamped log ('' when there's none). Reads only the
    start of the log."""
    newest: Path | None = None
    for d in _log_dirs(folder):
        try:
            with os.scandir(d) as it:
                for e in it:
                    if _TOKENS_LOG_RE.match(e.name) and (newest is None or e.name > newest.name):
                        newest = Path(e.path)
        except OSError:
            continue
    if newest is None:
        return ""
    try:
        with open(newest, encoding="utf-8", errors="replace") as fh:
            for _ in range(50):
                line = fh.readline()
                if not line:
                    break
                msg = line.split("\t")[-1].strip()
                if msg.startswith("From <"):
                    return msg[6:].rstrip(">")
    except OSError:
        pass
    return ""


def _norm_path(p) -> str:
    """For comparing paths written on Windows with paths found here."""
    return str(p).replace("\\", "/").rstrip("/").lower()


@dataclass
class PrintState:
    """A ``.DAT`` folder: the layers printed so far and whether it has ended."""

    layers: dict[int, int] = field(default_factory=dict)   # layer -> file size
    last_mtime: float | None = None
    first_mtime: float | None = None
    first_stamp: datetime | None = None    # the earliest layer file's time in its name
    last_stamp: datetime | None = None     # (the machine's clock: only differences count)
    ended: bool = False
    terminated: bool = False

    @property
    def printing(self) -> bool:
        return not (self.ended or self.terminated)

    @property
    def count(self) -> int:
        return len(self.layers)

    @property
    def size(self) -> int:
        """The layer files' total size (bytes)."""
        return sum(self.layers.values())

    @property
    def duration(self) -> timedelta | None:
        """From the first layer file to the last: the times in their names
        (one clock, the machine's: hours out or not, the difference holds),
        else their files' times. None with fewer than two."""
        if self.count < 2:
            return None
        if self.first_stamp is not None and self.last_stamp is not None:
            return self.last_stamp - self.first_stamp
        if self.first_mtime is not None and self.last_mtime is not None:
            return timedelta(seconds=self.last_mtime - self.first_mtime)
        return None


def read_print(folder: Path) -> PrintState:
    st = PrintState()
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return st
    for e in entries:
        name = e.name
        if is_build_ended(name):
            st.ended = True
        elif name.lower() == TERMINATED:
            st.terminated = True
        else:
            m = _DAT_RE.match(name)
            if not m:
                continue
            layer = int(m.group(1))
            try:
                s = e.stat()
            except OSError:
                continue
            st.layers[layer] = s.st_size
            st.last_mtime = max(st.last_mtime or 0.0, s.st_mtime)
            st.first_mtime = min(st.first_mtime or s.st_mtime, s.st_mtime)
            stamp = _DAT_STAMP_RE.search(name)
            if stamp:
                try:
                    t = datetime.strptime(stamp.group(1), "%Y-%m-%d_%H-%M-%S")  # noqa: DTZ007 - a difference
                except ValueError:
                    continue
                st.first_stamp = t if st.first_stamp is None else min(st.first_stamp, t)
                st.last_stamp = t if st.last_stamp is None else max(st.last_stamp, t)
    return st


@dataclass
class ExportState:
    """An output folder: DataHUB's logs and the packets written so far."""

    packets: dict[int, int] = field(default_factory=dict)  # layer -> file size
    packets_dir: Path | None = None
    has_logs: bool = False
    processed: set[int] = field(default_factory=set)       # AMPM layers DataHUB processed
    skipped: set[int] = field(default_factory=set)         # AMPM layers DataHUB skipped
    finished: bool = False
    started_at: datetime | None = None
    finished_at: datetime | None = None                    # the log's "Finished" line
    last_update: datetime | None = None
    source: str = ""                                       # the log's "From <...>"
    parts_csv: Path | None = None
    stl: Path | None = None
    datastore: bool = False


def _log_dirs(folder: Path) -> list[Path]:
    dirs = [folder]
    try:
        dirs += sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        pass
    return dirs


def read_export(folder: Path) -> ExportState:
    from ohpal.ampm.setup_build import _is_quantam_csv, _stl_is_support

    st = ExportState()
    status_log = tokens_log = None
    for d in _log_dirs(folder):
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        if d != folder and (d / ".cache").is_dir():
            try:
                st.datastore = st.datastore or any(
                    p.name.startswith("layer=") for p in os.scandir(d / ".cache"))
            except OSError:
                pass
        for e in entries:
            name = e.name
            m = _PACKET_RE.match(name)
            if m:
                try:
                    st.packets[int(m.group(1))] = e.stat().st_size
                except OSError:
                    continue
                st.packets_dir = d
            elif name == STATUS_LOG:
                status_log = Path(e.path)
            elif _TOKENS_LOG_RE.match(name):
                if tokens_log is None or name > tokens_log.name:
                    tokens_log = Path(e.path)
            elif d == folder and name.lower().endswith(".csv") and st.parts_csv is None:
                if _is_quantam_csv(Path(e.path)):
                    st.parts_csv = Path(e.path)
            elif d == folder and name.lower().endswith(".stl"):
                p = Path(e.path)
                if st.stl is None or (_stl_is_support(st.stl) and not _stl_is_support(p)):
                    st.stl = p
    st.has_logs = bool(status_log or tokens_log)
    if status_log is not None:
        _read_status_log(status_log, st)
    if tokens_log is not None:
        _read_tokens_log(tokens_log, st)
    return st


def _log_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _line_time(line: str) -> datetime | None:
    parts = line.split("\t")
    return _parse_time(parts[1].strip()) if len(parts) > 2 else None


def _read_status_log(path: Path, st: ExportState) -> None:
    lines = _log_lines(path)
    for line in lines:
        m = _STATUS_LINE_RE.search(line)
        if not m:
            continue
        layer, state, token = int(m.group(1)), m.group(2), m.group(3)
        if token.upper().startswith("AMPM_"):
            (st.processed if state.startswith("Processed") else st.skipped).add(layer)
        elif token.lower() == "buildended" and state.startswith("Processed"):
            st.finished = True
    t = _line_time(lines[0]) if lines else None
    try:
        mt = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        mt = None
    st.last_update = max((x for x in (t, mt, st.last_update) if x), default=None)


def _read_tokens_log(path: Path, st: ExportState) -> None:
    lines = _log_lines(path)
    for line in lines:
        msg = line.split("\t")[-1].strip()
        if msg.startswith("From <") and not st.source:
            st.source = msg[6:].rstrip(">")
        elif msg == "Finished":
            st.finished = True
            st.finished_at = _line_time(line)
    if lines:
        st.started_at = _line_time(lines[0])
        last = _line_time(lines[-1])
        if last and (st.last_update is None or last > st.last_update):
            st.last_update = last
    try:
        mt = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if st.last_update is None or mt > st.last_update:
            st.last_update = mt
    except OSError:
        pass


# --------------------------------------------------------------------------
# A build
# --------------------------------------------------------------------------
@dataclass
class Build:
    """One build: its BuildStarted file, folders, status and what's in them."""

    info: BuildInfo
    input_dir: Path                         # the .DAT folder
    output_dir: Path | None
    printed: PrintState | None = None
    export: ExportState | None = None
    status: str = "Not set up"
    done: int = 0                           # Printing: layers printed; else packets exported
    total: int = 0                          # Printing: planned layers; else layers to export
    missing: list[int] = field(default_factory=list)
    badges: list[str] = field(default_factory=list)
    rate: float | None = None               # layers / minute
    eta: timedelta | None = None
    stall_note: str = ""
    csv_check: CsvCheck | None = None
    no_build_started: bool = False          # output folder found from DataHUB's log, no .dhxml in it
    naming: Naming = NAMING                 # how its output folder is named

    @property
    def key(self) -> tuple[str, str]:
        return self.info.identity

    @property
    def data_stem(self) -> str:
        """Its build data folder's name without the machine's ``.mtt`` and
        clock stamp (see :func:`data_folder_stem`)."""
        return data_folder_stem(self.input_dir.name)

    @property
    def job(self) -> str:
        """The JobRef in its build data folder's name (the one offered at
        setup). Not the ``.mtt``'s: folders get renamed to fix a JobRef, and
        the folder is what's believed (2026-12-14)."""
        return self.naming.job_in(self.data_stem)

    @property
    def name(self) -> str:
        if self.info.name:
            return self.info.name
        return self.input_dir.name

    @property
    def set_up(self) -> bool:
        """Whether it has its JobRef: an output folder, and done printing."""
        return self.output_dir is not None and self.status not in ("Printing", "Not set up")

    @property
    def jobref(self) -> str:
        """Its JobRef, from its output folder's name ("" for none yet, or blank)."""
        return self.naming.jobref_of(self.output_dir.name) if self.output_dir is not None else ""

    @property
    def folder_date(self) -> str:
        """The date in its output folder's name ("" for none)."""
        return self.naming.date_of(self.output_dir.name) if self.output_dir is not None else ""

    @property
    def folder_name(self) -> str:
        """The name part of its output folder (as entered at setup)."""
        return self.naming.name_of(self.output_dir.name) if self.output_dir is not None else ""

    @property
    def data_name(self) -> str:
        """The build data folder's name (the machine's: ``.mtt`` name and its
        clock's date)."""
        return self.input_dir.name

    @property
    def expected_layers(self) -> list[int]:
        if self.printed is not None and self.printed.layers:
            return sorted(self.printed.layers)
        return list(range(1, self.info.layers + 1))

    @property
    def print_time(self) -> timedelta | None:
        """How long it printed (so far, while printing): see PrintState.duration."""
        return self.printed.duration if self.printed is not None else None

    @property
    def data_size(self) -> int | None:
        """Its layer files' total size (bytes); None without any."""
        return self.printed.size if self.printed is not None and self.printed.count else None

    @property
    def export_time(self) -> timedelta | None:
        """How long DataHUB took, from its log: its first line to its
        "Finished" line. None without one (still exporting, old exports)."""
        e = self.export
        if e is None or e.started_at is None or e.finished_at is None:
            return None
        return max(e.finished_at - e.started_at, timedelta(0))

    def suggested_jobref(self) -> str:
        """The JobRef offered when setting it up: its build data folder's."""
        return self.job

    def suggested_date(self) -> str:
        """The date offered when setting it up, as folder names write it: the
        one in its build data folder's name (the machine's, as it names the
        folder: ``..._16_09_2026-21_47_28``); without one, ``startTime``'s."""
        m = _DATA_DATE_RE.search(self.input_dir.name)
        if m:
            try:
                return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)),
                                tzinfo=timezone.utc).strftime(self.naming.strftime)
            except ValueError:
                pass
        return self.naming.date_text(self.info)

    def suggested_name(self) -> str:
        """The name part offered for its output folder: its build data
        folder's name without the JobRef, any date and the machine's stamp."""
        return _rest_of_name(self.data_stem, self.naming.prefix)

    def proposed_output_name(self) -> str:
        return self.naming.output_name(self.info, self.suggested_jobref(), self.suggested_name(),
                                       date=self.suggested_date())


def scan(input_root: str | Path, output_root: str | Path, *, stall_minutes: float = 10,
         now: datetime | None = None, check_csv: bool = True,
         naming: Naming = NAMING) -> list[Build]:
    """Every build in the input root (a ``.DAT`` folder with its BuildStarted
    file), with its output folder if it has one, newest first. Output folders
    whose build data folder is gone aren't listed (2026-12-14: the app is for
    getting builds from the input root to the output root)."""
    now = now or datetime.now(timezone.utc)
    builds: dict[tuple[str, str], Build] = {}
    seen_in: dict[tuple[str, str], int] = {}
    for f in find_build_files(input_root):
        try:
            info = read_build_started(f)
        except ValueError:
            continue
        seen_in[info.identity] = seen_in.get(info.identity, 0) + 1
        if info.identity not in builds:
            builds[info.identity] = Build(info=info, input_dir=f.parent, output_dir=None,
                                          naming=naming)
    seen_out: dict[tuple[str, str], int] = {}
    started, bare = find_output_folders(output_root)
    for f in started:
        try:
            info = read_build_started(f)
        except ValueError:
            continue
        b = builds.get(info.identity)
        if b is None:
            continue    # (its build data folder is gone: not listed)
        seen_out[info.identity] = seen_out.get(info.identity, 0) + 1
        if b.output_dir is None:
            b.output_dir = f.parent
    for folder in bare:
        b = match_bare_output(folder, builds.values())
        if b is None:
            continue    # (nothing ties it to a build: not listed)
        seen_out[b.key] = seen_out.get(b.key, 0) + 1
        if b.output_dir is None:
            b.output_dir, b.no_build_started = folder, True
    users = jobref_folders(output_root, [b.output_dir for b in builds.values()], naming)
    out = []
    for key, b in builds.items():
        if seen_in.get(key, 0) > 1:
            b.badges.append(f"The same build is in {seen_in[key]} build data folders")
        if seen_out.get(key, 0) > 1:
            b.badges.append(f"The same build has {seen_out[key]} output folders")
        refresh(b, stall_minutes=stall_minutes, now=now, check_csv=check_csv,
                free_bytes=None)
        repeat = jobref_repeat(b, users)
        if repeat:
            b.badges.append(repeat)
        out.append(b)
    out.sort(key=lambda b: b.info.start, reverse=True)
    return out


def jobref_repeat(b: Build, users: dict[str, list[str]]) -> str:
    """The note for a set-up build whose JobRef another output folder uses
    too ("" if none). Only a note (the panel shows it; the list doesn't
    mark it): repeats are common (folders not renamed, stacked builds)."""
    if b.output_dir is not None and b.status != "Printing":
        jr = b.jobref
        others = [n for n in users.get(jr, ()) if n != b.output_dir.name] if jr else []
        if others:
            return f"Repeated JobRef: {jr} is also used by " + ", ".join(others)
    return ""


def jobref_folders(output_root: str | Path, extra=(), naming: Naming = NAMING) -> dict[str, list[str]]:
    """Every JobRef used in the output root -> the folders using it: the
    folders directly in it, and ``extra`` (output folders found deeper)."""
    names: set[str] = set()
    root = Path(output_root)
    try:
        with os.scandir(root) as it:
            names.update(e.name for e in it if e.is_dir() and not e.name.startswith("."))
    except OSError:
        pass
    names.update(Path(p).name for p in extra if p is not None)
    out: dict[str, list[str]] = {}
    for n in sorted(names):
        jr = naming.jobref_of(n)
        if jr:
            out.setdefault(jr, []).append(n)
    return out


def match_bare_output(folder: Path, builds) -> Build | None:
    """The build an output folder without a BuildStarted file was exported
    from: the ``.DAT`` folder named in DataHUB's log, by its full path, else by
    its name alone (the roots may have moved), else, with no log to go by, the
    build whose output folder would have this name. None when nothing fits,
    or more than one build does."""
    builds = list(builds)
    src = export_source(folder)
    if src:
        want = _norm_path(src)
        hits = [b for b in builds if _norm_path(b.input_dir) == want] \
            or [b for b in builds if exported_from(b, src)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    hits = [b for b in builds if b.output_dir is None
            and b.proposed_output_name().lower() == folder.name.lower()]
    return hits[0] if len(hits) == 1 else None


def exported_from(b: Build, source: str) -> bool:
    """Whether a DataHUB log's ``From`` folder (see :func:`export_source`) is
    this build's build data folder: by its full path, else by its name alone
    (the roots may have moved since)."""
    if not source:
        return False
    want = _norm_path(source)
    return _norm_path(b.input_dir) == want or b.input_dir.name.lower() == want.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class FolderCheck:
    """What's in an output folder, to say why it isn't a build's (the setup
    page's JobRef warning)."""

    has_build_started: bool
    source: str = ""            # the DataHUB log's From folder ("" for no log)

    @property
    def source_name(self) -> str:
        return re.split(r"[\\/]", self.source.rstrip("\\/"))[-1] if self.source else ""


def check_output_folder(folder: Path) -> FolderCheck:
    """Whether ``folder`` has a BuildStarted file, and the build data folder
    its DataHUB log says it was exported from."""
    try:
        has = any(is_build_started(e.name) for e in os.scandir(folder))
    except OSError:
        has = False
    return FolderCheck(has, export_source(folder))


def use_output_folder(b: Build, folder: Path) -> Path:
    """Make ``folder`` (an export with no BuildStarted file) the build's
    output folder: copies its BuildStarted file in. ``ValueError`` when the
    folder has one already, or its DataHUB log is another build's."""
    chk = check_output_folder(folder)
    if chk.has_build_started:
        raise ValueError(f"{folder.name} already has a BuildStarted file.")
    if chk.source and not exported_from(b, chk.source):
        raise ValueError(f"{folder.name} was exported from {chk.source_name}, not this build.")
    b.output_dir = folder
    return copy_build_started(b)


def copy_build_started(b: Build) -> Path:
    """Copy the build's BuildStarted file into its output folder (DataHUB was
    run into it without one). Returns the copy."""
    if b.output_dir is None:
        raise ValueError("The build has no output folder.")
    dest = b.output_dir / b.info.path.name
    shutil.copy2(b.info.path, dest)
    b.no_build_started = False
    return dest


def refresh(b: Build, *, stall_minutes: float = 10, now: datetime | None = None,
            check_csv: bool = True, free_bytes: int | None = None) -> Build:
    """Re-read a build's folders and work out its status (in place)."""
    now = now or datetime.now(timezone.utc)
    info = b.info
    b.badges = [x for x in b.badges if x.startswith(("The same build", "Repeated JobRef"))]
    b.missing, b.rate, b.eta, b.stall_note = [], None, None, ""
    b.printed = read_print(b.input_dir)
    b.export = read_export(b.output_dir) if b.output_dir is not None else None
    p, e = b.printed, b.export

    if info.uneven:
        b.badges.append("Layer heights aren't evenly spaced")
    if b.no_build_started and b.output_dir is not None:
        b.badges.append("The output folder has no BuildStarted file")
    # (No check of startTime against the layer files' time stamps: those come
    # from the machine's own clock, which is often hours out, 2026-12-09.)
    # Printed: stopped before its last layer, and layers with no layer file
    # (gaps: a whole print, BuildEnded and all, can still miss some).
    if p is not None and not p.printing and p.count:
        last = max(p.layers)
        if last < info.layers:
            b.badges.append(f"Stopped at layer {last} of {info.layers}")
        gaps = [n for n in range(1, last + 1) if n not in p.layers]
        if gaps:
            n = len(gaps)
            b.badges.append(f"{n} layer{'s have' if n != 1 else ' has'} no layer file: "
                            f"layer{'s' if n != 1 else ''} {format_layers(gaps)}")

    expected = b.expected_layers
    if p is not None and p.printing:
        b.status, b.done, b.total = "Printing", p.count, info.layers
    elif e is None:
        b.status, b.done, b.total = "Not set up", 0, len(expected)
    else:
        b.total = len(expected)
        b.done = len(e.packets)
        if not e.has_logs and not e.packets:
            b.status = "Ready for DataHUB"
        elif e.has_logs and not e.finished:
            b.done = max(len(e.processed), len(e.packets))
            idle = (now - e.last_update) if e.last_update else timedelta(0)
            if idle > timedelta(minutes=stall_minutes):
                b.status = "Stalled"
                b.stall_note = _stall_note(b, free_bytes)
            else:
                b.status = "Exporting"
                if e.started_at and b.done:
                    minutes = (now - e.started_at).total_seconds() / 60
                    if minutes > 0:
                        b.rate = b.done / minutes
                        left = max(b.total - b.done, 0)
                        b.eta = timedelta(minutes=left / b.rate) if b.rate else None
        else:
            have = {k for k, size in e.packets.items() if size > 0}
            b.missing = [x for x in expected if x not in have]
            b.status = "Incomplete" if b.missing else "Exported"
    if check_csv and e is not None and e.parts_csv is not None:
        b.csv_check = check_parts_csv(e.parts_csv, info)
    else:
        b.csv_check = None
    return b


def _stall_note(b: Build, free_bytes: int | None) -> str:
    """Why an export may have stopped, from the files alone."""
    e = b.export
    last = max(e.processed or e.packets or {0})
    when = e.last_update.astimezone().strftime("%H:%M") if e.last_update else ""
    note = f"Stopped after layer {last}" + (f" at {when}" if when else "")
    nxt = next((x for x in b.expected_layers if x > last), None)
    if b.printed is not None and nxt is not None:
        size = b.printed.layers.get(nxt)
        if size is None:
            return note + f". Layer {nxt}'s file is missing from the build data folder."
        if size == 0:
            return note + f". Layer {nxt}'s file is empty."
    if free_bytes is not None and free_bytes < 1 << 30:
        return note + ". The output drive is nearly full."
    return note + ". Check DataHUB Monitor."


def format_span(t: timedelta | None) -> str:
    """``9 h 42 min``, ``16 min``, ``under a minute``; "-" for none."""
    if t is None:
        return "-"
    minutes = round(t.total_seconds() / 60)
    if minutes < 1:
        return "under a minute"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def format_size(n: int | None) -> str:
    """``1.8 GB``, ``640 MB``, ``12 KB``; "-" for none."""
    if n is None:
        return "-"
    for unit, size in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= size:
            return f"{n / size:.1f} {unit}" if n < 10 * size else f"{n / size:.0f} {unit}"
    return f"{n} bytes"


def format_layers(layers: list[int], limit: int = 12) -> str:
    """``112, 113, 140-144`` (runs of 3+ as ranges), cut short after ``limit`` items."""
    items: list[str] = []
    i = 0
    while i < len(layers):
        j = i
        while j + 1 < len(layers) and layers[j + 1] == layers[j] + 1:
            j += 1
        if j - i >= 2:
            items.append(f"{layers[i]}-{layers[j]}")
        else:
            items.extend(str(x) for x in layers[i:j + 1])
        i = j + 1
    if len(items) > limit:
        return ", ".join(items[:limit]) + f" and {len(items) - limit} more"
    return ", ".join(items)


# --------------------------------------------------------------------------
# QuantAM files
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class CsvCheck:
    passed: int            # build parts matched one to one, near their box's centre
    total: int             # the build's parts
    csv_parts: int
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


_CSV_CACHE: dict[tuple, CsvCheck] = {}


def check_parts_csv(csv_path: str | Path, info: BuildInfo) -> CsvCheck:
    """Does a QuantAM parts CSV belong to this build? Its parent parts by
    position: each inside exactly one of the ``.dhxml``'s part boxes, each box
    with exactly one, each within :data:`PART_TOLERANCE_MM` of its box's centre;
    and the same layer thickness."""
    csv_path = Path(csv_path)
    try:
        s1, s2 = csv_path.stat(), info.path.stat()
        key = (str(csv_path), s1.st_size, s1.st_mtime_ns, str(info.path), s2.st_size, s2.st_mtime_ns)
    except OSError:
        key = None
    if key is not None and key in _CSV_CACHE:
        return _CSV_CACHE[key]
    result = _check_parts_csv(csv_path, info)
    if key is not None:
        _CSV_CACHE[key] = result
    return result


def _check_parts_csv(csv_path: Path, info: BuildInfo) -> CsvCheck:
    import numpy as np
    from ohpal.ampm.parts import QuantAMParts
    from ohpal.core.build import BuildParts

    try:
        q = QuantAMParts.from_path(csv_path).parent_parts()
        boxes = BuildParts.from_dhxml(info.path).parts_table()
    except Exception as exc:  # noqa: BLE001 - any unreadable file: a mismatch
        return CsvCheck(0, info.parts, 0, (f"can't be read ({exc})",))
    xy = q.select("x_center", "y_center").to_numpy().astype(float)
    b = boxes.select("x_min", "y_min", "x_max", "y_max").to_numpy().astype(float)
    centres = boxes.select("x_center", "y_center").to_numpy().astype(float)
    inside = ((xy[:, None, 0] >= b[None, :, 0]) & (xy[:, None, 0] <= b[None, :, 2])
              & (xy[:, None, 1] >= b[None, :, 1]) & (xy[:, None, 1] <= b[None, :, 3]))
    per_part = inside.sum(axis=1)
    per_box = inside.sum(axis=0)
    passed, far = 0, 0
    for i in range(len(xy)):
        if per_part[i] != 1:
            continue
        j = int(np.argmax(inside[i]))
        if per_box[j] != 1:
            continue
        if np.hypot(*(xy[i] - centres[j])) > PART_TOLERANCE_MM:
            far += 1
            continue
        passed += 1
    problems = []
    if len(xy) != len(b):
        problems.append(f"{len(xy)} parts in the CSV, {len(b)} in the build")
    outside = int((per_part == 0).sum())
    if outside:
        problems.append(_n(outside, "part") + " outside every part box")
    if far:
        problems.append(_n(far, "part") + f" more than {PART_TOLERANCE_MM:g} mm from their box")
    empty = int((per_box == 0).sum())
    if empty:
        problems.append(_n(empty, "part box", "part boxes") + " with no part")
    crowded = int((per_box > 1).sum())
    if crowded:
        problems.append(_n(crowded, "part box", "part boxes") + " with more than one part")
    if "Layer Thickness" in q.columns and q.height:
        thick = float(q["Layer Thickness"][0])
        if info.layer_heights_um and abs(thick - info.spacing_mm) > 1e-6:
            problems.append(f"layer thickness {thick:g} mm, build {info.spacing_mm:g} mm")
    return CsvCheck(passed, len(b), len(xy), tuple(problems))


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def is_stl(path: str | Path) -> bool:
    """A binary or ASCII STL (by its content)."""
    path = Path(path)
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(84)
            if len(head) == 84:
                n = int.from_bytes(head[80:84], "little")
                if 84 + 50 * n == size:
                    return True
            f.seek(0)
            start = f.read(1024)
    except OSError:
        return False
    return start.lstrip().lower().startswith(b"solid") and b"facet" in start.lower()


def classify_file(path: str | Path) -> tuple[str | None, str]:
    """What a dropped file is: ("csv" | "stl" | "supports", "") or (None, why not)."""
    from ohpal.ampm.setup_build import _is_quantam_csv, _stl_is_support

    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        if _is_quantam_csv(path):
            return "csv", ""
        return None, f"{path.name} isn't a QuantAM parts CSV"
    if suffix == ".stl":
        if not is_stl(path):
            return None, f"{path.name} isn't a readable STL"
        return ("supports" if _stl_is_support(path) else "stl"), ""
    return None, f"{path.name} isn't a parts CSV or an STL"


QUANTAM_SUFFIXES = {"csv": "_parts.csv", "stl": "_fullplate.stl", "supports": "_fullplate_s.stl"}


def quantam_name(info: BuildInfo, kind: str, jobref: str | None = None,
                 naming: Naming = NAMING) -> str:
    """The name a QuantAM file is copied in under (the output folder's JobRef)."""
    return naming.file_prefix(info, jobref) + QUANTAM_SUFFIXES[kind]


def existing_quantam(output_dir: Path, kind: str) -> list[Path]:
    """The files in an output folder that a new ``kind`` file replaces: every
    QuantAM CSV for "csv" (two stop the viewer finding one), every STL else."""
    from ohpal.ampm.setup_build import _is_quantam_csv

    try:
        files = [p for p in output_dir.iterdir() if p.is_file()]
    except OSError:
        return []
    if kind == "csv":
        return [p for p in files if p.suffix.lower() == ".csv" and _is_quantam_csv(p)]
    return [p for p in files if p.suffix.lower() == ".stl"]


def place_quantam_file(src: str | Path, output_dir: str | Path, info: BuildInfo, kind: str,
                       progress=None, chunk: int = 4 << 20, naming: Naming = NAMING) -> Path:
    """Copy ``src`` into ``output_dir`` under :func:`quantam_name`, replacing the
    files :func:`existing_quantam` lists. The copy goes to a temporary name
    first, so an interrupted copy leaves nothing half-written; ``progress(done,
    total)`` is called as it goes."""
    src, output_dir = Path(src), Path(output_dir)
    dest = output_dir / (naming.folder_prefix(info, output_dir.name) + QUANTAM_SUFFIXES[kind])
    tmp = dest.with_name(dest.name + ".part")
    total = src.stat().st_size
    done = 0
    with open(src, "rb") as fin, open(tmp, "wb") as fout:
        while True:
            block = fin.read(chunk)
            if not block:
                break
            fout.write(block)
            done += len(block)
            if progress is not None:
                progress(done, total)
    shutil.copystat(src, tmp)
    for old in existing_quantam(output_dir, kind):
        if old != dest:
            old.unlink(missing_ok=True)
    os.replace(tmp, dest)
    return dest


# --------------------------------------------------------------------------
# The output folder
# --------------------------------------------------------------------------
def create_output_folder(b: Build, output_root: str | Path, name: str) -> Path:
    """Make ``output_root/name`` and copy the build's BuildStarted file into it.
    ``FileExistsError`` if the folder already exists."""
    name = safe_name(name)
    if not name:
        raise ValueError("The folder needs a name.")
    folder = Path(output_root) / name
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copy2(b.info.path, folder / b.info.path.name)
    return folder


def folder_in_use(folder: Path) -> str:
    """Why an output folder mustn't be renamed now ("" if it may): AMPM Viewer
    has set it up or built a DataStore in it, or DataHUB has written to it."""
    try:
        entries = list(os.scandir(folder))
    except OSError as exc:
        return f"it can't be read ({exc})"
    files = [e.name for e in entries if e.is_file()]
    dirs = [e.name for e in entries if e.is_dir()]
    if "config.toml" in files:
        return "AMPM Viewer has set it up (its config.toml)"
    if ".cache" in dirs or any((folder / d / ".cache").is_dir() for d in dirs):
        return "AMPM Viewer has built a DataStore in it"
    if _wrote_here(folder, files, dirs):
        return "DataHUB has exported into it"
    return ""


class FolderInUse(Exception):
    """An output folder that mustn't be renamed (see :func:`folder_in_use`)."""


def rename_output_folder(b: Build, jobref: str, name: str, date: str | None = None) -> Path:
    """Give a build's output folder a new JobRef, date and name: renames the
    folder and the QuantAM files in it named with its JobRef and date. Refused
    (:class:`FolderInUse`) once AMPM Viewer or DataHUB has used the folder;
    ``FileExistsError`` if the name is taken; ``OSError`` if Windows won't
    (the folder open in Explorer). Returns the folder's new path."""
    old = b.output_dir
    if old is None:
        raise ValueError("The build has no output folder.")
    why = folder_in_use(old)
    if why:
        raise FolderInUse(f"{old.name} can't be renamed: {why}.")
    n = b.naming
    jr = n.normalise(jobref)
    new = old.with_name(n.output_name(b.info, jr, name, date=date))
    if new.name == old.name:
        return old
    if new.exists() and new.name.lower() != old.name.lower():
        raise FileExistsError(f"There's already a folder called {new.name}.")
    old_prefix = n.folder_prefix(b.info, old.name) + "_"
    new_prefix = n.folder_prefix(b.info, new.name) + "_"
    os.rename(old, new)
    for suffix in QUANTAM_SUFFIXES.values():
        f = new / (old_prefix + suffix[1:])
        if f.is_file() and old_prefix != new_prefix:
            f.rename(new / (new_prefix + suffix[1:]))
    return new


def free_space(path: str | Path) -> int | None:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None
