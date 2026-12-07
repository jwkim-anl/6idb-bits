"""Experiment path and metadata management.

Call ``experiment_setup()`` (or ``experiment()``) once per session to set the
base path, sample name, and file base name.  The ``experiment`` singleton is
used by local scan plans to construct output file paths.

**The sample and file base name are remembered between sessions.**  Both are
written to :func:`session_state_path` whenever they change, so the GUI can
offer the previous session's answers instead of the static defaults in
``iconfig.yml``'s ``GUI.AUTO_SETUP`` block -- see
:mod:`my_instrument.gui.session_setup`, which is the only thing that *restores* them.
Writing here rather than in the GUI is deliberate: the Session tab is not the
only writer (``experiment_setup()`` typed at the GUI's own console is the
other), and a store with two writers drifts.

``base_experiment_path`` is deliberately **not** saved.  Restoring it would
``chdir`` a session started somewhere else back to the old experiment, which
is a surprise rather than a convenience; the base path keeps coming from
``AUTO_SETUP`` (empty meaning the directory the GUI was started in).
"""

__all__ = [
    "experiment",
    "experiment_setup",
    "experiment_change_sample",
    "load_session_state",
    "session_state_path",
]

from datetime import datetime
from logging import getLogger
from os import chdir
from os import environ
from pathlib import Path

import yaml

logger = getLogger(__name__)

#: Environment variable overriding :func:`session_state_path`.
SESSION_STATE_ENV = "MYINST_SESSION_STATE"

#: Where the sample and file base name are remembered between sessions.
#: Next to the GUI's own ``QSettings`` file rather than in the working
#: directory: ``ExperimentClass.setup()`` chdirs, so a relative path would be
#: written somewhere different from where the next session looks for it.
DEFAULT_SESSION_STATE_PATH = Path("~/.config/APS/myinst-session.yml")

#: Keys carried in that file.  Anything else in it is ignored.
SESSION_STATE_KEYS = ("sample", "file_base_name")


def session_state_path():
    """Path of the file remembering the sample and file base name."""
    override = environ.get(SESSION_STATE_ENV, "").strip()
    path = Path(override) if override else DEFAULT_SESSION_STATE_PATH
    return path.expanduser()


def load_session_state():
    """Read what the previous session left in :func:`session_state_path`.

    Returns a dict of the :data:`SESSION_STATE_KEYS` that are present and are
    non-empty strings -- so a truncated, hand-edited or half-written file
    contributes nothing rather than making ``None`` the sample name.

    Never raises.  The caller is a session bootstrap, and an unreadable
    convenience file must not be the reason a session fails to start.
    """
    path = session_state_path()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        logger.warning("Could not read the saved session state %s: %r", path, exc)
        return {}

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        logger.warning("Saved session state %s is not valid YAML: %r", path, exc)
        return {}

    if not isinstance(data, dict):
        return {}
    state = {}
    for key in SESSION_STATE_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            state[key] = value
    return state


