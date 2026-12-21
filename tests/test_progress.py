"""kram.app.progress without a toolkit: what the progress dialog shows for the helper's events."""
from datetime import datetime
from types import SimpleNamespace

from kram.app.ports import RecordingUi
from kram.app.progress import BUSY_BAR, Bar, Progress, Stage, can_cancel, shows_download, shows_rpm
from kram.core.mainloop import Signal


class View:
    def __init__(self):
        self.stages, self.download, self.rpm, self.log, self.done, self.cancel = [], [], [], [], [], []
        self.revealed = 0

    def show_stage(self, stage):
        self.stages.append(stage)

    def show_download(self, bar, label):
        self.download.append((bar, label))

    def show_rpm(self, bar, label):
        self.rpm.append((bar, label))

    def append_log(self, line):
        self.log.append(line)

    def reveal_log(self):
        self.revealed += 1

    def allow_cancel(self, on):
        self.cancel.append(on)

    def request_done(self, ok):
        self.done.append(ok)


def progress(answers=(), accepted=True, request=None):
    answered = []
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: accepted,
                             answer=lambda qid, yes: answered.append((qid, yes)), cancels=[])
    client.cancel = lambda: client.cancels.append(1)
    view, ui = View(), RecordingUi(list(answers))
    p = Progress(client, request or {"op": "transaction"}, view, ui, now=lambda: datetime(2026, 1, 1, 12, 0, 5))
    return p, client, view, ui, answered


def test_which_bars_a_request_has():
    assert shows_rpm({"op": "transaction"}) and not shows_rpm({"op": "refresh"})
    assert shows_download({"op": "refresh"}) and shows_download({"op": "clean_cache", "target": "dnf_metadata"})
    assert not shows_download({"op": "clean_cache", "target": "dnf_packages"})
    assert BUSY_BAR == Bar(0, 0)


def test_a_refused_request_connects_nothing():
    p, client, view, _ui, _answered = progress(accepted=False)
    assert not p.start()
    client.event.emit({"event": "done", "ok": True})
    assert view.done == []


def test_the_key_question_is_asked_and_answered():
    p, client, view, ui, answered = progress(answers=["yes"])
    p.start()
    client.event.emit({"event": "question", "id": 4, "kind": "gpg_key", "key_id": "ABCD", "user_ids": ["Fedora"],
                       "fingerprint": "F1", "url": "file:///key"})
    client.event.emit({"event": "question", "id": 5, "kind": "other"})
    assert answered == [(4, True), (5, False)] and "Fingerprint: F1" in ui.calls[0][1].text
    assert view.log == ["12:00:05  Key ABCD: importing"]


def test_success_fills_the_bars_and_a_failure_says_why():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "done", "ok": True, "download_only": True})
    assert view.stages[-1] == Stage("Done.", "done", "Packages downloaded.") and view.done == [True]
    assert view.download[-1] == (Bar(1, 1), None) and view.rpm[-1] == (Bar(1, 1), None) and p.ok and not p.running
    p.stop()
    p, client, view, _ui, _answered = progress()
    p.start()
    client.failed.emit("helper died\nmore")
    assert view.stages[-1] == Stage("Error:", "error", "helper died") and view.done == [False]
    assert view.log[-1] == "12:00:05  ERROR: helper died\nmore" and view.download[-1] == (Bar(0, 1), None)


def test_only_apply_changes_can_be_cancelled():
    assert can_cancel({"op": "transaction"}) and can_cancel({"op": "local_install"})
    assert not can_cancel({"op": "refresh"}) and not can_cancel({"op": "clean_cache", "target": "dnf_metadata"})
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    assert not p.cancellable
    p.cancel()
    assert client.cancels == [] and view.cancel == []


def test_a_cancel_while_downloading_says_nothing_changed():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "download", "id": 1, "name": "a", "done": 50, "total": 100})
    assert p.cancellable
    p.cancel()
    assert client.cancels == [1] and view.cancel == [False] and not p.cancellable and p.cancelling
    assert view.stages[-1] == Stage("Cancelling…") and view.log[-1] == "12:00:05  Cancelling…"
    p.cancel()  # a second click does nothing
    assert client.cancels == [1]
    # the stage stays "Cancelling…" while the helper loads and resolves; the aborted downloads are no errors
    client.event.emit({"event": "resolved", "items": [{"action": "Install", "nevra": "a-1-1.noarch"}]})
    client.event.emit({"event": "download", "id": 1, "end": True, "ok": False, "cancelled": True, "msg": ""})
    assert view.stages[-1] == Stage("Cancelling…") and not any("Download failed" in line for line in view.log)
    client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "cancelled", "params": {},
                       "error": "Cancelled. Nothing was changed."})
    assert view.stages[-1] == Stage("Cancelled.", "done", "Nothing was changed.")
    assert view.log[-1] == "12:00:05  Cancelled. Nothing was changed."
    assert view.done == [False] and not p.ok and not p.running and view.download[-1] == (Bar(0, 1), None)
    assert view.cancel == [False]


