"""The settings window's own logic, the same in every front end (docs/PLAN.md §10 "Settings window"): the update
sources the Update Sources page lists, a source's common fields, and the Settings File page (the paths, Restore
Defaults). The pages and their settings are kram.app.preferences; the Update Checks page is kram.app.notifier.

The list: the system's packages, built in and always on; then every installed source's manifest (on, off, or
incompatible with the reason); then the known sources whose package is not installed (kram.sources.known). A
source's manifest settings are `Pref`s on its page (`preferences.SOURCE_PAGE` + its id, preferences.source_prefs).
"""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ..core.settings import store
from ..i18n import _, pgettext
from ..notifier import control
from ..sources import config, known
from ..sources.manifest import ENV_DIR, Incompatible, Manifest, load_all
from . import preferences
from .ports import CANCEL, Button, Question

SYSTEM_SOURCE = "dnf"
SourceState = Literal["builtin", "on", "setup", "off", "incompatible", "missing"]  # setup: on, needs setup


@dataclass(frozen=True)
class Source:
    id: str
    name: str                   # translated
    icon: str                   # a freedesktop icon name
    state: SourceState
    state_text: str             # one line under its name
    description: str            # on its own page
    package: str = ""           # the package that brings it, for a source not installed (Mark for Installation)
    manifest: Manifest | None = None  # an installed, compatible source

    @property
    def builtin(self) -> bool:
        return self.state == "builtin"

    @property
    def page(self) -> str:
        return preferences.SOURCE_PAGE + self.id


@dataclass(frozen=True)
class CommonField:
    """A field Kram reads itself for every source, above the source's own form."""
    key: str        # kram.sources.config: ENABLED, BACKGROUND or TRAY
    label: str
    on: bool
    editable: bool
    tip: str = ""


ADDON_ICON = "application-x-addon"
recheck = control.recheck  # a source turned on, off or out of the background: the checker runs now (tests: a fake)  # a source whose manifest names no icon


def sources() -> list[Source]:
    """The Update Sources page's list: the system's packages, the installed sources by name, the known ones not
    installed. The list compares with the system's sources only: with KRAM_SOURCES_DIR (development, tests) no known
    source is missing."""
    out = [Source(SYSTEM_SOURCE, _("System packages (dnf)"), "system-software-install", "builtin",
                  _("Built in · always on"),
                  _("The packages of the system's dnf repositories: the list, the marks and Apply. Repositories "
                    "are set in Settings → Repositories…"))]
    found = load_all()
    installed = [_installed(m) for m in found]
    out += sorted(installed, key=lambda s: (s.state == "incompatible", s.name.casefold()))
    if not os.environ.get(ENV_DIR):
        out += [Source(k.id, k.name, k.icon, "missing", pgettext("update source", "Not installed"), k.description, k.package)
                for k in known.missing({m.id for m in found})]
    return out


def source(source_id: str) -> Source | None:
    """The source as it is now (after a common field changed its state)."""
    return next((s for s in sources() if s.id == source_id), None)


def changed_source(key: str) -> str:
    """The id of the source whose state a change of `key` (preferences.changed) changed, "" for any other key."""
    prefix = preferences.SOURCE_PAGE
    if key.startswith(prefix) and key.endswith("/" + config.ENABLED):
        return key[len(prefix):-len(config.ENABLED) - 1]
    return ""


def _installed(found: Manifest | Incompatible) -> Source:
    if isinstance(found, Incompatible):
        return Source(found.id, found.id, ADDON_ICON, "incompatible", _("Cannot be used"),
                      _("This source cannot be used with this version of Kram: {reason}").format(reason=found.reason))
    on = config.enabled(found)
    if on and config.missing(found):
        state, text = "setup", pgettext("update source", "On · needs setup")
    elif on:
        state, text = "on", pgettext("update source", "On")
    else:
        state, text = "off", pgettext("update source", "Off")
    return Source(found.id, found.translate(found.name), found.icon or ADDON_ICON, state, text,
                  found.translate(found.description), found.package, found)


def setup_note(source: Source) -> str:
    """On the page of a source that needs setup: what it waits for."""
    if source.state != "setup" or source.manifest is None:
        return ""
    missing = ", ".join(source.manifest.translate(s.title) for s in config.missing(source.manifest))
    return _("Needs setup: Kram does not check it until these are given: {settings}").format(settings=missing)


def common_fields(source: Source, tray: bool = True) -> list[CommonField]:
    """Whether the source is on, checked in the background and counted in the tray icon; the system's packages always
    are. `tray` False: a front end without a tray (the terminal) says nothing of the tray or the background."""
    if source.manifest is None:
        on = source.builtin
        fields = [CommonField(config.ENABLED, _("Check for updates"), on, False)]
        if tray:
            fields.append(CommonField(config.TRAY, _("Count its updates in the tray icon"), on, False))
        return fields
    values = config.common(source.manifest)
    fields = [CommonField(config.ENABLED, _("Check for updates"), values[config.ENABLED], True,
                          _("Nothing of the source runs while it is off."))]
    if tray:
        fields += [
            CommonField(config.BACKGROUND, _("Check in the background"), values[config.BACKGROUND], True,
                        _("Otherwise only on Reload and when its list is opened; the tray icon then shows nothing "
                          "of it.")),
            CommonField(config.TRAY, _("Count its updates in the tray icon"), values[config.TRAY], True)]
    return fields


def shows_settings(source: Source) -> bool:
    """Whether a source's page shows the settings after Check for updates: not while it is off, where they would look
    like settings that work (SETTINGS_SOURCE_OFF_HIDES). The system's packages are always on."""
    return source.builtin or (source.manifest is not None and config.enabled(source.manifest))


@dataclass(frozen=True)
class AboutLink:
    title: str      # translated
    url: str        # https


def about(source: Source) -> list[str]:
    """How the source works (its manifest's `about`), in the user's language, a paragraph each."""
    m = source.manifest
    if m is None or not m.about:
        return []
    return [p.strip() for p in m.translate(m.about).split("\n\n") if p.strip()]


def about_links(source: Source) -> list[AboutLink]:
    """The source's named web pages (its manifest's `links`), under `about`."""
    m = source.manifest
    return [AboutLink(m.translate(link.title), link.url) for link in m.links] if m is not None else []


def set_common(source: Source, key: str, on: bool) -> None:
    """A common field changed in the settings window."""
    if source.manifest is None:
        raise ValueError(f"{source.id} has no settings of its own")
    config.set_value(source.id, key, on)
    preferences.changed.emit(preferences.source_key(source.id, key))
    recheck()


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
    return config.config_dir()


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
