"""The AppImage source's `check` (docs/APPIMAGE_SOURCE.md §3, step A6): GitHub's releases read from recorded answers
(tests/data/sources/appimage/github/, trimmed), a file bound to its release by its sha256, the channel it follows,
the asset of a newer release, the errors and warnings; and the conformance test with `network` false.

The recorded answers are real (2026-12-09); a test that needs a file of a release gives the asset of that release
the made-up file's hash, as the file cannot have the real one."""
import copy
import hashlib
import json
import os
import time
from pathlib import Path

import pytest
from appimage_kit import elf
from test_source_appimage import made

from kram.sources import conformance, manifest
from kram.sources.appimage import index, inventory, pick, source
from kram.sources.appimage.index import Origin
from kram.sources.appimage.providers import Asset, ProviderError, Release, github, zsync

ROOT = Path(__file__).resolve().parent.parent
RECORDED = Path(__file__).parent / "data" / "sources" / "appimage" / "github"
MANIFEST = ROOT / "data" / "sources" / "appimage.toml"
OPENIDEA, PROXYMAN = "l0ng-ai/openidea", "ProxymanApp/proxyman-windows-linux"
TOKEN = "ghp_made_up_for_the_tests"


def recorded(repo: str) -> list[dict]:
    return json.loads((RECORDED / (repo.replace("/", "_") + ".json")).read_text())


class GitHub:
    """FETCH with recorded answers: `pages[repo]` is the whole list of releases, served in pages as asked. The
    requests are kept; `status` answers every request with that status instead. `files[url]`: a download (a .zsync),
    served from the start up to its Range."""

    def __init__(self):
        self.pages: dict[str, list[dict]] = {}
        self.files: dict[str, bytes] = {}
        self.requests: list[tuple[str, dict]] = []
        self.status, self.headers = 200, {}

    def __call__(self, url, headers):
        self.requests.append((url, headers))
        if self.status != 200:
            return self.status, self.headers, b'{"message": "no"}'
        if not url.startswith(github.API):
            if url not in self.files:
                return 404, {}, b"Not Found"
            end = int(headers["Range"].removeprefix("bytes=0-")) + 1
            return 206, {}, self.files[url][:end]
        repo, query = url.removeprefix(github.API + "/repos/").split("/releases?")
        args = dict(part.split("=") for part in query.split("&"))
        per_page, number = int(args["per_page"]), int(args["page"])
        if repo not in self.pages:
            return 404, {}, b'{"message": "Not Found"}'
        chunk = self.pages[repo][(number - 1) * per_page:number * per_page]
        return 200, {"x-ratelimit-remaining": "4999"}, json.dumps(chunk).encode()

    def asked(self) -> list[str]:
        return [url.removeprefix(github.API + "/repos/") for url, _h in self.requests]


def zsync_file(data: bytes, name: str) -> bytes:
    """The .zsync of `data` as zsyncmake writes it: the header, an empty line, then binary block checksums."""
    return (f"zsync: 0.6.2\nFilename: {name}\nMTime: Sun, 11 May 2025 19:38:00 +0000\nBlocksize: 2048\n"
            f"Length: {len(data)}\nHash-Lengths: 2,2,5\nURL: {name}\n"
            f"SHA-1: {hashlib.sha1(data).hexdigest()}\n\n").encode() + bytes(range(256)) * 64


def with_digest(releases: list[dict], tag: str, name: str, sha256: str) -> list[dict]:
    out = copy.deepcopy(releases)
    asset = next(a for r in out if r["tag_name"] == tag for a in r["assets"] if a["name"] == name)
    asset["digest"] = "sha256:" + sha256
    return out


# ---------------------------------------------------------------- GitHub

