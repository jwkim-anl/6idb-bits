"""Scan tab: build and run a local_scans plan from a form.

The tab composes the exact command it will run and shows it before you press
Scan, then executes it **in the console** via ``BaseTab.run_in_console()``.
That keeps a scan an ordinary Bluesky command: session RunEngine, visible in
history, drawn live by the Scan plot tab, and interruptible with Ctrl-C.

Argument order differs between the plans and is easy to get wrong by hand --
``ascan`` takes ``motor, start, stop, ..., num_points, time`` while
``grid_scan`` takes ``motor, start, stop, num, ..., time`` -- so the form
encodes the difference rather than leaving it to memory.

The fly plans (``flyscan``, ``flylup``, ``flygrid``, ``flyrel_grid``) share
those two layouts, so they reuse the same rows; what changes when one is
selected is around them -- no detector boxes (the Lambda is the detector),
no monitor counts or fixq, a *Period* instead of a time per point, an
optional exposure, *Snake* for the grids, and a kernel-computed preview of
the speed and the run-up/run-out positions that also gates the Scan button.
"""

import logging
import math

from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QCheckBox
from qtpy.QtWidgets import QComboBox
from qtpy.QtWidgets import QDoubleSpinBox
from qtpy.QtWidgets import QGridLayout
from qtpy.QtWidgets import QGroupBox
from qtpy.QtWidgets import QHBoxLayout
from qtpy.QtWidgets import QLabel
from qtpy.QtWidgets import QLineEdit
from qtpy.QtWidgets import QPushButton
from qtpy.QtWidgets import QSpinBox
from qtpy.QtWidgets import QVBoxLayout

from ..scancode import AXIS_ORDINALS
from ..scancode import FLY_GRID_PLANS
from ..scancode import MAX_TRAJECTORY_AXES
from ..scancode import PLANS
from ..scancode import active_axes
from ..scancode import axis_limit
from ..scancode import fly_axis_index
from ..scancode import format_number
from ..scancode import format_scan_call
from ..scancode import is_fly
from ..scancode import plan_shape
from ..scancode import scan_arguments
from .base import BaseTab
from .base import value_label

logger = logging.getLogger(__name__)

OPTIONS_KEY = "scan_options"
OPTIONS_EXPR = "_gui_scan_options()"

#: Every tab sees every reply key, so these have to be unique across the GUI.
SHUTTER_KEY = "scan_shutter"
SHUTTER_EXPR = "_gui_shutter_state()"
FLY_PREVIEW_KEY = "scan_fly_preview"

#: Wait this long after the last edit before asking the kernel for a fly
#: preview -- it reads motor-record fields over CA, not once per keystroke.
FLY_PREVIEW_DELAY_MS = 400

#: How often the two shutter PVs are read over Channel Access, in ms.
SHUTTER_POLL_MS = 1000

_WAITING_FOR_IDLE = "Waiting for the kernel to go idle — a scan is running."

SECONDS = "seconds"
MONITOR_COUNTS = "monitor counts"

#: Rough per-point overhead used only for the duration estimate.
OVERHEAD_S = 0.35

#: Keeps the numeric fields from sprawling when the window is wide; the label
#: columns get no stretch, so a label stays next to the field it names.
VALUE_WIDTH = 110
AXIS_WIDTH = 220


#: Format a float without trailing noise, for the command preview.
_num = format_number


class _AxisRow:
    """One motor / start / stop / points row."""

    def __init__(self, grid, row, label, on_change):
        self.label = QLabel(label)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.combo.setMinimumWidth(AXIS_WIDTH)
        self.combo.currentTextChanged.connect(lambda _t: on_change())
        self.start = QDoubleSpinBox()
        self.stop = QDoubleSpinBox()
        for box in (self.start, self.stop):
            box.setRange(-1e6, 1e6)
            box.setDecimals(4)
            box.setKeyboardTracking(False)
            box.valueChanged.connect(lambda _v: on_change())
        self.points = QSpinBox()
        self.points.setRange(1, 1000000)
        self.points.setValue(11)
        self.points.setKeyboardTracking(False)
        self.points.valueChanged.connect(lambda _v: on_change())
        for box in (self.start, self.stop, self.points):
            box.setMaximumWidth(VALUE_WIDTH)

        self.start_label = QLabel("start")
        self.stop_label = QLabel("stop")
        self.points_label = QLabel("points")

        for column, widget in enumerate(
            (
                self.label,
                self.combo,
                self.start_label,
                self.start,
                self.stop_label,
                self.stop,
                self.points_label,
                self.points,
            )
        ):
            grid.addWidget(widget, row, column)

    def widgets(self):
        return (
            self.label,
            self.combo,
            self.start_label,
            self.start,
            self.stop_label,
            self.stop,
            self.points_label,
            self.points,
        )

    def set_visible(self, visible, with_points):
        for widget in self.widgets():
            widget.setVisible(visible)
        self.points_label.setVisible(visible and with_points)
        self.points.setVisible(visible and with_points)

    def set_enabled(self, enabled):
        for widget in self.widgets():
            widget.setEnabled(enabled)

    @property
    def axis(self):
        return self.combo.currentText().strip()


