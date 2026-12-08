"""scripts/build_appimage_index.py (docs/APPIMAGE_SOURCE.md §2): AM's database read as data, the index's format and
its checks. Archives are made here, small; nothing is downloaded (the network is the CI job's, tests.yml)."""
import gzip
import importlib.util
import io
import json
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build_appimage_index.py"
spec = importlib.util.spec_from_file_location("build_appimage_index", SCRIPT)
bai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bai)

COMMIT = "f932118701a7e46e47f4b634d52ab245c0d83308"
FILTER = """| sed 's/[()",{} ]/\\n/g' | grep -oi "https.*download.*mage$" | grep -vi "i386\\|aarch64" | head -1)"""


def script(app: str, site: str, url: str | None = None, appimage: bool = True) -> str:
    url = url or f"https://api.github.com/repos/{site}/releases"
    tail = FILTER if appimage else """| grep -oi "https.*download.*tar.gz$" | head -1)"""
    return (f"#!/bin/sh\n\n# AM INSTALL SCRIPT VERSION 3.5\nset -u\nAPP={app}\nSITE=\"{site}\"\n\n"
            f"version=$(curl -Ls {url} {tail}\nwget \"$version\" || exit 1\n"
            f"version=$(curl -Ls https://example.org/other | head -1)\n")


