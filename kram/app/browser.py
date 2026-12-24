"""The main window's logic without its widgets: loading the catalog, filtering and searching, sorting, following
dependency links, marking, the version lock, reviewing and applying changes, running the helper, the repositories,
undoing a transaction, and the status line.

`Browser` drives the toolkit-free models (PackageList, SidebarModel, SearchController, Marker, DetailsLoader); the
window is a view that shows them and implements `BrowserView`. Every flow that waits for the user goes through a
continuation (the Ui port and the view's dialogs), so that it works the same where dialogs do not block (GTK 4).
"""
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .. import instance
from ..backends import system_backend
from ..backends.base import Cancelled, Catalog
from ..core.csv_export import write_csv
from ..core.filters import UPGRADES_FIXES, UPGRADES_SECURITY, UPGRADES_SECURITY_HIGH, FilterEntry
from ..core.history import Change, UndoProblem, UndoStep, changes_comps, plan_undo
from ..core.mainloop import Post, Signal
from ..core.marks import Action, group_request
from ..core.mirrors import MirrorSource
from ..core.model import CatalogSnapshot, GroupInfo, PkgRow, RepoInfo, Status, TransactionPreview
from ..core.search import MODE_LABELS, Mode, NarrowingSearch, SearchIndex
from ..core.settings import store as settings
from ..core.worker import DnfWorker
from ..i18n import _, ngettext
from ..ipc.client import HelperClient
from ..notifier import control as notifier_control
from . import empty_list, other_updates, preferences
from .actions import ActionState, DynamicItem, action_state, downgrade_items, mark_upgrades_id
from .apply_review import no_packages, source_sections
from .columns import COL_NAME
from .details import DetailsLoader, DetailsSink
from .doc import Doc
from .marking import Marker, group_menu, installed_groups
from .markings import ask_markings_file, save_markings
from .mirrors import MirrorChoice
from .package_list import PackageList, Sort
from .ports import CANCEL, NO, OK, YES, Button, Question, Ui
from .repos import ReposData
from .scheduler import Scheduler
from .search import SearchBanner, SearchController, search_banner
from .sidebar import SidebarModel
from .source_apply import SourceRun

BLOCKED_ENTRY = "status:blocked"  # Status → Cannot be upgraded now
# the empty list of a sidebar entry that stays empty until the user does something: how to fill it
EMPTY_HINTS = {
    "status:locked": _("To keep an installed package at its version, select it and choose Package → Lock Version: "
                       "upgrades then leave it out until it is unlocked."),
}
UPGRADE_KINDS = (UPGRADES_SECURITY, UPGRADES_SECURITY_HIGH, UPGRADES_FIXES)
STATUS_MESSAGE_MS = 5000
LONG_MESSAGE_MS = 8000


# the Upgradable entry and its Security updates one: the Edit → Mark Upgrades actions that mark what they list
# (SIDEBAR_MARK_UPGRADES); "Bug fix updates" has its own item, as no action marks exactly those
UPGRADE_ENTRY_MARKS = {
    "status:upgradable": ("mark_upgrades",),
    "status:security": (mark_upgrades_id(UPGRADES_SECURITY), mark_upgrades_id(UPGRADES_SECURITY_HIGH)),
}


@dataclass(frozen=True)
class ReposChoice:
    """What the Repositories dialog closed with: show one repository's packages, or enable and disable repositories
    (`changes`: repo id -> enabled). Removals and mirrors are done while it stays open (Browser.remove_repos,
    Browser.open_mirrors)."""
    show_repo: str | None = None
    changes: dict | None = None


@dataclass(frozen=True)
class Wait:
    """What the modal wait dialog says while Kram works and the window cannot be used. `can_quit`: the wait may take
    long (another package manager holds the lock), so the dialog offers to quit."""
    title: str
    can_quit: bool = False


@dataclass(frozen=True)
class Resolved:
    """What a load ahead also resolves on the dnf thread, while the progress is still open: libdnf5 holds the GIL
    while it resolves, so these resolves, run beside _on_loaded as after any other load, kept the interface from
    drawing for seconds once the progress had closed.

    `blocked`: Catalog.blocked_upgrades; None when nothing is upgradable, or when it failed: then, as after any
    other load, the blocked upgrades are not set (every upgrade looks installable). `groups`:
    Catalog.upgradable_groups of the installed groups and environments, or what it raised."""
    blocked: dict[tuple[str, str], str] | None
    groups: set[str] | BaseException

    @staticmethod
    def of(catalog: Catalog, snap: CatalogSnapshot) -> "Resolved":
        """On the dnf thread, right after `catalog` loaded `snap`."""
        blocked: dict[tuple[str, str], str] | None = None
        if any(r.status is Status.UPGRADABLE for r in snap.rows):
            try:
                blocked = catalog.blocked_upgrades()
            except Exception:  # noqa: BLE001 - as after any load: every upgrade just looks installable
                blocked = None
        groups: set[str] | BaseException = set()
        if installed := installed_groups(snap):
            try:
                groups = catalog.upgradable_groups(installed)
            except Exception as e:  # noqa: BLE001 - reported as the marker reports it
                groups = e
        return Resolved(blocked, groups)


def always(_ok: bool) -> bool:
    """run_helper's `reload`: the catalog is loaded again whatever came of the run."""
    return True


class Preload:
    """A catalog load started before anyone waits for it (Browser._start_preload). On the GUI thread: the load's
    outcome is kept until `deliver` asks for it, or handed over then as soon as it comes."""

    def __init__(self):
        self.outcome: tuple[object, BaseException | None] | None = None
        self.locked = False  # another package manager holds the lock: the load waits for it
        self._receiver: Callable[[object, BaseException | None], None] | None = None
        self._waiting: Callable[[Callable[[], None] | None], None] | None = None

    def loaded(self, result) -> None:
        """`result`: what the load job returned (Browser._start_preload: the snapshot and what was resolved)."""
        self._end((result, None))

    def failed(self, error: BaseException) -> None:
        self._end((None, error))

    def lock_wait(self) -> None:
        self.locked = True
        if self._waiting is not None:  # delivered already: the wait says what it waits for now
            self._waiting(None)

    def deliver(self, receiver: Callable[[object, BaseException | None], None],
                waiting: Callable[[Callable[[], None] | None], None]) -> None:
        """`receiver(result, error)` once the load is over. `waiting(then)` shows the wait: with the load over,
        `then` hands its outcome over once the wait is on screen (showing the new catalog keeps the interface from
        drawing for a second or more: the closed progress would stay on screen meanwhile, frozen); else `then` is
        None, the outcome comes when the load is over, and `waiting(None)` is called again if the load starts to
        wait for the lock meanwhile."""
        if self.outcome is not None:
            outcome = self.outcome
            waiting(lambda: receiver(*outcome))
            return
        self._receiver, self._waiting = receiver, waiting
        waiting(None)

    def _end(self, outcome: tuple[object, BaseException | None]) -> None:
        self.outcome = outcome
        receiver, self._receiver, self._waiting = self._receiver, None, None
        if receiver is not None:
            receiver(*outcome)


