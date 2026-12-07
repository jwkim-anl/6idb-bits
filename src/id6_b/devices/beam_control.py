"""Beam-conditioning controls: the things you switch rather than scan.

Today that is the beam-position feedback flag.  The device is deliberately a
container with room to grow -- the double-bounce mirror and whatever follows
belong here as further components, and the GUI's Beam control tab is laid out
the same way, one group per thing.

The feedback flag is ``6idb1:userCalc1.A``: 1 asks for feedback, 0 turns it
off.  That record is the beamline's "Feedback Calc", and its **output** is not
the same question as its A field::

    6idb1:userCalc1.DESC  = "Feedback Calc"
    6idb1:userCalc1.CALC  = "(A=1 && B=0 && C=0 && D>30)"

So A is what you *ask* for and the record's value is whether feedback is
actually running, which also depends on B, C and D -- conditions owned by the
beamline, not by this package.  Both are exposed, because "I turned it on and
nothing happened" is otherwise a mystery: the answer is usually that one of
the other three is not satisfied.

Console use::

    feedback_on()        # 6idb1:userCalc1.A <- 1
    feedback_off()       # 6idb1:userCalc1.A <- 0
    feedback_is_on()     # True / False / None when the PV cannot be read

These put the value and return.  No RunEngine, no readback check, no approval
-- a flag that decides whether a feedback loop runs is not a motion, and
making it one would mean it could not be flipped while a scan was running,
which is exactly when it is wanted.
"""

from logging import getLogger

from ophyd import Component
from ophyd import Device
from ophyd import EpicsSignal
from ophyd import EpicsSignalRO

logger = getLogger(__name__)

#: Name of the beam-control device in the ``oregistry``.
DEVICE_NAME = "beam_control"


class BeamControl(Device):
    """Beam-conditioning flags for 6-ID-B.

    Add future controls (the double-bounce mirror, and so on) as further
    components here, and give each one a group in
    ``gui/tabs/beam.py``.
    """

    #: The flag itself: 1 asks for feedback, 0 turns it off.
    feedback = Component(EpicsSignal, "userCalc1.A", kind="normal")

    #: The Feedback Calc record's output -- whether feedback is actually
    #: running, which needs more than the flag.  Read-only on purpose: this
    #: is a result, and writing it would be overwritten on the next scan of
    #: the record.
    feedback_active = Component(EpicsSignalRO, "userCalc1", kind="normal")

    #: The expression behind that output, so the tab can show what else the
    #: feedback depends on rather than this module guessing.
    feedback_calc = Component(EpicsSignalRO, "userCalc1.CALC", kind="config")

    #: Values for :attr:`feedback`.
    ON = 1
    OFF = 0

    def feedback_on(self):
        """Ask for beam-position feedback.  Puts and returns."""
        self.feedback.put(self.ON)

    def feedback_off(self):
        """Turn beam-position feedback off.  Puts and returns."""
        self.feedback.put(self.OFF)

    @property
    def feedback_is_on(self):
        """True when the flag is set, None when the PV cannot be read.

        None rather than False: not knowing is not the same as knowing it is
        off, and a caption saying "off" when the IOC is down would be a lie
        about the state of the beamline.
        """
        try:
            value = self.feedback.get()
        except Exception:  # noqa: BLE001 - a dead PV must not raise here
            return None
        if value is None:
            return None
        return bool(round(float(value)))


def _beam_control(device=None):
    """Return the beam-control device, or raise saying why not."""
    if device is not None:
        return device
    # Resolved lazily: this module can be imported before make_devices() has
    # run, and a from-import would freeze an empty registry.
    from apsbits.core.instrument_init import oregistry

    found = oregistry.find(DEVICE_NAME, allow_none=True)
    if found is None:
        raise RuntimeError(
            f"No {DEVICE_NAME!r} device in the oregistry. It is created by "
            "make_devices() from configs/devices.yml at startup."
        )
    return found


def feedback_on(device=None):
    """Turn beam-position feedback on.  Writes the PV and returns."""
    control = _beam_control(device)
    control.feedback_on()
    print(f"Beam position feedback ON ({control.feedback.pvname} <- 1).")


def feedback_off(device=None):
    """Turn beam-position feedback off.  Writes the PV and returns."""
    control = _beam_control(device)
    control.feedback_off()
    print(f"Beam position feedback OFF ({control.feedback.pvname} <- 0).")


def feedback_is_on(device=None):
    """True when the feedback flag is set, None when it cannot be read."""
    return _beam_control(device).feedback_is_on
