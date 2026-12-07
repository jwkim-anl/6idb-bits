"""One HDF5 file per scan for an area detector.

Adapted from ``polar_common/devices/ad_mixins.py``
(``FileStorePluginBaseEpicsName`` + ``FileStoreHDF5IterativeWriteEpicsName``).
ophyd's stock ``FileStorePluginBase.stage()`` always invents its own file name,
so a name chosen by the scan plan (``setup_images``) cannot reach the IOC
through it; this mixin takes the name from :meth:`set_next_file` instead.

The plugin is put in ``Stream`` mode with ``capture=1`` at stage, so every
frame of the scan lands in one file, which closes when ``unstage()`` restores
``capture``.  Each trigger's datum carries ``point_number`` = the frame's index
in that file, counted over *every* trigger -- including readings that
``auto_attenuation`` later drops -- so an accepted event always points at its
own frame, never at a neighbour's.
"""

import logging
import os
import time
from datetime import datetime
from itertools import count
from pathlib import Path

from ophyd.areadetector.filestore_mixins import FileStoreBase
from ophyd.areadetector.filestore_mixins import new_short_uid

logger = logging.getLogger(__name__)


class FileStoreHDF5PerScan(FileStoreBase):
    """HDF5 file-store mixin writing one file per stage/unstage cycle.

    Parameters
    ----------
    ioc_root, local_root : str, optional
        The same directory as seen by the detector IOC and by this session.
        A path under *local_root* is translated to *ioc_root* before it is
        written to ``FilePath``.  Leave both unset if the two hosts share
        mount points.
    """

    #: Also used in Python to predict the file name, so both always agree.
    FILE_TEMPLATE = "%s%s_%5.5d.h5"

    def __init__(self, *args, ioc_root=None, local_root=None, **kwargs):
        """Set the Stream/capture stage_sigs and the path translation."""
        super().__init__(*args, **kwargs)
        self.filestore_spec = "AD_HDF5"
        self.stage_sigs.update(
            [
                ("create_directory", -3),
                ("auto_increment", "No"),
                ("array_counter", 0),
                ("auto_save", "Yes"),
                ("num_capture", 0),
                ("file_write_mode", "Stream"),
                ("capture", 1),
            ]
        )
        self._ioc_root = ioc_root
        self._local_root = local_root
        self._next_file = None
        self._fn = None
        self._point_counter = None

    def ioc_path(self, local_dir):
        """Translate a directory seen by this session into the IOC's view."""
        if not (self._ioc_root and self._local_root):
            return str(local_dir)
        local = Path(local_dir).resolve()
        root = Path(self._local_root).resolve()
        try:
            return str(Path(self._ioc_root) / local.relative_to(root))
        except ValueError:
            logger.warning(
                "%s: %s is not under %s; giving it to the IOC unchanged.",
                self.name,
                local,
                root,
            )
            return str(local_dir)

    def file_name_for(self, local_dir, name, number):
        """Full local path of the file that *name*/*number* would produce."""
        return self.FILE_TEMPLATE % (os.path.join(str(local_dir), ""), name, number)

    def set_next_file(self, local_dir, name, number):
        """Name the file the next stage() opens; used once, then forgotten."""
        self._next_file = (str(local_dir), str(name), int(number))
        return self.file_name_for(*self._next_file)

    def get_frames_per_point(self):
        """Frames each trigger adds to the file."""
        num_capture = self.num_capture.get()
        if num_capture == 0:
            return self.parent.cam.num_images.get()
        return num_capture

    def _write(self, signal, value, timeout=10):
        """Put *value* and confirm it with a direct read of the readback.

        Not ``signal.set().wait()``: that compares against the *monitored*
        readback, and for the plugin's char-waveform string PVs that copy can
        be stale (seen as ``'t'`` for ``'test'``).  Writing a value the IOC
        already holds sends no new monitor event to correct it, so the status
        fails even though the IOC took the write.
        """
        signal.put(value, wait=True, timeout=timeout)
        want = str(value) if isinstance(value, str) else value
        deadline = time.monotonic() + timeout
        while True:
            got = signal.get(use_monitor=False, as_string=isinstance(value, str))
            if got == want:
                return
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"{signal.name}: wrote {value!r} but the IOC reads back {got!r}."
                )
            time.sleep(0.05)

    def _saving(self):
        return self.stage_sigs.get("enable", 1) in (1, True, "Enable")

    def stage(self):
        """Point the plugin at this scan's file and open it."""
        target, self._next_file = self._next_file, None
        if not self._saving():
            self._fn = None
            super().stage()
            return

        if target is None:
            # Not set up by a local_scans plan: date directory, unique name.
            now = datetime.now()
            local_dir = now.strftime(self.read_path_template)
            ioc_dir = now.strftime(self.write_path_template)
            name, number = new_short_uid(), 0
        else:
            local_dir, name, number = target
            ioc_dir = self.ioc_path(local_dir)

        full_path = self.file_name_for(local_dir, name, number)
        if os.path.isfile(full_path):
            raise OSError(f"{full_path} already exists; will not overwrite it.")

        if self.file_write_mode.get(as_string=True) != "Single":
            self.capture.put(0, wait=True, timeout=10)
        # The IOC creates a missing folder when FilePath is written, but only if
        # CreateDirectory is already set -- stage_sigs would set it too late.
        self._write(self.create_directory, -3)
        self._write(self.file_template, self.FILE_TEMPLATE)
        self._write(self.file_path, os.path.join(ioc_dir, ""))
        self._write(self.file_name, name)
        self._write(self.file_number, number)

        super().stage()
        try:
            if not self.file_path_exists.get():
                raise OSError(f"Path {self.file_path.get()} does not exist on IOC.")
            self._fn = full_path
            self._generate_resource({"frame_per_point": self.get_frames_per_point()})
            self._point_counter = count()
        except Exception:
            self.unstage()
            raise

    def unstage(self):
        """Close the file (``capture`` is restored by stage_sigs)."""
        self._point_counter = None
        super().unstage()

    def generate_datum(self, key, timestamp, datum_kwargs):
        """Record one trigger; ``point_number`` is its frame index in the file."""
        i = next(self._point_counter)
        self._on_frame(i)
        datum_kwargs = dict(datum_kwargs or {})
        datum_kwargs["point_number"] = i
        return super().generate_datum(key, timestamp, datum_kwargs)

    def _on_frame(self, index):
        """Hook: called with the frame index of every trigger."""
