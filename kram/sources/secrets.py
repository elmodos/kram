"""The values of the sources' `secret` settings (SOURCES_PROTOCOL.md §4, protocol 1.1): a token or a password, never in
the source's settings file.

Kept in the desktop's Secret Service through libsecret (KWallet and GNOME Keyring both provide it), labelled
"Kram: <source name> – <setting title>", with the attributes application = "kram", source = <id>, setting = <setting
id>. Where no Secret Service answers (a terminal over ssh), the front end asks first, then the value goes to
`~/.config/kram/secrets.toml`, mode 600; `where` tells which, for the line beside the field. `forget` removes it from
both. Kram reads a value only to put it in a source's request (`for_request`), on stdin.

`keyring` is the Secret Service; the tests replace it with one in memory, so that they never touch the user's.
"""
import json
import os
import tempfile
import tomllib
from pathlib import Path

from ..core import settings
from .manifest import Manifest, Setting

KEYRING, FILE = "keyring", "file"
APPLICATION = "kram"
SCHEMA_NAME = "io.github.elmodos.Kram.SourceSecret"


class Unavailable(Exception):
    """No Secret Service answers, and the value was not allowed into the file."""


class Locked(Exception):
    """The keyring holds the value but is locked, and this run may not ask to unlock it (a background check)."""


class Keyring:
    """The Secret Service through libsecret (GObject introspection). Every call is synchronous: a front end calls it
    from a worker thread where it may wait for an unlock prompt."""

    def _secret(self):
        """The `Secret` module and the schema; ValueError or ImportError when libsecret's typelib is missing."""
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
        schema = Secret.Schema.new(SCHEMA_NAME, Secret.SchemaFlags.NONE, {
            "application": Secret.SchemaAttributeType.STRING, "source": Secret.SchemaAttributeType.STRING,
            "setting": Secret.SchemaAttributeType.STRING})
        return Secret, schema

    def _service(self):
        Secret, schema = self._secret()
        return Secret, schema, Secret.Service.get_sync(Secret.ServiceFlags.OPEN_SESSION, None)

    @staticmethod
    def _attributes(source_id: str, setting_id: str) -> dict[str, str]:
        return {"application": APPLICATION, "source": source_id, "setting": setting_id}

    def available(self) -> bool:
        try:
            self._service()
        except Exception:  # noqa: BLE001  no typelib, no session bus, no service: GLib.Error and others
            return False
        return True

    def lookup(self, source_id: str, setting_id: str, unlock: bool) -> str | None:
        """The value; None when the keyring has none (or no Secret Service answers). Locked when it is locked and
        `unlock` is false."""
        try:
            Secret, schema, service = self._service()
        except Exception:  # noqa: BLE001
            return None
        flags = Secret.SearchFlags.LOAD_SECRETS
        if unlock:
            flags |= Secret.SearchFlags.UNLOCK  # the desktop's prompt, if it is locked
        try:
            items = service.search_sync(schema, self._attributes(source_id, setting_id), flags, None)
        except Exception:  # noqa: BLE001  GLib.Error: the service went away meanwhile
            return None
        for item in items:  # a prompt dismissed leaves the item locked
            if item.get_locked():
                raise Locked(f"{source_id}/{setting_id}")
            value = item.get_secret()
            if value is not None and value.get_text():
                return value.get_text()
        return None

    def holds(self, source_id: str, setting_id: str) -> bool:
        """Whether it has a value, without unlocking or reading it."""
        try:
            Secret, schema, service = self._service()
            return bool(service.search_sync(schema, self._attributes(source_id, setting_id),
                                            Secret.SearchFlags.NONE, None))
        except Exception:  # noqa: BLE001
            return False

    def store(self, source_id: str, setting_id: str, label: str, value: str) -> None:
        """Raises Unavailable when no Secret Service takes it."""
        try:
            Secret, schema = self._secret()
            ok = Secret.password_store_sync(schema, self._attributes(source_id, setting_id), Secret.COLLECTION_DEFAULT,
                                            label, value, None)
        except Exception as e:  # noqa: BLE001
            raise Unavailable(str(e)) from e
        if not ok:
            raise Unavailable("the Secret Service did not store it")

    def clear(self, source_id: str, setting_id: str) -> None:
        try:
            Secret, schema = self._secret()
            Secret.password_clear_sync(schema, self._attributes(source_id, setting_id), None)
        except Exception:  # noqa: BLE001  nothing to clear where nothing answers
            pass


