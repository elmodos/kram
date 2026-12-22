"""Every UI module imports and the painted icons render, without a display (also run by the RPM's %check)."""
import importlib
import os
import pkgutil

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

import kram.qt


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_ui_modules_import():
    for mod in pkgutil.iter_modules(kram.qt.__path__):
        importlib.import_module(f"kram.qt.{mod.name}")


@pytest.mark.feature(Feature.ICON_NON_PIXELATED, front="qt")
def test_icons_render(app):
    from kram.core.marks import Action
    from kram.core.model import Origin, Status
    from kram.qt.icons import mark_icon, origin_icon, status_icon

    icons = [*map(status_icon, Status), *map(origin_icon, Origin), *map(mark_icon, Action)]
    for icon in icons:
        for scale in (1.0, 1.25, 2.0):
            pm = icon.pixmap(QSize(16, 16), scale)
            assert pm.width() == round(16 * scale)
            assert not pm.toImage().isNull()


def test_sidebar_history_removal(app):
    from kram.core.model import CatalogSnapshot
    from kram.qt.sidebar import Sidebar

    sb = Sidebar()
    sb.set_snapshot(CatalogSnapshot(rows=[], n_installed=0, n_upgradable=0, load_seconds=0))
    sb.history = [("fish", 0, 3), ("vim", 0, 5), ("vim", 1, 7)]
    sb.select("search", "search:0:vim")
    emitted = []
    sb.filterChanged.connect(emitted.append)

    sb.remove_search("fish", 0)  # not selected: the list keeps its selection and does not re-filter
    assert sb.history == [("vim", 0, 5), ("vim", 1, 7)]
    assert sb.current_entry_id == "search:0:vim" and not emitted

    sb.remove_search("vim", 0)  # the selected one: the next search takes over
    assert sb.current_entry_id == "search:1:vim"
    assert [e.query for e in emitted] == [("vim", 1)]

    sb.clear_history()
    assert sb.history == [] and sb.current_entry_id is None
    assert emitted[-1].id == "empty"


def test_apply_dialog_unchecks_a_recommendation(app):
    from PySide6.QtCore import Qt

    from kram.core.model import PreviewItem, Recommendation, TransactionPreview
    from kram.qt.apply_dialog import ApplyDialog

    def preview(excluded):
        items = [PreviewItem("install", "virt-manager", "noarch", "5.1-1", "", "fedora", 700, 2000, "user")]
        recs = [Recommendation("(kvm or qemu)", ["virt-manager"], True, [] if excluded else ["kvm"], ["kvm", "qemu"],
                               size=None if excluded else 9000, count=3, exact=True),
                Recommendation("langpack", [], False, ["langpack"], ["langpack"], size=10, count=1)]
        if not excluded:
            items.append(PreviewItem("install", "kvm", "x86_64", "1-1", "", "fedora", 50, 9000, "weak"))
        return TransactionPreview(items, [], 100, 11000 - 9000 * excluded, recs)

    asked = []
    dlg = ApplyDialog(preview(False), {"op": "transaction", "install": ["virt-manager.noarch"]},
                      resolve=lambda req, done, failed: (asked.append(req), done(preview(True))))
    assert dlg.recs.topLevelItemCount() == 2  # the direct one, then "Recommended by dependencies"
    item = dlg.recs.topLevelItem(0)
    assert item.text(0) == "kvm" and item.text(2) == "+8.8 kB, 3 packages"
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert asked[-1]["exclude_weak"] == ["kvm", "qemu"]
    assert dlg.request["exclude_weak"] == ["kvm", "qemu"]
    item = dlg.recs.topLevelItem(0)
    assert item.checkState(0) == Qt.CheckState.Unchecked and item.text(0) == "kvm or qemu"
    assert "exclude_from_weak=kvm,qemu" in dlg.cmd.toPlainText()
    item.setCheckState(0, Qt.CheckState.Checked)
    assert "exclude_weak" not in asked[-1]

    # the equivalent command follows the checkbox, and survives a new resolve
    assert "--downloadonly" not in dlg.cmd.toPlainText()
    dlg.download_only.setChecked(True)
    assert "--downloadonly" in dlg.cmd.toPlainText()
    dlg.recs.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    assert "--downloadonly" in dlg.cmd.toPlainText()
    assert "download_only" not in asked[-1]  # the preview still resolves the whole transaction
    dlg.download_only.setChecked(False)
    assert "--downloadonly" not in dlg.cmd.toPlainText()



