"""The user's settings, declared once for every front end.

Every front end builds its settings window (Settings → Preferences…, docs/PLAN.md §10 "Settings window") from `PAGES`
and `PREFS`, so a setting added here appears in all of them with no front-end code: a checkbox or switch per bool, a
list per choice, a number field per int. A setting for one toolkit only (Qt's toolbar style, GTK's menu bar, the
terminal's colours) names that toolkit, and the others leave it out. A setting with a widget of its own (the
columns: kind "columns") is drawn by the front end where the registry puts it.

Each setting has a `page` and a `group` on it (a heading; "" for none). The settings a window keeps as it is used
(panel sizes, pins: `page` LAYOUT) are in no page. `store` says where the value lives: kram.conf
(kram.core.settings), or an update source's own `sources/<id>.toml` (kram.sources.config): a source's manifest
settings become `Pref`s on its page (`source_prefs`), drawn by the same code. A key another front end wrote is never
deleted, except by Restore Defaults.
"""
import functools
import json
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ..core import distro
from ..core.mainloop import Signal
from ..core.settings import store
from ..i18n import _, ngettext
from ..notifier import STALE_DAYS_DEFAULT, STALE_DAYS_KEY
from ..sources import config as source_config
from ..sources.manifest import Manifest, load_all
from .columns import DEFAULT_COLUMNS, HIDEABLE, editable_columns, with_editable_columns
from .files import FILES_VIEW_KEY

BOTH = frozenset({"qt", "gtk"})
TUI = frozenset({"tui"})
ALL = BOTH | TUI  # the settings the terminal front end has too (docs/TUI_SPEC.md §13.1)

STATUS_CLICK = "table/status_click"
PROGRESS_AUTO_CLOSE = "progress/auto_close"  # also the checkbox in the progress window itself
WATCH_RELEASES = "distro/watch"
TOOLBAR_STYLE = "toolbar/style"
MENU_BAR = "gtk/menubar"
FILES_VIEW = FILES_VIEW_KEY  # also the switch in the Files tab itself
STALE_DAYS = STALE_DAYS_KEY  # also read by the tray checker, kram.notifier.stale_days
# the package list's columns, one key per front end: {"order", "hidden"} as JSON, GTK's and the terminal's with the
# widths too (Qt keeps them in its header's state). kram.app.columns says what the order holds
QT_COLUMNS = "qt/columns"
GTK_COLUMNS = "gtk/columns"
# the terminal front end's own (docs/TUI_SPEC.md §13)
TUI_SCHEME = "tui/scheme"
TUI_CENTRE_SCROLLING = "tui/centre_scrolling"
TUI_STATUS_GLYPHS = "tui/status_glyphs"
TUI_CONFIRM_QUIT = "tui/confirm_quit"
TUI_SIDEBAR_WIDTH = "tui/sidebar_width"
TUI_DETAILS_HEIGHT = "tui/details_height"
TUI_PINNED = "tui/pinned"
TUI_COLUMNS = "tui/columns"
# the terminal's colour schemes, all of them Kram's own themes (kram.tui.palette.THEMES): Textual renames and
# changes its built-in ones between versions. Those in TUI_ANSI_SCHEMES use the terminal's 16 colours only
TUI_SCHEME_DEFAULT = "kram-terminal"
TUI_ANSI_SCHEMES = frozenset({"kram-terminal", "kram-turbo", "kram-console"})
COLUMNS_KEYS = {"qt": QT_COLUMNS, "gtk": GTK_COLUMNS, "tui": TUI_COLUMNS}

KRAM_CONF = "kram.conf"  # the store of a setting in Kram's own file
SOURCE_STORE = "sources/"  # + a source's id: the store of a setting in that source's own file

# the pages, in their order
GENERAL = "general"
APPEARANCE = "appearance"
UPDATE_CHECKS = "update-checks"
UPDATE_SOURCES = "update-sources"
SETTINGS_FILE = "settings-file"
LAYOUT = ""  # kept by the window as it is used (panel sizes and pins): in no page, never restored


@dataclass(frozen=True)
class Page:
    id: str
    title: str                  # translated
    icon: str                   # a freedesktop icon name (Qt); GTK takes `symbolic`
    symbolic: str
    restore_note: str = ""      # what Restore Defaults of the page leaves alone, or covers, on Settings File
    restorable: bool = True     # it has a Restore Defaults line on Settings File
    toolkits: frozenset[str] = ALL


