"""The sidebar's logic: which filter entries each view lists, which one is selected in each view, which are unfolded,
and the search history. The front end draws the entries it is given and reports what the user picks.

One list whose content the buttons below it choose, as in Synaptic. Nested entries (an origin's repositories, an
environment's groups, the update sources under Other Updates) are children of the entry above them; only the views in
COLLAPSIBLE fold.
"""
from dataclasses import dataclass, field

from ..core.filters import (
    FilterEntry,
    custom_filter_entries,
    environment_filters,
    group_filters,
    origin_filters,
    status_filters,
    visible_entries,
)
from ..core.mainloop import Signal
from ..core.model import CatalogSnapshot
from ..core.search import MODE_LABELS, Mode
from ..i18n import _
from .icons import STATUS_FILTER_ICONS, IconRef
from .scheduler import Scheduler

MAX_HISTORY = 30
_SOURCE_PREFIX = "source:"  # kram.app.other_updates.ENTRY_PREFIX (not imported: that module loads the sources)
_MARKED_PREFIX = "status:marked:"  # kram.app.other_updates.MARKED_PREFIX
PLACEHOLDERS = {"search": _("Search history is empty"),
                "custom": _("No custom filters yet.\nRight-click to create one.")}
COLLAPSIBLE = {"environments"}  # views whose parents fold; the others stay open

# (id, label, builder); "search" and "custom" are built from the sidebar's own history / custom filters
VIEWS = [
    ("status", _("Status"), status_filters),
    ("origin", _("Origin"), origin_filters),
    ("groups", _("Groups"), group_filters),
    ("environments", _("Environments"), environment_filters),
    ("search", _("Search results"), "history"),
    ("custom", _("Custom filters"), "custom"),
]
# the Status view's update sources (D25) were a view of their own up to 0.18: a saved view of theirs opens Status
RETIRED_VIEWS = {"other": "status"}
# the icon on each view's button: symbolic, so it reads as one monochrome glyph next to the label in any theme
VIEW_ICONS = {
    "status": "checkbox-checked-symbolic", "origin": "network-server-symbolic", "groups": "view-grid-symbolic",
    "environments": "computer-symbolic", "search": "edit-find-symbolic", "custom": "object-select-symbolic",
}
# a view's icon where the theme lacks the first (none now: the update sources' puzzle piece left with their view)
VIEW_ICON_FALLBACK: dict[str, str] = {}


def view_icon(view_id: str, has_icon) -> str:
    """The name of the view's icon that the theme has (`has_icon(name)`), the first if it has neither."""
    name = VIEW_ICONS[view_id]
    fallback = VIEW_ICON_FALLBACK.get(view_id)
    return fallback if fallback and not has_icon(name) and has_icon(fallback) else name


def history_id(text: str, mode: int) -> str:
    return f"search:{mode}:{text}"


def entry_text(e: FilterEntry) -> str:
    """What the list shows for an entry: its label and its count."""
    return e.label + (f"   ({e.count})" if e.count is not None else "")


def entry_icon(e: FilterEntry) -> IconRef | None:
    if e.icon is not None:
        return e.icon
    if e.origin is not None:
        return ("origin", e.origin)
    if e.group is not None:
        return ("group", e.group)
    return STATUS_FILTER_ICONS.get(e.id)


def entry_font(e: FilterEntry) -> tuple[bool, bool]:
    """(bold, italic): an "All …" entry heads the view, installed groups are bold; an environment's optional groups
    are in italics."""
    return e.bold or e.id.endswith(":all"), e.dim


@dataclass
class Listing:
    """What the list shows now. `parents[i]`: the index of entry i's parent, None for a top-level entry. `placeholder`:
    the text in place of entries when there are none."""
    view: str
    entries: list[FilterEntry]
    parents: list[int | None]
    current: str | None
    expanded: set[str]
    collapsible: bool
    views: list[str]  # the views there are
    placeholder: str
    attention: set[str] = field(default_factory=set)  # views whose button says "new" (D21): Status, while not shown


