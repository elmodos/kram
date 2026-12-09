"""Where releases come from (docs/APPIMAGE_SOURCE.md §3 Layout): a provider per origin kind turns its host's answer
into `Release` and `Asset`, and everything after it works on these alone.

`Asset.hashes` holds what the host gives: `sha256` from GitHub's `digest`; a later provider may fill it from
`SHA256SUMS`. An asset without one may still be recognised by the SHA-1 in the header of its `.zsync` (zsync.py).

The last answer of each origin is kept in the state folder (`releases/<kind>/<id>.json`), so that a check with
`network` false, or one that hit the rate limit, answers from it.
"""
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from kram.sources.appimage.index import Origin


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int
    hashes: dict[str, str] = field(default_factory=dict, hash=False, compare=True)

    @property
    def sha256(self) -> str:
        return self.hashes.get("sha256", "")


@dataclass(frozen=True)
class Release:
    tag: str
    prerelease: bool
    published: str      # ISO 8601, UTC
    url: str            # its page
    assets: tuple[Asset, ...] = ()


class ProviderError(Exception):
    """A host's refusal. `code`: `auth` (the token was refused), `rate` (the rate limit is spent), `missing` (no such
    repository), `network` (anything else on the way)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# fetch(url, headers) → (status, response headers with lower-case names, body); urllib by default, recorded answers in
# the tests
Fetch = Callable[[str, dict[str, str]], tuple[int, dict[str, str], bytes]]


def cache_path(state_dir: Path, origin: Origin) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", origin.repo)
    return state_dir / "releases" / origin.kind / f"{safe}.json"


def save(state_dir: Path, origin: Origin, releases: list[Release]) -> None:
    path = cache_path(state_dir, origin)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".", suffix=".part")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump([asdict(r) for r in releases], f)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load(state_dir: Path, origin: Origin) -> list[Release] | None:
    """The kept answer of `origin`; None when there is none or it cannot be read."""
    try:
        raw = json.loads(cache_path(state_dir, origin).read_text())
        return [Release(r["tag"], bool(r["prerelease"]), r["published"], r["url"],
                        tuple(Asset(a["name"], a["url"], int(a["size"]), dict(a.get("hashes", {})))
                              for a in r["assets"]))
                for r in raw]
    except (OSError, ValueError, KeyError, TypeError):
        return None
