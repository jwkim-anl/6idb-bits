"""Macro: my_macro."""

import bluesky.plan_stubs as bps


def strainloop():
    """Describe the macro here."""
    yield from voltage_eta_ascans(out1_start=0, out1_stop=100,out2_start=0,out2_stop=-40,
                                    voltage_points=3,eta_range=1,eta_points=101,count_time=3,
                                    ramp_points=101,ramp_time=3,settle_time=30)
    yield from voltage_eta_ascans(out1_start=100, out1_stop=-40,out2_start=-40,out2_stop=100,
                                    voltage_points=6,eta_range=1,eta_points=101,count_time=3,
                                    ramp_points=101,ramp_time=3,settle_time=30)
    yield from voltage_eta_ascans(out1_start=-40, out1_stop=0,out2_start=100,out2_stop=0,
                                    voltage_points=3,eta_range=1,eta_points=101,count_time=3,
                                    ramp_points=101,ramp_time=3,settle_time=30)
