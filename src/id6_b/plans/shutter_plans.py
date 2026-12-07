"""Open and close the B-station shutter, and wait on the hutch search state.

``wait_for_searched`` blocks until a station's PSS search light comes on.  It
is a plan rather than a plain function so Ctrl-C ends the wait, the wait shows
in the RunEngine's own timing, and it can be composed into a larger plan::

    RE(wait_for_searched("B"))          # come back when B is searched

    def start_up():                     # or as one interruptible sequence
        yield from wait_for_searched("B")
        yield from ascan(psic.eta, -1, 1, 51, 1.0)

``open_b_shutter`` does the whole sequence: wait for the search, press the
button, release it, and confirm the shutter actually moved::

    RE(open_b_shutter())                # waits as long as it takes
    RE(open_b_shutter(timeout=1800))    # ...or gives up after half an hour
    RE(close_b_shutter())               # and back again

**Opening is one momentary button**, ``6ida1:AcO6`` -- 1 presses, 0 releases.
Note the PSS status PVs are *not* the route: ``PA:06ID:STA_B_SBS_OPEN_PB``
and its neighbours are served read-only through ``s6pvgate`` and a write to
them is refused by Channel Access security.

**The PSS is the interlock, not this module.**  It will not open an
unsearched hutch whatever is written to the button.  The search check here
exists so the command *waits* rather than pressing a button that would do
nothing, and so the operator is told which of the two it is doing.

``close_b_shutter`` is the other button, ``6ida1:AcO5``.  It is **not** the
mirror image: there is no search check, because closing is allowed whatever
the hutch state and refusing to close a shutter over an unreadable status PV
would be the wrong way round.  Its failure message says so too -- if the
close cannot be confirmed, the advice is to close it from the hutch panel and
not to rely on the beam being off.
"""

__all__ = [
    "close_b_shutter",
    "close_b_shutter_plan",
    "open_b_shutter",
    "open_b_shutter_plan",
    "wait_for_searched",
]

from logging import getLogger
from time import monotonic

from bluesky.plan_stubs import mv as bps_mv
from bluesky.plan_stubs import sleep as bps_sleep
from bluesky.preprocessors import finalize_wrapper

# The write-without-waiting shim from auto_attenuation; see its docstring.
# The open button is a momentary `bo`: if the record self-resets, an
# ``EpicsSignal.set`` polling for readback == setpoint would never match, and
# its default write timeout is None -- "wait forever".
from ..utils import run_engine as _re_module
from .auto_attenuation import _WriteOnly

logger = getLogger(__name__)

#: Seconds between reads of the search light while waiting.
DEFAULT_POLL = 2.0

#: Seconds between "still waiting" notices, so a long wait says it is alive
#: without filling the console.
NOTICE_INTERVAL = 60.0

#: Seconds the open button is held down.
DEFAULT_PRESS = 1.0

#: Seconds to wait for the shutter's closed light to go out after the press.
DEFAULT_CONFIRM = 30.0


def _station_shutters(shutters=None):
    """Return the ``station_shutters`` device, or raise saying why not."""
    if shutters is not None:
        return shutters
    # Imported here, not at module scope: this module may be imported before
    # make_devices() has run, and a from-import would freeze an empty
    # registry -- the indirection utils/run_engine.py documents.
    from apsbits.core.instrument_init import oregistry as registry

    found = registry.find("station_shutters", allow_none=True)
    if found is None:
        raise RuntimeError(
            "No 'station_shutters' device in the oregistry, so the hutch "
            "search state cannot be read. It is created by make_devices() "
            "from configs/devices.yml at startup."
        )
    return found


def wait_for_searched(station="B", timeout=None, poll=DEFAULT_POLL, shutters=None):
    """Wait until *station*'s hutch search light is on.

    Returns immediately when the hutch is already searched.

    Parameters
    ----------
    station : str
        ``"A"`` or ``"B"``.
    timeout : float or None
        Seconds to wait before giving up.  ``None`` (the default) waits
        indefinitely -- a search can take as long as it takes, and Ctrl-C is
        the way out.
    poll : float
        Seconds between reads of the search light.
    shutters : Device, optional
        The ``StationShutters`` device.  Defaults to the one in the
        ``oregistry``.

    Raises
    ------
    TimeoutError
        If *timeout* expires while the hutch is still unsearched.
    """
    device = _station_shutters(shutters)
    name = str(station).strip().upper()
    # Resolve the station name before the first sleep, so a typo is refused
    # at once rather than after an hour of waiting on the wrong light.
    device.searched_signal(name)

    started = monotonic()
    announced = None
    unreadable = False

    while True:
        searched = device.is_searched(name)

        if searched:
            waited = monotonic() - started
            if announced is not None:
                logger.info("Station %s is searched (waited %.0f s).", name, waited)
                print(f"Station {name} is searched (waited {waited:.0f} s).")
            return True

        if searched is None and not unreadable:
            # Distinct from "not searched": the light cannot be read at all,
            # so waiting for it to come on may be waiting forever.  Said once
            # rather than every poll.
            unreadable = True
            logger.warning(
                "Cannot read the station %s search light (%s). Still "
                "waiting, but check the PSS IOC.",
                name,
                device.searched_signal(name).pvname,
            )
        elif searched is not None and unreadable:
            unreadable = False

        waited = monotonic() - started
        if timeout is not None and waited >= timeout:
            raise TimeoutError(
                f"Station {name} was still not searched after {waited:.0f} s."
            )

        if announced is None or waited - announced >= NOTICE_INTERVAL:
            announced = waited
            message = (
                f"Waiting for station {name} to be searched ({waited:.0f} s so far)…"
            )
            logger.info(message)
            print(message)

        # bps.sleep, not time.sleep: a plan message is interruptible and a
        # process sleep would block the Ctrl-C handler for the whole poll.
        yield from bps_sleep(poll)


