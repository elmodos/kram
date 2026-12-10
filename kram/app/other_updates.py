"""Other Updates: the update sources in the sidebar and the list of a source's updates (UPDATE_SOURCES.md S7; D11,
D16, D21, D22, D24, D25).

As soon as a source is installed (D21), the Status view ends with an entry "Other Updates" and, as its children, an
entry per installed source that is on (D25) with its count; one that is off is not listed, so a source the user keeps
off adds nothing to the sidebar. Choosing a source shows, in place of the package list, its list (its rows, the three
fixed columns and its own, sorted by their type); choosing "Other Updates" itself shows every installed source as a
card: its count or its state, what it does, Turn On or Settings… (`Page.cards`). Toolkit-free: each front end draws
the `Page`.

The counts come from Kram's record of each source's last check (`kram.sources.state`) at start; a source's list,
when it is first opened in a run, and every source that is on, on Reload, are checked again in a thread of their own
with the trigger `user` (D22, D23). Nothing of a source that is off ever runs (D20), nor of one that needs setup (a
required setting empty, SOURCES_PROTOCOL.md §2): its entry and page say so, and its last check is not counted.
"""
import json
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from ..core.evr import evr_cmp
from ..core.filters import FilterEntry
from ..core.mainloop import Post, Signal
from ..core.settings import store as settings
from ..i18n import _, ngettext
from ..sources import client, config, context, state, validate
from ..sources.manifest import Column, Manifest, load_all
from . import preferences
from .columns import human_size
from .source_apply import SourceJob, SourceRun

ENTRY_PREFIX = "source:"
PARENT_ID = ENTRY_PREFIX  # "Other Updates" itself: the source "" (`source_of`), its page the overview
MARKED_PREFIX = "status:marked:"  # a child of "Marked": the marked updates of one source (SOURCES_MARKED_NODES)
# a puzzle piece (D16): Breeze has the first, Adwaita and Papirus the second
VIEW_ICON_NAMES = ("plugins-symbolic", "application-x-addon-symbolic")
SOURCE_ICON_FALLBACK = ("application-x-addon", "package-x-generic")
SEEN_KEY = "sidebar/sources_seen"  # the installed sources the user has seen in the sidebar: state, not a setting
FIXED = (Column("name", _("Name"), "text"), Column("installed", _("Installed"), "version"),
         Column("available", _("Available"), "version"))


def entry_id(source_id: str) -> str:
    return ENTRY_PREFIX + source_id


def source_of(entry: FilterEntry | str | None) -> str | None:
    """The source an entry of Other Updates stands for: "" for "Other Updates" itself; None for any other entry. A
    child of "Marked" stands for its source too (`marked_only`)."""
    ident = entry.id if isinstance(entry, FilterEntry) else entry
    if ident and ident.startswith(MARKED_PREFIX):
        return ident[len(MARKED_PREFIX):]
    return ident[len(ENTRY_PREFIX):] if ident and ident.startswith(ENTRY_PREFIX) else None


def marked_only(entry: FilterEntry | str | None) -> bool:
    """The entry is a child of "Marked": its page lists the marked updates of the source alone."""
    ident = entry.id if isinstance(entry, FilterEntry) else entry
    return bool(ident) and ident.startswith(MARKED_PREFIX)


def installed() -> list[Manifest]:
    """The installed sources that can be used, in the order of their names; incompatible ones are left to the
    settings window, which says why."""
    found = [m for m in load_all() if isinstance(m, Manifest)]
    return sorted(found, key=lambda m: m.translate(m.name).casefold())


# ---------------------------------------------------------------- cells

def cell_text(column: Column, value: object, manifest: Manifest | None = None) -> str:
    """A typed value as the list shows it (SOURCES_PROTOCOL.md §2: the source never formats a typed column)."""
    if value is None or value == "":
        return ""
    if column.type == "bytes":
        return human_size(value) if type(value) is int else ""
    if column.type == "bool":
        return _("Yes") if value is True else _("No") if value is False else ""
    if column.type == "enum":
        title = column.values.get(str(value), str(value))
        return manifest.translate(title) if manifest else title
    if column.type == "date":
        return _date(str(value))
    return str(value)


def _date(text: str) -> str:
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    return when.strftime("%Y-%m-%d") if "T" not in text else when.astimezone().strftime("%Y-%m-%d %H:%M")


