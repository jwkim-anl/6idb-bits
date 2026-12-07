"""Fly scan: the Lambda 250K against one EPICS motor.

Ported from 3-ID-C's ``flyscan_3idc``.  Software coordination only -- no
hardware trigger: the motor is driven at a constant velocity through the
range while the detector acquires freely, and frames are paired with motor
positions afterwards by IOC timestamp (``utils/flyscan_analysis.py``).

::

    RE(flyscan(psic.eta, 10, 12, 101, 0.05))   # 101 frames, 20 Hz
    RE(flyscan(sl1.top, 1, -1, 41, 0.1, exposure=0.08))   # downward

Outline
-------

1. Preparation: validate, derive the geometry from the motor's ``.ACCL``
   and check the speed against ``.VBAS`` / ``.VELO`` and the run-up and
   run-out positions against the soft limits; send the motor to its run-up
   position *p_initial*.
2. Takeoff: stage the detector, open the run, start acquiring, wait for
   the first frame, then launch the motor towards *p_final*.
3. Monitor: one ``primary`` event per frame the HDF5 plugin saves (a
   progress indicator); when the motor passes *p_end* the camera is stopped
   and the motor is given a normal decelerating stop.
4. Conclusion: close the run, restore every setting that was changed, and
   link ``/entry/images`` in the NeXus master file.  ``/entry/flyscan_data``
   is written by a background thread once the detector's file appears on
   this host, so the next command does not wait for it (``flyscan_wait()``
   does, when a macro needs the group straight away).

Only frames taken while the motor is inside start..stop become ``primary``
events; the run-up frames are in the HDF5 file only.

What differs from 3-ID-C, and why
---------------------------------

- **The plan takes positional arguments like** ``ascan`` -- motor, start,
  stop, number of frames, period -- and turns them into 3-ID-C's
  ``exposures_per_egu`` / ``t_period``.  The motor is the object, not a
  registry name.
- **``ImageMode`` is ``Multiple``, not ``Continuous``.**  On s6lambda1: the
  writable ``ImageMode`` offers only Single/Multiple, although
  ``ImageMode_RBV`` -- the PV ophyd takes ``enum_strs`` from -- lists
  Continuous too, so ophyd would accept the word and the IOC refuse it.
  ``NumImages`` is set large instead (``effective_num_images``).
- **The file belongs to the detector's per-scan HDF5 plugin**
  (``devices/ad_filestore.py``): name, folder, Stream mode and the IOC path
  translation are what every other scan uses, so the 3-ID-C file-name
  overrides and its ``{det}_files`` symlinks are gone.  ``num_capture``
  stays 0 (unlimited in Stream mode, as for step scans).
- **The codec plugin is made blocking.**  On this IOC the HDF5 plugin is
  fed by ``CODEC1`` (LZ4), which is non-blocking with a 30-frame queue: a
  frame dropped there never reaches the HDF5 plugin and would not show in
  its ``DroppedArrays``.  Both plugins' drop counters are checked at the end.
- **The detector itself is never read.**  Its image key only gets a value
  when it is triggered, and a fly scan never triggers it.  Each event reads
  the two frame counters, the motor, the channels in
  ``lambda250k.plot_signals`` (stats totals, max pixel) and the extras.
  Those are snapshots of the cached values when the frame was counted --
  good for a live plot and a rough ``cen()``; the per-frame positions in
  ``/entry/flyscan_data`` are the record.
- **Either direction.**  3-ID-C only flew upwards.
- **No checkpoint.**  A fly scan cannot resume half-way with the motor
  stopped, so ``clear_checkpoint`` turns a shutter-hold suspension or a
  Ctrl-C into an abort, through the cleanup, rather than a resume.
- **Automatic attenuation is refused**: it retakes points, and a fly scan
  has none to retake.
"""

__all__ = [
    "flygrid",
    "flylup",
    "flyrel_grid",
    "flyscan",
    "flyscan_preview",
    "flyscan_wait",
]

import atexit
import logging
import math
import os
import queue
import threading
import time
import warnings
from dataclasses import asdict
from dataclasses import dataclass

import h5py
import numpy as np
from apsbits.core.instrument_init import oregistry
from bluesky import plan_stubs as bps
from bluesky import preprocessors as bpp
from bluesky.utils import FailedStatus
from epics import caget
from ophyd import ADBase
from ophyd import EpicsMotor
from ophyd import EpicsSignal
from ophyd import Signal
from ophyd.status import SubscriptionStatus

from ..callbacks.nexus_data_file_writer import nxwriter
from ..utils import run_engine as _re_module
from ..utils.counters_class import counters
from ..utils.experiment_utils import experiment
from ..utils.flyscan_analysis import IMAGE_DSET
from ..utils.flyscan_analysis import frame_positions_from_run
from ..utils.flyscan_analysis import pair_frames_to_positions_from_ad_file
from ..utils.flyscan_analysis import write_flyscan_data
from ..utils.flyscan_analysis import write_frame_positions
from ..utils.flyscan_repair import ad_frame_count
from .auto_attenuation import auto_atten
from .hkl_pv_sync import hkl_pv_decorator
from .local_preprocessors import extra_devices_wrapper
from .local_scans import _relative_origin
from .local_scans import _setup_nxwriter
from .local_scans import _setup_paths
from .pva_streaming import pva_metadata
from .pva_streaming import pva_streaming_decorator

logger = logging.getLogger(__name__)

DEFAULT_DETECTOR = "lambda250k"
FLY_IMAGE_MODE = "Multiple"

UNLIMITED_FRAMES = 500_000
"""Upper bound on ``cam.num_images`` for a fly scan."""

MAX_ACQUISITION_SECONDS = 300_000
"""Soft cap on ``num_images * acquire_period`` (~3.5 days)."""

_CONSUMER_TICK = 0.02
"""Wake-up tick of the per-frame event consumer (s)."""

_CLEANUP_DRAIN_TICK = 0.05
"""Wake-up tick while draining the detector in the cleanup (s)."""

_FRAME_QUEUE_SIZE = 64
"""Bound on the producer/consumer queue in ``monitor_loop``."""

_ACCL_FALLBACK_SECONDS = 0.25
"""Acceleration time used when ``.ACCL`` cannot be read."""

RUNUP_PERIODS = 2.0
"""Default run-up margin beyond the acceleration distance, in frame periods.

The cam is already producing frames before the motor is launched, so the
margin only has to cover the motor settling at speed and the stop check's
latency, not the detector's start-up.
"""

_EXIT_SLACK_S = 0.05
"""Extra drain latency allowed for the last in-range frame (s)."""

_HDF_STAMP_LAG_S = 0.003
"""How much later ``hdf1.array_counter`` is stamped than the frame (s).

Only the fallback for a frame whose ``cam.array_counter`` update was missed:
measured on scans 32-37, the cam counter's CA timestamp equals the frame's
IOC timestamp to 0.2 ms, the HDF5 plugin's is 2-8 ms later.
"""

_MOTOR_WAIT_S = 0.3
"""How long a frame waits for a motor update later than its exposure centre.

The readback posts only when it changes, so at the run-out -- motor at rest
-- no later sample ever comes; past this the last position is held.
"""

CENTRE_SUFFIX = "_centre"
"""Suffix of the per-event field holding each frame's exposure-centre
position, e.g. ``psic_phi_centre``; the scan's x axis."""

_PERIOD_SAMPLES = 4
"""Frame intervals timed before the first launch, to find the real period."""

_PERIOD_TOLERANCE = 0.002
"""Relative mismatch between asked and measured period worth correcting."""


def measure_frame_period(signal, samples=_PERIOD_SAMPLES, timeout=5.0):
    """Plan stub: the detector's real frame period, from IOC timestamps.

    Watches *signal* (a counter that steps once per frame) for *samples*
    intervals and returns their median, or None if too few arrive within
    *timeout*.  Needed because the Lambda **ignores AcquirePeriod**: it runs
    at exposure + readout (0.095 s exposure gave a 0.0960 s period, asked for
    0.1 s), so a motor speed computed from the asked period put frames 4 %
    closer together than requested.
    """
    stamps = []

    def _stamp(*, timestamp, **_kwargs):
        stamps.append(timestamp)

    cid = signal.subscribe(_stamp, run=False)
    try:
        t0 = time.monotonic()
        while len(stamps) <= samples and time.monotonic() - t0 < timeout:
            yield from bps.sleep(_CONSUMER_TICK)
    finally:
        signal.unsubscribe(cid)
    intervals = np.diff(sorted(stamps))
    intervals = intervals[intervals > 0]
    if intervals.size < 2:
        return None
    return float(np.median(intervals))


