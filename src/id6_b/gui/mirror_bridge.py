"""Kernel-side helpers for the Beam control tab's double-mirror group.

``MIRROR_HELPERS_CODE`` is installed in the session by
:meth:`~id6_b.gui.kernel.KernelSession.bootstrap`, next to the beam-control
helper string.  Everything routes through :mod:`id6_b.plans.mirrors`, so the
tab and the console share one strip table, one tracking formula and one saved
file.

As in ``beam_bridge.py``, the state carries the **readback PV names** out to
the GUI process, which reads them itself over Channel Access so the positions
keep updating while the kernel is busy.  The *moves*, by contrast, go back
through the console as ``RE(mirror_strip(...))`` / ``RE(mirror_y(...))``: a
mirror is a motor, and motion belongs on the session RunEngine where it is
logged, interruptible and visible in the history -- the rule the HKL tab's
Move button follows.
"""

MIRROR_HELPERS_CODE = '''
def _gui_mirror_module():
    """Return the mirrors module, or None if it is not installed."""
    try:
        from id6_b.plans import mirrors

        return mirrors
    except Exception:
        return None


def _gui_mirror_axis_info(settings, mirror, axis):
    """Position and readback PV of one mirror axis."""
    obj = settings.axis(mirror, axis)
    if obj is None:
        return {"position": None, "pv": None}
    position = None
    try:
        position = float(obj.position)
    except Exception:
        position = None
    # PVPositioner calls it `readback`; an EpicsMotor calls it
    # `user_readback`.  The bender is a motor, the mirror axes are not.
    pv = None
    for attr in ("readback", "user_readback"):
        try:
            pv = getattr(obj, attr).pvname
            break
        except Exception:
            continue
    low = high = None
    try:
        limits = obj.limits
        if limits and limits[0] != limits[1]:
            low, high = float(limits[0]), float(limits[1])
    except Exception:
        low = high = None
    return {"position": position, "pv": pv, "low": low, "high": high}


def _gui_mirror_bender():
    """The mirror1 bender (``mirr1.bender``), or None when it is absent."""
    from apsbits.core.instrument_init import oregistry

    device = oregistry.find("mirr1", allow_none=True)
    if device is None:
        return None

    class _Holder:
        @staticmethod
        def axis(_mirror, name):
            return getattr(device, name, None)

    info = _gui_mirror_axis_info(_Holder(), "mirr1", "bender")
    return None if info["pv"] is None and info["position"] is None else info


def _gui_mirror_state():
    """Report the mirror pair: strips, positions, tracking, PV names."""
    module = _gui_mirror_module()
    if module is None:
        return {
            "available": False,
            "error": "Could not import id6_b.plans.mirrors.",
        }

    settings = module.double_mirror
    mirrors = {}
    for name in ("mirror1", "mirror2"):
        mirrors[name] = {
            "strips": [
                [strip, float(settings.strip_position(name, strip))]
                for strip in settings.strip_names(name)
            ],
            "current_strip": settings.current_strip(name),
            "x_avg": _gui_mirror_axis_info(settings, name, "x_avg"),
            "y_avg": _gui_mirror_axis_info(settings, name, "y_avg"),
            "y_angle": _gui_mirror_axis_info(settings, name, "y_angle"),
        }

    angle, height = settings.tracked()
    return {
        "available": True,
        "bender": _gui_mirror_bender(),
        "tracking": bool(settings.tracking),
        "offset": float(settings.offset),
        "distance": float(settings.distance),
        "tolerance": float(settings.tolerance),
        "target": {"y_angle": angle, "y_avg": height},
        "mirrors": mirrors,
    }


def _gui_mirror_set(values):
    """Apply tracking, offset and edited strip positions.

    *values* may carry ``tracking``, ``offset`` and ``strips`` -- the last a
    mapping of mirror name to {strip name: position}.  Anything left out
    keeps what it has.  Every rule is the plans module's, so the GUI and the
    console cannot disagree; the strip edits are saved to disk by it too.
    """
    module = _gui_mirror_module()
    if module is None:
        return {"error": "Could not import id6_b.plans.mirrors."}
    if not isinstance(values, dict):
        return {"error": "Cannot apply settings: expected a JSON object."}

    settings = module.double_mirror
    strips = values.get("strips") or {}
    if not isinstance(strips, dict):
        return {"error": "Cannot apply settings: strips must be an object."}

    # Validate every number before writing any of them, so a typo in the
    # third box does not leave the first two applied.
    edits = []
    for mirror, table in strips.items():
        if not isinstance(table, dict):
            return {"error": "Cannot apply settings: %s must be an object."
                    % (mirror,)}
        for strip, position in table.items():
            try:
                edits.append((mirror, strip, float(position)))
            except (TypeError, ValueError):
                return {"error": "Cannot apply settings: %s %s must be a "
                        "number, got %r." % (mirror, strip, position)}

    kwargs = {}
    if values.get("offset") is not None:
        try:
            kwargs["offset"] = float(values["offset"])
        except (TypeError, ValueError):
            return {"error": "Cannot apply settings: offset must be a number, "
                    "got %r." % (values["offset"],)}
    if values.get("tracking") is not None:
        kwargs["tracking"] = bool(values["tracking"])

    try:
        for mirror, strip, position in edits:
            settings.set_strip_position(mirror, strip, position)
        if kwargs:
            module.double_mirror_setup(**kwargs)
    except ValueError as exc:
        return {"error": "Cannot apply settings: %s" % (exc,)}
    except Exception as exc:
        return {"error": "Cannot apply settings: %s: %s" % (type(exc).__name__, exc)}

    return _gui_mirror_state()
# -- the MCP dispatcher's calling convention ----------------------------


def _gui_mcp_mirror_state(device):
    """MCP: report strips, positions, tracking and the bender."""
    return _gui_mirror_state()


def _gui_mcp_mirror_set(device, values):
    """MCP: set tracking, the height offset and strip positions."""
    return _gui_mirror_set(values)
'''