def test_github_s_releases_become_releases_and_assets():
    get = GitHub()
    get.pages = {OPENIDEA: recorded(OPENIDEA)}
    found = github.newest(OPENIDEA, TOKEN, get)
    assert [(r.tag, r.prerelease) for r in found[:3]] == [
        ("v0.1.59", False), ("v0.1.59-nightly.20261207", True), ("v0.1.58", False)]
    amd64 = next(a for a in found[0].assets if a.name == "OpenIDEA_0.1.59_amd64.AppImage")
    assert amd64.url == "https://github.com/l0ng-ai/openidea/releases/download/v0.1.59/OpenIDEA_0.1.59_amd64.AppImage"
    assert len(amd64.sha256) == 64 and amd64.size > 0
    assert found[0].url == "https://github.com/l0ng-ai/openidea/releases/tag/v0.1.59"
    [(url, headers)] = get.requests
    assert url == "https://api.github.com/repos/l0ng-ai/openidea/releases?per_page=30&page=1"
    assert headers["Authorization"] == f"Bearer {TOKEN}" and headers["X-GitHub-Api-Version"]


def test_drafts_and_assets_without_an_https_address_are_left_out():
    found = github.release({"tag_name": "v1", "draft": False, "html_url": "http://insecure", "published_at": "x",
                            "assets": [{"name": "a.AppImage", "browser_download_url": "http://x/a", "size": 1},
                                       {"name": "b.AppImage", "browser_download_url": "https://x/b", "size": 2,
                                        "digest": "sha1:abc"}]})
    assert found == Release("v1", False, "x", "", (Asset("b.AppImage", "https://x/b", 2, {}),))
    assert github.release({"tag_name": "v2", "draft": True}) is None


@pytest.mark.parametrize("status, headers, code", [
    (401, {}, "auth"), (403, {"x-ratelimit-remaining": "0"}, "rate"), (429, {}, "rate"), (404, {}, "missing"),
    (403, {"x-ratelimit-remaining": "10"}, "network"), (502, {}, "network")])
def test_github_s_refusals_are_told_apart(status, headers, code):
    with pytest.raises(ProviderError) as e:
        github.page(OPENIDEA, TOKEN, get=lambda url, h: (status, headers, b"{}"))
    assert e.value.code == code
    with pytest.raises(ProviderError, match="not JSON"):
        github.page(OPENIDEA, TOKEN, get=lambda url, h: (200, {}, b"<html>"))


def test_the_search_reads_older_pages_until_the_hash_is_found():
    entries = [{"tag_name": f"v{i}", "published_at": f"2026-01-01T00:00:{i:02d}Z", "html_url": "https://x",
                "assets": [{"name": f"a-{i}.AppImage", "browser_download_url": "https://x/a", "size": 1,
                            "digest": f"sha256:{i:064x}"}]} for i in range(250, 0, -1)]
    get = GitHub()
    get.pages = {OPENIDEA: entries}
    found, hit = github.search(OPENIDEA, TOKEN, f"{120:064x}", get=get)
    assert hit and len(found) == 200 and len(get.requests) == 2  # page 2 had it
    found, hit = github.search(OPENIDEA, TOKEN, "f" * 64, get=get)
    assert not hit and len(found) == 250  # the last page was short: no more


def test_a_zsync_header_gives_the_sha1_and_length():
    data = b"an image"
    z = zsync_file(data, "App-1.AppImage")
    assert zsync.parse(z) == (hashlib.sha1(data).hexdigest(), len(data))
    assert zsync.parse(b"<html>Not Found</html>") is None
    assert zsync.parse(b"zsync: 0.6.2\nLength: 12\n\n") is None  # no SHA-1
    assert zsync.parse(z.replace(b"Length: 8", b"Length: x")) is None
    get = GitHub()
    get.files["https://x/App-1.AppImage.zsync"] = z
    assert zsync.header("https://x/App-1.AppImage.zsync", get) == (hashlib.sha1(data).hexdigest(), len(data))
    [(url, headers)] = get.requests
    assert headers["Range"] == "bytes=0-4095" and "Authorization" not in headers  # never the token to a download
    assert zsync.header("https://x/missing.zsync", get) is None


# ---------------------------------------------------------------- picking

def releases_of(repo: str) -> list[Release]:
    return [github.release(r) for r in recorded(repo)]


