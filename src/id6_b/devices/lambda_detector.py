"""X-Spectrum Lambda area detector suppor."""

import logging
import time as ttime
import os
from os.path import join
from pathlib import Path

from ophyd import ADComponent
from ophyd import Component
from ophyd import Device
from ophyd import EpicsSignal
from ophyd import EpicsSignalRO
from ophyd import Kind
from ophyd import Signal
from ophyd import Staged
from ophyd.areadetector import CamBase
from ophyd.areadetector import DetectorBase
from ophyd.areadetector import EpicsSignalWithRBV
from ophyd.areadetector import TriggerBase
from ophyd.areadetector.plugins import CodecPlugin_V34
from ophyd.areadetector.plugins import HDF5Plugin_V34
from ophyd.areadetector.plugins import ProcessPlugin_V34
from ophyd.areadetector.plugins import ROIPlugin_V34
from ophyd.areadetector.plugins import StatsPlugin_V34
from ophyd.areadetector.trigger_mixins import ADTriggerStatus

from .ad_filestore import FileStoreHDF5PerScan

logger = logging.getLogger(__name__)

# The same export seen from two hosts: LAMBDA_FILES_ROOT is where the detector
# IOC writes, BLUESKY_FILES_ROOT is where this session reads the same files
# back.  They must stay pointing at one directory or every datum resolves to a
# path that is not there.
LAMBDA_FILES_ROOT = "/net/s6iddserv/export/beams18/USER6IDB/Data/lambda"
BLUESKY_FILES_ROOT = "/home/beams/USER6IDB/Data/lambda"
TEST_IMAGE_DIR = "%Y/%m/%d/"
# Per-scan files go under Data/lambda/, where the IOC has write permission:
# <LAMBDA_LOCAL_DATA>/<experiment path relative to the first of LAMBDA_BASES
# it is under>/ -- so ~/Data/S1 gives Data/lambda/S1, ~/6idb-bits/S1 gives
# Data/lambda/6idb-bits/S1.  LAMBDA_IOC_DATA is the same directory as the IOC
# host sees it.
LAMBDA_BASES = ("/home/beams18/USER6IDB/Data", "/home/beams18/USER6IDB")
LAMBDA_IOC_DATA = "/net/s6iddserv/export/beams18/USER6IDB/Data/lambda"
LAMBDA_LOCAL_DATA = "/home/beams18/USER6IDB/Data/lambda"


class MySingleTrigger(TriggerBase):
    """
    This trigger mixin class takes one acquisition per trigger.
    Examples
    --------
    >>> class SimDetector(SingleTrigger):
    ...     pass
    >>> det = SimDetector('..pv..')
    # optionally, customize name of image
    >>> det = SimDetector('..pv..', image_name='fast_detector_image')
    """

    _status_type = ADTriggerStatus

    def __init__(self, *args, image_name=None, delay_time=0.1, **kwargs):
        super().__init__(*args, **kwargs)
        if image_name is None:
            image_name = "_".join([self.name, "image"])
        self._image_name = image_name
        self._monitor_status = self.cam.detector_state
        self._sleep_time = delay_time

    def stage(self):
        self._monitor_status.subscribe(self._acquire_changed)
        super().stage()

    def unstage(self):
        super().unstage()
        self._monitor_status.clear_sub(self._acquire_changed)

    def trigger(self):
        "Trigger one acquisition."
        if self._staged != Staged.yes:
            raise RuntimeError(
                "This detector is not ready to trigger."
                "Call the stage() method before triggering."
            )

        self._status = self._status_type(self)
        self._acquisition_signal.put(1, wait=False)
        self.generate_datum(self._image_name, ttime.time(), {})
        return self._status

    def _acquire_changed(self, value=None, old_value=None, **kwargs):
        "This is called when the 'acquire' signal changes."
        if self._status is None:
            return
        if (old_value != 0) and (value == 0):
            # Negative-going edge means an acquisition just finished.
            ttime.sleep(self._sleep_time)
            self._status.set_finished()
            self._status = None


