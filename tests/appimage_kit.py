"""Small AppImage files for the AppImage source's tests (docs/APPIMAGE_SOURCE.md step A5): an ELF header made by
hand, with `AI\\x02` at offset 8 and a `.upd_info` section, then a squashfs made by `mksquashfs` (when it is there:
squashfs-tools, installed for the run by scripts/tui_check.sh and scripts/ci_tests.sh). Nothing here is executable."""
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

MKSQUASHFS = shutil.which("mksquashfs")
needs_squashfs = pytest.mark.skipif(MKSQUASHFS is None or shutil.which("unsquashfs") is None,
                                    reason="squashfs-tools is not installed")


def elf(machine: int = 0x3E, kind: bytes = b"AI\x02", update_info: str = "", bits: int = 64,
        big_endian: bool = False) -> bytes:
    """An ELF header with three sections (none, .upd_info, .shstrtab) and their headers at the end: what follows it
    is the squashfs."""
    end = ">" if big_endian else "<"
    names = b"\0.upd_info\0.shstrtab\0"
    info = update_info.encode().ljust(1024, b"\0")
    header_size, shentsize = (64, 64) if bits == 64 else (52, 40)
    info_at = header_size
    names_at = info_at + len(info)
    shoff = names_at + len(names)
    ident = b"\x7fELF" + bytes([2 if bits == 64 else 1, 2 if big_endian else 1, 1, 0]) + kind.ljust(8, b"\0")
    if bits == 64:
        header = ident + struct.pack(end + "HHIQQQIHHHHHH", 2, machine, 1, 0, 0, shoff, 0, 64, 56, 0, shentsize, 3, 2)
        form = end + "IIQQQQIIQQ"
    else:
        header = ident + struct.pack(end + "HHIIIIIHHHHHH", 2, machine, 1, 0, 0, shoff, 0, 52, 32, 0, shentsize, 3, 2)
        form = end + "IIIIIIIIII"
    sections = [struct.pack(form, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
                struct.pack(form, 1, 7, 0, 0, info_at, len(info), 0, 0, 1, 0),        # .upd_info: a note
                struct.pack(form, 11, 3, 0, 0, names_at, len(names), 0, 0, 1, 0)]     # .shstrtab
    return header + info + names + b"".join(sections)


def squashfs(tmp: Path, desktop: str | None, link: bool = True) -> bytes:
    """A squashfs with AppRun and, when `desktop` is given, a .desktop file at the top (a link to
    usr/share/applications/, as most images have it, when `link`)."""
    root = tmp / "squashfs-src"
    shutil.rmtree(root, ignore_errors=True)
    (root / "usr/share/applications").mkdir(parents=True)
    (root / "AppRun").write_text("#!/bin/sh\n")
    if desktop is not None:
        if link:
            (root / "usr/share/applications/demo.desktop").write_text(desktop)
            (root / "demo.desktop").symlink_to("usr/share/applications/demo.desktop")
        else:
            (root / "demo.desktop").write_text(desktop)
    image = tmp / "squashfs.img"
    image.unlink(missing_ok=True)
    subprocess.run([MKSQUASHFS, str(root), str(image), "-quiet", "-noappend", "-all-root", "-no-progress"],
                   check=True, capture_output=True)
    return image.read_bytes()


def appimage(path: Path, name: str = "Demo App", version: str = "1.2.3", update_info: str = "",
             machine: int = 0x3E, squash: bytes | None = None) -> Path:
    """An AppImage of type 2 at `path`: the ELF header, then `squash` (made with a .desktop when None)."""
    if squash is None:
        desktop = f"[Desktop Entry]\nName={name}\nName[uk]=Демо\nX-AppImage-Version={version}\nExec=demo\n"
        squash = squashfs(path.parent, desktop)
    path.write_bytes(elf(machine, update_info=update_info) + squash)
    path.chmod(0o755)
    return path
