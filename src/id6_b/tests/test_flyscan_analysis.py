"""Tests for ``utils/flyscan_analysis.py`` and ``utils/flyscan_repair.py``.

No IOC, no RunEngine: an area-detector file is written with h5py in the
Lambda's layout, and the run is a duck-typed stand-in.
"""

import h5py
import numpy as np
import pytest

from id6_b.utils import flyscan_analysis as fa
from id6_b.utils.flyscan_repair import ad_frame_count

T0 = 1.79e9  # Unix time of the first motor sample
VELOCITY = 0.5  # units/s
N_FRAMES = 40
PERIOD = 0.1
#: A Lambda-style UniqueId: a running counter far past the file's length.
UID0 = 3_511_869


class _Stream:
    def __init__(self, data):
        self._data = data

    def read(self):
        return self._data


class _Run:
    def __init__(self, start, streams):
        self.metadata = {"start": start}
        for name, data in streams.items():
            setattr(self, name, _Stream(data))


def _make(tmp_path, direction=1):
    """An AD file plus a run whose motor flies 0 -> 1 (or 1 -> 0)."""
    p_start, p_end = (0.0, 1.0) if direction > 0 else (1.0, 0.0)
    # Motor sampled at 50 Hz from 1 s before p_start to 1 s past p_end.
    motor_t = T0 + np.arange(0, 4.0 + 1e-9, 0.02)
    motor_pos = p_start - direction * VELOCITY + direction * VELOCITY * (motor_t - T0)
    # Frames from t=0.5 s (before the range) for N_FRAMES periods, stamped at
    # end of exposure.
    frame_t = T0 + 0.5 + PERIOD * (np.arange(N_FRAMES) + 1)
    ad_file = tmp_path / "lambda" / "scan_00007.h5"
    ad_file.parent.mkdir()
    with h5py.File(ad_file, "w") as f:
        f[fa.IMAGE_DSET] = np.arange(N_FRAMES, dtype="uint32")[:, None, None] * np.ones(
            (1, 4, 6), dtype="uint32"
        )
        f[fa.TIMESTAMP_DSET] = frame_t - fa.EPICS_EPOCH_OFFSET_S
        f[fa.UNIQUE_ID_DSET] = UID0 + np.arange(N_FRAMES)
    run = _Run(
        dict(
            flymotor_name="m1",
            p_start=p_start,
            p_end=p_end,
            t_acquire=PERIOD,
            t_period=PERIOD,
        ),
        {"m1_monitor": {"time": motor_t, "m1": motor_pos}},
    )
    return run, ad_file


@pytest.mark.parametrize("direction", [1, -1])
def test_pairing_numbers_frames_by_row(tmp_path, direction):
    """Frames are indexed by row, not by the Lambda's running UniqueId."""
    run, ad_file = _make(tmp_path, direction)
    df = fa.pair_frames_to_positions_from_ad_file(run, str(ad_file))

    assert len(df) > 0
    # image_number is the 1-based row, whatever the IOC's UniqueId says.
    rows = df["image_number"].to_numpy() - 1
    assert rows.min() >= 0 and rows.max() < N_FRAMES
    np.testing.assert_array_equal(df["unique_id"].to_numpy(), UID0 + rows)
    # Every kept frame overlaps the range, and they run in the scan direction.
    pos = df["position_start_acquire"].to_numpy()
    assert np.all(np.diff(pos) * direction > 0)
    assert pos.min() > -0.1 and pos.max() < 1.1
    # Frames entirely before the range (the run-up) are dropped.
    assert rows.min() > 0


def test_write_flyscan_data_slices_the_right_rows(tmp_path):
    """The virtual dataset picks exactly the paired rows, by relative path."""
    run, ad_file = _make(tmp_path)
    df = fa.pair_frames_to_positions_from_ad_file(run, str(ad_file))
    master = tmp_path / "master" / "scan_00007_master.hdf"
    master.parent.mkdir()
    with h5py.File(master, "w") as f:
        f.create_group("entry")

    fa.write_flyscan_data(
        str(master), str(ad_file), df, n_frames_expected=ad_frame_count(ad_file)
    )

    with h5py.File(master, "r") as f:
        g = f["/entry/flyscan_data"]
        assert f["/entry"].attrs["default"] == "flyscan_data"
        assert g.attrs["n_frames_expected"] == N_FRAMES
        # The virtual dataset is stored relative to the master's folder.
        assert g["data"].virtual_sources()[0].file_name == "../lambda/scan_00007.h5"
        data = g["data"][()]
        idx = g["frame_index"][()]
        # Each image holds its own row number, so this checks the slicing.
        np.testing.assert_array_equal(data[:, 0, 0], idx)
        np.testing.assert_array_equal(g["unique_id"][()], UID0 + idx)


