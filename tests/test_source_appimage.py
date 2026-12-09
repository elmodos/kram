"""The AppImage source's index and inventory (docs/APPIMAGE_SOURCE.md §2, §3, step A5): the index's layers and how a
name is looked up; the folders walked, an AppImage recognised by its ELF header, its .desktop read with unsquashfs,
the hash cached. The images are made by tests/appimage_kit.py; those that need squashfs-tools skip without it."""
import gzip
import hashlib
import json
import os
import urllib.error
from pathlib import Path

import pytest
from appimage_kit import appimage, elf, needs_squashfs, squashfs

from kram.sources.appimage import index, inventory
from kram.sources.appimage.index import Origin

BUILT_OLD, BUILT_NEW = "2026-12-01T03:00:00Z", "2026-12-08T03:00:00Z"


def made(apps: dict[str, list], built: str = BUILT_NEW) -> dict:
    """An index of `apps`: name → origins ("owner/repo" for github, a dict for another kind)."""
    keys: dict[str, list[str]] = {}
    for name in sorted(apps):
        keys.setdefault(index.key(name), []).append(name)
    return {"schema": 1, "built": built, "source": "ivan-hc/AM@test",
            "apps": {n: {"origins": [{"kind": "github", "repo": o} if isinstance(o, str) else o for o in apps[n]]}
                     for n in apps},
            "keys": keys}


# ---------------------------------------------------------------- the index

def test_a_file_s_names_are_its_stem_and_the_part_before_its_version():
    assert index.file_names("OpenIDEA_0.1.33_amd64.appimage") == ["OpenIDEA_0.1.33_amd64", "OpenIDEA"]
    assert index.file_names("Proxyman-26.3.0.AppImage") == ["Proxyman-26.3.0", "Proxyman"]
    assert index.file_names("cpu-x-v5.2-x86_64.AppImage") == ["cpu-x-v5.2-x86_64", "cpu-x"]
    assert index.file_names("Obsidian.AppImage") == ["Obsidian"]
    assert index.file_names("0ad-0.27.AppImage") == ["0ad-0.27", "0ad"]


def test_a_name_finds_the_origins_of_the_apps_of_its_key_known_kinds_alone():
    found = index.Index(made({
        "openidea": ["l0ng-ai/openidea"], "open-idea": ["fork/openidea", "l0ng-ai/openidea"],
        "proxyman": ["ProxymanApp/proxyman-windows-linux", {"kind": "gitlab", "project": 7}]}))
    assert found.origins("OpenIDEA") == [Origin("github", "fork/openidea"), Origin("github", "l0ng-ai/openidea")]
    assert found.origins("Proxyman") == [Origin("github", "ProxymanApp/proxyman-windows-linux")]  # gitlab skipped
    assert found.origins("nothing") == []
    # the .desktop name first, then the file's names, each origin once
    assert found.lookup("Proxyman", "OpenIDEA_0.1.33_amd64.appimage") == [
        Origin("github", "ProxymanApp/proxyman-windows-linux"), Origin("github", "fork/openidea"),
        Origin("github", "l0ng-ai/openidea")]
    assert found.lookup("", "openidea.AppImage") == found.origins("openidea")
    assert Origin("github", "o/r").id == "github:o/r"


def test_the_newer_of_the_shipped_and_the_fresh_index_is_used(tmp_path):
    shipped, state = tmp_path / "shipped.json", tmp_path / "state"
    state.mkdir()
    assert index.current(state, shipped) is None
    shipped.write_text(json.dumps(made({"a": ["o/a"]}, BUILT_OLD)))
    assert index.current(state, shipped).built == BUILT_OLD
    (state / index.FRESH).write_text(json.dumps(made({"a": ["o/a"], "b": ["o/b"]}, BUILT_NEW)))
    assert index.current(state, shipped).built == BUILT_NEW
    shipped.write_bytes(gzip.compress(json.dumps(made({"c": ["o/c"]}, "2026-12-09T03:00:00Z")).encode()))
    assert list(index.current(state, shipped).apps) == ["c"]  # gzip read too
    (state / index.FRESH).write_text('{"schema": 1}')  # not valid: as if missing
    shipped.write_text("not json")
    assert index.current(state, shipped) is None