def test_versions_and_name_patterns():
    assert [pick.version(t) for t in ("v0.1.33", "26.3.0", "version-2", "v")] == ["0.1.33", "26.3.0", "version-2",
                                                                                  "v"]
    assert pick.pattern("OpenIDEA_0.1.59_amd64.AppImage", "v0.1.59") == "OpenIDEA_{version}_amd64.AppImage"
    assert pick.pattern("OpenIDEA_0.1.59-nightly.20261207_amd64.AppImage",
                        "v0.1.59-nightly.20261207") == "OpenIDEA_{version}_amd64.AppImage"
    assert pick.pattern("Proxyman-26.3.0.AppImage", "26.3.0") == "Proxyman-{version}.AppImage"
    assert pick.pattern("app-x86_64.AppImage", "nightly") == "app-x86_64.AppImage"


def test_a_file_binds_to_the_release_with_its_hash_and_follows_its_channel():
    found = releases_of(OPENIDEA)
    release_asset = next(a for a in found[5].assets if a.name == "OpenIDEA_0.1.57_amd64.AppImage")
    binding = pick.bind(Origin("github", OPENIDEA), found, release_asset.sha256)
    assert (binding.tag, binding.channel, binding.pattern) == ("v0.1.57", "release", "OpenIDEA_{version}_amd64.AppImage")
    newer = pick.newest(found, binding.channel)
    assert newer.tag == "v0.1.59"
    assert pick.asset_for(newer, binding, "x86_64").name == "OpenIDEA_0.1.59_amd64.AppImage"  # not aarch64, not .sig

    nightly = next(a for a in found[3].assets if a.name.endswith("_amd64.AppImage"))
    binding = pick.bind(Origin("github", OPENIDEA), found, nightly.sha256)
    assert (binding.tag, binding.channel) == ("v0.1.58-nightly.20261205", "prerelease")
    assert pick.newest(found, binding.channel).tag == "v0.1.59"  # a release newer than the nightlies counts too
    assert pick.bind(Origin("github", OPENIDEA), found, "0" * 64) is None


def test_without_the_pattern_the_only_appimage_of_the_architecture():
    def release(*names):
        return Release("v2", False, "2026-01-01T00:00:00Z", "", tuple(Asset(n, "https://x/" + n, 1, {}) for n in names))
    binding = pick.Binding("github", "o/r", "v1", "release", "Renamed-{version}.AppImage", "0" * 64)
    assert pick.asset_for(release("App-2-x86_64.AppImage", "App-2-arm64.AppImage", "App-2-x86_64.AppImage.zsync"),
                          binding, "x86_64").name == "App-2-x86_64.AppImage"
    assert pick.asset_for(release("App-2.AppImage", "App-2.tar.gz"), binding, "x86_64").name == "App-2.AppImage"
    assert pick.asset_for(release("A-2-x86_64.AppImage", "B-2-x86_64.AppImage"), binding, "x86_64") is None
    assert pick.asset_for(release("App-2-aarch64.AppImage"), binding, "x86_64") is None