def sort_key(column: Column, value: object):
    """What a column sorts by: numbers as numbers, dates by time, versions by rpm's rules (through `VersionKey`),
    text without case; an empty cell sorts first."""
    if value is None or value == "":
        return (0, "")
    if column.type == "bytes":
        return (1, value if type(value) is int else 0)
    if column.type == "bool":
        return (1, value is True)
    if column.type == "version":
        return (1, VersionKey(str(value)))
    if column.type == "date":
        return (1, str(value))  # ISO 8601 sorts as text
    return (1, str(value).casefold())


class VersionKey:
    """A version in rpm's order (`rpmvercmp`, SOURCES_PROTOCOL.md §2)."""
    __slots__ = ("text",)

    def __init__(self, text: str):
        self.text = text

    def __lt__(self, other: "VersionKey") -> bool:
        return evr_cmp(self.text, other.text) < 0

    def __eq__(self, other: object) -> bool:
        return isinstance(other, VersionKey) and evr_cmp(self.text, other.text) == 0


# ---------------------------------------------------------------- the list

@dataclass
class Row:
    id: str
    name: str
    icon: tuple[str, ...]
    cells: list[str]          # one per column of the page: name, installed, available, the source's own
    keys: list[object]        # what each column sorts by
    severity: str = "low"
    note: str = ""            # one line under the row (end of life, a rebase, a restart)
    warning: str = ""         # what it shadows among the installed system packages (D24)
    requires: list[str] = field(default_factory=list)
    marked: bool = False      # for its update (S7b): applied with the next Apply (S8)
    url: str = ""             # an https page about the update (protocol 1.1): Open Web Page in the row's menu


@dataclass
class Card:
    """An installed source on the overview: its line ("Flatpak: 12 updates", "Flatpak: off"), what it does, and its
    buttons: Turn On and Settings… while it is off, Configure… while it needs setup, Settings… otherwise."""
    source_id: str
    title: str
    icon: tuple[str, ...]
    description: str
    on: bool
    detail: str = ""          # off: what turning it on starts; needs setup: what it waits for
    setup: bool = False
    setup_key: str = ""       # needs setup: Configure… opens the settings at this field


@dataclass
class Page:
    """What the main area shows for an entry of Other Updates. The overview (`source_id` "") is the description and
    a card per installed source (`cards`)."""
    source_id: str
    name: str
    description: str
    on: bool
    overview: bool = False
    total: int = 0            # the overview: the updates of every source that is on
    columns: list[str] = field(default_factory=list)  # titles
    rows: list[Row] = field(default_factory=list)
    checking: bool = False
    error: str = ""           # the last check failed: its message, over the rows it kept
    warnings: list[str] = field(default_factory=list)  # part of the answer is missing (the source's own lines)
    checked_at: str = ""
    setup: list[str] = field(default_factory=list)  # on, but these required settings are empty (titles): not run
    setup_key: str = ""       # the first of them: Configure… opens the settings at it
    # what the error offers (protocol 1.1): Settings… (at `error_key`, a setting's key, or the page's top for ""),
    # Open Web Page
    error_settings: bool = False
    error_key: str = ""
    error_url: str = ""
    cards: list[Card] = field(default_factory=list)  # the overview: every installed source

    @property
    def marked(self) -> int:
        return sum(1 for r in self.rows if r.marked)

    @property
    def empty_text(self) -> str:
        if not self.on:
            return ""
        if self.setup:
            return _("Needs setup: {settings}").format(settings=", ".join(self.setup))
        if self.checking and not self.checked_at:
            return _("Checking for updates…")
        return _("No updates") if self.checked_at else _("Not checked yet")

    @property
    def status(self) -> str:
        """The line under the list: how many updates and how fresh."""
        if self.overview:
            return ngettext("{n} update of other sources", "{n} updates of other sources",
                            self.total).format(n=self.total)
        if not self.on:
            return _("{name} is off").format(name=self.name)
        if self.setup:
            return _("{name} needs setup").format(name=self.name)
        if self.checking:
            return _("Checking {name} for updates…").format(name=self.name)
        n = len(self.rows)
        text = ngettext("{n} update", "{n} updates", n).format(n=n)
        if self.checked_at:
            text += " · " + _("checked {when}").format(when=_date(self.checked_at))
        if marked := self.marked:
            text += " · " + ngettext("{n} marked", "{n} marked", marked).format(n=marked)
        return text


