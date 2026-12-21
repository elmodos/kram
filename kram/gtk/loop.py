"""GTK's side of kram.core.mainloop and kram.app.scheduler: `post(fn)` runs fn on the GUI thread, from whichever
thread calls it; `GtkScheduler` is the Scheduler port on GLib timeouts."""
from collections.abc import Callable

from gi.repository import GLib


def post(fn: Callable[[], None]) -> None:
    """Run `fn` on the main loop soon. GLib.idle_add is thread-safe; at the default priority (not idle's) so that
    results keep their order with the rest of the loop's events and are not starved by redraws."""
    def run():
        fn()
        return GLib.SOURCE_REMOVE
    GLib.idle_add(run, priority=GLib.PRIORITY_DEFAULT)


class _Timer:
    def __init__(self, ms: int, fn: Callable[[], None]):
        self._ms, self._fn = ms, fn
        self._source = 0

    def start(self) -> None:
        self.stop()
        self._source = GLib.timeout_add(self._ms, self._fire)

    def stop(self) -> None:
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0

    @property
    def active(self) -> bool:
        return bool(self._source)

    def _fire(self) -> bool:
        self._source = 0
        self._fn()
        return GLib.SOURCE_REMOVE


class GtkScheduler:
    """`kram.app.scheduler.Scheduler` on GLib. GTK widgets are not deleted under their Python objects as Qt's are,
    so there is no parent to tie the timers to; a window stops its own timers when it closes."""

    def timer(self, ms: int, fn: Callable[[], None]) -> _Timer:
        return _Timer(ms, fn)

    def later(self, fn: Callable[[], None]) -> None:
        def run():
            fn()
            return GLib.SOURCE_REMOVE
        GLib.idle_add(run)


# libadwaita's dialogs open and close with a spring (stiffness 500, damping 0.62, AdwFloatingSheet): settled after
# about 0.35 s. Work that keeps the interface from drawing must wait for it: a frame stopped halfway stays on screen,
# the dialog half shown, until the work is over.
DIALOG_SPRING_MS = 400
# a window that is not drawn (minimised) runs no animation and maps nothing: the work goes on after this all the same
ANIMATION_TIMEOUT_MS = 1500


def _once(fn: Callable[[], None]) -> Callable[[], None]:
    ran = [False]

    def run() -> None:
        if not ran[0]:
            ran[0] = True
            fn()
    return run


def _later(ms: int, fn: Callable[[], None]) -> None:
    GLib.timeout_add(ms, lambda: fn() or GLib.SOURCE_REMOVE)


def when_opened(widget, fn: Callable[[], None]) -> None:
    """`fn()` once `widget`, just presented, is on screen and its opening animation is over."""
    run = _once(fn)
    handler = [0]

    def mapped(*_args) -> None:
        widget.disconnect(handler[0])
        _later(DIALOG_SPRING_MS, run)
    handler[0] = widget.connect("map", mapped)
    _later(ANIMATION_TIMEOUT_MS, run)


def when_gone(widget, fn: Callable[[], None]) -> None:
    """`fn()` once `widget` has left the screen: a dialog says "closed" as its closing animation starts (an
    Adw.Dialog) or before its window goes, and unmaps when it is over."""
    if not widget.get_mapped():
        fn()
        return
    run = _once(fn)
    handler = [0]

    def unmapped(*_args) -> None:
        widget.disconnect(handler[0])
        run()
    handler[0] = widget.connect("unmap", unmapped)
    _later(ANIMATION_TIMEOUT_MS, run)
