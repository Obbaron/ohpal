"""OHPAL DataHUB Setup on a fake input and output root (tests/tree.py): the
list, sorting, the side panel by status, setting a build up (its JobRef),
renaming, the QuantAM files, notifications and settings."""
from __future__ import annotations

import sys
from pathlib import Path, PureWindowsPath

import tree
from datahub_setup import settings as sm
from datahub_setup.model import CSV, DEFAULT_SORT, JOB, MACHINE, NAME, STARTED, STATUS
from ohpal.ampm import datahub as dh
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)


def wait_until(cond, ms: int = 3000) -> bool:
    """Events run until ``cond()`` holds (True), or ``ms`` pass (False): for
    what waits on a timer, without a fixed wait a busy machine can outrun."""
    import time

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


def label(b) -> str:
    """A build, for the tests: its JobRef once set up, else its .mtt's JR
    (``JR350r``: the reprint of JR350's .mtt, not set up)."""
    if b.set_up:
        return b.jobref or "-"
    return b.job + ("r" if b.job == "JR350" else "")


def rows(w, col=None):
    """Each row's label (see label), or its text in column ``col``."""
    p = w.proxy
    if col is None:
        return [label(w.model.builds[p.mapToSource(p.index(r, 0)).row()]) for r in range(p.rowCount())]
    return [p.index(r, col).data() for r in range(p.rowCount())]


def key(w, job):
    return next(b.key for b in w.model.builds if label(b) == job)


def texts(w):
    """The panel's text (without the places long names may wrap)."""
    return " | ".join(lab.text() for lab in w.panel.widget().findChildren(QLabel)).replace("\u200b", "")


def push(w, name) -> QPushButton:
    found = [b for b in w.panel.widget().findChildren(QPushButton) if b.objectName() == name]
    assert found, name
    return found[0]


def has(w, name) -> bool:
    return any(x.objectName() == name for x in w.panel.widget().findChildren(QPushButton))


def sections(w) -> list[str]:
    return [f.property("section") for f in w.panel.widget().findChildren(QFrame, "Section")]


DEFAULT = ["JR352", "JR350r", "JR351", "JR350", "JR349", "JR348", "JR347", "JR331", "JR299"]


def test_list(win):
    """Newest first (not grouped by status); output folders whose build data
    folder is gone (JR288) aren't listed. Job and Name: the .mtt's until a build is set up,
    then its output folder's. A repeated JobRef isn't marked in the list."""
    w = win
    assert rows(w) == DEFAULT
    assert rows(w, STATUS) == ["Printing", "Not set up", "Not set up", "Ready for DataHUB", "Stalled",
                               "Exported", "Incomplete", "Exporting", "Exported"]
    assert rows(w, JOB) == ["JR352", "JR350", "JR351", "JR350", "JR349", "JR348", "JR347", "JR331",
                            "JR299"], "the reprint of JR350's .mtt shows JR350 too"
    names = rows(w, NAME)
    assert names[:4] == ["IN718_Lattice", "Ti64_Coupons", "SP_Walls", "Ti64_Coupons"]
    head = w.table.horizontalHeader()
    assert (head.sortIndicatorSection(), head.sortIndicatorOrder()) == (STARTED, Qt.SortOrder.DescendingOrder)
    assert set(rows(w, MACHINE)) == {"MAIN", "RBV"}
    machine = w.proxy.index(0, MACHINE)
    assert machine.data(Qt.ItemDataRole.ToolTipRole) == "Serial number 1QJ059"
    assert dict(zip(rows(w), rows(w, CSV)))["JR349"] == "✗", "another build's CSV"
    badged = {j for j, b in zip(rows(w), (w.proxy.index(r, JOB).data(Qt.ItemDataRole.UserRole + 3)
                                          for r in range(w.proxy.rowCount()))) if b}
    assert badged == {"JR299"}, "JR331's clock is 11 h out: not a badge; a repeated JobRef: not marked"
    name = w.proxy.index(rows(w).index("JR351"), NAME).data(Qt.ItemDataRole.ToolTipRole)
    assert name.startswith("JR351_SP_Walls.mtt_") and "\n.mtt: JR351_SP_Walls.mtt" in name, \
        "not set up: its build data folder's name, and the .mtt"
    assert w.counts.text() == "9 builds  ·  1 printing  ·  1 exporting  ·  1 stalled  ·  1 incomplete"
    assert "GB free" in w.free_label.text()


def test_sort_is_stable_and_kept(win):
    w = win
    w.table.sortByColumn(MACHINE, Qt.SortOrder.AscendingOrder)
    assert rows(w) == ["JR351", "JR350", "JR348", "JR331", "JR352", "JR350r", "JR349", "JR347",
                       "JR299"], "by machine, then newest first"
    w.table.sortByColumn(MACHINE, Qt.SortOrder.DescendingOrder)
    assert rows(w)[:4] == ["JR352", "JR350r", "JR349", "JR347"], "only the clicked column reverses"
    before = rows(w)
    w.rescan()
    assert rows(w) == before, "the order survives a refresh"
    w.table.sortByColumn(JOB, Qt.SortOrder.AscendingOrder)
    assert rows(w) == ["JR299", "JR331", "JR347", "JR348", "JR349", "JR350r", "JR350",
                       "JR351", "JR352"], "by number; JR350 twice: the earlier keys decide"
    w.table.sortByColumn(JOB, Qt.SortOrder.DescendingOrder)
    assert rows(w) == ["JR352", "JR351", "JR350r", "JR350", "JR349", "JR348", "JR347", "JR331",
                       "JR299"]


def test_search_and_machine_filter(win):
    w = win
    w.search.setText("jr34")
    assert rows(w) == ["JR349", "JR348", "JR347"]
    w.search.setText("cucr")
    assert rows(w) == ["JR347"]
    w.search.setText("jr351")
    assert rows(w) == ["JR351"], "found by its .mtt before it has a JobRef"
    w.search.setText("")
    w.machine.setCurrentText("MAIN")
    assert rows(w) == ["JR351", "JR350", "JR348", "JR331"]


