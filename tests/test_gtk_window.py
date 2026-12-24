"""The GTK main window over a made-up catalog, and the parts of its dialogs tests/test_gtk.py does not reach: the
header, the menus, marking, the details, the search, files, and the questions the dialogs ask. Each test runs the
GTK front end's own code; the shared layer is tested without a toolkit elsewhere.

The display comes from tests/test_gtk.py (broadway when there is none); without GTK 4 and libadwaita the module is
skipped with it."""
import json
from types import SimpleNamespace

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

test_gtk = pytest.importorskip("test_gtk")  # opens the display, or skips this module as it skips its own

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402
from test_free_space import GB, disks  # noqa: E402, F401  (the made-up filesystems of the free space test)
from test_gtk import _texts, _walk, spin  # noqa: E402

from kram import instance  # noqa: E402
from kram.app import preferences  # noqa: E402
from kram.backends import system_backend  # noqa: E402
from kram.backends.dnf import leftovers as dnf_leftovers  # noqa: E402
from kram.core.marks import Action  # noqa: E402
from kram.core.model import (  # noqa: E402
    Advisory,
    CatalogSnapshot,
    ChangelogEntry,
    GroupInfo,
    Origin,
    PkgDetails,
    PkgRow,
    PreviewItem,
    Status,
    TransactionPreview,
    VersionInfo,
    VersionLock,
)

# ---------------------------------------------------------------- helpers

def answer_alerts(monkeypatch, *answers: str) -> list[dict]:
    """GtkUi's alert dialogs, answered in turn by the response ids `answers` instead of being shown. Returns what
    each said: heading, body and its responses {id: label}."""
    asked: list[dict] = []
    left = list(answers)
    add_response = Adw.AlertDialog.add_response

    def add(dialog, response_id, label):
        if not hasattr(dialog, "kram_responses"):
            dialog.kram_responses = {}
        dialog.kram_responses[response_id] = label.replace("_", "")
        add_response(dialog, response_id, label)

    def present(dialog, _parent=None):
        asked.append({"heading": dialog.get_heading(), "body": dialog.get_body(),
                      "responses": dict(getattr(dialog, "kram_responses", {}))})
        dialog.emit("response", left.pop(0))
    monkeypatch.setattr(Adw.AlertDialog, "add_response", add)
    monkeypatch.setattr(Adw.AlertDialog, "present", present)
    return asked


def menu_items(model: Gio.MenuModel) -> list[tuple[str, str]]:
    """(label, action) of every entry of a menu model, its sections and submenus walked in order."""
    out = []
    for i in range(model.get_n_items()):
        label = model.get_item_attribute_value(i, "label", None)
        action = model.get_item_attribute_value(i, "action", None)
        if label is not None and action is not None:
            out.append((label.get_string().replace("_", ""), action.get_string()))
        for link in ("section", "submenu"):
            if (child := model.get_item_link(i, link)) is not None:
                out += menu_items(child)
    return out


def popover_items(win) -> dict[str, str]:
    return dict(menu_items(win._popover.get_menu_model()))


def row(name, status=Status.NOT_INSTALLED, size=1, **kw) -> PkgRow:
    installed = status is not Status.NOT_INSTALLED
    return PkgRow(name, "x86_64", f"{name} summary", "1.0-1" if installed else "",
                  "2.0-1" if status is Status.UPGRADABLE else "1.0-1", "fedora", size, Origin.FEDORA, status, **kw)


SECURITY = Advisory("FEDORA-1", "security", "important", "Fix", 0)
ROWS = [row("bash", Status.INSTALLED, 30), row("fish", size=20), row("vim", Status.UPGRADABLE, 10),
        row("zsh", size=40), row("kernel", Status.UPGRADABLE, 50, advisories=(SECURITY,))]


def snapshot(found=ROWS, **kw) -> CatalogSnapshot:
    return CatalogSnapshot(list(found), sum(r.status is not Status.NOT_INSTALLED for r in found),
                           sum(r.status is Status.UPGRADABLE for r in found), 0.1,
                           descriptions=[""] * len(found), **kw)


@pytest.fixture
def make_window(monkeypatch):
    """`make_window(snapshot, **catalog)`: the main window over a made-up catalog, loaded; closed after the test."""
    import kram.gtk.window as window_module
    from kram.app.browser import Browser
    from kram.gtk.app import KramApplication
    windows = []

    def make(snap=None, **more):
        snap = snap or snapshot()
        more.setdefault("details", lambda key: (_ for _ in ()).throw(LookupError(key)))
        catalog = SimpleNamespace(load=lambda *a, **k: snap, blocked_upgrades=lambda: {}, **more)
        monkeypatch.setattr(window_module, "Browser",
                            lambda view, ui, scheduler, details, post, **kw: Browser(view, ui, scheduler, details,
                                                                                     post, catalog=catalog, **kw))
        app = KramApplication()
        app.register(None)
        win = window_module.MainWindow(app)
        win.present()
        spin(lambda: win.browser.snapshot is not None and win.browser.filter is not None, 5)
        spin(seconds=0.2)
        windows.append(win)
        return win
    yield make
    for win in windows:
        win._closing = True  # no question about the marks left
        win.close()
    spin(seconds=0.2)


def names(win) -> list[str]:
    packages = win.browser.packages
    return [packages.row(i).name for i in range(len(packages))]


def select(win, *wanted: str) -> None:
    shown = names(win)
    win.list.selection.unselect_all()
    for name in wanted:
        win.list.selection.select_item(shown.index(name), False)
    win.browser.update_actions()


def marks(win) -> dict[str, Action]:
    m = win.browser.packages.marks
    return {key[0]: m.get(key).action for key in m.keys()}


def gio_name(action_id: str) -> str:
    from kram.gtk.actions import action_name
    return action_name(action_id)


def run(win, action_id: str) -> None:
    """Activate the window's action of kram.app.actions' `action_id`, as its menu entry or key does."""
    assert win.activate_action(f"win.{gio_name(action_id)}", None), action_id


def enabled(win, action_id: str) -> bool:
    return win.lookup_action(gio_name(action_id)).get_enabled()


def mark(action: Action) -> str:
    from kram.app.actions import mark_id
    return mark_id(action)


# ---------------------------------------------------------------- the header and marking

@pytest.mark.feature(Feature.WINDOW_HEADER_BUTTONS, front="gtk")
@pytest.mark.feature(Feature.MARK_UPGRADE_SPLIT_BUTTON, front="gtk")
def test_the_header_has_reload_mark_upgrades_apply_repositories_and_copr(make_window):
    win = make_window()
    header = next(w for w in _walk(win) if isinstance(w, Adw.HeaderBar))
    actions = [w.get_action_name() for w in _walk(header) if isinstance(w, (Gtk.Button, Adw.SplitButton))
               and (w.get_action_name() or "").startswith("win.")]
    actions = list(dict.fromkeys(actions))  # the split button's own button has its action too
    assert actions[:5] == ["win.reload", "win.mark-upgrades", "win.apply", "win.repos", "win.copr"]
    labels = [label for label, _action in menu_items(win.mark_split.get_menu_model())]
    assert labels[0] == "Mark All Upgrades" and "Mark All Security Upgrades" in labels


@pytest.mark.feature(Feature.WINDOW_ROOT_INDICATOR, front="gtk")
def test_run_as_root_the_header_is_tinted_and_shows_the_root_badge(make_window):
    win = make_window()
    win.set_root(True)
    header = next(w for w in _walk(win) if isinstance(w, Adw.HeaderBar))
    assert win.has_css_class("kram-root") and win.root_badge.get_visible()
    assert win.root_badge in list(_walk(header)) and win.root_badge.get_label() == "ROOT"
    win.set_root(False)
    assert not win.has_css_class("kram-root") and not win.root_badge.get_visible()


@pytest.mark.feature(Feature.MARK_UNMARK_ONE, front="gtk")
@pytest.mark.feature(Feature.MARK_UNMARK_ALL, front="gtk")
@pytest.mark.feature(Feature.MARK_APPLY_BUTTON, front="gtk")
def test_marks_are_set_unmarked_and_applied(make_window, monkeypatch):
    item = PreviewItem("install", "fish", "x86_64", "1.0-1", "", "fedora", 20, 20, "user")
    win = make_window(resolve=lambda request: TransactionPreview([item], [], 20, 20))
    reviewed = []
    monkeypatch.setattr(win, "review_changes",
                        lambda preview, request, basearch, resolve, done, **_kw: reviewed.append(request))
    apply = next(w for w in _walk(win) if isinstance(w, Gtk.Button) and w.get_action_name() == "win.apply")
    assert not enabled(win, "apply") and not apply.has_css_class("suggested-action")  # blue only when it can run
    select(win, "fish", "zsh")
    run(win, mark(Action.INSTALL))
    assert marks(win) == {"fish": Action.INSTALL, "zsh": Action.INSTALL} and enabled(win, "apply")
    assert apply.has_css_class("suggested-action")
    select(win, "zsh")
    run(win, "unmark")
    assert marks(win) == {"fish": Action.INSTALL}
    run(win, "apply")
    spin(lambda: bool(reviewed), 3)
    assert reviewed and reviewed[0]["install"] == ["fish.x86_64"]
    run(win, "unmark_all")
    assert marks(win) == {} and not enabled(win, "apply") and not apply.has_css_class("suggested-action")


@pytest.mark.feature(Feature.MARK_UPGRADE_ALL, front="gtk")
@pytest.mark.feature(Feature.MARK_UPGRADE_BY_ADVISORY, front="gtk")
@pytest.mark.feature(Feature.MARK_UNNEEDED, front="gtk")
def test_mark_upgrades_all_or_by_advisory_and_the_unneeded(make_window):
    win = make_window()
    from kram.app.actions import mark_upgrades_id
    from kram.core.filters import UPGRADES_SECURITY
    run(win, mark_upgrades_id(UPGRADES_SECURITY))
    assert marks(win) == {"kernel": Action.UPGRADE}
    run(win, "mark_upgrades")
    assert marks(win) == {"kernel": Action.UPGRADE, "vim": Action.UPGRADE}
    run(win, "unmark_all")
    win.marker.unneeded = [ROWS[0]]  # as a loaded catalog gives them
    win.browser.update_actions()
    run(win, "mark_unneeded")
    assert marks(win) == {"bash": Action.REMOVE}


