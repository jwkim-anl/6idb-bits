"""Kernel-side helpers for the energy-tracking controls.

``TRACKING_HELPERS_CODE`` is installed in the session by
:meth:`~id6_b.gui.kernel.KernelSession.bootstrap`, next to the mirror helper
string.  Two tabs use it: the Beam control tab shows the undulator's
tracking, and the Detectors tab the polarization analyzer's.  They share one
module because both answer the same question -- does this device follow
``energy`` when it is moved or scanned? -- through the same mechanism, the
``"track_energy"`` label and a ``tracking`` flag read by
``devices/energy_device.py``.

The flags are soft ``Signal``s that live only in the kernel, so unlike the
feedback switch there is no PV for the GUI to read or write itself; every
change goes through here.  The analyzer routes through
``devices.pol_analyzer.analyzer_setup`` so the GUI and the console are held to
the same rules (no tracking before a d-spacing).
"""

TRACKING_HELPERS_CODE = '''
def _gui_tracking_read(signal):
    """Read one signal, or None if it cannot be read."""
    try:
        value = signal.get()
    except Exception:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _gui_undulators():
    """The undulators that can track the energy, as (name, device) pairs.

    Found through `energy.trackable_devices`, so a downstream undulator that
    is uncommented in aps_undulator.py appears here without an edit.
    """
    from apsbits.core.instrument_init import oregistry

    energy = oregistry.find("energy", allow_none=True)
    if energy is None:
        return []
    try:
        devices = energy.trackable_devices
    except Exception:
        return []
    return [(d.name, d) for d in devices if d.name.startswith("undulators")]


def _gui_undulator_state():
    """Report each undulator's tracking flag, offset and energy readback."""
    undulators = _gui_undulators()
    if not undulators:
        return {
            "available": False,
            "error": "No energy-tracking undulator in the oregistry.",
        }
    rows = []
    for name, dev in undulators:
        tracking = _gui_tracking_read(dev.tracking)
        rows.append({
            "name": name,
            "tracking": None if tracking is None else bool(tracking),
            "offset": _gui_tracking_read(dev.energy_offset),
            "energy": _gui_tracking_read(dev.energy.readback),
        })
    return {"available": True, "undulators": rows}


def _gui_undulator_set(values):
    """Set tracking and the energy offset, ``{name: {tracking, offset}}``."""
    known = dict(_gui_undulators())
    try:
        for name, settings in dict(values).items():
            dev = known.get(name)
            if dev is None:
                return {"error": "No undulator named %r." % (name,)}
            if "offset" in settings and str(settings["offset"]).strip() != "":
                try:
                    offset = float(settings["offset"])
                except ValueError:
                    return {"error": "The offset for %s must be a number." % name}
                dev.energy_offset.put(offset)
            if "tracking" in settings:
                # TrackingSignal refuses anything but a real bool.
                dev.tracking.put(bool(settings["tracking"]))
    except Exception as exc:
        return {"error": "Could not apply: %s: %s" % (type(exc).__name__, exc)}
    return _gui_undulator_state()


def _gui_analyzer_state():
    """Report the polarization analyzer's crystal, tracking and angles."""
    from apsbits.core.instrument_init import oregistry
    from id6_b.devices.pol_analyzer import DEVICE_NAME

    ana = oregistry.find(DEVICE_NAME, allow_none=True)
    if ana is None:
        return {
            "available": False,
            "error": "No %s device in the oregistry." % DEVICE_NAME,
        }
    d_spacing = _gui_tracking_read(ana.d_spacing)
    state = {
        "available": True,
        "tracking": bool(_gui_tracking_read(ana.tracking)),
        "d_spacing": d_spacing or None,
        "crystal": ana.crystal.get(),
        "thp": _gui_tracking_read(ana.thp.user_readback),
        "tha": _gui_tracking_read(ana.tha.user_readback),
        "ttha": _gui_tracking_read(ana.ttha.user_readback),
        "beam_energy": None,
        "target": None,
    }
    energy = oregistry.find("energy", allow_none=True)
    if energy is not None:
        state["beam_energy"] = _gui_tracking_read(energy)
    if d_spacing and state["beam_energy"]:
        try:
            state["target"] = list(ana.angles(state["beam_energy"]))
        except ValueError as exc:
            state["target_error"] = str(exc)
    return state


def _gui_analyzer_set(values):
    """Apply d-spacing, crystal and tracking through analyzer_setup."""
    from id6_b.devices.pol_analyzer import analyzer_setup

    kwargs = {}
    values = dict(values)
    d_spacing = str(values.get("d_spacing", "")).strip()
    if d_spacing:
        try:
            kwargs["d_spacing"] = float(d_spacing)
        except ValueError:
            return {"error": "The d-spacing must be a number, in angstroms."}
    if "crystal" in values:
        kwargs["crystal"] = str(values["crystal"]).strip()
    if "tracking" in values:
        kwargs["tracking"] = bool(values["tracking"])
    try:
        analyzer_setup(**kwargs)
    except Exception as exc:
        return {"error": str(exc)}
    return _gui_analyzer_state()
'''
