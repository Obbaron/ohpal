"""Opening a build folder named on the command line, as OHPAL DataHUB Setup's
"Open in AMPM Viewer" does (``OHPAL AMPM Viewer.exe <build folder>``).

- No copy running: the new one opens the build itself. A build with a
  DataStore opens on its data; one without goes straight to the setup page,
  with no question.
- A copy running with nothing open: the new start hands the build over and
  quits; it opens there.
- The same build already open there: the new start quits; nothing reloads.
- Other work open there: the running copy says no and the new start opens
  the build in its own window, so that work is never replaced.
- A copy that doesn't answer (one from before this) counts as no.
- A folder gone by the time it's handed over: a notice. (On the command
  line, only a folder that exists counts: anything else is ignored, as before.)
- File > Open on a folder with no DataStore asks once, not twice.

Run with a build copy whose DataStore is built (argv[1])."""
import _harness  # noqa: F401  (first: temp settings and folders, see _harness.py)
import os, shutil, subprocess, sys, time
from pathlib import Path
from PyQt6.QtNetwork import QLocalServer
from ampm_viewer.shell.app import _App
app = _App([])
from ampm_viewer.shell import message_dialog, single_instance
from ampm_viewer.shell.window import MainWindow

BUILD = Path(sys.argv[1]).resolve()
notices = []
message_dialog.tell = lambda _p, title, text, **k: notices.append(text)

def pump(n=20):
    for _ in range(n): app.processEvents(); time.sleep(0.005)

def wait(cond, what, limit=60):
    t0 = time.time()
    while not cond():
        if time.time() - t0 > limit:
            raise AssertionError(f"timed out waiting for {what}")
        pump(2)

def loaded(w):
    return w.session.store is not None and not w.controller.is_busy()

def fresh(name):
    """A copy of the build's inputs only: no config.toml, no DataStore."""
    out = _harness.ROOT / name
    out.mkdir()
    for p in BUILD.iterdir():
        if p.is_dir() and p.name.startswith("[3]"):
            shutil.copytree(p, out / p.name,
                            ignore=shutil.ignore_patterns(".cache", "exports"))
        elif p.suffix.lower() in (".dhxml", ".csv", ".stl"):
            shutil.copy2(p, out / p.name)
    return out

ENV = dict(os.environ, PYTHONUTF8="1")
def start(*args):
    return subprocess.Popen([sys.executable, "-m", "ampm_viewer", *map(str, args)],
                            env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

def ended(proc, limit=60):
    """Pump until the second start ends; its exit code and how long it took."""
    t0 = time.time()
    while proc.poll() is None:
        if time.time() - t0 > limit:
            proc.kill()
            raise AssertionError("the second start kept running")
        pump(2)
    return proc.returncode, time.time() - t0

# The offer blocks, so in-process ones run on a thread while this one answers.
from PyQt6.QtCore import QThread
class Offer(QThread):
    def __init__(self, folder): super().__init__(); self.folder = folder; self.result = None
    def run(self): self.result = single_instance.offer_build(str(self.folder))
def offer(folder):
    t0 = time.time(); t = Offer(folder); t.start()
    wait(lambda: t.isFinished(), "the offer", limit=15)
    return t.result, time.time() - t0

# -- the command line ---------------------------------------------------------
bf = single_instance.build_folder
gone = str(_harness.ROOT / "gone")
assert bf([]) is None and bf(["a.ampmplot", "--x", "notes.txt", gone]) is None
assert bf(["--x", "p.AMPMPLOT", gone, str(BUILD), str(_harness.ROOT)]) == str(BUILD)
assert single_instance.offer_build(str(BUILD)) is False, "nothing running: open it yourself"
print("the command line: the first argument that is a folder")

# -- no copy running: opened here, straight onto its data or the setup page ----
setups = []
w = MainWindow(); w.show(); pump()
w.session.setupRequired.connect(lambda payload: setups.append(payload))
asked = []
w.controller._confirm = lambda text, **k: (asked.append(text), True)[1]
new = fresh("JR299-new")
w.open_build_folder(str(new))
wait(lambda: setups and not w.controller.is_busy(), "the setup page")
assert not asked, asked
assert (new / "config.toml").is_file() and w.session.build_name == new.name
print("a build without a DataStore: straight to the setup page, no question")
w.controller.shutdown(); w.close(); pump()

w = MainWindow(); w.show(); pump()
w.controller._confirm = lambda text, **k: (asked.append(text), True)[1]
listener = single_instance.Listener(w.open_files, app, on_build=w.offer_build)
assert listener.listening

# -- a running copy with nothing open: the second start hands the build over ----
code, took = ended(start(BUILD))
assert code == 0
wait(lambda: loaded(w) and w.session.result is not None, "the handed-over build")
assert w.session.build_name == BUILD.name and not asked
assert w.controller.is_open(BUILD) and w.controller.is_open(str(BUILD) + os.sep)
print(f"nothing open here: the second start handed it over and quit ({took:.1f} s)")

# -- the same build again: quits, nothing reloads ------------------------------
store = w.session.store
code, _ = ended(start(BUILD))
assert code == 0
pump(20)
assert w.session.store is store and "already open" in w._log.text(), w._log.text()
print("the same build: the window comes forward, nothing reloads")

# -- other work open: the running copy says no ---------------------------------
other = fresh("JR299-other")
result, took = offer(other)
assert result is False and took < 2, (result, took)
assert not (other / "config.toml").exists(), "nothing was opened here"
proc = start(other)
wait(lambda: (other / "config.toml").exists(), "the second start opening its own window")
assert proc.poll() is None, "the second start should stay open with the build"
proc.kill(); proc.wait()
assert w.session.store is store and w.session.build_name == BUILD.name
print("another build while one is open: opened in a window of its own; this one untouched")

# -- no listener for builds, or a copy that doesn't answer (one from before
#    this): both count as no, quickly ------------------------------------------
listener.close()
mute = single_instance.Listener(w.open_files, app)   # no on_build: always no
assert mute.listening
result, took = offer(BUILD)
assert result is False and took < 2, (result, took)
mute.close()
old = QLocalServer(); QLocalServer.removeServer(single_instance.server_name())
assert old.listen(single_instance.server_name())
old.newConnection.connect(lambda: old.nextPendingConnection().disconnectFromServer())
result, took = offer(BUILD)
assert result is False and took < 3, (result, took)
old.close()
print("a copy that answers nothing (from before this) counts as no")

# -- a folder gone by the time it's handed over: a notice -------------------------
w2 = MainWindow(); w2.show(); pump()
assert w2.offer_build(gone) is True
pump(20)
assert notices and "wasn't found" in notices[-1] and w2.session.store is None
print("a folder that's gone: a notice")

# -- File > Open on a folder with no DataStore asks once -------------------------
asked.clear()
w2.controller._confirm = lambda text, **k: (asked.append(text.splitlines()[0]), True)[1]
w2.controller.open_recent(str(fresh("JR299-open")))
wait(lambda: not w2.controller.is_busy() and w2.session.store is not None, "File > Open")
assert asked == ["No DataStore found for this build."], asked
print("File > Open, no DataStore: asked once")

print("ALL OK")
w.controller.shutdown(); w2.controller.shutdown()
