"""Devices tab: everything registered in ``oregistry``.

The listing is fetched on demand rather than on the 1 s status poll -- it is a
comparatively expensive expression and the device set only changes when the
session is (re)started.

**Connect** and **Remove from baseline** act on the selected rows by running
``connect_device(name)`` / ``remove_device(name)`` (``utils/device_loader.py``)
through the console, so the action is in the history and the transcript and
the GUI holds no second copy of the rules: a device whose IOC was down at
startup is left out of the baseline, and Connect is how it rejoins once the
IOC is back.  Both are gated on kernel idle -- ``sd.baseline`` is read as a
run opens and closes, so changing it mid-scan would make the two readings
disagree.
"""

import logging

from qtpy.QtCore import Qt
from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QAbstractItemView
from qtpy.QtWidgets import QHBoxLayout
from qtpy.QtWidgets import QHeaderView
from qtpy.QtWidgets import QLabel
from qtpy.QtWidgets import QLineEdit
from qtpy.QtWidgets import QPushButton
from qtpy.QtWidgets import QTableWidget
from qtpy.QtWidgets import QTableWidgetItem
from qtpy.QtWidgets import QVBoxLayout

from .base import BaseTab

logger = logging.getLogger(__name__)

#: Key used for the one-off kernel request and its reply.
DEVICES_KEY = "device_table"

#: Calls the helper installed in the kernel by ``kernel.HELPERS_CODE``.  It
#: lists *root* devices only: ``oregistry.all_devices`` also contains every
#: sub-component, which runs to a few thousand entries and is not what "the
#: devices" means to anyone reading this tab.
DEVICES_EXPR = "_gui_device_table()"

COLUMNS = ["Name", "Class", "Prefix", "Labels", "Connected", "Baseline"]

#: Milliseconds between checks for the console command having finished.
RELOAD_INTERVAL_MS = 1000

BASELINE_LABEL = "baseline"


