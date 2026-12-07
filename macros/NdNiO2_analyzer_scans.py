"""Macro: repeat_l_scans."""

import bluesky.plan_stubs as bps


def repeat_l_scans():
    """Seven L scans, each 61 points with ΔL = 0.005."""

    count_time = 80.0
    points = 31

    def l_scan(h, k, l_start, l_stop):
        """Move to the center, then scan L with 61 points."""
        l_center = (l_start + l_stop) / 2

        yield from br(h, k, l_center)
        yield from ascan(
            psic.l,
            l_start,
            l_stop,
            points,
            count_time,
        )

    psic.core.mode = "constant_phi_vertical"

    # ============================================================
    # phi = -90 degrees
    # ============================================================
    psic.core.presets = {
        "mu": 0.0,
        "phi": -90.0,
        "nu": 0.0,
    }

    # Physically establish the constant real axes first.
    yield from bps.mv(
        psic.mu, 0.0,
        psic.phi, -90.0,
        psic.nu, 0.0,
        psic.eta, 8,
        psic.delta, 21,
        psic.chi, 129
    )

    # Same H/K as scan 121.
    yield from l_scan(0.0, -0.5, 0.44, 0.74)
    yield from l_scan(0.0, -0.5, 1.04, 1.34)


    # ============================================================
    # phi = -45 degrees
    # ============================================================
    psic.core.presets = {
        "mu": 0.0,
        "phi": -45.0,
        "nu": 0.0,
    }



    # Same H/K as scans 132–134.
    h132 = 0.500102442456
    k132 = -0.501918238080


    yield from bps.mv(
        psic.mu, 0.0,
        psic.phi, -45.0,
        psic.nu, 0.0,
        psic.eta, 10,
        psic.delta, 25,
        psic.chi, 140,
    )

    yield from l_scan(h132, k132, 0.44, 0.74)
    yield from l_scan(h132, k132, 1.04, 1.34)
    yield from l_scan(h132, k132, 1.64, 1.94)




    # Physically establish the constant real axes first.
    yield from bps.mv(
        psic.mu, 0.0,
        psic.phi, -45.0,
        psic.nu, 0.0,
        psic.eta, 7.5,
        psic.delta, 15,
        psic.chi, 90,
    )

    # Same H/K as scan 140.
    h140 = -0.001520155512
    k140 = -0.003227247902

    yield from l_scan(h140, k140, 0.44, 0.74)
    yield from l_scan(h140, k140, 1.64, 1.94)
