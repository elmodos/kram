"""The header of a `.zsync` file: what a release without checksums still says about its AppImage.

Many projects publish `<image>.zsync` beside each AppImage (AppImageUpdate reads it). Its header, text lines up to
the first empty one, names the file's `SHA-1` and `Length`. GitHub gives a sha256 (`digest`) only for assets uploaded
since mid-2025; for an older release this header is how a file is recognised (docs/APPIMAGE_SOURCE.md, "Found while
building"). Only the start of the file is asked for: the rest is the block checksums, about 1 % of the image.
"""
import re

from kram.sources.appimage.providers import Fetch, ProviderError

MAX_HEADER = 4096
SUFFIX = ".zsync"
_SHA1 = re.compile(r"[0-9a-f]{40}")


def parse(data: bytes) -> tuple[str, int] | None:
    """(SHA-1, length) of the header in `data`; None when it is not a zsync header with both."""
    if not data.startswith(b"zsync:"):
        return None
    fields: dict[str, str] = {}
    for line in data.split(b"\n\n", 1)[0].decode("utf-8", "replace").splitlines():
        name, sep, value = line.partition(":")
        if sep:
            fields.setdefault(name.strip().lower(), value.strip())
    sha1, length = fields.get("sha-1", "").lower(), fields.get("length", "")
    if not _SHA1.fullmatch(sha1) or not length.isdigit():
        return None
    return sha1, int(length)


def header(url: str, get: Fetch) -> tuple[str, int] | None:
    """The header of the `.zsync` file at `url` (a release's download, without the token): None when it cannot be
    read or is not one."""
    try:
        status, _headers, body = get(url, {"Range": f"bytes=0-{MAX_HEADER - 1}", "User-Agent": "kram-source-appimage"})
    except ProviderError:
        return None
    return parse(body[:MAX_HEADER]) if status in (200, 206) else None