_BANNER = "!!!!! flyscan_data NOT WRITTEN !!!!!"


def effective_num_images(t_period):
    """Return the ``cam.num_images`` to stage for a given period."""
    by_time = int(MAX_ACQUISITION_SECONDS / max(t_period, 1e-6))
    return max(1, min(UNLIMITED_FRAMES, by_time))


class FlyscanDataLossWarning(UserWarning):
    """A plugin in the file-writing chain dropped frames during the scan."""


class CacheParameters(dict):
    """Remember original signal values and put them back afterwards."""

    def override(self, signal, value):
        """Plan stub: cache *signal*'s value (first time only), then set it."""
        if signal not in self:
            self[signal] = signal.get()
        yield from bps.mv(signal, value)

    def restore(self):
        """Plan stub: restore every cached signal, last overridden first."""
        for signal, value in reversed(list(self.items())):
            yield from bps.mv(signal, value)
        self.clear()


def read_motor_field(motor, suffix, timeout=1.0):
    """Read a motor-record field (``.ACCL``, ``.VELO``, ...); None on failure.

    ``caget`` rather than a throwaway ``EpicsSignal``, which can segfault on
    a deferred metadata callback after its channel is torn down.
    """
    try:
        return caget(motor.prefix + suffix, timeout=timeout)
    except Exception as exc:
        logger.debug("read_motor_field(%s%s) failed: %r", motor.prefix, suffix, exc)
        return None


@dataclass(frozen=True)
class FlyscanGeometry:
    """Derived geometry for a flyscan.  Distances in motor units, times in s."""

    num_frames: int
    scan_duration: float  # (num_frames - 1) * t_period, first to last frame
    scan_velocity: float  # |p_end - p_start| / scan_duration, always > 0
    direction: int  # +1 upward, -1 downward
    d_taxi: float  # 0.5 * scan_velocity * motor_accl
    allowance: float  # extra run-up/run-out beyond d_taxi
    p_initial: float  # run-up position, before p_start
    p_final: float  # run-out target, beyond p_end
    motor_accl: float  # .ACCL, or the fallback
    motor_egu: str
    accl_was_default: bool


def compute_flyscan_geometry(
    flymotor, p_start, p_end, exposures_per_egu, t_period, taxi_allowance
):
    """Derive the geometry from the user-meaningful arguments.

    ``num_frames = round(1 + |p_end - p_start| * exposures_per_egu)``
    (a frame at both ends), and the speed puts them exactly one step apart:
    ``|p_end - p_start| / ((num_frames - 1) * t_period)``.  (3-ID-C divided
    by ``num_frames * t_period``, which spaces 51 frames over 1 unit 0.0196
    apart instead of 0.02, so the last one falls short of *p_end*.)

    The run-up distance is ``0.5 * scan_velocity * .ACCL`` -- what the motor
    needs to reach speed -- plus *taxi_allowance*.  ``None`` (the default)
    makes that ``RUNUP_PERIODS`` frame periods of travel, so the margin scales
    with the scan instead of being a fixed distance: a fixed 0.5 degree was
    2.5 s of dead time at each end of a slow scan.
    """
    distance = p_end - p_start
    if distance == 0:
        raise ValueError(f"start and stop are both {p_start:g}; nothing to fly.")
    if exposures_per_egu <= 0:
        raise ValueError(f"exposures_per_egu={exposures_per_egu:g} must be positive.")
    if taxi_allowance is not None and taxi_allowance < 0:
        raise ValueError(f"taxi_allowance={taxi_allowance:g} must be non-negative.")
    if t_period <= 0:
        raise ValueError(f"The period {t_period:g} s must be positive.")
    direction = 1 if distance > 0 else -1

    num_frames = int(round(1 + abs(distance) * exposures_per_egu))
    if num_frames < 2:
        raise ValueError(f"{num_frames} frame(s); a fly scan needs at least 2.")
    scan_duration = (num_frames - 1) * t_period
    scan_velocity = abs(distance) / scan_duration

    accl = read_motor_field(flymotor, ".ACCL")
    accl_was_default = accl is None or accl <= 0
    if accl_was_default:
        logger.warning(
            "flyscan: %s .ACCL unreadable (got %r); assuming %g s.",
            flymotor.name,
            accl,
            _ACCL_FALLBACK_SECONDS,
        )
        accl = _ACCL_FALLBACK_SECONDS
    egu = read_motor_field(flymotor, ".EGU")
    if not isinstance(egu, str):
        egu = ""

    d_taxi = 0.5 * scan_velocity * float(accl)
    if taxi_allowance is None:
        taxi_allowance = RUNUP_PERIODS * t_period * scan_velocity
    taxi_allowance = float(taxi_allowance)
    return FlyscanGeometry(
        num_frames=num_frames,
        scan_duration=scan_duration,
        scan_velocity=scan_velocity,
        direction=direction,
        d_taxi=d_taxi,
        allowance=taxi_allowance,
        p_initial=p_start - direction * (d_taxi + taxi_allowance),
        p_final=p_end + direction * (d_taxi + taxi_allowance),
        motor_accl=float(accl),
        motor_egu=egu,
        accl_was_default=accl_was_default,
    )


def check_velocity(flymotor, geometry, velocity_minimum=None):
    """Check the scan speed against ``.VBAS`` / ``.VELO``.

    ``.VELO`` -- the speed the motor is configured to move at -- is the
    ceiling, not ``.VMAX``.  The floor is ``max(.VBAS, velocity_minimum)``.
    Returns ``(velo, vmax, vbas, v_max, v_min)``; raises ``ValueError``
    saying which knob to turn.
    """
    if velocity_minimum is not None and velocity_minimum < 0:
        raise ValueError(f"velocity_minimum={velocity_minimum:g} must be non-negative.")
    velo = read_motor_field(flymotor, ".VELO")
    vmax = read_motor_field(flymotor, ".VMAX")
    vbas = read_motor_field(flymotor, ".VBAS")
    if velo is None or velo <= 0:
        raise ValueError(
            f"Cannot read the speed of {flymotor.name} (.VELO = {velo!r}); "
            "is its IOC up?"
        )
    v_max = float(velo)
    v_min = float(vbas) if vbas else 0.0
    if velocity_minimum is not None:
        v_min = max(v_min, float(velocity_minimum))
    egu = geometry.motor_egu or "units"
    if geometry.scan_velocity > v_max:
        raise ValueError(
            f"The scan needs {geometry.scan_velocity:g} {egu}/s, faster than "
            f"{flymotor.name}'s .VELO = {velo:g}.  Use more frames, a longer "
            "period or a shorter range -- or raise .VELO first (it is put back "
            "after the scan)."
        )
    if v_min > 0 and geometry.scan_velocity < v_min:
        raise ValueError(
            f"The scan needs {geometry.scan_velocity:g} {egu}/s, slower than "
            f"the floor {v_min:g} (.VBAS = {vbas!r}, velocity_minimum = "
            f"{velocity_minimum!r}).  Use fewer frames, a shorter period or a "
            "longer range."
        )
    return velo, vmax, vbas, v_max, v_min


def check_soft_limits(flymotor, geometry):
    """Refuse a run-up or run-out position outside the motor's soft limits.

    Start and stop are not enough: the motor travels past both.
    """
    low, high = flymotor.limits
    if low == high:  # 0, 0: no limits configured
        return
    for label, value in (("run-up", geometry.p_initial), ("run-out", geometry.p_final)):
        if not low <= value <= high:
            raise ValueError(
                f"The {label} position {value:g} is outside {flymotor.name}'s "
                f"soft limits [{low:g}, {high:g}].  The motor travels "
                f"{geometry.d_taxi + geometry.allowance:g} beyond each end of the "
                "range; move the range inward or reduce taxi_allowance."
            )


