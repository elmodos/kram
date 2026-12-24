"""The Qt main window over a made-up catalog: what its toolbar, menus, list, details, search and files do. Each test
runs the window's own code (kram.qt); what the shared layer decides is tested without a toolkit elsewhere."""
import os
import time
from types import SimpleNamespace

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

pytest.importorskip("libdnf5")
pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QToolButton  # noqa: E402
from qt_kit import answer_questions, catch_menus, entries  # noqa: E402

from kram import instance  # noqa: E402
from kram.app import preferences  # noqa: E402
from kram.app.icons import MARK_BACKGROUND  # noqa: E402
from kram.backends import system_backend  # noqa: E402
from kram.core.filters import UPGRADES_SECURITY  # noqa: E402
from kram.core.marks import Action  # noqa: E402
from kram.core.model import (  # noqa: E402
    Advisory,
    CatalogSnapshot,
    ChangelogEntry,
    Origin,
    PkgDetails,
    PkgRow,
    Status,
    TransactionPreview,
    VersionInfo,
)
from kram.core.search import Mode  # noqa: E402
from kram.qt import main_window  # noqa: E402
from kram.qt.package_model import COL_NAME, COL_SIZE  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def inline_submit(fn, done, failed=None):
    """The dnf thread, run at once."""
    try:
        result = fn()
    except Exception as error:  # noqa: BLE001
        if failed is not None:
            failed(error)
        return
    done(result)


@pytest.fixture
def window(app, monkeypatch):
    monkeypatch.setattr(main_window.MainWindow, "reload", lambda self: None)
    win = main_window.MainWindow()
    monkeypatch.setattr(win.dnf, "submit", inline_submit)
    monkeypatch.setattr(win.catalog, "blocked_upgrades", lambda: {})
    yield win
    win.dnf.shutdown()


def row(name, status=Status.NOT_INSTALLED, size=1, advisories=()):
    installed = status is not Status.NOT_INSTALLED
    return PkgRow(name, "x86_64", f"{name} summary", "1.0-1" if installed else "",
                  "2.0-1" if status is Status.UPGRADABLE else "1.0-1", "fedora", size, Origin.FEDORA, status,
                  advisories=advisories)


ROWS = [row("bash", Status.INSTALLED, 30), row("fish", size=20), row("vim", Status.UPGRADABLE, 10),
        row("zsh", size=40)]


def load(window, rows=ROWS) -> list[PkgRow]:
    window.browser._on_loaded(CatalogSnapshot(rows, sum(r.status is not Status.NOT_INSTALLED for r in rows),
                                              sum(r.status is Status.UPGRADABLE for r in rows), 0.0,
                                              descriptions=[""] * len(rows)))
    return rows


def shown_names(window) -> list[str]:
    return [window.model.row_at(window.model.index(i, COL_NAME)).name for i in range(window.model.rowCount())]


def select(window, *names: str) -> None:
    from PySide6.QtCore import QItemSelectionModel
    model, sel = window.model, window.table.selectionModel()
    sel.clearSelection()
    for name in names:
        i = shown_names(window).index(name)
        sel.select(model.index(i, COL_NAME), QItemSelectionModel.SelectionFlag.Select
                   | QItemSelectionModel.SelectionFlag.Rows)
    sel.setCurrentIndex(model.index(shown_names(window).index(names[-1]), COL_NAME),
                        QItemSelectionModel.SelectionFlag.NoUpdate)
    window.browser.update_actions()


def marks(window) -> dict[str, Action]:
    return {key[0]: window.model.marks.get(key).action for key in window.model.marks.keys()}


# ---------------------------------------------------------------- marking

@pytest.mark.feature(Feature.MARK_INSTALL_REMOVE, front="qt")
@pytest.mark.feature(Feature.LIST_MULTI_SELECT, front="qt")
@pytest.mark.feature(Feature.MARK_UNMARK_ONE, front="qt")
@pytest.mark.feature(Feature.MARK_UNMARK_ALL, front="qt")
def test_the_package_actions_mark_every_selected_row_and_unmark_them(window):
    load(window)
    select(window, "fish", "zsh")  # Ctrl+click: several rows
    assert len(window.selected_rows()) == 2
    window.acts.mark[Action.INSTALL].trigger()
    assert marks(window) == {"fish": Action.INSTALL, "zsh": Action.INSTALL}
    select(window, "bash")
    window.acts.mark[Action.REMOVE].trigger()
    assert marks(window)["bash"] is Action.REMOVE
    select(window, "fish")
    window.acts.unmark.trigger()
    assert marks(window) == {"zsh": Action.INSTALL, "bash": Action.REMOVE}
    window.acts.unmark_all.trigger()
    assert marks(window) == {}


@pytest.mark.feature(Feature.LIST_ROW_TINT, front="qt")
def test_a_marked_row_is_tinted_in_the_colour_of_its_mark(window):
    load(window)
    select(window, "fish")
    window.acts.mark[Action.INSTALL].trigger()
    select(window, "bash")
    window.acts.mark[Action.REMOVE].trigger()

    def tint(name):
        colour = window.model.index(shown_names(window).index(name), COL_SIZE).data(Qt.ItemDataRole.BackgroundRole)
        return colour.getRgb()[:3] if colour is not None else None
    assert tint("fish") == tuple(MARK_BACKGROUND[Action.INSTALL][:3])
    assert tint("bash") == tuple(MARK_BACKGROUND[Action.REMOVE][:3])
    assert tint("zsh") is None


@pytest.mark.feature(Feature.LIST_DOUBLE_CLICK_MARK, front="qt")
def test_a_double_click_marks_the_likely_action_and_another_unmarks(window):
    load(window)
    fish = window.model.index(shown_names(window).index("fish"), COL_NAME)
    window.table.doubleClicked.emit(fish)
    assert marks(window) == {"fish": Action.INSTALL}
    window.table.doubleClicked.emit(fish)
    assert marks(window) == {}
    vim = window.model.index(shown_names(window).index("vim"), COL_NAME)
    window.table.doubleClicked.emit(vim)
    assert marks(window) == {"vim": Action.UPGRADE}


@pytest.mark.feature(Feature.MARK_UPGRADE_BY_ADVISORY, front="qt")
@pytest.mark.feature(Feature.MARK_UPGRADE_SPLIT_BUTTON, front="qt")
def test_the_split_button_s_menu_marks_the_upgrades_of_one_kind(window):
    security = Advisory("FEDORA-1", "security", "important", "Fix", 0)
    load(window, [row("kernel", Status.UPGRADABLE, advisories=(security,)), row("mesa", Status.UPGRADABLE)])
    button = window.toolbar.widgetForAction(window.acts.mark_upgrades)
    assert isinstance(button, QToolButton)
    assert button.popupMode() is QToolButton.ToolButtonPopupMode.MenuButtonPopup
    assert button.menu() is window.acts.mark_upgrades_menu and button.menu().isEnabled()
    labels = [a.text().replace("&", "") for a in button.menu().actions() if not a.isSeparator()]
    assert labels[0] == "Mark All Upgrades" and "Mark All Security Upgrades" in labels
    window.acts.mark_upgrades_of_kind[UPGRADES_SECURITY].trigger()
    assert marks(window) == {"kernel": Action.UPGRADE}
    button.click()  # the button itself: every upgrade
    assert marks(window) == {"kernel": Action.UPGRADE, "mesa": Action.UPGRADE}


@pytest.mark.feature(Feature.WINDOW_HEADER_BUTTONS, front="qt")
def test_the_toolbar_has_reload_mark_upgrades_apply_repositories_and_copr(window):
    texts = [a.text().replace("&", "").rstrip("…") for a in window.toolbar.actions() if not a.isSeparator() and a.text()]
    assert texts[:5] == ["Reload", "Mark All Upgrades", "Apply", "Repositories", "COPR"]
    load(window)
    assert window.acts.reload.isEnabled() and window.acts.mark_upgrades.isEnabled()
    assert not window.acts.apply.isEnabled()
    select(window, "fish")
    window.acts.mark[Action.INSTALL].trigger()
    assert window.acts.apply.isEnabled()


@pytest.mark.feature(Feature.SETTINGS_TOOLBAR_STYLE, front="qt")
def test_the_toolbar_style_is_chosen_and_saved(window):
    menu = window.createPopupMenu()  # the toolbar's right-click menu
    chosen = next(a for a in menu.actions() if a.data() == "icons")
    chosen.trigger()
    assert window.toolbar.toolButtonStyle() is Qt.ToolButtonStyle.ToolButtonIconOnly
    assert preferences.value(preferences.TOOLBAR_STYLE) == "icons" and window.toolbar.style_id() == "icons"
    preferences.set_value(preferences.TOOLBAR_STYLE, "beside")  # the settings window: the toolbar follows
    assert window.toolbar.toolButtonStyle() is Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert window.toolbar.style_id() == "beside"


# ---------------------------------------------------------------- menus

