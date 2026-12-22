"""The main window for GTK: a view of kram.app.browser.Browser, as kram.qt.main_window is. It builds the widgets
(docs/GTK_FRONTEND.md §6), wires them to Browser and shows its dialogs.

The dialogs are in kram.gtk.dialogs.
"""
import json
import os
from collections.abc import Callable
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import HOMEPAGE, __version__
from ..app import preferences
from ..app.actions import ActionState, DynamicItem
from ..app.browser import Browser, ReposChoice, Wait, rpm_path
from ..app.custom_filters import CustomFilters
from ..app.details import DETAILS_TAB_KEY
from ..app.doc import Doc
from ..app.mirrors import MirrorChoice
from ..app.package_list import Sort
from ..app.progress import BUSY
from ..app.release_watch import BUTTON_ICONS as RELEASE_ICONS
from ..app.release_watch import ReleaseWatcher
from ..core import releases
from ..core.model import CatalogSnapshot, PkgRow, TransactionPreview
from ..core.search import Mode
from ..core.settings import store as settings
from ..i18n import _
from . import icons
from .actions import WindowActions, action_name
from .details import DetailsView
from .dialog_window import topmost
from .dialogs.apply import ApplyDialog
from .dialogs.cache import CacheDialog
from .dialogs.copr import CoprDialog
from .dialogs.filters import FiltersDialog
from .dialogs.history import HistoryWindow
from .dialogs.install import InstallDialog
from .dialogs.mirrors import MirrorsDialog
from .dialogs.progress import ProgressDialog
from .dialogs.repos import ReposDialog
from .dialogs.settings import SettingsDialog
from .dialogs.upgrade import UpgradeDialog
from .dialogs.wait import WaitDialog
from .doc_view import DocView, release_notes
from .loop import GtkScheduler, post, when_opened
from .package_list import PackageListView
from .search import SearchBox
from .sidebar import Sidebar
from .source_page import SourcePage
from .status_bar import StatusBar
from .ui_port import GtkUi

# The header bar's icons, each with fallbacks: Adwaita's names first, then the ones Breeze, Papirus and themes built
# on them (Klassy) have — GTK does not fall back to Adwaita from a theme that does not inherit it
HEADER_ICONS = {
    "reload": ("view-refresh-symbolic",),
    "mark_upgrades": ("software-update-available-symbolic", "update-medium-symbolic",
                      "system-software-update-symbolic", "system-software-update"),
    "repos": ("preferences-system-symbolic", "configure-symbolic", "emblem-system-symbolic"),
    "copr": ("application-x-addon-symbolic", "folder-cloud-symbolic", "preferences-plugin-symbolic",
             "folder-remote-symbolic"),
    "menu": ("open-menu-symbolic", "application-menu-symbolic", "application-menu"),
}


def header_icon(key: str) -> str:
    """The first icon of HEADER_ICONS[key] the theme has; the first name (GTK's missing-icon image) if none."""
    names = HEADER_ICONS[key]
    return icons.first_themed(names) or names[0]


WINDOW_KEY = "gtk/window"             # {"width", "height", "maximized"}
PANES_KEY = "gtk/panes"               # {"sidebar", "details"}: the two dividers' positions
COLUMNS_KEY = preferences.GTK_COLUMNS  # the package list's {"order", "widths", "hidden"}
WAIT_PAINT_MS = 100   # from a new text of the open wait dialog to work that keeps the interface from drawing
# the actions whose dialogs the GTK front end does not have yet (phase 2, §7.4 steps 4–5); not translated yet



