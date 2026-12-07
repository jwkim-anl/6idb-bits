"""Macro: my_macro."""

import bluesky.plan_stubs as bps


def my_macro():
    """Fixed-step HK/K scans with 20 s points and nominal 10 h duration."""

    count_time = 20.0
    wait_after_scan = 60.0
    common_step = 1 / 200  # 0.005 r.l.u.

    def points(start, stop):
        """Number of points including both endpoints."""
        return round(abs(stop - start) / common_step) + 1

    def hk_scan(h_start, h_stop, k_start, k_stop):
        # Check that H and K have the same number of intervals.
        h_points = points(h_start, h_stop)
        k_points = points(k_start, k_stop)

        if h_points != k_points:
            raise ValueError(
                f"H and K ranges do not have equal interval counts: "
                f"H={h_points}, K={k_points}"
            )

        yield from lup(
            psic.h, h_start, h_stop,
            psic.k, k_start, k_stop,
            h_points, count_time,
        )
        yield from bps.sleep(wait_after_scan)

    def k_scan(k_start, k_stop):
        yield from lup(
            psic.k, k_start, k_stop,
            points(k_start, k_stop), count_time,
        )
        yield from bps.sleep(wait_after_scan)

    # Use constant-phi geometry.
    psic.core.mode = "constant_phi_vertical"

    # ------------------------------------------------------------
    # phi = -45 degrees
    # ------------------------------------------------------------
    psic.core.presets = {
        "mu": 0.0,
        "phi": -45.0,
        "nu": 0.0,
    }

    # 127 points
    yield from br(0, 0, 0.5974)
    yield from hk_scan(-0.1, 0.6, 0.1, -0.6)

    # 235 points
    yield from br(0, 0, 1.19)
    yield from hk_scan(-0.1, 1.2, 0.1, -1.2)

    # 235 points
    yield from br(0, 0, 1.79)
    yield from hk_scan(-0.1, 1.2, 0.1, -1.2)

    # 154 points
    yield from br(0, 0, 2.38)
    yield from hk_scan(-0.1, 0.75, 0.1, -0.75)

    # ------------------------------------------------------------
    # phi = -90 degrees
    # ------------------------------------------------------------
    psic.core.presets = {
        "mu": 0.0,
        "phi": -90.0,
        "nu": 0.0,
    }

    # 154 points
    yield from br(0, 0, 0.5974)
    yield from k_scan(0.1, -0.75)

    # 271 points
    yield from br(0, 0, 1.19)
    yield from k_scan(0.1, -1.4)

    # 361 points
    yield from br(0, 0, 1.79)
    yield from k_scan(0.1, -1.9)

    # 199 points
    yield from br(0, 0, 2.38)
    yield from k_scan(0.1, -1.0)