def test_several_builds_in_one_repository_each_follow_their_own():
    """ivan-hc/Firefox-appimage: a daily snapshot holds every build (beta, ESR, stable), "continuous-stable" the
    stable one only and is published last; ivan-hc/GIMP-appimage: stable, git and hybrid in releases of their own;
    the tags say no version (names trimmed from the real ones, 2026-12-10)."""
    def release(tag, published, *names, prerelease=False):
        return Release(tag, prerelease, published, "",
                       tuple(Asset(n, "https://x/" + tag + "/" + n, 1, {"sha256": f"{tag}/{n}"}) for n in names))
    old = release("20261202-160815", "2026-12-02T16:08:31Z", "Firefox-beta-162.0-x86_64.AppImage",
                  "Firefox-esr-153.8.0-aarch64.AppImage", "Firefox-esr-153.8.0-x86_64.AppImage",
                  "Firefox-stable-161.0.1-x86_64.AppImage", "Firefox-stable-161.0.1-x86_64.AppImage.zsync")
    new = release("20261210-085326", "2026-12-10T08:53:41Z", "Firefox-beta-163.0-x86_64.AppImage",
                  "Firefox-esr-153.9.0-aarch64.AppImage", "Firefox-esr-153.9.0-x86_64.AppImage",
                  "Firefox-stable-162.0-x86_64.AppImage")
    stable = release("continuous-stable", "2026-12-10T08:53:46Z", "Firefox-stable-162.0-x86_64.AppImage")
    windows = release("continuous-windows", "2026-12-10T09:00:00Z", "Firefox-162.0.exe")  # no Linux build
    found, origin = [windows, stable, new, old], Origin("github", "ivan-hc/Firefox-appimage")

    def updated(name, arch="x86_64"):
        binding = pick.bind(origin, found, f"20261202-160815/{name}")
        r, a = pick.update(found, binding, arch)
        return pick.shown(binding.tag, binding.asset), pick.shown(r.tag, a.name), a.name

    assert updated("Firefox-beta-162.0-x86_64.AppImage") == ("162.0", "163.0", "Firefox-beta-163.0-x86_64.AppImage")
    assert updated("Firefox-esr-153.8.0-aarch64.AppImage", "aarch64") == (
        "153.8.0", "153.9.0", "Firefox-esr-153.9.0-aarch64.AppImage")
    assert updated("Firefox-stable-161.0.1-x86_64.AppImage") == (
        "161.0.1", "162.0", "Firefox-stable-162.0-x86_64.AppImage")
    assert not pick.bind(origin, found, "20261202-160815/Firefox-beta-162.0-x86_64.AppImage").single

    # Chromium's "continuous" built again: the same name, a new hash; not an update
    rebuilt = release("continuous", "2026-12-10T04:56:14Z", "Chromium-stable-158.0.8127.88-x86_64.AppImage")
    first = release("20261208-032501", "2026-12-08T03:25:15Z", "Chromium-stable-158.0.8127.88-x86_64.AppImage",
                    "Chromium-beta-159.0.8154.13-x86_64.AppImage")
    binding = pick.bind(Origin("github", "ivan-hc/Chromium-Web-Browser-appimage"), [rebuilt, first],
                        "20261208-032501/Chromium-stable-158.0.8127.88-x86_64.AppImage")
    _, asset = pick.update([rebuilt, first], binding, "x86_64")
    assert asset.sha256 != binding.digest and pick.rebuild(asset, binding)

    # GIMP: the hybrid build is the only AppImage of its release, git's is newer: still the hybrid
    gimp = [release("continuous-git", "2026-12-10T00:00:00Z",
                    "GNU-Image-Manipulation-Program_GIT_59907.192c9cfc522-1-archimage5.0-x86_64.AppImage",
                    prerelease=True),
            release("continuous-stable", "2026-12-06T00:00:00Z",
                    "GNU-Image-Manipulation-Program_3.2.8-2-archimage5.0-x86_64.AppImage"),
            release("continuous-hybrid", "2026-01-01T00:00:00Z",
                    "GNU-Image-Manipulation-Program_2.10.38-5-Hybrid-with-python2-from-Debian-Buster-archimage4.9-"
                    "x86_64.AppImage", prerelease=True)]
    hybrid = gimp[2].assets[0]
    binding = pick.bind(Origin("github", "ivan-hc/GIMP-appimage"), gimp, hybrid.sha256)
    assert binding.single and pick.update(gimp, binding, "x86_64")[1] == hybrid
    assert pick.shown(binding.tag, binding.asset) == "2.10.38-5"
    git = pick.bind(Origin("github", "ivan-hc/GIMP-appimage"), gimp, gimp[0].assets[0].sha256)
    assert pick.update(gimp, git, "x86_64")[1] == gimp[0].assets[0]  # the next commit's name has the same shape
    assert pick.shape(gimp[0].assets[0].name) == pick.shape(
        "GNU-Image-Manipulation-Program_GIT_59950.0a1b2c3d4e-1-archimage5.0-x86_64.AppImage")


def test_versions_said_by_asset_names():
    assert pick.name_version("Chromium-stable-158.0.8127.88-x86_64.AppImage") == "158.0.8127.88"
    assert pick.name_version("Firefox-nightly-164.0a1-x86_64.AppImage") == "164.0a1"
    assert pick.name_version("app-x86_64.AppImage") == ""
    assert pick.shown("v0.1.59", "OpenIDEA_0.1.59_amd64.AppImage") == "0.1.59"  # the tag's when it says one
    assert pick.shown("continuous", "app-x86_64.AppImage") == "continuous"
    assert pick.shape("Firefox-esr-153.8.0-aarch64.AppImage") != pick.shape("Firefox-esr-153.9.0-x86_64.AppImage")