class BrowserView(Protocol):
    """What `Browser` needs from the window."""

    # the package list
    def current_key(self) -> tuple[str, str] | None: ...

    def select_key(self, key: tuple[str, str], scroll: bool = True) -> bool:
        """Select the row of `key` if it is listed (scrolled to the middle with `scroll`); False if it is not."""
        ...

    def select_first(self, to_top: bool) -> None:
        """Select the first row; `to_top`: and scroll to it (ranked results: the best match)."""
        ...

    def selected_rows(self) -> list[PkgRow]: ...

    def show_sort(self, sort: Sort | None) -> None:
        """Show the sort indicator of `sort` (None: none, the order is ranked) without sorting anything."""
        ...

    def set_empty(self, doc: Doc) -> None:
        """What the list says while it is empty."""
        ...

    def focus_list(self) -> None: ...

    # the status line and the actions
    def set_status(self, text: str) -> None: ...

    def status_text(self) -> str: ...

    def show_catalog(self, snap: CatalogSnapshot) -> None: ...

    def show_counts(self, snap: CatalogSnapshot, shown: int, to_install: int, to_remove: int,
                    ms: float | None) -> None: ...

    def show_error(self, error: BaseException) -> None: ...

    def show_search_banner(self, banner: SearchBanner | None) -> None:
        """The band over the list while a search filters it (None: hide it); its Clear calls `Browser.clear_search`."""
        ...

    def apply_actions(self, state: ActionState, catalog: bool, busy: bool) -> None: ...

    def set_reload_enabled(self, on: bool) -> None: ...

    def set_apply_enabled(self, on: bool) -> None: ...

    # the wait dialog
    def show_wait(self, wait: Wait, shown: Callable[[], None] | None = None) -> None:
        """Show the modal wait dialog over whatever is on top, or change what it says; nothing but `hide_wait` and its
        Quit button closes it. `shown()` once it is drawn: work that keeps the interface from drawing (libdnf5 holds
        the GIL while it resolves) starts from it."""
        ...

    def hide_wait(self) -> None:
        """Close the wait dialog, if it is there; before any other dialog of the same flow is shown."""
        ...

    # dialogs that are flows of their own
    def review_changes(self, preview: TransactionPreview, request: dict, basearch: str,
                       resolve: Callable, done: Callable[[dict | None], None], sources: list = ()) -> None:
        """Show what `request` does; `done(request)` with the user's changes to it ("download_only", unchecked
        recommendations) when they apply it ({} when it has no package changes to run), None when they do not.
        `sources`: the update sources' sections (apply_review.source_sections), after the packages'."""
        ...

    def run_helper(self, request: dict | None, title: str, done: Callable[[dict | None], None],
                   sources: SourceRun | None = None, ended: Callable[[bool], None] | None = None) -> None:
        """Run a helper request with its progress; `done(final event)` if it succeeded, None if not. `sources`
        (Progress): run after it in the same progress; `request` None: those alone. `ended(ok)` (Progress): all
        of it is over, the progress still open; `ok`: the helper's request went well."""
        ...

    def show_repos(self, data: ReposData, done: Callable[[ReposChoice | None], None]) -> None:
        """The Repositories dialog. While it is open, the window gives it `repos_data` of every new catalog."""
        ...

    def show_mirrors(self, repo: RepoInfo, source: MirrorSource, fastestmirror: bool,
                     apply: Callable[[MirrorChoice], None]) -> None:
        """The mirrors of `repo`, over the Repositories dialog. `apply(choice)` runs a choice while the dialog stays
        open; after every reload the window gives the dialog `mirror_state` of the new catalog."""
        ...

    def quit(self) -> None:
        """Close Kram: a transaction removed the front end it is running."""
        ...

    # Other Updates
    def show_source(self, page: other_updates.Page | None) -> None:
        """Show an update source's page in place of the package list, or draw it again; None: the package list
        again. Its Turn On calls `Browser.other.turn_on`."""
        ...

    def open_preferences(self, page: str = "") -> None:
        """Settings → Preferences… at `page` (kram.app.preferences: a page id, SOURCE_PAGE + a source's id)."""
        ...


def rpm_path(paths: list[str]) -> str | None:
    """A drop of exactly one local .rpm file: its path."""
    return paths[0] if len(paths) == 1 and paths[0].endswith(".rpm") else None


