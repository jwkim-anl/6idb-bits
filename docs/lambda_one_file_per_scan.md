# Lambda 250K: one HDF5 file per scan

Date: 2026-09-29. Status: tested offline against a simulated (fake-PV)
detector only. **Not yet tried on the real Lambda IOC.**

## What was wrong

- **One file per point.** `hdf1` used ophyd's `FileStoreHDF5SingleIterativeWrite`
  ("AD_HDF5_SINGLE"), so a 51-point scan wrote 51 files, named with random
  uids in `.../Data/lambda/YYYY/MM/DD/`.
- **No link from the scan.** `local_scans._setup_paths` checks whether a
  detector has `setup_images()` / `save_image_flag`. The Lambda had neither,
  so the NeXus master file never linked its images.
- **Auto-attenuation makes more frames than points.** Each retake triggers
  the detector and writes a frame, but the retake's event is dropped. In the
  data file, frame *n* is therefore not always event *n*.

## What changed

| File | Change |
|---|---|
| `src/id6_b/devices/ad_filestore.py` | **new.** `FileStoreHDF5PerScan` mixin, adapted from POLAR's `FileStoreHDF5IterativeWriteEpicsName` (`polar_example/.../ad_mixins.py`). |
| `src/id6_b/devices/lambda_detector.py` | `MyHDF5Plugin` uses the new mixin, gains a `frame_index` signal, and adds `setup_images()`, `save_image_flag`, `save_images_on()` / `save_images_off()`. `trigger()` now calls `generate_datum()`, not the deprecated `dispatch()`: same behaviour, no warning. |
| `CLAUDE.md` | The Lambda paragraph that said `setup_images()` does not exist was rewritten. |
| `docs/backups/*.orig` | Copies of the two edited files from before this change (see Undo). |

No change was needed in `local_scans.py`, `nexus_data_file_writer.py`,
`devices.yml` or `configure_lambda()`.

### How it works now

1. `local_scans._setup_paths` calls `lambda250k.setup_images(experiment_path, base_name, scan_id)`.
   That names the file
   `/home/beams18/USER6IDB/Data/lambda/<experiment_path relative to home>/<base_name>_<scan_id:05d>.h5`,
   with the same number as `<base_name>_<scan_id:05d>_master.hdf`. For
   example, the experiment `/home/beams18/USER6IDB/6idb-bits/S1` gives
   `Data/lambda/6idb-bits/S1/scan_00042.h5`. The file lives under `Data/lambda/`
   because the detector IOC only has write permission there (changed
   2026-09-29). It is therefore **not** beside the master file, and the
   master links it at `/entry/externals/lambda250k` by a path **relative to
   the master's folder** (`../lambda/test/scan_00042.h5`; changed 2026-09-30,
   it was absolute). HDF5 resolves that against the master file's own folder,
   not the working directory, so the link survives copying the whole `Data/`
   tree elsewhere, but not moving the master file on its own. The start
   document still records the full path as `detectors_file_full_path`. An
   experiment outside the home directory keeps its full path under `Data/lambda/`
   (`/tmp/x` → `Data/lambda/tmp/x/`), and a warning is logged.
2. At stage, the plugin's `FilePath` is set to the same folder as the IOC
   sees it, `/net/s6iddserv/export/beams18/USER6IDB/Data/lambda/<experiment_path>/`
   (`LAMBDA_IOC_DATA`). `FileName`
   and `FileNumber` are also set, along with `FileWriteMode=Stream`,
   `NumCapture=0` and `Capture=1`. This opens **one file**.
3. Every trigger adds one frame. Its datum carries
   `point_number` = the frame's index in the file.
4. At unstage, `Capture` is set back to 0, which closes the file.

The file is never overwritten: if it already exists, stage raises `OSError`,
and `_setup_paths` refuses the scan before that anyway. Outside `local_scans`
(e.g. a bare `RE(bp.count([lambda250k]))`), the file falls back to the old
date directory with a unique name. That is still one file per scan.

### Auto-attenuation: more frames than points

The file keeps **every** frame, including the rejected retakes. Nothing is
deleted, so you can still see what each retake looked like. Frames are
matched to points two ways:

- **databroker / tiled**: each accepted event's datum has the `point_number`
  of its own frame. So `run.primary.read()["lambda250k_image"]` returns
  exactly the accepted frames, one per point. Checked against
  `AreaDetectorHDF5Handler`: `point_number=3` returns frame 3.
