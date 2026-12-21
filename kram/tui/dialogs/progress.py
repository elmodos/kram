"""The progress dialog (docs/TUI_SPEC.md §10.2): the `ProgressView` of kram.app.progress.Progress for one helper
request, as kram.gtk.dialogs.progress is.

The stage line in bold, the bar of the download and then the installation, as wide as the dialog with its
label above it (T17); the log under it in a frame of its own, scrolling (arrows when it has the
focus, `PgUp`/`PgDn` from anywhere in the dialog, the wheel), under a `- Details` line that collapses it (`d`,
remembered; a warning or an error expands it again), `l` for the whole log; `[x] Close when finished
successfully`, the GUIs' setting. Once the request is over the bar and its label go away, and `< Close >` comes. While the authentication runs, Esc
stops it. Apply changes then has `< Cancel >` (and Esc) while the helper loads the repositories and downloads: the
helper stops the download and nothing is changed. Once rpm starts nothing stops it: Esc does nothing and the hint
says so; other requests cannot be cancelled at all. Quitting is refused meanwhile by Browser.can_close.

The dialog keeps what it shows in its own fields and draws them when it is mounted: during the authentication
(kram.tui.root) the request's progress may arrive before the dialog is on the screen, or the dialog may never be.
"""
from collections.abc import Callable

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import ProgressBar, Static

from ...app import preferences
from ...app.progress import BUSY_BAR, LOG_SHOWN_KEY, WAITING, Bar, Progress, Stage
from ...app.progress_log import LogRow
from ...core.settings import store as settings
from ...i18n import _
from ..palette import dialog_role as role
from ..progress_log import ProgressLogView
from ..widgets import Button, CheckBox, Disclosure
from ..widgets import dialog_hint as hint

AUTO_CLOSE_KEY = preferences.PROGRESS_AUTO_CLOSE  # shared with the GUIs
LOG_ROWS = 10  # the log under the bar with its frame, at most; a short terminal gives it less
SHORT = 22     # rows of the screen below which the dialog has no empty lines between its parts
DIALOG_SHARE = 0.9  # of the screen's height, as every dialog (the app's `.dialog` rule)


# feature: DIALOG_PROGRESS_LOG
class LogDialog(ModalScreen):
    """`l`: the whole log, with its times, scrolling; it follows new lines while it is open. `rows`: the log's own
    list, which goes on changing."""

    BINDINGS = [Binding("escape,l,enter", "close", show=False)]
    DEFAULT_CSS = "LogDialog { align: center middle; } LogDialog .progress-log #full-log { height: 1fr; }"

    def __init__(self, title: str, rows: list[LogRow]):
        super().__init__()
        self.title_text, self.rows = title, rows

    def compose(self) -> ComposeResult:
        box = Vertical(classes="window dialog progress-log")
        box.border_title = self.title_text
        arrows = f"{self.app.glyphs.up} {self.app.glyphs.down}"
        box.border_subtitle = hint((arrows, _("scroll")), ("esc", _("close")))
        with box:
            yield ProgressLogView(self.rows, id="full-log")

    def on_mount(self) -> None:
        log = self.query_one(ProgressLogView)
        log.reset(self.rows)  # what came since it was made
        log.focus()

    def splice(self, at: int, removed: int, rows: list[LogRow]) -> None:
        if self.is_mounted and self.query(ProgressLogView):
            self.query_one(ProgressLogView).splice(at, removed, rows)

    def action_close(self) -> None:
        self.dismiss(None)