def test_the_bindings_are_kept(tmp_path):
    bindings = {"/a.AppImage": pick.Binding("github", "o/r", "v1", "release", "a-{version}.AppImage", "0" * 64)}
    pick.save(tmp_path, bindings)
    assert pick.load(tmp_path) == bindings
    (tmp_path / pick.BINDINGS).write_text('{"files": {"/b": {"kind": "github"}}}')
    assert pick.load(tmp_path) == {}


# ---------------------------------------------------------------- check

@pytest.fixture(name="home")
def home_fixture(tmp_path, monkeypatch):
    """Applications in a home folder of its own, a shipped index that knows OpenIDEA and Proxyman, the .desktop of
    an image read without unsquashfs, and GitHub's recorded answers."""
    apps, state = tmp_path / "Applications", tmp_path / "state"
    apps.mkdir()
    state.mkdir()
    shipped = tmp_path / "index.json"
    shipped.write_text(json.dumps(made({"openidea": [OPENIDEA], "proxyman": [PROXYMAN]})))
    (state / index.FRESH).write_text(shipped.read_text())  # fresh: no download
    monkeypatch.setattr(index, "SHIPPED", shipped)
    desktop: dict[str, tuple[str, str]] = {}  # a file's name → its .desktop Name and version
    monkeypatch.setattr(inventory, "read_desktop",
                        lambda path, offset, run=None: desktop.get(os.path.basename(path), ("", "")))
    get = GitHub()
    get.pages = {OPENIDEA: recorded(OPENIDEA), PROXYMAN: recorded(PROXYMAN)}
    monkeypatch.setattr(source, "FETCH", get)
    return {"apps": apps, "state": state, "get": get, "tmp": tmp_path, "desktop": desktop}


def image(where: Path, name: str, content: bytes = b"") -> tuple[Path, str]:
    """A made-up type 2 image (an ELF header and bytes of its name) and its sha256."""
    path = where / name
    path.write_bytes(elf() + (content or name.encode()))
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def request(h, network=True, trigger="user", token=TOKEN, **settings) -> dict:
    lines = [f'folders = [{{ path = "{h["apps"]}", recursive = false }}]']
    lines += [f"{k} = {json.dumps(v)}" for k, v in settings.items()]
    (h["tmp"] / "settings.toml").write_text("\n".join(lines) + "\n")
    req = {"protocol": 1, "command": "check", "settings_file": str(h["tmp"] / "settings.toml"),
           "state_dir": str(h["state"]),
           "context": {"trigger": trigger, "network": network, "metered": False, "interactive": True}}
    if token:
        req["secrets"] = {"github_token": token}
    return req


def answer(req: dict, capsys, log: list[str] | None = None) -> dict:
    """The check's result or error; its log lines (Reload's details) into `log`."""
    with pytest.raises(SystemExit):
        source.check(req)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert all(line["type"] == "log" for line in lines[:-1]), lines
    if log is not None:
        log += [line["text"] for line in lines[:-1]]
    return lines[-1]


