"""Settings → Preferences… for GTK (docs/PLAN.md §10 "Settings window"), as GNOME Settings: a window with an
Adw.NavigationSplitView, a `navigation-sidebar` list on the left (Settings File set apart at its bottom) and
Adw.PreferencesPages on the right. Update Sources opens a second sidebar level: a back arrow, All Sources (the
overview), then a row per source. Not Adw.PreferencesDialog: its page switcher at the top does not scale. On a
narrow window the split view folds into one column.

The pages are drawn from the registry (kram.app.preferences): a SwitchRow per bool, radio rows or a ComboRow per
choice, a SpinRow per int, the columns editor where the columns are. Every row follows its setting, so a change
elsewhere (the header's menu, the Files tab's switch, Restore Defaults) shows here at once. Changes apply at once.
"""
from gi.repository import Adw, Gdk, GLib, GObject, Gtk

from ...app import preferences
from ...app import settings_window as sw
from ...app import source_settings as fields
from ...app.columns import column_title
from ...app.preferences import Pref
from ...i18n import _
from ...sources import secrets
from ..dialog_window import DialogWindow
from ..ui_port import GtkUi
from .update_checks import UpdateChecksPage

TOOLKIT = "gtk"
NARROW = "max-width: 560sp"  # folds the split view into one column


def _sidebar_list() -> Gtk.ListBox:
    box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    box.add_css_class("navigation-sidebar")
    return box


def _sidebar_row(title: str, icon: str, subtitle: str = "", arrow: bool = False) -> Gtk.ListBoxRow:
    box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    box.append(Gtk.Image(icon_name=icon))
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
    texts.append(Gtk.Label(label=title, xalign=0, ellipsize=3))
    sub = None
    if subtitle:
        sub = Gtk.Label(label=subtitle, xalign=0, ellipsize=3)
        sub.add_css_class("dim-label")
        sub.add_css_class("caption")
        texts.append(sub)
    box.append(texts)
    if arrow:
        box.append(Gtk.Image(icon_name="go-next-symbolic"))
    row = Gtk.ListBoxRow(child=box)
    row.title = title
    row.subtitle = sub
    return row


def _content(title: str, child: Gtk.Widget) -> Adw.NavigationPage:
    view = Adw.ToolbarView(content=child)
    view.add_top_bar(Adw.HeaderBar())
    return Adw.NavigationPage(title=title, child=view)