@pytest.mark.feature(Feature.SETTINGS_STATUS_CLICK, front="gtk")
def test_the_status_click_setting_marks_at_once_instead_of_the_menu(make_window):
    win = make_window()
    fish = names(win).index("fish")
    preferences.set_value(preferences.STATUS_CLICK, False)
    win._status_click(fish, win.list)
    assert marks(win) == {} and "Mark for Installation" in popover_items(win)
    win._popover.popdown()
    preferences.set_value(preferences.STATUS_CLICK, True)
    win._status_click(fish, win.list)
    assert marks(win) == {"fish": Action.INSTALL}
    win._status_click(fish, win.list)
    assert marks(win) == {}
    preferences.set_value(preferences.STATUS_CLICK, False)


# ---------------------------------------------------------------- menus

@pytest.mark.feature(Feature.MENU_PACKAGE, front="gtk")
def test_the_package_menu_marks_the_selected_rows(make_window):
    win = make_window()
    select(win, "fish")
    win._context_menu(names(win).index("fish"), win.list, 5, 5)
    items = popover_items(win)
    assert {"Mark for Installation", "Unmark", "Copy Name"} <= set(items)
    win._popover.popdown()
    win.activate_action(items["Mark for Installation"], None)
    assert marks(win) == {"fish": Action.INSTALL}


@pytest.mark.feature(Feature.MENU_DOWNGRADE_SUBMENU, front="gtk")
def test_the_downgrade_submenu_lists_the_older_versions(make_window):
    win = make_window()
    select(win, "bash")
    bash = ROWS[0]
    win.browser.details_loader._row = bash
    win.browser.details_loader._details = details(bash, versions=[VersionInfo("1.0-1", "fedora", installed=True),
                                                           VersionInfo("0.9-1", "fedora"),
                                                           VersionInfo("0.8-1", "updates-archive")])
    win._context_menu(names(win).index("bash"), win.list, 5, 5)  # filled before the menu opens
    items = menu_items(win.acts.downgrade_menu)
    assert [label.split()[0] for label, _action in items] == ["0.9-1", "0.8-1"]
    win._popover.popdown()
    win.activate_action(items[0][1], None)
    assert marks(win) == {"bash": Action.DOWNGRADE}


@pytest.mark.feature(Feature.MENU_SIDEBAR, front="gtk")
@pytest.mark.feature(Feature.SIDEBAR_MARK_UPGRADES, front="gtk")
@pytest.mark.feature(Feature.SIDEBAR_CUSTOM_FILTER_MENU, front="gtk")
def test_the_sidebar_menu_has_the_entry_s_actions(make_window):
    from kram.core.custom_filters import Condition, CustomFilter, Field, Op
    win = make_window()
    entries = {e.id: e for e in win.browser.sidebar.entries}
    win._sidebar_menu(entries["status:security"], win.sidebar, 5, 5)
    items = popover_items(win)
    win._popover.popdown()
    win.activate_action(items["Mark All Security Upgrades"], None)
    assert marks(win) == {"kernel": Action.UPGRADE}
    win.browser.sidebar.custom = [CustomFilter("Shells", [Condition(Field.NAME, Op.CONTAINS, "sh")])]
    win.browser.sidebar.set_view("custom")
    custom = next(e for e in win.browser.sidebar.entries if e.id == "custom:Shells")
    win._sidebar_menu(custom, win.sidebar, 5, 5)
    assert list(popover_items(win)) == ["Edit Filter…", "Delete Filter", "New Filter from Current View…",
                                        "Custom Filters…"]
    win._popover.popdown()


@pytest.mark.feature(Feature.SIDEBAR_GROUP_CHANGE, front="gtk")
def test_a_group_is_installed_at_once_from_its_menu(make_window, monkeypatch):
    apps = GroupInfo("kde-apps", "KDE Applications", "", False, frozenset(), optional=frozenset({"kgeography"}))
    win = make_window(snapshot(groups=[apps]))
    reviewed = []
    monkeypatch.setattr(win.browser, "_review", lambda request, marked, **kw: reviewed.append((request, marked)))
    win.browser.sidebar.set_view("groups")
    entry = next(e for e in win.browser.sidebar.entries if e.group == "kde-apps")
    win._sidebar_menu(entry, win.sidebar, 5, 5)
    items = popover_items(win)
    win._popover.popdown()
    win.activate_action(items["Install Group with Optional Packages…"], None)
    assert reviewed == [({"op": "transaction", "group_install_optional": ["kde-apps"]}, False)]


@pytest.mark.feature(Feature.SIDEBAR_ENVIRONMENTS_TREE, front="gtk")
def test_the_environments_view_is_a_tree_of_their_groups(make_window):
    kde = GroupInfo("kde-desktop", "KDE", "", False, frozenset())
    edu = GroupInfo("kde-education", "KDE Education", "", False, frozenset())
    env = GroupInfo("kde-desktop-environment", "KDE Plasma Workspaces", "", False, frozenset(), environment=True,
                    groups=("kde-desktop",), optional_groups=("kde-education",))
    win = make_window(snapshot(groups=[kde, edu], environments=[env]))
    win.browser.sidebar.set_view("environments")
    spin(seconds=0.1)
    tree = win.sidebar._tree
    top = tree.get_row(0)
    assert tree.get_n_items() == 1 and top.is_expandable() and not top.get_expanded()
    top.set_expanded(True)
    assert [tree.get_row(i).get_item().entry.label for i in range(tree.get_n_items())] == [
        "KDE Plasma Workspaces", "KDE", "KDE Education"]


@pytest.mark.feature(Feature.SIDEBAR_SECTION_ICONS, front="gtk")
def test_every_section_button_has_its_icon(make_window):
    from kram.app.sidebar import VIEW_ICONS
    win = make_window()
    toggles = win.sidebar.views
    shown = {toggles.get_toggle(i).get_name(): toggles.get_toggle(i).get_icon_name()
             for i in range(toggles.get_n_toggles())}
    assert shown == VIEW_ICONS


@pytest.mark.feature(Feature.SIDEBAR_COUNTS, front="gtk")
def test_the_marked_entry_counts_the_marks(make_window):
    win = make_window()
    index = next(i for i, e in enumerate(win.browser.sidebar.entries) if e.id == "status:marked")
    spin(lambda: index in win.sidebar._by_index, 2)
    select(win, "fish", "zsh")
    run(win, mark(Action.INSTALL))
    assert win.sidebar._by_index[index].count.get_text() == "2"


# ---------------------------------------------------------------- custom filters

@pytest.mark.feature(Feature.DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW, front="gtk")
@pytest.mark.feature(Feature.SIDEBAR_CUSTOM_FILTER_EDIT, front="gtk")
def test_a_filter_is_made_from_the_view_and_a_double_click_edits_one(make_window, monkeypatch):
    import kram.gtk.window as window_module
    opened = []

    class Dialog:
        def __init__(self, filters, snap, done, select=None, new=None, resolve_provides=None):
            opened.append((select, new.name if new else None))
            self.done, self.filters = done, filters

        def present(self, _parent):
            pass
    monkeypatch.setattr(window_module, "FiltersDialog", Dialog)
    win = make_window()
    win.browser.sidebar.select("status", "status:upgradable")
    run(win, "new_filter")
    assert opened == [(None, "Upgradable")]
    from kram.core.custom_filters import CustomFilter
    win.browser.sidebar.custom = [CustomFilter("Shells")]
    win.browser.sidebar.set_view("custom")
    entry = next(e for e in win.browser.sidebar.entries if e.id == "custom:Shells")
    win.sidebar.on_activate(entry)
    assert opened[-1] == ("Shells", None)


@pytest.mark.feature(Feature.DIALOG_CUSTOM_FILTERS_MATCH, front="gtk")
def test_a_filter_matches_all_or_any_of_its_conditions():
    from kram.core.custom_filters import Condition, CustomFilter, Field, Op
    from kram.gtk.dialogs.filters import FiltersDialog
    shells = CustomFilter("Shells", [Condition(Field.NAME, Op.CONTAINS, "sh"), Condition(Field.NAME, Op.CONTAINS, "z")])
    win = Gtk.Window(default_width=1000, default_height=600)
    win.present()
    dlg = FiltersDialog([shells], snapshot(), lambda result: None, select="Shells")
    dlg.present(win)
    spin(lambda: "match" in dlg.count.get_text(), 2)
    assert dlg.count.get_text() == "1 package matches"  # zsh
    dlg.match.set_selected(1)  # any condition
    spin(lambda: dlg.count.get_text() == "3 packages match", 2)
    assert dlg.count.get_text() == "3 packages match" and dlg.filters()[0].match_all is False
    win.destroy()


# ---------------------------------------------------------------- version locks and markings

@pytest.mark.feature(Feature.LIST_VERSION_LOCK, front="gtk")
def test_lock_runs_dnf_versionlock_for_the_selected_package(make_window, monkeypatch):
    win = make_window()
    requests = []
    monkeypatch.setattr(win, "run_helper", lambda request, title, done, **_kw: requests.append(request) or done(None))
    select(win, "bash")
    assert enabled(win, "lock") and not enabled(win, "unlock")
    run(win, "lock")
    assert requests[-1]["op"] == "versionlock" and requests[-1]["names"] == ["bash"]


