"""OHPAL DataHUB Setup on a fake input and output root (tests/tree.py): the
list, sorting, the side panel's steps, Create, the paths popup, the QuantAM
files, notifications and settings."""
from __future__ import annotations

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
    assert badged == {"JR331", "JR299"}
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
    assert "BuildStarted may belong to another build" in t and "80 of 120" in t and "min left" in t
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
    with mock.patch("datahub_setup.window.QMessageBox.warning") as warn:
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
