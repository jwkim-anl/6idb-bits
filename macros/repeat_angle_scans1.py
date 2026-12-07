"""Macro: repeat_angle_scans."""

import bluesky.plan_stubs as bps


def repeat_angle_scans():
    """Repeat three eta-scan types for approximately 2–3 hours each."""

    count_time = 60.0

    def move_to_angles(delta, eta, chi, phi):
        """Move directly to recorded real angles without using UB."""

        # Establish phi first, then position delta, eta, and chi together.
        yield from bps.mv(psic.phi, phi)
        yield from bps.mv(
            psic.delta, delta,
            psic.eta, eta,
            psic.chi, chi,
        )

    # ============================================================
    # Type 3: repeats at (0.5,0.5,1.5) = ubr(0.498400, 0.503997, 1.782299)
    # Three repeats: approximately 2 h 10 min including overhead
    # ============================================================

    #  Move beam energy to 8.724 keV.
    yield from bps.mv(energy, 6.724)


    yield from move_to_angles(
        delta=53.615703227656255,
        eta=4.43359125,
        chi=88.46812499999993,
        phi=-45.0,
    )

    for repeat in range(5):
        print(f"(0.5,0.5,1.5) scan: repeat {repeat + 1}/3")
        yield from lup(
            psic.eta,
            -1.0,
            1.0,
            41,
            count_time,
        )
