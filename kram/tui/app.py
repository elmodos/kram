"""The terminal front end's application: the window's layout, who gets a key, the colours (docs/TUI_SPEC.md §5, §6,
§9). It is a view over kram.app, as kram.gtk's window is; the panels' contents come from their own modules.

Who gets a key (§6, T13): Textual hands a key to the focused widget, then to its parents, the screen and the app; a
text field takes printable keys itself, and a modal screen keeps the window under it from its keys. What is left is
one rule, in `check_action`: the window's keys (WINDOW_ACTIONS) work only while no other screen is up and no text
field has the focus. Returning False there also takes them out of the footer. Textual's command palette is off: the
menu (§7.7) has its place, and its key, ctrl+p, is Apply (§6.5). Textual's own app keys are not inherited either
(its ctrl+q is ours, ctrl+c is kept): the Keys dialog lists the window's keys from the bindings, in Kram's words.

The layout follows the terminal (§5.2): from WIDE columns the sidebar and the details are pinned beside and under
the list; below that they slide over it, one at a time. Textual 8 sends the app no Resize when the terminal changes
size (4.0 does), so the switch is made on the resize of the panels' container, `Body`.
"""
import os

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.stylesheet import StylesheetError
from textual.css.tokenizer import TokenError
from textual.screen import Screen
from textual.theme import Theme
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input, Static

from .. import __version__
from ..app import preferences
from ..app.actions import action_defs
from ..app.ports import CANCEL, Button
from ..app.progress import BUSY
from ..i18n import _
from . import loop, user_schemes
from .glyphs import glyphs, is_utf8
from .keymap import KEYS_KEYS, MENU_KEYS, WINDOW_RUN, bindings_key
from .palette import (
    DEFAULT_SCHEME,
    PALETTE_CSS,
    SCHEME_CLASSES,
    THEMES,
    TURBO_ANSI,
    Palette,
    is_ansi,
    prepare,
    role,
    scheme_classes,
    scheme_css,
    scheme_file,
    schemes,
)
from .scheme import SchemeError
from .text_filter import PlainText, plain_text
from .ui_port import TuiUi
from .widgets import KeyFooter, hint

WIDE = 100        # columns: from here on the panels are pinned beside and under the list, below it they slide over it
TALL = 34         # lines: from here on (in a wide terminal) the sidebar also lists every view at its bottom
MIN_SIZE = (40, 12)  # below it only "Make the terminal larger" is shown (§5.3)
SLIDE_WIDTH = 30  # the sidebar slide-over; at most 85% of the width (CSS)
SLIDE_HEIGHT = 11  # the details slide-over; at most 3/5 of the body, so that rows of the list stay in sight
PANELS = ("sidebar", "details")
PINNED = {"both": {"sidebar", "details"}, "sidebar": {"sidebar"}, "details": {"details"}, "none": set()}
# the window's own keys: off while another screen is up or a text field has the focus (the module's docstring)
SCHEME_SOURCE = ("kram-scheme", "")  # the stylesheet source of the scheme in use
WINDOW_ACTIONS = frozenset({"toggle_panel", "find", "back_to_list", "quit", "back", "menu", "keys", "run",
                            "mark_upgrades", "reload_list", "release"})

