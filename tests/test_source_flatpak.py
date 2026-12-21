"""The Flatpak source (kram/sources/flatpak, UPDATE_SOURCES.md S10).

- Its helpers, wherever libflatpak's typelib is there.
- The conformance test against this computer's Flatpaks: read only (check with `network` false, cleanup-scan).
- The whole cycle against a local repository (no Flathub), in a container only (KRAM_FLATPAK_CONTAINER=1, with
  flatpak installed; scripts/flatpak_check.sh): check over the network sees an app update that needs a new runtime,
  apply installs both, cleanup-scan finds the old runtime and the data of a removed app, cleanup removes them, and
  `conformance --destructive` passes.
"""
import functools
import http.server
import json
import os
import subprocess
import threading
from pathlib import Path

import pytest

pytest.importorskip("gi")
gi = __import__("gi")
try:
    gi.require_version("Flatpak", "1.0")
except ValueError:
    pytest.skip("no libflatpak typelib", allow_module_level=True)

from kram.sources import client, conformance, validate  # noqa: E402
from kram.sources.client import Context  # noqa: E402
from kram.sources.flatpak import source  # noqa: E402
from kram.sources.manifest import load  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "sources" / "flatpak.toml"
IN_CONTAINER = os.environ.get("KRAM_FLATPAK_CONTAINER") == "1" and conformance.in_container()


def local_manifest(tmp_path: Path) -> Path:
    """The real manifest with `exec` pointing to this checkout (python3 -m kram.sources.flatpak)."""
    program = tmp_path / "flatpak-source"
    program.write_text(f'#!/bin/sh\nPYTHONPATH="{ROOT}" exec python3 -m kram.sources.flatpak "$@"\n')
    program.chmod(0o755)
    text = MANIFEST.read_text(encoding="utf-8").replace('exec = "/usr/libexec/kram/sources/flatpak"',
                                                       f'exec = "{program}"')
    path = tmp_path / "flatpak.toml"
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- helpers

def test_the_manifest_loads():
    manifest = load(MANIFEST)
    assert manifest.id == "flatpak" and manifest.network and manifest.supports("cleanup")


@pytest.mark.parametrize(("args", "shown"), [
    (("5.3.4", "5.3.5", "a" * 64, "b" * 64), ("5.3.4", "5.3.5")),
    (("26.2.5", "", "c8dc115658ff", "faea141e54ff"), ("c8dc115658", "faea141e54")),  # a runtime: commits on both
    (("0.12.31", "0.12.31", "ccf5ba5ec2ff", "983e7354ceff"), ("0.12.31 (ccf5ba5ec2)", "0.12.31 (983e7354ce)")),
])
def test_a_row_never_compares_a_version_with_a_commit(args, shown):
    assert source.versions(*args) == shown


def test_ref_parts():
    assert source.ref_parts("app/org.example.App/x86_64/stable") == ("app", "org.example.App", "x86_64", "stable")
    assert source.installation_type("system-extra") == "system" and source.installation_type("user") == "user"


def test_native_messaging_files_alone_are_not_leftovers(tmp_path):
    browser = tmp_path / "com.google.Chrome"
    (browser / "config" / "google-chrome" / "NativeMessagingHosts").mkdir(parents=True)
    (browser / "config" / "google-chrome" / "NativeMessagingHosts" / "org.kde.plasma.json").write_text("{}")
    (browser / "plasma-browser-integration-host").write_text("#!/bin/sh")
    assert source.only_native_messaging(browser)
    (browser / "config" / "google-chrome" / "Preferences").write_text("{}")
    assert not source.only_native_messaging(browser)
    assert not source.only_native_messaging(tmp_path / "empty")


