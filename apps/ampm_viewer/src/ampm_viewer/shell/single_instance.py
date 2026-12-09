"""Files opened from outside the app (a double-clicked ``.ampmplot``) go to
the AMPM Viewer already running, rather than starting another copy.

Windows and Linux start the program again with the file on its command line:
the new process hands the file to the running one over a local socket (a
named pipe on Windows) and quits. macOS never starts a second copy: it sends
the running app a ``FileOpen`` event (handled in ``app.py``).

A build folder on the command line (OHPAL DataHUB Setup's "Open in AMPM
Viewer" starts the app with one) is offered to the running app instead
(``offer_build``), which answers. It takes the build when that build is the
one it has open (its window just comes forward) or when it has nothing open
(the build opens there). Otherwise it says no, and the new process opens the
build in its own window, so the work open in the other is left alone. A copy
of the app from before this answers nothing, which counts as no.

The running app listens with ``Listener``; ``forward`` and ``offer_build``
are the new process's side. A plain start (no file) always opens a new
window, so two builds can still be open side by side in two copies of the
app. The socket's name comes from the AMPM folder, so copies that keep
their settings apart (another ``AMPM_DATA_DIR``) don't hand files to each
other.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from . import settings

OPENABLE = (".ampmplot",)   # the files the app opens when given one
_TIMEOUT_MS = 1000
_REPLY_MS = 5000            # for the running app to say whether it took a build
TAKEN, DECLINED = b"taken", b"no"


def server_name() -> str:
    key = str(settings.data_dir()).encode("utf-8")
    return "ampm-viewer-" + hashlib.sha1(key).hexdigest()[:12]


def openable(args) -> list[str]:
    """The arguments that are files the app opens (by their extension)."""
    return [a for a in args if str(a).lower().endswith(OPENABLE)]


def build_folder(args) -> str | None:
    """The build folder named on the command line: the first argument that
    is a folder. Anything else that isn't a file the app opens is ignored,
    as it always was."""
    for arg in args:
        arg = str(arg)
        if arg and not arg.startswith("-") and Path(arg).is_dir():
            return arg
    return None


def forward(paths: list[str]) -> bool:
    """Give ``paths`` to the AMPM Viewer already running. False when none is
    listening (the caller opens them itself)."""
    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(_TIMEOUT_MS):
        return False
    _allow_foreground()
    sock.write(json.dumps(paths).encode("utf-8") + b"\n")
    ok = sock.waitForBytesWritten(_TIMEOUT_MS)
    sock.disconnectFromServer()
    return ok


def offer_build(folder: str) -> bool:
    """Offer the build in ``folder`` to the AMPM Viewer already running. True
    when it took it (it has that build open, or nothing open); False when
    none is running, it has other work open, or it didn't answer. Then the
    caller opens the build itself."""
    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(_TIMEOUT_MS):
        return False
    _allow_foreground()
    sock.write(json.dumps({"build": folder}).encode("utf-8") + b"\n")
    if not sock.waitForBytesWritten(_TIMEOUT_MS):
        sock.abort()
        return False
    reply = bytearray()
    deadline = time.monotonic() + _REPLY_MS / 1000
    while not reply.endswith(b"\n"):
        left = int((deadline - time.monotonic()) * 1000)
        if left <= 0 or not sock.waitForReadyRead(left):
            break
        reply.extend(bytes(sock.readAll()))
    reply.extend(bytes(sock.readAll()))   # what came with the disconnect
    sock.abort()
    return bytes(reply).strip() == TAKEN


def _allow_foreground() -> None:
    """Windows only lets the foreground process bring a window to the front:
    let the running app raise its window for the file we hand it."""
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    except Exception:  # noqa: BLE001 - only means the window may not come forward
        pass


class Listener(QObject):
    """Receives what a later start hands over: files, for ``on_files``, and a
    build folder, for ``on_build``, which returns whether it took the build
    (the answer goes back to that start). ``listening`` is False when another
    copy already listens."""

    def __init__(self, on_files: Callable[[list[str]], None], parent=None,
                 on_build: Callable[[str], bool] | None = None) -> None:
        super().__init__(parent)
        self._on_files = on_files
        self._on_build = on_build
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        name = server_name()
        # Another copy listening keeps the name (on Linux and macOS Qt would
        # let a second listen take it over silently). Otherwise clear a
        # socket file left by a copy that crashed, then listen.
        probe = QLocalSocket()
        probe.connectToServer(name)
        if probe.waitForConnected(200):
            probe.abort()
        else:
            QLocalServer.removeServer(name)
            self._server.listen(name)
        self.listening = self._server.isListening()
        self._server.newConnection.connect(self._accept)

    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            buf = bytearray()

            def read(sock=sock, buf=buf) -> None:
                buf.extend(bytes(sock.readAll()))
                if not buf.endswith(b"\n"):
                    return
                try:
                    message = json.loads(buf.decode("utf-8"))
                except ValueError:
                    message = None
                buf.clear()
                if isinstance(message, dict):
                    self._answer(sock, message.get("build"))
                    return
                try:
                    paths = [str(p) for p in message]
                except TypeError:
                    paths = []
                sock.disconnectFromServer()
                if paths:
                    self._on_files(paths)

            sock.readyRead.connect(read)
            sock.disconnected.connect(sock.deleteLater)
            read()

    def _answer(self, sock: QLocalSocket, folder) -> None:
        """Say whether this copy takes the build, then hang up (the answer
        is written before the socket closes)."""
        taken = False
        if isinstance(folder, str) and folder and self._on_build is not None:
            try:
                taken = bool(self._on_build(folder))
            except Exception:  # noqa: BLE001 - then the other start opens it
                taken = False
        sock.write((TAKEN if taken else DECLINED) + b"\n")
        sock.flush()
        sock.disconnectFromServer()

    def close(self) -> None:
        self._server.close()
