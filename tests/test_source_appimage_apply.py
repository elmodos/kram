"""The AppImage source's `apply` (docs/APPIMAGE_SOURCE.md decision A6, §3 `apply`, step A7): the download beside the
file, its check against the published size and digest, the rename over the old path with its mode; the plan and the
binding after it; a file changed since the check, a wrong download, a cancel. Then the conformance test with
--destructive against a local HTTPS server (its certificate made by openssl, trusted through SSL_CERT_FILE): nothing
reaches GitHub."""
import hashlib
import http.server
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from appimage_kit import elf
from test_source_appimage_check import (
    MANIFEST,
    OPENIDEA,
    ROOT,
    answer,
    home_fixture,  # noqa: F401  (the fixture `home`)
    image,
    recorded,
    request,
    with_digest,
)

from kram.sources import client, conformance, sdk
from kram.sources.appimage import pick, providers, replace, source
from kram.sources.appimage.index import Origin
from kram.sources.appimage.providers import Asset, Release

NEW_NAME = "OpenIDEA_0.1.59_amd64.AppImage"


class Response(io.BytesIO):
    def __init__(self, data: bytes, url: str, fail_after: int | None = None, then=None):
        super().__init__(data)
        self.url, self.fail_after, self.then = url, fail_after, then

    def geturl(self):
        return self.url

    def read(self, n=-1):
        if self.fail_after is not None and self.tell() >= self.fail_after:
            if self.then:
                self.then()
            raise OSError("Connection reset by peer")
        return super().read(min(n, 1000) if n > 0 else n)  # in small pieces: progress between them


def serving(data: bytes, url: str = "https://example.org/x", **kw):
    asked = []

    def open_url(req, timeout):
        asked.append(req.full_url)
        return Response(data, url, **kw)
    open_url.asked = asked
    return open_url


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- replace

def test_the_download_is_checked_and_renamed_over_the_old_file_with_its_mode(tmp_path):
    old = tmp_path / "App.AppImage"
    old.write_bytes(b"old")
    old.chmod(0o750)
    new = b"new image" * 500
    part = replace.part_path(str(old))
    assert part == str(tmp_path / ".App.AppImage.kram-part")
    shown = []
    replace.download("https://example.org/x", part, len(new), sha(new), shown.append, lambda: False, serving(new))
    assert old.read_bytes() == b"old" and Path(part).read_bytes() == new  # untouched until the rename
    assert shown[-1] == len(new) and shown == sorted(shown)
    replace.replace(str(old), part, 0o750)
    assert old.read_bytes() == new and (old.stat().st_mode & 0o777) == 0o750 and not Path(part).exists()


@pytest.mark.parametrize("data, size, digest, url, reason", [
    (b"abc", 3, sha(b"abd"), "https://e/x", "digest"),
    (b"abcdef", 3, sha(b"abcdef"), "https://e/x", "size"),
    (b"ab", 3, sha(b"ab"), "https://e/x", "size"),
    (b"abc", 3, sha(b"abc"), "http://e/x", "download"),   # redirected to plain http
])
def test_a_wrong_download_is_removed(tmp_path, data, size, digest, url, reason):
    part = tmp_path / ".a.kram-part"
    with pytest.raises(replace.ReplaceError) as e:
        replace.download("https://e/x", str(part), size, digest, lambda d: None, lambda: False, serving(data, url))
    assert e.value.reason == reason and not part.exists()


def test_a_broken_connection_and_a_cancel_remove_the_part(tmp_path):
    part = tmp_path / ".a.kram-part"
    with pytest.raises(replace.ReplaceError) as e:
        replace.download("https://e/x", str(part), 5000, "0" * 64, lambda d: None, lambda: False,
                         serving(b"x" * 5000, fail_after=2000))
    assert (e.value.reason, e.value.detail) == ("download", "Connection reset by peer") and not part.exists()
    stop = threading.Event()
    with pytest.raises(replace.ReplaceError) as e:  # SIGTERM closed the response while it waited: a cancel
        replace.download("https://e/x", str(part), 5000, "0" * 64, lambda d: None, stop.is_set,
                         serving(b"x" * 5000, fail_after=2000, then=stop.set))
    assert e.value.reason == "cancelled" and not part.exists()


# ---------------------------------------------------------------- apply

