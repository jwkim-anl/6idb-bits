"""Polarization analyzer: thp, tha, ttha, and an energy that follows the beam.

Three motors on ``6idb1:``::

    thp   m22   rotates the whole analyzer stage about the beam -- this is
                what selects the polarization channel (sigma or pi)
    tha   m21   analyzer crystal theta
    ttha  m23   analyzer detector two-theta

``tha`` and ``ttha`` are the real axes of a pseudo axis ``energy`` (keV): for
a crystal of d-spacing *d* (angstroms) the Bragg condition is

    lambda = 12.39842 / E       tha = asin(lambda / 2d)       ttha = 2 * tha

so moving ``analy.energy`` drives both angles together.  ``thp`` is not part
of that calculation; it is an ordinary motor alongside them.

**Tracking.**  The device is labelled ``"track_energy"``, which is how
``devices/energy_device.py`` finds it: whenever the beamline ``energy`` is
set -- ``mv(energy, 7.1)`` or ``ascan(energy, ...)`` -- every trackable device
whose ``tracking`` flag is on is sent to the same energy in the same move.
The flag is **off at every session start**, so the analyzer never moves with
the energy until someone asks for it.  Note that moving ``mono.energy``
directly bypasses ``energy`` and so tracks nothing; that is true of the
undulator too.

Console use::

    analyzer_setup(d_spacing=1.9202, crystal="Cu 220")   # set the crystal
    analyzer_setup(tracking=True)                        # follow the energy
    analyzer_setup(tracking=False)
    analyzer_calc()            # angles for the present beamline energy
    analyzer_calc(8.0)         # ...or any energy
    analy                      # in a scan's baseline: thp, tha, ttha, energy

The motors' user coordinates are taken to *be* the Bragg angles.  If they are
not, calibrate the motors (``set_current_position``) rather than adding an
offset here, so ``tha`` reads the same thing everywhere.
"""

from logging import getLogger
from math import asin
from math import degrees
from math import isfinite
from math import radians
from math import sin

from apsbits.core.instrument_init import oregistry
from ophyd import Component
from ophyd import EpicsMotor
from ophyd import EpicsSignalRO
from ophyd import PseudoPositioner
from ophyd import PseudoSingle
from ophyd import Signal
from ophyd.pseudopos import pseudo_position_argument
from ophyd.pseudopos import real_position_argument

logger = getLogger(__name__)

HC_KEV_ANGSTROM = 12.398419843320026
"""h*c in keV*angstrom: lambda[A] = HC_KEV_ANGSTROM / E[keV]."""

DEVICE_NAME = "analy"


def bragg_theta(energy, d_spacing):
    """Bragg angle (degrees) for *energy* (keV) on a crystal of *d_spacing* (A).

    Raises ``ValueError`` when the reflection cannot be reached: an unset
    d-spacing, a non-positive energy, or lambda > 2d.
    """
    if not d_spacing or d_spacing <= 0:
        raise ValueError(
            "The analyzer d-spacing is not set.  Use "
            "analyzer_setup(d_spacing=...) first."
        )
    if energy <= 0:
        raise ValueError(f"Energy must be positive, got {energy} keV.")
    ratio = HC_KEV_ANGSTROM / energy / (2 * d_spacing)
    if ratio > 1:
        e_min = HC_KEV_ANGSTROM / (2 * d_spacing)
        raise ValueError(
            f"{energy} keV is below the {e_min:.4f} keV minimum of an analyzer "
            f"with d = {d_spacing} A (lambda > 2d)."
        )
    return degrees(asin(ratio))


class AnalyzerMotor(EpicsMotor):
    """``EpicsMotor`` plus the dial readback, which ``analyzer_calibrate``
    reports so a record with a frozen offset (``FOFF``) is visible."""

    dial_readback = Component(EpicsSignalRO, ".DRBV", kind="omitted")


class PolarizationAnalyzer(PseudoPositioner):
    """Polarization analyzer with a pseudo ``energy`` axis over tha/ttha.

    Parameters
    ----------
    d_spacing : float, optional
        Analyzer crystal d-spacing in angstroms.  ``None`` (the default) means
        not set, and ``energy`` refuses to move until it is.
    crystal : str, optional
        A label for the crystal and reflection, recorded with every run.
    """

    energy = Component(PseudoSingle, limits=(0.1, 100), egu="keV")

    tha = Component(AnalyzerMotor, "m21", labels=("motor",))
    ttha = Component(AnalyzerMotor, "m23", labels=("motor",))
    thp = Component(EpicsMotor, "m22", labels=("motor",))

    d_spacing = Component(Signal, value=0.0, kind="config")
    crystal = Component(Signal, value="", kind="config")
    # Read by EnergySignal; off at construction, so a session never starts
    # with the analyzer following the energy.
    tracking = Component(Signal, value=False, kind="config")

    _real = ["tha", "ttha"]

    def __init__(self, *args, d_spacing=None, crystal="", **kwargs):
        """Create the device; *d_spacing* and *crystal* seed the soft signals."""
        super().__init__(*args, **kwargs)
        if d_spacing:
            self.d_spacing.put(float(d_spacing))
        if crystal:
            self.crystal.put(str(crystal))

    def move_single(self, pseudo, position, **kwargs):
        """Refuse to move the energy before a d-spacing is set."""
        # Raises with the reason before anything is sent to a motor.
        bragg_theta(position, self.d_spacing.get())
        return super().move_single(pseudo, position, **kwargs)

    @pseudo_position_argument
    def forward(self, pseudo_pos):
        """Energy (keV) -> tha, ttha (degrees)."""
        theta = bragg_theta(pseudo_pos.energy, self.d_spacing.get())
        return self.RealPosition(tha=theta, ttha=2 * theta)

    @real_position_argument
    def inverse(self, real_pos):
        """tha (degrees) -> energy (keV).

        Called on every motor update, so it returns NaN rather than raising
        when the energy is undefined (no d-spacing, or tha <= 0).
        """
        d = self.d_spacing.get()
        s = sin(radians(real_pos.tha))
        if not d or d <= 0 or s <= 0:
            return self.PseudoPosition(energy=float("nan"))
        return self.PseudoPosition(energy=HC_KEV_ANGSTROM / (2 * d * s))

    def angles(self, energy):
        """Return ``(tha, ttha)`` in degrees for *energy* (keV).  Nothing moves."""
        theta = bragg_theta(energy, self.d_spacing.get())
        return theta, 2 * theta

    def __repr__(self):
        """Settings and positions, for typing ``analy`` at the prompt."""
        d = self.d_spacing.get()
        lines = [
            f"Polarization analyzer '{self.name}'",
            f"  crystal    {self.crystal.get() or '(not named)'}",
            f"  d-spacing  {d:.5f} A" if d else "  d-spacing  NOT SET",
            f"  tracking   {'ON' if self.tracking.get() else 'off'}",
        ]
        for axis in ("thp", "tha", "ttha"):
            try:
                value = f"{getattr(self, axis).position:.4f}"
            except Exception:
                value = "?"
            lines.append(f"  {axis:<9}  {value}")
        try:
            e = self.energy.position
            lines.append(
                f"  energy     {e:.4f} keV" if isfinite(e) else "  energy     -"
            )
        except Exception:
            pass
        return "\n".join(lines)


