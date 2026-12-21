"""Applying the update sources' marked updates (kram.app.source_apply; UPDATE_SOURCES.md S8): the review's sections,
the run after dnf in the same progress, the summary, Cancel. The fake source of tests/data/sources really runs."""
import queue
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_progress import View

from kram.app.apply_review import ApplyReview, no_packages, source_sections
from kram.app.other_updates import OtherUpdates
from kram.app.ports import RecordingUi
from kram.app.progress import Bar, Progress, Stage
from kram.app.source_apply import SourceJob, SourceRun
from kram.core.mainloop import Signal
from kram.core.model import PreviewItem, TransactionPreview
from kram.sources.context import Network


@pytest.fixture(autouse=True)
def _kram_importable(monkeypatch):
    """The fake source's program imports Kram's SDK."""
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))


def fake_manifest(sources_dir):
    from kram.app.other_updates import installed
    return next(m for m in installed() if m.id == "fake")


def other_with_marks() -> OtherUpdates:
    other = OtherUpdates(lambda fn: fn(), installed_names=lambda: {"bash"})
    other.toggle("fake", "one")  # with the platform it requires
    return other


def synchronous(run: SourceRun) -> SourceRun:
    run._start = lambda body: body()
    return run


def helper_client():
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: True, cancels=[])
    client.cancel = lambda: client.cancels.append(1)
    return client


def make_progress(run: SourceRun, request: dict | None = None, client=None):
    view = View()
    p = Progress(client or helper_client(), request, view, RecordingUi([]), now=lambda: datetime(2026, 1, 1, 12, 0, 5),
                 sources=run)
    return p, view


def lines(view: View) -> list[str]:
    return [line.split("  ", 1)[1] for line in view.log]


def test_the_review_lists_the_sources_after_the_packages_and_applies_them_alone(source_checks):
    other = other_with_marks()
    jobs = other.apply_jobs()
    assert [(j.source_id, j.name, j.names) for j in jobs] == [("fake", "Fake", {"one": "One", "platform": "Platform"})]
    [section] = source_sections(jobs, other.versions(jobs))
    assert section.title == "Fake: to be updated (2)"
    assert [(r.name, r.version, r.repo) for r in section.rows] == [("One", "1.0 → 1.10", "Fake"),
                                                                   ("Platform", "1.9", "Fake")]
    calls = []
    view = SimpleNamespace(**{n: (lambda *a, n=n: calls.append((n, a))) for n in (
        "show_preview", "show_texts", "show_space", "show_command", "set_can_apply", "set_resolving")})
    review = ApplyReview(no_packages(), {}, "x86_64", view, sources=[section])
    review.start()
    assert ("set_can_apply", (True,)) in calls and ("show_command", ("",)) in calls
    assert ("show_texts", ([], "", "", "", "")) in calls  # no sizes, no "Nothing to do"
    assert calls[0][1][1] == [section] and review.result() == {}
    # with packages: theirs first; a transaction that turned out empty runs the sources alone
    item = PreviewItem("install", "fish", "x86_64", "3.7-1.fc44", "", "fedora", 10, 20, "user")
    calls.clear()
    review = ApplyReview(TransactionPreview([item], [], 10, 20), {"op": "transaction", "install": ["fish"]}, "x86_64",
                         view, sources=[section])
    review.start()
    assert [s.title for s in calls[0][1][1]] == ["To be installed (1)", "Fake: to be updated (2)"]
    assert review.result()["install"] == ["fish"]
    review = ApplyReview(TransactionPreview([], [], 0, 0), {"op": "transaction", "upgrade": ["fish"]}, "x86_64",
                         view, sources=[section])
    calls.clear()
    review.start()
    assert review.result() == {} and ("set_can_apply", (True,)) in calls
    assert next(a for n, a in calls if n == "show_texts")[3] == ""  # not "Nothing to do"


def test_the_sources_alone_run_in_the_progress_and_their_marks_go(source_checks):
    other = other_with_marks()
    checks = [s for o, s in source_checks if o is other]
    run = synchronous(other.apply_run(other.apply_jobs()))
    p, view = make_progress(run)
    assert p.shows_rpm and p.shows_bar and p.shows_cancel and p.cancellable
    assert p.start()
    assert lines(view)[:2] == ["Updating Fake…", "Updated One"] and "Updated Platform" in lines(view)
    assert lines(view)[-1] == "Fake: 2 updates applied"
    assert view.stages[-1] == Stage("Done.", "done", "Fake: 2 updates applied.") and view.done == [True]
    assert Stage("Fake: Downloading One") in view.stages and Stage("Fake: Installing Platform") in view.stages
    assert view.bars[-2] == (Bar(1000, 1000), "Fake: update 2 of 2") and p.ok and p.sources_ok and not run.running
    assert other.marked_count() == 0 and [s for o, s in source_checks if o is other] == checks + ["fake"]


