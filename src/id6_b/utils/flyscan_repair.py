"""Repair tool: add ``/entry/flyscan_data`` (and ``/entry/frame_positions``,
the positions of every frame) to an existing master file.

Ported from 3-ID-C's ``flyscan_repair``.  A flyscan master file is missing
``/entry/flyscan_data`` when the area-detector file was not readable at run
end -- an IOC slow to close it, an NFS hiccup.  This tool recomputes the
per-frame pairing and writes the group, producing the same on-disk layout the
live plan would have written.

Console script (see ``pyproject.toml``)::

    id6b-flyscan-repair MASTER.hdf [--external-file PATH] [--dry-run]

The run is identified by the uid stored in the master file at
``/entry/entry_identifier``.  The catalog is the session's when this runs
inside one, and otherwise the ``DATABROKER_CATALOG`` named in ``iconfig.yml``.
The area-detector file is located from the master's ``/entry/images``
external link, or from the ``ad_file_full_path`` the plan records in the
start document.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

logger = logging.getLogger(__name__)

ENTRY_IDENTIFIER = "/entry/entry_identifier"
IMAGES_ADDR = "/entry/images"
METADATA_ADDR = "/entry/instrument/bluesky/metadata/"


def _read_str(h5obj, addr):
    """Return a string dataset/attr value at ``addr`` or None."""
    if addr not in h5obj:
        return None
    val = h5obj[addr][()]
    if isinstance(val, bytes):
        return val.decode()
    return str(val)


def read_run_uid(master_file):
    """Return the run uid stored in the master file, or None."""
    import h5py

    with h5py.File(master_file, "r") as f:
        return _read_str(f, ENTRY_IDENTIFIER)


def resolve_external_file(master_file):
    """Return the area-detector file path resolvable from the master.

    Prefers the existing ``/entry/images`` external-link target, resolved
    relative to the master's directory.  Falls back to the
    ``ad_file_full_path`` start metadata.  Returns ``None`` if neither is
    available.
    """
    import h5py

    master_dir = os.path.dirname(os.path.abspath(master_file))
    with h5py.File(master_file, "r") as f:
        link = f.get(IMAGES_ADDR, getlink=True)
        if isinstance(link, h5py.ExternalLink):
            return os.path.normpath(os.path.join(master_dir, link.filename))
        return _read_str(f, METADATA_ADDR + "ad_file_full_path")


def _get_run(uid):
    """Return the catalog run for ``uid``.

    The session's catalog when there is one (``startup.py`` fills it in),
    otherwise the one ``iconfig.yml`` names -- so the console script works
    without starting a session.
    """
    from . import run_engine as _re_module

    cat = _re_module.cat
    if cat is None:
        from pathlib import Path

        from apsbits.core.catalog_init import init_catalog
        from apsbits.utils.config_loaders import load_config

        iconfig_path = Path(__file__).parent.parent / "configs" / "iconfig.yml"
        cat = init_catalog(load_config(iconfig_path))
    return cat[uid]


def repair_master_file(master_file, *, external_file=None, dry_run=False):
    """Recompute and write ``/entry/flyscan_data`` into ``master_file``.

    Returns a summary dict.  Raises on unrecoverable conditions
    (no uid, no AD file, AD file not openable, 0 paired frames) so the
    CLI can report a non-zero exit.
    """
    import h5py

    from .flyscan_analysis import frame_positions_from_run
    from .flyscan_analysis import pair_frames_to_positions_from_ad_file
    from .flyscan_analysis import write_flyscan_data
    from .flyscan_analysis import write_frame_positions

    uid = read_run_uid(master_file)
    if not uid:
        raise ValueError(
            f"{master_file!r} has no {ENTRY_IDENTIFIER} (run uid); cannot"
            " locate the catalog run."
        )

    if external_file is None:
        external_file = resolve_external_file(master_file)
    if not external_file:
        raise ValueError(
            f"could not determine the area-detector file for {master_file!r};"
            " pass --external-file explicitly."
        )

    if not os.path.exists(external_file):
        raise FileNotFoundError(f"area-detector file {external_file!r} does not exist.")
    try:
        with h5py.File(external_file, "r"):
            pass
    except OSError as exc:
        raise OSError(
            f"area-detector file {external_file!r} is not openable: {exc!r}"
        ) from exc

    run = _get_run(uid)
    df = pair_frames_to_positions_from_ad_file(run, external_file)
    n_paired = int(len(df))
    if n_paired == 0:
        raise ValueError(
            f"pairing produced 0 in-scan frames for uid={uid!r}; nothing to write."
        )

    if dry_run:
        logger.info(
            "flyscan-repair: DRY RUN — would write /entry/flyscan_data"
            " (%d in-scan frame(s)) into %s from %s",
            n_paired,
            master_file,
            external_file,
        )
        return {
            "uid": uid,
            "external_file": external_file,
            "n_frames_paired": n_paired,
            "written": False,
        }

    start = run.metadata["start"]
    summary = write_flyscan_data(
        master_file,
        external_file,
        df,
        n_frames_expected=ad_frame_count(external_file),
        step_axis=start.get("step_motor_name"),
    )
    write_frame_positions(
        master_file,
        frame_positions_from_run(run, external_file),
        fly_axis=start.get("flymotor_name"),
        step_axis=start.get("step_motor_name"),
    )
    logger.info(
        "flyscan-repair: wrote /entry/flyscan_data (%d in-scan frame(s)) into %s",
        summary["n_frames_paired"],
        master_file,
    )
    return {
        "uid": uid,
        "external_file": external_file,
        "n_frames_paired": summary["n_frames_paired"],
        "written": True,
    }


def ad_frame_count(external_file):
    """Total acquired-frame count from the AD file, or None.  Never raises."""
    import h5py

    from .flyscan_analysis import UNIQUE_ID_DSET

    try:
        with h5py.File(external_file, "r") as f:
            if UNIQUE_ID_DSET in f:
                return int(f[UNIQUE_ID_DSET].shape[0])
    except Exception as exc:
        logger.debug("ad_frame_count: %r", exc)
    return None


def main(argv=None):
    """Console-script entry point."""
    parser = argparse.ArgumentParser(
        prog="id6b-flyscan-repair",
        description=(
            "Add the missing /entry/flyscan_data group to a flyscan"
            " NeXus master file by recomputing the per-frame pairing"
            " from the area-detector file."
        ),
    )
    parser.add_argument("master_file", help="path to the NeXus master HDF5 file")
    parser.add_argument(
        "--external-file",
        default=None,
        help=(
            "explicit path to the area-detector HDF5 file (overrides the"
            " path resolved from the master file)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be done without modifying the master file",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="enable INFO-level logging",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    try:
        summary = repair_master_file(
            args.master_file,
            external_file=args.external_file,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"flyscan-repair: FAILED: {exc}", file=sys.stderr)
        return 1

    action = "would write" if args.dry_run else "wrote"
    print(
        f"flyscan-repair: {action} /entry/flyscan_data"
        f" ({summary['n_frames_paired']} in-scan frame(s)) for uid"
        f" {summary['uid']} using {summary['external_file']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