def test_panel_per_status(win):
    """Printing: information only. Not set up: the setup page. Then the
    build's information: the folders, the QuantAM files once it's
    exporting, Open in AMPM Viewer once it's exported."""
    w = win
    w.select(key(w, "JR352"))
    t = texts(w)
    assert "Printing: 48 of 120</b> layers" in t and "finished printing" not in t
    assert sections(w) == ["folders"] and not w.panel.widget().findChildren(QPushButton)
    w.select(key(w, "JR351"))
    assert sections(w) == ["folders"] and has(w, "SetUp")
    assert push(w, "SetUp").text() == "Create output folder"
    facts = w.panel.widget().findChild(QFrame, "Facts")
    assert facts.isAncestorOf(push(w, "SetUp")) and push(w, "SetUp").compact, \
        "at the facts card's foot, under the fields, a button's size"
    b = w.current()
    f = w.panel.fields
    assert (f.jobref.text(), f.date.text(), f.name.text()) == ("JR351", f"{b.info.start_local:%Y%m%d}", "SP_Walls")
    assert "Output folder" not in texts(w)
    assert "JR351_SP_Walls.mtt" in texts(w), "the .mtt name"
    w.select(key(w, "JR350"))
    assert sections(w) == ["folders"] and has(w, "Generator") and not has(w, "Rename")
    assert "Waiting for DataHUB" not in texts(w) and w.panel.fields is not None
    facts = w.panel.widget().findChild(QFrame, "Facts")
    assert w.panel.fields.jobref.parent() is facts, "the fields are in the facts"
    gen = push(w, "Generator")
    folders = w.panel.widget().findChildren(QFrame, "Section")[-1]
    assert folders.isAncestorOf(gen) and folders.isAncestorOf(push(w, "Monitor")), \
        "DataHUB's buttons at the Folders card's foot (no big button under it)"
    w.select(key(w, "JR331"))
    t = texts(w)
    assert "Exporting: 80 of 120" in t and "min left" in t and "another build" not in t
    assert sections(w) == ["folders", "quantam"] and not has(w, "OpenViewer") and has(w, "Generator")
    facts = w.panel.widget().findChild(QFrame, "Facts")
    shown = {x.objectName(): x.text() for x in facts.findChildren(QLabel) if x.objectName().endswith("Text")}
    assert shown == {"JobRefText": "JR331", "DateText": "20261110".replace("20261110", w.current().folder_date),
                     "NameText": "LNC"}, "set up: the JobRef, date and name as text"
    w.select(key(w, "JR349"))
    t = texts(w)
    assert "Stalled at 40 of 90 layers" in t and "Stopped after layer 40" in t and "0/12 parts" in t
    w.select(key(w, "JR347"))
    t = texts(w)
    assert "7 layers with no packets" in t and "12, 13, 40-44" in t
    assert not has(w, "OpenViewer"), "not offered for an incomplete export"
    assert not has(w, "Generator") and not has(w, "Monitor"), "the card's DataHUB buttons: Ready, Exporting, Stalled"
    w.select(key(w, "JR348"))
    assert sections(w) == ["folders", "quantam"]
    viewer = push(w, "OpenViewer")
    others = [x for x in w.panel.widget().findChildren(QFrame, "Section")]
    assert all(viewer.mapTo(w.panel.widget(), viewer.rect().topLeft()).y()
               > f.mapTo(w.panel.widget(), f.rect().bottomLeft()).y() for f in others), "at the bottom"
    assert not w.panel.widget().findChildren(QLabel, "JobRefEdit")


def test_set_up(win):
    """Create output folder makes the output folder from the JobRef (typed with
    or without JR, leading zeros dropped), the date and the name."""
    w = win
    b = w.build_for(key(w, "JR351"))
    w.select(b.key)
    w.panel.fields.jobref.setText("jr0360")
    w.panel.fields.name.setText("Walls")
    w.panel.fields.date.setText("2026-12-0x")
    assert not push(w, "SetUp").isEnabled() and "written YYYYMMDD" in w.panel.fields.warning.text()
    w.panel.fields.date.setText("20261201")
    want = "JR360_20261201_Walls"
    assert w.panel.fields.folder_name() == want
    push(w, "SetUp").click()
    folder = Path(w.settings.output_root) / want
    assert (folder / b.info.path.name).is_file(), "the BuildStarted file copied in"
    nb = w.build_for(b.key)
    assert nb.status == "Ready for DataHUB" and nb.jobref == "JR360" and label(nb) == "JR360"
    assert w.current().key == b.key and sections(w) == ["folders"] and has(w, "Generator")
    # Not a number: can't be used.
    w.select(key(w, "JR350r"))
    w.panel.fields.jobref.setText("35a")
    assert not push(w, "SetUp").isEnabled() and "is a number" in w.panel.fields.warning.text()
    # Blank: JRXXX, shown as a dash.
    w.panel.fields.jobref.setText("")
    push(w, "SetUp").click()
    nb = w.build_for(key(w, "-"))
    assert nb.output_dir.name.startswith("JRXXX_") and rows(w, JOB)[rows(w).index("-")] == "-"
    assert not nb.badges, "a blank JobRef is never a repeat"
    for order in (Qt.SortOrder.AscendingOrder, Qt.SortOrder.DescendingOrder):
        w.table.sortByColumn(JOB, order)
        assert rows(w)[-1] == "-", "no JobRef: last, either way round"


def test_a_repeated_jobref(win):
    """The reprint of JR350's .mtt: its JobRef is already used. The list and
    the field say so at once; Create output folder asks first, and goes ahead if
    told to; then both builds carry the warning."""
    w = win
    w.select(key(w, "JR350r"))
    f = w.panel.fields
    from datahub_setup import theme

    amber = theme.C["warn_line"]
    assert f.jobref.text() == "JR350" and amber in f.jobref.styleSheet(), "outlined"
    assert "<b>JR350</b> already in use by JR350_" in f.warning.text()
    assert "Repeated JobRef" not in texts(w), "the field says it: no second warning above"
    w.answer = False
    push(w, "SetUp").click()
    assert w.asked == ["Use a repeated JobRef?"] and w.current().status == "Not set up"
    f = w.panel.fields
    f.jobref.setText("351")
    assert amber not in f.jobref.styleSheet() and f.warning.isHidden(), "JR351 has no output folder yet"
    f.jobref.setText("350")
    w.answer = True
    push(w, "SetUp").click()
    assert w.current().status == "Ready for DataHUB" and w.current().jobref == "JR350"
    both = [b for b in w.model.builds if b.jobref == "JR350"]
    assert len(both) == 2 and all(any(m.startswith("Repeated JobRef: JR350 is also used by") for m in b.badges)
                                  for b in both)
    assert "Repeated JobRef" in texts(w), "set up: shown above with the other warnings"


def test_rename_while_ready(win, qapp):
    """Only while Ready for DataHUB: a new JobRef, date or name renames the
    output folder as soon as it's entered (Enter, or leaving the field);
    refused once AMPM Viewer or DataHUB has used it, the fields put back."""
    from unittest import mock

    w = win

    def enter(field, text):
        field.setText(text)
        field.editingFinished.emit()            # Enter, or focus leaving it
        qapp.processEvents()                    # (the rename runs just after)

    b = w.build_for(key(w, "JR350"))
    w.select(b.key)
    assert not has(w, "Rename"), "no button: it renames as you go"
    enter(w.panel.fields.jobref, "361")
    nb = w.build_for(b.key)
    assert nb.output_dir.name == f"JR361_{b.info.start_local:%Y%m%d}_Ti64_Coupons"
    assert not b.output_dir.exists() and w.statusBar().currentMessage() == f"Renamed to {nb.output_dir.name}"
    enter(w.panel.fields.date, "20261130")
    enter(w.panel.fields.name, "Coupons")
    nb = w.build_for(b.key)
    assert nb.output_dir.name == "JR361_20261130_Coupons" and label(nb) == "JR361"
    assert w.current().key == b.key and w.panel.fields.date.text() == "20261130"
    # Not a date: nothing happens (the field says why).
    enter(w.panel.fields.date, "30/11")
    assert w.build_for(b.key).output_dir == nb.output_dir
    w.select(key(w, "JR348"))
    w.select(b.key)
    # A repeated JobRef asks; said no: put back.
    w.answer = False
    enter(w.panel.fields.jobref, "348")
    assert w.asked[-1] == "Use a repeated JobRef?" and w.panel.fields.jobref.text() == "JR361"
    # Used by AMPM Viewer: refused, put back.
    (nb.output_dir / "config.toml").write_text("")
    with mock.patch("datahub_setup.chrome.tell") as told:
        enter(w.panel.fields.jobref, "362")
    assert told.called and "AMPM Viewer" in told.call_args[0][2]
    assert w.build_for(b.key).output_dir == nb.output_dir and w.panel.fields.jobref.text() == "JR361"
    w.select(key(w, "JR348"))
    assert w.panel.fields is None, "not once DataHUB has exported into it"


def test_a_folder_name_thats_taken(win):
    from unittest import mock

    w = win
    b = w.build_for(key(w, "JR351"))
    w.select(b.key)
    (Path(w.settings.output_root) / w.panel.fields.folder_name()).mkdir()
    with mock.patch("datahub_setup.chrome.tell") as warn:
        push(w, "SetUp").click()
    assert warn.called and "already a folder" in warn.call_args[0][2]
    assert w.current().output_dir is None