def test_a_failed_update_is_said_and_keeps_its_mark(sources_dir):
    manifest = fake_manifest(sources_dir)
    run = synchronous(SourceRun([SourceJob("fake", "Fake", manifest, {"ok1": "Good", "fail": "Broken"})],
                                lambda fn: fn(), lambda: Network(True, False)))
    p, view = make_progress(run)
    p.start()
    assert "ERROR: Broken: No space left on device" in lines(view) and view.revealed
    assert view.stages[-1] == Stage("Error:", "error", "Fake: 1 update applied, 1 failed.") and view.done == [False]
    assert run.jobs[0].done_ids() == {"ok1"} and not p.sources_ok


def test_an_update_and_what_it_brings_along_have_live_rows(sources_dir, monkeypatch):
    monkeypatch.setenv("KRAM_FAKE_MODE", "rows")
    run = synchronous(SourceRun([SourceJob("fake", "Fake", fake_manifest(sources_dir), {"a": "One"})],
                                lambda fn: fn(), lambda: Network(True, False)))
    p, view = make_progress(run)
    seen = []
    splice = view.splice_log
    view.splice_log = lambda at, removed, rows: (splice(at, removed, rows), seen.extend(rows))[0]
    p.start()
    row = [(r.text, r.state, r.percent, r.size) for r in seen if "Platform" in r.text]
    assert row == [("Platform 2", "running", 0, "4.0 kB"), ("Platform 2", "running", 25, "4.0 kB"),
                   ("Installed Platform 2", "done", None, "4.0 kB")]
    assert [(r.text, r.state) for r in seen if "One" in r.text] == [
        ("One", "running"), ("Installing One", "running"), ("Updated One", "done")]
    assert Stage("Fake: Platform 2") in view.stages
    # one line for each of them, and what the source never said the end of is over with it
    assert lines(view) == ["Updating Fake…", "Installed Platform 2", "Updated One", "Locale 2",
                           "Fake: 1 update applied"] and not p.log.running()


def test_a_source_s_rows_are_closed_when_it_stops_and_broken_ones_are_dropped():
    job = SimpleNamespace(source_id="f", name="F", command="apply", names={"a": "One"}, outcome=None,
                          item_name=lambda i: "One", stage_text=lambda stage, name: f"{stage} {name}",
                          position_text=lambda index, count: "", summary=lambda: "F: cancelled",
                          started_text=lambda: "Updating F…")
    p, view = make_progress(SimpleNamespace(jobs=[job], start=lambda _l: None))
    p.start()
    p.source_event(job, {"type": "progress", "id": "a", "stage": "download", "done": 5, "total": 10})
    p.source_event(job, {"type": "row", "id": "r", "text": "Runtime\nof two lines", "state": "running"})
    for broken in ({"id": 1}, {"id": "x", "text": "x", "state": "odd"}, {"id": "x", "text": "", "state": "done"}):
        p.source_event(job, {"type": "row", **broken})
    assert [(r.text, r.state) for r in p.log.rows] == [("One", "running"), ("Runtime of two lines", "running")]
    job.outcome = SimpleNamespace(kind="cancelled", ok=False, cancelled=True, detail="", stderr="noise")
    p.source_ended(job)
    assert [r.state for r in p.log.rows] == ["", "skipped", "skipped"][-len(p.log.rows):] and not p.log.running()
    assert not view.revealed  # a cancel is no error: nothing of its stderr
    p.source_event(job, {"type": "row", "id": "w", "text": "No space", "state": "failed"})
    assert view.revealed


