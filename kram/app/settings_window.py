"""The settings window's own logic, the same in every front end (docs/PLAN.md §10 "Settings window"): the update
sources the Update Sources page lists, a source's common fields, and the Settings File page (the paths, Restore
Defaults). The pages and their settings are kram.app.preferences; the Update Checks page is kram.app.notifier.

No update source is a plugin yet: the list holds the system's packages only, built in and always on. A source that
comes later adds an entry here with its state, and its manifest's settings become `Pref`s on its page
(`preferences.SOURCE_PAGE` + its id).
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ..core.settings import store
from ..i18n import _
from . import preferences
from .ports import CANCEL, Button, Question

SYSTEM_SOURCE = "dnf"
SourceState = Literal["builtin", "on", "off", "incompatible", "missing"]


@dataclass(frozen=True)
class Source:
    id: str
    name: str                   # translated
    icon: str                   # a freedesktop icon name
    state: SourceState
    state_text: str             # one line under its name
    description: str            # on its own page
    package: str = ""           # the package that brings it, for a source not installed (Mark for Installation)

    @property
    def builtin(self) -> bool:
        return self.state == "builtin"

    @property
    def page(self) -> str:
        return preferences.SOURCE_PAGE + self.id


@dataclass(frozen=True)
class CommonField:
    """A field Kram reads itself for every source, above the source's own form."""
    label: str
    on: bool
    editable: bool


def sources() -> list[Source]:
    """The Update Sources page's list, the system's packages first."""
    return [Source(SYSTEM_SOURCE, _("System packages (dnf)"), "system-software-install", "builtin",
                   _("Built in · always on"),
                   _("The packages of the system's dnf repositories: the list, the marks and Apply. Repositories "
                     "are set in Settings → Repositories…"))]


def common_fields(source: Source, tray: bool = True) -> list[CommonField]:
    """Whether the source is checked for updates and counted in the tray icon; the system's packages always are.
    `tray` False: a front end without a tray (the terminal) says nothing about it."""
    editable = not source.builtin and source.state in ("on", "off")
    on = source.builtin or source.state == "on"
    fields = [CommonField(_("Check for updates"), on, editable)]
    if tray:
        fields.append(CommonField(_("Count its updates in the tray icon"), on, editable))
    return fields


def pages_intro() -> str:
    return _("Kram checks and applies updates from these sources. Each runs as you, never with the root helper.")


def source_note(source: Source, tray: bool = True) -> str:
    """Under the common fields of a source without a form of its own."""
    if not source.builtin:
        return ""
    return _("Built in: always checked, always counted.") if tray else _("Built in: always checked.")


# ---------------------------------------------------------------- Settings File

def settings_path() -> Path:
    return store.path


def sources_dir() -> Path:
    """Where the update sources keep their own settings, one file each (not there until a source writes one)."""
    return store.path.parent / "sources"


def display_path(path: Path, folder: bool = False) -> str:
    """`~/.config/kram/kram.conf` rather than the whole home folder."""
    home = Path.home()
    text = str(path)
    if path == home or home in path.parents:
        text = "~/" + str(path.relative_to(home))
    return text + ("/" if folder and not text.endswith("/") else "")


def file_intro() -> str:
    return _("Kram's settings, shared by the Qt, GTK and terminal front ends.")


def sources_dir_note() -> str:
    return _("one file per update source") if sources_dir().is_dir() else _("not created yet: no source has settings")


def restore_intro() -> str:
    return _("Sets a page's settings back to how Kram comes. Window sizes and the search history are kept.")


RESTORE = "restore"  # the answer of `restore_all_question` that restores


def restore_all_question(tray: bool = True) -> Question:
    """What Restore All Defaults… asks first; `tray` False: without the tray icon (the terminal)."""
    return Question(_("Restore All Defaults?"),
                    _("Every setting of every page goes back to how Kram comes. Window sizes, the search history and "
                      "the tray icon are kept.") if tray else
                    _("Every setting of every page goes back to how Kram comes. Panel sizes and the search history "
                      "are kept."),
                    (Button(RESTORE, _("Restore All"), "destructive"), CANCEL), default=CANCEL.id, icon="warning")


def restore_all_label() -> str:
    return _("Restore All Defaults…")


def restore_label() -> str:
    return _("Restore")


def owner_note() -> str:
    """Under sudo (the terminal), whose settings these are: root's own, not the user's who ran sudo."""
    user = os.environ.get("SUDO_USER")
    if os.geteuid() != 0 or not user:
        return ""
    return _("These are root's settings: Kram runs with sudo. {user}'s own are not changed here.").format(user=user)


def window_title() -> str:
    return _("Preferences")