@pytest.mark.feature(Feature.MARKINGS_FILE, front="gtk")
@pytest.mark.feature(Feature.MARKINGS_CSV_EXPORT, front="gtk")
def test_markings_are_saved_read_back_and_the_list_exported(make_window, monkeypatch, tmp_path):
    win = make_window()
    marks_path, csv_path = str(tmp_path / "marks.txt"), str(tmp_path / "list.csv")
    paths = iter([marks_path, csv_path])
    monkeypatch.setattr(win.ui, "choose_save_file", lambda title, start, filters, done: done(next(paths)))
    monkeypatch.setattr(win.ui, "choose_open_file", lambda title, start, filters, done: done(marks_path))
    answer_alerts(monkeypatch, *["yes"] * 3)
    select(win, "fish", "zsh")
    run(win, mark(Action.INSTALL))
    run(win, "save_marks")
    assert "install fish.x86_64" in open(marks_path).read()
    run(win, "export_csv")
    exported = open(csv_path).read().splitlines()
    assert len(exported) == 1 + len(ROWS) and any(line.startswith("fish,") for line in exported)
    run(win, "unmark_all")
    run(win, "read_marks")
    assert marks(win) == {"fish": Action.INSTALL, "zsh": Action.INSTALL}


# ---------------------------------------------------------------- the window

@pytest.mark.feature(Feature.WINDOW_CLOSE_PENDING, front="gtk")
def test_closing_with_marks_asks_first(make_window, monkeypatch):
    win = make_window()
    monkeypatch.setattr(win.browser, "shutdown", lambda: None)
    asked = answer_alerts(monkeypatch, "no", "yes")
    select(win, "fish")
    run(win, mark(Action.INSTALL))
    win.close()
    spin(seconds=0.2)
    assert win.get_visible() and "1" in asked[0]["body"]
    win.close()
    spin(lambda: not win.get_visible(), 2)
    assert not win.get_visible() and len(asked) == 2


@pytest.mark.feature(Feature.WINDOW_PANES_SAVED, front="gtk")
@pytest.mark.feature(Feature.DETAILS_REMEMBER_TAB, front="gtk")
def test_the_panes_and_the_tab_are_saved_and_restored(make_window):
    first = make_window()
    first.hpaned.set_position(222)
    first.details.stack.set_visible_child_name("changelog")  # the user's choice
    first._save_settings()
    second = make_window()
    assert second.hpaned.get_position() == 222
    assert second.details.current_name() == "changelog"
    assert second.details.stack.get_visible_child_name() == "changelog"


@pytest.mark.feature(Feature.INSTANCE_TRAY, front="gtk")
@pytest.mark.feature(Feature.INSTANCE_ACTIVATION_TOKEN, front="gtk")
def test_the_tray_s_request_raises_the_window_on_the_upgradable_filter(make_window, monkeypatch):
    win = make_window()
    tokens = []
    monkeypatch.setattr(win, "set_startup_id", tokens.append)
    win.activate_from_outside(instance.UPGRADABLE, "token-1")
    assert win.browser.sidebar.current_entry_id == "status:upgradable"
    spin(lambda: sorted(names(win)) == ["kernel", "vim"], 2)
    assert sorted(names(win)) == ["kernel", "vim"] and tokens == ["token-1"] and win.get_visible()


@pytest.mark.feature(Feature.DIALOG_APPLY_CANNOT_APPLY, front="gtk")
def test_changes_that_cannot_be_applied_offer_the_locked_packages(make_window, monkeypatch):
    win = make_window()
    asked = answer_alerts(monkeypatch, "locked")
    preview = TransactionPreview([], ["package bash-2.0-1 is filtered out by versionlock"], 0, 0, versionlock=True)
    win.browser._cannot_apply(preview, {"op": "transaction"}, True, True)
    assert asked[0]["heading"] == "Cannot apply changes" and "filtered out by versionlock" in asked[0]["body"]
    assert {"skip", "locked", "ok"} <= set(asked[0]["responses"])
    assert asked[0]["responses"]["skip"] == "Undo What Is Possible…"
    assert win.browser.sidebar.current_entry_id == "status:locked"


@pytest.mark.feature(Feature.LIST_EMPTY_EXPLANATION, front="gtk")
def test_an_empty_list_says_why(make_window):
    win = make_window()
    win.browser.search.set_query("nothing-like-this", 0)
    win.browser.apply_filter()
    spin(lambda: win.empty.get_visible(), 2)
    assert win.empty.get_visible() and any("nothing-like-this" in t for t in _texts(win.empty))


@pytest.mark.feature(Feature.LIST_LOCK_PADLOCK, front="gtk")
def test_a_locked_package_has_the_padlock(make_window):
    from kram.app.columns import COL_STATUS
    from kram.app.icons import status_icon_ref
    from kram.gtk import icons
    locked = row("glibc", Status.INSTALLED, locks=(VersionLock("evr = 1.0-1"),))
    win = make_window(snapshot([locked, row("fish")]))
    spin(seconds=0.3)
    cell = next(c for c in win.list._bound.values() if c.pos == names(win).index("glibc") and c.col == COL_STATUS)
    expected = icons.paintable(status_icon_ref(Status.INSTALLED, True, True, None))
    assert expected is not None and cell.image.get_paintable() is expected
    other = icons.paintable(status_icon_ref(Status.INSTALLED, False, True, None))
    assert other is not expected


# ---------------------------------------------------------------- the search

@pytest.mark.feature(Feature.SEARCH_FILTER_WHILE_TYPING, front="gtk")
@pytest.mark.feature(Feature.SEARCH_MODES, front="gtk")
def test_typing_filters_the_list_and_the_field_says_so(make_window):
    from kram.core.search import Mode
    win = make_window()
    entry, box = win.search.entry, win.search.mode_box
    assert box.get_model().get_n_items() == len(Mode)
    box.set_selected(int(Mode.NAME))
    entry.set_text("sh")
    spin(lambda: len(win.browser.packages) != len(ROWS), 3)
    assert sorted(names(win)) == ["bash", "fish", "zsh"]
    assert entry.has_css_class("kram-filtering") and entry.get_tooltip_text() == "The list is filtered by the search text"
    box.set_selected(int(Mode.DESCRIPTION))
    assert win.browser.search.mode() is Mode.DESCRIPTION
    entry.set_text("")
    spin(lambda: len(win.browser.packages) == len(ROWS), 3)
    assert not entry.has_css_class("kram-filtering") and entry.get_tooltip_text() is None


# ---------------------------------------------------------------- package files

@pytest.mark.feature(Feature.INSTALL_FILE_OPEN_MENU, front="gtk")
def test_open_package_file_asks_for_a_file_and_opens_the_installer(make_window, monkeypatch, tmp_path):
    import kram.gtk.window as window_module
    rpm = str(tmp_path / "tool-1.0-1.x86_64.rpm")
    shown = []

    class Installer:
        def __init__(self, path, *args, **kwargs):
            shown.append(path)

        def present(self, _parent):
            pass
    monkeypatch.setattr(window_module, "InstallDialog", Installer)
    win = make_window()
    monkeypatch.setattr(win.ui, "choose_open_file", lambda title, start, filters, done: done(rpm))
    assert enabled(win, "open_file")
    run(win, "open_file")
    assert shown == [rpm]


# ---------------------------------------------------------------- the details

def details(r: PkgRow, versions=None) -> PkgDetails:
    return PkgDetails(
        nevra=f"{r.name}-1.0-1.x86_64", summary=r.summary, description=f"Description of {r.name}.",
        url=f"https://example.org/{r.name}", license="MIT", vendor="Fedora Project", packager="Fedora",
        source_rpm=f"{r.name}-1.0-1.src.rpm", build_time=1780000000, install_time=1780100000, repo_id="fedora",
        from_repo_id="fedora", install_size=1000, download_size=500, user_installed=True,
        requires=["libc.so.6()(64bit)", "fish"], recommends=[], suggests=[], provides=[f"{r.name} = 1.0-1"],
        conflicts=[], obsoletes=[], required_by=[("zsh", "x86_64")], files=["/usr/bin/" + r.name],
        files_complete=True, changelog=[ChangelogEntry(1780000000, "Jane Doe <jane@example.org> - 1.0-1",
                                                       "- First build")],
        versions=versions or [VersionInfo("1.0-1", "fedora", installed=True)])


@pytest.mark.feature(Feature.DETAILS_TABS, front="gtk")
@pytest.mark.feature(Feature.DETAILS_DESCRIPTION, front="gtk")
@pytest.mark.feature(Feature.DETAILS_CHANGELOG, front="gtk")
def test_the_tabs_show_the_package(make_window):
    from kram.app.details import tab_titles
    win = make_window()
    tabs = win.details
    assert [tabs.pages[n].get_title() for n in tabs.pages] == [tab_titles()[n] for n in tabs.pages]
    tabs.show_package(ROWS[0], details(ROWS[0]))
    assert "Description of bash." in _texts(tabs.docs["description"])
    changelog = " ".join(_texts(tabs.docs["changelog"]))
    assert "Jane Doe" in changelog and "First build" in changelog
    assert "libc.so.6()(64bit)" in " ".join(_texts(tabs.docs["dependencies"]))


@pytest.mark.feature(Feature.DETAILS_ADVISORIES_TAB, front="gtk")
@pytest.mark.feature(Feature.DETAILS_BLOCKED_REASON, front="gtk")
def test_the_advisories_tab_and_the_reason_an_upgrade_is_blocked(make_window):
    win = make_window()
    tabs = win.details
    tabs.show_advisories(ROWS[4])  # kernel, with a security advisory
    page = tabs.pages["advisories"]
    assert page.get_visible() and page.get_needs_attention()
    assert "FEDORA-1" in " ".join(_texts(tabs.docs["advisories"]))
    tabs.show_advisories(ROWS[2])  # vim: none
    assert not page.get_visible()
    tabs.show_blocked("nothing provides libfoo.so.1")
    deps = tabs.pages["dependencies"]
    assert deps.get_needs_attention() and "nothing provides libfoo.so.1" in " ".join(_texts(tabs.docs["dependencies"]))
    tabs.show_blocked(None)
    assert not deps.get_needs_attention()


