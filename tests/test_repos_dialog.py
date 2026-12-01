"""Settings → Repositories: columns that fit what they show, and the menu of a repository's file."""
import os
from collections import Counter
from types import SimpleNamespace

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtWidgets import QApplication, QDialog

from kram.app.ports import RecordingUi
from kram.core.model import Origin, RepoInfo
from kram.qt import files, repos_dialog
from kram.qt.repos_dialog import COL_FILE, COL_ID, COL_NAME, ReposDialog

COPR_ID = "copr:copr.fedorainfracloud.org:wezfurlong:wezterm-nightly"
COPR_FILE = f"/etc/yum.repos.d/_{COPR_ID}.repo"
REPOS = [RepoInfo("fedora", "Fedora 44 - x86_64", True, Origin.FEDORA, 60, 99, "/etc/yum.repos.d/fedora.repo"),
         RepoInfo(COPR_ID, "Copr repo for wezterm-nightly owned by wezfurlong", True, Origin.COPR, 60, 99, COPR_FILE),
         RepoInfo("code", "Visual Studio Code", True, Origin.THIRD_PARTY, 60, 99, "/etc/yum.repos.d/vscode.repo")]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def shown(app, width):
    dlg = ReposDialog(REPOS, Counter(), None)
    dlg.resize(width, 620)
    dlg.show()
    for _ in range(5):
        app.processEvents()
    return dlg


def text_width(dlg, text):
    return dlg.table.fontMetrics().horizontalAdvance(text)


def test_the_id_and_the_path_fit_when_the_window_is_wide(app):
    dlg = shown(app, 1700)
    assert dlg.table.columnWidth(COL_ID) >= text_width(dlg, COPR_ID)
    assert dlg.table.columnWidth(COL_FILE) >= text_width(dlg, COPR_FILE)
    assert not dlg.table.horizontalScrollBar().isVisible()


@pytest.mark.parametrize("width", [1200, 1300])
def test_a_narrower_window_cuts_the_path_not_the_id_and_does_not_scroll(app, width):
    dlg = shown(app, width)
    assert dlg.table.columnWidth(COL_ID) >= text_width(dlg, COPR_ID)  # the id is always whole
    assert repos_dialog.FILE_MIN <= dlg.table.columnWidth(COL_FILE) < text_width(dlg, COPR_FILE)
    assert dlg.table.columnWidth(COL_NAME) >= repos_dialog.NAME_MIN
    assert not dlg.table.horizontalScrollBar().isVisible()


def test_every_column_can_be_dragged_and_the_table_scrolls_sideways(app):
    from PySide6.QtWidgets import QAbstractItemView, QHeaderView

    dlg = shown(app, 1180)
    header = dlg.table.horizontalHeader()
    assert all(header.sectionResizeMode(c) == QHeaderView.ResizeMode.Interactive
               for c in range(dlg.table.columnCount()))
    assert not header.stretchLastSection()
    assert dlg.table.horizontalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    assert not dlg._user_sized  # the start sizes are not the user's doing
    assert dlg.table.horizontalScrollBar().maximum() == 0  # and they need no scrolling
    header.resizeSection(COL_NAME, 900)  # what a drag does
    for _ in range(3):
        app.processEvents()
    assert dlg._user_sized and dlg.table.columnWidth(COL_NAME) == 900
    assert dlg.table.horizontalScrollBar().maximum() > 0  # now it scrolls instead of squeezing the rest


def test_the_users_sizes_are_left_alone_when_the_window_changes(app):
    dlg = shown(app, 1180)
    dlg.table.horizontalHeader().resizeSection(COL_FILE, 700)
    dlg.table.horizontalHeader().resizeSection(COL_NAME, 333)
    dlg.resize(1500, 620)
    for _ in range(5):
        app.processEvents()
    assert (dlg.table.columnWidth(COL_FILE), dlg.table.columnWidth(COL_NAME)) == (700, 333)