- **reading the HDF5 file directly** (h5py, the NeXus master): use the new
  per-point column `lambda250k_hdf1_frame_index`. Row *n* of the primary
  stream is frame `frame_index[n]` of the file.

  ```python
  import h5py
  with h5py.File("scan_00042_master.hdf") as f:
      idx = f["/entry/streams/primary/lambda250k_hdf1_frame_index/value"][()]
      imgs = f["/entry/externals/lambda250k/.../data"][idx]   # accepted frames only
  ```

  (Adjust the dataset path to the IOC's HDF5 layout.) Without attenuation,
  `idx` is just `0, 1, 2, …`.

### New console commands

```python
lambda250k.save_images_off()   # next scans: stats only, no image file
lambda250k.save_images_on()    # back to writing (the default)
lambda250k.save_image_flag     # True/False
```

## Check on the beamline before trusting it

1. Run `RE(count(3, 0.1))` with the Lambda selected. Confirm there is exactly
   one `Data/lambda/<experiment_path>/<base>_NNNNN.h5`, and that it has
   3 frames.
2. Confirm the master file's `/entry/externals/lambda250k` link opens. The
   link target is `/entry/instrument`, which assumes the IOC's default
   HDF5 layout.
3. Enable attenuation and run a short scan. The file should have more
   frames than points, and `lambda250k_hdf1_frame_index` should skip over
   the retakes.
4. If stage fails with `Path ... does not exist on IOC`, the path
   translation is wrong. Check `LAMBDA_IOC_DATA` / `LAMBDA_LOCAL_DATA` /
   `LAMBDA_HOME` in `lambda_detector.py`.

## GUI working directory moved to ~/Data (2026-09-30)

`~/bin/start_bluesky_gui.sh` used to `cd ~/6idb-bits` before running
`id6b-gui`, and the kernel works in whatever directory the GUI starts in. It
now starts in `~/Data`. What follows from that:

- `.re_md_dict.yml` (scan counter, proposal ID) is read from `~/Data`. The
  old file was copied there (at scan_id 355, proposal 1022511), so numbering
  carries on. `~/6idb-bits/.re_md_dict.yml` is left in place but no longer
  used.
- Sample folders, SPEC files, `*_6idb_config.yml`, the default `macros/`
  folder and `.id6b-gui-kernel.json` are now all in `~/Data`.
- Lambda files: an experiment under `~/Data` is made relative to `~/Data`, so
  `~/Data/test` → `Data/lambda/test/`, not `Data/lambda/Data/test/`
  (`LAMBDA_BASES` in `lambda_detector.py`).
- The MCP server looks for the pointer file by walking up from its own
  directory, so it will not find `~/Data/.id6b-gui-kernel.json` from
  `~/6idb-bits`. Give it `--connection-file
  /home/beams18/USER6IDB/Data/.id6b-gui-kernel.json`.
- The console-log path is remembered by the GUI, so it keeps writing to the
  old `~/6idb-bits/console.log` until it is changed in the Session tab.

Undo: `cp docs/backups/start_bluesky_gui.sh.orig ~/bin/start_bluesky_gui.sh`.

## Fix: `UnknownStatusFailure` on `FileName` at stage (2026-09-30)

The first real scan failed with `UnknownStatusFailure` on
`lambda250k_hdf1_file_name`, whose value read `'t'`. The IOC had in fact
taken the write: `caget` showed `FileName_RBV = test`. `signal.set().wait()`
compares against ophyd's *monitored* copy of the readback, and for the HDF
plugin's char-waveform strings that copy was stale. Writing a name the IOC
already holds sends no new monitor event to correct it, so the status fails
even though the write worked.

`FileStoreHDF5PerScan._write()` now writes `CreateDirectory`,
`FileTemplate`, `FilePath`, `FileName` and `FileNumber` with `put(wait=True)`,
then confirms each one with `get(use_monitor=False)`, a direct read of the
readback. A real mismatch raises `TimeoutError` naming the PV, what was
written and what came back. `FileTemplate` moved out of `stage_sigs` for the
same reason; the enum/int settings stay there.

## Undo

Nothing was committed. `lambda_detector.py` had no uncommitted edits before
this change, so git can restore it. `CLAUDE.md` already had your own
uncommitted edits, so **do not** `git checkout CLAUDE.md`. That would throw
those edits away too. Restore it from the backup instead:

```bash
cd /home/beams18/USER6IDB/6idb-bits
git checkout -- src/id6_b/devices/lambda_detector.py   # or: cp docs/backups/lambda_detector.py.orig src/id6_b/devices/lambda_detector.py
cp docs/backups/CLAUDE.md.orig CLAUDE.md
rm src/id6_b/devices/ad_filestore.py
```

Then restart the GUI or IPython session. Files already written in the new
layout stay readable: their resource documents carry the "AD_HDF5" spec. Once
nothing needs to be undone, delete `docs/backups/`.
