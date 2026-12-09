"""Reads and validates the manifests of the installed update sources (SOURCES_PROTOCOL.md §2).

A manifest that does not parse or validate is never run: it is listed as incompatible, with the reason.
"""
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from kram.i18n import domain_translation

from . import PROTOCOLS

SYSTEM_DIR = Path("/usr/share/kram/sources")
ENV_DIR = "KRAM_SOURCES_DIR"  # tests and development: the manifests are read from here instead

ID = re.compile(r"[a-z][a-z0-9-]*")
COLUMN_TYPES = ("text", "version", "bytes", "date", "enum", "bool")
SETTING_TYPES = ("bool", "int", "choice", "text", "folders", "secret")  # folders and secret: protocol 1.1
COMMANDS = ("check", "apply", "cleanup-scan", "cleanup")
REQUIRED_COMMANDS = ("check", "apply")
FIXED_COLUMNS = ("name", "installed", "available")  # every source has them, before its own
COMMON_SETTINGS = ("enabled", "tray", "background")  # every source has them, Kram reads them: never declared


class ManifestError(Exception):
    """Why a manifest cannot be used; shown as the reason the source is incompatible."""


@dataclass(frozen=True)
class Column:
    id: str
    title: str
    type: str
    values: dict[str, str] = field(default_factory=dict)  # enum: key -> title


@dataclass(frozen=True)
class Link:
    """A setting's button that opens a web page (protocol 1.1): an https address only."""
    title: str
    url: str


@dataclass(frozen=True)
class Setting:
    id: str
    title: str
    type: str
    default: object
    min: int | None = None
    max: int | None = None
    suffix: str = ""
    values: dict[str, str] = field(default_factory=dict)  # choice: key -> title
    help: str = ""             # one line under the field (1.1)
    required: bool = False     # an empty value means the source cannot work yet (1.1)
    link: Link | None = None   # a button beside the field (1.1)


@dataclass(frozen=True)
class Manifest:
    path: Path
    id: str
    name: str
    exec: Path
    protocol: int
    commands: tuple[str, ...]
    description: str = ""
    icon: str = ""
    icon_fallback: tuple[str, ...] = ()
    package: str = ""
    gettext_domain: str = ""
    network: bool = False
    background_check: bool = True  # the default of the common `background` setting (D22)
    watch: tuple[Path, ...] = ()
    columns: tuple[Column, ...] = ()
    settings: tuple[Setting, ...] = ()
    about: str = ""                 # how it works, as whom it runs, what to do by hand: on its settings page (1.1)
    links: tuple[Link, ...] = ()    # named web pages under `about`: the project, the data it uses (1.1)

    def translate(self, text: str) -> str:
        """`text`, the manifest's English, in the user's language from the source's own catalog (D17)."""
        if not text or not self.gettext_domain:
            return text
        return domain_translation(self.gettext_domain).gettext(text)

    def texts(self) -> list[str]:
        """Every text Kram shows through `translate`, in order, once each: what the source's catalog holds."""
        found = [self.name, self.description, self.about, *(link.title for link in self.links)]
        for column in self.columns:
            found += [column.title, *column.values.values()]
        for setting in self.settings:
            found += [setting.title, setting.suffix, *setting.values.values(), setting.help,
                      setting.link.title if setting.link else ""]
        return [t for t in dict.fromkeys(found) if t]

    def supports(self, command: str) -> bool:
        return command in self.commands

    def defaults(self) -> dict[str, object]:
        """What `settings_file` holds when the user has changed nothing: a `secret` is never there."""
        return {s.id: s.default for s in self.settings if s.type != "secret"}


@dataclass(frozen=True)
class Incompatible:
    """A manifest that cannot be used."""
    path: Path
    id: str      # the file's name: the manifest's own id may be what is wrong
    reason: str


def manifests_dir() -> Path:
    return Path(os.environ[ENV_DIR]) if os.environ.get(ENV_DIR) else SYSTEM_DIR


