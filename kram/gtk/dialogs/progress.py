"""Runs one helper request (transaction or metadata refresh) and shows its progress (kram.app.progress), for GTK."""
from collections.abc import Callable

from gi.repository import Adw, GLib, Gtk

from ...app import preferences
from ...app.progress import LOG_SHOWN_KEY, WAITING, Bar, Progress, Stage
from ...core.settings import store as settings
from ...i18n import _
from ...ipc.client import HelperClient
from ..loop import when_gone
from ..ui_port import GtkUi
from .common import frame, standard_button, text_view, wrapped

AUTO_CLOSE_KEY = preferences.PROGRESS_AUTO_CLOSE  # shared with Qt
PULSE_MS = 120
HEIGHT = 460  # with the log expanded; collapsed, the dialog is as tall as what is left


# feature: DIALOG_PROGRESS
class ProgressDialog(Adw.Dialog):
    """`done(ok, result)` once it closes. `start()` sends the request: False when the helper is busy with another."""

    def __init__(self, client: HelperClient, request: dict | None, title: str, done: Callable[[bool, dict], None],
                 sources=None, ended: Callable[[bool], None] | None = None):
        """`sources` (kram.app.source_apply.SourceRun): the update sources, after the request; `request` None: those
        alone. `ended(ok)`: everything is over, the dialog still open (kram.app.progress.Progress)."""
        super().__init__(title=title, content_width=720, content_height=HEIGHT, can_close=False)
        self.client, self.request = client, request
        self._done = done
        self._pulsing: dict[Gtk.ProgressBar, int] = {}
        # feature: DIALOG_PROGRESS_KEY_QUESTION
        # feature: SOURCES_APPLY_RUN
        # feature: DIALOG_PROGRESS_PRELOAD
        self.progress = Progress(client, request, self, GtkUi(self), sources=sources, ended=ended)
        p = self.progress
        header, body = frame(self)
        self.close_button = standard_button("_Close")
        self.close_button.set_sensitive(False)
        self.close_button.connect("clicked", lambda _b: self.close())
        header.pack_end(self.close_button)
        # feature: DIALOG_PROGRESS_CANCEL_DOWNLOAD
        self.cancel_button = standard_button("_Cancel")
        self.cancel_button.set_visible(p.shows_cancel)
        self.cancel_button.connect("clicked", lambda _b: self.progress.cancel())
        header.pack_start(self.cancel_button)

        heading = Gtk.Label(label=title, xalign=0)
        heading.add_css_class("title-4")
        body.append(heading)
        self.stage = wrapped()
        self.stage.set_text(_(WAITING))
        body.append(self.stage)
        self.download_label = Gtk.Label(label=_("Download"), xalign=0)
        self.download_bar = Gtk.ProgressBar()
        self.rpm_label = Gtk.Label(label=_("Installation"), xalign=0)
        self.rpm_bar = Gtk.ProgressBar()
        for w in (self.download_label, self.download_bar, self.rpm_label, self.rpm_bar):
            body.append(w)
        for w in (self.rpm_label, self.rpm_bar):
            w.set_visible(p.shows_rpm)
        for w in (self.download_label, self.download_bar):
            w.set_visible(p.shows_download)
        self._set_busy(self.download_bar, True)  # busy until the first download reports its size

        log_box, self.log = text_view()
        self._scroller = log_box
        # feature: DIALOG_PROGRESS_LOG_COLLAPSE
        self.details = Gtk.Expander(label=_("Details"), child=log_box, margin_top=6, vexpand=True,
                                    expanded=bool(settings.get(LOG_SHOWN_KEY, True)))
        self._revealing = False  # reveal_log: the user's choice stays as it is
        self.details.connect("notify::expanded", self._log_toggled)
        body.append(self.details)
        self._fit_log()

        # feature: DIALOG_PROGRESS_AUTO_CLOSE
        self.auto_close = Gtk.CheckButton(label=_("Close when finished successfully"),
                                          active=bool(preferences.value(preferences.PROGRESS_AUTO_CLOSE)))
        self.auto_close.connect("toggled", lambda b: preferences.set_value(preferences.PROGRESS_AUTO_CLOSE,
                                                                           b.get_active()))
        body.append(self.auto_close)
        self.connect("close-attempt", lambda _d: None)  # Escape mid-transaction: nothing happens
        self.connect("closed", self._closed)

    # the outcome, for the callers
    ok = property(lambda self: self.progress.ok)
    result = property(lambda self: self.progress.result)
    running = property(lambda self: self.progress.running)

    def start(self) -> bool:
        return self.progress.start()

    def _log_toggled(self, *_args) -> None:
        if not self._revealing:
            settings.set(LOG_SHOWN_KEY, self.details.get_expanded())
        self._fit_log()

    def _fit_log(self) -> None:
        """Expanded, the log takes the dialog's height; collapsed, the dialog shrinks to what is left instead of
        keeping an empty area."""
        shown = self.details.get_expanded()
        self.details.set_vexpand(shown)
        self.set_content_height(HEIGHT if shown else -1)  # -1: back to the content's natural height

    def _closed(self, _dialog) -> None:
        for bar in list(self._pulsing):
            self._set_busy(bar, False)
        self.progress.stop()
        done, self._done = self._done, None
        if done is not None:  # once it is off the screen: what follows may keep the interface from drawing
            when_gone(self, lambda: done(self.progress.ok, self.progress.result))

    # feature: DIALOG_PROGRESS_CLOSE_LOCK
    def _set_busy(self, bar: Gtk.ProgressBar, busy: bool) -> None:
        if busy and bar not in self._pulsing:
            def pulse() -> bool:
                bar.pulse()
                return GLib.SOURCE_CONTINUE
            self._pulsing[bar] = GLib.timeout_add(PULSE_MS, pulse)
        elif not busy and bar in self._pulsing:
            GLib.source_remove(self._pulsing.pop(bar))

    # ---------------------------------------------------------------- ProgressView

    def show_stage(self, stage: Stage) -> None:
        text = GLib.markup_escape_text(stage.text)
        detail = GLib.markup_escape_text(stage.detail)
        if stage.kind == "done":
            self.stage.set_markup(f"<b>{text}</b>" + (" " + detail if detail else ""))
        elif stage.kind in ("warning", "error"):
            self.stage.set_markup(f"<b>{text}</b> {detail}")
        else:
            self.stage.set_text(stage.text)
        # feature: DIALOG_PROGRESS_REPO_WARNING
        for kind in ("warning", "error"):  # libadwaita's colours
            if stage.kind == kind:
                self.stage.add_css_class(kind)
            else:
                self.stage.remove_css_class(kind)

    def _set_bar(self, bar: Gtk.ProgressBar, label: Gtk.Label, value: Bar, text: str | None) -> None:
        self._set_busy(bar, value.maximum == 0)
        if value.maximum:
            bar.set_fraction(min(value.value / value.maximum, 1.0))
        if text is not None:
            label.set_text(text)

    def show_download(self, bar: Bar, label: str | None) -> None:
        self._set_bar(self.download_bar, self.download_label, bar, label)

    # feature: DIALOG_PROGRESS_SCRIPTLET_STEPS
    def show_rpm(self, bar: Bar, label: str | None) -> None:
        self._set_bar(self.rpm_bar, self.rpm_label, bar, label)

    # feature: DIALOG_PROGRESS_LOG, DIALOG_PROGRESS_SCRIPTLETS
    def append_log(self, line: str) -> None:
        buffer = self.log.get_buffer()
        adj = self._scroller.get_vadjustment()
        at_end = adj.get_value() >= adj.get_upper() - adj.get_page_size() - 4
        buffer.insert(buffer.get_end_iter(), ("\n" if buffer.get_char_count() else "") + line)
        if at_end:  # follow the log, unless the user scrolled up to read
            GLib.idle_add(lambda: (adj.set_value(adj.get_upper()), GLib.SOURCE_REMOVE)[1])

    def allow_cancel(self, on: bool) -> None:
        self.cancel_button.set_sensitive(on)

    def reveal_log(self) -> None:
        if not self.details.get_expanded():
            self._revealing = True
            self.details.set_expanded(True)
            self._revealing = False

    def request_done(self, ok: bool) -> None:
        for w in (self.download_label, self.download_bar, self.rpm_label, self.rpm_bar, self.cancel_button):
            w.set_visible(False)
        if not self.details.get_expanded():
            # shown, the dialog keeps its height when its content gets shorter: only a new content height makes it
            # take the natural one again
            self.set_content_height(0)
            self._fit_log()
        self.set_can_close(True)
        self.close_button.set_sensitive(True)
        self.set_default_widget(self.close_button)
        if ok and self.auto_close.get_active():
            self.close()