def _analyzer(name=DEVICE_NAME):
    return oregistry.find(name=name)


def analyzer_setup(d_spacing=None, crystal=None, tracking=None, name=DEVICE_NAME):
    """Set the analyzer crystal and whether it follows the beamline energy.

    Anything left as ``None`` keeps its present value.  Nothing moves: turning
    tracking on only changes what the *next* energy move does.

    Examples::

        analyzer_setup(d_spacing=1.9202, crystal="Cu 220")
        analyzer_setup(tracking=True)
    """
    ana = _analyzer(name)
    if d_spacing is not None:
        d_spacing = float(d_spacing)
        if d_spacing <= 0:
            raise ValueError(f"d_spacing must be positive, got {d_spacing}.")
        ana.d_spacing.put(d_spacing)
    if crystal is not None:
        ana.crystal.put(str(crystal))
    if tracking is not None:
        tracking = bool(tracking)
        if tracking and not ana.d_spacing.get():
            raise ValueError(
                "Cannot track the energy before the d-spacing is set: "
                "analyzer_setup(d_spacing=..., tracking=True)."
            )
        ana.tracking.put(tracking)
    print(repr(ana))


def analyzer_calibrate(energy=None, confirm=True, name=DEVICE_NAME):
    """Redefine tha/ttha so they read the Bragg angles for *energy* (keV).

    Use it sitting on the analyzer peak: the motors do **not** move, their
    positions are relabelled (``EpicsMotor.set_current_position``, the motor
    record's Set mode).  *energy* defaults to the beamline energy.  The old
    and new offsets are printed together with the line that puts the old
    readings back -- there is no other undo.

    ``confirm=True`` asks first, in IPython and in the GUI console alike.
    Where nothing can answer a prompt (a script, a call sent by the GUI
    itself) it prints the numbers and applies nothing; pass
    ``confirm=False`` there once they look right.
    """
    ana = _analyzer(name)
    if energy is None:
        energy = oregistry.find(name="energy").get()
    tha, ttha = ana.angles(energy)
    motors = {"tha": (ana.tha, tha), "ttha": (ana.ttha, ttha)}

    print(f"Calibrate {ana.name} at {energy:.4f} keV (nothing moves):")
    before = {}
    for axis, (motor, target) in motors.items():
        before[axis] = (
            motor.position,
            motor.user_offset.get(),
            motor.dial_readback.get(),
        )
        print(
            f"  {axis:<5} reads {before[axis][0]:10.4f}  ->  {target:10.4f}"
            f"   (offset {before[axis][1]:.4f})"
        )

    if confirm:
        try:
            answer = input("Apply? [y/N]: ")
        except Exception:
            print(
                "Cannot ask here.  Check the numbers above, then run "
                f"analyzer_calibrate({energy!r}, confirm=False)."
            )
            return
        if answer.strip().lower() not in ("y", "yes"):
            print("Not applied.")
            return

    for motor, target in motors.values():
        motor.set_current_position(target)

    restore = []
    for axis, (motor, _target) in motors.items():
        position, offset, dial = before[axis]
        new_offset, new_dial = motor.user_offset.get(), motor.dial_readback.get()
        print(
            f"  {axis:<5} now {motor.position:10.4f}   offset "
            f"{offset:.4f} -> {new_offset:.4f}"
        )
        if abs(new_dial - dial) > 1e-6:
            # FOFF = Frozen: the record moved the dial, not the offset.
            print(f"        dial {dial:.4f} -> {new_dial:.4f} (offset frozen)")
        restore.append(f"{ana.name}.{axis}.set_current_position({position!r})")
    print("To undo:  " + "; ".join(restore))


def analyzer_calc(energy=None, name=DEVICE_NAME):
    """Print the analyzer angles for *energy* (keV), default the beamline's."""
    ana = _analyzer(name)
    if energy is None:
        energy = oregistry.find(name="energy").get()
    tha, ttha = ana.angles(energy)
    print(f"{energy:.4f} keV:  tha = {tha:.4f}   ttha = {ttha:.4f}")
    return tha, ttha
