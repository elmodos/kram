"""kram.app.browser without a toolkit: the flows that wait for the user, with a fake window and a recording Ui."""
from types import SimpleNamespace

from kram.app.browser import Browser
from kram.app.mirrors import MirrorChoice
from kram.app.ports import RecordingUi
from kram.app.scheduler import FakeScheduler
from kram.core.history import Change
from kram.core.marks import Action
from kram.core.mirrors import SourceKind
from kram.core.model import CatalogSnapshot, Origin, PkgRow, RepoInfo, Status, TransactionPreview


def row(name, status=Status.NOT_INSTALLED, installed=""):
    return PkgRow(name, "x86_64", "", installed, "1-1", "fedora", 1, Origin.FEDORA, status)


ROWS = [row("fish"), row("vim", Status.INSTALLED, "1-1")]


class Jobs:
    """The dnf thread, run by hand: `run()` does the next job and hands its result over."""

    def __init__(self):
        self.jobs = []
        self.cancelled = None

    def submit(self, fn, done, failed=None):
        self.jobs.append((fn, done, failed))

    def run(self, result=None, error=None):
        fn, done, failed = self.jobs.pop(0)
        if error is not None:
            failed(error)
        else:
            done(fn() if result is None else result)

    def shutdown(self):
        pass


class View:
    """The window, recording what the browser asks of it; its dialogs answer from `review`, `helper`, `repos`."""

    def __init__(self):
        self.calls = []
        self.status = ""
        self.review = None      # what review_changes answers: a request, or None (cancelled)
        self.helper = {"ok": True}
        self.repos = None
        self.mirrors = None     # what show_mirrors answers: a MirrorChoice, or None
        self.selected: list[PkgRow] = []

    def __getattr__(self, name):  # everything else is only recorded
        return lambda *args, **_kw: self.calls.append((name, *args))

    def current_key(self):
        return None

    def select_key(self, key, scroll=True):
        return False

    def selected_rows(self):
        return self.selected

    def set_status(self, text):
        self.status = text

    def show_wait(self, wait, shown=None):
        self.calls.append(("wait", wait.title, wait.can_quit))
        if shown is not None:
            shown()

    def hide_wait(self):
        self.calls.append(("wait_over",))

    def status_text(self):
        return self.status

    def review_changes(self, preview, request, basearch, resolve, done, sources=()):
        self.calls.append(("review", request))
        self.sources = list(sources)
        done(self.review)

    def run_helper(self, request, title, done, sources=None, ended=None):
        self.calls.append(("helper", request))
        self.source_run = sources
        if ended is not None:  # the progress shows the outcome; the user closes it later
            ended(self.helper is not None)
        done(self.helper)

    def show_repos(self, data, done):
        self.calls.append(("repos", data.counts))
        done(self.repos)

    def show_mirrors(self, repo, source, fastestmirror, apply):
        self.calls.append(("mirrors", repo.id, source.kind, fastestmirror))
        if self.mirrors is not None:  # the user chose something while it is open
            apply(self.mirrors)


class Helper:
    busy = False

    def stop(self):
        pass


def browser(answers=()):
    view, ui, jobs = View(), RecordingUi(list(answers)), Jobs()
    b = Browser(view, ui, FakeScheduler(), SimpleNamespace(show_advisories=lambda r: None,
                                                           show_blocked=lambda r: None, clear=lambda: None,
                                                           show_package=lambda r, d: None),
                post=lambda fn: fn(), catalog=SimpleNamespace(), dnf=jobs, helper=Helper())
    b.snapshot = CatalogSnapshot(ROWS, 1, 0, 0.0)
    b.packages.set_rows(ROWS, "x86_64")
    b.marker.set_snapshot = lambda snap, **kw: None
    return b, view, ui, jobs


def views(view, name):
    return [c for c in view.calls if c[0] == name]


def test_apply_resolves_reviews_runs_and_unmarks_what_it_applied():
    b, view, ui, jobs = browser()
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    reloads = []
    b.reload = lambda: reloads.append(1)
    b.apply()
    b.apply()  # a second Apply while it resolves: nothing
    assert len(jobs.jobs) == 1 and b.busy() and view.status == "Resolving dependencies…"
    request = {"op": "transaction", "install": ["fish.x86_64"]}
    view.review = request
    b.packages.marks.set(ROWS[1], Action.REINSTALL)  # marked while the first request resolved
    jobs.run(TransactionPreview([], [], 0, 0))
    assert views(view, "helper") == [("helper", request)]
    assert [k for k, _m in b.packages.marks.items()] == [ROWS[1].key] and reloads == [1]


