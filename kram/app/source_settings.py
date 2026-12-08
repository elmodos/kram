"""The fields of an update source's settings page that protocol 1.1 added (SOURCES_PROTOCOL.md §2), toolkit-free:
each front end draws them and calls these.

- `folders`: a list of folders, each with its Recursive box. A folder under the home folder is written `~/…`, as the
  manifest's default is, so that the file stays right for the same user on another machine; the same folder is not
  listed twice.
- `secret`: a token or a password, kept by kram.sources.secrets, never in the settings file. The entry is hidden and
  stays empty (the value is never read back to be shown: that could ask to unlock the keyring); Keep stores what was
  typed, Forget removes it. Where no Secret Service answers, Keep asks `file_question` first.
- `help` is a setting's `tip`, `link` its `link` (`open_link`); `required` makes the source *need setup* while empty.

Every change emits preferences.changed with the setting's key, so the page, the Update Sources list and Other Updates
follow it.
"""
from dataclasses import dataclass
from pathlib import Path

from ..i18n import _
from ..sources import secrets
from ..sources.manifest import Manifest, Setting, load_all
from . import preferences
from .ports import CANCEL, Button, Question, is_web_link
from .preferences import Pref
from .settings_window import display_path

KEEP_IN_FILE = "file"  # the answer of `file_question` that keeps the secret in the file


@dataclass(frozen=True)
class Folder:
    path: str        # as written: `~/Applications`
    recursive: bool


def source_setting(p: Pref) -> tuple[Manifest, Setting]:
    """The manifest and the setting behind a source's Pref."""
    source_id, _sep, setting_id = p.key.removeprefix(preferences.SOURCE_PAGE).rpartition("/")
    for m in load_all():
        if isinstance(m, Manifest) and m.id == source_id:
            for s in m.settings:
                if s.id == setting_id:
                    return m, s
    raise LookupError(p.key)


def field_label(p: Pref) -> str:
    """The setting's title; a required one says so."""
    return _("{title} (required)").format(title=p.label) if p.required else p.label


def link_title(p: Pref) -> str:
    return p.link[0] if p.link else ""


def open_link(p: Pref, open_web_link) -> bool:
    """The link button: `open_web_link` is the front end's Ui.open_web_link (the terminal copies the address)."""
    return bool(p.link) and is_web_link(p.link[1]) and open_web_link(p.link[1])


# ---------------------------------------------------------------- folders

def folders(p: Pref) -> list[Folder]:
    value = preferences.value(p)
    if not isinstance(value, list):
        return []
    return [Folder(f["path"], f.get("recursive") is True) for f in value
            if isinstance(f, dict) and isinstance(f.get("path"), str) and f["path"]]


def _write(p: Pref, found: list[Folder]) -> None:
    preferences.set_value(p, [{"path": f.path, "recursive": f.recursive} for f in found])


def written(path: str) -> str:
    """How a chosen folder is written: `~/…` under the home folder."""
    full = Path(path).expanduser()
    home = Path.home()
    if full == home:
        return "~"
    return "~/" + str(full.relative_to(home)) if home in full.parents else str(full)


def _same(a: str, b: str) -> bool:
    return Path(a).expanduser().resolve(strict=False) == Path(b).expanduser().resolve(strict=False)


def add_folder(p: Pref, path: str, recursive: bool = False) -> bool:
    """False when the folder is listed already (or the path is empty)."""
    path = path.strip()
    if not path:
        return False
    found = folders(p)
    if any(_same(f.path, path) for f in found):
        return False
    _write(p, found + [Folder(written(path), recursive)])
    return True


def remove_folder(p: Pref, index: int) -> None:
    found = folders(p)
    if 0 <= index < len(found):
        del found[index]
        _write(p, found)


def set_recursive(p: Pref, index: int, on: bool) -> None:
    found = folders(p)
    if 0 <= index < len(found) and found[index].recursive != on:
        found[index] = Folder(found[index].path, on)
        _write(p, found)


def add_folder_label() -> str:
    return _("Add Folder…")


def remove_folder_label() -> str:
    return _("Remove")


def recursive_label() -> str:
    return _("Recursive")


def recursive_tip() -> str:
    return _("Also look in the folders inside it")


def no_folders_text() -> str:
    return _("No folders")


# ---------------------------------------------------------------- secret

def secret_where(p: Pref) -> str:
    """secrets.KEYRING, secrets.FILE or "" (none kept)."""
    m, s = source_setting(p)
    return secrets.where(m.id, s.id)


def secret_note(p: Pref) -> str:
    """The line beside the field: where the value is kept."""
    return {secrets.KEYRING: _("Kept in the desktop's keyring."),
            secrets.FILE: _("Kept in {path}, readable only by you: no keyring answered.").format(
                path=display_path(secrets.file_path()))}.get(
        secret_where(p), _("Not set."))


def secret_placeholder(p: Pref) -> str:
    return _("Type a new one to replace it") if secret_where(p) else ""


def keep_secret(p: Pref, value: str, file_ok: bool = False) -> str:
    """Keep what was typed; where it went. secrets.Unavailable when no keyring answers and `file_ok` is false: ask
    `file_question`, then call again with `file_ok` on KEEP_IN_FILE."""
    m, s = source_setting(p)
    where = secrets.store(m, s, value.strip(), file_ok=file_ok)
    preferences.changed.emit(p.key)
    return where


def forget_secret(p: Pref) -> None:
    m, s = source_setting(p)
    secrets.forget(m.id, s.id)
    preferences.changed.emit(p.key)


def file_question(p: Pref) -> Question:
    return Question(_("Keep It in a File?"),
                    _("No keyring answered, so {title} cannot be kept there.").format(title=p.label),
                    (Button(KEEP_IN_FILE, _("Keep in a File"), "accept"), CANCEL),
                    informative=_("It would be kept in {path}, readable only by you. Kram says so beside the field, "
                                  "and Forget removes it.").format(path=display_path(secrets.file_path())),
                    default=CANCEL.id, icon="warning")


def keep_label() -> str:
    return _("Keep")


def show_label() -> str:
    return _("Show")


def hide_label() -> str:
    return _("Hide")


def forget_label() -> str:
    return _("Forget")