def test_a_file_of_an_older_release_has_an_update_and_the_check_without_network_keeps_it(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.appimage")  # renamed or not: the hash says what it is
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", sha)
    log: list[str] = []
    out = answer(request(home), capsys, log)
    assert out["type"] == "result" and out["cached"] is False and out["warnings"] == []
    assert log == ["1 AppImage file found", "Reading OpenIDEA_0.1.57_amd64.appimage",
                   "    No update information inside: looking it up in the index", "    Asking GitHub: l0ng-ai/openidea",
                   "    Found: l0ng-ai/openidea, release 0.1.57", "    Update available: 0.1.57 → 0.1.59"]
    [item] = out["items"]
    new = next(a for a in recorded(OPENIDEA)[0]["assets"] if a["name"] == "OpenIDEA_0.1.59_amd64.AppImage")
    assert item == {"id": str(path), "name": "openidea", "installed": "0.1.57", "available": "0.1.59",
                    "url": "https://github.com/l0ng-ai/openidea/releases/tag/v0.1.59",
                    "fields": {"origin": OPENIDEA, "folder": str(home["apps"]), "download": new["size"]}}
    assert home["get"].asked() == ["l0ng-ai/openidea/releases?per_page=30&page=1"]  # bound from the newest page
    plan = json.loads((home["state"] / source.PLAN).read_text())[str(path)]
    assert plan["url"] == new["browser_download_url"] and plan["sha256"] == new["digest"].removeprefix("sha256:")
    assert (plan["file_size"], plan["tag"], plan["asset"]) == (path.stat().st_size, "v0.1.59", new["name"])
    kept = pick.load(home["state"])[str(path)]
    assert (kept.tag, kept.asset, kept.single) == ("v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", True)

    home["get"].requests.clear()
    offline = answer(request(home, network=False, token=""), capsys)
    assert offline["items"] == out["items"] and offline["cached"] is True and home["get"].requests == []


def test_a_binding_kept_without_the_asset_s_name_is_bound_again_when_online(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.appimage")
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", sha)
    old = pick.Binding("github", OPENIDEA, "v0.1.57", "release", "OpenIDEA_{version}_amd64.AppImage", sha)
    pick.save(home["state"], {str(path): old})  # as 0.19 kept it
    offline = answer(request(home, network=False, token=""), capsys)
    assert pick.load(home["state"])[str(path)] == old and offline["warnings"] == []  # offline: kept as it is
    [item] = answer(request(home), capsys)["items"]
    assert item["available"] == "0.1.59"
    assert pick.load(home["state"])[str(path)].asset == "OpenIDEA_0.1.57_amd64.AppImage"


def test_a_file_of_a_pre_release_follows_the_pre_releases(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA-nightly.AppImage")
    home["desktop"]["OpenIDEA-nightly.AppImage"] = ("OpenIDEA", "")  # the file's name alone finds nothing
    name = "OpenIDEA_0.1.58-nightly.20261204_amd64.AppImage"
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.58-nightly.20261204", name, sha)
    [item] = answer(request(home), capsys)["items"]
    # the newest of its channel by publication: the release 0.1.59 came after the last nightly
    assert (item["installed"], item["available"]) == ("0.1.58-nightly.20261204", "0.1.59")


def test_the_desktop_name_finds_the_origin_and_the_update_information_too(home, capsys):
    proxy, sha = image(home["apps"], "renamed.AppImage")
    releases = recorded(PROXYMAN)
    older = releases[1]
    appimage_name = next(a["name"] for a in older["assets"] if a["name"].endswith(".AppImage"))
    home["get"].pages[PROXYMAN] = with_digest(releases, older["tag_name"], appimage_name, sha)
    home["desktop"]["renamed.AppImage"] = ("Proxyman", "")
    other = home["apps"] / "zsync.AppImage"  # .upd_info names a repository the index does not know
    other.write_bytes(elf(update_info="gh-releases-zsync|l0ng-ai|openidea|latest|*.zsync") + b"other")
    other_sha = hashlib.sha256(other.read_bytes()).hexdigest()
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.58", "OpenIDEA_0.1.58_amd64.AppImage",
                                              other_sha)
    items = {i["id"]: i for i in answer(request(home), capsys)["items"]}
    assert items[str(proxy)]["installed"] == older["tag_name"] and items[str(proxy)]["available"] == "26.3.0"
    assert items[str(proxy)]["name"] == "Proxyman"
    assert items[str(other)]["installed"] == "0.1.58" and items[str(other)]["available"] == "0.1.59"


def test_a_file_bound_on_an_older_page_is_found_by_the_search(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.33_amd64.AppImage")
    old = {"tag_name": "v0.1.33", "prerelease": False, "draft": False, "published_at": "2026-10-01T00:00:00Z",
           "html_url": "https://github.com/l0ng-ai/openidea/releases/tag/v0.1.33",
           "assets": [{"name": "OpenIDEA_0.1.33_amd64.AppImage", "size": 1, "digest": "sha256:" + sha,
                       "browser_download_url": "https://github.com/l0ng-ai/openidea/releases/download/v0.1.33/x"}]}
    filler = [{**recorded(OPENIDEA)[2], "tag_name": f"v0.1.{40 + i}-fill", "prerelease": True} for i in range(100)]
    home["get"].pages[OPENIDEA] = recorded(OPENIDEA) + filler + [old]
    [item] = answer(request(home), capsys)["items"]
    assert item["installed"] == "0.1.33" and item["available"] == "0.1.59"
    assert home["get"].asked() == ["l0ng-ai/openidea/releases?per_page=30&page=1",
                                   "l0ng-ai/openidea/releases?per_page=100&page=1",
                                   "l0ng-ai/openidea/releases?per_page=100&page=2"]
    home["get"].requests.clear()
    answer(request(home), capsys)
    assert home["get"].asked() == ["l0ng-ai/openidea/releases?per_page=30&page=1"]  # bound: the newest page alone


def test_files_that_bind_to_nothing_are_counted_and_not_searched_again_for_a_week(home, capsys):
    image(home["apps"], "OpenIDEA_9.9.9.AppImage")  # its hash is in no release
    image(home["apps"], "Unknown.AppImage")          # no origin at all
    (home["apps"] / "old.AppImage").write_bytes(elf(kind=b"AI\x01"))
    out = answer(request(home), capsys)
    assert out["items"] == [] and out["warnings"] == [
        "2 AppImage files were not recognised.", "1 AppImage file is of the old type 1, which is not supported."]
    assert len(home["get"].requests) == 2  # OpenIDEA: the newest page, then the search's one page
    home["get"].requests.clear()
    assert answer(request(home), capsys)["warnings"][0] == "2 AppImage files were not recognised."
    assert home["get"].requests == []


def test_a_refused_token_is_the_auth_error_at_its_setting(home, capsys):
    image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    home["get"].status = 401
    out = answer(request(home), capsys)
    assert out == {"type": "error", "code": "auth", "setting": "github_token", "url": "https://github.com/settings/tokens",
                   "message": "GitHub refused the token: it may have expired or been revoked."}
    out = answer(request(home, token=""), capsys)
    assert (out["code"], out["setting"]) == ("auth", "github_token")


def test_a_spent_rate_limit_answers_from_the_last_check_with_a_warning(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", sha)
    first = answer(request(home), capsys)
    home["get"].status, home["get"].headers = 403, {"x-ratelimit-remaining": "0"}
    out = answer(request(home), capsys)
    assert out["items"] == first["items"]
    assert out["warnings"] == ["GitHub's limit of requests is spent: some updates are from the last check."]


def zsync_only(releases: list[dict], tag: str, name: str, data: bytes) -> tuple[list[dict], str]:
    """`releases` with the asset `name` of `tag` as GitHub gives one uploaded before mid-2025: no digest, the file's
    size, and its .zsync beside it. (releases, the .zsync's address)"""
    out = copy.deepcopy(releases)
    release = next(r for r in out if r["tag_name"] == tag)
    asset = next(a for a in release["assets"] if a["name"] == name)
    asset["digest"], asset["size"] = None, len(data)
    url = asset["browser_download_url"] + ".zsync"
    release["assets"].append({"name": name + ".zsync", "size": 90000, "digest": None, "browser_download_url": url})
    return out, url


def test_a_file_of_a_release_without_checksums_binds_by_its_zsync(home, capsys):
    # GitHub has no digest for assets uploaded before mid-2025 (CPU-X 5.3.1): the .zsync beside one names its SHA-1
    path, _sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    data = path.read_bytes()
    name = "OpenIDEA_0.1.57_amd64.AppImage"
    pages, url = zsync_only(recorded(OPENIDEA), "v0.1.57", name, data)
    home["get"].pages[OPENIDEA] = pages
    home["get"].files[url] = zsync_file(data, name)
    out = answer(request(home), capsys)
    [item] = out["items"]
    assert (item["installed"], item["available"]) == ("0.1.57", "0.1.59") and out["warnings"] == []
    assert home["get"].asked() == ["l0ng-ai/openidea/releases?per_page=30&page=1", url]  # one small request
    assert pick.load(home["state"])[str(path)].tag == "v0.1.57"

    # another file of that size whose SHA-1 the .zsync does not name binds to nothing
    path.write_bytes(data[:-1] + b"!")
    home["get"].requests.clear()
    out = answer(request(home), capsys)
    assert out["items"] == [] and out["warnings"] == ["1 AppImage file was not recognised."]


def test_a_file_left_unbound_by_the_older_rules_is_searched_again(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    data = path.read_bytes()
    name = "OpenIDEA_0.1.57_amd64.AppImage"
    pages, url = zsync_only(recorded(OPENIDEA), "v0.1.57", name, data)
    home["get"].pages[OPENIDEA] = pages
    home["get"].files[url] = zsync_file(data, name)
    # what the first version (no .zsync) left: searched a minute ago, nothing found
    (home["state"] / source.UNBOUND).write_text(json.dumps({str(path): {"sha256": sha, "at": int(time.time()) - 60}}))
    [item] = answer(request(home), capsys)["items"]
    assert item["installed"] == "0.1.57"


def test_the_search_stops_at_a_page_with_an_asset_of_the_file_s_size():
    entries = [{"tag_name": f"v{i}", "published_at": f"2026-01-01T00:00:{i:02d}Z", "html_url": "https://x",
                "assets": [{"name": f"a-{i}.AppImage", "browser_download_url": "https://x/a", "size": i}]}
               for i in range(250, 0, -1)]
    get = GitHub()
    get.pages = {OPENIDEA: entries}
    found, hit = github.search(OPENIDEA, TOKEN, "f" * 64, get=get, size=120)
    assert hit and len(found) == 200 and len(get.requests) == 2


def test_an_update_without_a_checksum_is_not_offered(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    pages = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", sha)
    next(a for a in pages[0]["assets"] if a["name"] == "OpenIDEA_0.1.59_amd64.AppImage")["digest"] = None
    home["get"].pages[OPENIDEA] = pages
    out = answer(request(home), capsys)
    assert out["items"] == [] and out["warnings"] == ["1 update has no checksum on GitHub and is not offered."]


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anything")
def test_a_file_the_user_cannot_replace_has_a_note(home, capsys):
    path, sha = image(home["apps"], "OpenIDEA_0.1.57_amd64.AppImage")
    home["get"].pages[OPENIDEA] = with_digest(recorded(OPENIDEA), "v0.1.57", "OpenIDEA_0.1.57_amd64.AppImage", sha)
    home["apps"].chmod(0o555)
    try:
        [item] = answer(request(home), capsys)["items"]
    finally:
        home["apps"].chmod(0o755)
    assert item["note"] == "No permission to replace this file."


def test_a_timer_run_answers_from_the_last_check_until_its_time(home, capsys):
    (home["state"] / source.LAST_CHECK).write_text(json.dumps(
        {"checked_at": source._now(), "items": [{"id": "/kept"}], "warnings": []}))
    out = answer(request(home, trigger="timer"), capsys)
    assert out["items"] == [{"id": "/kept"}] and out["cached"] is True and home["get"].requests == []


def test_the_defaults_are_the_manifest_s():
    assert source.DEFAULTS == manifest.load(MANIFEST).defaults()


def test_conformance_with_network_false(tmp_path):
    program = tmp_path / "appimage"
    program.write_text(f'#!/bin/sh\nPYTHONPATH="{ROOT}" exec python3 -m kram.sources.appimage "$@"\n')
    program.chmod(0o755)
    local = tmp_path / "appimage.toml"
    local.write_text(MANIFEST.read_text().replace('exec = "/usr/libexec/kram/sources/appimage"', f'exec = "{program}"'))
    (tmp_path / "home" / "Applications").mkdir(parents=True)
    image(tmp_path / "home" / "Applications", "Some.AppImage")
    found = conformance.run_checks(local, env={"HOME": str(tmp_path / "home")})
    assert [c.name for c in found if not c.ok] == [], [c for c in found if not c.ok]
