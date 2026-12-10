"""Which release a file is, and which asset of a newer release replaces it (docs/APPIMAGE_SOURCE.md decisions A4,
A5; §3 "Binding a file to an origin", `check`).

- A file is bound to an origin only when one of its releases has an asset whose sha256 is the file's (A4). That
  release gives the installed version (its tag), the channel and the asset's name pattern.
- An asset without a sha256 (GitHub gives one only for assets uploaded since mid-2025) of the file's size is the
  file when the `.zsync` beside it names the file's SHA-1 and size: one small request per such asset, at most
  MAX_ZSYNC a file.
- The channel follows the file (A5): a file from a pre-release follows pre-releases (and the releases between them),
  one from a release follows releases only.
- A repository may publish several builds of one app in each release (Firefox beta, ESR and stable; GIMP stable,
  git and hybrid), and its tags may say nothing of the version ("continuous", "20261202-160815"). So the build
  follows the name of the asset the file was bound to: the asset of a newer release is the one whose name matches
  the pattern with that release's version, else the one whose name has the same shape (`shape`: the versions,
  dates and commit hashes in it masked). Only when no release read has such an asset (the app renamed its files)
  and the bound release had a single AppImage of the file's architecture: the only AppImage of that architecture.
  The update is the newest release of the channel with such an asset, so a release without a Linux build is passed
  over.
- An asset of the same name as the installed one is a rebuild of the same version (a "continuous" release built
  again), not an update, when the name says a version: AM's scripts see it so too.

The bindings are kept in the state folder (bindings.json), valid while the file's sha256 is the one bound.
"""
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from kram.sources.appimage.index import Origin
from kram.sources.appimage.providers import Asset, Release, zsync

BINDINGS = "bindings.json"
VERSION = "{version}"
RELEASE, PRERELEASE = "release", "prerelease"
MAX_ZSYNC = 3       # the .zsync headers read to bind one file
ARCH_NAMES = {
    "x86_64": ("x86_64", "x86-64", "amd64", "x64"),
    "aarch64": ("aarch64", "arm64"),
    "i686": ("i386", "i686"),
    "armhf": ("armhf", "armv7l", "armv7"),
}


@dataclass(frozen=True)
class Binding:
    kind: str
    repo: str
    tag: str            # the installed release
    channel: str        # RELEASE or PRERELEASE
    pattern: str        # the asset's name with the version as VERSION
    digest: str         # the file's sha256 when it was bound
    asset: str = ""     # the asset's name ("" in bindings kept by older versions: bound again)
    single: bool = False  # the release had no other AppImage of the asset's architecture

    @property
    def origin(self) -> Origin:
        return Origin(self.kind, self.repo)


def version(tag: str) -> str:
    """A tag as a version to show: without a leading "v" ("v0.1.33" → "0.1.33")."""
    return tag[1:] if len(tag) > 1 and tag[0] in "vV" and tag[1].isdigit() else tag


_VERSION_IN_NAME = re.compile(r"(?<![0-9A-Za-z])v?(\d+(?:\.\d+)+(?:[a-z]+\d+)?(?:-\d+)?)(?![0-9A-Za-z.])", re.I)
_COMMIT = re.compile(r"(?<![0-9a-z])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,}(?![0-9a-z])")


def name_version(name: str) -> str:
    """The version an asset's name says: the first dotted number, with a package release ("Firefox-beta-162.0-x86_64.
    AppImage" → "162.0", "GIMP_3.2.8-2-archimage5.0-x86_64.AppImage" → "3.2.8-2"); "" when none."""
    m = _VERSION_IN_NAME.search(name)
    return m.group(1) if m else ""


def shown(tag: str, name: str = "") -> str:
    """The version to show of a release's asset: the tag's when the tag says one, else the asset name's
    ("continuous", "Chromium-stable-158.0.8127.88-x86_64.AppImage" → "158.0.8127.88"), else the tag."""
    if re.search(r"\d\.\d", tag) or not name_version(name):
        return version(tag)
    return name_version(name)


def shape(name: str) -> str:
    """An asset's name with its versions, dates and commit hashes masked: the same for every release of one build
    ("Firefox-beta-#-x#_#.appimage"), different between builds ("Firefox-esr-…", "…-aarch#…")."""
    s = _COMMIT.sub("#", name.lower())
    s = re.sub(r"\d+(?:\.\d+)*(?:[a-z]\d+)?", "#", s)
    return re.sub(r"#(?:[._]#)+(?![a-z])", "#", s)


def _versions(tag: str) -> list[str]:
    """What of a tag may be in an asset's name, longest first: "app-v1.2" → ["app-v1.2", "1.2"]."""
    out = [tag, version(tag)]
    if m := re.search(r"\d+(?:\.\d+)+(?:[-+.][0-9A-Za-z.]+)?", tag):
        out.append(m.group(0))
    return [v for i, v in enumerate(out) if v and v not in out[:i]]