def test_grid_pairs_each_line_on_its_own(tmp_path):
    """A 3-line snake: each line's frames get that line's positions and step."""
    v, gap, n = 0.5, 3.0, 25  # units/s, s between line starts, frames per line
    motor_t, motor_pos, frame_t, t_starts = [], [], [], []
    for k in range(3):
        t0 = T0 + k * gap
        t_starts.append(t0)
        lo, hi = (0.0, 1.0) if k % 2 == 0 else (1.0, 0.0)
        sign = 1 if k % 2 == 0 else -1
        # At rest at the run-up for 0.3 s, then moving through the range.
        motor_t.append(t0 - 0.5)
        motor_pos.append(lo - sign * 0.15)
        tt = t0 + 0.3 + np.arange(0, 2.6, 0.02)
        motor_t += list(tt)
        motor_pos += list(lo - sign * 0.15 + sign * v * (tt - t0 - 0.3))
        frame_t += list(t0 + 0.1 * (np.arange(n) + 1))
    frame_t = np.array(frame_t)
    ad_file = tmp_path / "grid.h5"
    with h5py.File(ad_file, "w") as f:
        f[fa.IMAGE_DSET] = np.zeros((frame_t.size, 2, 2), dtype="uint32")
        f[fa.TIMESTAMP_DSET] = frame_t - fa.EPICS_EPOCH_OFFSET_S
        f[fa.UNIQUE_ID_DSET] = UID0 + np.arange(frame_t.size)
    run = _Run(
        dict(
            flymotor_name="m1",
            step_motor_name="m2",
            p_start=0.0,
            p_end=1.0,
            t_acquire=0.1,
            t_period=0.1,
        ),
        {
            "m1_monitor": {"time": np.array(motor_t), "m1": np.array(motor_pos)},
            "fly_lines": {
                "fly_line": np.arange(3),
                "fly_line_t_start": np.array(t_starts),
                "fly_line_t_end": np.array(t_starts) + 2.8,
                "fly_line_p_start": np.array([0.0, 1.0, 0.0]),
                "fly_line_p_end": np.array([1.0, 0.0, 1.0]),
                "m2": np.array([-1.0, 0.0, 1.0]),
            },
        },
    )

    df = fa.pair_frames_to_positions_from_ad_file(run, str(ad_file))

    assert set(df["line"]) == {0, 1, 2}
    for k, sign in ((0, 1), (1, -1), (2, 1)):
        part = df[df["line"] == k]
        rows = part["image_number"].to_numpy() - 1
        # Frames belong to their own line's block of rows...
        assert rows.min() >= k * n and rows.max() < (k + 1) * n
        # ...run in that line's direction, inside the range...
        pos = part["position_start_acquire"].to_numpy()
        assert np.all(np.diff(pos) * sign > 0)
        assert pos.min() > -0.1 and pos.max() < 1.1
        # ...and carry that line's step position.
        assert set(part["step_position"]) == {k - 1.0}


@pytest.mark.parametrize("phase", [0.0, 0.25, 0.5, 0.75, 0.99])
def test_exactly_num_frames_per_line_whatever_the_phase(tmp_path, phase):
    """N frames per line, however the frames fall against the positions.

    No hardware trigger, so the frames' phase is random; selecting by
    exposure start gave N or N - 1.  Selecting by exposure centre within
    half a step of [p_start, p_end] gives N.
    """
    n, period, v = 11, 0.2, 0.25  # frames, s, units/s -> step 0.05
    p0, p1 = 0.75, 1.25
    t0 = T0 + 1.0
    # Motor: at rest at the run-up, then constant speed through the range.
    tt = t0 + np.arange(0, 4.0, 0.01)
    runup = p0 - 0.15
    motor_t = np.concatenate([[T0], tt])
    motor_pos = np.concatenate([[runup], runup + v * (tt - t0)])
    # Frames every period, offset by `phase` of a period; stamped at the end
    # of a full-period exposure.
    starts = t0 + (np.arange(25) + phase) * period
    frame_t = starts + period
    ad_file = tmp_path / "phase.h5"
    with h5py.File(ad_file, "w") as f:
        f[fa.IMAGE_DSET] = np.zeros((frame_t.size, 2, 2), dtype="uint32")
        f[fa.TIMESTAMP_DSET] = frame_t - fa.EPICS_EPOCH_OFFSET_S
        f[fa.UNIQUE_ID_DSET] = UID0 + np.arange(frame_t.size)
    run = _Run(
        dict(
            flymotor_name="m1",
            p_start=p0,
            p_end=p1,
            t_acquire=period,
            t_period=period,
            num_frames=n,
        ),
        {
            "m1_monitor": {"time": motor_t, "m1": motor_pos},
            "fly_lines": {
                "fly_line": np.arange(1),
                "fly_line_t_start": np.array([T0 + 0.5]),
                "fly_line_t_end": np.array([t0 + 3.9]),
                "fly_line_p_start": np.array([p0]),
                "fly_line_p_end": np.array([p1]),
            },
        },
    )

    df = fa.pair_frames_to_positions_from_ad_file(run, str(ad_file))

    centre = 0.5 * (df["position_start_acquire"] + df["position_end_acquire"])
    assert len(df) == n
    assert centre.min() >= p0 - 0.025 and centre.max() < p1 + 0.025
