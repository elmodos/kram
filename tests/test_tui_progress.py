"""The terminal front end's progress dialog (docs/TUI_SPEC.md §10.2, kram.tui.dialogs.progress) over a fake helper,
as tests/test_gtk.py tests the GTK one; and the window's requests that run through it (Reload, the version lock).
"""
import asyncio
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("textual")

from rich.text import Text  # noqa: E402
from test_tui_window import WIDE, loaded, snapshot, use_catalog  # noqa: E402
from textual.widgets import ProgressBar  # noqa: E402

from kram.app.parity import Feature  # noqa: E402
from kram.app.progress import BUSY  # noqa: E402
from kram.core.mainloop import Signal  # noqa: E402
from kram.core.settings import store as settings  # noqa: E402
from kram.tui import root  # noqa: E402
from kram.tui import window as window_module  # noqa: E402
from kram.tui.app import KramApp  # noqa: E402
from kram.tui.dialogs.progress import AUTO_CLOSE_KEY, LogDialog, ProgressDialog  # noqa: E402
from kram.tui.dialogs.question import QuestionDialog  # noqa: E402
from kram.tui.progress_log import ProgressLogView  # noqa: E402
from kram.tui.widgets import Button, CheckBox  # noqa: E402


def fake_client(accepted: bool = True):
    answered, cancels = [], []
    return SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: accepted, busy=False,
                           answer=lambda qid, yes: answered.append((qid, yes)), answered=answered,
                           cancel=lambda: cancels.append(1), cancels=cancels)


def run(monkeypatch, test, load=None):
    use_catalog(monkeypatch, load=load)
    app = KramApp()

    async def go():
        async with app.run_test(size=WIDE) as pilot:
            await loaded(app, pilot)
            await test(app, pilot)
    asyncio.run(go())


async def until(pilot, condition, seconds: float = 5) -> None:
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await pilot.pause(0.02)
    assert condition()


async def show(app, pilot, request: dict, title: str = "Applying changes", client=None):
    client = client or fake_client()
    finished = []
    dialog = ProgressDialog(client, request, title, lambda ok, result: finished.append((ok, result)), app.ui)
    assert dialog.start()
    dialog.show()
    await pilot.pause()
    return dialog, client, finished


def bar(dialog) -> ProgressBar:
    return dialog.query_one("#bar", ProgressBar)


def log_of(dialog) -> ProgressLogView:
    return dialog.query_one("#log", ProgressLogView)


def shown(dialog) -> str:
    """The log's lines in sight."""
    log = log_of(dialog)
    return "\n".join(log.render_line(y).text.rstrip() for y in range(log.scrollable_content_region.height))


