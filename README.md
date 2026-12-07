# BITS instrument template — Qt GUI and MCP server

A general starting point for an APS beamline's Bluesky session, built on
[BITS](https://BCDA-APS.github.io/BITS/). It came out of the 6-ID-B
instrument package with that station's hardware and procedures taken out. What
is left is the framework every beamline can use:

- **Console session** — `local_scans` plans (`count`, `ascan`, `lup`,
  `grid_scan`, `rel_grid_scan`, `mv`, `mvr`) that write NeXus and SPEC files,
  `counters()` for picking detectors and the monitor, `experiment_setup()`,
  peak alignment (`cen`, `com`, `maxi`, `mini`), automatic attenuation, and a
  per-device connect step, so one dead IOC does not break every scan.
- **hklpy2 diffractometer support** — spec-like console commands (`wh`, `ca`,
  `br`, `setor0`, `compute_UB`, ...) and save/restore of orientation files.
- **Qt GUI** (`myinst-gui`) — Session, Agent, Scan, Macro, Scan plot, HKL,
  Detectors and Devices tabs above an embedded IPython console.
- **MCP server** (`myinst-mcp`) — lets an LLM client set up an orientation and
  *request* moves and scans. Each request waits for a person to approve it in
  the GUI's Agent tab.

Out of the box everything runs on **simulated devices**: `sim_motor`,
`sim_counter` (a simulated point detector with the `counters` interface) and
`psic_sim` (a simulated six-circle diffractometer). A fresh checkout starts,
scans and fits peaks with no IOCs at all.

## Setting it up for a beamline

1. **Rename the package** to your beamline's names (package, short tag,
   title). The script edits every tracked file and moves the package
   directories; nothing is committed until you do it:

   ```bash
   python scripts/rename_instrument.py --package id4_b --tag id4b --title "4-ID-B"
   git diff --stat
   ```

2. **Create the environment and install.** The start scripts expect an
   environment named `<tag>-bits`:

   ```bash
   conda create -y -n myinst-bits python=3.11 hkl pyepics
   conda activate myinst-bits
   pip install -e ".[all,mcp]"
   ```

3. **Edit `src/my_instrument/configs/iconfig.yml`**: `DATABROKER_CATALOG`
   (the default, `temporalcat`, is an in-memory catalog that keeps nothing),
   `beamline_id` and `instrument_name` under `RUN_ENGINE`, and the GUI's
   `AUTO_SETUP` defaults.

4. **Declare your hardware in `src/my_instrument/configs/devices.yml`.** The
   commented entries show a scaler, motor bundles, slits with IOC-computed
   axes, a filter bank, a source meter, a temperature controller, and a real
   six-circle diffractometer with its psi and q engines. Replace each
   `IOC:` prefix with yours and uncomment what you have.

5. If you enable the real diffractometer (`psic`), first edit the motor
   numbers and monochromator PVs in `devices/diffractometer.py`.

## Running

```bash
conda activate myinst-bits
myinst-gui                                  # Qt window with an IPython console
ipython -i -c "from my_instrument.startup import *"   # console only
./start_bluesky.sh                          # the same, activating the env first
```

A first session, from the console:

```python
experiment_setup("/path/to/data", sample="test", base_name="scan")
counters()                                 # pick sim_counter's "Peak"
RE(ascan(sim_motor, -2, 2, 41, 0.1))
RE(cen())                                  # move sim_motor to the peak
RE(mv(psic_sim.h, 1, psic_sim.k, 0, psic_sim.l, 0))
wh
```

## MCP server

Start the GUI first. It writes `.myinst-gui-kernel.json` into its working
directory, and the server finds the session through that file. The server
talks over stdio, so a client launches it, for example in `~/.claude.json`:

```json
"myinst-hkl": {
  "type": "stdio",
  "command": "/path/to/conda/envs/myinst-bits/bin/myinst-mcp",
  "args": ["--connection-file", "/path/to/session/.myinst-gui-kernel.json"]
}
```

From another machine, run the same command through `ssh -T user@host ...`
rather than tunnelling the kernel's ports. Behind SSH, authentication stays in
front of the process. With a raw kernel connection, a client bypasses the
approval gate entirely.

## Queue server

```bash
./src/my_instrument_qserver/qs_host.sh restart   # start or restart in screen
./src/my_instrument_qserver/qs_host.sh status
queue-monitor &                                  # client GUI
```

## Development

```bash
pytest
pre-commit run --all-files
```

`CLAUDE.md` describes the architecture in detail.
