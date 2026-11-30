"""The modal dialog over whatever is on top while Kram works and cannot be used (kram.app.browser.Wait)."""
from collections.abc import Callable

from gi.repository import Adw, Gtk

from ...app.browser import Wait
from ...i18n import _


# feature: WINDOW_BUSY_DIALOG, WINDOW_BUSY_DIALOG_RESOLVING
class WaitDialog(Adw.Dialog):
    def __init__(self, quit: Callable[[], None]):
        # can_close False: Esc does nothing; force_close() ends it when the work is done
        super().__init__(content_width=360, can_close=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=24, margin_end=24,
                      margin_top=24, margin_bottom=24)
        box.append(Adw.Spinner(width_request=48, height_request=48, halign=Gtk.Align.CENTER))
        self.label = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        self.label.add_css_class("title-4")
        box.append(self.label)
        # feature: WINDOW_BUSY_DIALOG_QUIT
        self.quit_button = Gtk.Button(label=_("Quit"), halign=Gtk.Align.CENTER)
        self.quit_button.connect("clicked", lambda _b: quit())
        box.append(self.quit_button)
        self.set_child(box)

    def set_wait(self, wait: Wait) -> None:
        self.set_title(wait.title)  # for screen readers: the dialog has no header bar
        self.label.set_text(wait.title)
        self.quit_button.set_visible(wait.can_quit)