def shadow_warning(item: dict, installed_names: set[str]) -> str:
    """D24: the installed system packages an item takes precedence over, named."""
    names = [n for n in item.get("shadows", []) if isinstance(n, str) and n in installed_names]
    if not names:
        return ""
    return ngettext("Takes precedence over the system package {names}: updating it may change how programs from "
                    "the system's packages behave",
                    "Takes precedence over the system packages {names}: updating it may change how programs from "
                    "the system's packages behave", len(names)).format(names=", ".join(sorted(names)))


def rows(manifest: Manifest, items: list[dict], installed_names: set[str]) -> list[Row]:
    columns = FIXED + manifest.columns
    out = []
    for item in items:
        values = [item.get("name", ""), item.get("installed", ""), item.get("available", "")]
        fields = item.get("fields", {}) if isinstance(item.get("fields"), dict) else {}
        values += [fields.get(c.id) for c in manifest.columns]
        icon = item.get("icon")
        out.append(Row(
            id=str(item.get("id", "")), name=str(item.get("name", "")),
            icon=((icon,) if isinstance(icon, str) and icon else ()) + SOURCE_ICON_FALLBACK,
            cells=[cell_text(c, v, manifest) for c, v in zip(columns, values, strict=True)],
            keys=[sort_key(c, v) for c, v in zip(columns, values, strict=True)],
            severity=str(item.get("severity", "low")), note=str(item.get("note", "") or ""),
            warning=shadow_warning(item, installed_names),
            requires=[r for r in item.get("requires", []) if isinstance(r, str)],
            url=item["url"] if validate.https(item.get("url")) else ""))
    return out


def sorted_rows(page_rows: list[Row], column: int, descending: bool) -> list[Row]:
    return sorted(page_rows, key=lambda r: r.keys[column] if column < len(r.keys) else (0, ""), reverse=descending)


# ---------------------------------------------------------------- the section