def test_quantam_files(win, tmp_path):
    from datetime import datetime, timezone

    w = win
    b = w.build_for(key(w, "JR350"))
    out = b.output_dir
    now = datetime.now(timezone.utc)
    tree.logs(out, range(1, 3), finished=False, started=now, last=now)
    w.rescan()
    w.select(b.key)
    assert w.current().status == "Exporting" and "quantam" in sections(w)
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


def test_files_dropped_before_exporting(win, tmp_path):
    """Refused until the build is set up; accepted while Ready for DataHUB
    (no QuantAM card yet: a refusal is said in the status bar)."""
    w = win
    csv = tree.quantam_csv(tmp_path / "p.csv")
    w.select(key(w, "JR351"))
    w.add_files(w.current(), [str(csv)])
    assert "once the build is set up" in w.statusBar().currentMessage()
    w.select(key(w, "JR352"))
    w.add_files(w.current(), [str(csv)])
    assert "finished printing" in w.statusBar().currentMessage()
    b = w.build_for(key(w, "JR350"))
    w.select(b.key)
    w.add_files(w.current(), [str(csv)])
    assert (b.output_dir / f"{dh.file_prefix(b.info)}_parts.csv").is_file()
    (tmp_path / "notes.txt").write_text("x")
    w.add_files(w.current(), [str(tmp_path / "notes.txt")])
    assert w.statusBar().currentMessage().startswith("Not added: notes.txt")


def test_notifications(win):
    w = win
    b = w.build_for(key(w, "JR331"))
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
    assert len(w.model.builds) == 9 and w.checked.text() == "" and w.checked.toolTip().startswith("Checked ")
    w.close()


def test_naming_settings(roots, qapp):
    """The JobRef prefix, the no-JobRef text and the date format come from
    Settings; folders named another way show a dash."""
    from datahub_setup.settings_dialog import SettingsDialog
    from datahub_setup.window import MainWindow

    inp, out = roots
    s = sm.Settings(input_root=str(inp), output_root=str(out), jobref_prefix="JR", date_format="YYYY-MM-DD")
    w = MainWindow(s, threaded=False, auto=False)
    w.rescan()
    b = w.build_for(key(w, "JR351"))
    w.select(b.key)
    assert w.panel.fields.folder_name() == f"JR351_{b.info.start_local:%Y-%m-%d}_SP_Walls"
    push(w, "SetUp").click()
    assert w.build_for(b.key).jobref == "JR351"
    dlg = SettingsDialog(s, w)
    assert "JR324_2026-05-14_Ti0.5Cu_OHP" in dlg.example.text()
    dlg.prefix.setText("J1")
    assert "letters only" in dlg.example.text()
    dlg.prefix.setText("job")
    dlg.blank.setText("none")
    dlg.date.setCurrentText("DDMMYYYY")
    v = dlg.value()
    assert (v.jobref_prefix, v.jobref_blank, v.date_format) == ("JOB", "NONE", "DDMMYYYY")
    assert v.naming().output_name(b.info, "7", "x") == f"JOB7_{b.info.start_local:%d%m%Y}_x"
    dlg.deleteLater()
    w.close()


def test_settings_saved_for_the_pc(roots, tmp_path):
    s = sm.load()
    assert s.input_root == "D:\\AMPM" and s.machine("1QHY97") == "MAIN" and s.machine("X1") == "X1"
    s.machines["X1"] = "SPARE"
    s.stall_minutes = 25
    sm.save(s)
    again = sm.load()
    assert again.machine("X1") == "SPARE" and again.stall_minutes == 25
    # Settings saved before the viewer and Monitor paths went: those are ignored.
    import json

    raw = json.loads(sm.path().read_text())
    raw.update(viewer="C:/old/AMPM Viewer.exe", monitor="C:/DataHUB/Monitor.exe")
    sm.path().write_text(json.dumps(raw))
    assert sm.load().stall_minutes == 25 and "viewer" not in vars(sm.load())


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
    """Open in AMPM Viewer starts the viewer installed for whoever is signed
    in, with the build's output folder; none installed: says so."""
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

    assert not hasattr(w.settings, "viewer"), "no setting: it's found"

    monkeypatch.setattr(sm, "installed_viewer", lambda: "")
    opened = []
    monkeypatch.setattr(w, "open_settings", lambda: opened.append(True))
    with mock.patch("datahub_setup.chrome.tell") as info:
        w.open_viewer()                         # (the button says "opened" for a moment)
    assert info.called and "isn't installed" in info.call_args[0][2] and not opened
    assert len(started) == 1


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
    monkeypatch.setattr(sm, "installed_viewer", lambda: str(exe))
    w.select(key(w, "JR348"))
    version = {"v": (2, 5, 0, 0)}
    monkeypatch.setattr(sm, "file_version", lambda path: version["v"])

    with mock.patch("datahub_setup.chrome.tell") as info:
        push(w, "OpenViewer").click()
    assert not started and "AMPM Viewer 2.5.0 can't open builds" in info.call_args[0][2]
    assert "2.6.0 or later" in info.call_args[0][2]

    for ok in ((2, 6, 0, 0), (2, 6, 1, 0), (3, 0, 0, 0)):
        version["v"] = ok
        w.open_viewer()
    assert started == [str(exe)] * 3

    version["v"] = None                          # no version in the file
    monkeypatch.setattr(sm.sys, "platform", "win32")
    assert "has no version number" in sm.viewer_problem(str(exe))
    monkeypatch.setattr(sm.sys, "platform", "linux")
    assert sm.viewer_problem(str(exe)) is None, "off Windows (development) it's let through"


def test_own_title_bar(win, qapp):
    """No native window frame, as AMPM Viewer: the top row is the title bar,
    with Refresh and Settings as icons only and the window buttons; dialogs
    are frameless cards; questions and notices are cards."""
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


def test_shrinking_the_list_takes_empty_space_before_name(win, qapp):
    """Narrowing the list (the splitter, the window) first takes the empty
    space after the last column, then Name."""
    from datahub_setup.model import NAME

    w = win
    w.resize(1460, 880)
    w.show()
    qapp.processEvents()
    w.split.setSizes([1060, 400])            # (room for Name to give some up)
    qapp.processEvents()
    head, view = w.table.horizontalHeader(), w.table.viewport()
    assert head.sectionSize(NAME) >= 260
    head.resizeSection(NAME, head.sectionSize(NAME) - 100)   # 100 px empty after DataStore
    qapp.processEvents()
    name = head.sectionSize(NAME)
    assert view.width() - head.length() == 100
    sizes = w.split.sizes()
    w.split.setSizes([sizes[0] - 60, sizes[1] + 60])
    qapp.processEvents()
    lost = 100 - (view.width() - head.length())
    assert lost > 0 and head.sectionSize(NAME) == name, "the empty space went first"
    sizes = w.split.sizes()
    w.split.setSizes([sizes[0] - 100, sizes[1] + 100])
    qapp.processEvents()
    assert view.width() - head.length() == 0 and head.sectionSize(NAME) < name, "then Name"


