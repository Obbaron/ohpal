"""OHPAL DataHUB Setup on a fake input and output root (tests/tree.py): the
list, sorting, the side panel's steps, Create, the paths popup, the QuantAM
files, notifications and settings."""
from __future__ import annotations

import sys
from pathlib import Path

import tree
from datahub_setup import settings as sm
from datahub_setup.model import CSV, JOB, MACHINE, STARTED, STATUS
from ohpal.ampm import datahub as dh
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QLabel, QPushButton


def rows(w, col=JOB):
    p = w.proxy
    return [p.index(r, col).data() for r in range(p.rowCount())]


def key(w, job):
    return next(b.key for b in w.model.builds if b.job == job)


def texts(w):
    return " | ".join(lab.text() for lab in w.panel.widget().findChildren(QLabel))


def push(w, name) -> QPushButton:
    found = [b for b in w.panel.widget().findChildren(QPushButton) if b.objectName() == name]
    assert found, name
    return found[0]


def test_list(win):
    w = win
    status = dict(zip(rows(w), rows(w, STATUS)))
    assert status == {"JR352": "Printing", "JR351": "Not set up", "JR350": "Ready for DataHUB",
                      "JR349": "Stalled", "JR348": "Exported", "JR347": "Incomplete",
                      "JR331": "Exporting", "JR299": "Exported", "JR288": "Exported"}
    assert rows(w) == ["JR352", "JR351", "JR350", "JR349", "JR348", "JR347", "JR331", "JR299", "JR288"]
    assert set(rows(w, MACHINE)) == {"MAIN", "RBV"}
    machine = w.proxy.index(0, MACHINE)
    assert machine.data(Qt.ItemDataRole.ToolTipRole) == "1QJ059"
    assert dict(zip(rows(w), rows(w, CSV)))["JR349"] == "✗", "another build's CSV"
    badged = {j for j, b in zip(rows(w), (w.proxy.index(r, JOB).data(Qt.ItemDataRole.UserRole + 3)
                                          for r in range(w.proxy.rowCount()))) if b}
    assert badged == {"JR299"}, "JR331's clock is 11 h out: not a badge"
    name = w.proxy.index(rows(w).index("JR288"), 2).data(Qt.ItemDataRole.ToolTipRole)
    assert "wasn't found" in name, "only in the output root"
    assert w.counts.text() == "9 builds  ·  1 printing  ·  1 exporting  ·  1 stalled  ·  1 incomplete"
    assert "GB free" in w.free_label.text()


def test_sort_is_stable_and_kept(win):
    w = win
    w.table.sortByColumn(STATUS, Qt.SortOrder.AscendingOrder)
    assert rows(w) == ["JR352", "JR351", "JR350", "JR331", "JR349", "JR347", "JR348", "JR299", "JR288"], \
        "workflow order; ties newest first (the previous sort)"
    w.table.sortByColumn(MACHINE, Qt.SortOrder.AscendingOrder)
    assert rows(w) == ["JR351", "JR350", "JR331", "JR348", "JR352", "JR349", "JR347", "JR299", "JR288"], \
        "by machine, then status, then newest first"
    w.table.sortByColumn(MACHINE, Qt.SortOrder.DescendingOrder)
    assert rows(w)[:4] == ["JR352", "JR349", "JR347", "JR299"], "only the clicked column reverses"
    before = rows(w)
    w.rescan()
    assert rows(w) == before, "the order survives a refresh"
    w.table.sortByColumn(STARTED, Qt.SortOrder.DescendingOrder)
    assert rows(w)[0] == "JR352"


def test_search_and_machine_filter(win):
    w = win
    w.search.setText("jr34")
    assert rows(w) == ["JR349", "JR348", "JR347"]
    w.search.setText("cucr")
    assert rows(w) == ["JR347"]
    w.search.setText("")
    w.machine.setCurrentText("MAIN")
    assert rows(w) == ["JR351", "JR350", "JR348", "JR331"]


