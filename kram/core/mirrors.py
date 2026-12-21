"""Mirrors of a repository, and how fast they are. No Qt, no libdnf5: what a repository's mirrors are, and how one is
asked for its metadata, is the backend's (kram.backends.dnf.mirrors).

Fedora's own repositories and RPM Fusion do not name a server: they name a *metalink*, a small XML file that lists
the mirrors (~20 of them, nearest first by the service's idea of "near"). libdnf5 takes that list and downloads from
the first mirrors that answer. When the first ones are slow, nothing says so: that is what "Mirrors…" is for. Kram
fetches the same list, measures every mirror and lets the user pin one: the helper writes its address as the
repository's `baseurl` and empties the `metalink` (kram_helper.set_mirrors).

A speed test has two parts, because a mirror that answers quickly may still be slow to download from:
  1. the latency of every mirror at once: how long `repodata/repomd.xml` takes to come, and its revision, which says
     whether the mirror is up to date;
  2. the throughput of the quickest few, one at a time (side by side they would measure each other): the first
     SAMPLE_BYTES of the repository's largest metadata file, which is what a refresh downloads.
"""
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum

from .net import NetError, open_url

LATENCY_WORKERS = 8
SPEED_CANDIDATES = 8          # mirrors that get the throughput test: the quickest to answer
SAMPLE_BYTES = 2 << 20
SPEED_TIMEOUT_S = 6           # to fetch the sample; a mirror slower than SAMPLE_BYTES / this is just "slow"
CHUNK = 64 << 10


class SourceKind(Enum):
    METALINK = "metalink"
    MIRRORLIST = "mirrorlist"


@dataclass(frozen=True)
class Mirror:
    url: str            # the repository's base address, with the closing "/"
    protocol: str       # "https" or "http"
    country: str = ""   # ISO code, when the list says
    preference: int = 0  # the list's own order of preference, higher first; 0 when it has none


@dataclass(frozen=True)
class Probe:
    """What the test learned about a mirror; every field but `error` is None until it is known."""
    latency_s: float | None = None
    speed_bps: float | None = None
    revision: int | None = None   # of the repository's metadata: the newest of the mirrors is the current one
    sample: str = ""              # the file the throughput was measured on, relative to the mirror
    error: str = ""


@dataclass(frozen=True)
class MirrorSource:
    """Where a repository gets its mirrors from."""
    kind: SourceKind
    url: str       # the metalink or mirrorlist, variables replaced
    pinned: str    # the base address the repository is pinned to; "" while libdnf5 chooses


# ------------------------------------------------------------------------------------------------- the speed test

def probe_speed(mirror: Mirror, sample: str, timeout_s: float = SPEED_TIMEOUT_S) -> float | None:
    """Bytes per second on the first SAMPLE_BYTES of `sample`, or None if nothing came."""
    try:
        with open_url(mirror.url + sample, timeout_s, {"Range": f"bytes=0-{SAMPLE_BYTES - 1}"}) as answer:
            start, got = time.monotonic(), 0
            while got < SAMPLE_BYTES and time.monotonic() - start < timeout_s:
                chunk = answer.read(min(CHUNK, SAMPLE_BYTES - got))
                if not chunk:
                    break
                got += len(chunk)
            elapsed = time.monotonic() - start
    except (NetError, OSError):
        return None
    return got / elapsed if got and elapsed > 0 else None


class SpeedTest:
    """Measures `mirrors` on threads of its own and reports on the main thread (`post`): `on_probe(mirror, probe)`
    after each step, `on_done()` at the end. After `cancel` nothing more is reported. The threads are daemons: a test
    that is running never keeps Kram from quitting."""

    def __init__(self, mirrors: list[Mirror], post: Callable[[Callable[[], None]], None],
                 on_probe: Callable[[Mirror, Probe], None], on_done: Callable[[], None], *,
                 latency: Callable[[Mirror], Probe],
                 speed: Callable[[Mirror, str], float | None] = probe_speed):
        self._mirrors, self._post = mirrors, post
        self._on_probe, self._on_done = on_probe, on_done
        self._latency, self._speed = latency, speed
        self._cancelled = threading.Event()
        self.probes: dict[str, Probe] = {}

    def start(self) -> None:
        threading.Thread(target=self._run, name="kram-mirror-test", daemon=True).start()

    def cancel(self) -> None:
        self._cancelled.set()

    def _report(self, mirror: Mirror, probe: Probe) -> None:
        def deliver() -> None:
            if not self._cancelled.is_set():
                self.probes[mirror.url] = probe
                self._on_probe(mirror, probe)
        if not self._cancelled.is_set():
            self._post(deliver)

    def _run(self) -> None:
        todo: queue.Queue[Mirror] = queue.Queue()
        for mirror in self._mirrors:
            todo.put(mirror)
        results: dict[str, Probe] = {}
        lock = threading.Lock()

        def worker() -> None:
            while not self._cancelled.is_set():
                try:
                    mirror = todo.get_nowait()
                except queue.Empty:
                    return
                probe = self._latency(mirror)
                with lock:
                    results[mirror.url] = probe
                self._report(mirror, probe)

        workers = [threading.Thread(target=worker, name="kram-mirror-latency", daemon=True)
                   for _ in range(min(LATENCY_WORKERS, len(self._mirrors)))]
        for t in workers:
            t.start()
        for t in workers:
            t.join()
        quickest = sorted((m for m in self._mirrors if results.get(m.url, Probe()).latency_s is not None),
                          key=lambda m: results[m.url].latency_s)[:SPEED_CANDIDATES]
        for mirror in quickest:
            if self._cancelled.is_set():
                return
            probe = results[mirror.url]
            speed = self._speed(mirror, probe.sample) if probe.sample else None
            self._report(mirror, replace(probe, speed_bps=speed))
        if not self._cancelled.is_set():
            self._post(lambda: None if self._cancelled.is_set() else self._on_done())