@pytest.mark.feature(Feature.DIALOG_APPLY_SKIPPED, front="qt")
def test_apply_dialog_shows_the_skipped_changes(app):
    from kram.core.model import PreviewItem, TransactionPreview
    from kram.qt.apply_dialog import ApplyDialog

    why = ("Problem: package ffmpeg-9.0.2-4.fc45.x86_64 from rpmfusion-free-updates requires ffmpeg-libs(x86-64) = "
           "9.0.2-4.fc45, but none of the providers can be installed\n"
           "  - nothing provides liboapv.so.11()(64bit) needed by ffmpeg-libs-9.0.2-4.fc45.x86_64")
    request = {"op": "transaction", "upgrade": ["ffmpeg.x86_64"]}

    # nothing left: say why, and nothing to apply
    dlg = ApplyDialog(TransactionPreview([], [], 0, 0, skipped=[why]), request)
    assert not dlg.ok.isEnabled()
    assert not dlg.skipped_label.isHidden() and "None of" in dlg.skipped_label.text()
    assert "liboapv.so.11" in dlg.skipped_text.toPlainText()

    # the rest of the transaction still runs
    item = PreviewItem("upgrade", "gjs", "x86_64", "1.90.1-2", "1.90.1-1", "updates", 100, 0, "user")
    dlg = ApplyDialog(TransactionPreview([item], [], 100, 0, skipped=[why]), request)
    assert dlg.ok.isEnabled()
    assert "left out" in dlg.skipped_label.text() and not dlg.skipped_text.isHidden()

    dlg = ApplyDialog(TransactionPreview([item], [], 100, 0), request)
    assert dlg.ok.isEnabled() and dlg.skipped_label.isHidden() and dlg.skipped_text.isHidden()


@pytest.mark.feature(Feature.DIALOG_APPLY_COMMAND, front="qt")
@pytest.mark.feature(Feature.DIALOG_APPLY_DOWNLOAD_ONLY, front="qt")
def test_apply_dialog_shows_the_command_which_download_only_changes(app):
    from kram.core.model import PreviewItem, TransactionPreview
    from kram.qt.apply_dialog import ApplyDialog

    item = PreviewItem("install", "virt-manager", "noarch", "5.1-1", "", "fedora", 700, 2000, "user")
    dlg = ApplyDialog(TransactionPreview([item], [], 700, 2000),
                      {"op": "transaction", "install": ["virt-manager.noarch"]})
    assert dlg.cmd.isReadOnly() and "virt-manager" in dlg.cmd.toPlainText()
    assert "--downloadonly" not in dlg.cmd.toPlainText() and "download_only" not in dlg.review.result()
    assert dlg.download_only.text() == "Download packages only"
    dlg.download_only.click()
    assert "--downloadonly" in dlg.cmd.toPlainText() and dlg.review.result()["download_only"] is True


@pytest.mark.feature(Feature.DIALOG_APPLY_RECOMMENDATIONS, front="qt")
def test_apply_dialog_resolves_again_without_an_unticked_recommendation(app):
    from PySide6.QtCore import Qt

    from kram.core.model import PreviewItem, Recommendation, TransactionPreview
    from kram.qt.apply_dialog import ApplyDialog

    def preview(with_kvm: bool) -> TransactionPreview:
        items = [PreviewItem("install", "virt-manager", "noarch", "5.1-1", "", "fedora", 700, 2000, "user")]
        if with_kvm:
            items.append(PreviewItem("install", "kvm", "x86_64", "1-1", "", "fedora", 50, 9000, "weak"))
        recs = [Recommendation("kvm", ["virt-manager"], True, ["kvm"] if with_kvm else [], ["kvm"], size=9000,
                               count=1, exact=True)]
        return TransactionPreview(items, [], 100, 11000, recs)

    waiting = []
    dlg = ApplyDialog(preview(True), {"op": "transaction", "install": ["virt-manager"]},
                      resolve=lambda request, done, failed: waiting.append((request, done)))
    rec = dlg.recs.topLevelItem(0)
    assert rec.checkState(0) == Qt.CheckState.Checked and dlg.ok.isEnabled()
    rec.setCheckState(0, Qt.CheckState.Unchecked)
    assert waiting[-1][0]["exclude_weak"] == ["kvm"] and not dlg.ok.isEnabled()
    waiting[-1][1](preview(False))
    assert dlg.ok.isEnabled() and dlg.review.result()["exclude_weak"] == ["kvm"]


