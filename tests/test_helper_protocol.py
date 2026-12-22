import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HELPER = Path(__file__).resolve().parent.parent / "kram" / "helper" / "kram_helper.py"


def talk(*lines: str) -> list[dict]:
    out = subprocess.run([sys.executable, "-I", str(HELPER), "--allow-non-root"],
                         input="".join(line + "\n" for line in lines), capture_output=True, text=True, timeout=30, check=False)
    return [json.loads(line) for line in out.stdout.splitlines()]


def test_ping():
    [ev] = talk('{"op": "ping"}')
    assert ev["ok"] is True


def test_rejects_bad_input():
    events = talk(
        '{"op": "transaction", "install": ["../etc/passwd"]}',
        '{"op": "transaction", "install": ["/usr/bin/foo"]}',
        '{"op": "transaction", "install": "fish"}',
        '{"op": "transaction"}',
        '{"op": "rm -rf"}',
        "not json",
        "[]",
        '{"op": "transaction", "downgrade": ["bash-5.0;rm"]}',
        '{"op": "transaction", "mark_user": [42]}',
        '{"op": "repo_set_enabled", "repos": {}}',
        '{"op": "repo_set_enabled", "repos": {"fedora; rm -rf /": true}}',
        '{"op": "repo_set_enabled", "repos": {"fedora": "yes"}}',
        '{"op": "copr", "action": "enable", "project": "owner/proj --hub=evil"}',
        '{"op": "copr", "action": "build", "project": "owner/proj"}',
        '{"op": "copr", "action": "enable", "project": "owner/proj", "hub": "evil.example/x"}',
        '{"op": "copr", "action": "enable", "project": "-y/x"}',
        '{"op": "copr", "action": "enable", "project": "owner/-x"}',
        '{"op": "copr", "action": "enable", "project": "owner/x", "hub": "-evil"}',
        '{"op": "repo_set_enabled", "repos": {"-fedora": true}}',
        '{"op": "transaction", "install": ["fish"], "exclude_weak": ["../etc/passwd"]}',
        '{"op": "transaction", "exclude_weak": ["qemu-kvm-core"]}',
        '{"op": "transaction", "install": ["fish"], "upgrade_all": "false"}',
        '{"op": "transaction", "install": ["fish"], "test": 1}',
        '{"op": "transaction", "install": ["fish"], "download_only": "yes"}',
        '{"op": "local_install", "path": "fish.rpm", "sha256": "' + "0" * 64 + '"}',
        '{"op": "local_install", "path": "/etc/shadow", "sha256": "' + "0" * 64 + '"}',
        '{"op": "local_install", "path": "/tmp/fish.rpm", "sha256": "' + "A" * 64 + '"}',
        '{"op": "local_install", "path": "/tmp/fish.rpm", "sha256": "' + "0" * 64 + '", "action": "remove"}',
        '{"op": "local_install", "path": "/tmp/fish.rpm", "sha256": "' + "0" * 64 + '", "exclude_weak": ["a/b"]}',
        '{"op": "clean_cache"}',
        '{"op": "clean_cache", "target": "/var/cache"}',
        '{"op": "clean_cache", "target": ["packagekit"]}',
        '{"op": "transaction", "group_install": ["-y"]}',
        '{"op": "transaction", "group_install": ["kde apps"]}',
        '{"op": "transaction", "group_remove": "kde-apps"}',
        '{"op": "transaction", "group_upgrade": ["@kde-apps"]}',
        '{"op": "transaction", "environment_install": ["env:kde-desktop-environment"]}',
        '{"op": "transaction", "environment_install_optional": ["--with-optional"]}',
        '{"op": "transaction", "group_install_optional": "kde-apps"}',
        '{"op": "transaction", "revert": [7, 8]}',
        '{"op": "transaction", "revert": ["7"]}',
        '{"op": "transaction", "revert": [true]}',
        '{"op": "transaction", "revert": [0]}',
        '{"op": "transaction", "revert": [7], "install": ["fish"]}',
        '{"op": "transaction", "revert": [7], "skip_unavailable": "yes"}',
        '{"op": "repo_remove"}',
        '{"op": "repo_remove", "repos": []}',
        '{"op": "repo_remove", "repos": "code"}',
        '{"op": "repo_remove", "repos": ["../../etc/passwd"]}',
        '{"op": "repo_remove", "repos": ["-code"]}',
        '{"op": "repo_remove", "repos": [7]}',
        '{"op": "remove_leftovers"}',
        '{"op": "remove_leftovers", "paths": []}',
        '{"op": "remove_leftovers", "paths": ["/etc/passwd"]}',
        '{"op": "remove_leftovers", "paths": ["/etc/x/../shadow.rpmsave"]}',
        '{"op": "remove_leftovers", "paths": ["/var/x.rpmsave"]}',
        '{"op": "mirrors"}',
        '{"op": "mirrors", "fastestmirror": "yes"}',
        '{"op": "mirrors", "pin": "updates"}',
        '{"op": "mirrors", "pin": {"repo": "-updates", "baseurl": null}}',
        '{"op": "mirrors", "pin": {"repo": "updates; rm", "baseurl": null}}',
        '{"op": "mirrors", "pin": {"baseurl": "https://mirror.example/fedora/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "https://mirror.example/fedora"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "ftp://mirror.example/fedora/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "file:///etc/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "https://user:pw@mirror.example/fedora/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "https://mirror.example/f/$releasever/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "https://mirror.example/a b/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": "https://mirror.example/f/?x=1/"}}',
        '{"op": "mirrors", "pin": {"repo": "updates", "baseurl": 7}}',
        '{"op": "mirrors", "pin": {"repo": "no-such-repo-anywhere", "baseurl": null}}',
        '{"op": "refresh", "repos": []}',
        '{"op": "refresh", "repos": "fedora"}',
        '{"op": "refresh", "repos": ["-fedora"]}',
        '{"op": "refresh", "repos": ["fedora; rm -rf /"]}',
        '{"op": "refresh", "repos": [7]}',
    )
    assert len(events) == 76
    assert all(ev["event"] == "done" and ev["ok"] is False and ev["stage"] == "protocol" for ev in events)


