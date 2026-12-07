"""Tests for the live per-frame centre in ``plans/flyscan.py``.

No IOC and no RunEngine: the clock is fed by fake signals that call their
subscribers the way ophyd does, with ``value`` and ``timestamp``.
"""

import numpy as np

from id6_b.plans import center_maximum
from id6_b.plans.flyscan import _FrameClock
from id6_b.plans.flyscan import frame_centre_position


class _FakeSignal:
    def __init__(self, value=0.0, timestamp=0.0):
        self.value = value
        self.timestamp = timestamp
        self._subs = {}

    def get(self, **kwargs):
        return self.value

    def subscribe(self, callback, run=True):
        cid = len(self._subs) + 1
        self._subs[cid] = callback
        return cid

    def unsubscribe(self, cid):
        del self._subs[cid]

    def post(self, value, timestamp):
        self.value, self.timestamp = value, timestamp
        for callback in list(self._subs.values()):
            callback(value=value, timestamp=timestamp)


class _Holder:
    pass


def _fake_det_and_motor(position=0.0, t0=100.0):
    det = _Holder()
    det.cam = _Holder()
    det.cam.array_counter = _FakeSignal(0, t0)
    motor = _Holder()
    motor.user_readback = _FakeSignal(position, t0)
    return det, motor


def test_centre_interpolates_between_samples():
    """The position at the exposure's centre time, linear between samples."""
    times = np.array([0.0, 1.0, 2.0])
    positions = np.array([0.0, 0.5, 1.0])
    # Exposure 0.4 s ending at 1.2 s: centre at 1.0 s.
    assert frame_centre_position(1.2, 0.4, times, positions) == 0.5
    assert np.isclose(frame_centre_position(1.5, 0.2, times, positions), 0.7)


def test_centre_holds_outside_the_samples():
    """No update means the motor was at rest: hold, never extrapolate."""
    times = np.array([10.0, 11.0])
    positions = np.array([2.0, 3.0])
    assert frame_centre_position(5.0, 0.1, times, positions) == 2.0
    assert frame_centre_position(20.0, 0.1, times, positions) == 3.0
    assert frame_centre_position(1.0, 0.1, [], []) is None


def test_clock_uses_ioc_timestamps_on_both_sides():
    """Frame end and motor track both come from the signals' own stamps."""
    det, motor = _fake_det_and_motor(position=-0.2, t0=100.0)
    clock = _FrameClock(det, motor)
    try:
        # Motor moving at 0.1 units/s from t=100; updates every 20 ms.
        for k in range(1, 101):
            t = 100.0 + 0.02 * k
            motor.user_readback.post(-0.2 + 0.1 * (t - 100.0), t)
        det.cam.array_counter.post(7, 101.25)  # frame 7 ended at 101.25 s
        t_end = clock.frame_end(7)
        assert t_end == 101.25
        assert clock.frame_end(8) is None
        assert np.isclose(clock.latest_motor_time(), 102.0)
        # 0.2 s exposure: centre at 101.15 s -> -0.2 + 0.115.
        assert np.isclose(clock.centre(t_end, 0.2), -0.085)
    finally:
        clock.close()
    assert not det.cam.array_counter._subs and not motor.user_readback._subs
    clock.close()  # idempotent


def test_clock_ignores_out_of_order_motor_updates():
    """A stale update is dropped rather than unsorting the track."""
    det, motor = _fake_det_and_motor(position=0.0, t0=10.0)
    clock = _FrameClock(det, motor)
    motor.user_readback.post(1.0, 11.0)
    motor.user_readback.post(5.0, 10.5)  # stale: would break np.interp
    assert clock.centre(11.0, 0.0) == 1.0
    clock.close()


class _Run:
    def __init__(self, start):
        self.metadata = {"start": start}


def test_cen_moves_the_motor_not_the_centre_signal(monkeypatch):
    """A fly scan's x is ``<motor>_centre``; cen() must resolve the motor."""
    asked = []

    def _resolve(field):
        asked.append(field)
        return f"device for {field}"

    monkeypatch.setattr(center_maximum, "_resolve_field", _resolve)
    run = _Run(
        {
            "hints": {"dimensions": [(["psic_phi_centre"], "primary")]},
            "fly_axis_fields": {"psic_phi_centre": "psic_phi"},
        }
    )
    assert center_maximum._get_positioner(run) == "device for psic_phi"
    assert center_maximum._scanned_field(run) == "psic_phi_centre"
    # A step scan has no map and is unchanged.
    step = _Run({"hints": {"dimensions": [(["sim_motor"], "primary")]}})
    assert center_maximum._get_positioner(step) == "device for sim_motor"
    assert asked == ["psic_phi", "sim_motor"]
