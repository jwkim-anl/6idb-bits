"""SPEC-style IPython magics that run on the session RunEngine.

::

    mov sl1.top 3                 # RE(mv(sl1.top, 3))
    mov psic.eta 12 psic.delta 24 # several pairs move together
    movr psic.eta 0.1             # RE(mvr(psic.eta, 0.1))
    %ca 1 1 0                     # ca(1, 1, 0): angles only, nothing moves
    %ubr 1 1 0                    # RE(br(1, 1, 0))
    %uan 30 15                    # RE(an(30, 15))
    %ct  /  %wa                   # bluesky's own, unchanged

``mov`` and ``movr`` work without the ``%`` (IPython's automagic) as long as
nothing in the namespace is called that.  ``ca``, ``ubr`` and ``uan`` need the
``%``, because the functions ``ca()``, ``ubr()`` and ``uan()`` of the same name
are in the namespace and automagic gives way to them -- the two forms do the
same thing.

**Why these replace bluesky's ``%mov`` / ``%movr``.**  ``BlueskyMagics`` runs
its moves on a private RunEngine of its own (``BlueskyMagics.RE``), so a
magic move skipped everything the session RunEngine carries: the shutter
hold, the preprocessors, and the pause-and-resume that Ctrl-C normally gives
-- the private one is aborted on interrupt instead.  These are *exactly* the
typed ``RE(...)`` forms: the session's own ``mv`` / ``mvr`` plans on the
session ``RE``, and a Ctrl-C leaves it paused for ``RE.resume()`` /
``RE.abort()``.

Arguments are Python expressions evaluated in the session namespace, split on
whitespace or commas, so ``mov sl1.top sl1.bot.position+0.5`` works but an
expression must not contain a space.
"""

import re
from logging import getLogger

from bluesky.magics import BlueskyMagics
from IPython.core.magic import line_magic
from IPython.core.magic import magics_class

from . import run_engine as _re_module

logger = getLogger(__name__)


def _session_re():
    """The session RunEngine, or a sentence saying it does not exist yet."""
    if _re_module.RE is None:
        raise RuntimeError(
            "No session RunEngine yet. Start the session with "
            "`from my_instrument.startup import *` first."
        )
    return _re_module.RE


@magics_class
class InstrumentMagics(BlueskyMagics):
    """``%mov``/``%movr`` on the session RunEngine, plus ``%ca``/``%ubr``/``%uan``."""

    def _values(self, line, usage, count=None):
        """Evaluate the words of *line* in the session namespace."""
        words = [w for w in re.split(r"[\s,]+", line.strip()) if w]
        if (
            not words
            or (count is None and len(words) % 2)
            or (count is not None and len(words) != count)
        ):
            raise TypeError(f"Usage: {usage}")
        return [eval(word, self.shell.user_ns) for word in words]

    @line_magic
    def mov(self, line):
        """Move to absolute positions: ``mov motor position [motor position ...]``."""
        from ..plans.local_scans import mv

        args = self._values(line, "mov motor position [motor position ...]")
        _session_re()(mv(*args))

    @line_magic
    def movr(self, line):
        """Move relative: ``movr motor delta [motor delta ...]``."""
        from ..plans.local_scans import mvr

        args = self._values(line, "movr motor delta [motor delta ...]")
        _session_re()(mvr(*args))

    @line_magic
    def ca(self, line):
        """Calculate the angles for hkl, moving nothing: ``%ca h k l``."""
        from .hkl_utils_pete import ca

        h, k, l = self._values(line, "%ca h k l", count=3)  # noqa: E741
        ca(h, k, l)

    @line_magic
    def ubr(self, line):
        """Move the diffractometer to hkl: ``%ubr h k l``."""
        from .hkl_utils_pete import br

        h, k, l = self._values(line, "%ubr h k l", count=3)  # noqa: E741
        _session_re()(br(h, k, l))

    @line_magic
    def uan(self, line):
        """Move delta and eta (tth and th on a four-circle): ``%uan delta eta``."""
        from .hkl_utils_pete import an

        delta, eta = self._values(line, "%uan delta eta", count=2)
        _session_re()(an(delta, eta))


def register_magics():
    """Register the magics with the running IPython, if there is one."""
    try:
        from IPython import get_ipython

        shell = get_ipython()
        if shell is not None:
            shell.register_magics(InstrumentMagics)
            logger.info("Registered IPython magics (mov, movr, ca, ubr, uan).")
    except Exception as exc:  # noqa: BLE001 - a session without magics still works
        logger.warning("Could not register the IPython magics: %s", exc)