def test_the_sources_follow_dnf_and_are_skipped_after_a_failure(source_checks):
    other = other_with_marks()
    client = helper_client()
    run = synchronous(other.apply_run(other.apply_jobs()))
    p, view = make_progress(run, {"op": "transaction", "install": ["fish"]}, client)
    p.start()
    client.event.emit({"event": "done", "ok": True})
    assert "Done." in lines(view) and lines(view)[-1] == "Fake: 2 updates applied" and view.done == [True]
    assert view.cancel[-2:] == [True, False]  # Cancel works again for the sources, until they are over

    p.stop()
    other, client = other_with_marks(), helper_client()
    run = synchronous(other.apply_run(other.apply_jobs()))
    p, view = make_progress(run, {"op": "transaction", "install": ["fish"]}, client)
    p.start()
    client.event.emit({"event": "done", "ok": False, "error": "no"})
    assert lines(view)[-1] == ("The updates of other sources are not applied: the package changes did not go "
                               "through.")
    assert view.done == [False] and other.marked_count() == 2 and not run.running


def test_cancel_stops_the_running_source_and_skips_the_rest(source_checks, monkeypatch):
    monkeypatch.setenv("KRAM_FAKE_MODE", "slow")
    manifest = fake_manifest(source_checks)
    posted: queue.Queue = queue.Queue()
    jobs = [SourceJob("fake", "Fake", manifest, {"one": "One"}), SourceJob("fake", "Again", manifest, {"x": "X"})]
    run = SourceRun(jobs, posted.put, lambda: Network(True, False))
    p, view = make_progress(run)
    p.start()
    deadline = time.monotonic() + 20
    while not view.done and time.monotonic() < deadline:
        try:
            posted.get(timeout=0.1)()
        except queue.Empty:
            continue
        if any(line.startswith("step") for line in lines(view)) and not p.cancelling and p.cancellable:
            p.cancel()
    assert view.done == [False] and "Cancelling…" in lines(view)
    assert lines(view)[-2:] == ["Fake: cancelled", "Again: skipped"]
    assert not any(line.startswith("ERROR") for line in lines(view)) and not view.revealed  # the user's own wish
    assert view.stages[-1] == Stage("Cancelled.", "done", "Fake: cancelled; Again: skipped.")


# ---------------------------------------------------------------- cleanup (S9, D10)

class CleanupView:
    def __init__(self):
        self.sections, self.shown, self.clean = [], [], []

    def show_sources(self, sections):
        self.sections = list(sections)

    def show_source(self, section):
        self.shown.append((section.source_id, section.scanning, [i.id for i in section.items]))

    def set_source_clean(self, source_id, on, selected):
        self.clean.append((source_id, on, selected))


def test_items_of_a_scan_are_checked_by_safety():
    from kram.app.source_cleanup import items_of
    items = items_of({"items": [{"id": "a", "title": "A", "size": 10, "safety": "safe"},
                                {"id": "b", "title": "B", "detail": "~/.var/app/b", "safety": "review"},
                                {"id": "c", "title": "C", "safety": "info"}, {"id": "d", "safety": "odd"},
                                {"title": "no id"}, "garbage"]})
    assert [(i.id, i.title, i.checked, i.removable) for i in items] == [
        ("a", "A", True, True), ("b", "B", False, True), ("c", "C", False, False), ("d", "d", False, True)]
    assert items[0].size_text == "10 B" and items[1].size_text == ""


def test_a_source_is_scanned_on_open_and_cleans_what_is_checked(source_checks):
    from kram.app.source_cleanup import SourceCleanup
    other = OtherUpdates(lambda fn: fn())
    view, ui, ran = CleanupView(), RecordingUi(["remove"]), []
    cleanup = SourceCleanup(other, view, ui, lambda request, title, done, sources: ran.append((request, title,
                                                                                                 sources, done)))
    cleanup._start = lambda body, _source_id: body()
    cleanup.start()
    [section] = view.sections
    assert section.name == "Fake" and not section.scanning and view.shown[0] == ("fake", True, [])
    assert [i.id for i in section.items] == ["unused/runtime/org.example.Old/x86_64/1"]
    assert section.status == "1 item found, 1000 B." and section.selected == "1 checked, 1000 B" and section.can_clean
    item = section.items[0]
    cleanup.set_checked("fake", item.id, False)
    assert view.clean[-1] == ("fake", False, "") and not section.can_clean
    cleanup.clean("fake")
    assert ran == []
    cleanup.set_checked("fake", item.id, True)
    cleanup.clean("fake")  # a safe item: no question
    [(request, title, run, done)] = ran
    assert request is None and title == "Cleaning up Fake" and ui.calls == []
    assert run.jobs[0].command == "cleanup" and run.jobs[0].names == {item.id: "Old Platform 1"}
    # the run in the progress, as Apply's
    run._start = lambda body: body()
    p, pview = make_progress(run)
    p.start()
    assert pview.stages[0] == Stage("Cleaning up Fake…") and "Removed Old Platform 1" in lines(pview)
    assert pview.stages[-1] == Stage("Done.", "done", "Fake: 1 item removed.")
    assert Stage("Fake: Removing Old Platform 1") in pview.stages and pview.bars[-2][1] == "Fake: item 1 of 1"
    view.shown.clear()
    done({})  # the progress closed: scanned again
    assert view.shown[0][:2] == ("fake", True) and len(view.shown) == 2