def _press_button(device, button, press):
    """Press one momentary button, and release it whatever happens.

    The release is a ``finalize_wrapper`` rather than the line after the
    press: the buttons are momentary, and a Ctrl-C landing in the middle of
    the hold would otherwise leave one pressed with nothing to notice.
    """

    def _hold():
        yield from bps_mv(_WriteOnly(button), device.PRESSED)
        yield from bps_sleep(press)

    def _release():
        yield from bps_mv(_WriteOnly(button), device.RELEASED)

    return (yield from finalize_wrapper(_hold(), _release()))


def _wait_for_closed(device, want_closed, confirm, poll):
    """Wait for the B closed light to reach *want_closed*.  True if it did."""
    started = monotonic()
    while True:
        if device.is_closed("B") is want_closed:
            return True
        if monotonic() - started >= confirm:
            return False
        yield from bps_sleep(min(poll, 1.0))


def open_b_shutter_plan(
    timeout=None,
    press=DEFAULT_PRESS,
    confirm=DEFAULT_CONFIRM,
    poll=DEFAULT_POLL,
    shutters=None,
):
    """Open the B-station shutter, waiting first for the hutch search.

    Returns immediately when the shutter is already open.  Otherwise it waits
    for ``PA:06ID:STA_B_SEARCHED_PL`` to come on -- indefinitely by default,
    Ctrl-C being the way out -- then presses ``6ida1:AcO6`` for *press*
    seconds and waits up to *confirm* seconds for the closed light to go out.

    Parameters
    ----------
    timeout : float or None
        Seconds to wait for the hutch search before giving up.  ``None``
        waits indefinitely.
    press : float
        Seconds to hold the button down.
    confirm : float
        Seconds to wait for the shutter to report open after the press.
    poll : float
        Seconds between reads while waiting.
    shutters : Device, optional
        The ``StationShutters`` device; defaults to the one in the registry.

    Raises
    ------
    TimeoutError
        If the hutch is not searched within *timeout*, or the shutter does
        not report open within *confirm* of the press.
    """
    device = _station_shutters(shutters)

    if device.is_closed("B") is False:
        print("Station B shutter is already open.")
        return True

    yield from wait_for_searched("B", timeout=timeout, poll=poll, shutters=device)

    # Re-read rather than trusting the wait: minutes may have passed, and a
    # hutch can be dropped out of search again in that time.  The PSS would
    # ignore the press, so this only decides whether the operator is told
    # "not searched" or "did not open" -- but those send them to different
    # places.
    if device.is_searched("B") is not True:
        raise TimeoutError(
            "Station B stopped being searched before the button was pressed. "
            "Nothing was written."
        )

    print("Station B is searched. Opening the shutter…")
    yield from _press_button(device, device.open_button, press)

    opened = yield from _wait_for_closed(device, False, confirm, poll)
    if not opened:
        raise TimeoutError(
            f"Pressed the open button but station B still reports closed "
            f"{confirm:.0f} s later. The button was released. Check that the "
            f"A-station front-end shutter is open and that the PSS has no "
            f"fault."
        )

    print("Station B shutter is open.")
    return True


def close_b_shutter_plan(
    press=DEFAULT_PRESS,
    confirm=DEFAULT_CONFIRM,
    poll=DEFAULT_POLL,
    shutters=None,
):
    """Close the B-station shutter.

    Returns immediately when it is already closed.  Otherwise it presses
    ``6ida1:AcO5`` for *press* seconds and waits up to *confirm* seconds for
    the closed light to come on.

    There is no search check here, unlike :func:`open_b_shutter`: closing is
    allowed whatever the hutch state, and refusing to close a shutter because
    a status PV could not be read would be the wrong way round.

    Parameters
    ----------
    press : float
        Seconds to hold the button down.
    confirm : float
        Seconds to wait for the shutter to report closed after the press.
    poll : float
        Seconds between reads while waiting.
    shutters : Device, optional
        The ``StationShutters`` device; defaults to the one in the registry.

    Raises
    ------
    TimeoutError
        If the shutter does not report closed within *confirm* of the press.
    """
    device = _station_shutters(shutters)

    if device.is_closed("B") is True:
        print("Station B shutter is already closed.")
        return True

    print("Closing the station B shutter…")
    yield from _press_button(device, device.close_button, press)

    closed = yield from _wait_for_closed(device, True, confirm, poll)
    if not closed:
        raise TimeoutError(
            f"Pressed the close button but station B still reports open "
            f"{confirm:.0f} s later. The button was released. Close it from "
            f"the hutch panel and do not rely on the beam being off."
        )

    print("Station B shutter is closed.")
    return True


