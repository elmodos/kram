"""The modal screen over whatever is on top while Kram works and cannot be used (kram.app.browser.Wait)."""
from collections.abc import Callable

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from ...app.browser import Wait
from ...i18n import _
from ..widgets import Button
from ..widgets import dialog_hint as hint

PAINT_SECONDS = 0.05  # after the first refresh, for the terminal to get what was drawn
SPIN_SECONDS = 0.1    # one frame of the spinner before the title


# feature: WINDOW_BUSY_DIALOG, WINDOW_BUSY_DIALOG_RESOLVING
class WaitDialog(ModalScreen):
    BINDINGS = [Binding("escape,q", "quit_kram", show=False)]
    DEFAULT_CSS = """
    WaitDialog { align: center middle; }
    WaitDialog .dialog { align-horizontal: center; }
    WaitDialog #wait-title { width: auto; max-width: 100%; text-align: center; text-style: bold; }
    WaitDialog .buttons { width: 100%; }
    """

    def __init__(self, wait: Wait):
        super().__init__()
        self.state = wait
        self._ready = False
        self._work_done = False  # the screen goes as soon as it can; not `_closed`: that is Textual's own
        self._when_shown: list[Callable[[], None]] = []
        self._frame = 0

    def compose(self) -> ComposeResult:
        box = Vertical(classes="window dialog wait")
        box.border_title = "Kram"
        with box:
            yield Static(id="wait-title", markup=False)
            # feature: WINDOW_BUSY_DIALOG_QUIT
            with Horizontal(classes="buttons"):
                yield Button(_("Quit"), id="wait-quit")

    def on_mount(self) -> None:
        self._ready = True
        self._paint()
        if self.app.animation_level != "none":
            self.set_interval(SPIN_SECONDS, self._spin)
        if self._work_done:
            self._pop()
            return
        for fn in self._when_shown:
            self._later(fn)
        self._when_shown.clear()

    def set_wait(self, wait: Wait) -> None:
        self.state = wait
        if self._ready:
            self._paint()

    def when_shown(self, fn: Callable[[], None]) -> None:
        if self._ready:
            self._later(fn)
        else:
            self._when_shown.append(fn)

    def _later(self, fn: Callable[[], None]) -> None:
        app = self.app  # the app's timer: it runs even if this screen has gone meanwhile
        self.call_after_refresh(lambda: app.set_timer(PAINT_SECONDS, fn) if PAINT_SECONDS else fn())

    def _paint(self) -> None:
        if not self.query("#wait-title"):  # being taken away, as the app ends
            return
        self._paint_title()
        self.query_one(".buttons").display = self.state.can_quit
        self.query_one(".dialog").border_subtitle = hint(("esc", _("quit"))) if self.state.can_quit else ""
        if self.state.can_quit:
            self.query_one("#wait-quit", Button).focus()

    def _spin(self) -> None:
        self._frame += 1
        if self.query("#wait-title"):
            self._paint_title()

    def _paint_title(self) -> None:
        frames = self.app.glyphs.spinner  # one line with the title, so in its colour
        self.query_one("#wait-title", Static).update(f"{frames[self._frame % len(frames)]} {self.state.title}")

    def close(self) -> None:
        self._work_done = True
        if self._ready:
            self._pop()

    def _pop(self) -> None:
        # only from the top of the screens, as ProgressDialog.close does
        if self.app.screen is self:
            self.dismiss(None)

    def on_screen_resume(self) -> None:
        if self._work_done and self._ready:
            self._pop()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.action_quit_kram()

    def action_quit_kram(self) -> None:
        if self.state.can_quit:
            self.app.request_quit()
