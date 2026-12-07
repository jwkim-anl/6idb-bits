#!/usr/bin/env python
"""Give this instrument package your beamline's names, in one pass.

The template ships as package ``my_instrument`` with the tag ``myinst``.  The
tag is the short name used wherever a package name cannot go: the command-line
tools (``myinst-gui``, ``myinst-mcp``), the conda environment the start
scripts activate (``myinst-bits``), state files (``~/.config/APS/myinst-*``,
``.myinst-gui-kernel.json``), environment variables (``MYINST_*``) and the
hklpy2 configuration-file suffix (``*_myinst_config.yml``).  The title is the
human-readable name in window titles and log lines.

Example, for station 4-ID-B::

    python scripts/rename_instrument.py --package id4_b --tag id4b --title "4-ID-B"
    pip install -e . --no-deps          # re-register the renamed package

What it does, on every file git tracks (binary files skipped):

1. replaces the old package name with the new one,
2. replaces the tag, upper case (``MYINST``) then lower case (``myinst``),
3. replaces the title,
4. ``git mv``\\ s ``src/<package>`` and ``src/<package>_qserver``.

Nothing is committed: review with ``git diff --stat`` and commit yourself.
``--dry-run`` reports the counts without changing anything.  Run it again with
``--old-*`` set to rename an already-renamed checkout.
"""

import argparse
import keyword
import re
import subprocess
import sys
from pathlib import Path

#: The template's own identity.  Change these only if you rename by hand.
DEFAULT_PACKAGE = "my_instrument"
DEFAULT_TAG = "myinst"
DEFAULT_TITLE = "My Instrument"


def _git(*args, cwd):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def _check(args):
    """Refuse names that would break imports, or a replacement that collides."""
    problems = []
    if not args.package.isidentifier() or keyword.iskeyword(args.package):
        problems.append(f"--package {args.package!r} is not a Python identifier.")
    if not re.fullmatch(r"[a-z][a-z0-9]*", args.tag):
        problems.append(f"--tag {args.tag!r} must be lower-case letters and digits.")
    # The replacements run in sequence, so an old name hiding inside a newer
    # one would be replaced twice.
    if args.old_tag in args.old_package:
        problems.append("The old tag occurs inside the old package name.")
    if args.old_package in args.tag or args.old_tag in args.package:
        problems.append("A new name contains an old one; pick distinct names.")
    return problems


def main(argv=None):
    """Rename the package, tag and title; return a process exit status."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--package", required=True, help="new package, e.g. id4_b")
    parser.add_argument("--tag", required=True, help="new short tag, e.g. id4b")
    parser.add_argument("--title", required=True, help='new title, e.g. "4-ID-B"')
    parser.add_argument("--old-package", default=DEFAULT_PACKAGE)
    parser.add_argument("--old-tag", default=DEFAULT_TAG)
    parser.add_argument("--old-title", default=DEFAULT_TITLE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    problems = _check(args)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 2

    root = Path(_git("rev-parse", "--show-toplevel", cwd=Path.cwd()).strip())
    if not (root / "src" / args.old_package).is_dir():
        print(f"No src/{args.old_package} in {root}.", file=sys.stderr)
        return 2
    this = Path(__file__).resolve()

    replacements = [
        (args.old_package, args.package),
        (args.old_tag.upper(), args.tag.upper()),
        (args.old_tag, args.tag),
        (args.old_title, args.title),
    ]
    changed = 0
    for name in _git("ls-files", cwd=root).splitlines():
        path = root / name
        if path.resolve() == this or not path.is_file():
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue  # binary, or not readable: not ours to rewrite
        new = text
        for old, replacement in replacements:
            new = new.replace(old, replacement)
        if new != text:
            changed += 1
            if not args.dry_run:
                path.write_text(new)

    moves = [
        (f"src/{args.old_package}", f"src/{args.package}"),
        (f"src/{args.old_package}_qserver", f"src/{args.package}_qserver"),
    ]
    for old, new in moves:
        if (root / old).exists():
            print(f"{'would move' if args.dry_run else 'moved'} {old} -> {new}")
            if not args.dry_run:
                _git("mv", old, new, cwd=root)

    verb = "would change" if args.dry_run else "changed"
    print(f"{verb} {changed} file(s).")
    if not args.dry_run:
        print(
            "Next: review `git diff --stat`, run `pip install -e . --no-deps`, "
            f"and create the conda environment `{args.tag}-bits` (or edit "
            "CONDA_ENV in start_bluesky.sh)."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
