"""Tray update checker: a short-lived check (check.py) and a tray icon that runs only while upgrades exist (tray.py).

Both run as systemd user services (data/systemd/); neither imports Qt. The check writes its result to STATE_FILE,
the tray watches that file.
"""
import json
import os
from pathlib import Path

from ..core.settings import store

TRAY_UNIT = "kram-tray.service"
STALE_DAYS_DEFAULT = 7
STALE_DAYS_KEY = "update_checker/stale_days"
SEVERITIES = ("low", "medium", "high")  # the backend's (kram.backends.base) and the sources' severities, lowest first


def state_file() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return cache / "kram" / "update-check.json"


def read_state() -> dict:
    try:
        return json.loads(state_file().read_text())
    except (OSError, ValueError):
        return {}


def write_state(state: dict) -> None:
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)  # atomic: the tray never reads half a file


def stale_days() -> int:
    """Kram's setting, from ~/.config/kram/kram.conf."""
    return max(1, store.get(STALE_DAYS_KEY, STALE_DAYS_DEFAULT))


def sources(state: dict) -> list[dict]:
    """The update sources counted in the tray (UPDATE_SOURCES.md S5, S6): the checker wrote only those whose
    `tray` and `background` are on, each {name, count, severity, checked_at, error}; sorted by name."""
    entries = state.get("sources")
    if not isinstance(entries, dict):
        return []
    out = [e for e in entries.values() if isinstance(e, dict) and isinstance(e.get("count", 0), int)]
    return sorted(out, key=lambda e: str(e.get("name", "")).casefold())


def total(state: dict) -> int:
    """The tray's count: the system's upgrades and every counted source's (D4, D22)."""
    return (state.get("count") or 0) + sum(e.get("count", 0) for e in sources(state))


def severity(state: dict) -> str:
    """The highest severity of what is counted (D4): a part without updates does not colour the icon, nor does a
    source's error."""
    levels = [state.get("severity")] if state.get("count") else []
    levels += [e.get("severity") for e in sources(state) if e.get("count")]
    ranks = [SEVERITIES.index(s) for s in levels if s in SEVERITIES]
    return SEVERITIES[max(ranks, default=0)]
