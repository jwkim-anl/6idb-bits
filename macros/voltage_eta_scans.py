"""Macro: my_macro."""

import numpy as np
import bluesky.plan_stubs as bps


def voltage_eta_scans(
    out1_start=-50,
    out1_stop=100,
    out2_start=100,
    out2_stop=-50,
    voltage_points=10,
    eta_range=1,
    eta_points=71,
    count_time=2,
):
    out1_values = np.linspace(out1_start, out1_stop, voltage_points)
    out2_values = np.linspace(out2_start, out2_stop, voltage_points)

    for index, (v1, v2) in enumerate(zip(out1_values, out2_values)):
        yield from bps.mv(
            rp100.output1.voltage_pv, float(v1),
            rp100.output2.voltage_pv, float(v2),
        )

        yield from bps.sleep(20)

        yield from lup(
            psic.eta,
            -eta_range,
            eta_range,
            eta_points,
            count_time,
            md={
                "voltage_point": index,
                "rp100_output1_target": float(v1),
                "rp100_output2_target": float(v2),
                "hints": {
                    "dimensions": [([psic.eta.name], "primary")]
                },
            },
        )