class ExperimentClass:
    """Manages experiment paths and metadata for local scans.

    Attributes
    ----------
    base_experiment_path : Path or None
        Root directory for this experiment.  Not remembered between sessions.
    sample : str or None
        Sample name; used as a sub-folder under ``base_experiment_path``.
        Setting it saves the session state.
    file_base_name : str or None
        Base name for output files (e.g. ``"scan"`` → ``scan_00001_master.hdf``).
        Setting it saves the session state.
    data_management : None
        Placeholder for DM metadata (always None here).
    esaf : None
        Placeholder for ESAF metadata.
    proposal : None
        Placeholder for proposal metadata.
    """

    base_experiment_path = None

    # Placeholders used by local_scans metadata blocks.
    data_management = None
    esaf = None
    proposal = None

    # Backing store for the two saved properties below, and the last content
    # written -- compared against so an assignment of the same value does not
    # rewrite the file.
    _sample = None
    _file_base_name = None
    _written_state = None

    @property
    def sample(self):
        """Sample name; a sub-folder under ``base_experiment_path``."""
        return self._sample

    @sample.setter
    def sample(self, value):
        self._sample = value
        self._save_state()

    @property
    def file_base_name(self):
        """Base name for output files."""
        return self._file_base_name

    @file_base_name.setter
    def file_base_name(self, value):
        self._file_base_name = value
        self._save_state()

    def _save_state(self):
        """Write the sample and base name for the next session to pick up.

        On the property setters rather than in ``setup()``/``change_sample()``
        because those are not the only writers: ``gui/spec_bridge.py`` assigns
        both attributes directly (deliberately -- ``change_sample()`` also
        mkdirs and chdirs), and a save hooked to the methods would miss the
        Session tab's *New data file* button, which is the control most likely
        to set them.

        Never raises.  A read-only or full home directory must not take an
        experiment down over a convenience file; it is logged and skipped.
        """
        state = {key: getattr(self, "_" + key) for key in SESSION_STATE_KEYS}
        if state == self._written_state:
            return

        path = session_state_path()
        payload = dict(state)
        payload["saved"] = datetime.now().isoformat(timespec="seconds")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                "# Written by my_instrument.utils.experiment_utils.\n"
                "# The GUI offers these back at the next session start.\n\n"
                + yaml.dump(payload, default_flow_style=False, sort_keys=True)
            )
        except (OSError, yaml.YAMLError) as exc:
            logger.warning("Could not save the session state to %s: %r", path, exc)
            return
        self._written_state = state

    @property
    def experiment_path(self):
        """Full path: ``base_experiment_path / sample``."""
        if None in (self.base_experiment_path, self.sample):
            raise ValueError(
                "The base folder or sample name are not defined. "
                "Please run experiment_setup()."
            )
        return Path(self.base_experiment_path) / self.sample

    @experiment_path.setter
    def experiment_path(self, *args):
        raise AttributeError(
            "experiment_path is automatically generated from "
            "base_experiment_path and sample."
        )

    def __repr__(self):
        lines = ["\n-- Experiment setup --"]
        lines.append(f"Base path:  {self.base_experiment_path}")
        lines.append(f"Sample:     {self.sample}")
        lines.append(f"Base name:  {self.file_base_name}")
        try:
            lines.append(f"Full path:  {self.experiment_path}")
        except ValueError:
            lines.append("Full path:  (not set)")
        return "\n".join(lines)

    def __str__(self):
        return self.__repr__()

    def setup(self, base_path=None, sample=None, base_name=None):
        """Configure experiment paths.

        Parameters
        ----------
        base_path : str or Path, optional
            Base directory for all experiment data.  Prompted if not given.
        sample : str, optional
            Sample name (used as a sub-folder).  Prompted if not given.
        base_name : str, optional
            Base name for output files.  Prompted if not given.
        """
        if base_path is None:
            base_path = input("Enter base experiment path: ").strip()
        self.base_experiment_path = Path(base_path)

        guess = self.sample or "DefaultSample"
        self.sample = sample or input(f"Enter sample name [{guess}]: ").strip() or guess

        guess = self.file_base_name or "scan"
        self.file_base_name = (
            base_name or input(f"Enter file base name [{guess}]: ").strip() or guess
        )

        if not self.experiment_path.is_dir():
            self.experiment_path.mkdir(parents=True)

        chdir(self.base_experiment_path)
        print(self.__repr__())

    def change_sample(self, sample=None, base_name=None):
        """Change the sample name and optionally the file base name.

        Parameters
        ----------
        sample : str, optional
            New sample name.  Prompted if not given.
        base_name : str, optional
            New file base name.  Unchanged if not given.
        """
        guess = self.sample or "DefaultSample"
        self.sample = sample or input(f"Enter sample name [{guess}]: ").strip() or guess
        if base_name is not None:
            self.file_base_name = base_name

        if not self.experiment_path.is_dir():
            self.experiment_path.mkdir(parents=True)

        chdir(self.base_experiment_path)
        print(self.__repr__())

    def __call__(self, base_path=None, sample=None, base_name=None):
        self.setup(base_path, sample, base_name)


experiment = ExperimentClass()


def experiment_setup(base_path=None, sample=None, base_name=None):
    """Set up the experiment paths (calls ``experiment.setup()``)."""
    experiment.setup(base_path, sample, base_name)


def experiment_change_sample(sample=None, base_name=None):
    """Change the sample name (calls ``experiment.change_sample()``)."""
    experiment.change_sample(sample, base_name)
