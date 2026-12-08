#!/usr/bin/env python3
"""Build the AppImage source's index (docs/APPIMAGE_SOURCE.md §2): an app's name → where it is published.

Usage:
  scripts/build_appimage_index.py --output FILE [--archive AM.tar.gz] [--previous FILE|URL|none]
                                  [--min-apps N] [--github-output FILE]

It reads AM's database (ivan-hc/AM, GPL-3.0) as data: the archive of its main branch, the files under
programs/x86_64/, from each only `APP=` and `SITE=`, and only when its first `version=` line asks
api.github.com/repos/<SITE>/releases for an AppImage. Nothing from the archive is executed or shipped.

The checks, any of which fails the build (exit status 1): the index validates, it has at least --min-apps apps,
and at least 90 % of the apps of the previous published index. A previous index that is not published yet (404)
is no check; one that cannot be read is an error.

FILE ending in .gz is written compressed (reproducibly: no time in the gzip header). With --github-output, the
line changed=true or changed=false goes to that file: whether the apps differ from the previous index's.
"""

import argparse
import datetime
import gzip
import io
import json
import re
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

AM_ARCHIVE = "https://codeload.github.com/ivan-hc/AM/tar.gz/main"
AM_REPO = "ivan-hc/AM"
PUBLISHED = "https://github.com/elmodos/kram/releases/download/appimage-index/appimage-index.json.gz"
SCHEMA = 1
MIN_APPS = 8000
KEEP_SHARE = 0.9
MAX_MEMBER = 1 << 20  # an AM script is a few KB: a larger member is not one
MAX_DOWNLOAD = 256 << 20
TIMEOUT = 60

APP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}")
GITHUB_REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
ASSIGNMENT = re.compile(r"""^(APP|SITE)=(["']?)([^"'\s]*)\2\s*$""")
APPIMAGE = re.compile(r"appimage|mage\$", re.IGNORECASE)
BUILT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class BuildError(Exception):
    """The index cannot be built or fails a check."""


# ---------------------------------------------------------------- reading AM's database

def key(name: str) -> str:
    """A name brought to one form: lower case, without `-`, `_`, `.` and spaces ("OpenIDEA" → "openidea")."""
    return re.sub(r"[-_.\s]", "", name.lower())


def origin_of(text: str) -> tuple[str, str] | None:
    """(app, repository) of an AM install script, or None when it does not take an AppImage from GitHub releases."""
    values: dict[str, str] = {}
    version = ""
    for line in text.splitlines():
        if m := ASSIGNMENT.match(line):
            values.setdefault(m.group(1), m.group(3))
        elif line.startswith("version=") and not version:
            version = line
    app, repo = values.get("APP", ""), values.get("SITE", "")
    if not APP_NAME.fullmatch(app) or not GITHUB_REPO.fullmatch(repo) or not version:
        return None
    asks = (f"api.github.com/repos/{repo}/releases", "api.github.com/repos/$SITE/releases",
            'api.github.com/repos/"$SITE"/releases')
    if not any(a.lower() in version.lower() for a in asks) or not APPIMAGE.search(version):
        return None
    return app, repo


def read_archive(data: bytes) -> tuple[dict[str, list[str]], str]:
    """The apps (name → repositories) of AM's archive, and its commit (from the archive's pax header)."""
    apps: dict[str, list[str]] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        commit = tar.pax_headers.get("comment", "")
        for member in tar:
            parts = member.name.split("/")
            if not member.isfile() or len(parts) != 4 or parts[1:3] != ["programs", "x86_64"]:
                continue
            if member.size > MAX_MEMBER:
                continue
            f = tar.extractfile(member)
            if f is None:
                continue
            found = origin_of(f.read().decode("utf-8", "replace"))
            if found is not None:
                app, repo = found
                repos = apps.setdefault(app, [])
                if repo not in repos:
                    repos.append(repo)
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        commit = "main"
    return apps, commit