@pytest.mark.feature(Feature.DETAILS_LINKS, front="gtk")
@pytest.mark.feature(Feature.SYSTEM_WEB_LINKS, front="gtk")
def test_links_in_the_tabs_go_to_packages_dependencies_and_web_pages(make_window, monkeypatch):
    win = make_window()
    launched = []
    monkeypatch.setattr(Gtk.UriLauncher, "launch", lambda launcher, *a: launched.append(launcher.get_uri()))
    followed = []
    monkeypatch.setattr(win.browser, "follow_link", lambda kind, target: followed.append((kind, target)))
    win.details.on_link = win.browser.follow_link
    doc = win.details.docs["dependencies"]
    doc.on_link("pkg", "zsh.x86_64")
    doc.on_link("dep", "libc.so.6()(64bit)")
    doc.on_link("web", "https://example.org/bash")
    assert followed == [("pkg", "zsh.x86_64"), ("dep", "libc.so.6()(64bit)")]
    assert launched == ["https://example.org/bash"]
    assert win.ui.open_web_link("file:///etc/passwd") is False and len(launched) == 1


@pytest.mark.feature(Feature.DETAILS_FILES_SHOW_IN_FM, front="gtk")
@pytest.mark.feature(Feature.SYSTEM_FILE_MANAGER, front="gtk")
def test_a_file_of_an_installed_package_is_shown_in_the_file_manager(make_window, monkeypatch):
    win = make_window()
    opened = []
    monkeypatch.setattr(Gtk.FileLauncher, "open_containing_folder",
                        lambda launcher, *a: opened.append(launcher.get_file().get_path()))
    files = win.details.files
    files.set_files(["/usr/bin/bash"], True)
    files._menu_path = "/usr/bin/bash"  # what the right click on its row picks
    files._show_in_file_manager()
    assert opened == ["/usr/bin/bash"]


# ---------------------------------------------------------------- dialogs

def _dialog_host() -> Adw.ApplicationWindow:
    win = Adw.ApplicationWindow(default_width=1000, default_height=700)
    win.present()
    return win


@pytest.mark.feature(Feature.DIALOG_APPLY_SKIPPED, front="gtk")
def test_the_apply_dialog_shows_the_changes_left_out():
    from kram.gtk.dialogs.apply import ApplyDialog
    why = "Problem: nothing provides liboapv.so.11()(64bit) needed by ffmpeg-libs-9.0.2-4.fc45.x86_64"
    request = {"op": "transaction", "upgrade": ["ffmpeg.x86_64"]}
    host = _dialog_host()
    dlg = ApplyDialog(TransactionPreview([], [], 0, 0, skipped=[why]), request, "x86_64", lambda r: None)
    dlg.present(host)
    assert not dlg.ok.get_sensitive() and "None of" in dlg.skipped_label.get_text()
    assert "liboapv.so.11" in dlg.skipped_text.get_buffer().props.text and dlg.skipped_box.get_visible()
    item = PreviewItem("upgrade", "gjs", "x86_64", "1.90.1-2", "1.90.1-1", "updates", 100, 0, "user")
    dlg = ApplyDialog(TransactionPreview([item], [], 100, 0, skipped=[why]), request, "x86_64", lambda r: None)
    assert dlg.ok.get_sensitive() and "left out" in dlg.skipped_label.get_text()
    dlg = ApplyDialog(TransactionPreview([item], [], 100, 0), request, "x86_64", lambda r: None)
    assert not dlg.skipped_box.get_visible()
    host.destroy()


@pytest.mark.feature(Feature.DIALOG_APPLY_FREE_SPACE, front="gtk")
@pytest.mark.usefixtures("disks")
def test_the_apply_dialog_keeps_apply_off_without_space():
    from kram.gtk.dialogs.apply import ApplyDialog
    item = PreviewItem("install", "fonts", "noarch", "1-1", "", "fedora", 3 * GB, 7 * GB, "group")
    preview = TransactionPreview([item], [], 3 * GB, 7 * GB, to_download=3 * GB, cache_dir="/var/cache/libdnf5")
    dlg = ApplyDialog(preview, {"op": "transaction", "group_install": ["fonts"]}, "x86_64", lambda r: None)
    assert not dlg.ok.get_sensitive() and dlg.space.get_visible()
    assert "more is needed" in dlg.space.get_text() and "Download packages only" in dlg.space.get_text()
    dlg.download_only.set_active(True)  # 3 GB fit in 5
    assert dlg.ok.get_sensitive() and not dlg.space.get_visible()


def _leftover_dialog(monkeypatch, report, helper_fn):
    from kram.core import cache
    from kram.gtk.dialogs.cache import CacheDialog
    monkeypatch.setattr(system_backend(), "measure_caches", lambda: cache.CacheReport(None, None, None, None, None))
    monkeypatch.setattr(system_backend(), "find_leftovers", lambda: report)
    dnf = SimpleNamespace(submit=lambda fn, done, failed=None: done(fn()))
    return CacheDialog(dnf, lambda _target, _done: None, helper=lambda r, t, done: done(helper_fn(r, t)))


@pytest.mark.feature(Feature.DIALOG_CLEANUP_DELETE_UNUSED, front="gtk")
@pytest.mark.feature(Feature.DIALOG_CLEANUP_SEARCH_ALL, front="gtk")
def test_the_cleanup_dialog_deletes_unused_copies_and_searches_as_root(monkeypatch):
    from kram.core import leftovers
    K = leftovers.Kind
    report = leftovers.LeftoverReport([
        leftovers.Leftover("/etc/ssh/sshd_config.rpmnew", 10, 0, K.NEW, "openssh-server"),
        leftovers.Leftover("/etc/yum.repos.d/fedora.repo.rpmsave", 10, 0, K.ORPHAN)], 3)
    found = [{"path": "/etc/firewalld/firewalld.conf.rpmnew", "size": 1, "mtime": 0, "current": True}]
    requests = []

    def helper(request, _title):
        requests.append(request)
        return {"ok": True, "files": found, "unreadable": 0} if request["op"] == "find_leftovers" else {"ok": True}
    asked = answer_alerts(monkeypatch, "delete")
    dlg = _leftover_dialog(monkeypatch, report, helper)
    assert dlg.delete_unused_btn.get_sensitive() and dlg.search_root_btn.get_visible()
    dlg.delete_unused_btn.emit("clicked")
    assert asked and requests[0] == {"op": "remove_leftovers", "paths": ["/etc/yum.repos.d/fedora.repo.rpmsave"]}
    assert [r.get_title() for r in dlg.leftover_rows] == ["/etc/ssh/sshd_config.rpmnew"]
    monkeypatch.setattr(dnf_leftovers, "file_owners", lambda paths: {p: "firewalld" for p in paths})
    dlg.search_root_btn.emit("clicked")
    assert [r.get_title() for r in dlg.leftover_rows] == ["/etc/firewalld/firewalld.conf.rpmnew"]
    assert not dlg.search_root_btn.get_visible()


@pytest.mark.feature(Feature.DIALOG_CLEANUP_COMPARE, front="gtk")
def test_compare_shows_a_coloured_diff(tmp_path):
    from kram.core import leftovers
    from kram.gtk.dialogs.cache import DiffDialog
    (tmp_path / "sshd_config").write_text("Port 22\n")
    (tmp_path / "sshd_config.rpmnew").write_text("Port 22\nUsePAM yes\n")
    new = leftovers.Leftover(str(tmp_path / "sshd_config.rpmnew"), 10, 0, leftovers.Kind.NEW)
    dlg = DiffDialog(new, leftovers.diff(new))
    buffer = dlg.view.get_buffer()
    text = buffer.props.text
    assert "+UsePAM yes" in text.splitlines()
    at = buffer.get_iter_at_offset(text.index("+UsePAM"))
    colours = {tag.props.foreground_rgba.to_string() for tag in at.get_tags()}
    assert colours & {"rgb(27,122,27)", "rgb(127,214,127)"}  # green, in a light or a dark style


@pytest.mark.feature(Feature.DIALOG_COPR_REMOVE_QUESTION, front="gtk")
@pytest.mark.feature(Feature.DIALOG_COPR_NO_BUILD_QUESTION, front="gtk")
def test_the_copr_dialog_asks_before_a_removal_and_before_a_project_without_a_build(monkeypatch):
    from collections import Counter

    from test_copr_dialog import SEARCH
    from test_copr_flow import REPO
    from test_copr_flow import snapshot as copr_snapshot

    from kram.core import net
    from kram.gtk.dialogs.copr import CoprDialog
    monkeypatch.setattr(net, "fetch", lambda url, *, done, **kw: done(json.dumps(SEARCH).encode()))
    host = _dialog_host()
    helper, shown = [], []
    dlg = CoprDialog(lambda request, title: helper.append(request), shown.append)
    dlg.present(host)
    dlg.set_catalog(copr_snapshot(), Counter({REPO: 7}))
    asked = answer_alerts(monkeypatch, "cancel", "remove", "no", "yes")
    dlg.enabled_selection.set_selected(0)
    dlg.remove_btn.emit("clicked")
    assert "2 installed packages" in asked[0]["body"] and set(asked[0]["responses"]) == {"remove", "show", "cancel"}
    assert helper == []
    dlg.remove_btn.emit("clicked")
    assert helper == [{"op": "copr", "action": "remove", "project": "elmodos/Kram"}]
    dlg.query.set_text("old")
    dlg.search_btn.emit("clicked")
    spin(lambda: dlg.results_selection.get_n_items() == 2, 2)
    old = next(i for i in range(2) if dlg.results_selection.get_item(i).data.name == "a/old")
    dlg.results_selection.set_selected(old)
    dlg.add_btn.emit("clicked")
    assert "a/old has no builds for Fedora 45" in asked[2]["body"] and len(helper) == 1
    dlg.add_btn.emit("clicked")
    assert helper[-1] == {"op": "copr", "action": "enable", "project": "a/old"}
    host.destroy()


