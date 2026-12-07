"""Kernel-side helpers for the fly plans (``plans/flyscan.py``).

``FLY_HELPERS_CODE`` is installed in the session by
:meth:`~id6_b.gui.kernel.KernelSession.bootstrap`, next to the other helper
strings.  It serves **two** callers, the way ``atten_bridge.py`` does: the Scan
tab's fly-plan preview, and the MCP scan request, which needs the same
run-up and run-out positions for its soft-limit guard.

``_gui_fly_preview`` answers "what would this fly plan do?" without moving
anything: frames, lines, speed against ``.VBAS``/``.VELO``, and the positions
the fly motor actually travels to.  Those go **past both ends** of the range
(the run-up and run-out), which is why a guard that checked only start and
stop -- the step-scan rule -- would pass a fly scan the motor then refuses
half way.  Every number comes from ``flyscan_preview``, the plan module's own
function, so the preview and the plan cannot disagree.
"""

FLY_HELPERS_CODE = '''
_GUI_FLY_LINE_OVERHEAD = 2.0  # s per line: run-up, arm, first frame, stop


def _gui_fly_resolve(path):
    """The object a dotted axis path names, or None."""
    _root, _, _rest = str(path).partition(".")
    try:
        obj = oregistry.find(name=_root)
    except Exception:
        return None
    for _part in filter(None, _rest.split(".")):
        obj = getattr(obj, _part, None)
        if obj is None:
            return None
    return obj


def _gui_fly_origin(obj):
    """Where a relative fly plan would offset from (see local_scans)."""
    try:
        return float(obj.position)
    except Exception:
        return 0.0


def _gui_fly_preview(plan, rows, points=None, period=1.0, snake=False,
                     exposure=None):
    """Describe a fly plan from its form values, without moving anything.

    *rows* is ``[[path, start, stop, num], ...]`` -- one row for
    ``flyscan``/``flylup`` (*points* frames), two for ``flygrid``/
    ``flyrel_grid`` (step axis first).  Returns a dict; ``problem`` is None
    or the sentence the plan would refuse with.  ``moves`` lists every
    absolute position the plan travels to, for a guard to check.

    ``limits`` is what the fly motor's ``.VBAS``/``.VELO`` allow: the
    period range for these frames (``period_min``/``period_max``, a value
    for the Period box with no separate exposure; ``frame_min``/``frame_max``
    the frame times themselves) and the frame range for this period
    (``frames_min``/``frames_max``).  ``readout`` is the detector's dead
    time, so the tab can turn a frame time back into an exposure.
    """
    from id6_b.gui.scancode import FLY_GRID_PLANS
    from id6_b.gui.scancode import RELATIVE_PLANS
    from id6_b.plans.flyscan import flyscan_preview

    out = {"problem": None, "moves": []}
    try:
        rows = [list(r) for r in rows]
        grid = plan in FLY_GRID_PLANS
        if len(rows) != (2 if grid else 1):
            raise ValueError(
                "%s needs %s." % (plan, "a step axis and a fly axis" if grid else
                                  "one axis")
            )
        fly_path, f_start, f_stop = rows[-1][0], float(rows[-1][1]), float(rows[-1][2])
        frames = int(rows[-1][3] if grid else points)
        fly = _gui_fly_resolve(fly_path)
        if fly is None:
            raise ValueError("%s is not an axis in this session." % fly_path)
        relative = plan in RELATIVE_PLANS
        if relative:
            origin = _gui_fly_origin(fly)
            f_start, f_stop = origin + f_start, origin + f_stop
        info = flyscan_preview(
            fly,
            f_start,
            f_stop,
            frames,
            float(period),
            exposure=None if exposure in (None, "") else float(exposure),
        )
        out.update(
            fly_axis=fly_path,
            frames=frames,
            speed=info.get("scan_velocity"),
            egu=info.get("motor_egu") or "",
            velo=info.get("motor_velo"),
            vbas=info.get("motor_vbas"),
            frame_time=info.get("frame_time"),
            readout=info.get("readout"),
            limits=info.get("limits"),
            run_up=info.get("p_initial"),
            run_out=info.get("p_final"),
            start=f_start,
            stop=f_stop,
        )
        if info.get("p_initial") is not None:
            out["moves"] += [
                [fly_path, info["p_initial"]],
                [fly_path, info["p_final"]],
            ]
        lines = 1
        if grid:
            step_path = rows[0][0]
            step = _gui_fly_resolve(step_path)
            if step is None:
                raise ValueError("%s is not an axis in this session." % step_path)
            if step is fly:
                raise ValueError("The step axis and the fly axis must differ.")
            s_start, s_stop = float(rows[0][1]), float(rows[0][2])
            if relative:
                origin = _gui_fly_origin(step)
                s_start, s_stop = origin + s_start, origin + s_stop
            lines = int(rows[0][3])
            out["moves"] += [[step_path, s_start], [step_path, s_stop]]
            out.update(step_axis=step_path, step_start=s_start, step_stop=s_stop)
        out["lines"] = lines
        out["snake"] = bool(snake and grid)
        out["duration"] = lines * (
            (frames - 1) * float(info.get("frame_time") or period)
            + _GUI_FLY_LINE_OVERHEAD
        )
        if info.get("problem"):
            raise ValueError(info["problem"])
    except Exception as exc:
        out["problem"] = str(exc)
    return out
'''