def test_cancel_is_off_once_rpm_starts_and_a_crossing_cancel_is_too_late():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "rpm", "step": "prepare"})
    assert view.cancel == [False] and not p.cancellable
    p.cancel()
    assert client.cancels == []

    p, client, view, _ui, _answered = progress()
    p.start()
    p.cancel()  # sent while the helper already went on to rpm
    client.event.emit({"event": "rpm", "step": "prepare"})
    assert view.log[-1] == "12:00:05  Too late to cancel: the installation has already started."
    assert view.stages[-1] == Stage("Preparing the rpm transaction…")
    client.event.emit({"event": "done", "ok": True})
    assert view.stages[-1] == Stage("Done.", "done", "") and view.done == [True]


def test_the_end_of_a_request_turns_cancel_off():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.failed.emit("helper died")
    assert view.cancel == [False] and not p.cancellable


def test_each_scriptlet_is_a_line_of_the_log_with_what_it_printed():
    p, client, view, _ui, _answered = progress()
    p.start()
    nevra = "foo-0:1.2-1.noarch"
    client.event.emit({"event": "rpm", "step": "script", "nevra": nevra, "script": "%post"})
    assert view.stages[-1] == Stage("Running scriptlet %post of foo-0:1.2-1.noarch")
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": nevra, "script": "%post", "code": 0,
                       "output": "post to stdout\n\npost to stderr  \n"})
    assert view.log == ["12:00:05  Running scriptlet %post of foo-0:1.2-1.noarch",
                        "12:00:05      post to stdout", "12:00:05      post to stderr"]
    # rpm went on after it (code 1): a warning
    client.event.emit({"event": "rpm", "step": "script", "nevra": nevra, "script": "%triggerin"})
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": nevra, "script": "%triggerin", "code": 1,
                       "output": ""})
    assert view.log[-1] == ("12:00:05  WARNING: Scriptlet %triggerin of foo-0:1.2-1.noarch failed; rpm went on "
                            "with the transaction")
    # a critical failure: the helper's error follows its output
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": nevra, "script": "%preun", "code": 2,
                       "output": "preun failing\n"})
    client.event.emit({"event": "log", "key": "script_error", "params": {"script": "%preun", "nevra": nevra},
                       "text": "Scriptlet %preun of foo-0:1.2-1.noarch failed"})
    assert view.log[-2:] == ["12:00:05      preun failing",
                             "12:00:05  ERROR: Scriptlet %preun of foo-0:1.2-1.noarch failed"]


def test_a_warning_or_an_error_expands_the_log_and_nothing_else_does():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "rpm", "step": "script", "nevra": "a-0:1-1.noarch", "script": "%post"})
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%post", "code": 0,
                       "output": "fine\n"})
    assert view.revealed == 0
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%post", "code": 1,
                       "output": ""})
    assert view.revealed == 1  # WARNING
    client.event.emit({"event": "log", "key": "script_error", "params": {"script": "%preun", "nevra": "a"},
                       "text": "Scriptlet %preun of a failed"})
    assert view.revealed == 2  # ERROR
    client.event.emit({"event": "done", "ok": False, "stage": "run", "error": "Rpm transaction failed."})
    assert view.revealed == 3
    p.stop()
    for done in ({"event": "done", "ok": True},
                 {"event": "done", "ok": False, "stage": "cancelled", "key": "cancelled", "params": {},
                  "error": "Cancelled. Nothing was changed."}):
        p, client, view, _ui, _answered = progress()
        p.start()
        client.event.emit(done)
        assert view.revealed == 0  # a success, and a cancel the user chose, leave it as it is
        p.stop()
    p, client, view, _ui, _answered = progress()
    p.start()
    client.failed.emit("helper died")
    assert view.revealed == 1


def test_ended_comes_once_before_the_view_hears_the_request_is_over():
    order = []
    p, client, view, _ui, _answered = progress()
    p._ended = lambda ok: order.append(("ended", ok))
    view.request_done = lambda ok: order.append(("done", ok))
    p.start()
    client.event.emit({"event": "done", "ok": False, "stage": "exception", "error": "boom"})
    p.on_failed("pkexec died")  # a second end: no second ended
    assert order == [("ended", False), ("done", False), ("done", False)]


def test_ended_waits_for_the_update_sources_and_says_how_the_helper_went():
    started, ended = [], []
    job = SimpleNamespace(command="update", ok=False, started_text=lambda: "Updating Fake…",
                          summary=lambda: "Fake: 1 failed", names=["a"])
    sources = SimpleNamespace(jobs=[job], start=started.append)
    view = View()
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: True)
    p = Progress(client, {"op": "transaction"}, view, RecordingUi([]), sources=sources, ended=ended.append)
    p.start()
    client.event.emit({"event": "done", "ok": True})
    assert started == [p] and ended == [] and view.done == []  # the sources run now, in the same dialog
    p.sources_done(cancelled=False)
    assert ended == [True] and view.done == [False]  # the packages went in; a source failed