class Browser:
    """`catalog_loaded(snap)`: after every (re)load. `refreshed()`: the metadata was refreshed (Reload)."""

    _kept: frozenset[str] = frozenset()  # the updates listed on the source's page under "Marked", see _source_page

    def __init__(self, view: BrowserView, ui: Ui, scheduler: Scheduler, details: DetailsSink, post: Post,
                 catalog: Catalog | None = None, dnf: DnfWorker | None = None, helper: HelperClient | None = None,
                 front_package: str = ""):
        """`front_package`: the package of the running front end (kram-qt, kram-gtk); Kram closes after a
        transaction removes it, since its code is gone."""
        self.view, self.ui, self._post = view, ui, post
        self.front_package = front_package
        self.dnf = dnf or DnfWorker(post)
        self.catalog = catalog or system_backend().new_catalog()
        self.helper = helper or HelperClient(post)
        self.snapshot: CatalogSnapshot | None = None
        self.filter: FilterEntry | None = None
        self.history: list[tuple[str, str]] = []  # packages visited via dependency links, for Back
        self.index: SearchIndex | None = None
        self.narrowing: NarrowingSearch | None = None
        self._candidates_cache: tuple[FilterEntry, CatalogSnapshot, list[int]] | None = None
        self.key_index: dict[tuple[str, str], int] = {}
        self._search_gen = 0  # drops stale async (provides/file) results
        self.user_sort: Sort = (COL_NAME, False)  # the column sort the user chose, kept while results are ranked
        self._last_count = 0
        self._wider_searches: tuple[SearchIndex, NarrowingSearch, NarrowingSearch] | None = None  # see _why_empty
        # True from the start of a resolve until its preview arrives: the helper is idle then, but the apply flow
        # is not done, and a second apply or refresh started meanwhile would run the same request twice
        self._reviewing = False
        self._source_run: SourceRun | None = None  # the update sources' part of the last Apply
        self.load_failed = False  # the last catalog load ended with an error
        self._loads = 0  # catalog loads submitted and not finished: the wait dialog stays until the last one
        self._preload: Preload | None = None  # a load started while the progress of Apply is still open
        self._restore_filter = ("status", "status:all")
        self.custom_filters = None  # set by the window: queries(), resolve_missing(done), menu_items(entry)
        self.catalog_loaded = Signal()
        self.refreshed = Signal()

        self.packages = PackageList()
        self.sidebar = SidebarModel(scheduler)
        self.sidebar.marked = self.packages.marks
        self.sidebar.blocked = self.packages.blocked  # the same dict for good: the list changes it in place
        self.sidebar.filter_changed.connect(self._on_filter)
        self.other = other_updates.OtherUpdates(post, self._installed_names)
        self.sidebar.other = self.other
        self.other.changed.connect(self._other_changed)
        self.other.marks_changed.connect(self._other_marks_changed)
        self._installed: tuple[CatalogSnapshot, set[str]] | None = None
        self.search = SearchController(scheduler)
        self.search.changed.connect(self.apply_filter)
        self.search.submitted.connect(self._on_search_enter)
        self.search.settled.connect(self._remember_search)
        self.marker = Marker(self.packages, self.catalog, self.dnf, ui)
        self.marker.changed.connect(self._marks_changed)
        self.marker.groups_changed.connect(self.update_actions)
        self.marker.message.connect(ui.status)
        self.marker.failed.connect(view.show_error)
        self.details_loader = DetailsLoader(details, self.catalog, self.dnf, self.packages.blocked.get,
                                            self.packages.set_blocked_reason, scheduler)

    # ---------------------------------------------------------------- settings

    def restore_settings(self) -> None:
        self.search.set_mode(settings.get("search/mode", int(Mode.NAME)))
        try:
            self.sidebar.history = [tuple(h) for h in json.loads(settings.get("search/history", "[]"))]
        except (TypeError, ValueError):
            self.sidebar.history = []
        self._restore_filter = (settings.get("sidebar/view", "status"), settings.get("sidebar/entry", "status:all"))

    def save_settings(self) -> None:
        settings.set("search/history", json.dumps(self.sidebar.history, ensure_ascii=False))
        settings.set("search/mode", int(self.search.mode()))
        settings.set("sidebar/view", self.sidebar.filter_view)
        if entry := self.sidebar.current_entry_id:
            settings.set("sidebar/entry", entry)

    def show_view(self, view: str) -> None:
        """`view` from kram.instance: "" keeps the filter, UPGRADABLE selects Status → Upgradable."""
        if view != instance.UPGRADABLE:
            return
        if self.filter is None:  # still loading: the filter to select once the catalog is there
            self._restore_filter = ("status", "status:upgradable")
        else:
            self.sidebar.select("status", "status:upgradable")

    def can_close(self, done: Callable[[bool], None], confirm: bool = True,
                  buttons: tuple[Button, ...] = (YES, NO), default: str | None = None) -> None:
        """Quitting: not while something runs; with unapplied marks only if the user says so. `confirm` False
        quits with them without asking (the terminal's setting, docs/TUI_SPEC.md §13.2). `buttons` and `default`
        are the question's, for a front end whose design names them (the terminal: Quit / Cancel, Cancel
        focused); the first button quits."""
        if self.busy():
            done(False)
            return
        n = len(self.packages.marks) + self.other.marked_count()
        if not n or not confirm:
            done(True)
            return
        self.ui.ask(Question("Kram", ngettext("{n} marked change has not been applied. Quit anyway?",
                                              "{n} marked changes have not been applied. Quit anyway?",
                                              n).format(n=n), buttons=buttons, default=default),
                    lambda answer: done(answer == buttons[0].id))

    def shutdown(self) -> None:
        self.helper.stop()
        self.save_settings()
        self.dnf.shutdown()

    # ---------------------------------------------------------------- loading

    def reload(self) -> None:
        self.view.set_status(_("Loading metadata…"))
        self.view.set_reload_enabled(False)  # a second load at once would read the same catalog twice
        if self.snapshot is None:
            self.view.set_empty(empty_list.loading())
        self._loads += 1
        pre, self._preload = self._preload, None
        if pre is not None:  # started when the run was over: what it loaded, or the wait for the rest
            def waiting(then: Callable[[], None] | None) -> None:
                if pre.locked and pre.outcome is None:
                    self._show_lock_wait()
                else:
                    self.view.show_wait(Wait(_("Loading the package catalog…")), then)
            pre.deliver(self._on_preloaded, waiting)
            return
        queries = self._queries()
        self.view.show_wait(Wait(_("Loading the package catalog…")))
        self.dnf.submit(lambda: self.catalog.load(queries, self._waiting_for_lock, self.dnf.cancelled),
                        self._on_loaded, self._on_error)

    def _queries(self) -> set:
        return self.custom_filters.queries() if self.custom_filters is not None else set()

    def _start_preload(self) -> None:
        """A helper run that changes the catalog is over and its progress still shows the outcome (the user reads
        the log): the catalog starts to load now, on the dnf thread that is idle meanwhile, without a word on the
        screen. The reload() after the run, when the progress has closed, takes it over (run_helper). Nothing else runs on the dnf thread while the progress is open: the
        list behind it, which belongs to the old catalog, cannot be used."""
        pre = self._preload = Preload()
        queries = self._queries()

        def lock_wait() -> None:  # on the dnf thread
            self._post(pre.lock_wait)

        def load() -> tuple[CatalogSnapshot, Resolved]:
            snap = self.catalog.load(queries, lock_wait, self.dnf.cancelled)
            return snap, Resolved.of(self.catalog, snap)
        self.dnf.submit(load, pre.loaded, pre.failed)

    def _on_preloaded(self, result: tuple[CatalogSnapshot, Resolved] | None, error: BaseException | None) -> None:
        if error is not None:
            self._on_error(error)
        else:
            self._on_loaded(*result)

    def _waiting_for_lock(self) -> None:
        """On the worker thread: another package manager holds the system repo lock, the load waits for it."""
        self._post(self._show_lock_wait)

    def _show_lock_wait(self) -> None:
        text = _("Waiting for another package manager to finish…")
        self.view.set_status(text)
        self.view.show_wait(Wait(text, can_quit=True))

    def _load_ended(self) -> None:
        self._loads = max(0, self._loads - 1)
        if not self._loads:
            self.view.hide_wait()

    def _on_loaded(self, snap: CatalogSnapshot, resolved: Resolved | None = None) -> None:
        """`resolved`: what a load ahead resolved already (Resolved); else it is resolved now, on the dnf thread."""
        self.load_failed = False
        self._load_ended()  # first: what follows may show dialogs of its own
        keep = self.view.current_key()
        self.snapshot = snap
        self.view.set_reload_enabled(True)
        self.packages.set_rows(snap.rows, snap.basearch)
        if resolved is None and any(r.status is Status.UPGRADABLE for r in snap.rows):
            # after the list is up: the full upgrade resolve takes a few tenths of a second
            self.dnf.submit(self.catalog.blocked_upgrades,
                            lambda blocked: self._on_blocked(blocked) if self.snapshot is snap else None,
                            lambda e: None)  # without it every upgrade just looks installable, as before
        self.index = SearchIndex(snap.rows, snap.descriptions)
        self.narrowing = NarrowingSearch(self.index)
        self.key_index = {r.key: i for i, r in enumerate(snap.rows)}
        self.marker.set_snapshot(snap, check_groups=resolved is None)
        self.update_actions()
        self.catalog_loaded.emit(snap)
        self.view.show_catalog(snap)
        view, entry = self._restore_filter if self.filter is None else (
            self.sidebar.filter_view, self.sidebar.current_entry_id)
        self.other.sources = other_updates.installed()  # a transaction may have brought or removed one
        if view not in self.sidebar.views():
            view, entry = "status", "status:all"
        self.sidebar.set_snapshot(snap)
        self.sidebar.select(view, entry)  # emits filter_changed -> apply_filter
        if keep:
            self.view.select_key(keep)
        # a filter edited while this catalog was loading
        if self.custom_filters is not None:
            self.custom_filters.resolve_missing(lambda: self.sidebar.set_view(self.sidebar.current_view))
        if resolved is not None:  # last, as the answers of the resolves come after any other load
            if resolved.blocked is not None:
                self._on_blocked(resolved.blocked)
            if isinstance(resolved.groups, BaseException):
                self.marker.failed.emit(resolved.groups)
            else:
                self.marker.group_upgrades_found(snap, resolved.groups)

    def _on_error(self, e: BaseException) -> None:
        if isinstance(e, Cancelled):  # the window is closing: nothing to report
            return
        self.load_failed = True
        self._load_ended()
        self.update_actions()  # with the wait dialog gone
        self.view.set_reload_enabled(True)
        self.view.show_error(e)
        if self.snapshot is None:
            self.view.set_empty(empty_list.failed())
        self.ui.error("Kram", _("Could not load the package catalog:\n\n{error}").format(error=e))

    def _on_blocked(self, blocked: dict[tuple[str, str], str]) -> None:
        self.packages.set_blocked(blocked)
        self.details_loader.refresh_blocked()
        self.update_actions()
        if self.sidebar.current_view == "status":
            self.sidebar.refresh_counts()
        if self.filter is not None and self.filter.id == BLOCKED_ENTRY:  # restored before they were known
            self.apply_filter()

    def once_loaded(self, slot: Callable[[CatalogSnapshot], None]) -> None:
        """Call `slot` after the next load only."""
        def once(snap: CatalogSnapshot) -> None:
            self.catalog_loaded.disconnect(once)
            slot(snap)
        self.catalog_loaded.connect(once)

    # ---------------------------------------------------------------- filtering and searching

    # ---------------------------------------------------------------- Other Updates

    def shown_source(self) -> str | None:
        """The update source whose page the main area shows, if one is."""
        return other_updates.source_of(self.filter)

    def _installed_names(self) -> set[str]:
        """The installed packages' names, for what a source's item shadows (D24)."""
        snap = self.snapshot
        if snap is None:
            return set()
        if self._installed is None or self._installed[0] is not snap:
            self._installed = (snap, {r.name for r in snap.rows if r.installed_evr})
        return self._installed[1]

    def _source_page(self, source_id: str) -> other_updates.Page | None:
        """The page of the source the sidebar shows. Under "Marked", an update unmarked there stays listed until
        another entry is opened, like a package in "Marked": its box can be ticked again."""
        only = other_updates.marked_only(self.filter)
        page = self.other.page(source_id, only, keep=self._kept)
        if only and page is not None:
            self._kept = frozenset(r.id for r in page.rows)
        return page

    def _other_changed(self, source_id: str | None) -> None:
        self.sidebar.refresh_other()
        shown = self.shown_source()
        # the overview ("") lists every source's count: any of them changing changes it
        if shown is not None and (source_id is None or shown in ("", source_id)):
            page = self._source_page(shown)
            if page is not None:
                self.view.show_source(page)
                self.view.set_status(page.status)
        # a source turned on or off, checked or checking: Mark All Upgrades, Reload's arrow (SOURCES_RELOAD_MENU)
        self.update_actions()

    def _other_marks_changed(self, source_id: str | None) -> None:
        self._other_changed(source_id)

    def has_reload_menu(self) -> bool:
        """Whether Reload has an arrow: while an update source is on (SOURCES_RELOAD_MENU)."""
        return bool(self.other.ready_sources())

    def mark_all_upgrades(self) -> None:
        """Mark All Upgrades: the system's upgrades and every update of the sources that are on (D14)."""
        n = self.other.mark_all()
        more = ngettext("{n} update of other sources marked", "{n} updates of other sources marked", n).format(n=n)
        if self.snapshot is not None and self.snapshot.n_upgradable:
            self.marker.mark_all_upgrades(more if n else "")
        elif n:
            self.ui.status(more, STATUS_MESSAGE_MS)

    def mark_source_updates(self, source_id: str) -> None:
        """Mark All <Source> Updates: every update of that source alone."""
        m = self.other.manifest(source_id)
        n = self.other.mark_all(source_id)
        name = m.translate(m.name) if m is not None else source_id
        self.ui.status(ngettext("{n} update of {name} marked", "{n} updates of {name} marked", n).format(
            n=n, name=name), STATUS_MESSAGE_MS)

    def mark_upgrades_items(self) -> list[DynamicItem | str | None]:
        """Mark All Upgrades' arrow: the menu kram.app.actions.mark_upgrades_menu gives, then Mark All <Source>
        Updates for each source that is on (with nothing to mark, off)."""
        items: list[DynamicItem | str | None] = ["mark_upgrades", None, *(mark_upgrades_id(kind) for kind in UPGRADE_KINDS)]
        sources = self.other.ready_sources()
        if sources:
            items.append(None)
        for m in sources:
            name = m.translate(m.name)
            items.append(DynamicItem(_("Mark All {name} Updates").format(name=name),
                                     lambda i=m.id: self.mark_source_updates(i), enabled=self.other.has_updates_of(m.id),
                                     tip=_("Mark every update of {name}, and nothing else").format(name=name)))
        return items

    def reload_items(self) -> list[DynamicItem | None]:
        """Reload's arrow, while a source is on (nothing otherwise): Reload DNF alone, then Check for <Source> Updates
        for each such source. Reload itself does all of it."""
        sources = self.other.ready_sources()
        if not sources:
            return []
        free = self.snapshot is not None and not self.busy()
        items: list[DynamicItem | None] = [
            DynamicItem(_("Reload DNF"), lambda: self.refresh_metadata(sources=False), "view-refresh", free,
                        _("Refresh the repositories' metadata and reload the package catalog, without the update "
                          "sources")), None]
        for m in sources:
            name = m.translate(m.name)
            items.append(DynamicItem(_("Check for {name} Updates").format(name=name),
                                     lambda i=m.id: self.check_source(i),
                                     enabled=not self.busy() and not self.other.checking(m.id)))
        return items

    def unmark_all(self) -> None:
        self.marker.unmark_all()
        self.other.unmark_all()

    def _on_filter(self, entry: FilterEntry) -> None:
        was = self.shown_source()
        if self.filter is None or entry.id != self.filter.id:
            self._kept = frozenset()
        self.filter = entry
        if (source_id := other_updates.source_of(entry)) is not None:
            page = self._source_page(source_id)
            if page is not None:
                self.details_loader.clear()
                self.view.show_source(page)
                self.view.set_status(page.status)  # the last check's list: opening it runs nothing (D29)
            return
        if was is not None:
            self.view.show_source(None)
        self.packages.optional = entry.optional  # in italics: what installing the group leaves out
        if entry.query is not None:  # a search-history entry: re-run that search
            self.search.set_query(*entry.query)
            self.apply_filter()
            self.search.stop_history()  # already in the history; don't reorder the list under the cursor
            return
        self.apply_filter()

    def _candidates(self) -> list[int]:
        """Rows the sidebar filter lets in. Worked out again only for another filter entry or catalog: a keystroke
        used to run the predicate over every row (36 ms of a 45 ms keystroke here). Entries are rebuilt whenever
        what they count changes, except "Marked", which follows the marks as they are, and "Cannot be upgraded
        now", which fills in after the list: never cached."""
        entry, snap = self.filter, self.snapshot
        cached = self._candidates_cache
        if (cached is not None and cached[0] is entry and cached[1] is snap
                and entry.id not in ("status:marked", BLOCKED_ENTRY)):
            return cached[2]
        pred = entry.predicate
        found = [i for i, r in enumerate(snap.rows) if pred(r)]
        self._candidates_cache = (entry, snap, found)
        return found

    def apply_filter(self) -> None:
        """Sidebar filter, then search. Searches rank their results; an empty search uses the column sort."""
        if not self.snapshot or not self.filter or self.shown_source() is not None:
            return  # an update source's page is not filtered by the search
        self.search.cancel_pending()
        t0 = time.perf_counter()
        self._search_gen += 1
        candidates = self._candidates()
        text = self.search.text()
        mode = self.search.mode()
        if not text:
            self.search.stop_history()
            # a copy: the list keeps the list it is given, and this one is cached
            self._show(list(candidates), ranked=False, ms=(time.perf_counter() - t0) * 1000)
        elif mode.local:
            self._show(self.narrowing.search(text, mode, candidates), ranked=True,
                       ms=(time.perf_counter() - t0) * 1000)
            self.search.start_history()
        else:
            gen = self._search_gen
            allowed = set(candidates)
            lookup = self.catalog.search_provides if mode is Mode.PROVIDES else self.catalog.search_files
            if mode is Mode.PROVIDES and not self.catalog.capabilities_ready:
                self.view.set_status(_("Searching “{text}” ({mode}); the first search also indexes what packages "
                                       "provide…").format(text=text, mode=MODE_LABELS[mode]))
            else:
                self.view.set_status(_("Searching “{text}” ({mode})…").format(text=text, mode=MODE_LABELS[mode]))
            self._show_banner(None)  # the new search, not yet counted
            # not the empty list's last explanation, which was about another search
            self.view.set_empty(empty_list.message(self.view.status_text()))

            def done(keys):
                if keys is None or gen != self._search_gen:
                    return
                everywhere = [i for k in keys if (i := self.key_index.get(k)) is not None]
                found = [i for i in everywhere if i in allowed]
                self._show(self.index.rank_keys(found), ranked=True, ms=(time.perf_counter() - t0) * 1000,
                           found_in_all=len(everywhere))
                self.search.start_history()
            # the dnf thread takes jobs one after the other: a search typed over by then is skipped, not run for nothing
            self.dnf.submit(lambda: lookup(text) if gen == self._search_gen else None, done, self._on_search_failed)

    def _on_search_failed(self, e: BaseException) -> None:
        """A Provides or file search that failed: the catalog itself is fine, so only the search says so."""
        self.ui.status(_("Search failed: {error}").format(error=e), LONG_MESSAGE_MS)

    def _show(self, visible: list[int], ranked: bool, ms: float, found_in_all: int | None = None) -> None:
        # switch the header between "ranked" (no indicator) and the user's column sort without
        # triggering a sort of the old rows; set_visible sorts the new ones
        if ranked or self.packages.sort_column is None:
            self.view.show_sort(None if ranked else self.user_sort)
            if ranked:
                self.packages.sort(-1)
            else:
                self.packages.set_sort_column(self.user_sort)
        keep = self.view.current_key()
        self.packages.set_visible(visible, ranked=ranked)
        self._last_count = len(visible)
        self.update_status(len(visible), ms)
        if not visible:
            self.details_loader.clear()
            self.view.set_empty(empty_list.explain(self._why_empty(found_in_all)))
        elif ranked:  # best match first: select it rather than keeping an old selection
            self.view.select_first(to_top=True)
        elif not (keep and self.view.select_key(keep, scroll=True)):
            self.view.select_first(to_top=False)

    def _why_empty(self, found_in_all: int | None) -> empty_list.EmptyList:
        """What the empty list says. The searches over all packages or descriptions run only when it is empty, and
        narrow as the user types on, as the search itself does (`found_in_all`: an async search counted them)."""
        entry, text, mode = self.filter, self.search.text(), self.search.mode()
        in_all = entry.id == "status:all" or entry.query is not None  # a search-history entry lets every row in
        wider = self._wider_searches
        if wider is None or wider[0] is not self.index:
            wider = self._wider_searches = (self.index, NarrowingSearch(self.index), NarrowingSearch(self.index))
        _index, everywhere, descriptions = wider
        everything = range(len(self.snapshot.rows))
        if text and not in_all and found_in_all is None:
            found_in_all = len(everywhere.search(text, mode, everything)) if mode.local else 0
        in_descriptions = 0
        if text and mode < Mode.DESCRIPTION and self.index.descriptions and not (found_in_all and not in_all):
            in_descriptions = len(descriptions.search(text, Mode.DESCRIPTION, self._candidates()))
        return empty_list.EmptyList(entry.label, in_all, text, file_search=mode is Mode.FILE,
                                    found_in_all=found_in_all or 0, found_in_descriptions=in_descriptions,
                                    missing_repos=len(self.snapshot.unavailable_repos),
                                    hint=EMPTY_HINTS.get(entry.id, ""))

    def empty_link(self, link: str) -> None:
        """A link of the empty list (kram.app.empty_list)."""
        if link == empty_list.ALL:
            self.sidebar.select("status", "status:all")  # the search stays and runs in "All"
        elif link == empty_list.DESCRIPTIONS:
            self.search.set_mode(Mode.DESCRIPTION)  # searches again
        elif link == empty_list.RELOAD:
            self.refresh_metadata()
        elif link == empty_list.REPOS:
            self.open_repos()
        elif link == empty_list.RETRY:
            self.reload()

    def user_sorted(self, column: int, descending: bool) -> None:
        """The user clicked a column header (a negative column: the indicator was cleared for ranked results)."""
        if column >= 0:
            self.user_sort = (column, descending)

    def _on_search_enter(self) -> None:
        self.apply_filter()
        if not self.search.mode().local:
            return  # async: remembered when results arrive (timer started in done())
        self._remember_search()

    def _remember_search(self) -> None:
        self.search.stop_history()
        if text := self.search.text():
            self.sidebar.add_search(text, int(self.search.mode()), self._last_count)

    def update_status(self, shown: int | None = None, ms: float | None = None) -> None:
        s = self.snapshot
        if s is None:
            return
        if (source_id := self.shown_source()) is not None:  # the source's own line (its count, its marks)
            if (page := self._source_page(source_id)) is not None:
                self.view.set_status(page.status)
            return
        self.view.show_counts(s, len(self.packages) if shown is None else shown, *self.packages.marks.counts(), ms)
        self._show_banner(len(self.packages) if shown is None else shown)

    def _show_banner(self, count: int | None) -> None:
        if self.shown_source() is not None:
            self.view.show_search_banner(None)
            return
        entry, text, mode = self.filter, self.search.text(), self.search.mode()
        history = entry is not None and entry.query == (text, int(mode))
        scope = None if history or entry is None else entry.label
        self.view.show_search_banner(search_banner(text, mode, scope, count))

    def clear_search(self) -> None:
        """The band's Clear: the whole sidebar entry again, at once. An entry of Search results is only its search,
        so clearing it goes to All."""
        self.search.clear(quietly=True)
        if self.filter is not None and self.filter.query is not None:
            self.sidebar.select("status", "status:all")
        self.apply_filter()

    # ---------------------------------------------------------------- selection, details and links

    def current_changed(self, row: PkgRow | None) -> None:
        if row is not None:
            self.details_loader.follow(row)

    def follow_link(self, kind: str, value: str) -> None:
        """A link in the details: "pkg" (name.arch) or "dep" (a requirement: go to what provides it)."""
        if kind == "pkg":
            name, _sep, arch = value.rpartition(".")
            self.navigate((name, arch))
        else:
            self.dnf.submit(lambda: self.catalog.find_provider(value),
                            lambda key: self.navigate(key) if key else self.ui.status(
                                _("Nothing provides “{what}”").format(what=value), STATUS_MESSAGE_MS),
                            lambda e: self.ui.status(
                                _("Could not look up “{what}”: {error}").format(what=value, error=e),
                                LONG_MESSAGE_MS))

    def navigate(self, key: tuple[str, str] | None, remember: bool = True) -> None:
        if not key:
            return
        if remember and (cur := self.view.current_key()) and cur != key:
            self.history.append(cur)
        if self.view.select_key(key):
            return
        # not visible under the current filter: fall back to "All" with no search
        self.search.clear(quietly=True)
        self.sidebar.select("status", "status:all")
        if not self.view.select_key(key):
            self.ui.status(_("Package {name} not found in the catalog").format(name=f"{key[0]}.{key[1]}"),
                           STATUS_MESSAGE_MS)

    def go_back(self) -> None:
        if self.history:
            self.navigate(self.history.pop(), remember=False)

    def copy_names(self) -> None:
        self.ui.copy_text(" ".join(r.name for r in self.view.selected_rows()))

    def copy_nevras(self) -> None:
        self.ui.copy_text(" ".join(f"{r.name}-{r.installed_evr or r.candidate_evr}.{r.arch}"
                                   for r in self.view.selected_rows()))

    def downgrade_items(self) -> list[DynamicItem]:
        rows = self.view.selected_rows()
        row = rows[0] if len(rows) == 1 else None
        details = self.details_loader.details_of(row.key) if row is not None else None
        return downgrade_items(row, details, lambda evr: self.mark_selected(Action.DOWNGRADE, evr))

    def sidebar_menu(self, entry: FilterEntry | None) -> list[DynamicItem | str | None]:
        """The sidebar's context menu for `entry`: dynamic items, action ids (kram.app.actions), None for a
        separator."""
        if (source_id := other_updates.source_of(entry)) is not None:
            return self._source_menu(source_id)
        items: list[DynamicItem | str | None] = []
        if entry is not None and entry.group and (group := self.marker.group(entry.group)) is not None:
            items += [*group_menu(group, busy=self.busy(), run=self.change_group), None]
        if entry is not None and entry.id == "status:unneeded":
            items += ["mark_unneeded", None]
        if entry is not None and entry.id in UPGRADE_ENTRY_MARKS:
            items += [*UPGRADE_ENTRY_MARKS[entry.id], None]
        if entry is not None and entry.id == "status:bugfix":
            items += [DynamicItem(_("Mark Bug Fix Upgrades"), lambda: self.marker.mark_upgrades_where(entry.predicate),
                                  enabled=bool(entry.count),
                                  tip=_("Mark the upgrades this entry lists, the ones with a bug fix advisory")), None]
        if entry is not None and (repo_id := self.enabled_repo(entry)) is not None:
            items += [DynamicItem(_("Refresh Metadata"), lambda: self.refresh_repo_metadata(repo_id), "view-refresh",
                                  not self.busy()), None]
        if self.custom_filters is not None:
            items += self.custom_filters.menu_items(entry)
        if self.sidebar.current_view == "search":
            if entry is not None and entry.query is not None:
                text, mode = entry.query
                items.append(DynamicItem(_("Remove from History"), lambda: self.sidebar.remove_search(text, mode),
                                         "edit-delete"))
            items += [DynamicItem(_("Clear Search History"), self.sidebar.clear_history, "edit-clear-history",
                                  bool(self.sidebar.history)), None]
        return items + ["new_filter", "filters"]

    def _source_menu(self, source_id: str) -> list[DynamicItem | str | None]:
        """An entry of Other Updates: its settings, not the filters', which do not apply to a source's list. "Other
        Updates" itself opens the Update Sources page."""
        if not source_id:
            return [DynamicItem(_("Update Sources Settings…"),
                                lambda: self.view.open_preferences(preferences.UPDATE_SOURCES), "configure")]
        m = self.other.manifest(source_id)
        name = m.translate(m.name) if m is not None else source_id
        page = self.other.page(source_id)
        if page is not None and page.setup:  # needs setup: straight to what it waits for
            return [DynamicItem(_("Configure…"), lambda: self.view.open_preferences(
                preferences.SOURCE_PAGE + source_id, page.setup_key), "configure")]
        return [DynamicItem(_("{name} Settings…").format(name=name),
                            lambda: self.view.open_preferences(preferences.SOURCE_PAGE + source_id), "configure")]

    def enabled_repo(self, entry: FilterEntry) -> str | None:
        """The repo id of a sidebar repository entry, if that repository is enabled."""
        if not entry.id.startswith("repo:") or self.snapshot is None:
            return None
        repo_id = entry.id.removeprefix("repo:")
        return repo_id if any(r.id == repo_id and r.enabled for r in self.snapshot.repos) else None

    # ---------------------------------------------------------------- marking

    def busy(self) -> bool:
        """A helper request runs, or the marks are being resolved for review: nothing else may start meanwhile."""
        return self.helper.busy or self._reviewing or (self._source_run is not None and self._source_run.running)

    def can_open_file(self) -> bool:
        """Not while another dialog or a transaction is running: a dropped file or a stray shortcut then does
        nothing, whatever the toolkit's modality lets through."""
        return self.snapshot is not None and not self.busy() and not self.ui.is_modal_open()

    def update_actions(self, *_args) -> None:
        snap = self.snapshot
        state = action_state(
            self.view.selected_rows(), catalog=snap is not None, n_upgradable=snap.n_upgradable if snap else 0,
            marks=self.packages.marks, blocked=self.packages.blocked, busy=self.busy(),
            upgrades_of_kind={kind: bool(self.marker.upgrades_of(kind)) for kind in UPGRADE_KINDS},
            unneeded=bool(self.marker.unneeded), can_open_file=self.can_open_file())
        # the update sources' updates and marks (S7b): marked with Mark All Upgrades, unmarked with Unmark All
        if snap is not None and self.other.has_updates():
            state.enabled["mark_upgrades"] = state.enabled["mark_upgrades_menu"] = True
        if self.other.marked_count():
            state.enabled["unmark_all"] = True
            state.enabled["apply"] = not self.busy()  # with the sources' marks alone too
        self.view.apply_actions(state, snap is not None, self.busy())

    def _marks_changed(self, keys) -> None:
        self.packages.marks_changed(keys)
        self.update_actions()
        self.update_status()
        if self.sidebar.current_view == "status":
            self.sidebar.refresh_marked_count()

    def mark_selected(self, action: Action, evr: str = "") -> None:
        self.marker.mark(self.view.selected_rows(), action, evr)

    def unmark_selected(self) -> None:
        self.marker.unmark(self.view.selected_rows())

    def save_marks(self) -> None:
        def saved(path: str) -> None:
            n = len(self.packages.marks)
            self.ui.status(ngettext("{n} marking saved to {path}", "{n} markings saved to {path}", n)
                           .format(n=n, path=path), STATUS_MESSAGE_MS)
        save_markings(self.ui, self.packages.marks, saved)

    def read_marks(self) -> None:
        ask_markings_file(self.ui, self.marker.read_file)

    def export_csv(self) -> None:
        title = _("Export List as CSV")
        folder = settings.get("export/dir", str(Path.home()))

        def chosen(path: str | None) -> None:
            if not path:
                return
            rows = self.packages.shown_rows()  # in the order shown
            try:
                with open(path, "w", encoding="utf-8", newline="") as out:
                    n = write_csv(out, rows, self.packages.marks)
            except OSError as e:
                self.ui.error(title, _("Could not save {path}:\n\n{error}").format(path=path, error=e.strerror or e))
                return
            settings.set("export/dir", str(Path(path).parent))
            self.ui.status(ngettext("{n} package exported to {path}", "{n} packages exported to {path}", n)
                           .format(n=n, path=path), STATUS_MESSAGE_MS)
        self.ui.choose_save_file(title, str(Path(folder) / "kram-packages.csv"),
                                 _("CSV files (*.csv);;All files (*)"), chosen)

    def set_version_lock(self, lock: bool) -> None:
        """Lock the selected installed packages to their installed versions (`dnf5 versionlock add`), or remove
        their locks. A configuration change, not a transaction: it runs at once, and the catalog reloads after it."""
        if self.busy():
            return
        rows = self.view.selected_rows()
        names = sorted({r.name for r in rows if (r.installed and not r.locked if lock else r.locked)})
        if not names:
            return
        if lock:
            # the lock leaves no other version to go to: drop the marks that would need one, and say so
            wanted = set(names)
            moving = [r for r in self.snapshot.rows if r.name in wanted and (m := self.packages.marks.get(r.key))
                      and m.action in (Action.UPGRADE, Action.DOWNGRADE)]
            if moving:
                self.marker.unmark(moving)
                self.ui.status(ngettext(
                    "{n} upgrade or downgrade unmarked: the version lock keeps the installed version",
                    "{n} upgrades or downgrades unmarked: the version lock keeps the installed versions",
                    len(moving)).format(n=len(moving)), LONG_MESSAGE_MS)
            title = ngettext("Locking the version of {n} package", "Locking the versions of {n} packages", len(names))
        else:
            title = ngettext("Unlocking the version of {n} package", "Unlocking the versions of {n} packages",
                             len(names))
        self.run_helper_and_reload({"op": "versionlock", "action": "add" if lock else "delete", "names": names},
                                   title.format(n=len(names)))

    # ---------------------------------------------------------------- applying

    def apply(self) -> None:
        """Review the marked changes, then run them: the packages' first, then the update sources' (S8, D9)."""
        if self.busy():
            return
        jobs = self.other.apply_jobs()
        if not len(self.packages.marks):
            if jobs and self.snapshot is not None:
                self._on_preview(no_packages(), {}, marked=True, jobs=jobs)
            return
        rows = {r.key: r for r in self.snapshot.rows}
        self._review({"op": "transaction", **self.packages.marks.request(rows)}, marked=True,
                     keys=frozenset(self.packages.marks.keys()), jobs=jobs)

    def change_group(self, group: GroupInfo, action: Action, optional: bool = False) -> None:
        """Install, upgrade or remove a comps group or environment at once, after the review. Only that: the marks
        stay for a later Apply (a reload drops the ones it has carried out)."""
        if self.busy():
            return
        self._review({"op": "transaction", **group_request(group, action, optional)}, marked=False)

    def _review(self, request: dict, marked: bool, keys: frozenset = frozenset(), jobs: list | None = None) -> None:
        """Resolve `request`, show what it does, run it if the user agrees. `marked`: it is the marked changes, which
        are the ones with `keys` (the marks when the request was built): only those are unmarked afterwards. `jobs`:
        the update sources' marked updates (kram.app.source_apply.SourceJob), run after it."""
        self._reviewing = True
        self.update_actions()
        self.view.set_status(_("Resolving dependencies…"))
        self._resolve_waiting(lambda: self.catalog.resolve(request),
                              lambda p: self._on_preview(p, request, marked, keys=keys, jobs=jobs),
                              self._on_review_failed)

    def _resolve_waiting(self, job: Callable, done: Callable, failed: Callable) -> None:
        """A job of the dnf thread that resolves dependencies, behind the wait dialog."""
        self.view.show_wait(Wait(_("Resolving dependencies…")), lambda: self.dnf.submit(job, done, failed))

    def _on_review_failed(self, e: BaseException) -> None:
        self.view.hide_wait()
        self._reviewing = False
        self.update_status()
        self.update_actions()
        self.ui.error("Kram", _("Could not resolve the changes:\n\n{error}").format(error=e))

    def _on_preview(self, preview: TransactionPreview, request: dict, marked: bool = True,
                    can_skip: bool | None = None, keys: frozenset = frozenset(), jobs: list | None = None) -> None:
        """`can_skip` (an undo that cannot be done whole): whether leaving out what is unavailable would work; None
        until that has been tried. `request` {}: no package changes, the update sources' `jobs` alone."""
        self.view.hide_wait()
        self._reviewing = False
        self.update_status()
        self.update_actions()
        if not preview.ok and request.get("revert") and not request.get("skip_unavailable") and can_skip is None:
            # offer the partial undo only when it resolves: when the transaction cannot be reverted for another
            # reason (its environment was removed since), it would fail the same way
            partial = {**request, "skip_unavailable": True}
            self._reviewing = True
            self.update_actions()
            self._resolve_waiting(lambda: self.catalog.resolve(partial, sizes=False).ok,
                                  lambda ok: self._on_preview(preview, request, marked, ok, keys),
                                  lambda _e: self._on_preview(preview, request, marked, False, keys))
            return
        if not preview.ok:
            if marked and not request.get("revert"):
                self._check_conflicts(preview, request, keys)
            else:
                self._cannot_apply(preview, request, marked, can_skip)
            return

        def resolve(req, done, failed):
            self.dnf.submit(lambda: self.catalog.resolve(req, sizes=False), done, failed)

        jobs = jobs or []

        def reviewed(final: dict | None) -> None:
            if final is None:
                return
            sources = self.other.apply_run(jobs) if jobs else None
            if not final:  # nothing for dnf to do: the update sources alone
                if marked and keys:  # the marked changes were in place already
                    self.marker.unmark([r for r in self.snapshot.rows if r.key in keys])
                self.run_helper(None, _("Applying changes"), lambda _result: None, sources=sources)
                return

            def ran(result: dict | None) -> None:
                if final.get("download_only"):
                    return
                if result is not None and marked:
                    # the marks added since the request was built stay; a failed run keeps all of them, and the
                    # reload drops those that no longer apply
                    self.marker.unmark([r for r in self.snapshot.rows if r.key in keys])
                if result is not None and self._removes_front_end(final):
                    self._front_end_removed()

            def reloads(ok: bool) -> bool:
                # even after a failure: part of the change may have happened; not after removing the running front
                # end: Kram closes then, and its code is gone
                return not final.get("download_only") and not (ok and self._removes_front_end(final))
            self.run_helper(final, _("Applying changes"), ran, sources=sources, reload=reloads)
        self.view.review_changes(preview, request, self.snapshot.basearch, resolve, reviewed,
                                 sources=source_sections(jobs, self.other.versions(jobs)))

    def _check_conflicts(self, preview: TransactionPreview, request: dict, keys: frozenset) -> None:
        """The marked changes do not resolve: if installed packages that conflict with them are all that stands in
        the way, offer to mark those for removal too, as Synaptic does, and review again; else say why it fails."""
        self._reviewing = True
        self.update_actions()

        def found(conflicting: list[tuple[str, str]]) -> None:
            self.view.hide_wait()
            self._reviewing = False
            self.update_status()
            self.update_actions()
            rows = {r.key: r for r in self.snapshot.rows} if self.snapshot else {}
            marks = self.packages.marks
            if frozenset(marks.keys()) != keys:
                return  # the marks changed meanwhile: the next Apply resolves them afresh
            extra = [rows[k] for k in conflicting if k in rows and k not in marks]
            if not extra:
                self._cannot_apply(preview, request, True, None)
                return
            info = ", ".join(sorted(r.name for r in extra))
            if any(r.name == self.front_package for r in extra):
                info += "\n\n" + _("This removes the front end of Kram you are using ({package}). Kram closes after "
                                    "the changes are applied; start it again.").format(package=self.front_package)
            question = Question(
                _("Conflicting packages"),
                ngettext("{n} installed package conflicts with the marked changes and has to be removed for them:",
                         "{n} installed packages conflict with the marked changes and have to be removed for them:",
                         len(extra)).format(n=len(extra)),
                (CANCEL, Button("mark", _("Mark for Removal"), "accept")), informative=info,
                details="\n".join(preview.problems), default="mark", icon="warning")

            def answered(answer: str | None) -> None:
                if answer != "mark" or frozenset(marks.keys()) != keys:
                    return
                for r in extra:
                    marks.set(r, Action.REMOVE)
                self.marker.changed.emit([r.key for r in extra])
                self.apply()  # the review of everything, conflicting removals included
            self.ui.ask(question, answered)

        def failed(_e: BaseException) -> None:
            self.view.hide_wait()
            self._reviewing = False
            self.update_status()
            self.update_actions()
            self._cannot_apply(preview, request, True, None)
        self._resolve_waiting(lambda: self.catalog.conflict_removals(request), found, failed)

    def _removes_front_end(self, request: dict) -> bool:
        package = self.front_package
        return bool(package) and any(s == package or s.startswith(package + ".") for s in request.get("remove", ()))

    def _front_end_removed(self) -> None:
        """The transaction removed the running front end: its code is gone, so Kram does not reload but closes."""
        question = Question("Kram", _("The changes are applied. They removed the front end of Kram you are using "
                                      "({package}), so Kram closes now. Start it again.").format(
                                package=self.front_package), (OK,), icon="info")
        self.ui.ask(question, lambda _answer: self.view.quit())

    def _cannot_apply(self, preview: TransactionPreview, request: dict, marked: bool, can_skip: bool | None) -> None:
        info = preview.problems[0][:500]
        buttons = []
        if can_skip:
            info += "\n\n" + _("Undoing the whole transaction needs versions the repositories no longer have. "
                               "What is still possible can be undone without them.")
            buttons.append(Button("skip", _("Undo What Is Possible…")))
        if preview.versionlock:
            info += "\n\n" + _("They need a version the version lock excludes. Unlock the package "
                               "(Package → Unlock Version) or unmark the change.")
            buttons.append(Button("locked", _("Show Locked Packages")))
        question = Question(_("Cannot apply changes"),
                            _("The marked changes cannot be carried out. Unmark or change them.") if marked else
                            _("This change cannot be carried out."),
                            (*buttons, OK), informative=info, details="\n".join(preview.problems), icon="warning")

        def answered(answer: str | None) -> None:
            if answer == "locked":
                self.search.clear()
                self.sidebar.select("status", "status:locked")
            elif answer == "skip":
                self._review({**request, "skip_unavailable": True}, marked=False)
        self.ui.ask(question, answered)

    # ---------------------------------------------------------------- the helper

    def run_helper(self, request: dict | None, title: str, done: Callable[[dict | None], None] | None = None,
                   sources: SourceRun | None = None, reload: Callable[[bool], bool] | None = None) -> None:
        """Run a helper request with its progress; `done(final event or None)` after it. `sources`: the update
        sources' updates, run after it went well, in the same progress; `request` None: those alone.

        `reload(ok)`: whether the catalog is loaded again after the run (`ok`: the helper's request went well).
        It is asked once the run is over, while the progress still shows the outcome: the load starts then
        (_start_preload), and the reload after `done` takes it over. A progress that never says the run is over
        (it did not start) is asked when it has closed, and the catalog loads then. The load belongs to this run
        alone: nothing else takes it over."""
        self.view.set_apply_enabled(False)
        self.view.set_reload_enabled(False)
        self._preload = None

        def ended(ok: bool) -> None:
            if reload is not None and reload(ok):
                self._start_preload()

        def finished(result: dict | None) -> None:
            self.view.set_reload_enabled(True)
            self.update_actions()
            notifier_control.recheck()  # even after a failure: the metadata may have been refreshed
            if done is not None:
                done(result)  # first: Apply unmarks what it applied by the old catalog's rows
            if self._preload is not None or (reload is not None and reload(result is not None)):
                self.reload()
        self._source_run = sources
        self.view.run_helper(request, title, finished, sources=sources, ended=ended)

    def run_helper_and_reload(self, request: dict, title: str,
                              done: Callable[[bool], None] | None = None) -> None:
        """Even after a failure: part of the change may have happened."""
        self.run_helper(request, title, lambda result: done is not None and done(result is not None),
                        reload=always)

    def refresh_metadata(self, *, sources: bool = True) -> None:
        """Reload: the repositories' metadata, the catalog and (`sources`) the update sources that are on. Keyword
        only: Qt gives a slot its `checked` as the first argument."""
        if self.busy():
            return

        # the update sources that are on are checked after the repositories, in the same window (D23); the catalog
        # loads even after a failure: some repositories may have been refreshed
        self.run_helper({"op": "refresh"}, _("Refreshing metadata"), lambda _result: self.refreshed.emit(),
                        sources=self.other.check_run() if sources else None, reload=always)

    def check_source(self, source_id: str) -> None:
        """Check for <Source> Updates: that source alone, in the progress window with its log (SOURCES_RELOAD_LOG)."""
        if self.busy() or (run := self.other.check_run([source_id])) is None:
            return
        name = run.jobs[0].name
        self.run_helper(None, _("Checking {source} for updates").format(source=name), sources=run)

    def refresh_repo_metadata(self, repo_id: str) -> None:
        if self.busy():
            return
        self.run_helper({"op": "refresh", "repos": [repo_id]}, _("Refreshing metadata"), reload=always)

    def clean_cache(self, target: str, done: Callable[[], None] | None = None) -> None:
        """Clean a system cache with the helper (kram.app.cache); `done()` after it, whatever came of it."""
        request = {"op": "clean_cache", "target": target}
        if target == "dnf_metadata":
            self.run_helper_and_reload(request, _("Downloading metadata again"), lambda _ok: done and done())
        else:
            self.run_helper(request, _("Cleaning the package cache"), lambda _result: done and done())

    # ---------------------------------------------------------------- repositories

    def open_repos(self) -> None:
        if not self.snapshot or self.busy():
            return
        self.repos_data(self.snapshot, lambda data: self.view.show_repos(data, self._repos_chosen))

    def repos_data(self, snap: CatalogSnapshot, done: Callable[[ReposData], None]) -> None:
        """What the Repositories dialog shows for `snap`, read on the dnf thread; `done(data)` on the main thread."""
        paths = [r.file_path for r in snap.repos]

        def ready(result) -> None:
            counts, owners = result
            done(ReposData(snap.repos, counts, owners, Counter(r.origin_repo for r in snap.rows),
                           Counter(r.from_repo_id for r in snap.rows if r.installed), self.mirror_variables(snap)))
        self.dnf.submit(lambda: (self.catalog.repo_package_counts(), system_backend().file_owners(paths)), ready,
                        lambda e: self.ui.warn("Kram", _("Could not read the repositories:\n\n{error}").format(
                            error=e)))

    def _repos_chosen(self, choice: ReposChoice | None) -> None:
        if choice is None:
            return
        if choice.show_repo:
            self.show_repo_packages(choice.show_repo)
        elif choice.changes:
            self.run_helper_and_reload({"op": "repo_set_enabled", "repos": choice.changes}, _("Changing repositories"))

    def remove_repos(self, repo_ids: list[str]) -> None:
        """Remove repositories, from the Repositories dialog: it stays open and shows the list after the reload."""
        n = len(repo_ids)
        self.run_helper_and_reload({"op": "repo_remove", "repos": list(repo_ids)},
                                   ngettext("Removing {n} repository", "Removing {n} repositories", n).format(n=n))

    def mirror_variables(self, snap: CatalogSnapshot | None = None) -> dict[str, str]:
        snap = snap or self.snapshot
        return {"releasever": snap.releasever, "basearch": snap.basearch} if snap else {}

    def open_mirrors(self, repo_id: str) -> None:
        """The mirrors dialog of a repository, over the Repositories dialog, which stays open."""
        repo = next((r for r in self.snapshot.repos if r.id == repo_id), None) if self.snapshot else None
        source = system_backend().mirror_source(repo, self.mirror_variables()) if repo else None
        if source is None or self.busy():
            return
        self.view.show_mirrors(repo, source, self.snapshot.fastestmirror, self.apply_mirror_choice)

    def mirror_state(self, snap: CatalogSnapshot, repo_id: str) -> tuple[MirrorSource, bool] | None:
        """(where `repo_id` takes its mirrors from, dnf's fastestmirror) in `snap`; None if it has no mirrors now."""
        repo = next((r for r in snap.repos if r.id == repo_id), None)
        source = system_backend().mirror_source(repo, self.mirror_variables(snap)) if repo else None
        return (source, snap.fastestmirror) if source is not None else None

    def apply_mirror_choice(self, choice: MirrorChoice) -> None:
        """Run a choice of the Mirrors dialog, which stays open; the reload then shows it the new state."""
        if not choice.repo and choice.fastestmirror is None:
            return
        request: dict = {"op": "mirrors"}
        if choice.repo:
            request["pin"] = {"repo": choice.repo, "baseurl": choice.baseurl}
        if choice.fastestmirror is not None:
            request["fastestmirror"] = choice.fastestmirror
        title = _("Changing the mirror") if choice.repo else _("Changing the mirror settings")
        self.run_helper_and_reload(request, title)

    def show_repo_packages(self, repo_id: str) -> None:
        """The repository's entry of the Origin filters, with the search cleared."""
        self.search.clear()
        self.sidebar.select("origin", f"repo:{repo_id}")

    # ---------------------------------------------------------------- undo

    def undo_transaction(self, tid: int, rows, close_history: Callable[[], None]) -> None:
        """Mark the changes that undo transaction `tid` (its `rows` from the history), show them in the Marked list
        and say what cannot be undone; `close_history` once they are marked."""
        if not rows or self.snapshot is None or self.busy():
            return
        if any(r.change is Change.UNREADABLE for r in rows):
            # which groups changed is not known: an undo could leave some of them recorded as installed
            self.ui.warn(_("Undo Transaction {id}").format(id=tid),
                         _("The groups this transaction changed could not be read."))
            return
        if changes_comps(rows):
            # groups are not marked, and package marks alone would leave the groups recorded as installed:
            # `dnf5 history undo`, after the review
            self._review({"op": "transaction", "revert": [tid]}, marked=False)
            return
        snap = self.snapshot

        def done(states) -> None:
            if self.snapshot is not snap:
                return  # reloaded meanwhile: the states may be out of date
            steps, problems = plan_undo(rows, states)
            failed = self.marker.mark_undo(steps)
            problems += [UndoProblem(f"{s.key[0]}.{s.key[1]}", _("cannot be marked")) for s in failed]
            marked = [s for s in steps if s not in failed]
            close_history()
            if marked:
                self.search.clear(quietly=True)
                self.sidebar.select("status", "status:marked")
                self.apply_filter()  # already on Marked: the list shows the new marks too
            self._report_undo(tid, marked, problems)
        self.dnf.submit(lambda: self.catalog.package_states({r.key for r in rows}), done, self._on_undo_failed)

    def _on_undo_failed(self, e: BaseException) -> None:
        self.ui.warn(_("Undo Transaction"), _("Could not read what the transaction changed:\n\n{error}").format(
            error=e))

    def _report_undo(self, tid: int, marked: list[UndoStep], problems: list[UndoProblem]) -> None:
        title = _("Undo Transaction {id}").format(id=tid)
        text = ngettext("{n} change marked to undo transaction {id}.", "{n} changes marked to undo transaction {id}.",
                        len(marked)).format(n=len(marked), id=tid)
        others = [_("{package}: installs {version}, {old} is no longer in the repositories").format(
                      package=f"{s.key[0]}.{s.key[1]}", version=s.evr, old=s.instead_of)
                  for s in marked if s.instead_of]
        if not problems and not others:
            if marked:
                self.ui.status(text + " " + _("Review them, then apply."), LONG_MESSAGE_MS)
            return
        if not marked:
            text = _("Nothing of transaction {id} can be undone.").format(id=tid)
        lines = [f"{p.package}: {p.why}" for p in problems]
        info = []
        if problems:
            info.append(ngettext("{n} package cannot be undone:", "{n} packages cannot be undone:",
                                 len(problems)).format(n=len(problems)) + "\n" + "\n".join(lines[:12])
                        + ("\n…" if len(lines) > 12 else ""))
        if others:
            info.append(ngettext("{n} package comes back in another version:",
                                 "{n} packages come back in another version:", len(others)).format(n=len(others))
                        + "\n" + "\n".join(others[:6]) + ("\n…" if len(others) > 6 else ""))
        (self.ui.info if marked else self.ui.warn)(title, text, "\n\n".join(info), "\n".join(lines + others))