def test_the_fresh_index_is_downloaded_when_stale_and_kept_when_the_download_fails(tmp_path):
    state = tmp_path / "state"
    assert index.stale(state)
    good = gzip.compress(json.dumps(made({"a": ["o/a"]})).encode())
    asked = []
    assert index.refresh(state, lambda url: asked.append(url) or good) == ""
    assert asked == [index.PUBLISHED] and json.loads((state / index.FRESH).read_text())["apps"] == {
        "a": {"origins": [{"kind": "github", "repo": "o/a"}]}}  # kept uncompressed
    assert not index.stale(state)
    later = (state / index.FRESH).stat().st_mtime + index.MAX_AGE + 1
    assert index.stale(state, now=later)

    def offline(url):
        raise OSError("Network is unreachable")
    assert index.refresh(state, offline) == "Network is unreachable"
    assert index.refresh(state, lambda url: b"<html>rate limited</html>") == "not a valid index"

    def unpublished(url):  # before the first appimage-index release: the shipped copy, no warning
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    assert index.refresh(state, unpublished) == ""

    def failing(url):
        raise urllib.error.HTTPError(url, 502, "Bad Gateway", None, None)
    assert index.refresh(state, failing) == "Bad Gateway"
    assert index.current(state, tmp_path / "none").apps == {"a": {"origins": [{"kind": "github", "repo": "o/a"}]}}
    assert [p.name for p in state.iterdir()] == [index.FRESH]  # no part file left


# ---------------------------------------------------------------- walking the folders

def test_the_folders_are_walked_as_their_boxes_say(tmp_path):
    home = tmp_path / "Applications"
    (home / "sub/deeper").mkdir(parents=True)
    (home / ".hidden").mkdir()
    for name in ("a.AppImage", "b.appimage", "notes.txt", "sub/c.APPIMAGE", "sub/deeper/d.AppImage",
                 ".hidden/e.AppImage"):
        (home / name).write_bytes(b"x")
    big = home / "no-extension"
    with open(big, "wb") as f:
        f.truncate(inventory.MIN_SIZE + 1)  # sparse: over 1 MB without the bytes
    (home / "link.AppImage").symlink_to(home / "a.AppImage")  # a link to a file: not followed
    (home / "linked-folder").symlink_to(home / "sub")         # a link to a folder: not followed
    os.link(home / "b.appimage", home / "hard.AppImage")      # the same file twice: once

    def found(folders, names_only=True):
        return [os.path.relpath(p, home) for p, _st in inventory.walk(folders, names_only)]
    flat = [{"path": str(home), "recursive": False}]
    assert found(flat) == ["a.AppImage", "b.appimage"]
    assert found(flat, names_only=False) == ["a.AppImage", "b.appimage", "no-extension"]
    deep = [{"path": str(home), "recursive": True}]
    assert found(deep) == ["a.AppImage", "b.appimage", "sub/c.APPIMAGE", "sub/deeper/d.AppImage"]
    # the same folder twice, a folder inside another, a folder that is not there: each file once, no error
    assert found(deep + [{"path": str(home / "sub"), "recursive": False}, {"path": str(tmp_path / "gone")}]) == [
        "a.AppImage", "b.appimage", "sub/c.APPIMAGE", "sub/deeper/d.AppImage"]


def test_the_walk_stops_eight_levels_down(tmp_path):
    folder = tmp_path
    for depth in range(10):
        (folder / f"at{depth}.AppImage").write_bytes(b"x")
        folder = folder / "d"
        folder.mkdir()
    found = [Path(p).name for p, _st in inventory.walk([{"path": str(tmp_path), "recursive": True}])]
    assert found == [f"at{d}.AppImage" for d in range(inventory.MAX_DEPTH)]