def checked(home, capsys, new: bytes) -> tuple[Path, dict]:
    """OpenIDEA 0.1.57 in Applications, checked: 0.1.59 is offered, its asset `new` (the digest made to match)."""
    path, old_sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    path.chmod(0o755)
    pages = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", old_sha)
    asset = next(a for a in pages[0]["assets"] if a["name"] == NEW_NAME)
    asset.update(digest="sha256:" + sha(new), size=len(new))
    home["get"].pages[OPENIDEA] = pages
    [item] = answer(request(home), capsys)["items"]
    return path, item


def run_apply(home, capsys, ids) -> list[dict]:
    req = {**request(home), "command": "apply", "ids": ids}
    with pytest.raises(SystemExit):
        source.apply(req)
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_apply_replaces_the_file_and_the_next_check_finds_it_current(home, capsys, monkeypatch):
    new = elf() + b"OpenIDEA 0.1.59" * 300
    path, item = checked(home, capsys, new)
    inode = path.stat().st_ino
    opened = serving(new)
    monkeypatch.setattr(replace, "OPEN", opened)
    events = run_apply(home, capsys, [str(path)])
    assert opened.asked == [next(a["browser_download_url"] for a in recorded(OPENIDEA)[0]["assets"]
                                 if a["name"] == NEW_NAME)]
    assert [e["type"] for e in events][-2:] == ["item", "result"] and events[-1] == {"type": "result", "ok": 1,
                                                                                      "failed": 0}
    stages = [e["stage"] for e in events if e["type"] == "progress"]
    assert stages[0] == "download" and stages[-1] == "install"
    assert path.read_bytes() == new and (path.stat().st_mode & 0o777) == 0o755 and path.stat().st_ino != inode
    assert [p.name for p in home["apps"].iterdir()] == [path.name]  # no part file left
    binding = pick.load(home["state"])[str(path)]
    assert (binding.tag, binding.digest) == ("v0.1.59", sha(new))
    assert json.loads((home["state"] / source.PLAN).read_text()) == {}
    assert not (home["state"] / source.LAST_CHECK).exists()  # a timer's check looks again
    assert answer(request(home), capsys)["items"] == []  # current now
    assert item["available"] == "0.1.59"


def test_apply_refuses_a_file_changed_since_the_check_and_an_unknown_id(home, capsys, monkeypatch):
    path, _item = checked(home, capsys, b"new")
    monkeypatch.setattr(replace, "OPEN", serving(b"new"))
    path.write_bytes(path.read_bytes() + b"changed")
    events = run_apply(home, capsys, [str(path), "/not/checked.AppImage"])
    assert [(e["id"], e["ok"], e["message"]) for e in events if e["type"] == "item"] == [
        (str(path), False, "The file changed since the check: check again."),
        ("/not/checked.AppImage", False, "This update is not known: check again.")]
    assert events[-1] == {"type": "result", "ok": 0, "failed": 2}


def test_a_download_that_does_not_match_leaves_the_old_file(home, capsys, monkeypatch):
    path, _item = checked(home, capsys, b"what GitHub published")
    before = path.read_bytes()
    monkeypatch.setattr(replace, "OPEN", serving(b"something else, as lo"))  # the same size, another hash
    events = run_apply(home, capsys, [str(path)])
    [failed] = [e for e in events if e["type"] == "item"]
    assert failed["message"] == "The download does not match the checksum GitHub published."
    assert path.read_bytes() == before and [p.name for p in home["apps"].iterdir()] == [path.name]
    assert pick.load(home["state"])[str(path)].tag == "v0.1.57"


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anything")
def test_apply_refuses_a_file_the_user_cannot_replace(home, capsys, monkeypatch):
    path, _item = checked(home, capsys, b"new")
    monkeypatch.setattr(replace, "OPEN", serving(b"new"))
    home["apps"].chmod(0o555)
    try:
        events = run_apply(home, capsys, [str(path)])
    finally:
        home["apps"].chmod(0o755)
    assert [e["message"] for e in events if e["type"] == "item"] == ["No permission to replace this file."]


def test_a_cancel_during_the_download_keeps_the_old_file(home, capsys, monkeypatch):
    new = b"n" * 5000
    path, _item = checked(home, capsys, new)
    before = path.read_bytes()
    monkeypatch.setattr(sdk, "_cancelled", False)
    monkeypatch.setattr(replace, "OPEN", serving(new, fail_after=2000, then=lambda: setattr(sdk, "_cancelled", True)))
    events = run_apply(home, capsys, [str(path)])
    assert events[-1] == {"type": "error", "code": "cancelled", "message": "Cancelled."}
    assert path.read_bytes() == before and [p.name for p in home["apps"].iterdir()] == [path.name]