def test_the_path_column_follows_the_window(app):
    dlg = shown(app, 1700)
    wide = dlg.table.columnWidth(COL_FILE)
    dlg.resize(1150, 620)
    for _ in range(5):
        app.processEvents()
    assert dlg.table.columnWidth(COL_FILE) < wide


def test_every_long_cell_has_its_full_text_in_a_tooltip(app):
    dlg = shown(app, 1180)
    row = next(r for r in range(dlg.table.rowCount()) if dlg.table.item(r, COL_ID).text() == COPR_ID)
    for col, text in ((COL_ID, COPR_ID), (COL_NAME, REPOS[1].name), (COL_FILE, COPR_FILE)):
        assert dlg.table.item(row, col).text() == text == dlg.table.item(row, col).toolTip()


def test_the_path_menu_copies_and_shows(app, monkeypatch):
    dlg = shown(app, 1180)
    shown_paths = []
    monkeypatch.setattr(repos_dialog, "show_in_file_manager", shown_paths.append)
    copy, show = dlg._file_actions(COPR_FILE)
    assert [text for text, _action in (copy, show)] == ["Copy Path", "Show in File Manager"]
    copy[1]()
    assert QApplication.clipboard().text() == COPR_FILE
    show[1]()
    assert shown_paths == [COPR_FILE]


class FakeMenu:
    opened: list = []

    def __init__(self, _parent):
        FakeMenu.opened.append(self)
        self.entries = []

    def addAction(self, *args):
        *_icon, text, slot = args
        action = SimpleNamespace(text=text, slot=slot, enabled=True)
        action.setEnabled = lambda on, a=action: setattr(a, "enabled", on)
        self.entries.append(action)
        return action

    def addSeparator(self):
        self.entries.append(None)

    def exec(self, _pos):
        pass


def test_every_cell_has_the_repositorys_menu(app, monkeypatch):
    dlg = shown(app, 1180)
    FakeMenu.opened = []
    monkeypatch.setattr(repos_dialog, "QMenu", FakeMenu)
    for col in range(dlg.table.columnCount()):
        dlg._context_menu(dlg.table.visualItemRect(dlg.table.item(0, col)).center())
    assert len(FakeMenu.opened) == dlg.table.columnCount()
    entries = FakeMenu.opened[0].entries
    assert [e and e.text for e in entries] == ["Show Packages", "Mirrors…", "Remove Repository…", None,
                                               "Copy Path", "Show in File Manager"]
    dlg._context_menu(QPoint(-5, -5))  # nowhere: no menu
    assert len(FakeMenu.opened) == dlg.table.columnCount()


# ---------------------------------------------------------------- show packages, remove

USR_FILE = "/usr/share/dnf5/repos.d/fedora.repo"
OWNED_FILE = "/etc/yum.repos.d/google-chrome.repo"
SHARED_FILE = "/etc/yum.repos.d/insync.repo"
MORE = [RepoInfo("updates", "Fedora 45 - Updates", True, Origin.FEDORA, 60, 99, USR_FILE),
        RepoInfo("google-chrome", "google-chrome", True, Origin.THIRD_PARTY, 60, 99, OWNED_FILE),
        RepoInfo("insync", "insync repo", True, Origin.THIRD_PARTY, 60, 99, SHARED_FILE),
        RepoInfo("insync-source", "insync sources", False, Origin.THIRD_PARTY, None, 99, SHARED_FILE),
        RepoInfo("cmdline", "no file", True, Origin.THIRD_PARTY, 60, 99, "")]


def actions_dialog(app):
    dlg = ReposDialog(REPOS + MORE, Counter(), None, owners={OWNED_FILE: "fedora-workstation-repositories"},
                      listed=Counter({"code": 3, "insync": 2, "updates": 7}),
                      installed=Counter({"insync": 1, "insync-source": 1}))
    dlg.show_aux.setChecked(True)
    dlg.show()
    app.processEvents()
    return dlg


