"""
Start Bluesky Data Acquisition sessions of all kinds.

Includes:

* Python script
* IPython console
* Jupyter notebook
* Bluesky queueserver
"""

# Standard Library Imports
import logging
from pathlib import Path

import gi  # noqa
import hklpy2
from apsbits.core.best_effort_init import init_bec_peaks
from apsbits.core.catalog_init import init_catalog
from apsbits.core.instrument_init import make_devices
from apsbits.core.instrument_init import oregistry

# Core Functions
from apsbits.core.run_engine_init import init_RE

# Utility functions
from apsbits.utils.aps_functions import aps_dm_setup
from apsbits.utils.aps_functions import host_on_aps_subnet

# Configuration functions
from apsbits.utils.config_loaders import load_config
from apsbits.utils.helper_functions import running_in_queueserver
from apsbits.utils.logging_setup import configure_logging
from hklpy2 import ConfigurationRunWrapper
from hklpy2.backends.hkl_soleil import libhkl

from id6_b.plans.sim_plans import sim_count_plan  # noqa
from id6_b.plans.sim_plans import sim_print_plan  # noqa
from id6_b.plans.sim_plans import sim_rel_scan_plan  # noqa

# Configuration block
# Get the path to the instrument package
# Load configuration to be used by the instrument.
instrument_path = Path(__file__).parent
iconfig_path = instrument_path / "configs" / "iconfig.yml"
iconfig = load_config(iconfig_path)

# Additional logging configuration
# only needed if using different logging setup
# from the one in the apsbits package
extra_logging_configs_path = instrument_path / "configs" / "extra_logging.yml"
configure_logging(extra_logging_configs_path=extra_logging_configs_path)


logger = logging.getLogger(__name__)
logger.info("Starting Instrument with iconfig: %s", iconfig_path)

# Discard oregistry items loaded above.
oregistry.clear()

# Configure the session with callbacks, devices, and plans.
aps_dm_setup(iconfig.get("DM_SETUP_FILE"))

# Command-line tools: bluesky's %wa and %ct, plus mov / movr / %ubr / %uan,
# which -- unlike bluesky's own %mov -- run on the session RunEngine.
from id6_b.utils.magics import register_magics  # noqa: E402

register_magics()

# Bluesky initialization block
# Instrument = ...
# oregistry = ...
# oregistry.clear()
bec, peaks = init_bec_peaks(iconfig)
# The fly plans' per-line bookkeeping (plans/flyscan.py) is for the analysis,
# not something to plot after every fly scan.
if bec is not None and "fly_lines" not in bec.noplot_streams:
    bec.noplot_streams.append("fly_lines")
cat = init_catalog(iconfig)
RE, sd = init_RE(iconfig, bec_instance=bec, cat_instance=cat)
RE.md["versions"]["hklpy2"] = hklpy2.__version__
RE.md["versions"]["hkl_soleil"] = libhkl.VERSION

# Seed metadata that must survive a restart.  init_RE() loads the stored RE.md
# and then unconditionally applies RUN_ENGINE.DEFAULT_METADATA over the top
# (apsbits/core/run_engine_init.py:111-112), so a key listed there can never
# persist -- which is why proposal_id was moved out of it and into
# INITIAL_METADATA.  setdefault fills it in on a working directory that has no
# .re_md_dict.yml yet and leaves a value carried over from the last session
# alone.  login_id is not here: re_metadata() recomputes it from the login on
# every start, by design.
for _key, _value in (
    iconfig.get("RUN_ENGINE", {}).get("INITIAL_METADATA") or {}
).items():
    RE.md.setdefault(_key, _value)

# Populate run_engine module so plans can access RE without circular imports.
import id6_b.utils.run_engine as _re_module  # noqa: E402

_re_module.RE = RE
_re_module.bec = bec
_re_module.peaks = peaks
_re_module.cat = cat
_re_module.sd = sd

from id6_b.utils.device_loader import connect_device  # noqa: F401, E402
from id6_b.utils.device_loader import connect_devices  # noqa: E402
from id6_b.utils.device_loader import remove_device  # noqa: F401, E402

# NeXus writer — imported for use by local_scans (subscribed per-scan, not globally).
from .callbacks.nexus_data_file_writer import nxwriter  # noqa: F401, E402

# Optional SPEC callback block
# delete this block if not using SPEC
if iconfig.get("SPEC_DATA_FILES", {}).get("ENABLE", False):
    from .callbacks.spec_data_file_writer import init_specwriter_with_RE
    from .callbacks.spec_data_file_writer import newSpecFile  # noqa: F401
    from .callbacks.spec_data_file_writer import spec_comment  # noqa: F401
    from .callbacks.spec_data_file_writer import specwriter  # noqa: F401

    init_specwriter_with_RE(RE)

# These imports must come after the above setup.
# Queue server block
if running_in_queueserver():
    ### To make all the standard plans available in QS, import by '*', otherwise import
    ### plan by plan.
    from apstools.plans import lineup2  # noqa: F401
    from bluesky.plans import *  # noqa: F403
