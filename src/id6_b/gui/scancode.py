"""Build a ``local_scans`` call from form values.

Shared by the Scan tab, which runs one scan now, and the Macro tab, which
writes one into a plan.  The rule worth keeping in one place is the argument
order, which differs between the plans and is silent when got wrong::

    ascan(motor, start, stop, ..., num_points, time)     # len % 3 == 2
    grid_scan(motor, start, stop, num, ..., time)        # len % 4 == 1

The fly plans (``plans/flyscan.py``) were given the same two layouts on
purpose, so they need no third rule: ``flyscan``/``flylup`` are a one-axis
``ascan`` whose last slot is the frame *period*, and ``flygrid``/
``flyrel_grid`` are a two-axis ``grid_scan`` -- step axis first, fly axis
second -- plus ``snake=True``.

Every numeric slot is a **string**.  The Scan tab formats its spin-box floats
before calling; the Macro tab passes its free-text fields straight through, so
a loop variable (``start`` = ``centre - 0.1``) survives into the generated code.
"""

#: Plan name → (takes axes, points are per-axis).  ``ascan``/``lup`` share one
#: point count across axes (a trajectory); the grid plans give each axis its
#: own (a mesh).
PLANS = {
    "count": (False, False),
    "ascan": (True, False),
    "lup": (True, False),
    "grid_scan": (True, True),
    "rel_grid_scan": (True, True),
    "flyscan": (True, False),
    "flylup": (True, False),
    "flygrid": (True, True),
    "flyrel_grid": (True, True),
}

#: Plans that fly the Lambda against an EPICS motor.  They take no
#: detectors=, no fixq= and no monitor counts; their last slot is a period.
FLY_PLANS = ("flyscan", "flylup", "flygrid", "flyrel_grid")

#: The fly plans whose *first* axis is stepped and second flown.
FLY_GRID_PLANS = ("flygrid", "flyrel_grid")

#: Fly plans whose start/stop are offsets from where the axes are now.
RELATIVE_PLANS = ("lup", "rel_grid_scan", "flylup", "flyrel_grid")


def is_fly(plan):
    """True for a plan from ``plans/flyscan.py``."""
    return plan in FLY_PLANS


def fly_axis_index(plan):
    """Which axis row of *plan* is flown (the other, if any, is stepped)."""
    return 1 if plan in FLY_GRID_PLANS else 0


#: ``ascan``/``lup`` hand their arguments to bluesky's ``scan()``, which takes
#: any number of motors, so a third axis is a real trajectory.  The grid plans
#: accept more dimensions too, but the Scan plot's live image is 2D
#: (``rows, columns = shape``), so a third grid axis would be silently
#: collapsed onto the first two -- worse than not offering it.
MAX_TRAJECTORY_AXES = 3
MAX_GRID_AXES = 2

#: Label for the checkbox that reveals each axis row after the first.
AXIS_ORDINALS = ("", "Second axis", "Third axis")


def plan_shape(plan):
    """Return ``(takes_axes, per_axis_points)`` for *plan*."""
    return PLANS.get(plan, (True, False))


def axis_limit(plan):
    """Return how many axis rows *plan* may be given in the GUI."""
    takes_axes, per_axis_points = plan_shape(plan)
    if not takes_axes:
        return 0
    if is_fly(plan):
        # One flown axis; a fly grid adds exactly one stepped axis.
        return 2 if per_axis_points else 1
    return MAX_GRID_AXES if per_axis_points else MAX_TRAJECTORY_AXES


def active_axes(plan, enabled):
    """Return how many axis rows are in play.

    *enabled* is the checked state of the boxes that add rows 2, 3, ...  Each
    extra row needs the one before it, so the count stops at the first
    unchecked box -- and at the plan's own ceiling.
    """
    limit = axis_limit(plan)
    if not limit:
        return 0
    if plan in FLY_GRID_PLANS:
        return 2  # a step axis and a fly axis, always both
    count = 1
    for index, checked in enumerate(enabled, start=1):
        if index >= limit or not checked:
            break
        count += 1
    return count


def format_number(value):
    """Format a float for generated code, without trailing noise."""
    value = round(float(value), 6)
    if value == int(value):
        return str(int(value))
    return repr(value)


def scan_arguments(plan, rows, shared_points, time_text):
    """Return ``(args, problem)`` -- the positional arguments, as strings.

    *rows* is a sequence of ``(axis, start, stop, points)`` string tuples; the
    ``points`` entry is ignored for the plans that share one point count.
    *problem* is a message when the form cannot make a valid call, in which
    case *args* is None.
    """
    takes_axes, per_axis_points = plan_shape(plan)
    time_text = str(time_text).strip()
    if not time_text:
        return None, "Give a period." if is_fly(plan) else "Give a time per point."
    if is_fly(plan):
        try:
            if float(time_text) <= 0:
                return None, "The period must be positive (no monitor counts)."
        except ValueError:
            pass  # a Macro-tab expression; the plan checks it at run time

    if not takes_axes:
        points = str(shared_points).strip()
        if not points:
            return None, "Give a number of readings."
        return [points, time_text], None

    if not rows:
        return None, "Choose an axis."

    args = []
    for axis, start, stop, points in rows:
        axis = str(axis).strip()
        start = str(start).strip()
        stop = str(stop).strip()
        if not axis:
            return None, "Choose an axis."
        if not start or not stop:
            return None, f"{axis}: give a start and a stop."
        if start == stop:
            return None, f"{axis}: start and stop are the same."
        args += [axis, start, stop]
        if per_axis_points:
            points = str(points).strip()
            if not points:
                return None, f"{axis}: give a number of points."
            args.append(points)

    axes = [str(row[0]).strip() for row in rows]
    if len(axes) != len(set(axes)):
        return None, "Each axis must be a different one."

    if is_fly(plan) and plan in FLY_GRID_PLANS and len(rows) != 2:
        return None, f"{plan} needs a step axis and a fly axis."

    if not per_axis_points:
        points = str(shared_points).strip()
        if not points:
            return None, "Give a number of points."
        args.append(points)
    args.append(time_text)
    return args, None


def format_scan_call(
    plan,
    rows,
    shared_points,
    time_text,
    fixq=False,
    detectors=None,
    snake=False,
    exposure=None,
):
    """Return ``(call_text, problem)`` for a bare ``plan(...)`` call.

    The caller decides what to do with it: the Scan tab wraps it in ``RE(...)``,
    the Macro tab prefixes ``yield from``.

    *detectors* is a list of device names, or None to leave the argument out.
    Omitting it matters -- passing an explicit list makes the plan skip
    ``_setup_detectors()``, which is where the negative-time validation lives.

    *snake* and *exposure* (a string, or None) apply to the fly plans only;
    *detectors* and *fixq* to everything else.
    """
    args, problem = scan_arguments(plan, rows, shared_points, time_text)
    if problem:
        return None, problem

    if is_fly(plan):
        keywords = []
        exposure = str(exposure or "").strip()
        if exposure:
            keywords.append(f"exposure={exposure}")
        if snake and plan in FLY_GRID_PLANS:
            keywords.append("snake=True")
        return f"{plan}({', '.join(args + keywords)})", None

    keywords = []
    if detectors:
        keywords.append(f"detectors=[{', '.join(detectors)}]")
    if fixq and plan_shape(plan)[0]:
        keywords.append("fixq=True")
    return f"{plan}({', '.join(args + keywords)})", None
