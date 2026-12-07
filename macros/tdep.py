"""Macro: my_macro."""

import bluesky.plan_stubs as bps
import numpy as np

def tdep():

    """Describe the macro here."""
    
    for i in np.arange(175,200,.5):
        yield from bps.mv(temp340.control, i)
        yield from count(200,2)

        yield from bps.mv(cryo.z, -1.464148e-04*i**2 + 5.141300e-02*i - 6.146846)
        
        yield from lup(psic_psi.eta, -1, 1, 151, 2)
    
    yield from ascan(rp100.output1.voltage_pv, -20, 0, rp100.output2.voltage_pv, 100, 0, 101, 1)
    yield from close_b_shutter()