class PrefRows:
    """The rows of the registry's settings on the pages, each following its setting. `ui`: the dialog's port, for a
    question, the folder chooser and a link."""

    def __init__(self, ui: GtkUi | None = None):
        self.ui = ui
        self.refreshers: dict[str, list] = {}
        self.focus: dict[str, Gtk.Widget] = {}  # key → the widget that takes the focus when the page opens at it
        self.folder_rows: dict[str, list[Adw.ActionRow]] = {}  # key → a folders field's rows, one per folder
        self.secret_rows: dict[str, tuple] = {}  # key → a secret's entry, Forget and the note under it

    def changed(self, key: str) -> None:
        self.loading = True  # showing a restored value does not write it back
        try:
            for refresh in self.refreshers.get(key, ()):
                refresh()
        finally:
            self.loading = False

    def _set(self, p: Pref, value) -> None:
        if not getattr(self, "loading", False):
            preferences.set_value(p, value)

    def _follow(self, p: Pref, refresh) -> None:
        self.refreshers.setdefault(p.key, []).append(refresh)

    def add(self, group: Adw.PreferencesGroup, p: Pref) -> None:
        if p.kind == "bool":
            row = Adw.SwitchRow(title=p.label, subtitle=p.tip, title_lines=0, subtitle_lines=0,
                                active=bool(preferences.value(p)))
            row.connect("notify::active", lambda r, _p: self._set(p, r.get_active()))
            self._follow(p, lambda: row.get_active() != bool(preferences.value(p))
                         and row.set_active(bool(preferences.value(p))))
            group.add(row)
        elif p.kind == "choice" and len(p.choices) <= 3:  # a few: all of them in sight
            first = None
            buttons = []
            for value, label in p.choices:
                check = Gtk.CheckButton(active=preferences.value(p) == value, valign=Gtk.Align.CENTER)
                if first is None:
                    first = check
                else:
                    check.set_group(first)
                check.connect("toggled", lambda c, v=value: c.get_active() and self._set(p, v))
                row = Adw.ActionRow(title=label, activatable_widget=check)
                row.add_prefix(check)
                group.add(row)
                buttons.append((value, check))

            def load():
                for value, check in buttons:
                    if check.get_active() != (preferences.value(p) == value):
                        check.set_active(preferences.value(p) == value)
            self._follow(p, load)
        elif p.kind == "choice":
            values = [value for value, _label in p.choices]
            row = Adw.ComboRow(title=p.label, subtitle=p.tip,
                               model=Gtk.StringList.new([label for _value, label in p.choices]))
            row.set_selected(values.index(preferences.value(p)))
            row.connect("notify::selected", lambda r, _p: self._set(p, values[r.get_selected()]))
            self._follow(p, lambda: row.get_selected() != values.index(preferences.value(p))
                         and row.set_selected(values.index(preferences.value(p))))
            group.add(row)
        elif p.kind == "int":
            row = Adw.SpinRow.new_with_range(*p.range, 1)
            row.set_title(p.label)
            row.set_title_lines(0)
            row.set_value(preferences.value(p))
            row.set_subtitle(preferences.suffix(p, preferences.value(p)).strip())

            def set_int(r, _p):
                v = int(r.get_value())
                r.set_subtitle(preferences.suffix(p, v).strip())
                self._set(p, v)
            row.connect("notify::value", set_int)
            self._follow(p, lambda: int(row.get_value()) != preferences.value(p) and row.set_value(preferences.value(p)))
            group.add(row)
        elif p.kind == "folders":
            self._folders(group, p)
        elif p.kind == "secret":
            self._secret(group, p)
        elif p.kind == "columns":
            editor = ColumnsEditor()
            group.set_description(_("Status, Origin and Package are always shown. Drag a column by its handle, or "
                                    "move it with Alt+↑ and Alt+↓."))
            group.add(editor)
            self._follow(p, editor.load)
        if p.link and p.kind != "secret":  # a secret's is on its note's row
            row = Adw.ActionRow(title=p.label)
            row.add_suffix(self._link(p))
            group.add(row)

    # feature: SETTINGS_SOURCE_HELP_LINK
    def _link(self, p: Pref) -> Gtk.Button:
        button = Gtk.Button(label=fields.link_title(p), valign=Gtk.Align.CENTER, name=p.key + "/link")
        button.connect("clicked", lambda _b: self.ui is not None and fields.open_link(p, self.ui.open_web_link))
        return button

    # feature: SETTINGS_SOURCE_FOLDERS
    def _folders(self, group: Adw.PreferencesGroup, p: Pref) -> None:
        expander = Adw.ExpanderRow(title=fields.field_label(p), subtitle=p.tip, expanded=True, name=p.key)
        add = Gtk.Button(label=fields.add_folder_label(), valign=Gtk.Align.CENTER)
        add.connect("clicked", lambda _b: self.ui is not None and self.ui.choose_folder(
            fields.add_folder_label(), lambda path: path and fields.add_folder(p, path)))
        expander.add_suffix(add)
        group.add(expander)
        rows: list[Adw.ActionRow] = []

        def load():
            for row in rows:
                expander.remove(row)
            rows.clear()
            for i, folder in enumerate(fields.folders(p)):
                row = Adw.ActionRow(title=folder.path, title_lines=1)
                row.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
                recursive = Gtk.CheckButton(label=fields.recursive_label(), active=folder.recursive,
                                            tooltip_text=fields.recursive_tip(), valign=Gtk.Align.CENTER)
                recursive.connect("toggled", lambda c, i=i: fields.set_recursive(p, i, c.get_active()))
                remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                    tooltip_text=fields.remove_folder_label())
                remove.add_css_class("flat")
                remove.connect("clicked", lambda _b, i=i: fields.remove_folder(p, i))
                row.add_suffix(recursive)
                row.add_suffix(remove)
                expander.add_row(row)
                rows.append(row)
            if not rows:
                row = Adw.ActionRow(title=fields.no_folders_text())
                row.add_css_class("dim-label")
                expander.add_row(row)
                rows.append(row)
        load()
        self.folder_rows[p.key] = rows
        self._follow(p, load)
        self.focus[p.key] = add

    # feature: SETTINGS_SOURCE_SECRET
    def _secret(self, group: Adw.PreferencesGroup, p: Pref) -> None:
        # the peek icon is its Show; the apply button its Keep
        entry = Adw.PasswordEntryRow(title=fields.field_label(p), show_apply_button=True, name=p.key)
        forget = Gtk.Button(label=fields.forget_label(), valign=Gtk.Align.CENTER)
        forget.add_css_class("flat")
        entry.add_suffix(forget)
        note = Adw.ActionRow(title="", subtitle=p.tip, title_lines=0, subtitle_lines=0)
        note.add_css_class("property")
        if p.link:
            note.add_suffix(self._link(p))
        group.add(entry)
        group.add(note)

        def load():
            note.set_title(fields.secret_note(p))
            forget.set_sensitive(bool(fields.secret_where(p)))

        def keep(file_ok: bool = False) -> None:
            value = entry.get_text().strip()
            if not value:
                return
            try:
                fields.keep_secret(p, value, file_ok=file_ok)
            except secrets.Unavailable:
                if self.ui is not None:
                    self.ui.ask(fields.file_question(p), lambda answer: answer == fields.KEEP_IN_FILE and keep(True))
                return
            entry.set_text("")

        entry.connect("apply", lambda _e: keep())
        entry.connect("entry-activated", lambda _e: keep())
        forget.connect("clicked", lambda _b: fields.forget_secret(p))
        load()
        self.secret_rows[p.key] = (entry, forget, note)
        self._follow(p, load)
        self.focus[p.key] = entry


