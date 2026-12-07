"""
Shutters
"""

from time import sleep

from apstools.devices import ApsPssShutterWithStatus
from ophyd import Component
from ophyd import Device
from ophyd import EpicsSignal
from ophyd import EpicsSignalRO
from ophyd import FormattedComponent


class id6Shutter(ApsPssShutterWithStatus):
    """APS PSS shutter with optional auto-reopen logic on beam loss."""

    sleep_time = 5

    def _auto_shutter_subs(self, value, **kwargs):
        if value == 0:
            while True:
                if self.pss_state.get() == 0:
                    self.open_signal.set(1)
                    sleep(self.sleep_time)
                else:
                    break

    def start_auto_shutter(self):
        """
        Subscribe to pss_state so the shutter reopens automatically on beam
        loss.
        """
        self.pss_state.subscribe(self._auto_shutter_subs)

    def stop_auto_shutter(self):
        """
        Unsubscribe all pss_state callbacks to disable automatic reopening.
        """
        self.pss_state.unsubscribe_all()


class StationShutters(Device):
    """
    Read-only state of the A and B station shutters, and of the hutch search.

    Both PVs are ``DBF_ENUM`` with ``[0] OFF`` = open and ``[1] ON`` = closed,
    so the value is *already* the boolean the suspenders want: 1 means
    suspend.

    **Never read these as strings.**  ``get(as_string=True)`` returns
    ``"ON"``/``"OFF"``, and ``bool("OFF")`` is ``True`` -- the polarity would
    invert silently and a scan would hold whenever the beam was available.
    The components below stay numeric for that reason, and
    ``suspenders/shutter_suspenders.py`` hands the signals themselves to
    ``SuspendBoolHigh``, which does ``bool(value)``.

    The two ``*_searched`` signals are the same ``DBF_ENUM`` and carry the
    same trap, with the sense the other way up: ``[1] ON`` = **searched**, so
    1 is the good state there and 1 is the bad state on a closed light.  Read
    numerically for the same reason -- ``bool("OFF")`` is ``True``, and here
    that would report an unsearched hutch as ready for beam.

    Labelled ``"baseline"`` in ``devices.yml``, so every run records whether
    the shutters were open when it started and when it ended -- "was there
    beam?" is then a question the data file answers.

    Two components are writable: :attr:`open_button` and
    :attr:`close_button`, the momentary buttons that work the B-station
    shutter.  Both are ``kind="omitted"`` so they stay out of the baseline,
    and neither is meant to be poked by hand -- use
    :func:`~id6_b.plans.shutter_plans.open_b_shutter` and
    :func:`~id6_b.plans.shutter_plans.close_b_shutter`, which release the
    button even if interrupted and confirm the shutter actually moved.
    Nothing here operates the **A**-station shutter.
    """

    a_closed = Component(
        EpicsSignalRO,
        "STA_A_FES_CLSD_PL.VAL",
        kind="normal",
        auto_monitor=True,
    )
    b_closed = Component(
        EpicsSignalRO,
        "STA_B_SBS_CLSD_PL.VAL",
        kind="normal",
        auto_monitor=True,
    )

    # The search state lives under a *different* PSS prefix -- PA:06ID:, not
    # the PB:06ID: the closed lights are on -- so these are
    # FormattedComponents, which take the suffix as the whole PV name rather
    # than appending it to the device prefix.  `searched_prefix` is a
    # constructor argument so both prefixes are declared in devices.yml and
    # neither is buried here.  Same ENUM polarity as the closed lights, but
    # the *opposite* sense: [1] ON = searched, i.e. 1 is the good state.
    a_searched = FormattedComponent(
        EpicsSignalRO,
        "{self.searched_prefix}STA_A_SEARCHED_PL.VAL",
        kind="normal",
        auto_monitor=True,
    )
    b_searched = FormattedComponent(
        EpicsSignalRO,
        "{self.searched_prefix}STA_B_SEARCHED_PL.VAL",
        kind="normal",
        auto_monitor=True,
    )

    # The two buttons that work the B-station shutter.  They are on the
    # A-station IOC (6ida1:AcO6 and AcO5) rather than on either PSS prefix,
    # hence two more constructor arguments and FormattedComponents.
    #
    # Both are momentary `bo` records: 1 presses, 0 releases, and they *must*
    # be returned to 0 -- which is why the plans release them from a finalize
    # rather than trusting the line after the press to run.
    #
    # **Their enum labels describe the relay contact, not the shutter, and
    # the two relays are wired opposite ways round**, so at 1 the open button
    # reads "Closed" and the close button reads "Open" -- in both cases the
    # opposite word to what the button does.  Never infer the shutter state
    # from these; that is what a_closed/b_closed are for.
    #
    # The PSS is the interlock, not this: it will not open an unsearched
    # hutch whatever is written here.
    open_button = FormattedComponent(
        EpicsSignal,
        "{self.open_button_pv}",
        kind="omitted",
    )
    close_button = FormattedComponent(
        EpicsSignal,
        "{self.close_button_pv}",
        kind="omitted",
    )

    #: Values for :attr:`open_button`.
    PRESSED = 1
    RELEASED = 0

    #: Station name for each component, for human-readable status.
    STATION_NAMES = {"a_closed": "A", "b_closed": "B"}

    #: The search-state signal for each station.
    SEARCHED_ATTRS = {"A": "a_searched", "B": "b_searched"}

    def __init__(
        self,
        *args,
        searched_prefix="PA:06ID:",
        open_button_pv="6ida1:AcO6",
        close_button_pv="6ida1:AcO5",
        **kwargs,
    ):
        """Build the device.

        *searched_prefix* is the PSS search-light prefix; *open_button_pv*
        and *close_button_pv* are the whole PV names of the two B-station
        shutter buttons.
        """
        # Set before super(), which is what instantiates the components that
        # format these into their PV names.
        self.searched_prefix = searched_prefix
        self.open_button_pv = open_button_pv
        self.close_button_pv = close_button_pv
        super().__init__(*args, **kwargs)

    def searched_signal(self, station="B"):
        """Return the search-state signal for *station* ("A" or "B")."""
        try:
            attr = self.SEARCHED_ATTRS[str(station).strip().upper()]
        except KeyError:
            raise ValueError(
                f"No such station {station!r}. Use "
                f"{' or '.join(sorted(self.SEARCHED_ATTRS))}."
            ) from None
        return getattr(self, attr)

    def is_searched(self, station="B"):
        """True when *station* is searched, None when the PV cannot be read.

        None rather than False, because "not known to be searched" and
        "known not to be searched" are different answers and only one of
        them is a reason to keep waiting.
        """
        try:
            value = self.searched_signal(station).get()
        except Exception:  # noqa: BLE001 - a dead PV must not raise here
            return None
        if value is None:
            return None
        return bool(value)

    def is_closed(self, station="B"):
        """True when *station*'s shutter is closed, None when unreadable.

        The counterpart of :meth:`is_searched`, and None means the same
        thing: not knowing is not the same as knowing it is open.
        """
        try:
            attr = {"A": "a_closed", "B": "b_closed"}[str(station).strip().upper()]
        except KeyError:
            raise ValueError(f"No such station {station!r}. Use A or B.") from None
        try:
            value = getattr(self, attr).get()
        except Exception:  # noqa: BLE001 - a dead PV must not raise here
            return None
        if value is None:
            return None
        return bool(value)

    def closed_stations(self):
        """
        Return the names of the stations whose shutter is currently closed.

        A shutter whose PV cannot be read is reported as ``"A?"``/``"B?"``:
        not known to be open is not the same as known to be open, and the
        caller should be able to tell the two apart.
        """
        shut = []
        for attr, station in self.STATION_NAMES.items():
            try:
                value = getattr(self, attr).get()
            except Exception:  # noqa: BLE001 - a dead PV must not raise here
                shut.append(f"{station}?")
                continue
            if value is None:
                shut.append(f"{station}?")
            elif bool(value):
                shut.append(station)
        return shut

    @property
    def is_open(self):
        """True only when both shutters are known to be open."""
        return not self.closed_stations()