@dataclass(frozen=True)
class Pref:
    key: str                                    # the settings key
    # "text": kept as the front end writes it (JSON, …); "columns": the package list's columns, drawn by the
    # front end (`shown_columns`)
    # "folders", "secret": an update source's (protocol 1.1), drawn with kram.app.source_settings
    kind: Literal["bool", "choice", "int", "text", "columns", "folders", "secret"]
    default: Any
    label: str                                  # translated, as the settings window shows it
    tip: str = ""                               # shown under it
    choices: tuple[tuple[str, str], ...] = ()   # (value, label) of a "choice"
    range: tuple[int, int] = (0, 0)             # the smallest and largest value of an "int"
    toolkits: frozenset[str] = BOTH             # a front end not listed ignores the setting entirely
    visible: Callable[[], bool] = lambda: True
    page: str = GENERAL
    group: str = ""                             # translated heading over it on its page, "" for none
    store: str = KRAM_CONF                      # where the value lives (see the module's text)
    suffix: Callable[[int], str] | None = None  # the unit after an "int" ("7 days")
    link: tuple[str, str] | None = None         # (translated title, https address): a button beside the field
    required: bool = False                      # an update source's: empty, the source needs setup


def _on_fedora() -> bool:
    return distro.running_release() is not None


def _pages() -> tuple[Page, ...]:
    return (
        Page(GENERAL, _("General"), "preferences-system", "preferences-system-symbolic"),
        Page(APPEARANCE, _("Appearance"), "preferences-desktop-theme", "preferences-desktop-appearance-symbolic",
             _("The look, the package list's columns, the Files tab")),
        Page(UPDATE_CHECKS, _("Update Checks"), "preferences-desktop-notification",
             "software-update-available-symbolic", _("The tray icon stays as it is: turn it off there")),
        Page(UPDATE_SOURCES, _("Update Sources"), "system-software-update", "system-software-install-symbolic",
             _("Every source's own settings")),
        Page(SETTINGS_FILE, _("Settings File"), "document-properties", "document-properties-symbolic",
             restorable=False),
    )


def _prefs() -> tuple[Pref, ...]:
    packages, fedora = _("Packages"), _("Fedora")
    return (
        # Synaptic's "Clicking on the status icon marks the most likely action", off by default there too
        Pref(STATUS_CLICK, "bool", False, _("Clicking the status icon marks the likely action"),
             _("A click on the status icon unmarks a marked package, marks one that is not installed for "
               "installation and one with an upgrade for upgrade. Otherwise it opens the action menu, as "
               "right-clicking does."), toolkits=ALL, group=packages),
        Pref(PROGRESS_AUTO_CLOSE, "bool", False, _("Close the progress window when finished successfully"),
             toolkits=ALL, group=packages),
        Pref(WATCH_RELEASES, "bool", True, _("Watch Fedora Releases"),
             _("On Reload, ask Fedora's Bodhi service whether a new release is out"), visible=_on_fedora,
             toolkits=ALL, group=fedora),
        Pref(TUI_CONFIRM_QUIT, "bool", True, _("Ask before quitting with changes not applied"), toolkits=TUI,
             group=_("Quitting")),
        Pref(TOOLBAR_STYLE, "choice", "system", _("Toolbar"), toolkits=frozenset({"qt"}), page=APPEARANCE, choices=(
            ("system", _("Follow System Settings")),
            ("under", _("Text Under Icons")),
            ("beside", _("Compact: Text Beside Icons")),
            ("icons", _("Icons Only")),
        )),
        Pref(MENU_BAR, "bool", False, _("Show Menu Bar"), _("The menu bar instead of the menu button in the header"),
             toolkits=frozenset({"gtk"}), page=APPEARANCE),
        *_tui_prefs(),
        *(Pref(key, "columns", "{}", _("Columns"), toolkits=frozenset({toolkit}), page=APPEARANCE,
               group=_("Package list"))
          for toolkit, key in COLUMNS_KEYS.items()),
        Pref(FILES_VIEW, "choice", "tree", _("Show the files as"), toolkits=ALL, page=APPEARANCE,
             group=_("Files tab"), choices=(("tree", _("Folder tree")), ("list", _("List of paths")))),
        Pref(STALE_DAYS, "int", STALE_DAYS_DEFAULT, _("Warn when the package information is older than:"),
             range=(1, 365), page=UPDATE_CHECKS, toolkits=ALL, suffix=lambda days: ngettext("day", "days", days)),
        *_tui_layout(),
    )


