"""OHPAL DataHUB Setup, opened from AMPM Viewer.

DataHUB Setup has no installer (it's a folder copied onto the AMPM PC), so
the viewer can't find it: its program is set in Settings (General > DataHUB
Setup). Until it is (not set by default), nothing in the viewer mentions it:
no File tab entry, no link on the DataStore page.

DataHUB Setup is a PyInstaller app with its own Qt and Python, as the viewer
is, so it's started as if from Explorer (see ``start``): the viewer's DLL
folder is cleared while it starts and ``PYINSTALLER_RESET_ENVIRONMENT`` makes
its bootloader start afresh (PyInstaller's "Launching External Programs from
the Frozen Application").
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtCore import QProcess, QProcessEnvironment

from .settings import app_settings

KEY = "tools/datahub_setup"     # its program (OHPAL DataHUB Setup.exe); unset: none


def program() -> str:
    """DataHUB Setup's program as set in Settings ("" when it isn't)."""
    value = app_settings().value(KEY, "")
    return str(value) if value else ""


def set_program(path) -> None:
    """Set (a path) or clear (None / "") DataHUB Setup's program."""
    s = app_settings()
    if path:
        s.setValue(KEY, str(path))
    else:
        s.remove(KEY)
    s.sync()


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


@contextmanager
def _plain_dll_search():
    """Windows, built app: no DLL folder of this app's while a program starts."""
    if sys.platform != "win32" or not _frozen():
        yield
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_unicode_buffer(32768)
    had = kernel32.GetDllDirectoryW(len(buf), buf)
    kernel32.SetDllDirectoryW(None)
    try:
        yield
    finally:
        if had:
            kernel32.SetDllDirectoryW(buf.value)


def start(path: str | None = None) -> str:
    """Start DataHUB Setup on its own (it outlives the viewer). "" when it
    started, else why not."""
    path = path or program()
    if not path:
        return "DataHUB Setup isn't set. Set where it is in Settings (General)."
    if not Path(path).is_file():
        return f"DataHUB Setup wasn't found at {path}. Set where it is in Settings (General)."
    proc = QProcess()
    proc.setProgram(path)
    proc.setWorkingDirectory(str(Path(path).parent))
    env = QProcessEnvironment.systemEnvironment()
    if _frozen():
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
    proc.setProcessEnvironment(env)
    with _plain_dll_search():
        ok = proc.startDetached()
    if isinstance(ok, tuple):   # PyQt6: (started, pid)
        ok = ok[0]
    return "" if ok else f"DataHUB Setup didn't start ({path})."