def frames_per_unit(start, stop, num):
    """Turn ``num`` frames over ``start..stop`` into 3-ID-C's density."""
    if int(num) != num or num < 2:
        raise ValueError(f"num={num!r}: a fly scan needs at least 2 frames.")
    if start == stop:
        raise ValueError(f"start and stop are both {start:g}; nothing to fly.")
    return (num - 1) / abs(stop - start)


def detector_readout(det):
    """The detector's dead time between frames (s), or None if it honours
    AcquirePeriod.  Read from a ``READOUT_TIME`` class attribute."""
    return getattr(det, "READOUT_TIME", None)


def frame_time(period, exposure=None, readout=None):
    """The frame period the detector will really run at, as far as known.

    With a ``readout`` (the Lambda), the period asked for is ignored and a
    frame takes exposure + readout, the exposure being the period when none
    is given.  Without one, the period asked for.
    """
    if readout is None:
        return float(period)
    return float(period if exposure is None else exposure) + float(readout)


def fly_limits(distance, num, frame, v_min, v_max, readout=None):
    """What the motor's speed bracket allows, for the GUI's suggestions.

    For *num* frames over *distance*: the frame times that keep the speed
    ``distance / ((num - 1) * frame)`` inside ``[v_min, v_max]``, and the same
    as a value for the Period box (``period_min``/``period_max``: the frame
    time less *readout*).  For the frame time *frame*: the frame counts that
    do.  ``v_min`` 0 means no lower speed limit, so the upper bounds are None.
    """
    distance = abs(float(distance))
    step = distance / (num - 1)
    out = {
        "frame_min": step / v_max,
        "frame_max": step / v_min if v_min > 0 else None,
        # Frames for this frame time: num - 1 = distance / (speed * frame).
        "frames_min": math.ceil(distance / (v_max * frame) - 1e-9) + 1,
        "frames_max": (
            math.floor(distance / (v_min * frame) + 1e-9) + 1 if v_min > 0 else None
        ),
    }
    r = float(readout or 0.0)
    out["period_min"] = out["frame_min"] - r
    out["period_max"] = None if out["frame_max"] is None else out["frame_max"] - r
    return out


def flyscan_preview(
    motor,
    start,
    stop,
    num,
    period,
    exposure=None,
    taxi_allowance=None,
    detector=None,
):
    """Describe what a fly scan would do, without doing it.

    Returns the geometry, the speed bracket, ``limits`` (see
    :func:`fly_limits`: the period range these frames allow, and the frame
    range this period allows) and ``problem`` (``None`` or the sentence
    ``flyscan`` would raise).  The speed is worked out from the frame time the
    detector will really run at (:func:`frame_time`), as the scan does.
    Never raises, so the GUI can call it on every keystroke.
    """
    out = {"problem": None}
    try:
        if not isinstance(motor, EpicsMotor):
            raise ValueError(f"{getattr(motor, 'name', motor)} is not an EPICS motor.")
        if detector is None:
            detector = oregistry.find(name=DEFAULT_DETECTOR, allow_none=True)
        readout = detector_readout(detector)
        frame = frame_time(period, exposure, readout)
        out.update(frame_time=frame, readout=readout)
        geometry = compute_flyscan_geometry(
            motor,
            start,
            stop,
            frames_per_unit(start, stop, num),
            frame,
            taxi_allowance,
        )
        out.update(asdict(geometry))
        velo = read_motor_field(motor, ".VELO")
        vbas = read_motor_field(motor, ".VBAS")
        out.update(motor_velo=velo, motor_vbas=vbas)
        if velo:
            out["limits"] = fly_limits(
                stop - start, num, frame, float(vbas or 0.0), float(velo), readout
            )
        check_velocity(motor, geometry)
        check_soft_limits(motor, geometry)
    except Exception as exc:
        out["problem"] = str(exc)
    return out


def snapshot_stage_sigs(*devices):
    """Copy each device's ``stage_sigs`` for :func:`restore_stage_sigs`."""
    return [(dev, dict(dev.stage_sigs)) for dev in devices]


def restore_stage_sigs(snapshot):
    """Put back ``stage_sigs`` in place (same dict object, cleared and refilled)."""
    for dev, saved in snapshot:
        dev.stage_sigs.clear()
        dev.stage_sigs.update(saved)


def _has_component(device, name):
    """True if *name* is a declared component; no lazy connection."""
    return device is not None and name in type(device).component_names


def _safe_get(device, name, **kwargs):
    """``device.<name>.get()`` for diagnostics; None on any failure."""
    if not _has_component(device, name):
        return None
    try:
        return getattr(device, name).get(**kwargs)
    except Exception as exc:
        logger.debug("_safe_get(%s.%s) failed: %r", device.name, name, exc)
        return None


def motor_is_moving(motor):
    """True while ``.DMOV`` is 0, read past the monitor cache."""
    return motor.motor_done_move.get(use_monitor=False) != 1


# Not "Aborting"/"Aborted": straight after Acquire=1 those can still be the
# previous line's stop, read before the cam has moved on.
_CAM_ERROR_STATES = {"Error", "Disconnected"}


_CAM_BUSY_STATES = {
    "Acquire",
    "Readout",
    "Correct",
    "Saving",
    "Aborting",
    "Waiting",
    "Initializing",
}


def _wait_cam_idle(det, timeout=10.0, poll_s=0.02):
    """Plan stub: wait for the cam to finish stopping before arming it again.

    ``acquire_busy`` drops to 0 before ``DetectorState`` leaves ``Aborting``,
    and arming in between is refused: on a snake grid, whose run-up is a few
    hundredths of a degree, the third line failed with ``detector_state=
    'Aborting'``.  Waits rather than raising; ``_check_cam_armed`` reports a
    cam that is still not ready.
    """
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        state = _safe_get(det.cam, "detector_state", use_monitor=False, as_string=True)
        if state not in _CAM_BUSY_STATES:
            return
        yield from bps.sleep(poll_s)
    logger.warning("flyscan: %s still %r after %g s.", det.name, state, timeout)


