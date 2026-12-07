# 6-ID-B Bluesky User Manual

How to run the 6-ID-B beamline from the **GUI** (`id6b-gui`) and from the
**IPython console**, tab by tab, with every device and every setup command.

Every GUI action in this manual is paired with the console command that does
the same thing. The GUI's own console (the lower half of the window) and a
plain IPython session accept the same commands.

---

## How to use this manual (for an AI assistant)

This file is written to be read by an LLM that answers beamline users'
questions. Follow these rules when answering:

1. **Give the command exactly as written here.** Names are case-sensitive,
   and several look alike (`mirror_y` vs `mirror2_y`, `cen` vs `com`,
   `psic` vs `psic_sim`). Do not invent commands, devices or arguments that
   are not in this manual; if something is not covered, say so.
2. **Plans need `RE(...)`; a few commands must *not* have it.** Scans and
   moves are Bluesky *plans* and only run inside `RE(...)`:
   `RE(ascan(...))`, `RE(mv(...))`, `RE(br(1, 0, 0))`. The exceptions are
   ordinary functions that run on their own — see
   [Plans versus functions](#plans-versus-functions).
3. **Say which diffractometer.** `psic` is the **real** instrument (real
   motors move). `psic_sim` is a simulator. The console hkl commands act on
   the real `psic` by default.
4. **Offer both routes when it helps**: the GUI tab and control, then the
   console command.
5. **Warn before anything that moves hardware or changes calibration**:
   motor moves, `analyzer_calibrate`, shutter commands, `set_current_position`.
6. Interactive prompts (`counters()`, `experiment_setup()` with no
   arguments, `newsample()`, `setor0()`...) work when **typed** in either
   console. When a user wants a one-liner, give the form with arguments.

---

## Contents

1. [Quick start](#quick-start)
2. [Core concepts](#core-concepts)
3. [The GUI window](#the-gui-window)
4. [Session tab](#session-tab)
5. [Agent tab](#agent-tab)
6. [Scan tab](#scan-tab)
7. [Macro tab](#macro-tab)
8. [Scan plot tab](#scan-plot-tab)
9. [HKL tab](#hkl-tab)
10. [Detectors tab](#detectors-tab)
11. [Beam control tab](#beam-control-tab)
12. [Devices tab](#devices-tab)
13. [Energy and energy tracking](#energy-and-energy-tracking)
14. [Device reference](#device-reference)
15. [Console command reference](#console-command-reference)
16. [Data files](#data-files)
17. [Troubleshooting and FAQ](#troubleshooting-and-faq)
18. [LLM control through MCP](#llm-control-through-mcp)

---

## Quick start

### Starting a session

```bash
start_bluesky_gui                          # the GUI: tabs + console
```

`start_bluesky_gui` (in `~/bin`) works from any directory: it activates the
`6idb-bits` conda environment, changes to `~/Data` — where the scan counter,
SPEC files, sample folders and the MCP pointer file live — and starts
`id6b-gui`.

Console only, without the GUI:

```bash
conda activate 6idb-bits
ipython -i -c "from id6_b.startup import *"
```

Loading the devices takes about 40 seconds. In the GUI, the console says when
it is finished; anything typed before then runs afterwards.

### First things to do in a new session

The GUI does steps 1 and 2 for you at startup, from `configs/iconfig.yml`
(`GUI: AUTO_SETUP:`), and remembers the last sample and file base name
between sessions. In plain IPython, do them yourself.

| Step | GUI | Console |
|---|---|---|
| 1. Experiment folder, sample, base name | automatic: the folder is the working directory the GUI starts in (now `/home/beams18/USER6IDB/Data`); change sample in **Session → New data file** | `experiment_setup("/home/beams18/USER6IDB/Data", sample="Fe3O4", base_name="scan")` |
| 2. Detectors and monitor | automatic; change in **Detectors** tab | `counters()` (asks), or `counters.plotselect(dets=[4, 8], mon=0)` with row numbers from `counters()` |
| 3. New SPEC data file (resets scan number to 1) | **Session → New data file** | `newSpecFile("my_title", scan_id=True, RE=RE)` |
| 4. Check | **Session** tab | `experiment`, `counters`, `wh` |

### The five commands used most

```python
RE(count(5, 1.0))                           # 5 readings, 1 s each
RE(ascan(psic.eta, 10, 12, 41, 1.0))        # absolute scan, 41 points, 1 s
RE(lup(sl1.vcen, -0.5, 0.5, 41, 1.0))       # relative scan, returns to start
RE(cen())                                   # move to the peak centre of the last scan
RE(mv(energy, 8.0))                         # set the beamline energy (keV)
```

Moves also have SPEC-style shortcuts: `mov psic.eta 12`, `movr psic.eta 0.1`
(see [SPEC-style shortcuts](#spec-style-shortcuts-magics)).

---

## Core concepts

### `RE` — the RunEngine

`RE` runs every scan and move. While it runs, the console is busy.

| To... | Do |
|---|---|
| Pause at the next safe point | press **Ctrl-C** once |
| Pause immediately | press **Ctrl-C** twice |
| After a pause: continue | `RE.resume()` |
| After a pause: end, keeping the data, mark as success | `RE.stop()` |
| After a pause: end, mark as aborted | `RE.abort()` |
| After a pause: end immediately, no cleanup | `RE.halt()` |
| Check the state | `RE.state` |

In the GUI, Ctrl-C goes in the console pane. Ctrl-C also frees a scan that
is *held* waiting for a shutter.

### Plans versus functions

**Plans** (run them with `RE(...)`, or use the [shortcuts](#spec-style-shortcuts-magics)):
`count`, `ascan`, `lup`, `grid_scan`, `rel_grid_scan`, `mv`, `mvr`,
`abs_set`, `cen`, `com`, `maxi`, `mini`, `br`, `an`, `mirror_strip`,
`mirror_y`, `mirror2_y`, `wait_for_searched`, `open_b_shutter_plan`,
`close_b_shutter_plan`, and any macro you write.

**Functions** (call them directly, **no** `RE(...)`):
`open_b_shutter()`, `close_b_shutter()`, `feedback_on()`, `feedback_off()`,
`analyzer_setup()`, `analyzer_calc()`, `analyzer_calibrate()`, all the
`*_setup()` commands, `experiment_setup()`, `counters()`, `newSpecFile()`,
`ca()`, `setmode()`, `setlat()`, `setaz()`, `or0()`, `compute_UB()`, and the
other hkl setup commands. `wh` is typed with **no** parentheses.

`ubr(h, k, l)` and `uan(delta, eta)` move immediately without `RE(...)`;
they are exactly `RE(br(h, k, l))` and `RE(an(delta, eta))`.

### SPEC-style shortcuts (magics)

Typed at the prompt, with or without `%`:

| Shortcut | Same as |
|---|---|
| `mov sl1.top 3` | `RE(mv(sl1.top, 3))` |
| `mov psic.eta 12 psic.delta 24` | `RE(mv(psic.eta, 12, psic.delta, 24))` (together) |
| `movr psic.eta 0.1` | `RE(mvr(psic.eta, 0.1))` |
| `%ca 1 1 0` | `ca(1, 1, 0)` — angles only, nothing moves |
| `%ubr 1 1 0` | `ubr(1, 1, 0)` = `RE(br(1, 1, 0))` |
| `%uan 30 15` | `uan(30, 15)` = `RE(an(30, 15))` |
| `%wa` | list all motor positions |
| `%ct` | one quick count, not saved |

The moves run on the session `RE`: the shutter hold applies, and Ctrl-C
pauses them for `RE.resume()` / `RE.abort()` like any other move. `%ca`,
`%ubr` and `%uan` need the `%`, because the functions `ca()`, `ubr()` and
`uan()` share their names. Each value is a Python expression and must not contain spaces
(`mov sl1.top sl1.bot.position+0.5` is fine).

### GUI and console are the same session

The GUI's tabs drive the same session as its console. Buttons that move
something (scans, hkl moves, mirror moves, shutter) type the command into the
console for you, so it shows in the history and Ctrl-C stops it. Settings
groups apply directly and then show what the session accepted. Most Apply
buttons are disabled while a scan is running.

### Reading positions

```python
wh                     # diffractometer: hkl, angles, wavelength (no parentheses)
psic.eta.position      # one axis
sl1.vcen.position
energy.get()           # beamline energy, keV
mono.energy.position
analy                  # analyzer summary
double_mirror          # mirror pair summary
experiment             # experiment path, sample, base name
counters               # selected detectors and monitor
```

---

## The GUI window

Start with `start_bluesky_gui`. The window has **tabs on top** and the **IPython
console below**.

**Toolbar**
- **Restart Bluesky** — restarts the session from scratch (re-loads all
  devices, ~40 s). Use it when the session is stuck; all unsaved session
  state (UB matrices not saved to a file, settings) is lost.
- **Console font** — size of the console text (also Ctrl+= / Ctrl+-).
- **Background** — black or white console.
- **kernel: …** — idle, busy or dead.

**Tabs:** Session · Agent · Scan · Macro · Scan plot · HKL · Detectors ·
Beam control · Devices.

---

## Session tab

Overview of the session, plus run metadata, a new data file, and the
console log.

### What it shows
- **Session** — catalog, user, proposal, beamline, RunEngine state.
- **Scan** — current scan number.
- **Files** — SPEC file, experiment path, sample, file base name.

### Run metadata
Sets the **User** (`login_id`) and **Proposal** (`proposal_id`) recorded in
every scan. Blank fields keep the current value. Proposal is remembered
across restarts; User is reset at each start.

```python
RE.md["proposal_id"] = "123456"
RE.md["login_id"] = "jsmith"
RE.md                      # all run metadata
```

### New data file
Two fields — **Sample** and **Base name** — and one button. It starts a new
SPEC file (`MM_DD_<basename>.dat`), resets the scan number to 1, and sets
the sample folder data goes in. The preview says before you press it whether
the file exists (then it appends and the scan number continues instead).

```python
experiment_change_sample("Fe3O4_2")                 # sample only
experiment_change_sample("Fe3O4_2", base_name="scan")
newSpecFile("Fe3O4_2", scan_id=True, RE=RE)         # new SPEC file, scan #1 next
spec_comment("realigned at 10 K")                   # comment into the SPEC file
```

### Console log
Writes everything shown in the console (commands, output, errors) to a text
file, default `console.log` in the working directory. **Start / Stop**; the
setting is remembered and resumes at the next start. Always appends.

---

## Agent tab

Where you approve or reject moves an AI assistant asks for through MCP.
See [LLM control through MCP](#llm-control-through-mcp).

- **Pending request** — what would move, the target values and the exact
  command, with **Approve** / **Reject**.
- **Allow LLM moves without asking** — a time-limited auto-approve window
  (default 30 min). Off at every start.
- **Refuse all motion requests** — master off switch.
- **History** — what was requested and what happened.

---

## Scan tab

Build a scan without typing: pick the plan, axes, points and time, check the
command preview, press **Scan**. The command runs in the console.

| Field | Meaning |
|---|---|
| Plan | `count`, `ascan`, `lup`, `grid_scan`, `rel_grid_scan`, and the fly plans `flyscan`, `flylup`, `flygrid`, `flyrel_grid` ([Fly scans](#fly-scans)) |
| Detectors | which detectors to read (leave as is to use the Detectors-tab selection) |
| Axes | up to 3 for `ascan`/`lup`, 2 for the grid plans |
| Start / Stop | absolute (`ascan`, `grid_scan`) or relative to now (`lup`, `rel_grid_scan`) |
| Points | one count shared by all axes (`ascan`/`lup`); one per axis (grid plans) |
| Time | seconds per point; negative = monitor counts |

With a **fly plan** selected the form changes: no detector boxes (the
Lambda is the detector), the time box becomes **Period**, the axis rows
read **Fly axis** (and **Step axis** for the grids), and an optional
**Exposure** and a **Snake** box (grids) appear. A line under the command
shows the speed, where the motor will travel (past both ends) and the
duration; if the plan would be refused — too fast for `.VELO`, outside the
soft limits — it says why and **Scan** stays disabled.

A second line says what the fly motor's speed range (`.VBAS`–`.VELO`)
allows: the **period range for the frames you chose**, and the **frame range
for the period you typed** — e.g. *period 0.049–0.499 s for 51 frames; 26–248
frames at this period*. **Use fastest** puts the shortest allowed period in the
box (the exposure, when Exposure is ticked, since the Lambda then ignores the
period). From the console: `flyscan_preview(psic.phi, -0.5, 0.5, 51, 0.1)["limits"]`.

### Console equivalents

```python
RE(count(10, 1.0))                                   # num, time
RE(ascan(psic.eta, 10, 12, 41, 1.0))                 # motor, start, stop, points, time
RE(ascan(psic.eta, 10, 12, psic.delta, 20, 24, 41, 1.0))   # two motors together
RE(lup(sl1.vcen, -0.5, 0.5, 41, 1.0))                # relative; returns afterwards
RE(grid_scan(cryo.y, -1, 1, 11, cryo.x, -1, 1, 21, 1.0))   # outer (slow), inner (fast)
RE(rel_grid_scan(cryo.y, -1, 1, 11, cryo.x, -1, 1, 21, 1.0))
RE(ascan(energy, 7.10, 7.15, 51, 1.0, fixq=True))    # energy scan holding hkl fixed
RE(ascan(psic.h, 0.9, 1.1, 41, 1.0))                 # scan in reciprocal space
RE(count(5, -100000))                                # count to 100000 monitor counts
```

**Argument order** (easy to get wrong):
- `ascan` / `lup`: `motor, start, stop, [motor, start, stop, ...], points, time`
- `grid_scan` / `rel_grid_scan`: `motor, start, stop, points, [motor, start, stop, points, ...], time`

Optional keywords on every scan: `detectors=[...]`, `md={...}` (extra
metadata), `fixq=True`; grid scans also take `snake_axes=True`.

### Moves

```python
RE(mv(psic.eta, 12.5))                 # absolute
RE(mv(sl1.vsize, 0.5, sl1.hsize, 1.0)) # several at once
RE(mvr(psic.eta, 0.1))                 # relative
mov psic.eta 12.5                      # shortcut for RE(mv(psic.eta, 12.5))
movr psic.eta 0.1                      # shortcut for RE(mvr(psic.eta, 0.1))
```

### Fly scans

A fly scan drives one EPICS motor at constant speed through a range while
the Lambda 250K takes frames continuously -- no stopping at each point.
Frames are matched to motor positions afterwards by timestamp. Available
from the Scan tab, the Macro tab, the console and MCP.

```python
RE(flyscan(psic.phi, 0, 2, 41, 0.15))                # motor, start, stop, frames, period
RE(flyscan(psic.phi, 0, 2, 41, 0.15, exposure=0.145))  # exposure shorter than period
RE(flyscan(cryo.x, 1.6, 1.2, 21, 0.2))               # stop < start flies downward
RE(flylup(psic.phi, -1, 1, 41, 0.15))                # relative; returns afterwards
flyscan_preview(psic.phi, 0, 2, 41, 0.15)            # speed, run-up, problem -- moves nothing

# A mesh: the first axis is stepped, the second flown along each line.
RE(flygrid(cryo.y, -1, 1, 11, psic.phi, 0, 2, 41, 0.15))
RE(flygrid(cryo.y, -1, 1, 11, psic.phi, 0, 2, 41, 0.15, snake=True))  # alternate direction
RE(flyrel_grid(cryo.y, -1, 1, 11, psic.phi, -1, 1, 41, 0.15, snake=True))  # relative, returns
```

- `flygrid` / `flyrel_grid` take `grid_scan`'s argument order: step axis,
  start, stop, positions, fly axis, start, stop, frames, period. The step
  axis can be any movable; only the fly axis must be an EPICS motor.
- **snake=True** flies every other line backwards, saving the run back to
  the start of each line.
- The whole mesh is **one scan** and one Lambda file. The Scan plot shows it
  as a live image: each row is one line, and the frames fill it in the order
  they were taken (backwards on a snake's odd rows). The live x positions are
  approximate; the exact position of every frame is in the master file's
  `/entry/flyscan_data`.

- **Only a real EPICS motor can be flown** (`psic.eta`, `psic.phi`,
  `cryo.x`, slit blades...).  Not `psic.h`, `mono.energy` or the slit
  centre/size axes.
- **Speed** = `|stop - start| / ((frames - 1) * period)`, so the frames
  are one step apart. It must lie between the motor's `.VBAS` and `.VELO`;
  a refusal says which knob to turn. `.VELO` is put back after the scan.
- **The Lambda ignores the period**: it takes a frame every *exposure +
  ~1 ms readout*. The scan measures the real frame period on its first line
  and sets the motor speed to match, printing a line when it differs. To get
  exactly the period you ask for, give `exposure = period - 0.001`.
- **The motor travels a little past both ends** (run-up and run-out: the
  acceleration distance from `.ACCL` plus two frame periods of travel), and
  those positions must be inside the soft limits.
- The motor's **backlash correction (`.BDST`) is off during the scan** and
  put back afterwards, so the fly move is one constant-speed move. Pass
  `keep_backlash=True` to leave it on.
- **Exactly `frames` points per line** appear in the scan (Scan plot, BEC,
  SPEC file, `cen()`) and in `/entry/flyscan_data`: for each nominal
  position, the frame whose exposure was centred nearest it (within half a
  step). The **image file holds more** — about 4–6 extra frames per line,
  taken while the motor waits at its run-up, accelerates and stops — so an
  11 × 11 grid gives 121 points from roughly 170 images. Frames are not
  synchronised to positions (no hardware trigger), so each point's real
  position can be up to half a step from nominal; `/entry/flyscan_data`
  records it.
- **The scan's x axis is each frame's exposure centre**, recorded per point
  as `<motor>_centre` (e.g. `psic_phi_centre`, `cryo_x_centre`) and used by
  the Scan plot, BEC, the SPEC file and `cen()` — which still moves the
  motor itself. It is worked out during the scan from the detector's and
  the motor's own EPICS timestamps. The plain motor column (`psic_phi`) is
  also recorded, but it is the readback when the point was *written*,
  about 20–50 ms after the exposure ended, so plotting against it shifts
  every point forward by roughly half a step. Scans taken before
  2026-10-21 have only that column; use `frame_positions()` for those.
- Refused while automatic attenuation is armed (`auto_atten.enabled =
  False`).  Extras are recorded but not triggered, so a scaler reads stale.
- A shutter-hold suspension or Ctrl-C **aborts** a fly scan (it cannot
  resume half-way); the motor is stopped and the detector settings restored.
- The master file gets `/entry/images` (all frames) and
  `/entry/flyscan_data` (only the in-range frames, with three motor
  positions each, plus `line` and `step_position` for a grid) as its
  default plot.
- **Positions for every image frame** (run-up and stop frames included)
  are in `/entry/frame_positions`, row for row with `/entry/images/data`,
  named after the motors: the fly axis at the exposure centre (e.g.
  `cryo_x`; `cryo_x_start`/`cryo_x_end` at its ends), the step axis (e.g.
  `cryo_y`, grids only), `line` and `in_scan` (the frames
  `/entry/flyscan_data` uses).
  In Python: `t = frame_positions("<master file>")` gives the same table —
  it reads that group, or computes it from the master file for older scans:

  ```python
  t = frame_positions("/home/beams18/USER6IDB/Data/test_26_3/test_00017_master.hdf")
  x, y = t["cryo_x"].to_numpy(), t["cryo_y"].to_numpy()   # one per image frame
  ```
- **The scan does not wait for `/entry/flyscan_data`.** The Lambda file
  shows up on this computer anywhere from a moment to tens of seconds after
  the scan, so that group is written in the background and a line
  `flyscan: N in-scan frame(s) ... /entry/flyscan_data` is printed when it
  is done; the next command can start at once. In a macro that reads the
  group straight after the scan, call `flyscan_wait()` first. If the console
  says `flyscan_data NOT written` (or the session closed first), run in a
  terminal: `id6b-flyscan-repair <master file>`.

### Shutters group (on the Scan tab)
Two live lights (A and B station) and the **shutter hold**: while a station
shutter is closed, a scan **pauses** and resumes automatically when both are
open again (after a settle time, default 5 s). The point being counted is
re-taken. The hold is **on** by default.

```python
shutter_suspend                         # status
shutter_suspend_setup(settle=10)        # wait 10 s after a reopen
shutter_suspend.enabled = False         # bypass (scans then run with no beam!)
shutter_suspend_setup()                 # arm again
```

Turning the hold off applies to the next scan, not one already held. To free
a held scan: open the shutters, or press Ctrl-C in the console.

---

## Macro tab

Write a **macro** — a sequence of scans and moves that runs as one plan, so
Ctrl-C, pause and resume apply to the whole thing.

- Left: **components** — Loop, Set value, Wait, Scan, Go to peak, Print,
  Code. Each inserts code at the cursor.
- Right: the editor. Edit freely.
- **Load** checks the code and defines the macro (nothing runs).
- **Run** runs it as `RE(name())`.
- **Save / Open** — `.py` files, default folder `macros/` in the working
  directory.

### A macro is a generator function

```python
import bluesky.plan_stubs as bps

def align():
    for step in [0.5, 0.05]:
        yield from lup(sl1.vcen, -step, step, 41, 1.0)
        yield from cen()

def temperature_series():
    for t in [10, 20, 50, 100]:
        yield from bps.mv(temp340.control, t)     # set the temperature
        yield from bps.sleep(300)                 # wait 5 min
        yield from ascan(psic.eta, 10, 12, 41, 1.0, md={"temperature": t})
```

Rules: every step starts with `yield from`; use `bps.sleep(s)` (not
`time.sleep`); inside a macro, call scans **without** `RE(...)`.

Run it from the console:

```python
%run -i macros/align.py     # load it (or paste the definition)
RE(align())
```

Use `%run -i`, not plain `%run`. The `-i` runs the file inside the
current session, so the macro can use everything already loaded (`lup`,
`cen`, `psic`, `sl1`, `bps`, ...) without importing it. Plain `%run` starts
from an empty namespace, where those names do not exist.

---

## Scan plot tab

Live plot of the running scan.

- One curve per detector channel; the **Plot** boxes choose which are shown.
- **Mon** divides every curve by a monitor channel (e.g. `It / I0`).
- Grid scans show as a live image.
- **Peak row**: `cen`, `com`, `max`, `min`, `fwhm` of the chosen curve, with
  dotted markers on the plot and **Go to cen/com/max/min** buttons.
- **Pop out** moves the plot to its own window.

### Console equivalents — move to a feature of the last scan

```python
RE(cen())          # centre of the peak (half-maximum midpoint)
RE(com())          # centre of mass
RE(maxi())         # maximum
RE(mini())         # minimum
RE(cen(psic.eta, detector="Ion Chamber 4"))            # say which axis / channel
RE(cen(detector="Ion Chamber 4", monitor="Ion Chamber 1"))   # normalised
```

`cen()` with no arguments works when the last scan had **one** axis and
**one** plotted detector channel; otherwise it says which to choose. Channel
names can contain spaces — use the names shown in the plot.

---

## HKL tab

Set up the sample orientation and move in reciprocal space. A selector at
the top picks **psic** (red: REAL MOTORS) or **psic_sim** (green: simulator).

| Group | Does |
|---|---|
| Samples & lattice | add/select a sample, set a b c α β γ |
| Reflections | add (at current position or typed angles), edit, delete; mark first/second orienting |
| Compute UB | orientation matrix from the two orienting reflections |
| Mode | geometry mode; **Fixed angles** for the axes the mode holds constant; ψ |
| ψ reference | the azimuthal reference vector h2 k2 l2 |
| Current position | h k l, six angles, 2θ, ψ, wavelength/energy |
| Calculate and move | hkl → angles; **Move** asks for confirmation, then moves |
| Configuration | save the orientation to a file; load from a file or from a previous scan |
| 3D view | model of the diffractometer (current or calculated angles) |

### Console equivalents

The console hkl commands act on the **real** `psic` unless told otherwise.

```python
wh                                    # where am I (no parentheses)

# Sample and lattice
newsample()                           # asks for name and lattice
setlat(5.431, 5.431, 5.431, 90, 90, 90)
sampleChange("Si")                    # select a sample
list_reflections()

# Orientation
or0(0, 0, 4)                          # current motor position is (0 0 4) -> 1st reflection
or1(2, 2, 0)                          # current position is (2 2 0) -> 2nd reflection
setor0()  /  setor1()                 # same, typing the angles (asks)
compute_UB()                          # orientation matrix from the two
list_orienting()
or_swap()                             # swap first and second
set_orienting()                       # choose which reflections orient (asks)
del_reflection()                      # (asks)

# Mode, fixed angles, azimuth
setmode("psi_constant_vertical")      # or setmode() to choose from a list
freeze()                              # set the constant axes' values (asks)
setaz(0, 0, 1)                        # psi reference vector h2 k2 l2
freeze_psi(90)                        # fixed psi

# Calculate and move
ca(1, 1, 1)                           # angles for (1 1 1); nothing moves
%ca 1 1 1                             # same, as a shortcut
RE(br(1, 1, 1))                       # move there
ubr(1, 1, 1)                          # same, without RE(...)
%ubr 1 1 1                            # same, as a shortcut
RE(an(30, 15))                        # move delta and eta (degrees)
uan(30, 15)                           # same; also %uan 30 15
RE(mv(psic.h, 1.0, psic.k, 1.0, psic.l, 1.0))   # same as br, via the pseudo axes
```

The simulator directly: `psic_sim.forward(1, 1, 1)`, `psic_sim.wh()`,
`RE(mv(psic_sim.h, 1, psic_sim.k, 1, psic_sim.l, 1))`.

### Saving and restoring an orientation

```python
write_diffractometer_config_file("si_sample")        # -> si_sample_6idb_config.yml
read_diffractometer_config_file()                    # list files in this folder, choose one
read_diffractometer_config_scan(42)                  # orientation saved with scan 42
```

Every scan on `psic` saves the orientation with it, so it can always be
restored from the scan. Restoring changes where later moves go, but moves
nothing by itself; wavelength and mode are left as they are.

---

## Detectors tab

Choose what scans read, and the per-scan options that depend on detectors.

### Detector channels
A tree of every detector channel with four choices each:
**hinted** (read and plotted), **normal** (read, not plotted), **config**
(recorded once per scan), **omitted** (not read). Apply when idle.

```python
counters                                          # current selection
counters()                                        # interactive: shows a numbered table, asks
counters.plotselect(dets=[4, 8], mon=0)           # row numbers from that table
```

`plotselect` takes **row numbers**, not channel names — run `counters()`
once to see the table. (Names are accepted only in the GUI's start-up
settings, `configs/iconfig.yml` → `GUI: AUTO_SETUP: COUNTERS`.)

Detectors available: `scaler` (ion chambers, time) and `lambda250k` (area
detector; Stats1–Stats4 are ROI 1–4, Stats5 is the whole frame).
Set the ROI sizes with `lambda250k.image_roi1(xsize, ysize)` … `image_roi4`
(see [Device reference](#device-reference)).

### Also record during scans (extra devices)
Any device can be recorded at every scan point — a thermometer, the
capacitance bridge, a source meter. **Add… / Remove**.

```python
counters.extra_devices                       # list
counters.extra_devices = [temp340, ah2700a]  # set the list (device objects, not names)
counters.extra_devices = []                  # clear
```

Do not put such devices in the detector list; extras is the right place.

### Polarization analyzer energy tracking
Tracking on/off, d-spacing (Å), crystal name, current `thp`/`tha`/`ttha` and
the Bragg angles at the present energy. See
[Energy and energy tracking](#energy-and-energy-tracking).

```python
analyzer_setup(d_spacing=1.9202, crystal="Cu 220")
analyzer_setup(tracking=True)
analyzer_calc()                   # angles at the present energy
```

### Automatic attenuation
At each scan point, if the watched channel is above **high** the filters
close a step and the point is re-taken; below **low** they open a step.
Rejected readings are discarded. After a scan the filters are parked
(default: closed).

```python
attenuation_setup(
    signal=lambda250k.stats5.max_value,           # brightest pixel on the detector
    low=200, high=3000,
    counter_signal=lambda250k.stats5.array_counter,
)
attenuation_setup(factor=10)          # fixed step ×10 (default "auto")
attenuation_setup(after_scan="min")   # park at the scan's most attenuated value
auto_atten                            # settings
auto_atten.enabled = False            # off, settings kept
filters.allout()                      # remove all filters by hand
```

`after_scan`: `"closed"` (default, all filters in), `"min"`, a number such as
`1e-6`, or `None` (leave as is). Check a blank frame first: a hot pixel makes
every point look too bright.

### PVA streaming cache
Starts the PVA streaming writer before each scan and stops it after.

```python
pva_streaming_setup()                  # arm
pva_streaming_setup(enabled=False)     # disarm
pva_stream                             # settings and the next file name
```

The path PVs hold only 39 characters, so the home folder is written as `~`.

---

## Beam control tab

### B station shutter
Shutter and hutch-search lights, **Open** / **Close**. Opening waits for the
hutch search; Ctrl-C ends the wait.

```python
open_b_shutter()                 # NOT inside RE(...)
open_b_shutter(timeout=1800)     # give up after 30 min
close_b_shutter()
station_shutters.is_open         # True / False
```

### Beam position feedback
**Requested** (the flag) and **Actually running** (whether feedback really
runs — it also needs other beamline conditions). Works during a scan.

```python
feedback_on()
feedback_off()
feedback_is_on()                 # True / False / None if unreadable
beam_control.feedback_active.get()
```

### Undulator energy tracking
Whether the undulator follows `energy`, and an energy offset (keV).

```python
undulators.us.tracking.put(True)        # True/False only
undulators.us.energy_offset.put(0.05)   # keV
energy.tracking                         # table of all tracking devices
energy.tracking_setup(["undulators_us"])  # exactly these track, the rest stop
```

For the analyzer use `analyzer_setup(tracking=True)` rather than
`tracking_setup`: it refuses to turn tracking on before the d-spacing is set,
which would otherwise make every energy move fail.

### Double mirror
Strip selection for each mirror, pitch (mrad) and height (mm), mirror2
tracking mirror1, height offset, and mirror1's bender.

```python
double_mirror                                   # settings, positions, target
RE(mirror_strip("mirror1", "Pd sagittal focus"))
RE(mirror_y(angle=2.6))                         # mirror1, mirror2 follows
RE(mirror_y(angle=2.6, y_avg=1.0, track=False)) # mirror1 alone
RE(mirror2_y(angle=-2.6, y_avg=9.37))           # mirror2 alone (tracking off)
double_mirror_setup(tracking=True, offset=-0.1) # remembered between sessions
RE(mvr(mirr1.bender, 100))                      # bender tweak
```

With tracking: `mirror2.y_avg = mirror1.y_avg + 2·θ·1590/1000 + offset`
(θ in mrad), `mirror2.y_angle = −θ`. Strip names: see `double_mirror`.

---

## Devices tab

A searchable table of every device: name, class, PV prefix, labels, whether
it is connected, and whether it is in the **Baseline** (recorded at the start
and end of every scan). **Refresh** re-reads it.

A red **OUT** in the Baseline column means the device is labelled `baseline`
but is not being recorded — usually because its IOC was down when the session
started. Select one or more rows (Ctrl/Shift-click) and:

- **Connect** — runs `connect_device(name)` in the console: waits for the
  connection, applies the device's default settings, and puts it back in the
  baseline if it is labelled `baseline`.
- **Remove from baseline** — runs `remove_device(name)`: stops recording it.
  The device stays usable; **Connect** puts a labelled device back.

Both run through the console (so they appear in the history) and only when
no scan is running.

```python
oregistry.device_names           # all device names
oregistry["sl1"]                 # a device by name
sl1.summary()                    # its parts
sl1.read()                       # its current readings
listdevice(sl1)                  # table of its signals (apstools)
```

---

## Energy and energy tracking

`energy` is the beamline energy (keV). Setting it moves the monochromator
**and** every device whose tracking is on, in the same move.

```python
energy.get()                          # present energy
RE(mv(energy, 8.0))                   # move (mono + tracking devices)
RE(ascan(energy, 7.10, 7.15, 51, 1.0))
RE(ascan(energy, 7.10, 7.15, 51, 1.0, fixq=True))   # keep hkl fixed
energy.tracking                       # which devices track
```

Moving `mono.energy` directly moves **only** the monochromator — nothing
tracks.

### Devices that can track the energy

| Device | Tracking flag | Notes |
|---|---|---|
| `undulators.us` | `undulators.us.tracking` | plus `energy_offset` (keV) |
| `analy` | `analy.tracking` | needs the d-spacing; off at every start |

### Polarization analyzer

| Axis | Motor | What it does |
|---|---|---|
| `analy.thp` | `6idb1:m22` | rotates the analyzer stage: selects σ or π channel |
| `analy.tha` | `6idb1:m21` | analyzer crystal θ |
| `analy.ttha` | `6idb1:m23` | analyzer 2θ |
| `analy.energy` | (pseudo) | moves `tha` and `ttha` together to the Bragg angles |

Bragg condition: `λ = 12.39842 / E`, `tha = asin(λ / 2d)`, `ttha = 2·tha`.

```python
analyzer_setup(d_spacing=1.9202, crystal="Cu 220")   # set the crystal (Å)
analyzer_setup(tracking=True)                        # follow the energy
analyzer_setup(tracking=False)
analyzer_calc()               # tha, ttha at the present energy
analyzer_calc(8.0)            # ... at 8 keV
RE(mv(analy.energy, 8.0))     # move the analyzer only
RE(mv(analy.thp, 90))         # rotate the stage (the σ and π angles depend on the setup)
analy                         # summary
```

**Calibrating** — when sitting on the analyzer peak, make the motor readings
equal the Bragg angles (nothing moves; motor offsets change):

```python
analyzer_calibrate()          # shows old -> new, asks Apply? [y/N]
analyzer_calibrate(8.0, confirm=False)
# prints an undo line, e.g.
# analy.tha.set_current_position(20.0); analy.ttha.set_current_position(40.0)
```

---

## Device reference

All devices are available by name in the console. `"baseline"` devices are
recorded at the start and end of every scan.

**A device whose IOC is down at startup is left out of the baseline**, so it
cannot make scans fail. It is still defined, and the startup log names it
(`Device 'rp100' is not connected; left it out of the baseline`). Once its
IOC is back:

```python
connect_device("rp100")        # connect; rejoins the baseline if labelled
remove_device("rp100")         # take a device out of the baseline by hand
```

### Source and optics

| Name | What | Main parts |
|---|---|---|
| `energy` | beamline energy (keV); moves mono + tracking devices | `energy.get()`, `energy.tracking` |
| `mono` | Kohzu double-crystal monochromator (`6ida1:`) | `energy` (keV, 2.6–32), `th`, `y2`, `thf2`, `chi2` |
| `undulators` | undulator (`S06ID:`) | `us.energy`, `us.tracking`, `us.energy_offset` |
| `status_aps` | APS machine status (read only) | ring current, modes, shutter permit |
| `wbslit` | white-beam slit, A station | `horizontal`, `diagonal`, `pitch`, `yaw` |
| `mirror1`, `mirror2` | double-bounce mirrors | `y_angle` (mrad), `y_avg` (mm), `x_avg` (strip), `x_angle`, `*_up`, `*_down` |
| `mirr1` | mirror1 bender | `bender` |
| `double_mirror` | (settings object) mirror pair: strips, tracking, offset | see Beam control |
| `crl` | compound refractive lenses (`6idbSoft:TRANS:`) | `xtrans`, `ytrans`, `ztrans`, `pitch`, `yaw`, `lens1`…`lens10` |
| `filters` | attenuator bank (`6idb1:filter:`) | `transmission`, `allin()`, `allout()` |
| `sl1`, `sl2`, `sl3` | 4-blade slits | `top`, `bot`, `out`, `inb`, `vcen`, `vsize`, `hcen`, `hsize` |
| `sl4` | slit (centre/gap motors) | `vcen`, `vsize`, `hcen`, `hsize` |
| `beam_control` | beam-position feedback | `feedback`, `feedback_active` |
| `station_shutters` | A/B shutter state, hutch search, B open/close | `a_closed`, `b_closed`, `a_searched`, `b_searched`, `is_open` |
| `shutter` | simulated shutter (testing) | |

### Tables, sample environment, analyzer

| Name | What | Main parts |
|---|---|---|
| `opty2` | optics table | `hu`, `hd`, `v1`, `v2`, `v3` |
| `diff` | diffractometer table | `x`, `y1`, `y2` |
| `cryo` | cryostat stage | `x`, `y`, `z` |
| `analy` | polarization analyzer | `thp`, `tha`, `ttha`, `energy`, `d_spacing`, `tracking` |
| `temp340` | LakeShore 340 temperature controller (`6idb1:LS340:TC1:`) | control and sample loops |
| `keithley2400` | Keithley 2400 source meter | `inp.voltage`, `inp.current`, `meas.voltage`, `meas.current`, `source_function` |
| `rp100` | Razorbill RP100 strain-cell supply | `output1`, `output2` (`voltage`, `voltage_pv` setpoint, `slew`, `temperature`) |
| `ah2700a` | Andeen-Hagerling capacitance bridge | `capacitance`, `loss` |

### Diffractometers

| Name | What |
|---|---|
| `psic` | **real** 6-circle (E6C), `6idb1:`; axes `mu` (m28), `eta` (m17), `chi` (m19), `phi` (m20), `nu` (m29), `delta` (m18); pseudo axes `h`, `k`, `l`; wavelength from the mono; in the baseline (h, k, l and the six angles recorded at the start and end of every scan) |
| `psic_sim` | simulator, same geometry, nothing moves |
| `psic_psi`, `psic_q` | ψ and Q engines on the real motors (used for the ψ and 2θ readouts) |

### Detectors and data

| Name | What |
|---|---|
| `scaler` | scaler `6idb1:scaler1`: Time and ion chamber channels |
| `lambda250k` | Lambda 250K area detector; `stats1`–`stats4` = ROI1–4, `stats5` = whole frame |
| `lambda250k_rois` | ROI positions and sizes (recorded with every scan) |
| `hkl_pvs` | UB matrix and detector geometry PVs for image conversion |
| `pva_stream` | PVA streaming cache control |
| `sim_motor`, `sim_det` | simulated motor and detector for testing |

Useful detector commands:

```python
lambda250k.image_cen(256, 256)     # detector centre pixel (used for hkl conversion)
lambda250k.image_roi1(20, 20)      # ROI1: 20 x 20 pixels, centred on that pixel
lambda250k.image_roi2(50, 50)      # ROI2: 50 x 50
lambda250k.image_roi3(100, 20)     # ROI3: 100 wide (x) by 20 high (y)
lambda250k.image_roi4(200, 200)    # ROI4: 200 x 200
lambda250k.image_distance(400.644) # sample-to-detector distance, mm
lambda250k.image_distance()        # read it back (mm)
hkl_pv                             # all the image-conversion values: UB, centre, distance
                                   # (also publishes psic's h k l to 6idb:spec:H/K/L)
lambda250k.save_images_off()       # don't write images for the next scans
lambda250k.save_images_on()
scaler.channels                    # scaler channels
```

`image_roi1` … `image_roi4(xsize, ysize)` set the size of ROI 1–4, in
pixels, centred on the centre pixel from `image_cen`. ROI *n* is what
`Stats`*n* sums, so this sets what the Stats1–Stats4 detector channels count.
The centre is 256, 256 at every session start, so set `image_cen` first, then
the ROIs. These are plain commands (no `RE(...)`), and they take effect
immediately.

`lambda250k.image_distance(mm)` sets the **sample-to-detector distance in
mm** that the area-detector analysis uses to convert images to reciprocal
space (together with the UB matrix and the centre pixel from `image_cen`);
with no argument it reads it. It writes the same PV as `hkl_pvs.distance`
(`6idb1:DetectorSetup:Distance`). Unlike the centre pixel it lives in EPICS,
so it keeps its value across session restarts, and it is recorded at the
start and end of every scan.

### Temperature (LakeShore 340)

```python
temp340.sample.readback.get()       # sample temperature
temp340.control.readback.get()      # control sensor
RE(mv(temp340.control, 50))         # setpoint 50 K, waits until reached
counters.extra_devices = [temp340]  # record the temperature at every point
```

---

## Console command reference

### Session and data

| Command | Does |
|---|---|
| `experiment_setup(base_path, sample=, base_name=)` | set experiment folder, sample, base name |
| `experiment_change_sample(sample, base_name=None)` | change sample (and base name) |
| `experiment` | show experiment settings |
| `newSpecFile(title, scan_id=True, RE=RE)` | new SPEC file, scan # resets to 1 |
| `spec_comment("text")` | comment into the SPEC file |
| `counters()` / `counters.plotselect(dets=[rows], mon=row)` | choose detectors and monitor (row numbers from `counters()`) |
| `counters.extra_devices = [...]` | devices recorded at every point |
| `RE.md["proposal_id"] = "..."` | run metadata |
| `cat[-1]` | the last scan from the catalog |

### Scans and moves (plans — use `RE(...)`)

| Command | Does |
|---|---|
| `count(num, time)` | repeated readings |
| `ascan(m, start, stop, ..., points, time)` | absolute scan |
| `lup(m, start, stop, ..., points, time)` | relative scan |
| `grid_scan(m1, s, e, n1, m2, s, e, n2, time)` | absolute mesh |
| `rel_grid_scan(...)` | relative mesh |
| `flyscan(m, start, stop, frames, period, exposure=None)` | fly scan with the Lambda ([Fly scans](#fly-scans)) |
| `flylup(m, start, stop, frames, period)` | relative fly scan |
| `flygrid(step, s, e, n, fly, s, e, frames, period, snake=False)` | stepped × flown mesh |
| `flyrel_grid(...)` | relative stepped × flown mesh |
| `mv(m, pos, ...)` / `mvr(m, delta, ...)` | move / move relative |
| `cen()`, `com()`, `maxi()`, `mini()` | go to a feature of the last scan (`cen2`, `maxi2`, `mini2` are aliases) |
| `br(h, k, l)` | move diffractometer to hkl (`ubr(h, k, l)` / `%ubr h k l` without `RE`) |
| `an(delta, eta)` | move delta and eta (`uan(delta, eta)` / `%uan delta eta` without `RE`) |
| `mirror_strip(mirror, strip)`, `mirror_y(...)`, `mirror2_y(...)` | mirror moves |
| `wait_for_searched("B")` | wait for the hutch search |

### Shortcuts (magics)

`mov motor pos [motor pos ...]`, `movr motor delta [...]`, `%ca h k l`, `%ubr h k l`,
`%uan delta eta`, `%wa`, `%ct` — see
[SPEC-style shortcuts](#spec-style-shortcuts-magics).

### HKL (functions — no `RE`)

`wh`, `ca(h,k,l)`, `ubr(h,k,l)`, `uan(delta,eta)`, `newsample()`, `setlat(a,b,c,al,be,ga)`,
`sampleChange(name)`, `sampleRemove(name)`, `list_reflections()`,
`or0(h,k,l)`, `or1(h,k,l)`, `setor0()`, `setor1()`, `compute_UB()`,
`calc_UB(r1, r2)`, `list_orienting()`, `or_swap()`, `set_orienting()`,
`del_reflection()`, `setmode(mode)`, `freeze()`, `setaz(h2,k2,l2)`,
`freeze_psi(psi)`, `write_diffractometer_config_file(name)`,
`read_diffractometer_config_file()`, `read_diffractometer_config_scan(scan)`.

### Beam, shutters, energy (functions — no `RE`)

| Command | Does |
|---|---|
| `open_b_shutter()`, `close_b_shutter()` | B-station shutter |
| `feedback_on()`, `feedback_off()`, `feedback_is_on()` | beam-position feedback |
| `double_mirror_setup(tracking=, offset=)` | mirror pair settings |
| `energy.tracking`, `energy.tracking_setup([...])` | energy tracking |
| `analyzer_setup(d_spacing=, crystal=, tracking=)` | analyzer crystal, tracking |
| `analyzer_calc(E=None)` | analyzer angles |
| `analyzer_calibrate(E=None, confirm=True)` | relabel tha/ttha to the Bragg angles |

### Per-scan options (functions — no `RE`)

| Command | Does |
|---|---|
| `attenuation_setup(...)`, `auto_atten` | automatic attenuation |
| `pva_streaming_setup(...)`, `pva_stream` | PVA streaming cache |
| `shutter_suspend_setup(settle=)`, `shutter_suspend` | shutter hold |
| `hkl_pv_setup(...)`, `hkl_pv` | publish UB/detector geometry to the conversion PVs, and psic's present h k l to `6idb:spec:H/K/L` (on by default, every 1 s) |

### Testing without hardware

```python
RE(ascan(sim_motor, -1, 1, 21, 0.1, detectors=[sim_det]))
psic_sim.wh()
from id6_b.plans.sim_plans import *
RE(sim_count_plan())
```

---

## Data files

The GUI starts the session in its **working directory**, currently
`/home/beams18/USER6IDB/Data`. That is the experiment folder, and each
sample gets its own sub-folder in it: the **experiment path** is
`<working directory>/<sample>`, e.g. `/home/beams18/USER6IDB/Data/test`.

| What | Where (working directory `/home/beams18/USER6IDB/Data`, sample `test`, base name `scan`) |
|---|---|
| SPEC file | `Data/MM_DD_<title>.dat` (see Session tab) |
| HDF master file (NeXus) | `Data/test/scan_NNNNN_master.hdf`, one per scan |
| Lambda images | `Data/lambda/test/scan_NNNNN.h5`, one per scan, same number as the master |
| Catalog (databroker) | `cat`, catalog name `6idb`; `cat[-1]`, `cat[42]` |
| Orientation files | `Data/<name>_6idb_config.yml` |
| Macros | `Data/macros/*.py` |
| Console log | `Data/console.log` (Session tab) |

All paths are under `/home/beams18/USER6IDB/`. Check them in the console:

```python
import os; os.getcwd()                # working directory
experiment.experiment_path            # where the master files go
```

### HDF master file

Every `count`, `ascan`, `lup`, `grid_scan` and `rel_grid_scan` writes one
NeXus master file:

```
<experiment path>/<base>_NNNNN_master.hdf
e.g.  /home/beams18/USER6IDB/Data/test/scan_00042_master.hdf
```

- `<experiment path>` is the working directory plus the sample
  (`experiment.experiment_path`), `<base>` is the file base name, and `NNNNN`
  is the scan number with 5 digits. All three are set in **Session → New
  data file**, or with `experiment_setup()` / `experiment_change_sample()`.
- It holds the scan's metadata and every data stream (the scan points and the
  baseline readings taken at its start and end).
- The Lambda images are not copied in. The master holds a link,
  `/entry/externals/lambda250k`, to that scan's image file, e.g.
  `../lambda/test/scan_00042.h5` from `Data/test/`. The link is relative, so
  copy the whole `Data/` folder to keep it working; moving the master file
  alone breaks it. (Images always go under `Data/lambda/`, the only folder the
  detector may write to. An experiment folder outside `Data/` gets its path
  repeated there, e.g. `~/other/S1` → `Data/lambda/other/S1`.)
- **It is never overwritten.** If the file already exists, the scan refuses to
  start (`FileExistsError: The file … already exists`). That happens when the
  scan number restarts under a base name that was used before; see
  [Troubleshooting](#troubleshooting-and-faq).

```python
experiment.experiment_path            # folder the master files go in
experiment.file_base_name             # <base>
RE.md["scan_id"] + 1                  # number the next scan will get
```

Reading back a scan:

```python
run = cat[-1]
run.metadata["start"]                 # what was done
run.primary.read()                    # the data table (avoid with images)
```

---

## Troubleshooting and FAQ

**The console is busy and nothing responds.** A scan or move is running.
Press Ctrl-C (twice for immediate), then `RE.abort()` or `RE.resume()`.

**A scan does not start: "At least one suspender has tripped".** A station
shutter is closed. Open it (`open_b_shutter()` — first Ctrl-C if needed), or
bypass the hold: `shutter_suspend.enabled = False`.

**`AttributeError: preset_monitor`.** A non-detector device was put in the
detector list. Use `counters.extra_devices` instead.

**The analyzer did not follow the energy.** Check `analy.tracking` is on
(`analyzer_setup(tracking=True)`), the d-spacing is set, and that the energy
was moved with `energy`, not `mono.energy`.

**Energy move fails: "below the minimum of an analyzer".** The energy is
below what the analyzer crystal reaches (λ > 2d). Turn analyzer tracking off
or choose another crystal.

**`cen()` asks which detector/axis.** Pass them:
`RE(cen(psic.eta, detector="Ion Chamber 4"))`.

**A scan refuses to start: `FileExistsError: The file …_master.hdf already
exists`.** The master file for that scan number is already there, because
the scan number restarted under a base name used before. Start a new data
file with a different base name or sample (**Session → New data file**, or
`experiment_change_sample("S2", base_name="scan2")` and `newSpecFile(...)`).
Existing files are never overwritten.

**The next scan number is not 1 after a new file.** The SPEC file already
existed, so the counter continues it. Use a new title.

**Feedback "requested but not running".** Another beamline condition of the
feedback calc is not met; the Beam control tab shows the expression.

**Everything is wrong / session stuck.** Toolbar **Restart Bluesky**. Save the
orientation first if you can: `write_diffractometer_config_file("backup")`.

---

## LLM control through MCP

An AI assistant can be connected to the running GUI session (the `id6b-mcp`
server). It can set up the hkl orientation, read positions and the last scan,
and change settings. **It cannot move anything by itself**: moves, scans,
mirror moves and the shutter are *requests* that appear in the **Agent** tab
for you to Approve or Reject (unless you turned on the time-limited
auto-approve).

Scans it may request include the four fly plans (`run_scan` with
`plan="flygrid"`, `snake=True`, ...); the banner then lists the fly motor's
run-up and run-out positions, which were checked against its soft limits.

Settings it changes immediately (and prints as `[LLM] ...` lines in the
console): hkl setup, attenuation, PVA streaming, shutter hold, feedback,
mirror settings, extra devices, orientation files.

The GUI must be running for the server to connect.
