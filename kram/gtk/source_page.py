"""An update source's page in place of the package list (kram.app.other_updates.Page): its updates in a column
view with the source's own columns, or, while it is off, what it does and Turn On (UPDATE_SOURCES.md S7, D21); for
Other Updates itself, a card per installed source (D25)."""
from collections.abc import Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

from ..app.other_updates import Card, Page, Row
from ..app.ports import is_web_link
from ..i18n import _
from .dialogs.common import Node, column, label, wrapped
from .icons import set_image


def _name_cell(toggled: Callable[[Gtk.CheckButton], None]) -> Gtk.Box:
    """The box that marks the row, the name with the row's icon, and the lines under it: the note and the shadows
    warning."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    top = Gtk.Box(spacing=6)
    check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
    check.kram_binding = False
    check.kram_node = None
    check.connect("toggled", lambda c: c.kram_binding or toggled(c))
    top.append(check)
    top.append(Gtk.Image())
    top.append(label())
    box.append(top)
    note = wrapped("dim-label")
    note.set_attributes(_italic())
    warning = wrapped("warning")
    box.append(note)
    box.append(warning)
    return box


def _italic() -> Pango.AttrList:
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_style_new(Pango.Style.ITALIC))
    return attrs


def _bind_name(box: Gtk.Box, node: Node) -> None:
    row: Row = node.data
    top = box.get_first_child()
    check = top.get_first_child()
    image, name = check.get_next_sibling(), top.get_last_child()
    check.kram_node = node
    box.kram_node = node  # a right click finds its row
    check.kram_binding = True  # showing the mark is not marking
    check.set_active(row.marked)
    check.kram_binding = False
    check.set_tooltip_text(_("Mark for update") if not row.marked else _("Unmark"))
    set_image(image, ("theme", row.icon))
    name.set_text(row.cells[0])
    note = top.get_next_sibling()
    warning = note.get_next_sibling()
    note.set_text(row.note)
    note.set_visible(bool(row.note))
    # feature: SOURCES_SHADOWS_WARNING
    warning.set_text("⚠ " + row.warning if row.warning else "")
    warning.set_visible(bool(row.warning))


def _cell(index: int) -> Callable[[Gtk.Label, Node], None]:
    def bind(widget: Gtk.Label, node: Node) -> None:
        widget.set_text(node.data.cells[index])
        widget.kram_node = node  # a right click finds its row
    return bind


def _sorter(index: int) -> Gtk.CustomSorter:
    def compare(a: Node, b: Node, _data=None) -> int:
        ka, kb = a.data.keys[index], b.data.keys[index]
        return -1 if ka < kb else 1 if kb < ka else 0
    return Gtk.CustomSorter.new(compare, None)


# feature: SOURCES_LIST
class SourcePage(Gtk.Stack):
    """`on_turn_on(source_id)`, `on_settings(source_id, key)` (at a setting's field for a `key`: Configure…, an
    error's Settings…) and `ui` (Open Web Page) are set by the window."""

    def __init__(self):
        super().__init__(vexpand=True, hexpand=True)
        self.page: Page | None = None
        self.ui = None
        self.on_turn_on: Callable[[str], None] = lambda _id: None
        self.on_settings: Callable[[str, str], None] = lambda _id, _key: None
        self.on_all_settings: Callable[[], None] = lambda: None  # the overview's Update Sources Settings…
        self.on_toggle: Callable[[str, str], None] = lambda _source, _item: None

        # a source that is on: its updates
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.notice = Adw.Banner(use_markup=False, revealed=False)
        listing.append(self.notice)
        # feature: SOURCES_ERROR_ACTIONS
        self.error_settings = Gtk.Button(label=_("Settings…"))
        self.error_settings.connect("clicked", lambda _b: self.page and self.on_settings(self.page.source_id,
                                                                                          self.page.error_key))
        self.error_web = Gtk.Button(label=_("Open Web Page"))
        self.error_web.connect("clicked", lambda _b: self.page and self._open(self.page.error_url))
        self.error_actions = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6,
                                     visible=False)
        self.error_actions.append(self.error_settings)
        self.error_actions.append(self.error_web)
        listing.append(self.error_actions)
        self.store = Gio.ListStore(item_type=Node)
        self.sorted = Gtk.SortListModel(model=self.store)
        self.selection = Gtk.SingleSelection(model=self.sorted, autoselect=False)
        self.table = Gtk.ColumnView(model=self.selection, show_row_separators=True)
        # feature: SOURCES_MARK
        self.table.connect("activate", lambda _t, pos: self._toggle(self.sorted.get_item(pos)))  # Enter, a double click
        self.sorted.set_sorter(self.table.get_sorter())
        click = Gtk.GestureClick(button=3)
        click.connect("pressed", self._right_click)
        self.table.add_controller(click)
        self.web_action = Gio.SimpleAction.new("web", None)
        self.web_action.connect("activate", lambda _a, _p: self._menu_node and self._open(self._menu_node.data.url))
        actions = Gio.SimpleActionGroup()
        actions.add_action(self.web_action)
        self.insert_action_group("source-row", actions)
        self._menu_node: Node | None = None
        self.empty = Adw.StatusPage(vexpand=True)
        self.empty.add_css_class("compact")
        self.list_stack = Gtk.Stack(vexpand=True)
        self.list_stack.add_named(Gtk.ScrolledWindow(child=self.table, vexpand=True), "rows")
        self.list_stack.add_named(self.empty, "empty")
        listing.append(self.list_stack)
        self.add_named(listing, "on")

        # a source that is off (D21)
        self.off = Adw.StatusPage(icon_name="application-x-addon-symbolic", vexpand=True)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.turn_on = Gtk.Button(label=_("Turn On"))
        self.turn_on.add_css_class("suggested-action")
        self.turn_on.add_css_class("pill")
        self.turn_on.connect("clicked", lambda _b: self.page and self.on_turn_on(self.page.source_id))
        self.settings = Gtk.Button(label=_("Settings…"))
        self.settings.add_css_class("pill")
        self.settings.connect("clicked", lambda _b: self.page and self.on_settings(self.page.source_id,
                                                                                    self.page.setup_key))
        buttons.append(self.turn_on)
        buttons.append(self.settings)
        self.off.set_child(buttons)
        self.add_named(self.off, "off")

        # Other Updates itself: a card per installed source (D25)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=18, margin_end=18,
                      margin_top=18, margin_bottom=18)
        self.overview_title = wrapped("title-2")
        self.overview_title.set_hexpand(True)
        self.overview_description = wrapped()
        self.cards_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.all_settings = Gtk.Button(label=_("Update Sources Settings…"), valign=Gtk.Align.CENTER)
        self.all_settings.connect("clicked", lambda _b: self.on_all_settings())
        head = Gtk.Box(spacing=12)
        head.append(self.overview_title)
        head.append(self.all_settings)
        box.append(head)
        box.append(self.overview_description)
        box.append(self.cards_box)
        self.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=box, maximum_size=900), vexpand=True,
                                          hscrollbar_policy=Gtk.PolicyType.NEVER), "overview")
        self.cards: list[Gtk.Box] = []
        self._columns_of: str | None = None  # the source whose columns the table has

    def show_page(self, page: Page, off_text: str = "") -> None:
        self.page = page
        if page.overview:
            self._show_overview(page)
            return
        if not page.on or page.setup:
            # feature: SOURCES_NEEDS_SETUP
            text = page.empty_text if page.setup else off_text
            self.off.set_title(page.name)
            self.off.set_description("\n\n".join(t for t in (page.description, text) if t))
            self.turn_on.set_visible(not page.on)
            self.settings.set_label(_("Configure…") if page.setup else _("Settings…"))
            self.settings.set_css_classes(["pill", "suggested-action"] if page.setup else ["pill"])
            self.set_visible_child_name("off")
            return
        self.set_visible_child_name("on")
        lines = ([_("The last check failed: {error}").format(error=page.error)] if page.error else []) + page.warnings
        self.notice.set_title(" · ".join(lines))
        self.notice.set_revealed(bool(lines))
        self.error_settings.set_visible(page.error_settings)
        self.error_web.set_visible(bool(page.error_url))
        self.error_actions.set_visible(page.error_settings or bool(page.error_url))
        if self._columns_of != page.source_id:
            self._set_columns(page)
        if not self._update(page):
            self.store.splice(0, self.store.get_n_items(), [Node(r) for r in page.rows])
        self.empty.set_title(page.empty_text)
        self.list_stack.set_visible_child_name("rows" if page.rows else "empty")

    # feature: SOURCES_OVERVIEW
    def _show_overview(self, page: Page) -> None:
        self.overview_title.set_text(page.name)
        self.overview_description.set_text(page.description)
        for card in self.cards:
            self.cards_box.remove(card)
        self.cards = [self._card(c) for c in page.cards]
        for card in self.cards:
            self.cards_box.append(card)
        self.set_visible_child_name("overview")

    def _card(self, card: Card) -> Gtk.Box:
        """A source on the overview: its line with its icon, what it does, and its buttons."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("card")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=14, margin_end=14,
                        margin_top=12, margin_bottom=12)
        box.append(inner)
        box.source_id = card.source_id  # for the tests
        top = Gtk.Box(spacing=8)
        image = Gtk.Image(pixel_size=24)
        set_image(image, ("theme", card.icon))
        top.append(image)
        title = wrapped("heading")
        title.set_text(card.title)
        title.set_hexpand(True)
        top.append(title)
        inner.append(top)
        box.texts = [card.title]  # for the tests
        for text, css in ((card.description, ""), (card.detail, "dim-label")):
            if text:
                line = wrapped(css)
                line.set_text(text)
                inner.append(line)
                box.texts.append(text)
        buttons = Gtk.Box(spacing=8)
        if not card.on:
            turn_on = Gtk.Button(label=_("Turn On"))
            turn_on.add_css_class("suggested-action")
            turn_on.connect("clicked", lambda _b: self.on_turn_on(card.source_id))
            buttons.append(turn_on)
        settings = Gtk.Button(label=_("Configure…") if card.setup else _("Settings…"))
        if card.setup:
            settings.add_css_class("suggested-action")
        settings.connect("clicked", lambda _b: self.on_settings(card.source_id, card.setup_key))
        buttons.append(settings)
        inner.append(buttons)
        box.buttons = [turn_on, settings] if not card.on else [settings]  # for the tests
        return box

    def _update(self, page: Page) -> bool:
        """The same rows again (a mark changed): new nodes for them (a list view binds a row again only for another
        item), the selection kept on its row. False when the rows differ."""
        nodes = [self.store.get_item(i) for i in range(self.store.get_n_items())]
        if [n.data.id for n in nodes] != [r.id for r in page.rows]:
            return False
        selected = self.selection.get_selected_item()
        self.store.splice(0, len(nodes), [Node(r) for r in page.rows])
        if selected is not None:
            for pos in range(self.sorted.get_n_items()):
                if self.sorted.get_item(pos).data.id == selected.data.id:
                    self.selection.set_selected(pos)
                    break
        return True

    def _open(self, url: str) -> None:
        if url and is_web_link(url) and self.ui is not None:
            self.ui.open_web_link(url)

    # feature: SOURCES_ITEM_WEB_PAGE
    def row_menu(self, node: Node | None) -> Gio.Menu | None:
        """A row's menu: Open Web Page, when the source gave the update a page (the action is off otherwise)."""
        self._menu_node = node
        if node is None:
            return None
        self.web_action.set_enabled(bool(node.data.url))
        menu = Gio.Menu()
        menu.append(_("Open Web Page"), "source-row.web")
        return menu

    def _right_click(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        widget = self.table.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and getattr(widget, "kram_node", None) is None:
            widget = widget.get_parent()
        if widget is None or (menu := self.row_menu(widget.kram_node)) is None:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
        popover.set_parent(self.table)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect("closed", lambda p: GLib.idle_add(p.unparent))
        popover.popup()

    def _toggle(self, node: Node | None) -> None:
        if node is not None and self.page is not None:
            self.on_toggle(self.page.source_id, node.data.id)

    def _set_columns(self, page: Page) -> None:
        old = self.table.get_columns()
        for col in [old.get_item(i) for i in range(old.get_n_items())]:
            self.table.remove_column(col)
        for i, title in enumerate(page.columns):
            if i == 0:
                col = column(self.table, title, lambda: _name_cell(lambda c: self._toggle(c.kram_node)), _bind_name,
                             expand=True)
            else:
                col = column(self.table, title, label, _cell(i), width=90)
            col.set_sorter(_sorter(i))
        self.table.sort_by_column(self.table.get_columns().get_item(0), Gtk.SortType.ASCENDING)
        self._columns_of = page.source_id

    def row_ids(self) -> list[str]:
        """The rows' ids in the order shown (for the tests)."""
        return [self.sorted.get_item(i).data.id for i in range(self.sorted.get_n_items())]