# ---------------------------------------------------------------- the ELF header

@pytest.mark.parametrize("bits, big_endian", [(64, False), (32, False), (64, True)])
def test_an_appimage_is_known_by_its_elf_header(tmp_path, bits, big_endian):
    header = elf(0xB7 if bits == 64 else 0x03, update_info="gh-releases-zsync|l0ng-ai|openidea|latest|*.zsync",
                 bits=bits, big_endian=big_endian)
    path = tmp_path / "x.AppImage"
    path.write_bytes(header + b"hsqs" + b"\0" * 100)
    found = inventory.read_elf(str(path), path.stat().st_size)
    assert found.kind == inventory.TYPE2 and found.offset == len(header)
    assert found.arch == ("aarch64" if bits == 64 else "i686")
    assert found.update_info == "gh-releases-zsync|l0ng-ai|openidea|latest|*.zsync"


def test_what_is_not_an_appimage_of_type_2(tmp_path):
    path = tmp_path / "x.AppImage"
    path.write_bytes(b"#!/bin/sh\n" * 10)
    assert inventory.read_elf(str(path), path.stat().st_size) is None
    path.write_bytes(elf(kind=b"AI\x01"))
    assert inventory.read_elf(str(path), path.stat().st_size).kind == inventory.TYPE1
    path.write_bytes(elf(kind=b"\0\0\0"))  # a program, not an AppImage
    assert inventory.read_elf(str(path), path.stat().st_size).kind == b""
    path.write_bytes(elf()[:200])  # cut: the section headers are past the end
    assert inventory.read_elf(str(path), path.stat().st_size).kind == b""


def test_the_update_information_names_a_github_origin():
    def made_file(info):
        return inventory.AppFile("/a", 1, 1, 1, "0" * 64, "x86_64", "", "", info)
    assert made_file("gh-releases-zsync|l0ng-ai|openidea|latest|*.zsync").update_origin == Origin(
        "github", "l0ng-ai/openidea")
    assert made_file("zsync|https://example.org/a.zsync").update_origin is None
    assert made_file("gh-releases-zsync|../..|x|latest").update_origin is None
    assert made_file("").update_origin is None


def test_the_desktop_entry_s_name_and_version_not_localised():
    text = ("[Desktop Action new]\nName=New Window\n[Desktop Entry]\nName[uk]=Демо\nName = Demo App\n"
            "X-AppImage-Version=1.2.3\nName=Second\n")
    assert inventory.desktop_entry(text) == ("Demo App", "1.2.3")
    assert inventory.desktop_entry("") == ("", "")


# ---------------------------------------------------------------- the scan and its cache

class FakeUnsquashfs:
    """subprocess.run for unsquashfs: a top .desktop with `text`; the calls are counted."""

    def __init__(self, text="[Desktop Entry]\nName=Demo App\nX-AppImage-Version=1.2.3\n"):
        self.text, self.calls = text, []

    def __call__(self, args, **kw):
        import subprocess
        self.calls.append(args)
        out = b"squashfs-root/demo.desktop\nsquashfs-root/AppRun\n" if "-lc" in args else self.text.encode()
        return subprocess.CompletedProcess(args, 0, out, b"")


