"""The dialogs that have a list or a text worth more room: windows of their own, which can be moved and resized, unlike
an Adw.Dialog (a card inside the main window, of a fixed size). Questions (Adw.AlertDialog), the wait dialog and About
stay cards, inside the window that is on top.

The windows are modal and stack: one opened while another is open goes over it, which stays open behind it.
"""
import json

from gi.repository import Adw, Gdk, GObject, Gtk

from ..core.settings import store as settings

SIZES_KEY = "gtk/dialogs"  # {a dialog's SIZE_KEY: [width, height]}

_open: list["DialogWindow"] = []  # on screen, the last opened at the end


def topmost(widget: Gtk.Widget | None) -> Gtk.Widget | None:
    """Where the next dialog belongs: the dialog window opened last over the window `widget` is in, else that window
    (`widget` itself when it is in none)."""
    root = widget.get_root() if widget is not None else None
    if not isinstance(root, Gtk.Window):
        return widget
    while (above := next((w for w in reversed(_open) if w.get_transient_for() is root), None)) is not None:
        root = above
    return root


def _saved_sizes() -> dict:
    try:
        sizes = json.loads(settings.get(SIZES_KEY, "{}"))
    except (TypeError, ValueError):
        return {}
    return sizes if isinstance(sizes, dict) else {}


class DialogWindow(Adw.Window):
    """Used as an Adw.Dialog: `present(parent)`, `close()`, `can_close`, and "closed" once, as it closes. With
    `can_close` off nothing closes it, and "close-attempt" is not needed: there is nothing to answer."""
    __gsignals__ = {"closed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    SIZE_KEY = ""  # under which the size is saved
    KEPT = False  # closing only hides it: it is presented again

    def __init__(self, title: str, width: int, height: int, can_close: bool = True, **props):
        super().__init__(title=title, modal=True, destroy_with_parent=True, **props)
        self._can_close = can_close
        self._over = False  # closed for good
        # feature: DIALOG_SIZES_SAVED
        saved = _saved_sizes().get(self.SIZE_KEY)
        if isinstance(saved, list) and len(saved) == 2 and all(type(n) is int and n > 0 for n in saved):
            width, height = saved
        self.set_default_size(width, height)  # GTK keeps it within the screen
        self._opened_at = [width, height]
        self.connect("close-request", self._close_request)
        self.connect("unmap", lambda _w: self._forget())  # closed with its parent, too
        escape = Gtk.ShortcutController()
        escape.add_shortcut(Gtk.Shortcut(trigger=Gtk.KeyvalTrigger.new(Gdk.KEY_Escape, 0),
                                         action=Gtk.CallbackAction.new(lambda *_a: self._close_request() or True)))
        self.add_controller(escape)

    def get_can_close(self) -> bool:
        return self._can_close

    def set_can_close(self, on: bool) -> None:
        self._can_close = on

    # feature: DIALOG_RESIZE
    def present(self, parent: Gtk.Widget | None = None) -> None:
        if self._over:  # what it was for ended before it was shown
            return
        if self not in _open:
            over = topmost(parent)
            self.set_transient_for(over if isinstance(over, Gtk.Window) else None)
            _open.append(self)
        Adw.Window.present(self)

    def close(self) -> None:
        """From the code; the user's Escape and the title bar's button come as a close request."""
        if not self._can_close or self._over:
            return
        self._save_size()
        self._forget()  # first: what follows it ("closed") may open a dialog, which belongs over the window below
        self._over = not self.KEPT
        self.emit("closed")
        if self.KEPT:
            self.set_visible(False)
        else:
            self.destroy()

    def _close_request(self, *_args) -> bool:
        """The user closes the window: with a question or the wait dialog in it, that is what is asked to close."""
        inner = self.get_visible_dialog()
        if inner is not None:
            inner.close()
        else:
            self.close()
        return True  # close() ended it already

    def _forget(self) -> None:
        if self not in _open:
            return
        _open.remove(self)
        for window in _open:  # still open over this one
            if window.get_transient_for() is self:
                window.set_transient_for(self.get_transient_for())

    def size_to_save(self) -> tuple[int, int]:
        """The size the user gave it; GTK keeps the default size at the window's own."""
        return self.get_default_size()

    def _save_size(self) -> None:
        size = list(self.size_to_save())
        if self.SIZE_KEY and size != self._opened_at and min(size) > 0:
            settings.set(SIZES_KEY, json.dumps({**_saved_sizes(), self.SIZE_KEY: size}))
            self._opened_at = size
