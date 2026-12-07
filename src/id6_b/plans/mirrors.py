"""Double-bounce mirror: strip selection, and mirror2 tracking mirror1.

The two mirrors work as a pair.  Mirror1 is pitched by ``y_angle``
milliradians, which deflects the beam by **twice** that; mirror2 is pitched
the other way by the same amount to bring the beam back parallel, and has to
sit high enough to catch it::

    mirror2.y_angle = -mirror1.y_angle
    mirror2.y_avg   =  mirror1.y_avg + 2 * angle_mrad * DISTANCE / 1000 + offset

``DISTANCE`` is 1590 mm.  The factor of two is the beam deflection, not the
mirror pitch, and it was checked against the live machine rather than assumed:
at 2.6 mrad the mirrors sat 8.168 mm apart, where ``2*theta*L`` predicts 8.268
and ``theta*L`` predicts 4.134.  The ~0.1 mm left over is what :attr:`offset`
is for -- it is an operator-settable number, seeded at 0, not a fudge baked
into the formula.

**Tracking is a coupling at move time, not a background follower.**  With
:attr:`tracking` on, :func:`mirror_y` sends all four axes in one ``mv``.
Nothing here moves a mirror on its own, and a move made from the console or
an MEDM screen is not chased -- that is the same meaning "tracking" already
has in ``devices/energy_device.py``, where the tracked devices move as part
of the energy move.

Strips are chosen per mirror and are **independent**: picking one on mirror1
never moves mirror2.  The nominal positions are editable and are remembered
between sessions (see :func:`mirror_state_path`), because they are a
calibration rather than a constant::

    RE(mirror_strip("mirror1", "Pd sagittal focus"))
    RE(mirror_y(angle=2.6))            # mirror2 follows, tracking being on
    RE(mirror_y(angle=2.6, track=False))
    RE(mirror2_y(angle=-2.6, y_avg=9.368))   # mirror2 on its own
    double_mirror                      # the settings, and where things are
    double_mirror_setup(offset=-0.1)   # persisted
"""

__all__ = [
    "double_mirror",
    "double_mirror_setup",
    "mirror2_y",
    "mirror_strip",
    "mirror_y",
]

from collections import OrderedDict
from logging import getLogger
from os import environ
from pathlib import Path

import yaml
from bluesky.plan_stubs import mv as bps_mv

logger = getLogger(__name__)

#: Along-the-beam separation of the two mirror centres, in mm.
DISTANCE = 1590.0

#: Nominal strip positions, ``x_avg`` in mm.  Ordered, because the GUI shows
#: them in this order.  Editable at runtime and then remembered; these are
#: only the values a fresh installation starts from.
DEFAULT_STRIPS = {
    "mirror1": OrderedDict(
        [
            ("Pd sagittal focus", -22.5),
            ("Pt flat", 0.0),
            ("ULE sagittal focus", 22.5),
        ]
    ),
    "mirror2": OrderedDict(
        [
            ("Flat Pd", 17.3),
            ("Flat ULE", 1.3),
            ("Sagittal Pt", -14.7),
        ]
    ),
}

#: How close ``x_avg`` must be to a nominal position to be called "on" that
#: strip, in mm.
STRIP_TOLERANCE = 0.1

#: Environment override for the remembered strip positions.
STATE_ENV = "ID6B_MIRROR_STATE"


def mirror_state_path():
    """Where the editable strip positions and offset are remembered.

    Under ``$HOME`` rather than the working directory, for the reason
    ``utils/experiment_utils.py`` gives: the session chdirs, so a relative
    path would be written somewhere other than where the next session looks.
    """
    override = environ.get(STATE_ENV)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "APS" / "id6b-mirrors.yml"


