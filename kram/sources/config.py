"""A source's settings file, `~/.config/kram/sources/<id>.toml` (SOURCES_PROTOCOL.md §4): written by Kram's settings
window, read by the source on every run and by Kram for the common settings.

Flat TOML: the manifest's setting ids and the common `enabled`, `tray` and `background`, each a bool, an integer or a
string. A key Kram does not know is kept as it is; a file that does not parse is read as empty and replaced by the
next write (the source falls back to its defaults meanwhile, as it would without the file).
"""
import json
import os
import tempfile
import tomllib
from pathlib import Path

from ..core import settings
from .manifest import Manifest

ENABLED, TRAY, BACKGROUND = "enabled", "tray", "background"


def config_dir() -> Path:
    """`~/.config/kram/sources`, next to kram.conf."""
    return settings.default_path().parent / "sources"


def path(source_id: str) -> Path:
    return config_dir() / f"{source_id}.toml"


def read(source_id: str) -> dict[str, object]:
    try:
        data = tomllib.loads(path(source_id).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    return {k: v for k, v in data.items() if type(v) in (bool, int, str)}


def write(source_id: str, values: dict[str, object]) -> None:
    """The whole file, atomically: a source that starts meanwhile reads the old file or the new one."""
    target = path(source_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(f"{key} = {_toml(value)}\n" for key, value in sorted(values.items()))
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_value(source_id: str, key: str, value: object) -> None:
    values = read(source_id)
    if values.get(key, object()) == value and type(values[key]) is type(value):
        return
    write(source_id, {**values, key: value})


def remove(source_id: str, key: str) -> None:
    values = read(source_id)
    if key in values:
        del values[key]
        write(source_id, values)


def enabled(manifest: Manifest) -> bool:
    """Off until the user turns it on (D20)."""
    return read(manifest.id).get(ENABLED) is True


def common(manifest: Manifest) -> dict[str, bool]:
    """The common settings with their defaults: off; counted in the tray; checked in the background as the manifest
    says (D22)."""
    values = read(manifest.id)
    defaults = {ENABLED: False, TRAY: True, BACKGROUND: manifest.background_check}
    return {key: values[key] if type(values.get(key)) is bool else default for key, default in defaults.items()}


def _toml(value: object) -> str:
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)  # a JSON string is a TOML basic string
    raise TypeError(f"a source setting is a bool, an integer or a string, not {type(value).__name__}")