@pytest.mark.feature(Feature.SETTINGS_UPDATE_CHECKS_STALE_DAYS, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_UPDATE_CHECKS_FEDORA_TIMER, front="gtk")
def test_the_update_checks_page_sets_the_stale_days_and_turns_fedora_s_check_on(monkeypatch, tmp_path):
    from kram.app import notifier as app_notifier
    from kram.app.ports import FakeBus
    from kram.gtk.dialogs import update_checks as notifier_dialog
    from kram.notifier import control
    monkeypatch.setattr(control, "SYSTEM_AUTOSTART", tmp_path)
    state = ["disabled"]
    monkeypatch.setattr(control, "checker_enabled", lambda: True)
    monkeypatch.setattr(control, "fedora_timer_state", lambda: state[0])
    monkeypatch.setattr(notifier_dialog, "bus", FakeBus())
    ran = []

    def systemctl(argv, post, done, **kw):
        ran.append(argv)
        state[0] = "enabled"
        done(0, "", "")
        return object()
    monkeypatch.setattr(app_notifier.proc, "run", systemctl)
    dialog = notifier_dialog.UpdateChecksPage()
    dialog.stale_days.set_value(14)
    assert preferences.value(preferences.STALE_DAYS) == 14 and dialog.stale_days.get_subtitle() == "days"
    dialog.stale_days.set_value(1)
    assert dialog.stale_days.get_subtitle() == "day"
    assert dialog.fedora_button.get_visible()
    dialog.fedora_button.emit("clicked")
    assert ran == [["systemctl", "enable", "--now", control.FEDORA_TIMER]]
    assert not dialog.fedora_button.get_visible()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_KEY_QUESTION, front="gtk")
def test_the_progress_dialog_asks_about_a_repository_s_key(monkeypatch):
    from kram.core.mainloop import Signal
    from kram.gtk.dialogs.progress import ProgressDialog
    answered = []
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _r: True,
                             answer=lambda qid, yes: answered.append((qid, yes)))
    asked = answer_alerts(monkeypatch, "yes", "no")
    dlg = ProgressDialog(client, {"op": "transaction"}, "Applying", lambda ok, result: None)
    dlg.start()
    question = {"event": "question", "kind": "gpg_key", "key_id": "ABCD", "user_ids": ["Fedora"],
                "fingerprint": "F1", "url": "file:///key"}
    client.event.emit({**question, "id": 4})
    client.event.emit({**question, "id": 5})
    assert answered == [(4, True), (5, False)] and "Fingerprint: F1" in asked[0]["body"]
    assert "Key ABCD: importing" in dlg.log.get_buffer().props.text


def _install_page(monkeypatch, rpm, catalog):
    from test_install_flow import Sync

    from kram.app import install
    from kram.backends.dnf import local_rpm
    from kram.gtk.dialogs import install as install_dialog
    monkeypatch.setattr(local_rpm, "read", lambda path: rpm)
    monkeypatch.setattr(install, "DnfWorker", lambda post, name: Sync())
    monkeypatch.setattr(install_dialog, "post", lambda fn: fn())
    host = _dialog_host()
    dlg = install_dialog.InstallDialog(rpm.path, catalog, Sync(), SimpleNamespace(busy=False), done=lambda c: None)
    dlg.present(host)
    return host, dlg.page


@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_CHECK, front="gtk")
@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_FILES, front="gtk")
def test_a_reinstall_checks_the_installed_files_first(monkeypatch):
    from test_install_flow import Catalog, make_rpm

    from kram.app import install
    from kram.backends.dnf import local_rpm
    from kram.core.local_rpm import VerifyResult
    started = []
    monkeypatch.setattr(install.proc, "run",
                        lambda cmd, post, env, done: started.append(done) or SimpleNamespace(kill=lambda: None))
    monkeypatch.setattr(local_rpm, "parse_verify",
                        lambda out: VerifyResult(changed=[("/etc/tool.conf", "5T", True)], missing=["/usr/bin/tool"]))
    host, page = _install_page(monkeypatch, make_rpm(), Catalog(action="reinstall"))
    spin(lambda: bool(started), 2)
    assert "Checking the installed files" in page.status.get_text() and not page.install.get_sensitive()
    started[0](1, "whatever", "")
    assert page.install.get_sensitive()
    assert page.repairs.get_buffer().props.text.startswith("Missing: /usr/bin/tool\nChanged")
    assert page.repairs_box.get_visible()
    assert "2 installed files are missing or changed (see the Files tab)." in page.notes_text()
    files = page.files
    files._rebuild()  # the tree is built when the tab is shown
    assert files.tree_mode and not files.notice.get_visible()
    assert [files.selection.get_item(i).get_item().path for i in range(files.selection.get_n_items())] == [
        "/usr", "/usr/bin", "/usr/bin/tool"]
    files.tree_mode = False  # kept as the main window's Files tab keeps it
    page.closed()
    from kram.app.files import FILES_VIEW_KEY
    from kram.core.settings import store as settings
    assert settings.get(FILES_VIEW_KEY) == "list"
    host.destroy()


@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_RECOMMENDATIONS, front="gtk")
def test_the_file_s_recommendations_can_be_left_out(monkeypatch):
    from test_install_flow import make_rpm

    from kram.core.model import LocalTarget, Recommendation, Requirement
    calls = []

    class Catalog:
        def open_local(self, path):
            return LocalTarget("install", "", "", "", {"requires": [], "recommends": [Requirement("helper", [],
                                                                                                    ["helper"])],
                                                       "suggests": []})

        def resolve_local(self, path, action, exclude, sizes=True):
            calls.append(list(exclude))
            items = [PreviewItem("install", "tool", "x86_64", "2.0-1", "", "@commandline", 1000, 5000, "user")]
            rec = Recommendation("helper", ["tool"], True, [] if exclude else ["helper"], ["helper"], size=10,
                                 count=1)
            if not exclude:
                items.append(PreviewItem("install", "helper", "x86_64", "1-1", "", "fedora", 50, 10, "weak"))
            return TransactionPreview(items, [], 50, 4000, [rec])

        def forget_local(self):
            pass
    host, page = _install_page(monkeypatch, make_rpm(recommends=["helper"]), Catalog())
    spin(lambda: page.recs.get_visible(), 2)
    assert page.recs.get_visible()
    check = next(w for w in _walk(page.recs) if isinstance(w, Gtk.CheckButton) and w.get_visible())
    assert check.get_active()
    check.set_active(False)
    spin(lambda: calls[-1] == ["helper"], 2)
    assert calls[-1] == ["helper"] and "exclude_from_weak=helper" in page.cmd.get_text()
    host.destroy()


# ---------------------------------------------------------------- the settings window (Settings → Preferences…)

def sidebar_titles(listbox) -> list[str]:
    out, row = [], listbox.get_first_child()
    while row is not None:
        out.append(row.title)
        row = row.get_next_sibling()
    return out


def page_rows(dialog, page_id, kind):
    return [w for w in _walk(dialog.pages[page_id]) if isinstance(w, kind)]


@pytest.mark.feature(Feature.SETTINGS_WINDOW, front="gtk")
def test_preferences_opens_the_settings_window_with_its_pages(make_window):
    win = make_window()
    win.acts.by_id["preferences"].activate(None)
    from kram.gtk.dialog_window import topmost
    dialog = topmost(win)
    assert dialog is not win
    assert dialog.get_title() == "Preferences"
    assert sidebar_titles(dialog.main_list) == ["General", "Appearance", "Update Checks", "Update Sources"]
    assert sidebar_titles(dialog.file_list) == ["Settings File"]  # set apart at the bottom
    assert dialog.current_page() == preferences.GENERAL
    dialog.main_list.select_row(dialog.main_rows[preferences.UPDATE_SOURCES])  # the second level
    assert dialog.side.get_visible_page() is dialog.sources_side
    assert sidebar_titles(dialog.sources_list) == ["All Sources", "System packages (dnf)"]
    assert dialog.current_page() == preferences.UPDATE_SOURCES
    dialog.show_page(preferences.SETTINGS_FILE)
    assert dialog.side.get_visible_page() is not dialog.sources_side
    assert dialog.current_page() == preferences.SETTINGS_FILE
    dialog.close()


@pytest.mark.feature(Feature.SETTINGS_REGISTRY, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_PAGE_GENERAL, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_PAGE_APPEARANCE, front="gtk")
def test_the_pages_are_the_registry_and_apply_at_once(make_window):
    from kram.gtk.dialogs.settings import SettingsDialog
    win = make_window()
    dialog = SettingsDialog()
    switches = {r.get_title(): r for r in page_rows(dialog, preferences.GENERAL, Adw.SwitchRow)}
    assert set(switches) == {p.label for p in preferences.prefs_for("gtk", preferences.GENERAL) if p.visible()}
    switches["Clicking the status icon marks the likely action"].set_active(True)
    assert preferences.value(preferences.STATUS_CLICK) is True
    preferences.set_value(preferences.PROGRESS_AUTO_CLOSE, True)  # the progress window's own checkbox
    assert switches["Close the progress window when finished successfully"].get_active()
    [menu_bar] = [r for r in page_rows(dialog, preferences.APPEARANCE, Adw.SwitchRow)
                  if r.get_title() == "Show Menu Bar"]
    menu_bar.set_active(True)
    assert win.menu_bar.get_visible()
    preferences.set_value(preferences.MENU_BAR, False)
    assert not menu_bar.get_active()


@pytest.mark.feature(Feature.SETTINGS_FILES_VIEW, front="gtk")
def test_the_files_view_follows_the_setting_both_ways(make_window):
    from kram.gtk.dialogs.settings import SettingsDialog
    win = make_window()
    dialog = SettingsDialog()
    radios = {r.get_title(): r.get_activatable_widget()
              for r in page_rows(dialog, preferences.APPEARANCE, Adw.ActionRow)
              if isinstance(r.get_activatable_widget(), Gtk.CheckButton)}
    files = win.details.files
    assert files.tree_mode and radios["Folder tree"].get_active()
    radios["List of paths"].set_active(True)
    assert not files.tree_mode and preferences.value(preferences.FILES_VIEW) == "list"
    files.tree_button.set_active(True)  # the switch in the tab itself
    assert radios["Folder tree"].get_active() and preferences.value(preferences.FILES_VIEW) == "tree"