class SidebarModel:
    """`listed(listing)`: draw this (the front end keeps its own selection signals quiet meanwhile).
    `filter_changed(entry)`: filter the package list by `entry`. `entry_changed(index, entry)`: one entry's count
    changed, redraw it alone."""

    def __init__(self, scheduler: Scheduler):
        self._scheduler = scheduler
        self._snap: CatalogSnapshot | None = None
        self.entries: list[FilterEntry] = []
        self._view = "status"
        self._selected: dict[str, str] = {}  # view -> selected entry id
        self._current: str | None = None
        # the view of the entry the list is filtered by: the view shown unless the terminal front end steps through
        # the views without filtering (`browse`)
        self._filter_view = self._view
        self._expanded: set[str] = set()  # ids of the unfolded entries of the collapsible views
        self.history: list[tuple[str, int, int]] = []  # (text, mode, result count), newest first
        self.marked = None  # the MarkSet: marked keys for the "Marked" status entry
        self.blocked = None  # the upgrades that cannot be installed now, for "Cannot be upgraded now"
        self.custom: list = []  # kram.core.custom_filters.CustomFilter, in sidebar order
        self.other = None  # kram.app.other_updates.OtherUpdates: Other Updates and its sources, ending Status
        self.listed = Signal()
        self.filter_changed = Signal()
        self.entry_changed = Signal()

    # ---------------------------------------------------------------- what is shown

    def set_snapshot(self, snap: CatalogSnapshot) -> None:
        self._snap = snap
        self._rebuild()

    def set_view(self, view_id: str) -> None:
        self._view = RETIRED_VIEWS.get(view_id, view_id)
        self._rebuild()

    def browse(self, view_id: str) -> None:
        """Show `view_id`'s entries without filtering by one: the terminal front end steps through the views and
        filters only when an entry is picked (docs/TUI_SPEC.md §7.2.3). The filter, its view and entry stay."""
        self._view = view_id
        self._rebuild(emit=False)

    def select(self, view_id: str, entry_id: str) -> None:
        view_id = RETIRED_VIEWS.get(view_id, view_id)
        self._selected[view_id] = entry_id
        self.set_view(view_id)

    def refresh_counts(self) -> None:
        """Recount entries (e.g. after marking) without changing the selection or re-filtering."""
        self._rebuild(emit=False)

    def refresh_marked_count(self) -> None:
        """After marking: only the "Marked" entry's count changes. Recounting every status filter over the whole
        catalog on each mark made marking slow."""
        for i, e in enumerate(self.entries):
            if e.id == "status:marked":
                e.count = len(self.marked) if self.marked is not None else 0
                self.entry_changed.emit(i, e)
                return

    def attention(self) -> set[str]:
        """The views whose button carries the attention indicator: Status, while another view is shown and an
        installed update source has not been seen (D21); in Status, "Other Updates" itself carries it."""
        unseen = self.other is not None and self.other.sources and self.other.attention()
        return {"status"} if unseen and self._view != "status" else set()

    def views(self) -> list[str]:
        return [v for v, _l, _b in VIEWS]

    def refresh_other(self) -> None:
        """The update sources' entries changed (a check ran, one was turned on, one came or went): redraw them if
        they are shown, without filtering again unless the source the list showed went away."""
        if self._view == "status":
            ids = {e.id for e in self._status_entries()} if self._snap is not None else None
            gone = ids is not None and self._filter_view == "status" and self._current is not None \
                and self._current.startswith((_SOURCE_PREFIX, _MARKED_PREFIX)) and self._current not in ids
            if gone:  # the last update marked of a source unmarked: back to Marked; a source turned off: back to
                # Other Updates, which can turn it on again; its package removed with the last source: to All
                self._selected["status"] = "status:marked" if self._current.startswith(_MARKED_PREFIX) \
                    else _SOURCE_PREFIX if _SOURCE_PREFIX in ids else "status:all"
            self._rebuild(emit=gone)
        elif self._snap is not None:
            self.listed.emit(self._listing())

    @property
    def current_view(self) -> str:
        return self._view

    @property
    def current_entry_id(self) -> str | None:
        """The entry the list is filtered by."""
        return self._current

    @property
    def filter_view(self) -> str:
        """The view `current_entry_id` is in: `current_view` but while `browse` shows another one."""
        return self._filter_view

    # ---------------------------------------------------------------- search history

    def add_search(self, text: str, mode: int, count: int) -> None:
        """Remember a search; when the search view is open, select it without re-emitting."""
        self.history = [(text, mode, count)] + [h for h in self.history if h[:2] != (text, mode)]
        del self.history[MAX_HISTORY:]
        self._selected["search"] = history_id(text, mode)
        if self._view == "search":
            self._rebuild(emit=False)

    def remove_search(self, text: str, mode: int) -> None:
        self._drop_history([h for h in self.history if h[:2] != (text, mode)])

    def clear_history(self) -> None:
        self._drop_history([])

    def _drop_history(self, history: list[tuple[str, int, int]]) -> None:
        """Replace the history; the list re-filters only if the selected search went away."""
        self.history = history
        if self._view == "search":
            kept = any(history_id(text, mode) == self._selected.get("search") for text, mode, _c in history)
            self._rebuild(emit=not kept)

    def _history_entries(self) -> list[FilterEntry]:
        return [FilterEntry(history_id(text, mode),
                            _("“{text}” — {mode}").format(text=text, mode=MODE_LABELS[Mode(mode)].lower()),
                            lambda _r: True, count, query=(text, mode))
                for text, mode, count in self.history]

    # ---------------------------------------------------------------- what the user does

    def chosen(self, index: int | None) -> None:
        """The user selected the entry at `index` (None: nothing selectable)."""
        e = self.entries[index] if index is not None and 0 <= index < len(self.entries) else None
        if e is not None:
            left = self._selected.get(self._view)
            self._selected[self._view] = e.id
            self._current = e.id
            self._filter_view = self._view
            self.filter_changed.emit(e)
            # an update source seen: "Other Updates" and the Status button lose their "new" (D21)
            if e.id.startswith(_SOURCE_PREFIX) and self.other is not None and self.other.seen():
                self._scheduler.later(lambda: self._rebuild(emit=False))
            # an empty entry that stayed only because it was selected (a restored "Cannot be upgraded now"): gone once
            # the selection leaves it. After this signal, not in the middle of the list's own selection change
            if left != e.id and any(x.id == left and x.hide_empty and x.count == 0 for x in self.entries):
                self._scheduler.later(lambda: self._rebuild(emit=False))
        elif not self.entries:
            self._current = None
            self._filter_view = self._view
            self.filter_changed.emit(FilterEntry("empty", "", lambda _r: True))

    def folded(self, index: int, expanded: bool) -> None:
        if 0 <= index < len(self.entries):
            (self._expanded.add if expanded else self._expanded.discard)(self.entries[index].id)

    def entry(self, index: int | None) -> FilterEntry | None:
        return self.entries[index] if index is not None and 0 <= index < len(self.entries) else None

    # ---------------------------------------------------------------- building

    def _build(self) -> list[FilterEntry]:
        builder = next(b for vid, _l, b in VIEWS if vid == self._view)
        if builder == "history":
            return self._history_entries()
        if builder == "custom":
            return custom_filter_entries(self._snap, self.custom)
        if builder is status_filters:
            return self._status_entries()
        return builder(self._snap)

    def _status_entries(self) -> list[FilterEntry]:
        """The Status view: the packages' entries, then Other Updates and its sources (D25)."""
        entries = visible_entries(status_filters(self._snap, self.marked, self.blocked), self._selected.get("status"))
        if self.other is not None:
            # the sources' marked updates are children of Marked, which is the last of the packages' entries
            at = next((i + 1 for i, e in enumerate(entries) if e.id == "status:marked"), len(entries))
            entries[at:at] = self.other.marked_entries()
            entries += self.other.entries()
        return entries

    def _listing(self) -> Listing:
        """The last listing again, with the views there are now."""
        self._last.views = self.views()
        self._last.attention = self.attention()
        return self._last

    def _rebuild(self, emit: bool = True) -> None:
        if self._snap is None:
            return
        self.entries = entries = self._build()
        collapsible = self._view in COLLAPSIBLE
        parents: list[int | None] = []
        parent = None
        for i, e in enumerate(entries):
            if e.indent and parent is not None:
                parents.append(parent)
            else:
                parents.append(None)
                parent = i
        want = self._selected.get(self._view)
        current = next((i for i, e in enumerate(entries) if e.id == want), None)
        if collapsible and current is not None and parents[current] is not None:  # a selected child shows
            self._expanded.add(entries[parents[current]].id)
        if current is None and entries:
            current = 0
        current_id = entries[current].id if current is not None else None
        if self._view == self._filter_view:  # a view browsed to does not filter until an entry is picked
            self._current = current_id
        self._last = Listing(self._view, entries, parents, current_id, set(self._expanded), collapsible,
                             self.views(), PLACEHOLDERS.get(self._view, "") if not entries else "", self.attention())
        self.listed.emit(self._last)
        if emit:
            self.chosen(current)
