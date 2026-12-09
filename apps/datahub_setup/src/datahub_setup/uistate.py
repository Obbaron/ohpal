"""How the window was when it was last closed, so it opens the same way: its
size and place (maximised or not), the list's column widths and sort, the
machine filter, the selected build, and the panel's width when you dragged it.

Kept per user (the Settings are for the whole PC): ``ui.ini`` in
``%APPDATA%\\OHPAL\\DataHUB Setup`` on Windows (``~/.config/OHPAL/DataHUB
Setup`` elsewhere). ``DATAHUB_SETUP_UI`` names another file (the tests).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QByteArray, QSettings

ENV = "DATAHUB_SETUP_UI"


def path() -> Path:
    chosen = os.environ.get(ENV)
    if chosen:
        return Path(chosen)
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "OHPAL" / "DataHUB Setup" / "ui.ini"


def store() -> QSettings:
    return QSettings(str(path()), QSettings.Format.IniFormat)


def get_bytes(s: QSettings, key: str) -> QByteArray | None:
    value = s.value(key)
    return value if isinstance(value, QByteArray) and not value.isEmpty() else None


def get_json(s: QSettings, key: str, default=None):
    try:
        return json.loads(s.value(key, "")) if s.value(key) else default
    except (TypeError, ValueError):
        return default


def set_json(s: QSettings, key: str, value) -> None:
    s.setValue(key, json.dumps(value))
