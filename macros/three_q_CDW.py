"""Macro: my_macro."""

import bluesky.plan_stubs as bps


def three_q_CDW():
    """Describe the macro here."""

    yield from mv(psic.h, 0.5, psic.k, -1, psic.l, 7.5)
    yield from lup(psic.eta, -2, 2, 101, 1.0)


    yield from mv(psic.h, 0.5, psic.k, -1, psic.l, 7.5)
    yield from mv(filters.transmission, 9e-1)
    yield from lup(psic.delta, -.5, .5, 51, 1.0)
    yield from maxi(psic.delta, detector='lambda250k_stats3_total', monitor='lambda250k_stats3_total')
    yield from lup(psic.eta, -2, 2, 101, 1.0)
    yield from maxi(psic.eta, detector='lambda250k_stats2_total', monitor='lambda250k_stats2_total')
    yield from lup(psic.eta, -2, 2, 101, 1.0)

    yield from mv(psic.h, 0.5, psic.k, -1, psic.l, 7.5)
    yield from lup(psic.eta, -2, 2, 101, 1.0)


    yield from mv(filters.transmission, 1e-5)
    yield from mv(psic.h, 0, psic.k, 0, psic.l, 6)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from maxi(psic.delta, detector='lambda250k_stats3_total', monitor='lambda250k_stats3_total')
    yield from lup(psic.eta, -1, 1, 81, 1.0)
    yield from maxi(psic.eta, detector='lambda250k_stats4_total', monitor='lambda250k_stats4_total')
    yield from ascan(rp100.output1, 0, -150, rp100.output2, 0, 150, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, -150, 100, rp100.output2, 150, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, 100, 0, rp100.output2, -100, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

    yield from mv(filters.transmission, 1e-4)
    yield from mv(psic.h, 2, psic.k, -1, psic.l, 2)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from maxi(psic.delta, detector='lambda250k_stats3_total', monitor='lambda250k_stats3_total')
    yield from lup(psic.eta, -1, 1, 81, 1.0)
    yield from maxi(psic.eta, detector='lambda250k_stats4_total', monitor='lambda250k_stats4_total')
    yield from ascan(rp100.output1, 0, -150, rp100.output2, 0, 150, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, -150, 100, rp100.output2, 150, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, 100, 0, rp100.output2, -100, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

    yield from mv(filters.transmission, 1e-3)
    yield from mv(psic.h, 0, psic.k, 2, psic.l, 8)
    yield from lup(psic.delta, -0.1, 0.1, 81, 1.0)
    yield from maxi(psic.delta, detector='lambda250k_stats3_total', monitor='lambda250k_stats3_total')
    yield from lup(psic.eta, -1, 1, 81, 1.0)
    yield from maxi(psic.eta, detector='lambda250k_stats4_total', monitor='lambda250k_stats4_total')
    yield from ascan(rp100.output1, 0, -150, rp100.output2, 0, 150, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, -150, 100, rp100.output2, 150, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)
    yield from ascan(rp100.output1, 100, 0, rp100.output2, -100, -100, 401, .5)
    yield from lup(psic.delta, -0.03, 0.03, 81, 1.0)

    yield from close_b_shutter()