def test_items_that_may_still_be_wanted_are_asked_about(source_checks):
    from kram.app.source_cleanup import CleanupItem, SourceCleanup
    other = OtherUpdates(lambda fn: fn())
    view, ran = CleanupView(), []
    ui = RecordingUi(["cancel"])
    cleanup = SourceCleanup(other, view, ui, lambda *a, **k: ran.append(a))
    cleanup._start = lambda body, _source_id: None  # the scan never answers: the items are made up below
    cleanup.start()
    section = cleanup.sections["fake"]
    section.scanning = False
    section.items = [CleanupItem("data", "Data of Steam (removed)", "~/.var/app/x", 5, "review", checked=True)]
    cleanup.clean("fake")
    assert ran == [] and ui.calls[0][1].title == "Clean up Fake"
    assert "Data of Steam (removed)" in ui.calls[0][1].informative
    ui.answers.append("remove")
    cleanup.clean("fake")
    assert len(ran) == 1


def test_only_sources_that_are_on_and_clean_up_get_a_section(source_checks):
    from kram.app.source_cleanup import SourceCleanup
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    view = CleanupView()
    SourceCleanup(OtherUpdates(lambda fn: fn()), view, RecordingUi([]), None).start()
    assert view.sections == []
    SourceCleanup(None, view, RecordingUi([]), None).start()
    assert view.sections == []


def test_reload_checks_the_sources_after_the_repositories_with_their_log(source_checks):
    from kram.sources import state
    other = OtherUpdates(lambda fn: fn(), installed_names=lambda: {"bash"})
    run = synchronous(other.check_run())
    assert other.checking("fake") and other.check_run() is None  # not twice at once
    client = helper_client()
    p, view = make_progress(run, {"op": "refresh"}, client)
    assert not p.shows_rpm and p.shows_cancel
    p.start()
    assert view.stages == [] or "Checking" not in view.stages[-1].text
    client.event.emit({"event": "done", "ok": True})
    assert lines(view) == ["Done.", "Checking Fake for updates…", "Asked the fake remote", "Fake: 2 updates"]
    assert view.stages[-1] == Stage("Done.", "done", "Fake: 2 updates.") and view.done == [True]
    assert not other.checking("fake") and state.read("fake")["trigger"] == "user"
    assert [s for o, s in source_checks if o is other] == []  # checked in the window, not once more

    # the repositories failed: their error stays above, the sources are still checked, into the log
    other = OtherUpdates(lambda fn: fn(), installed_names=lambda: {"bash"})
    client = helper_client()
    p, view = make_progress(synchronous(other.check_run()), {"op": "refresh"}, client)
    p.start()
    client.event.emit({"event": "done", "ok": False, "error": "no network"})
    assert lines(view)[-3:] == ["Checking Fake for updates…", "Asked the fake remote", "Fake: 2 updates"]
    assert view.stages[-1].kind == "error" and view.done == [False]
    # the helper could not be reached: nothing is checked, and the sources are free again
    other = OtherUpdates(lambda fn: fn(), installed_names=lambda: {"bash"})
    client = helper_client()
    run = synchronous(other.check_run())
    p, view = make_progress(run, {"op": "refresh"}, client)
    p.start()
    client.failed.emit("gone")
    assert lines(view)[-1] == "The other update sources were not checked." and view.done == [False]


def test_a_failed_check_is_an_error_line_of_its_own(sources_dir, monkeypatch):
    monkeypatch.setenv("KRAM_FAKE_MODE", "error")
    run = synchronous(SourceRun([SourceJob("fake", "Fake", fake_manifest(sources_dir), {}, command="check")],
                                lambda fn: fn(), lambda: Network(True, False)))
    p, view = make_progress(run)
    p.start()
    assert "ERROR: Fake: Another program is using Flatpak." in lines(view) and view.done == [False]
