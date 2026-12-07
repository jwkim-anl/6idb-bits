"""Macro: my_macro."""

import bluesky.plan_stubs as bps


def my_macro():
    """Repeat pre-edge HK/K scans with a common 0.005 r.l.u. step."""

    count_time = 20.0
    wait_after_scan = 30.0
    common_step = 1 / 200  # 0.005 r.l.u.

    def points(start, stop):
        """Number of points, including both endpoints."""
        intervals = round(abs(stop - start) / common_step)
        return intervals + 1

    def hk_scan(h_start, h_stop, k_start, k_stop):
        """Coupled relative H/K scan with equal-magnitude steps."""
        h_points = points(h_start, h_stop)
        k_points = points(k_start, k_stop)

        if h_points != k_points:
            raise ValueError(
                "H and K ranges do not have equal interval counts: "
                f"H={h_points}, K={k_points}"
            )

        yield from lup(
            psic.h, h_start, h_stop,
            psic.k, k_start, k_stop,
            h_points, count_time,
        )
        yield from bps.sleep(wait_after_scan)

    def k_scan(k_start, k_stop):
        """Relative K scan using the common step size."""
        yield from lup(
            psic.k,
            k_start,
            k_stop,
            points(k_start, k_stop),
            count_time,
        )
        yield from bps.sleep(wait_after_scan)

    # Use constant-phi geometry.
    psic.core.mode = "constant_phi_vertical"

    # Move to the pre-edge energy.
    yield from bps.mv(energy, 6.701)

    # ============================================================
    # phi = -90 degrees
    # ============================================================
    psic.core.presets = {
        "mu": 0.0,
        "phi": -90.0,
        "nu": 0.0,
    }

    # First move to a known, mechanically safe real-angle position.
    yield from bps.mv(psic.phi, -90.0)
    yield from bps.mv(
        psic.chi, 89.48,
        psic.eta, 7.6221,
        psic.delta, 16.0167,
    )

    # 171 points
    yield from br(0, 0, 0.5974)
    yield from k_scan(0.1, -0.75)

    # 301 points
    yield from br(0, 0, 1.19)
    yield from k_scan(0.1, -1.4)

    # 401 points
    yield from br(0, 0, 1.79)
    yield from k_scan(0.1, -1.9)

    # 221 points
    yield from br(0, 0, 2.38)
    yield from k_scan(0.1, -1.0)

    # ============================================================
    # phi = -45 degrees
    # ============================================================
    psic.core.presets = {
        "mu": 0.0,
        "phi": -45.0,
        "nu": 0.0,
    }

    # First move to a known, mechanically safe real-angle position.
    yield from bps.mv(psic.phi, -45.0)
    yield from bps.mv(
        psic.chi, 89.90,
        psic.eta, 7.3697,
        psic.delta, 16.0167,
    )

    # 141 points
    yield from br(0, 0, 0.5974)
    yield from hk_scan(-0.1, 0.6, 0.1, -0.6)

    # 261 points
    yield from br(0, 0, 1.19)
    yield from hk_scan(-0.1, 1.2, 0.1, -1.2)

    # 261 points
    yield from br(0, 0, 1.79)
    yield from hk_scan(-0.1, 1.2, 0.1, -1.2)

    # 171 points
    yield from br(0, 0, 2.38)
    yield from hk_scan(-0.1, 0.75, 0.1, -0.75)
