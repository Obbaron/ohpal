"""Starting DataHUB Generator, DataHUB Monitor and AMPM Viewer.

From the built app, a program it starts would inherit the app's PyInstaller
set-up: its DLL folder (``SetDllDirectory``) and the bootloader's private
environment. AMPM Viewer is a PyInstaller app too, with its own copies of Qt
and Python, so it must start as if from Explorer: the DLL folder is reset
while the program starts (then put back for this app), and
``PYINSTALLER_RESET_ENVIRONMENT`` makes its bootloader start afresh. See
PyInstaller's "Launching External Programs from the Frozen Application".
"""
from __future__ import annotations

import sys
from contextlib import contextmanager

from PyQt6.QtCore import QProcess, QProcessEnvironment


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


@contextmanager
def _plain_dll_search():
    """Windows, built app: no DLL folder of this app's while a program starts."""
    if sys.platform != "win32" or not frozen():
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


def environment() -> QProcessEnvironment:
    """The environment a started program gets: this one, with the built
    app's PyInstaller state reset."""
    env = QProcessEnvironment.systemEnvironment()
    if frozen():
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
    return env


def start(program: str, args: list[str]) -> bool:
    """Start ``program`` on its own (it outlives this app). False if it
    didn't start."""
    proc = QProcess()
    proc.setProgram(program)
    proc.setArguments(list(args))
    proc.setProcessEnvironment(environment())
    with _plain_dll_search():
        ok = proc.startDetached()
    if isinstance(ok, tuple):   # PyQt6: (started, pid)
        ok = ok[0]
    return bool(ok)
