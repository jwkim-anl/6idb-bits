"""Macro: my_macro."""

import bluesky.plan_stubs as bps


def three_q_CDW():
    """Describe the macro here."""

    yield from mv(filters.transmission, 1e-1)
    yield from mv(psic.phi, 0)
    yield from mv(psic.h, 0.996855, psic.k, -0.579985, psic.l, 7.489985)
    yield from lup(psic.eta, -2, 2, 151, 1.0)

    yield from mv(psic.h, 0.441752, psic.k, 0.557311, psic.l, 7.491575)
    yield from lup(psic.eta, -2, 2, 101, 1.0)

    yield from mv(filters.transmission, 1)
    yield from mv(psic.h,-0.469538, psic.k, 1.235628, psic.l, 7.380056)
    yield from lup(psic.eta, -2, 2, 101, 1.0)

    yield from mv(filters.transmission, .24)
    yield from mv(psic.h,-0.495422, psic.k, -0.498277, psic.l, 7.491296)
    yield from lup(psic.eta, -1, 1, 101, 1.0)

    yield from mv(filters.transmission, .5)
    yield from mv(psic.phi, -10)
    yield from mv(psic.h, 0.544016, psic.k, -0.986272, psic.l,7.495037)
    yield from lup(psic.eta, -2, 2, 101, 1.0)

def voltage_dep_demo():
    yield from ascan(rp100.output1.voltage_pv, 0, -10, rp100.output2.voltage_pv, 0, 20, 41, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -10, 0, rp100.output2.voltage_pv, 20, 0, 41, 1)

def voltage_dep():
    yield from ascan(rp100.output1.voltage_pv, 0, 20, rp100.output2.voltage_pv, 0, -10, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 20, 40, rp100.output2.voltage_pv, -10, -20, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 40, 60, rp100.output2.voltage_pv, -20, -30, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 60, 80, rp100.output2.voltage_pv, -30, -40, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 80, 100, rp100.output2.voltage_pv, -40, -50, 40, 1)
    yield from three_q_CDW()

    yield from ascan(rp100.output1.voltage_pv, 100, 80, rp100.output2.voltage_pv, -50, -40, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 80, 60, rp100.output2.voltage_pv, -40, -30, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 60, 40, rp100.output2.voltage_pv, -30, -20, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 40, 20, rp100.output2.voltage_pv, -20, -10, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, 20, 0, rp100.output2.voltage_pv, -10, 0, 40, 1)
    yield from three_q_CDW()

    yield from ascan(rp100.output1.voltage_pv, 0, -10, rp100.output2.voltage_pv, 0, 20, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -10, -20, rp100.output2.voltage_pv, 20, 40, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -20, -30, rp100.output2.voltage_pv, 40, 60, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -30, -40, rp100.output2.voltage_pv, 60, 80, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -40, -50, rp100.output2.voltage_pv, 80, 100, 40, 1)
    yield from three_q_CDW()

    yield from ascan(rp100.output1.voltage_pv, -50, -40, rp100.output2.voltage_pv, 100, 80, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -40, -30, rp100.output2.voltage_pv, 80, 60, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -30, -20, rp100.output2.voltage_pv, 60, 40, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -20, -10, rp100.output2.voltage_pv, 40, 20, 40, 1)
    yield from three_q_CDW()
    yield from ascan(rp100.output1.voltage_pv, -10, 0, rp100.output2.voltage_pv, 20, 0, 40, 1)
    yield from three_q_CDW()
    yield from cen(psic.delta, detector='lambda250k_stats3_total')
def latticepeaks():
    yield from mv(filters.transmission, 1e-4)
    yield from mv(psic.h, 0, psic.k, 0, psic.l, 6)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 0, -50, rp100.output2.voltage_pv, 0, 100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, -50, 100, rp100.output2.voltage_pv, 100, -50, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 100, 0, rp100.output2.voltage_pv, -50, 0, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

    yield from mv(filters.transmission, 1e-4)
    yield from mv(psic.h, 2, psic.k, -1, psic.l, 2)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 0, -50, rp100.output2.voltage_pv, 0, 100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, -50, 100, rp100.output2.voltage_pv, 100, -50, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 100, 0, rp100.output2.voltage_pv, -50, 0, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

    yield from mv(filters.transmission, 1e-3)
    yield from mv(psic.h, 0, psic.k, 2, psic.l, 8)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 0, -50, rp100.output2.voltage_pv, 0, 100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, -50, 100, rp100.output2.voltage_pv, 100, -50, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1.voltage_pv, 100, 0, rp100.output2.voltage_pv, -50, 0, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

def runsequence():
    yield from voltage_dep()
    yield from latticepeaks()