@pytest.mark.feature(Feature.SETTINGS_COLUMNS, front="gtk")
def test_the_columns_editor_and_the_list_follow_each_other(make_window):
    from kram.app.columns import COL_DOWNLOAD, COL_INSTALLED, COL_REASON
    from kram.gtk.dialogs.settings import ColumnsEditor, SettingsDialog
    win = make_window()
    dialog = SettingsDialog()
    [editor] = page_rows(dialog, preferences.APPEARANCE, ColumnsEditor)
    columns = win.list
    assert editor.order()[:2] == [COL_INSTALLED, COL_REASON] and editor.hidden() == {COL_DOWNLOAD}
    editor.rows[COL_REASON].set_active(False)
    assert not columns.columns[COL_REASON].get_visible()
    assert editor.move_to(COL_REASON, COL_INSTALLED)  # Reason dropped on Installed version's row
    order = columns.column_state()["order"]
    assert order.index(COL_REASON) < order.index(COL_INSTALLED) and editor.order()[:2] == [COL_REASON, COL_INSTALLED]
    editor.move(COL_REASON, 1)  # Alt+↓
    order = columns.column_state()["order"]
    assert order.index(COL_INSTALLED) < order.index(COL_REASON) and editor.order()[:2] == [COL_INSTALLED, COL_REASON]
    columns._column_actions.lookup_action(f"show-{COL_DOWNLOAD}").change_state(GLib.Variant.new_boolean(True))
    assert editor.rows[COL_DOWNLOAD].get_active()  # the header's own menu


@pytest.mark.feature(Feature.SETTINGS_PAGE_UPDATE_SOURCES, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="gtk")
def test_the_update_sources_list_the_system_packages_built_in(make_window):
    from kram.gtk.dialogs.settings import SettingsDialog
    make_window()
    dialog = SettingsDialog()
    [row] = [r for r in page_rows(dialog, preferences.UPDATE_SOURCES, Adw.ActionRow)]
    assert (row.get_title(), row.get_subtitle()) == ("System packages (dnf)", "Built in · always on")
    row.emit("activated")
    assert dialog.current_page() == "source:dnf"
    assert [(r.get_title(), r.get_active(), r.get_sensitive()) for r in page_rows(dialog, "source:dnf", Adw.SwitchRow)] == [
        ("Check for updates", True, False), ("Count its updates in the tray icon", True, False)]


@pytest.mark.feature(Feature.SOURCES_SETTINGS_STATE, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="gtk")
def test_an_installed_source_is_turned_on_and_its_form_is_its_manifest(make_window, sources_dir):
    import tomllib

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.sources import config
    make_window()
    dialog = SettingsDialog()
    rows = page_rows(dialog, preferences.UPDATE_SOURCES, Adw.ActionRow)
    assert [(r.get_title(), r.get_subtitle()) for r in rows] == [
        ("System packages (dnf)", "Built in · always on"), ("Fake", "Off"), ("future", "Cannot be used")]
    switches = page_rows(dialog, "source:fake", Adw.SwitchRow)
    assert [(r.get_title(), r.get_active(), r.get_sensitive()) for r in switches] == [
        ("Check for updates", False, True), ("Check in the background", True, True),
        ("Count its updates in the tray icon", True, True), ("Do not check on a metered connection", True, True)]
    switches[0].set_active(True)
    assert rows[1].get_subtitle() == "On"
    assert dialog.source_rows["source:fake"].subtitle.get_label() == "On"
    [spin] = page_rows(dialog, "source:fake", Adw.SpinRow)
    spin.set_value(6)
    assert tomllib.loads(config.path("fake").read_text()) == {"enabled": True, "interval_hours": 6}
    assert not any(r.get_sensitive() for r in page_rows(dialog, "source:future", Adw.SwitchRow))


@pytest.mark.feature(Feature.SETTINGS_PAGE_FILE, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_RESTORE_DEFAULTS, front="gtk")
def test_the_settings_file_page_restores_defaults(make_window, monkeypatch):
    from kram.app.columns import COL_REASON
    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.notifier import control
    win = make_window()
    dialog = SettingsDialog()
    titles = [r.get_title() for r in page_rows(dialog, preferences.SETTINGS_FILE, Adw.ActionRow)]
    assert any(t.endswith("kram/kram.conf") for t in titles) and any(t.endswith("kram/sources/") for t in titles)
    monkeypatch.setattr(control, "set_checker_enabled", lambda on: pytest.fail("the tray icon is kept"))
    preferences.set_value(preferences.STATUS_CLICK, True)
    preferences.set_value(preferences.MENU_BAR, True)
    preferences.set_shown_columns("gtk", *(lambda o, h: (o, h | {COL_REASON}))(*preferences.shown_columns("gtk")))
    assert not win.list.columns[COL_REASON].get_visible()
    dialog.restore_buttons[preferences.GENERAL].emit("clicked")
    assert preferences.value(preferences.STATUS_CLICK) is False and preferences.value(preferences.MENU_BAR) is True
    asked = answer_alerts(monkeypatch, "cancel", "restore")
    dialog.restore_all.emit("clicked")
    assert preferences.value(preferences.MENU_BAR) is True and asked[0]["heading"] == "Restore All Defaults?"
    dialog.restore_all.emit("clicked")
    assert preferences.value(preferences.MENU_BAR) is False and not win.menu_bar.get_visible()
    assert win.list.columns[COL_REASON].get_visible()


def test_the_settings_window_shows_files_in_the_file_manager_over_itself(make_window, monkeypatch, tmp_path):
    """The launcher wants a Gtk.Window as its parent: a page of the settings window gave itself and raised."""
    from kram.app.ports import FakeBus
    from kram.gtk.dialogs import update_checks
    from kram.notifier import control
    (tmp_path / "org.kde.discover.notifier.desktop").write_text("[Desktop Entry]\nExec=DiscoverNotifier\n")
    monkeypatch.setattr(control, "SYSTEM_AUTOSTART", tmp_path)
    monkeypatch.setattr(control, "checker_enabled", lambda: True)
    monkeypatch.setattr(control, "fedora_timer_state", lambda: "enabled")
    monkeypatch.setattr(update_checks, "bus", FakeBus())
    opened = []
    monkeypatch.setattr(Gtk.FileLauncher, "open_containing_folder",
                        lambda launcher, parent, *a: opened.append((launcher.get_file().get_path(), parent)))
    win = make_window()
    dialog = win.open_preferences(preferences.UPDATE_CHECKS)
    spin(seconds=0.2)
    [row] = dialog.update_checks.rows
    show = next(w for w in _walk(row) if isinstance(w, Gtk.Button) and w.get_tooltip_text() == "Show in File Manager")
    show.emit("clicked")
    dialog.show_page(preferences.SETTINGS_FILE)
    [folder] = [w for w in _walk(dialog.pages[preferences.SETTINGS_FILE])
                if isinstance(w, Gtk.Button) and w.get_label() == "Open Folder" and w.get_sensitive()]
    folder.emit("clicked")
    assert [parent for _path, parent in opened] == [dialog, dialog]
    assert opened[0][0].endswith("org.kde.discover.notifier.desktop") and opened[1][0].endswith("kram.conf")
    dialog.close()


def source_checks_of(win, started) -> list[str]:
    return [source_id for other, source_id in started if other is win.browser.other]


def view_names(win) -> list[str]:
    group = win.sidebar.views
    return [group.get_toggle(i).get_name() for i in range(group.get_n_toggles())]


@pytest.mark.feature(Feature.SOURCES_MARKED_NODES, front="gtk")
def test_marked_has_a_child_per_source_with_marks(make_window, source_checks):
    win = make_window()
    model = win.sidebar.model
    assert "status:marked:fake" not in [e.id for e in model.entries]  # nothing of a source marked
    win.browser.other.toggle("fake", "one")  # with the platform it requires
    spin(seconds=0.1)
    ids = [e.id for e in model.entries]
    marked = ids.index("status:marked")
    assert ids[marked + 1] == "status:marked:fake" and model._last.parents[marked + 1] == marked
    assert model.entries[marked + 1].label == "Fake" and model.entries[marked + 1].count == 2
    model.select("status", "status:marked:fake")
    spin(seconds=0.1)
    assert win.list_stack.get_visible_child_name() == "source"
    win.browser.other.toggle("fake", "one")  # One stays listed, unmarked, like a package in "Marked"
    spin(seconds=0.1)
    assert win.source_page.row_ids() == ["one", "platform"]
    win.browser.other.toggle("fake", "platform")  # the last one: the child goes, Marked is shown again
    spin(seconds=0.1)
    assert "status:marked:fake" not in [e.id for e in model.entries]
    assert win.browser.filter.id == "status:marked" and win.list_stack.get_visible_child_name() == "packages"


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="gtk")
@pytest.mark.feature(Feature.SOURCES_LIST, front="gtk")
@pytest.mark.feature(Feature.SOURCES_SHADOWS_WARNING, front="gtk")
def test_other_updates_shows_a_source_s_list_in_place_of_the_packages(make_window, source_checks):
    win = make_window()
    assert "other" not in view_names(win)  # in Status (D25)
    ids = [e.id for e in win.sidebar.model.entries]
    assert ids[-2:] == ["source:", "source:fake"] and win.sidebar.model._last.parents[-1] == len(ids) - 2
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    assert win.browser.filter.id == "source:fake" and source_checks_of(win, source_checks) == []  # D29
    assert win.list_stack.get_visible_child_name() == "source" and not win.details.get_visible()
    page = win.source_page
    cols = page.table.get_columns()
    assert [cols.get_item(i).get_title() for i in range(cols.get_n_items())] == [
        "Name", "Installed", "Available", "Branch", "Installation", "Download"]
    assert page.row_ids() == ["one", "platform"]
    assert [n.data.cells for n in page.store] == [["One", "1.0", "1.10", "stable", "User", "2.0 kB"],
                                                  ["Platform", "", "1.9", "2", "System", "1.0 kB"]]
    spin(seconds=0.1)
    texts = _texts(page.table)
    assert "Needed by One 1.10." in texts
    assert any(t.startswith("⚠ Takes precedence over the system package bash:") for t in texts)
    assert page.notice.get_revealed() and page.notice.get_title() == "A remote has no cached data."
    page.table.sort_by_column(cols.get_item(2), Gtk.SortType.DESCENDING)  # rpm's order: 1.10 after 1.9
    assert page.row_ids() == ["one", "platform"]
    page.table.sort_by_column(cols.get_item(5), Gtk.SortType.ASCENDING)  # sizes as numbers
    assert page.row_ids() == ["platform", "one"]
    win.browser.other._done("fake")
    assert win.status_text().startswith("2 updates · checked 2026-12-03")
    win.sidebar.model.select("status", "status:all")
    spin(seconds=0.1)
    assert win.list_stack.get_visible_child_name() == "packages" and win.details.get_visible()


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="gtk")
@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="gtk")
def test_a_source_that_is_off_is_left_out_and_turned_on_from_its_card(make_window, source_checks):
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    win = make_window()
    assert "source:fake" not in [e.id for e in win.sidebar.model.entries]
    win.sidebar.model.select("status", "source:")
    spin(seconds=0.1)
    page = win.source_page
    assert page.get_visible_child_name() == "overview" and page.overview_title.get_text() == "Other Updates"
    [card] = page.cards
    assert card.texts[0] == "Fake: off" and card.texts[-1].startswith("Nothing of it runs before you turn it on")
    assert [b.get_label() for b in card.buttons] == ["Turn On", "Settings…"]
    assert source_checks_of(win, source_checks) == []
    card.buttons[0].emit("clicked")
    spin(seconds=0.1)
    assert config.read("fake")["enabled"] is True and source_checks_of(win, source_checks) == ["fake"]
    assert "source:fake" in [e.id for e in win.sidebar.model.entries] and win.browser.filter.id == "source:"
    [card] = page.cards  # drawn again: on, Settings… alone
    assert card.texts[0] == "Fake: 2 updates" and [b.get_label() for b in card.buttons] == ["Settings…"]
    win.browser.other._done("fake")
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    from kram.app import settings_window as sw
    sw.set_common(sw.source("fake"), config.ENABLED, False)  # turned off on its own list: back to Other Updates
    spin(seconds=0.1)
    assert win.browser.filter.id == "source:" and page.get_visible_child_name() == "overview"