def test_a_cancelled_review_and_a_download_only_run_change_nothing():
    b, view, _ui, jobs = browser()
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.reload = lambda: view.calls.append(("reload",))
    b.apply()
    jobs.run(TransactionPreview([], [], 0, 0))  # view.review is None: cancelled
    assert views(view, "helper") == [] and len(b.packages.marks) == 1
    view.review = {"op": "transaction", "download_only": True}
    b.apply()
    jobs.run(TransactionPreview([], [], 0, 0))
    assert views(view, "helper") and views(view, "reload") == [] and len(b.packages.marks) == 1


def test_changes_the_version_lock_excludes_offer_the_locked_packages():
    b, view, ui, jobs = browser(answers=["locked"])
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    selected = []
    b.sidebar.select = lambda v, e: selected.append(e)
    b.apply()
    jobs.run(TransactionPreview([], ["nothing provides x"], 0, 0, versionlock=True))
    jobs.run([])  # no conflicting installed packages to offer
    question = ui.calls[0][1]
    assert question.icon == "warning" and [btn.id for btn in question.buttons] == ["locked", "ok"]
    assert "version lock excludes" in question.informative and question.details == "nothing provides x"
    assert selected == ["status:locked"]


def test_an_undo_that_cannot_be_done_whole_offers_what_is_possible():
    b, view, ui, jobs = browser(answers=["skip"])
    request = {"op": "transaction", "revert": [7]}
    b._review(request, marked=False)
    failed = TransactionPreview([], ["gone"], 0, 0)
    jobs.run(failed)
    jobs.run(True)  # leaving out what is unavailable resolves
    assert [btn.id for btn in ui.calls[0][1].buttons] == ["skip", "ok"]
    assert len(jobs.jobs) == 1  # resolving it again, without the unavailable versions
    fn, _done, _failed = jobs.jobs[0]
    b.catalog.resolve = lambda req, sizes=True: SimpleNamespace(req=req)
    assert fn().req == {**request, "skip_unavailable": True}


def conflicting(answers=(), front_package=""):
    """fish is marked for installation and does not resolve; vim, installed, is what conflicts with it."""
    b, view, ui, jobs = browser(answers)
    b.front_package = front_package
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.apply()
    jobs.run(TransactionPreview([], ["fish conflicts with vim"], 0, 0))
    fn, _done, _failed = jobs.jobs[0]
    asked = []
    b.catalog.conflict_removals = lambda req: asked.append(req) or [ROWS[1].key]
    jobs.run()
    assert asked == [{"op": "transaction", "install": ["fish.x86_64"]}]
    return b, view, ui, jobs


def test_conflicting_installed_packages_are_offered_for_removal_and_reviewed():
    b, view, ui, jobs = conflicting(answers=["mark"])
    question = ui.calls[0][1]
    assert question.title == "Conflicting packages" and "1 installed package conflicts" in question.text
    assert question.informative == "vim" and question.details == "fish conflicts with vim"
    assert [btn.id for btn in question.buttons] == ["cancel", "mark"] and question.default == "mark"
    assert b.packages.marks.get(ROWS[1].key).action is Action.REMOVE
    assert len(jobs.jobs) == 1 and b.busy()  # the review of both changes is resolving
    b.catalog.resolve = lambda req, sizes=True: SimpleNamespace(req=req)
    assert jobs.jobs[0][0]().req == {"op": "transaction", "install": ["fish.x86_64"], "remove": ["vim.x86_64"]}


def test_declining_the_conflicting_removals_changes_nothing():
    b, _view, ui, jobs = conflicting(answers=["cancel"])
    assert ui.kinds() == ["ask"] and [k for k, _m in b.packages.marks.items()] == [ROWS[0].key]
    assert not jobs.jobs and not b.busy()


def test_without_conflicting_packages_it_says_why_it_cannot_apply():
    b, _view, ui, jobs = browser(answers=["ok"])
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.apply()
    jobs.run(TransactionPreview([], ["nothing provides libfoo"], 0, 0))
    jobs.run([])
    question = ui.calls[0][1]
    assert question.title == "Cannot apply changes" and question.details == "nothing provides libfoo"