def test_a_timer_check_reuses_a_recent_answer(tmp_path):
    path = tmp_path / source.LAST_CHECK
    now = source.datetime.now(source.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text(json.dumps({"checked_at": now, "items": [], "warnings": []}))
    assert source._fresh(path, 24) == {"checked_at": now, "items": [], "warnings": []}
    path.write_text(json.dumps({"checked_at": "2020-01-01T00:00:00Z", "items": []}))
    assert source._fresh(path, 24) is None
    path.write_text("not json")
    assert source._fresh(path, 24) is None


def test_data_outside_var_app_or_of_an_installed_app_stays(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    var = tmp_path / ".var" / "app"
    (var / "org.gone.App").mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    (var / "org.link.App").symlink_to(tmp_path / "elsewhere")
    counts = source.Run({})
    source._remove_data("data/org.gone.App", {"org.gone.App"}, counts)   # installed again meanwhile
    source._remove_data("data/org.link.App", set(), counts)
    source._remove_data("data/../elsewhere", set(), counts)
    assert set(counts.failed) == {"data/org.gone.App", "data/org.link.App", "data/../elsewhere"}
    assert (var / "org.gone.App").is_dir() and (tmp_path / "elsewhere").is_dir()
    source._remove_data("data/org.gone.App", set(), counts)
    assert "data/org.gone.App" in counts.ok and not (var / "org.gone.App").exists()


# ---------------------------------------------------------------- this computer, read only

def test_conformance_on_this_computer(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    found = conformance.run_checks(local_manifest(tmp_path))
    assert [c for c in found if not c.ok] == []
    assert "the cleanup-scan result is valid" in {c.name for c in found}


# ---------------------------------------------------------------- a local repository, in a container

def flatpak(*args: str, env: dict) -> None:
    subprocess.run(["flatpak", *args], env=env, check=True, capture_output=True)


class Repo:
    """A local repository with a runtime org.test.Platform and an app org.test.Hello that runs on it."""

    def __init__(self, base: Path, env: dict):
        self.base, self.env, self.path = base, env, base / "repo"

    def runtime(self, branch: str, version: str) -> None:
        tree = self.base / f"rt-{branch}-{version}"
        for folder in ("files/lib", "usr/lib"):
            (tree / folder).mkdir(parents=True)
            (tree / folder / "v").write_text(version)
        (tree / "metadata").write_text(f"[Runtime]\nname=org.test.Platform\nruntime=org.test.Platform/x86_64/{branch}"
                                       f"\nsdk=org.test.Platform/x86_64/{branch}\n")
        flatpak("build-export", "--runtime", str(self.path), str(tree), branch, env=self.env)

    def app(self, version: str, runtime: str) -> None:
        tree = self.base / f"app-{version}"
        (tree / "files" / "bin").mkdir(parents=True)
        (tree / "export").mkdir()
        (tree / "files" / "bin" / "hello").write_text(f"#!/bin/sh\necho {version}\n")
        (tree / "metadata").write_text("[Application]\nname=org.test.Hello\n"
                                       f"runtime=org.test.Platform/x86_64/{runtime}\ncommand=hello\n")
        flatpak("build-export", str(self.path), str(tree), "stable", env=self.env)

    def publish(self) -> None:
        flatpak("build-update-repo", str(self.path), env=self.env)

    def serve(self) -> str:
        """The repository over HTTP on 127.0.0.1: Flatpak caches the summary of such a remote (the offline check
        reads it), never of a file:// one."""
        handler = functools.partial(_Quiet, directory=str(self.path))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


@pytest.mark.skipif(not IN_CONTAINER, reason="changes Flatpaks: in a container only (scripts/flatpak_check.sh)")
def test_check_apply_and_cleanup_against_a_local_repository(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for name, value in {"HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share"),
                        "XDG_STATE_HOME": str(tmp_path / "state")}.items():
        monkeypatch.setenv(name, value)
    env = dict(os.environ)
    repo = Repo(tmp_path, env)
    repo.runtime("1", "1")
    repo.app("1", "1")
    repo.publish()
    flatpak("--user", "remote-add", "--no-gpg-verify", "test", repo.serve(), env=env)
    flatpak("--user", "install", "-y", "--noninteractive", "test", "org.test.Hello", env=env)
    (home / ".var" / "app" / "org.gone.App" / "config").mkdir(parents=True)
    (home / ".var" / "app" / "org.gone.App" / "config" / "settings").write_text("x")
    repo.runtime("2", "2")
    repo.app("2", "2")  # the new version runs on a runtime that is not installed
    repo.publish()

    manifest = load(local_manifest(tmp_path))
    online = Context("user", network=True, interactive=False)
    checked = client.run(manifest, "check", online)
    assert checked.ok, checked
    items = {i["id"]: i for i in checked.data["items"]}
    app, new_runtime = "user/app/org.test.Hello/x86_64/stable", "user/runtime/org.test.Platform/x86_64/2"
    assert set(items) == {app, new_runtime}
    assert items[app]["requires"] == [new_runtime] and items[new_runtime]["installed"] == ""
    assert items[app]["fields"]["installation"] == "user" and items[app]["fields"]["origin"] == "test"

    offline = client.run(manifest, "check", Context("user", network=False, interactive=False))
    assert offline.ok and {i["id"] for i in offline.data["items"]} == {app}  # a new runtime is known online only

    events = []
    applied = client.run(manifest, "apply", Context("apply", network=True, interactive=True), ids=sorted(items),
                         on_event=events.append)
    assert applied.ok and applied.data["ok"] == 2 and applied.data["failed"] == 0, (applied, events)
    out = subprocess.run(["flatpak", "--user", "run", "org.test.Hello"], env=env, capture_output=True, text=True)
    listed = subprocess.run(["flatpak", "--user", "list", "--columns=ref"], env=env, capture_output=True, text=True)
    assert "org.test.Platform/x86_64/2" in listed.stdout, (out, listed)

    again = client.run(manifest, "check", online)
    assert again.ok and again.data["items"] == []

    scan = client.run(manifest, "cleanup-scan", Context("user", network=False, interactive=False))
    assert scan.ok
    found = {i["id"]: i for i in scan.data["items"]}
    old = "unused/user/runtime/org.test.Platform/x86_64/1"
    assert found[old]["safety"] == "safe" and found["data/org.gone.App"]["safety"] == "review"
    cleaned = client.run(manifest, "cleanup", Context("apply", network=False, interactive=True),
                         ids=[old, "data/org.gone.App"])
    assert cleaned.ok and (cleaned.data["ok"], cleaned.data["failed"]) == (2, 0), cleaned
    listed = subprocess.run(["flatpak", "--user", "list", "--columns=ref"], env=env, capture_output=True, text=True)
    assert "org.test.Platform/x86_64/1" not in listed.stdout
    assert not (home / ".var" / "app" / "org.gone.App").exists()

    # the app alone is asked for: what Flatpak brings along has rows of its own (protocol 1.2)
    repo.runtime("3", "3")
    repo.app("3", "3")
    repo.publish()
    events.clear()
    applied = client.run(manifest, "apply", Context("apply", network=True, interactive=True), ids=[app],
                         on_event=events.append)
    assert applied.ok and applied.data["ok"] == 1, (applied, events)
    rows = [e for e in events if e["type"] == "row"]
    assert {e["id"] for e in rows} == {"runtime/org.test.Platform/x86_64/3"}, events
    assert rows[0]["text"] == "org.test.Platform 3" and rows[0]["state"] == "running" and rows[0]["total"] > 0
    assert rows[-1] == {"type": "row", "id": "runtime/org.test.Platform/x86_64/3", "state": "done",
                        "text": "Installed org.test.Platform 3", "total": rows[0]["total"]}
    assert not [e for e in events if e["type"] == "log"] and [p for e in events for p in validate.event(e)] == []

    repo.app("4", "3")
    repo.publish()
    found = conformance.run_checks(local_manifest(tmp_path), destructive=True)
    assert [c for c in found if not c.ok] == []
