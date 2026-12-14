"""Settings: the two roots, where DataHUB Generator is installed, when an
export counts as stalled, how output folders are named, and the machines'
names. (AMPM Viewer is found where it's installed: settings.installed_viewer.)"""
from __future__ import annotations

from dataclasses import replace

from ohpal.ampm.datahub import DATE_FORMATS, Naming
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
from .settings import Settings, find_monitor, valid_blank, valid_prefix


class SettingsDialog(chrome.DraggableCard, QDialog):
    """A card, like AMPM Viewer's dialogs (no native title bar): drag it by
    its title or background."""

    def __init__(self, s: Settings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(680, 640)
        self._s = s
        v, _title = chrome.card(self, "Settings")
        form = QFormLayout()
        self.input_root = self._path(form, "Build data (input) root", s.input_root, folder=True)
        self.output_root = self._path(form, "DataHUB output root", s.output_root, folder=True)
        self.generator = self._path(form, "DataHUB Generator", s.generator)
        self.open_generator = QCheckBox("Open it when an output folder is created")
        self.open_generator.setChecked(s.open_generator)
        form.addRow("", self.open_generator)
        self.monitor = self._path(form, "DataHUB Monitor", s.monitor)
        found = find_monitor(s.generator)
        self.monitor.setPlaceholderText(found or "Not found beside DataHUB Generator")
        self.stall = QSpinBox()
        self.stall.setRange(1, 24 * 60)
        self.stall.setSuffix(" min without progress")
        self.stall.setValue(s.stall_minutes)
        form.addRow("Stalled after", self.stall)
        heading = QLabel("<b>Output folder names</b>")
        heading.setContentsMargins(0, 8, 0, 0)
        form.addRow(heading)
        names = form
        self.prefix = QLineEdit(s.jobref_prefix)
        self.prefix.setMaxLength(6)
        self.blank = QLineEdit(s.jobref_blank)
        self.blank.setMaxLength(6)
        self.date = QComboBox()
        self.date.addItems(list(DATE_FORMATS))
        self.date.setCurrentText(s.date_format)
        self.example = QLabel()
        self.example.setObjectName("NamingExample")
        names.addRow("JobRef prefix", self.prefix)
        names.addRow("Date", self.date)
        names.addRow("Blank JobRef", self.blank)
        names.addRow("Example", self.example)
        v.addLayout(form)
        v.addSpacing(6)
        for w in (self.prefix, self.blank):
            w.textChanged.connect(self._show_example)
        self.date.currentTextChanged.connect(self._show_example)
        self._show_example()
        v.addWidget(QLabel("<b>Machines</b>"))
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setStyleSheet(chrome.PRIMARY_QSS)
        chrome.plain_buttons(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    def _naming(self) -> Naming | None:
        prefix, blank = valid_prefix(self.prefix.text()), valid_blank(self.blank.text())
        if not prefix or not blank:
            return None
        return Naming(prefix=prefix, blank=blank, date=self.date.currentText())

    def _show_example(self, *_a) -> None:
        n = self._naming()
        if n is None:
            self.example.setText("<span style='color:#c0392b'>The prefix and the blank JobRef "
                                 "are letters only</span>")
        else:
            self.example.setText(f"<b>{n.example()}</b>")

    def accept(self) -> None:
        if self._naming() is None:
            chrome.tell(self, "Settings", "The JobRef prefix and the blank JobRef can only "
                        "be letters (JR, XXX).")
            return
        super().accept()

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
                       generator=self.generator.text().strip(),
                       monitor=self.monitor.text().strip(),
                       open_generator=self.open_generator.isChecked(),
                       stall_minutes=self.stall.value(),
                       machines=machines, jobref_prefix=valid_prefix(self.prefix.text()) or "JR",
                       jobref_blank=valid_blank(self.blank.text()) or "XXX",
                       date_format=self.date.currentText())
