"""Hold a scan while either station shutter is closed.

A scan that keeps counting through a beam dump records points that are
indistinguishable from real data afterwards.  Bluesky's *suspenders* are the
cure: when a shutter closes the RunEngine **pauses the plan where it is** and
resumes it when the shutter reopens.  Nothing is lost and nothing is
restarted -- the scan simply holds.

One :class:`~bluesky.suspenders.SuspendBoolHigh` is installed per shutter, so
"hold until *both* are open" needs no extra logic: each suspender releases its
own hold, and the RunEngine resumes only once every hold is released.

Usage
-----
::

    shutter_suspend                       # armed?  settle?  which are shut?
    shutter_suspend.enabled = False       # bypass -- next scan runs regardless
    shutter_suspend.enabled = True        # arm again
    shutter_suspend_setup(settle=10)      # longer wait after the beam returns

``startup.py`` arms this at session start, so being unprotected is the
deliberate act.  The GUI's Scan tab drives the same switch.

Polarity
--------
Both PVs are ``DBF_ENUM`` with ``[0] OFF`` = open and ``[1] ON`` = **closed**,
and ``SuspendBoolHigh`` suspends on ``bool(value)``, so the raw reading is
already the right sense with no inversion anywhere.  This only holds while the
value stays numeric: ``get(as_string=True)`` would return ``"ON"``/``"OFF"``
and ``bool("OFF")`` is ``True``, which would hold every scan whenever the beam
was in fact available.  See
:class:`~id6_b.devices.shutters.StationShutters`.

The point in progress is re-taken
---------------------------------
A suspended plan rewinds to its last checkpoint, so the point that was being
counted when the shutter closed is **taken again** on resume and *both* land
in the run with the same ``seq_num`` -- a suspended 6-point ``count`` records
7 events.  Measured, not inferred.  This is the wanted behaviour (the suspect
point is the one taken as the beam went away), but anything downstream that
assumes one row per requested point has to cope with it.

Limitation
----------
**The bypass applies to the next scan, not to one already held.**  A held scan
owns the kernel's shell channel, so a command sent from the GUI queues behind
it.  To release a scan that is already holding: open the shutters, or press
Ctrl-C in the console -- the interrupt travels on the control channel and
works while the shell channel is blocked.
"""

__all__ = [
    "shutter_suspend",
    "shutter_suspend_setup",
]

from logging import getLogger

from apsbits.core.instrument_init import oregistry
from bluesky.suspenders import SuspendBoolHigh

from ..utils import run_engine as _re_module

logger = getLogger(__name__)

#: Seconds to wait after a shutter reopens before the plan resumes.  The beam
#: is not immediately stable on reopen, and 0 would resume into the transient.
DEFAULT_SETTLE = 5.0