@pytest.mark.feature(Feature.LIST_CONTEXT_MENU, front="qt")
@pytest.mark.feature(Feature.MENU_PACKAGE, front="qt")
def test_a_right_click_on_a_row_opens_the_package_menu(window, monkeypatch):
    menus = catch_menus(monkeypatch, main_window)
    load(window)
    window.show()
    QApplication.processEvents()
    select(window, "fish")
    rect = window.table.visualRect(window.model.index(shown_names(window).index("fish"), COL_NAME))
    window._context_menu(rect.center())
    [menu] = menus
    found = entries(menu)
    assert {"Mark for Installation", "Unmark", "Copy Name"} <= set(found)
    assert found["Mark for Installation"].isEnabled() and not found["Mark for Removal"].isEnabled()
    found["Mark for Installation"].trigger()
    assert marks(window) == {"fish": Action.INSTALL}
    window._context_menu(QPoint(5, window.table.viewport().height() - 2))  # under the last row: no menu
    assert len(menus) == 1
    window.hide()


@pytest.mark.feature(Feature.MENU_SIDEBAR, front="qt")
@pytest.mark.feature(Feature.SIDEBAR_CUSTOM_FILTER_MENU, front="qt")
def test_the_sidebar_menu_has_the_entry_s_actions(window, monkeypatch):
    from kram.core.custom_filters import Condition, CustomFilter, Field, Op
    menus = catch_menus(monkeypatch, main_window)
    load(window, [row("bash", Status.UNNEEDED), *ROWS[1:]])
    window.browser.sidebar.custom = [CustomFilter("Shells", [Condition(Field.NAME, Op.CONTAINS, "sh")])]
    window.sidebar.set_view("custom")
    entry = next(e for e in window.browser.sidebar.entries if e.id == "custom:Shells")
    window.sidebar.contextMenuRequested.emit(QPoint(0, 0), entry)
    custom = entries(menus[-1])
    # only what makes sense for a custom filter
    assert list(custom) == ["Edit Filter…", "Delete Filter", "New Filter from Current View…", "Custom Filters…"]
    window.sidebar.set_view("status")
    unneeded = next(e for e in window.browser.sidebar.entries if e.id == "status:unneeded")
    window.sidebar.contextMenuRequested.emit(QPoint(0, 0), unneeded)
    assert any(t.startswith("Mark Unneeded") for t in entries(menus[-1]))


@pytest.mark.feature(Feature.MENU_DOWNGRADE_SUBMENU, front="qt")
def test_the_downgrade_submenu_is_filled_with_the_older_versions_when_it_opens(window):
    load(window)
    select(window, "bash")
    bash = ROWS[0]
    window.details_loader._row = bash
    window.details_loader._details = details(bash, versions=[VersionInfo("1.0-1", "fedora", installed=True),
                                                              VersionInfo("0.9-1", "fedora"),
                                                              VersionInfo("0.8-1", "updates-archive")])
    window.acts.downgrade_menu.aboutToShow.emit()
    found = entries(window.acts.downgrade_menu)
    assert [t.split()[0] for t in found] == ["0.9-1", "0.8-1"]
    next(iter(found.values())).trigger()
    assert marks(window) == {"bash": Action.DOWNGRADE}
    assert window.model.marks.get(bash.key).evr == "0.9-1"


@pytest.mark.feature(Feature.MENU_ICONS, front="qt")
def test_every_menu_entry_has_its_icon(app, tmp_path):
    """The actions take their icons from the icon theme (a made-up one here: the test image has none) or paint
    them (kram.qt.icons)."""
    from PySide6.QtGui import QIcon, QImage
    from PySide6.QtWidgets import QWidget

    from kram.app.actions import action_defs, downgrade_submenu
    from kram.qt.actions import WindowActions, qicon
    defs = action_defs()
    named = {d.icon for d in defs if isinstance(d.icon, str)} | {downgrade_submenu().icon}
    folder = tmp_path / "test-theme" / "16x16" / "actions"
    folder.mkdir(parents=True)
    (tmp_path / "test-theme" / "index.theme").write_text(
        "[Icon Theme]\nName=test\nDirectories=16x16/actions\n\n[16x16/actions]\nSize=16\nType=Fixed\n")
    image = QImage(16, 16, QImage.Format.Format_ARGB32)
    image.fill(0xff336699)
    for name in named:
        image.save(str(folder / f"{name}.png"))
    paths, theme = QIcon.themeSearchPaths(), QIcon.themeName()
    QIcon.setThemeSearchPaths([str(tmp_path)])
    QIcon.setThemeName("test-theme")
    try:
        acts = WindowActions(QWidget())
        missing = [d.id for d in defs if d.icon is not None and acts.by_id[d.id].icon().isNull()]
        assert missing == []
        assert not acts.downgrade_menu.icon().isNull()
    finally:
        QIcon.setThemeSearchPaths(paths)
        QIcon.setThemeName(theme)
    painted = qicon(("status", Status.INSTALLED))  # a painted icon of kram.app.icons, drawn by kram.qt.icons
    assert not painted.isNull() and not painted.pixmap(16, 16).isNull()


# ---------------------------------------------------------------- version locks and markings

@pytest.mark.feature(Feature.LIST_VERSION_LOCK, front="qt")
def test_lock_and_unlock_run_dnf_versionlock_from_the_package_menu(window, monkeypatch):
    requests = []
    monkeypatch.setattr(window, "run_helper", lambda request, title, done, **_kw: requests.append(request) or done(None))
    load(window)
    select(window, "bash")
    assert window.acts.lock.isEnabled() and not window.acts.unlock.isEnabled()
    window.acts.lock.trigger()
    assert requests and requests[-1]["op"] == "versionlock" and requests[-1]["names"] == ["bash"]


@pytest.mark.feature(Feature.MARKINGS_FILE, front="qt")
def test_markings_are_saved_to_a_file_and_read_back(window, monkeypatch, tmp_path):
    path = str(tmp_path / "marks.txt")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (path, ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (path, ""))
    load(window)
    select(window, "fish", "zsh")
    window.acts.mark[Action.INSTALL].trigger()
    window.acts.save_marks.trigger()
    assert "fish" in open(path).read() and "2 markings saved" in window.statusBar().currentMessage()
    window.acts.unmark_all.trigger()
    answer_questions(monkeypatch, *["Yes"] * 3)  # whatever it asks before reading: go on
    window.acts.read_marks.trigger()
    assert marks(window) == {"fish": Action.INSTALL, "zsh": Action.INSTALL}


# ---------------------------------------------------------------- the window

@pytest.mark.feature(Feature.WINDOW_CLOSE_PENDING, front="qt")
def test_closing_with_marks_asks_first(window, monkeypatch):
    asked = answer_questions(monkeypatch, "No", "Yes")
    monkeypatch.setattr(window.browser, "shutdown", lambda: None)
    load(window)
    window.show()
    select(window, "fish")
    window.acts.mark[Action.INSTALL].trigger()
    assert not window.close() and window.isVisible()
    assert "1" in asked[0][0]
    assert window.close() and not window.isVisible()
    assert len(asked) == 2


@pytest.mark.feature(Feature.WINDOW_PANES_SAVED, front="qt")
@pytest.mark.feature(Feature.DETAILS_REMEMBER_TAB, front="qt")
def test_the_panes_columns_and_tab_are_saved_and_restored(app, monkeypatch):
    monkeypatch.setattr(main_window.MainWindow, "reload", lambda self: None)
    first = main_window.MainWindow()
    first.resize(1300, 900)
    first.show()
    QApplication.processEvents()
    first.hsplit.setSizes([200, 1100])
    first.table.setColumnWidth(COL_SIZE, 123)
    first.details.setCurrentWidget(first.details.changelog)  # the user's choice
    first._save_settings()
    first.hide()
    first.dnf.shutdown()
    second = main_window.MainWindow()
    second.resize(1300, 900)
    second.show()
    QApplication.processEvents()
    try:
        assert second.hsplit.sizes()[0] == first.hsplit.sizes()[0]
        assert second.table.columnWidth(COL_SIZE) == 123
        assert second.details.current_name() == "changelog"
        assert second.details.currentWidget() is second.details.changelog
    finally:
        second.hide()
        second.dnf.shutdown()


@pytest.mark.feature(Feature.WINDOW_STATUS_BAR, front="qt")
def test_the_status_bar_says_what_is_listed_and_marked(window):
    load(window)
    text = window.status.text()
    assert "4" in text  # the packages listed
    select(window, "fish", "zsh")
    window.acts.mark[Action.INSTALL].trigger()
    assert window.status.text() != text and "2" in window.status.text()
    assert window.status._age.text().strip()  # the age of the metadata, on the right


@pytest.mark.feature(Feature.LIST_SORT, front="qt")
def test_a_header_click_sorts_and_another_reverses(window):
    load(window)
    header = window.table.horizontalHeader()
    header.setSortIndicator(COL_SIZE, Qt.SortOrder.AscendingOrder)
    assert shown_names(window) == ["vim", "fish", "bash", "zsh"]
    header.setSortIndicator(COL_SIZE, Qt.SortOrder.DescendingOrder)
    assert shown_names(window) == ["zsh", "bash", "fish", "vim"]
    header.setSortIndicator(COL_NAME, Qt.SortOrder.AscendingOrder)
    assert shown_names(window) == ["bash", "fish", "vim", "zsh"]
    assert window.browser.user_sort == (COL_NAME, False)


@pytest.mark.feature(Feature.INSTANCE_TRAY, front="qt")
def test_the_tray_s_request_opens_the_window_on_the_upgradable_filter(window):
    load(window)
    window.activate_from_outside(instance.UPGRADABLE)
    assert window.browser.sidebar.current_entry_id == "status:upgradable"
    assert window.isVisible() and shown_names(window) == ["vim"]
    window.hide()


