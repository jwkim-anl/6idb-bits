# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

A **general BITS instrument template** for an APS beamline: a Bluesky session
built on [BITS](https://BCDA-APS.github.io/BITS/) (`apsbits`), plus a Qt GUI
and an MCP server. It was cut down from the 6-ID-B instrument package
(branch `initial_setup`): the station-specific hardware and procedures were
removed and the framework kept.

The package is `my_instrument`, with the short **tag** `myinst` used for
command-line tools, state files and environment variables. Both are
placeholders: `scripts/rename_instrument.py --package … --tag … --title …`
renames all of them in one pass.

Everything active in `configs/devices.yml` is **simulated**, so the session,
the GUI and the MCP server all work with no IOCs. That property is worth
keeping: test changes against the simulators before real hardware.

## Environment and commands

```bash
conda activate myinst-bits
pip install -e ".[all,mcp]"

pytest                                  # stops at first failure (-x in pyproject)
pre-commit run --all-files              # ruff lint + format, YAML/TOML checks

ipython -i -c "from my_instrument.startup import *"   # console session
myinst-gui                              # Qt window (python -m my_instrument.gui.app)
myinst-mcp                              # MCP server over stdio, next to a running GUI
./src/my_instrument_qserver/qs_host.sh restart        # queue server in screen
```

Scans need `experiment_setup(path, sample=…, base_name=…)` first. In a test
script set `MYINST_SESSION_STATE` to a scratch file, or the run overwrites the
remembered sample in `~/.config/APS/myinst-session.yml`.

## Architecture

### Startup (`src/my_instrument/startup.py`)

1. Load `configs/iconfig.yml`, configure logging, register the magics
   (`utils/magics.py`).
2. BEC → catalog → `RE`/`sd` (`init_RE`), then seed
   `RUN_ENGINE: INITIAL_METADATA:` with `RE.md.setdefault()`. `init_RE`
   applies `DEFAULT_METADATA` *over* the stored `RE.md`, so a key there can
   never persist; `proposal_id` therefore lives in `INITIAL_METADATA`.
3. Publish `RE`, `bec`, `peaks`, `cat`, `sd` into `utils/run_engine.py`.
   Plans import that **module**, not the names, so they see the live values.
4. NeXus writer (subscribed per scan by `local_scans`) and the optional SPEC
   writer.
5. `make_devices("devices.yml")`, plus `devices_aps_only.yml` on the APS
   subnet.
6. `connect_devices()` (`utils/device_loader.py`): one pass over
   `oregistry.root_devices` that waits for each device, calls its
   `default_settings()` and adds `"baseline"`-labelled devices to
   `sd.baseline` **only if they connected**. One 10 s budget for the whole
   pass. A device that fails stays in `oregistry` and rejoins with
   `connect_device(name)`; `remove_device(name)` takes one out.
7. Import `counters`, the `local_scans` plans, `cen`/`com`/`maxi`/`mini`,
   `experiment_setup`, `attenuation_setup`.
8. `from my_instrument.utils.hkl_utils_pete import *` — the spec-like hklpy2
   API. Must follow step 5: it looks up `psic`, `psic_sim`, `psic_q`,
   `psic_psi` in `oregistry` at import (each optional) and makes `psic`, else
   `psic_sim`, the current diffractometer. It also builds a second
   `RunEngine` at module scope; `RE` is **not** in its `__all__`, and must
   never be, or it would shadow the session's.
9. `ConfigurationRunWrapper` for whichever of `psic`/`psic_sim` exist, so each
   run's start document carries the orientation
   (`read_diffractometer_config_scan()` reads it back).

### Devices (`configs/devices.yml`, `devices/`)

Guarneri YAML: top-level key = class or creator, list entries = kwargs.
Active: `sim_motor`, `sim_det`, `sim_counter`, `shutter` (simulated),
`psic_sim`, `status_aps` (and `aps` on the APS subnet). Commented examples
cover a scaler, motor bundles (`apstools.devices.mb_creator`, including the
per-axis `class:` hook for IOC-computed slit axes), a filter bank, a Keithley,
a Lakeshore and the real `psic` with `psic_psi`/`psic_q`.

Labels that matter: `"baseline"` (baseline stream, if connected),
`"detector"` (found by `counters()`), `"detectors"` (listed in the GUI's
Detectors tab — give a detector **both**), `"scaler"` (`counters()` treats
scalers specially), `"diffractometer"`/`"hklpy2"`.

- `sim_counter.py` — `SimCounter`: Gaussian peak in a named motor plus a
  background, on soft signals, with the full detector interface
  (`preset_monitor`, `plot_options`, `select_plot`, `plot_signals`). It is
  the reference implementation of that interface for real detectors.
- `scaler.py` — `LocalScalerCH`: `preset_monitor`, monitor selection,
  `select_plot_channels()`. Its `default_settings()` (run by
  `connect_devices`) sets unnamed channels to `Kind.omitted`; without it,
  their empty names break the event descriptor.
- `diffractometer.py` — `sim_creator` (hklpy2 creator +
  `_TargetsFollowMotorsMixin`, so a one-axis hkl scan holds the other pseudo
  axes at the motors' readbacks rather than stale targets) and
  `PsicDiffractometer`, an **example** whose motor numbers and monochromator
  PVs are placeholders.
- `ad_filestore.py` — `FileStoreHDF5PerScan`, an HDF5-plugin mixin writing one
  file per scan (Stream mode), for an area detector's `hdf1`.
  `local_scans._setup_paths` calls a detector's `setup_images()` when it has
  one and `save_image_flag` is true.
- `filters.py` (`FilterBank`, APS filter IOC; **never `mv()` the
  transmission** — see `plans/auto_attenuation.py`'s `_WriteOnly`),
  `keithley.py`, `aps_status.py`, `pv_positioner.py`, `hklpy2_workarounds.py`.

### Utilities (`utils/`)

- `run_engine.py` — live `RE`/`bec`/`peaks`/`cat`/`sd` placeholders.
- `counters_class.py` — `counters` singleton: detector list and monitor.
  `IDEAL_ORDER` sets display priority; unlisted detectors are appended.
  **Row 0 of `detectors_plot_options` is always `Time`**, scaler or not —
  `plotselect()` and `select_plot_channels()` both treat row 0 as the time
  monitor. `Kind` is read off the signals, not stored; `sync_selection()`
  keeps `_dets` in step when the GUI changes kinds.
- `experiment_utils.py` — `experiment_setup()`; `sample` and
  `file_base_name` are remembered in `~/.config/APS/myinst-session.yml`
  (`$MYINST_SESSION_STATE`) by their property setters.
- `peak_statistics.py` — pure `cen`/`com`/`max`/`min`/`fwhm`, shared by the GUI
  and `cen()`. No ophyd/Qt/bluesky imports at module scope.
- `hkl_utils_pete.py` — spec-like hklpy2 API and configuration files
  (`*_myinst_config.yml`). Carries legacy lint errors; keep new code clean
  rather than reformatting it. The three non-interactive functions
  (`export_/apply_diffractometer_config`, `scan_diffractometer_configs`) are
  what the GUI calls, because the public ones block on `input()`.
- `device_loader.py`, `magics.py` (`mov`/`movr`/`%ca`/`%ubr`/`%uan` on the
  session RunEngine, unlike bluesky's own `%mov`).

### Plans (`plans/`)

- `local_scans.py` — `count`, `ascan`, `lup`, `grid_scan`, `rel_grid_scan`,
  `mv`, `mvr`, `abs_set`. Every detector must have `preset_monitor`
  (`configure_counts_decorator`); thermometers and the like go in
  `counters.extra_devices` instead. `fixq=True` holds hkl during an energy
  scan. `rel_grid_scan` records absolute `extents`. The next scan number is
  `RE.md.get("scan_id", 0) + 1`.
- `auto_attenuation.py` — threshold-driven filter control; off until
  `attenuation_setup()`, and inert without a `filters` device. Rejected
  readings are `drop`ped, not saved.
- `center_maximum.py` — `cen`/`com`/`maxi`/`mini` as plans, reading the
  **catalog**, never `bec.peaks` (filled asynchronously under a Qt backend).
- `local_preprocessors.py`, `sim_plans.py`, `dm_plans.py`.

### GUI (`gui/`)

A Qt window: tabs on top, a `RichJupyterWidget` console below. The kernel
runs the same `from my_instrument.startup import *` and **must stay Qt-free**
(Qt in the kernel breaks `gi`/`libhkl` and can hang the RunEngine); live
plots arrive over ZMQ (`docstream.py`).

- `kernel.py` — `KernelSession` (console client + a separate poll client) and
  `StatusPoller` (1 s). The bootstrap cell is sent silently on the console's
  client and appends every `*_HELPERS_CODE` string: `HELPERS_CODE`,
  `hkl_bridge`, `hkl_config_bridge`, `mcp_server.bridge`/`motion`,
  `atten_bridge`, `spec_bridge`, then `session_setup` (GUI `AUTO_SETUP`).
  Kernel-side helpers are named `_gui_*`; anything polled goes in
  `KERNEL_EXPRESSIONS`. Values come back through `user_expressions`
  (`silent=False, store_history=False`), so replies must be plain Python and
  sequences kept under IPython's 1000-item repr limit.
- Tabs (`tabs/`, listed in `app.TABS`): Status, Agent, Scan, Macro, Scan plot,
  HKL, Detectors, Devices. `BaseTab.follow_kernel()` lets settings widgets
  follow external changes without overwriting what someone is typing.
  Mutating actions are gated on kernel idle; motion goes through
  `run_in_console()`, so it lands in the history and Ctrl-C aborts it.
- The HKL tab offers only the diffractometers that exist
  (`_gui_hkl_available`), so a simulator-only session opens on `psic_sim`.
- `scancode.py` holds the argument-order rule shared by the Scan tab, the
  Macro tab and MCP: `ascan`/`lup` `len % 3 == 2`, grid plans
  `len % 4 == 1`.
- An exception escaping a Qt slot aborts the process (and the experiment);
  `MainWindow._dispatch` wraps tab hooks for that reason.

**Adding a tab:** subclass `BaseTab`, set `title`, override the hooks you
need, add it to `TABS` in `app.py`. Kernel-side code goes in a
`*_bridge.py` string appended to the bootstrap.

### MCP server (`mcp_server/`)

> **The MCP layer can only request. Only the GUI emits motion, and only from
> a human click or an operator-armed auto-approve window.**

`bridge.py` (kernel-side dispatcher `_gui_mcp(payload)`, with an explicit op
table and the device allow-list `{"psic_sim", "psic"}` enforced **in the
kernel**), `motion.py` (request/approve state machine, soft-limit and
travel guards, re-checked at approval), `session.py` (client; finds the GUI
through `.myinst-gui-kernel.json`, refuses rather than queues behind a busy
kernel, `status()` works over Channel Access during a scan) and `server.py`
(the tools). Settings ops (`set_attenuation`, extras, HKL configuration) act
at once; anything that moves is parked for approval in the Agent tab.

## Adding devices

1. A module in `src/my_instrument/devices/` if no existing class fits.
2. An entry in `configs/devices.yml` (or `devices_aps_only.yml`).
3. Labels as above. To appear in `counters()` and the Detectors tab, a
   detector needs `preset_monitor`, `plot_options`, `select_plot` and
   `plot_signals` (see `SimCounter`).

## Code style

- Ruff, line length 88; `E`, `F`, `B`, `I`, `W`, `D100`–`D107`.
- Double quotes, one import per line (`force-single-line`).
- Run `pre-commit` before committing.
