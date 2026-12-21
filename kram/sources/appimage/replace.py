"""Replacing an AppImage in place (docs/APPIMAGE_SOURCE.md decision A6, §3 `apply`).

The new file is downloaded beside the old one as `.<name>.kram-part` (the same file system, so that the rename is
atomic), hashed while it comes, given the old file's mode and renamed over the old path once its sha256 is the one
GitHub published. Until that rename the old file is untouched; a failure or a cancel removes the part file. A
running app keeps the old file open until it is restarted.
"""
import hashlib
import os
import shutil
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager

PART_SUFFIX = ".kram-part"
CHUNK = 1 << 20
TIMEOUT = 30
PROGRESS_EVERY = 0.25  # seconds between progress events
SPARE = 16 << 20       # free space kept beyond the download
OPEN = urllib.request.urlopen  # the tests serve the downloads themselves


class ReplaceError(Exception):
    """Why a file was not replaced. `reason`: `space`, `download`, `size`, `digest`, `cancelled`."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(detail or reason)
        self.reason, self.detail = reason, detail


def part_path(path: str) -> str:
    folder, name = os.path.split(path)
    return os.path.join(folder, f".{name}{PART_SUFFIX}")


def enough_space(path: str, size: int) -> bool:
    try:
        return shutil.disk_usage(os.path.dirname(path) or ".").free >= size + SPARE
    except OSError:
        return True  # cannot tell: the download says it if not


class _Open:
    """The response being read, and the way to end a read that waits on the network."""

    def __init__(self) -> None:
        self.response = None
        self._waiting = False

    @contextmanager
    def waiting(self) -> Iterator[None]:
        """Around what may wait on the network: only there a cancel interrupts."""
        self._waiting = True
        try:
            yield
        finally:
            self._waiting = False

    def cancel(self) -> None:
        """From the handler of SIGTERM (sdk.on_cancel), which runs in the middle of the read, in the same thread: the
        response cannot be closed there (a reentrant call), so the read is left with an exception. Elsewhere the
        download looks at `cancelled` itself."""
        if self._waiting:
            self._waiting = False
            raise ReplaceError("cancelled")

    def close(self) -> None:
        response, self.response = self.response, None
        if response is not None:
            try:
                response.close()
            except OSError:
                pass


current = _Open()


def download(url: str, part: str, size: int, sha256: str, progress: Callable[[int], None],
             cancelled: Callable[[], bool], open_url: Callable | None = None) -> None:
    """Download `url` into `part` and check it against `size` and `sha256`; ReplaceError otherwise, the part file
    removed."""
    digest = hashlib.sha256()
    done, shown = 0, 0.0
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            try:
                with current.waiting():
                    current.response = (open_url or OPEN)(urllib.request.Request(url, headers={
                        "User-Agent": "kram-source-appimage"}), timeout=TIMEOUT)
                response = current.response
                final = response.geturl() if hasattr(response, "geturl") else url
                if not final.startswith("https://"):
                    raise ReplaceError("download", "not an https address")
                while True:
                    if cancelled():
                        raise ReplaceError("cancelled")
                    with current.waiting():
                        chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    done += len(chunk)
                    if size and done > size:
                        raise ReplaceError("size", f"more than {size} bytes")
                    digest.update(chunk)
                    out.write(chunk)
                    if time.monotonic() - shown >= PROGRESS_EVERY:
                        shown = time.monotonic()
                        progress(done)
            except ReplaceError:
                raise
            except (OSError, ValueError) as e:  # urllib's errors, timeouts
                raise ReplaceError("cancelled" if cancelled() else "download",
                                   str(getattr(e, "reason", None) or e)) from e
            finally:
                current.close()
        progress(done)
        if size and done != size:
            raise ReplaceError("size", f"{done} of {size} bytes")
        if digest.hexdigest() != sha256:
            raise ReplaceError("digest")
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise


def replace(path: str, part: str, mode: int) -> None:
    """The part file in place of `path`, with `mode`: one rename, atomic."""
    try:
        os.chmod(part, mode)
        os.replace(part, path)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