def toolkit_versions() -> str:
    """The toolkit this front end runs on, for About: GTK's and libadwaita's versions."""
    return (f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}, "
            f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()}")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Kram", icon_name=app.get_application_id())
        self._restore_size()
        self._closing = False
        self._history: HistoryWindow | None = None
        self._wait_dialog: WaitDialog | None = None
        self.status = StatusBar(lambda: self.browser.open_repos())
        self.ui = GtkUi(self, self.status.message)
        self.details = DetailsView(self.ui)
        self.scheduler = GtkScheduler()
        # feature: DIALOG_APPLY_CONFLICTS
        self.browser = b = Browser(self, self.ui, self.scheduler, self.details, post,
                                       front_package="kram-gtk")
        self.dnf, self.catalog, self.helper, self.marker = b.dnf, b.catalog, b.helper, b.marker
        self.custom_filters = b.custom_filters = CustomFilters(b.sidebar, self.catalog, self.dnf,
                                                               lambda: b.snapshot, b.ui, self._edit_filters)
        self.acts = WindowActions(self, app)
        self.acts.set_downgrade_source(b.downgrade_items)
        self.search = SearchBox(b.search)
        # the "Fedora N" button: on Reload, Bodhi is asked whether a new release is out
        self.releases = ReleaseWatcher(post)
        self.upgrade_action = Gio.SimpleAction(name="upgrade", enabled=False)
        self.upgrade_action.connect("activate", lambda _a, _p: self.open_upgrade())
        self.add_action(self.upgrade_action)
        self._upgrade_dialog: UpgradeDialog | None = None
        self._build()
        self._connect_actions()
        self._restore_settings()
        self.set_root(os.geteuid() == 0)
        self.connect("close-request", self._close_request)
        preferences.changed.connect(self._pref_changed)
        b.reload()

    # ---------------------------------------------------------------- construction

    def set_root(self, on: bool) -> None:
        """Run as root: the header tinted red (.kram-root in app.py's CSS) and the ROOT badge beside the title."""
        (self.add_css_class if on else self.remove_css_class)("kram-root")
        self.root_badge.set_visible(on)

    # feature: WINDOW_HEADER_BUTTONS
    def _build(self) -> None:
        b = self.browser
        # feature: WINDOW_ROOT_INDICATOR
        # TRANSLATORS: the badge in the header of the GTK window when Kram runs as root
        self.root_badge = Gtk.Label(label=_("ROOT"), valign=Gtk.Align.CENTER, visible=False,
                                    tooltip_text=_("changes need no password"))
        self.root_badge.add_css_class("kram-root-badge")
        title = Gtk.Box(spacing=8)
        title.append(Adw.WindowTitle(title="Kram", subtitle=_("Package Manager")))
        title.append(self.root_badge)
        header = Adw.HeaderBar(title_widget=title)
        reload_tip = f"{self.acts.defs['reload'].label} (Ctrl+R)"
        reload = self.reload_button = Gtk.Button(icon_name=header_icon("reload"), action_name="win.reload",
                                                 tooltip_text=reload_tip)
        # feature: SOURCES_RELOAD_MENU
        # in Reload's place while an update source is on: the same button with an arrow (_refresh_header_menus)
        self.reload_split = Adw.SplitButton(icon_name=header_icon("reload"), action_name="win.reload",
                                            tooltip_text=reload_tip, visible=False)
        # feature: MARK_UPGRADE_SPLIT_BUTTON
        mark = self.mark_split = Adw.SplitButton(icon_name=header_icon("mark_upgrades"),
                                                 action_name=f"win.{action_name('mark_upgrades')}",
                                                 menu_model=self.acts.mark_upgrades_menu(),
                                                 tooltip_text=self.acts.defs["mark_upgrades"].tip)
        self._header_menus: tuple = ()
        apply = Gtk.Button(label=self.acts.defs["apply"].label, action_name="win.apply",
                           tooltip_text=self.acts.defs["apply"].tip)
        # blue only while there is something to apply: a dimmed blue button would draw the eye for nothing
        def accent_when_sensitive(button, _pspec=None):
            if button.get_sensitive():
                button.add_css_class("suggested-action")
            else:
                button.remove_css_class("suggested-action")
        apply.connect("notify::sensitive", accent_when_sensitive)
        accent_when_sensitive(apply)
        for w in (reload, self.reload_split, mark, apply):
            header.pack_start(w)
        self.menu_button = Gtk.MenuButton(icon_name=header_icon("menu"), menu_model=self.acts.main_menu(),
                                          primary=True)
        header.pack_end(self.menu_button)
        header.pack_end(self.search)
        # after Apply, in the Qt toolbar's order: repositories, COPR, then the Fedora release button
        for action_id in ("repos", "copr"):
            header.pack_start(Gtk.Button(icon_name=header_icon(action_id),
                                         action_name=f"win.{action_name(action_id)}",
                                         tooltip_text=self.acts.defs[action_id].label))
        first, fallback = RELEASE_ICONS
        self.upgrade_button = Gtk.Button(action_name="win.upgrade", child=Adw.ButtonContent(
            label="Fedora", icon_name=icons.first_themed((first, fallback)) or header_icon("mark_upgrades")))
        header.pack_start(self.upgrade_button)
        self.releases.changed.connect(self.update_release_button)
        # feature: RELEASE_WATCH
        b.refreshed.connect(self.releases.check)
        self.update_release_button()
        self.menu_bar = Gtk.PopoverMenuBar.new_from_model(self.acts.menu_bar())

        # the package list, with what it says while it is empty over it
        self.list = PackageListView(b.packages)
        self.list.view.add_controller(self.acts.table_shortcuts())
        self.list.on_current = lambda pos: b.current_changed(self.list.current_row())
        self.list.on_selection = self._selection_changed
        self.list.on_sort = self._sorted
        self.list.on_status_click = self._status_click
        self.list.on_context_menu = self._context_menu
        # feature: LIST_DOUBLE_CLICK_MARK
        self.list.on_activate = lambda pos: self.marker.toggle_likely(b.packages.row(pos))
        self.empty = DocView(margin=24)
        self.empty.set_halign(Gtk.Align.CENTER)
        self.empty.set_valign(Gtk.Align.CENTER)
        self.empty.on_link = lambda kind, target: b.empty_link(target) if kind == "action" else None
        self.empty.set_visible(False)
        overlay = Gtk.Overlay(child=self.list, vexpand=True)
        overlay.add_overlay(self.empty)
        # feature: SEARCH_RESULTS_BANNER
        self.banner = Adw.Banner(button_label=_("Clear Search"), use_markup=False, revealed=False)
        self.banner.connect("button-clicked", lambda _b: b.clear_search())
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_box.append(self.banner)
        list_box.append(overlay)
        # an update source's page in place of the package list (Other Updates)
        self.source_page = SourcePage()
        self.source_page.on_turn_on = b.other.turn_on
        self.source_page.on_toggle = b.other.toggle
        self.source_page.on_all_settings = lambda: self.open_preferences(preferences.UPDATE_SOURCES)
        self.source_page.on_settings = lambda source_id, key="": self.open_preferences(preferences.SOURCE_PAGE
                                                                                       + source_id, key)
        self.source_page.ui = self.ui
        self.list_stack = Gtk.Stack(vexpand=True)
        self.list_stack.add_named(list_box, "packages")
        self.list_stack.add_named(self.source_page, "source")

        self.details.on_link = b.follow_link
        self.details.on_web = self.ui.open_web_link
        self.details.set_size_request(-1, 120)  # the details can shrink to their tabs, not vanish
        self.vpaned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, start_child=self.list_stack, end_child=self.details,
                                shrink_end_child=False, resize_end_child=False, position=520)
        self.sidebar = Sidebar(b.sidebar)
        self.sidebar.on_context_menu = self._sidebar_menu
        # feature: SIDEBAR_CUSTOM_FILTER_EDIT
        self.sidebar.on_activate = self.custom_filters.activated
        self.sidebar.set_size_request(180, -1)
        self.hpaned = Gtk.Paned(start_child=self.sidebar, end_child=self.vpaned, shrink_start_child=False,
                                resize_start_child=False, position=270)

        view = Adw.ToolbarView(content=self.hpaned)
        view.add_top_bar(header)
        view.add_top_bar(self.menu_bar)
        view.add_bottom_bar(self.status)
        self.set_content(view)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)  # an .rpm from the file manager
        drop.connect("drop", self._dropped)
        self.add_controller(drop)
        self._show_menu_bar(preferences.value(preferences.MENU_BAR))

        self._popover = Gtk.PopoverMenu(has_arrow=False)
        self._popover.connect("closed", lambda p: GLib.idle_add(self._unparent_popover))

    def _connect_actions(self) -> None:
        acts, b = self.acts, self.browser
        for action_id, slot in [
            ("reload", b.refresh_metadata), ("reload_cache", b.reload),
            # feature: MARK_UPGRADE_ALL, MARK_UNNEEDED
            ("mark_upgrades", b.mark_all_upgrades), ("mark_unneeded", self.marker.mark_unneeded),
            # feature: MARK_APPLY_BUTTON, MARK_UNMARK_ALL
            ("apply", b.apply), ("unmark_all", b.unmark_all),
            ("properties", lambda: self.details.select_name("general")),
            ("why_blocked", lambda: self.details.select_name("dependencies")),
            ("find", self.search.focus), ("back", b.go_back), ("quit", self.close), ("about", self.about),
            # feature: MARK_UNMARK_ONE
            ("copy_name", b.copy_names), ("copy_nevra", b.copy_nevras), ("unmark", b.unmark_selected),
            # feature: LIST_VERSION_LOCK
            ("lock", lambda: b.set_version_lock(True)), ("unlock", lambda: b.set_version_lock(False)),
            ("filters", lambda: self.custom_filters.edit()), ("new_filter", self.new_filter_from_view),
            ("open_file", lambda: self.open_package_file()), ("history", self.open_history), ("show_in_history", self.show_in_history),
            ("repos", b.open_repos), ("copr", self.open_copr), ("cache", self.open_cache), ("preferences", self.open_preferences),
            # feature: MARKINGS_FILE, MARKINGS_CSV_EXPORT
            ("save_marks", b.save_marks), ("read_marks", b.read_marks), ("export_csv", b.export_csv),
        ]:
            acts.connect(action_id, slot)
        from ..app.actions import MARK_ACTIONS, mark_id, mark_upgrades_id
        from ..app.browser import UPGRADE_KINDS
        # feature: MARK_UPGRADE_BY_ADVISORY
        for kind in UPGRADE_KINDS:
            acts.connect(mark_upgrades_id(kind), lambda k=kind: self.marker.mark_upgrades(k))
        # feature: MARK_INSTALL_REMOVE
        for mark in MARK_ACTIONS:
            acts.connect(mark_id(mark), lambda m=mark: b.mark_selected(m))

    def _edit_filters(self, filters, snap, select, new, resolve_provides, done) -> None:
        FiltersDialog(filters, snap, done, select=select, new=new, resolve_provides=resolve_provides).present(self)

    # feature: DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW
    def new_filter_from_view(self) -> None:
        self.custom_filters.new_from_view(self.browser.filter, self.search.entry.get_text(),
                                          Mode(self.search.mode_box.get_selected()))

    def _sorted(self, column: int, descending: bool) -> None:
        self.browser.user_sorted(column, descending)
        self.browser.packages.sort(column, descending)

    # ---------------------------------------------------------------- settings and lifetime

    def _restore_size(self) -> None:
        try:
            saved = json.loads(settings.get(WINDOW_KEY, "{}"))
        except (TypeError, ValueError):
            saved = {}
        self.set_default_size(saved.get("width", 1320), saved.get("height", 860))
        if saved.get("maximized"):
            self.maximize()

    def _restore_settings(self) -> None:
        try:
            panes = json.loads(settings.get(PANES_KEY, "{}"))
        except (TypeError, ValueError):
            panes = {}
        try:
            self.list.restore_columns(preferences.columns_state("gtk"))
        except (TypeError, ValueError):
            pass
        self.hpaned.set_position(panes.get("sidebar", 270))
        self.vpaned.set_position(panes.get("details", 520))
        self.details.select_name(settings.get(DETAILS_TAB_KEY, "description"))
        self.browser.restore_settings()
        self.custom_filters.restore()

    # feature: WINDOW_PANES_SAVED
    def _save_settings(self) -> None:
        settings.set(DETAILS_TAB_KEY, self.details.current_name())
        width, height = self.get_default_size()
        settings.set(WINDOW_KEY, json.dumps({"width": width, "height": height, "maximized": self.is_maximized()}))
        preferences.set_columns_state("gtk", self.list.column_state())
        settings.set(PANES_KEY, json.dumps({"sidebar": self.hpaned.get_position(),
                                            "details": self.vpaned.get_position()}))

    def _pref_changed(self, key: str) -> None:
        if key == preferences.MENU_BAR:
            self._show_menu_bar(preferences.value(key))
        elif key == preferences.WATCH_RELEASES:
            self.update_release_button()

    # feature: RELEASE_BUTTON, SETTINGS_WATCH_RELEASES
    def update_release_button(self) -> None:
        button = self.releases.button()
        self.upgrade_button.set_visible(button.visible)
        self.upgrade_button.get_child().set_label(button.text)
        self.upgrade_button.set_tooltip_text(button.tooltip or None)

    # feature: SETTINGS_MENU_BAR
    def _show_menu_bar(self, on: bool) -> None:
        """D6, D12: the classic menu bar is a setting; while it is shown the hamburger button is not."""
        self.menu_bar.set_visible(on)
        self.menu_button.set_visible(not on)

    def quit(self) -> None:
        """BrowserView: a transaction removed this front end."""
        self.close()

    # feature: WINDOW_CLOSE_PENDING
    def _close_request(self, _window) -> bool:
        if self._closing:
            return False

        def answered(ok: bool) -> None:
            if ok:
                self._closing = True
                self.hide_wait()
                self._save_settings()
                self.browser.shutdown()
                if self._history is not None:  # hidden, it would keep the application running
                    self._history.destroy()
                preferences.changed.disconnect(self._pref_changed)
                self.close()
        self.browser.can_close(answered)
        return not self._closing  # GTK closes only when the answer came at once and was yes

    def show_view(self, view: str) -> None:
        self.browser.show_view(view)

    # feature: INSTANCE_ACTIVATION_TOKEN, INSTANCE_TRAY
    def activate_from_outside(self, view: str, token: str = "") -> None:
        """The tray or another `kram` asked for this window: to the front, with the activation token on Wayland.
        While a dialog is open over it the user is in the middle of something there: the filter stays."""
        if not self.ui.is_modal_open():
            self.show_view(view)
        if token:
            self.set_startup_id(token)
        self.present()

    # ---------------------------------------------------------------- BrowserView: the package list

    def current_key(self) -> tuple[str, str] | None:
        row = self.list.current_row()
        return row.key if row is not None else None

    def select_key(self, key: tuple[str, str], scroll: bool = True) -> bool:
        pos = self.browser.packages.position_of(key)
        if pos is None:
            return False
        self.list.select(pos, scroll=True)  # GTK selects by scrolling to it; `scroll` only centres in Qt
        return True

    def select_first(self, to_top: bool) -> None:
        if len(self.browser.packages):
            self.list.select(0, scroll=to_top)
            if to_top:
                self.list.scroll_to_top()

    def selected_rows(self) -> list[PkgRow]:
        packages = self.browser.packages
        return [packages.row(p) for p in self.list.selected_positions() if p < len(packages)]

    def show_sort(self, sort: Sort | None) -> None:
        self.list.show_sort(sort)

    # feature: LIST_EMPTY_EXPLANATION
    def set_empty(self, doc: Doc) -> None:
        self.empty.set_doc(doc)
        self.empty.set_visible(bool(doc))

    def focus_list(self) -> None:
        self.present()
        self.list.view.grab_focus()

    def _selection_changed(self) -> None:
        empty = len(self.browser.packages) == 0
        if not empty:
            self.empty.set_visible(False)
        self.browser.update_actions()

    # ---------------------------------------------------------------- BrowserView: status and actions

    def show_source(self, page) -> None:
        """An update source's page in place of the package list and its details; None: the package list again."""
        if page is None:
            self.list_stack.set_visible_child_name("packages")
            self.details.set_visible(True)
            return
        self.source_page.show_page(page, self.browser.other.off_text(page.source_id))
        self.list_stack.set_visible_child_name("source")
        self.details.set_visible(False)  # a source's rows have no details of a package

    def set_status(self, text: str) -> None:
        self.status.set_text(text)

    def status_text(self) -> str:
        return self.status.text()

    def show_catalog(self, snap: CatalogSnapshot) -> None:
        self.status.show_catalog(snap)

    def show_counts(self, snap, shown, to_install, to_remove, ms) -> None:
        self.status.show_counts(snap, shown, to_install, to_remove, ms)
        self.empty.set_visible(shown == 0 and bool(self.empty.get_first_child()))

    def show_error(self, error: BaseException) -> None:
        self.status.show_error(error)

    def show_search_banner(self, banner) -> None:
        if banner is not None:
            self.banner.set_title(banner.text)
        self.banner.set_revealed(banner is not None)

    def apply_actions(self, state: ActionState, catalog: bool, busy: bool) -> None:
        self.acts.apply_state(state, {"upgrade": self.upgrade_action})
        self._refresh_header_menus()

    # feature: SOURCES_MARK_MENU, SOURCES_RELOAD_MENU
    def _refresh_header_menus(self) -> None:
        """The arrows of Mark All Upgrades and Reload: GTK menus are models, built before they open. Rebuilt only
        when what they show changed (the update sources, their updates, a check running)."""
        if not hasattr(self, "mark_split"):
            return
        mark, reload = self.browser.mark_upgrades_items(), self.browser.reload_items()

        def shown(items) -> tuple:
            return tuple(i if not isinstance(i, DynamicItem) else (i.label, i.enabled) for i in items)
        key = (shown(mark), shown(reload))
        if key == self._header_menus:
            return
        self._header_menus = key
        self.mark_split.set_menu_model(self.acts.dynamic_menu(mark, "mark-upgrades"))
        self.reload_split.set_menu_model(self.acts.dynamic_menu(reload, "reload") if reload else None)
        self.reload_split.set_visible(bool(reload))
        self.reload_button.set_visible(not reload)

    def set_reload_enabled(self, on: bool) -> None:
        self.acts.by_id["reload"].set_enabled(on)
        self.acts.by_id["reload_cache"].set_enabled(on)

    def set_apply_enabled(self, on: bool) -> None:
        self.acts.by_id["apply"].set_enabled(on)

    # ---------------------------------------------------------------- BrowserView: the wait dialog

    def show_wait(self, wait: Wait, shown: Callable[[], None] | None = None) -> None:
        opening = self._wait_dialog is None
        if opening:
            self._wait_dialog = WaitDialog(self.close)
            self._wait_dialog.set_wait(wait)
            self._wait_dialog.present(topmost(self))
        else:
            self._wait_dialog.set_wait(wait)
        if shown is None:
            return
        if not self.get_mapped():
            shown()
        elif opening:  # not before it is fully open: it would stay half shown while the work runs
            when_opened(self._wait_dialog, shown)
        else:  # open already: its new text only
            GLib.timeout_add(WAIT_PAINT_MS, lambda: shown() or GLib.SOURCE_REMOVE)

    def hide_wait(self) -> None:
        dialog, self._wait_dialog = self._wait_dialog, None
        if dialog is not None:
            dialog.force_close()

    # ---------------------------------------------------------------- BrowserView: dialogs

    def review_changes(self, preview: TransactionPreview, request: dict, basearch: str, resolve,
                       done: Callable[[dict | None], None], sources=()) -> None:
        # with the recommendations the user unchecked, and download only if chosen; None when cancelled
        ApplyDialog(preview, request, basearch, done, resolve=resolve, sources=sources).present(self)

    # feature: SYSTEM_POLKIT, SOURCES_RELOAD_LOG
    # (Reload's `sources` are the update sources' checks: their log in the details, kram.app.progress)
    def run_helper(self, request: dict | None, title: str, done: Callable[[dict | None], None], sources=None,
                   ended=None) -> None:
        dlg = ProgressDialog(self.helper, request, title, lambda ok, result: done(result if ok else None),
                             sources=sources, ended=ended)
        if not dlg.start():
            self.ui.warn(title, _(BUSY))
            done(None)
            return
        dlg.present(self)  # over the dialog that started it (COPR, Package Cache): DialogWindow stacks them

    # feature: DIALOG_REPOSITORIES_REMOVE_IN_PLACE, DIALOG_REPOSITORIES_UPDATES_IN_PLACE
    def show_repos(self, data, done: Callable[[ReposChoice | None], None]) -> None:
        b = self.browser
        shown = [True]

        def refresh(snap) -> None:  # after a removal or a mirror change made from it: it stays open
            b.repos_data(snap, lambda new: shown[0] and dlg.set_data(new))

        def closed(dlg: ReposDialog, accepted: bool) -> None:
            shown[0] = False  # data read for it later is dropped
            b.catalog_loaded.disconnect(refresh)
            done(ReposChoice(dlg.show_repo, dlg.changes() if accepted else None))
        dlg = ReposDialog(data.repos, data.counts, closed, owners=data.owners, listed=data.listed,
                          installed=data.installed, variables=data.variables, on_remove=b.remove_repos,
                          on_mirrors=b.open_mirrors)
        b.catalog_loaded.connect(refresh)
        dlg.present(self)

    # feature: DIALOG_MIRRORS_APPLY_IN_PLACE, DIALOG_MIRRORS_OVER_REPOSITORIES
    def show_mirrors(self, repo, source, fastestmirror: bool, apply: Callable[[MirrorChoice], None]) -> None:
        # DialogWindow stacks it over the Repositories dialog, which stays open behind it; a choice is applied while this
        # one stays open too, and the reload shows it the new state
        b = self.browser
        shown = [True]

        def refresh(snap) -> None:
            if shown[0] and (state := b.mirror_state(snap, repo.id)) is not None:
                dlg.set_state(*state)

        def closed(_dlg) -> None:
            shown[0] = False
            b.catalog_loaded.disconnect(refresh)
        dlg = MirrorsDialog(repo, source, fastestmirror, closed, on_choice=apply)
        b.catalog_loaded.connect(refresh)
        dlg.present(self)

    # ---------------------------------------------------------------- the other dialogs

    def open_copr(self) -> None:
        b = self.browser
        if not b.snapshot or b.busy():
            return
        dlg = CoprDialog(lambda request, title: b.run_helper_and_reload(request, title), b.show_repo_packages)

        def refresh(snap) -> None:
            self.dnf.submit(self.catalog.repo_package_counts, lambda counts: dlg.set_catalog(snap, counts),
                            lambda _e: None)  # the dialog keeps the counts it has
        refresh(b.snapshot)
        b.catalog_loaded.connect(refresh)  # after enabling or removing a project
        dlg.connect("closed", lambda _d: b.catalog_loaded.disconnect(refresh))
        dlg.present(self)

    def open_history(self, name: str | None = None) -> None:
        """File → Transaction History; with a package name, filtered by it (Package → Show in History)."""
        b = self.browser
        if b.snapshot is None:
            return
        win = self._history
        if win is None:
            win = self._history = HistoryWindow(self.dnf, self.catalog, self)
            win.on_show_package = self._show_from_history
            win.on_undo = lambda tid: b.undo_transaction(tid, win.rows_of(tid), win.close)
            # after Apply the new transaction shows; a closed window reads the history again when it opens
            b.catalog_loaded.connect(lambda _snap: win.get_visible() and win.reload())
        if not win.get_visible():
            win.reload()
        if name is not None:
            win.show_package_name(name)
        win.set_marking(b.snapshot is not None, b.busy())
        win.present()

    def _show_from_history(self, key: tuple[str, str]) -> None:
        """A package activated in the history: the user wants it, so the history closes and the package list gets
        the focus (selected behind the window, it was easy to miss)."""
        if self._history is not None:
            self._history.close()
        self.browser.navigate(key)
        self.focus_list()

    def show_in_history(self) -> None:
        rows = self.selected_rows()
        if len(rows) == 1:
            self.open_history(rows[0].name)

    # feature: INSTALL_FILE_OPEN_MENU
    def open_package_file(self, path: str | None = None) -> None:
        b = self.browser
        if not b.can_open_file():
            return
        if not path:
            downloads = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or GLib.get_home_dir()

            def chosen(path: str | None) -> None:
                if path:
                    settings.set("install/dir", str(Path(path).parent))
                    self.open_package_file(path)
            self.ui.choose_open_file(_("Open Package File"), settings.get("install/dir", downloads),
                                     _("RPM packages (*.rpm)"), chosen)
            return

        def closed(changed: bool) -> None:
            if changed:
                b.reload()
            b.update_actions()
        InstallDialog(path, self.catalog, self.dnf, self.helper, b.snapshot.basearch, marks=len(b.packages.marks),
                      done=closed).present(self)

    # feature: INSTALL_FILE_DROP
    def _dropped(self, _target, files: Gdk.FileList, _x, _y) -> bool:
        paths = [f.get_path() for f in files.get_files()]
        if None in paths or (path := rpm_path(paths)) is None or not self.browser.can_open_file():
            return False
        # after the drop returns: a dialog opened inside the drop handler holds up the drag source
        GLib.idle_add(lambda: (self.open_package_file(path), GLib.SOURCE_REMOVE)[1])
        return True

    def open_upgrade(self) -> None:
        target = self.releases.target()
        snap = self.browser.snapshot
        if target is None or snap is None:
            return
        if self._upgrade_dialog is None or self._upgrade_dialog.target != target:
            self._upgrade_dialog = UpgradeDialog(target, self.releases.running, self.releases.running_eol(), snap,
                                                 self.dnf)
        self._upgrade_dialog.present(self)

    def open_cache(self) -> None:
        b = self.browser
        if not b.snapshot or b.busy():
            return
        CacheDialog(self.dnf, b.clean_cache, helper=b.run_helper, other=b.other).present(self)

    # feature: SETTINGS_WINDOW
    def open_preferences(self, page: str = "", focus: str = "") -> SettingsDialog:
        """Settings → Preferences… (Ctrl+,), over the dialog open now, if any; at a setting's field with `focus`."""
        dialog = SettingsDialog()
        if page:
            dialog.show_page(page, focus)
        dialog.present(self)  # DialogWindow stacks it over a dialog that is open
        return dialog

    # ---------------------------------------------------------------- menus and clicks

    def _unparent_popover(self) -> bool:
        if self._popover.get_parent() is not None and not self._popover.get_visible():
            self._popover.unparent()
        return GLib.SOURCE_REMOVE

    def _popup(self, model: Gio.Menu, widget: Gtk.Widget, x: float, y: float) -> None:
        if self._popover.get_parent() is not None:
            self._popover.unparent()
        self._popover.set_menu_model(model)
        self._popover.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        self._popover.set_pointing_to(rect)
        self._popover.popup()

    # feature: LIST_STATUS_CLICK, SETTINGS_STATUS_CLICK
    def _status_click(self, pos: int, widget: Gtk.Widget) -> None:
        # Synaptic: the status box opens the action menu, or marks the likely action if the user chose that
        row = self.browser.packages.row(pos)
        if preferences.value(preferences.STATUS_CLICK) and self.marker.toggle_likely(row):
            return
        self.acts.refresh_downgrade()
        self._popup(self.acts.package_menu(), widget, 0, widget.get_height())

    # feature: LIST_CONTEXT_MENU, MENU_PACKAGE
    def _context_menu(self, pos: int, widget: Gtk.Widget, x: float, y: float) -> None:
        self.acts.refresh_downgrade()
        self._popup(self.acts.table_menu(), widget, x, y)

    # feature: MENU_SIDEBAR, SIDEBAR_CUSTOM_FILTER_MENU, SIDEBAR_MARK_UPGRADES, SIDEBAR_GROUP_CHANGE
    def _sidebar_menu(self, entry, widget: Gtk.Widget, x: float, y: float) -> None:
        items: list[DynamicItem | str | None] = self.browser.sidebar_menu(entry)
        self._popup(self.acts.dynamic_menu(items, "sidebar"), widget, x, y)

    # feature: DIALOG_ABOUT_TOOLKIT
    def about(self) -> None:
        about = Adw.AboutDialog(application_name="Kram · GTK", application_icon=self.get_application().get_application_id(),
                                version=__version__, website=HOMEPAGE, issue_url=f"{HOMEPAGE}/issues",
                                comments=f"{_('A Synaptic-style package manager for Fedora.')}\n\n{toolkit_versions()}",
                                copyright="© 2026 Modo Ltunzher", license_type=Gtk.License.MIT_X11)
        notes = release_notes(releases.load())
        if notes:  # libadwaita's own What's New page
            # feature: DIALOG_WHATS_NEW
            about.set_release_notes(notes)
            about.set_release_notes_version(__version__)
        about.present(topmost(self))