class Lambda250kCam(CamBase):
    """
    support for X-Spectrum Lambda 750K detector
    https://x-spectrum.de/products/lambda-350k750k/
    """

    _html_docs = ["Lambda250kCam.html"]

    serial_number = ADComponent(EpicsSignalRO, "SerialNumber_RBV")
    firmware_version = ADComponent(EpicsSignalRO, "FirmwareVersion_RBV")

    operating_mode = ADComponent(EpicsSignalWithRBV, "OperatingMode")
    energy_threshold = ADComponent(EpicsSignalWithRBV, "EnergyThreshold")
    dual_threshold = ADComponent(EpicsSignalWithRBV, "DualThreshold")

    # Used by plans/flyscan.py.  ``acquire_busy`` drops to 0 only once every
    # plugin has finished the last frame (with ``wait_for_plugins`` = Yes),
    # whereas ``Acquire_RBV`` can stay at 1 for a while after a stop -- the
    # fly scan's end-of-acquisition test needs the former.  Both PVs exist
    # on s6lambda1: (ADCore 3.14); ophyd's CamBase does not declare them.
    acquire_busy = ADComponent(EpicsSignalRO, "AcquireBusy", kind="omitted")
    wait_for_plugins = ADComponent(
        EpicsSignal, "WaitForPlugins", string=True, kind="config"
    )

    file_number_sync = None
    file_number_write = None
    pool_max_buffers = None


class MyHDF5Plugin(FileStoreHDF5PerScan, HDF5Plugin_V34):
    """One HDF5 file per scan ("AD_HDF5" handler); see ``ad_filestore``."""

    #: Index of the last frame in the file; read at every point, so each
    #: recorded event names its own frame even when auto_attenuation has
    #: dropped the retakes between them.
    frame_index = Component(Signal, value=-1, kind="normal")

    def _on_frame(self, index):
        self.frame_index.put(index)


class MyProcessPlugin(ProcessPlugin_V34):
    high_clip = None
    low_clip = None

    high_clip_threshold = Component(EpicsSignalWithRBV, "HighClipThresh", kind="config")

    high_clip_value = Component(EpicsSignalWithRBV, "HighClipValue", kind="config")

    low_clip_threshold = Component(EpicsSignalWithRBV, "LowClipThresh", kind="config")

    high_clip_value = Component(EpicsSignalWithRBV, "LowClipValue", kind="config")


