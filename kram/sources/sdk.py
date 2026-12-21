"""Helpers for an update source written in Python (SOURCES_PROTOCOL.md). Standard library only, and nothing else from
Kram, so that a source stays a program of its own.

Import it first, before anything slow (`import gi`): the import installs the SIGTERM handler, so that Cancel is never
a crash (UPDATE_SOURCES.md §6, S0.2).

    from kram.sources import sdk          # first
    import gi                             # then the rest
    req = sdk.read_request()
    sdk.on_cancel(cancellable.cancel)
    ...
    sdk.result(items=[...])
"""
import json
import signal
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

PROTOCOL = 1

_cancelled = False
_callbacks: list[Callable[[], None]] = []


def _on_term(signum, frame) -> None:
    global _cancelled
    _cancelled = True
    for callback in list(_callbacks):
        callback()


signal.signal(signal.SIGTERM, _on_term)


def cancelled() -> bool:
    """Kram asked the source to stop (Cancel): finish what keeps the system consistent and answer."""
    return _cancelled


def on_cancel(callback: Callable[[], None]) -> None:
    """`callback` runs when Kram asks to stop (e.g. a Gio.Cancellable's cancel). Runs at once if it already did."""
    _callbacks.append(callback)
    if _cancelled:
        callback()


def read_request() -> dict:
    """The request on stdin. A protocol this SDK does not speak is answered with the `protocol` error at once."""
    try:
        req = json.loads(sys.stdin.readline())
    except ValueError:
        error("internal", "the request is not JSON")
    if not isinstance(req, dict):
        error("internal", "the request is not a JSON object")
    if req.get("protocol") != PROTOCOL:
        error("protocol", f"this source speaks protocol {PROTOCOL}, not {req.get('protocol')!r}")
    return req


def settings(req: dict, defaults: dict) -> dict:
    """The source's settings: the file Kram writes, over the manifest's `defaults` for what is missing or broken.

    A `folders` setting (its default a list) is read as a list of `{"path": str, "recursive": bool}` with `~` expanded
    to the home folder; an entry that is not such a table is dropped. A `secret` is never in the file: see `secrets`."""
    values = {key: folders(default) if isinstance(default, list) else default for key, default in defaults.items()}
    try:
        data = tomllib.loads(Path(req["settings_file"]).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return values
    for key, default in defaults.items():
        if key in data and type(data[key]) is type(default):
            values[key] = folders(data[key]) if isinstance(default, list) else data[key]
    for key in ("enabled", "tray", "background"):
        if isinstance(data.get(key), bool):
            values[key] = data[key]
    return values


def folders(value: list) -> list[dict]:
    """A `folders` value with `~` expanded, each path once: [{"path": "/home/u/Applications", "recursive": False}]."""
    found: dict[str, bool] = {}
    for entry in value:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not entry["path"]:
            continue
        recursive = entry.get("recursive", False)
        found.setdefault(str(Path(entry["path"]).expanduser()), recursive if type(recursive) is bool else False)
    return [{"path": path, "recursive": recursive} for path, recursive in found.items()]


def secrets(req: dict) -> dict[str, str]:
    """The values of the source's `secret` settings that the user has given (protocol 1.1), by setting id. Never write
    one to stdout, stderr or `state_dir`: not in a log line, an error message or a cache."""
    given = req.get("secrets")
    if not isinstance(given, dict):
        return {}
    return {key: value for key, value in given.items() if isinstance(key, str) and isinstance(value, str) and value}


def state_dir(req: dict) -> Path:
    return Path(req["state_dir"])


def emit(obj: dict) -> None:
    """One protocol line on stdout. Nothing else may be written there: use `log` or stderr for the rest."""
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(text: str) -> None:
    emit({"type": "log", "text": text})


def row(ident: str, text: str, state: str = "running", done: int | None = None, total: int | None = None) -> None:
    """A line of Kram's progress log that changes (protocol 1.2): sent again with the same `ident`, it takes the place
    of what it said. For work that is no item of the list (a runtime an update pulls, a step that takes long); the
    items have rows of their own, from `progress` and `item`. `state`: running, done, failed, warning or skipped;
    `done` and `total` in bytes."""
    event: dict = {"type": "row", "id": ident, "text": text, "state": state}
    if done is not None:
        event["done"] = done
    if total is not None:
        event["total"] = total
    emit(event)


def progress(ident: str, stage: str, done: int | None = None, total: int | None = None) -> None:
    event: dict = {"type": "progress", "id": ident, "stage": stage}
    if done is not None:
        event["done"] = done
    if total is not None:
        event["total"] = total
    emit(event)


def item(ident: str, ok: bool, message: str = "") -> None:
    event: dict = {"type": "item", "id": ident, "ok": ok}
    if message:
        event["message"] = message
    emit(event)


def result(**fields) -> None:
    """The final answer; ends the program with status 0."""
    emit({"type": "result", **fields})
    sys.exit(0)


def error(code: str, message: str = "", setting: str = "", url: str = "") -> None:
    """The final answer when the command failed; ends the program with status 1. `setting` (protocol 1.1) names the
    setting to fix (Kram offers Settings… at it; always give it with `auth`), `url` an https page that explains or
    fixes it."""
    event = {"type": "error", "code": code, "message": message}
    if setting:
        event["setting"] = setting
    if url:
        event["url"] = url
    emit(event)
    sys.exit(1)