def test_marks_changed_while_looking_for_conflicts_drop_the_offer():
    b, view, ui, jobs = browser()
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.apply()
    jobs.run(TransactionPreview([], ["fish conflicts with vim"], 0, 0))
    b.packages.marks.unmark(ROWS[0].key)
    jobs.run([ROWS[1].key])
    assert ui.calls == [] and not b.busy()


def test_removing_the_running_front_end_closes_kram_instead_of_reloading():
    b, view, ui, jobs = conflicting(answers=["mark", "ok"], front_package="vim")
    assert "front end of Kram you are using (vim)" in ui.calls[0][1].informative
    b.reload = lambda: view.calls.append(("reload",))
    view.review = {"op": "transaction", "install": ["fish.x86_64"], "remove": ["vim.x86_64"]}
    jobs.run(TransactionPreview([], [], 0, 0))
    assert "Kram closes now" in ui.calls[1][1].text
    assert views(view, "quit") == [("quit",)] and views(view, "reload") == [] and not len(b.packages.marks)


def test_quitting_with_marks_asks():
    b, _view, ui, _jobs = browser(answers=["no", "yes"])
    answers = []
    b.can_close(answers.append)
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.can_close(answers.append)
    b.can_close(answers.append)
    assert answers == [True, False, True] and "1 marked change" in ui.calls[0][1].text
    b._reviewing = True
    b.can_close(answers.append)
    assert answers[-1] is False


def test_a_failed_resolve_says_so_and_allows_a_retry():
    b, view, ui, jobs = browser()
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.apply()
    jobs.run(error=RuntimeError("boom"))
    assert not b.busy() and ui.kinds() == ["error"] and "boom" in ui.calls[0][2]
    b.apply()
    assert len(jobs.jobs) == 1


def test_removing_repositories_runs_the_helper_and_reopens_nothing():
    b, view, _ui, jobs = browser()
    b.snapshot = CatalogSnapshot(ROWS, 1, 0, 0.0, repos=[RepoInfo("copr:a", "a", True, Origin.COPR, 60)],
                                 releasever="45", basearch="x86_64")
    b.reload = lambda: view.calls.append(("reload",))
    b.catalog.repo_package_counts = lambda: {"copr:a": 3}
    b.open_repos()
    jobs.run(({"copr:a": 3}, {}))
    assert views(view, "repos") == [("repos", {"copr:a": 3})]
    b.remove_repos(["copr:a"])  # from the dialog, which stays open
    assert views(view, "helper") == [("helper", {"op": "repo_remove", "repos": ["copr:a"]})]
    b.catalog_loaded.emit(b.snapshot)
    assert len(views(view, "repos")) == 1  # the open dialog updates itself: no second one


def test_the_repositories_data_is_read_for_any_snapshot():
    b, _view, _ui, jobs = browser()
    snap = CatalogSnapshot(ROWS, 1, 0, 0.0, repos=[RepoInfo("copr:a", "a", True, Origin.COPR, 60)],
                           releasever="45", basearch="x86_64")
    b.catalog.repo_package_counts = lambda: {"copr:a": 3}
    got = []
    b.repos_data(snap, got.append)
    jobs.run(({"copr:a": 3}, {"/x.repo": "pkg"}))
    [data] = got
    assert (data.repos, data.counts, data.owners, data.variables) == (
        snap.repos, {"copr:a": 3}, {"/x.repo": "pkg"}, {"releasever": "45", "basearch": "x86_64"})


def mirror_browser():
    b, view, _ui, jobs = browser()
    repo = RepoInfo("updates", "Updates", True, Origin.FEDORA, 60, metalink="https://ml/x")
    b.snapshot = CatalogSnapshot(ROWS, 1, 0, 0.0, repos=[repo], releasever="45", basearch="x86_64", fastestmirror=True)
    b.reload = lambda: view.calls.append(("reload",))
    return b, view


def test_the_mirrors_dialog_opens_and_closing_it_changes_nothing():
    b, view = mirror_browser()
    b.open_mirrors("updates")
    assert views(view, "mirrors") == [("mirrors", "updates", SourceKind.METALINK, True)]
    assert not views(view, "helper") and not views(view, "repos")  # Repositories was never closed


