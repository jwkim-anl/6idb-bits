"""Connect devices at startup, and keep the disconnected ones out of the baseline.

apsbits' ``make_devices()`` builds every device but never waits for it to
connect, and ``setup_baseline_stream(sd, oregistry, connect=False)`` then adds
every ``"baseline"``-labelled device to ``sd.baseline`` regardless.  The
baseline is read when each run opens, so one IOC that is down made **every**
scan fail at its first message.  ``setup_baseline_stream(..., connect=True)``
is not the answer either: it ``oregistry.pop()``\\ s a device that does not
connect, and ``hkl_utils_pete`` and the shutter hold resolve devices out of
``oregistry`` at import time, so a dead IOC would then abort the session start.

Adapted from POLAR's ``id4_common/utils/device_loader.py``: a device joins the
baseline only *after* ``wait_for_connection()`` succeeds, and one that fails
stays in ``oregistry`` and the namespace -- only out of the baseline -- so it
can rejoin with :func:`connect_device` once its IOC is back.

.. autosummary::
    ~connect_device
    ~connect_devices
    ~remove_device
"""

import logging
import time

from apsbits.core.instrument_init import oregistry
from apsbits.utils.config_loaders import get_config

from . import run_engine as _re_module

try:
    from ophyd_async.core import NotConnected
except ImportError:  # ophyd-async absent: nothing can raise it

    class NotConnected(Exception):  # noqa: N818 - mirrors the upstream name
        """Placeholder for ``ophyd_async.core.NotConnected``."""


logger = logging.getLogger(__name__)

BASELINE_LABEL = "baseline"
CONNECT_TIMEOUT = 10.0
"""Seconds shared by the whole startup pass, not granted to each device."""
MIN_TIMEOUT = 0.5
"""Seconds every device gets even once the shared budget is spent."""

# ophyd raises TimeoutError; ophyd-async raises NotConnected, which is not a
# subclass of it.  Both mean the same thing here.
_DISCONNECTED = (TimeoutError, NotConnected)


def _baseline_enabled():
    """Whether ``iconfig.yml`` turns the baseline stream on, as apsbits reads it."""
    return bool((get_config().get("BASELINE_LABEL") or {}).get("ENABLE", False))


def _is_labelled_baseline(device):
    """Whether *device* carries the ``"baseline"`` label from ``devices.yml``."""
    return BASELINE_LABEL in getattr(device, "_ophyd_labels_", set())


def _resolve(device):
    """Return the device object for *device*, a device or its registered name."""
    if isinstance(device, str):
        found = oregistry.find(name=device, allow_none=True)
        if found is None:
            raise ValueError(f"No device named {device!r} in oregistry.")
        return found
    return device


def _drop_from_baseline(device):
    """Remove *device* -- and any stale entry of the same name -- from the baseline.

    Returns True when something was removed.
    """
    sd = _re_module.sd
    if sd is None:
        return False
    stale = [d for d in sd.baseline if d is device or d.name == device.name]
    for d in stale:
        sd.baseline.remove(d)
    return bool(stale)


def connect_device(device, baseline=None, timeout=CONNECT_TIMEOUT, defaults=True):
    """Connect *device*; on success configure it and add it to the baseline.

    Parameters
    ----------
    device : ophyd object or str
        The device, or its name in ``oregistry``.
    baseline : bool or None
        Add to the baseline stream on success.  ``None`` (default) follows the
        device's ``"baseline"`` label and ``BASELINE_LABEL: ENABLE`` in
        ``iconfig.yml``.
    timeout : float
        Seconds to wait for the connection.
    defaults : bool
        Call the device's ``default_settings()`` once it is connected.

    Returns
    -------
    bool
        True when the device connected.  A device that does not is taken out
        of the baseline and left in ``oregistry``; nothing is raised, so a call
        at the prompt -- or in the startup loop -- never ends in a traceback.
    """
    device = _resolve(device)
    if baseline is None:
        baseline = _is_labelled_baseline(device) and _baseline_enabled()

    wait = getattr(device, "wait_for_connection", None)
    try:
        if callable(wait):
            wait(timeout=timeout)
    except _DISCONNECTED:
        message = f"Device '{device.name}' is not connected"
        if _drop_from_baseline(device):
            message += "; removed it from the baseline"
        elif baseline:
            message += "; left it out of the baseline"
        logger.warning(
            "%s. Once its IOC is up: connect_device(%r)", message, device.name
        )
        return False
    except Exception:  # noqa: BLE001 - one bad device must not stop startup
        logger.exception("Connecting '%s' failed.", device.name)
        _drop_from_baseline(device)
        return False

    # Apply each device's own default configuration.  apsbits' make_devices()
    # does NOT do this, and skipping it leaves LocalScalerCH with its unnamed
    # channels at the default Kind.hinted|normal -- their empty EPICS names then
    # reach the descriptor and every scan that reads the scaler dies with
    # "ValidationError: '' does not match any of the regexes".  Before the
    # baseline append, so a baseline device is configured before its first read.
    apply_defaults = getattr(device, "default_settings", None)
    if defaults and callable(apply_defaults):
        try:
            apply_defaults()
        except Exception:  # noqa: BLE001
            logger.exception("default_settings() failed for '%s'.", device.name)
        else:
            logger.debug("Applied default_settings() for '%s'.", device.name)

    if baseline and _re_module.sd is not None:
        _drop_from_baseline(device)  # a reconnect must not record it twice
        _re_module.sd.baseline.append(device)
    return True


def connect_devices(timeout=CONNECT_TIMEOUT):
    """Connect every root device in ``oregistry``; the startup pass.

    *timeout* is one budget shared by the whole pass rather than granted to
    each device: channel access has been connecting in the background since
    the devices were built, so a live device is normally ready at once, and a
    per-device timeout would cost *timeout* for every dead IOC in turn.  Once
    the budget is spent each remaining device still gets ``MIN_TIMEOUT``.

    Returns the names of the devices that did not connect.
    """
    deadline = time.monotonic() + timeout
    failed = []
    for device in sorted(oregistry.root_devices, key=lambda d: d.name):
        remaining = max(deadline - time.monotonic(), MIN_TIMEOUT)
        if not connect_device(device, timeout=remaining):
            failed.append(device.name)
    if failed:
        logger.warning(
            "%d device(s) not connected, and kept out of the baseline: %s",
            len(failed),
            ", ".join(failed),
        )
    return failed


def remove_device(device, unregister=False):
    """Take *device* out of the baseline stream.

    The counterpart of :func:`connect_device`, which puts it back.  With
    ``unregister=True`` it is also popped from ``oregistry`` -- POLAR's
    behaviour, but **not** the default here: ``hkl_utils_pete``, the shutter
    hold and ``counters`` look devices up in ``oregistry``, and some of them do
    so lazily, so unregistering one of those breaks them later rather than now.
    """
    device = _resolve(device)
    removed = _drop_from_baseline(device)
    if unregister:
        oregistry.pop(device)
    logger.info(
        "'%s' %s the baseline%s.",
        device.name,
        "removed from" if removed else "was not in",
        " and unregistered" if unregister else "",
    )