@pytest.mark.feature(Feature.DIALOG_PROGRESS, front="tui")
@pytest.mark.feature(Feature.DIALOG_PROGRESS_CLOSE_LOCK, front="tui")
def test_the_dialog_follows_the_helper_and_stays_until_it_is_done(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, False)
        dialog, client, finished = await show(app, pilot, {"op": "transaction"})
        assert app.screen is dialog and dialog.stage.text == "Applying changes"
        assert not dialog.query_one("#close", Button).display  # no Close button until it is done
        assert bar(dialog).total is None  # busy until a download says its size
        client.event.emit({"event": "resolved", "items": [{"action": "Install", "nevra": "a-1-1.noarch"},
                                                          {"action": "Upgrade", "nevra": "b-2-1.noarch"}]})
        assert dialog.stage.text == "The transaction has 2 packages. Downloading…"
        client.event.emit({"event": "download", "id": 1, "name": "a", "done": 50, "total": 100})
        assert bar(dialog).progress == 250 and bar(dialog).total == 1000
        assert dialog.bar[1] == "Download: 50 B of 100 B"
        client.event.emit({"event": "rpm", "step": "install", "nevra": "a-1-1.noarch", "done": 0})
        assert dialog.stage.text == "Installing a-1-1.noarch"
        assert (bar(dialog).progress, bar(dialog).total) == (750, 1000)
        assert dialog.bar[1] == "Installation: package 1 of 2"
        await pilot.pause()
        assert bar(dialog).size.width > 60  # as wide as the dialog, not Textual's 32 cells
        assert "Installing a-1-1.noarch" in shown(dialog)
        # the transaction runs: Esc does nothing, and the hint says so
        assert "not while it runs" in str(dialog.query_one("#progress-box").border_subtitle)
        dialog.action_escape()
        await pilot.pause()
        assert app.screen is dialog and not finished
        client.event.emit({"event": "done", "ok": True})
        await pilot.pause()
        assert dialog.stage == dialog.stage.__class__("Done.", "done", "") and dialog.finished is True
        close = dialog.query_one("#close", Button)
        assert close.display and close.has_focus
        assert (bar(dialog).progress, bar(dialog).total) == (1000, 1000)
        assert not any(w.display for w in dialog.query("ProgressBar, .bar-label"))  # over: no bars left
        close.action_press()  # Enter
        await until(pilot, lambda: finished)
        assert finished == [(True, {"event": "done", "ok": True})] and not client.event._slots
        assert len(app.screen_stack) == 1
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_CANCEL_DOWNLOAD, front="tui")
def test_cancel_while_downloading_keeps_the_dialog_until_the_helper_has_stopped(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, True)  # a cancel is no success: the dialog stays to say so
        dialog, client, finished = await show(app, pilot, {"op": "transaction"})
        cancel = dialog.query_one("#cancel", Button)
        assert cancel.display and not dialog.query_one("#close", Button).display
        assert "cancel" in str(dialog.query_one("#progress-box").border_subtitle)
        client.event.emit({"event": "download", "id": 1, "name": "a", "done": 50, "total": 100})
        cancel.focus()
        await pilot.pause()
        cancel.action_press()  # Enter on < Cancel >
        await pilot.pause()
        assert client.cancels == [1] and dialog.stage.text == "Cancelling…"
        assert not cancel.display and log_of(dialog).has_focus  # the focus does not stay on a hidden button
        assert "not while it runs" in str(dialog.query_one("#progress-box").border_subtitle)
        dialog.action_escape()  # a second Esc sends nothing more, and closes nothing
        await pilot.pause()
        assert client.cancels == [1] and app.screen is dialog
        client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "cancelled", "params": {},
                           "error": "Cancelled. Nothing was changed."})
        await pilot.pause()
        assert dialog.stage.text == "Cancelled." and dialog.stage.detail == "Nothing was changed."
        assert dialog.finished is False and app.screen is dialog and not cancel.display
        dialog.action_escape()  # done: Esc closes
        await until(pilot, lambda: finished)
        assert finished[0][0] is False
    run(monkeypatch, test)


def test_esc_cancels_until_rpm_starts_and_a_refresh_while_it_downloads(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        dialog.action_escape()
        assert client.cancels == [1]
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        client.event.emit({"event": "rpm", "step": "prepare"})
        await pilot.pause()
        assert not dialog.query_one("#cancel", Button).display
        dialog.action_escape()
        assert client.cancels == []
        dialog, client, _finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        assert dialog.query_one("#cancel", Button).display
        dialog.action_escape()
        assert client.cancels == [1]
        client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "refresh_cancelled",
                           "params": {}, "error": "Cancelled. Repositories that were not refreshed keep the metadata "
                           "they had."})
        await pilot.pause()
        assert dialog.stage.text == "Cancelled." and dialog.finished is False
        assert dialog.stage.detail == "Repositories that were not refreshed keep the metadata they had."
        dialog, client, _finished = await show(app, pilot, {"op": "clean_cache", "target": "dnf_metadata"}, "Cleaning")
        assert not dialog.query_one("#cancel", Button).display
        dialog.action_escape()
        assert client.cancels == []
    run(monkeypatch, test)