def test_pinning_a_mirror_runs_the_helper_and_reloads():
    b, view = mirror_browser()
    view.mirrors = MirrorChoice("updates", "https://a.example/f/")
    b.open_mirrors("updates")
    assert views(view, "helper") == [("helper", {"op": "mirrors",
                                                 "pin": {"repo": "updates", "baseurl": "https://a.example/f/"}})]
    assert views(view, "reload") and not views(view, "repos")
    b.snapshot.repos[0].metalink, b.snapshot.repos[0].baseurls = "", ("https://a.example/f/",)
    b.snapshot.repos[0].file_path = ""
    assert b.mirror_state(b.snapshot, "updates") is None  # pinned, but its file names no list: nothing to show
    b.snapshot.repos[0].metalink = "https://ml/x"
    source, fastest = b.mirror_state(b.snapshot, "updates")
    assert source.url == "https://ml/x" and fastest is True and b.mirror_state(b.snapshot, "gone") is None


def test_going_back_to_automatic_and_the_fastest_option():
    b, view = mirror_browser()
    view.mirrors = MirrorChoice("updates", None)
    b.open_mirrors("updates")
    view.mirrors = MirrorChoice(fastestmirror=False)
    b.open_mirrors("updates")
    assert [r for _n, r in views(view, "helper")] == [{"op": "mirrors", "pin": {"repo": "updates", "baseurl": None}},
                                                      {"op": "mirrors", "fastestmirror": False}]


def test_a_repository_without_mirrors_opens_nothing():
    b, view = mirror_browser()
    b.snapshot.repos[0].metalink = ""
    b.open_mirrors("updates")
    b.open_mirrors("gone")
    assert not views(view, "mirrors")

def test_an_undo_reports_what_cannot_be_undone():
    b, view, ui, jobs = browser()
    rows = [SimpleNamespace(key=("fish", "x86_64"), change=Change.UNREADABLE)]
    b.undo_transaction(3, rows, lambda: None)
    assert ui.kinds() == ["warn"] and "could not be read" in ui.calls[0][2]


def test_status_counts_follow_the_marks():
    b, view, _ui, _jobs = browser()
    b.packages.set_visible([0, 1])
    b.marker.mark([ROWS[0]], Action.INSTALL)
    counts = views(view, "show_counts")[-1]
    assert counts[2:5] == (2, 1, 0)


def test_the_wait_dialog_is_up_while_dependencies_resolve_and_gone_before_the_review():
    b, view, _ui, jobs = browser()
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    b.apply()
    assert view.calls[-1] == ("wait", "Resolving dependencies…", False)
    jobs.run(TransactionPreview([], [], 0, 0))
    names = [c[0] for c in view.calls]
    assert names.index("wait_over") < names.index("review")


def test_the_wait_dialog_stays_until_the_last_load_and_offers_to_quit_while_the_lock_is_held():
    b, view, ui, jobs = browser()
    b.reload()
    b.reload()
    assert views(view, "wait") == [("wait", "Loading the package catalog…", False)] * 2
    b._waiting_for_lock()
    assert views(view, "wait")[-1] == ("wait", "Waiting for another package manager to finish…", True)
    assert not b.busy()  # Kram can still be quit
    jobs.run(error=OSError("boom"))
    assert views(view, "wait_over") == []
    jobs.run(error=OSError("boom"))
    assert views(view, "wait_over") == [("wait_over",)] and ui.kinds()[-1] == "error"


def test_apply_with_the_update_sources_marks_alone_reviews_and_runs_them(source_checks):
    """S8: Apply is there with the sources' marks alone; no resolve, no helper request, the sources' run."""
    b, view, _ui, jobs = browser()
    b.other.toggle("fake", "platform")
    state = []
    view.apply_actions = lambda s, *_a: state.append(s)
    b.update_actions()
    assert state[-1].enabled["apply"]
    view.review = {}  # Apply in the review, which has no package changes to run
    b.apply()
    assert not jobs.jobs and [s.title for s in view.sources] == ["Fake: to be updated (1)"]
    assert views(view, "helper") == [("helper", None)] and view.source_run.jobs[0].names == {"platform": "Platform"}


SNAP = CatalogSnapshot(ROWS, 1, 0, 0.0)