STALLED = """
import http.server, os, signal, sys, threading, time
from kram.sources import sdk
from kram.sources.appimage import replace
import urllib.request

class Stalls(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if where == "read":  # a part of the file, then nothing; "open": not even an answer
            self.send_response(200)
            self.send_header("Content-Length", "5000000")
            self.end_headers()
            self.wfile.write(b"x" * 3000000)
        threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM)).start()  # Kram's Cancel
        time.sleep(60)
    def log_message(self, *args):
        pass

def open_url(req, timeout):
    response = urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}", timeout=timeout)
    response.geturl = lambda: "https://example.org/x"
    return response

where, part = sys.argv[1:]
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stalls)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
sdk.on_cancel(replace.current.cancel)
try:
    replace.download("https://example.org/x", part, 5000000, "0" * 64, lambda done: None, sdk.cancelled, open_url)
except replace.ReplaceError as e:
    print(e.reason, os.path.exists(part))
"""


@pytest.mark.parametrize("where", ["open", "read"])
def test_a_cancel_ends_a_download_that_waits_on_the_network(tmp_path, where):
    """The signal comes in the middle of a read of the real connection: it ends at once, without a traceback."""
    out = subprocess.run([sys.executable, "-c", STALLED, where, str(tmp_path / "part")], capture_output=True,
                         text=True, timeout=20, env={**os.environ, "PYTHONPATH": str(Path(__file__).parent.parent)})
    assert (out.stdout, out.stderr) == ("cancelled False\n", "")


# ---------------------------------------------------------------- the conformance test, destructive

@pytest.fixture
def https_server(tmp_path):
    """A local HTTPS server of `files` (name → bytes): (its address, the certificate to trust)."""
    if shutil.which("openssl") is None:
        pytest.skip("openssl is not installed")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
                   check=True, capture_output=True)
    files: dict[str, bytes] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = files.get(self.path.lstrip("/"))
            self.send_response(200 if data is not None else 404)
            self.send_header("Content-Length", str(len(data or b"")))
            self.end_headers()
            self.wfile.write(data or b"")

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"https://localhost:{server.server_address[1]}", cert, files
    server.shutdown()


def test_conformance_destructive_updates_a_file_from_a_local_server(tmp_path, https_server):
    address, cert, files = https_server
    apps = tmp_path / "home" / "Applications"
    apps.mkdir(parents=True)
    path, old_sha = image(apps, "App-1.0-x86_64.AppImage")
    new = elf() + b"App 2.0" * 100
    files["App-2.0-x86_64.AppImage"] = new
    # what an earlier check with the network left: the binding and the releases of its origin
    state = client.state_root() / "appimage"
    origin = Origin("github", "example/app")
    pick.save(state, {str(path): pick.Binding("github", "example/app", "v1.0", "release",
                                              "App-{version}-x86_64.AppImage", old_sha)})
    providers.save(state, origin, [
        Release("v2.0", False, "2026-12-02T00:00:00Z", "https://example.org/app/2.0",
                (Asset("App-2.0-x86_64.AppImage", f"{address}/App-2.0-x86_64.AppImage", len(new), {"sha256": sha(new)}),)),
        Release("v1.0", False, "2026-11-02T00:00:00Z", "https://example.org/app/1.0",
                (Asset("App-1.0-x86_64.AppImage", f"{address}/App-1.0-x86_64.AppImage", 1, {"sha256": old_sha}),))])
    program = tmp_path / "appimage"
    program.write_text(f'#!/bin/sh\nPYTHONPATH="{ROOT}" exec python3 -m kram.sources.appimage "$@"\n')
    program.chmod(0o755)
    local = tmp_path / "appimage.toml"
    local.write_text(MANIFEST.read_text().replace('exec = "/usr/libexec/kram/sources/appimage"', f'exec = "{program}"'))
    env = {**os.environ, "HOME": str(tmp_path / "home"), "SSL_CERT_FILE": str(cert)}
    found = conformance.run_checks(local, destructive=True, env=env)
    assert [c for c in found if not c.ok] == []
    assert "apply answers with valid events and result" in [c.name for c in found]
    assert path.read_bytes() == new