def test_a_refresh_has_no_package_bar_and_a_failure_stays(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, True)
        dialog, client, finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        assert dialog.query("#bar")
        client.event.emit({"event": "log", "key": "refreshing", "text": "Refreshing repository metadata…"})
        assert dialog.stage.text == "Refreshing repository metadata…"
        client.failed.emit("pkexec died")
        await pilot.pause()
        assert dialog.stage.kind == "error" and dialog.stage.detail == "pkexec died"
        assert app.screen is dialog and not finished  # a failure stays on screen, auto-close or not
        dialog.action_escape()  # done: Esc closes
        await until(pilot, lambda: finished)
        assert finished == [(False, {})]
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LOG, front="tui")
def test_the_log_under_the_bars_and_the_whole_log_with_its_times(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        for i in range(30):
            client.event.emit({"event": "log", "text": f"line {i} " + "x" * 200})
        await pilot.pause()
        await pilot.pause()
        log = log_of(dialog)
        assert log.has_focus and log.size.height == 8  # in its frame, the arrows' while the request runs
        assert log.styles.border_top[0]
        assert "line 29" in shown(dialog) and "line 0 " not in shown(dialog)  # it follows the end
        assert dialog.lines[0][2] == ":" and dialog.lines[0][10:].startswith("line 0")  # "12:00:05  line 0 …"
        dialog.action_page(-1)  # PgUp
        await pilot.pause()
        assert "line 29" not in shown(dialog)
        top = log.scroll_offset.y
        client.event.emit({"event": "log", "text": "later"})
        await pilot.pause()
        assert log.scroll_offset.y == top  # scrolled up: new lines don't pull it down
        dialog.action_page(1)
        dialog.action_page(1)
        await pilot.pause()
        client.event.emit({"event": "log", "text": "last"})
        await pilot.pause()
        assert "last" in shown(dialog)  # back at the end: it follows again
        await pilot.resize_terminal(80, 18)
        await pilot.pause(0.1)
        assert log_of(dialog).size.height < 8 and "last" in shown(dialog)
        close = dialog.query_one("#close", Button)
        assert dialog.query_one(CheckBox).region.bottom <= dialog.query_one("#progress-box").region.bottom
        assert close.parent.region.bottom <= dialog.query_one("#progress-box").region.bottom
        await pilot.resize_terminal(40, 12)  # the smallest
        await pilot.pause(0.1)
        frame = dialog.query_one("#progress-box").region
        assert close.parent.region.bottom < frame.bottom and dialog.query_one(CheckBox).region.bottom < frame.bottom
        await pilot.resize_terminal(*WIDE)
        await pilot.pause(0.1)
        assert log.display and log.size.height == 8
        dialog.action_log()  # l
        await pilot.pause()
        log_dialog = app.screen
        assert isinstance(log_dialog, LogDialog) and len(log_dialog.query_one(ProgressLogView).rows) == 32
        client.event.emit({"event": "log", "text": "one more"})  # it follows while open
        await pilot.pause()
        assert len(log_dialog.query_one(ProgressLogView).rows) == 33
        log_dialog.action_close()  # Esc
        await pilot.pause()
        assert app.screen is dialog
    run(monkeypatch, test)


def test_a_screen_with_no_room_for_the_log_leaves_it_to_l(monkeypatch):
    async def test(app, pilot):
        dialog, _client, _finished = await show(app, pilot, {"op": "transaction"})  # two bars
        await pilot.resize_terminal(40, 12)
        await pilot.pause(0.1)
        assert not log_of(dialog).display
        assert dialog.query_one(CheckBox).region.bottom < dialog.query_one("#progress-box").region.bottom
        await pilot.resize_terminal(*WIDE)
        await pilot.pause(0.1)
        assert log_of(dialog).display and log_of(dialog).size.height == 8
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_SCRIPTLETS, front="tui")
def test_the_log_shows_each_scriptlet_with_its_output(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        for ev in [{"event": "rpm", "step": "script", "nevra": "foo-0:1.2-1.noarch", "script": "%post"},
               {"event": "rpm", "step": "script_done", "nevra": "foo-0:1.2-1.noarch", "script": "%post", "code": 1,
                "output": "updating the cache\n"}]:
            client.event.emit(ev)
        await pilot.pause()
        assert dialog.lines[-3].endswith("  Running scriptlet %post of foo-0:1.2-1.noarch")
        assert dialog.lines[-2].endswith("      updating the cache")
        assert dialog.lines[-1].endswith("  WARNING: Scriptlet %post of foo-0:1.2-1.noarch failed; rpm went on with "
                                         "the transaction")
        assert "updating the cache" in shown(dialog)  # in the log under the bars
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LOG_COLLAPSE, front="tui")
def test_the_log_collapses_is_remembered_and_expands_for_an_error(monkeypatch):
    from kram.app.progress import LOG_SHOWN_KEY
    from kram.tui.widgets import Disclosure

    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        details = dialog.query_one("#details", Disclosure)
        await pilot.pause(0.1)
        assert details.value and log_of(dialog).display and log_of(dialog).has_focus
        assert details.render().plain == "- Details"
        dialog.action_details()  # d
        await pilot.pause(0.1)
        assert not log_of(dialog).display and details.has_focus and details.render().plain == "+ Details"
        assert settings.get(LOG_SHOWN_KEY, True) is False
        assert "d details" in Text.from_markup(str(dialog.query_one("#progress-box").border_subtitle)).plain
        details.action_toggle()  # Enter on it
        await pilot.pause(0.1)
        assert log_of(dialog).display and settings.get(LOG_SHOWN_KEY, False) is True
        details.action_toggle()
        client.event.emit({"event": "done", "ok": True})
        await pilot.pause()
        dialog.close()
        await until(pilot, lambda: len(app.screen_stack) == 1)
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        await pilot.pause(0.1)
        assert not dialog.query_one("#details", Disclosure).value and not log_of(dialog).display  # remembered
        client.event.emit({"event": "done", "ok": False, "stage": "exception", "error": "boom"})
        await pilot.pause(0.1)
        assert log_of(dialog).display and dialog.query_one("#details", Disclosure).value  # the error is not hidden
        assert settings.get(LOG_SHOWN_KEY, True) is False  # and the user's choice stays
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_AUTO_CLOSE, front="tui")
def test_close_when_finished_successfully_is_remembered(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, False)
        dialog, client, finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        box = dialog.query_one(CheckBox)
        assert not box.value
        box.action_toggle()  # space
        await pilot.pause()
        assert box.value and settings.get(AUTO_CLOSE_KEY, False) is True  # saved on change
        client.event.emit({"event": "done", "ok": True})
        await until(pilot, lambda: finished)
        assert finished[0][0] is True and len(app.screen_stack) == 1
        dialog, client, finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        assert dialog.query_one(CheckBox).value  # the next one starts ticked
        # under the whole log it closes once the log is closed (a screen under another cannot be dismissed)
        dialog.action_log()
        await pilot.pause()
        client.event.emit({"event": "done", "ok": True})
        await pilot.pause()
        assert isinstance(app.screen, LogDialog) and not finished
        app.screen.action_close()
        await until(pilot, lambda: finished)
        assert len(app.screen_stack) == 1
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_REPO_WARNING, front="tui")
def test_skipped_repositories_are_a_warning_that_stays_on_screen(monkeypatch):
    from textual.widgets import Static

    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, True)
        dialog, client, finished = await show(app, pilot, {"op": "refresh"}, "Refreshing metadata")
        client.event.emit({"event": "done", "ok": True,
                           "failed_repos": [{"id": "fedora", "name": "Fedora 44", "error": "Usable URL not found"}]})
        await pilot.pause(0.1)
        assert app.screen is dialog and not finished and log_of(dialog).display  # it stays, Details open
        stage = dialog.query_one("#stage", Static).render()
        assert stage.plain == "Done with errors. Could not refresh 1 repository: Fedora 44"
        style = stage.spans[-1].style  # Textual 8 has its own Style, with `foreground`
        assert (getattr(style, "foreground", None) or style.color) is not None  # the error colour, as the sources' warnings
        dialog.close()
        await until(pilot, lambda: finished)
        assert finished[0][0] is True
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_SCRIPTLET_STEPS, front="tui")
def test_the_installation_bar_counts_scriptlets_and_is_full_only_at_the_end(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, False)
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        for ev in [{"event": "resolved", "items": [{"action": "Install", "nevra": "a-1-1.noarch"}]},
               {"event": "rpm", "step": "prepare", "scripts": 2},
               {"event": "rpm", "step": "install", "nevra": "a-1-1.noarch", "done": 0},
               {"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%post", "code": 0},
               {"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%posttrans", "code": 0}]:
            client.event.emit(ev)
        await pilot.pause()
        assert dialog.bar[1] == "Installation: package 1 of 1, scriptlet 2 of 2"
        assert (bar(dialog).progress, bar(dialog).total) == (666, 1000)  # triggers may still follow
        client.event.emit({"event": "done", "ok": True})
        await pilot.pause()
        assert (bar(dialog).progress, bar(dialog).total) == (1000, 1000)
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_PRELOAD, front="tui")
def test_the_dialog_says_the_run_is_over_while_it_is_still_open(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, False)
        client, ended, finished = fake_client(), [], []
        dialog = ProgressDialog(client, {"op": "transaction"}, "Applying changes",
                                lambda ok, result: finished.append(ok), app.ui, ended=ended.append)
        assert dialog.start()
        dialog.show()
        await pilot.pause()
        client.event.emit({"event": "done", "ok": True})
        await pilot.pause()
        assert ended == [True] and not finished and app.screen is dialog  # the outcome stays on screen
        dialog.close()
        await until(pilot, lambda: finished)
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_KEY_QUESTION, front="tui")
def test_the_key_question_is_asked_over_the_dialog(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        client.event.emit({"event": "question", "id": 4, "kind": "gpg_key", "key_id": "ABCD", "user_ids": ["Fedora"],
                           "fingerprint": "F1", "url": "file:///key", "timestamp": 0})
        await pilot.pause()
        question = app.screen
        assert isinstance(question, QuestionDialog) and question.question.title == "Import key"
        assert "Fingerprint: F1" in question.question.text and app.screen_stack[-2] is dialog
        assert question.focused.render().plain == "< Yes >"
        question.focused.action_press()
        await until(pilot, lambda: client.answered)
        assert client.answered == [(4, True)] and app.screen is dialog
        assert dialog.lines[-1].endswith("Key ABCD: importing")
    run(monkeypatch, test)


def test_a_busy_helper_says_so(monkeypatch):
    async def test(app, pilot):
        done = []
        monkeypatch.setattr(app.main.browser, "helper", fake_client(accepted=False))
        app.main.run_helper({"op": "refresh"}, "Refreshing metadata", done.append)
        await pilot.pause()
        assert done == [None] and isinstance(app.screen, QuestionDialog)
        assert app.screen.question.text == BUSY
    run(monkeypatch, test)


def test_quitting_is_refused_while_a_request_runs(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        app.main.browser.helper.busy = True  # what the real client says while the helper has the request
        app.request_quit()
        await pilot.pause()
        assert app.is_running and app.screen is dialog
        assert "Another operation is still running" in app.top_line.render().plain
        app.main.browser.helper.busy = False
    run(monkeypatch, test)


@pytest.mark.feature(Feature.START_EXIT_STATUS, front="tui")
def test_the_exit_status_is_the_last_change_s(monkeypatch):
    async def test(app, pilot):
        settings.set(AUTO_CLOSE_KEY, False)

        async def ran(event: dict, op: str = "transaction") -> int:
            client = fake_client()
            client.busy = False
            monkeypatch.setattr(app.main.browser, "helper", client)
            done = []
            app.main.run_helper({"op": op}, "Applying changes", done.append)
            await pilot.pause()
            client.event.emit({"event": "done", **event})
            await pilot.pause()
            app.screen.close()
            await until(pilot, lambda: done)
            return app.exit_status()
        failed = {"ok": False, "stage": "run", "error": "boom"}
        assert app.exit_status() == 0
        assert await ran(failed, "refresh") == 0  # not a change
        assert await ran({"ok": False, "stage": "cancelled"}) == 0
        assert await ran(failed) == 1
        assert await ran({"ok": False, "stage": "cancelled"}) == 1  # the one before still failed
        assert await ran({"ok": True}) == 0
    run(monkeypatch, test)


# ---------------------------------------------------------------- the window's requests

FAKE_HELPER = r'''
import json, sys
for line in sys.stdin:
    req = json.loads(line)
    if req["op"] == "quit":
        break
    with open(sys.argv[1], "a") as f:
        f.write(req["op"] + "\n")
    print(json.dumps({"event": "log", "text": "Refreshing repository metadata…", "key": "refreshing"}), flush=True)
    print(json.dumps({"event": "done", "ok": True}), flush=True)
'''


@pytest.fixture
def helper(tmp_path, monkeypatch):
    """The window's own client (kram.tui.root) over a fake helper that notes the requests it got."""
    script, seen = tmp_path / "helper.py", tmp_path / "requests"
    script.write_text(FAKE_HELPER)
    monkeypatch.setenv("KRAM_HELPER_NO_PKEXEC", "1")
    monkeypatch.setattr(root.TuiHelperClient, "_command", lambda self: [sys.executable, "-I", str(script), str(seen)])
    monkeypatch.setattr(window_module, "is_root", lambda: False)
    return lambda: seen.read_text().split() if seen.exists() else []


def counting(loads: list):
    snap = snapshot()

    def load(*_a, **_k):
        loads.append(1)
        return snap
    return load


async def finish(app, pilot) -> ProgressDialog:
    await until(pilot, lambda: isinstance(app.screen, ProgressDialog) and app.screen.finished is not None)
    dialog = app.screen
    dialog.close()  # Enter
    await until(pilot, lambda: len(app.screen_stack) == 1)
    return dialog


def test_f5_refreshes_the_metadata_then_reloads(monkeypatch, helper):
    loads = []

    async def test(app, pilot):
        before = len(loads)
        assert app.main.action_enabled("reload")
        app.action_run("reload")  # F5
        dialog = await finish(app, pilot)
        assert dialog.title_text == "Refreshing metadata" and dialog.finished is True
        assert helper() == ["refresh"]
        await until(pilot, lambda: len(loads) > before and app.main.reload_enabled)
        app.main.browser.helper.stop()
    run(monkeypatch, test, load=counting(loads))


@pytest.mark.feature(Feature.LIST_VERSION_LOCK, front="tui")
def test_the_version_lock_runs_with_its_progress_then_reloads(monkeypatch, helper):
    loads = []

    async def test(app, pilot):
        app.main.list.select(0)  # pkg0000 is installed
        await pilot.pause()
        assert app.main.action_enabled("lock")
        before = len(loads)
        app.list_widget.action_run_either("lock", "unlock")  # =
        dialog = await finish(app, pilot)
        assert dialog.title_text == "Locking the version of 1 package"
        assert dialog.request == {"op": "versionlock", "action": "add", "names": ["pkg0000"]}
        assert helper() == ["versionlock"]
        await until(pilot, lambda: len(loads) > before)
        app.main.browser.helper.stop()
    run(monkeypatch, test, load=counting(loads))


DOWNLOADS = [
    {"event": "log", "text": "Loading repositories…"},
    {"event": "download", "id": 1, "name": "mc-1:4.8.33-3.fc44.x86_64", "total": 2000 * 1024, "done": 0},
    {"event": "download", "id": 2, "name": "gd-0:2.3.3-21.fc44.x86_64", "total": 1000, "done": 0},
    {"event": "download", "id": 1, "total": 2000 * 1024, "done": 1200 * 1024},
    {"event": "download", "id": 2, "total": 1000, "done": 100},
    {"event": "download", "id": 2, "end": True, "ok": True, "msg": ""},
]


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LIVE_ROWS, front="tui")
@pytest.mark.feature(Feature.DIALOG_PROGRESS_DOWNLOAD_RATE, front="tui")
def test_a_download_s_row_is_updated_in_place(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "transaction"})
        now = [10.0]
        dialog.progress._clock = lambda: now[0]
        for ev in DOWNLOADS:
            client.event.emit(ev)
        await pilot.pause()
        lines = shown(dialog).splitlines()
        assert lines[1].split()[1:] == [app.glyphs.yes, "gd-0:2.3.3-21.fc44.x86_64", "1000", "B"]
        assert lines[2].split()[2:] == ["mc-1:4.8.33-3.fc44.x86_64", "2.0", "MB", "60%"]
        mark = lines[2].split()[1]
        assert mark in app.glyphs.spinner
        await until(pilot, lambda: shown(dialog).splitlines()[2].split()[1] != mark)  # it turns
        now[0] += 2
        client.event.emit({"event": "download", "id": 1, "total": 2000 * 1024, "done": 1500 * 1024})
        await pilot.pause()
        assert "75%" in shown(dialog).splitlines()[2] and len(dialog.lines) == 3
        assert dialog.bar[1].endswith("750.5 kB/s, 1 s left")
        client.event.emit({"event": "done", "ok": False, "stage": "cancelled"})
        await pilot.pause()
        assert not log_of(dialog)._timer._active.is_set()  # nothing turns once it is over
    run(monkeypatch, test)


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LOG_WRAP, front="tui")
def test_a_long_line_is_wrapped_under_its_text(monkeypatch):
    async def test(app, pilot):
        dialog, client, _finished = await show(app, pilot, {"op": "refresh"})
        client.event.emit({"event": "log", "text": "word " * 40})
        client.event.emit({"event": "log", "text": "last"})
        await pilot.pause()
        log = log_of(dialog)
        lines = shown(dialog).splitlines()
        assert log.line_count > 3 and lines[0][11:].startswith("word") and lines[0][2] == ":"
        assert lines[1].startswith(" " * 11 + "word") and lines[log.line_count - 1].endswith("last")
        before = log.line_count
        await pilot.resize_terminal(60, 30)
        await pilot.pause(0.1)
        assert log.line_count > before and all(len(line) <= log.size.width for line in shown(dialog).splitlines())
        client.event.emit({"event": "log", "text": "a\x1b[31mb"})  # no commands to the terminal
        await pilot.pause()
        assert "\x1b" not in shown(dialog)
    run(monkeypatch, test)