def applying(request, answers=(), front_package=""):
    """Apply up to the progress: the review answers `request`; the progress stays open, and `progress` holds its
    `ended` and `done` for the test to call (the run is over, the user closes it). Loads go to `loaded`."""
    b, view, ui, jobs = browser(answers)
    b.front_package = front_package
    progress, loaded = {}, []
    view.run_helper = lambda req, title, done, sources=None, ended=None: progress.update(done=done, ended=ended)
    b._on_loaded = lambda snap, resolved=None: loaded.append(snap)
    b._on_error = lambda e: loaded.append(e)
    b.packages.marks.set(ROWS[0], Action.INSTALL)
    view.review = request
    b.apply()
    jobs.run(TransactionPreview([], [], 0, 0))
    view.calls.clear()  # the resolve's wait is behind
    return b, view, jobs, progress, loaded


def test_the_catalog_loads_while_the_progress_of_apply_shows_the_outcome():
    b, view, jobs, progress, loaded = applying({"op": "transaction", "install": ["fish.x86_64"]})
    assert jobs.jobs == []  # nothing loads while the transaction runs
    progress["ended"](True)
    assert len(jobs.jobs) == 1 and views(view, "wait") == []  # loading, without a word on the screen
    jobs.run((SNAP, None))
    assert loaded == []  # kept: the list behind the progress stays the old one
    shown = []
    view.show_wait = lambda wait, then=None: shown.append((wait.title, then))
    progress["done"]({"ok": True})
    # the new list is shown once the wait is on screen: building it keeps the interface from drawing for a while,
    # and the closed progress would stay on screen, frozen, meanwhile
    assert [t for t, _then in shown] == ["Loading the package catalog…"] and loaded == []
    assert len(b.packages.marks) == 0  # unmarked by the old catalog's rows, before the new one
    shown[0][1]()
    assert loaded == [SNAP]
    b.reload()  # a later reload loads afresh
    assert len(jobs.jobs) == 1 and shown[1] == ("Loading the package catalog…", None)


def test_a_progress_closed_before_the_catalog_loaded_waits_for_it():
    b, view, jobs, progress, loaded = applying({"op": "transaction", "install": ["fish.x86_64"]})
    progress["ended"](False)  # loads after a failure too: part of the change may have happened
    progress["done"](None)
    assert loaded == [] and views(view, "wait") == [("wait", "Loading the package catalog…", False)]
    fn, _done, _failed = jobs.jobs[0]
    b.catalog.load = lambda queries, on_wait, cancel: on_wait() or SNAP  # akmods holds the lock for a while
    jobs.run()
    assert views(view, "wait")[-1] == ("wait", "Waiting for another package manager to finish…", True)
    assert loaded == [SNAP]


def test_a_failed_load_says_so_once_the_progress_has_closed():
    b, view, jobs, progress, loaded = applying({"op": "transaction", "install": ["fish.x86_64"]})
    progress["ended"](True)
    error = RuntimeError("no metadata")
    jobs.run(error=error)
    assert loaded == []
    progress["done"]({"ok": True})
    assert loaded == [error]


def test_no_load_ahead_after_a_download_or_once_the_front_end_is_removed():
    b, view, jobs, progress, loaded = applying({"op": "transaction", "download_only": True})
    progress["ended"](True)
    progress["done"]({"ok": True})
    assert jobs.jobs == [] and loaded == []
    b, view, jobs, progress, loaded = applying({"op": "transaction", "remove": ["kram-qt.noarch"]}, answers=["ok"],
                                               front_package="kram-qt")
    progress["ended"](True)
    assert jobs.jobs == []  # Kram closes: its code is gone
    progress["ended"] = None
    b2, view2, jobs2, progress2, _loaded = applying({"op": "transaction", "remove": ["kram-qt.noarch"]},
                                                    front_package="kram-qt")
    progress2["ended"](False)  # it failed: Kram stays, and loads
    assert len(jobs2.jobs) == 1