@pytest.mark.feature(Feature.DIALOG_APPLY_CANNOT_APPLY, front="qt")
def test_changes_that_cannot_be_applied_offer_what_is_possible_and_the_locked_packages(window, monkeypatch):
    asked = answer_questions(monkeypatch, "Show Locked Packages")
    load(window)
    preview = TransactionPreview([], ["package bash-2.0-1 is filtered out by versionlock"], 0, 0, versionlock=True)
    window.browser._cannot_apply(preview, {"op": "transaction"}, True, True)
    text, buttons = asked[0]
    assert "cannot be carried out" in text and "filtered out by versionlock" in text
    assert {"Undo What Is Possible…", "Show Locked Packages", "OK"} <= set(buttons)
    assert window.browser.sidebar.current_entry_id == "status:locked"


# ---------------------------------------------------------------- the search

@pytest.mark.feature(Feature.SEARCH_BAR, front="qt")
@pytest.mark.feature(Feature.SEARCH_FILTER_WHILE_TYPING, front="qt")
def test_typing_in_the_search_field_filters_the_list_and_the_field_says_so(window):
    load(window)
    edit = window.search.edit
    window.acts.find.trigger()
    assert edit.placeholderText() == "Search (Ctrl+F)"
    tip = window.search._icon.toolTip()
    assert tip == ""
    edit.setText("sh")
    deadline = time.monotonic() + 3
    while window.model.rowCount() == 4 and time.monotonic() < deadline:  # once the typing pauses
        QApplication.processEvents()
    assert sorted(shown_names(window)) == ["bash", "fish", "zsh"]
    assert window.search._icon.toolTip() == "The list is filtered by the search text"
    edit.clear()
    deadline = time.monotonic() + 3
    while window.model.rowCount() != 4 and time.monotonic() < deadline:
        QApplication.processEvents()
    assert window.model.rowCount() == 4 and window.search._icon.toolTip() == ""


@pytest.mark.feature(Feature.SEARCH_MODES, front="qt")
def test_the_mode_box_lists_the_modes_and_sets_the_search_s(window):
    box = window.search.mode_box
    assert [box.itemText(i) for i in range(box.count())] == [
        "Name", "Name + summary", "Description", "Provides", "File"][:box.count()]
    box.setCurrentIndex(int(Mode.DESCRIPTION))
    assert window.search.mode() is Mode.DESCRIPTION


@pytest.mark.feature(Feature.DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW, front="qt")
@pytest.mark.feature(Feature.SIDEBAR_CUSTOM_FILTER_EDIT, front="qt")
def test_a_custom_filter_is_made_from_the_view_and_opened_by_a_double_click(window, monkeypatch):
    from kram.qt import filters_dialog
    opened = []

    def exec_(dialog):
        opened.append([dialog.list.item(i).text() for i in range(dialog.list.count())])
        dialog.name.setText(dialog.name.text())
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(filters_dialog.FiltersDialog, "exec", exec_)
    load(window)
    window.browser.sidebar.select("status", "status:upgradable")
    window.acts.new_filter.trigger()  # Settings → New Filter from View
    assert opened == [["Upgradable"]]
    window.sidebar.set_view("custom")
    entry = next(e for e in window.browser.sidebar.entries if e.id == "custom:Upgradable")
    window.sidebar.entryActivated.emit(entry)
    assert opened[-1] == ["Upgradable"] and len(opened) == 2


# ---------------------------------------------------------------- package files

def rpm_mime(path: str) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    return mime


@pytest.mark.feature(Feature.INSTALL_FILE_DROP, front="qt")
def test_an_rpm_dropped_on_the_window_opens_the_installer(window, monkeypatch, tmp_path):
    rpm = tmp_path / "tool-1.0-1.x86_64.rpm"
    rpm.write_bytes(b"rpm")
    opened = []
    monkeypatch.setattr(window, "open_package_file", opened.append)
    load(window)
    mime = rpm_mime(str(rpm))  # kept: the event does not own it
    window.dropEvent(QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier))
    deadline = time.monotonic() + 2
    while not opened and time.monotonic() < deadline:  # after the drop returns
        QApplication.processEvents()
    assert opened == [str(rpm)]
    other = rpm_mime(str(tmp_path / "notes.txt"))
    window.dropEvent(QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, other, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier))
    QApplication.processEvents()
    assert opened == [str(rpm)]


@pytest.mark.feature(Feature.INSTALL_FILE_OPEN_MENU, front="qt")
def test_open_package_file_asks_for_a_file_and_opens_the_installer(window, monkeypatch, tmp_path):
    rpm = str(tmp_path / "tool-1.0-1.x86_64.rpm")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (rpm, ""))
    shown = []

    class Installer:
        changed_system = False

        def __init__(self, path, *args, **kwargs):
            shown.append(path)

        def exec(self):
            return 0

        def deleteLater(self):
            pass
    monkeypatch.setattr(main_window, "InstallDialog", Installer)
    load(window)
    assert window.acts.open_file.isEnabled()
    window.acts.open_file.trigger()
    assert shown == [rpm]


@pytest.mark.feature(Feature.INSTALL_FILE_ARGUMENT, front="qt")
def test_kram_file_rpm_runs_the_installer_alone(app, monkeypatch, tmp_path):
    from kram.core import worker
    from kram.ipc import client
    from kram.qt import __main__ as entry
    from kram.qt import install_dialog
    rpm = str(tmp_path / "my tool.rpm")
    seen = []

    class Installer:
        def __init__(self, path, catalog_, dnf, helper, load_catalog=False):
            seen.append((path, load_catalog))

        def exec(self):
            seen.append("shown")
    stopped = []
    monkeypatch.setattr(install_dialog, "InstallDialog", Installer)
    monkeypatch.setattr(system_backend(), "new_catalog", lambda: object())
    monkeypatch.setattr(worker, "DnfWorker", lambda post: SimpleNamespace(shutdown=lambda: stopped.append("dnf")))
    monkeypatch.setattr(client, "HelperClient", lambda post: SimpleNamespace(stop=lambda: stopped.append("helper")))
    monkeypatch.setattr(main_window, "MainWindow", lambda *a: pytest.fail("the main window was made"))
    assert entry.install_file(QUrl.fromLocalFile(rpm).toString()) == 0
    assert seen == [(rpm, True), "shown"] and stopped == ["helper", "dnf"]


# ---------------------------------------------------------------- the details

def details(r: PkgRow, versions=None, files=()) -> PkgDetails:
    return PkgDetails(
        nevra=f"{r.name}-1.0-1.x86_64", summary=r.summary, description=f"Description of {r.name}.\n\nMore.",
        url=f"https://example.org/{r.name}", license="MIT", vendor="Fedora Project", packager="Fedora",
        source_rpm=f"{r.name}-1.0-1.src.rpm", build_time=1780000000, install_time=1780100000, repo_id="fedora",
        from_repo_id="fedora", install_size=1000, download_size=500, user_installed=True,
        requires=["libc.so.6()(64bit)", "fish"], recommends=[], suggests=[], provides=[f"{r.name} = 1.0-1"],
        conflicts=[], obsoletes=[], required_by=[("zsh", "x86_64")], files=list(files), files_complete=True,
        changelog=[ChangelogEntry(1780000000, "Jane Doe <jane@example.org> - 1.0-1", "- First build")],
        versions=versions or [VersionInfo("1.0-1", "fedora", installed=True),
                              VersionInfo("2.0-1", "updates", candidate=True)])


@pytest.mark.feature(Feature.DETAILS_DESCRIPTION, front="qt")
@pytest.mark.feature(Feature.DETAILS_CHANGELOG, front="qt")
@pytest.mark.feature(Feature.DETAILS_VERSIONS, front="qt")
def test_the_tabs_show_the_description_the_versions_and_the_changelog(window):
    tabs = window.details
    tabs.show_package(ROWS[0], details(ROWS[0]))
    assert "Description of bash.\nMore." in tabs.desc.toPlainText()
    changelog = tabs.changelog.toPlainText()
    assert "Jane Doe" in changelog and "First build" in changelog
    versions = [[tabs.versions.topLevelItem(i).text(c) for c in range(2)]
                for i in range(tabs.versions.topLevelItemCount())]
    assert versions == [["1.0-1", "fedora"], ["2.0-1", "updates"]]
    assert any(tabs.versions.topLevelItem(i).font(0).bold() for i in range(2))  # the installed or candidate one


@pytest.mark.feature(Feature.DETAILS_LINKS, front="qt")
@pytest.mark.feature(Feature.SYSTEM_WEB_LINKS, front="qt")
def test_links_in_the_tabs_go_to_packages_dependencies_and_web_pages(window, monkeypatch):
    from kram.qt import details as details_module
    followed, opened = [], []
    window.details.linkActivated.connect(lambda kind, value: followed.append((kind, value)))
    monkeypatch.setattr(details_module, "open_web_link", lambda url: opened.append(url.toString()))
    window.details.deps.anchorClicked.emit(QUrl("pkg:zsh.x86_64"))
    window.details.deps.anchorClicked.emit(QUrl("dep:libc.so.6%28%29%2864bit%29"))
    window.details.general.anchorClicked.emit(QUrl("https://example.org/bash"))
    window.details.general.anchorClicked.emit(QUrl("file:///etc/passwd"))
    assert followed == [("pkg", "zsh.x86_64"), ("dep", "libc.so.6()(64bit)")]
    assert opened == ["https://example.org/bash"]