def test_apply_dialog_explains_a_group_whose_packages_are_in_place(app):
    """Installing a group whose packages are all installed only records it: the review says so instead of showing
    just the group and "0 B"."""
    from kram.core.model import PreviewGroup, PreviewItem, TransactionPreview
    from kram.qt.apply_dialog import ApplyDialog

    request = {"op": "transaction", "group_install": ["guest-agents"]}
    group = PreviewGroup("install", "guest-agents", "Guest Agents")
    dlg = ApplyDialog(TransactionPreview([], [], 0, 0, groups=[group]), request)
    assert dlg.ok.isEnabled() and dlg.skipped_label.isHidden()
    assert not dlg.note.isHidden() and "already installed" in dlg.note.text()
    gone = ApplyDialog(TransactionPreview([], [], 0, 0, groups=[PreviewGroup("remove", "x", "X")]), request)
    assert "records the group as removed" in gone.note.text()
    item = PreviewItem("install", "open-vm-tools", "x86_64", "13-1", "", "fedora", 100, 0, "group")
    dlg = ApplyDialog(TransactionPreview([item], [], 100, 0, groups=[group]), request)
    assert dlg.note.isHidden()  # packages to show: nothing to explain

@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE, front="qt")
@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_COMMAND, front="qt")
@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_RECOMMENDATIONS, front="qt")
def test_install_dialog(app, monkeypatch):
    import time

    from PySide6.QtCore import Qt

    from kram.backends.dnf import local_rpm
    from kram.core.local_rpm import LocalRpm, Signature
    from kram.core.model import LocalTarget, PreviewItem, Recommendation, Requirement, TransactionPreview
    from kram.qt import install_dialog

    rpm = LocalRpm("/tmp/tool-2.0-1.x86_64.rpm", "ab" * 32, 1000, "tool", None, "2.0", "1", "x86_64", "A tool",
                   "Does things.", "", "MIT", "", "", 0, 5000, False, ["bash"], ["helper"], [], [], ["tool"], [], [],
                   ["/usr/bin/tool"], [], "", Signature("nokey", "dbfcf71c6d9f90a6"))
    monkeypatch.setattr(local_rpm, "read", lambda path: rpm)

    def preview(excluded):
        items = [PreviewItem("upgrade", "tool", "x86_64", "2.0-1", "1.0-1", "@commandline", 1000, 5000, "user")]
        rec = Recommendation("helper", ["tool"], True, [] if excluded else ["helper"], ["helper"], size=10, count=1)
        if not excluded:
            items.append(PreviewItem("install", "helper", "x86_64", "1-1", "", "fedora", 50, 10, "weak"))
        return TransactionPreview(items, [], 50, 4000, [rec])

    calls = []

    class Catalog:
        def open_local(self, path):
            calls.append(("open", path))
            return LocalTarget("upgrade", "1.0-1", "", "", {
                "requires": [Requirement("bash", ["bash"], ["bash"]), Requirement("libgone.so.1", [], [])],
                "recommends": [Requirement("helper", [], ["helper"])], "suggests": []})

        def resolve_local(self, path, action, exclude, sizes=True):
            calls.append(("resolve", action, exclude))
            return preview(bool(exclude))

        def forget_local(self):
            calls.append(("forget",))

    class Dnf:  # runs everything at once, like the dnf thread would, only synchronously
        def submit(self, fn, done, failed=None):
            done(fn())

    class Helper:
        busy = False

    requests = []

    class Progress:
        def __init__(self, helper, request, title, parent):
            requests.append(request)
            self.ok = True

        def exec(self):
            return 0

        def deleteLater(self):
            pass
    monkeypatch.setattr(install_dialog, "ProgressDialog", Progress)

    dlg = install_dialog.InstallDialog(rpm.path, Catalog(), Dnf(), Helper(), marks=3)
    deadline = time.monotonic() + 10
    while dlg.rpm is None and time.monotonic() < deadline:  # the file is read on a thread of its own
        app.processEvents()
    assert dlg.install.text() == "Upgrade" and dlg.install.isEnabled()
    notes = dlg.notes_text()
    assert "1.0-1 to 2.0-1" in notes and "dbfcf71c6d9f90a6" in notes and "3 changes marked" in notes
    assert "Also changes 1 more package" in dlg.sizes.text()
    deps = dlg.deps.toPlainText()
    assert "bash — installed: bash" in deps and "libgone.so.1 — unavailable" in deps
    assert "helper — will be installed: helper" in deps

    dlg.recs.tree.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    assert calls[-1] == ("resolve", "install", ["helper"])
    assert "helper — not installed" in dlg.deps.toPlainText()  # unchecked: no longer part of the transaction
    assert dlg.cmd.text() == "sudo dnf5 install --setopt=exclude_from_weak=helper /tmp/tool-2.0-1.x86_64.rpm"
    dlg.install.click()
    assert requests == [{"op": "local_install", "path": rpm.path, "sha256": rpm.sha256, "action": "install",
                         "exclude_weak": ["helper"]}]
    assert dlg.result() == install_dialog.QDialog.Accepted and dlg.changed_system and calls[-1] == ("forget",)