class ShutterSuspend:
    """The shutter hold: its settings, and the suspenders it installed.

    Attributes
    ----------
    enabled : bool
        Master switch.  Setting it installs or removes the suspenders
        immediately, so ``shutter_suspend.enabled = False`` is the bypass.
    device_name : str
        Name of the :class:`~id6_b.devices.shutters.StationShutters` in
        ``oregistry``.
    settle : float
        Seconds between a shutter reopening and the plan resuming.  Changing
        it rebuilds the suspenders, since ``sleep`` is fixed at construction.
    """

    def __init__(self):
        self.device_name = "station_shutters"
        self._settle = DEFAULT_SETTLE
        self._suspenders = {}
        self._enabled = True

    # -- settings ------------------------------------------------------

    @property
    def enabled(self):
        """Master switch; assigning to it installs or removes at once."""
        return self._enabled

    @enabled.setter
    def enabled(self, value):
        self._enabled = bool(value)
        self._sync()

    @property
    def settle(self):
        """Seconds to wait after a shutter reopens before resuming."""
        return self._settle

    @settle.setter
    def settle(self, value):
        value = float(value)
        if value < 0:
            raise ValueError("settle cannot be negative.")
        if value == self._settle:
            return
        self._settle = value
        # ``sleep`` is baked in at construction, so a new value means new
        # suspenders.
        self._rebuild()

    @property
    def device(self):
        """The ``StationShutters`` device, or None when it was not created."""
        return oregistry.find(self.device_name, allow_none=True)

    @property
    def installed(self):
        """True when every suspender is currently installed on the RE."""
        run_engine = _re_module.RE
        if run_engine is None or not self._suspenders:
            return False
        current = run_engine.suspenders
        return all(susp in current for susp in self._suspenders.values())

    @property
    def ready(self):
        """True when scans are actually being held."""
        return bool(self._enabled) and self.installed

    # -- the suspenders themselves -------------------------------------

    def _build(self):
        """One ``SuspendBoolHigh`` per shutter, keyed by station name."""
        device = self.device
        if device is None:
            raise ValueError(
                f"No device named '{self.device_name}' in the registry. "
                "Is the StationShutters entry in devices.yml?"
            )
        built = {}
        for attr, station in device.STATION_NAMES.items():
            built[station] = SuspendBoolHigh(
                getattr(device, attr),
                sleep=self._settle,
                tripped_message=(
                    f"The {station}-station shutter is closed. The scan is "
                    "held until both shutters are open, then resumes after "
                    f"{self._settle:g} s. To run anyway: "
                    "shutter_suspend.enabled = False (applies to the next "
                    "scan) -- Ctrl-C aborts this one."
                ),
            )
        return built

    def _rebuild(self):
        """Discard the suspenders and, if armed, build and install new ones."""
        was_installed = bool(self._suspenders)
        self.remove()
        self._suspenders = {}
        if was_installed or self._enabled:
            self._sync()

    def _sync(self):
        """Reconcile what is installed with :attr:`enabled`."""
        try:
            if self._enabled:
                self.install()
            else:
                self.remove()
        except Exception:  # noqa: BLE001 - a switch must not raise at the prompt
            logger.exception("Could not apply the shutter hold setting.")

    def install(self):
        """Install the suspenders on the session RunEngine.

        ``RE`` is reached through the module rather than a from-import, so
        this sees the live RunEngine whenever it is called -- the indirection
        ``utils/run_engine.py`` documents.
        """
        run_engine = _re_module.RE
        if run_engine is None:
            raise RuntimeError(
                "The session RunEngine does not exist yet; run id6_b.startup first."
            )
        if not self._suspenders:
            self._suspenders = self._build()
        current = run_engine.suspenders
        for susp in self._suspenders.values():
            if susp not in current:
                # install_suspender(), not suspender.install(RE): it also adds
                # to RE._suspenders, so remove_suspender() can find it again.
                run_engine.install_suspender(susp)
        logger.info(
            "Shutter hold armed (%s stations, %g s settle).",
            "+".join(self._suspenders),
            self._settle,
        )

    def remove(self):
        """Take the suspenders off the RunEngine.

        ``SuspenderBase.remove()`` also sets the asyncio event, so this
        releases a hold that is currently in force -- provided the call can
        reach the kernel at all (see the module docstring).
        """
        run_engine = _re_module.RE
        for susp in self._suspenders.values():
            if run_engine is not None and susp in run_engine.suspenders:
                run_engine.remove_suspender(susp)
            else:
                susp.remove()
        if self._suspenders:
            logger.info("Shutter hold bypassed; scans run regardless.")

    # -- display -------------------------------------------------------

    def __repr__(self):
        state = "ARMED" if self.ready else "bypassed"
        lines = [f"\n-- Shutter hold ({state}) --"]
        lines.append(f"Device:    {self.device_name}")
        lines.append(f"Enabled:   {self._enabled}")
        lines.append(f"Installed: {self.installed}")
        lines.append(f"Settle:    {self._settle:g} s")
        device = self.device
        if device is None:
            lines.append("Shutters:  (device not created)")
        else:
            try:
                shut = device.closed_stations()
            except Exception:  # noqa: BLE001 - a repr must never raise
                lines.append("Shutters:  (could not be read)")
            else:
                if not shut:
                    lines.append("Shutters:  A and B open")
                else:
                    lines.append(f"Shutters:  closed -> {', '.join(shut)}")
                    if self.ready:
                        lines.append("  ! The next scan will hold until both are open.")
        return "\n".join(lines)

    def __str__(self):
        return self.__repr__()


shutter_suspend = ShutterSuspend()


def shutter_suspend_setup(enabled=True, settle=None, device=None):
    """Arm (or bypass) the shutter hold for subsequent scans.

    Parameters
    ----------
    enabled : bool, optional
        Hold scans while a shutter is closed (the default), or do not.
    settle : float, optional
        Seconds between a shutter reopening and the plan resuming.
    device : str, optional
        Registry name of the ``StationShutters`` device.

    An argument left out keeps its current setting.  Nothing is applied unless
    the whole call validates, so a refusal cannot leave half the new settings
    behind for the next call to trip over.
    """
    snapshot = dict(shutter_suspend.__dict__)
    try:
        if device is not None and device != shutter_suspend.device_name:
            shutter_suspend.device_name = device
            # The suspenders hold signals from the old device.
            shutter_suspend._rebuild()
        if settle is not None:
            shutter_suspend.settle = float(settle)

        if shutter_suspend.device is None:
            raise ValueError(
                f"No device named '{shutter_suspend.device_name}' in the "
                "registry. Is the StationShutters entry in devices.yml?"
            )

        shutter_suspend.enabled = bool(enabled)
        if bool(enabled) and not shutter_suspend.installed:
            raise RuntimeError("The suspenders could not be installed; see the log.")
    except Exception:
        shutter_suspend.__dict__.clear()
        shutter_suspend.__dict__.update(snapshot)
        # The rollback restored the settings; put the RunEngine back in step
        # with them, since the failed call may have installed or removed.
        shutter_suspend._rebuild()
        raise

    print(repr(shutter_suspend))