@pytest.mark.feature(Feature.DETAILS_FILES_SHOW_IN_FM, front="qt")
def test_the_files_menu_shows_an_installed_file_in_the_file_manager(window, monkeypatch):
    from kram.qt import file_list
    menus = catch_menus(monkeypatch, file_list)
    asked = []
    monkeypatch.setattr(file_list, "show_in_file_manager", asked.append)
    files = window.details.files
    files.tree_mode = False
    files.set_files(["/usr/bin/bash", "/usr/share/doc/bash/README"], True)  # complete: an installed package
    window.details.setCurrentWidget(files)
    window.show()
    QApplication.processEvents()
    first = files.view.model().index(0, 0)
    files._context_menu(files.view.visualRect(first).center())
    found = entries(menus[-1])
    assert found["Show in File Manager"].isEnabled()
    found["Show in File Manager"].trigger()
    assert asked == ["/usr/bin/bash"]
    window.hide()


# ---------------------------------------------------------------- the progress dialog

def progress_dialog(request=None):
    from kram.core.mainloop import Signal
    from kram.qt.progress_dialog import ProgressDialog
    answered = []
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _request: True,
                             answer=lambda qid, yes: answered.append((qid, yes)))
    dlg = ProgressDialog(client, request or {"op": "transaction"}, "Applying")
    dlg.progress.start()
    return dlg, client, answered


@pytest.mark.feature(Feature.DIALOG_PROGRESS_CLOSE_LOCK, front="qt")
@pytest.mark.feature(Feature.DIALOG_PROGRESS_AUTO_CLOSE, front="qt")
def test_the_progress_cannot_be_closed_while_it_runs_and_closes_itself_if_asked(app):
    from kram.core.settings import store as settings
    dlg, client, _answered = progress_dialog()
    dlg.show()
    assert not dlg.close_button.isEnabled()
    dlg.reject()  # Esc, the window's close button
    assert dlg.isVisible()
    dlg.auto_close.setChecked(True)
    client.event.emit({"event": "done", "ok": True})
    assert not dlg.isVisible() and dlg.ok
    assert settings.get("progress/auto_close", False) is True  # the next one starts with it
    again, client, _answered = progress_dialog()
    assert again.auto_close.isChecked()
    again.show()
    client.event.emit({"event": "done", "ok": False, "stage": "exception", "error": "boom"})
    assert again.isVisible() and again.close_button.isEnabled()  # a failure stays for the user to read
    again.reject()
    assert not again.isVisible()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_REPO_WARNING, front="qt")
def test_skipped_repositories_are_a_warning_that_stays_on_screen(app):
    from kram.qt.progress_dialog import WARNING_COLOR
    dlg, client, _answered = progress_dialog({"op": "refresh"})
    dlg.show()
    dlg.auto_close.setChecked(True)
    client.event.emit({"event": "done", "ok": True,
                       "failed_repos": [{"id": "fedora", "name": "Fedora 44", "error": "Usable URL not found"}]})
    assert WARNING_COLOR in dlg.stage.text() and "Could not refresh 1 repository: Fedora 44" in dlg.stage.text()
    assert dlg.isVisible() and dlg.close_button.isEnabled() and dlg.log.isVisibleTo(dlg)
    dlg.reject()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_SCRIPTLET_STEPS, front="qt")
def test_the_installation_bar_counts_scriptlets_and_is_full_only_at_the_end(app):
    dlg, client, _answered = progress_dialog()
    for ev in [{"event": "resolved", "items": [{"action": "Install", "nevra": "a-1-1.noarch"}]},
               {"event": "rpm", "step": "prepare", "scripts": 2},
               {"event": "rpm", "step": "install", "nevra": "a-1-1.noarch", "done": 0},
               {"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%post", "code": 0},
               {"event": "rpm", "step": "script_done", "nevra": "a-0:1-1.noarch", "script": "%posttrans", "code": 0}]:
        client.event.emit(ev)
    assert dlg.bar_label.text() == "Installation: package 1 of 1, scriptlet 2 of 2"
    assert (dlg.bar.value(), dlg.bar.maximum()) == (666, 1000)  # triggers may still follow
    client.event.emit({"event": "done", "ok": True})
    assert dlg.bar.value() == dlg.bar.maximum() == 1000


@pytest.mark.feature(Feature.DIALOG_PROGRESS_PRELOAD, front="qt")
def test_the_progress_says_the_run_is_over_while_it_is_still_open(app):
    from kram.core.mainloop import Signal
    from kram.qt.progress_dialog import ProgressDialog
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _request: True)
    ended = []
    dlg = ProgressDialog(client, {"op": "transaction"}, "Applying", ended=lambda ok: ended.append((ok, dlg.isVisible())))
    dlg.auto_close.setChecked(False)
    dlg.progress.start()
    dlg.show()
    client.event.emit({"event": "done", "ok": True})
    assert ended == [(True, True)] and dlg.isVisible()  # the catalog loads while the outcome is on screen
    dlg.reject()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_SCRIPTLETS, front="qt")
def test_the_progress_log_shows_each_scriptlet_with_its_output(app):
    dlg, client, _answered = progress_dialog()
    for ev in [{"event": "rpm", "step": "script", "nevra": "foo-0:1.2-1.noarch", "script": "%post"},
               {"event": "rpm", "step": "script_done", "nevra": "foo-0:1.2-1.noarch", "script": "%post", "code": 1,
                "output": "updating the cache\n"}]:
        client.event.emit(ev)
    lines = dlg.log.toPlainText().splitlines()
    assert lines[-3].endswith("\tRunning scriptlet %post of foo-0:1.2-1.noarch")
    assert lines[-2] == "\t\tupdating the cache"
    assert lines[-1].endswith("\tWARNING: Scriptlet %post of foo-0:1.2-1.noarch failed; rpm went on with the transaction")
    dlg.progress.stop()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LIVE_ROWS, front="qt")
@pytest.mark.feature(Feature.DIALOG_PROGRESS_LOG_WRAP, front="qt")
@pytest.mark.feature(Feature.DIALOG_PROGRESS_DOWNLOAD_RATE, front="qt")
def test_the_progress_log_updates_a_download_s_row_and_wraps_long_lines(app):
    from PySide6.QtGui import QTextCursor
    dlg, client, _answered = progress_dialog()
    now = [10.0]
    dlg.progress._clock = lambda: now[0]
    dlg.show()
    for ev in [{"event": "log", "text": "word " * 60},
               {"event": "download", "id": 1, "name": "mc-4.8", "total": 2000 * 1024, "done": 0},
               {"event": "download", "id": 2, "name": "gd-2.3", "total": 1000, "done": 0},
               {"event": "download", "id": 1, "total": 2000 * 1024, "done": 1200 * 1024},
               {"event": "download", "id": 2, "total": 1000, "done": 100},
               {"event": "download", "id": 2, "end": True, "ok": True, "msg": ""}]:
        client.event.emit(ev)
    log = dlg.log
    lines = [line.split("\t")[1:] for line in log.toPlainText().splitlines()]
    assert lines[1] == ["✓", "gd-2.3"] and lines[2][1] == "mc-4.8" and log._spin.isActive()
    app.processEvents()
    layout = log.document().firstBlock().layout()  # the long line goes on under its own text
    assert layout.lineCount() > 1 and layout.lineAt(1).x() - layout.lineAt(0).x() == pytest.approx(log._text_x)
    assert log.horizontalScrollBar().maximum() == 0
    before = log.grab().toImage()
    now[0] += 2
    client.event.emit({"event": "download", "id": 1, "total": 2000 * 1024, "done": 1500 * 1024})
    assert len(log.toPlainText().splitlines()) == 3 and log.rows[2].percent == 75
    assert log.grab().toImage() != before  # the bar is painted beside the text
    assert dlg.bar_label.text().endswith("750.5 kB/s, 1 s left")
    log.moveCursor(QTextCursor.MoveOperation.Start)
    log.selectAll()
    copied = log.createMimeDataFromSelection().text().splitlines()
    assert copied[1].endswith(" ✓ gd-2.3") and "\t" not in copied[1]
    log._turn()  # the mark turns, the text stays
    assert log.toPlainText().endswith("\tmc-4.8")
    client.event.emit({"event": "done", "ok": False, "stage": "cancelled"})
    log._turn()
    assert not log._spin.isActive()  # nothing turns once it is over
    dlg.progress.stop()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_LOG_COLLAPSE, front="qt")