class Lambda250kDetector(MySingleTrigger, DetectorBase):
    _default_configuration_attrs = ("roi1", "roi2", "roi3", "roi4", "codec")
    _default_read_attrs = (
        "cam",
        "hdf1",
        "stats1",
        "stats2",
        "stats3",
        "stats4",
        "stats5",
    )

    cam = ADComponent(Lambda250kCam, "cam1:", kind="normal")
    hdf1 = ADComponent(
        MyHDF5Plugin,
        "HDF1:",
        write_path_template=join(LAMBDA_FILES_ROOT, TEST_IMAGE_DIR),
        read_path_template=join(BLUESKY_FILES_ROOT, TEST_IMAGE_DIR),
        ioc_root=LAMBDA_IOC_DATA,
        local_root=LAMBDA_LOCAL_DATA,
        kind="normal",
    )
    roi1 = ADComponent(ROIPlugin_V34, "ROI1:")
    roi2 = ADComponent(ROIPlugin_V34, "ROI2:")
    roi3 = ADComponent(ROIPlugin_V34, "ROI3:")
    roi4 = ADComponent(ROIPlugin_V34, "ROI4:")

    stats1 = ADComponent(StatsPlugin_V34, "Stats1:")
    stats2 = ADComponent(StatsPlugin_V34, "Stats2:")
    stats3 = ADComponent(StatsPlugin_V34, "Stats3:")
    stats4 = ADComponent(StatsPlugin_V34, "Stats4:")
    stats5 = ADComponent(StatsPlugin_V34, "Stats5:")

    codec = ADComponent(CodecPlugin_V34, "Codec1:")
    proc = ADComponent(MyProcessPlugin, "Proc1:")

    #: Dead time between frames, in seconds.  The Lambda ignores AcquirePeriod
    #: and runs at exposure + this (0.095 s exposure gave a 0.0960 s period in
    #: 24-bit mode).  plans/flyscan.py uses it to predict the frame time before
    #: a scan; the scan itself measures the real one.
    READOUT_TIME = 0.001

    xcenter = 256
    ycenter = 256

    @property
    def preset_monitor(self):
        return self.cam.acquire_time

    def default_kinds(self):
        # TODO: This is setting A LOT of stuff as "configuration_attrs", should
        # be revised at some point.

        # Some of the attributes return numpy arrays which Bluesky doesn't
        # accept: configuration_names, stream_hdr_appendix,
        # stream_img_appendix.
        _remove_from_config = (
            "file_number_sync",  # Removed from EPICS
            "file_number_write",  # Removed from EPICS
            "pool_max_buffers",  # Removed from EPICS
            # all below are numpy.ndarray
            "configuration_names",
            "stream_hdr_appendix",
            "stream_img_appendix",
            "dim0_sa",
            "dim1_sa",
            "dim2_sa",
            "nd_attributes_macros",
            "dimensions",
            "asyn_pipeline_config",
            "dim0_sa",
            "dim1_sa",
            "dim2_sa",
            "dimensions",
            "histogram",
            "ts_max_value",
            "ts_mean_value",
            "ts_min_value",
            "ts_net",
            "ts_sigma",
            "ts_sigma_xy",
            "ts_sigma_y",
            "ts_total",
            "ts_timestamp",
            "ts_centroid_total",
            "ts_eccentricity",
            "ts_orientation",
            "histogram_x",
        )

        self.cam.configuration_attrs += [
            item
            for item in Lambda250kCam.component_names
            if item not in _remove_from_config
        ]

        self.cam.read_attrs += ["num_images_counter"]

        for name in self.component_names:
            comp = getattr(self, name)
            if isinstance(comp, (ROIPlugin_V34, StatsPlugin_V34, ProcessPlugin_V34)):
                comp.configuration_attrs += [
                    item
                    for item in comp.component_names
                    if item not in _remove_from_config
                ]
            if isinstance(comp, StatsPlugin_V34):
                comp.total.kind = Kind.hinted
                comp.read_attrs += ["max_value", "min_value"]

    def default_settings(self):
        self.stage_sigs["cam.num_images"] = 1
        self.hdf1.read_attrs = ["frame_index"]

    def save_images_on(self):
        """Write frames to HDF5 from the next scan on (the default)."""
        self.hdf1.stage_sigs["enable"] = 1

    def save_images_off(self):
        """Stop writing frames from the next scan on; stats still read."""
        self.hdf1.stage_sigs["enable"] = 0

    @property
    def save_image_flag(self):
        return self.hdf1.stage_sigs.get("enable", 1) in (1, True, "Enable")

    def setup_images(self, base_path, name_template, file_number, flyscan=False):
        """Name the scan's HDF5 file.

        ``<LAMBDA_LOCAL_DATA>/<base_path relative to LAMBDA_BASES>/
        <name_template>_NNNNN.h5`` -- under Data/lambda/, because that is where the
        IOC has write permission.  Called by ``local_scans._setup_paths``
        before each scan.  Returns the full path, and the path relative to
        *base_path* -- the master file's folder -- which is what the NeXus
        link uses (e.g. ``../lambda/test/scan_00042.h5``), so the link
        survives copying the whole Data/ tree elsewhere.
        """
        # *flyscan* changes nothing: plans/flyscan.py also writes one file per
        # scan, through the same per-scan HDF5 plugin.
        base = Path(base_path).resolve()
        for root in LAMBDA_BASES:
            root = Path(root).resolve()
            if base.is_relative_to(root):
                rel = base.relative_to(root)
                break
        else:
            rel = base.relative_to(base.anchor)
            logger.warning(
                "%s: %s is not under %s; images go to %s/%s.",
                self.name,
                base,
                LAMBDA_BASES[-1],
                LAMBDA_LOCAL_DATA,
                rel,
            )
        folder = Path(LAMBDA_LOCAL_DATA) / rel
        full_path = Path(self.hdf1.set_next_file(folder, name_template, file_number))
        return full_path, Path(os.path.relpath(full_path.resolve(), base))

    # Example of roi config.
    def plot_roi1(self):
        self.stats1.total.kind = "hinted"  # Is this signal correct?
        self.stats2.total.kind = "normal"
        self.stats3.total.kind = "normal"
        self.stats4.total.kind = "normal"
        self.stats5.total.kind = "normal"

    def plot_roi2(self):
        self.stats1.total.kind = "normal"  # Is this signal correct?
        self.stats2.total.kind = "hinted"
        self.stats3.total.kind = "normal"
        self.stats4.total.kind = "normal"
        self.stats5.total.kind = "normal"

    def plot_roi3(self):
        self.stats3.total.kind = "hinted"  # Is this signal correct?
        self.stats2.total.kind = "normal"
        self.stats1.total.kind = "normal"
        self.stats4.total.kind = "normal"
        self.stats5.total.kind = "normal"

    def plot_roi4(self):
        self.stats4.total.kind = "hinted"  # Is this signal correct?
        self.stats2.total.kind = "normal"
        self.stats3.total.kind = "normal"
        self.stats1.total.kind = "normal"
        self.stats5.total.kind = "normal"

    def plot_roi5(self):
        self.stats5.total.kind = "hinted"  # Is this signal correct?
        self.stats1.total.kind = "normal"
        self.stats2.total.kind = "normal"
        self.stats3.total.kind = "normal"
        self.stats4.total.kind = "normal"

    def plot_all(self):
        for i in range(1, 6):
            getattr(self, f"stats{i}").total.kind = "hinted"

    def plot_roi(self, rois=[1]):
        if not isinstance(rois, list):
            rois = list((rois,))

        for i in range(1, 6):
            getattr(self, f"stats{i}").total.kind = "normal"

        for i in rois:
            if not isinstance(i, int):
                print("ROI must be an integer!")
            else:
                if (i > 5) or (i < 1):
                    print(f"ROI #{i} does not exist!")
                else:
                    getattr(self, f"stats{i}").total.kind = "hinted"

    def image_roi1(self, xsize, ysize):
        xmin = int(self.xcenter - xsize / 2)
        ymin = int(self.ycenter - ysize / 2)
        self.roi1.set(dict(x=[xmin, xsize], y=[ymin, ysize]))

    def image_roi2(self, xsize, ysize):
        xmin = int(self.xcenter - xsize / 2)
        ymin = int(self.ycenter - ysize / 2)
        self.roi2.set(dict(x=[xmin, xsize], y=[ymin, ysize]))

    def image_roi3(self, xsize, ysize):
        xmin = int(self.xcenter - xsize / 2)
        ymin = int(self.ycenter - ysize / 2)
        self.roi3.set(dict(x=[xmin, xsize], y=[ymin, ysize]))

    def image_roi4(self, xsize, ysize):
        xmin = int(self.xcenter - xsize / 2)
        ymin = int(self.ycenter - ysize / 2)
        self.roi4.set(dict(x=[xmin, xsize], y=[ymin, ysize]))

    def image_cen(self, xc, yc):
        self.xcenter = xc
        self.ycenter = yc

    #: The device holding the image-conversion PVs (``devices/hkl_pvs.py``).
    DISTANCE_DEVICE = "hkl_pvs"

    def image_distance(self, distance=None):
        """Set or read the sample-to-detector distance, in mm.

        ``image_distance(400.644)`` writes it; ``image_distance()`` reads it.
        Either way the value now in force is returned.

        It is the same PV as ``hkl_pvs.distance``
        (``6idb1:DetectorSetup:Distance``), which the area-detector analysis
        reads to convert images to reciprocal space.  Unlike ``image_cen`` it
        lives in EPICS rather than on this object, so it survives a session
        restart.
        """
        from apsbits.core.instrument_init import oregistry

        pvs = oregistry.find(name=self.DISTANCE_DEVICE, allow_none=True)
        if pvs is None:
            raise RuntimeError(
                f"No '{self.DISTANCE_DEVICE}' device, which holds the detector "
                "distance PV. It is created from configs/devices.yml."
            )
        if distance is not None:
            distance = float(distance)
            if distance <= 0:
                raise ValueError(f"The distance must be positive, got {distance} mm.")
            pvs.distance.put(distance, wait=True)
        return pvs.distance.get()

    #: Name of the whole-frame max-pixel channel.  Named here because it also
    #: has to be typed into ``iconfig.yml`` and into ``attenuation_setup``.
    MAX_PIXEL_CHANNEL = "Stats5 max"

    def _plot_map(self):
        """Channel name -> the signal it reads.

        One source of truth for :attr:`plot_options`, :attr:`plot_signals` and
        :meth:`select_plot`, so the three cannot drift apart as channels are
        added.
        """
        channels = {f"Stats{i}": getattr(self, f"stats{i}").total for i in range(1, 6)}
        # The brightest pixel on the *whole frame* -- stats5 is the plugin
        # configure_lambda points at PROC1, where stats1-4 see ROI1-4.  This is
        # what auto_attenuation watches, and listing it here is what puts
        # ``lambda250k_stats5_max_value`` in the event: select_plot gives every
        # channel it knows about a kind, and even the unselected ones get
        # Kind.normal, which is still read at every point.
        channels[self.MAX_PIXEL_CHANNEL] = self.stats5.max_value
        return channels

    @property
    def plot_options(self):
        """Return channel names for use by CountersClass."""
        return list(self._plot_map())

    @property
    def plot_signals(self):
        """Return a mapping of channel name -> the signal it reads.

        Companion to :attr:`plot_options`: same names, but resolved to the
        underlying signal so callers can inspect or change its ``kind``.
        Used by the GUI's Detectors tab.
        """
        return self._plot_map()

    def select_plot(self, channels):
        """Set Kind.hinted on the channels matching *channels*, normal on others.

        Called by CountersClass.select_plot_channels with the list of channel
        names chosen by the user from detectors_plot_options.

        Note that unselected channels become ``Kind.normal`` rather than
        ``Kind.omitted`` -- still read at every point, just not plotted.

        Parameters
        ----------
        channels : list of str
            Subset of ``plot_options`` (e.g. ``["Stats1", "Stats3"]``).
        """
        for name, signal in self._plot_map().items():
            signal.kind = Kind.hinted if name in channels else Kind.normal