def test_steps_per_status(win):
    w = win
    w.select(key(w, "JR352"))
    assert "Wait until the build has finished printing" in texts(w)
    w.show_paths()
    assert not w.popup.isVisible(), "no DataHUB while printing"
    w.select(key(w, "JR331"))
    t = texts(w)
    assert "80 of 120" in t and "min left" in t and "another build" not in t
    assert not [x for x in w.panel.widget().findChildren(QPushButton) if x.objectName() == "OpenViewer"], \
        "not reached yet: the title only"
    w.select(key(w, "JR349"))
    t = texts(w)
    assert "Stopped after layer 40" in t and "no progress for" in t and "0/12 parts" in t
    w.select(key(w, "JR347"))
    t = texts(w)
    assert "7 layers with no packets" in t and "12, 13, 40-44" in t
    assert "Opens without the 7 missing layers" in t and push(w, "OpenViewer").isEnabled()
    w.select(key(w, "JR350"))
    assert "Waiting for DataHUB to start" in texts(w)


def test_create_and_paths(win, qapp):
    w = win
    b = next(x for x in w.model.builds if x.job == "JR351")
    w.select(b.key)
    want = dh.output_name(b.info)
    assert w.panel.name_edit.text() == want and want.startswith("JR351_")
    push(w, "Create").click()
    folder = Path(w.settings.output_root) / want
    assert (folder / b.info.path.name).is_file(), "the BuildStarted file copied in"
    assert w.current().status == "Ready for DataHUB"
    assert w.popup.isVisible(), "the paths popup opens after Create"
    copy = next(x for x in w.popup.findChildren(QPushButton) if x.objectName() == "Copy2")
    copy.click()
    assert QGuiApplication.clipboard().text() == str(folder)
    assert copy.text() == "Copied ✓"
    # A name that's taken: refused, nothing changes.
    w.popup.close()
    other = next(x for x in w.model.builds if x.job == "JR352")
    w.select(other.key)
    w.panel.name_edit.setText(want)
    from unittest import mock
    with mock.patch("datahub_setup.chrome.tell") as warn:
        push(w, "Create").click()
    assert warn.called and "already a folder" in warn.call_args[0][2]
    assert w.current().output_dir is None


def test_popup_closes_when_the_export_starts(win, qapp):
    from datetime import datetime, timezone

    w = win
    w.select(key(w, "JR350"))
    w.show_paths()
    assert w.popup.isVisible()
    out = w.current().output_dir
    now = datetime.now(timezone.utc)
    tree.logs(out, range(1, 3), finished=False, started=now, last=now)
    w.rescan()
    assert w.current().status == "Exporting" and not w.popup.isVisible()


def test_quantam_files(win, tmp_path):
    w = win
    b = next(x for x in w.model.builds if x.job == "JR350")
    w.select(b.key)
    out = b.output_dir
    # Another build's CSV: refused, nothing copied.
    wrong = tree.quantam_csv(tmp_path / "JR305_parts.csv", [(x + 3, y) for x, y in tree.PARTS])
    w.add_files(w.current(), [str(wrong)])
    assert "Parts CSV mismatch" in texts(w) and "JR305_parts.csv: 12 parts more than 0.5 mm" in texts(w)
    assert not list(out.glob("*.csv"))
    # This build's: copied under its names.
    good = tree.quantam_csv(tmp_path / "parts.csv")
    w.add_files(w.current(), [str(good)])
    prefix = dh.file_prefix(b.info)
    assert (out / f"{prefix}_parts.csv").is_file() and "Parts CSV mismatch" not in texts(w)
    assert "12/12 parts" in texts(w)
    # The supports STL: asked; used.
    w.add_files(w.current(), [str(tree.stl(tmp_path / "plate_s.stl"))])
    assert w.asked == ["Use the supports STL?"]
    assert (out / f"{prefix}_fullplate_s.stl").is_file()
    # Both STLs at once: the parts one, the supports one skipped; replacing asks.
    w.asked.clear()
    w.add_files(w.current(), [str(tree.stl(tmp_path / "p_s.stl")), str(tree.stl(tmp_path / "p.stl"))])
    assert w.asked == ["Replace the STL?"]
    assert sorted(p.name for p in out.glob("*.stl")) == [f"{prefix}_fullplate.stl"]
    # Said no: nothing changes.
    w.answer = False
    w.add_files(w.current(), [str(tree.quantam_csv(tmp_path / "again.csv"))])
    assert w.asked[-1] == "Replace the parts CSV?"
    assert [p.name for p in out.glob("*.csv")] == [f"{prefix}_parts.csv"]
    # Not a QuantAM file.
    (tmp_path / "notes.txt").write_text("x")
    w.add_files(w.current(), [str(tmp_path / "notes.txt")])
    assert "Not added" in texts(w) and "notes.txt isn't a parts CSV or an STL" in texts(w)
    # Selecting another build forgets the message.
    w.select(key(w, "JR351"))
    w.select(b.key)
    assert "Not added" not in texts(w)


