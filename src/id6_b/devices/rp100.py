"""
Razorbill RP100 strain cell power supply.

Two independent outputs (``output1``, ``output2``), each with a slew rate, a
read-only voltage readback, and the two inputs of the IOC's
``VoltageLimitN`` calc record: ``voltage_pv`` (input A) and ``temperature``
(input B). Ported from ``bluesky/xraytube/devices/rp100powersupply.py``.
"""

from ophyd import Component
from ophyd import Device
from ophyd import EpicsSignal
from ophyd import EpicsSignalRO


class RP100Output1(Device):
    """RP100 output 1."""

    slew = Component(EpicsSignal, "rOutput1_Slew", write_pv="wOutput1_Slew")
    voltage = Component(EpicsSignalRO, "rOutput1_Voltage")
    voltage_pv = Component(EpicsSignal, "VoltageLimit1.A")
    temperature = Component(
        EpicsSignal, "VoltageLimit1.B", write_pv="VoltageLimit1.INPB"
    )


class RP100Output2(Device):
    """RP100 output 2."""

    slew = Component(EpicsSignal, "rOutput2_Slew", write_pv="wOutput2_Slew")
    voltage = Component(EpicsSignalRO, "rOutput2_Voltage")
    voltage_pv = Component(EpicsSignal, "VoltageLimit2.A")
    temperature = Component(
        EpicsSignal, "VoltageLimit2.B", write_pv="VoltageLimit2.INPB"
    )


class RP100Device(Device):
    """Razorbill RP100 strain cell power supply."""

    output1 = Component(RP100Output1, "")
    output2 = Component(RP100Output2, "")
