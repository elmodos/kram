"""The AppImage files in the user's folders (docs/APPIMAGE_SOURCE.md §3 "Recognising a file").

1. Walk each folder, into its subfolders where its Recursive box says so: hidden folders are skipped, symbolic links
   are not followed (neither to folders nor to files: replacing a file in place must replace the file, not a link
   to it; the file a link points at is found where it is, when it is in a walked folder), at most 8 levels deep, a
   file reached twice (device and inode) counted once.
2. A candidate: a name ending in `.appimage` in any case, or, with "Only files named *.appimage" off, any regular
   file over 1 MB.
3. An AppImage: ELF magic and `AI\\x02` at offset 8 (type 2). Type 1 images are counted and skipped.
4. The architecture from the ELF header; the squashfs right after the section headers; the `.upd_info` section.
5. `unsquashfs -o <offset> -cat` of the top `*.desktop`: `Name` and `X-AppImage-Version`. The image is never run.
6. sha256 and SHA-1 (a `.zsync` header names the SHA-1: pick.py). All of it is cached in the state folder (files.json) and read again only when the file's size, mtime or
   inode changed.
"""
import hashlib
import json
import os
import stat
import struct
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from kram.sources.appimage.index import GITHUB_REPO, Origin

CACHE = "files.json"  # in the state folder
CACHE_VERSION = 2  # 2: sha1
MAX_DEPTH = 8
MIN_SIZE = 1 << 20  # with the box off: smaller files are not looked at
UNSQUASHFS = "unsquashfs"
UNSQUASHFS_TIMEOUT = 30
MAX_SECTIONS = 4096
MAX_UPDATE_INFO = 4096
MAX_DESKTOP = 64 << 10
CHUNK = 1 << 20

ELF_MAGIC = b"\x7fELF"
TYPE2 = b"AI\x02"
TYPE1 = b"AI\x01"
SQUASHFS_MAGIC = b"hsqs"
MACHINES = {0x3E: "x86_64", 0xB7: "aarch64", 0x03: "i686", 0x28: "armhf"}


@dataclass
class AppFile:
    path: str
    size: int
    mtime_ns: int
    inode: int
    sha256: str
    arch: str
    name: str            # the .desktop file's Name, "" when it has none
    version: str         # its X-AppImage-Version, "" when it has none
    update_info: str     # the .upd_info section, "" when it has none
    writable: bool = True
    sha1: str = ""

    @property
    def update_origin(self) -> Origin | None:
        """The GitHub origin `.upd_info` names ("gh-releases-zsync|owner|repo|latest|*.AppImage.zsync")."""
        parts = self.update_info.split("|")
        if len(parts) >= 3 and parts[0] == "gh-releases-zsync" and GITHUB_REPO.fullmatch(f"{parts[1]}/{parts[2]}"):
            return Origin("github", f"{parts[1]}/{parts[2]}")
        return None


@dataclass
class Scan:
    files: list[AppFile]
    type1: int = 0          # AppImages of type 1: not supported
    unreadable: int = 0     # candidates that could not be read


# ---------------------------------------------------------------- walking

def walk(folders: list[dict], names_only: bool = True,
         cancelled: Callable[[], bool] = lambda: False) -> Iterator[tuple[str, os.stat_result]]:
    """(path, its stat) of each candidate in `folders` ([{"path", "recursive"}], `~` expanded), each file once."""
    seen: set[tuple[int, int]] = set()
    for folder in folders:
        yield from _walk(Path(folder["path"]), bool(folder.get("recursive")), names_only, seen, 0, cancelled)


def _walk(folder: Path, recursive: bool, names_only: bool, seen: set, depth: int,
          cancelled: Callable[[], bool]) -> Iterator[tuple[str, os.stat_result]]:
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return
    for entry in entries:
        if cancelled():
            return
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            if recursive and depth + 1 < MAX_DEPTH and not entry.name.startswith("."):
                yield from _walk(Path(entry.path), recursive, names_only, seen, depth + 1, cancelled)
            continue
        if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) in seen:
            continue
        named = entry.name.lower().endswith(".appimage")
        if named or (not names_only and st.st_size > MIN_SIZE):
            seen.add((st.st_dev, st.st_ino))
            yield entry.path, st