def test_drop_before_the_folder_exists(win, tmp_path):
    w = win
    w.select(key(w, "JR351"))
    w.add_files(w.current(), [str(tree.quantam_csv(tmp_path / "p.csv"))])
    assert "Create the output folder first" in texts(w)


def test_notifications(win):
    w = win
    b = next(x for x in w.model.builds if x.job == "JR331")
    o = b.output_dir
    tree.packets(o, range(1, 121))
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    tree.logs(o, range(1, 121), finished=True, started=now, last=now)
    w.refresh_active()
    assert w.build_for(b.key).status == "Exported"
    assert w.statusBar().currentMessage() == "JR331 export finished"


def test_scans_in_the_background(qapp, roots):
    import time

    from datahub_setup.window import MainWindow

    inp, out = roots
    w = MainWindow(sm.Settings(input_root=str(inp), output_root=str(out)), auto=False)
    w.rescan()
    deadline = time.time() + 20
    while not w.model.builds and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert len(w.model.builds) == 9 and w.checked.text().startswith("Checked ")
    w.close()


def test_settings_saved_for_the_pc(roots, tmp_path):
    s = sm.load()
    assert s.input_root == "D:\\AMPM" and s.machine("1QHY97") == "MAIN" and s.machine("X1") == "X1"
    s.machines["X1"] = "SPARE"
    s.stall_minutes = 25
    sm.save(s)
    again = sm.load()
    assert again.machine("X1") == "SPARE" and again.stall_minutes == 25