def _tui_prefs() -> tuple[Pref, ...]:
    """The terminal's own look, on its Appearance page; the GUIs never see them."""
    return (
        Pref(TUI_SCHEME, "choice", TUI_SCHEME_DEFAULT, _("Colour scheme"), toolkits=TUI, page=APPEARANCE, choices=(
            ("kram-terminal", _("Terminal: 16 colours, follows the terminal")),
            ("kram-turbo", _("Turbo: 16 colours, blue")),
            ("kram-turbo-tango", "Turbo (Tango dark)"),  # high colour, by the palette's own name
            ("kram-console", _("Console: 16 colours, black")),
            # high colour, by the palette's own name
            ("kram-ayu-dark", "Ayu dark"),
            ("kram-ayu-light", "Ayu light"),
            ("kram-catppuccin-mocha", "Catppuccin Mocha"),
            ("kram-catppuccin-latte", "Catppuccin Latte"),
            ("kram-dracula", "Dracula"),
            ("kram-gruvbox-dark", "Gruvbox dark"),
            ("kram-gruvbox-light", "Gruvbox light"),
            ("kram-monokai", "Monokai"),
            ("kram-rose-pine", "Rosé Pine"),
            ("kram-rose-pine-dawn", "Rosé Pine Dawn"),
            ("kram-tango-dark", "Tango dark"),
            ("kram-tango-light", "Tango light"),
        )),
        Pref(TUI_STATUS_GLYPHS, "choice", "auto", _("Status glyphs"), toolkits=TUI, page=APPEARANCE, choices=(
            ("auto", _("Symbols, or letters when the terminal is not UTF-8")),
            ("letters", _("Letters")),
        )),
        Pref(TUI_CENTRE_SCROLLING, "bool", True, _("Centre the cursor when scrolling"), toolkits=TUI,
             page=APPEARANCE),
    )


def _tui_layout() -> tuple[Pref, ...]:
    return (
        Pref(TUI_SIDEBAR_WIDTH, "int", 28, _("Sidebar width"), toolkits=TUI, range=(16, 60), page=LAYOUT),
        Pref(TUI_DETAILS_HEIGHT, "int", 12, _("Details height"), toolkits=TUI, range=(5, 40), page=LAYOUT),
        # the panels shown beside and under the list in a wide terminal
        Pref(TUI_PINNED, "choice", "both", _("Pinned panels"), toolkits=TUI, page=LAYOUT, choices=(
            ("both", _("Sidebar and details")),
            ("sidebar", _("Sidebar")),
            ("details", _("Details")),
            ("none", _("Neither")),
        )),
    )


PAGES: tuple[Page, ...] = _pages()  # in the window's order
PREFS: tuple[Pref, ...] = _prefs()  # in the pages' order
changed = Signal()  # (key): a setting was changed through `set_value` or restored
_watchers: list[weakref.WeakMethod] = []


def watch(slot: Callable[[str], None]) -> None:
    """`slot(key)` on every change, for as long as its object lives: a bound method, held weakly, so that a widget
    that follows a setting needs no disconnecting when it goes."""
    _watchers.append(weakref.WeakMethod(slot))


def unwatch(slot: Callable[[str], None]) -> None:
    _watchers[:] = [ref for ref in _watchers if ref() not in (None, slot)]


def _relay(key: str) -> None:
    for ref in list(_watchers):
        if (slot := ref()) is None:
            if ref in _watchers:
                _watchers.remove(ref)
        else:
            slot(key)


changed.connect(_relay)


# ---------------------------------------------------------------- the update sources' settings


def source_key(source_id: str, key: str) -> str:
    """The registry's key of a source's setting `key`: "source:<id>/<key>"."""
    return f"{SOURCE_PAGE}{source_id}/{key}"


@functools.cache
def source_prefs() -> tuple[Pref, ...]:
    """The settings of every installed, compatible source, from its manifest (read once: a source installed while
    Kram runs shows its settings on the next start)."""
    return tuple(p for m in load_all() if isinstance(m, Manifest) for p in _manifest_prefs(m))


def _manifest_prefs(m: Manifest) -> list[Pref]:
    out = []
    for s in m.settings:
        if s.type == "text":
            continue  # no front end draws a text field yet, and no source declares one
        out.append(Pref(
            source_key(m.id, s.id), "choice" if s.type == "choice" else s.type, s.default, m.translate(s.title),
            tip=m.translate(s.help), link=(m.translate(s.link.title), s.link.url) if s.link else None,
            required=s.required,
            choices=tuple((k, m.translate(v)) for k, v in s.values.items()),
            range=(s.min if s.min is not None else 0, s.max if s.max is not None else 2**31 - 1) if s.type == "int"
            else (0, 0),
            toolkits=ALL, page=SOURCE_PAGE + m.id, store=SOURCE_STORE + m.id,
            suffix=_unit(m.translate(s.suffix)) if s.suffix else None))
    return out


def _unit(text: str) -> Callable[[int], str]:
    return lambda _n: text


class _SourceStore:
    """kram.core.settings' interface over a source's own file, keyed by the registry's keys."""

    def __init__(self, source_id: str) -> None:
        self.id = source_id

    def _key(self, key: str) -> str:
        return key.rpartition("/")[2]

    def contains(self, key: str) -> bool:
        return self._key(key) in source_config.read(self.id)

    def get(self, key: str, default: Any = None) -> Any:
        v = source_config.read(self.id).get(self._key(key), default)
        return v if type(v) is type(default) else default

    def set(self, key: str, v: Any) -> None:
        source_config.set_value(self.id, self._key(key), v)

    def remove(self, key: str) -> None:
        source_config.remove(self.id, self._key(key))