@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="gtk")
def test_other_updates_itself_shows_a_card_per_source(make_window, source_checks, monkeypatch):
    win = make_window()
    opened = []
    win.source_page.on_settings = lambda source_id, key="": opened.append((source_id, key))
    win.sidebar.model.select("status", "source:")
    spin(seconds=0.1)
    page = win.source_page
    assert page.overview_description.get_text().startswith("Kram also updates what other software installed")
    [card] = page.cards
    assert card.source_id == "fake" and card.texts[0] == "Fake: 2 updates"
    assert source_checks_of(win, source_checks) == [] and win.status_text() == "2 updates of other sources"
    card.buttons[0].emit("clicked")
    assert opened == [("fake", "")]
    shown = []
    monkeypatch.setattr(win, "open_preferences", lambda page="", focus="": shown.append(page))
    page.all_settings.emit("clicked")
    assert page.all_settings.get_label() == "Update Sources Settings…" and shown == ["update-sources"]


def test_other_updates_is_not_there_without_a_source(make_window):
    assert "source:" not in [e.id for e in make_window().sidebar.model.entries]


@pytest.mark.feature(Feature.SOURCES_MARK_MENU, front="gtk")
@pytest.mark.feature(Feature.SOURCES_RELOAD_MENU, front="gtk")
def test_the_arrows_of_mark_all_upgrades_and_reload_list_the_sources(make_window, source_checks):
    win = make_window()
    win.browser.update_actions()
    labels = menu_items(win.mark_split.get_menu_model())
    assert labels[0][0] == "Mark All Upgrades" and labels[-1][0] == "Mark All Fake Updates"
    win.activate_action(labels[-1][1], None)
    spin(seconds=0.1)
    assert win.browser.other.marked_count() == 2
    assert win.reload_split.get_visible() and not win.reload_button.get_visible()
    reload = menu_items(win.reload_split.get_menu_model())
    assert [label for label, _a in reload] == ["Reload DNF", "Check for Fake Updates"]
    opened = []  # the progress window is not opened: what it would get
    win.run_helper = lambda request, title, done, sources=None, ended=None: opened.append(
        (request, title, [j.source_id for j in sources.jobs]))
    win.activate_action(reload[-1][1], None)
    assert opened == [(None, "Checking Fake for updates", ["fake"])]
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    win.browser.update_actions()
    assert win.reload_button.get_visible() and not win.reload_split.get_visible()


@pytest.mark.feature(Feature.SOURCES_MARK, front="gtk")
def test_a_source_s_updates_are_marked_with_what_they_require(make_window, source_checks):
    win = make_window()
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    win.browser.other._done("fake")
    page = win.source_page
    page.selection.set_selected(0)
    page.table.emit("activate", 0)  # Enter on One
    spin(seconds=0.1)
    assert [n.data.marked for n in page.store] == [True, True] and page.selection.get_selected() == 0
    checks = [w for w in _walk(page.table) if isinstance(w, Gtk.CheckButton)]
    assert checks and all(c.get_active() for c in checks)
    checks[-1].set_active(False)  # Platform's box: One goes with it
    spin(seconds=0.1)
    assert win.browser.other.marked_count() == 0
    win.activate_action(f"win.{gio_name('mark_upgrades')}", None)
    spin(seconds=0.1)
    assert win.browser.other.marked_count() == 2 and win.status_text().endswith("· 2 marked")
    win.activate_action(f"win.{gio_name('unmark_all')}", None)
    assert win.browser.other.marked_count() == 0


@pytest.mark.feature(Feature.SOURCES_SIDEBAR_INDICATOR, front="gtk")
def test_other_updates_says_new_until_it_is_opened(make_window, source_checks):
    win = make_window()
    spin(seconds=0.1)

    def dot() -> Gtk.Label:
        row = next(r for r in win.sidebar._by_index.values() if r.entry.entry.id == "source:")
        return row.dot
    assert dot().get_visible()  # in Status: on the entry, the Status toggle as it was
    group = win.sidebar.views
    group.set_active_name("origin")
    spin(seconds=0.1)
    status = group.get_toggle_by_name("status")
    assert status.get_child() is not None and "●" in _texts(status.get_child()) and status.get_tooltip()
    win.sidebar.model.select("status", "source:")
    spin(seconds=0.1)
    assert not dot().get_visible() and group.get_toggle_by_name("status").get_child() is None


@pytest.mark.feature(Feature.SOURCES_APPLY_REVIEW, front="gtk")
def test_apply_reviews_the_sources_updates_alone(make_window, source_checks, monkeypatch):
    from kram.gtk import window as window_module
    win = make_window()
    win.browser.other.toggle("fake", "platform")
    spin(seconds=0.1)
    assert win.lookup_action(gio_name("apply")).get_enabled()  # no package is marked
    shown = []
    monkeypatch.setattr(window_module.ApplyDialog, "present", lambda dlg, _parent: shown.append(dlg))
    run(win, "apply")
    [dlg] = shown
    assert not dlg.download_only.get_visible() and not any(w.get_visible() for w in dlg.command_widgets)
    assert not dlg.sizes.get_visible() and dlg.ok.get_sensitive()
    assert [s.title for s in dlg.review.sources] == ["Fake: to be updated (1)"] and dlg.review.result() == {}


@pytest.mark.feature(Feature.SOURCES_APPLY_RUN, front="gtk")
def test_the_progress_runs_the_sources_and_sums_them_up(make_window, source_checks, monkeypatch):
    from pathlib import Path

    from kram.gtk.dialogs.progress import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    win = make_window()
    other = win.browser.other
    other.toggle("fake", "one")
    dlg = ProgressDialog(win.helper, None, "Applying changes", lambda ok, result: None,
                         sources=other.apply_run(other.apply_jobs()))
    assert dlg.cancel_button.get_visible() and dlg.bar.get_visible()
    assert dlg.start() and dlg.stage.get_text() == "Updating Fake…"
    spin(lambda: not dlg.running, seconds=10)
    assert "Fake: 2 updates applied" in dlg.stage.get_text()
    assert "Updated Platform" in dlg.log.get_buffer().props.text and dlg.close_button.get_sensitive()
    assert other.marked_count() == 0


@pytest.mark.feature(Feature.SOURCES_RELOAD_LOG, front="gtk")
def test_reload_s_progress_checks_the_sources_with_their_log(make_window, source_checks, monkeypatch):
    from pathlib import Path

    from kram.gtk.dialogs.progress import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    win = make_window()
    dlg = ProgressDialog(win.helper, None, "Refreshing metadata", lambda ok, result: None,
                         sources=win.browser.other.check_run())
    assert dlg.start() and dlg.stage.get_text() == "Checking Fake for updates…"
    spin(lambda: not dlg.running, seconds=10)
    assert "Fake: 2 updates" in dlg.stage.get_text()
    assert "Asked the fake remote" in dlg.log.get_buffer().props.text
    assert not win.browser.other.checking("fake")


@pytest.mark.feature(Feature.SOURCES_CLEANUP, front="gtk")
def test_the_cleanup_dialog_has_a_section_per_source_that_cleans_up(monkeypatch, source_checks):
    from pathlib import Path

    from kram.app.other_updates import OtherUpdates
    from kram.app.source_cleanup import SourceCleanup
    from kram.core import cache, leftovers
    from kram.gtk.dialogs.cache import CacheDialog
    monkeypatch.setattr(SourceCleanup, "_start", lambda self, body, _source_id: body())
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    monkeypatch.setattr(system_backend(), "measure_caches", lambda: cache.CacheReport(None, None, None, None, None))
    monkeypatch.setattr(system_backend(), "find_leftovers", lambda: leftovers.LeftoverReport([], 0))
    dnf = SimpleNamespace(submit=lambda fn, done, failed=None: done(fn()))
    ran = []
    dlg = CacheDialog(dnf, lambda _target, _done: None, other=OtherUpdates(lambda fn: fn()),
                      helper=lambda r, t, done, sources=None: ran.append((r, t, sources)))
    part = dlg.source_parts["fake"]
    assert part.group.get_title() == "Fake" and part.group.get_description() == "1 item found, 1000 B."
    [check] = part.checks.values()
    assert check.get_active() and part.clean.get_sensitive() and part.selected.get_text() == "1 checked, 1000 B"
    assert part.rows[0].get_title() == "Old Platform 1"
    check.set_active(False)
    assert not part.clean.get_sensitive()
    check.set_active(True)
    part.clean.emit("clicked")
    [(request, title, run)] = ran
    assert request is None and title == "Cleaning up Fake" and run.jobs[0].command == "cleanup"


