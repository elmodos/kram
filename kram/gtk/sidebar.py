"""Left panel for GTK: the filter list and, below it, the views as a vertical Adw.ToggleGroup (D7); a view over
kram.app.sidebar.SidebarModel, as kram.qt.sidebar is.

One widget for every view (spike S5): a Gtk.ListView over a Gtk.TreeListModel. A flat view is a tree whose entries
have no children; the Origin view's repositories are children that are always unfolded and show no arrow; only the
views in COLLAPSIBLE (Environments) fold.
"""
from collections.abc import Callable

from gi.repository import Adw, Gdk, Gio, GObject, Gtk, Pango

from ..app.sidebar import VIEWS, Listing, SidebarModel, entry_font, entry_icon, view_icon
from ..core.filters import FilterEntry
from ..i18n import _
from .icons import _theme_has, set_image


class _Entry(GObject.Object):
    """One entry of the listing: its index in the model's entries, and its children's entries."""
    __gtype_name__ = "KramSidebarEntry"

    def __init__(self, index: int, entry: FilterEntry):
        super().__init__()
        self.index, self.entry = index, entry
        self.children: list["_Entry"] = []


class _Row:
    __slots__ = ("expander", "image", "label", "dot", "count", "entry")

    def __init__(self):
        self.expander = Gtk.TreeExpander()
        box = Gtk.Box(spacing=6)
        self.image = Gtk.Image(pixel_size=16)
        self.label = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        # feature: SOURCES_SIDEBAR_INDICATOR
        self.dot = Gtk.Label(label="●", visible=False)  # Other Updates while a source is unseen (D21)
        self.dot.add_css_class("error")
        self.dot.update_property([Gtk.AccessibleProperty.LABEL], [_("new")])
        self.count = Gtk.Label(xalign=1)
        self.count.add_css_class("dim-label")
        self.count.add_css_class("numeric")
        for w in (self.image, self.label, self.dot, self.count):
            box.append(w)
        self.expander.set_child(box)
        self.entry: _Entry | None = None