def test_reload_loads_the_catalog_while_its_progress_shows_the_outcome():
    b, view, _ui, jobs = browser()
    progress, loaded, refreshed = {}, [], []
    view.run_helper = lambda req, title, done, sources=None, ended=None: progress.update(done=done, ended=ended)
    b._on_loaded = lambda snap, resolved=None: loaded.append(snap)
    b.refreshed.connect(lambda: refreshed.append(1))
    b.refresh_metadata(sources=False)
    assert jobs.jobs == []
    progress["ended"](False)  # even after a failure: some repositories may have been refreshed
    assert len(jobs.jobs) == 1 and views(view, "wait") == []
    jobs.run((SNAP, None))
    assert loaded == []
    progress["done"](None)
    assert loaded == [SNAP] and refreshed == [1] and views(view, "wait") == [("wait", "Loading the package catalog…", False)]


def run_held(b, view):
    """The progress of the next helper run stays open: `progress` holds its `ended` and `done`."""
    progress = {}
    view.run_helper = lambda req, title, done, sources=None, ended=None: progress.update(done=done, ended=ended)
    return progress


def test_every_run_that_changes_the_catalog_loads_it_while_its_progress_is_open():
    for start in (lambda b: b.refresh_repo_metadata("copr:elmodos:Kram"),
                  lambda b: b.run_helper_and_reload({"op": "repo_remove", "repos": ["x"]}, "Removing"),
                  lambda b: b.refresh_metadata(sources=False)):
        b, view, _ui, jobs = browser()
        loaded = []
        b._on_loaded = lambda snap, resolved=None, loaded=loaded: loaded.append(snap)
        progress = run_held(b, view)
        start(b)
        progress["ended"](True)
        assert len(jobs.jobs) == 1 and views(view, "wait") == []
        jobs.run((SNAP, None))
        progress["done"]({"ok": True})
        assert loaded == [SNAP] and views(view, "wait") == [("wait", "Loading the package catalog…", False)]


def test_run_helper_and_reload_says_how_it_went_before_the_new_catalog_arrives():
    b, view, _ui, jobs = browser()
    said = []
    b._on_loaded = lambda snap, resolved=None: said.append("loaded")
    progress = run_held(b, view)
    b.run_helper_and_reload({"op": "mirrors", "fastestmirror": True}, "Changing", lambda ok: said.append(ok))
    progress["ended"](False)
    jobs.run((SNAP, None))
    progress["done"](None)
    assert said == [False, "loaded"]  # loaded even after a failure: part of the change may have happened


def test_a_progress_that_never_said_the_run_is_over_still_reloads_and_nothing_is_left_behind():
    b, view, _ui, jobs = browser()
    progress = run_held(b, view)
    b.refresh_repo_metadata("fedora")
    progress["done"](None)  # the helper was busy: no progress, no `ended`
    assert len(jobs.jobs) == 1 and views(view, "wait") == [("wait", "Loading the package catalog…", False)]
    assert b._preload is None
    jobs.jobs.clear()
    progress = run_held(b, view)  # a run that does not reload: no load, whatever the progress says
    b.run_helper({"op": "clean_cache", "target": "dnf_packages"}, "Cleaning")
    progress["ended"](True)
    progress["done"]({"ok": True})
    assert jobs.jobs == [] and b._preload is None


def test_a_load_ahead_resolves_the_blocked_upgrades_and_the_groups_before_the_progress_closes():
    """libdnf5 holds the GIL while it resolves: run beside the list being shown, these resolves kept the interface
    from drawing for seconds. Resolved with the load ahead, nothing is left for the dnf thread once it is shown."""
    from kram.core.model import GroupInfo
    newer = row("vim", Status.UPGRADABLE, "1-0")
    group = GroupInfo("editors", "Editors", "", True, frozenset({"vim"}))
    snap = CatalogSnapshot([newer], 1, 1, 0.0, groups=[group])
    b, view, _ui, jobs = browser()
    b.marker.set_snapshot = type(b.marker).set_snapshot.__get__(b.marker)
    b.catalog.load = lambda queries, on_wait, cancel: snap
    b.catalog.blocked_upgrades = lambda: {newer.key: "nothing provides libfoo"}
    b.catalog.upgradable_groups = lambda keys: set(keys)
    progress = run_held(b, view)
    b.refresh_metadata(sources=False)
    progress["ended"](True)
    jobs.run()  # the load, and the resolves after it
    progress["done"]({"ok": True})
    assert jobs.jobs == []  # nothing resolves beside the list
    assert b.packages.blocked == {newer.key: "nothing provides libfoo"} and group.upgradable