# ---------------------------------------------------------------- update source protocol 1.1 (APPIMAGE_SOURCE.md A3)

def named(dialog, page_id, name, kind=Gtk.Widget):
    [widget] = [w for w in page_rows(dialog, page_id, kind) if w.get_name() == name]
    return widget


@pytest.mark.feature(Feature.SETTINGS_SOURCE_FOLDERS, front="gtk")
def test_a_source_s_folders_are_added_removed_and_recursive(make_window, sources_dir, monkeypatch, tmp_path):
    from source_kit import FOLDERS

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.gtk.ui_port import GtkUi
    from kram.sources import config
    make_window()
    chosen = [str(tmp_path / "apps"), str(tmp_path / "apps"), None]
    monkeypatch.setattr(GtkUi, "choose_folder", lambda self, title, done: done(chosen.pop(0)))
    dialog = SettingsDialog()
    expander = named(dialog, "source:fake", FOLDERS, Adw.ExpanderRow)
    rows = dialog.prefs.folder_rows[FOLDERS]
    assert expander.get_title() == "Folders" and expander.get_subtitle() == "Where to look for files."
    assert [r.get_title() for r in rows] == ["~/Applications"]
    recursive = [w for w in _walk(rows[0]) if isinstance(w, Gtk.CheckButton)][0]
    recursive.set_active(True)
    assert config.read("fake")["folders"] == [{"path": "~/Applications", "recursive": True}]
    add = dialog.prefs.focus[FOLDERS]
    for _i in range(3):  # a folder, the same one again, the chooser dismissed
        add.emit("clicked")
    assert [r.get_title() for r in rows] == ["~/Applications", str(tmp_path / "apps")]
    remove = [w for w in _walk(rows[0]) if isinstance(w, Gtk.Button) and w.get_tooltip_text() == "Remove"][0]
    remove.emit("clicked")
    assert config.read("fake")["folders"] == [{"path": str(tmp_path / "apps"), "recursive": False}]
    remove = [w for w in _walk(rows[0]) if isinstance(w, Gtk.Button) and w.get_tooltip_text() == "Remove"][0]
    remove.emit("clicked")
    assert [r.get_title() for r in rows] == ["No folders"]


@pytest.mark.feature(Feature.SETTINGS_SOURCE_SECRET, front="gtk")
def test_a_source_s_secret_is_kept_hidden_and_forgotten(make_window, sources_dir, keyring, monkeypatch):
    from source_kit import TOKEN

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.sources import config, secrets
    make_window()
    dialog = SettingsDialog()
    entry, forget, note = dialog.prefs.secret_rows[TOKEN]
    assert isinstance(entry, Adw.PasswordEntryRow) and entry.get_title() == "Access token"  # its peek icon: Show
    assert note.get_title() == "Not set." and not forget.get_sensitive()
    entry.set_text("ghp_1")
    entry.emit("apply")
    assert keyring.values[("fake", "token")][1] == "ghp_1" and entry.get_text() == ""
    assert note.get_title() == "Kept in the desktop's keyring." and forget.get_sensitive()
    assert "token" not in config.read("fake")
    forget.emit("clicked")
    assert keyring.values == {} and note.get_title() == "Not set."

    keyring.available_ = False  # no Secret Service: the file, after a question
    asked = answer_alerts(monkeypatch, "cancel", "file")
    entry.set_text("ghp_2")
    entry.emit("entry-activated")
    assert secrets.where("fake", "token") == "" and entry.get_text() == "ghp_2"
    entry.emit("apply")
    assert secrets.where("fake", "token") == secrets.FILE and entry.get_text() == ""
    assert asked[0]["heading"] == "Keep It in a File?" and asked[0]["responses"]["file"] == "Keep in a File"
    assert note.get_title().endswith("readable only by you: no keyring answered.")


@pytest.mark.feature(Feature.SETTINGS_SOURCE_HELP_LINK, front="gtk")
def test_a_source_setting_s_help_and_link(make_window, sources_dir, monkeypatch):
    from source_kit import TOKEN

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.gtk.ui_port import GtkUi
    opened = []
    monkeypatch.setattr(GtkUi, "open_web_link", lambda self, url: opened.append(url) or True)
    make_window()
    dialog = SettingsDialog()
    _entry, _forget, note = dialog.prefs.secret_rows[TOKEN]
    assert note.get_subtitle() == "Kept in the desktop's keyring."  # the manifest's help line
    link = named(dialog, "source:fake", TOKEN + "/link", Gtk.Button)
    assert link.get_label() == "Create a token…"
    link.emit("clicked")
    assert opened == ["https://example.org/tokens"]


@pytest.mark.feature(Feature.SETTINGS_SOURCE_OFF_HIDES, front="gtk")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_ABOUT, front="gtk")
def test_a_source_that_is_off_shows_how_it_works_but_not_its_settings(make_window, sources_dir, monkeypatch):
    from source_kit import TOKEN

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.gtk.ui_port import GtkUi
    opened = []
    monkeypatch.setattr(GtkUi, "open_web_link", lambda self, url: opened.append(url) or True)
    make_window()
    dialog = SettingsDialog()

    def shown(widget):
        while widget is not None:
            if not widget.get_visible():
                return False
            widget = widget.get_parent()
            if isinstance(widget, Adw.PreferencesPage):
                return True
        return True
    switches = page_rows(dialog, "source:fake", Adw.SwitchRow)
    assert [s.get_title() for s in switches if shown(s)] == ["Check for updates"]  # off: nothing more to set
    link_button = named(dialog, "source:fake", TOKEN + "/link", Gtk.Button)
    assert not shown(link_button)
    texts = [w.get_label() for w in page_rows(dialog, "source:fake", Gtk.Label) if shown(w)]
    assert "It runs as you and reads nothing real." in texts and "By hand: fake --check" in texts
    [link] = [r for r in page_rows(dialog, "source:fake", Adw.ActionRow) if r.get_title() == "The fake's site"]
    assert shown(link) and link.get_subtitle() == "https://example.org/fake"
    link.emit("activated")
    assert opened == ["https://example.org/fake"]
    switches[0].set_active(True)
    assert [s.get_title() for s in switches if shown(s)][:2] == ["Check for updates", "Check in the background"]
    assert shown(link_button)
    switches[0].set_active(False)
    assert not shown(link_button)


@pytest.mark.feature(Feature.SOURCES_NEEDS_SETUP, front="gtk")
def test_a_source_that_needs_setup_offers_configure(make_window, source_checks, sources_dir, keyring, monkeypatch):
    from source_kit import TOKEN, require

    from kram.gtk.dialogs.settings import SettingsDialog
    from kram.sources import secrets
    require(sources_dir)
    win = make_window()
    opened = []
    monkeypatch.setattr(win, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    page = win.source_page
    assert page.get_visible_child_name() == "off" and page.off.get_description().endswith("Needs setup: Access token")
    assert not page.turn_on.get_visible() and page.settings.get_label() == "Configure…"
    assert source_checks_of(win, source_checks) == []
    page.settings.emit("clicked")
    assert opened == [("source:fake", TOKEN)]

    dialog = SettingsDialog()
    rows = page_rows(dialog, preferences.UPDATE_SOURCES, Adw.ActionRow)
    assert ("Fake", "On · needs setup") in [(r.get_title(), r.get_subtitle()) for r in rows]
    setup = dialog.setup_rows["fake"]
    assert setup.get_visible() and setup.get_title().endswith("Access token")
    dialog.show_page("source:fake", TOKEN)
    assert dialog.current_page() == "source:fake"
    m = win.browser.other.manifest("fake")
    secrets.store(m, next(s for s in m.settings if s.id == "token"), "ghp_1")
    preferences.changed.emit(TOKEN)  # what Keep says
    assert not setup.get_visible() and dialog.source_rows["source:fake"].subtitle.get_label() == "On"
    assert source_checks_of(win, source_checks) == ["fake"] and page.get_visible_child_name() == "on"


@pytest.mark.feature(Feature.SOURCES_ERROR_ACTIONS, front="gtk")
def test_a_source_s_error_offers_settings_and_its_page(make_window, source_checks, monkeypatch):
    from source_kit import ERROR_URL, TOKEN, fail_check

    from kram.gtk.ui_port import GtkUi
    fail_check()
    opened, pages = [], []
    monkeypatch.setattr(GtkUi, "open_web_link", lambda self, url: pages.append(url) or True)
    win = make_window()
    monkeypatch.setattr(win, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    page = win.source_page
    assert page.notice.get_title().startswith("The last check failed: The token was refused.")
    assert page.error_actions.get_visible() and page.error_web.get_visible()
    page.error_settings.emit("clicked")
    page.error_web.emit("clicked")
    assert opened == [("source:fake", TOKEN)] and pages == [ERROR_URL]
    fail_check(setting="", url="", code="network")
    win.browser.other._done("fake")
    assert not page.error_actions.get_visible()


@pytest.mark.feature(Feature.SOURCES_ITEM_WEB_PAGE, front="gtk")
def test_a_source_s_row_with_a_page_offers_open_web_page(make_window, source_checks, monkeypatch):
    from source_kit import ROW_URL, give_pages

    from kram.gtk.ui_port import GtkUi
    give_pages()
    pages = []
    monkeypatch.setattr(GtkUi, "open_web_link", lambda self, url: pages.append(url) or True)
    win = make_window()
    win.sidebar.model.select("status", "source:fake")
    spin(seconds=0.1)
    page = win.source_page
    one, platform = page.sorted.get_item(0), page.sorted.get_item(1)
    assert menu_items(page.row_menu(platform)) == [("Open Web Page", "source-row.web")]
    assert not page.web_action.get_enabled()
    page.row_menu(one)
    assert page.web_action.get_enabled()
    page.web_action.activate(None)
    assert pages == [ROW_URL]