# feature: SIDEBAR_VIEWS
class Sidebar(Gtk.Box):
    """`on_context_menu(entry | None, widget, x, y)` and `on_activate(entry)` (a double click) are set by the
    window; the filter itself changes through the model's `filter_changed`."""

    def __init__(self, model: SidebarModel):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.model = model
        self.on_context_menu: Callable[[FilterEntry | None, Gtk.Widget, float, float], None] = lambda *a: None
        self.on_activate: Callable[[FilterEntry], None] = lambda e: None
        self._collapsible = False
        self._drawing = False
        self._rows: dict[Gtk.TreeExpander, _Row] = {}
        self._by_index: dict[int, _Row] = {}  # bound rows by entry index, for entry_changed

        self._root = Gio.ListStore(item_type=_Entry)
        self._tree = Gtk.TreeListModel.new(self._root, False, False, self._children)
        self._selection = Gtk.SingleSelection(model=self._tree, autoselect=False, can_unselect=True)
        self._selection.connect("notify::selected", self._selected)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup)
        factory.connect("bind", self._bind)
        factory.connect("unbind", self._unbind)
        self.list = Gtk.ListView(model=self._selection, factory=factory)
        self.list.add_css_class("navigation-sidebar")
        self.list.add_css_class("kram-sidebar")
        self.list.connect("activate", self._activated)
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect("pressed", self._right_click)
        self.list.add_controller(click)

        self.placeholder = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, margin_start=12, margin_end=12)
        self.placeholder.add_css_class("dim-label")
        self.stack = Gtk.Stack(vexpand=True)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.list)
        self.stack.add_named(scroller, "list")
        self.stack.add_named(self.placeholder, "empty")
        self.append(self.stack)
        self.append(Gtk.Separator())

        # feature: SIDEBAR_SECTION_ICONS
        self.views = Adw.ToggleGroup(orientation=Gtk.Orientation.VERTICAL, homogeneous=True,
                                     margin_start=6, margin_end=6, margin_top=6, margin_bottom=6)
        self._show_views(model.views())
        self.views.set_active_name(model.current_view)
        self.views.connect("notify::active-name", self._view_chosen)
        self.append(self.views)

        model.listed.connect(self._draw)
        model.entry_changed.connect(self._redraw_entry)

    # ---------------------------------------------------------------- drawing

    # feature: SOURCES_SIDEBAR_INDICATOR
    def _show_attention(self, attention: set[str]) -> None:
        """A red dot after the label of a section's toggle until the section is opened, and "new" in what a screen
        reader says of it (D21). A toggle has no CSS class of its own: the dot is in a child of its own."""
        group = self.views
        for i in range(group.get_n_toggles()):
            toggle = group.get_toggle(i)
            on = toggle.get_name() in attention
            if (toggle.get_child() is not None) == on:
                continue
            if not on:
                toggle.set_child(None)
                toggle.set_tooltip("")
                continue
            box = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            box.append(Gtk.Image(icon_name=toggle.get_icon_name()))
            box.append(Gtk.Label(label=toggle.get_label()))
            dot = Gtk.Label(label="●")
            dot.add_css_class("error")
            dot.update_property([Gtk.AccessibleProperty.LABEL], [_("new")])
            box.append(dot)
            toggle.set_child(box)
            toggle.set_tooltip(_("New: an update source was installed"))

    def _show_views(self, views: list[str]) -> None:
        """A toggle per view there is: a toggle group cannot hide one, so the toggles are made again when the
        views change."""
        group = self.views
        if [group.get_toggle(i).get_name() for i in range(group.get_n_toggles())] == views:
            return
        for i in reversed(range(group.get_n_toggles())):
            group.remove(group.get_toggle(i))
        for view_id, label, _builder in VIEWS:
            if view_id in views:
                group.add(Adw.Toggle(name=view_id, label=label, icon_name=view_icon(view_id, _theme_has)))

    def _children(self, item: _Entry):
        if not item.children:
            return None
        store = Gio.ListStore(item_type=_Entry)
        store.splice(0, 0, item.children)
        return store

    # feature: SIDEBAR_ENVIRONMENTS_TREE
    def _draw(self, listing: Listing) -> None:
        self._drawing = True
        try:
            # feature: SOURCES_SIDEBAR, SOURCES_MARKED_NODES
            self._show_views(listing.views)  # Other Updates: while an update source is installed
            self._show_attention(listing.attention)
            if self.views.get_active_name() != listing.view:
                self.views.set_active_name(listing.view)
            self._collapsible = listing.collapsible
            items = [_Entry(i, e) for i, e in enumerate(listing.entries)]
            top = []
            for item, parent in zip(items, listing.parents, strict=True):
                (items[parent].children if parent is not None else top).append(item)
            self._tree.set_autoexpand(not listing.collapsible)
            self._root.splice(0, self._root.get_n_items(), top)
            if listing.collapsible:
                pos = 0
                while pos < self._tree.get_n_items():  # unfolding inserts the children after pos
                    row = self._tree.get_row(pos)
                    if row.get_item().entry.id in listing.expanded:
                        row.set_expanded(True)
                    pos += 1
            current = Gtk.INVALID_LIST_POSITION
            for pos in range(self._tree.get_n_items()):
                if self._tree.get_row(pos).get_item().entry.id == listing.current:
                    current = pos
                    break
            self._selection.set_selected(current)
            if current != Gtk.INVALID_LIST_POSITION:
                self.list.scroll_to(current, Gtk.ListScrollFlags.NONE, None)
            self.placeholder.set_text(listing.placeholder)
            self.stack.set_visible_child_name("empty" if listing.placeholder else "list")
        finally:
            self._drawing = False

    def _setup(self, _factory, item: Gtk.ListItem) -> None:
        row = _Row()
        self._rows[row.expander] = row
        item.set_child(row.expander)

    def _bind(self, _factory, item: Gtk.ListItem) -> None:
        tree_row = item.get_item()
        entry: _Entry = tree_row.get_item()
        row = self._rows[item.get_child()]
        row.entry = entry
        self._by_index[entry.index] = row
        row.expander.set_list_row(tree_row)
        row.expander.set_hide_expander(not self._collapsible)
        row.expander.set_indent_for_icon(self._collapsible)
        e = entry.entry
        set_image(row.image, entry_icon(e))
        row.image.set_visible(entry_icon(e) is not None)
        row.label.set_text(e.label)
        row.dot.set_visible(e.attention)
        bold, italic = entry_font(e)
        for flag, cls in ((bold, "kram-bold"), (italic, "kram-italic")):
            (row.label.add_css_class if flag else row.label.remove_css_class)(cls)
        row.count.set_text(str(e.count) if e.count is not None else "")
        row.expander.set_tooltip_text(e.tip or None)
        tree_row.connect("notify::expanded", self._folded)

    def _unbind(self, _factory, item: Gtk.ListItem) -> None:
        row = self._rows[item.get_child()]
        tree_row = item.get_item()
        if tree_row is not None:
            try:
                tree_row.disconnect_by_func(self._folded)
            except TypeError:
                pass
        if row.entry is not None and self._by_index.get(row.entry.index) is row:
            del self._by_index[row.entry.index]
        row.entry = None

    # feature: SIDEBAR_COUNTS
    def _redraw_entry(self, index: int, entry: FilterEntry) -> None:
        row = self._by_index.get(index)
        if row is not None:
            row.count.set_text(str(entry.count) if entry.count is not None else "")

    # ---------------------------------------------------------------- what the user does

    def _view_chosen(self, *_args) -> None:
        name = self.views.get_active_name()
        if not self._drawing and name and name != self.model.current_view:
            self.model.set_view(name)

    def _entry_at(self, pos: int) -> _Entry | None:
        if pos == Gtk.INVALID_LIST_POSITION or pos >= self._tree.get_n_items():
            return None
        return self._tree.get_row(pos).get_item()

    def _selected(self, *_args) -> None:
        if self._drawing:
            return
        item = self._entry_at(self._selection.get_selected())
        self.model.chosen(item.index if item is not None else None)

    def _folded(self, tree_row: Gtk.TreeListRow, _pspec) -> None:
        if not self._drawing:
            self.model.folded(tree_row.get_item().index, tree_row.get_expanded())

    def _activated(self, _list, pos: int) -> None:
        if (item := self._entry_at(pos)) is not None:
            self.on_activate(item.entry)

    def _right_click(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        picked = self.list.pick(x, y, Gtk.PickFlags.DEFAULT)
        entry = None
        while picked is not None and picked is not self.list:
            if isinstance(picked, Gtk.TreeExpander) and picked in self._rows:
                entry = self._rows[picked].entry
                break
            picked = picked.get_parent()
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.on_context_menu(entry.entry if entry is not None else None, self.list, x, y)
