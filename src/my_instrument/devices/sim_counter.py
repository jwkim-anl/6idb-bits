"""A simulated point detector that the scan plans, counters() and the GUI accept.

``ophyd.sim.noisy_det`` cannot be used with ``local_scans``: those plans set
``preset_monitor`` on every detector (``plans/local_preprocessors.py``), and
``counters()`` and the GUI's Detectors tab need ``plot_options`` /
``select_plot`` / ``plot_signals``.  :class:`SimCounter` implements that whole
interface on soft signals, so a template session with no IOCs at all can be
driven end to end -- ``counters()``, the Scan tab, a scan, ``cen()``.

It reads a Gaussian peak in the position of one motor, found by name in
``oregistry`` at each trigger, plus a flat background channel::

    my_instrument.devices.sim_counter.SimCounter:
    - name: sim_counter
      motor_name: sim_motor
      labels: ["detector", "detectors", "simulator"]

Copy :meth:`SimCounter.plot_options`, :meth:`~SimCounter.select_plot` and
:attr:`~SimCounter.plot_signals` when giving a real detector the same
interface.
"""

import math
import random
import threading

from apsbits.core.instrument_init import oregistry
from ophyd import Component
from ophyd import Device
from ophyd import Kind
from ophyd import Signal
from ophyd.status import DeviceStatus

#: Longest a simulated count is allowed to take, in seconds, whatever
#: ``preset_monitor`` says -- a typo of 100 for 1.00 should not stall a demo.
MAX_COUNT_TIME = 5.0


class SimCounter(Device):
    """Simulated counter: a Gaussian peak in one motor, plus a background."""

    preset_monitor = Component(Signal, value=1.0, kind="config")
    peak = Component(Signal, value=0.0, kind="hinted")
    background = Component(Signal, value=0.0, kind="normal")

    #: Channel label -> component attribute, for the counters interface.
    CHANNELS = {"Peak": "peak", "Background": "background"}

    def __init__(
        self,
        *args,
        motor_name="sim_motor",
        center=0.0,
        sigma=0.5,
        amplitude=1e5,
        background_rate=50.0,
        **kwargs,
    ):
        """Simulate a peak at *center* (width *sigma*) in *motor_name*."""
        super().__init__(*args, **kwargs)
        self.motor_name = motor_name
        self.center = float(center)
        self.sigma = float(sigma)
        self.amplitude = float(amplitude)
        self.background_rate = float(background_rate)

    def _motor_position(self):
        motor = oregistry.find(self.motor_name, allow_none=True)
        try:
            return float(motor.position)
        except Exception:
            return self.center + 10 * self.sigma  # off the peak

    def trigger(self):
        """Count for ``preset_monitor`` seconds (capped), then post the values."""
        seconds = max(0.0, min(float(self.preset_monitor.get()), MAX_COUNT_TIME))
        x = self._motor_position()
        rate = self.amplitude * math.exp(-0.5 * ((x - self.center) / self.sigma) ** 2)
        scale = max(seconds, 1e-3)
        status = DeviceStatus(self)

        def _finish():
            # Poisson-like noise on the counts, so cen()/com() have work to do.
            for signal, mean in (
                (self.peak, (rate + self.background_rate) * scale),
                (self.background, self.background_rate * scale),
            ):
                signal.put(max(0.0, random.gauss(mean, math.sqrt(max(mean, 1.0)))))
            status.set_finished()

        threading.Timer(seconds, _finish).start()
        return status

    # -- the interface counters() and the Detectors tab use ------------------

    @property
    def plot_options(self):
        """Channel labels offered by ``counters()``."""
        return list(self.CHANNELS)

    @property
    def plot_signals(self):
        """Channel label -> signal, for the GUI's Detectors tab."""
        return {label: getattr(self, attr) for label, attr in self.CHANNELS.items()}

    def select_plot(self, channels):
        """Hint the chosen channels; the others stay read but unplotted."""
        for label, signal in self.plot_signals.items():
            signal.kind = Kind.hinted if label in channels else Kind.normal