# ---------------------------------------------------------------- the ELF header

@dataclass
class Elf:
    kind: bytes          # TYPE2, TYPE1 or b"" (an ELF file that is no AppImage)
    arch: str
    offset: int          # where the squashfs starts: right after the section headers
    update_info: str


def read_elf(path: str, size: int) -> Elf | None:
    """The ELF facts of `path`; None when it is not an ELF file or its header does not hold together."""
    try:
        with open(path, "rb") as f:
            ident = f.read(64)
            if len(ident) < 52 or ident[:4] != ELF_MAGIC or ident[4] not in (1, 2) or ident[5] not in (1, 2):
                return None
            bits64, end = ident[4] == 2, "<" if ident[5] == 1 else ">"
            if bits64:
                (machine,) = struct.unpack_from(end + "H", ident, 18)
                (shoff,) = struct.unpack_from(end + "Q", ident, 40)
                shentsize, shnum, shstrndx = struct.unpack_from(end + "HHH", ident, 58)
            else:
                (machine,) = struct.unpack_from(end + "H", ident, 18)
                (shoff,) = struct.unpack_from(end + "I", ident, 32)
                shentsize, shnum, shstrndx = struct.unpack_from(end + "HHH", ident, 46)
            kind = ident[8:11] if ident[8:11] in (TYPE2, TYPE1) else b""
            offset = shoff + shentsize * shnum
            if not kind or shnum > MAX_SECTIONS or shentsize < (64 if bits64 else 40) or offset > size:
                return Elf(kind if offset <= size else b"", MACHINES.get(machine, ""), offset, "")
            return Elf(kind, MACHINES.get(machine, ""), offset,
                       _update_info(f, end, bits64, shoff, shentsize, shnum, shstrndx, size))
    except OSError:
        return None


def _update_info(f, end: str, bits64: bool, shoff: int, shentsize: int, shnum: int, shstrndx: int,
                 size: int) -> str:
    """The `.upd_info` section's text, "" when there is none."""
    f.seek(shoff)
    table = f.read(shentsize * shnum)
    if len(table) < shentsize * shnum or shstrndx >= shnum:
        return ""
    form = end + ("IIQQQQ" if bits64 else "IIIIII")

    def section(i: int) -> tuple[int, int, int]:
        name, _type, _flags, _addr, offset, length = struct.unpack_from(form, table, i * shentsize)
        return name, offset, length
    _n, names_at, names_size = section(shstrndx)
    if names_at + names_size > size or names_size > 1 << 20:
        return ""
    f.seek(names_at)
    names = f.read(names_size)
    for i in range(shnum):
        name, offset, length = section(i)
        if names[name:name + 10] == b".upd_info\0" and 0 < length and offset + length <= size:
            f.seek(offset)
            return f.read(min(length, MAX_UPDATE_INFO)).split(b"\0", 1)[0].decode("utf-8", "replace").strip()
    return ""


# ---------------------------------------------------------------- the .desktop file inside