def test_a_scan_reads_each_appimage_once_and_the_cache_after(tmp_path):
    home, state = tmp_path / "Applications", tmp_path / "state"
    home.mkdir()
    one = home / "Demo-1.2.3-x86_64.AppImage"
    one.write_bytes(elf(update_info="gh-releases-zsync|o|demo|latest|*.zsync") + b"hsqs-not-really")
    (home / "old.AppImage").write_bytes(elf(kind=b"AI\x01"))
    (home / "broken.AppImage").write_bytes(b"not an elf")
    folders = [{"path": str(home), "recursive": False}]
    run = FakeUnsquashfs()
    found = inventory.scan(folders, state, run=run)
    [demo] = found.files
    assert (found.type1, found.unreadable) == (1, 1)
    assert (demo.path, demo.arch, demo.name, demo.version) == (str(one), "x86_64", "Demo App", "1.2.3")
    assert demo.update_origin == Origin("github", "o/demo") and len(demo.sha256) == 64
    assert demo.sha1 == hashlib.sha1(one.read_bytes()).hexdigest()  # for a .zsync header (pick.py)
    assert run.calls[0][:3] == ["unsquashfs", "-o", str(len(elf()))]
    assert len(run.calls) == 2

    again = inventory.scan(folders, state, run=run)
    assert again.files == found.files and len(run.calls) == 2  # from the cache
    one.write_bytes(one.read_bytes() + b"more")  # changed: read again
    third = inventory.scan(folders, state, run=run)
    assert len(run.calls) == 4 and third.files[0].sha256 != demo.sha256
    one.unlink()
    assert inventory.scan(folders, state, run=run).files == []
    assert json.loads((state / inventory.CACHE).read_text()) == {"version": 2, "files": {}}  # a file gone: forgotten
    # a cache of version 1 has no SHA-1: its files are read again
    one.write_bytes(elf() + b"back")
    inventory.scan(folders, state, run=run)
    cache = json.loads((state / inventory.CACHE).read_text())
    for entry in cache["files"].values():
        del entry["sha1"]
    (state / inventory.CACHE).write_text(json.dumps({**cache, "version": 1}))
    calls = len(run.calls)
    assert inventory.scan(folders, state, run=run).files[0].sha1 and len(run.calls) == calls + 2


def test_a_cancelled_scan_keeps_the_cache_as_it_was(tmp_path):
    home, state = tmp_path / "Applications", tmp_path / "state"
    home.mkdir()
    (home / "a.AppImage").write_bytes(elf())
    folders = [{"path": str(home), "recursive": False}]
    inventory.scan(folders, state, run=FakeUnsquashfs())
    before = (state / inventory.CACHE).read_text()
    assert inventory.scan(folders, state, cancelled=lambda: True, run=FakeUnsquashfs()).files == []
    assert (state / inventory.CACHE).read_text() == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anything")
def test_a_file_the_user_cannot_replace_is_not_writable(tmp_path):
    home = tmp_path / "Applications"
    home.mkdir()
    (home / "a.AppImage").write_bytes(elf())
    home.chmod(0o555)
    try:
        [found] = inventory.scan([{"path": str(home)}], tmp_path / "state", run=FakeUnsquashfs()).files
    finally:
        home.chmod(0o755)
    assert not found.writable


@needs_squashfs
@pytest.mark.parametrize("link", [True, False])
def test_the_desktop_file_is_read_from_the_image_with_unsquashfs(tmp_path, link):
    desktop = "[Desktop Entry]\nName=OpenIDEA\nX-AppImage-Version=0.1.33\nExec=openidea\n"
    path = appimage(tmp_path / "OpenIDEA_0.1.33_amd64.appimage", squash=squashfs(tmp_path, desktop, link))
    [found] = inventory.scan([{"path": str(tmp_path)}], tmp_path / "state").files
    assert (found.name, found.version, found.arch) == ("OpenIDEA", "0.1.33", "x86_64")
    assert found.path == str(path)


@needs_squashfs
def test_an_image_without_a_desktop_file_or_with_a_broken_squashfs_has_no_name(tmp_path):
    appimage(tmp_path / "a.AppImage", squash=squashfs(tmp_path, None))
    path = tmp_path / "b.AppImage"
    path.write_bytes(elf() + b"hsqs" + b"\0" * 200)
    found = inventory.scan([{"path": str(tmp_path)}], tmp_path / "state").files
    assert [(Path(f.path).name, f.name, f.version) for f in found] == [("a.AppImage", "", ""), ("b.AppImage", "", "")]