def test_refuses_non_root_without_flag():
    out = subprocess.run([sys.executable, "-I", str(HELPER)], input="", capture_output=True, text=True, timeout=30, check=False)
    if out.returncode == 0:  # running the suite as root
        return
    assert json.loads(out.stdout)["stage"] == "startup"


def _input_of(helper, text: str):
    """The helper's request input over a pipe that holds `text` and is then closed."""
    read, write = os.pipe()
    os.write(write, text.encode())
    os.close(write)
    return helper.Input(read), read


def test_question_waits_for_answer():
    """ask() must consume exactly one reply line and treat anything but a matching yes as no."""
    import io

    helper = _load_helper()
    helper._proto = io.StringIO()
    for reply, expected in [('{"op": "answer", "id": 1, "yes": true}', True),
                            ('{"op": "answer", "id": 2, "yes": true}', False),   # wrong id
                            ('{"op": "answer", "id": 1, "yes": "true"}', False),  # not a bool
                            ("garbage", False), ("", False)]:
        helper._input, fd = _input_of(helper, reply + "\n" if reply else "")
        try:
            assert helper.ask(1, kind="gpg_key") is expected
        finally:
            os.close(fd)
    assert '"question"' in helper._proto.getvalue()


def test_a_cancel_before_the_answer_is_kept_for_after_it():
    """The GUI's cancel may cross the question: ask() takes the answer that follows, and the request stops after."""
    import io

    helper = _load_helper()
    helper._proto = io.StringIO()
    helper._input, fd = _input_of(helper, '{"op": "cancel"}\n{"op": "answer", "id": 1, "yes": true}\n')
    helper._cancellable, helper._cancelled = True, False
    try:
        assert helper.ask(1, kind="gpg_key") is True
        assert helper.cancel_requested()
    finally:
        os.close(fd)


def test_the_download_callbacks_find_a_cancel_without_blocking():
    helper = _load_helper()
    read, write = os.pipe()
    try:
        helper._input = helper.Input(read)
        helper._cancellable, helper._cancelled = True, False
        assert not helper.cancel_requested()  # nothing has arrived: no wait
        os.write(write, b'{"op": "answer", "id": 3, "yes": false}\n{"op": "can')
        assert not helper.cancel_requested()  # half a line is no cancel yet
        os.write(write, b'cel"}\n')
        assert helper.cancel_requested() and helper.cancel_requested()  # it stays cancelled
        assert helper._input.readline() == '{"op": "answer", "id": 3, "yes": false}\n'  # the other line waits
        helper._cancellable, helper._cancelled = False, False
        os.write(write, b'{"op": "cancel"}\n')
        assert not helper.cancel_requested()  # once rpm runs, or between requests, a cancel is not looked for
        assert helper.is_cancel(helper._input.readline())
    finally:
        os.close(read)
        os.close(write)