def _check_cam_armed(det, poll_s=0.05, max_wait_s=0.5):
    """Plan stub: raise at once, with the IOC's message, if the cam failed to arm."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < max_wait_s:
        state = _safe_get(det.cam, "detector_state", use_monitor=False, as_string=True)
        if state in _CAM_ERROR_STATES:
            msg = _safe_get(
                det.cam, "status_message", use_monitor=False, as_string=True
            )
            raise RuntimeError(
                f"{det.name} failed to arm: detector_state={state!r} "
                f"status_message={msg!r}"
            )
        if state == "Acquire":
            return
        yield from bps.sleep(poll_s)


def _hdf_drained(hdf):
    """True when the HDF5 plugin's queue is empty and nothing is being written.

    A plain read, polled from the plan's own tick.  It used to be a
    ``SubscriptionStatus(run=True)``, and on this IOC the subscribe-time check
    and the first monitor callback raced each other to finish it, logging
    ``InvalidState`` from the CA thread.
    """
    return int(hdf.num_queued_arrays.get(use_monitor=False)) == 0 and int(
        hdf.queue_free.get(use_monitor=False)
    ) == int(hdf.queue_size.get(use_monitor=False))


def wait_for_acquire_drained(det, poll=_CLEANUP_DRAIN_TICK, timeout=10.0):
    """Plan stub: wait for the cam to be idle and the HDF5 queue empty.

    Returns after *timeout* regardless, so it is safe in a cleanup.
    """
    if (
        det.cam.acquire.get(use_monitor=False) == 0
        and det.hdf1.num_captured.get(use_monitor=False) == 0
    ):
        yield from bps.null()
        return
    deadline = time.time() + timeout
    while time.time() < deadline:
        if int(det.cam.acquire_busy.get(use_monitor=False)) == 0 and _hdf_drained(
            det.hdf1
        ):
            return
        yield from bps.sleep(poll)
    logger.warning("flyscan: %s did not drain within %g s.", det.name, timeout)


def _crossed(position, p_end, direction):
    """True once *position* has reached or passed *p_end* going *direction*."""
    return direction * (position - p_end) >= 0


def frame_centre_position(t_end, exposure, times, positions):
    """Motor position at the centre of an exposure that ended at *t_end*.

    *times*/*positions* are the motor's CA updates (IOC time, ascending).
    Linear between samples and held beyond them -- the readback posts only
    when it changes, so no sample past the last means the motor was at rest.
    The same rule ``flyscan_analysis`` applies afterwards to the whole
    monitor stream, here applied live to the samples received so far.
    """
    if len(times) == 0:
        return None
    return float(np.interp(t_end - 0.5 * exposure, times, positions))


class _FrameClock:
    """Live frame end times and motor track, for :func:`monitor_loop`.

    Two CA subscriptions, both carrying the IOC's own timestamps:
    ``cam.array_counter`` (one update per frame, stamped at the frame's end
    -- equal to ``NDArrayTimeStamp`` to 0.2 ms on scans 32-37) and the
    motor readback.  With both, a frame's exposure-centre position is an
    interpolation on one clock, with no guess at how long the frame took to
    be counted -- that delay measured 17-54 ms, varying by +-20-50 ms point
    to point, which is why the primary stream used to record roughly the
    exposure *end*.

    Subscribed before the camera is started, so the line's first frames are
    known too.  :meth:`close` is idempotent.
    """

    def __init__(self, det, motor, history=4096):
        self._lock = threading.Lock()
        self._frame_end = {}
        self._times = []
        self._positions = []
        self._history = history
        self._subs = []
        try:
            t0 = motor.user_readback.timestamp
            p0 = motor.user_readback.get(use_monitor=False)
            self._times.append(float(t0))
            self._positions.append(float(p0))
        except Exception as exc:
            logger.debug("flyscan: no initial readback for the clock: %r", exc)
        for signal, callback in (
            (det.cam.array_counter, self._on_frame),
            (motor.user_readback, self._on_motor),
        ):
            self._subs.append((signal, signal.subscribe(callback, run=False)))

    def _on_frame(self, *, value, timestamp=None, **kwargs):
        if timestamp is None:
            return
        with self._lock:
            self._frame_end[int(value)] = float(timestamp)

    def _on_motor(self, *, value, timestamp=None, **kwargs):
        if timestamp is None:
            return
        with self._lock:
            if self._times and timestamp < self._times[-1]:
                return  # np.interp needs ascending times
            self._times.append(float(timestamp))
            self._positions.append(float(value))
            if len(self._times) > self._history:
                del self._times[: -self._history]
                del self._positions[: -self._history]

    def frame_end(self, counter):
        """IOC time *counter*'s exposure ended, or None if not seen."""
        with self._lock:
            return self._frame_end.get(int(counter))

    def latest_motor_time(self):
        """Timestamp of the newest motor update, or None."""
        with self._lock:
            return self._times[-1] if self._times else None

    def centre(self, t_end, exposure):
        """Exposure-centre position of a frame that ended at *t_end*."""
        with self._lock:
            return frame_centre_position(
                t_end, exposure, list(self._times), list(self._positions)
            )

    def close(self):
        """Drop both subscriptions."""
        while self._subs:
            signal, cid = self._subs.pop()
            try:
                signal.unsubscribe(cid)
            except Exception as exc:
                logger.warning("flyscan: unsubscribe failed: %r", exc)


def monitor_loop(
    flymotor,
    det,
    p_start,
    p_end,
    direction,
    readables,
    *,
    clock,
    cam_stopped,
    watchdog,
    motor_stopped_flag,
    exit_slack=0.0,
    step=0.0,
    exposure=0.0,
    centre_signal=None,
    tick=_CONSUMER_TICK,
):
    """Plan stub: one ``primary`` event per in-range frame the HDF5 plugin saves.

    A CA monitor callback on ``hdf1.array_counter`` (producer, pyepics
    thread) queues each saved frame's counter; this loop (consumer, RunEngine
    thread) drains the queue every *tick* and decides each frame in order,
    reading *readables* for the ones it keeps.  When the motor reaches
    *p_end* the camera is told to stop and the motor gets a controlled stop
    (``.STOP``, decelerating at ``.ACCL``), which makes the ``scan`` group's
    move status fail -- hence *motor_stopped_flag*, so the caller can tell
    that from a real failure.

    **Each frame's position is its exposure centre, from IOC timestamps.**
    *clock* (a :class:`_FrameClock`) knows when the frame ended and where
    the motor was over time; the centre is the motor at ``end - exposure/2``,
    the rule ``flyscan_analysis`` uses for ``/entry/frame_positions``.  It
    is written to *centre_signal* before the event is read, so every event
    carries its own frame's centre -- even when several frames are saved in
    one tick.  The raw readback is still read too: it is the position when
    the event was *written*, 17-54 ms after the exposure ended, which is
    what the primary stream used to plot against.

    A frame becomes an event when that centre lies within half a step of the
    range, ``[p_start - step/2, p_end + step/2)``, which gives one event per
    nominal position.  The run-up frames are in the HDF5 file but not in
    ``primary``.  A frame waits up to ``_MOTOR_WAIT_S`` for a motor update
    later than its centre, so the position is interpolated rather than
    extrapolated; at rest no update comes and the last one is held.

    The camera is stopped only once the motor is *exit_slack* (one frame's
    travel plus drain latency, in motor units) past *p_end*: a frame that
    starts just before *p_end* needs that long to finish, and stopping at
    *p_end* itself aborted it -- every line lost its last two frames.

    The detector stats read with an event are whatever the plugins hold when
    it is written, i.e. the newest frame's.  ``/entry/flyscan_data``
    remains the record of which image is which.

    Exits when *cam_stopped* is done and the HDF5 queue has drained; raises
    if *watchdog* times out (no frame at all).
    """
    span = abs(p_end - p_start)
    frames = queue.Queue(maxsize=_FRAME_QUEUE_SIZE)
    overflow_warned = [False]

    def _on_array_counter(*, value, timestamp=None, **kwargs):
        try:
            frames.put_nowait((int(value), timestamp))
        except queue.Full:
            if not overflow_warned[0]:
                overflow_warned[0] = True
                logger.warning(
                    "flyscan: frame queue full (%d); events are being skipped.",
                    _FRAME_QUEUE_SIZE,
                )

    def _decide(counter, hdf_stamp, force):
        """``(done, centre)``: whether the frame can be decided yet, and the
        position to record (None to skip it)."""
        t_end = clock.frame_end(counter)
        if t_end is None:
            if hdf_stamp is None:
                return True, None
            t_end = hdf_stamp - _HDF_STAMP_LAG_S
        t_centre = t_end - 0.5 * exposure
        latest = clock.latest_motor_time()
        waiting = latest is None or latest < t_centre
        if waiting and not force and time.time() - t_end < _MOTOR_WAIT_S:
            return False, None
        position = clock.centre(t_end, exposure)
        if position is None:
            return True, None
        progress = direction * (position - p_start)
        if -0.5 * step <= progress < span + 0.5 * step:
            return True, position
        return True, None

    def _emit(force=False):
        while pending:
            counter, stamp = pending[0]
            done, position = _decide(counter, stamp, force)
            if not done:
                return
            pending.pop(0)
            if position is None:
                continue
            if centre_signal is not None:
                centre_signal.put(position)
            yield from bps.create(name="primary")
            for obj in readables:
                yield from bps.read(obj)
            yield from bps.save()

    last = int(det.hdf1.array_counter.get(use_monitor=False))
    pending = []
    acquire_stopped = False
    cid = det.hdf1.array_counter.subscribe(_on_array_counter, run=False)
    try:
        while True:
            if watchdog.done and not watchdog.success:
                raise RuntimeError(
                    f"flyscan: no frame saved by {det.name} within the timeout. "
                    f"hdf1.write_message="
                    f"{_safe_get(det.hdf1, 'write_message', as_string=True)!r}"
                )

            while True:
                try:
                    counter, stamp = frames.get_nowait()
                except queue.Empty:
                    break
                # A coalesced or missed update still means every frame in
                # between was saved; those get no stamp of their own.
                for missed in range(last + 1, counter):
                    pending.append((missed, None))
                if counter > last:
                    pending.append((counter, stamp))
                    last = counter
            yield from _emit()

            if not acquire_stopped and _crossed(
                flymotor.user_readback.get(use_monitor=False),
                p_end + direction * exit_slack,
                direction,
            ):
                logger.info("flyscan: %s passed %g; stopping.", flymotor.name, p_end)
                # Not mv: waiting for Acquire_RBV here would delay the motor
                # stop by up to a frame.  exit_when covers the cam stopping.
                yield from bps.abs_set(det.cam.acquire, 0)
                yield from bps.stop(flymotor)
                motor_stopped_flag[0] = True
                acquire_stopped = True

            if cam_stopped.done and _hdf_drained(det.hdf1) and frames.empty():
                yield from _emit(force=True)
                return
            yield from bps.sleep(tick)
    finally:
        try:
            det.hdf1.array_counter.unsubscribe(cid)
        except Exception as exc:
            logger.warning("flyscan: unsubscribe failed: %r", exc)


def _plugin_drops(det):
    """``{plugin: DroppedArrays}`` for the file-writing chain."""
    return {
        name: _safe_get(getattr(det, name), "dropped_arrays", use_monitor=False)
        for name in ("codec", "hdf1")
        if _has_component(det, name)
    }


AD_FILE_TIMEOUT = 600.0
"""How long the background writer waits for the detector's file (s).

The file is not visible on this host until about when capture stops --
measured: absent throughout a 10 s acquisition, then 0.1 to 46 s after the
stop, and listing the directory does not hurry it.  So nothing waits for it
inside the scan any more (see :func:`start_flyscan_products`); this only
bounds the background thread.  Past it the scan is still fine and
``id6b-flyscan-repair`` adds ``/entry/flyscan_data`` afterwards.
"""


def _open_error(path, mode="r"):
    """None if *path* opens as HDF5 in *mode*, else the reason it does not."""
    try:
        with h5py.File(path, mode):
            return None
    except OSError as exc:
        return str(exc)


def write_images_link(master_file, ad_rel_path):
    """Add ``/entry/images`` -> the detector file's image group.  Never raises.

    Needs nothing from the detector file -- an external link may dangle until
    the file appears -- so this is done in the plan, at once.
    """
    try:
        with h5py.File(master_file, "a") as root:
            if "/entry/images" in root:
                del root["/entry/images"]
            root["/entry/images"] = h5py.ExternalLink(
                str(ad_rel_path), os.path.dirname(IMAGE_DSET)
            )
    except Exception as exc:
        logger.warning("flyscan: /entry/images link in %s failed: %r", master_file, exc)


class _RunSnapshot:
    """What the pairing reads from a run, copied out of the catalog.

    Taken in the plan, so the background thread never touches the catalog
    while the RunEngine is inserting the next scan into it.  Duck-types the
    ``run.metadata["start"]`` and ``run.<stream>.read()`` the analysis uses.
    """

    class _Stream:
        def __init__(self, data):
            self._data = data

        def read(self):
            return self._data

    def __init__(self, run):
        start = dict(run.metadata["start"])
        self.metadata = {"start": start}
        for name in (f"{start['flymotor_name']}_monitor", "fly_lines"):
            try:
                setattr(self, name, self._Stream(getattr(run, name).read()))
            except Exception as exc:
                logger.debug("flyscan: no stream %s in the run: %r", name, exc)


def write_flyscan_products(run, master_file, ad_file, ad_error=None):
    """Pair the frames and write ``/entry/flyscan_data``.  Never raises.

    *run* is the catalog run or a :class:`_RunSnapshot` of it; *ad_error* is
    why *ad_file* could not be opened, if it could not.  Returns a one-line
    summary.
    """
    try:
        if ad_error is not None:
            raise OSError(f"{ad_file} is not readable: {ad_error}")
        df = pair_frames_to_positions_from_ad_file(run, ad_file)
        if len(df) == 0:
            raise ValueError("no frame fell inside the scan range")
        start = run.metadata["start"]
        write_flyscan_data(
            master_file,
            ad_file,
            df,
            n_frames_expected=ad_frame_count(ad_file),
            step_axis=start.get("step_motor_name"),
        )
        # And every frame, run-up and stop included, row for row with
        # /entry/images/data.
        write_frame_positions(
            master_file,
            frame_positions_from_run(run, ad_file),
            fly_axis=start.get("flymotor_name"),
            step_axis=start.get("step_motor_name"),
        )
    except Exception as exc:
        logger.error(
            "%s flyscan: %r.  Repair with:  id6b-flyscan-repair %s %s",
            _BANNER,
            exc,
            master_file,
            _BANNER,
        )
        return f"flyscan: /entry/flyscan_data NOT written for {master_file} ({exc})."
    return (
        f"flyscan: {len(df)} in-scan frame(s) of {ad_frame_count(ad_file)} "
        f"-> {os.path.basename(master_file)}:/entry/flyscan_data"
    )


_products = {}
"""master file -> its background writer thread, while one is running."""
_products_lock = threading.Lock()


_shutting_down = threading.Event()
"""Set at interpreter exit: writers still waiting for their file give up."""

_EXIT_GRACE_S = 30.0
"""How long exit waits for writers already writing (s)."""


def _products_worker(snapshot, master_file, ad_file, timeout):
    try:
        deadline = time.monotonic() + timeout
        error = _open_error(ad_file)
        while error is not None and time.monotonic() < deadline:
            if _shutting_down.wait(0.5):
                logger.error(
                    "%s flyscan: the session closed before %s appeared.  Repair "
                    "with:  id6b-flyscan-repair %s %s",
                    _BANNER,
                    ad_file,
                    master_file,
                    _BANNER,
                )
                return
            error = _open_error(ad_file)
        message = write_flyscan_products(snapshot, master_file, ad_file, error)
        logger.info(message)
        print(message, flush=True)
    finally:
        with _products_lock:
            _products.pop(master_file, None)


@atexit.register
def _finish_products_at_exit():
    """Let a writer that is mid-write finish before the interpreter goes.

    A daemon thread killed inside an HDF5 call crashed the process at exit
    (``double free or corruption``) and can leave the master file damaged --
    seen when a script ended straight after a fly scan.  Writers still
    *waiting* for their file are told to stop instead; ``id6b-flyscan-repair``
    can add the group later.
    """
    _shutting_down.set()
    pending = flyscan_wait(_EXIT_GRACE_S)
    if pending:
        logger.error("flyscan: still writing at exit: %s", ", ".join(pending))


def start_flyscan_products(snapshot, master_file, ad_file, timeout=AD_FILE_TIMEOUT):
    """Write ``/entry/flyscan_data`` in a daemon thread, once the file appears.

    This is what keeps a fly scan fast: the Lambda file appears on this host
    anywhere from 0.1 to tens of seconds after capture stops, and the scan
    used to sit through that wait before the next command could run.  The
    thread prints one line when it is done.  A session that exits first
    loses the group, which ``id6b-flyscan-repair`` puts back.
    """
    thread = threading.Thread(
        target=_products_worker,
        args=(snapshot, master_file, ad_file, timeout),
        name=f"flyscan-products-{os.path.basename(master_file)}",
        daemon=True,
    )
    with _products_lock:
        _products[master_file] = thread
    thread.start()
    return thread


def flyscan_wait(timeout=None):
    """Wait for every pending ``/entry/flyscan_data`` to be written.

    For a macro that reads that group straight after the scan.  Returns the
    master files still pending when *timeout* (s) ran out -- empty when all
    are done.
    """
    deadline = None if timeout is None else time.monotonic() + timeout
    with _products_lock:
        threads = dict(_products)
    for thread in threads.values():
        left = None if deadline is None else max(0.0, deadline - time.monotonic())
        thread.join(left)
    with _products_lock:
        return sorted(_products)


def _check_fly_inputs(motor, det, period, exposure):
    """Shared refusals; returns ``(det, t_period, t_acquire)``."""
    t_period = float(period)
    t_acquire = t_period if exposure is None else float(exposure)
    if not 0 < t_acquire <= t_period:
        raise ValueError(
            f"exposure {t_acquire:g} s must be positive and at most the period "
            f"{t_period:g} s."
        )
    det = oregistry.find(name=DEFAULT_DETECTOR) if det is None else det
    if not isinstance(det, ADBase):
        raise TypeError(f"{det!r} is not an area detector.")
    if not isinstance(motor, EpicsMotor):
        raise TypeError(
            f"{getattr(motor, 'name', motor)} is not an EPICS motor; a fly scan "
            "needs one (it sets .VELO and reads .ACCL)."
        )
    if auto_atten.ready:
        raise RuntimeError(
            "Automatic attenuation is armed, and a fly scan has no points to "
            "retake.  Turn it off first: auto_atten.enabled = False"
        )
    if not getattr(det, "save_image_flag", True):
        raise RuntimeError(
            f"{det.name} is not saving images (save_images_off); a fly scan "
            f"records nothing else.  {det.name}.save_images_on() first."
        )
    return det, t_period, t_acquire


def _readback_field(obj):
    """The data key a movable reports its position under."""
    if isinstance(obj, EpicsMotor):
        return obj.user_readback.name
    fields = (getattr(obj, "hints", None) or {}).get("fields") or []
    return fields[0] if fields else obj.name


def _check_step_targets(step_motor, positions):
    """Refuse a step position outside *step_motor*'s soft limits, up front.

    Otherwise the grid would stop at the first bad row, after the earlier
    rows had been taken.
    """
    check = getattr(step_motor, "check_value", None)
    for value in (positions[0], positions[-1]):
        if check is None:
            break
        try:
            check(value)
        except Exception as exc:
            raise ValueError(
                f"{step_motor.name}: {value:g} is outside its limits ({exc})."
            ) from exc


def _fly_plan(
    *,
    plan_name,
    plan_args,
    motor,
    start,
    stop,
    num,
    period,
    step=None,
    snake=False,
    exposure=None,
    detector=None,
    extras=None,
    taxi_allowance=None,
    velocity_minimum=None,
    keep_backlash=False,
    md=None,
):
    """Fly *motor* over ``start..stop`` once, or once per step of *step*.

    The engine behind all four public plans.  *step* is ``None`` for a
    single line, or ``(step_motor, positions)`` for a grid: one fly line per
    position, *step_motor* moved between lines (at the same time as the fly
    motor's run-up).  With *snake* every other line flies ``stop -> start``.

    One run, one detector staging and one HDF5 file for the whole thing:
    the cam is started and stopped per line while the HDF5 plugin keeps
    capturing.  Each finished line writes an event to the ``fly_lines``
    stream -- index, start and end time, its range and the step position --
    which is what lets the analysis pair each line's frames separately.
    """
    det, t_period, t_acquire = _check_fly_inputs(motor, detector, period, exposure)
    extras = list(counters.extra_devices if extras is None else extras)
    p_start, p_end = float(start), float(stop)
    exposures_per_egu = frames_per_unit(p_start, p_end, num)

    # Plan the speed for the frame time the detector will really run at, so
    # a scan the motor cannot do is refused here rather than after the
    # run-up; the first line still measures the real one.
    t_frame = frame_time(t_period, t_acquire, detector_readout(det))
    forward = compute_flyscan_geometry(
        motor, p_start, p_end, exposures_per_egu, t_frame, taxi_allowance
    )
    reverse = compute_flyscan_geometry(
        motor, p_end, p_start, exposures_per_egu, t_frame, taxi_allowance
    )
    velo, vmax, vbas, v_max, v_min = check_velocity(motor, forward, velocity_minimum)
    check_soft_limits(motor, forward)
    if snake:
        check_soft_limits(motor, reverse)

    step_motor, positions = step if step is not None else (None, [None])
    if step_motor is not None:
        if step_motor is motor:
            raise ValueError("The step axis and the fly axis must differ.")
        if not positions:
            raise ValueError("The step axis needs at least one position.")
        _check_step_targets(step_motor, positions)
    lines = []
    for index, position in enumerate(positions):
        backwards = snake and index % 2 == 1
        lines.append(
            (index, position, reverse if backwards else forward)
            + ((p_end, p_start) if backwards else (p_start, p_end))
        )

    master_file, dets_full, dets_rel = _setup_paths([det])
    _setup_nxwriter(experiment.experiment_path, master_file, dets_rel)
    ad_file = dets_full.get(det.name)
    ad_rel = dets_rel.get(det.name)

    readback = _readback_field(motor)
    # Each event's x: the frame's exposure-centre position (see monitor_loop).
    # The raw readback is still recorded, as the time the event was written.
    centre_sig = Signal(name=readback + CENTRE_SUFFIX, value=0.0, kind="hinted")
    # Readings per frame: never the detector itself (see the module docstring).
    readables = [det.cam.array_counter, det.hdf1.array_counter, centre_sig, motor]
    if step_motor is not None:
        readables.append(step_motor)
    for sig in getattr(det, "plot_signals", {}).values():
        if sig not in readables:
            readables.append(sig)
    readables += [x for x in extras if x not in readables]
    dims = [centre_sig.name]
    if step_motor is not None:
        dims.insert(0, _readback_field(step_motor))
    hinted = [
        f
        for obj in readables
        for f in getattr(obj, "hints", {}).get("fields", [])
        if f != readback
    ]

    line_sig = {
        # kind="normal": recorded for the analysis, but not hinted, so live
        # plotters leave them alone (startup.py also keeps BEC off the stream).
        key: Signal(
            name=f"fly_line_{key}" if key != "index" else "fly_line",
            value=0,
            kind="normal",
        )
        for key in ("index", "t_start", "t_end", "p_start", "p_end", "period")
    }
    line_readables = list(line_sig.values())
    if step_motor is not None:
        line_readables.append(step_motor)

    _md = dict(
        plan_name=plan_name,
        plan_args=plan_args,
        motors=[m.name for m in (step_motor, motor) if m is not None],
        num_points=forward.num_frames * len(lines),
        hints={
            "dimensions": [([f], "primary") for f in dims],
            "detectors": [f for f in hinted if f not in dims],
            "scan_type": plan_name,
        },
        det_name=det.name,
        flymotor_name=readback,
        # Which motor each x field stands for, so cen() and the Scan plot's
        # Go-to buttons move the motor rather than the soft centre signal.
        fly_axis_fields={centre_sig.name: readback},
        p_start=p_start,
        p_end=p_end,
        exposures_per_egu=exposures_per_egu,
        t_acquire=t_acquire,
        t_period=t_period,
        taxi_allowance=forward.allowance,
        hdf_t_phase_offset=-t_acquire,
        consumer_tick=_CONSUMER_TICK,
        p_initial=forward.p_initial,
        p_final=forward.p_final,
        num_frames=forward.num_frames,
        num_lines=len(lines),
        snake=bool(snake),
        scan_active_duration=forward.scan_duration,
        scan_velocity=forward.scan_velocity,
        scan_direction=forward.direction,
        d_taxi=forward.d_taxi,
        motor_accl=forward.motor_accl,
        motor_accl_was_default=forward.accl_was_default,
        motor_egu=forward.motor_egu,
        # NaN rather than None: the NeXus writer cannot store None.
        motor_velo=float(velo),
        motor_velocity_max_raw=float("nan") if vmax is None else float(vmax),
        motor_velocity_base_raw=float("nan") if vbas is None else float(vbas),
        effective_v_max=v_max,
        effective_v_min=v_min,
        velocity_minimum_requested=float(velocity_minimum or 0.0),
        extra_names=[getattr(x, "name", repr(x)) for x in extras],
        base_experiment_path=str(experiment.base_experiment_path),
        experiment_path=str(experiment.experiment_path),
        master_file_path=str(master_file),
        detectors_file_full_path=dets_full,
        detectors_file_relative_path=dets_rel,
        ad_file_full_path=str(ad_file),
        ad_file_relative_path=str(ad_rel),
    )
    if step_motor is not None:
        # Not hints["gridding"]: BEC's LiveGrid places points by event
        # number, and a fly line emits run-up and run-out frames beyond its
        # share of the shape -- it would index past the end and its callback
        # error would abort the scan.  The Scan plot tab reads "fly_gridding"
        # and places each frame by its readbacks, dropping those off the mesh.
        _md["hints"]["fly_gridding"] = "rectilinear"
        _md["shape"] = [len(positions), forward.num_frames]
        _md["extents"] = [[positions[0], positions[-1]], [p_start, p_end]]
        _md["step_motor_name"] = dims[0]
        _md["step_positions"] = [float(p) for p in positions]
    _md.update(pva_metadata())
    _md.update(md or {})

    cache = CacheParameters()
    # The motor record splits every move into a main move to BDST short of
    # the target, at .VELO, and a final BDST at BVEL.  On psic.phi (BDST
    # -0.2, BVEL 0.4) that put a pause and a jump to double speed 0.2 deg
    # before the run-out -- inside the range -- and an extra 0.4 deg of
    # travel on every run-up approached from the wrong side.  The run-up
    # takes up mechanical slack before the range anyway, so the scan runs
    # with BDST at 0; the cleanup puts it back with .VELO.
    backlash = None
    if not keep_backlash:
        backlash = EpicsSignal(motor.prefix + ".BDST", name=f"{motor.name}_bdst")
        backlash.wait_for_connection(timeout=2.0)
    capture_started = [False]
    # The detector's real frame period, measured on the first line.
    real_period = [None]
    frame_step = abs(p_end - p_start) / (forward.num_frames - 1)
    drops_before = _plugin_drops(det)
    saved_stage_sigs = snapshot_stage_sigs(det, det.cam, det.hdf1, det.codec)

    det.stage_sigs["cam.image_mode"] = FLY_IMAGE_MODE
    det.stage_sigs["cam.num_images"] = effective_num_images(t_period)
    det.cam.stage_sigs["acquire_time"] = t_acquire
    det.cam.stage_sigs["acquire_period"] = t_period
    det.cam.stage_sigs["wait_for_plugins"] = "Yes"
    # So the cam and HDF5 counter streams count the same frames from 0
    # (hdf1 already resets its own); hdf_timestamp_semantic_diagnostic pairs
    # them by value.
    det.cam.stage_sigs["array_counter"] = 0
    det.hdf1.stage_sigs["blocking_callbacks"] = "Yes"
    det.codec.stage_sigs["blocking_callbacks"] = "Yes"
    det.hdf1.stage_sigs.move_to_end("capture")  # always last

    def _start_runup(position, geometry):
        yield from bps.abs_set(motor, geometry.p_initial, group="taxi")
        if step_motor is not None:
            yield from bps.abs_set(step_motor, position, group="taxi")

    def _fly_line(index, position, geometry, line_start, line_end):
        # Run-up at the motor's own speed, not the (slow) scan speed the
        # previous line left it at; the step axis moves at the same time.
        # Line 0's run-up was started before staging (see _inner).
        if index > 0:
            if motor.velocity in cache:
                yield from bps.mv(motor.velocity, cache[motor.velocity])
            yield from _start_runup(position, geometry)
        yield from bps.wait(group="taxi")
        yield from cache.override(motor.velocity, geometry.scan_velocity)

        yield from _wait_cam_idle(det)
        t_start = time.time()
        before = int(det.hdf1.num_captured.get(use_monitor=False))
        yield from bps.mv(det.cam.acquire, 1)
        yield from _check_cam_armed(det)
        capture_started[0] = True

        # Launch the motor only once frames are really arriving, or it could
        # be past line_start before the first one.
        first_timeout = max(5.0 * t_period, 5.0)
        first = SubscriptionStatus(
            det.hdf1.num_captured,
            lambda *, value, **_: int(value) > before,
            run=True,
            timeout=first_timeout,
        )
        while not first.done:
            yield from bps.sleep(_CONSUMER_TICK)
        if not first.success:
            raise RuntimeError(
                f"flyscan: {det.name} saved no frame within {first_timeout:g} s "
                f"of starting line {index}.  hdf1.write_message="
                f"{_safe_get(det.hdf1, 'write_message', as_string=True)!r}"
            )

        # Time the real frame period on the first line, and fly at the speed
        # that puts frames one step apart at *that* period.
        if real_period[0] is None:
            measured = yield from measure_frame_period(
                det.cam.array_counter, timeout=max(10 * t_period, 2.0)
            )
            real_period[0] = measured or t_frame
            if measured and abs(measured - t_period) > _PERIOD_TOLERANCE * t_period:
                print(
                    f"flyscan: {det.name} takes a frame every {measured:.5g} s, "
                    f"not the {t_period:g} s asked for (its exposure + "
                    "readout); the motor speed is set to match."
                )
        speed = frame_step / real_period[0]
        if abs(speed - geometry.scan_velocity) > 1e-9 * geometry.scan_velocity:
            if speed > v_max or (v_min > 0 and speed < v_min):
                raise ValueError(
                    f"At the detector's real frame period ({real_period[0]:.5g} s) "
                    f"the scan needs {speed:g} {geometry.motor_egu}/s, outside "
                    f"{motor.name}'s range [{v_min:g}, {v_max:g}]."
                )
            yield from bps.mv(motor.velocity, speed)

        # Before the launch, so the motor track starts with it at rest.
        clock = _FrameClock(det, motor)
        try:
            yield from bps.abs_set(motor, geometry.p_final, group="scan")
            yield from _fly_line_frames(
                index, geometry, line_start, line_end, speed, before, clock
            )
        finally:
            clock.close()

        for key, value in (
            ("index", index),
            ("t_start", t_start),
            ("t_end", time.time()),
            ("p_start", line_start),
            ("p_end", line_end),
            ("period", real_period[0]),
        ):
            line_sig[key].put(value)
        yield from bps.create(name="fly_lines")
        for obj in line_readables:
            yield from bps.read(obj)
        yield from bps.save()

    def _fly_line_frames(index, geometry, line_start, line_end, speed, before, clock):
        """The line's events, from launch to the motor's controlled stop."""
        # run=False: acquire_busy may read 0 for a moment right after the
        # start, which would end the loop before the first frame.
        cam_stopped = SubscriptionStatus(
            det.cam.acquire_busy, lambda *, value, **_: int(value) == 0, run=False
        )
        watchdog = SubscriptionStatus(
            det.hdf1.num_captured,
            lambda *, value, **_: int(value) > before,
            run=True,
            timeout=max(abs(line_end - line_start) / speed + 2 * t_period, 5.0),
        )
        motor_stopped = [False]
        yield from monitor_loop(
            motor,
            det,
            line_start,
            line_end,
            geometry.direction,
            readables,
            clock=clock,
            cam_stopped=cam_stopped,
            watchdog=watchdog,
            motor_stopped_flag=motor_stopped,
            # Never past the run-out target, or the motor would arrive there
            # without ever crossing the stop threshold.
            exit_slack=min(
                speed * (real_period[0] + _EXIT_SLACK_S),
                0.9 * (geometry.d_taxi + geometry.allowance),
            ),
            step=frame_step,
            exposure=t_acquire,
            centre_signal=centre_sig,
        )
        try:
            yield from bps.wait(group="scan")
        except FailedStatus:
            if not motor_stopped[0]:
                raise
            # Expected: the controlled stop fails the move status on purpose.

    @bpp.stage_decorator([det])  # never the motors
    @bpp.monitor_during_decorator(
        [det.hdf1.array_counter, det.cam.array_counter, motor.user_readback]
    )
    @bpp.run_decorator(md=_md)
    def _main():
        # No resuming half-way through a fly: a suspension or a Ctrl-C aborts.
        yield from bps.clear_checkpoint()
        for line in lines:
            yield from _fly_line(*line)

    def _cleanup():
        # Each step guarded: a failure here must not mask whatever ended the scan.
        try:
            if motor_is_moving(motor):
                yield from bps.stop(motor)
        except Exception as exc:
            logger.exception("flyscan cleanup: stop(%s) failed: %r", motor.name, exc)
        try:
            yield from bps.mv(det.cam.acquire, 0)
        except Exception as exc:
            logger.exception("flyscan cleanup: stopping acquisition failed: %r", exc)
        if capture_started[0]:
            try:
                yield from wait_for_acquire_drained(det)
            except Exception as exc:
                logger.exception("flyscan cleanup: drain failed: %r", exc)
            try:
                drops_after = _plugin_drops(det)
                for name, before in drops_before.items():
                    after = drops_after.get(name)
                    if before is None or after is None or after <= before:
                        continue
                    msg = (
                        f"{det.name}.{name} dropped {int(after - before)} frame(s) "
                        "during the fly scan; they are missing from the file.  "
                        "Use a longer period."
                    )
                    logger.warning("flyscan: %s", msg)
                    warnings.warn(msg, category=FlyscanDataLossWarning, stacklevel=2)
            except Exception as exc:
                logger.exception("flyscan cleanup: drop check failed: %r", exc)
        try:
            yield from cache.restore()  # .VELO and .BDST back
        except Exception as exc:
            logger.exception("flyscan cleanup: restoring %r failed: %r", cache, exc)
        try:
            restore_stage_sigs(saved_stage_sigs)
        except Exception as exc:
            logger.exception("flyscan cleanup: restoring stage_sigs failed: %r", exc)
        yield from bps.null()

    def _runup_then_main():
        if backlash is not None and backlash.get() != 0:
            yield from cache.override(backlash, 0)
        # Start line 0's run-up before staging, which takes ~2.5 s on the
        # Lambda, so the two overlap; _fly_line(0) only waits for it.
        yield from _start_runup(lines[0][1], lines[0][2])
        yield from _main()

    @hkl_pv_decorator()
    @pva_streaming_decorator()
    @bpp.subs_decorator(nxwriter.receiver)
    def _inner():
        # The raw readback is demoted from hinted for the scan, or BEC
        # would plot it as a detector against the centre.
        yield from bpp.finalize_wrapper(
            extra_devices_wrapper(_runup_then_main(), [motor]), _cleanup()
        )
        yield from nxwriter.wait_writer_plan_stub()
        if ad_file:
            write_images_link(master_file, ad_rel)
            try:
                snapshot = _RunSnapshot(_re_module.cat[nxwriter.uid])
            except Exception as exc:
                logger.error(
                    "%s flyscan: could not read the run back (%r).  Repair "
                    "with:  id6b-flyscan-repair %s %s",
                    _BANNER,
                    exc,
                    master_file,
                    _BANNER,
                )
            else:
                start_flyscan_products(snapshot, master_file, ad_file)

    return (yield from _inner())


_COMMON_DOC = """
    exposure : float, optional
        Exposure per frame; defaults to *period* (continuous exposure).
    detector : area detector, optional
        Defaults to ``lambda250k``.
    extras : list, optional
        Readables recorded with every frame; defaults to
        ``counters.extra_devices``.  They are **not triggered**, so each must
        update on its own (a CA-monitored signal); a scaler reads stale.
    taxi_allowance : float, optional
        Extra run-up / run-out distance beyond what ``.ACCL`` needs, in motor
        units.  Default: ``RUNUP_PERIODS`` (2) frame periods of travel.
    velocity_minimum : float, optional
        A floor on the scan speed, on top of ``.VBAS``.
    keep_backlash : bool, optional
        Leave the motor's backlash correction (``.BDST``) on.  By default it
        is set to 0 for the scan and restored afterwards, so the fly move is
        one constant-speed move.
    md : dict, optional
        Extra start-document metadata.
"""


def flyscan(motor, start, stop, num, period, **kwargs):
    """Fly *motor* from *start* to *stop* while the Lambda takes *num* frames.

    Parameters
    ----------
    motor : EpicsMotor
        The motor to fly.  Pseudo axes (hkl, ``mono.energy``, the slit
        centre/size axes) cannot be flown.
    start, stop : float
        The range, in motor units; ``stop < start`` flies downward.
    num : int
        Frames wanted in the range, one at each end.
    period : float
        Seconds between frames.  The motor speed is
        ``|stop - start| / (num * period)``.
    """
    return (
        yield from _fly_plan(
            plan_name="flyscan",
            plan_args=dict(
                motor=motor.name, start=start, stop=stop, num=num, period=period
            ),
            motor=motor,
            start=start,
            stop=stop,
            num=num,
            period=period,
            **kwargs,
        )
    )


def flylup(motor, start, stop, num, period, **kwargs):
    """:func:`flyscan` relative to where *motor* is now, and back afterwards.

    *start* and *stop* are offsets.  The motor returns to its starting
    position when the scan ends -- also after an abort, as ``lup`` does.
    """
    _md = {"plan_name": "flylup"}
    _md.update(kwargs.pop("md", None) or {})

    def _inner():
        origin = yield from _relative_origin(motor)
        return (
            yield from _fly_plan(
                plan_name="flylup",
                plan_args=dict(
                    motor=motor.name, start=start, stop=stop, num=num, period=period
                ),
                motor=motor,
                start=origin + start,
                stop=origin + stop,
                num=num,
                period=period,
                md=_md,
                **kwargs,
            )
        )

    return (yield from bpp.reset_positions_wrapper(_inner(), [motor]))


def _grid_positions(start, stop, num):
    """The step axis's positions, both ends included."""
    if int(num) != num or num < 1:
        raise ValueError(f"num={num!r}: the step axis needs at least 1 position.")
    if num == 1:
        return [float(start)]
    return [float(p) for p in np.linspace(float(start), float(stop), int(num))]


def flygrid(
    step_motor,
    step_start,
    step_stop,
    step_num,
    fly_motor,
    fly_start,
    fly_stop,
    fly_num,
    period,
    *,
    snake=False,
    **kwargs,
):
    """A mesh: *step_motor* stepped, *fly_motor* flown at each step.

    Argument order is ``grid_scan``'s -- outer (slow) axis first::

        RE(flygrid(cryo.y, -1, 1, 11, cryo.x, -1, 1, 101, 0.05))
        RE(flygrid(cryo.y, -1, 1, 11, cryo.x, -1, 1, 101, 0.05, snake=True))

    Parameters
    ----------
    step_motor : movable
        Stepped between lines; any movable, not only an EPICS motor.
    step_start, step_stop, step_num :
        Its positions, both ends included.
    fly_motor : EpicsMotor
        Flown along each line.
    fly_start, fly_stop, fly_num :
        The fly range and the frames wanted along it, one at each end.
    period : float
        Seconds between frames.
    snake : bool, optional
        Fly every other line backwards (``fly_stop -> fly_start``), which
        saves the run back to the start of each line.

    The whole mesh is one run and one HDF5 file.  The live Scan plot shows
    it as an image; ``/entry/flyscan_data`` gets a ``line`` and a
    ``step_position`` per frame alongside the fly-axis positions.
    """
    positions = _grid_positions(step_start, step_stop, step_num)
    return (
        yield from _fly_plan(
            plan_name="flygrid",
            plan_args=dict(
                step_motor=step_motor.name,
                step_start=step_start,
                step_stop=step_stop,
                step_num=step_num,
                fly_motor=fly_motor.name,
                fly_start=fly_start,
                fly_stop=fly_stop,
                fly_num=fly_num,
                period=period,
                snake=bool(snake),
            ),
            motor=fly_motor,
            start=fly_start,
            stop=fly_stop,
            num=fly_num,
            period=period,
            step=(step_motor, positions),
            snake=snake,
            **kwargs,
        )
    )


def flyrel_grid(
    step_motor,
    step_start,
    step_stop,
    step_num,
    fly_motor,
    fly_start,
    fly_stop,
    fly_num,
    period,
    *,
    snake=False,
    **kwargs,
):
    """:func:`flygrid` relative to where both motors are now, and back after.

    Starts and stops are offsets; both motors return to their starting
    positions when the scan ends, also after an abort.  The recorded
    ``extents`` are absolute, so the live image is placed where the scan
    actually went (the ``rel_grid_scan`` lesson).
    """
    _md = {"plan_name": "flyrel_grid"}
    _md.update(kwargs.pop("md", None) or {})

    def _inner():
        step_origin = yield from _relative_origin(step_motor)
        fly_origin = yield from _relative_origin(fly_motor)
        positions = _grid_positions(
            step_origin + step_start, step_origin + step_stop, step_num
        )
        return (
            yield from _fly_plan(
                plan_name="flyrel_grid",
                plan_args=dict(
                    step_motor=step_motor.name,
                    step_start=step_start,
                    step_stop=step_stop,
                    step_num=step_num,
                    fly_motor=fly_motor.name,
                    fly_start=fly_start,
                    fly_stop=fly_stop,
                    fly_num=fly_num,
                    period=period,
                    snake=bool(snake),
                ),
                motor=fly_motor,
                start=fly_origin + fly_start,
                stop=fly_origin + fly_stop,
                num=fly_num,
                period=period,
                step=(step_motor, positions),
                snake=snake,
                md=_md,
                **kwargs,
            )
        )

    return (yield from bpp.reset_positions_wrapper(_inner(), [step_motor, fly_motor]))


for _plan in (flyscan, flylup, flygrid, flyrel_grid):
    _plan.__doc__ = _plan.__doc__.rstrip() + "\n" + _COMMON_DOC