def test_export_without_build_started(win, roots, qapp):
    """DataHUB run into a folder without the BuildStarted file: found from its
    log, shown with its real status and a warning whose button copies the
    file in; AMPM Viewer isn't offered until then."""
    from datetime import timedelta

    import tree

    w = win
    b = w.build_for(key(w, "JR351"))
    assert b.status == "Not set up"
    o = Path(roots[1]) / "JR351 exported by hand"
    o.mkdir()
    tree.packets(o, range(1, 61))
    now = b.info.start + timedelta(days=1)
    tree.logs(o, range(1, 61), finished=True, started=now, last=now + timedelta(minutes=5),
              source=str(b.input_dir))
    w.rescan()
    w.select(b.key)
    b = w.current()
    assert b.status == "Exported" and b.output_dir == o and b.no_build_started
    assert b.badges[0].startswith("The output folder has no BuildStarted file")
    assert label(b) == "-", "a folder not named <JobRef>_<date>_<name>: no JobRef"
    assert w.panel.widget().findChild(QLabel, "OutputFolderText").path == str(o)
    copy_b = push(w, "CopyBuildStarted")
    badge = copy_b.parent()
    while badge is not None and badge.objectName() != "Callout":
        badge = badge.parent()
    assert badge.objectName() == "Callout" and "no BuildStarted file" in " ".join(
        x.text() for x in badge.findChildren(QLabel)), "the button is in the warning"
    assert not has(w, "OpenViewer"), "the viewer needs the BuildStarted file"

    copy_b.click()
    assert (o / b.info.path.name).is_file()
    b = w.current()
    assert not b.no_build_started and not b.badges
    assert has(w, "OpenViewer") and not has(w, "CopyBuildStarted")


def test_tooltips(win):
    """Headers say what each column is; cells say what's behind their value."""
    from datahub_setup.model import COLS, DATASTORE, NAME, PACKETS, STL

    w = win
    tip = Qt.ItemDataRole.ToolTipRole
    heads = [w.proxy.headerData(c, Qt.Orientation.Horizontal, tip) for c in range(len(COLS))]
    assert all(h for c, h in enumerate(heads) if c != STATUS) and heads[CSV].startswith("QuantAM's parts CSV")

    def cell(job, col):
        row = rows(w).index(job)
        return w.proxy.index(row, col).data(tip)

    assert cell("JR331", NAME).endswith("\n.mtt: LNC_JR331_20260612.mtt"), "the full .mtt name"
    assert cell("JR351", NAME).startswith("JR351_SP_Walls.mtt_13_12_2026")
    assert cell("JR351", NAME).endswith("\n.mtt: JR351_SP_Walls.mtt")
    assert cell("JR331", JOB).startswith("Build data: ") and "\nOutput: " in cell("JR331", JOB)
    assert cell("JR351", JOB).endswith("Output folder not made yet")
    assert "JR299" in rows(w) and cell("JR299", JOB).endswith("The same build is in 2 build data folders")
    assert cell("JR352", STATUS).startswith("Printing: layer 48 of 120")
    assert cell("JR331", STATUS).startswith("DataHUB is exporting: 80 of 120 layers")
    assert cell("JR347", STATUS) == ("Exported, but 7 layers have no packets: 12, 13, 40-44")
    assert cell("JR347", PACKETS) == "53 of 60 layers exported as packet files\nNo packets for layers 12, 13, 40-44"
    assert cell("JR352", PACKETS) == "48 of 120 layers printed so far"
    assert cell("JR348", CSV).startswith("JR348_parts.csv\n") and cell("JR348", CSV).endswith("parts match the build")
    assert "Parts CSV mismatch" in cell("JR349", CSV)
    assert cell("JR351", CSV) == "No parts CSV in the output folder"
    assert cell("JR348", STL) == "JR348_fullplate.stl"
    assert cell("JR348", DATASTORE) == "Built in AMPM Viewer"
    assert cell("JR347", DATASTORE).startswith("Not built yet")
    assert cell("JR352", STARTED).startswith("Started ")


def test_printing_greyed_out(win):
    """A build still printing is greyed out across its row (nothing to do
    yet), its pill and progress bar grey too; other rows keep their colours."""
    from datahub_setup import theme
    from datahub_setup.model import NAME

    w = win
    fg = Qt.ItemDataRole.ForegroundRole
    row = rows(w).index("JR352")
    dim = theme.C["dim"].lower()
    for col in (JOB, STARTED, NAME, MACHINE, STATUS, CSV):
        assert w.proxy.index(row, col).data(fg).name() == dim, col
    other = rows(w).index("JR331")
    assert w.proxy.index(other, NAME).data(fg) is None, "other rows: the normal text colour"
    assert theme.bar_colour("Printing") == theme.C["dim"]
    text, fill = theme.PILL["Printing"]
    assert text != theme.PILL["Exporting"][0] and fill != theme.PILL["Exporting"][1]


def test_narrow_status_column_keeps_pills_inside(win, qapp):
    """A Status column made narrow cuts the pill's text short and keeps the
    pill inside its cell: nothing spills into Packets."""
    from datahub_setup import theme
    from PyQt6.QtGui import QColor

    w = win
    w.resize(1460, 880)
    w.show()
    qapp.processEvents()
    row = rows(w).index("JR350")                       # Ready for DataHUB: the longest
    head = w.table.horizontalHeader()
    head.resizeSection(STATUS, 70)
    qapp.processEvents()
    img = w.table.viewport().grab().toImage()
    rect = w.table.visualRect(w.proxy.index(row, STATUS))
    fill = QColor(theme.PILL["Ready for DataHUB"][1])
    y = rect.center().y()
    inside = [img.pixelColor(x, y) for x in range(rect.left() + 8, rect.right() - 6)]
    assert any(c == fill for c in inside), "the pill is drawn, cut to fit"
    spill = [img.pixelColor(x, y) for x in range(rect.right() + 1, rect.right() + 40)]
    assert not any(c == fill for c in spill), "nothing past the cell's edge"


def test_opens_to_fit_the_screen(win):
    """On a big monitor it opens at its full size, centred; on a smaller
    screen (a laptop with display scaling: far fewer pixels to Qt) maximised,
    its restored size fitted and centred. The panel gives way on a narrow
    window so the list keeps its columns."""
    from datahub_setup.window import (
        DEFAULT_SIZE,
        PANEL,
        PANEL_MIN,
        opening,
        panel_width,
    )
    from PyQt6.QtCore import QRect, QSize

    minimum = QSize(843, 133)
    assert opening(QRect(0, 0, 1920, 1032), minimum) == (DEFAULT_SIZE, False)     # desktop
    laptop = QRect(0, 0, 1280, 672)          # 1920 x 1080 at 150 %, less the taskbar
    assert opening(laptop, minimum) == (QSize(1216, 638), True)
    assert opening(QRect(0, 0, 800, 600), minimum) == (QSize(843, 570), True)  # tiny
    assert panel_width(1460) == PANEL and panel_width(1280) == PANEL_MIN and panel_width(1350) == 470

    class Screen:                            # the laptop's screen, to the right of another
        def availableGeometry(self):
            return QRect(1920, 0, 1280, 672)

    class Desk:
        def availableGeometry(self):
            return QRect(0, 0, 1920, 1032)

    w = win
    w.place_on_screen(Screen())
    g = w.geometry()
    assert w.start_maximized and g.size() == QSize(1216, 638), "maximised; this when restored"
    assert QRect(1920, 0, 1280, 672).contains(g), "on that screen, whole"
    assert abs(g.center().x() - (1920 + 640)) <= 1 and abs(g.center().y() - 336) <= 1, "centred"
    assert w.split.sizes()[1] in range(PANEL_MIN - 10, PANEL_MIN + 10), w.split.sizes()

    w.place_on_screen(Desk())
    assert not w.start_maximized and w.size() == DEFAULT_SIZE
    assert w.geometry().center() == QRect(0, 0, 1920, 1032).center() or \
        (w.geometry().center() - QRect(0, 0, 1920, 1032).center()).manhattanLength() <= 2