def _shutter_suspend():
    """Return the shutter-hold singleton, or None if it is not installed."""
    try:
        from ..suspenders.shutter_suspenders import shutter_suspend

        return shutter_suspend
    except Exception:  # noqa: BLE001 - the hold is optional
        logger.debug("No shutter suspender to bypass.", exc_info=True)
        return None


#: True when a shutter command turned an armed hold off and left it off
#: because B ended up closed.  It is the operator's standing intent, parked
#: until the shutter opens again -- without it, the hold that
#: ``close_b_shutter`` switches off could never come back on, since by then
#: ``shutter_suspend.enabled`` reads False and there is nothing left to say
#: it was ever wanted.
_hold_parked = False


def _run_unheld(plan, shutters=None):
    """Run *plan* on the RunEngine with the shutter hold lifted, then settle it.

    The hold and a shutter command are at odds three ways over, and all three
    have been measured against a real ``SuspendBoolHigh``:

    * ``RunEngine.__call__`` refuses to *start* a plan while any suspender is
      tripped -- it prints "At least one suspender has tripped. The plan will
      begin when all suspenders are ready" and waits.  With B closed the hold
      is tripped, so the one plan that would open it is the one plan that
      cannot start.
    * A close suspends *itself*: the moment the button takes effect the closed
      light comes on, the hold trips, and the plan is held in its own
      confirmation loop.
    * And putting the hold straight back afterwards **traps the next command**.
      The close returns fine; it is whatever is typed next that blocks, with
      that same message and no prompt.  That is the one that is hardest to
      connect to its cause, because the command that caused it looked as
      though it had worked.

    The first two are why the hold is lifted around the ``RE()`` call rather
    than from inside the plan -- the check happens before the plan's first
    message.  The third is why it is not simply put back: the hold goes back
    on only if B ends up **open**.  Closed, it stays off and says so, and
    :data:`_hold_parked` remembers that it is owed, so the next successful
    open re-arms it.

    A deliberately closed shutter is not a beam dump.  The hold exists to
    stop a scan recording points with no beam, and nobody is scanning through
    a shutter they just closed on purpose.
    """
    global _hold_parked

    run_engine = _re_module.RE
    if run_engine is None:
        raise RuntimeError(
            "The session RunEngine does not exist yet; run id6_b.startup first."
        )

    suspend = _shutter_suspend()
    if suspend is None:
        return run_engine(plan)

    # The standing intent: armed now, or armed before a close parked it.
    wanted = bool(suspend.enabled) or _hold_parked
    if suspend.enabled:
        suspend.enabled = False

    try:
        return run_engine(plan)
    finally:
        closed = None
        try:
            closed = _station_shutters(shutters).is_closed("B")
        except Exception:  # noqa: BLE001 - the hold decision must not raise here
            logger.debug("Could not read the B shutter state.", exc_info=True)

        if not wanted:
            _hold_parked = False
        elif closed is False:
            suspend.enabled = True
            _hold_parked = False
            if not run_engine.state.is_idle:
                # Ctrl-C leaves the RunEngine paused with the plan still on
                # its stack.  The hold is back on, so a resume may be held at
                # once -- better said out loud than found as a hang.
                logger.warning(
                    "The shutter hold is back on while the RunEngine is %s. "
                    "A resume will be held if a shutter closes again.",
                    run_engine.state,
                )
        else:
            # Closed, or not readable.  Arming now would block the next plan
            # before its first message, which is the trap this exists to
            # avoid; not knowing is not a good enough reason to set it.
            _hold_parked = True
            state = "closed" if closed else "in an unknown state"
            print(
                f"Shutter hold is OFF while station B is {state}. "
                "It re-arms by itself when you run open_b_shutter(); "
                "shutter_suspend.enabled = True forces it back on now "
                "(the next scan would then wait for the shutter)."
            )
            logger.warning("Shutter hold left off: station B is %s.", state)


def open_b_shutter(**kwargs):
    """Open the B-station shutter, waiting first for the hutch search.

    Call it directly -- ``open_b_shutter()``, **not**
    ``RE(open_b_shutter())``: it runs :func:`open_b_shutter_plan` on the
    session RunEngine itself, with the shutter hold lifted for the duration.
    See :func:`_run_unheld` for why that cannot be done from inside a plan.

    Takes the same keyword arguments as :func:`open_b_shutter_plan`.
    """
    return _run_unheld(open_b_shutter_plan(**kwargs), shutters=kwargs.get("shutters"))


def close_b_shutter(**kwargs):
    """Close the B-station shutter.

    Call it directly -- ``close_b_shutter()``, **not**
    ``RE(close_b_shutter())``.  Takes the same keyword arguments as
    :func:`close_b_shutter_plan`.
    """
    return _run_unheld(close_b_shutter_plan(**kwargs), shutters=kwargs.get("shutters"))