def test_installed_viewer(tmp_path, monkeypatch):
    """Blank in Settings: the viewer its setup installed for this user (the
    registry isn't read here; the setup's default folder is)."""
    monkeypatch.setattr(sm.sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winreg", None)     # no registry: ImportError
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert sm.installed_viewer() == ""
    folder = tmp_path / "Programs" / "AMPM Viewer"
    folder.mkdir(parents=True)
    (folder / "AMPM Viewer.exe").write_bytes(b"")     # 2.5.0 and earlier: not used
    assert sm.installed_viewer() == ""
    exe = folder / "OHPAL AMPM Viewer.exe"            # 2.6.0 on
    exe.write_bytes(b"")
    assert sm.installed_viewer() == str(exe)
    monkeypatch.setattr(sm.sys, "platform", "linux")
    assert sm.installed_viewer() == "", "Windows only"


def test_open_in_viewer(win, tmp_path, monkeypatch):
    """Open in AMPM Viewer starts the viewer with the build's output folder:
    the program set in Settings, else the one installed; neither: Settings."""
    from unittest import mock

    from datahub_setup import launch

    w = win
    started = []
    monkeypatch.setattr(launch, "start", lambda program, args: started.append((program, args)) or True)
    monkeypatch.setattr(sm, "file_version", lambda path: (2, 6, 0, 0))
    exe = tmp_path / "OHPAL AMPM Viewer.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sm, "installed_viewer", lambda: str(exe))
    w.select(key(w, "JR348"))
    push(w, "OpenViewer").click()
    assert started == [(str(exe), [str(w.current().output_dir)])]

    own = tmp_path / "mine.exe"
    own.write_bytes(b"")
    w.settings.viewer = str(own)
    push(w, "OpenViewer").click()
    assert started[-1][0] == str(own), "Settings wins"

    w.settings.viewer = ""
    monkeypatch.setattr(sm, "installed_viewer", lambda: "")
    opened = []
    monkeypatch.setattr(w, "open_settings", lambda: opened.append(True))
    with mock.patch("datahub_setup.chrome.tell") as info:
        push(w, "OpenViewer").click()
    assert info.called and "wasn't found" in info.call_args[0][2] and opened
    assert len(started) == 2


def test_started_programs_reset_pyinstaller(qapp, monkeypatch, tmp_path):
    """From the built app, a started program (AMPM Viewer is a PyInstaller
    app too) starts afresh, not as part of this app; from source, as is."""
    from datahub_setup import launch

    assert not launch.environment().contains("PYINSTALLER_RESET_ENVIRONMENT")
    monkeypatch.setattr(launch.sys, "frozen", True, raising=False)
    assert launch.environment().value("PYINSTALLER_RESET_ENVIRONMENT") == "1"
    monkeypatch.undo()
    out = tmp_path / "args.txt"
    script = tmp_path / "prog.py"
    script.write_text("import sys, pathlib\n"
                      "pathlib.Path(sys.argv[1]).write_text('|'.join(sys.argv[2:]))\n")
    assert launch.start(sys.executable, [str(script), str(out), r"D:\out\JR331 x"])
    import time
    t0 = time.time()
    while not out.exists() and time.time() - t0 < 20:
        time.sleep(0.05)
    assert out.read_text() == r"D:\out\JR331 x", "one argument, spaces and all"
    assert not launch.start(str(tmp_path / "missing.exe"), [])


def test_icon(qapp):
    """The app icon: every size the .ico should hold, the small ones drawn on
    their own pixel grid (icon/make_icon.py)."""
    import datahub_setup
    from PyQt6.QtGui import QIcon

    assert datahub_setup.ICON.is_file()
    sizes = {s.width() for s in QIcon(str(datahub_setup.ICON)).availableSizes()}
    assert sizes == {16, 32, 48, 64, 128, 256}, sizes


def test_viewer_must_be_2_6(win, tmp_path, monkeypatch):
    """Only AMPM Viewer 2.6.0 or later is started (older ones ignore the build
    folder and open with nothing loaded). Its version comes from the file; on
    Windows a program without one is refused."""
    from unittest import mock

    from datahub_setup import launch

    w = win
    started = []
    monkeypatch.setattr(launch, "start", lambda program, args: started.append(program) or True)
    exe = tmp_path / "OHPAL AMPM Viewer.exe"
    exe.write_bytes(b"")
    w.settings.viewer = str(exe)
    w.select(key(w, "JR348"))
    version = {"v": (2, 5, 0, 0)}
    monkeypatch.setattr(sm, "file_version", lambda path: version["v"])

    with mock.patch("datahub_setup.chrome.tell") as info:
        push(w, "OpenViewer").click()
    assert not started and "AMPM Viewer 2.5.0 can't open builds" in info.call_args[0][2]
    assert "2.6.0 or later" in info.call_args[0][2]

    for ok in ((2, 6, 0, 0), (2, 6, 1, 0), (3, 0, 0, 0)):
        version["v"] = ok
        push(w, "OpenViewer").click()
    assert started == [str(exe)] * 3

    version["v"] = None                          # no version in the file
    monkeypatch.setattr(sm.sys, "platform", "win32")
    assert "has no version number" in sm.viewer_problem(str(exe))
    monkeypatch.setattr(sm.sys, "platform", "linux")
    assert sm.viewer_problem(str(exe)) is None, "off Windows (development) it's let through"


def test_own_title_bar(win, qapp):
    """No native window frame, as AMPM Viewer: the top row is the title bar,
    with Refresh and Settings as icons only and the window buttons; dialogs
    and the paths popup are frameless cards; questions and notices are cards."""
    from datahub_setup import chrome
    from datahub_setup.settings_dialog import SettingsDialog
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QToolButton

    w = win
    frameless = Qt.WindowType.FramelessWindowHint
    assert w.windowFlags() & frameless
    bar = w.title_bar
    assert isinstance(bar, chrome.TitleBar) and bar.height() == chrome.BAR_HEIGHT
    for name, tip in (("Refresh", "Refresh"), ("Settings", "Settings")):
        btn = bar.findChild(QToolButton, name)
        assert btn is not None and btn.text() == "" and not btn.icon().isNull()
        assert btn.toolTip().startswith(tip)
    assert {b.objectName() for b in w._win_btns.findChildren(QToolButton)} >= {"WinMin", "WinMax", "WinClose"}
    assert len(w._grips.grips()) == 8 and not w.statusBar().isSizeGripEnabled()

    w.showNormal()
    qapp.processEvents()
    assert w._win_btns.max_btn.toolTip() == "Maximise" and w.contentsMargins().left() == 1
    w._win_btns.max_btn.click()
    qapp.processEvents()
    assert w.isMaximized() and w._win_btns.max_btn.toolTip() == "Restore"
    assert w.contentsMargins().left() == 0 and not any(g.isVisible() for g in w._grips.grips().values())
    chrome.toggle_maximized(w)
    qapp.processEvents()
    assert not w.isMaximized()

    dlg = SettingsDialog(w.settings, w)
    assert dlg.windowFlags() & frameless and dlg.findChild(QToolButton, "CardClose") is None, "Cancel closes it"
    dlg.deleteLater()
    w.select(key(w, "JR350"))
    w.show_paths()
    assert w.popup.windowFlags() & frameless and w.popup.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert "JR350" in w.popup.title.text()
    w.popup.findChild(QToolButton, "CardClose").click()
    qapp.processEvents()
    assert not w.popup.isVisible()

    def answer(accept: bool):
        def go():
            d = QApplication.activeModalWidget()
            assert isinstance(d, chrome.CardMessage) and d.windowFlags() & frameless
            d.accept() if accept else d.reject()
        QTimer.singleShot(0, go)
    answer(True)
    assert chrome.ask(w, "Replace", "Replace it?", ok_text="Replace") is True
    answer(False)
    assert chrome.ask(w, "Replace", "Replace it?") is False
    answer(True)
    chrome.tell(w, "Note", "Done.")


def test_name_column_resizable_and_fills(win, qapp):
    """Name can be dragged wider or narrower like the other columns (it used
    to be a Stretch column, which Qt won't let you resize), yet it still fills
    the table's spare width and follows the window's width."""
    from datahub_setup.model import NAME
    from PyQt6.QtWidgets import QHeaderView

    w = win
    w.resize(1460, 880)
    w.show()
    qapp.processEvents()
    head = w.table.horizontalHeader()
    assert head.sectionResizeMode(NAME) == QHeaderView.ResizeMode.Interactive
    used = sum(head.sectionSize(c) for c in range(head.count()))
    assert abs(used - w.table.viewport().width()) <= 1, "fills the table when it opens"

    head.resizeSection(NAME, 320)      # what dragging its edge does
    assert head.sectionSize(NAME) == 320
    before = w.table.viewport().width()
    w.resize(w.width() + 120, w.height())   # the list gets its share of the 120 px
    qapp.processEvents()
    gained = w.table.viewport().width() - before
    assert gained > 0 and head.sectionSize(NAME) == 320 + gained, \
        "grows with the list, from the width it was given"
    w.resize(w.width() - 400, w.height())
    qapp.processEvents()
    assert head.sectionSize(NAME) >= 80, "never below its minimum"