def test_remembers_the_ui(win, roots, monkeypatch):
    """Closed and opened again, it's as you left it: its size and place, the
    column widths, the machine filter, the selected build and the panel's
    width (once you've dragged it). Not the sort: it opens newest first."""
    from datahub_setup.window import MainWindow
    from PyQt6.QtCore import QRect

    w = win
    head = w.table.horizontalHeader()
    head.resizeSection(MACHINE, 151)
    head.resizeSection(STATUS, 117)
    w.table.sortByColumn(MACHINE, Qt.SortOrder.DescendingOrder)
    w.table.sortByColumn(JOB, Qt.SortOrder.AscendingOrder)
    w.machine.setCurrentText("MAIN")
    w.select(key(w, "JR348"))
    w.setGeometry(QRect(40, 30, 760, 700))
    w.split.setSizes([300, 460])
    w._panel_dragged()
    panel = w.split.sizes()[1]
    w.close()

    monkeypatch.setattr(MainWindow, "_fits_a_screen", lambda self, size: True)   # the test screen is small
    inp, out = roots
    w2 = MainWindow(sm.Settings(input_root=str(inp), output_root=str(out)), threaded=False, auto=False)
    w2.rescan()
    w2.show_placed()
    try:
        h2 = w2.table.horizontalHeader()
        assert (h2.sectionSize(MACHINE), h2.sectionSize(STATUS)) == (151, 117)
        assert w2.proxy.chain == DEFAULT_SORT
        assert (h2.sortIndicatorSection(), h2.sortIndicatorOrder()) == (STARTED, Qt.SortOrder.DescendingOrder)
        assert w2.machine.currentText() == "MAIN" and rows(w2) == ["JR351", "JR350", "JR348", "JR331"]
        assert w2.current().job == "JR348"
        assert w2.size() == w.size() and w2.y() == w.y()   # (x: Qt keeps it on the small test screen)
        assert w2.split.sizes()[1] == panel and w2._panel_user
    finally:
        w2.close()


def test_a_remembered_window_too_big_for_the_screen_is_fitted(win, roots):
    """Saved on a desktop monitor, opened on a laptop: placed to fit instead."""
    from datahub_setup.window import MainWindow
    from PyQt6.QtCore import QRect, QSize

    win.setGeometry(QRect(0, 0, 2400, 1300))
    win.close()
    inp, out = roots
    w = MainWindow(sm.Settings(input_root=str(inp), output_root=str(out)), threaded=False, auto=False)
    w.rescan()
    w.show_placed()
    try:
        assert w.start_maximized, "the test screen is smaller than the window can be: maximised"
        assert w.size() != QSize(2400, 1300)
    finally:
        w.close()


def test_the_panel_takes_the_room_it_needs(win):
    """The panel widens to fit its build rather than scroll sideways, the
    list giving way down to LIST_MIN; once dragged, it's left alone."""
    from datahub_setup.window import LIST_MIN

    w = win
    w.resize(1400, 760)
    w.split.setSizes([1100, 300])
    w._panel_user = False
    w.select(key(w, "JR350"))
    QGuiApplication.processEvents()
    need = w.panel.needed_width()
    assert need > 300
    assert w.split.sizes()[1] >= need, (w.split.sizes(), need)
    assert w.panel.horizontalScrollBar().maximum() == 0, "no sideways scrolling"

    total = sum(w.split.sizes())
    w.split.setSizes([LIST_MIN - 100, total - LIST_MIN + 100])
    assert w.split.sizes()[0] < LIST_MIN, "a drag can still squeeze the list"
    w.split.setSizes([total - 250, 250])
    w._panel_dragged()
    w.select(key(w, "JR349"))
    assert w.split.sizes()[1] == 250, "dragged: kept (it scrolls)"


def test_output_folder_shows_its_path(win):
    """Name first: the folder's name in bold (wrapping at separators rather
    than holding the panel wide), its parent folder in grey beneath, cut in
    the middle to fit, the full path in its tooltip; copying copies the path
    itself."""
    from datahub_setup.panel import BREAK, PathLabel, PathRow
    from PyQt6.QtWidgets import QApplication

    long = Path("D:/PROCESSED_DATA_ONLY/MACHINE_OUTPUT_2026/JR353_Long_Build_Name_From_QuantAM")
    lab = PathLabel(long)
    assert lab.minimumSizeHint().width() < 260, lab.minimumSizeHint()
    assert lab.text().replace(BREAK, "") == f"<b>{long.name}</b>"
    lab.copy()
    assert QApplication.clipboard().text() == str(long)
    win_path = PureWindowsPath(r"D:\PROCESSED_DATA_ONLY_JRef_plus_date\MACHINE_OUTPUT_2026\JR353_Long_Build_Name")
    row = PathRow("Output", win_path, name="OutputFolder")
    assert row.minimumSizeHint().width() < 260, "the parent line is cut to fit, the name wraps"
    assert row.parent_label.full == "D:\\PROCESSED_DATA_ONLY_JRef_plus_date\\MACHINE_OUTPUT_2026\\"
    assert row.parent_label.toolTip() == str(win_path)
    row.resize(220, 80)
    row.show()
    QApplication.processEvents()
    assert "…" in row.parent_label.text() and row.parent_label.text().startswith("D:"), "cut in the middle"
    row.path.copy()
    assert QApplication.clipboard().text() == str(win_path)
    row.close()

    w = win
    w.select(key(w, "JR349"))
    name = w.panel.widget().findChild(QLabel, "OutputFolderText")
    b = w.current()
    assert name.path == str(b.output_dir) and b.output_dir.name in name.text().replace(BREAK, "")
    parent = w.panel.widget().findChild(QLabel, "OutputFolderParent")
    assert parent.full.rstrip("/\\") == str(b.output_dir.parent)


def test_delete_output_folder_button(win):
    """The output folder's bin icon, left of Copy and Open (the card's foot
    has DataHUB's buttons instead); none while DataHUB is exporting into
    the folder (nor in its right-click menu)."""
    w = win
    w.select(key(w, "JR348"))
    assert w.panel.findChild(QPushButton, "DeleteOutput") is None
    row = w.panel.findChild(QWidget, "OutputFolder")
    lay = row.layout()
    assert lay.indexOf(row.delete_b) < lay.indexOf(row.copy_b) < lay.indexOf(row.open_b)
    assert w.panel.findChild(QWidget, "DataFolder").delete_b is None, "only the output folder"
    asked = []
    w.ask = lambda title, text, yes: (asked.append(title), False)[1]
    row.delete_b.click()
    assert asked == ["Delete output folder?"]
    w.select(key(w, "JR331"))                  # exporting
    row = w.panel.findChild(QWidget, "OutputFolder")
    assert row.delete_b is None and row.path.actions_ == []


def test_tooltips_wait(qapp):
    from datahub_setup import theme
    from PyQt6.QtWidgets import QStyle

    assert qapp.style().styleHint(QStyle.StyleHint.SH_ToolTip_WakeUpDelay) == theme.TOOLTIP_DELAY_MS > 700


