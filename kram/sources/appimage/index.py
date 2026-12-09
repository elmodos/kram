"""The index of the AppImage source (docs/APPIMAGE_SOURCE.md §2): an app's name → its origins, where it is published.

Two layers: the one the package ships (/usr/share/kram/sources/appimage/index.json) and a fresh one in the source's
state folder, downloaded from Kram's release `appimage-index` when the copy is older than 7 days and the network is
allowed. The newer `built` wins. scripts/build_appimage_index.py writes it; `key` and `validate` here are the format's
one definition, used by both.

Standard library only: the build script imports this module without the rest of Kram.
"""
import gzip
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

SCHEMA = 1
SHIPPED = Path("/usr/share/kram/sources/appimage/index.json")
PUBLISHED = "https://github.com/elmodos/kram/releases/download/appimage-index/appimage-index.json.gz"
FRESH = "index.json"  # in the state folder
MAX_AGE = 7 * 24 * 3600
MAX_DOWNLOAD = 32 << 20
TIMEOUT = 30
KINDS = frozenset({"github"})  # the origins this source knows; others are skipped (decision A3)

APP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}")
GITHUB_REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
BUILT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
# what follows an app's name in a file name: a version ("_0.1.33", "-v2", " 1.0"), an architecture, a build
_NAME_END = re.compile(r"[-_. ]+(?:v?\d|x86[-_]64|amd64|aarch64|arm64|i[3-6]86|linux|appimage\b)", re.IGNORECASE)


@dataclass(frozen=True)
class Origin:
    """Where an app is published: `kind` "github" with `repo` "owner/name"."""
    kind: str
    repo: str

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.repo}"


def key(name: str) -> str:
    """A name brought to one form: lower case, without `-`, `_`, `.` and spaces ("OpenIDEA" → "openidea")."""
    return re.sub(r"[-_.\s]", "", name.lower())


def validate(index: object) -> list[str]:
    """What is wrong with an index; empty when it is valid. Origins of kinds other than github are let through as
    long as they have a kind: a source skips the kinds it does not know."""
    if not isinstance(index, dict):
        return ["not an object"]
    problems = []
    if index.get("schema") != SCHEMA:
        problems.append(f"schema is not {SCHEMA}")
    if not isinstance(index.get("built"), str) or not BUILT.fullmatch(index["built"]):
        problems.append("built is not a UTC time")
    if not isinstance(index.get("source"), str) or not index["source"]:
        problems.append("no source")
    apps, keys = index.get("apps"), index.get("keys")
    if not isinstance(apps, dict) or not isinstance(keys, dict):
        return problems + ["apps or keys is not an object"]
    for name, entry in apps.items():
        origins = entry.get("origins") if isinstance(entry, dict) else None
        if not APP_NAME.fullmatch(name) or not isinstance(origins, list) or not origins:
            problems.append(f"app {name!r}: no name or no origins")
            continue
        for o in origins:
            if not isinstance(o, dict) or not isinstance(o.get("kind"), str) or not o["kind"]:
                problems.append(f"app {name!r}: an origin without a kind")
            elif o["kind"] == "github" and not (isinstance(o.get("repo"), str) and GITHUB_REPO.fullmatch(o["repo"])):
                problems.append(f"app {name!r}: a github origin without a repository")
        if name not in keys.get(key(name), []):
            problems.append(f"app {name!r}: not under its key")
    for k, names in keys.items():
        if not isinstance(names, list) or not names or any(n not in apps or key(n) != k for n in names):
            problems.append(f"key {k!r}: names that are not apps of it")
    return problems


class Index:
    """A loaded, valid index."""

    def __init__(self, data: dict):
        self.built: str = data["built"]
        self.source: str = data["source"]
        self.apps: dict[str, dict] = data["apps"]
        self.keys: dict[str, list[str]] = data["keys"]

    def origins(self, name: str) -> list[Origin]:
        """The known origins of the apps whose name has `name`'s key, in the index's order, each once."""
        out: list[Origin] = []
        for app in self.keys.get(key(name), []):
            for o in self.apps.get(app, {}).get("origins", []):
                if o.get("kind") in KINDS and isinstance(o.get("repo"), str):
                    origin = Origin(o["kind"], o["repo"])
                    if origin not in out:
                        out.append(origin)
        return out

    def lookup(self, desktop_name: str, file_name: str) -> list[Origin]:
        """The origins for a file (§3 Binding, 3.): those of its `.desktop` name first, then of its file name."""
        out: list[Origin] = []
        for name in [desktop_name, *file_names(file_name)]:
            for origin in self.origins(name) if name else []:
                if origin not in out:
                    out.append(origin)
        return out


def file_names(file_name: str) -> list[str]:
    """The names a file's name may be an app's: "OpenIDEA_0.1.33_amd64.appimage" → ["OpenIDEA_0.1.33_amd64",
    "OpenIDEA"]."""
    stem = re.sub(r"\.appimage$", "", file_name, flags=re.IGNORECASE)
    out = [stem]
    if (m := _NAME_END.search(stem)) and m.start() > 0:
        out.append(stem[:m.start()])
    return out


# ---------------------------------------------------------------- the layers

def parse(data: bytes) -> Index | None:
    """An index from its bytes (gzip or not); None when it is not a valid one."""
    try:
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        raw = json.loads(data)
    except (OSError, EOFError, ValueError):
        return None
    return Index(raw) if not validate(raw) else None


def read(path: Path) -> Index | None:
    try:
        return parse(path.read_bytes())
    except OSError:
        return None


def current(state_dir: Path, shipped: Path | None = None) -> Index | None:
    """The newer of the shipped (SHIPPED unless given) and the fresh index; None when there is neither."""
    found = [i for i in (read(shipped or SHIPPED), read(state_dir / FRESH)) if i is not None]
    return max(found, key=lambda i: i.built) if found else None


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "kram-source-appimage"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = response.read(MAX_DOWNLOAD + 1)
    if len(data) > MAX_DOWNLOAD:
        raise OSError(f"larger than {MAX_DOWNLOAD} bytes")
    return data


def stale(state_dir: Path, now: float | None = None) -> bool:
    """Whether the fresh copy is missing or was downloaded more than 7 days ago."""
    try:
        age = (time.time() if now is None else now) - (state_dir / FRESH).stat().st_mtime
    except OSError:
        return True
    return age > MAX_AGE


def refresh(state_dir: Path, fetch: Callable[[str], bytes] = download, url: str = PUBLISHED) -> str:
    """Download the fresh index into the state folder. The error as text, empty when it was downloaded; on an
    error the copy there is kept. The caller asks only when `stale` and the network is allowed.

    Not published (404) is no error: the shipped copy is used. It is so until the first `appimage-index` release,
    and the shipped copy is never older than a package's build."""
    try:
        data = fetch(url)
    except urllib.error.HTTPError as e:
        return "" if e.code == 404 else str(e.reason or e)
    except (OSError, urllib.error.URLError) as e:  # timeouts and DNS are OSErrors too
        return str(getattr(e, "reason", None) or e)
    index = parse(data)
    if index is None:
        return "not a valid index"
    state_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".index-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)
        os.replace(tmp, state_dir / FRESH)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return ""