CSS = PALETTE_CSS + """
/* 16 colours: Textual draws some widgets in colours blended with transparency, which a 16-colour terminal cannot
   show (the footer's words, a checkbox's label vanish): plain theme colours there (T19) */
App:ansi Screen { background: $background; color: $foreground; }
KeyFooter { background: $panel; }
App:ansi KeyFooter { background: transparent; }
ModalScreen { background: $background 50%; }
/* popups' lists (ChoiceList, PopupMenu): in 16 colours a blended separator or disabled item would vanish */
App:ansi OptionList > .option-list--separator { color: $border-blurred; }
App:ansi OptionList > .option-list--option-disabled { color: $foreground; text-style: dim; }
/* in 16 colours a modal screen does not dim (it could only be a solid fill): the window stays in sight under it.
   "$background 0%" stays opaque in ANSI mode */
App:ansi ModalScreen { background: transparent; }
App:ansi Input { background: $background; color: $foreground; }
/* a choice's and a number's field: its own background in high colour (widgets.py), underlined in 16 colours */
App:ansi Choice, App:ansi Stepper { background: transparent; text-style: underline; }
App:ansi Choice:focus, App:ansi Stepper:focus { text-style: reverse; }

/* quiet scrollbars: a thin track in the panel's colour, the thumb as an inactive border */
* { scrollbar-background: $surface; scrollbar-background-hover: $surface; scrollbar-background-active: $surface;
    scrollbar-color: $border-blurred; scrollbar-color-hover: $border; scrollbar-color-active: $accent;
    scrollbar-corner-color: $surface; scrollbar-size: 1 1; }

#top { height: 1; background: $panel; color: $text; padding: 0 1; }
App:ansi #top { background: $background; color: $foreground; }
#body { height: 1fr; layers: base overlay; }

/* a panel has a single line, a modal window a double one, both square (§4.1); the focused panel is in the accent
   colour, the others faint: the text's colour at 30%, as the theme's own border colour vanishes on dark themes. The
   title is a chip (§4.2): the accent's with the focus, a quiet grey one without */
.panel { border: $panel-border $foreground 30%; border-title-color: $text-muted; border-title-background: $boost;
         border-subtitle-color: $text-muted; background: $background; }
.panel:focus-within { border: $panel-border $accent; border-title-color: $background; border-title-background: $accent;
                      border-title-style: bold; border-subtitle-color: $accent; }
/* a search filters the list: the Packages title says so, in the colour of a warning */
.panel.searching, .panel.searching:focus-within { border-title-color: $background; border-title-background: $warning;
                                                  border-title-style: bold; }
App:ansi .panel { border: $panel-border $border-blurred; border-title-color: $border-blurred;
                  border-title-background: transparent; border-subtitle-color: $foreground;
                  border-title-style: reverse; border-subtitle-style: dim; }
App:ansi .panel:focus-within { border: $panel-border $accent; border-title-color: $accent;
                               border-subtitle-color: $accent; border-title-style: bold reverse;
                               border-subtitle-style: none; }
/* the detail tabs that are not the current one, in a focused panel: the title's chip without the focus */
.panel > .details--tab { color: $text-muted; background: $boost; }
App:ansi .panel > .details--tab { color: $border-blurred; background: transparent; text-style: reverse; }
App:ansi .panel.searching, App:ansi .panel.searching:focus-within { border-title-color: $warning;
                                                                    border-title-style: bold reverse; }
.window { border: $window-border $accent; border-title-color: $accent; border-subtitle-color: $accent;
          background: $surface; }
App:ansi .window { background: $background; }

.dialog { width: 90%; max-width: 110; height: auto; max-height: 90%; padding: 0 1; }
.dialog.question, .dialog.path { max-width: 76; }
.dialog .gap { margin-top: 1; }
.dialog.about { max-width: 64; }
.dialog.keys { max-width: 80; }
.dialog.columns { max-width: 60; }
/* the wait dialog as wide as its line (and the Quit button), no wider than the screen */
.dialog.wait { width: auto; min-width: 30; max-width: 90%; padding: 0 2; }
/* modal windows in the middle of the screen (the question and path dialogs of step 1.1 were left at the top left) */
QuestionDialog, PathDialog, AboutDialog, KeysDialog { align: center middle; }
.keys #keys-list { height: auto; max-height: 100%; background: $surface; }
App:ansi .keys #keys-list { background: $background; }

/* the menu (§7.7): the menus on the left, a rule, the entries; the status line under both. At the top left, under
   the top line, where a GUI's menu bar drops its menus */
MenuPopup { align: left top; }
.menu { width: auto; height: auto; max-height: 90%; margin-top: 1; }
.menu #menu-columns { width: auto; height: auto; }
.menu OptionList { height: auto; border: none; padding: 0 1; background: $surface; }
.menu #menu-titles { border-right: $panel-border $border-blurred; padding: 0 1 0 1; }
.menu #menu-entries { max-height: 100%; }
.menu #menu-status { height: 3; border-top: $panel-border $border-blurred; padding: 0 1; color: $text-muted;
                     width: 100%; }
App:ansi .menu OptionList { background: $background; }
App:ansi .menu #menu-status { color: $foreground; text-style: dim; }
.dialog .note { color: $text-muted; }
App:ansi .dialog .note { color: $foreground; text-style: dim; }
.dialog .details { height: auto; max-height: 10; margin-top: 1; }
.dialog .buttons { height: 1; align-horizontal: right; margin-top: 1; }
.dialog Button { margin-left: 2; }
/* buttons in groups (ButtonBar): a line per group when they do not fit on one */
.dialog .buttons > Horizontal { width: auto; height: 1; }
.dialog .buttons.-stacked { layout: vertical; height: auto; }
.dialog .buttons.-stacked > Horizontal { width: 100%; align-horizontal: right; }
/* a text field: one line, no border, the window's background (§4.3) */
.dialog Input { border: none; height: 1; padding: 0; background: $surface; }
App:ansi .dialog Input { background: $background; }
/* a dialog's table (kram.tui.table): the window's background; a line-drawn widget left transparent shows the
   screen's dimmed one instead */
.dialog Table { background: $surface; }
App:ansi .dialog Table { background: $background; }

#sidebar { height: 1fr; }
#main { width: 1fr; }
#packages { height: 1fr; }
#views { height: auto; border-top: $panel-border $border-blurred; color: $text-muted; display: none; }
App:ansi #views { color: $foreground; }
#body.tall #views { display: block; }
.hidden { display: none; }
/* a narrow terminal: the panels slide over the list instead of taking room from it */
#body.narrow #sidebar { layer: overlay; position: absolute; max-width: 85%; }
#body.narrow #details { layer: overlay; dock: bottom; width: 100%; }

/* the search (§7.6): at the top, under the top line, which keeps showing the list's filter and count */
.dialog.search { max-width: 84; margin-top: 1; }
.search #search-status { height: 1; color: $text-muted; }
App:ansi .search #search-status { color: $foreground; text-style: dim; }
.search History, .search History:focus { height: auto; max-height: 8; border: none; padding: 0;
                                         border-top: $panel-border $border-blurred; background: $surface; }
App:ansi .search History, App:ansi .search History:focus { background: $background; }

/* the progress of a helper request (§10.2): the bars as wide as the dialog (Textual's own bar is 32 cells), with
   their labels above them */
ProgressDialog, LogDialog { align: center middle; }
.dialog.progress ProgressBar { width: 100%; height: 1; }
.dialog.progress ProgressBar Bar { width: 1fr; }
.dialog.progress .bar-label { margin-top: 1; height: 1; }
.dialog.progress #log { height: 10; scrollbar-size-horizontal: 0; }  /* a bar coming with a long line would
                                                                           hide the last one */
/* what scrolls in a dialog (the progress log, the changes to apply) is in a frame, as a panel: the frame says
   which has the focus */
.dialog.progress #log, .dialog.apply #apply-scroll {
    margin-top: 1; padding: 0 1; background: $surface; border: $panel-border $foreground 30%; }
.dialog.progress #log:focus, .dialog.apply #apply-scroll:focus {
    border: $panel-border $accent; background-tint: transparent; }
App:ansi .dialog.progress #log, App:ansi .dialog.apply #apply-scroll {
    background: $background; border: $panel-border $border-blurred; }
App:ansi .dialog.progress #log:focus, App:ansi .dialog.apply #apply-scroll:focus {
    border: $panel-border $accent; }
.dialog.progress #details { margin-top: 1; }
.dialog.progress #log { margin-top: 0; }  /* right under its Details line */
/* a short terminal: no empty lines, so that the buttons stay in */
.dialog.progress.-short .bar-label, .dialog.progress.-short #details, .dialog.progress.-short .gap,
.dialog.progress.-short .buttons, .dialog.apply.-short #apply-scroll, .dialog.apply.-short #download-only,
.dialog.apply.-short .buttons { margin-top: 0; }

TooSmall { align: center middle; }
TooSmall > Static { width: 100%; height: auto; }
"""


