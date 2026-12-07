"""Kernel-side helpers for the Beam control tab.

``BEAM_HELPERS_CODE`` is installed in the session by
:meth:`~id6_b.gui.kernel.KernelSession.bootstrap`, next to the shutter and PVA
helper strings.  Its own module for the reason ``pva_bridge.py`` is one: one
feature's kernel code, with its own surface.

Everything routes through :mod:`id6_b.devices.beam_control`, so the tab and the
console are held to the same thing and there is no second copy of what the
flag means.

**The state carries the PV names out to the GUI process** (``pvs``), the
``real_pvs`` trick from ``hkl_bridge.py``.  The tab reads and writes those
itself over Channel Access rather than through this helper, because a feedback
switch that stops working while a scan is running -- when the kernel is busy
and ``user_expressions`` stop being evaluated -- is a switch that is missing
at the one moment it is wanted.  These helpers are what the tab uses to
*discover* the PVs, and what the console uses to act; see ``tabs/beam.py``.
"""

BEAM_HELPERS_CODE = '''
def _gui_beam_device():
    """Return the beam-control device, or None."""
    try:
        from apsbits.core.instrument_init import oregistry
        from id6_b.devices.beam_control import DEVICE_NAME

        return oregistry.find(DEVICE_NAME, allow_none=True)
    except Exception:
        return None


def _gui_beam_read(signal):
    """Read one signal, or None if it cannot be read."""
    try:
        return signal.get()
    except Exception:
        return None


def _gui_beam_shutter():
    """The B-station shutter PVs, for the tab's own Channel Access reads.

    Read off `station_shutters` rather than duplicated here, so the PV names
    keep one owner.  Both are reported even if only one can be resolved: a
    missing search light must not cost the closed light.
    """
    from apsbits.core.instrument_init import oregistry

    device = oregistry.find("station_shutters", allow_none=True)
    if device is None:
        return {"available": False}
    pvs = {}
    for key, attr in (("b_closed", "b_closed"), ("b_searched", "b_searched")):
        try:
            pvs[key] = getattr(device, attr).pvname
        except Exception:
            pvs[key] = None
    return {"available": True, "pvs": pvs}


def _gui_beam_state():
    """Report the beam-conditioning flags, and the PVs behind them."""
    device = _gui_beam_device()
    if device is None:
        return {
            "available": False,
            "error": (
                "No beam_control device in the oregistry. It is created by "
                "make_devices() from configs/devices.yml at startup."
            ),
        }

    flag = _gui_beam_read(device.feedback)
    active = _gui_beam_read(device.feedback_active)
    return {
        "available": True,
        "feedback": flag,
        "feedback_on": None if flag is None else bool(round(float(flag))),
        "feedback_active": None if active is None else bool(round(float(active))),
        "calc": _gui_beam_read(device.feedback_calc),
        # The tab reads and writes these itself over Channel Access, so that
        # it keeps working while the kernel is busy with a scan.
        "pvs": {
            "feedback": device.feedback.pvname,
            "feedback_active": device.feedback_active.pvname,
        },
        "shutter": _gui_beam_shutter(),
    }


def _gui_beam_set(on):
    """Turn beam-position feedback on or off.  Puts the value and returns."""
    device = _gui_beam_device()
    if device is None:
        return {"error": "No beam_control device in the oregistry."}
    try:
        if on:
            device.feedback_on()
        else:
            device.feedback_off()
    except Exception as exc:
        return {"error": "Could not set the feedback flag: %s: %s"
                % (type(exc).__name__, exc)}
    return _gui_beam_state()
# -- the MCP dispatcher's calling convention ----------------------------


def _gui_mcp_beam_state(device):
    """MCP: report the beam-position feedback flag and whether it is running."""
    return _gui_beam_state()


def _gui_mcp_beam_set(device, on):
    """MCP: turn beam-position feedback on or off."""
    return _gui_beam_set(bool(on))
'''