class LambdaROIBox(Device):
    """Position and size of one ROI plugin (readbacks, in pixels)."""

    min_x = Component(EpicsSignalRO, "MinX_RBV")
    min_y = Component(EpicsSignalRO, "MinY_RBV")
    size_x = Component(EpicsSignalRO, "SizeX_RBV")
    size_y = Component(EpicsSignalRO, "SizeY_RBV")


class LambdaROIPositions(Device):
    """The Lambda's four ROI boxes, for the baseline stream.

    A separate device because the detector itself cannot be in the baseline
    (it must be staged before it is read); these are plain readbacks.
    """

    roi1 = Component(LambdaROIBox, "ROI1:")
    roi2 = Component(LambdaROIBox, "ROI2:")
    roi3 = Component(LambdaROIBox, "ROI3:")
    roi4 = Component(LambdaROIBox, "ROI4:")


def configure_lambda(lambda250k):
    """Configure the Lambda 250k detector."""

    logger.info("-- configuring Lambda 250k detector --")
    lambda250k.wait_for_connection(timeout=10)

    logger.info("Setting up ROI and STATS defaults ...")
    for name in lambda250k.component_names:
        if "roi" in name:
            roi = getattr(lambda250k, name)
            roi.wait_for_connection(timeout=10)
            roi.nd_array_port.put("PROC1")
        if "stats" in name:
            stat = getattr(lambda250k, name)
            stat.wait_for_connection(timeout=10)
            if "stats5" in name:
                stat.nd_array_port.put("PROC1")
            else:
                stat.nd_array_port.put(f"ROI{stat.port_name.get()[-1]}")
            # max_value/min_value are in read_attrs (see default_kinds), but
            # nothing computes them unless the plugin is enabled and asked
            # to.  auto_attenuation watches stats5.max_value, and a stats
            # plugin that is merely connected reports a stale zero.
            stat.enable.put("Enable")
            stat.compute_statistics.put("Yes")
    logger.info("Done!")

    logger.info("Setting up defaults kinds ...")
    lambda250k.default_kinds()
    logger.info("Done!")
    logger.info("Setting up default settings ...")
    lambda250k.default_settings()
    logger.info("Done!")
    logger.info("All done!")