class Body(Horizontal):
    """The panels' room. Its resize switches the layout (the module's docstring)."""

    def on_resize(self) -> None:
        self.app.apply_layout()


# feature: WINDOW_ROOT_INDICATOR
def root_badge(note: bool) -> list[Text]:
    """The ROOT badge of the top line (§5.4, §11.2), with its note or without."""
    # TRANSLATORS: the badge on the top line of the terminal front end when it runs as root
    badge = [Text(" " + _("ROOT") + " ", role("badge", bar=True))]
    return badge + [Text(_("changes need no password"), role("muted", bar=True))] if note else badge


def top_line_text(left: Text, right: list[Text], root: bool, width: int) -> Text:
    """The top line: "Kram TUI vX.Y.Z", `left` (the window's status or a message), and on the right the ROOT badge
    when `root`, then the `right` parts; what does not fit is dropped from the right, the badge's note and the badge
    last."""
    line = Text()
    line.append(f"Kram TUI v{__version__}", "bold")
    if left:
        line.append("  ")
        line.append_text(left)

    def fits(parts: list[Text]) -> bool:
        return line.cell_len + sum(p.cell_len + 2 for p in parts) <= width
    right = (root_badge(True) if root else []) + list(right)
    while right and not fits(right):
        if len(right) == 2 and root:
            right = root_badge(False)
        else:
            right.pop()
    if right:
        gap = width - line.cell_len - sum(p.cell_len for p in right) - 2 * (len(right) - 1)
        line.append(" " * gap)
        for i, part in enumerate(right):
            line.append("  " if i else "")
            line.append_text(part)
    else:
        line.truncate(width, overflow="ellipsis")
    return line