def archive(files: dict[str, str | bytes], commit: str = COMMIT) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.PAX_FORMAT,
                      pax_headers={"comment": commit} if commit else {}) as tar:
        for name, text in files.items():
            data = text.encode() if isinstance(text, str) else text
            info = tarfile.TarInfo("AM-main/" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_an_install_script_gives_its_app_and_repository_when_it_takes_an_appimage_from_github():
    assert bai.origin_of(script("openidea", "l0ng-ai/openidea")) == ("openidea", "l0ng-ai/openidea")
    assert bai.origin_of(script("app", "o/r", "https://api.github.com/repos/o/r/releases/latest")) == ("app", "o/r")
    assert bai.origin_of(script("app", "o/r", "https://api.github.com/repos/$SITE/releases")) == ("app", "o/r")
    assert bai.origin_of(script("app", "O/R", "https://api.github.com/repos/o/r/releases?per_page=100")) == ("app",
                                                                                                           "O/R")
    assert bai.origin_of(script("app", "o/r", appimage=False)) is None  # a tarball, not an AppImage
    assert bai.origin_of(script("app", "o/r", "https://api.github.com/repos/other/r/releases")) is None
    assert bai.origin_of(script("app", "o/r", "https://gitlab.com/api/v4/projects/1/releases")) is None
    assert bai.origin_of(script("$APPNAME", "o/r")) is None  # a variable, not a name
    assert bai.origin_of(script("app", "https://example.org")) is None
    assert bai.origin_of(script("app", "o/r").replace("version=", "VERSION=")) is None


def test_the_archive_s_programs_for_x86_64_alone_are_read():
    data = archive({
        "programs/x86_64/openidea": script("openidea", "l0ng-ai/openidea"),
        "programs/x86_64/OpenIDEA-bin": script("OpenIDEA-bin", "l0ng-ai/openidea"),
        "programs/x86_64/twice": script("openidea", "fork/openidea"),  # the same APP elsewhere: both origins
        "programs/x86_64/tarball": script("tarball", "o/tarball", appimage=False),
        "programs/aarch64/arm": script("arm", "o/arm"),
        "programs/x86_64/sub/deep": script("deep", "o/deep"),
        "programs/x86_64/huge": script("huge", "o/huge") + "#" * bai.MAX_MEMBER,
        "programs/x86_64/binary": b"\xff\xfe\x00 not text",
    })
    apps, commit = bai.read_archive(data)
    assert commit == COMMIT
    assert apps == {"openidea": ["l0ng-ai/openidea", "fork/openidea"], "OpenIDEA-bin": ["l0ng-ai/openidea"]}
    assert bai.read_archive(archive({}, commit=""))[1] == "main"


def test_the_index_has_its_format_and_keys_that_find_a_name_written_otherwise():
    index = bai.build({"openidea": ["l0ng-ai/openidea"], "Open-IDEA": ["o/r"], "proxyman": ["P/p"]}, COMMIT,
                      "2026-12-08T03:00:00Z")
    assert index == {
        "schema": 1, "built": "2026-12-08T03:00:00Z", "source": f"ivan-hc/AM@{COMMIT}",
        "apps": {"Open-IDEA": {"origins": [{"kind": "github", "repo": "o/r"}]},
                 "openidea": {"origins": [{"kind": "github", "repo": "l0ng-ai/openidea"}]},
                 "proxyman": {"origins": [{"kind": "github", "repo": "P/p"}]}},
        "keys": {"openidea": ["Open-IDEA", "openidea"], "proxyman": ["proxyman"]}}
    assert bai.key("Open IDEA_v2.x") == "openideav2x"
    assert bai.validate(index) == []


def test_what_is_wrong_with_an_index_is_said():
    index = bai.build({"a": ["o/a"], "b": ["o/b"]}, COMMIT, "2026-12-08T03:00:00Z")
    assert bai.validate([]) == ["not an object"]
    index["apps"]["b"]["origins"].append({"kind": "gitlab", "project": 1})  # an unknown kind passes: skipped later
    assert bai.validate(index) == []
    broken = json.loads(json.dumps(index))
    broken.update(schema=2, built="yesterday")
    broken["apps"]["a"]["origins"] = [{"kind": "github", "repo": "not a repo"}, {"repo": "o/a"}]
    broken["apps"]["c"] = {"origins": []}
    broken["keys"]["x"] = ["b"]
    assert bai.validate(broken) == [
        "schema is not 1", "built is not a UTC time", "app 'a': a github origin without a repository",
        "app 'a': an origin without a kind", "app 'c': no name or no origins", "key 'x': names that are not apps of it"]


def apps(n: int, prefix: str = "app") -> dict[str, list[str]]:
    return {f"{prefix}{i}": [f"o/{prefix}{i}"] for i in range(n)}


def test_the_checks_fail_a_small_index_or_one_that_lost_the_previous_one_s_apps():
    index = bai.build(apps(100), COMMIT, "2026-12-08T03:00:00Z")
    bai.check(index, None, 100)
    with pytest.raises(bai.BuildError, match="only 100 apps, fewer than 101"):
        bai.check(index, None, 101)
    previous = bai.build(apps(100) | apps(12, "gone"), COMMIT, "2026-12-01T03:00:00Z")
    with pytest.raises(bai.BuildError, match="only 100 of the 112 apps of the previous index"):
        bai.check(index, previous, 100)
    previous = bai.build(apps(100) | apps(11, "gone"), COMMIT, "2026-12-01T03:00:00Z")
    bai.check(index, previous, 100)  # 100 of 111: just over 90 % kept
    assert bai.changed(index, previous) and bai.changed(index, None)
    later = bai.build(apps(100), "0" * 40, "2026-12-09T03:00:00Z")
    assert not bai.changed(later, index)  # another commit of AM, the same apps
    index["schema"] = 0
    with pytest.raises(bai.BuildError, match="not valid: schema is not 1"):
        bai.check(index, None, 1)


def test_the_script_writes_the_index_and_says_whether_it_changed(tmp_path, capsys):
    am = tmp_path / "am.tar.gz"
    am.write_bytes(archive({f"programs/x86_64/app{i}": script(f"app{i}", f"o/app{i}") for i in range(5)}))
    out, github = tmp_path / "index.json.gz", tmp_path / "github_output"
    args = ["--archive", str(am), "--min-apps", "5", "--output", str(out), "--github-output", str(github)]
    assert bai.main(args + ["--previous", "none"]) == 0
    first = out.read_bytes()
    index = json.loads(gzip.decompress(first))
    assert len(index["apps"]) == 5 and bai.validate(index) == []
    assert first[4:8] == b"\0\0\0\0"  # no time in the gzip header
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps(index))
    assert bai.main(args + ["--previous", str(previous)]) == 0
    assert github.read_text() == "changed=true\nchanged=false\n"
    assert "(the same apps as the previous index)" in capsys.readouterr().out

    assert bai.main(args[:-2] + ["--previous", "none", "--min-apps", "6"]) == 1
    assert "only 5 apps, fewer than 6" in capsys.readouterr().err
    am.write_bytes(b"not an archive")
    assert bai.main(args + ["--previous", "none"]) == 1
    assert "AM's archive cannot be read" in capsys.readouterr().err
    assert out.read_bytes() == first  # a failed build leaves the file it had


def test_a_previous_index_not_published_yet_is_no_check_but_one_that_cannot_be_read_is_an_error(monkeypatch):
    monkeypatch.setattr(bai, "download", lambda url: None)
    assert bai.load_previous(bai.PUBLISHED) is None
    monkeypatch.setattr(bai, "download", lambda url: b"<html>")
    with pytest.raises(bai.BuildError, match="not an index"):
        bai.load_previous(bai.PUBLISHED)
    monkeypatch.setattr(bai, "download", lambda url: gzip.compress(b'{"apps": {}}'))
    assert bai.load_previous(bai.PUBLISHED) == {"apps": {}}