def select(dlg, repo_id):
    row = next(r for r in range(dlg.table.rowCount()) if dlg.table.item(r, COL_ID).text() == repo_id)
    dlg.table.selectRow(row)
    return row


@pytest.mark.parametrize(("repo_id", "can_show", "remove_tip"), [
    ("code", True, ""),
    ("fedora", False, ""),  # in /etc and nobody's: removable; nothing of it in the list
    ("updates", True, "Configured by the system"),
    ("google-chrome", False, "The .repo file is part of the installed package fedora-workstation-repositories."),
    ("cmdline", False, "Not configured in a file"),
])
def test_the_buttons_follow_the_selected_repository(app, repo_id, can_show, remove_tip):
    dlg = actions_dialog(app)
    assert not dlg.packages_btn.isEnabled() and not dlg.remove_btn.isEnabled()  # nothing selected
    select(dlg, repo_id)
    assert dlg.packages_btn.isEnabled() is can_show
    assert dlg.remove_btn.isEnabled() is (remove_tip == "")
    assert remove_tip in dlg.remove_btn.toolTip()


def test_unapplied_changes_come_first(app):
    dlg = actions_dialog(app)
    row = select(dlg, "code")
    dlg.table.item(row, repos_dialog.COL_ENABLED).setCheckState(Qt.CheckState.Unchecked)
    assert not dlg.packages_btn.isEnabled() and not dlg.remove_btn.isEnabled()
    assert dlg.remove_btn.toolTip() == "Apply or undo the changes first."


@pytest.mark.feature(Feature.DIALOG_REPOSITORIES, front="qt")
def test_show_packages_closes_with_the_repository(app):
    dlg = actions_dialog(app)
    select(dlg, "code")
    dlg.packages_btn.click()
    assert dlg.show_repo == "code" and not dlg.remove_repos and dlg.result() == QDialog.DialogCode.Rejected


@pytest.mark.parametrize("choice", ["remove", "show", "cancel"])
@pytest.mark.feature(Feature.DIALOG_REPOSITORIES_REMOVE, front="qt")
def test_removal_names_every_repository_of_the_file(app, choice):
    dlg = actions_dialog(app)
    ui = dlg.repos._ui = RecordingUi([choice])
    select(dlg, "insync")
    dlg.remove_btn.click()
    box = ui.calls[0][1]
    assert SHARED_FILE in box.text and "2 repositories" in box.text
    assert "• insync — insync repo" in box.informative and "• insync-source — insync sources" in box.informative
    assert "2 installed packages come from them" in box.informative
    assert dlg.remove_repos == (["insync", "insync-source"] if choice == "remove" else [])
    assert dlg.show_repo == ("insync" if choice == "show" else None)


def test_removal_of_a_single_repository(app):
    dlg = actions_dialog(app)
    ui = dlg.repos._ui = RecordingUi(["remove"])
    select(dlg, "code")
    dlg.remove_btn.click()
    box = ui.calls[0][1]
    assert box.text == "Remove the repository code from the system?"
    assert "/etc/yum.repos.d/vscode.repo" in box.informative and "installed" not in box.informative
    assert "show" not in [b.id for b in box.buttons]  # nothing installed from it
    assert dlg.remove_repos == ["code"]


@pytest.mark.feature(Feature.DIALOG_REPOSITORIES_REMOVE_IN_PLACE, front="qt")
@pytest.mark.feature(Feature.DIALOG_REPOSITORIES_UPDATES_IN_PLACE, front="qt")
def test_a_removal_runs_while_the_dialog_stays_open_and_it_then_shows_the_new_list(app):
    from kram.app.repos import ReposData
    removed = []
    dlg = ReposDialog(MORE, Counter(), None, on_remove=removed.append)
    dlg.show()
    dlg.repos._ui = RecordingUi(["remove"])
    select(dlg, "insync")
    dlg.remove_btn.click()
    assert removed == [["insync", "insync-source"]] and dlg.isVisible() and dlg.result() == 0
    select(dlg, "updates")
    dlg.set_data(ReposData([r for r in MORE if not r.id.startswith("insync")], Counter({"updates": 5})))
    ids = [dlg.table.item(i, repos_dialog.COL_ID).text() for i in range(dlg.table.rowCount())]
    assert "insync" not in ids and "updates" in ids and dlg.isVisible()
    assert dlg._selected_id() == "updates"  # the selection stays on its repository


