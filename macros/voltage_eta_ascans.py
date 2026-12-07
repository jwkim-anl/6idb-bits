"""Macro: voltage_eta_ascans.

Same as voltage_eta_scans, but ramps the rp100 outputs between voltage
steps with an ascan (recording counters along the ramp) instead of
jumping with bps.mv.
"""

import numpy as np
import bluesky.plan_stubs as bps


def voltage_eta_ascans(
    out1_start=0,
    out1_stop=-5,
    out2_start=0,
    out2_stop=5,
    voltage_points=5,
    eta_range=1,
    eta_points=101,
    count_time=1,
    ramp_points=101,
    ramp_time=2,
    settle_time=30,
):
    """Ramp rp100 output1/output2 through voltage_points steps; lup eta at each.

    Between steps the voltages are ramped with
    ascan(output1, v1_prev, v1, output2, v2_prev, v2, ramp_points, ramp_time).
    The first ramp starts from the current rp100 setpoints.
    """
    out1_values = np.linspace(out1_start, out1_stop, voltage_points)
    out2_values = np.linspace(out2_start, out2_stop, voltage_points)

    # Start the first ramp from wherever the outputs currently are.
    v1_prev = float((yield from bps.rd(rp100.output1.voltage_pv)))
    v2_prev = float((yield from bps.rd(rp100.output2.voltage_pv)))

    for index, (v1, v2) in enumerate(zip(out1_values, out2_values)):
        v1, v2 = float(v1), float(v2)

        # Skip the ramp if already at the target (e.g. first point).
        if not (np.isclose(v1, v1_prev) and np.isclose(v2, v2_prev)):
            yield from ascan(
                rp100.output1.voltage_pv, v1_prev, v1,
                rp100.output2.voltage_pv, v2_prev, v2,
                ramp_points, ramp_time,
                md={
                    "voltage_point": index,
                    "voltage_ramp": True,
                    "rp100_output1_target": v1,
                    "rp100_output2_target": v2,
                },
            )

        yield from bps.sleep(settle_time)

        yield from lup(
            psic.eta,
            -eta_range,
            eta_range,
            eta_points,
            count_time,
            md={
                "voltage_point": index,
                "rp100_output1_target": v1,
                "rp100_output2_target": v2,
                "hints": {
                    "dimensions": [([psic.eta.name], "primary")]
                },
            },
        )

        v1_prev, v2_prev = v1, v2
