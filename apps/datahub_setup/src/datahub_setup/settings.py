"""Settings, for the whole PC: a JSON file every user of the AMPM PC shares
(``%PROGRAMDATA%\\OHPAL\\DataHUB Setup\\settings.json`` on Windows).
``DATAHUB_SETUP_SETTINGS`` names another file (the tests use it)."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ohpal.ampm.datahub import DATE_FORMATS, DEFAULT_MACHINES, Naming


@dataclass
class Settings:
    input_root: str = "D:\\AMPM"
    output_root: str = "D:\\PROCESSED_DATA_ONLY_JRef_plus_date"
    generator: str = ""          # DataHUB Generator's .exe (AMPM Viewer is found: installed_viewer)
    monitor: str = ""            # DataHUB Monitor's .exe ("": looked for beside the Generator)
    open_generator: bool = True  # Create output folder opens DataHUB Generator too
    stall_minutes: int = 10
    machines: dict = field(default_factory=lambda: dict(DEFAULT_MACHINES))
    # Output folder names: <prefix><n>_<date>_<name> (see ohpal.ampm.datahub.Naming)
    jobref_prefix: str = "JR"
    jobref_blank: str = "XXX"    # the JobRef's place when a build has none: JRXXX
    date_format: str = "YYYYMMDD"

    def machine(self, serial: str) -> str:
        return self.machines.get(serial) or serial

    def naming(self) -> Naming:
        return Naming(prefix=self.jobref_prefix, blank=self.jobref_blank, date=self.date_format)


# AMPM Viewer's Windows setup (apps/ampm_viewer/installer/ampm-viewer.iss):
# its AppId, which never changes, and the program it installs.
VIEWER_APP_ID = "{9A17E715-545F-4475-BA2B-AF543A030839}"
VIEWER_EXE = "OHPAL AMPM Viewer.exe"
# The first version that opens a build folder given on its command line (older
# ones open with nothing loaded), and the first named OHPAL AMPM Viewer.
MIN_VIEWER = (2, 6, 0)


def installed_viewer() -> str:
    """AMPM Viewer as its setup installed it for the user running this app
    (it installs per user): the folder Windows lists for it under installed
    programs, else the setup's default folder. '' when it isn't there,
    which includes versions before 2.6.0 (named AMPM Viewer.exe)."""
    if sys.platform != "win32":
        return ""
    folders: list[Path] = []
    try:
        import winreg

        key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{VIEWER_APP_ID}_is1"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, key) as k:
                    where, _kind = winreg.QueryValueEx(k, "InstallLocation")
                folders.append(Path(where))
            except OSError:
                pass
    except ImportError:
        pass
    local = os.environ.get("LOCALAPPDATA")
    if local:
        folders.append(Path(local) / "Programs" / "AMPM Viewer")
    return next((str(f / VIEWER_EXE) for f in folders if (f / VIEWER_EXE).is_file()), "")


def file_version(path) -> tuple[int, ...] | None:
    """A Windows program's version from its file properties (the viewer's
    build writes its version there: 2.6.0 is 2.6.0.0). None off Windows or
    when the file has none."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class FixedFileInfo(ctypes.Structure):     # the start of VS_FIXEDFILEINFO
        _fields_ = [("signature", ctypes.c_uint32), ("struc_version", ctypes.c_uint32),
                    ("file_version_ms", ctypes.c_uint32), ("file_version_ls", ctypes.c_uint32)]

    api = ctypes.WinDLL("version")
    api.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    api.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    api.GetFileVersionInfoW.restype = wintypes.BOOL
    api.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                                   ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    api.VerQueryValueW.restype = wintypes.BOOL
    size = api.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    data = ctypes.create_string_buffer(size)
    if not api.GetFileVersionInfoW(str(path), 0, size, data):
        return None
    info, length = ctypes.c_void_p(), wintypes.UINT()
    if not api.VerQueryValueW(data, "\\", ctypes.byref(info), ctypes.byref(length)) or \
            length.value < ctypes.sizeof(FixedFileInfo):
        return None
    fixed = ctypes.cast(info, ctypes.POINTER(FixedFileInfo)).contents
    if fixed.signature != 0xFEEF04BD:
        return None
    ms, ls = fixed.file_version_ms, fixed.file_version_ls
    return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


def viewer_problem(program: str) -> str | None:
    """Why ``program`` can't open builds from this app, or None when it can:
    it must be AMPM Viewer 2.6.0 or later. Its version is read from the file;
    on Windows a program without one is refused too. (Off Windows, where the
    app is only run for development, an unreadable version is let through.)"""
    need = ".".join(map(str, MIN_VIEWER))
    version = file_version(program)
    if version is None:
        if sys.platform != "win32":
            return None
        return (f"{program} isn't AMPM Viewer {need} or later (it has no version "
                f"number). Reinstall AMPM Viewer.")
    if version[:3] < MIN_VIEWER:
        have = ".".join(map(str, version[:3]))
        return (f"AMPM Viewer {have} can't open builds from DataHUB Setup: it needs "
                f"{need} or later. Install the latest AMPM Viewer.")
    return None


def path() -> Path:
    env = os.environ.get("DATAHUB_SETUP_SETTINGS")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("PROGRAMDATA") or "C:\\ProgramData")
        return base / "OHPAL" / "DataHUB Setup" / "settings.json"
    return Path.home() / ".config" / "ohpal-datahub-setup" / "settings.json"


def load() -> Settings:
    try:
        raw = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    known = {f.name for f in fields(Settings)}
    s = Settings(**{k: v for k, v in raw.items() if k in known})
    if not isinstance(s.machines, dict):
        s.machines = dict(DEFAULT_MACHINES)
    try:
        s.stall_minutes = max(1, int(s.stall_minutes))
    except (TypeError, ValueError):
        s.stall_minutes = 10
    d = Settings()
    s.jobref_prefix = valid_prefix(s.jobref_prefix) or d.jobref_prefix
    s.jobref_blank = valid_blank(s.jobref_blank) or d.jobref_blank
    s.open_generator = s.open_generator is not False and s.open_generator not in (0, "false", "0")
    if s.date_format not in DATE_FORMATS:
        s.date_format = d.date_format
    return s


def find_monitor(generator: str) -> str:
    """DataHUB Monitor's program, looked for beside DataHUB Generator's (in its
    folder, then the folder above): an .exe with "monitor" in its name. ""
    if there's none."""
    if not generator:
        return ""
    here = Path(generator).parent
    for folder in (here, here.parent):
        try:
            hits = sorted(p for p in folder.glob("*.exe") if "monitor" in p.name.lower())
        except OSError:
            continue
        if hits:
            return str(hits[0])
        try:
            subs = sorted(d for d in folder.iterdir() if d.is_dir() and "monitor" in d.name.lower())
        except OSError:
            subs = []
        for d in subs:
            exes = sorted(p for p in d.glob("*.exe") if "monitor" in p.name.lower())
            if exes:
                return str(exes[0])
    return ""


def valid_prefix(text) -> str:
    """A JobRef prefix: letters only, capitals (``JR``); "" if not."""
    t = str(text or "").strip().upper()
    return t if t.isalpha() and t.isascii() else ""


def valid_blank(text) -> str:
    """The blank JobRef's text after the prefix: letters, not a number
    (``XXX``); "" if not."""
    t = str(text or "").strip().upper()
    return t if t.isalpha() and t.isascii() else ""


def save(s: Settings) -> Path:
    """Write the settings (``OSError`` if the folder can't be written)."""
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return p
