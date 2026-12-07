"""Beam control tab: the beam-conditioning things you switch rather than scan.

Today that is beam-position feedback.  The tab is built as one group per
thing, so the double-bounce mirror and whatever follows are added by writing
another ``_build_*_group()`` and appending it to the layout in
:meth:`BeamControlTab._build` -- nothing else here has to change.

**This tab talks Channel Access directly**, unlike every other tab, which
reaches the hardware through the kernel.  Both halves of the reason are about
a running scan: the kernel is busy then, ``user_expressions`` stop being
evaluated, and a feedback switch that goes dead exactly when the beam starts
misbehaving is a switch that is missing at the one moment it is wanted.  The
Scan tab's shutter lights already read this way for the same reason; this tab
also *writes* that way, which is new.

The cost is that a click here does not appear in the console history or the
transcript the way a Scan tab command does.  The console commands
``feedback_on()`` / ``feedback_off()`` are the route that does, and they do
exactly the same put -- see :mod:`id6_b.devices.beam_control`.
"""

import logging

from qtpy.QtCore import QSettings
from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QCheckBox
from qtpy.QtWidgets import QGridLayout
from qtpy.QtWidgets import QGroupBox
from qtpy.QtWidgets import QHBoxLayout
from qtpy.QtWidgets import QLabel
from qtpy.QtWidgets import QLineEdit
from qtpy.QtWidgets import QPushButton
from qtpy.QtWidgets import QVBoxLayout

from .base import BaseTab
from .base import value_label

logger = logging.getLogger(__name__)

#: Polled once a second with everything else; this is only how the tab learns
#: the PV names and the calc expression.  The live values come over Channel
#: Access, below.
BEAM_KEY = "beam_control"
BEAM_EXPR = "_gui_beam_state()"

#: How often the indicators are re-read over Channel Access.
POLL_MS = 1000

#: The double-mirror group's kernel state (``gui/mirror_bridge.py``).
MIRROR_KEY = "double_mirror"

#: The undulator energy-tracking group's kernel state
#: (``gui/tracking_bridge.py``).
UNDULATOR_KEY = "beam_undulator"

#: Width cap for the numeric boxes, the tabs/scan.py rule: uncapped, a
#: QGridLayout hands one box the row's whole surplus width.
VALUE_WIDTH = 90

#: Where the typed targets are remembered, as elsewhere in the GUI.
SETTINGS_ORG = "APS"
SETTINGS_APP = "id6b-gui"

#: Boxes whose last input is restored next session, attribute -> settings key.
#: Only the *targets* -- the strip positions are instrument calibration and
#: are remembered kernel-side by plans/mirrors.py instead, so that the
#: console sees them too.
REMEMBERED_EDITS = {
    "_angle_edit": "beam/mirror1_angle",
    "_height_edit": "beam/mirror1_height",
    "_m2_angle_edit": "beam/mirror2_angle",
    "_m2_height_edit": "beam/mirror2_height",
    "_bender_edit": "beam/bender_step",
}

#: Width cap for the per-strip move buttons.  They sit one per row and there
#: are six of them, so a full-width button turns the block into a wall.
MOVE_WIDTH = 60