def all_prefs() -> tuple[Pref, ...]:
    return PREFS + source_prefs()


def pref(key: str) -> Pref:
    return next(p for p in all_prefs() if p.key == key)


def page(page_id: str) -> Page:
    return next(p for p in PAGES if p.id == page_id)


def pages_for(toolkit: str) -> list[Page]:
    return [p for p in PAGES if toolkit in p.toolkits]


def prefs_for(toolkit: str, page_id: str | None = None) -> list[Pref]:
    """The settings a front end of `toolkit` has, in order (whether visible or not); on `page_id` only, if given."""
    return [p for p in all_prefs() if toolkit in p.toolkits and (page_id is None or p.page == page_id)]


def groups(toolkit: str, page_id: str) -> list[tuple[str, list[Pref]]]:
    """The visible settings of a page in their groups, in order: (heading, settings); a group with none shown is
    left out."""
    out: list[tuple[str, list[Pref]]] = []
    for p in prefs_for(toolkit, page_id):
        if not p.visible():
            continue
        if out and out[-1][0] == p.group:
            out[-1][1].append(p)
        else:
            out.append((p.group, [p]))
    return out


def _store_of(p: Pref):
    if p.store.startswith(SOURCE_STORE):
        return _SourceStore(p.store.removeprefix(SOURCE_STORE))
    return store


# values a choice may have besides its `choices`, known only at run time (the TUI's colour schemes from the user's files):
# key -> a function that gives them
extra_choices: dict[str, Callable[[], set[str]]] = {}


def value(p: Pref | str) -> Any:
    p = pref(p) if isinstance(p, str) else p
    v = _store_of(p).get(p.key, p.default)
    if p.kind == "choice" and v not in {c for c, _label in p.choices} \
            and v not in extra_choices.get(p.key, set)():
        return p.default
    if p.kind == "int" and p.range != (0, 0):
        return min(max(v, p.range[0]), p.range[1])
    return v


def set_value(p: Pref | str, v: Any) -> None:
    p = pref(p) if isinstance(p, str) else p
    s = _store_of(p)
    if v == value(p) and s.contains(p.key):
        return
    s.set(p.key, v)
    changed.emit(p.key)


def suffix(p: Pref, v: int) -> str:
    """The unit after an int setting's number, with its space ("" for none)."""
    return " " + p.suffix(v) if p.suffix is not None else ""


def days_suffix(days: int) -> str:
    """The unit after the stale-days number."""
    return suffix(pref(STALE_DAYS), days)


# ---------------------------------------------------------------- the package list's columns

def columns_key(toolkit: str) -> str:
    return COLUMNS_KEYS[toolkit]


def columns_state(toolkit: str) -> dict:
    """A front end's columns as the setting keeps them; {} when there is nothing (readable) yet."""
    try:
        state = json.loads(value(columns_key(toolkit)))
    except (TypeError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def set_columns_state(toolkit: str, state: dict) -> None:
    set_value(columns_key(toolkit), json.dumps(state))


def shown_columns(toolkit: str) -> tuple[list[int], set[int]]:
    """The hideable columns in the list's order, and the hidden ones: what the settings window shows."""
    return editable_columns(columns_state(toolkit), toolkit)


def set_shown_columns(toolkit: str, order: list[int], hidden: set[int]) -> None:
    """From the settings window: the other columns keep their places, the widths stay."""
    set_columns_state(toolkit, with_editable_columns(columns_state(toolkit), toolkit, order, hidden))


# ---------------------------------------------------------------- Restore Defaults

def restore_page(toolkit: str, page_id: str) -> None:
    """The settings of a page back to their defaults (Settings File → Restore). Update Sources: every source's own
    settings. The columns get their default order and hidden ones, and keep their widths: sizes are kept."""
    pages = {page_id}
    if page_id == UPDATE_SOURCES:
        pages |= {p.page for p in all_prefs() if p.page.startswith(SOURCE_PAGE)}
    for p in all_prefs():
        if toolkit not in p.toolkits or p.page not in pages or p.page == LAYOUT:
            continue
        if p.kind == "columns":
            order, hidden = DEFAULT_COLUMNS[toolkit]
            set_shown_columns(toolkit, [c for c in order if c in HIDEABLE], set(hidden))
        elif _store_of(p).contains(p.key):
            _store_of(p).remove(p.key)
            changed.emit(p.key)


def restore_all(toolkit: str) -> None:
    """Restore All Defaults…: every page's settings. The tray icon, sizes and the search history are no settings of
    the registry: they are kept."""
    for p in pages_for(toolkit):
        if p.restorable:
            restore_page(toolkit, p.id)


SOURCE_PAGE = "source:"  # an update source's own page: "source:<id>"