@pytest.mark.feature(Feature.DIALOG_PROGRESS, front="qt")
def test_progress_counts_packages_not_rpm_steps(app):
    """A reinstall is two rpm steps (install the copy, erase the old one): one package, and no "Removing"."""
    from types import SimpleNamespace

    from kram.core.mainloop import Signal
    from kram.qt.progress_dialog import ProgressDialog

    client = SimpleNamespace(event=Signal(), failed=Signal())
    dlg = ProgressDialog(client, {"op": "local_install"}, "Installing tool")
    client.request = lambda _request: True
    dlg.progress.start()
    nevra = "tool-1.0-1.x86_64"
    for ev in [{"event": "resolved", "items": [{"action": "Reinstall", "nevra": nevra},
                                               {"action": "Replaced", "nevra": nevra}]},
               {"event": "rpm", "step": "element", "index": 0, "count": 2, "nevra": nevra},
               {"event": "rpm", "step": "install", "nevra": nevra, "done": 0, "total": 10},
               {"event": "rpm", "step": "element", "index": 1, "count": 2, "nevra": nevra},
               {"event": "rpm", "step": "remove", "nevra": nevra, "done": 0, "total": 10}]:
        client.event.emit(ev)
    log = dlg.log.toPlainText()
    assert "reinstall  tool-1.0-1" in log and "old copy  tool-1.0-1" in log and "Replaced" not in log
    assert "Installing tool-1.0-1.x86_64" in log and "Cleaning up the old copy of tool-1.0-1.x86_64" in log
    assert "Removing" not in log
    assert dlg.bar_label.text() == "Installation: package 1 of 1"
    client.event.emit({"event": "done", "ok": True})
    assert dlg.bar.value() == dlg.bar.maximum()


@pytest.mark.feature(Feature.DIALOG_PROGRESS_CANCEL_DOWNLOAD, front="qt")
def test_progress_cancels_while_downloading_and_not_once_rpm_runs(app):
    from types import SimpleNamespace

    from kram.core.mainloop import Signal
    from kram.qt.progress_dialog import ProgressDialog

    cancels = []
    client = SimpleNamespace(event=Signal(), failed=Signal(), request=lambda _request: True,
                             cancel=lambda: cancels.append(1))
    dlg = ProgressDialog(client, {"op": "transaction"}, "Applying changes")
    dlg.progress.start()
    assert not dlg.cancel_button.isHidden() and dlg.cancel_button.isEnabled()
    assert not dlg.close_button.isEnabled()
    client.event.emit({"event": "download", "id": 1, "name": "a", "done": 50, "total": 100})
    dlg.cancel_button.click()
    assert cancels == [1] and not dlg.cancel_button.isEnabled() and dlg.stage.text() == "Cancelling…"
    dlg.reject()  # Esc: still refused until the helper has stopped
    assert dlg.running
    client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "cancelled", "params": {},
                       "error": "Cancelled. Nothing was changed."})
    assert "Cancelled." in dlg.stage.text() and "Nothing was changed." in dlg.stage.text()
    assert dlg.close_button.isEnabled() and not dlg.ok
    assert all(w.isHidden() for w in (dlg.bar_label, dlg.bar, dlg.cancel_button))
    assert dlg.log.toPlainText().splitlines()[-1].endswith("Cancelled. Nothing was changed.")
    dlg.progress.stop()

    rpm = ProgressDialog(client, {"op": "transaction"}, "Applying changes")
    rpm.progress.start()
    client.event.emit({"event": "rpm", "step": "prepare"})
    assert not rpm.cancel_button.isEnabled()
    rpm.progress.stop()
    # Reload too, while the metadata downloads
    cancels.clear()
    refresh = ProgressDialog(client, {"op": "refresh"}, "Refreshing metadata")
    assert not refresh.cancel_button.isHidden() and refresh.cancel_button.isEnabled()
    refresh.progress.start()
    refresh.cancel_button.click()
    assert cancels == [1] and not refresh.cancel_button.isEnabled()
    client.event.emit({"event": "done", "ok": False, "stage": "cancelled", "key": "refresh_cancelled", "params": {},
                       "error": "Cancelled. Repositories that were not refreshed keep the metadata they had."})
    assert "Repositories that were not refreshed keep the metadata they had." in refresh.stage.text()
    refresh.progress.stop()
    clean = ProgressDialog(client, {"op": "clean_cache", "target": "dnf_metadata"}, "Cleaning")
    assert clean.cancel_button.isHidden()
    # shown only for the update sources that follow, while the helper's part cannot be stopped: off, never a button
    # that looks usable and does nothing
    check = SimpleNamespace(command="check", ok=True, started_text=lambda: "Checking…", names=[])
    shown = ProgressDialog(client, {"op": "copr"}, "COPR", sources=SimpleNamespace(jobs=[check], start=lambda _p: None))
    assert not shown.cancel_button.isHidden() and not shown.cancel_button.isEnabled()


