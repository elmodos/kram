"""The last check of every source, kept by Kram (UPDATE_SOURCES.md S5): `~/.local/state/kram/sources/<id>.json`,
beside the source's own folder `<id>/`, which is the source's.

Written by the background checker and by the window's Reload; read by the window at start (the counts before a check
has run) and summed up for the tray state (`summary`).
"""
import json
import os
import threading
import time
from pathlib import Path

from . import validate
from .client import Outcome, state_root
from .manifest import Manifest

SEVERITIES = ("low", "medium", "high")


def path(source_id: str) -> Path:
    return state_root() / f"{source_id}.json"


def read(source_id: str) -> dict:
    try:
        data = json.loads(path(source_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record(manifest: Manifest, out: Outcome, trigger: str) -> dict:
    """The outcome of a `check`, kept. A failed check keeps the items of the last good one beside its error: the
    tray shows the error as a line, the count stays (S6)."""
    previous = read(manifest.id)
    entry: dict = {"ran_at": int(time.time()), "trigger": trigger}
    if out.ok:
        items = [i for i in out.data.get("items", []) if isinstance(i, dict) and not validate.check_item(
            manifest, i, {str(j.get("id")) for j in out.data["items"] if isinstance(j, dict)})]
        warnings = out.data.get("warnings", [])
        entry.update(items=items, checked_at=out.data.get("checked_at", ""), cached=out.data.get("cached") is True,
                     warnings=[w for w in warnings if isinstance(w, str)] if isinstance(warnings, list) else [],
                     error="", error_code="", error_setting="", error_url="")
    else:
        entry.update(items=previous.get("items", []), checked_at=previous.get("checked_at", ""),
                     cached=previous.get("cached", False), warnings=previous.get("warnings", []),
                     error=out.message, error_code=out.code, **_error_actions(manifest, out))
    _write(path(manifest.id), entry)
    return entry


def _error_actions(manifest: Manifest, out: Outcome) -> dict:
    """What an error offers (protocol 1.1, SOURCES_PROTOCOL.md §6): the setting to fix, if the manifest has it, and
    an https page."""
    data = out.data if out.kind == "error" else {}
    setting = data.get("setting")
    url = data.get("url")
    return {"error_setting": setting if any(s.id == setting for s in manifest.settings) else "",
            "error_url": url if validate.https(url) else ""}


def summary(entry: dict) -> dict:
    """What the tray needs of a source's last check: the count, the highest severity, when, and the error."""
    items = entry.get("items", [])
    severity = max((i.get("severity", "low") for i in items), key=_rank, default="low")
    return {"count": len(items), "severity": severity, "checked_at": entry.get("checked_at", ""),
            "error": entry.get("error", "")}


def _rank(severity: str) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else 0


def _write(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # the thread too: two checks of a source may end together in one process, and the first would move the other's file
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
