"""kram.app.progress without a toolkit: what the progress dialog shows for the helper's events."""
from datetime import datetime
from types import SimpleNamespace

from kram.app.ports import RecordingUi
from kram.app.progress import BUSY_BAR, Bar, Progress, Stage, can_cancel, shows_download, shows_rpm, time_left
from kram.app.progress_log import LogRow, ProgressLog
from kram.core.mainloop import Signal


class View:
    def __init__(self):
        self.stages, self.bars, self.rows, self.done, self.cancel = [], [], [], [], []
        self.revealed = 0

    def show_stage(self, stage):
        self.stages.append(stage)

    def show_progress(self, bar, label):
        self.bars.append((bar, label))

    def splice_log(self, at, removed, rows):
        self.rows[at:at + removed] = rows

    @property
    def log(self):
        return [r.plain() for r in self.rows]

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


def test_which_requests_download_and_run_rpm():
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


def test_success_fills_the_bar_and_a_failure_says_why():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "done", "ok": True, "download_only": True})
    assert view.stages[-1] == Stage("Done.", "done", "Packages downloaded.") and view.done == [True]
    assert view.bars[-1] == (Bar(1, 1), None) and p.ok and not p.running
    p.stop()
    p, client, view, _ui, _answered = progress()
    p.start()
    client.failed.emit("helper died\nmore")
    assert view.stages[-1] == Stage("Error:", "error", "helper died") and view.done == [False]
    assert view.log[-2:] == ["12:00:05  ERROR: helper died", "          more"] and view.bars[-1] == (Bar(0, 1), None)


def test_apply_changes_and_reload_can_be_cancelled():
    assert can_cancel({"op": "transaction"}) and can_cancel({"op": "local_install"})
    assert can_cancel({"op": "refresh"}) and can_cancel({"op": "refresh", "repos": ["fedora"]})
    assert not can_cancel({"op": "clean_cache", "target": "dnf_metadata"}) and not can_cancel({"op": "copr"})
    p, client, view, _ui, _answered = progress(request={"op": "clean_cache", "target": "dnf_metadata"})
    p.start()
    assert not p.cancellable and not p.shows_cancel
    p.cancel()
    assert client.cancels == [] and view.cancel == []


def _check_job(ran):
    return SimpleNamespace(command="check", ok=True, started_text=lambda: "Checking Fake…",
                           summary=lambda: "Fake: checked", names=[], run=ran)


def test_a_cancelled_reload_says_so_and_skips_the_checks_of_the_sources():
    started, ended = [], []
    sources = SimpleNamespace(jobs=[_check_job(started)], start=started.append, cancel=lambda: started.append("x"))
    view = View()
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: True, cancels=[])
    client.cancel = lambda: client.cancels.append(1)
    p = Progress(client, {"op": "refresh"}, view, RecordingUi([]), now=lambda: datetime(2026, 1, 1, 12, 0, 5),
                 sources=sources, ended=ended.append)
    assert p.shows_cancel and p.cancellable  # usable from the start, while the metadata downloads
    p.start()
    client.event.emit({"event": "log", "key": "refreshing", "text": "Refreshing repository metadata…"})
    client.event.emit({"event": "download", "id": 1, "name": "Fedora 44", "total": 0, "done": 0})
    p.cancel()
    assert client.cancels == [1] and view.cancel == [False] and view.stages[-1] == Stage("Cancelling…")
    # the aborted download is no failed repository
    client.event.emit({"event": "download", "id": 1, "end": True, "ok": False, "cancelled": True, "msg": ""})
    client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "refresh_cancelled", "params": {},
                       "error": "Cancelled. Repositories that were not refreshed keep the metadata they had."})
    assert view.stages[-1] == Stage("Cancelled.", "done",
                                    "Repositories that were not refreshed keep the metadata they had.")
    assert view.log[-2:] == ["12:00:05  Cancelled. Repositories that were not refreshed keep the metadata they had.",
                             "12:00:05  The other update sources were not checked."]
    assert not any("Download failed" in line or "Done" in line for line in view.log)
    assert started == [] and not p.sources_ok  # the checks do not start
    assert ended == [False] and view.done == [False] and not p.ok and not p.running and not p.cancellable
    assert view.revealed == 0 and p.warning is None  # no error, no warning: the user stopped it