def test_the_progress_log_collapses_is_remembered_and_expands_for_an_error(app):
    from kram.app.progress import LOG_SHOWN_KEY
    from kram.core.settings import store as settings
    dlg, client, _answered = progress_dialog()
    assert dlg.details.isChecked() and dlg.log.isVisibleTo(dlg) and dlg.height() == 460  # expanded at first
    dlg.details.click()
    assert not dlg.log.isVisibleTo(dlg) and dlg.height() < 300 and settings.get(LOG_SHOWN_KEY, True) is False
    dlg.details.click()
    assert dlg.log.isVisibleTo(dlg) and dlg.height() == 460 and settings.get(LOG_SHOWN_KEY, False) is True
    dlg.details.click()
    dlg.progress.stop()
    again, client, _answered = progress_dialog()
    assert not again.details.isChecked() and not again.log.isVisibleTo(again)  # remembered
    client.event.emit({"event": "done", "ok": False, "stage": "exception", "error": "boom"})
    assert again.details.isChecked() and again.log.isVisibleTo(again)  # the error is not hidden
    assert settings.get(LOG_SHOWN_KEY, True) is False  # and the user's choice stays
    again.progress.stop()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_KEY_QUESTION, front="qt")
def test_the_progress_dialog_asks_about_a_repository_s_key(app, monkeypatch):
    asked = answer_questions(monkeypatch, "Yes", "No")
    dlg, client, answered = progress_dialog()
    question = {"event": "question", "kind": "gpg_key", "key_id": "ABCD", "user_ids": ["Fedora"],
                "fingerprint": "F1", "url": "file:///key"}
    client.event.emit({**question, "id": 4})
    client.event.emit({**question, "id": 5})
    assert answered == [(4, True), (5, False)]
    assert "Fingerprint: F1" in asked[0][0] and set(asked[0][1]) == {"Yes", "No"}
    assert "Key ABCD: importing" in dlg.log.toPlainText()


# ---------------------------------------------------------------- custom filters

@pytest.mark.feature(Feature.DIALOG_CUSTOM_FILTERS_MATCH, front="qt")
def test_a_filter_matches_all_or_any_of_its_conditions(app):
    from kram.core.custom_filters import Condition, CustomFilter, Field, Op
    from kram.qt.filters_dialog import FiltersDialog
    shells = CustomFilter("Shells", [Condition(Field.NAME, Op.CONTAINS, "sh"), Condition(Field.NAME, Op.CONTAINS, "z")])
    snap = CatalogSnapshot(ROWS, 2, 1, 0.0, descriptions=[""] * len(ROWS))
    dlg = FiltersDialog([shells], snap)
    assert dlg.match.currentText() == "all conditions"
    dlg.edit.update_count()
    assert dlg.count.text() == "1 package matches"  # zsh
    dlg.match.setCurrentIndex(1)
    dlg.edit.update_count()
    assert dlg.count.text() == "3 packages match"  # bash, fish, zsh
    assert dlg.filters()[0].match_all is False
    dlg.deleteLater()


# ---------------------------------------------------------------- the keyboard

@pytest.mark.feature(Feature.WINDOW_KEYBOARD_ONLY, front="qt")
def test_tab_leaves_the_package_table_for_the_next_widget(app):
    """The table's Tab would walk its cells; Tab must move to the widget after it (and Shift+Tab back), as in GTK."""
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    from kram.app.package_list import PackageList
    from kram.qt.package_model import PackageTableModel
    from kram.qt.package_view import PackageView
    packages = PackageList()
    packages.set_rows(ROWS, "x86_64")
    host = QWidget()
    before, after = QPushButton("before"), QPushButton("after")
    view = PackageView()
    view.setModel(PackageTableModel(host, packages))
    column = QVBoxLayout(host)
    for w in (before, view, after):
        column.addWidget(w)
    host.show()
    QApplication.setActiveWindow(host)
    view.setFocus()
    view.setCurrentIndex(view.model().index(0, 0))
    QApplication.processEvents()
    assert QApplication.focusWidget() is view

    def press(modifiers):
        key = Qt.Key.Key_Backtab if modifiers else Qt.Key.Key_Tab
        QApplication.sendEvent(QApplication.focusWidget(), QKeyEvent(QEvent.Type.KeyPress, key, modifiers))
        QApplication.processEvents()
    press(Qt.KeyboardModifier.NoModifier)
    assert QApplication.focusWidget() is after
    assert view.currentIndex().row() == 0  # the cursor did not move on to another cell
    press(Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is view
    press(Qt.KeyboardModifier.ShiftModifier)
    assert QApplication.focusWidget() is before
    host.close()


# ---------------------------------------------------------------- the settings window (Settings → Preferences…)

def settings_dialog(window):
    from kram.qt.settings_dialog import SettingsDialog
    return SettingsDialog(window)


def nav_titles(dlg) -> list[str]:
    nav = dlg.nav
    out = []
    for i in range(nav.topLevelItemCount()):
        item = nav.topLevelItem(i)
        out.append(item.text(0))
        out += ["  " + item.child(j).text(0) for j in range(item.childCount())]
    return out


def page_widgets(dlg, page, kind):
    return dlg.pages[page].findChildren(kind)


@pytest.mark.feature(Feature.SETTINGS_WINDOW, front="qt")
def test_preferences_opens_the_settings_window_with_its_pages(window, monkeypatch):
    from kram.qt import settings_dialog
    opened = []
    monkeypatch.setattr(settings_dialog.SettingsDialog, "exec", lambda self: opened.append(self) or 0)
    assert window.acts.preferences.shortcut().toString() == "Ctrl+,"
    window.acts.preferences.trigger()
    [dlg] = opened
    assert nav_titles(dlg) == ["General", "Appearance", "Update Checks", "Update Sources",
                               "  System packages (dnf)", "Settings File"]
    assert [b.text() for b in dlg.findChildren(QToolButton)] == [] and dlg.windowTitle() == "Preferences"
    dlg.show_page(preferences.APPEARANCE)
    assert dlg.stack.currentWidget() is dlg.pages[preferences.APPEARANCE]


@pytest.mark.feature(Feature.SETTINGS_REGISTRY, front="qt")
@pytest.mark.feature(Feature.SETTINGS_PAGE_GENERAL, front="qt")
def test_the_general_page_is_the_registry_and_applies_at_once(window):
    from PySide6.QtWidgets import QCheckBox
    dlg = settings_dialog(window)
    boxes = {b.text(): b for b in page_widgets(dlg, preferences.GENERAL, QCheckBox)}
    shown = {p.label for p in preferences.prefs_for("qt", preferences.GENERAL) if p.visible()}
    assert set(boxes) == shown and "Ask before quitting with changes not applied" not in boxes  # the terminal's
    boxes["Clicking the status icon marks the likely action"].setChecked(True)
    assert preferences.value(preferences.STATUS_CLICK) is True
    preferences.set_value(preferences.PROGRESS_AUTO_CLOSE, True)  # the progress window's own checkbox
    assert boxes["Close the progress window when finished successfully"].isChecked()


@pytest.mark.feature(Feature.SETTINGS_PAGE_APPEARANCE, front="qt")
def test_the_appearance_page_restyles_the_toolbar(window):
    from PySide6.QtWidgets import QComboBox
    dlg = settings_dialog(window)
    combo = dlg.pages[preferences.APPEARANCE].findChild(QComboBox, preferences.TOOLBAR_STYLE)
    combo.setCurrentIndex(combo.findData("icons"))
    assert window.toolbar.toolButtonStyle() is Qt.ToolButtonStyle.ToolButtonIconOnly
    next(a for a in window.createPopupMenu().actions() if a.data() == "under").trigger()
    assert combo.currentData() == "under"


@pytest.mark.feature(Feature.SETTINGS_FILES_VIEW, front="qt")
def test_the_files_view_follows_the_setting_both_ways(window):
    from PySide6.QtWidgets import QRadioButton
    dlg = settings_dialog(window)
    radios = {b.text(): b for b in page_widgets(dlg, preferences.APPEARANCE, QRadioButton)}
    files = window.details.files
    assert files.tree_mode and radios["Folder tree"].isChecked()
    radios["List of paths"].setChecked(True)
    assert not files.tree_mode and preferences.value(preferences.FILES_VIEW) == "list"
    files.tree_button.click()  # the switch in the tab itself
    assert radios["Folder tree"].isChecked() and preferences.value(preferences.FILES_VIEW) == "tree"


@pytest.mark.feature(Feature.SETTINGS_COLUMNS, front="qt")
def test_the_columns_editor_and_the_list_follow_each_other(window):
    from kram.app.columns import COL_DOWNLOAD, COL_INSTALLED, COL_REASON
    from kram.qt.settings_dialog import ColumnsEditor
    dlg = settings_dialog(window)
    [editor] = page_widgets(dlg, preferences.APPEARANCE, ColumnsEditor)
    header = window.table.header()
    assert editor.order()[:2] == [COL_INSTALLED, COL_REASON] and editor.hidden() == {COL_DOWNLOAD}
    editor.list.item(1).setCheckState(Qt.CheckState.Unchecked)  # Reason
    assert header.isSectionHidden(COL_REASON)
    editor.list.setCurrentRow(0)
    editor.down.click()  # Installed version after Reason
    assert header.visualIndex(COL_INSTALLED) > header.visualIndex(COL_REASON)
    assert editor.order()[:2] == [COL_REASON, COL_INSTALLED] and editor.list.currentRow() == 1
    window.table._show_column(COL_DOWNLOAD, True)  # the header's own menu
    assert COL_DOWNLOAD not in editor.hidden()
    header.moveSection(header.visualIndex(COL_INSTALLED), header.visualIndex(COL_REASON))  # dragged back
    assert editor.order()[:2] == [COL_INSTALLED, COL_REASON]


@pytest.mark.feature(Feature.SETTINGS_PAGE_UPDATE_SOURCES, front="qt")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="qt")
def test_the_update_sources_list_the_system_packages_built_in(window):
    from PySide6.QtWidgets import QCheckBox
    dlg = settings_dialog(window)
    [item] = [dlg.source_list.topLevelItem(i) for i in range(dlg.source_list.topLevelItemCount())]
    assert item.text(0) == "System packages (dnf)\nBuilt in · always on"
    dlg.source_list.itemActivated.emit(item, 0)
    assert dlg.current_page() == "source:dnf"
    boxes = page_widgets(dlg, "source:dnf", QCheckBox)
    assert [(b.text(), b.isChecked(), b.isEnabled()) for b in boxes] == [
        ("Check for updates", True, False), ("Count its updates in the tray icon", True, False)]


