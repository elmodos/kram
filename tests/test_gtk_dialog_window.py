"""The GTK dialogs as windows of their own (kram.gtk.dialog_window): sizes, stacking, closing."""
import json
from types import SimpleNamespace

import pytest
from test_gtk import spin  # starts a display, or skips where there is no GTK

from kram.app.parity import Feature
from kram.app.ports import Question
from kram.core.settings import store as settings

pytest.importorskip("gi")
from gi.repository import Adw, Gtk  # noqa: E402

from kram.gtk import dialog_window  # noqa: E402
from kram.gtk.dialog_window import SIZES_KEY, DialogWindow, topmost  # noqa: E402
from kram.gtk.ui_port import GtkUi  # noqa: E402


class Sample(DialogWindow):
    SIZE_KEY = "sample"

    def __init__(self, **kw):
        super().__init__("Sample", 500, 400, **kw)
        self.set_content(Gtk.Label(label="x"))
        self.ended = []
        self.connect("closed", self.ended.append)


@pytest.fixture
def main():
    win = Adw.Window(default_width=900, default_height=600)
    win.present()
    spin(win.get_mapped, 2)
    yield win
    left = list(dialog_window._open)
    win.destroy()  # a dialog a failed test left open goes with it
    spin(seconds=0.05)
    dialog_window._open.clear()
    assert not left


def shown(dialog, parent):
    dialog.present(parent)
    spin(dialog.get_mapped, 2)
    return dialog


@pytest.mark.feature(Feature.DIALOG_RESIZE, front="gtk")
def test_every_big_dialog_is_a_resizable_modal_window(main):
    from kram.gtk.dialogs import apply, cache, copr, filters, install, mirrors, progress, repos, settings, upgrade
    for cls in (apply.ApplyDialog, cache.CacheDialog, cache.DiffDialog, copr.CoprDialog, filters.FiltersDialog,
                install.InstallDialog, mirrors.MirrorsDialog, progress.ProgressDialog, repos.ReposDialog,
                settings.SettingsDialog, upgrade.UpgradeDialog):
        assert issubclass(cls, DialogWindow)
    keys = [c.SIZE_KEY for c in DialogWindow.__subclasses__() if c is not Sample]
    assert all(keys) and len(set(keys)) == len(keys)
    dlg = shown(Sample(), main)
    assert dlg.get_resizable() and dlg.get_modal() and dlg.get_transient_for() is main
    dlg.set_default_size(700, 520)
    spin(lambda: dlg.get_width() == 700, 2)
    assert (dlg.get_width(), dlg.get_height()) == (700, 520)
    assert dlg.get_content().get_width() == 700  # the content follows
    dlg.close()


@pytest.mark.feature(Feature.DIALOG_SIZES_SAVED, front="gtk")
def test_a_dialog_opens_at_the_size_it_was_left_at(main):
    settings.set(SIZES_KEY, json.dumps({"other": [1, 2]}))
    dlg = shown(Sample(), main)
    dlg.close()
    assert "sample" not in json.loads(settings.get(SIZES_KEY))  # untouched: the default may change one day
    dlg = shown(Sample(), main)
    dlg.set_default_size(640, 480)
    dlg.close()
    assert json.loads(settings.get(SIZES_KEY)) == {"other": [1, 2], "sample": [640, 480]}
    assert tuple(Sample().get_default_size()) == (640, 480)
    for broken in ("no json", "[]", '{"sample": [0, -1]}', '{"sample": ["a", 2]}', '{"sample": 5}'):
        settings.set(SIZES_KEY, broken)
        assert tuple(Sample().get_default_size()) == (500, 400)


@pytest.mark.feature(Feature.DIALOG_SIZES_SAVED, front="gtk")
def test_the_progress_dialog_keeps_its_height_while_the_log_is_folded():
    from kram.core.mainloop import Signal
    from kram.gtk.dialogs.progress import ProgressDialog
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: True, answer=lambda *a: None)
    dlg = ProgressDialog(client, {"op": "transaction"}, "Applying changes", lambda ok, r: None)
    dlg.set_default_size(800, 600)
    dlg.details.set_expanded(False)
    assert dlg.get_default_size().height < 400 and dlg.size_to_save() == (800, 600)
    dlg.details.set_expanded(True)
    assert tuple(dlg.get_default_size()) == (800, 600)
    dlg.progress.stop()


def test_dialogs_stack_and_questions_go_into_the_one_on_top(main):
    first, second = shown(Sample(), main), shown(Sample(), main)  # both on the main window
    assert second.get_transient_for() is first and topmost(main) is second and first.get_visible()
    ui = GtkUi(main)
    assert ui.is_modal_open()
    answers = []
    ui.ask(Question("Sure?", "Really"), answers.append)
    spin(lambda: second.get_visible_dialog() is not None, 2)
    alert = second.get_visible_dialog()
    assert isinstance(alert, Adw.AlertDialog) and main.get_visible_dialog() is None
    Gtk.Window.close(second)  # the user closes the window: the question first
    spin(lambda: bool(answers), 2)
    assert answers == ["no"] and second.get_visible()
    first.close()  # the lower one goes, the upper stays over what is left
    assert second.get_transient_for() is main and topmost(main) is second
    second.close()
    assert topmost(main) is main and not ui.is_modal_open()
    assert first.ended == [first] and second.ended == [second]


def test_a_locked_dialog_closes_only_once_it_may(main):
    dlg = shown(Sample(can_close=False), main)
    Gtk.Window.close(dlg)
    dlg.close()
    assert dlg.get_visible() and not dlg.ended
    dlg.set_can_close(True)
    Gtk.Window.close(dlg)
    dlg.close()
    assert dlg.ended == [dlg]


def test_the_next_dialog_of_a_flow_belongs_to_the_window_below(main):
    """Opened from "closed", as the progress dialog is after the review."""
    dlg, following = Sample(), Sample()
    dlg.connect("closed", lambda _d: following.present(main))
    shown(dlg, main)
    dlg.close()
    spin(following.get_mapped, 2)
    assert following.get_transient_for() is main and following.get_visible()
    following.close()


def test_a_kept_dialog_opens_again(main):
    class Kept(Sample):
        KEPT = True
    dlg = shown(Kept(), main)
    dlg.close()
    assert not dlg.get_visible()
    shown(dlg, main)
    assert dlg.get_visible() and topmost(main) is dlg
    dlg.close()
    assert len(dlg.ended) == 2


def test_a_dialog_that_ended_before_it_was_shown_stays_away(main):
    dlg = Sample()
    dlg.close()
    dlg.present(main)
    assert dlg.ended == [dlg] and not dlg.get_visible() and topmost(main) is main