def pattern(name: str, tag: str) -> str:
    """The asset's name with the release's version as VERSION; the name itself when the version is not in it."""
    for v in _versions(tag):
        if v in name:
            return name.replace(v, VERSION, 1)
    return name


def bind(origin: Origin, releases: list[Release], sha256: str, size: int = 0, sha1: str = "",
         header: Callable[[Asset], tuple[str, int] | None] | None = None) -> Binding | None:
    """The binding of a file with `sha256` to `origin`: the release with an asset of that hash; else, with `header`
    (an asset's `.zsync` header), the release whose asset without a hash has the file's `size` and a `.zsync` naming
    its `sha1`. None when none has."""
    def binding(r: Release, a: Asset) -> Binding:
        same_arch = [x for x in r.assets if _is_appimage(x) and _arches(x.name) == _arches(a.name)]
        return Binding(origin.kind, origin.repo, r.tag, PRERELEASE if r.prerelease else RELEASE,
                       pattern(a.name, r.tag), sha256, a.name, len(same_arch) <= 1)

    for r in releases:
        for a in r.assets:
            if a.sha256 and a.sha256 == sha256:
                return binding(r, a)
    if header is None or not sha1 or size <= 0:
        return None
    asked = 0
    for r in releases:
        names = {a.name: a for a in r.assets}
        for a in r.assets:
            z = names.get(a.name + zsync.SUFFIX)
            if a.sha256 or a.size != size or not _is_appimage(a) or z is None:
                continue
            if asked == MAX_ZSYNC:
                return None
            asked += 1
            if header(z) == (sha1, size):
                return binding(r, a)
    return None


def newest(releases: list[Release], channel: str) -> Release | None:
    """The newest release of the channel, by publication."""
    of_channel = [r for r in releases if channel == PRERELEASE or not r.prerelease]
    return max(of_channel, key=lambda r: r.published) if of_channel else None


def update(releases: list[Release], binding: Binding, arch: str) -> tuple[Release, Asset] | None:
    """The newest release of the binding's channel with an asset of the bound build, and that asset. None when no
    release has one."""
    of_channel = sorted((r for r in releases if binding.channel == PRERELEASE or not r.prerelease),
                        key=lambda r: r.published, reverse=True)
    for loose in (False, True):
        for r in of_channel:
            if (a := asset_for(r, binding, arch, loose)) is not None:
                return r, a
    return None


def rebuild(asset: Asset, binding: Binding) -> bool:
    """`asset` is the installed build made again: the same name, and the name says the version."""
    return asset.name == binding.asset and bool(name_version(asset.name))


def _is_appimage(asset: Asset) -> bool:
    return asset.name.lower().endswith(".appimage")


def _arches(name: str) -> set[str]:
    """The architectures an asset's name says, as a word of it ("App-x86_64.AppImage", "app_amd64_v2.AppImage")."""
    lower = name.lower()
    return {arch for arch, names in ARCH_NAMES.items()
            if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", lower) for n in names)}


def asset_for(release: Release, binding: Binding, arch: str, loose: bool = True) -> Asset | None:
    """The asset of `release` that replaces the bound file: the pattern's; else the one of the bound asset's shape;
    else, when `loose` and the bound release had a single AppImage of its architecture, the only AppImage of
    `arch`."""
    for v in _versions(release.tag):
        wanted = binding.pattern.replace(VERSION, v)
        for a in release.assets:
            if a.name == wanted:
                return a
    images = [a for a in release.assets if _is_appimage(a)]
    if binding.asset:
        alike = [a for a in images if shape(a.name) == shape(binding.asset)]
        if len(alike) == 1:
            return alike[0]
        if alike or not binding.single:
            return None
    if not loose:
        return None
    mine = [a for a in images if arch in _arches(a.name)]
    if len(mine) == 1:
        return mine[0]
    generic = [a for a in images if not _arches(a.name)]
    return generic[0] if not mine and len(generic) == 1 else None


# ---------------------------------------------------------------- the store

def load(state_dir: Path) -> dict[str, Binding]:
    try:
        raw = json.loads((state_dir / BINDINGS).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for path, b in (raw.get("files", {}) if isinstance(raw, dict) else {}).items():
        try:
            fields = {k: str(b[k]) for k in ("kind", "repo", "tag", "channel", "pattern", "digest")}
            out[path] = Binding(**fields, asset=str(b.get("asset", "")), single=b.get("single") is True)
        except (KeyError, TypeError, AttributeError):
            continue
    return out


def save(state_dir: Path, bindings: dict[str, Binding]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".bindings-", suffix=".part")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, "files": {p: asdict(b) for p, b in sorted(bindings.items())}}, f, indent=1)
        os.replace(tmp, state_dir / BINDINGS)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