def read_desktop(path: str, offset: int, run: Callable = subprocess.run) -> tuple[str, str]:
    """(Name, X-AppImage-Version) of the image's top .desktop file; ("", "") when it has none or cannot be read."""
    try:
        listed = run([UNSQUASHFS, "-o", str(offset), "-lc", "-max-depth", "1", "-no-progress", path],
                     capture_output=True, timeout=UNSQUASHFS_TIMEOUT)
        tops = [line[len("squashfs-root/"):] for line in listed.stdout.decode("utf-8", "replace").splitlines()
                if line.startswith("squashfs-root/") and line.endswith(".desktop") and line.count("/") == 1]
        if listed.returncode != 0 or not tops:
            return "", ""
        shown = run([UNSQUASHFS, "-o", str(offset), "-cat", path, sorted(tops)[0]], capture_output=True,
                    timeout=UNSQUASHFS_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return "", ""
    if shown.returncode != 0:
        return "", ""
    return desktop_entry(shown.stdout[:MAX_DESKTOP].decode("utf-8", "replace"))


def desktop_entry(text: str) -> tuple[str, str]:
    """(Name, X-AppImage-Version) of the [Desktop Entry] group, not localised."""
    group, name, version = "", "", ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[Desktop Entry]" and "=" in line:
            k, v = (s.strip() for s in line.split("=", 1))
            if k == "Name" and not name:
                name = v
            elif k == "X-AppImage-Version" and not version:
                version = v
    return name, version


# ---------------------------------------------------------------- hashing and the cache

def digests(path: str, cancelled: Callable[[], bool] = lambda: False) -> tuple[str, str] | None:
    """(sha256, SHA-1) of the file, read once; None when it cannot be read or the scan was cancelled."""
    long, short = hashlib.sha256(), hashlib.sha1(usedforsecurity=False)
    try:
        with open(path, "rb") as f:
            while chunk := f.read(CHUNK):
                if cancelled():
                    return None
                long.update(chunk)
                short.update(chunk)
    except OSError:
        return None
    return long.hexdigest(), short.hexdigest()


def load_cache(state_dir: Path) -> dict[str, dict]:
    try:
        data = json.loads((state_dir / CACHE).read_text())
    except (OSError, ValueError):
        return {}
    files = data.get("files") if isinstance(data, dict) and data.get("version") == CACHE_VERSION else None
    return {k: v for k, v in files.items() if isinstance(v, dict)} if isinstance(files, dict) else {}


def save_cache(state_dir: Path, files: list[AppFile]) -> None:
    """The files of this scan, and only those: a file gone is forgotten."""
    entries = {f.path: {k: v for k, v in asdict(f).items() if k not in ("path", "writable")} for f in files}
    state_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".files-", suffix=".part")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"version": CACHE_VERSION, "files": entries}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, state_dir / CACHE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _cached(entry: dict | None, st: os.stat_result) -> bool:
    return (entry is not None and entry.get("size") == st.st_size and entry.get("mtime_ns") == st.st_mtime_ns
            and entry.get("inode") == st.st_ino and isinstance(entry.get("sha256"), str)
            and isinstance(entry.get("sha1"), str))


def writable(path: str) -> bool:
    """Whether the file can be replaced in place: the file and its folder writable (the rename is the folder's)."""
    return os.access(path, os.W_OK) and os.access(os.path.dirname(path) or ".", os.W_OK)


# ---------------------------------------------------------------- the scan

def scan(folders: list[dict], state_dir: Path, names_only: bool = True,
         cancelled: Callable[[], bool] = lambda: False, run: Callable = subprocess.run) -> Scan:
    """The AppImages of type 2 in `folders`, each read and hashed, or taken from the cache when it did not change."""
    cache = load_cache(state_dir)
    out = Scan([])
    for path, st in walk(folders, names_only, cancelled):
        entry = cache.get(path)
        if _cached(entry, st):
            fields = {k: entry.get(k, "") for k in ("sha256", "arch", "name", "version", "update_info", "sha1")}
            out.files.append(AppFile(path, st.st_size, st.st_mtime_ns, st.st_ino, **fields, writable=writable(path)))
            continue
        elf = read_elf(path, st.st_size)
        if elf is None:
            out.unreadable += path.lower().endswith(".appimage")  # a named file that is no ELF; others are not ours
            continue
        if elf.kind == TYPE1:
            out.type1 += 1
            continue
        if elf.kind != TYPE2:
            out.unreadable += path.lower().endswith(".appimage")
            continue
        hashed = digests(path, cancelled)
        if hashed is None:
            if cancelled():
                break
            out.unreadable += 1
            continue
        name, version = read_desktop(path, elf.offset, run)
        out.files.append(AppFile(path, st.st_size, st.st_mtime_ns, st.st_ino, hashed[0], elf.arch, name, version,
                                 elf.update_info, writable(path), hashed[1]))
    if not cancelled():
        save_cache(state_dir, out.files)
    return out
