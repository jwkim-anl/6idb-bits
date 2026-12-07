"""A scan of one hkl axis holds the others at their readbacks, not old targets."""

import pytest

hklpy2 = pytest.importorskip("hklpy2")

from bluesky import RunEngine  # noqa: E402
from bluesky import plan_stubs as bps  # noqa: E402
from bluesky import plans as bp  # noqa: E402

from my_instrument.devices.diffractometer import sim_creator  # noqa: E402

REALS = dict(mu=None, eta=None, chi=None, phi=None, nu=None, delta=None)


@pytest.fixture
def sim():
    """E6C simulator, sent to (1 0 0) and then moved off it by its angles."""
    dev = sim_creator(name="sim", geometry="E6C", reals=REALS)
    dev.add_sample("cubic", 4.0)
    RE = RunEngine({})
    RE(bps.mv(dev.h, 1, dev.k, 0, dev.l, 0))
    RE(bps.mv(dev.eta, dev.eta.position + 3, dev.delta, dev.delta.position + 3))
    return dev, RE


def _hkl_events(dev, RE, plan):
    rows = []

    def collect(name, doc):
        if name == "event":
            rows.append([doc["data"][f"{dev.name}_{a}"] for a in "hkl"])

    RE(plan, collect)
    return rows


def test_rel_scan_keeps_other_axes_at_readback(sim):
    """The bug: l snapped back to its last commanded target (0)."""
    dev, RE = sim
    l_now = dev.position.l
    assert abs(l_now) > 1e-3  # the angle move really did change l

    rows = _hkl_events(dev, RE, bp.rel_scan([dev], dev.h, -0.01, 0.01, 3))

    for _h, _k, l_value in rows:
        assert l_value == pytest.approx(l_now, abs=1e-4)


def test_multi_axis_move_uses_every_commanded_value(sim):
    """The second set of mv(h, k) must not overwrite h's target mid-move."""
    dev, RE = sim
    RE(bps.mv(dev.h, 0.5, dev.k, 0.5))
    assert dev.position.h == pytest.approx(0.5, abs=1e-4)
    assert dev.position.k == pytest.approx(0.5, abs=1e-4)