class DoubleMirror:
    """Settings for the mirror pair.  A singleton, :data:`double_mirror`."""

    def __init__(self):
        self.distance = DISTANCE
        self.offset = 0.0
        self.tracking = True
        self.tolerance = STRIP_TOLERANCE
        self.strips = {
            name: OrderedDict(table) for name, table in DEFAULT_STRIPS.items()
        }
        self._load()

    # -- devices ----------------------------------------------------------

    @staticmethod
    def mirror(name):
        """Return a mirror device, or None when it is not in the registry."""
        from apsbits.core.instrument_init import oregistry

        return oregistry.find(name, allow_none=True)

    def axis(self, mirror, axis):
        """Return one mirror axis, or None."""
        device = self.mirror(mirror)
        return None if device is None else getattr(device, axis, None)

    @staticmethod
    def _position(axis):
        """Read one axis, or None when it cannot be read."""
        if axis is None:
            return None
        try:
            return float(axis.position)
        except Exception:  # noqa: BLE001 - a dead PV must not raise here
            return None

    # -- strips -----------------------------------------------------------

    def strip_names(self, mirror):
        """The strip names of *mirror*, in display order."""
        return list(self.strips.get(mirror, {}))

    def strip_position(self, mirror, name):
        """The nominal ``x_avg`` of one strip, or None if there is no such."""
        return self.strips.get(mirror, {}).get(name)

    def set_strip_position(self, mirror, name, value):
        """Change a nominal strip position, and remember it."""
        if mirror not in self.strips:
            raise ValueError(
                f"No such mirror {mirror!r}. Use {' or '.join(sorted(self.strips))}."
            )
        if name not in self.strips[mirror]:
            raise ValueError(
                f"No strip {name!r} on {mirror}. Use one of: "
                f"{', '.join(self.strips[mirror])}."
            )
        self.strips[mirror][name] = float(value)
        self._save()

    def current_strip(self, mirror):
        """Which strip *mirror* is on now, or None between strips."""
        where = self._position(self.axis(mirror, "x_avg"))
        if where is None:
            return None
        for name, nominal in self.strips.get(mirror, {}).items():
            if abs(where - float(nominal)) <= self.tolerance:
                return name
        return None

    # -- tracking ---------------------------------------------------------

    def tracked(self, angle=None, y_avg=None):
        """Return mirror2's ``(y_angle, y_avg)`` for a mirror1 position.

        Either argument left out is taken from where mirror1 is now, so
        moving the angle alone still puts mirror2 at the right height.
        Returns ``(None, None)`` when mirror1 cannot be read and the caller
        did not supply the missing half.
        """
        if angle is None:
            angle = self._position(self.axis("mirror1", "y_angle"))
        if y_avg is None:
            y_avg = self._position(self.axis("mirror1", "y_avg"))
        if angle is None or y_avg is None:
            return None, None
        angle = float(angle)
        height = float(y_avg) + 2.0 * angle * self.distance / 1000.0 + self.offset
        return -angle, height

    # -- persistence ------------------------------------------------------

    def _save(self):
        """Write the editable settings.  Never raises."""
        path = mirror_state_path()
        data = {
            "offset": self.offset,
            "strips": {mirror: dict(table) for mirror, table in self.strips.items()},
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(yaml.safe_dump(data, sort_keys=False))
        except OSError as exc:
            logger.warning("Could not save the mirror settings to %s: %r", path, exc)

    def _load(self):
        """Read back what a previous session saved.  Never raises.

        Only *known* strip names are taken, so a stale file cannot invent a
        strip that is not on the mirror; and each position must parse as a
        number, so a hand-edited file contributes what it can rather than
        nothing.
        """
        path = mirror_state_path()
        try:
            data = yaml.safe_load(path.read_text())
        except FileNotFoundError:
            return
        except (OSError, yaml.YAMLError) as exc:
            logger.warning("Could not read the mirror settings %s: %r", path, exc)
            return
        if not isinstance(data, dict):
            return

        try:
            self.offset = float(data["offset"])
        except (KeyError, TypeError, ValueError):
            pass

        saved = data.get("strips")
        if not isinstance(saved, dict):
            return
        for mirror, table in self.strips.items():
            entries = saved.get(mirror)
            if not isinstance(entries, dict):
                continue
            for name in table:
                try:
                    table[name] = float(entries[name])
                except (KeyError, TypeError, ValueError):
                    continue

    def __repr__(self):
        """Summarize the settings and where the mirrors are."""
        lines = [
            f"DoubleMirror(tracking={'on' if self.tracking else 'off'}, "
            f"distance={self.distance:g} mm, offset={self.offset:g} mm)"
        ]
        for mirror in ("mirror1", "mirror2"):
            where = self._position(self.axis(mirror, "x_avg"))
            strip = self.current_strip(mirror)
            shown = "?" if where is None else f"{where:g}"
            lines.append(
                f"  {mirror}: x_avg={shown} mm ({strip or 'between strips'}), "
                f"y_avg={self._fmt(mirror, 'y_avg')} mm, "
                f"y_angle={self._fmt(mirror, 'y_angle')} mrad"
            )
        angle, height = self.tracked()
        if angle is not None:
            lines.append(
                f"  mirror2 tracked target: y_angle={angle:g} mrad, y_avg={height:g} mm"
            )
        return "\n".join(lines)

    def _fmt(self, mirror, axis):
        value = self._position(self.axis(mirror, axis))
        return "?" if value is None else f"{value:g}"


double_mirror = DoubleMirror()


def double_mirror_setup(offset=None, tracking=None, distance=None, tolerance=None):
    """Adjust the mirror-pair settings.  Only what is given changes.

    *offset* and the strip positions are remembered between sessions;
    *tracking*, *distance* and *tolerance* are not, since they are either a
    per-session choice or a property of the installation.
    """
    if offset is not None:
        double_mirror.offset = float(offset)
    if tracking is not None:
        double_mirror.tracking = bool(tracking)
    if distance is not None:
        double_mirror.distance = float(distance)
    if tolerance is not None:
        double_mirror.tolerance = float(tolerance)
    if offset is not None:
        double_mirror._save()
    print(repr(double_mirror))
    return double_mirror


def mirror_strip(mirror, name):
    """Move one mirror's ``x_avg`` to a named strip.

    Independent per mirror on purpose: this never moves the other one.
    """
    position = double_mirror.strip_position(mirror, name)
    if position is None:
        raise ValueError(
            f"No strip {name!r} on {mirror}. Use one of: "
            f"{', '.join(double_mirror.strip_names(mirror)) or '(none)'}."
        )
    axis = double_mirror.axis(mirror, "x_avg")
    if axis is None:
        raise RuntimeError(f"No {mirror}.x_avg in the oregistry.")
    print(f"{mirror}.x_avg -> {position:g} mm ({name})")
    yield from bps_mv(axis, position)


def _y_arguments(mirror, angle, y_avg):
    """Return ``mv`` arguments for one mirror's pitch and height."""
    args = []
    for axis_name, value in (("y_angle", angle), ("y_avg", y_avg)):
        if value is None:
            continue
        axis = double_mirror.axis(mirror, axis_name)
        if axis is None:
            raise RuntimeError(f"No {mirror}.{axis_name} in the oregistry.")
        args += [axis, float(value)]
    return args


def mirror2_y(angle=None, y_avg=None):
    """Move mirror2's pitch and height on their own.

    Nothing is tracked and nothing else moves: this is the manual counterpart
    of :func:`mirror_y`, for aligning the second mirror by hand.  It does not
    check :attr:`DoubleMirror.tracking` -- asking for this plan *is* the
    statement that mirror2 is being driven independently, and the GUI dims
    its controls while tracking is on rather than letting the two disagree
    silently.
    """
    if angle is None and y_avg is None:
        raise ValueError("Give angle=, y_avg=, or both.")
    args = _y_arguments("mirror2", angle, y_avg)
    print(
        f"mirror2 y_angle={angle if angle is not None else 'as is'} "
        f"y_avg={y_avg if y_avg is not None else 'as is'} (not tracking)"
    )
    yield from bps_mv(*args)


def mirror_y(angle=None, y_avg=None, track=None):
    """Move mirror1's pitch and height, with mirror2 following.

    *angle* is in milliradians and *y_avg* in mm; either left out stays where
    it is.  *track* overrides :attr:`DoubleMirror.tracking` for this move
    only.

    All four axes go in a single ``mv``, so the pair arrives together rather
    than the beam walking across the second mirror while it catches up.
    """
    if angle is None and y_avg is None:
        raise ValueError("Give angle=, y_avg=, or both.")

    follow = double_mirror.tracking if track is None else bool(track)

    args = _y_arguments("mirror1", angle, y_avg)

    if follow:
        target_angle, target_height = double_mirror.tracked(angle, y_avg)
        if target_angle is None:
            raise RuntimeError(
                "Cannot work out mirror2's targets: mirror1's present "
                "position could not be read. Give both angle= and y_avg=, "
                "or move with track=False."
            )
        args += _y_arguments("mirror2", target_angle, target_height)
        print(
            f"mirror1 y_angle={angle if angle is not None else 'as is'} "
            f"y_avg={y_avg if y_avg is not None else 'as is'}; "
            f"mirror2 tracking to y_angle={target_angle:g} mrad, "
            f"y_avg={target_height:g} mm"
        )
    else:
        print("mirror1 only; mirror2 is not tracking this move.")

    yield from bps_mv(*args)