@pytest.mark.feature(Feature.SOURCES_SETTINGS_STATE, front="qt")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="qt")
def test_an_installed_source_is_turned_on_and_its_form_is_its_manifest(window, sources_dir):
    import tomllib

    from PySide6.QtWidgets import QCheckBox, QSpinBox

    from kram.sources import config
    dlg = settings_dialog(window)
    items = [dlg.source_list.topLevelItem(i) for i in range(dlg.source_list.topLevelItemCount())]
    assert [i.text(0) for i in items] == ["System packages (dnf)\nBuilt in · always on", "Fake\nOff",
                                          "future\nCannot be used"]
    boxes = page_widgets(dlg, "source:fake", QCheckBox)
    assert [(b.text(), b.isChecked(), b.isEnabled()) for b in boxes] == [
        ("Check for updates", False, True), ("Check in the background", True, True),
        ("Count its updates in the tray icon", True, True), ("Do not check on a metered connection", True, True)]
    boxes[0].setChecked(True)
    assert items[1].text(0) == "Fake\nOn"
    [spin] = page_widgets(dlg, "source:fake", QSpinBox)
    assert (spin.value(), spin.maximum(), spin.suffix()) == (24, 168, " hours")
    spin.setValue(6)
    assert tomllib.loads(config.path("fake").read_text()) == {"enabled": True, "interval_hours": 6}
    assert not any(b.isEnabled() for b in page_widgets(dlg, "source:future", QCheckBox))


@pytest.mark.feature(Feature.SETTINGS_PAGE_FILE, front="qt")
@pytest.mark.feature(Feature.SETTINGS_RESTORE_DEFAULTS, front="qt")
def test_the_settings_file_page_restores_defaults(window, monkeypatch):
    from PySide6.QtWidgets import QLabel, QMessageBox

    from kram.app.columns import COL_REASON
    from kram.notifier import control
    from kram.qt import settings_dialog as module
    dlg = settings_dialog(window)
    texts = [label.text() for label in page_widgets(dlg, preferences.SETTINGS_FILE, QLabel)]
    assert "~/.config/kram/kram.conf" in texts or any(t.endswith("kram/kram.conf") for t in texts)
    monkeypatch.setattr(control, "set_checker_enabled", lambda on: pytest.fail("the tray icon is kept"))
    preferences.set_value(preferences.STATUS_CLICK, True)
    preferences.set_value(preferences.TOOLBAR_STYLE, "icons")
    window.table._show_column(COL_REASON, False)
    dlg.restore_buttons[preferences.GENERAL].click()
    assert preferences.value(preferences.STATUS_CLICK) is False
    assert preferences.value(preferences.TOOLBAR_STYLE) == "icons"  # another page
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.RestoreDefaults]
    monkeypatch.setattr(module.QMessageBox, "question", lambda *args: answers.pop(0))
    dlg.restore_all.click()  # asked, and cancelled
    assert preferences.value(preferences.TOOLBAR_STYLE) == "icons"
    dlg.restore_all.click()
    assert preferences.value(preferences.TOOLBAR_STYLE) == "system"
    assert window.toolbar.style_id() == "system" and not window.table.header().isSectionHidden(COL_REASON)


def checks(window, started) -> list[str]:
    return [source_id for other, source_id in started if other is window.browser.other]


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="qt")
@pytest.mark.feature(Feature.SOURCES_LIST, front="qt")
@pytest.mark.feature(Feature.SOURCES_SHADOWS_WARNING, front="qt")
def test_other_updates_shows_a_source_s_list_in_place_of_the_packages(window, source_checks):
    load(window, ROWS + [row("bash", Status.INSTALLED)])
    assert "Other Updates" not in [b.text() for b in window.sidebar._buttons.buttons()]  # in Status (D25)
    window.sidebar.select("status", "source:fake")
    assert window.list_stack.currentWidget() is window.source_page and not window.details.isVisibleTo(window)
    assert checks(window, source_checks) == []  # opening it shows the last check, runs nothing (D29)
    parent = window.sidebar.item_of("source:")
    assert parent.text(0) == "Other Updates   (2)" and parent.parent() is None
    assert parent.child(0) is window.sidebar.item_of("source:fake") and parent.child(0).text(0) == "Fake   (2)"
    page = window.source_page
    table = page.table
    assert [table.headerItem().text(i) for i in range(table.columnCount())] == [
        "Name", "Installed", "Available", "Branch", "Installation", "Download"]
    assert page.row_ids() == ["one", "platform"]
    one = table.topLevelItem(0)
    assert [one.text(i) for i in range(6)] == ["One", "1.0", "1.10", "stable", "User", "2.0 kB"]
    assert one.child(0).text(0).startswith("⚠ Takes precedence over the system package bash:")
    assert table.topLevelItem(1).child(0).text(0) == "Needed by One 1.10."
    assert page.notice.text() == "A remote has no cached data."
    table.sortByColumn(2, Qt.SortOrder.DescendingOrder)  # versions by rpm's rules: 1.10 after 1.9
    assert page.row_ids() == ["one", "platform"]
    table.sortByColumn(5, Qt.SortOrder.AscendingOrder)  # sizes as numbers
    assert page.row_ids() == ["platform", "one"]
    assert window.status_text() == "2 updates · checked 2026-12-03 " + window.status_text()[-5:]
    window.browser.other.check("fake")  # as Reload would
    assert window.status_text() == "Checking Fake for updates…"
    window.browser.other._done("fake")
    assert window.status_text() == "2 updates · checked 2026-12-03 " + window.status_text()[-5:]
    window.sidebar.select("status", "status:all")
    assert window.list_stack.currentIndex() == 0 and window.details.isVisibleTo(window)


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="qt")
@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="qt")
def test_a_source_that_is_off_is_left_out_and_turned_on_from_its_card(window, source_checks):
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    load(window)
    assert window.sidebar.item_of("source:fake") is None and window.sidebar.item_of("source:").childCount() == 0
    window.sidebar.select("status", "source:")
    page = window.source_page
    assert window.list_stack.currentWidget() is page and page.currentIndex() == 2
    assert page.overview_title.text() == "Other Updates" and checks(window, source_checks) == []
    [card] = page.cards
    texts = [w.text() for w in card.findChildren(QLabel)]
    assert "Fake: off" in texts and any(t.startswith("Nothing of it runs before you turn it on") for t in texts)
    turn_on, settings = card.buttons
    assert (turn_on.text(), settings.text()) == ("Turn On", "Settings…")
    turn_on.click()
    assert config.read("fake")["enabled"] is True and checks(window, source_checks) == ["fake"]
    assert window.sidebar.item_of("source:fake").text(0) == "Fake   (2)"
    assert window.browser.filter.id == "source:" and page.currentIndex() == 2  # the overview, drawn again
    [card] = page.cards
    [settings] = card.buttons  # on: Settings… alone
    assert settings.text() == "Settings…" and "Fake: 2 updates" in [w.text() for w in card.findChildren(QLabel)]
    window.browser.other._done("fake")
    window.sidebar.select("status", "source:fake")
    from kram.app import settings_window as sw
    sw.set_common(sw.source("fake"), config.ENABLED, False)  # turned off on its own list: back to Other Updates
    assert window.browser.filter.id == "source:" and window.sidebar.item_of("source:fake") is None


