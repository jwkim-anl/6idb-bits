"""
Andeen-Hagerling AH2700A capacitance bridge.

Read-only capacitance and loss channels. Instantiate with prefix
``"6idb1:AH2700A:1:"``.
"""

from ophyd import Component
from ophyd import Device
from ophyd import EpicsSignalRO


class AH2700ADevice(Device):
    """Andeen-Hagerling AH2700A capacitance bridge."""

    capacitance = Component(EpicsSignalRO, "CAP")
    loss = Component(EpicsSignalRO, "LOSS")