def test_action_buttons_say_they_are_done(win, qapp, monkeypatch, tmp_path):
    """Create output folder, Open DataHUB Generator, Open in AMPM Viewer and Copy
    BuildStarted file: the panel's action button says it's done, in green,
    for a moment (clicks wait), then shows its next action. Create output
    folder opens DataHUB Generator too, unless that's turned off in Settings."""
    import time

    from datahub_setup import launch, panel

    monkeypatch.setattr(panel, "CONFIRM_MS", 150)
    started = []
    monkeypatch.setattr(launch, "start", lambda program, args: started.append(program) or True)
    gen = tmp_path / "DataHUB Generator.exe"
    gen.write_bytes(b"")
    w = win
    w.settings.generator = str(gen)
    assert w.settings.open_generator, "on by default"

    def settle(seconds=0.3):
        t = time.time()
        while time.time() - t < seconds:
            qapp.processEvents()
            time.sleep(0.01)

    b = w.build_for(key(w, "JR351"))
    w.select(b.key)
    push(w, "SetUp").click()
    qapp.processEvents()
    go = push(w, "Generator")
    assert go.text() == "✓  Output folder created  ·  DataHUB Generator opened"
    assert not go.isEnabled(), "a second click waits"
    assert started == [str(gen)], "Create output folder opened DataHUB Generator"
    settle()
    go = push(w, "Generator")
    assert go.text() == "Open DataHUB Generator" and go.isEnabled()
    go.click()
    qapp.processEvents()
    assert push(w, "Generator").text() == "✓  DataHUB Generator opened" and len(started) == 2
    settle()

    # Turned off: only the folder.
    w.settings.open_generator = False
    w.select(key(w, "JR350r"))
    w.panel.fields.jobref.setText("399")
    push(w, "SetUp").click()
    qapp.processEvents()
    assert push(w, "Generator").text() == "✓  Output folder created" and len(started) == 2
    settle()

    monkeypatch.setattr(sm, "installed_viewer", lambda: str(gen))
    monkeypatch.setattr(sm, "file_version", lambda path: (2, 6, 1, 0))
    w.select(key(w, "JR348"))
    push(w, "OpenViewer").click()
    qapp.processEvents()
    assert push(w, "OpenViewer").text() == "✓  AMPM Viewer opened"
    settle()
    assert push(w, "OpenViewer").text() == "Open in AMPM Viewer"


def test_open_generator_setting(roots, qapp):
    from datahub_setup.settings_dialog import SettingsDialog

    s = sm.load()
    assert s.open_generator is True
    dlg = SettingsDialog(s)
    assert dlg.open_generator.isChecked()
    dlg.open_generator.setChecked(False)
    sm.save(dlg.value())
    assert sm.load().open_generator is False
    dlg.deleteLater()


def test_done_animation_follows_windows(qapp, monkeypatch):
    """The done state animates (colour, labels, tick over time), unless
    Windows' animation effects are off: then it's shown still, all at once."""
    from datahub_setup import panel, theme

    go = panel.ActionButton("Open DataHUB Generator")
    monkeypatch.setattr(theme, "animations_on", lambda: True)
    start, settled = go.frame_at(0), go.frame_at(600)
    assert start == (0.0, 1.0, 0.0, 0.0, 0.0), "starts as the button was"
    assert settled == (1.0, 0.0, 1.0, 1.0, 0.0), "green, the done text and tick"
    assert 0 < go.frame_at(200)[3] < 1, "the tick part drawn"
    assert go.frame_at(panel.CONFIRM_MS)[4] == 1.0, "back to its action"
    monkeypatch.setattr(theme, "animations_on", lambda: False)
    assert go.frame_at(0) == go.frame_at(panel.CONFIRM_MS - 1) == settled, "still"
    monkeypatch.setattr(theme.sys, "platform", "linux")
    monkeypatch.undo()
    assert theme.animations_on() is True, "off Windows: on"
    go.deleteLater()