@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="qt")
def test_other_updates_itself_shows_a_card_per_source(window, source_checks, monkeypatch):
    opened = []
    monkeypatch.setattr(window, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
    load(window)
    window.sidebar.select("status", "source:")
    page = window.source_page
    assert page.overview_description.text().startswith("Kram also updates what other software installed")
    [card] = page.cards
    assert card.source_id == "fake" and "Fake: 2 updates" in [w.text() for w in card.findChildren(QLabel)]
    assert checks(window, source_checks) == [] and window.status_text() == "2 updates of other sources"
    [settings] = card.buttons
    settings.click()
    assert opened == [("source:fake", "")]
    assert page.all_settings.text() == "Update Sources Settings…"
    page.all_settings.click()
    assert opened[-1] == ("update-sources", "")


def test_other_updates_is_not_there_without_a_source(window):
    load(window)
    assert window.sidebar.item_of("source:") is None


@pytest.mark.feature(Feature.SOURCES_MARK, front="qt")
def test_a_source_s_updates_are_marked_with_what_they_require(window, source_checks):
    load(window)
    window.sidebar.select("status", "source:fake")
    window.browser.other._done("fake")  # the check its opening started
    table = window.source_page.table
    one, platform = table.topLevelItem(0), table.topLevelItem(1)
    one.setCheckState(0, Qt.CheckState.Checked)  # a click on its box
    from PySide6.QtTest import QTest
    for _ in range(200):  # taken up once the click is handled: a 0 ms timer
        if platform.checkState(0) == Qt.CheckState.Checked:
            break
        QTest.qWait(10)
    assert platform.checkState(0) == Qt.CheckState.Checked and table.topLevelItem(0) is one  # updated in place
    assert window.browser.other.marked_count() == 2 and window.acts.unmark_all.isEnabled()
    window.acts.unmark_all.trigger()
    assert one.checkState(0) == Qt.CheckState.Unchecked and window.browser.other.marked_count() == 0
    window.acts.mark_upgrades.trigger()  # Mark All Upgrades marks them too (D14)
    assert window.browser.other.marked_count() == 2 and platform.checkState(0) == Qt.CheckState.Checked
    assert window.status_text().endswith("· 2 marked")


@pytest.mark.feature(Feature.SOURCES_MARK_MENU, front="qt")
@pytest.mark.feature(Feature.SOURCES_RELOAD_MENU, front="qt")
def test_the_arrows_of_mark_all_upgrades_and_reload_list_the_sources(window, source_checks, monkeypatch):
    from PySide6.QtWidgets import QToolButton
    opened = []  # the progress window (modal) is not opened: what it would get
    monkeypatch.setattr(window, "run_helper", lambda request, title, done, sources=None, ended=None: opened.append(
        (request, title, [j.source_id for j in sources.jobs])))
    load(window)
    menu = window.acts.mark_upgrades_menu
    menu.aboutToShow.emit()
    labels = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert labels[0] == "Mark All Upgrades" and labels[-1] == "Mark All Fake Updates"
    menu.actions()[-1].trigger()
    assert window.browser.other.marked_count() == 2
    button = window.reload_button
    assert button.menu() is window.reload_menu
    assert button.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
    window.reload_menu.aboutToShow.emit()
    assert [a.text() for a in window.reload_menu.actions() if not a.isSeparator()] == [
        "Reload DNF", "Check for Fake Updates"]
    window.reload_menu.actions()[-1].trigger()
    assert opened == [(None, "Checking Fake for updates", ["fake"])]
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    window.browser.update_actions()
    assert button.menu() is None  # no source on: Reload alone
    menu.aboutToShow.emit()
    assert [a.text() for a in menu.actions() if not a.isSeparator()][-1] != "Mark All Fake Updates"


@pytest.mark.feature(Feature.SOURCES_MARKED_NODES, front="qt")
def test_marked_has_a_child_per_source_with_marks(window, source_checks):
    load(window, ROWS + [row("bash", Status.INSTALLED)])
    assert window.sidebar.item_of("status:marked:fake") is None  # nothing of a source marked
    window.browser.other.toggle("fake", "one")  # with the platform it requires
    parent, child = window.sidebar.item_of("status:marked"), window.sidebar.item_of("status:marked:fake")
    assert child is not None and child.text(0) == "Fake   (2)" and parent.child(0) is child
    window.sidebar.select("status", "status:marked:fake")
    assert window.list_stack.currentWidget() is window.source_page
    window.browser.other.toggle("fake", "one")  # One stays listed, unmarked, like a package in "Marked"
    assert window.source_page.row_ids() == ["one", "platform"]
    assert window.sidebar.item_of("status:marked:fake").text(0) == "Fake   (1)"
    window.browser.other.toggle("fake", "platform")  # the last one: the child goes, Marked is shown again
    assert window.sidebar.item_of("status:marked:fake") is None
    assert window.browser.filter.id == "status:marked" and window.list_stack.currentIndex() == 0


@pytest.mark.feature(Feature.SOURCES_SIDEBAR_INDICATOR, front="qt")
def test_other_updates_says_new_until_it_is_opened(window, source_checks):
    load(window)
    parent = window.sidebar.item_of("source:")
    assert parent.data(0, Qt.ItemDataRole.AccessibleTextRole) == "Other Updates   (2), new"
    [status] = [b for b in window.sidebar._buttons.buttons() if b.text() == "Status"]
    assert status.accessibleName() == ""  # in Status: on the entry alone
    window.sidebar.set_view("origin")
    assert status.accessibleName() == "Status, new" and status.toolTip()
    window.sidebar.select("status", "source:")
    from PySide6.QtTest import QTest

    def seen() -> bool:  # the list is drawn again from a 0 ms timer, after the selection's own signal
        return window.sidebar.item_of("source:").data(0, Qt.ItemDataRole.AccessibleTextRole) is None
    for _ in range(200):
        if seen():
            break
        QTest.qWait(10)
    assert seen() and status.accessibleName() == ""


@pytest.mark.feature(Feature.SOURCES_APPLY_REVIEW, front="qt")
def test_apply_reviews_the_sources_updates_alone(window, source_checks, monkeypatch):
    load(window)
    window.browser.other.toggle("fake", "platform")
    assert window.acts.apply.isEnabled()  # no package is marked
    seen = {}

    def exec_(dlg):
        top = dlg.tree.topLevelItem(0)
        seen.update(titles=[dlg.tree.topLevelItem(i).text(0) for i in range(dlg.tree.topLevelItemCount())],
                    row=[top.child(0).text(i) for i in range(3)], command=dlg.command_box.isVisibleTo(dlg),
                    download=dlg.download_only.isVisibleTo(dlg), sizes=dlg.sizes.isVisibleTo(dlg),
                    ok=dlg.ok.isEnabled())
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(main_window.ApplyDialog, "exec", exec_)
    window.acts.apply.trigger()
    assert seen == {"titles": ["Fake: to be updated (1)"], "row": ["Platform", "1.9", "Fake"], "command": False,
                    "download": False, "sizes": False, "ok": True}


@pytest.mark.feature(Feature.SOURCES_APPLY_RUN, front="qt")
def test_the_progress_runs_the_sources_and_sums_them_up(window, source_checks, monkeypatch):
    from pathlib import Path

    from kram.qt.progress_dialog import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    load(window)
    other = window.browser.other
    other.toggle("fake", "one")
    run = other.apply_run(other.apply_jobs())
    dlg = ProgressDialog(window.helper, None, "Applying changes", window, sources=run)
    assert dlg.cancel_button.isVisibleTo(dlg) and dlg.bar.isVisibleTo(dlg)
    assert dlg.progress.start() and dlg.stage.text() == "Updating Fake…"
    deadline = time.monotonic() + 10
    while dlg.running and time.monotonic() < deadline:
        QApplication.processEvents()
    assert "Fake: 2 updates applied" in dlg.stage.text() and "Updated Platform" in dlg.log.toPlainText()
    assert dlg.close_button.isEnabled() and not dlg.cancel_button.isVisibleTo(dlg) and not dlg.running
    assert other.marked_count() == 0
    dlg.deleteLater()


@pytest.mark.feature(Feature.SOURCES_RELOAD_LOG, front="qt")
def test_reload_s_progress_checks_the_sources_with_their_log(window, source_checks, monkeypatch):
    from pathlib import Path

    from kram.qt.progress_dialog import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    load(window)
    dlg = ProgressDialog(window.helper, None, "Refreshing metadata", window, sources=window.browser.other.check_run())
    assert dlg.progress.start() and dlg.stage.text() == "Checking Fake for updates…"
    deadline = time.monotonic() + 10
    while dlg.running and time.monotonic() < deadline:
        QApplication.processEvents()
    assert "Fake: 2 updates" in dlg.stage.text() and "Asked the fake remote" in dlg.log.toPlainText()
    assert not window.browser.other.checking("fake")
    dlg.deleteLater()


# ---------------------------------------------------------------- update source protocol 1.1 (APPIMAGE_SOURCE.md A3)

def source_field(dlg, key, kind):
    from PySide6.QtWidgets import QWidget
    [widget] = [w for w in page_widgets(dlg, "source:fake", kind or QWidget) if w.objectName() == key]
    return widget


@pytest.mark.feature(Feature.SETTINGS_SOURCE_FOLDERS, front="qt")
def test_a_source_s_folders_are_added_removed_and_recursive(window, sources_dir, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QPushButton, QTreeWidget
    from source_kit import FOLDERS

    from kram.qt import settings_dialog as module
    from kram.sources import config
    dlg = settings_dialog(window)
    tree = source_field(dlg, FOLDERS, QTreeWidget)
    assert [(tree.topLevelItem(i).text(0), tree.topLevelItem(i).checkState(1)) for i in
            range(tree.topLevelItemCount())] == [("~/Applications", Qt.CheckState.Unchecked)]
    item = tree.topLevelItem(0)
    item.setCheckState(1, Qt.CheckState.Checked)
    assert config.read("fake")["folders"] == [{"path": "~/Applications", "recursive": True}]
    # the item is kept: rebuilding the list from its own itemChanged deleted it inside setData, and Kram crashed
    assert shiboken6.isValid(item) and tree.topLevelItem(0) is item
    chosen = [str(tmp_path / "apps"), str(tmp_path / "apps")]
    monkeypatch.setattr(module.QFileDialog, "getExistingDirectory", lambda *a: chosen.pop(0))
    buttons = {b.text(): b for b in page_widgets(dlg, "source:fake", QPushButton)}
    buttons["Add Folder…"].click()
    buttons["Add Folder…"].click()  # the same folder: listed once
    assert [f["path"] for f in config.read("fake")["folders"]] == ["~/Applications", str(tmp_path / "apps")]
    assert tree.topLevelItemCount() == 2 and not buttons["Remove"].isEnabled()
    tree.setCurrentItem(tree.topLevelItem(0))
    buttons["Remove"].click()
    assert config.read("fake")["folders"] == [{"path": str(tmp_path / "apps"), "recursive": False}]


@pytest.mark.feature(Feature.SETTINGS_SOURCE_SECRET, front="qt")
def test_a_source_s_secret_is_kept_hidden_and_forgotten(window, sources_dir, keyring, monkeypatch):
    from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton
    from source_kit import TOKEN

    from kram.qt import settings_dialog as module
    from kram.sources import config, secrets
    dlg = settings_dialog(window)
    entry = source_field(dlg, TOKEN, QLineEdit)
    buttons = {b.text(): b for b in page_widgets(dlg, "source:fake", QPushButton)}
    notes = lambda: [label.text() for label in page_widgets(dlg, "source:fake", QLabel)]  # noqa: E731
    assert entry.echoMode() == QLineEdit.EchoMode.Password and "Not set." in notes()
    assert not buttons["Keep"].isEnabled() and not buttons["Forget"].isEnabled()
    buttons["Show"].click()
    assert entry.echoMode() == QLineEdit.EchoMode.Normal and buttons["Show"].text() == "Hide"
    entry.setText("ghp_1")
    buttons["Keep"].click()
    assert keyring.values[("fake", "token")][1] == "ghp_1" and entry.text() == ""
    assert "Kept in the desktop's keyring." in notes() and buttons["Forget"].isEnabled()
    assert entry.placeholderText() == "Type a new one to replace it"
    assert "token" not in config.read("fake")  # never in the settings file
    buttons["Forget"].click()
    assert keyring.values == {} and "Not set." in notes()

    keyring.available_ = False  # no Secret Service: the file, after a question
    answers = [False, True]

    class Box(module.QMessageBox):
        def exec(self):
            self.answer = answers.pop(0)
            return 0

        def clickedButton(self):
            return next(b for b in self.buttons() if b.text() == "Keep in a File") if self.answer else None
    monkeypatch.setattr(module, "QMessageBox", Box)
    entry.setText("ghp_2")
    entry.returnPressed.emit()  # Cancel
    assert secrets.where("fake", "token") == "" and entry.text() == "ghp_2"
    entry.returnPressed.emit()  # Keep in a File
    assert secrets.where("fake", "token") == secrets.FILE
    assert any(t.startswith("Kept in ") and "readable only by you" in t for t in notes())


@pytest.mark.feature(Feature.SETTINGS_SOURCE_HELP_LINK, front="qt")
def test_a_source_setting_s_help_and_link(window, sources_dir, monkeypatch):
    from PySide6.QtWidgets import QLabel, QPushButton
    from source_kit import TOKEN

    from kram.qt import settings_dialog as module
    opened = []
    monkeypatch.setattr(module, "open_web_link", lambda url: opened.append(url.toString()) or True)
    dlg = settings_dialog(window)
    texts = [label.text() for label in page_widgets(dlg, "source:fake", QLabel)]
    assert "Where to look for files." in texts and "Kept in the desktop's keyring." in texts
    link = source_field(dlg, TOKEN + "/link", QPushButton)
    assert link.text() == "Create a token…"
    link.click()
    assert opened == ["https://example.org/tokens"]


@pytest.mark.feature(Feature.SETTINGS_SOURCE_OFF_HIDES, front="qt")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_ABOUT, front="qt")
def test_a_source_that_is_off_shows_how_it_works_but_not_its_settings(window, sources_dir, monkeypatch):
    from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton
    from source_kit import TOKEN

    from kram.qt import settings_dialog as module
    opened = []
    monkeypatch.setattr(module, "open_web_link", lambda url: opened.append(url.toString()) or True)
    dlg = settings_dialog(window)
    dlg.show()
    dlg.show_page("source:fake")
    QApplication.processEvents()

    def shown(kind):
        return [w for w in page_widgets(dlg, "source:fake", kind) if w.isVisibleTo(dlg)]
    assert [b.text() for b in shown(QCheckBox)] == ["Check for updates"]  # off: nothing more to set
    assert source_field(dlg, TOKEN + "/link", QPushButton) not in shown(QPushButton)
    labels = [w.text() for w in shown(QLabel)]
    assert labels[labels.index("How it works"):][:3] == [
        "How it works", "It runs as you and reads nothing real.", "By hand: fake --check"]
    [link] = [w for w in shown(QLabel) if "example.org/fake" in w.text()]
    assert "The fake's site" in link.text() and link.toolTip() == "https://example.org/fake"
    link.linkActivated.emit("https://example.org/fake")
    assert opened == ["https://example.org/fake"]
    shown(QCheckBox)[0].setChecked(True)
    QApplication.processEvents()
    assert "Check in the background" in [b.text() for b in shown(QCheckBox)]
    assert source_field(dlg, TOKEN + "/link", QPushButton) in shown(QPushButton)
    shown(QCheckBox)[0].setChecked(False)
    assert [b.text() for b in shown(QCheckBox)] == ["Check for updates"]
    dlg.close()


@pytest.mark.feature(Feature.SOURCES_NEEDS_SETUP, front="qt")
def test_a_source_that_needs_setup_offers_configure(window, source_checks, sources_dir, keyring, monkeypatch):
    from PySide6.QtWidgets import QLabel
    from source_kit import TOKEN, require

    from kram.sources import secrets
    require(sources_dir)
    opened = []
    monkeypatch.setattr(window, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
    load(window)
    window.sidebar.select("status", "source:fake")
    assert window.sidebar.item_of("source:fake").text(0) == "Fake — needs setup" and checks(window, source_checks) == []
    page = window.source_page
    assert page.currentIndex() == 1 and page.off_text.text() == "Needs setup: Access token"
    assert not page.turn_on.isVisibleTo(window) and page.settings.text() == "Configure…"
    page.settings.click()
    assert opened == [("source:fake", TOKEN)]

    dlg = settings_dialog(window)
    items = [dlg.source_list.topLevelItem(i).text(0) for i in range(dlg.source_list.topLevelItemCount())]
    assert "Fake\nOn · needs setup" in items
    [note] = [w for w in page_widgets(dlg, "source:fake", QLabel) if w.text().startswith("Needs setup")]
    assert note.text().endswith("Access token")
    dlg.show()
    dlg.show_page("source:fake", TOKEN)  # at the field it waits for
    QApplication.processEvents()
    assert dlg.current_page() == "source:fake" and dlg.focusWidget() is source_field(dlg, TOKEN, None)
    secrets.store(window.browser.other.manifest("fake"), next(
        s for s in window.browser.other.manifest("fake").settings if s.id == "token"), "ghp_1")
    preferences.changed.emit(TOKEN)  # what Keep says
    assert note.isHidden() and "Fake\nOn" in [dlg.source_list.topLevelItem(i).text(0)
                                             for i in range(dlg.source_list.topLevelItemCount())]
    assert checks(window, source_checks) == ["fake"] and page.currentIndex() == 0


@pytest.mark.feature(Feature.SOURCES_ERROR_ACTIONS, front="qt")
def test_a_source_s_error_offers_settings_and_its_page(window, source_checks, monkeypatch):
    from source_kit import ERROR_URL, TOKEN, fail_check

    from kram.qt import source_page as module
    fail_check()
    opened, pages = [], []
    monkeypatch.setattr(window, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
    monkeypatch.setattr(module, "open_web_link", lambda url: pages.append(url.toString()) or True)
    load(window)
    window.sidebar.select("status", "source:fake")
    page = window.source_page
    assert page.notice.text().startswith("The last check failed: The token was refused.")
    assert page.error_settings.isVisibleTo(window) and page.error_web.isVisibleTo(window)
    page.error_settings.click()
    page.error_web.click()
    assert opened == [("source:fake", TOKEN)] and pages == [ERROR_URL]
    fail_check(setting="", url="", code="network")  # nothing to offer
    window.browser.other._done("fake")
    assert not page.error_actions.isVisibleTo(window)


@pytest.mark.feature(Feature.SOURCES_ITEM_WEB_PAGE, front="qt")
def test_a_source_s_row_with_a_page_offers_open_web_page(window, source_checks, monkeypatch):
    from source_kit import ROW_URL, give_pages

    from kram.qt import source_page as module
    give_pages()
    pages = []
    monkeypatch.setattr(module, "open_web_link", lambda url: pages.append(url.toString()) or True)
    load(window)
    window.sidebar.select("status", "source:fake")
    page = window.source_page
    one, platform = page.table.topLevelItem(0), page.table.topLevelItem(1)
    [action] = page.row_menu(platform).actions()
    assert action.text() == "Open Web Page" and not action.isEnabled()
    [action] = page.row_menu(one).actions()
    assert action.isEnabled()
    action.trigger()
    assert pages == [ROW_URL]
    assert page.row_menu(one.child(0)) is None  # a note line: no menu