class BeamControlTab(BaseTab):
    """Beam-position feedback, and room for what comes next."""

    title = "Beam control"

    def __init__(self, parent=None):
        """Build the tab and start the Channel Access poll."""
        super().__init__(parent)
        self._pv_cache = {}
        self._pvs = {}
        self._calc = None
        self._kernel_idle = False
        self._mirror_loaded = False
        self._mirror_pvs = {}
        self._mirror_strips = {}
        self._mirror_target = {}
        self._shutter_pvs = {}
        self._bender_pv = None
        self._bender_limits = None
        self._undulator_rows = {}
        self._build()

        self._restore_edits()

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._refresh)
        self._timer.timeout.connect(self._refresh_mirrors)
        self._timer.timeout.connect(self._refresh_bender)
        self._timer.timeout.connect(self._refresh_shutter)
        self._timer.start()

    # -- layout -----------------------------------------------------------

    def _build(self):
        outer = QVBoxLayout(self)
        outer.addWidget(self._build_shutter_group())
        outer.addWidget(self._build_feedback_group())
        outer.addWidget(self._build_undulator_group())
        outer.addWidget(self._build_mirror_group())
        # Further groups go here.
        outer.addStretch(1)

    def _build_feedback_group(self):
        box = QGroupBox("Beam position feedback")
        layout = QVBoxLayout(box)

        caption = QLabel(
            "Sets the feedback flag directly — no RunEngine, no approval, so "
            "it works while a scan is running. The equivalent console "
            "commands are feedback_on() and feedback_off()."
        )
        caption.setWordWrap(True)
        layout.addWidget(caption)

        grid = QGridLayout()
        grid.setColumnStretch(0, 0)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(2, 1)

        self._flag_label = value_label()
        self._flag_label.setToolTip("The flag you set: 6idb1:userCalc1.A")
        grid.addWidget(QLabel("Requested"), 0, 0)
        grid.addWidget(self._flag_label, 0, 1)

        self._active_label = value_label()
        grid.addWidget(QLabel("Actually running"), 1, 0)
        grid.addWidget(self._active_label, 1, 1)

        self._calc_label = QLabel("")
        self._calc_label.setWordWrap(True)
        grid.addWidget(self._calc_label, 2, 0, 1, 3)
        layout.addLayout(grid)

        row = QHBoxLayout()
        self._on_button = QPushButton("Turn feedback ON")
        self._on_button.clicked.connect(lambda: self._set(True))
        self._off_button = QPushButton("Turn feedback OFF")
        self._off_button.clicked.connect(lambda: self._set(False))
        row.addWidget(self._on_button)
        row.addWidget(self._off_button)
        row.addStretch(1)
        layout.addLayout(row)

        self._status = QLabel("Waiting for the session…")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        # Off until the kernel has told us the PV names.  Enabled buttons
        # that can only answer "cannot reach the PV" are worse than disabled
        # ones -- the HklTab._update_enabled lesson.
        self._set_enabled(False)
        return box

    # -- undulator energy tracking -----------------------------------------

    def _build_undulator_group(self):
        """Whether the undulator follows the beamline energy.

        The flag is a soft signal in the kernel, so unlike the feedback
        switch it goes through the kernel and the Apply waits for idle --
        changing it mid-scan would change what an energy scan already under
        way does.
        """
        box = QGroupBox("Undulator energy tracking")
        layout = QVBoxLayout(box)
        caption = QLabel(
            "With tracking on, moving or scanning energy — mv(energy, …), "
            "ascan(energy, …) — sends the undulator to the same energy plus "
            "the offset, in the same move. Moving mono.energy directly tracks "
            "nothing."
        )
        caption.setWordWrap(True)
        layout.addWidget(caption)

        self._undulator_grid = QGridLayout()
        for column in range(5):
            self._undulator_grid.setColumnStretch(column, 0)
        self._undulator_grid.setColumnStretch(5, 1)
        layout.addLayout(self._undulator_grid)

        row = QHBoxLayout()
        self._undulator_status = QLabel("Waiting for the session…")
        self._undulator_status.setWordWrap(True)
        row.addWidget(self._undulator_status, 1)
        self._undulator_apply = QPushButton("Apply")
        self._undulator_apply.clicked.connect(self._apply_undulator)
        self._undulator_apply.setEnabled(False)
        row.addWidget(self._undulator_apply)
        layout.addLayout(row)
        return box

    def _sync_undulator_rows(self, rows):
        """One ``name [x] Track  offset [] keV  now …`` row per undulator."""
        for index, info in enumerate(rows):
            name = str(info.get("name"))
            if name in self._undulator_rows:
                continue
            track = QCheckBox(f"{name} tracks the energy")
            offset = QLineEdit()
            offset.setMaximumWidth(VALUE_WIDTH)
            offset.setToolTip(
                "Added to the beamline energy before it is sent to the "
                "undulator, in keV."
            )
            now = value_label()
            grid = self._undulator_grid
            grid.addWidget(track, index, 0)
            grid.addWidget(QLabel("offset"), index, 1)
            grid.addWidget(offset, index, 2)
            grid.addWidget(QLabel("keV"), index, 3)
            grid.addWidget(now, index, 4)
            self._undulator_rows[name] = (track, offset, now)

    def _show_undulator(self, state):
        """Render the undulator tracking state, or the kernel's refusal."""
        if state.get("available") is False or state.get("error"):
            self._undulator_status.setText(
                str(state.get("error") or "Undulator tracking is not available.")
            )
            return
        rows = state.get("undulators") or []
        self._sync_undulator_rows(rows)
        lines = []
        for info in rows:
            name = str(info.get("name"))
            track, offset, now = self._undulator_rows[name]
            self.follow_kernel(
                f"undulator.{name}.tracking", track, bool(info.get("tracking"))
            )
            value = info.get("offset")
            self.follow_kernel(
                f"undulator.{name}.offset",
                offset,
                "" if not isinstance(value, (int, float)) else f"{value:g}",
            )
            energy = info.get("energy")
            now.setText(
                f"now {energy:.4f} keV" if isinstance(energy, (int, float)) else "now —"
            )
            if info.get("tracking"):
                lines.append(name)
        self._undulator_status.setText(
            f"Tracking: {', '.join(lines)}." if lines else "Not tracking."
        )

    def _apply_undulator(self):
        """Send each undulator's tracking flag and offset."""
        if self.poller is None:
            self._undulator_status.setText("Could not reach the kernel.")
            return
        values = {
            name: {"tracking": track.isChecked(), "offset": offset.text().strip()}
            for name, (track, offset, _now) in self._undulator_rows.items()
        }
        self.forget_kernel_echo(
            *[k for k in (self._kernel_echo or {}) if k.startswith("undulator.")]
        )
        self.request({UNDULATOR_KEY: f"_gui_undulator_set({values!r})"})
        self._undulator_status.setText("Applying…")

    # -- remembered inputs -------------------------------------------------

    def _restore_edits(self):
        """Put back what was last typed into the target boxes.

        Text only: nothing moves until a button is pressed, so a value left
        over from a previous session is a convenience rather than a hazard.
        The strip positions are deliberately *not* here -- those are
        calibration, are applied through the kernel, and are remembered by
        ``plans/mirrors.py`` so the console shares them.
        """
        settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        for attr, key in REMEMBERED_EDITS.items():
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            remembered = settings.value(key, "", type=str)
            if remembered:
                widget.setText(remembered)
            # Saved when the box loses focus or Enter is pressed, rather than
            # on every keystroke: one write per edit, not one per character.
            widget.editingFinished.connect(
                lambda a=attr, k=key: self._remember_edit(a, k)
            )

    def _remember_edit(self, attr, key):
        """Remember one box's text."""
        widget = getattr(self, attr, None)
        if widget is None:
            return
        QSettings(SETTINGS_ORG, SETTINGS_APP).setValue(key, widget.text().strip())

    # -- B station shutter -------------------------------------------------

    def _build_shutter_group(self):
        """Open and close the B-station shutter.

        The two commands are *functions*, not plans -- they lift the shutter
        hold around their own ``RE()`` call, which cannot be done from inside
        a plan.  So this emits ``open_b_shutter()``, never
        ``RE(open_b_shutter())``; see ``plans/shutter_plans.py``.
        """
        box = QGroupBox("B station shutter")
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        row.addWidget(QLabel("Shutter"))
        self._shutter_light = value_label()
        row.addWidget(self._shutter_light)
        row.addWidget(QLabel("   Hutch"))
        self._searched_light = value_label()
        row.addWidget(self._searched_light)
        row.addStretch(1)
        layout.addLayout(row)

        row = QHBoxLayout()
        self._open_button = QPushButton("Open")
        self._open_button.setToolTip(
            "Runs open_b_shutter() in the console: waits for the hutch "
            "search, presses the button, releases it and confirms the "
            "shutter moved. Ctrl-C ends the wait."
        )
        self._open_button.clicked.connect(
            lambda: self._run("open_b_shutter()", shutter=True)
        )
        self._close_button = QPushButton("Close")
        self._close_button.setToolTip(
            "Runs close_b_shutter() in the console. The shutter hold is then "
            "left off while B is shut, and re-arms on the next open."
        )
        self._close_button.clicked.connect(
            lambda: self._run("close_b_shutter()", shutter=True)
        )
        row.addWidget(self._open_button)
        row.addWidget(self._close_button)
        row.addStretch(1)
        layout.addLayout(row)

        self._shutter_status = QLabel(
            "Opening waits for the hutch search — it can take as long as the "
            "search does, and Ctrl-C in the console ends the wait."
        )
        self._shutter_status.setWordWrap(True)
        layout.addWidget(self._shutter_status)
        return box

    def _refresh_shutter(self):
        """Re-read the B shutter and search lights over Channel Access."""
        pvs = getattr(self, "_shutter_pvs", None)
        if not pvs:
            return
        closed = self._read_pv(pvs.get("b_closed"))
        searched = self._read_pv(pvs.get("b_searched"))
        # Numeric, never as_string: the closed light is [0] OFF / [1] ON, and
        # bool("OFF") is True -- the colours would invert.
        self._set_light(self._shutter_light, closed, "closed", "open", invert=True)
        self._set_light(self._searched_light, searched, "searched", "not searched")

    # -- double mirror -----------------------------------------------------

    def _build_mirror_group(self):
        """The mirror pair: strips, pitch and height, and mirror2 tracking."""
        box = QGroupBox("Double mirror")
        layout = QVBoxLayout(box)

        caption = QLabel(
            "Mirror2 is pitched opposite to mirror1 and sits 2·θ·L higher, "
            "L being the 1590 mm between them. With tracking on, a move here "
            "sends all four axes together; nothing follows a move made "
            "elsewhere. Strip positions are editable and are remembered "
            "between sessions."
        )
        caption.setWordWrap(True)
        layout.addWidget(caption)

        row = QHBoxLayout()
        self._track_box = QCheckBox("Mirror2 tracks mirror1")
        self._track_box.setToolTip(
            "Applies to moves made from this tab, as part of the same "
            "commanded move — not a background follower."
        )
        self._track_box.toggled.connect(lambda _state: self._update_mirror2_enabled())
        row.addWidget(self._track_box)
        row.addWidget(QLabel("Height offset"))
        self._offset_edit = QLineEdit()
        self._offset_edit.setMaximumWidth(VALUE_WIDTH)
        self._offset_edit.setToolTip(
            "Added to the computed mirror2 height: "
            "y2 = y1 + 2·θ·1590/1000 + offset, in mm."
        )
        row.addWidget(self._offset_edit)
        row.addWidget(QLabel("mm"))
        self._mirror_apply = QPushButton("Apply settings")
        self._mirror_apply.clicked.connect(self._apply_mirror)
        row.addWidget(self._mirror_apply)
        row.addStretch(1)
        layout.addLayout(row)

        self._strip_edits = {}
        self._strip_labels = {}
        for mirror in ("mirror1", "mirror2"):
            layout.addWidget(self._build_strip_block(mirror))

        layout.addWidget(self._build_pitch_block())
        layout.addWidget(self._build_bender_block())

        self._mirror_status = QLabel("Waiting for the session…")
        self._mirror_status.setWordWrap(True)
        layout.addWidget(self._mirror_status)
        self._update_mirror2_enabled()
        return box

    def _build_strip_block(self, mirror):
        box = QGroupBox(mirror)
        grid = QGridLayout(box)
        for column in range(3):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(3, 1)

        where = value_label()
        self._strip_labels[mirror] = where
        grid.addWidget(QLabel("x_avg"), 0, 0)
        grid.addWidget(where, 0, 1, 1, 3)
        # Rows are filled in once the kernel has told us the strip table --
        # the names and how many there are are its business, not this file's.
        self._strip_edits[mirror] = {}
        self._strip_grids = getattr(self, "_strip_grids", {})
        self._strip_grids[mirror] = grid
        return box

    def _build_pitch_block(self):
        box = QGroupBox("Pitch and height")
        grid = QGridLayout(box)
        for column in range(6):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(6, 1)

        self._angle_edit, self._height_edit, self._mirror_move = self._pitch_row(
            grid,
            0,
            "mirror1",
            self._move_mirror_y,
            "Runs RE(mirror_y(...)) in the console, so it is on the session "
            "RunEngine, in the history, and stoppable with Ctrl-C.",
        )
        (
            self._m2_angle_edit,
            self._m2_height_edit,
            self._m2_move,
        ) = self._pitch_row(
            grid,
            1,
            "mirror2",
            self._move_mirror2_y,
            "Runs RE(mirror2_y(...)) in the console. Available only while "
            "tracking is off — with tracking on, mirror2's position is "
            "whatever mirror1 makes it.",
        )
        # Dimmed together, so there is never a live mirror2 box next to a
        # tracking check box that would overwrite it on the next mirror1 move.
        self._mirror2_widgets = [
            self._m2_angle_edit,
            self._m2_height_edit,
            self._m2_move,
        ]

        self._now_label = value_label()
        grid.addWidget(QLabel("now"), 2, 0)
        grid.addWidget(self._now_label, 2, 1, 1, 6)
        self._target_label = value_label()
        grid.addWidget(QLabel("mirror2 target"), 3, 0)
        grid.addWidget(self._target_label, 3, 1, 1, 6)
        return box

    def _pitch_row(self, grid, row, mirror, handler, tip):
        """One ``<mirror> angle [] mrad  height [] mm  [Move]`` row."""
        grid.addWidget(QLabel(f"{mirror} angle"), row, 0)
        angle = QLineEdit()
        angle.setMaximumWidth(VALUE_WIDTH)
        grid.addWidget(angle, row, 1)
        grid.addWidget(QLabel("mrad"), row, 2)
        grid.addWidget(QLabel("height"), row, 3)
        height = QLineEdit()
        height.setMaximumWidth(VALUE_WIDTH)
        grid.addWidget(height, row, 4)
        grid.addWidget(QLabel("mm"), row, 5)
        button = QPushButton("Move")
        button.setMaximumWidth(MOVE_WIDTH)
        button.setToolTip(tip)
        button.clicked.connect(handler)
        grid.addWidget(button, row, 6)
        return angle, height, button

    def _build_bender_block(self):
        """Mirror1's bender, an ordinary motor on its own row."""
        box = QGroupBox("Mirror1 bender (mirr1.bender)")
        grid = QGridLayout(box)
        for column in range(4):
            grid.setColumnStretch(column, 0)
        grid.setColumnStretch(4, 1)

        grid.addWidget(QLabel("now"), 0, 0)
        self._bender_label = value_label()
        grid.addWidget(self._bender_label, 0, 1, 1, 4)

        grid.addWidget(QLabel("tweak by"), 1, 0)
        self._bender_edit = QLineEdit()
        self._bender_edit.setMaximumWidth(VALUE_WIDTH)
        self._bender_edit.setToolTip(
            "How far each press moves the bender. Up adds it, Down "
            "subtracts it; the move is relative to wherever the bender is."
        )
        grid.addWidget(self._bender_edit, 1, 1)
        self._bender_up = QPushButton("▲ Up")
        self._bender_up.setMaximumWidth(MOVE_WIDTH)
        self._bender_up.setToolTip(
            "Increase mirr1.bender by the step — RE(bps.mvr(mirr1.bender, "
            "+step)) in the console, so it is on the session RunEngine and "
            "stoppable with Ctrl-C."
        )
        self._bender_up.clicked.connect(lambda: self._tweak_bender(+1))
        grid.addWidget(self._bender_up, 1, 2)
        self._bender_down = QPushButton("▼ Down")
        self._bender_down.setMaximumWidth(MOVE_WIDTH)
        self._bender_down.setToolTip(
            "Decrease mirr1.bender by the step — RE(bps.mvr(mirr1.bender, "
            "-step)) in the console."
        )
        self._bender_down.clicked.connect(lambda: self._tweak_bender(-1))
        grid.addWidget(self._bender_down, 1, 3)
        return box

    def _tweak_bender(self, sign):
        """Move the bender by the typed step, up or down, via the console."""
        text = self._bender_edit.text().strip()
        if not text:
            self._mirror_status.setText("Type how far to tweak the bender.")
            return
        try:
            step = float(text)
        except ValueError:
            self._mirror_status.setText("The bender step must be a number.")
            return
        if step == 0:
            self._mirror_status.setText("A step of 0 would not move anything.")
            return
        # A typed step is a magnitude; the button chooses the direction.  A
        # negative number in the box would otherwise make Down go up.
        step = abs(step) * sign

        limits = getattr(self, "_bender_limits", None)
        where = self._read_pv(getattr(self, "_bender_pv", None))
        if limits and where is not None:
            target = where + step
            if not (limits[0] <= target <= limits[1]):
                # Refused here as well as by the motor, because ophyd's
                # LimitError names the setpoint signal rather than the axis
                # and reads as an internal error.
                self._mirror_status.setText(
                    f"{where:g} {step:+g} = {target:g}, outside the bender's "
                    f"limits [{limits[0]:g}, {limits[1]:g}]."
                )
                return
        self._run(f"RE(bps.mvr(mirr1.bender, {step:+g}))")

    def _refresh_bender(self):
        """Re-read the bender position over Channel Access."""
        pv = getattr(self, "_bender_pv", None)
        if not pv:
            return
        value = self._read_pv(pv)
        limits = getattr(self, "_bender_limits", None)
        span = "" if not limits else f"   (limits {limits[0]:g} to {limits[1]:g})"
        self._bender_label.setText(f"{self._num(value)}{span}")

    def _update_mirror2_enabled(self):
        """Dim mirror2's own controls while it is tracking mirror1."""
        tracking = self._track_box.isChecked()
        for widget in getattr(self, "_mirror2_widgets", []):
            widget.setEnabled(not tracking)
        note = (
            "Mirror2 follows mirror1; untick tracking to drive it by hand."
            if tracking
            else "Mirror2 is driven by hand."
        )
        for widget in getattr(self, "_mirror2_widgets", []):
            if tracking:
                widget.setToolTip(note)

    def _show_mirrors(self, state):
        """Render the mirror state, or the kernel's refusal."""
        if state.get("available") is False:
            self._mirror_status.setText(
                str(state.get("error") or "The mirror module is not available.")
            )
            return
        error = state.get("error")
        if error:
            # A refused apply: leave the boxes as typed so the mistake can be
            # corrected in place, and latch, as the Detectors tab does.
            self._mirror_loaded = True
            self._mirror_status.setText(str(error))
            return

        mirrors = state.get("mirrors") or {}
        for mirror, info in mirrors.items():
            self._sync_strip_rows(mirror, info.get("strips") or [])

        # Follow the kernel when *it* changes -- set_mirror_settings from an
        # MCP client, or double_mirror_setup from the console, has to reach
        # the screen -- while an unchanged answer leaves the boxes alone so
        # typing survives the 1 Hz poll.
        self._mirror_loaded = True
        if self.follow_kernel(
            "mirror.tracking", self._track_box, bool(state.get("tracking"))
        ):
            self._update_mirror2_enabled()
        offset = state.get("offset")
        self.follow_kernel(
            "mirror.offset",
            self._offset_edit,
            "" if offset is None else f"{offset:g}",
        )
        for mirror, info in mirrors.items():
            for name, position in info.get("strips") or []:
                edit = self._strip_edits.get(mirror, {}).get(name)
                if edit is not None:
                    self.follow_kernel(
                        f"mirror.strip.{mirror}.{name}", edit, f"{position:g}"
                    )

        self._mirror_pvs = {}
        for mirror, info in mirrors.items():
            for axis in ("x_avg", "y_avg", "y_angle"):
                pv = (info.get(axis) or {}).get("pv")
                if isinstance(pv, str):
                    self._mirror_pvs[f"{mirror}.{axis}"] = pv
        self._mirror_strips = {
            mirror: info.get("current_strip") for mirror, info in mirrors.items()
        }
        self._mirror_target = state.get("target") or {}

        bender = state.get("bender")
        if isinstance(bender, dict):
            pv = bender.get("pv")
            self._bender_pv = pv if isinstance(pv, str) else None
            low, high = bender.get("low"), bender.get("high")
            self._bender_limits = (
                (float(low), float(high))
                if isinstance(low, (int, float)) and isinstance(high, (int, float))
                else None
            )
        self._refresh_mirrors()
        self._refresh_bender()

    def _sync_strip_rows(self, mirror, strips):
        """Build one row per strip, the first time the table arrives."""
        grid = getattr(self, "_strip_grids", {}).get(mirror)
        if grid is None or self._strip_edits.get(mirror):
            return
        for index, (name, position) in enumerate(strips, start=1):
            grid.addWidget(QLabel(name), index, 0)
            edit = QLineEdit(f"{position:g}")
            edit.setMaximumWidth(VALUE_WIDTH)
            edit.setToolTip(
                "Nominal x_avg for this strip, in mm. Edit and press Apply "
                "settings to save it."
            )
            grid.addWidget(edit, index, 1)
            grid.addWidget(QLabel("mm"), index, 2)
            button = QPushButton("Move")
            button.setMaximumWidth(MOVE_WIDTH)
            button.setToolTip(f"Move {mirror}.x_avg to the {name} strip.")
            button.clicked.connect(
                lambda _checked=False, m=mirror, n=name: self._move_strip(m, n)
            )
            grid.addWidget(button, index, 3)
            self._strip_edits[mirror][name] = edit

    def _refresh_mirrors(self):
        """Re-read the mirror positions straight from the IOC."""
        pvs = getattr(self, "_mirror_pvs", None)
        if not pvs:
            return
        for mirror in ("mirror1", "mirror2"):
            value = self._read_pv(pvs.get(f"{mirror}.x_avg"))
            strip = (getattr(self, "_mirror_strips", {}) or {}).get(mirror)
            label = self._strip_labels.get(mirror)
            if label is not None:
                shown = "—" if value is None else f"{value:.3f} mm"
                label.setText(f"{shown}   ({strip or 'between strips'})")

        angle1 = self._read_pv(pvs.get("mirror1.y_angle"))
        height1 = self._read_pv(pvs.get("mirror1.y_avg"))
        angle2 = self._read_pv(pvs.get("mirror2.y_angle"))
        height2 = self._read_pv(pvs.get("mirror2.y_avg"))
        self._now_label.setText(
            f"mirror1 {self._num(angle1)} mrad / {self._num(height1)} mm      "
            f"mirror2 {self._num(angle2)} mrad / {self._num(height2)} mm"
        )
        target = getattr(self, "_mirror_target", {}) or {}
        self._target_label.setText(
            f"{self._num(target.get('y_angle'))} mrad / "
            f"{self._num(target.get('y_avg'))} mm   "
            "(where mirror2 would go for mirror1's present position)"
        )

    @staticmethod
    def _num(value):
        return "—" if value is None else f"{value:.3f}"

    def _read_pv(self, name):
        pv = self._pv(name)
        if pv is None:
            return None
        try:
            value = pv.get(timeout=0.2)
        except Exception:  # noqa: BLE001 - a dead PV must not kill the timer
            return None
        return None if value is None else float(value)

    def _apply_mirror(self):
        """Send tracking, offset and any edited strip positions."""
        if self.poller is None:
            self._mirror_status.setText("Could not reach the kernel.")
            return
        values = {
            "tracking": self._track_box.isChecked(),
            "strips": {
                mirror: {
                    name: edit.text().strip()
                    for name, edit in table.items()
                    if edit.text().strip()
                }
                for mirror, table in self._strip_edits.items()
            },
        }
        offset = self._offset_edit.text().strip()
        if offset:
            values["offset"] = offset
        self._mirror_loaded = False
        self.forget_kernel_echo(
            *[k for k in (self._kernel_echo or {}) if k.startswith("mirror.")]
        )
        self.request({MIRROR_KEY: f"_gui_mirror_set({values!r})"})
        self._mirror_status.setText("Applying…")

    def _move_strip(self, mirror, name):
        """Move one mirror to a strip, through the console."""
        self._run(f"RE(mirror_strip({mirror!r}, {name!r}))")

    def _move_mirror_y(self):
        """Move mirror1's pitch/height, with mirror2 following if tracking."""
        args = self._pitch_arguments(self._angle_edit, self._height_edit)
        if args is None:
            return
        args.append(f"track={self._track_box.isChecked()}")
        self._run(f"RE(mirror_y({', '.join(args)}))")

    def _move_mirror2_y(self):
        """Move mirror2's pitch/height on its own, tracking being off."""
        if self._track_box.isChecked():
            # Belt and braces: the widgets are disabled, but a synthetic
            # click would still get here.
            self._mirror_status.setText(
                "Mirror2 is tracking mirror1 — untick tracking to move it by itself."
            )
            return
        args = self._pitch_arguments(self._m2_angle_edit, self._m2_height_edit)
        if args is None:
            return
        self._run(f"RE(mirror2_y({', '.join(args)}))")

    def _pitch_arguments(self, angle_edit, height_edit):
        """Parse one pitch row, or report why it cannot be parsed."""
        angle = angle_edit.text().strip()
        height = height_edit.text().strip()
        if not angle and not height:
            self._mirror_status.setText("Type an angle, a height, or both.")
            return None
        args = []
        for keyword, text in (("angle", angle), ("y_avg", height)):
            if not text:
                continue
            try:
                args.append(f"{keyword}={float(text):g}")
            except ValueError:
                self._mirror_status.setText(f"{keyword} must be a number.")
                return None
        return args

    def _run(self, command, shutter=False):
        """Run a command in the console, if the kernel is free to take it."""
        status = self._shutter_status if shutter else self._mirror_status
        if not getattr(self, "_kernel_idle", False):
            status.setText(
                "The kernel is busy — this waits until the scan ends. "
                "Ctrl-C in the console frees it sooner."
            )
            return
        if self.console_execute is None:
            status.setText("Could not reach the console.")
            return
        self.run_in_console(command)
        status.setText(command)

    def on_kernel_state(self, state):
        """Track whether the kernel is idle, to gate the move buttons."""
        self._kernel_idle = state == "idle"
        self._undulator_apply.setEnabled(self._kernel_idle)
        self._undulator_apply.setToolTip(
            "" if self._kernel_idle else "Waiting for the kernel to go idle."
        )

    # -- kernel poll: PV names and the calc expression ---------------------

    def on_kernel_values(self, values):
        """Learn the PV names and the calc expression from the kernel."""
        mirrors = values.get(MIRROR_KEY)
        if isinstance(mirrors, dict):
            self._show_mirrors(mirrors)
        undulator = values.get(UNDULATOR_KEY)
        if isinstance(undulator, dict):
            self._show_undulator(undulator)

        state = values.get(BEAM_KEY)
        if not isinstance(state, dict):
            return
        if state.get("available") is False:
            self._status.setText(
                str(state.get("error") or "Beam control is not available.")
            )
            self._set_enabled(False)
            return
        pvs = state.get("pvs")
        if isinstance(pvs, dict):
            self._pvs = {k: v for k, v in pvs.items() if isinstance(v, str)}
        shutter = state.get("shutter") or {}
        shutter_pvs = shutter.get("pvs") if isinstance(shutter, dict) else None
        if isinstance(shutter_pvs, dict):
            self._shutter_pvs = {
                k: v for k, v in shutter_pvs.items() if isinstance(v, str)
            }
            self._refresh_shutter()
        calc = state.get("calc")
        if isinstance(calc, str) and calc != self._calc:
            self._calc = calc
            # Shown rather than interpreted: what else the feedback depends on
            # belongs to the beamline's record, not to this tab.
            self._calc_label.setText(
                f"Feedback runs when {calc} — the flag is A; B, C and D are "
                f"the beamline's own conditions."
            )
        self._set_enabled(bool(self._pvs))
        self._refresh()

    # -- channel access: the live values and the writes --------------------

    def _refresh(self):
        """Re-read the indicators straight from the IOC."""
        if not self._pvs:
            return
        flag = self._read("feedback")
        active = self._read("feedback_active")
        self._set_light(self._flag_label, flag, "ON", "OFF")
        self._set_light(self._active_label, active, "running", "not running")

        if flag is None:
            self._status.setText("Cannot read the feedback flag.")
        elif bool(round(flag)) and active is not None and not round(active):
            # The common confusion: asked for, but a condition is unmet.
            self._status.setText(
                "Feedback is requested but not running — one of the other "
                "conditions in the calc is not met."
            )
        else:
            self._status.setText("")

    def _read(self, key):
        pv = self._pv(self._pvs.get(key))
        if pv is None:
            return None
        try:
            value = pv.get(timeout=0.2)
        except Exception:  # noqa: BLE001 - a dead PV must not kill the timer
            return None
        return None if value is None else float(value)

    def _set(self, on):
        """Write the flag.  Puts the value and reports; nothing is checked."""
        pv = self._pv(self._pvs.get("feedback"))
        if pv is None:
            self._status.setText("Cannot reach the feedback PV.")
            return
        try:
            pv.put(1 if on else 0)
        except Exception as exc:  # noqa: BLE001 - report, never raise into Qt
            logger.exception("Could not write the feedback flag.")
            self._status.setText(f"Could not write the flag: {exc}")
            return
        logger.info(
            "Beam position feedback %s from the GUI (%s <- %d).",
            "ON" if on else "OFF",
            pv.pvname,
            1 if on else 0,
        )
        self._status.setText(f"Feedback flag set to {1 if on else 0}.")
        self._refresh()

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

    def _set_enabled(self, enabled):
        self._on_button.setEnabled(enabled)
        self._off_button.setEnabled(enabled)

    @staticmethod
    def _set_light(label, value, on_text, off_text, invert=False):
        """Colour one indicator from a raw PV reading.

        *invert* is for a signal whose 1 is the bad state -- the shutter's
        closed light -- so green stays "good" on every indicator here.
        """
        if value is None:
            label.setText("● unknown")
            label.setStyleSheet("color: #888888;")
            return
        high = bool(round(value))
        good = not high if invert else high
        label.setText(f"● {on_text if high else off_text}")
        label.setStyleSheet(
            "color: #008800; font-weight: bold;" if good else "color: #cc0000;"
        )
