"""Checks a source's answers against the protocol (SOURCES_PROTOCOL.md §6). Each function returns the problems, empty
when the answer is right. Kram uses them to drop what it cannot show, the conformance test to report it."""
import re
from datetime import date, datetime
from urllib.parse import urlsplit

from .manifest import Manifest

SEVERITIES = ("high", "medium", "low")
STAGES = ("download", "install", "verify", "other")
ROW_STATES = ("running", "done", "failed", "warning", "skipped")  # of a "row" event (protocol 1.2)
SAFETIES = ("safe", "review", "info")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def iso_date(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        (date.fromisoformat if _DATE.fullmatch(value) else datetime.fromisoformat)(value)
    except ValueError:
        return False
    return True


def https(value: object) -> bool:
    """An https address: the only kind a source may hand Kram to open (protocol 1.1)."""
    if not isinstance(value, str):
        return False
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.netloc)


def field_value(kind: str, value: object, values: dict[str, str]) -> bool:
    return {"text": lambda v: isinstance(v, str),
            "version": lambda v: isinstance(v, str),
            "bytes": lambda v: type(v) is int and v >= 0,
            "date": iso_date,
            "enum": lambda v: v in values,
            "bool": lambda v: type(v) is bool}[kind](value)


def check_result(manifest: Manifest, data: dict) -> list[str]:
    problems = []
    if not iso_date(data.get("checked_at")):
        problems.append("checked_at is not an ISO 8601 date-time")
    if "cached" in data and type(data["cached"]) is not bool:
        problems.append("cached is not true or false")
    warnings = data.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
        problems.append("warnings is not a list of strings")
    items = data.get("items")
    if not isinstance(items, list):
        return problems + ["items is not a list"]
    ids = [i.get("id") for i in items if isinstance(i, dict)]
    if len(ids) != len(set(map(str, ids))):
        problems.append("an item id is used twice")
    for n, item in enumerate(items):
        problems += [f"item {n}: {p}" for p in check_item(manifest, item, set(map(str, ids)))]
    return problems


def check_item(manifest: Manifest, item: object, ids: set[str]) -> list[str]:
    if not isinstance(item, dict):
        return ["not an object"]
    problems = []
    for key in ("id", "name"):
        if not isinstance(item.get(key), str) or not item.get(key):
            problems.append(f"{key} is not a non-empty string")
    for key in ("installed", "available", "icon", "note"):
        if key in item and not isinstance(item[key], str):
            problems.append(f"{key} is not a string")
    if "url" in item and not https(item["url"]):
        problems.append(f"url {item['url']!r} is not an https address")
    if "available" not in item:
        problems.append("available is missing")
    if item.get("severity", "low") not in SEVERITIES:
        problems.append(f"severity {item.get('severity')!r} is not one of {', '.join(SEVERITIES)}")
    fields = item.get("fields", {})
    if not isinstance(fields, dict):
        problems.append("fields is not an object")
        fields = {}
    columns = {c.id: c for c in manifest.columns}
    for key, value in fields.items():
        column = columns.get(key)
        if column is None:
            problems.append(f"field {key!r} is not a column of the manifest")
        elif not field_value(column.type, value, column.values):
            problems.append(f"field {key!r} = {value!r} is not of type {column.type}")
    for key in ("requires", "shadows"):
        value = item.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            problems.append(f"{key} is not a list of strings")
    if missing := [r for r in item.get("requires", []) if isinstance(r, str) and r not in ids]:
        problems.append(f"requires ids that are not in the list: {', '.join(missing)}")
    return problems


def scan_result(data: dict) -> list[str]:
    items = data.get("items")
    if not isinstance(items, list):
        return ["items is not a list"]
    problems = []
    for n, item in enumerate(items):
        if not isinstance(item, dict):
            problems.append(f"item {n}: not an object")
            continue
        for key in ("id", "title"):
            if not isinstance(item.get(key), str) or not item.get(key):
                problems.append(f"item {n}: {key} is not a non-empty string")
        if "detail" in item and not isinstance(item["detail"], str):
            problems.append(f"item {n}: detail is not a string")
        if "size" in item and not (type(item["size"]) is int and item["size"] >= 0):
            problems.append(f"item {n}: size is not a number of bytes")
        if item.get("safety") not in SAFETIES:
            problems.append(f"item {n}: safety {item.get('safety')!r} is not one of {', '.join(SAFETIES)}")
    return problems


def event(obj: dict) -> list[str]:
    kind = obj.get("type")
    if kind == "progress":
        problems = [] if isinstance(obj.get("id"), str) else ["progress: id is not a string"]
        if obj.get("stage") not in STAGES:
            problems.append(f"progress: stage {obj.get('stage')!r} is not one of {', '.join(STAGES)}")
        for key in ("done", "total"):
            if key in obj and not (type(obj[key]) is int and obj[key] >= 0):
                problems.append(f"progress: {key} is not a number of bytes")
        return problems
    if kind == "item":
        problems = [] if isinstance(obj.get("id"), str) else ["item: id is not a string"]
        if type(obj.get("ok")) is not bool:
            problems.append("item: ok is not true or false")
        return problems
    if kind == "row":
        problems = [f"row: {key} is not a non-empty string" for key in ("id", "text")
                    if not isinstance(obj.get(key), str) or not obj[key]]
        if obj.get("state") not in ROW_STATES:
            problems.append(f"row: state {obj.get('state')!r} is not one of {', '.join(ROW_STATES)}")
        for key in ("done", "total"):
            if key in obj and not (type(obj[key]) is int and obj[key] >= 0):
                problems.append(f"row: {key} is not a number of bytes")
        return problems
    if kind == "log":
        return [] if isinstance(obj.get("text"), str) else ["log: text is not a string"]
    return []


def apply_result(data: dict) -> list[str]:
    return [f"{key} is not a count" for key in ("ok", "failed") if not (type(data.get(key)) is int and data[key] >= 0)]