class TopLine(Static):
    """The top line (§5.4): "Kram TUI vX.Y.Z", the window's status (the filter, its rows, the marks; or what Kram is doing)
    or a transient message over it (the Ui port's `status`), and on the right what is wrong with the catalog and its
    age. What does not fit is dropped from the right."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.message = ""
        self.status = Text()
        self.chip: tuple[int, int] | None = None
        self.right: list[Text] = []
        self.root = False  # Kram runs as root: the ROOT badge (§5.4, §11.2)
        self._timer: Timer | None = None

    def set_status(self, status: str | Text, chip: tuple[int, int] | None = None) -> None:
        """`chip`: where the marks' chip is in `status` (WINDOW_APPLY_CHIP)."""
        self.status = Text(status) if isinstance(status, str) else status
        self.chip = chip
        self.refresh()

    def set_right(self, parts: list[Text]) -> None:
        self.right = parts
        self.refresh()

    def set_root(self, on: bool) -> None:
        self.root = on
        self.refresh()

    def show_message(self, text: str, timeout_ms: int = 0) -> None:
        """`text` until the next one, or for `timeout_ms`."""
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.message = text
        if timeout_ms > 0 and text:
            self._timer = self.set_timer(timeout_ms / 1000, lambda: self.show_message(""))
        self.refresh()

    def render(self) -> Text:
        return top_line_text(Text(self.message) if self.message else self.status, self.right, self.root, self.size.width)

    def on_click(self, event) -> None:
        """A click on the marks' chip applies them (WINDOW_APPLY_CHIP), as its key does."""
        if self.chip is None or self.message:
            return
        x = event.x - self.styles.padding.left - cell_len(f"Kram TUI v{__version__}  ")  # where the status starts
        if self.chip[0] <= x < self.chip[1]:
            event.stop()
            self.app.action_run("apply")


class TooSmall(Screen):
    """Only "Make the terminal larger" and the quit key (§5.3). The window under it stays as it was."""

    BINDINGS = [Binding("q,ctrl+q", "quit_kram", show=False)]

    def compose(self) -> ComposeResult:
        size = f"{MIN_SIZE[0]}{self.app.glyphs.times}{MIN_SIZE[1]}"
        text = Text(_("Make the terminal larger: Kram needs {size}").format(size=size) + "\n\n", justify="center")
        text.append_text(hint(("q", _("quit"))))
        yield Static(text)

    def on_resize(self) -> None:
        self.app.apply_layout()

    def action_quit_kram(self) -> None:
        self.app.request_quit()


# feature-partial: WINDOW_HEADER_BUTTONS -- keys, not buttons: f5, a, U and the menu
def _window_bindings() -> list[Binding]:
    """The window's keys (§6.5): the panels, the search, the menu, the keys; the actions of kram.tui.keymap with
    their labels in the GUIs' menus, for the Keys dialog (shown in the footer: the panels, the search, the menu,
    quitting)."""
    labels = {d.id: d.label for d in action_defs()}
    return [
        Binding("g", "toggle_panel('sidebar')", _("Sidebar")),
        Binding("d", "toggle_panel('details')", _("Details")),
        Binding(bindings_key("find"), "find", _("Search")),
        Binding(",".join(MENU_KEYS), "menu", _("Menu")),
        Binding(",".join(KEYS_KEYS), "keys", _("Keys")),
        Binding("escape", "back_to_list", _("Focus the list"), show=False),
        Binding(bindings_key("back"), "back", labels["back"], show=False),
        # with advisories, the list of Edit → Mark Upgrades first (§7.5.2)
        Binding(bindings_key("mark_upgrades"), "mark_upgrades", labels["mark_upgrades"]),
        # while an update source is on, the list of the GUIs' Reload arrow first
        Binding(bindings_key("reload"), "reload_list", labels["reload"]),
        # in the footer: Reload always, Mark All Upgrades and Apply while they are on (KramApp.footer_shows)
        *[Binding(bindings_key(a), f"run('{a}')", labels[a], show=a == "apply")
          for a in WINDOW_RUN if a not in ("mark_upgrades", "reload")],
        Binding(bindings_key("quit"), "quit", _("Quit")),
        # the Fedora N dialog, while the top line says a new release is out (§5.4)
        Binding("r", "release", _("A new Fedora release"), show=False),
        # Textual's own: says how to quit, instead of quitting at a reflex ctrl+c
        Binding("ctrl+c", "help_quit", show=False, system=True),
    ]


_SCHEME_CSS_FAILED = "Textual cannot use this scheme's [textual] variables"


