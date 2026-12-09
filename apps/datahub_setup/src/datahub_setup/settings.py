"""Settings, for the whole PC: a JSON file every user of the AMPM PC shares
(``%PROGRAMDATA%\\OHPAL\\DataHUB Setup\\settings.json`` on Windows).
``DATAHUB_SETUP_SETTINGS`` names another file (the tests use it)."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ohpal.ampm.datahub import DEFAULT_MACHINES


@dataclass
class Settings:
    input_root: str = "D:\\AMPM"
    output_root: str = "D:\\PROCESSED_DATA_ONLY_JRef_plus_date"
    generator: str = ""          # DataHUB Generator's .exe
    monitor: str = ""            # DataHUB Monitor's .exe
    viewer: str = ""             # AMPM Viewer's .exe ('': the one installed, see installed_viewer)
    stall_minutes: int = 10
    machines: dict = field(default_factory=lambda: dict(DEFAULT_MACHINES))

    def machine(self, serial: str) -> str:
        return self.machines.get(serial) or serial


# AMPM Viewer's Windows setup (apps/ampm_viewer/installer/ampm-viewer.iss):
# its AppId, which never changes, and the program it installs.
VIEWER_APP_ID = "{9A17E715-545F-4475-BA2B-AF543A030839}"
VIEWER_EXE = "AMPM Viewer.exe"


def installed_viewer() -> str:
    """AMPM Viewer as its setup installed it for the user running this app
    (it installs per user): the folder Windows lists for it under installed
    programs, else the setup's default folder. '' when it isn't there."""
    if sys.platform != "win32":
        return ""
    found: list[Path] = []
    try:
        import winreg

        key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{VIEWER_APP_ID}_is1"
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, key) as k:
                    where, _kind = winreg.QueryValueEx(k, "InstallLocation")
                found.append(Path(where) / VIEWER_EXE)
            except OSError:
                pass
    except ImportError:
        pass
    local = os.environ.get("LOCALAPPDATA")
    if local:
        found.append(Path(local) / "Programs" / "AMPM Viewer" / VIEWER_EXE)
    return next((str(p) for p in found if p.is_file()), "")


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
    return s


def save(s: Settings) -> Path:
    """Write the settings (``OSError`` if the folder can't be written)."""
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return p