@pytest.mark.feature(Feature.SYSTEM_FILE_MANAGER, front="qt")
def test_show_in_file_manager_selects_the_file_or_falls_back_to_its_folder():
    asked, opened = [], []
    files.show_in_file_manager(COPR_FILE, lambda uri: asked.append(uri) or True, opened.append)
    assert asked == [QUrl.fromLocalFile(COPR_FILE).toString()] and opened == []
    files.show_in_file_manager(COPR_FILE, lambda uri: False, opened.append)
    assert [u.toLocalFile() for u in opened] == ["/etc/yum.repos.d"]
    opened.clear()
    files.show_in_file_manager("/file.repo", lambda uri: False, opened.append)
    assert [u.toLocalFile() for u in opened] == ["/"]


def test_a_cut_path_keeps_its_start_and_its_end(app):
    dlg = shown(app, 1180)
    metrics = dlg.table.fontMetrics()
    cut = repos_dialog.elide_middle(COPR_FILE, 300, metrics)
    assert cut.startswith("/etc/yum.repos.d/") and cut.endswith("nightly.repo") and "…" in cut
    assert metrics.horizontalAdvance(cut) <= 300
    assert repos_dialog.elide_middle("/etc/yum.repos.d/fedora.repo", 600, metrics) == "/etc/yum.repos.d/fedora.repo"
    assert repos_dialog.elide_middle(COPR_FILE, -5, metrics) in ("", "…")


def test_the_origin_column_holds_its_icon_and_its_label(app):
    from kram.app.icons import ORIGIN_LABEL

    dlg = shown(app, 1180)
    shown_origins = {r.origin for r in REPOS}
    widest = max(text_width(dlg, ORIGIN_LABEL[o]) for o in shown_origins)
    assert dlg.table.columnWidth(repos_dialog.COL_ORIGIN) >= widest + 16 + repos_dialog.COLUMN_PAD  # icon, gap, text


def test_the_dialog_can_be_shown_and_thrown_away(app):
    """An event filter object that held on to the dialog crashed the interpreter in the garbage collector, long after
    the test that made it: the crash must come here instead."""
    import gc

    dlg = shown(app, 1180)
    dlg.resize(1100, 620)
    for _ in range(3):
        app.processEvents()
    del dlg
    gc.collect()
    gc.collect()


@pytest.mark.feature(Feature.DIALOG_REPOSITORIES_FILTER, front="qt")
@pytest.mark.feature(Feature.DIALOG_REPOSITORIES_SHOW_AUX, front="qt")
def test_the_filter_and_the_debuginfo_and_source_checkbox_hide_rows(app):
    dlg = ReposDialog(REPOS + MORE, Counter(), None)

    def shown_ids():
        t = dlg.table
        return {t.item(r, COL_ID).text() for r in range(t.rowCount()) if not t.isRowHidden(r)}
    assert "insync-source" not in shown_ids() and "insync" in shown_ids()  # debuginfo and sources hidden at first
    dlg.show_aux.setChecked(True)
    assert "insync-source" in shown_ids()
    dlg.filter.setText("INSYNC")
    assert shown_ids() == {"insync", "insync-source"}
    dlg.filter.setText("visual studio")  # the name counts too
    assert shown_ids() == {"code"}
    dlg.filter.clear()
    dlg.show_aux.setChecked(False)
    assert len(shown_ids()) == len(REPOS + MORE) - 1
    dlg.deleteLater()
