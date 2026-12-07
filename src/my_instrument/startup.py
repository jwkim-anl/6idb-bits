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

from my_instrument.plans.sim_plans import sim_count_plan  # noqa
from my_instrument.plans.sim_plans import sim_print_plan  # noqa
from my_instrument.plans.sim_plans import sim_rel_scan_plan  # noqa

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
from my_instrument.utils.magics import register_magics  # noqa: E402

register_magics()

# Bluesky initialization block
# Instrument = ...
# oregistry = ...
# oregistry.clear()
bec, peaks = init_bec_peaks(iconfig)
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
import my_instrument.utils.run_engine as _re_module  # noqa: E402

_re_module.RE = RE
_re_module.bec = bec
_re_module.peaks = peaks
_re_module.cat = cat
_re_module.sd = sd

from my_instrument.utils.device_loader import connect_device  # noqa: F401, E402
from my_instrument.utils.device_loader import connect_devices  # noqa: E402
from my_instrument.utils.device_loader import remove_device  # noqa: F401, E402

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

from my_instrument.plans.auto_attenuation import attenuation_setup  # noqa: F401, E402
from my_instrument.plans.auto_attenuation import auto_atten  # noqa: F401, E402
from my_instrument.plans.center_maximum import cen  # noqa: F401, E402
from my_instrument.plans.center_maximum import cen2  # noqa: F401, E402
from my_instrument.plans.center_maximum import com  # noqa: F401, E402
from my_instrument.plans.center_maximum import maxi  # noqa: F401, E402
from my_instrument.plans.center_maximum import maxi2  # noqa: F401, E402
from my_instrument.plans.center_maximum import mini  # noqa: F401, E402
from my_instrument.plans.center_maximum import mini2  # noqa: F401, E402
from my_instrument.plans.local_scans import abs_set  # noqa: F401, E402
from my_instrument.plans.local_scans import ascan  # noqa: F401, E402
from my_instrument.plans.local_scans import count  # noqa: F401, E402
from my_instrument.plans.local_scans import grid_scan  # noqa: F401, E402
from my_instrument.plans.local_scans import lup  # noqa: F401, E402
from my_instrument.plans.local_scans import mv  # noqa: F401, E402
from my_instrument.plans.local_scans import mvr  # noqa: F401, E402
from my_instrument.plans.local_scans import rel_grid_scan  # noqa: F401, E402
from my_instrument.utils.counters_class import counters  # noqa: F401, E402
from my_instrument.utils.experiment_utils import experiment  # noqa: F401, E402
from my_instrument.utils.experiment_utils import (  # noqa: F401, E402
    experiment_change_sample,
)
from my_instrument.utils.experiment_utils import experiment_setup  # noqa: F401, E402

# The spec-like console API for hklpy2 -- wh, ca, br, ubr, setmode, setaz,
# setor0/1, compute_UB, and the diffractometer configuration files.  It has to
# come after make_devices(): the module looks the diffractometers up in
# oregistry at import time (psic, psic_sim, psic_q, psic_psi -- whichever
# exist) and makes the first of psic / psic_sim the current one.  Only the
# names in its __all__ are bound, so the RunEngine it builds at module scope
# does not shadow the session's RE.
from my_instrument.utils.hkl_utils_pete import *  # noqa: F401, F403, E402

# Save each diffractometer's orientation into every run's start document
# (the "diffractometers" key), which read_diffractometer_config_scan() reads
# back.  Only the diffractometers devices.yml actually defines.
for dname in ["psic", "psic_sim"]:
    _dev = oregistry.find(dname, allow_none=True)
    if _dev is not None:
        RE.preprocessors.append(ConfigurationRunWrapper(_dev).wrapper)
