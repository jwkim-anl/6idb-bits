"""Macro: nno0_energy_temperature.

Load with   %run -i macros/nno0_energy_temperature.py
Then run    RE(nno0_energy_temperature())

Sequence
--------
A  6.724 keV, parked angles              6 x eta rock         ~4.4 h
B  6.704 keV, scan-219 angles            6 x eta rock         ~4.4 h
C  6.724 keV, parked angles              DISABLED (RUN_BLOCK_C)
D  5, 3, 2, 1.75, 2.5 K at 6.724 keV     10 min soak then
                                         6 x eta rock each   ~22.8 h
E  fixQ energy scan 6.739 -> 6.709       8 passes             ~4.5 h
                                                    TOTAL    ~36.1 h

Measured timing (scans 211-219, 41 points at 60 s): a run spans 42.4 min and
the gap to the next is 66 s, so one repeat costs 43.5 min.  Block D is 30 of
those 43.5 min rocks, which is where most of the 36 h goes.

Both angle sets are the SAME hkl (0.4984, 0.5040, 1.7823); delta and eta
differ only because the wavelength does.  They are moved as real angles, not
through the UB, exactly as in the macro this is based on.

Block C is disabled, so nothing between block B and block D returns the
energy to 6.724; block D sets D_ENERGY itself rather than inheriting.
"""

import bluesky.plan_stubs as bps

# --------------------------------------------------------------- settings

COUNT_TIME = 60.0          # s per point
REPEATS = 6                # repeats in blocks A and B (and C, if enabled)
T_REPEATS = 6              # eta rocks at each temperature in block D
SOAK = 600.0               # s to thermalise after each temperature step
ETA_HALF_RANGE = 1.0       # eta rock is +/- this
ETA_POINTS = 41

RUN_BLOCK_C = False        # the 6.724 keV return block; was deleted by hand

#: Beam energy for the temperature series.  6.724 repeats the block-A
#: condition cold; 6.704 would keep block D on the energy block B ended at.
#: Set explicitly, because with block C disabled nothing else returns to
#: 6.724 and block D would otherwise inherit 6.704 from block B.
D_ENERGY = 6.724

#: Parked real angles per energy.  Both are the hkl (0.4984, 0.5040, 1.7823).
ANGLES = {
    6.724: dict(delta=53.615703227656255, eta=4.43359125,
                chi=88.46812499999993, phi=-45.0),
    # scan 219 (2026-11-24 12:57), centre of its eta rock
    6.704: dict(delta=53.788578, eta=4.519969,
                chi=88.468125, phi=-45.0),
}

#: fixQ energy scan.
E_START, E_STOP, E_STEP = 6.739, 6.709, 0.001
E_POINTS = round(abs(E_STOP - E_START) / E_STEP) + 1       # 31
E_PASSES = 8                                               # ~4.5 h

#: Temperatures for block D, in the order they are visited.  Note the last
#: step WARMS from 1.75 K back to 2.5 K.
TEMPERATURES = (5.0, 3.0, 2.0, 1.75)


# ------------------------------------------------------------------ plan

def nno0_energy_temperature():
    """Energy pair, then a temperature series, then a fixQ energy scan."""

    def move_to_angles(delta, eta, chi, phi):
        """Move directly to recorded real angles without using UB."""
        # Establish phi first, then position delta, eta, and chi together.
        yield from bps.mv(psic.phi, phi)
        yield from bps.mv(
            psic.delta, delta,
            psic.eta, eta,
            psic.chi, chi,
        )

    def eta_rock(n_repeats, label):
        """n_repeats of the standard +/-1 deg eta rock."""
        for repeat in range(n_repeats):
            print(f"{label}: repeat {repeat + 1}/{n_repeats}")
            yield from lup(
                psic.eta,
                -ETA_HALF_RANGE,
                ETA_HALF_RANGE,
                ETA_POINTS,
                COUNT_TIME,
            )

    def go_to(energy_keV):
        """Set the beam energy and park on that energy's recorded angles."""
        print(f"--- moving to {energy_keV} keV and its parked angles")
        yield from bps.mv(energy, energy_keV)
        yield from move_to_angles(**ANGLES[energy_keV])

    # ============================================================
    # A: 6.724 keV, 6 repeats          ~4.4 h
    # ============================================================
    yield from go_to(6.724)
    yield from eta_rock(REPEATS, "A (6.724 keV)")

    # ============================================================
    # B: 6.704 keV, scan-219 angles, 6 repeats          ~4.4 h
    # ============================================================
    yield from go_to(6.704)
    yield from eta_rock(REPEATS, "B (6.704 keV)")

    # ============================================================
    # D: temperature series at 6.724 keV          ~22.8 h
    # ============================================================
    yield from go_to(6.724)
    for setpoint in [5, 3, 2, 1.75]:
        print(f"--- D: setting {setpoint} K, soaking {SOAK / 60:.0f} min")
        yield from bps.mv(temp340.control.setpoint, setpoint)
        yield from bps.sleep(600)
        yield from eta_rock(T_REPEATS, f"D ({setpoint} K, {D_ENERGY} keV)")

    # ============================================================
    # E: fixQ energy scan, 8 passes          ~4.5 h
    # fixQ holds the hkl read back from the CURRENT angles, so parking by
    # angle above is enough -- no br() is needed first.  Runs at whatever
    # temperature block D finished on (TEMPERATURES[-1]).
    # ============================================================
    print(f"--- E: {E_PASSES} x fixQ energy scan "
          f"{E_START} -> {E_STOP} keV, {E_POINTS} points, "
          f"at {TEMPERATURES[-1]} K")
    for scan_pass in range(E_PASSES):
        print(f"E: energy pass {scan_pass + 1}/{E_PASSES}")
        yield from ascan(
            energy, E_START, E_STOP,
            E_POINTS,
            COUNT_TIME,
            fixq=True,
        )

    yield from go_to(6.724)
    for setpoint in [2.5]:
        print(f"--- D: setting {setpoint} K, soaking {SOAK / 60:.0f} min")
        yield from bps.mv(temp340.control.setpoint, setpoint)
        yield from bps.sleep(600)
        yield from eta_rock(T_REPEATS, f"D ({setpoint} K, {D_ENERGY} keV)")
    print("macro finished")
