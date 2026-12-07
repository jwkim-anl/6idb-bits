"""psic's present h, k, l are published to <spec_prefix>spec:H/K/L."""

import pytest

hklpy2 = pytest.importorskip("hklpy2")

from bluesky import RunEngine  # noqa: E402
from bluesky import plan_stubs as bps  # noqa: E402
from ophyd.sim import make_fake_device  # noqa: E402

from id6_b.devices.diffractometer import sim_creator  # noqa: E402
from id6_b.devices.hkl_pvs import HklConversionPVs  # noqa: E402
from id6_b.plans import hkl_pv_sync  # noqa: E402

REALS = dict(mu=None, eta=None, chi=None, phi=None, nu=None, delta=None)


def test_pv_names():
    """H/K/L take spec_prefix, everything else keeps the device prefix."""
    dev = HklConversionPVs("6idb1:", spec_prefix="6idb:", name="hkl_pvs")
    assert [dev.h.pvname, dev.k.pvname, dev.l.pvname] == [
        "6idb:spec:H",
        "6idb:spec:K",
        "6idb:spec:L",
    ]
    assert dev.ub_matrix.pvname == "6idb1:spec:UB_matrix:Value"


@pytest.fixture
def sync(monkeypatch):
    """An HklPvSync wired to a fake PV device and a simulated diffractometer."""
    pvs = make_fake_device(HklConversionPVs)("6idb1:", name="hkl_pvs")
    sim = sim_creator(name="sim", geometry="E6C", reals=REALS)
    sim.add_sample("cubic", 4.0)
    devices = {"hkl_pvs": pvs, "sim": sim}
    monkeypatch.setattr(
        hkl_pv_sync.oregistry,
        "find",
        lambda name, allow_none=False: devices.get(name),
    )
    s = hkl_pv_sync.HklPvSync()
    s.diffractometer = "sim"
    return s, pvs, sim


def test_push_publishes_readback_not_target(sync):
    """After a direct angle move, the PVs hold where the motors put h, k, l."""
    s, pvs, sim = sync
    RE = RunEngine({})
    RE(bps.mv(sim.h, 1, sim.k, 0, sim.l, 0))
    RE(bps.mv(sim.eta, sim.eta.position + 3, sim.delta, sim.delta.position + 3))
    now = sim.position
    assert abs(now.l) > 1e-3  # l really moved off its target of 0

    written = s.push()

    # k is 0 and the fake PV starts at 0, so only h and l need a write.
    assert {"h", "l"} <= set(written)
    for key in "hkl":
        assert getattr(pvs, key).get() == pytest.approx(
            getattr(now, key), abs=hkl_pv_sync.HKL_TOLERANCE
        )


def test_unchanged_position_writes_nothing(sync):
    """A second tick with the motors still is silent."""
    s, _pvs, _sim = sync
    s.push()
    written = s.push()
    assert not {"h", "k", "l"} & set(written)
