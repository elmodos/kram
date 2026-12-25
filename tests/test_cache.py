"""Counting the package caches and cleaning PackageKit's, on a fake tree."""
import io
import json
import os
import shutil

import pytest

from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)

pytest.importorskip("libdnf5")

from kram.app.ports import RecordingUi
from kram.backends import system_backend
from kram.backends.dnf import cache as dnf_cache
from kram.core import cache
from kram.helper import kram_helper as helper


def write(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


@pytest.fixture
def packagekit(tmp_path, monkeypatch):
    root = tmp_path / "PackageKit"
    write(root / "44/metadata/fedora-1/packages/a.rpm", 100)
    write(root / "44/metadata/fedora-1/packages/b.rpm", 20)
    write(root / "44/metadata/fedora-1/repodata/primary.xml.zst", 7)
    write(root / "43/metadata/updates-2/packages/old.rpm", 3)
    (root / "44/metadata/fedora-1/packages/link.rpm").symlink_to(tmp_path / "outside.rpm")
    write(tmp_path / "outside.rpm", 5)
    monkeypatch.setattr(helper, "PACKAGEKIT_CACHE", str(root))
    monkeypatch.setattr(helper, "OFFLINE_MARKERS", (str(tmp_path / "system-update"),))
    monkeypatch.setattr(helper, "_bus_call", lambda *_args: None)
    monkeypatch.setattr(helper, "_proto", io.StringIO())
    return root


def events():
    return [json.loads(line) for line in helper._proto.getvalue().splitlines()]


def test_scan_dnf_separates_packages_from_metadata(tmp_path):
    write(tmp_path / "fedora-1/packages/a.rpm", 10)
    write(tmp_path / "fedora-1/repodata/primary.xml.zst", 4)
    write(tmp_path / "fedora-1/solv/fedora.solv", 2)
    write(tmp_path / "temporary_files.toml", 1)
    assert dnf_cache.scan_dnf(str(tmp_path)) == (cache.Usage(10, 1), cache.Usage(7, 3))


def test_a_missing_cache_is_not_an_empty_one(tmp_path):
    assert dnf_cache.scan_dnf(str(tmp_path / "none")) == (None, None)
    assert dnf_cache.scan_tree(str(tmp_path / "none")) is None
    assert dnf_cache.scan_tree(str(tmp_path)) == cache.Usage()


def test_packagekit_counts_only_what_cleaning_removes(packagekit):
    assert dnf_cache.scan_packagekit() == cache.Usage(123, 3)


def test_packagekit_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "PACKAGEKIT_CACHE", str(tmp_path / "none"))
    assert dnf_cache.scan_packagekit() is None


def test_clean_keeps_metadata_and_symlinks(packagekit, tmp_path):
    helper.clean_packagekit()
    assert helper.packagekit_rpms() == []
    assert (packagekit / "44/metadata/fedora-1/repodata/primary.xml.zst").exists()
    assert (packagekit / "44/metadata/fedora-1/packages/link.rpm").is_symlink()
    assert (tmp_path / "outside.rpm").exists()
    assert events()[-1] == {"event": "done", "ok": True}
    assert events()[0]["params"] == {"count": 3}


def test_prepared_offline_update_blocks_cleaning(packagekit, tmp_path):
    (tmp_path / "system-update").symlink_to("/nonexistent")  # a dangling link still means "prepared"
    assert helper.packagekit_blocker() == "offline"
    helper.clean_packagekit()
    assert len(helper.packagekit_rpms()) == 3
    assert events() == [{"event": "done", "ok": False, "stage": "packagekit", "reason": "offline",
                         "error": "PackageKit's cache is in use: offline"}]


@pytest.mark.parametrize(("owned", "transactions", "expected"), [
    (None, None, None),                      # no system bus
    ("b false", None, None),                 # the daemon is not running: it must not be started by asking
    ("b true", "ao 0", None),
    ("b true", 'ao 1 "/1_abc"', "transaction"),
    ("b true", None, "transaction"),         # running, but it does not answer: assume it is busy
])
def test_packagekit_transaction(packagekit, monkeypatch, owned, transactions, expected):
    calls = []

    def bus(*args):
        calls.append(args)
        return owned if args[3] == "NameHasOwner" else transactions
    monkeypatch.setattr(helper, "_bus_call", bus)
    assert helper.packagekit_blocker() == expected
    assert len(calls) == (2 if owned == "b true" else 1)


