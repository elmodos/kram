"""Settings → COPR in the Qt front end: the dialog's buttons over kram.app.copr (tests/test_copr_flow.py)."""
import json
import os
from collections import Counter

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from qt_kit import answer_questions  # noqa: E402
from test_copr_flow import REPO, snapshot  # noqa: E402

from kram.core import net  # noqa: E402
from kram.core.model import Origin, RepoInfo  # noqa: E402
from kram.qt.copr_dialog import CoprDialog  # noqa: E402

SEARCH = {"items": [{"full_name": "a/new", "description": "New", "chroot_repos": {"fedora-45-x86_64": ""}},
                    {"full_name": "a/old", "description": "Old", "chroot_repos": {"fedora-43-x86_64": ""}}]}


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialog(app, monkeypatch):
    """The dialog over one enabled project with 2 installed packages; `dialog.ran` the helper requests it ran,
    `dialog.shown` the repositories whose packages it asked the window to show."""
    monkeypatch.setattr(net, "fetch", lambda url, *, done, **kw: done(json.dumps(SEARCH).encode()))
    ran = []
    dlg = CoprDialog(lambda request, title: ran.append(request) or True)
    dlg.ran, dlg.shown = ran, []
    dlg.showPackages.connect(dlg.shown.append)
    dlg.set_catalog(snapshot(), Counter({REPO: 7}))
    yield dlg
    dlg.deleteLater()


def select_result(dlg, name: str) -> None:
    r = dlg.results_table
    r.selectRow(next(i for i in range(r.rowCount()) if r.item(i, 0).text() == name))


def project_row(dlg) -> list[str]:
    return [dlg.enabled_table.item(0, col).text() for col in range(5)]


@pytest.mark.feature(Feature.DIALOG_COPR, front="qt")
def test_the_enabled_projects_and_their_buttons(dialog):
    assert dialog.enabled_table.rowCount() == 1
    assert project_row(dialog) == ["✓", "elmodos/Kram", "copr.fedorainfracloud.org", "7", "2"]
    assert not any(b.isEnabled() for b in (dialog.disable_btn, dialog.remove_btn, dialog.packages_btn))
    dialog.enabled_table.selectRow(0)
    assert dialog.disable_btn.isEnabled() and dialog.remove_btn.isEnabled() and not dialog.enable_btn.isEnabled()
    dialog.disable_btn.click()
    assert dialog.ran == [{"op": "copr", "action": "disable", "project": "elmodos/Kram"}]


@pytest.mark.feature(Feature.DIALOG_COPR_PACKAGES, front="qt")
def test_show_packages_asks_the_window_for_the_project_s_packages(dialog):
    dialog.enabled_table.selectRow(0)
    assert dialog.packages_btn.isEnabled()
    dialog.packages_btn.click()
    assert dialog.shown == [REPO] and dialog.ran == []


@pytest.mark.feature(Feature.DIALOG_COPR_REMOVE_QUESTION, front="qt")
def test_remove_asks_first_and_offers_the_packages_instead(dialog, monkeypatch):
    asked = answer_questions(monkeypatch, "Show packages", "Cancel", "Remove")
    dialog.enabled_table.selectRow(0)
    dialog.remove_btn.click()
    assert "2 installed packages" in asked[0][0] and set(asked[0][1]) == {"Remove", "Show packages", "Cancel"}
    assert dialog.shown == [REPO] and dialog.ran == []
    dialog.remove_btn.click()  # Cancel
    assert dialog.ran == []
    dialog.remove_btn.click()
    assert dialog.ran == [{"op": "copr", "action": "remove", "project": "elmodos/Kram"}]


@pytest.mark.feature(Feature.DIALOG_COPR_ENABLE_FROM_SEARCH, front="qt")
def test_a_search_result_is_enabled_from_the_button_or_a_double_click(dialog):
    dialog.query.setText("new")
    dialog.search_btn.click()
    r = dialog.results_table
    assert [r.item(i, 0).text() for i in range(r.rowCount())] == ["a/new", "a/old"]  # the best match first
    assert r.currentRow() == 0 and dialog.add_btn.isEnabled()  # and selected
    dialog.add_btn.click()
    assert dialog.ran == [{"op": "copr", "action": "enable", "project": "a/new"}]
    dialog.ran.clear()
    r.doubleClicked.emit(r.model().index(0, 1))
    assert len(dialog.ran) == 1


@pytest.mark.feature(Feature.DIALOG_COPR_NO_BUILD_QUESTION, front="qt")
def test_a_project_without_a_build_for_this_system_is_enabled_only_if_the_user_says_so(dialog, monkeypatch):
    asked = answer_questions(monkeypatch, "No", "Yes")
    dialog.query.setText("old")
    dialog.search_btn.click()
    select_result(dialog, "a/old")  # Fedora 43 only
    dialog.add_btn.click()
    assert "a/old has no builds for Fedora 45 (x86_64)" in asked[0][0] and dialog.ran == []
    dialog.add_btn.click()
    assert [r["project"] for r in dialog.ran] == ["a/old"]


def test_a_disabled_project_is_enabled_again(dialog):
    snap = snapshot()
    snap.repos = [RepoInfo(REPO, "Kram", False, Origin.COPR, 60)]
    dialog.set_catalog(snap, Counter())
    dialog.enabled_table.selectRow(0)
    assert project_row(dialog)[0] == "" and dialog.enable_btn.isEnabled()
    dialog.enable_btn.click()
    assert dialog.ran == [{"op": "copr", "action": "enable", "project": "elmodos/Kram"}]