def build(apps: dict[str, list[str]], commit: str, built: str) -> dict:
    keys: dict[str, list[str]] = {}
    for name in sorted(apps):
        keys.setdefault(key(name), []).append(name)
    return {"schema": SCHEMA, "built": built, "source": f"{AM_REPO}@{commit}",
            "apps": {name: {"origins": [{"kind": "github", "repo": r} for r in apps[name]]} for name in sorted(apps)},
            "keys": dict(sorted(keys.items()))}


# ---------------------------------------------------------------- the checks

def validate(index: object) -> list[str]:
    """What is wrong with an index (§2 Format); empty when it is valid. Origins of kinds other than github are let
    through as long as they have a kind: a source skips the kinds it does not know."""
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


def check(index: dict, previous: dict | None, min_apps: int) -> None:
    if problems := validate(index):
        raise BuildError("the index is not valid: " + "; ".join(problems[:10]))
    count = len(index["apps"])
    if count < min_apps:
        raise BuildError(f"only {count} apps, fewer than {min_apps}: has AM's format changed?")
    if previous is not None:
        before = set(previous.get("apps", {}))
        kept = len(before & set(index["apps"]))
        if before and kept < KEEP_SHARE * len(before):
            raise BuildError(f"only {kept} of the {len(before)} apps of the previous index: has AM's format changed?")


def changed(index: dict, previous: dict | None) -> bool:
    """Whether the apps differ from the previous index's (a new AM commit alone is no change)."""
    return previous is None or previous.get("apps") != index["apps"]


# ---------------------------------------------------------------- files and downloads

def download(url: str) -> bytes | None:
    """The body at `url`; None for a 404."""
    request = urllib.request.Request(url, headers={"User-Agent": "kram-appimage-index"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise BuildError(f"{url}: {e}") from e
    except OSError as e:
        raise BuildError(f"{url}: {e}") from e
    if len(data) > MAX_DOWNLOAD:
        raise BuildError(f"{url}: larger than {MAX_DOWNLOAD} bytes")
    return data


def parse(data: bytes, where: str) -> dict:
    try:
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        index = json.loads(data)
    except (OSError, EOFError, ValueError) as e:
        raise BuildError(f"{where}: not an index: {e}") from e
    if not isinstance(index, dict):
        raise BuildError(f"{where}: not an index")
    return index


def load_previous(where: str) -> dict | None:
    if where == "none":
        return None
    if where.startswith("https://"):
        data = download(where)
        if data is None:
            print(f"no previous index at {where}: not checked against one", file=sys.stderr)
            return None
        return parse(data, where)
    return parse(Path(where).read_bytes(), where)


def write(index: dict, path: Path) -> None:
    text = json.dumps(index, ensure_ascii=False, separators=(",", ":"), sort_keys=False).encode() + b"\n"
    if path.suffix == ".gz":
        buffer = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0, compresslevel=9) as f:
            f.write(text)
        text = buffer.getvalue()
    path.write_bytes(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--archive", help="AM's archive, a file (default: downloaded from GitHub)")
    parser.add_argument("--previous", default=PUBLISHED, help="the previous index: a file, a URL or none")
    parser.add_argument("--min-apps", type=int, default=MIN_APPS)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.archive:
            data = Path(args.archive).read_bytes()
        elif (data := download(AM_ARCHIVE)) is None:
            raise BuildError(f"{AM_ARCHIVE}: not found")
        try:
            apps, commit = read_archive(data)
        except (tarfile.TarError, OSError, EOFError) as e:
            raise BuildError(f"AM's archive cannot be read: {e}") from e
        built = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        index = build(apps, commit, built)
        previous = load_previous(args.previous)
        check(index, previous, args.min_apps)
    except BuildError as e:
        print(f"build_appimage_index: {e}", file=sys.stderr)
        return 1
    write(index, args.output)
    is_changed = changed(index, previous)
    if args.github_output:
        with args.github_output.open("a") as f:
            f.write(f"changed={'true' if is_changed else 'false'}\n")
    print(f"{len(index['apps'])} apps from {index['source']} → {args.output}"
          f"{'' if is_changed else ' (the same apps as the previous index)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