class KramApp(App, inherit_bindings=False):
    CSS = CSS
    BINDINGS = _window_bindings()
    ENABLE_COMMAND_PALETTE = False  # the module's docstring

    def __init__(self, upgradable: bool = False, file: str | None = None):
        self.change_failed = False  # the last change ended with an error (exit_status)
        self.utf8 = is_utf8()
        self.glyphs = glyphs(self.utf8)  # before Textual's own init, which reads the CSS variables
        # NO_COLOR: the default scheme, whatever was saved; `role` drops the colours of the roles (§9.6)
        no_colour = os.environ.get("NO_COLOR") is not None
        scheme = DEFAULT_SCHEME if no_colour else preferences.value(preferences.TUI_SCHEME)
        self._scheme_error = ""
        self._user_theme = None
        if scheme not in {theme.name for theme in THEMES}:  # a user's file: read now, the default scheme if it fails
            try:
                self._user_theme = prepare(scheme)
            except SchemeError as e:
                self._scheme_error, scheme = str(e), DEFAULT_SCHEME
        # with NO_COLOR Textual picks its colour filter by `ansi_color` here, once: the 16-colour one drops colours
        # and keeps the rest, the other one would turn everything grey
        super().__init__(ansi_color=is_ansi(scheme))
        self.upgradable, self.file = upgradable, file  # `kram-tui --upgradable` / `kram-tui FILE.rpm` (§15.2)
        self._scheme = scheme
        self.narrow: bool | None = None  # None until the first layout
        self.pinned = {name: name in PINNED[preferences.value(preferences.TUI_PINNED)] for name in PANELS}
        self.ui = TuiUi(self, self.show_status)
        self.quitting = False  # the quit question is up: a second q does not ask again
        for theme in THEMES:
            self.register_theme(theme)
        if self._user_theme is not None:
            self.register_theme(self._user_theme)
        self.main = self.make_main()

    def make_main(self):
        """The main window; it needs the Ui port and the glyphs set above. None in the installer alone
        (kram.tui.installer)."""
        from .window import MainWindow
        return MainWindow(self)

    def get_css_variables(self) -> dict[str, str]:
        # the border types: box drawing, or plain ASCII where the terminal is not UTF-8 (§9.6)
        # SCHEME_CSS names Turbo's colours as variables, whatever the scheme: a theme that is not Turbo's has the
        # 16-colour ones, its rules never matching
        return {**{f"tv-{name}": colour for name, colour in TURBO_ANSI.items()}, **super().get_css_variables(),
                "panel-border": self.glyphs.panel_border, "window-border": self.glyphs.modal_border}

    def compose(self) -> ComposeResult:
        yield Palette()
        yield TopLine(id="top")
        with Body(id="body"):
            yield self.main.sidebar
            with Vertical(id="main"):
                with Vertical(id="packages", classes="panel"):
                    yield self.main.list
                    yield self.main.source_pane
                yield self.main.details
        yield KeyFooter()

    def on_mount(self) -> None:
        loop.attach(self)
        self.theme_changed_signal.subscribe(self, self._theme_changed)
        self.set_scheme(self._scheme, save=False)
        if self._scheme_error:  # the saved scheme's file could not be read: the default scheme is on
            self.show_status(self._scheme_error, 8000)
        preferences.watch(self._pref_changed)
        self.window.query_one("#packages").border_title = _("Packages")
        self.refresh_colours()
        self.window.query_one("#list").focus()
        self.apply_layout()
        self.main.start()

    def on_unmount(self) -> None:
        preferences.unwatch(self._pref_changed)
        if self.main is not None:
            self.main.detach()

    def _pref_changed(self, key: str) -> None:
        """The scheme restored to its default (Settings File): shown at once. NO_COLOR keeps the default scheme."""
        if key == preferences.TUI_SCHEME and os.environ.get("NO_COLOR") is None:
            if preferences.value(key) != self._scheme:
                self.set_scheme(preferences.value(key), save=False)

    @property
    def window(self) -> Screen:
        """The window's screen, under whatever is up: `App.query_one` would search only the screen on top."""
        return self.screen_stack[0]

    # ---------------------------------------------------------------- colours

    @property
    def scheme(self) -> str:
        return self._scheme

    def set_scheme(self, name: str, save: bool = True) -> bool:
        """A colour scheme (palette.schemes), at once: no restart. `save` False for a preview. A scheme from a file is
        read now; if that fails the scheme before stays, the error is shown on the top line, and the answer is False."""
        try:
            theme = prepare(name)
        except SchemeError as e:
            self.show_status(str(e), 8000)
            return False
        self.register_theme(theme)  # again: the file may have changed
        before, self._scheme = self._scheme, name
        try:
            self._apply_scheme(name)
        except (StylesheetError, TokenError) as e:
            # what the file check could not foresee: Textual cannot read the CSS with this scheme's variables. The
            # scheme before stays (at the start, the default one) and the top line says why, rather than a stop
            fallback = before if before != name else DEFAULT_SCHEME
            if fallback == name:
                raise
            self._scheme = fallback
            self._apply_scheme(fallback)
            self.show_status(f"{user_schemes.file_id(name)}.toml: {_SCHEME_CSS_FAILED} ({type(e).__name__})", 8000)
            return False
        if save:
            preferences.set_value(preferences.TUI_SCHEME, name)
        return True

    def _apply_scheme(self, name: str) -> None:
        self.use_scheme_css(name)
        self.theme = name
        # Textual applies the new theme's CSS on its next turn, its colour filter at once: a frame drawn in between
        # (the window under the Colours preview) had a 16-colour scheme's colours under the true-colour filter,
        # which failed on them. The CSS now, before any frame. `refresh_css` lays out the screen on top before it
        # restyles the screens under it: the window under a dialog is drawn there with the old scheme's styles, and
        # the true-colour filter failed on a 16-colour scheme's dim text (opening Colours… in a true-colour scheme).
        # No filter until every screen has the new styles: without it nothing fails, whatever the colours
        self.ansi_color = True
        self.refresh_css(animate=False)
        # Textual before 8.2 turns ANSI colours on only for its own ANSI theme, none of ours
        self.ansi_color = is_ansi(name)
        if not self.ansi_color:
            # that pass matched the `App:ansi` rules (the 16-colour cursors, reverse and underlined); Textual's own
            # pass after a theme change drops them, but none follows the scheme picked again (Enter in Colours…)
            self.refresh_css(animate=False)

    def use_scheme_css(self, theme_name: str) -> None:
        """The scheme's own rules (palette.scheme_css) are the app's stylesheet's source of their own, which the next
        scheme replaces: they are read by `refresh_css`, which follows every change of the theme."""
        self.stylesheet.add_source(scheme_css(theme_name), read_from=SCHEME_SOURCE, tie_breaker=1)
        self.use_text_filter(theme_name)

    def use_text_filter(self, theme_name: str) -> None:
        """A scheme without bold or underlines (its file says so) has them filtered off everything drawn. Not with
        NO_COLOR, where they are all that is left to tell things apart (§9.6)."""
        self._filters = [f for f in self._filters if not isinstance(f, PlainText)]
        scheme = scheme_file(theme_name)
        if scheme is not None and not (scheme.bold and scheme.underline) and not self.no_color:
            self._filters.append(plain_text(scheme.bold, scheme.underline))

    def watch_theme(self, theme_name: str) -> None:
        """Right after Textual's own watcher, which before Textual 8.2 turns ANSI colours off for every theme but its
        own ANSI one: ours need them on before the next frame. A frame drawn in between, with ANSI colours in the theme and Textual's
        filters for true colour, stopped the app (a scheme picked in Textual's command palette)."""
        self.ansi_color = is_ansi(theme_name)
        self.use_scheme_css(theme_name)
        own = scheme_classes(theme_name)
        for name in {*SCHEME_CLASSES, *(c for c in self.classes if c.startswith("-user-")), *own}:
            self.set_class(name in own, name)

    def _theme_changed(self, theme: Theme) -> None:
        if theme.name != self.theme:
            # a late signal: Textual publishes on its next turn, and the theme changed again since (the Colours
            # preview steps through schemes); taking it as a change made elsewhere put the stale scheme back
            return
        if theme.name != self._scheme:  # changed elsewhere (Textual's command palette, off now; App.theme set)
            self._scheme = theme.name
            if theme.name in {value for value, _label in schemes()}:
                preferences.set_value(preferences.TUI_SCHEME, theme.name)
        if self.ansi_color != is_ansi(theme.name):
            self.ansi_color = is_ansi(theme.name)
            self.refresh_css()
        self.call_after_refresh(self.refresh_colours)

    def refresh_colours(self) -> None:
        """Draw again what took its colours from `role` in Python: the hints, every widget's text."""
        if self.main is not None:
            self.main.show_packages_hint()
        for screen in self.screen_stack:
            for widget in screen.query("*"):
                refresh = getattr(widget, "refresh_colours", None)
                if callable(refresh):
                    refresh()
                widget.refresh()

    # ---------------------------------------------------------------- the top line

    @property
    def top_line(self) -> TopLine:
        return self.window.query_one(TopLine)

    def show_status(self, text: str, timeout_ms: int = 0) -> None:
        self.top_line.show_message(text, timeout_ms)

    # ---------------------------------------------------------------- the panels

    def panel(self, name: str) -> Widget:
        return self.window.query_one(f"#{name}")

    @property
    def list_widget(self) -> Widget:
        """The package list, or the update source's page shown in its place."""
        pane = self.main.source_pane if self.main is not None else None
        return pane if pane is not None and pane.display else self.window.query_one("#list")

    def focus_target(self, name: str) -> Widget:
        return self.window.query_one(f"#{name}-body")

    def has_focus_in(self, name: str) -> bool:
        node = self.window.focused
        panel = self.panel(name)
        while node is not None:
            if node is panel:
                return True
            node = node.parent
        return False

    def shown_panels(self) -> list[str]:
        return [name for name in PANELS if not self.panel(name).has_class("hidden")]

    def is_too_small(self) -> bool:
        width, height = self.size
        return width < MIN_SIZE[0] or height < MIN_SIZE[1]

    def apply_layout(self) -> None:
        """Wide: the pinned panels are shown. Narrow: none, except the one that has the focus, as the slide-over.
        From narrow to wide an open slide-over stays as a pinned panel."""
        too_small = self.is_too_small()
        if isinstance(self.screen, TooSmall):
            if not too_small:
                self.pop_screen()
            return
        if too_small:
            self.push_screen(TooSmall())
            return
        width, height = self.size
        narrow = width < WIDE
        body = self.window.query_one(Body)
        body.set_class(not narrow and height >= TALL, "tall")
        sidebar, details = self.panel("sidebar"), self.panel("details")
        sidebar.styles.width = SLIDE_WIDTH if narrow else preferences.value(preferences.TUI_SIDEBAR_WIDTH)
        details.styles.height = self.slide_height() if narrow else preferences.value(preferences.TUI_DETAILS_HEIGHT)
        if narrow == self.narrow:
            self.update_list_inset()
            return
        self.narrow = narrow
        body.set_class(narrow, "narrow")
        pinned = dict(self.pinned)
        for name in PANELS:
            focused = self.has_focus_in(name)
            if not narrow and focused:
                pinned[name] = True
            self.panel(name).set_class(not focused if narrow else not pinned[name], "hidden")
        self.set_pinned(pinned)
        self.update_list_inset()

    def update_list_inset(self) -> None:
        """The details slide-over covers the bottom of the list: the cursor keeps out from under it (§7.3.9). The
        list's bottom border is under it too, so it covers one line fewer of the rows."""
        open_ = self.narrow and not self.panel("details").has_class("hidden")
        self.main.list.bottom_inset = self.slide_height() - 1 if open_ else 0

    def slide_height(self) -> int:
        return max(3, min(SLIDE_HEIGHT, self.window.query_one(Body).size.height * 3 // 5))

    def set_pinned(self, pinned: dict[str, bool]) -> None:
        if pinned == self.pinned:
            return
        self.pinned = pinned
        shown = {name for name, on in pinned.items() if on}
        preferences.set_value(preferences.TUI_PINNED, next(k for k, v in PINNED.items() if v == shown))

    def action_toggle_panel(self, name: str) -> None:
        """Not focused: show the panel (pinned, or as the one slide-over) and focus it. Focused: hide it and go back
        to the list; in a wide terminal that unpins it (§6.4, T6)."""
        panel = self.panel(name)
        if self.has_focus_in(name):
            self.list_widget.focus()
            panel.add_class("hidden")
            if not self.narrow:
                self.set_pinned({**self.pinned, name: False})
            self.update_list_inset()
            return
        if self.narrow:
            for other in PANELS:
                self.panel(other).add_class("hidden")
        else:
            self.set_pinned({**self.pinned, name: True})
        panel.remove_class("hidden")
        self.focus_target(name).focus()
        self.update_list_inset()

    # feature: WINDOW_PANES_SAVED
    def action_resize_panel(self, name: str, step: int) -> None:
        """`<` `>` in a pinned panel (WINDOW_PANES_SAVED): the sidebar narrower or wider, the details lower or higher,
        saved at once (§13.3). The list keeps room for its header and a few rows; a slide-over keeps its size."""
        if self.narrow:
            return
        key = preferences.TUI_SIDEBAR_WIDTH if name == "sidebar" else preferences.TUI_DETAILS_HEIGHT
        self.set_panel_size(name, preferences.value(key) + step)

    # feature: WINDOW_PANES_SAVED
    def set_panel_size(self, name: str, size: int, save: bool = True) -> None:
        """A pinned panel's size, clamped: from `<` `>`, or from its border dragged with the mouse (kram.tui.resize),
        which shows each step at once (`save` False) and saves where the button is let go."""
        if self.narrow:
            return
        key = preferences.TUI_SIDEBAR_WIDTH if name == "sidebar" else preferences.TUI_DETAILS_HEIGHT
        low, high = preferences.pref(key).range
        body = self.window.query_one(Body).size
        high = min(high, body.width // 2 if name == "sidebar" else body.height - 6)
        size = max(low, min(high, size))
        if not save:
            styles = self.panel(name).styles
            if name == "sidebar":
                styles.width = size
            else:
                styles.height = size
            return
        preferences.set_value(key, size)
        self.apply_layout()

    def action_find(self) -> None:
        """`/`, ctrl+f: the search dialog (§7.6)."""
        self.main.find()

    def action_back_to_list(self) -> None:
        self.list_widget.focus()

    def action_back(self) -> None:
        """alt+←: the package before the last link followed (§6.5)."""
        self.main.browser.go_back()

    def action_run(self, action_id: str) -> None:
        """A key of kram.tui.keymap: what the menu's entry does (MainWindow.run_action)."""
        self.main.run_action(action_id)

    def action_reload_list(self) -> None:
        """F5, ctrl+r: Reload, or with an update source on its list (MainWindow.reload_list)."""
        self.main.reload_list()

    def action_mark_upgrades(self) -> None:
        """`U`, ctrl+u: all upgrades, or by advisory kind (MainWindow.mark_upgrades)."""
        self.main.mark_upgrades()

    def action_release(self) -> None:
        """`r`: the Fedora N dialog (§10.12)."""
        self.main.open_upgrade()

    def action_menu(self) -> None:
        """`m`, `f9`: the menu popup (§7.7.1)."""
        from .menu import MenuPopup, run_result
        self.push_screen(MenuPopup(self.main), run_result)

    def action_keys(self) -> None:
        """`?`, `f1`: the keys of the focused panel and the window (§10.20)."""
        from .dialogs.keys import KeysDialog, key_sections
        from .sidebar import view_label
        focused = self.window.focused
        panel = next((n for n in (focused.ancestors_with_self if focused else ()) if n.has_class("panel")), None)
        # the Packages panel's title says what is searched meanwhile
        scope = (_("Packages") if panel.id == "packages" else _("Details") if panel.id == "details"
                 else view_label(panel.model.current_view) if panel.id == "sidebar"
                 else str(panel.border_title or "")) if panel is not None else ""
        self.push_screen(KeysDialog(key_sections(self.window, scope, self.glyphs)))

    def list_focused(self) -> None:
        """Focus moved to the list (Esc, Tab, a click): a slide-over closes, a pinned panel stays."""
        if self.narrow:
            for name in PANELS:
                self.panel(name).add_class("hidden")
            self.update_list_inset()

    # ---------------------------------------------------------------- who gets a key

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """The window's keys belong to the window (the module's docstring). Under the small-terminal screen nothing
        else reacts either, Textual's command palette included."""
        if action in WINDOW_ACTIONS and (len(self.screen_stack) > 1 or isinstance(self.focused, Input)):
            return False
        if action == "release" and (self.main is None or self.main.releases.target() is None):
            return False  # only while the top line offers it
        if action == "command_palette" and isinstance(self.screen, TooSmall):
            return False
        return True

    # the footer's actions that it shows only while they are on: Apply with marks, Mark All Upgrades with upgrades
    FOOTER_WHILE_ON = {"run('apply')": "apply", "mark_upgrades": "mark_upgrades"}

    def footer_shows(self, action: str) -> bool:
        """Whether the footer shows a binding of the window that check_action lets through. Apply and Mark All
        Upgrades are left out while they are off; their keys still work and say on the top line why nothing
        happens (MainWindow.run_action)."""
        action_id = self.FOOTER_WHILE_ON.get(action)
        return action_id is None or self.main is None or self.main.action_enabled(action_id)

    def on_paste(self, event: events.Paste) -> None:
        """A paste the focused widget left to the window: the path of a package file opens the installer
        (MainWindow.paste, INSTALL_FILE_DROP). Not while another screen is up: its text fields take their pastes."""
        if self.main is None or len(self.screen_stack) > 1 or isinstance(self.focused, Input):
            return
        if self.main.paste(event.text):
            event.stop()

    # ---------------------------------------------------------------- quitting

    # feature: START_EXIT_STATUS
    def exit_status(self) -> int:
        """`kram-tui`'s (§15.2): 1 when the last catalog load or the last change failed."""
        return int(self.change_failed or self.main.browser.load_failed)

    def change_over(self, dialog) -> None:
        """A run's progress dialog (kram.tui.dialogs.progress) has closed. Only what changes packages counts, not a
        Reload or a check for updates, and a cancelled change leaves the outcome of the one before."""
        if dialog.progress.shows_rpm and dialog.outcome is not None:
            self.change_failed = not dialog.outcome

    async def action_quit(self) -> None:
        self.request_quit()

    # feature: WINDOW_CLOSE_PENDING
    def request_quit(self) -> None:
        """Quit (§10.19), as the GUIs close their window: Browser.can_close. With nothing pending Kram quits at
        once; with marks not applied it asks, Cancel focused, unless the setting says not to (§13.2); while a
        transaction runs it does not quit, and says why."""
        if self.quitting:
            return

        def answered(ok: bool) -> None:
            self.quitting = False
            if ok:
                self.main.shutdown()
                self.exit(return_code=self.exit_status())
            elif self.main.browser.busy():
                self.show_status(_(BUSY), 4000)
        self.quitting = True
        self.main.browser.can_close(answered, confirm=preferences.value(preferences.TUI_CONFIRM_QUIT),
                                    buttons=(Button("yes", _("Quit"), "destructive"), CANCEL), default="cancel")