@pytest.mark.feature(Feature.DIALOG_CLEANUP, front="qt")
@pytest.mark.feature(Feature.DIALOG_CLEANUP_CACHES, front="qt")
def test_dialog_shows_the_report(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from kram.qt import cache_dialog

    QApplication.instance() or QApplication([])

    class Inline:
        def submit(self, fn, on_done, on_error=None):
            on_done(fn())

    report = cache.CacheReport(cache.Usage(), cache.Usage(5, 2), None, cache.Usage(2048, 2), "offline",
                               "/var/cache/libdnf5", "/home/u/.cache/libdnf5")
    monkeypatch.setattr(system_backend(), "measure_caches", lambda: report)
    dlg = cache_dialog.CacheDialog(Inline(), lambda _target: None)
    rows = dlg.rows
    assert not rows["dnf_packages"].button.isEnabled()  # empty
    assert rows["dnf_metadata"].button.isEnabled()      # usable even when empty, here not
    assert rows["user"].frame.isHidden()                # this system has no such cache
    assert rows["user"].separator.isHidden()
    assert rows["dnf_packages"].separator.isHidden()    # no line above the first row
    assert not rows["packagekit"].separator.isHidden()
    assert not rows["packagekit"].button.isEnabled()    # an offline update is prepared
    assert rows["packagekit"].files.text() == "2 files"
    assert not dlg.note.isHidden()
    # the path says where the files are, the link opens a folder that exists
    assert "/var/cache/libdnf5/*/packages</a>" in rows["dnf_packages"].path.text()
    assert "href='file:///var/cache/libdnf5'" in rows["dnf_packages"].path.text()
    assert rows["dnf_packages"].path.openExternalLinks()


def test_dialog_shrinks_with_wrapped_text_and_scrolls(monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel

    from kram.qt import cache_dialog

    app = QApplication.instance() or QApplication([])

    class Later:  # as the real thread does: the numbers arrive after the window has appeared
        pending = None

        def submit(self, fn, on_done, on_error=None):
            self.pending = lambda: on_done(fn())

    def settle():
        for _ in range(5):
            app.processEvents()

    usage = cache.Usage(3 << 30, 467)
    report = cache.CacheReport(usage, usage, usage, usage, None, "/var/cache/libdnf5", "/home/someone/.cache/libdnf5")
    monkeypatch.setattr(system_backend(), "measure_caches", lambda: report)
    dnf = Later()
    dlg = cache_dialog.CacheDialog(dnf, lambda _target: None)
    dlg.show()
    settle()
    dnf.pending()
    settle()

    assert dlg.scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    narrowest = dlg.minimumSizeHint().width()
    assert narrowest < 600
    dlg.resize(narrowest, 180)
    settle()
    content = dlg.scroll.widget()
    assert content.width() <= dlg.scroll.viewport().width()     # nothing is cut off on the right
    assert dlg.scroll.verticalScrollBar().maximum() > 0         # the rest scrolls
    for label in content.findChildren(QLabel):
        if label.wordWrap() and label.text():
            assert label.height() >= label.heightForWidth(label.width()), label.text()


def test_locations_open_real_folders(monkeypatch):
    monkeypatch.setattr(helper, "PACKAGEKIT_CACHE", "/var/cache/PackageKit")
    report = cache.CacheReport(None, None, None, None, None, "/var/cache/libdnf5", "/home/u/.cache/libdnf5")
    locations = report.locations()
    assert locations["user"] == ("/home/u/.cache/libdnf5", "/home/u/.cache/libdnf5")
    assert locations["packagekit"] == ("/var/cache/PackageKit/*/metadata/*/packages", "/var/cache/PackageKit")
    assert not any("*" in folder for _shown, folder in locations.values())


def test_a_single_packagekit_release_is_named_in_the_path(packagekit):
    assert dnf_cache.packagekit_release() == ""  # the fixture has 43 and 44
    shutil.rmtree(packagekit / "43")
    assert dnf_cache.packagekit_release() == "44"
    report = cache.CacheReport(None, None, None, None, None, "/d", "/u", "44")
    metadata = str(packagekit / "44/metadata")
    assert report.locations()["packagekit"] == (f"{metadata}/*/packages", metadata)


def test_packagekit_release_without_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(helper, "PACKAGEKIT_CACHE", str(tmp_path / "none"))
    assert dnf_cache.packagekit_release() == ""


# ---------------------------------------------------------------- leftover configuration files

from kram.backends.dnf import leftovers as dnf_leftovers  # noqa: E402
from kram.core import leftovers  # noqa: E402


@pytest.fixture
def etc(tmp_path):
    (tmp_path / "ssh").mkdir()
    (tmp_path / "ssh" / "sshd_config").write_text("Port 22\n")
    (tmp_path / "ssh" / "sshd_config.rpmnew").write_text("Port 22\nUsePAM yes\n")
    (tmp_path / "yum.repos.d").mkdir()
    (tmp_path / "yum.repos.d" / "fedora.repo.rpmsave").write_text("[fedora]\n")
    (tmp_path / "app.conf").write_text("b\n")
    (tmp_path / "app.conf.rpmsave").write_text("a\n")
    (tmp_path / "linked.rpmsave").symlink_to(tmp_path / "app.conf")
    (tmp_path / "closed").mkdir()
    (tmp_path / "closed" / "x.rpmnew").write_text("")
    (tmp_path / "plain.conf").write_text("")
    return tmp_path


def test_the_search_finds_rpms_copies_and_counts_what_it_cannot_read(etc, monkeypatch):
    scandir = os.scandir

    def closed(path):  # what a folder of mode 0750 is for a normal user (the tests may run as root)
        if str(path).endswith("closed"):
            raise PermissionError(13, "Permission denied", str(path))
        return scandir(path)
    monkeypatch.setattr(os, "scandir", closed)
    files, unreadable = helper.find_leftover_files(str(etc))
    assert [(os.path.relpath(f["path"], etc), f["current"]) for f in files] == [
        ("app.conf.rpmsave", True), ("ssh/sshd_config.rpmnew", True), ("yum.repos.d/fedora.repo.rpmsave", False)]
    assert unreadable == 1


def test_leftovers_are_told_apart(etc, monkeypatch):
    (etc / "closed" / "x.rpmnew").unlink()
    monkeypatch.setattr(dnf_leftovers, "file_owners", lambda paths: {p: "openssh-server" for p in paths if "ssh" in p})
    report = dnf_leftovers.scan(str(etc))
    kinds = {os.path.relpath(f.path, etc): (f.kind, f.package) for f in report.files}
    assert kinds == {"app.conf.rpmsave": (leftovers.Kind.SAVED, ""),
                     "ssh/sshd_config.rpmnew": (leftovers.Kind.NEW, "openssh-server"),
                     "yum.repos.d/fedora.repo.rpmsave": (leftovers.Kind.ORPHAN, "")}
    new = next(f for f in report.files if f.kind is leftovers.Kind.NEW)
    assert new.current == str(etc / "ssh" / "sshd_config") and new.comparable
    assert "+UsePAM yes" in leftovers.diff(new).splitlines()
    assert not next(f for f in report.files if f.kind is leftovers.Kind.ORPHAN).comparable


def test_the_helper_deletes_only_unowned_leftovers_in_etc(etc):
    root = str(etc)
    ok = str(etc / "app.conf.rpmsave")
    assert helper.check_leftover(ok, lambda _p: None, root) == ok
    for bad, error in ((str(etc / "app.conf"), "not a leftover"), ("/tmp/x.rpmsave", "not a leftover"),
                       (f"{root}/ssh/../app.conf.rpmsave", "not a plain path"),
                       (str(etc / "linked.rpmsave"), "not a plain path"),
                       (str(etc / "gone.rpmsave"), "gone.rpmsave"), (42, "not a leftover")):
        with pytest.raises(helper.ProtocolError, match=error):
            helper.check_leftover(bad, lambda _p: None, root)
    with pytest.raises(helper.ProtocolError, match="belongs to the package rpm"):
        helper.check_leftover(ok, lambda _p: "rpm", root)


def leftover_dialog(monkeypatch, report, helper_fn):
    pytest.importorskip("PySide6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from kram.qt import cache_dialog

    QApplication.instance() or QApplication([])

    class Inline:
        def submit(self, fn, on_done, on_error=None):
            on_done(fn())

    monkeypatch.setattr(system_backend(), "measure_caches", lambda: cache.CacheReport(None, None, None, None, None))
    monkeypatch.setattr(system_backend(), "find_leftovers", lambda: report)
    return cache_dialog, cache_dialog.CacheDialog(Inline(), lambda _target, _done: None,
                                                  helper=lambda r, t, done: done(helper_fn(r, t)))


K = leftovers.Kind
REPORT = leftovers.LeftoverReport([
    leftovers.Leftover("/etc/ssh/sshd_config.rpmnew", 10, 0, K.NEW, "openssh-server"),
    leftovers.Leftover("/etc/yum.repos.d/fedora.repo.rpmsave", 10, 0, K.ORPHAN),
    leftovers.Leftover("/etc/yum.repos.d/chrome.repo.rpmsave", 10, 0, K.ORPHAN),
], 3)


@pytest.mark.feature(Feature.DIALOG_CLEANUP_LEFTOVERS, front="qt")
def test_dialog_lists_the_leftovers(monkeypatch):
    _module, dlg = leftover_dialog(monkeypatch, REPORT, lambda _r, _t: None)
    assert "3 files found. 3 folders only root can read were not searched." == dlg.leftovers_status.text()
    assert not dlg.search_root_btn.isHidden() and dlg.delete_unused_btn.isEnabled()
    assert dlg._leftover_column.count() == 3
    assert "openssh-server" in dlg.describe(REPORT.files[0])


def test_dialog_without_leftovers(monkeypatch):
    _module, dlg = leftover_dialog(monkeypatch, leftovers.LeftoverReport([], 0), lambda _r, _t: None)
    assert dlg.leftovers_status.text() == "Nothing found."
    assert dlg.search_root_btn.isHidden() and not dlg.delete_unused_btn.isEnabled()


@pytest.mark.feature(Feature.DIALOG_CLEANUP_DELETE_UNUSED, front="qt")
def test_delete_unused_asks_then_runs_the_helper(monkeypatch):
    requests = []
    _module, dlg = leftover_dialog(monkeypatch, REPORT, lambda r, _t: requests.append(r) or {"ok": True})

    dlg.cleanup._ui = RecordingUi(["delete"])
    dlg.delete_unused_btn.click()
    assert requests == [{"op": "remove_leftovers", "paths": ["/etc/yum.repos.d/fedora.repo.rpmsave",
                                                             "/etc/yum.repos.d/chrome.repo.rpmsave"]}]
    assert [f.path for f in dlg.leftovers.files] == ["/etc/ssh/sshd_config.rpmnew"]
    assert not dlg.delete_unused_btn.isEnabled()


@pytest.mark.feature(Feature.DIALOG_CLEANUP_SEARCH_ALL, front="qt")
def test_search_as_root_replaces_the_list(monkeypatch):
    found = [{"path": "/etc/firewalld/firewalld.conf.rpmnew", "size": 1, "mtime": 0, "current": True}]
    module, dlg = leftover_dialog(monkeypatch, REPORT, lambda r, _t: {"ok": True, "files": found, "unreadable": 0})
    monkeypatch.setattr(dnf_leftovers, "file_owners", lambda paths: {p: "firewalld" for p in paths})
    dlg.search_root_btn.click()
    assert [(f.path, f.kind, f.package) for f in dlg.leftovers.files] == [
        ("/etc/firewalld/firewalld.conf.rpmnew", K.NEW, "firewalld")]
    assert dlg.search_root_btn.isHidden()


def test_a_leftover_directory_swapped_for_a_symlink_is_not_followed(etc, tmp_path):
    (etc / "sub").mkdir()
    leftover = etc / "sub" / "app.conf.rpmsave"
    leftover.write_text("old")
    checked = helper.check_leftover(str(leftover), lambda _p: None, str(etc))
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "app.conf.rpmsave"
    victim.write_text("keep me")
    (etc / "sub").rename(tmp_path / "moved")  # after the check, the directory is replaced by a link
    (etc / "sub").symlink_to(outside)
    with pytest.raises(OSError):
        helper._unlink_leftover(checked)
    assert victim.read_text() == "keep me"


def test_a_checked_leftover_is_deleted(etc):
    leftover = etc / "app.conf.rpmsave"
    checked = helper.check_leftover(str(leftover), lambda _p: None, str(etc))
    helper._unlink_leftover(checked)
    assert not leftover.exists() and (etc / "ssh" / "sshd_config").exists()


def test_clone_copies_everything_even_when_writes_are_short(tmp_path, monkeypatch):
    import hashlib
    data = os.urandom(3 << 20)
    src = tmp_path / "src.rpm"
    src.write_bytes(data)
    real_write = os.write
    def no_reflink(*_args):
        raise OSError("no reflink")
    monkeypatch.setattr(helper.fcntl, "ioctl", no_reflink)
    monkeypatch.setattr(helper.os, "write", lambda fd, buf: real_write(fd, bytes(buf)[: max(1, len(buf) // 2)]))
    work = tmp_path / "work"
    work.mkdir()
    fd = os.open(src, os.O_RDONLY)
    try:
        path, digest = helper.clone_file(fd, len(data), str(work))
    finally:
        os.close(fd)
    assert digest == hashlib.sha256(data).hexdigest()
    assert open(path, "rb").read() == data


def test_local_install_refuses_a_package_changed_after_the_review(tmp_path, monkeypatch):
    import hashlib
    rpm = tmp_path / "fish.rpm"
    rpm.write_bytes(b"reviewed")
    reviewed = hashlib.sha256(rpm.read_bytes()).hexdigest()
    rpm.write_bytes(b"swapped")
    work = tmp_path / "work"
    work.mkdir()
    goals = []
    monkeypatch.setenv("PKEXEC_UID", str(os.getuid()))  # as root (CI) the helper opens the file as its caller
    monkeypatch.setattr(helper, "private_workdir", lambda: str(work))
    monkeypatch.setattr(helper, "run_goal", lambda *args, **kwargs: goals.append(args))
    monkeypatch.setattr(helper, "_proto", io.StringIO())
    helper.local_install({"op": "local_install", "path": str(rpm), "sha256": reviewed})
    done = events()[-1]
    assert (done["event"], done["ok"], done["key"]) == ("done", False, "file_changed")
    assert not goals and not work.exists()


@pytest.mark.feature(Feature.DIALOG_CLEANUP_COMPARE, front="qt")
def test_compare_shows_the_two_files_as_a_coloured_diff(etc, monkeypatch):
    new = leftovers.Leftover(str(etc / "ssh" / "sshd_config.rpmnew"), 10, 0, K.NEW, "openssh-server")
    module, dlg = leftover_dialog(monkeypatch, leftovers.LeftoverReport([new], 0), lambda _r, _t: None)
    shown = []
    monkeypatch.setattr(module._DiffDialog, "exec", lambda diff: shown.append(diff))
    dlg.cleanup.compare(new)
    [diff] = shown
    assert "+UsePAM yes" in diff.view.toPlainText().splitlines()
    assert str(etc / "ssh" / "sshd_config") in diff.findChild(module.QLabel).text()
    diff._highlighter.rehighlight()  # Qt's highlighter colours the first text after a timer
    added = diff.view.document().findBlock(diff.view.toPlainText().index("+UsePAM"))
    colours = {f.format.foreground().color().name() for f in added.layout().formats()}
    assert colours and colours <= {"#1b7a1b", "#7fd67f"}  # green, in a light or a dark palette


def _scans_inline(monkeypatch):
    """The update sources' scans run at once, in the test's thread; the fake source's program imports Kram."""
    from pathlib import Path

    from kram.app.source_cleanup import SourceCleanup
    monkeypatch.setattr(SourceCleanup, "_start", lambda self, body, _source_id: body())
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))


@pytest.mark.feature(Feature.SOURCES_CLEANUP, front="qt")
def test_the_dialog_has_a_section_per_source_that_cleans_up(monkeypatch, source_checks):
    pytest.importorskip("PySide6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from kram.app.other_updates import OtherUpdates
    from kram.qt import cache_dialog

    QApplication.instance() or QApplication([])
    _scans_inline(monkeypatch)
    monkeypatch.setattr(system_backend(), "measure_caches", lambda: cache.CacheReport(None, None, None, None, None))
    monkeypatch.setattr(system_backend(), "find_leftovers", lambda: leftovers.LeftoverReport([], 0))
    ran = []

    class Inline:
        def submit(self, fn, on_done, on_error=None):
            on_done(fn())

    dlg = cache_dialog.CacheDialog(Inline(), lambda _target, _done: None, other=OtherUpdates(lambda fn: fn()),
                                   helper=lambda r, t, done, sources=None: ran.append((r, t, sources)))
    part = dlg.source_parts["fake"]
    assert part.status.text() == "1 item found, 1000 B." and part.selected.text() == "1 checked, 1000 B"
    [check] = part.checks.values()
    assert check.isChecked() and check.text() == "Old Platform 1" and part.clean.isEnabled()
    check.setChecked(False)
    assert not part.clean.isEnabled() and part.selected.text() == ""
    check.setChecked(True)
    part.clean.click()
    [(request, title, run)] = ran
    assert request is None and title == "Cleaning up Fake" and run.jobs[0].command == "cleanup"
    dlg.deleteLater()
