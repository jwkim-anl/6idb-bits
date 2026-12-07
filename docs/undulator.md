# Undulator energy tracking

How to make the 6-ID-B undulator follow the monochromator, and how to stop it.

## What tracking means

`energy` is the beamline energy signal. When you set it, it always moves the
monochromator, and it *additionally* moves any device that is both

1. registered with the label `track_energy` — at 6-ID-B that is
   `undulators.us`, whose registered name is **`undulators_us`**, and
2. carrying a `tracking` flag that is `True`.

The tracked device is sent to `requested_energy + energy_offset`, so the
undulator sits a fixed distance above the mono.

```python
RE(mv(energy, 20.5))     # mono -> 20.5 keV, undulator -> 20.5 + offset
```

With tracking off, the same command moves the mono alone and the undulator
stays where it is.

## Turn tracking on

```python
undulators.us.tracking.put(True)
```

## Turn tracking off

```python
undulators.us.tracking.put(False)
```

## Check what is tracking

```python
energy.tracking
```

```
=== Tracking Status ===
+-------+---------------+-----------+
| Index | Device        | Tracking? |
+=======+===============+===========+
| 1     | undulators_us | True      |
+-------+---------------+-----------+

=== note that the monochromator is always tracked ===
```

The mono is not in the table because it is not optional — it defines the
beamline energy.

## The `tracking_setup()` trap

`energy.tracking_setup(names)` sets `tracking = True` for every name you pass
and `False` for every other trackable device. It looks like the obvious way to
turn everything off, and it is not:

```python
energy.tracking_setup([])        # does NOT turn tracking off
```

An empty list means *"prompt me"*, not *"select nothing"*. It drops into an
interactive prompt — and in the GUI's Jupyter kernel stdin is closed, so it
**hangs the kernel**. Use it only from a plain IPython session.

At the prompt:

| You type | Result |
|---|---|
| Enter (nothing) | keeps the current selection |
| `1` | tracks device 1 only |
| a single space | turns **all** tracking off |

Both behaviours were verified against the live code. The space is the only way
to deselect everything from the prompt, which is obscure enough that
`undulators.us.tracking.put(False)` is the better habit.

With more than one trackable device you can also turn one off by listing the
others:

```python
energy.tracking_setup(["some_other_device"])   # undulators_us goes False
```

At present `undulators_us` is the only trackable device, so there is no such
list and the direct `put` is the only non-interactive route.

## Settings that make tracking useful

Tracking is only as good as these two, and neither is set for you.

**Offset** — how far above the mono the undulator sits, in keV. Measure it at
a position you have already tuned by hand:

```python
undulators.us.energy.readback.get() - energy.get()     # e.g. 0.10
undulators.us.energy_offset.put(0.10)
```

**Harmonic** — must match the harmonic you are actually using. This writes the
IOC's `HarmonicValueC`, so it is a real change to the undulator controller,
not a soft setting.

```python
undulators.us.harmonic_value.put(3)      # 3 suits ~20 keV
```

Rough guide: harmonic 1 below ~8.6 keV, 3 up to ~18 keV, 5 above.

**Deadband** — a move smaller than `energy_deadband × harmonic_value` is
skipped rather than waited on. At the default 0.001 keV and harmonic 3 that is
3 eV.

```python
undulators.us.energy_deadband.get()      # 0.001
```

## What does not survive a restart

`tracking`, `energy_offset` and `energy_deadband` are soft signals held in the
Python session, not PVs. A new session starts with tracking **off** and the
offset back at **0**, so both have to be set again. `harmonic_value` is a real
PV and does persist.

## Quick reference

| Action | Command |
|---|---|
| Tracking on | `undulators.us.tracking.put(True)` |
| Tracking off | `undulators.us.tracking.put(False)` |
| Show state | `energy.tracking` |
| Set offset | `undulators.us.energy_offset.put(0.10)` |
| Set harmonic | `undulators.us.harmonic_value.put(3)` |
| Read undulator energy | `undulators.us.energy.readback.get()` |
| Read mono energy | `energy.get()` |
| Move both | `RE(mv(energy, 20.5))` |

## Which undulator

The 6-ID straight section is canted and holds two insertion devices. Only the
upstream one feeds 6-ID-B:

| | Upstream (`undulators.us`) | Downstream |
|---|---|---|
| PV prefix | `S06ID:USID:` | `S06ID:DSID:` |
| Device | APS27#5S | APS23#3S |
| Feeds | **6-ID-B** | the other branch |

The downstream ID is deliberately not created in `devices.yml`, and there is no
phase shifter at 6-ID (`S06ID:ILPS:` does not exist).