# feature: SETTINGS_COLUMNS
class ColumnsEditor(Gtk.ListBox):
    """The package list's columns that may be hidden, in its order: a switch shows one, its handle drags it to
    another place (Alt+↑ ↓ from the keyboard). The list in the window follows at once (kram.gtk.package_list), and
    this follows the list."""

    def __init__(self):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE)
        self.add_css_class("boxed-list")
        self.rows: dict[int, Adw.SwitchRow] = {}
        self._shown: tuple[list[int], set[int]] | None = None
        self.load()

    def load(self) -> None:
        order, hidden = preferences.shown_columns(TOOLKIT)
        if self._shown == (order, hidden):
            return
        focused = next((c for c, r in self.rows.items() if r.has_focus()), None)
        self._shown = (order, set(hidden))
        self.remove_all()
        self.rows = {}
        for col in order:
            row = Adw.SwitchRow(title=column_title(col), active=col not in hidden)
            handle = Gtk.Image(icon_name="list-drag-handle-symbolic", tooltip_text=_("Drag to move"))
            handle.add_css_class("dim-label")
            row.add_prefix(handle)
            drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag.connect("prepare", lambda _s, _x, _y, c=col: Gdk.ContentProvider.new_for_value(str(c)))
            drag.connect("drag-begin", lambda s, _d, r=row: s.set_icon(Gtk.WidgetPaintable.new(r), 0, 0))
            row.add_controller(drag)
            drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop.connect("drop", lambda _t, value, _x, _y, c=col: self.move_to(int(value), c))
            row.add_controller(drop)
            keys = Gtk.EventControllerKey()
            keys.connect("key-pressed", self._key, col)
            row.add_controller(keys)
            row.connect("notify::active", self._switched)
            self.append(row)
            self.rows[col] = row
        if focused is not None:
            self.rows[focused].grab_focus()

    def order(self) -> list[int]:
        return list(self._shown[0])

    def hidden(self) -> set[int]:
        return {c for c, r in self.rows.items() if not r.get_active()}

    def _switched(self, _row, _param) -> None:
        self._shown = (self.order(), self.hidden())
        preferences.set_shown_columns(TOOLKIT, *self._shown)

    def move_to(self, col: int, target: int) -> bool:
        """`col` to where `target` is (a drop on its row)."""
        order = self.order()
        if col not in order or target not in order or col == target:
            return False
        order.insert(order.index(target), order.pop(order.index(col)))
        preferences.set_shown_columns(TOOLKIT, order, self.hidden())  # load() shows it
        return True

    def move(self, col: int, by: int) -> None:
        order = self.order()
        i = order.index(col)
        if 0 <= i + by < len(order):
            order.insert(i + by, order.pop(i))
            preferences.set_shown_columns(TOOLKIT, order, self.hidden())
            self.rows[col].grab_focus()

    def _key(self, _controller, keyval: int, _code: int, state: Gdk.ModifierType, col: int) -> bool:
        if state & Gdk.ModifierType.ALT_MASK and keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.move(col, -1 if keyval == Gdk.KEY_Up else 1)
            return True
        return False


