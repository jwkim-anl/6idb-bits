"""Common base class for tabs in the Bluesky GUI upper pane.

To add a tab: subclass :class:`BaseTab`, set ``title``, override whichever
update hooks you need, then add the class to ``TABS`` in ``my_instrument.gui.app``.
The window wires the poller signals to every tab automatically, so a tab only
has to say what it does with the values.
"""

from qtpy.QtCore import Qt
from qtpy.QtGui import QFontDatabase
from qtpy.QtWidgets import QLabel
from qtpy.QtWidgets import QWidget

#: Shown when a value has not been read yet, so "pending" is visually distinct
#: from a value that is genuinely empty.
PLACEHOLDER = "—"


def value_label(text=PLACEHOLDER):
    """Return a monospace, selectable label for a displayed value."""
    label = QLabel(text)
    label.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def _apply_to_widget(widget, value):
    """Write *value* into whichever kind of widget this is."""
    blocked = widget.blockSignals(True)
    try:
        if hasattr(widget, "setChecked"):
            widget.setChecked(bool(value))
        elif hasattr(widget, "setCurrentText"):
            widget.setCurrentText("" if value is None else str(value))
        else:
            widget.setText("" if value is None else str(value))
    finally:
        widget.blockSignals(blocked)


class BaseTab(QWidget):
    """A tab in the upper pane.

    Subclasses override the hooks they care about; the defaults do nothing so a
    tab need only implement what it uses.
    """

    #: Text shown on the tab bar.
    title = "Tab"

    #: When True, MainWindow puts the tab inside a scroll area.  Without this a
    #: tall page pins the whole splitter open -- the pages' minimum heights are
    #: what stop the console from getting its half of the window.  Set False
    #: for tabs that scroll themselves, or whose content must fill the pane
    #: (a matplotlib canvas).
    scrollable = True

    #: Set by MainWindow after the poller exists; lets a tab ask the kernel an
    #: occasional one-off question via :meth:`request`.
    poller = None

    #: Last value each :meth:`follow_kernel` key was seen to hold *in the
    #: kernel*, which is what distinguishes "someone else changed it" from
    #: "the poll is repeating itself".
    _kernel_echo = None

    def follow_kernel(self, key, widget, value):
        """Show the kernel's *value* in *widget* when it changed externally.

        The problem this solves: a settings box filled from the kernel on
        every poll pulls the text out from under whoever is typing, so these
        tabs used to fill once and then never again -- which meant a change
        made from the console or by an MCP client never reached the screen at
        all.  The check box for the PVA cache stayed unticked after an LLM
        armed it.

        The rule is to compare against *the kernel's previous answer*, not
        against the widget.  An unchanged answer touches nothing, so local
        edits survive the poll; a changed one is somebody else's doing and is
        shown.  A widget with focus is left alone either way and picks the
        change up once focus moves on, so the update cannot land mid-keystroke.

        Returns True when the widget was written.
        """
        if self._kernel_echo is None:
            self._kernel_echo = {}
        first = key not in self._kernel_echo
        if not first and self._kernel_echo[key] == value:
            return False
        if not first and widget.hasFocus():
            # Do not record it either: the change is applied on a later poll,
            # once the box is no longer being edited.
            return False
        self._kernel_echo[key] = value
        _apply_to_widget(widget, value)
        return True

    def forget_kernel_echo(self, *keys):
        """Drop remembered values, so the next reply re-fills those widgets.

        Used after an Apply, where the kernel's answer is the authority on
        what was actually accepted.
        """
        if self._kernel_echo is None:
            return
        for key in keys or list(self._kernel_echo):
            self._kernel_echo.pop(key, None)

    #: Set by MainWindow to a callable running code *visibly* in the console.
    #: Used for anything with real-world consequence -- a diffractometer move,
    #: say -- so it lands in the session history like a typed command.
    console_execute = None

    #: Set by MainWindow to the kernel's working directory, where the data and
    #: the RunEngine metadata file live.  Tabs that read or write files should
    #: default to somewhere under it rather than to the GUI process's cwd.
    session_cwd = None

    #: Set by MainWindow to the shared :class:`~my_instrument.gui.transcript.
    #: ConsoleTranscript`, which appends the console's traffic to a file.  The
    #: Session tab drives it; other tabs may read ``transcript.path`` and
    #: ``transcript.active`` to report on it.
    transcript = None

    def run_in_console(self, code):
        """Run *code* in the console, as though the user had typed it."""
        if self.console_execute is None:
            return False
        self.console_execute(code)
        return True

    def request(self, expressions):
        """Ask the kernel to evaluate *expressions* on the next idle poll.

        Results arrive in :meth:`on_kernel_values` keyed the same way.
        """
        if self.poller is not None:
            self.poller.request_once(expressions)

    def on_metadata(self, metadata):
        """Handle a fresh read of ``.re_md_dict.yml``.

        Called whenever the file changes on disk, including while a scan is
        running.
        """

    def on_kernel_values(self, values):
        """Handle evaluated ``user_expressions``.

        Only called while the kernel is idle.  Keys whose expression raised are
        absent from *values*.
        """

    def on_kernel_state(self, state):
        """Handle a kernel state change: ``"idle"``, ``"busy"`` or ``"dead"``."""