def test_a_cancel_while_downloading_says_nothing_changed():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "download", "id": 1, "name": "a", "done": 50, "total": 100})
    assert p.cancellable
    p.cancel()
    assert client.cancels == [1] and view.cancel == [False] and not p.cancellable and p.cancelling
    assert view.stages[-1] == Stage("Cancelling…") and view.log == ["12:00:05  Cancelling…", "12:00:05  a"]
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
    assert view.done == [False] and not p.ok and not p.running and view.bars[-1] == (Bar(0, 1), None)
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
                        "          post to stdout", "          post to stderr"]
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
    assert view.log[-2:] == ["          preun failing",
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
    assert view.log[0].endswith("  Download failed: Fedora 44: Usable URL not found")  # which one failed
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
    assert view.bars == [  # nothing was downloaded: the installation has the whole bar
        (Bar(0, 1000), "Installation"),
        (Bar(0, 1000), "Installation"),
        (Bar(166, 1000), "Installation: package 1 of 2, scriptlet 0 of 4"),
        (Bar(333, 1000), "Installation: package 1 of 2, scriptlet 1 of 4"),
        (Bar(500, 1000), "Installation: package 2 of 2, scriptlet 1 of 4"),
        (Bar(666, 1000), "Installation: package 2 of 2, scriptlet 2 of 4"),
        (Bar(833, 1000), "Installation: package 2 of 2, scriptlet 3 of 4"),
        # all counted, and still short of full: triggers may follow
        (Bar(833, 1000), "Installation: package 2 of 2, scriptlet 4 of 4"),
    ]  # the trigger that followed is not in the count: no step
    client.event.emit({"event": "done", "ok": True})
    assert view.bars[-1] == (Bar(1000, 1000), "Installation: package 2 of 2, scriptlet 4 of 4")


def test_without_scriptlets_the_bar_counts_packages_and_waits_for_the_end():
    p, client, view, _ui, _answered = progress()
    p.start()
    for ev in [SCRIPTLET_RUN[0], {"event": "rpm", "step": "prepare", "scripts": 0}, SCRIPTLET_RUN[3],
               SCRIPTLET_RUN[5]]:
        client.event.emit(ev)
    assert view.bars[1:] == [(Bar(500, 1000), "Installation: package 1 of 2"),
                             (Bar(500, 1000), "Installation: package 2 of 2")]
    client.event.emit({"event": "done", "ok": True})
    assert view.bars[-1] == (Bar(1000, 1000), "Installation: package 2 of 2")


def test_the_download_is_the_first_half_of_the_bar_and_it_never_goes_back():
    p, client, view, _ui, _answered = progress()
    p.start()
    download(client, 9, name="Fedora 44", total=-1, done=0)  # the metadata: the bar has not begun
    download(client, 9, total=4000, done=1000)
    assert view.bars[-1] == (BUSY_BAR, "Download: 1000 B of 3.9 kB")
    download(client, 9, end=True, ok=True, msg="")
    client.event.emit(SCRIPTLET_RUN[0])
    download(client, 1, name="beta", total=600, done=0)
    download(client, 2, name="alpha", total=400, done=0)
    assert view.bars[-1] == (Bar(0, 1000), "Download: 0 B of 1000 B")  # the packages alone
    download(client, 1, total=600, done=500)
    assert view.bars[-1] == (Bar(250, 1000), "Download: 500 B of 1000 B")
    download(client, 1, total=600, done=100)  # started again on another mirror
    assert view.bars[-1] == (Bar(250, 1000), "Download: 100 B of 1000 B")
    download(client, 1, end=True, ok=True, msg="")
    download(client, 2, end=True, ok=True, msg="")
    assert view.bars[-1] == (Bar(500, 1000), "Download: 1000 B of 1000 B")
    client.event.emit({"event": "rpm", "step": "prepare", "scripts": 0})
    assert view.bars[-1] == (Bar(500, 1000), "Installation")
    client.event.emit(SCRIPTLET_RUN[3])
    assert view.bars[-1] == (Bar(750, 1000), "Installation: package 1 of 2")
    client.event.emit({"event": "done", "ok": True})
    assert view.bars[-1] == (Bar(1000, 1000), "Installation: package 2 of 2")
    shares = [b.value for b, _label in view.bars if b.maximum]
    assert shares == sorted(shares)


def test_packages_that_are_all_there_leave_the_whole_bar_to_the_installation():
    p, client, view, _ui, _answered = progress()
    p.start()
    download(client, 9, name="Fedora 44", total=-1, done=0)
    download(client, 9, total=4000, done=4000)
    download(client, 9, end=True, ok=True, msg="")
    client.event.emit(SCRIPTLET_RUN[0])
    for i in (1, 2):
        download(client, i, name=f"p{i}", total=1000, done=0)
    for i in (1, 2):
        download(client, i, end=True, ok=True, msg="Already downloaded", cached=True)
    client.event.emit({"event": "rpm", "step": "prepare", "scripts": 0})
    assert view.bars[-1] == (Bar(0, 1000), "Installation")
    client.event.emit(SCRIPTLET_RUN[3])
    assert view.bars[-1] == (Bar(500, 1000), "Installation: package 1 of 2")


def test_a_download_alone_has_the_whole_bar_and_removals_are_called_that():
    p, client, view, _ui, _answered = progress(request={"op": "transaction", "download_only": True})
    p.start()
    download(client, 1, name="a", total=1000, done=0)
    download(client, 1, total=1000, done=500)
    assert view.bars[-1] == (Bar(500, 1000), "Download: 500 B of 1000 B")
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "resolved", "items": [{"action": "Remove", "nevra": "a-1"},
                                                      {"action": "Remove", "nevra": "bb-1"}]})
    assert [r.text for r in view.rows] == ["remove  a-1", "remove  bb-1"]
    client.event.emit({"event": "rpm", "step": "prepare", "scripts": 1})
    assert view.bars[-1] == (Bar(0, 1000), "Removal")
    client.event.emit({"event": "rpm", "step": "remove", "nevra": "a-1", "done": 0, "total": 9})
    assert view.bars[-1] == (Bar(333, 1000), "Removal: package 1 of 2, scriptlet 0 of 1")