else:
    # Import bluesky plans and stubs with prefixes set by common conventions.
    # The apstools plans and utils are imported by '*'.
    from apstools.plans import *  # noqa: F403
    from apstools.utils import *  # noqa: F403
    from bluesky import plan_stubs as bps  # noqa: F401
    from bluesky import plans as bp  # noqa: F401


# Experiment specific logic, device and plan loading
RE(make_devices(clear=False, file="devices.yml"))  # Create the devices.

if host_on_aps_subnet():
    RE(make_devices(clear=False, file="devices_aps_only.yml"))

# Wait for every device, apply its default_settings() and add the connected
# "baseline"-labelled ones to the baseline stream.  Replaces apsbits'
# setup_baseline_stream(connect=False), which added them whether or not their
# IOC answered -- and the baseline is read as each run opens, so one dead IOC
# failed every scan.  A device that does not connect stays in oregistry (the
# imports below resolve devices out of it) and can rejoin with
# connect_device(name).  See utils/device_loader.py.
connect_devices()

from id6_b.utils.counters_class import counters  # noqa: F401, E402
from id6_b.plans.local_scans import (  # noqa: F401, E402
    abs_set,
    ascan,
    count,
    grid_scan,
    lup,
    mv,
    mvr,
    rel_grid_scan,
)
from id6_b.plans.center_maximum import (  # noqa: F401, E402
    cen,
    cen2,
    com,
    maxi,
    maxi2,
    mini,
    mini2,
)
from id6_b.utils.experiment_utils import (  # noqa: F401, E402
    experiment,
    experiment_change_sample,
    experiment_setup,
)
from id6_b.plans.auto_attenuation import (  # noqa: F401, E402
    attenuation_setup,
    auto_atten,
)
from id6_b.plans.pva_streaming import (  # noqa: F401, E402
    pva_stream,
    pva_streaming_setup,
)

from id6_b.plans.flyscan import (  # noqa: F401, E402
    flygrid,
    flylup,
    flyrel_grid,
    flyscan,
    flyscan_preview,
    flyscan_wait,
)
from id6_b.utils.flyscan_analysis import (  # noqa: F401, E402
    frame_positions,
)

from id6_b.plans.hkl_pv_sync import (  # noqa: F401, E402
    hkl_pv,
    hkl_pv_setup,
)

from id6_b.devices.pol_analyzer import (  # noqa: F401, E402
    analyzer_calc,
    analyzer_calibrate,
    analyzer_setup,
)
from id6_b.devices.beam_control import (  # noqa: F401, E402
    feedback_is_on,
    feedback_off,
    feedback_on,
)

from id6_b.plans.mirrors import (  # noqa: F401, E402
    double_mirror,
    double_mirror_setup,
    mirror2_y,
    mirror_strip,
    mirror_y,
)

from id6_b.plans.shutter_plans import (  # noqa: F401, E402
    close_b_shutter,
    close_b_shutter_plan,
    open_b_shutter,
    open_b_shutter_plan,
    wait_for_searched,
)

from id6_b.suspenders.shutter_suspenders import (  # noqa: F401, E402
    shutter_suspend,
    shutter_suspend_setup,
)

# The spec-like console API for hklpy2 -- wh, ca, br, ubr, setmode, setaz,
# setor0/1, compute_UB, and the diffractometer configuration files.  It has to
# come after make_devices(): the module resolves psic / psic_sim / psic_q /
# psic_psi out of oregistry at import time, and calls
# set_diffractometer(psic).  Only the names in its __all__ are bound, so the
# RunEngine it builds at module scope does not shadow the session's RE.
from id6_b.utils.hkl_utils_pete import *  # noqa: F401, F403, E402

# add diffractormeter configuration for each scan.
for dname in ["psic"]:
    crw = ConfigurationRunWrapper(oregistry[dname])
    RE.preprocessors.append(crw.wrapper)

# Publish the orientation, detector centre and axis directions to the
# 6idb1: conversion PVs, and keep them matching.  The first write happens on
# the watcher's own first tick rather than here: default_settings() runs
# before the channels are guaranteed connected, and waiting for them would
# add seconds to every session start whenever that IOC is down.
hkl_pv.start()

# Hold a scan while either station shutter is closed, and resume it when both
# are open again.  After make_devices(), since it resolves station_shutters
# out of oregistry.  A shutter IOC that is down must not abort the session,
# so this follows the default_settings() loop's stance: log it and carry on --
# but say so loudly, because an unprotected session looks exactly like a
# protected one until the beam goes away.
try:
    shutter_suspend.install()
except Exception:  # noqa: BLE001 - a down IOC must not stop startup
    logger.exception(
        "Could not arm the shutter hold; scans will NOT pause when a shutter "
        "closes. Re-arm with shutter_suspend_setup() once the IOC is back."
    )