def load_all(folder: Path | None = None) -> list[Manifest | Incompatible]:
    """Every manifest in `folder` (default: manifests_dir()), sorted by file name."""
    folder = folder or manifests_dir()
    found: list[Manifest | Incompatible] = []
    for path in sorted(folder.glob("*.toml")) if folder.is_dir() else ():
        try:
            found.append(load(path))
        except ManifestError as e:
            found.append(Incompatible(path, path.stem, str(e)))
    return found


def load(path: Path) -> Manifest:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise ManifestError(f"cannot read {path}: {e}") from e
    except tomllib.TOMLDecodeError as e:
        raise ManifestError(f"not valid TOML: {e}") from e
    return _manifest(path, data)


def _manifest(path: Path, data: dict) -> Manifest:
    ident = _str(data, "id", required=True)
    if not ID.fullmatch(ident):
        raise ManifestError(f"id {ident!r} is not [a-z][a-z0-9-]*")
    if ident != path.stem:
        raise ManifestError(f"id {ident!r} differs from the file name {path.name!r}")
    protocol = data.get("protocol")
    if type(protocol) is not int:
        raise ManifestError("protocol must be an integer")
    if protocol not in PROTOCOLS:
        raise ManifestError(f"protocol {protocol} is not supported (this Kram speaks {_range(PROTOCOLS)})")
    # a command this Kram does not know is an addition of a newer minor version: ignored, as unknown keys are
    commands = [c for c in _str_list(data, "commands") if c in COMMANDS]
    if missing := [c for c in REQUIRED_COMMANDS if c not in commands]:
        raise ManifestError(f"commands must include {', '.join(missing)}")
    exec_ = Path(_str(data, "exec", required=True))
    if not exec_.is_absolute():
        exec_ = path.parent.resolve() / exec_  # development and tests: next to the manifest
    network = data.get("network", False)
    background = data.get("background_check", True)
    if type(network) is not bool or type(background) is not bool:
        raise ManifestError("network and background_check must be true or false")
    return Manifest(
        path=path, id=ident, name=_str(data, "name", required=True), exec=exec_, protocol=protocol,
        commands=tuple(commands), description=_str(data, "description"), icon=_str(data, "icon"),
        icon_fallback=tuple(_str_list(data, "icon_fallback")), package=_str(data, "package"),
        gettext_domain=_str(data, "gettext_domain"), network=network, background_check=background,
        watch=tuple(Path(w).expanduser() for w in _str_list(data, "watch")),
        columns=tuple(_column(c) for c in _tables(data, "columns")),
        settings=tuple(_setting(s) for s in _tables(data, "settings")),
        about=_str(data, "about"), links=_links(data))


def _column(data: dict) -> Column:
    ident = _str(data, "id", required=True, where="column")
    where = f"column {ident!r}"
    if ident in FIXED_COLUMNS:
        raise ManifestError(f"{where} is one of the fixed columns")
    kind = _str(data, "type", required=True, where=where)
    if kind not in COLUMN_TYPES:
        raise ManifestError(f"{where} has an unknown type {kind!r}")
    values = _values(data, where) if kind == "enum" else {}
    return Column(ident, _str(data, "title", required=True, where=where), kind, values)