def test_each_source_has_the_bar_for_itself():
    def job(name, names):
        return SimpleNamespace(source_id=name, command="apply", name=name, names=names, ok=True, outcome=None,
                               item_name=lambda i: i, item_text=lambda n: f"Updated {n}",
                               started_text=lambda: f"Updating {name}…", summary=lambda: name,
                               stage_text=lambda stage, n: f"{stage} {n}",
                               position_text=lambda index, count: f"{name}: update {index} of {count}")
    jobs = [job("Flatpak", ["a", "b"]), job("AppImage", ["c"])]
    view = View()
    p = Progress(None, None, view, RecordingUi([]), sources=SimpleNamespace(jobs=jobs, start=lambda _l: None))
    p.start()
    p.source_started(jobs[0], 0)
    assert view.bars[-1] == (BUSY_BAR, "Flatpak: update 1 of 2")
    p.source_event(jobs[0], {"type": "progress", "id": "a", "stage": "download", "done": 500, "total": 1000})
    assert view.bars[-1] == (Bar(125, 1000), "Flatpak: update 1 of 2, 500 B of 1000 B")
    p.source_event(jobs[0], {"type": "progress", "id": "a", "stage": "install"})
    assert view.bars[-1] == (Bar(250, 1000), "Flatpak: update 1 of 2")
    p.source_event(jobs[0], {"type": "item", "id": "a", "ok": True})
    assert view.bars[-1] == (Bar(500, 1000), "Flatpak: update 2 of 2")
    p.source_event(jobs[0], {"type": "item", "id": "b", "ok": True})
    assert view.bars[-1][0] == Bar(1000, 1000)
    p.source_started(jobs[1], 1)
    p.source_event(jobs[1], {"type": "progress", "id": "c", "stage": "install"})  # nothing to tell how far
    assert view.bars[-1] == (BUSY_BAR, "AppImage: update 1 of 1")


