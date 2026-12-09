"""Which release a file is, and which asset of a newer release replaces it (docs/APPIMAGE_SOURCE.md decisions A4,
A5; §3 "Binding a file to an origin", `check`).

- A file is bound to an origin only when one of its releases has an asset whose sha256 is the file's (A4). That
  release gives the installed version (its tag), the channel and the asset's name pattern.
- An asset without a sha256 (GitHub gives one only for assets uploaded since mid-2025) of the file's size is the
  file when the `.zsync` beside it names the file's SHA-1 and size: one small request per such asset, at most
  MAX_ZSYNC a file.
- The channel follows the file (A5): a file from a pre-release follows pre-releases (and the releases between them),
  one from a release follows releases only.
- The asset of a newer release is the one whose name matches the pattern with that release's version; when none
  does, the only AppImage of the file's architecture.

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

    @property
    def origin(self) -> Origin:
        return Origin(self.kind, self.repo)


def version(tag: str) -> str:
    """A tag as a version to show: without a leading "v" ("v0.1.33" → "0.1.33")."""
    return tag[1:] if len(tag) > 1 and tag[0] in "vV" and tag[1].isdigit() else tag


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
        return Binding(origin.kind, origin.repo, r.tag, PRERELEASE if r.prerelease else RELEASE,
                       pattern(a.name, r.tag), sha256)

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
    shown = [r for r in releases if channel == PRERELEASE or not r.prerelease]
    return max(shown, key=lambda r: r.published) if shown else None


def _is_appimage(asset: Asset) -> bool:
    return asset.name.lower().endswith(".appimage")


def _arches(name: str) -> set[str]:
    """The architectures an asset's name says, as a word of it ("App-x86_64.AppImage", "app_amd64_v2.AppImage")."""
    lower = name.lower()
    return {arch for arch, names in ARCH_NAMES.items()
            if any(re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", lower) for n in names)}


def asset_for(release: Release, binding: Binding, arch: str) -> Asset | None:
    """The asset of `release` that replaces the bound file: the pattern's, else the only AppImage of `arch`."""
    for v in _versions(release.tag):
        wanted = binding.pattern.replace(VERSION, v)
        for a in release.assets:
            if a.name == wanted:
                return a
    images = [a for a in release.assets if _is_appimage(a)]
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
            out[path] = Binding(**{k: str(b[k]) for k in Binding.__dataclass_fields__})
        except (KeyError, TypeError):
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