@pytest.mark.feature(Feature.DIALOG_WHATS_NEW, front="qt")
def test_whats_new_dialog(app):
    import kram
    from kram.core.releases import Release
    from kram.qt.whats_new import WhatsNewDialog

    dlg = WhatsNewDialog([Release(kram.__version__, "2026-11-10", ["Intro."], ["One", "Two"]),
                          Release("0.0.1", "2026-01-01", [], ["First"])])
    text = dlg.text.toPlainText()
    assert f"{kram.__version__} — 2026-11-10 (this version)" in text and "Two" in text and "0.0.1" in text
    empty = WhatsNewDialog([])
    assert "not available" in empty.text.toPlainText()


@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_CHECK, front="qt")
@pytest.mark.feature(Feature.DIALOG_INSTALL_FILE_FILES, front="qt")
def test_install_dialog_checks_the_installed_files_before_a_reinstall(app, monkeypatch):
    import time
    from types import SimpleNamespace

    from kram.app import install
    from kram.backends.dnf import local_rpm
    from kram.core.local_rpm import LocalRpm, Signature, VerifyResult
    from kram.core.model import LocalTarget, PreviewItem, TransactionPreview
    from kram.qt import install_dialog

    rpm = LocalRpm("/tmp/tool-2.0-1.x86_64.rpm", "ab" * 32, 1000, "tool", None, "2.0", "1", "x86_64", "A tool",
                   "Does things.", "", "MIT", "", "", 0, 5000, False, [], [], [], [], ["tool"], [], [],
                   ["/usr/bin/tool"], [], "", Signature("ok", "dbfcf71c6d9f90a6", "Fedora"))
    monkeypatch.setattr(local_rpm, "read", lambda path: rpm)
    started = []
    monkeypatch.setattr(install.proc, "run",
                        lambda cmd, post, env, done: started.append(done) or SimpleNamespace(kill=lambda: None))
    monkeypatch.setattr(local_rpm, "parse_verify",
                        lambda out: VerifyResult(changed=[("/etc/tool.conf", "5T", True)], missing=["/usr/bin/tool"]))

    class Catalog:
        def open_local(self, path):
            return LocalTarget("reinstall", "2.0-1", "", "", {"requires": [], "recommends": [], "suggests": []})

        def resolve_local(self, path, action, exclude, sizes=True):
            items = [PreviewItem("reinstall", "tool", "x86_64", "2.0-1", "2.0-1", "@commandline", 1000, 5000, "user")]
            return TransactionPreview(items, [], 0, 0)

        def forget_local(self):
            pass

    class Dnf:
        def submit(self, fn, done, failed=None):
            done(fn())

    class Helper:
        busy = False

    dlg = install_dialog.InstallDialog(rpm.path, Catalog(), Dnf(), Helper())
    deadline = time.monotonic() + 10
    while not started and time.monotonic() < deadline:  # the file is read on a thread of its own
        app.processEvents()
    assert "Checking the installed files" in dlg.status.text() and not dlg.install.isEnabled()
    started[0](1, "whatever", "")  # rpm -V has answered
    assert dlg.install.isEnabled() and dlg.install.text() == "Reinstall"
    assert dlg.repairs.toPlainText() == ("Missing: /usr/bin/tool\nChanged (contents, modification time): "
                                         "/etc/tool.conf — a configuration file")
    assert "2 installed files are missing or changed (see the Files tab)." in dlg.notes_text()
    files = dlg.files
    files._rebuild()  # the tree is built when the tab is shown
    assert files.tree_mode and not files.notice.isVisible() and files.count.text() == "1 file"
    usr = files.tree_model.index(0, 0)
    assert usr.data() == "usr" and files.tree_model.index(0, 0, files.tree_model.index(0, 0, usr)).data() == "tool"
    files.tree_mode = False  # kept as the main window's Files tab keeps it
    assert files.flat_model.index(0, 0).data() == "/usr/bin/tool"
    dlg.reject()
    from kram.app.files import FILES_VIEW_KEY
    from kram.core.settings import store as settings
    assert settings.get(FILES_VIEW_KEY) == "list"
    dlg.deleteLater()
