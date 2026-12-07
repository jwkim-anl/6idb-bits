"""Kernel-side helpers for the shutter hold.

``SHUTTER_HELPERS_CODE`` is installed in the session by
:meth:`~id6_b.gui.kernel.KernelSession.bootstrap`, next to the PVA and
attenuation helper strings, and backs the Scan tab's *Shutters* group.

Its own module for the reason ``pva_bridge.py`` is one: one feature's kernel
code, with its own validation surface.  Everything goes through
:func:`~id6_b.suspenders.shutter_suspenders.shutter_suspend_setup`, so the
rules are the ones the console is held to and there is no second copy here.

**The state carries the two PV names out to the GUI process** (``pvs``), the
trick ``gui/hkl_bridge.py``'s ``real_pvs`` uses.  That is what lets the Scan
tab read the shutters directly over Channel Access instead of through this
helper -- and it has to, because the moment those readings matter most is
while a scan is *held*, when the kernel is busy and ``user_expressions`` stop
being evaluated altogether.  This helper answers the settings half; the PV
names are the handoff to the half it cannot answer.
"""

SHUTTER_HELPERS_CODE = '''
def _gui_shutter_module():
    """Return the shutter suspender module, or None if it is not installed."""
    try:
        from id6_b.suspenders import shutter_suspenders

        return shutter_suspenders
    except Exception:
        return None


def _gui_shutter_readback(device):
    """The two shutter PVs as they read now, plus their names.

    Each read is guarded separately and reported as None on failure: a shutter
    IOC that is down must leave the rest of the Scan tab working, and "not
    known to be open" is not the same as "open".
    """
    values = {
        "a_closed": None,
        "b_closed": None,
        "pvs": {"a_closed": None, "b_closed": None},
    }
    if device is None:
        return values
    for attr in ("a_closed", "b_closed"):
        try:
            signal = getattr(device, attr)
        except Exception:
            continue
        try:
            values[attr] = signal.get()
        except Exception:
            values[attr] = None
        try:
            values["pvs"][attr] = signal.pvname
        except Exception:
            values["pvs"][attr] = None
    return values


def _gui_shutter_state():
    """Report the shutter hold settings and the live shutter readings."""
    module = _gui_shutter_module()
    if module is None:
        return {
            "available": False,
            "error": "Could not import id6_b.suspenders.shutter_suspenders.",
        }

    hold = module.shutter_suspend
    device = hold.device

    closed = None
    if device is not None:
        try:
            closed = device.closed_stations()
        except Exception:
            closed = None

    state = {
        "available": True,
        "enabled": bool(hold.enabled),
        "installed": bool(hold.installed),
        "ready": bool(hold.ready),
        "settle": float(hold.settle),
        "device": hold.device_name,
        "device_found": device is not None,
        "closed": closed,
    }
    state.update(_gui_shutter_readback(device))
    return state


def _gui_shutter_set(values):
    """Apply shutter hold settings.

    *values* maps setting name to value; anything left out keeps its current
    value.  Returns the new state, or a dict with ``error`` explaining the
    refusal -- every rule is checked by ``shutter_suspend_setup`` itself.
    """
    module = _gui_shutter_module()
    if module is None:
        return {
            "error": "Could not import id6_b.suspenders.shutter_suspenders."
        }
    if not isinstance(values, dict):
        return {"error": "Cannot apply settings: expected a JSON object."}

    known = {"enabled", "settle", "device"}
    unexpected = sorted(set(values) - known)
    if unexpected:
        return {
            "error": "Unknown setting(s): %s. Accepts: %s."
            % (", ".join(unexpected), ", ".join(sorted(known)))
        }

    kwargs = {}

    if "settle" in values and values["settle"] is not None:
        try:
            settle = float(values["settle"])
        except (TypeError, ValueError):
            return {
                "error": "Cannot apply settings: the settle time must be a "
                "number of seconds, got %r." % (values["settle"],)
            }
        if settle < 0:
            return {
                "error": "Cannot apply settings: the settle time cannot be "
                "negative, got %r." % (settle,)
            }
        kwargs["settle"] = settle

    if "device" in values and values["device"]:
        kwargs["device"] = str(values["device"])

    enabled = values.get("enabled")
    if enabled is None:
        enabled = module.shutter_suspend.enabled

    try:
        module.shutter_suspend_setup(enabled=bool(enabled), **kwargs)
    except ValueError as exc:
        return {"error": "Cannot apply settings: %s" % (exc,)}
    except Exception as exc:
        return {
            "error": "Cannot apply settings: %s: %s" % (type(exc).__name__, exc)
        }

    return _gui_shutter_state()
# -- the MCP dispatcher's calling convention ----------------------------


def _gui_mcp_hold_state(device):
    """MCP: report the shutter-hold settings and the shutter readings."""
    return _gui_shutter_state()


def _gui_mcp_hold_set(device, values):
    """MCP: arm, bypass or retime the shutter hold."""
    return _gui_shutter_set(values)
'''