# feature: SETTINGS_WINDOW
class SettingsDialog(DialogWindow):
    SIZE_KEY = "settings"

    def __init__(self):
        # the smallest size it folds into, which a dialog with breakpoints needs
        super().__init__(sw.window_title(), 900, 640, width_request=360,
                         height_request=300)
        self.ui = GtkUi(self)
        self.prefs = PrefRows(self.ui)
        self.setup_rows: dict[str, Adw.ActionRow] = {}  # source id → its "Needs setup" line
        self.source_settings: dict[str, list[Gtk.Widget]] = {}  # source id → what its Check for updates hides
        self.pages: dict[str, Adw.NavigationPage] = {}  # page id → its content page
        self.update_checks: UpdateChecksPage | None = None
        self.content = Adw.NavigationView()
        self.side = Adw.NavigationView()

        # the first level: the pages, Settings File apart at the bottom
        self.main_list = _sidebar_list()
        self.file_list = _sidebar_list()
        self.main_rows: dict[str, Gtk.ListBoxRow] = {}
        for page in preferences.pages_for(TOOLKIT):
            row = _sidebar_row(page.title, page.symbolic, arrow=page.id == preferences.UPDATE_SOURCES)
            row.page_id = page.id
            self.main_rows[page.id] = row
            (self.file_list if page.id == preferences.SETTINGS_FILE else self.main_list).append(row)
            self.pages[page.id] = _content(page.title, self._build(page))
        self.main_list.connect("row-selected", self._main_selected)
        self.file_list.connect("row-selected", self._file_selected)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.append(Gtk.ScrolledWindow(child=self.main_list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        column.append(Gtk.Separator())
        column.append(self.file_list)
        self.side.add(_content(sw.window_title(), column))

        # the second level: the update sources
        self.sources_list = _sidebar_list()
        self.source_rows: dict[str, Gtk.ListBoxRow] = {}
        overview = _sidebar_row(_("All Sources"), "view-grid-symbolic")
        overview.page_id = preferences.UPDATE_SOURCES
        self.sources_list.append(overview)
        self.source_rows[preferences.UPDATE_SOURCES] = overview
        for source in sw.sources():
            row = _sidebar_row(source.name, source.icon + "-symbolic", subtitle=source.state_text)
            row.page_id = source.page
            self.sources_list.append(row)
            self.source_rows[source.page] = row
            self.pages[source.page] = _content(source.name, self._source_page(source))
        self.sources_list.connect("row-selected", lambda _l, row: row is not None and self._show(row.page_id))
        self.sources_side = _content(preferences.page(preferences.UPDATE_SOURCES).title,
                                     Gtk.ScrolledWindow(child=self.sources_list,
                                                        hscrollbar_policy=Gtk.PolicyType.NEVER))

        self.split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(title=sw.window_title(), child=self.side),
                                             content=Adw.NavigationPage(title=sw.window_title(), child=self.content),
                                             min_sidebar_width=230, max_sidebar_width=270)
        self.set_content(self.split)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(NARROW))
        narrow.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(narrow)
        self.main_list.select_row(self.main_list.get_row_at_index(0))
        self.set_focus(self.main_list.get_row_at_index(0))  # else GTK gives it to the other list, whose row it selects

        focus = Gtk.EventControllerFocus()  # the Update Checks page can change outside Kram (UpdateChecksPage)
        focus.connect("enter", lambda _c: self.update_checks is not None and self.update_checks.refresh())
        self.add_controller(focus)
        self.connect("closed", self._closed)
        preferences.watch(self._pref_changed)

    # ---------------------------------------------------------------- moving between the pages

    def _show(self, page_id: str) -> None:
        page = self.pages[page_id]
        if self.content.get_visible_page() is not page:
            self.content.replace([page])
        self.split.set_show_content(True)
        if page_id == preferences.UPDATE_CHECKS and self.update_checks is not None:
            self.update_checks.refresh()

    def _main_selected(self, _list, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        self.file_list.unselect_all()
        if row.page_id == preferences.UPDATE_SOURCES:
            if self.side.get_visible_page() is not self.sources_side:
                self.side.push(self.sources_side)
            self.sources_list.select_row(self.source_rows[preferences.UPDATE_SOURCES])
            self._show(preferences.UPDATE_SOURCES)
        else:
            self._show(row.page_id)

    def _file_selected(self, _list, row: Gtk.ListBoxRow | None) -> None:
        if row is not None:
            self.main_list.unselect_all()
            self._show(row.page_id)

    def show_page(self, page_id: str, focus: str = "") -> None:
        """`focus`: a setting's key, whose field takes the focus (an error's Settings…, Configure…)."""
        if (widget := self.prefs.focus.get(focus)) is not None:
            GLib.idle_add(lambda: widget.grab_focus() and False)  # once the page is on screen
        if page_id in self.source_rows:
            self.main_list.select_row(self.main_rows[preferences.UPDATE_SOURCES])
            self.sources_list.select_row(self.source_rows[page_id])
        elif page_id == preferences.SETTINGS_FILE:
            if self.side.get_visible_page() is self.sources_side:
                self.side.pop()
            self.file_list.select_row(self.main_rows[page_id])
        else:
            if self.side.get_visible_page() is self.sources_side:
                self.side.pop()
            self.main_list.select_row(self.main_rows[page_id])

    def current_page(self) -> str:
        visible = self.content.get_visible_page()
        return next(page_id for page_id, page in self.pages.items() if page is visible)

    def _pref_changed(self, key: str) -> None:
        self.prefs.changed(key)
        if key.startswith(preferences.SOURCE_PAGE):  # turned on or off, or a required setting given
            self._show_state(key.removeprefix(preferences.SOURCE_PAGE).rpartition("/")[0])

    def _show_state(self, source_id: str) -> None:
        """A source turned on or off: its line in the sidebar and in All Sources says so."""
        if (source := sw.source(source_id)) is None:
            return
        if (setup := self.setup_rows.get(source_id)) is not None:
            setup.set_title(sw.setup_note(source))
            setup.set_visible(bool(setup.get_title()))
        for widget in self.source_settings.get(source_id, ()):
            widget.set_visible(sw.shows_settings(source))
        if (row := self.source_rows.get(source.page)) is not None and row.subtitle is not None:
            row.subtitle.set_label(source.state_text)
        if (overview := self.overview_rows.get(source.page)) is not None:
            overview.set_subtitle(source.state_text)

    def _closed(self, _dialog) -> None:
        preferences.unwatch(self._pref_changed)
        if self.update_checks is not None:
            self.update_checks.close_page()

    # ---------------------------------------------------------------- the pages

    def _build(self, page: preferences.Page) -> Gtk.Widget:
        if page.id == preferences.UPDATE_CHECKS:
            self.update_checks = UpdateChecksPage()
            return self.update_checks
        prefs_page = Adw.PreferencesPage()
        if page.id == preferences.UPDATE_SOURCES:
            self._sources(prefs_page)
        elif page.id == preferences.SETTINGS_FILE:
            self._settings_file(prefs_page)
        else:
            # feature: SETTINGS_REGISTRY, SETTINGS_PAGE_GENERAL, SETTINGS_PAGE_APPEARANCE, SETTINGS_FILES_VIEW
            self._prefs(prefs_page, page.id)
        return prefs_page

    def _prefs(self, prefs_page: Adw.PreferencesPage, page_id: str) -> list[Adw.PreferencesGroup]:
        added = []
        for title, prefs in preferences.groups(TOOLKIT, page_id):
            group = Adw.PreferencesGroup(title=title)
            for p in prefs:
                self.prefs.add(group, p)
            prefs_page.add(group)
            added.append(group)
        return added

    # feature: SETTINGS_PAGE_UPDATE_SOURCES, SOURCES_SETTINGS_STATE
    def _sources(self, prefs_page: Adw.PreferencesPage) -> None:
        group = Adw.PreferencesGroup(description=sw.pages_intro())
        self.overview_rows: dict[str, Adw.ActionRow] = {}
        for source in sw.sources():
            row = Adw.ActionRow(title=source.name, subtitle=source.state_text, activatable=True)
            row.add_prefix(Gtk.Image(icon_name=source.icon + "-symbolic"))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
            row.connect("activated", lambda _r, p=source.page: self.show_page(p))
            group.add(row)
            self.overview_rows[source.page] = row
        prefs_page.add(group)

    # feature: SETTINGS_SOURCE_FORM
    def _source_page(self, source: sw.Source) -> Gtk.Widget:
        if source.state == "missing":
            status = Adw.StatusPage(icon_name=source.icon, title=source.name, description=source.description)
            return status
        prefs_page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(description=source.description)
        # feature: SETTINGS_SOURCE_OFF_HIDES
        hidden: list[Gtk.Widget] = []  # what comes after Check for updates, while the source is off
        # the tray switch; the tray icon that sums the sources up is kram.notifier.tray, one for both
        # feature: TRAY_SOURCES_BREAKDOWN
        for i, field in enumerate(sw.common_fields(source)):
            row = Adw.SwitchRow(title=field.label, subtitle=field.tip, active=field.on, sensitive=field.editable)
            if field.editable:
                row.connect("notify::active", lambda r, _p, key=field.key: sw.set_common(source, key, r.get_active()))
            group.add(row)
            if i:
                hidden.append(row)
        if note := sw.source_note(source):
            group.add(Adw.ActionRow(title=note, title_lines=0))
        # feature: SOURCES_NEEDS_SETUP
        setup = Adw.ActionRow(title=sw.setup_note(source), title_lines=0, visible=bool(sw.setup_note(source)))
        setup.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
        setup.add_css_class("warning")
        group.add(setup)
        self.setup_rows[source.id] = setup
        prefs_page.add(group)
        self._about(prefs_page, source)
        hidden += self._prefs(prefs_page, source.page)
        self.source_settings[source.id] = hidden
        for widget in hidden:
            widget.set_visible(sw.shows_settings(source))
        return prefs_page

    # feature: SETTINGS_SOURCE_ABOUT
    def _about(self, prefs_page: Adw.PreferencesPage, source: sw.Source) -> None:
        """How the source works, and its web pages: shown whether it is on or not."""
        about, links = sw.about(source), sw.about_links(source)
        if not about and not links:
            return
        group = Adw.PreferencesGroup(title=_("How it works"))
        for paragraph in about:
            label = Gtk.Label(label=paragraph, wrap=True, xalign=0, selectable=True, margin_bottom=6)
            group.add(label)
        for link in links:
            row = Adw.ActionRow(title=link.title, subtitle=link.url, activatable=True, tooltip_text=link.url)
            row.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
            row.connect("activated", lambda _r, url=link.url: self.ui.open_web_link(url))
            group.add(row)
        prefs_page.add(group)

    # feature: SETTINGS_PAGE_FILE
    def _settings_file(self, prefs_page: Adw.PreferencesPage) -> None:
        group = Adw.PreferencesGroup(title=_("Settings file"), description=sw.file_intro())
        for path, folder, note in ((sw.settings_path(), False, ""), (sw.sources_dir(), True, sw.sources_dir_note())):
            row = Adw.ActionRow(title=sw.display_path(path, folder), subtitle=note, tooltip_text=str(path))
            button = Gtk.Button(label=_("Open Folder"), valign=Gtk.Align.CENTER, sensitive=path.exists())
            button.connect("clicked", lambda _b, p=path: self.ui.show_in_file_manager(str(p)))
            row.add_suffix(button)
            group.add(row)
        prefs_page.add(group)
        # feature: SETTINGS_RESTORE_DEFAULTS
        group = Adw.PreferencesGroup(title=_("Restore defaults"), description=sw.restore_intro())
        self.restore_buttons: dict[str, Gtk.Button] = {}
        for page in preferences.pages_for(TOOLKIT):
            if not page.restorable:
                continue
            row = Adw.ActionRow(title=page.title, subtitle=page.restore_note)
            button = Gtk.Button(label=sw.restore_label(), valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda _b, p=page.id: preferences.restore_page(TOOLKIT, p))
            row.add_suffix(button)
            self.restore_buttons[page.id] = button
            group.add(row)
        prefs_page.add(group)
        group = Adw.PreferencesGroup()
        self.restore_all = Gtk.Button(label=sw.restore_all_label(), halign=Gtk.Align.CENTER)
        self.restore_all.add_css_class("destructive-action")
        self.restore_all.add_css_class("pill")
        self.restore_all.connect("clicked", lambda _b: self.ask_restore_all())
        group.add(self.restore_all)
        prefs_page.add(group)

    def ask_restore_all(self) -> None:
        self.ui.ask(sw.restore_all_question(),
                    lambda answer: answer == sw.RESTORE and preferences.restore_all(TOOLKIT))
