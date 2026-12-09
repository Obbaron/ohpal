"""Settings: the two roots, where DataHUB and AMPM Viewer are installed, when
an export counts as stalled, and the machines' names."""
from __future__ import annotations

from dataclasses import replace

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from . import chrome
from .settings import Settings, installed_viewer


class SettingsDialog(chrome.DraggableCard, QDialog):
    """A card, like AMPM Viewer's dialogs (no native title bar): drag it by
    its title or background."""

    def __init__(self, s: Settings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(680, 560)
        self._s = s
        v, _title = chrome.card(self, "Settings")
        form = QFormLayout()
        self.input_root = self._path(form, "Build data (input) root", s.input_root, folder=True)
        self.output_root = self._path(form, "DataHUB output root", s.output_root, folder=True)
        self.generator = self._path(form, "DataHUB Generator", s.generator)
        self.monitor = self._path(form, "DataHUB Monitor", s.monitor)
        self.viewer = self._path(form, "AMPM Viewer", s.viewer)
        found = installed_viewer()
        self.viewer.setPlaceholderText(f"Found: {found}" if found
                                       else "Found on its own once 2.6.0 or later is installed")
        self.stall = QSpinBox()
        self.stall.setRange(1, 24 * 60)
        self.stall.setSuffix(" min without progress")
        self.stall.setValue(s.stall_minutes)
        form.addRow("Stalled after", self.stall)
        v.addLayout(form)
        v.addWidget(QLabel("<b>Machines</b> (serial number, name shown)"))
        self.machines = QTableWidget(0, 2)
        self.machines.setHorizontalHeaderLabels(["Serial", "Name"])
        self.machines.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.machines.verticalHeader().hide()
        for serial, name in sorted(s.machines.items()):
            self._add_machine(serial, name)
        v.addWidget(self.machines, 1)
        add, remove = QPushButton("Add"), QPushButton("Remove")
        add.clicked.connect(lambda: self._add_machine("", ""))
        remove.clicked.connect(lambda: self.machines.removeRow(self.machines.currentRow()))
        h = QHBoxLayout()
        h.addWidget(add)
        h.addWidget(remove)
        h.addStretch(1)
        v.addLayout(h)
        v.addWidget(QLabel("These settings are shared by everyone who uses this PC."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setStyleSheet(chrome.PRIMARY_QSS)
        chrome.plain_buttons(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _path(self, form, label: str, value: str, folder: bool = False) -> QLineEdit:
        edit = QLineEdit(value)
        browse = QPushButton("Browse…")

        def pick():
            if folder:
                got = QFileDialog.getExistingDirectory(self, label, edit.text())
            else:
                got, _ = QFileDialog.getOpenFileName(self, label, edit.text(), "Programs (*.exe);;All files (*)")
            if got:
                edit.setText(got)

        browse.clicked.connect(pick)
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        h.addWidget(browse)
        form.addRow(label, w)
        return edit

    def _add_machine(self, serial: str, name: str) -> None:
        r = self.machines.rowCount()
        self.machines.insertRow(r)
        self.machines.setItem(r, 0, QTableWidgetItem(serial))
        self.machines.setItem(r, 1, QTableWidgetItem(name))

    def value(self) -> Settings:
        machines = {}
        for r in range(self.machines.rowCount()):
            serial = (self.machines.item(r, 0) or QTableWidgetItem("")).text().strip()
            name = (self.machines.item(r, 1) or QTableWidgetItem("")).text().strip()
            if serial:
                machines[serial] = name or serial
        return replace(self._s, input_root=self.input_root.text().strip(),
                       output_root=self.output_root.text().strip(),
                       generator=self.generator.text().strip(), monitor=self.monitor.text().strip(),
                       viewer=self.viewer.text().strip(), stall_minutes=self.stall.value(),
                       machines=machines)