def test_skipped_repositories_end_as_a_warning_that_names_them():
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    client.event.emit({"event": "download", "id": 1, "name": "Fedora 44", "total": 0, "done": 0})
    client.event.emit({"event": "download", "id": 1, "end": True, "ok": False, "msg": "Usable URL not found"})
    client.event.emit({"event": "done", "ok": True, "all_failed": False,
                       "failed_repos": [{"id": "fedora", "name": "Fedora 44", "error": "Usable URL not found"}]})
    assert view.log[1].endswith("  Download failed: Fedora 44: Usable URL not found")  # which one failed
    assert view.stages[-1] == Stage("Done with errors.", "warning", "Could not refresh 1 repository: Fedora 44")
    assert view.log[-1].endswith("  Done with errors. Repositories skipped, their metadata could not be downloaded: "
                                 "Fedora 44")
    # it went through, but the dialog stays for the user to read it: Close when finished successfully waits
    assert p.ok and view.revealed == 1 and view.done == [False]


def test_the_warning_names_a_few_repositories_and_blames_the_network_when_all_failed():
    failed = [{"id": f"r{i}", "name": f"Repo {i}", "error": "x"} for i in range(5)]
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    client.event.emit({"event": "done", "ok": True, "failed_repos": failed})
    assert view.stages[-1].detail == "Could not refresh 5 repositories: Repo 0, Repo 1, Repo 2…"
    assert view.log[-1].endswith("Repo 0, Repo 1, Repo 2, Repo 3, Repo 4")  # the log has them all
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    client.event.emit({"event": "done", "ok": True, "failed_repos": failed, "all_failed": True})
    assert view.stages[-1] == Stage("Done with errors.", "warning",
                                    "No repository could be refreshed: check the network connection.")
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    client.event.emit({"event": "done", "ok": True, "failed_repos": []})
    assert view.stages[-1] == Stage("Done.", "done") and view.done == [True] and not view.revealed


SCRIPTLET_RUN = [  # two packages, as libdnf5 5.4 reports them (probed in the test container)
    {"event": "resolved", "items": [{"action": "Install", "nevra": "beta-1-1.noarch"},
                                    {"action": "Install", "nevra": "alpha-1-1.noarch"}]},
    {"event": "rpm", "step": "prepare", "scripts": 4},
    {"event": "rpm", "step": "prepare", "total": 2},  # rpm's own transaction_start
    {"event": "rpm", "step": "install", "nevra": "beta-1-1.noarch", "done": 0},
    {"event": "rpm", "step": "script_done", "nevra": "beta-0:1-1.noarch", "script": "%post", "code": 0},
    {"event": "rpm", "step": "install", "nevra": "alpha-1-1.noarch", "done": 0},
    {"event": "rpm", "step": "script_done", "nevra": "alpha-0:1-1.noarch", "script": "%post", "code": 0},
    {"event": "rpm", "step": "script_done", "nevra": "beta-0:1-1.noarch", "script": "%posttrans", "code": 0},
    {"event": "rpm", "step": "script_done", "nevra": "alpha-0:1-1.noarch", "script": "%posttrans", "code": 0},
    {"event": "rpm", "step": "script_done", "nevra": "beta-0:1-1.noarch", "script": "%transfiletriggerin",
     "code": 0},
]


def test_the_package_s_scriptlets_are_steps_and_the_bar_is_full_only_at_the_end():
    p, client, view, _ui, _answered = progress()
    p.start()
    for ev in SCRIPTLET_RUN:
        client.event.emit(ev)
    assert view.rpm == [
        (Bar(1, 6), "Package 1 of 2, scriptlet 0 of 4"),
        (Bar(2, 6), "Package 1 of 2, scriptlet 1 of 4"),
        (Bar(3, 6), "Package 2 of 2, scriptlet 1 of 4"),
        (Bar(4, 6), "Package 2 of 2, scriptlet 2 of 4"),
        (Bar(5, 6), "Package 2 of 2, scriptlet 3 of 4"),
        (Bar(5, 6), "Package 2 of 2, scriptlet 4 of 4"),  # all counted, and still short of full: triggers may follow
    ]  # the trigger that followed is not in the count: no step
    client.event.emit({"event": "done", "ok": True})
    assert view.rpm[-1] == (Bar(6, 6), "Package 2 of 2, scriptlet 4 of 4")


def test_without_scriptlets_the_bar_counts_packages_and_waits_for_the_end():
    p, client, view, _ui, _answered = progress()
    p.start()
    for ev in [SCRIPTLET_RUN[0], {"event": "rpm", "step": "prepare", "scripts": 0}, SCRIPTLET_RUN[3],
               SCRIPTLET_RUN[5]]:
        client.event.emit(ev)
    assert view.rpm == [(Bar(1, 2), "Package 1 of 2"), (Bar(1, 2), "Package 2 of 2")]
    client.event.emit({"event": "done", "ok": True})
    assert view.rpm[-1] == (Bar(2, 2), "Package 2 of 2")