keyring = Keyring()


# ---------------------------------------------------------------- the file fallback

def file_path() -> Path:
    """`~/.config/kram/secrets.toml`, next to kram.conf."""
    return settings.default_path().parent / "secrets.toml"


def _read_file() -> dict[str, dict[str, str]]:
    try:
        data = tomllib.loads(file_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    return {source: {k: v for k, v in values.items() if isinstance(v, str) and v}
            for source, values in data.items() if isinstance(values, dict)}


def _write_file(data: dict[str, dict[str, str]]) -> None:
    """Atomically, mode 600 from the start (mkstemp); no file at all when nothing is left."""
    target = file_path()
    data = {source: values for source, values in data.items() if values}
    if not data:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "# Kram: the update sources' secrets where no Secret Service answered. Keep this file private.\n"
    for source, values in sorted(data.items()):
        text += f"\n[{json.dumps(source)}]\n" + "".join(
            f"{json.dumps(key)} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in sorted(values.items()))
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


def _file_value(source_id: str, setting_id: str) -> str:
    return _read_file().get(source_id, {}).get(setting_id, "")


def _set_file_value(source_id: str, setting_id: str, value: str) -> None:
    data = _read_file()
    if value:
        data.setdefault(source_id, {})[setting_id] = value
    elif setting_id in data.get(source_id, {}):
        del data[source_id][setting_id]
    else:
        return
    _write_file(data)


# ---------------------------------------------------------------- what Kram uses

def label(manifest: Manifest, setting: Setting) -> str:
    return f"Kram: {manifest.translate(manifest.name)} – {manifest.translate(setting.title)}"


def keyring_available() -> bool:
    return keyring.available()


def where(source_id: str, setting_id: str) -> str:
    """KEYRING or FILE where the value is kept, "" when there is none. Unlocks nothing, reads no value."""
    if keyring.holds(source_id, setting_id):
        return KEYRING
    return FILE if _file_value(source_id, setting_id) else ""


def get(source_id: str, setting_id: str, *, unlock: bool = True) -> str:
    """The value, "" when there is none; Locked as `Keyring.lookup` says."""
    value = keyring.lookup(source_id, setting_id, unlock)
    return value if value else _file_value(source_id, setting_id)


def store(manifest: Manifest, setting: Setting, value: str, *, file_ok: bool = False) -> str:
    """Keep `value` (an empty one forgets it) and return where it went. Unavailable when no Secret Service answers
    and `file_ok` is false: the front end asks the user, then calls again with `file_ok`."""
    if not value:
        forget(manifest.id, setting.id)
        return ""
    try:
        keyring.store(manifest.id, setting.id, label(manifest, setting), value)
    except Unavailable:
        if not file_ok:
            raise
        _set_file_value(manifest.id, setting.id, value)
        return FILE
    _set_file_value(manifest.id, setting.id, "")  # one place only: a copy left in the file would outlive Forget
    return KEYRING


def forget(source_id: str, setting_id: str) -> None:
    """Removes it from the keyring and from the file."""
    keyring.clear(source_id, setting_id)
    _set_file_value(source_id, setting_id, "")


def for_request(manifest: Manifest, *, unlock: bool) -> dict[str, str]:
    """The request's `secrets` (SOURCES_PROTOCOL.md §3): the `secret` settings that have a value. Locked when one is
    in a locked keyring and `unlock` is false."""
    found = {}
    for setting in manifest.settings:
        if setting.type == "secret" and (value := get(manifest.id, setting.id, unlock=unlock)):
            found[setting.id] = value
    return found