def test_a_late_cancel_between_requests_is_ignored():
    events = talk('{"op": "cancel"}', '{"op": "ping"}', '{"op": "cancel"}')
    assert [ev["event"] for ev in events] == ["done"] and events[0]["ok"] is True


@pytest.mark.skipif(os.geteuid() == 0, reason="root passes the check")
def test_own_failures_carry_a_key_for_the_gui_to_translate():
    out = subprocess.run([sys.executable, "-I", str(HELPER)], input="", capture_output=True, text=True, timeout=30,
                         check=False, env={"LANG": "de_DE.UTF-8"})  # a locale that may not be installed: no crash
    [ev] = [json.loads(line) for line in out.stdout.splitlines()]
    assert ev == {"event": "done", "ok": False, "stage": "startup", "key": "not_root", "params": {},
                  "error": "The helper must run as root"}


def _load_helper():
    import importlib.util
    spec = importlib.util.spec_from_file_location("kram_helper_under_test", HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ClosedPipe:
    def write(self, _text):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        pass

    def close(self):  # closing flushes what is buffered: that fails too
        raise BrokenPipeError(32, "Broken pipe")


def test_emit_survives_a_closed_gui(monkeypatch):
    """rpm's callbacks call emit(): a write to a pipe the GUI closed must not raise into libdnf5, or the helper
    aborts in the middle of a transaction."""
    helper = _load_helper()
    monkeypatch.setattr(helper, "_proto", _ClosedPipe())
    monkeypatch.setattr(helper.os, "dup2", lambda *_args: None)  # the test runner's own fds stay as they are
    helper.emit("rpm", step="install")  # no exception
    assert helper._gui_gone
    helper.emit("done", ok=True)  # later events are dropped quietly


def test_guarded_callback_returns_its_default_with_a_closed_gui(monkeypatch):
    helper = _load_helper()
    monkeypatch.setattr(helper, "_proto", _ClosedPipe())
    monkeypatch.setattr(helper.os, "dup2", lambda *_args: None)

    @helper._guarded(7)
    def callback(*_args):
        raise ValueError("boom")

    assert callback(1) == 7


def test_helper_exits_cleanly_when_the_gui_closes_its_end():
    proc = subprocess.Popen([sys.executable, "-I", str(HELPER), "--allow-non-root"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    proc.stdin.write('{"op": "ping"}\n')
    proc.stdin.flush()
    assert json.loads(proc.stdout.readline())["ok"] is True
    proc.stdout.close()  # the GUI is gone; the next reply has nowhere to go
    proc.stdin.write('{"op": "ping"}\n')
    proc.stdin.close()
    assert proc.wait(30) == 0


def _goal_helper(monkeypatch, request_input: str):
    import io
    pytest.importorskip("libdnf5")
    helper = _load_helper()
    helper._proto = io.StringIO()
    helper.DownloadProgress, helper.RpmProgress, helper.KeyImport = helper._callbacks()
    helper._input, fd = _input_of(helper, request_input)
    monkeypatch.setattr(helper, "lock_holder", lambda: None)
    return helper, fd


def _events(helper) -> list[dict]:
    return [json.loads(line) for line in helper._proto.getvalue().splitlines()]


def test_a_download_aborted_for_a_cancel_ends_cancelled_and_runs_nothing(monkeypatch):
    helper, fd = _goal_helper(monkeypatch, '{"op": "cancel"}\n')

    def downloading(*_args):
        assert helper.cancel_requested()  # what DownloadProgress.progress asks, and then returns ABORT
        raise RuntimeError("Failed to download packages")  # libdnf5's error for the aborted download
    monkeypatch.setattr(helper, "_resolve_and_download", downloading)
    try:
        helper.run_goal(lambda base: None, test=False, download_only=False)
    finally:
        os.close(fd)
    assert _events(helper) == [{"event": "done", "ok": False, "stage": "cancelled", "key": "cancelled", "params": {},
                                "error": "Cancelled. Nothing was changed."}]
    assert not helper._cancellable and not helper.cancel_requested()


def test_a_download_error_without_a_cancel_is_an_error(monkeypatch):
    helper, fd = _goal_helper(monkeypatch, "")

    def downloading(*_args):
        raise RuntimeError("Failed to download packages")
    monkeypatch.setattr(helper, "_resolve_and_download", downloading)
    try:
        with pytest.raises(RuntimeError):  # main() reports it as a failed "done"
            helper.run_goal(lambda base: None, test=False, download_only=False)
    finally:
        os.close(fd)
    assert not helper._cancellable


class _FakeRepo:
    def __init__(self, repo_id):
        self.id, self.expired = repo_id, False

    def get_id(self):
        return self.id

    def get_name(self):
        return self.id.capitalize()

    def is_enabled(self):
        return True

    def expire(self):
        self.expired = True


def _refresh_helper(monkeypatch, request_input: str, load):
    """refresh() over a fake Base: `load(download_cb)` stands for libdnf5's load_repos, which downloads."""
    import libdnf5
    helper, fd = _goal_helper(monkeypatch, request_input)
    repos = [_FakeRepo("fedora"), _FakeRepo("updates")]
    callbacks = []

    def make_base(download_cb=None, load=True):
        callbacks.append(download_cb)
        sack = SimpleNamespace(load_repos=lambda: load_repos())
        return SimpleNamespace(get_repo_sack=lambda: sack)

    def load_repos():
        load(callbacks[0])
    monkeypatch.setattr(helper, "make_base", make_base)
    monkeypatch.setattr(libdnf5.repo, "RepoQuery", lambda _base: repos)
    return helper, fd, repos


def _without_logs(helper) -> list[dict]:
    return [e for e in _events(helper) if e["event"] != "log"]


REFRESH_CANCELLED = {"event": "done", "ok": False, "stage": "cancelled", "key": "refresh_cancelled", "params": {},
                     "error": "Cancelled. Repositories that were not refreshed keep the metadata they had."}


def test_a_refresh_cancelled_while_the_metadata_downloads_says_so(monkeypatch):
    """libdnf5 raises for the aborted download: a cancel, no error."""
    import libdnf5

    def load(download_cb):
        assert download_cb.progress(1, 0, 0) == libdnf5.repo.DownloadCallbacks.ABORT  # the cancel is seen
        download_cb.end(1, libdnf5.repo.DownloadCallbacks.TransferStatus_ERROR, "Interrupted by user")
        raise RuntimeError("Failed to download metadata for repo 'fedora'")
    helper, fd, repos = _refresh_helper(monkeypatch, '{"op": "cancel"}\n', load)
    try:
        helper.refresh({"op": "refresh"})
    finally:
        os.close(fd)
    assert all(r.expired for r in repos)
    assert _without_logs(helper) == [{"event": "download", "id": 1, "end": True, "ok": False, "cancelled": True,
                                      "msg": ""}, REFRESH_CANCELLED]
    assert not helper._cancellable and not helper.cancel_requested()


def test_a_refresh_cancelled_while_libdnf5_skips_the_repositories_reports_none_failed(monkeypatch):
    """With skip_if_unavailable libdnf5 skips the aborted repositories without raising: the cancel is still found,
    and no failed repositories or "Done." are reported."""
    import libdnf5

    def load(download_cb):
        assert download_cb.progress(1, 0, 0) == libdnf5.repo.DownloadCallbacks.ABORT
        download_cb.end(1, libdnf5.repo.DownloadCallbacks.TransferStatus_ERROR, "Interrupted by user")
        download_cb.mirror_failure(1, "Curl error (42): Callback aborted", "https://mirror/repomd.xml", None)
    helper, fd, _repos = _refresh_helper(monkeypatch, '{"op": "cancel"}\n', load)
    try:
        helper.refresh({"op": "refresh"})
    finally:
        os.close(fd)
    assert _without_logs(helper)[-1] == REFRESH_CANCELLED
    assert [e.get("key") for e in _events(helper) if e["event"] == "log"] == ["refreshing"]  # no mirror failure


def test_a_cancel_that_arrives_after_the_metadata_loaded_still_ends_cancelled(monkeypatch):
    """Nothing was downloaded (all in the cache), but the user asked to stop: no "Done." the user did not wait for."""
    helper, fd, _repos = _refresh_helper(monkeypatch, '{"op": "cancel"}\n', lambda _cb: None)
    try:
        helper.refresh({"op": "refresh"})
    finally:
        os.close(fd)
    assert _without_logs(helper) == [REFRESH_CANCELLED]


def test_a_refresh_without_a_cancel_is_done_or_fails_as_before(monkeypatch):
    import libdnf5

    def load(download_cb):
        assert download_cb.progress(1, 0, 0) == libdnf5.repo.DownloadCallbacks.OK
    helper, fd, _repos = _refresh_helper(monkeypatch, "", load)
    try:
        helper.refresh({"op": "refresh"})
    finally:
        os.close(fd)
    assert _without_logs(helper) == [{"event": "done", "ok": True, "failed_repos": [], "all_failed": False}]
    assert not helper._cancellable

    def broken(_cb):
        raise RuntimeError("Failed to load repositories")
    helper, fd, _repos = _refresh_helper(monkeypatch, "", broken)
    try:
        with pytest.raises(RuntimeError):  # main() reports it as a failed "done"
            helper.refresh({"op": "refresh"})
    finally:
        os.close(fd)
    assert not helper._cancellable


def test_the_download_callbacks_abort_on_a_cancel_and_stay_quiet_about_it(monkeypatch):
    import libdnf5
    helper, fd = _goal_helper(monkeypatch, "")
    callbacks = libdnf5.repo.DownloadCallbacks
    progress = helper.DownloadProgress()
    try:
        helper._cancellable, helper._cancelled = True, False
        assert progress.progress(1, 100, 10) == callbacks.OK
        helper._cancelled = True
        assert progress.progress(1, 100, 20) == callbacks.ABORT
        progress.end(1, callbacks.TransferStatus_ERROR, "Interrupted")
        progress.mirror_failure(1, "Curl error (42): Callback aborted", "https://mirror/x.rpm", None)
    finally:
        helper._cancellable = helper._cancelled = False
        os.close(fd)
    assert _events(helper) == [{"event": "download", "id": 1, "total": 100, "done": 10},
                               {"event": "download", "id": 1, "end": True, "ok": False, "cancelled": True, "msg": ""}]


def test_a_scriptlet_s_output_is_sent_once_with_rpm_s_code(monkeypatch):
    """script_stop sends the output libdnf5 captured; script_error, which follows a critical failure, adds only its
    message. rpm's code, not the scriptlet's own exit code, is all libdnf5 reports."""
    import libdnf5
    helper, fd = _goal_helper(monkeypatch, "")
    callbacks = libdnf5.rpm.TransactionCallbacks
    nevra = list(libdnf5.rpm.Nevra.parse("kramtest-0:1.0-1.noarch"))[0]
    progress = helper.RpmProgress()
    progress.transaction = SimpleNamespace(get_last_script_output=lambda: "pre says hello\n")
    try:
        progress.script_start(None, nevra, callbacks.ScriptType_PRE_INSTALL)
        progress.script_stop(None, nevra, callbacks.ScriptType_PRE_INSTALL, 0)
        progress.transaction = SimpleNamespace(get_last_script_output=lambda: "x" * (helper.MAX_SCRIPT_OUTPUT + 5))
        progress.script_stop(None, nevra, callbacks.ScriptType_PRE_UNINSTALL, 2)
        progress.script_error(None, nevra, callbacks.ScriptType_PRE_UNINSTALL, 2)
        progress.script_error(None, nevra, callbacks.ScriptType_POST_INSTALL, 2)  # without a script_stop first
    finally:
        os.close(fd)
    events = _events(helper)
    assert events[0] == {"event": "rpm", "step": "script", "nevra": "kramtest-0:1.0-1.noarch", "script": "%pre"}
    assert events[1] == {"event": "rpm", "step": "script_done", "nevra": "kramtest-0:1.0-1.noarch", "script": "%pre",
                         "code": 0, "output": "pre says hello\n"}
    assert events[2]["script"] == "%preun" and events[2]["code"] == 2
    assert events[2]["output"] == "…" + "x" * helper.MAX_SCRIPT_OUTPUT  # its end, where an error is
    assert events[3] == {"event": "log", "key": "script_error", "params": {"script": "%preun",
                         "nevra": "kramtest-0:1.0-1.noarch"}, "text": "Scriptlet %preun of kramtest-0:1.0-1.noarch failed"}
    assert [ev.get("step") or ev["key"] for ev in events[4:]] == ["script_done", "script_error"]


def test_the_repositories_skipped_for_a_failed_download_are_named(monkeypatch, tmp_path):
    """Fedora's skip_if_unavailable: libdnf5 loads the rest and raises nothing, only the download callbacks tell."""
    import libdnf5
    helper, fd = _goal_helper(monkeypatch, "")
    (tmp_path / "repos").mkdir()
    (tmp_path / "repos" / "t.repo").write_text(
        "[dead]\nname=Dead Repo\nbaseurl=http://127.0.0.1:9/repo/\nskip_if_unavailable=True\n"
        "[off]\nname=Off Repo\nbaseurl=http://127.0.0.1:9/off/\nenabled=0\n")
    base = libdnf5.base.Base()
    config = base.get_config()
    config.get_reposdir_option().set([str(tmp_path / "repos")])
    for option in (config.get_cachedir_option(), config.get_system_cachedir_option()):
        option.set(str(tmp_path / "cache"))
    config.get_installroot_option().set(str(tmp_path / "root"))
    base.setup()
    progress = helper.DownloadProgress()
    base.set_download_callbacks(libdnf5.repo.DownloadCallbacksUniquePtr(progress))
    sack = base.get_repo_sack()
    sack.create_repos_from_reposdir()
    try:
        sack.load_repos(libdnf5.repo.Repo.Type_AVAILABLE)
        failed = helper.failed_repos(base, progress)
    finally:
        os.close(fd)
    assert [(r["id"], r["name"]) for r in failed] == [("dead", "Dead Repo")] and failed[0]["error"]


def test_the_expected_scriptlets_come_from_the_packages_headers(monkeypatch, tmp_path):
    """An installed package's file, a removed or replaced one's rpmdb header; triggers and unreadable headers count
    none. Checked against libdnf5 and rpm with real packages in the test container: the counts match what runs."""
    helper = _load_helper()
    files = {}
    for name in ("new", "broken"):
        files[name] = tmp_path / f"{name}.rpm"
        files[name].write_bytes(b"")
    headers = {str(files["new"]): {"PREIN": "echo", "POSTIN": "echo", "POSTTRANS": "", "TRIGGERIN": "x"},
               7: {"PREUN": "echo", "POSTUN": "echo", "POSTUNTRANS": "echo"}}

    class Header(dict):  # rpm's header gives None for a tag it does not have
        def __missing__(self, _tag):
            return None

    class Ts:
        def setVSFlags(self, flags):
            pass

        def hdrFromFdno(self, fd):
            path = os.readlink(f"/proc/self/fd/{fd}")
            if path not in headers:
                raise fake_rpm.error("bad header")
            return Header({f"tag:{k}": v for k, v in headers[path].items()})

        def dbMatch(self, _index, rpmdbid):
            return iter([Header({f"tag:{k}": v for k, v in headers[rpmdbid].items()})] if rpmdbid in headers else [])

    fake_rpm = SimpleNamespace(TransactionSet=Ts, error=type("error", (Exception,), {}), RPMDBI_PACKAGES=0,
                               _RPMVSF_NOSIGNATURES=1, _RPMVSF_NODIGESTS=2,
                               **{f"RPMTAG_{k}": f"tag:{k}" for k in (*helper.INBOUND_SCRIPTS, "PREUN", "POSTUN",
                                                                         "POSTUNTRANS", "TRIGGERIN")})
    fake_libdnf5 = SimpleNamespace(base=SimpleNamespace(transaction=SimpleNamespace(
        transaction_item_action_to_string=lambda action: action)))
    monkeypatch.setitem(sys.modules, "rpm", fake_rpm)  # without RPMTAG_PREUNTRANS: an older rpm
    monkeypatch.setitem(sys.modules, "libdnf5", fake_libdnf5)

    def item(action, path="", rpmdbid=0):
        package = SimpleNamespace(get_package_path=lambda: path, get_rpmdbid=lambda: rpmdbid)
        return SimpleNamespace(get_action=lambda: action, get_package=lambda: package)
    tr = SimpleNamespace(get_transaction_packages=lambda: [
        item("Upgrade", str(files["new"])), item("Replaced", rpmdbid=7), item("Install", str(files["broken"])),
        item("Remove", rpmdbid=8), item("Install", str(tmp_path / "missing.rpm")), item("Reason Change")])
    assert helper.expected_scripts(tr) == 2 + 3  # %pre %post of the new one, all three of the old one