# feature: DIALOG_PROGRESS
class ProgressDialog(ModalScreen):
    """`done(ok, result)` once it has closed (or was never shown). `start()` sends the request: False when the
    helper is busy with another. `root` (kram.tui.root.RootAccess) shows it and is told about Esc while it
    authenticates."""

    BINDINGS = [
        Binding("escape", "escape", show=False),
        Binding("l", "log", show=False),
        Binding("d", "details", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
    ]

    def __init__(self, client, request: dict | None, title: str, done: Callable[[bool, dict], None], ui, root=None,
                 sources=None, ended: Callable[[bool], None] | None = None):
        """`sources` (kram.app.source_apply.SourceRun): the update sources, after the request; `request` None: those
        alone. `ended(ok)`: everything is over, the dialog still open (kram.app.progress.Progress)."""
        super().__init__()
        self.client, self.request, self.title_text = client, request, title
        self._done: Callable[[bool, dict], None] | None = done
        self.root = root
        self.stage = Stage(title)
        self.waiting = False     # "Waiting for authentication…": a desktop's agent asks
        self.bar: tuple[Bar, str] = (BUSY_BAR, _("Download"))  # busy until the first download says its size
        self.finished: bool | None = None  # None while the request runs, else whether it succeeded
        self.declined = False  # the user cancelled the authentication (kram.tui.root)
        self.auto_close = bool(preferences.value(preferences.PROGRESS_AUTO_CLOSE))
        self.log_shown = bool(settings.get(LOG_SHOWN_KEY, True))  # the log under the bar; `l` shows it anyway
        self._close_when_done = False  # Esc stopped the authentication: close when it has ended
        self._log_dialog: LogDialog | None = None
        self._ready = False  # composed and mounted: its widgets can be drawn
        self._dismissing = self._close_pending = False  # not `_closing`: that is Textual's own
        # feature: DIALOG_PROGRESS_KEY_QUESTION
        # feature: SOURCES_APPLY_RUN
        # feature: DIALOG_PROGRESS_PRELOAD
        self.progress = Progress(client, request, self, ui, sources=sources, ended=ended)

    # the outcome, for the callers
    ok = property(lambda self: self.progress.ok)
    result = property(lambda self: self.progress.result)
    running = property(lambda self: self.progress.running)
    lines = property(lambda self: [row.plain() for row in self.progress.log.rows])  # the log as text

    @property
    def outcome(self) -> bool | None:
        """Once it is over: whether it went through (a warning did), or None when the user cancelled it."""
        if self.declined or (self.stage.kind != "error" and not self.ok):
            return None
        return self.stage.kind != "error"

    def start(self) -> bool:
        return self.progress.start()

    def show(self) -> None:
        self.app.push_screen(self, self._dismissed)

    def discard(self) -> None:
        """Never shown (the user cancelled the authentication): the caller hears the outcome all the same."""
        self._dismissed(None)

    def close(self) -> None:
        """Only from the top of the screens: Textual 4 ignores the dismissal of a screen under another, Textual 8
        pops the one on top instead. Under the whole log it closes once that is closed."""
        if not self._ready or self._dismissing:
            return
        if self.app.screen is not self:
            self._close_pending = True
            return
        self._dismissing = True
        self.dismiss(None)

    def on_screen_resume(self) -> None:
        if self._close_pending:
            self._close_pending = False
            self.close()

    def _dismissed(self, _result) -> None:
        self.progress.stop()
        done, self._done = self._done, None
        if done is not None:
            done(self.progress.ok, self.progress.result)

    # ---------------------------------------------------------------- the widgets

    def compose(self) -> ComposeResult:
        box = Vertical(classes="window dialog progress", id="progress-box")
        box.border_title = self.title_text
        with box:
            yield Static(id="stage")
            yield Static(id="note", classes="note")
            if self.progress.shows_bar:
                yield Static(id="bar-label", classes="bar-label")
                yield ProgressBar(id="bar", show_eta=False)
            # feature: DIALOG_PROGRESS_LOG_COLLAPSE
            yield Disclosure(_("Details"), self.log_shown, id="details")
            yield ProgressLogView(self.progress.log.rows, id="log")
            # feature: DIALOG_PROGRESS_AUTO_CLOSE
            yield CheckBox(_("Close when finished successfully"), self.auto_close, id="auto-close", classes="gap")
            with Horizontal(classes="buttons"):
                # feature: DIALOG_PROGRESS_CANCEL_DOWNLOAD
                yield Button(_("Cancel"), id="cancel")
                yield Button(_("Close"), id="close", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#log", ProgressLogView).reset(self.progress.log.rows)  # what came since it was made
        self._ready = True
        self._paint()
        if self.finished is not None:  # shown only to say why it failed (kram.tui.root)
            self.query_one("#close", Button).focus()
        else:
            self._focus_log()  # the arrows scroll it while the request runs

    def on_resize(self) -> None:
        self._fit()

    def _fit(self) -> None:
        """The log takes what the dialog's other lines leave of its height, `LOG_ROWS` at most; on a screen too short
        even for a line in its frame it is left to `l`. A log that showed its end still does afterwards."""
        def fit_now() -> None:
            if not self.query("#log"):  # closed meanwhile
                return
            box, log = self.query_one("#progress-box"), self.query_one("#log", ProgressLogView)
            others = sum(w.outer_size.height + w.styles.margin.top + w.styles.margin.bottom
                         for w in box.children if w is not log and w.display)
            room = int(self.size.height * DIALOG_SHARE) - 2 - others  # 2: the dialog's frame
            follow = log.is_vertical_scroll_end
            log.display = self.log_shown and room >= 3
            log.styles.height = max(3, min(LOG_ROWS, room))
            if follow:
                self.call_after_refresh(log.scroll_end, animate=False, x_axis=False)
        self.query_one("#progress-box").set_class(self.size.height < SHORT, "-short")
        self.call_after_refresh(fit_now)

    def _paint(self) -> None:
        if not self._ready:
            return
        stage = self.stage
        text = Text()
        if stage.kind in ("warning", "error"):  # feature: DIALOG_PROGRESS_REPO_WARNING
            text.append(stage.text, "bold")
            text.append(" " + stage.detail)
            text.stylize(role("danger"))  # a warning too, as on the update sources' page
        else:
            text.append(stage.text, "bold")
            if stage.detail:
                text.append(" " + stage.detail)
        self.query_one("#stage", Static).update(text)
        note = self.query_one("#note", Static)
        note.update(_("Your desktop asks for the password in its own window.") if self.waiting else "")
        note.display = self.waiting
        if self.progress.shows_bar:
            bar, label = self.bar
            text_line, widget = self.query_one("#bar-label", Static), self.query_one("#bar", ProgressBar)
            text_line.update(label)
            text_line.display = widget.display = self.finished is None  # over: nothing looks still at work
            if bar.maximum:
                widget.update(total=bar.maximum, progress=min(bar.value, bar.maximum))
            else:
                widget.update(total=None)
        close = self.query_one("#close", Button)
        close.display = self.finished is not None  # no button that does nothing while it runs
        cancel = self.query_one("#cancel", Button)
        cancel.display = self.finished is None and self.progress.cancellable
        if cancel.has_focus and not cancel.display:
            self._focus_log()
        box = self.query_one("#progress-box")
        if self.finished is not None:
            box.border_subtitle = hint(("enter", _("close")), ("d", _("details")), ("l", _("log")))
        elif self.root is not None and self.root.active:
            box.border_subtitle = hint(("esc", _("stop")), ("d", _("details")), ("l", _("log")))
        elif self.progress.cancellable:
            box.border_subtitle = hint(("esc", _("cancel")), ("d", _("details")), ("l", _("log")))
        else:
            box.border_subtitle = hint(("d", _("details")), ("l", _("log")), ("esc", _("not while it runs")))

    def set_waiting(self, on: bool) -> None:
        """While a desktop's agent asks (kram.tui.root): the stage says so, with a line on where to look."""
        self.waiting = on
        if on:
            self.stage = Stage(_(WAITING))
        elif self.stage == Stage(_(WAITING)):
            self.stage = Stage(self.title_text)
        self._paint()
        if self._ready:
            self._fit()  # the note takes a line, or gives it back

    # ---------------------------------------------------------------- keys

    # feature: DIALOG_PROGRESS_CLOSE_LOCK
    def action_escape(self) -> None:
        if self.finished is not None:
            self.close()
        else:
            self.action_cancel()

    def action_cancel(self) -> None:
        if self.finished is not None:
            return
        if self.root is not None and self.root.active:
            self._close_when_done = True
            self.root.stop()
        else:
            # until rpm starts; after that nothing stops the helper (the hint says so)
            self.progress.cancel()

    def action_page(self, direction: int) -> None:
        log = self.query_one("#log", ProgressLogView)
        if direction < 0:
            log.scroll_page_up(animate=False)
        else:
            log.scroll_page_down(animate=False)

    def action_details(self) -> None:
        self.query_one("#details", Disclosure).action_toggle()

    def on_disclosure_changed(self, event: Disclosure.Changed) -> None:
        event.stop()
        settings.set(LOG_SHOWN_KEY, event.value)  # saved on change, as the checkbox
        self._show_log(event.value)

    def _focus_log(self) -> None:
        """The log, or its Details line while it is collapsed."""
        (self.query_one("#log", ProgressLogView) if self.log_shown else self.query_one("#details", Disclosure)).focus()

    def _show_log(self, shown: bool) -> None:
        self.log_shown = shown
        if self._ready:
            self.query_one("#details", Disclosure).set_value(shown)
            self._fit()
            if not shown and self.query_one("#log", ProgressLogView).has_focus:
                self.query_one("#details", Disclosure).focus()

    def action_log(self) -> None:
        self._log_dialog = LogDialog(_("Details"), self.progress.log.rows)
        self.app.push_screen(self._log_dialog, lambda _r: setattr(self, "_log_dialog", None))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "close":
            self.close()
        elif event.button.id == "cancel":
            self.action_cancel()

    def on_check_box_changed(self, event: CheckBox.Changed) -> None:
        event.stop()
        self.auto_close = event.value
        preferences.set_value(preferences.PROGRESS_AUTO_CLOSE, event.value)  # saved on change (§13.3)

    # ---------------------------------------------------------------- ProgressView

    def show_stage(self, stage: Stage) -> None:
        self.stage = stage
        self.waiting = False
        self._paint()

    # feature: DIALOG_PROGRESS_DOWNLOAD_RATE
    # feature: DIALOG_PROGRESS_SCRIPTLET_STEPS
    def show_progress(self, bar: Bar, label: str | None) -> None:
        self.bar = (bar, self.bar[1] if label is None else label)
        self._paint()

    # feature: DIALOG_PROGRESS_SCRIPTLETS
    def splice_log(self, at: int, removed: int, rows: list[LogRow]) -> None:
        if self._log_dialog is not None:
            self._log_dialog.splice(at, removed, rows)
        if self._ready:
            self.query_one("#log", ProgressLogView).splice(at, removed, rows)  # follows the end unless the user has scrolled up

    def reveal_log(self) -> None:
        if not self.log_shown:
            self._show_log(True)

    def allow_cancel(self, on: bool) -> None:
        self._paint()  # the button and the hint follow `progress.cancellable`

    def request_done(self, ok: bool) -> None:
        self.finished = ok
        self._paint()
        if self._ready:
            self._fit()  # the log takes the bar's lines
            self.query_one("#close", Button).focus()
        if self._close_when_done or (ok and self.auto_close):
            self.close()