# ---------------------------------------------------------------- the log's rows

class Rows:
    """A view that keeps the list a front end would, from the splices alone."""

    def __init__(self):
        self.rows, self.splices = [], []

    def splice_log(self, at, removed, rows):
        assert 0 <= at <= at + removed <= len(self.rows) and len(rows) - removed in (0, 1)
        self.splices.append((at, removed, len(rows)))
        self.rows[at:at + removed] = rows


def texts(view):
    return [(r.text, r.state) for r in view.rows]


def test_a_row_is_updated_in_place_and_what_runs_stays_at_the_end():
    view = Rows()
    log = ProgressLog(view)
    log.append(LogRow("start", "1"))
    log.put("a", LogRow("a", "2", "running", 1, 10))
    log.put("b", LogRow("b", "3", "running", 1, 10))
    log.append(LogRow("line", "4"))  # above what runs
    assert texts(view) == [("start", ""), ("line", ""), ("a", "running"), ("b", "running")]
    log.put("a", LogRow("a", "5", "running", 5, 10))
    assert view.rows[2].percent == 50 and view.rows[2].time == "2" and view.splices[-1] == (2, 1, 1)
    count = len(view.splices)
    log.put("a", LogRow("a", "6", "running", 5, 10))  # nothing new to draw
    assert len(view.splices) == count
    log.put("b", LogRow("b", "7", "done", total=10))  # over before the older one: it settles above it
    assert texts(view)[2:] == [("b", "done"), ("a", "running")] and log.running() == ["a"]
    log.put("b", LogRow("b", "8", "running"))  # and runs again
    assert texts(view)[2:] == [("a", "running"), ("b", "running")]
    log.settle("skipped")
    assert texts(view)[2:] == [("a", "skipped"), ("b", "skipped")] and log.running() == []
    log.append(LogRow("end"))
    assert view.rows[-1].text == "end" and view.rows == log.rows


def test_what_a_row_says_at_its_end():
    assert LogRow("a", state="running", done=512, total=1024).percent == 50
    assert LogRow("a", state="running", done=1023, total=1024).percent == 99  # 100 only once it is all there
    assert LogRow("a", state="running", done=2048).percent is None  # no size known: only how much came
    assert LogRow("a", state="running", done=2048).size == "2.0 kB" and LogRow("a", state="running").size == ""
    assert LogRow("a", state="done", total=1024).percent is None
    assert LogRow("a", state="running", done=1, total=4, amount=False).size == ""  # rpm's units are no bytes
    assert LogRow("goes on").plain() == "          goes on"


def download(client, i, **ev):
    client.event.emit({"event": "download", "id": i, **ev})


def test_a_download_has_a_row_from_its_first_byte_to_its_end():
    p, client, view, _ui, _answered = progress()
    p.start()
    for i, name in enumerate(("a-1", "b-1", "c-1"), start=1):  # libdnf5 announces them all at once
        download(client, i, name=name, total=1000, done=0)
    assert view.rows == []
    download(client, 2, total=1000, done=250)
    assert texts(view) == [("b-1", "running")] and view.rows[0].percent == 25
    download(client, 1, total=1000, done=100)
    download(client, 2, end=True, ok=True, msg="")
    assert texts(view) == [("b-1", "done"), ("a-1", "running")]
    assert view.rows[0].size == "1000 B"
    download(client, 1, end=True, ok=False, msg="timed out")
    assert texts(view)[1] == ("Download failed: a-1: timed out", "failed")