def _setting(data: dict) -> Setting:
    ident = _str(data, "id", required=True, where="setting")
    where = f"setting {ident!r}"
    if ident in COMMON_SETTINGS:
        raise ManifestError(f"{where} is one Kram has for every source: do not declare it")
    kind = _str(data, "type", required=True, where=where)
    if kind not in SETTING_TYPES:
        raise ManifestError(f"{where} has an unknown type {kind!r}")
    if "default" not in data:
        raise ManifestError(f"{where} has no default")
    default = data["default"]
    values = _values(data, where) if kind == "choice" else {}
    low = high = None
    if kind == "int":
        low, high = data.get("min"), data.get("max")
        if any(v is not None and type(v) is not int for v in (low, high)):
            raise ManifestError(f"{where}: min and max must be integers")
    if kind == "folders":
        default = _folders(default, where)
    elif kind == "secret" and default != "":
        raise ManifestError(f'{where}: the default of a secret must be "" (the value never lives in a file)')
    fits = {"bool": lambda v: type(v) is bool,
            "int": lambda v: type(v) is int and (low is None or v >= low) and (high is None or v <= high),
            "choice": lambda v: v in values,
            "text": lambda v: isinstance(v, str),
            "folders": lambda v: True,   # checked by _folders
            "secret": lambda v: True}[kind]
    if not fits(default):
        raise ManifestError(f"{where}: the default {default!r} does not fit its type {kind}")
    required = data.get("required", False)
    if type(required) is not bool:
        raise ManifestError(f"{where}: required must be true or false")
    return Setting(ident, _str(data, "title", required=True, where=where), kind, default, low, high,
                   _str(data, "suffix", where=where), values, help=_str(data, "help", where=where),
                   required=required, link=_link(data, where))


def _folders(value: object, where: str) -> list[dict]:
    """A `folders` value: an array of tables { path = "~/…", recursive = false }, each path once. `recursive` may be
    left out (false); other keys are a newer Kram's additions: dropped. The paths are kept as written: the source expands
    `~`."""
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ManifestError(f'{where}: the default must be an array of tables, [{{ path = "~/…", recursive = false }}]')
    folders = []
    for entry in value:
        path, recursive = entry.get("path"), entry.get("recursive", False)
        if not isinstance(path, str) or not path:
            raise ManifestError(f"{where}: a folder's path must be a non-empty string")
        if type(recursive) is not bool:
            raise ManifestError(f"{where}: the folder {path!r}: recursive must be true or false")
        folders.append({"path": path, "recursive": recursive})
    paths = [f["path"] for f in folders]
    if len(paths) != len(set(paths)):
        raise ManifestError(f"{where}: a folder is listed twice")
    return folders


def _links(data: dict) -> tuple[Link, ...]:
    value = data.get("links", [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ManifestError("links must be an array of tables, [[links]]")
    return tuple(_named_link(link) for link in value)


def _named_link(data: dict) -> Link:
    """One of `[[links]]`: { title = "…", url = "https://…" }."""
    title = _str(data, "title", required=True, where="links")
    url = _str(data, "url", required=True, where=f"links: {title}")
    if not url.startswith("https://"):
        raise ManifestError(f"links: {title}: url {url!r} is not an https address")
    return Link(title, url)


def _link(data: dict, where: str) -> Link | None:
    if "link" not in data:
        return None
    link = data["link"]
    if not isinstance(link, dict):
        raise ManifestError(f'{where}: link must be a table, {{ title = "…", url = "https://…" }}')
    title = _str(link, "title", required=True, where=f"{where}: link")
    url = _str(link, "url", required=True, where=f"{where}: link")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        raise ManifestError(f"{where}: link url {url!r} is not an https address")
    return Link(title, url)


def _str(data: dict, key: str, required: bool = False, where: str = "") -> str:
    value = data.get(key, None if required else "")
    if not isinstance(value, str) or (required and not value):
        prefix = f"{where}: " if where else ""
        raise ManifestError(f"{prefix}{key} must be a {'non-empty ' if required else ''}string")
    return value


def _str_list(data: dict, key: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ManifestError(f"{key} must be a list of strings")
    return value


def _tables(data: dict, key: str) -> list[dict]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise ManifestError(f"{key} must be an array of tables ([[{key}]])")
    ids = [str(v.get("id")) for v in value]
    if len(ids) != len(set(ids)):
        raise ManifestError(f"{key}: an id is used twice")
    return value


def _values(data: dict, where: str) -> dict[str, str]:
    values = data.get("values")
    if not isinstance(values, dict) or not values or not all(isinstance(v, str) for v in values.values()):
        raise ManifestError(f'{where} needs values = {{ key = "Title", … }}')
    return values


def _range(r: range) -> str:
    return str(r.start) if len(r) == 1 else f"{r.start}..{r.stop - 1}"