class OtherUpdates:
    """`changed(source_id)`: a source's entry or page changed (its check ran, it was turned on or off); None: the
    installed sources may have changed, redraw the section."""

    def __init__(self, post: Post, installed_names: Callable[[], set[str]] = set,
                 network: Callable[[], context.Network] = context.network):
        self._post = post
        self._installed_names = installed_names
        self._network = network
        self.sources: list[Manifest] = installed()
        self._checking: set[str] = set()
        self._checked: set[str] = set()  # checked in this run: opening the list again does not run it again
        self.marks: dict[str, set[str]] = {}  # source id → the ids of its updates marked (S7b)
        self.changed = Signal()
        self.marks_changed = Signal()  # (source_id | None): the marks of a source, or of all, changed
        method = weakref.WeakMethod(self._pref_changed)  # the registry's signal outlives a window

        def relay(key: str) -> None:
            if (bound := method()) is None:
                preferences.changed.disconnect(relay)
            else:
                bound(key)
        preferences.changed.connect(relay)

    def reload_manifests(self) -> None:
        """After a transaction: a source's package may have come or gone."""
        self.sources = installed()
        self.changed.emit(None)

    def manifest(self, source_id: str) -> Manifest | None:
        return next((m for m in self.sources if m.id == source_id), None)

    def on(self, source_id: str) -> bool:
        m = self.manifest(source_id)
        return m is not None and config.enabled(m)

    def ready_sources(self) -> list[Manifest]:
        """The sources that are on and set up, in the sidebar's order: Kram runs them."""
        return [m for m in self.sources if config.ready(m)]

    def has_updates_of(self, source_id: str) -> bool:
        return bool(self._items(source_id))

    def checking(self, source_id: str) -> bool:
        return source_id in self._checking

    def ready(self, source_id: str) -> bool:
        """On and set up: Kram runs it."""
        m = self.manifest(source_id)
        return m is not None and config.ready(m)

    # ---------------------------------------------------------------- the sidebar

    def attention(self) -> bool:
        """An installed source the user has not seen yet: "Other Updates" says "new" (D21)."""
        return bool({m.id for m in self.sources} - _seen())

    def seen(self) -> bool:
        """An entry of Other Updates was chosen: the installed sources are seen, the indicator goes until another one
        comes. True when it went now."""
        ids = {m.id for m in self.sources}
        if ids - _seen():
            settings.set(SEEN_KEY, json.dumps(sorted(ids | _seen())))
            return True
        return False

    @staticmethod
    def icons(m: Manifest) -> tuple[str, ...]:
        """The source's icon names, in the order to try."""
        return ((m.icon,) if m.icon else ()) + m.icon_fallback + SOURCE_ICON_FALLBACK

    def entries(self) -> list[FilterEntry]:
        """"Other Updates" and, as its children, an entry per source that is on; nothing while no source is
        installed. "Other Updates" stays while every source is off: its page turns them on."""
        if not self.sources:
            return []
        out = [FilterEntry(PARENT_ID, _("Other Updates"), _never, count=self._total(), icon=("theme", VIEW_ICON_NAMES),
                           attention=self.attention(),
                           tip=_("New: an update source was installed") if self.attention() else
                           _("Updates of what other software installed, such as Flatpak"))]
        for m in self.sources:
            name = m.translate(m.name)
            icon = ("theme", self.icons(m))
            if not config.enabled(m):
                continue
            if missing := config.missing(m):
                out.append(FilterEntry(entry_id(m.id), _("{name} — needs setup").format(name=name), _never,
                                       icon=icon, indent=1, dim=True,
                                       tip=_("Not checked until its settings are given: {settings}").format(
                                           settings=", ".join(m.translate(s.title) for s in missing))))
                continue
            kept = state.read(m.id)
            tip = _("The last check failed: {error}").format(error=kept["error"]) if kept.get("error") else ""
            out.append(FilterEntry(entry_id(m.id), name, _never, count=len(kept.get("items", [])), icon=icon,
                                   indent=1, tip=tip))
        return out

    def marked_entries(self) -> list[FilterEntry]:
        """The children of "Marked": a source that has updates marked, with how many (SOURCES_MARKED_NODES)."""
        out = []
        for m in self.ready_sources():
            n = len(self.marks.get(m.id, ()))
            if n:
                out.append(FilterEntry(MARKED_PREFIX + m.id, m.translate(m.name), _never, count=n, indent=1,
                                       icon=("theme", self.icons(m)),
                                       tip=_("The updates of this source that are marked")))
        return out

    def _total(self) -> int:
        return sum(len(state.read(m.id).get("items", [])) for m in self.sources if config.ready(m))

    # ---------------------------------------------------------------- a source's page

    def page(self, source_id: str, marked_only: bool = False) -> Page | None:
        """`marked_only`: the marked updates alone (the child of "Marked")."""
        if source_id == "":
            return self.overview()
        m = self.manifest(source_id)
        if m is None:
            return None
        name = m.translate(m.name)
        page = Page(source_id, name, m.translate(m.description), config.enabled(m),
                    columns=[c.title if c in FIXED else m.translate(c.title) for c in FIXED + m.columns])
        if not page.on:
            return page
        if missing := config.missing(m):
            page.setup = [m.translate(s.title) for s in missing]
            page.setup_key = preferences.source_key(source_id, missing[0].id)
            self.marks.pop(source_id, None)
            return page
        kept = state.read(m.id)
        page.rows = rows(m, kept.get("items", []), self._installed_names())
        marked = self._prune(source_id, {r.id for r in page.rows})
        for r in page.rows:
            r.marked = r.id in marked
        if marked_only:
            page.rows = [r for r in page.rows if r.marked]
        page.checking = source_id in self._checking
        page.error, page.checked_at = kept.get("error", ""), kept.get("checked_at", "")
        if page.error:
            setting = kept.get("error_setting", "")
            page.error_settings = bool(setting) or kept.get("error_code") == "auth"  # a refused credential: always
            page.error_key = preferences.source_key(source_id, setting) if setting else ""
            page.error_url = kept.get("error_url", "") if validate.https(kept.get("error_url")) else ""
        page.warnings = [w for w in kept.get("warnings", []) if isinstance(w, str)]
        return page

    def overview(self) -> Page:
        """"Other Updates" itself: what the sources are, then a card per installed source with its count or its
        state."""
        cards = []
        for m in self.sources:
            name = m.translate(m.name)
            card = Card(m.id, "", self.icons(m), m.translate(m.description), config.enabled(m))
            if not card.on:
                card.title, card.detail = _("{name}: off").format(name=name), self.off_text(m.id)
            elif missing := config.missing(m):
                card.title = _("{name}: needs setup").format(name=name)
                card.detail = _("Needs setup: {settings}").format(
                    settings=", ".join(m.translate(s.title) for s in missing))
                card.setup, card.setup_key = True, preferences.source_key(m.id, missing[0].id)
            elif (kept := state.read(m.id)).get("error"):
                card.title = _("{name}: the last check failed").format(name=name)
            elif not kept.get("checked_at"):
                card.title = _("{name}: not checked yet").format(name=name)
            else:
                n = len(kept.get("items", []))
                card.title = ngettext("{name}: {n} update", "{name}: {n} updates", n).format(name=name, n=n)
            cards.append(card)
        return Page("", _("Other Updates"),
                    _("Kram also updates what other software installed. Each source below is a plug-in of its own; "
                      "once it is on, its updates are listed under Other Updates."),
                    False, overview=True, total=self._total(), cards=cards)

    # ---------------------------------------------------------------- marks (S7b, D14)

    def _items(self, source_id: str) -> dict[str, list[str]]:
        """The updates a source that is on has now: id → the ids it requires."""
        m = self.manifest(source_id)
        if m is None or not config.ready(m):
            return {}
        items = state.read(source_id).get("items", [])
        return {str(i.get("id", "")): [r for r in i.get("requires", []) if isinstance(r, str)]
                for i in items if isinstance(i, dict)}

    def _prune(self, source_id: str, ids: set[str]) -> set[str]:
        """The marks of updates that are gone (applied elsewhere, a check that no longer has them) go too."""
        marked = self.marks.get(source_id, set()) & ids
        if marked:
            self.marks[source_id] = marked
        else:
            self.marks.pop(source_id, None)
        return marked

    def toggle(self, source_id: str, item_id: str) -> None:
        """Mark an update with every update it requires, or unmark it with every marked update that requires it:
        a runtime an app's new version needs goes with it (SOURCES_PROTOCOL.md §6)."""
        items = self._items(source_id)
        if item_id not in items:
            return
        marked = self.marks.setdefault(source_id, set())
        if item_id in marked:
            gone, todo = set(), [item_id]
            while todo:
                one = todo.pop()
                if one in marked and one not in gone:
                    gone.add(one)
                    todo += [i for i in marked if one in items.get(i, [])]
            marked -= gone
        else:
            todo = [item_id]
            while todo:
                one = todo.pop()
                if one in items and one not in marked:
                    marked.add(one)
                    todo += items[one]
        self._prune(source_id, set(items))
        self.marks_changed.emit(source_id)

    def mark_all(self, source_id: str | None = None) -> int:
        """Mark All Upgrades: every update of every source that is on (D14), or of `source_id` alone (its entry in
        the arrow's menu). How many were not marked yet."""
        added = 0
        for m in self.sources:
            if source_id is not None and m.id != source_id:
                continue
            items = self._items(m.id)
            if items:
                marked = self.marks.setdefault(m.id, set())
                added += len(set(items) - marked)
                marked |= set(items)
        if added:
            self.marks_changed.emit(None)
        return added

    def unmark_all(self) -> None:
        if self.marks:
            self.marks.clear()
            self.marks_changed.emit(None)

    # ---------------------------------------------------------------- apply (S8, D9)

    def apply_jobs(self) -> list[SourceJob]:
        """The marked updates, a job per source in the order of the sources' names; the updates of a job in the order
        of their names."""
        jobs = []
        for m in self.sources:
            page = self.page(m.id) if self.marks.get(m.id) else None
            if page is None:
                continue
            marked = sorted((r for r in page.rows if r.marked), key=lambda r: r.name.casefold())
            if marked:
                jobs.append(SourceJob(m.id, page.name, m, {r.id: r.name for r in marked}))
        return jobs

    def versions(self, jobs: list[SourceJob]) -> dict[str, dict[str, tuple[str, str]]]:
        """source id → update id → (installed, available), for the review."""
        out = {}
        for job in jobs:
            items = state.read(job.source_id).get("items", [])
            out[job.source_id] = {str(i.get("id")): (str(i.get("installed") or ""), str(i.get("available") or ""))
                                  for i in items if isinstance(i, dict) and i.get("id") in job.names}
        return out

    def apply_run(self, jobs: list[SourceJob]) -> SourceRun:
        return SourceRun(jobs, self._post, self._network, self._applied)

    def _applied(self, jobs: list[SourceJob]) -> None:
        """A run has ended: what was applied is no longer marked, and the sources it ran are checked again."""
        for job in jobs:
            if job.outcome is None:
                continue
            if self.marks.get(job.source_id):
                self.marks[job.source_id] -= job.done_ids()
                self._prune(job.source_id, set(self._items(job.source_id)))
            self._checked.discard(job.source_id)
            self.check(job.source_id)
        self.marks_changed.emit(None)

    def marked_count(self) -> int:
        return sum(len(v) for v in self.marks.values())

    def has_updates(self) -> bool:
        """Whether Mark All Upgrades has something of the sources to mark."""
        return any(self._items(m.id) for m in self.sources)

    def off_text(self, source_id: str) -> str:
        """What a page of a source that is off says under its description (D21)."""
        m = self.manifest(source_id)
        if m is None:
            return ""
        lines = [_("Nothing of it runs before you turn it on: it does not check, and the tray icon does not count "
                   "it.")]
        if m.network:
            lines.append(_("Once on, it checks over the network in the background, not on a metered connection; "
                           "its settings say how often."))
        return "\n".join(lines)

    def opened(self, source_id: str) -> None:
        """Its list is shown: a source that is on is checked once per run (D22: also one not checked in the
        background)."""
        if source_id not in self._checked and self.ready(source_id):
            self.check(source_id)

    def reload(self) -> None:
        """Reload: every source that is on, the user's own request (D23)."""
        for m in self.sources:
            if config.ready(m):
                self.check(m.id)

    def check_run(self, source_ids: list[str] | None = None) -> SourceRun | None:
        """Reload's checks in its progress window, after the repositories, each source's log in the window's details
        (SOURCES_RELOAD_LOG); `source_ids`: those alone. None: no source is on, or all of them are being checked
        already."""
        jobs = [SourceJob(m.id, m.translate(m.name), m, {}, command="check") for m in self.ready_sources()
                if m.id not in self._checking and (source_ids is None or m.id in source_ids)]
        if not jobs:
            return None
        for job in jobs:
            self._checking.add(job.source_id)
            self._checked.add(job.source_id)
            self.changed.emit(job.source_id)

        def ended(job: SourceJob) -> None:
            if job.outcome is not None and not job.outcome.cancelled:
                state.record(job.manifest, job.outcome, "user")
            self._done(job.source_id)

        def finished(jobs: list[SourceJob]) -> None:
            for job in jobs:
                if job.outcome is None:  # skipped: Cancel, or the repositories' part failed to start
                    self._done(job.source_id)
        return SourceRun(jobs, self._post, self._network, finished, ended)

    def turn_on(self, source_id: str) -> None:
        from . import settings_window as sw  # the settings window's own way: it also tells the tray
        if (source := sw.source(source_id)) is not None:
            sw.set_common(source, config.ENABLED, True)

    def check(self, source_id: str) -> None:
        m = self.manifest(source_id)
        if m is None or source_id in self._checking or config.missing(m):
            return
        self._checking.add(source_id)
        self._checked.add(source_id)
        self.changed.emit(source_id)

        def run() -> None:
            try:
                out = client.run(m, "check", context.user(self._network()))
                state.record(m, out, "user")
            finally:
                self._post(lambda: self._done(source_id))
        self._start(run, source_id)

    def _start(self, run: Callable[[], None], source_id: str) -> None:
        threading.Thread(target=run, name=f"kram-source-{source_id}", daemon=True).start()

    def _done(self, source_id: str) -> None:
        self._checking.discard(source_id)
        had = len(self.marks.get(source_id, ()))
        self._prune(source_id, set(self._items(source_id)))
        self.changed.emit(source_id)
        if len(self.marks.get(source_id, ())) != had:
            self.marks_changed.emit(source_id)

    def _pref_changed(self, key: str) -> None:
        prefix = preferences.SOURCE_PAGE
        if not key.startswith(prefix) or "/" not in key[len(prefix):]:
            return
        source_id, setting = key[len(prefix):].rsplit("/", 1)
        if setting == config.ENABLED:
            self._checked.discard(source_id)
        elif (m := self.manifest(source_id)) is None or not any(s.id == setting and s.required for s in m.settings):
            return  # another of its settings: only a required one (its setup) changes what is shown
        if not self.ready(source_id) and self.marks.pop(source_id, None):
            self.marks_changed.emit(source_id)
        self.changed.emit(source_id)
        if self.ready(source_id):
            self.check(source_id)


def _never(_row) -> bool:
    return False


def _seen() -> set[str]:
    try:
        ids = json.loads(settings.get(SEEN_KEY, "[]"))
    except (TypeError, ValueError):
        return set()
    return {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()
