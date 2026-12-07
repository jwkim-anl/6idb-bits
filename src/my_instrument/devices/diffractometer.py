"""Diffractometers: the real ``psic`` class and the ``psic_sim`` creator.

``PsicDiffractometer`` is an *example* to adapt: the motor record numbers in
``reals=`` and the monochromator PVs in ``mono_kwargs`` are placeholders.
Replace both with your own before enabling
the ``psic`` entry in ``configs/devices.yml``.  ``sim_creator`` needs no
hardware and works as it is.
"""

from hklpy2 import diffractometer_class_factory
from ophyd import Device
from ophyd import Kind

from .hklpy2_workarounds import _ThreadSafeSolverMixin


class _TargetsFollowMotorsMixin(Device):
    """Make a single-axis hkl move start from where the motors are now.

    Moving one pseudo axis (``mv(psic.h, 1)``, or every step of a scan of
    ``psic.h``) goes through ophyd's ``PseudoPositioner.move_single``, which
    fills in the *other* pseudo axes from their last commanded **targets**,
    not their readbacks.  Those targets are only updated by a pseudo move, so
    after the real motors are moved any other way -- ``mv(psic.eta, ...)``,
    ``br``/``uan``, the HKL tab's Move (which moves angles), an MCP
    ``move_hkl``, or a wavelength change -- they are stale, and a ``lup`` on
    ``psic.h`` silently drags k and l back to wherever they were last sent.

    Before a single-axis move this replaces any target that disagrees with the
    readback by more than ``target_tolerance`` with the readback.  Two cases
    are deliberately left alone:

    * a pseudo move of ours still in progress -- in ``mv(psic.h, 1, psic.k,
      2)`` the second ``set`` arrives while the first is under way, and h's
      readback is still the old value; its target is the right one;
    * a target within tolerance of its readback -- motor resolution makes the
      readback differ from the target by ~1e-6, and re-reading it every scan
      step would random-walk k and l instead of holding them.
    """

    #: Pseudo-axis units (r.l.u. for h, k, l).
    target_tolerance = 1e-4

    _pseudo_move_status = None

    def move(self, *args, **kwargs):
        """Move, and remember the status so ``move_single`` can see it."""
        status = super().move(*args, **kwargs)
        self._pseudo_move_status = status
        return status

    def move_single(self, pseudo, position, **kwargs):
        """Move one pseudo axis, holding the others at their readbacks."""
        status = self._pseudo_move_status
        if status is None or status.done:
            self._sync_stale_targets()
        return super().move_single(pseudo, position, **kwargs)

    def _sync_stale_targets(self):
        """Replace targets that no longer match the readback."""
        try:
            current = self.position
        except Exception as exc:  # disconnected motor, solver refusal
            self.log.warning("%s: targets not synced (%s)", self.name, exc)
            return
        for axis, value in zip(self._pseudo, current, strict=False):
            target = axis._target
            if target is not None and abs(target - value) > self.target_tolerance:
                axis._target = value


def sim_creator(**kwargs):
    """``hklpy2.creator`` with :class:`_TargetsFollowMotorsMixin` mixed in.

    For ``devices.yml``, which cannot pass a class object as ``class_bases``.
    """
    from hklpy2 import creator
    from hklpy2.diffract import DiffractometerBase

    kwargs.setdefault("class_bases", [_TargetsFollowMotorsMixin, DiffractometerBase])
    return creator(**kwargs)


class DiffractometerCoreMixin(_TargetsFollowMotorsMixin):
    """
    Hardware-free behavior shared by the real and simulated diffractometers.

    Includes :class:`_TargetsFollowMotorsMixin`, so a single-axis hkl move
    keeps the other axes where the diffractometer is, not where it was last
    sent.
    """

    @property
    def hints(self):
        """Return only explicitly-hinted sub-components to avoid busy plotting.

        ``Kind`` is a bitfield: ``Kind.hinted`` (0b101) shares the
        ``Kind.normal`` bit (0b001). ``_get_components_of_kind(Kind.hinted)``
        therefore yields *both* normal and hinted components. The mask
        ``(~Kind.normal & Kind.hinted)`` isolates the "hinted-only" bit so
        only components explicitly tagged ``Kind.hinted`` contribute fields.
        """
        fields = []
        for _, component in self._get_components_of_kind(Kind.hinted):
            if (~Kind.normal & Kind.hinted) & component.kind:
                c_hints = component.hints
                fields.extend(c_hints.get("fields", []))
        return {"fields": fields}


#: EDIT FOR YOUR BEAMLINE: the monochromator's energy/wavelength readbacks.
mono_kwargs = {
    "class": ("hklpy2.incident.EpicsMonochromatorRO"),
    "prefix": "MONO:",
    "pv_energy": "BraggERdbkAO",  # the energy readback PV
    "pv_wavelength": "BraggLambdaRdbkAO",  # the wavelength readback PV
    "wavelength_units": "angstrom",
    "wavelength_deadband": 0.000_012_4,
    "kind": "config",
}


PsicBase = diffractometer_class_factory(
    solver="hkl_soleil",
    geometry="E6C",
    motor_labels=["motor"],
    # EDIT FOR YOUR BEAMLINE: motor record suffixes, appended to the prefix
    # given in devices.yml.
    reals=dict(mu="m1", eta="m2", chi="m3", phi="m4", nu="m5", delta="m6"),
    _real="mu eta chi phi nu delta".split(),
    beam_kwargs=mono_kwargs.copy(),
)


def _set_axes_kind(diffractometer_class):
    """Set the real and pseudo axes kind to config | normal.

    This will prevent busy plotting.
    """
    for pos in diffractometer_class._real + diffractometer_class._pseudo:
        getattr(diffractometer_class, pos).kind = Kind.config | Kind.normal


_set_axes_kind(PsicBase)


class PsicDiffractometer(
    _ThreadSafeSolverMixin,
    DiffractometerCoreMixin,
    PsicBase,
):
    """hklpy2 APS-POLAR cradle diffractometer with sample XYZ translation."""

    pass