def test_done_green_is_readable(qapp):
    """White text on the done state's green: at least 4.5:1 (WCAG AA) in
    both themes."""
    from datahub_setup import theme

    def lum(h):
        c = [int(h.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    try:
        for scheme in ("light", "dark"):
            theme.apply(qapp, scheme)
            assert (1.05) / (lum(theme.C["done"]) + 0.05) >= 4.5, scheme
    finally:
        theme.apply(qapp, "light")


def test_facts_print_time_and_size(win):
    """Beside the .mtt name: how long it printed (so far, while printing) and
    its data size; once exported, how long the export took instead."""
    w = win

    def shown():
        facts = w.panel.widget().findChild(QFrame, "Facts")
        return {x.objectName(): x.text() for x in facts.findChildren(QLabel)
                if x.objectName() in ("PrintTime", "DataSize", "ExportTime")}

    w.select(key(w, "JR352"))                       # printing: 48 layers, 20 s apart
    assert shown() == {"PrintTime": "16 min so far", "DataSize": "3.1 KB"}
    w.select(key(w, "JR331"))                       # exporting: 120 layers
    assert shown() == {"PrintTime": "40 min", "DataSize": "7.7 KB"}
    w.select(key(w, "JR348"))                       # exported: its log, 9 min
    assert shown() == {"PrintTime": "13 min", "ExportTime": "9 min"}
    w.select(key(w, "JR299"))                       # exported before the app: no log
    assert shown()["ExportTime"] == "-"


def test_an_export_the_app_couldnt_place(win):
    """A folder using the JobRef that has no BuildStarted file says what's
    in it, not just "in use"; Use this folder makes it the build's (only
    when its DataHUB log isn't another build's)."""
    import tree

    w = win
    out = Path(w.settings.output_root)
    o = out / "JR351_02062026"                  # no log; not named as the app would
    o.mkdir()
    tree.packets(o, range(1, 61))
    other = out / "JR351_old"
    other.mkdir()
    (other / "BuildTokens_20260101-100000.log").write_text(
        "1\t2026-01-01T10:00:00+00:00\tid\tFrom <D:\\AMPM\\1QHY97\\Someone_else.mtt_01_01_2026-10_00_00>\n")
    w.rescan()
    w.select(key(w, "JR351"))
    f = w.panel.fields
    text = f.warning.text()
    assert "<b>JR351_02062026</b> has no BuildStarted file and no DataHUB log" in text
    assert "<b>JR351_old</b> has no BuildStarted file; exported from Someone_else.mtt_01_01_2026-10_00_00" in text
    assert "already in use" not in text
    assert not f.use_btn.isHidden() and f.claimable == "JR351_02062026"
    f.use_btn.click()
    b = w.build_for(key(w, "JR351"))
    assert b.output_dir == o and not b.no_build_started and b.status == "Exported"
    assert any(x.name.startswith("BuildStarted") for x in o.iterdir())
    assert "Copied" in w.statusBar().currentMessage()


def test_use_this_folder_not_offered_for_another_builds(win):
    """A folder that is another build's output folder is a plain repeat."""
    w = win
    w.select(key(w, "JR350r"))                  # JR350's .mtt again: JR350's folder uses it
    f = w.panel.fields
    assert "already in use by" in f.warning.text() and f.use_btn.isHidden()


def test_checked_ago_and_refresh_turns(qapp, win, monkeypatch):
    """The title bar says how long ago the folders were checked (nothing
    within the minute); Refresh turns its icon until its scan is done, at
    least one whole turn."""
    from datahub_setup import window as wmod
    from datahub_setup.window import ago_text

    assert [ago_text(s) for s in (0, 59, 60, 150, 3599, 3600, 7300, 86400 * 2)] == \
        ["", "", "1m ago", "2m ago", "59m ago", "1h ago", "2h ago", "2d ago"]
    w = win
    w._show_checked(now=w.checked_at + 150)
    assert w.checked.text() == "2m ago"
    monkeypatch.setattr(wmod.theme, "animations_on", lambda: True)
    w.refresh_now()                                    # (threaded=False: done at once)
    assert w.refresh_btn.spinning and w.checked.text() == ""
    assert wait_until(lambda: not w.refresh_btn.spinning), "stops after the turn under way"
    monkeypatch.setattr(wmod.theme, "animations_on", lambda: False)
    w._scanning = True                                 # (a scan under way)
    w.refresh_now()
    assert not w.refresh_btn.spinning and w.checked.text() == "Checking..."


def test_drop_area_lights_up_while_files_are_held(qapp, win):
    """Files held over the panel light the QuantAM drop area: ready for a
    CSV or STL, red for anything else; back to normal when they leave or
    are dropped."""
    from PyQt6.QtCore import QMimeData, QPointF, QUrl
    from PyQt6.QtGui import QDragEnterEvent, QDragLeaveEvent

    w = win
    w.select(key(w, "JR348"))
    d = w.panel._drop_area()
    assert d is not None and d.armed == "" and "Browse" in d.text()

    def hold(*names):
        m = QMimeData()
        m.setUrls([QUrl.fromLocalFile(f"/x/{n}") for n in names])
        e = QDragEnterEvent(QPointF(10, 10).toPoint(), Qt.DropAction.CopyAction, m,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(w.panel.viewport(), e)
        return m

    hold("JR348_parts.csv")
    assert d.armed == "ok" and "Release to add <b>JR348_parts.csv</b>" in d.text()
    QApplication.sendEvent(w.panel.viewport(), QDragLeaveEvent())
    assert d.armed == "" and "Browse" in d.text()
    hold("a.stl", "b.csv")
    assert d.armed == "ok" and "2 files" in d.text()
    QApplication.sendEvent(w.panel.viewport(), QDragLeaveEvent())
    hold("notes.txt")
    assert d.armed == "bad" and d.text() == "Only a parts CSV or STL"
    QApplication.sendEvent(w.panel.viewport(), QDragLeaveEvent())


def test_delete_output_folder(win, qapp):
    """Delete output folder... (the Output Folder's right-click menu) says
    what goes with it, AMPM Viewer's DataStore above all, then deletes it:
    the build is Not set up again. Not while DataHUB is exporting."""
    from unittest import mock

    w = win
    w.select(key(w, "JR348"))                  # exported, with a DataStore
    row = w.panel.findChild(QWidget, "OutputFolder")
    assert row.path.actions_[0][0] == "Delete output folder…"
    folder = w.current().output_dir
    asked = []
    w.ask = lambda title, text, yes: (asked.append(text), False)[1]
    w.delete_output_folder()
    assert folder.is_dir() and "deleted for good" in asked[0]
    assert "AMPM Viewer has used it: its DataStore goes too" in asked[0]
    w.ask = lambda *a: True
    w.delete_output_folder()
    assert not folder.exists() and "Deleted" in w.statusBar().currentMessage()
    assert w.build_for(key(w, "JR348")).status == "Not set up"

    w.select(key(w, "JR331"))                  # exporting
    exporting = w.current().output_dir
    with mock.patch("datahub_setup.chrome.tell") as told:
        w.delete_output_folder()
    assert told.called and "exporting" in told.call_args[0][2] and exporting.is_dir()


def test_copy_quantam_files_from_a_folder_sharing_the_jobref(win, roots):
    """A build sharing its JobRef with a folder of the same .mtt that has
    the QuantAM files it lacks: Copy QuantAM files in the Repeated JobRef
    note adds them as dropped files are (checked, renamed for its folder).
    Not offered for a different .mtt."""
    from datetime import datetime, timedelta, timezone

    inp, out = roots
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    d = tree.dat_folder(inp, "1QJ059", start, "JR348_FELD_RS_Bars.mtt", 40, 40)    # a reprint
    o = tree.out_folder(out, d, "JR348_Reprint")
    other = tree.dat_folder(inp, "1QJ059", start - timedelta(hours=2), "JR331_Other.mtt", 40, 40)
    o2 = tree.out_folder(out, other, "JR331_Different")
    w = win
    w.rescan()
    w.select(next(b.key for b in w.model.builds if b.output_dir == o))
    btn = w.panel.findChild(QPushButton, "CopyQuantAM")
    assert btn is not None and "JR348_20" in btn.toolTip() and "JR348_parts.csv" in btn.toolTip()
    btn.click()
    names = sorted(f.name for f in o.iterdir() if f.suffix in (".csv", ".stl"))
    prefix = o.name.rsplit("_", 1)[0]                       # JR348_<date>
    assert names == [f"{prefix}_fullplate.stl", f"{prefix}_parts.csv"]
    assert w.panel.findChild(QPushButton, "CopyQuantAM") is None, "nothing left to copy"

    w.select(next(b.key for b in w.model.builds if b.output_dir == o2))
    assert any(x.startswith("Repeated JobRef") for x in w.current().badges)
    assert w.panel.findChild(QPushButton, "CopyQuantAM") is None, "JR331's folder is another .mtt's"


def test_first_scan_fills_the_list_as_it_reads(qapp, roots):
    """The first scan adds each build to the list as soon as it's read,
    newest first, the status bar counting them in; when it's done the rows
    are updated in place (no reset: the selection and scroll stay), and so
    are later scans'."""
    from datahub_setup.window import MainWindow

    inp, out = roots
    w = MainWindow(sm.Settings(input_root=str(inp), output_root=str(out)), threaded=False, auto=False)
    seen, counts = [], []
    real = w._streamed

    selected = []

    def spy(item):
        real(item)
        seen.append(item[0].info.start)
        counts.append(w.counts.text())
        selected.append(w.selected_key)

    w._streamed = spy
    resets = []
    w.model.modelReset.connect(lambda: resets.append(1))
    w.rescan()
    try:
        assert len(seen) == 9 and seen == sorted(seen, reverse=True), "newest first"
        assert counts[0] == "Reading builds: 1 of 9" and counts[-1] == "Reading builds: 9 of 9"
        assert resets == [] and len(w.model.builds) == 9 and w.counts.text().startswith("9 builds")
        assert w.current() is not None and selected[0] == w.current().key, \
            "the first build is selected as soon as it comes"
        n = len(seen)
        w.rescan()
        assert len(seen) == n, "later scans don't stream"
        assert resets == [], "the same builds: updated in place"
    finally:
        w.close()


def _menu(w, job):
    b = w.build_for(key(w, job))
    return {a[0]: a[1] for a in w.row_actions(b) if a is not None}


def test_row_menu_offers_what_applies(win):
    """Right-click a build in the list: copy and open its folders, its next
    step, its files and DataStore; only what applies to it now."""
    w = win
    exported = _menu(w, "JR348")
    assert list(exported) == [
        "Copy output folder path", "Copy build data folder path", "Open output folder",
        "Open build data folder", "Open in AMPM Viewer", "Remove parts CSV…", "Remove STL…", "Clear DataStore…"]
    groups = [[]]
    for act in w.row_actions(w.build_for(key(w, "JR348"))):
        groups.append([]) if act is None else groups[-1].append(act[0])
    assert groups == [["Copy output folder path", "Copy build data folder path"],
                      ["Open output folder", "Open build data folder"],
                      ["Open in AMPM Viewer"],
                      ["Remove parts CSV…", "Remove STL…", "Clear DataStore…"]], "grouped, with dividers between"
    not_set_up = _menu(w, "JR351")
    assert "Create output folder" in not_set_up and "Open output folder" not in not_set_up
    assert "Copy output folder path" not in not_set_up and "Copy build data folder path" in not_set_up
    assert "Clear DataStore…" not in not_set_up and "Remove parts CSV…" not in not_set_up
    ready = next(b for b in w.model.builds if b.status == "Ready for DataHUB")
    assert "Open DataHUB Generator" in {a[0] for a in w.row_actions(ready) if a}
    incomplete = _menu(w, "JR347")
    assert "Open in AMPM Viewer" not in incomplete and "Remove STL…" not in incomplete


def test_row_menu_actions(win, qapp):
    w = win
    w.select(key(w, "JR348"))
    b = w.current()
    _menu(w, "JR348")["Copy build data folder path"]()
    assert QApplication.clipboard().text() == str(b.input_dir)
    _menu(w, "JR348")["Copy output folder path"]()
    assert QApplication.clipboard().text() == str(b.output_dir)
    w.select(key(w, "JR351"))
    _menu(w, "JR351")["Create output folder"]()
    b = w.build_for(key(w, "JR351"))
    assert b.status == "Ready for DataHUB" and b.output_dir.name.startswith("JR351_")


def test_remove_quantam_files_and_clear_datastore(win):
    """The bin on a QuantAM line (or the row menu) removes the file after
    asking, saying when AMPM Viewer was set up with it; Clear DataStore
    deletes the viewer's DataStore after asking."""
    w = win
    w.select(key(w, "JR348"))
    b = w.current()
    csv = b.export.parts_csv
    (b.output_dir / "config.toml").write_text(f"[paths]\nparts_csv = '{csv.name}'\n")
    x = w.panel.findChild(QToolButton, "RemoveCsv")
    assert x is not None and w.panel.findChild(QToolButton, "RemoveStl") is not None
    texts = []
    w.ask = lambda title, text, yes: (texts.append((title, text)), False)[1]
    x.click()
    assert csv.exists() and texts[0][0] == "Remove the parts CSV?" and "AMPM Viewer was set up with it" in texts[0][1]
    w.ask = lambda *a: True
    w.panel.findChild(QToolButton, "RemoveCsv").click()
    assert not csv.exists() and w.current().export.parts_csv is None
    assert w.panel.findChild(QToolButton, "RemoveCsv") is None, "nothing left to remove"
    assert w.current().export.datastore
    _menu(w, "JR348")["Clear DataStore…"]()
    assert dh.datastore_dirs(b.output_dir) == [] and not w.current().export.datastore
    assert "Clear DataStore…" not in _menu(w, "JR348")


def test_folders_popup(win, qapp, monkeypatch):
    """The Folders card's pop-out icon (Ready, Exporting, Stalled) opens the
    Folders popup: the build's two folders with Copy and Open, DataHUB
    Generator the main button, in every state. It's pinned to that build
    whatever is selected; live (its progress) while exporting; one at a time;
    it closes when its output folder goes."""
    from datahub_setup import chrome
    from datahub_setup.popup import FoldersPopup

    w = win
    ready = next(b for b in w.model.builds if b.status == "Ready for DataHUB")
    w.select(ready.key)
    pop = w.panel.findChild(QToolButton, "PopOut")
    assert pop is not None
    pop.click()
    p = w.popup
    assert isinstance(p, FoldersPopup) and p.isVisible() and p.key == ready.key
    assert p.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert p.findChild(QLabel, "PopupPill").text() == "Ready for DataHUB"
    assert p.findChild(QWidget, "PopupBar") is None, "minimal: no progress"
    gen, mon = p.findChild(QPushButton, "PopupGenerator"), p.findChild(QPushButton, "PopupMonitor")
    assert gen.styleSheet() == chrome.PRIMARY_QSS and mon.styleSheet() != chrome.PRIMARY_QSS
    out_row = p.findChild(QWidget, "PopupOutput")
    out_row.copy_b.click()
    assert QApplication.clipboard().text() == str(ready.output_dir) and out_row.copy_b.text() == "✓"
    launched = []
    monkeypatch.setattr(w, "_launch", lambda which, label, *a, **k: launched.append(which) or True)
    mon.click()
    gen.click()
    assert launched == ["monitor", "generator"]

    w.select(key(w, "JR348"))                         # another build selected: the popup stays
    assert p.key == ready.key and p.isVisible()
    for job in ("JR348", "JR351"):                    # exported, not set up: no pop-out
        w.select(key(w, job))
        assert w.panel.findChild(QToolButton, "PopOut") is None

    exporting = w.build_for(key(w, "JR331"))
    w.select(exporting.key)
    w.panel.findChild(QToolButton, "PopOut").click()
    assert w.popup is p and p.key == exporting.key, "one at a time: moved to this build"
    assert p.findChild(QWidget, "PopupBar") is not None, "live: the export's progress"
    gen, mon = p.findChild(QPushButton, "PopupGenerator"), p.findChild(QPushButton, "PopupMonitor")
    assert gen.styleSheet() == chrome.PRIMARY_QSS and mon.styleSheet() != chrome.PRIMARY_QSS, "nothing moves"
    lay = gen.parentWidget().layout()
    assert lay.indexOf(mon) < lay.indexOf(gen), "Monitor left, Generator right"

    assert p.findChild(QWidget, "PopupOutput").delete_b is None, "exporting: no delete"
    w.open_folders_popup(ready)
    w.select(key(w, "JR348"))                  # another build selected: the bin is still the popup's build's
    w.ask = lambda *a: True
    p.findChild(QWidget, "PopupOutput").delete_b.click()
    assert not ready.output_dir.exists() and w.build_for(key(w, "JR348")).output_dir.exists()
    assert not p.isVisible(), "its output folder deleted: closed"


def test_folders_popup_opens_with_datahub_generator(win, monkeypatch):
    """Opening DataHUB Generator for a build (after Create output folder, or
    its button) opens the Folders popup for it too."""
    w = win
    monkeypatch.setattr(w, "_launch", lambda *a, **k: True)
    w.settings.open_generator = True
    w.select(key(w, "JR351"))
    b = w.current()
    w.set_up_build(b.suggested_jobref(), b.suggested_name(), b.suggested_date())
    nb = w.build_for(b.key)
    assert nb.status == "Ready for DataHUB"
    assert w.popup is not None and w.popup.isVisible() and w.popup.key == nb.key
    w.popup.close()
    w.select(nb.key)
    w.open_generator()
    assert w.popup.isVisible() and w.popup.key == nb.key


def test_datahub_monitor_found_beside_the_generator(tmp_path):
    from datahub_setup.settings import find_monitor

    gen = tmp_path / "Renishaw" / "DataHUB Generator" / "DataHUB Generator.exe"
    gen.parent.mkdir(parents=True)
    gen.write_text("")
    assert find_monitor(str(gen)) == "" and find_monitor("") == ""
    mon = tmp_path / "Renishaw" / "DataHUB Monitor" / "DataHUB Monitor.exe"
    mon.parent.mkdir()
    mon.write_text("")
    assert find_monitor(str(gen)) == str(mon), "in a folder beside the Generator's"
    side = gen.parent / "DataHubMonitor.exe"
    side.write_text("")
    assert find_monitor(str(gen)) == str(side), "beside it first"


def test_folders_card_datahub_buttons(win, qapp, monkeypatch):
    """Ready, Exporting, Stalled: Open DataHUB Monitor (plain) and Open DataHUB
    Generator (the panel's main action, a button's size) at the Folders
    card's foot."""
    from datahub_setup import panel

    w = win
    launched = []
    monkeypatch.setattr(w, "_launch", lambda which, label, *a, **k: launched.append(which) or True)
    w.select(key(w, "JR349"))                  # stalled
    push(w, "Monitor").click()
    assert launched == ["monitor"] and w.statusBar().currentMessage() == "DataHUB Monitor opened"
    gen = push(w, "Generator")
    assert gen is w.panel.action and gen.compact, "a button's size, as the popup's"
    w.resize(1460, 880)
    w.show()
    assert wait_until(lambda: 0 < gen.width() < w.panel.width() / 2)
    narrow = gen.width()
    row_w = gen.parentWidget().width()
    w.panel.confirm(w.current().key, "Output folder created  ·  DataHUB Generator opened")
    assert wait_until(lambda: not push(w, "Monitor").isVisible())
    gen = push(w, "Generator")
    assert gen.minimumWidth() >= row_w - 1, "takes its row while it says it's done (no wider than the panel)"
    assert w.panel.horizontalScrollBar().maximum() == 0
    assert wait_until(lambda: push(w, "Monitor").isVisible(), panel.CONFIRM_MS + 3000), "then back"
    assert push(w, "Generator").minimumWidth() < narrow + 1