class DevicesTab(BaseTab):
    """Table of every device the session created."""

    title = "Devices"

    def __init__(self, parent=None):
        """Build an empty table with a filter box and a refresh button."""
        super().__init__(parent)
        self._rows = []
        self._kernel_idle = False

        # Re-read the table once a console command has finished.  Re-arms
        # itself while the kernel is busy: run_in_console is fire-and-forget,
        # and a command that starts and ends between two polls produces no
        # busy->idle edge at all (the HklTab._reload_after_console rule).
        self._reload_timer = QTimer(self)
        self._reload_timer.setSingleShot(True)
        self._reload_timer.setInterval(RELOAD_INTERVAL_MS)
        self._reload_timer.timeout.connect(self._reload_after_console)

        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Filter by name, class, prefix or label…")
        self._filter.textChanged.connect(self._apply_filter)

        self._refresh_button = QPushButton("Refresh")
        self._refresh_button.clicked.connect(self.refresh)

        self._connect_button = QPushButton("Connect")
        self._connect_button.clicked.connect(self._connect_selected)
        self._remove_button = QPushButton("Remove from baseline")
        self._remove_button.clicked.connect(self._remove_selected)

        self._status = QLabel("Waiting for the session…")

        self._table = QTableWidget(0, len(COLUMNS))
        self._table.setHorizontalHeaderLabels(COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.itemSelectionChanged.connect(self._update_enabled)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)

        top = QHBoxLayout()
        top.addWidget(self._filter, 1)
        top.addWidget(self._refresh_button)

        actions = QHBoxLayout()
        actions.addWidget(QLabel("Selected:"))
        actions.addWidget(self._connect_button)
        actions.addWidget(self._remove_button)
        actions.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self._table)
        layout.addLayout(actions)
        layout.addWidget(self._status)
        self._update_enabled()

    def refresh(self):
        """Ask the kernel for the device listing on the next idle poll."""
        self._status.setText("Refreshing…")
        self.request({DEVICES_KEY: DEVICES_EXPR})

    def on_kernel_state(self, state):
        """Reload the listing whenever a fresh session becomes usable."""
        self._kernel_idle = state == "idle"
        self._update_enabled()
        if state == "idle" and not self._rows:
            self.refresh()
        elif state == "dead":
            self._status.setText("Kernel is not running.")

    def on_kernel_values(self, values):
        """Populate the table from a device listing reply."""
        rows = values.get(DEVICES_KEY)
        if not isinstance(rows, list):
            return
        self._rows = rows
        self._populate()

    def _populate(self):
        self._table.setSortingEnabled(False)
        self._table.setRowCount(len(self._rows))
        for row, entry in enumerate(self._rows):
            # A kernel started before the Baseline column existed sends five.
            name, cls, prefix, labels, connected, in_baseline = (
                tuple(entry) + (None,)
            )[:6]
            if connected is True:
                conn = "yes"
            elif connected is False:
                conn = "NO"
            else:
                conn = "—"
            labelled = BASELINE_LABEL in str(labels).split(",")
            if in_baseline is True:
                base = "yes"
            elif in_baseline is False:
                base = "OUT" if labelled else ""
            else:
                base = "—"
            texts = (name, cls, prefix, labels, conn, base)
            for column, text in enumerate(texts):
                item = QTableWidgetItem(str(text))
                if column == 4 and connected is False:
                    item.setForeground(Qt.red)
                if column == 5 and base == "OUT":
                    item.setForeground(Qt.red)
                    item.setToolTip(
                        "Labelled 'baseline' but not recorded in it -- usually "
                        "because the device was not connected at startup. "
                        "Select it and press Connect once its IOC is up."
                    )
                self._table.setItem(row, column, item)
        self._table.setSortingEnabled(True)
        self._apply_filter(self._filter.text())
        self._update_enabled()

    def _selected_names(self):
        """Names of the selected, visible rows, in table order."""
        rows = sorted({index.row() for index in self._table.selectedIndexes()})
        names = []
        for row in rows:
            item = self._table.item(row, 0)
            if item is not None and not self._table.isRowHidden(row):
                names.append(item.text())
        return names

    def _update_enabled(self):
        """Enable the actions only with a selection and an idle kernel."""
        names = self._selected_names()
        if not self._kernel_idle:
            reason = "Waiting for the kernel to be idle."
        elif not names:
            reason = "Select one or more devices first."
        else:
            reason = ""
        for button, tip in (
            (
                self._connect_button,
                "Run connect_device() on the selected devices: wait for the "
                "connection, apply default_settings(), and add to the baseline "
                "if labelled 'baseline'.",
            ),
            (
                self._remove_button,
                "Run remove_device() on the selected devices: take them out of "
                "the baseline stream. They stay defined; Connect puts a "
                "labelled device back.",
            ),
        ):
            button.setEnabled(not reason)
            button.setToolTip(reason or tip)

    def _act(self, function):
        """Run *function*(name) in the console for every selected device."""
        names = self._selected_names()
        if not names or not self._kernel_idle:
            return
        code = "; ".join(f"{function}({name!r})" for name in names)
        if self.run_in_console(code):
            self._status.setText(f"Running {code} …")
            self._reload_timer.start()

    def _connect_selected(self):
        self._act("connect_device")

    def _remove_selected(self):
        self._act("remove_device")

    def _reload_after_console(self):
        """Re-read the table once the console command has finished."""
        if not self._kernel_idle:
            self._reload_timer.start()
            return
        self.refresh()

    def _apply_filter(self, text):
        needle = text.strip().lower()
        shown = 0
        for row in range(self._table.rowCount()):
            haystack = " ".join(
                self._table.item(row, column).text().lower()
                for column in range(self._table.columnCount())
                if self._table.item(row, column) is not None
            )
            hidden = bool(needle) and needle not in haystack
            self._table.setRowHidden(row, hidden)
            shown += not hidden
        total = self._table.rowCount()
        if needle:
            self._status.setText(f"{shown} of {total} devices match “{text.strip()}”.")
        else:
            self._status.setText(f"{total} devices.")
        self._update_enabled()  # a selected row may just have been hidden
