"""One update check, then exit (kram-update-check.service, started by its timer and path units).

Cheap when nothing changed: it compares the modification times of the cached repository metadata, the rpm
database and the repository configuration with the previous run, and only then loads libdnf5 to count. It never
touches the network: Fedora's dnf-makecache.timer (or Kram's Reload) refreshes the system cache, this only reads it.
Then it starts the tray service when there are upgrades, of the system or of a source counted in the tray, and
stops it when there are none.

After the system's packages, the update sources that are on and checked in the background run their own check
(kram.sources.background); the tray state gains `sources`: {id: {count, severity, checked_at, error}} for those
counted in the tray, so that the tray reads JSON only. Their watched files go to kram-update-check.path.
"""
import glob
import os
import subprocess
import sys
import time

from .. import __version__
from . import TRAY_UNIT, read_state, total, write_state
from .control import sync_watches

SYSTEM_CACHEDIR = "/var/cache/libdnf5"  # libdnf5's system_cachedir; read from its config only when counting
WATCHED = [
    f"{SYSTEM_CACHEDIR}/*/repodata/repomd.xml",  # a repository refreshed (dnf-makecache.timer, Kram's Reload)
    "/var/lib/rpm/rpmdb.sqlite",                 # a transaction ran
    "/etc/yum.repos.d/*.repo",                   # a repository enabled, disabled, added or removed
    "/etc/dnf/repos.override.d/*.repo",          # Kram's own enable and disable (dnf5 config-manager)
    "/usr/share/dnf5/repos.d/*.repo",            # the distribution's repositories
    "/etc/distro.repos.d/*.repo",                # the distribution's repositories, as some releases ship them
    "/etc/dnf/libdnf5.conf.d/*",                 # drop-in configuration
    "/etc/dnf/dnf.conf",                         # excludes
    "/etc/dnf/versionlock.toml",
]


def fingerprint() -> list[list]:
    entries = []
    for pattern in WATCHED:
        for path in sorted(glob.glob(pattern)):
            try:
                entries.append([path, os.stat(path).st_mtime_ns])
            except OSError:
                pass
    return entries


def count() -> dict:
    from ..core.updates import open_system_base, summarize  # libdnf5: only when something changed

    t0 = time.monotonic()
    summary = summarize(open_system_base())
    return {"count": summary.count, "severity": summary.severity, "security": summary.security,
            "metadata_age": summary.metadata_age, "checked_at": int(time.time()),
            "seconds": round(time.monotonic() - t0, 2)}


def systemctl(verb: str) -> None:
    subprocess.run(["systemctl", "--user", "--no-block", verb, TRAY_UNIT], check=False)


def check_sources(previous: dict) -> dict:
    """The sources' part of the state; a source that breaks never stops the count of the system's packages."""
    from ..sources import background
    result = background.run(previous.get("sources_watch", {}))
    for source_id, trigger, kind in result.ran:
        print(f"source {source_id}: {trigger} check, {kind}")
    sync_watches(result.watched)
    return {"sources": result.tray, "sources_watch": result.watch}


def main() -> int:
    force = "--force" in sys.argv
    previous = read_state()
    current = fingerprint()
    # another Kram version may count differently (0.7.3: only the upgrades that can be installed): count again
    same = previous.get("fingerprint") == current and previous.get("version") == __version__
    if not force and same and "count" in previous:
        result = dict(previous)
        print(f"unchanged: {result['count']} upgrades")
    else:
        try:
            counted = count()
        except Exception as e:
            from ..core.updates import is_lock_error
            if not is_lock_error(e):
                raise
            # another package manager kept the rpm database locked longer than count() waits; its transaction
            # changes the rpm database, which starts this check again, so keep the previous state for now
            print(f"skipped: {e}")
            return 0
        result = {**previous, **counted, "fingerprint": current, "version": __version__}
        print(f"counted: {result['count']} upgrades ({result['severity']}) in {result['seconds']} s")
    try:
        result.update(check_sources(previous))
    except Exception as e:  # the count of the system's packages is written whatever a source does
        print(f"sources: {type(e).__name__}: {e}")
    if result != previous:
        write_state(result)
    systemctl("start" if total(result) else "stop")  # updates of a source alone show the icon too (S6)
    return 0


if __name__ == "__main__":
    sys.exit(main())