class ScanTab(BaseTab):
    """Compose a scan and run it in the console."""

    title = "Scan"

    def __init__(self, parent=None):
        """Build the plan selector, detector list, axis rows and preview."""
        super().__init__(parent)
        self._kernel_idle = False
        self._options = {}
        self._detector_boxes = {}
        # Filled once from the kernel, then left alone: these sit on the 1 Hz
        # poll and rewriting them every reply would pull the value out from
        # under whoever is editing it.
        self._shutter_loaded = False
        self._shutter_pvs = {}
        self._pv_cache = {}
        # The kernel's answer for the fly plan on screen, and what it was
        # asked: a reply for older form values is not shown.
        self._fly_preview = None
        self._fly_asked = None
        self._fly_timer = QTimer(self)
        self._fly_timer.setSingleShot(True)
        self._fly_timer.setInterval(FLY_PREVIEW_DELAY_MS)
        self._fly_timer.timeout.connect(self._ask_fly_preview)

        layout = QVBoxLayout(self)
        layout.addWidget(self._build_plan_row())
        self._detector_group = self._build_detector_group()
        layout.addWidget(self._detector_group)
        layout.addWidget(self._build_axis_group())
        layout.addWidget(self._build_count_group())
        layout.addWidget(self._build_shutter_group())
        layout.addWidget(self._build_command_group())
        layout.addStretch(1)

        self._status = QLabel("Waiting for the session…")
        layout.addWidget(self._status)
        self._on_plan_changed()

        # The indicators are on their own timer, not on the kernel poll -- see
        # _poll_shutter_pvs.
        self._shutter_timer = QTimer(self)
        self._shutter_timer.setInterval(SHUTTER_POLL_MS)
        self._shutter_timer.timeout.connect(self._poll_shutter_pvs)
        self._shutter_timer.start()

    # -- construction -----------------------------------------------------

    def _build_plan_row(self):
        box = QGroupBox("Plan")
        row = QHBoxLayout(box)
        self._plan_combo = QComboBox()
        self._plan_combo.addItems(list(PLANS))
        self._plan_combo.setCurrentText("ascan")
        self._plan_combo.currentIndexChanged.connect(self._on_plan_changed)
        row.addWidget(self._plan_combo)
        row.addStretch(1)
        self._refresh_button = QPushButton("Refresh")
        self._refresh_button.clicked.connect(self.refresh)
        row.addWidget(self._refresh_button)
        return box

    def _build_detector_group(self):
        box = QGroupBox("Detectors")
        outer = QVBoxLayout(box)
        self._detector_row = QHBoxLayout()
        outer.addLayout(self._detector_row)
        self._detector_note = QLabel(
            "Only detectors with a preset_monitor can be scanned. Anything "
            "else — temperature, capacitance — goes in Detectors → extra "
            "devices."
        )
        self._detector_note.setWordWrap(True)
        outer.addWidget(self._detector_note)
        return box

    def _build_axis_group(self):
        box = QGroupBox("Axes")
        grid = QGridLayout(box)
        self._axis_rows = []
        self._axis_enables = []
        line = 0
        for index in range(MAX_TRAJECTORY_AXES):
            if index:
                enable = QCheckBox(AXIS_ORDINALS[index])
                enable.toggled.connect(self._on_plan_changed)
                grid.addWidget(enable, line, 0, 1, 2)
                self._axis_enables.append(enable)
                line += 1
            self._axis_rows.append(
                _AxisRow(grid, line, f"Axis {index + 1}", self._update_preview)
            )
            line += 1

        self._axis_note = QLabel(
            "A third axis is available for ascan and lup. The grid plans keep "
            "two, because the live image is 2D."
        )
        self._axis_note.setWordWrap(True)
        grid.addWidget(self._axis_note, line, 0, 1, 9)

        # Without this every column shares the leftover width equally, and a
        # left-aligned label then sits a long way from the field it names.
        for column in (0, 2, 4, 6):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(8, 3)
        self._axis1, self._axis2, self._axis3 = self._axis_rows
        self._axis2_enable, self._axis3_enable = self._axis_enables
        return box

    def _build_count_group(self):
        box = QGroupBox("Counting")
        grid = QGridLayout(box)

        self._shared_points_label = QLabel("Points")
        self._shared_points = QSpinBox()
        self._shared_points.setRange(1, 1000000)
        self._shared_points.setValue(51)
        self._shared_points.setKeyboardTracking(False)
        self._shared_points.valueChanged.connect(self._update_preview)
        self._shared_points.setMaximumWidth(VALUE_WIDTH)
        grid.addWidget(self._shared_points_label, 0, 0)
        grid.addWidget(self._shared_points, 0, 1)

        self._time_label = QLabel("Time per point")
        grid.addWidget(self._time_label, 0, 2)
        self._time = QDoubleSpinBox()
        self._time.setRange(0.001, 1e6)
        self._time.setDecimals(3)
        self._time.setValue(1.0)
        self._time.setKeyboardTracking(False)
        self._time.valueChanged.connect(self._update_preview)
        self._time.setMaximumWidth(VALUE_WIDTH)
        grid.addWidget(self._time, 0, 3)

        self._time_unit = QComboBox()
        self._time_unit.addItems([SECONDS, MONITOR_COUNTS])
        self._time_unit.setToolTip(
            "local_scans reads a negative time as 'count until the monitor "
            "channel reaches N counts'."
        )
        self._time_unit.currentIndexChanged.connect(self._on_unit_changed)
        grid.addWidget(self._time_unit, 0, 4)

        self._fixq = QCheckBox("Hold HKL fixed (fixq)")
        self._fixq.toggled.connect(self._update_preview)
        grid.addWidget(self._fixq, 1, 0, 1, 5)

        # Fly plans only.  Exposure is optional: unticked means "the whole
        # period", the plan's own default.
        self._exposure_enable = QCheckBox("Exposure")
        self._exposure_enable.setToolTip(
            "Exposure per frame.  Unticked: the whole period.  The Lambda in "
            "24-bit mode needs a little dead time, so a slightly shorter "
            "exposure than the period is usual."
        )
        self._exposure_enable.toggled.connect(self._update_preview)
        self._exposure = QDoubleSpinBox()
        self._exposure.setRange(0.0001, 1e4)
        self._exposure.setDecimals(4)
        self._exposure.setValue(0.095)
        self._exposure.setKeyboardTracking(False)
        self._exposure.setMaximumWidth(VALUE_WIDTH)
        self._exposure.valueChanged.connect(self._update_preview)
        grid.addWidget(self._exposure_enable, 2, 0)
        grid.addWidget(self._exposure, 2, 1)
        self._snake = QCheckBox("Snake (fly every other line backwards)")
        self._snake.toggled.connect(self._update_preview)
        grid.addWidget(self._snake, 2, 2, 1, 3)

        # What the fly motor's speed range allows for the frames and range on
        # screen, from the kernel's preview -- shown even when the plan is
        # refused, which is when it is wanted.
        self._fly_limits_label = QLabel()
        self._fly_limits_label.setWordWrap(True)
        grid.addWidget(self._fly_limits_label, 3, 0, 1, 5)
        self._fly_fastest = QPushButton("Use fastest")
        self._fly_fastest.setToolTip(
            "Set the shortest period (or exposure, when one is ticked) the fly "
            "motor's .VELO allows for these frames and this range."
        )
        self._fly_fastest.clicked.connect(self._use_fastest)
        grid.addWidget(self._fly_fastest, 3, 5)

        # Labels hug their fields; the trailing column absorbs the rest.
        for column in (0, 2):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(5, 1)
        return box

    def _build_command_group(self):
        box = QGroupBox("Command")
        outer = QVBoxLayout(box)
        self._command_label = value_label()
        self._command_label.setWordWrap(True)
        outer.addWidget(self._command_label)
        self._estimate_label = QLabel()
        outer.addWidget(self._estimate_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self._scan_button = QPushButton("Scan")
        self._scan_button.clicked.connect(self._run)
        row.addWidget(self._scan_button)
        outer.addLayout(row)
        return box

    def _build_shutter_group(self):
        """The shutter hold: two live indicators, the bypass, and the settle."""
        box = QGroupBox("Shutters")
        outer = QVBoxLayout(box)

        caption = QLabel(
            "A scan holds while either station shutter is closed and resumes "
            "once both are open again, so a beam dump costs the points it "
            "lasted rather than the scan. The bypass below applies to the "
            "next scan, not to one already held: to release a scan that is "
            "holding, open the shutters, or press Ctrl-C in the console."
        )
        # Wrapped, or the label's one-line minimumSizeHint becomes the group's
        # minimum width and the whole tab stops fitting the window.
        caption.setWordWrap(True)
        outer.addWidget(caption)

        lights = QHBoxLayout()
        self._shutter_lights = {}
        for attr, station in (("a_closed", "A"), ("b_closed", "B")):
            lights.addWidget(QLabel(f"{station} station:"))
            label = value_label("● unknown")
            self._shutter_lights[attr] = label
            lights.addWidget(label)
            lights.addSpacing(24)
        lights.addStretch(1)
        outer.addLayout(lights)

        row = QHBoxLayout()
        self._shutter_hold = QCheckBox("Hold scans while a shutter is closed")
        self._shutter_hold.setToolTip(
            "Unticked, scans run whatever the shutters are doing. Press Apply "
            "to send the change to the session."
        )
        row.addWidget(self._shutter_hold)
        row.addSpacing(24)
        row.addWidget(QLabel("Settle"))
        self._shutter_settle = QLineEdit()
        self._shutter_settle.setMaximumWidth(VALUE_WIDTH)
        self._shutter_settle.setToolTip(
            "Seconds to wait after both shutters open before the scan resumes "
            "— the beam is not immediately stable on a reopen. Leave blank to "
            "keep the current setting."
        )
        row.addWidget(self._shutter_settle)
        row.addWidget(QLabel("s"))
        row.addStretch(1)
        self._shutter_apply = QPushButton("Apply")
        self._shutter_apply.setEnabled(False)
        self._shutter_apply.clicked.connect(self._apply_shutters)
        row.addWidget(self._shutter_apply)
        outer.addLayout(row)

        self._shutter_status = QLabel("Waiting for the session…")
        self._shutter_status.setWordWrap(True)
        outer.addWidget(self._shutter_status)
        return box

    # -- kernel exchange --------------------------------------------------

    def refresh(self):
        """Re-read the axis and detector lists, and the shutter settings."""
        self.request({OPTIONS_KEY: OPTIONS_EXPR, SHUTTER_KEY: SHUTTER_EXPR})

    def on_kernel_state(self, state):
        """Nothing may be launched or edited while a plan is running."""
        self._kernel_idle = state == "idle"
        if state == "idle":
            # Every busy->idle edge, not just the first: a counters() call in
            # the console is such an edge, and the omit-detectors= rule in
            # _update_preview compares against this snapshot, so a stale one
            # decides whether the plan gets an explicit detector list.
            self.refresh()
        if state == "dead":
            self._status.setText("Kernel is not running.")
        self._update_enabled()

    def on_kernel_values(self, values):
        """Populate axis combos, detector checkboxes and the shutter group."""
        preview = values.get(FLY_PREVIEW_KEY)
        if isinstance(preview, dict) and is_fly(self._plan_combo.currentText()):
            self._fly_preview = preview
            self._show_fly_preview()
            self._update_enabled()
        shutters = values.get(SHUTTER_KEY)
        if isinstance(shutters, dict):
            # Before the early return below: the two replies are independent,
            # and a poll that carries only one must still be acted on.
            self._show_shutters(shutters)
        options = values.get(OPTIONS_KEY)
        if not isinstance(options, dict):
            return
        previous = list(self._options.get("detectors_selected") or [])
        ticked = self._selected_detectors()
        self._options = options
        paths = [p for p, _ in options.get("axes", [])]
        for row in self._axis_rows:
            current = row.axis
            row.combo.clear()
            row.combo.addItems(paths)
            row.combo.setCurrentText(current if current in paths else "")

        while self._detector_row.count():
            item = self._detector_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._detector_boxes.clear()
        selected = set(options.get("detectors_selected") or [])
        # Follow counters when counters is what changed; otherwise keep the
        # boxes as the user left them, so refreshing on every idle edge does
        # not wipe a deliberate deviation.
        checked = selected if sorted(previous) != sorted(selected) else set(ticked)
        for name in options.get("detector_candidates") or []:
            box = QCheckBox(name)
            box.setChecked(name in checked)
            box.toggled.connect(self._update_preview)
            self._detector_boxes[name] = box
            self._detector_row.addWidget(box)
        self._detector_row.addStretch(1)
        monitor = options.get("monitor") or "?"
        if selected:
            self._status.setText(
                f"{len(paths)} axes. Monitor: {monitor}. "
                f"counters detectors: {', '.join(sorted(selected))}."
            )
        else:
            self._status.setText(
                f"{len(paths)} axes. No detectors selected yet — run "
                "counters() in the console, or tick one above."
            )
        self._update_preview()

    def on_document(self, name, doc):
        """A finished run may have changed the counters selection."""
        if name == "stop":
            self.refresh()

    # -- shutters ---------------------------------------------------------

    def _show_shutters(self, state):
        """Render the shutter hold settings, or the kernel's refusal."""
        pvs = state.get("pvs")
        if isinstance(pvs, dict):
            self._shutter_pvs = {
                attr: name
                for attr, name in pvs.items()
                if isinstance(name, str) and name
            }

        if state.get("available") is False:
            # The module itself is missing.  Distinct from a refused apply,
            # and it must not latch _shutter_loaded: this can arrive before
            # the session is up, and would otherwise stop the fields ever
            # being filled.
            self._shutter_status.setText(
                str(state.get("error") or "The shutter hold is not available.")
            )
            self._shutter_apply.setEnabled(False)
            return

        error = state.get("error")
        if error:
            # A refused apply does latch it: the fields hold what was typed,
            # and refilling them would discard the correction being made.
            self._shutter_loaded = True
            self._shutter_status.setText(str(error))
            self._update_enabled()
            return

        # Follow the kernel when *it* changes, so a hold armed or bypassed
        # from the console or by an MCP client shows here; an unchanged answer
        # leaves the settle box alone while it is being typed into.
        self._shutter_loaded = True
        self.follow_kernel(
            "hold.enabled", self._shutter_hold, bool(state.get("enabled"))
        )
        settle = state.get("settle")
        if settle is not None:
            self.follow_kernel("hold.settle", self._shutter_settle, _num(float(settle)))

        self._shutter_status.setText(self._shutter_summary(state))
        self._update_enabled()

    @staticmethod
    def _shutter_summary(state):
        """One line saying what is in force, not what is on screen."""
        bits = []
        if not state.get("device_found", True):
            bits.append(
                f"The '{state.get('device')}' device was not created, so "
                "scans will NOT hold when a shutter closes."
            )
        elif state.get("enabled") and state.get("installed"):
            bits.append("Armed: a scan holds while a shutter is closed.")
        elif state.get("enabled"):
            bits.append(
                "Enabled, but the suspenders are not installed — scans will "
                "NOT hold. See the log."
            )
        else:
            bits.append("Bypassed: scans run whatever the shutters are doing.")
        settle = state.get("settle")
        if settle is not None:
            bits.append(f"Settle {_num(float(settle))} s.")
        closed = state.get("closed")
        if closed:
            bits.append("Closed now: " + ", ".join(str(name) for name in closed) + ".")
        return " ".join(bits)

    def _apply_shutters(self):
        """Send the on-screen settings to the kernel, then re-read them."""
        values = {"enabled": self._shutter_hold.isChecked()}
        text = self._shutter_settle.text().strip()
        if text:
            # An empty box means "leave that setting alone", as in the
            # Detectors tab's groups.
            values["settle"] = text
        if self.poller is None:
            self._shutter_status.setText("Could not reach the kernel.")
            return
        # A polled expression, not execute_once(): _gui_shutter_set returns
        # the new state, or a dict with `error` when it refuses, and a
        # fire-and-forget send would make a refusal read as success.
        self._shutter_loaded = False
        self.forget_kernel_echo("hold.enabled", "hold.settle")
        self.request({SHUTTER_KEY: f"_gui_shutter_set({values!r})"})
        self._shutter_status.setText("Applying…")

    def _poll_shutter_pvs(self):
        """Read the two shutter PVs directly, without going near the kernel.

        A held scan owns the kernel's shell channel, so ``user_expressions``
        stop being evaluated at exactly the moment these two readings matter
        most.  Channel Access from this process keeps answering, the way the
        HKL tab's move progress bar does.
        """
        for attr, label in self._shutter_lights.items():
            pv = self._pv(self._shutter_pvs.get(attr))
            self._set_light(label, None if pv is None else pv.get(timeout=0.2))

    def _pv(self, name):
        """A cached ``epics.PV``, or None if it cannot be had."""
        if not name:
            return None
        pv = self._pv_cache.get(name)
        if pv is not None:
            return pv
        try:
            from epics import PV
        except Exception:  # noqa: BLE001 - no channel access in this process
            return None
        try:
            pv = PV(name, auto_monitor=True)
        except Exception:  # noqa: BLE001 - a bad name must not kill the timer
            logger.debug("Could not open %s.", name, exc_info=True)
            return None
        self._pv_cache[name] = pv
        return pv

    @staticmethod
    def _set_light(label, value):
        """Colour one indicator from a raw PV reading."""
        if value is None:
            label.setText("● unknown")
            label.setStyleSheet("color: #888888;")
            return
        # Numeric on purpose.  get(as_string=True) would give "ON"/"OFF", and
        # bool("OFF") is True -- the colours, and the hold, would invert.
        if bool(value):
            label.setText("● closed")
            label.setStyleSheet("color: #cc0000; font-weight: bold;")
        else:
            label.setText("● open")
            label.setStyleSheet("color: #008800;")

    # -- form logic -------------------------------------------------------

    def _active_axes(self):
        """How many rows are in play: each extra one needs the one before it."""
        return active_axes(
            self._plan_combo.currentText(),
            [enable.isChecked() for enable in self._axis_enables],
        )

    def _on_plan_changed(self, *_args):
        plan = self._plan_combo.currentText()
        needs_axes, per_axis_points = plan_shape(plan)
        limit = axis_limit(plan)
        active = self._active_axes()

        for index, row in enumerate(self._axis_rows):
            row.set_visible(index < active, per_axis_points)
        for index, enable in enumerate(self._axis_enables, start=1):
            # The box that adds row `index` appears once that row is allowed
            # and every row before it is already switched on.
            enable.setVisible(index < limit and index <= active)
        fly = is_fly(plan)
        self._axis_note.setVisible(needs_axes and (fly or limit < MAX_TRAJECTORY_AXES))
        self._axis_note.setText(
            "The fly axis must be an EPICS motor; it travels a little past both "
            "ends of its range.  Frames come from the Lambda 250K."
            + (" The step axis moves between lines." if plan in FLY_GRID_PLANS else "")
            if fly
            else "A third axis is available for ascan and lup. The grid plans "
            "keep two, because the live image is 2D."
        )
        fly_row = fly_axis_index(plan) if fly else None
        for index, row in enumerate(self._axis_rows):
            if fly:
                row.label.setText("Fly axis" if index == fly_row else "Step axis")
            else:
                row.label.setText(f"Axis {index + 1}")
        if fly:
            for enable in self._axis_enables:
                enable.setVisible(False)
        self._detector_group.setVisible(not fly)
        self._time_unit.setVisible(not fly)
        self._time_label.setText("Period (s)" if fly else "Time per point")
        self._shared_points_label.setText(
            "Frames" if fly else ("Readings" if not needs_axes else "Points")
        )
        for row in self._axis_rows:
            row.points_label.setText(
                "frames"
                if fly and row is self._axis_rows[fly_axis_index(plan)]
                else "points"
            )
        self._exposure_enable.setVisible(fly)
        self._exposure.setVisible(fly)
        self._snake.setVisible(plan in FLY_GRID_PLANS)
        self._fly_limits_label.setVisible(fly)
        self._fly_fastest.setVisible(fly)

        # count() takes a number of readings, not a trajectory, so the shared
        # points box doubles as its `num`.
        shared = (not needs_axes) or (not per_axis_points)
        self._shared_points_label.setVisible(shared)
        self._shared_points.setVisible(shared)
        self._fixq.setVisible(needs_axes and not fly)
        self._update_preview()

    def _on_unit_changed(self, *_args):
        counts = self._time_unit.currentText() == MONITOR_COUNTS
        # Passing an explicit detectors= list makes the plan skip
        # _setup_detectors(), which is where the negative-time checks live.
        # So in monitor-counts mode the selection is left at the default.
        for box in self._detector_boxes.values():
            box.setEnabled(not counts)
        if counts:
            self._detector_note.setText(
                "Counting to monitor counts uses the counters selection, so "
                "that local_scans can validate the monitor and its scaler. "
                "Change it with counters() or the Detectors tab."
            )
        else:
            self._detector_note.setText(
                "Only detectors with a preset_monitor can be scanned. Anything "
                "else — temperature, capacitance — goes in Detectors → extra "
                "devices."
            )
        self._update_preview()

    def _selected_detectors(self):
        return [n for n, b in self._detector_boxes.items() if b.isChecked()]

    def _time_value(self):
        value = self._time.value()
        if self._time_unit.currentText() == MONITOR_COUNTS and not is_fly(
            self._plan_combo.currentText()
        ):
            return -value
        return value

    def _rows(self):
        """Return the (axis, start, stop, points) strings for the live rows."""
        return [
            (
                row.axis,
                _num(row.start.value()),
                _num(row.stop.value()),
                str(row.points.value()),
            )
            for row in self._axis_rows[: self._active_axes()]
        ]

    def _total_points(self):
        plan = self._plan_combo.currentText()
        needs_axes, per_axis_points = plan_shape(plan)
        if not needs_axes or not per_axis_points:
            return self._shared_points.value()
        total = 1
        for row in self._axis_rows[: self._active_axes()]:
            total *= row.points.value()
        return total

    def _update_preview(self, *_args):
        plan = self._plan_combo.currentText()
        rows = self._rows()
        shared_points = str(self._shared_points.value())
        time_text = _num(self._time_value())

        # Validate the positional arguments first, so an unfinished axis row is
        # reported before anything about detectors.
        _args_unused, problem = scan_arguments(plan, rows, shared_points, time_text)
        if is_fly(plan):
            self._update_fly_preview(plan, rows, shared_points, time_text, problem)
            return
        detectors = None
        if not problem:
            # Omit detectors= when the selection is unchanged: an explicit list
            # makes the plan skip _setup_detectors() and its validation.
            chosen = self._selected_detectors()
            default = list(self._options.get("detectors_selected") or [])
            if self._time_unit.currentText() != MONITOR_COUNTS and sorted(
                chosen
            ) != sorted(default):
                if not chosen:
                    problem = "Select at least one detector."
                else:
                    detectors = chosen

        call = None
        if not problem:
            call, problem = format_scan_call(
                plan,
                rows,
                shared_points,
                time_text,
                fixq=self._fixq.isChecked(),
                detectors=detectors,
            )
        if problem:
            self._command_label.setText("—")
            self._estimate_label.setText(problem)
            self._command = None
            self._update_enabled()
            return

        self._command = f"RE({call})"
        self._command_label.setText(self._command)

        points = self._total_points()
        if self._time_unit.currentText() == SECONDS:
            seconds = points * (self._time.value() + OVERHEAD_S)
            self._estimate_label.setText(
                f"{points} points, about {self._format_duration(seconds)}"
            )
        else:
            self._estimate_label.setText(f"{points} points, counting to monitor")
        self._update_enabled()

    def _fly_exposure(self):
        if not self._exposure_enable.isChecked():
            return None
        return _num(self._exposure.value())

    def _update_fly_preview(self, plan, rows, shared_points, time_text, problem):
        """The fly-plan half of _update_preview: local checks, then the kernel's."""
        if not problem:
            fly_path = rows[fly_axis_index(plan)][0] if rows else ""
            fly_axes = self._options.get("fly_axes")
            if fly_axes is not None and fly_path not in fly_axes:
                problem = (
                    f"{fly_path} is not an EPICS motor, so it cannot be flown. "
                    "Pick a real motor (psic.eta, cryo.x, …)."
                )
        if not problem and self._exposure_enable.isChecked():
            if self._exposure.value() > self._time.value():
                problem = "The exposure must not exceed the period."
        call = None
        if not problem:
            call, problem = format_scan_call(
                plan,
                rows,
                shared_points,
                time_text,
                snake=self._snake.isChecked(),
                exposure=self._fly_exposure(),
            )
        if problem:
            self._command_label.setText("—")
            self._estimate_label.setText(problem)
            self._command = None
            self._update_enabled()
            return

        self._command = f"RE({call})"
        self._command_label.setText(self._command)
        asked = (
            plan,
            rows,
            shared_points,
            time_text,
            self._snake.isChecked(),
            self._fly_exposure(),
        )
        if asked != self._fly_asked:
            self._fly_asked = asked
            self._fly_preview = None
            self._fly_limits_label.setText("")
            self._estimate_label.setText("Checking speed and limits…")
            self._fly_timer.start()
        else:
            self._show_fly_preview()
        self._update_enabled()

    def _ask_fly_preview(self):
        if not self._fly_asked:
            return
        plan, rows, points, period, snake, exposure = self._fly_asked
        self.request(
            {
                FLY_PREVIEW_KEY: (
                    f"_gui_fly_preview({plan!r}, {[list(r) for r in rows]!r}, "
                    f"{points!r}, {period!r}, {snake!r}, {exposure!r})"
                )
            }
        )

    def _show_fly_preview(self):
        info = self._fly_preview
        if not isinstance(info, dict):
            return
        self._show_fly_limits(info)
        if info.get("problem"):
            self._estimate_label.setText(f"Refused: {info['problem']}")
            return
        egu = info.get("egu") or "units"
        text = (
            f"{info.get('frames')} frames"
            + (f" × {info['lines']} lines" if info.get("lines", 1) > 1 else "")
            + f" at {info.get('speed', 0):.4g} {egu}/s"
            + f" (.VELO {info.get('velo')})"
            + f"; travels {info.get('run_up', 0):.4g} → {info.get('run_out', 0):.4g}"
            + f"; about {self._format_duration(info.get('duration') or 0)}"
        )
        self._estimate_label.setText(text)

    def _show_fly_limits(self, info):
        """Say what period range these frames allow, and the reverse."""
        limits = info.get("limits")
        self._fly_fastest.setEnabled(bool(limits) and self._kernel_idle)
        if not limits:
            self._fly_limits_label.setText("")
            return
        # With an exposure ticked the Lambda ignores the period, so the knob
        # that sets the frame time is the exposure.
        knob = "exposure" if self._exposure_enable.isChecked() else "period"
        top = limits.get("period_max")
        span = (
            f"{limits['period_min']:.4g}–{top:.4g} s"
            if top
            else (f"at least {limits['period_min']:.4g} s")
        )
        frames_top = limits.get("frames_max")
        frames = (
            f"{limits['frames_min']}–{frames_top}"
            if frames_top
            else f"at least {limits['frames_min']}"
        )
        readout = info.get("readout")
        note = (
            f" (the Lambda adds {readout * 1000:.3g} ms per frame)" if readout else ""
        )
        self._fly_limits_label.setText(
            f"Motor speed range (.VBAS {info.get('vbas')} – .VELO "
            f"{info.get('velo')} {info.get('egu') or ''}/s) allows: {knob} "
            f"{span} for {info.get('frames')} frames; {frames} frames at this "
            f"{knob}{note}."
        )

    def _use_fastest(self):
        """Put the shortest allowed period (or exposure) in its box."""
        info = self._fly_preview if isinstance(self._fly_preview, dict) else {}
        limits = info.get("limits")
        if not limits:
            return
        # Round *up* to 0.1 ms, so the value stays inside the bracket.
        fastest = math.ceil(limits["period_min"] * 1e4 - 1e-6) / 1e4
        if self._exposure_enable.isChecked():
            self._exposure.setValue(fastest)
            # The period box only has to be no shorter than the exposure.
            readout = info.get("readout") or 0.0
            self._time.setValue(max(self._time.value(), fastest + readout))
        else:
            self._time.setValue(fastest)

    def _fly_blocked(self):
        """True while the kernel's preview is missing or refuses the plan."""
        if not is_fly(self._plan_combo.currentText()):
            return False
        info = self._fly_preview
        return not isinstance(info, dict) or bool(info.get("problem"))

    @staticmethod
    def _format_duration(seconds):
        if seconds < 90:
            return f"{seconds:.0f} s"
        minutes, rest = divmod(int(seconds), 60)
        if minutes < 60:
            return f"{minutes} min {rest} s"
        hours, minutes = divmod(minutes, 60)
        return f"{hours} h {minutes} min"

    def _update_enabled(self):
        ready = self._kernel_idle and bool(self._options)
        for widget in (
            self._plan_combo,
            self._shared_points,
            self._time,
            self._time_unit,
            self._fixq,
            self._exposure_enable,
            self._exposure,
            self._snake,
            self._fly_fastest,
            *self._axis_enables,
        ):
            widget.setEnabled(ready)
        for row in self._axis_rows:
            row.set_enabled(ready)
        counts = self._time_unit.currentText() == MONITOR_COUNTS
        for box in self._detector_boxes.values():
            box.setEnabled(ready and not counts)
        # Arming or bypassing mid-scan would change what a scan already under
        # way does, so this waits for idle like the Detectors tab's groups.
        self._shutter_apply.setEnabled(self._kernel_idle and self._shutter_loaded)
        self._shutter_apply.setToolTip("" if self._kernel_idle else _WAITING_FOR_IDLE)
        self._scan_button.setEnabled(
            ready and bool(getattr(self, "_command", None)) and not self._fly_blocked()
        )

    # -- run --------------------------------------------------------------

    def _run(self):
        command = getattr(self, "_command", None)
        if not command:
            return
        # No confirmation: the command is on screen, and Ctrl-C in the console
        # aborts exactly as for a typed scan.
        if self.run_in_console(command):
            self._status.setText(f"Running: {command}")
        else:
            self._status.setText("No console available to run the scan.")