def test_packages_already_there_are_one_row_and_not_in_the_total():
    p, client, view, _ui, _answered = progress()
    p.start()
    for i in (1, 2, 3):
        download(client, i, name=f"p{i}", total=1000, done=0)
    download(client, 1, end=True, ok=True, msg="Already downloaded", cached=True)
    download(client, 2, end=True, ok=True, msg="Already downloaded", cached=True)
    assert texts(view) == [("2 packages already downloaded", "skipped")]
    assert view.bars[-1] == (Bar(0, 1000), "Download: 0 B of 1000 B")


def test_metadata_has_no_percentage_since_its_size_grows():
    p, client, view, _ui, _answered = progress(request={"op": "refresh"})
    p.start()
    download(client, 1, name="Fedora 44", total=-1, done=0)
    assert texts(view) == [("Fedora 44", "running")] and view.rows[0].percent is None
    download(client, 1, total=4000, done=1000)
    assert view.rows[0].percent is None and view.rows[0].size == "1000 B"
    download(client, 1, end=True, ok=True, msg="")
    assert texts(view) == [("Fedora 44", "done")] and view.rows[0].size == "3.9 kB"


def test_the_rate_and_the_time_left_come_once_they_can_be_told():
    p, client, view, _ui, _answered = progress()
    now = [100.0]
    p._clock = lambda: now[0]
    p.start()
    download(client, 1, name="a", total=100 * 1024, done=0)
    now[0] += 1
    download(client, 1, total=100 * 1024, done=10 * 1024)
    assert view.bars[-1][1] == "Download: 10.0 kB of 100.0 kB"  # too early
    now[0] += 1
    download(client, 1, total=100 * 1024, done=20 * 1024)
    assert view.bars[-1][1] == "Download: 20.0 kB of 100.0 kB, 10.0 kB/s, 8 s left"
    for _i in range(8):  # it stalls: only the last seconds count
        now[0] += 1
        download(client, 1, total=100 * 1024, done=20 * 1024)
    assert view.bars[-1][1] == "Download: 20.0 kB of 100.0 kB"
    assert [time_left(s) for s in (0.2, 59, 90, 3700)] == ["1 s left", "59 s left", "2 min left", "1 h 2 min left"]


def test_a_package_s_row_runs_until_rpm_goes_on():
    p, client, view, _ui, _answered = progress()
    p.start()
    client.event.emit({"event": "rpm", "step": "install", "nevra": "a-1", "done": 0, "total": 200})
    client.event.emit({"event": "rpm", "step": "install", "nevra": "a-1", "done": 100, "total": 200})
    assert texts(view) == [("Installing a-1", "running")] and view.rows[0].percent == 50
    client.event.emit({"event": "rpm", "step": "script", "nevra": "a-1", "script": "%post"})
    assert texts(view) == [("Installing a-1", "done"), ("Running scriptlet %post of a-1", "running")]
    client.event.emit({"event": "rpm", "step": "script_done", "nevra": "a-1", "script": "%post", "code": 1,
                       "output": "hello"})
    assert view.rows[1].state == "warning" and view.rows[2] == LogRow("hello", output=True)
    client.event.emit({"event": "rpm", "step": "remove", "nevra": "b-1", "done": 0, "total": 9})
    client.event.emit({"event": "done", "ok": True})
    assert ("Removing b-1", "done") in texts(view) and not p.log.running()


def test_nothing_is_left_running_when_the_helper_dies():
    p, client, view, _ui, _answered = progress()
    p.start()
    download(client, 1, name="a", total=1000, done=0)
    download(client, 1, total=1000, done=10)
    client.failed.emit("helper died")
    assert texts(view) == [("a", "skipped"), ("ERROR: helper died", "failed")]
