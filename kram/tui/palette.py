"""Every colour of the terminal front end, by role (docs/TUI_SPEC.md §9), and the colour schemes.

No colour is written anywhere else, and every scheme is a theme of Kram's own (THEMES), none of Textual's built-in
ones. Widgets' CSS uses theme variables; text drawn in Python asks `role(name)`, which
reads the style of that role from the hidden `Palette` widget, so a scheme change reaches it as soon as Textual has
applied the new CSS. Two rule sets: high-colour themes take the theme variables as they are; 16-colour schemes
(Textual's `App:ansi`) use only what such a terminal has, its 16 colours, its own foreground and background, bold,
dim, reverse and underline: nothing blended with transparency, which shows there as a solid fill or not at all.

The rules live in `PALETTE_CSS`, which the app puts in its own CSS: a widget's DEFAULT_CSS is scoped to that widget,
and Textual prefixes a rule starting with `App:ansi` there with the widget's name, so it never matches.
"""
from contextvars import ContextVar
from pathlib import Path

from rich.color import Color as RichColor
from rich.style import Style
from textual.strip import Strip
from textual.theme import Theme
from textual.widget import Widget

from ..app import preferences
from . import user_schemes
from .glyphs import glyphs
from .scheme import ROLES as scheme_roles
from .scheme import Scheme, SchemeError, builtin
from .scheme_css import SURFACES as SURFACE_PREFIXES
from .scheme_css import generate
from .scheme_theme import colours as scheme_colours
from .scheme_theme import theme as scheme_theme
from .shadow import install as install_shadow

ROLES = ("muted", "rule", "key", "current", "header", "cursor", "cursor-blurred", "upgradable", "installed", "ok",
         "marked", "info", "danger", "badge", "frame", "frame-focus", "tint-marked", "tint-danger", "shortcut")
# the roles a surface of its own may colour differently (scheme.ROLES), and the surfaces: the window, the top line and
# the footer, a dialog, a menu, the settings window, the three panels. A scheme from a file (Turbo) says every role for
# every surface, `role(name, surface=...)`: "role--<prefix><name>" in SCHEME_CSS; the other schemes have the window's
# roles on all of them
SURFACE_ROLES = scheme_roles
SURFACES = tuple(SURFACE_PREFIXES)

PALETTE_CSS = """
Palette > .role--muted { color: $text-muted; }
Palette > .role--rule { color: $border-blurred; }
Palette > .role--key { color: $accent; text-style: bold; }
Palette > .role--current { text-style: reverse bold; }
Palette > .role--header { color: $text-muted; text-style: bold; }
Palette > .role--cursor { background: $block-cursor-background; color: $block-cursor-foreground;
                          text-style: $block-cursor-text-style; }
Palette > .role--cursor-blurred { background: $block-cursor-blurred-background;
                                  color: $block-cursor-blurred-foreground; }
Palette > .role--upgradable { color: $warning; }
Palette > .role--installed { color: $success; }
Palette > .role--ok { color: $success; }
Palette > .role--marked { color: $accent; text-style: bold; }
Palette > .role--info { color: $primary; text-style: bold; }
Palette > .role--danger { color: $error; text-style: bold; }
Palette > .role--badge { color: $error; text-style: reverse bold; }
/* the theme's own border colour vanishes on dark themes: the text's colour, faint */
Palette > .role--frame { color: $foreground 30%; }
Palette > .role--frame-focus { color: $accent; }
/* the key at the right of a menu entry: muted, but its own role, so a scheme can colour it (Turbo: red) */
Palette > .role--shortcut { color: $text-muted; }
/* a marked row's background in high colour (§7.3.5): the mark's colour, blended with the background by the theme
   itself (a colour with transparency would come out solid here). 16 colours have no tint: the glyph and the name
   take the mark's colour instead, which the list does without these roles */
Palette > .role--tint-marked { background: $accent-muted; }
Palette > .role--tint-danger { background: $error-muted; }

App:ansi Palette > .role--muted { color: $foreground; text-style: dim; }
App:ansi Palette > .role--key { color: $warning; text-style: bold; }
App:ansi Palette > .role--header { color: $foreground; text-style: bold dim; }
App:ansi Palette > .role--cursor { background: $background; color: $foreground; text-style: reverse bold; }
App:ansi Palette > .role--cursor-blurred { background: $background; color: $foreground; text-style: underline; }
App:ansi Palette > .role--frame { color: $border-blurred; }
App:ansi Palette > .role--shortcut { color: $foreground; text-style: dim; }
"""


class Palette(Widget):
    """Holds the roles as component classes; never shown. The app has exactly one."""

    COMPONENT_CLASSES = {f"role--{r}" for r in ROLES} | {f"role--{prefix}{r}" for prefix in SURFACE_PREFIXES.values()
                                                         for r in SURFACE_ROLES}
    DEFAULT_CSS = "Palette { display: none; }"

    def on_mount(self) -> None:
        global _palette
        _palette = self

    def on_unmount(self) -> None:
        global _palette
        if _palette is self:
            _palette = None


_palette: Palette | None = None
# the roles of one scheme, resolved beforehand: what `role` answers while no palette is mounted (`use_roles`)
_static: "Roles | None" = None


class Roles:
    """Every role's style in one scheme, taken from a running app (`Roles.taken`): lets the functions that draw run
    without an app, in tests, with the scheme's real colours. By (role, surface)."""

    def __init__(self, scheme: str, ansi: bool, styles: dict[tuple[str, str], Style]):
        self.scheme, self.ansi, self.styles = scheme, ansi, styles

    @classmethod
    def taken(cls) -> "Roles":
        """From the mounted palette, as it is now."""
        palette = _palette
        if palette is None:
            raise RuntimeError("no palette mounted")
        styles = {(name, "core"): role(name) for name in ROLES}
        styles.update({(name, surface): role(name, surface=surface) for surface in SURFACES[1:]
                       for name in SURFACE_ROLES})
        return cls(palette.app.theme, palette.app.ansi_color, styles)


def use_roles(roles: Roles | None) -> None:
    """What `role` answers while no palette is mounted; None: plain styles again."""
    global _static
    _static = roles


# the surface the widget being drawn is on (kram's widgets are drawn by `Widget.render_lines`, patched below to say it)
_surface: ContextVar[str] = ContextVar("kram_surface", default="core")
_PANELS = ("sidebar", "packages", "details")


def surface_of(widget: Widget) -> str:
    """The surface a widget is on, by what holds it: a dialog, a menu, the settings window, the top line or the
    footer, a panel. Found once, when the widget is first drawn."""
    found = widget.__dict__.get("_kram_surface")
    if found is None:
        found = "core"
        for node in widget.ancestors_with_self:
            kind = type(node).__name__
            if kind in ("KeyFooter",) or node.id == "top":
                found = "bars"
            elif node.has_class("menu") or kind in ("PopupMenu", "ChoiceList"):
                found = "menu"
            elif node.has_class("window") and type(node.screen).__name__ == "SettingsScreen":
                found = "settings"
            elif node.has_class("dialog"):
                found = "dialog"
            elif node.has_class("panel") and node.id in _PANELS:
                found = f"panel.{node.id}"
            else:
                continue
            break
        widget.__dict__["_kram_surface"] = found
    return found


_render_lines = Widget.render_lines


def _render_lines_on_a_surface(self, crop):
    token = _surface.set(surface_of(self))
    try:
        return _render_lines(self, crop)
    finally:
        _surface.reset(token)


Widget.render_lines = _render_lines_on_a_surface


def role(name: str, bar: bool = False, surface: str | None = None) -> Style:
    """The text style of a colour role in the current scheme; plain until the palette is mounted and styled. With
    NO_COLOR only the role's bold, dim, reverse and underline are left (§9.6). `surface`: where the text is drawn (SURFACES),
    which a scheme from a file may colour differently; none given, the surface of the widget being drawn, the window's
    if there is none. `bar`: the top line or the footer."""
    if name not in ROLES:
        raise KeyError(name)
    surface = "bars" if bar else surface or _surface.get()
    palette = _palette
    if palette is None:
        if _static is None:
            return Style()
        return _static.styles.get((name, surface)) or _static.styles[(name, "core")]
    component = f"role--{name}"
    if surface != "core" and name in SURFACE_ROLES:
        component = f"role--{SURFACE_PREFIXES[surface]}{name}"
    try:
        style = palette.get_component_rich_style(component, partial=True)
    except KeyError:  # not styled yet
        return Style()
    if not palette.app.ansi_color:
        style = _blended(palette, component, style)
    else:
        style = _without_default(style)
    return style.without_color if palette.app.no_color else style


def dialog_role(name: str, bar: bool = False) -> Style:
    """`role` for the text of a dialog (a module of kram.tui.dialogs imports it as `role`: it is the dialog's surface)."""
    return role(name, bar, "dialog")


def menu_role(name: str, bar: bool = False) -> Style:
    """`role` for the text of the Menu window."""
    return role(name, bar, "menu")


def settings_role(name: str, bar: bool = False) -> Style:
    """`role` for the text of the settings window."""
    return role(name, bar, "settings")


def filled(widget: Widget, strip: Strip) -> Strip:
    """A line drawn in Python (`render_line`) in the widget's own colours. Textual lays neither under such lines: a
    segment without a colour shows the terminal's default one, the terminal's own text colour and background
    (black on most terminals), whatever the scheme; only a modal screen on top put the scheme's back. The
    terminal's own colours ("default", the default scheme) are left unset: they are what shows anyway."""
    style = widget.rich_style
    color = None if style.color is None or style.color.is_default else style.color
    bgcolor = None if style.bgcolor is None or style.bgcolor.is_default else style.bgcolor
    if color is None and bgcolor is None:
        return strip
    return strip.apply_style(Style(color=color, bgcolor=bgcolor))


def over(base: Style, style: Style) -> Style:
    """`style` (a role's colour: a status glyph, a mark) on a line's `base`, which may be the cursor.

    The 16-colour cursor is reverse video, which would turn a coloured glyph into a block of its colour: the colour
    goes to the background there, which reverse shows as the text's colour again, on the cursor's own background
    (the base's text colour; the terminal's own if unset). In high colour the role's colour stays as it is under the
    cursor too: a status keeps one colour, and a cursor that hides it is the colour scheme's to fix."""
    if base.reverse and style.color is not None:
        combined = base + style
        return Style(color=base.color or RichColor.default(), bgcolor=style.color, bold=combined.bold,
                     dim=combined.dim, italic=combined.italic, underline=combined.underline, reverse=True,
                     strike=combined.strike)
    if (base.bgcolor is not None and style.color is not None and _plain_cursor()
            and _contrast(_rgb(style.color), _rgb(base.bgcolor)) < 4.5):
        # a 16-colour cursor with a background of its own (Turbo's black on green, in 16 colours or in high): a colour
        # that would not show on it is the cursor's own text colour there; the glyph still says what it is
        return base + style + Style(color=base.color or RichColor.default())
    return base + style


def _plain_cursor() -> bool:
    """Whether the cursor is one of a 16-colour scheme or Turbo's: a solid colour that a status colour may vanish on
    (the other high-colour schemes' cursors are quiet, 3.5:1 under every status colour)."""
    if _palette is not None:
        return _palette.app.ansi_color or _palette.app.has_class("-kram-turbo")
    return _static is not None and (_static.ansi or scheme_class(_static.scheme) == "-kram-turbo")


def _ansi() -> bool:
    """Whether the current scheme has 16 colours: the app's, or the resolved roles' (`use_roles`)."""
    if _palette is not None:
        return _palette.app.ansi_color
    return _static is not None and _static.ansi


def _rgb(color: RichColor) -> RichColor:
    """A colour by number as the usual terminal palette shows it, for `_contrast`; the terminal's own as it is."""
    if color.is_default or color.triplet is not None:
        return color
    return RichColor.from_triplet(color.get_truecolor())


def _contrast(a: RichColor, b: RichColor) -> float:
    """WCAG's contrast ratio of two colours; 21 (enough) for colours by number, whose look is the terminal's."""
    if a.triplet is None or b.triplet is None:
        return 21.0
    la, lb = sorted((_luminance(a.triplet), _luminance(b.triplet)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _luminance(rgb) -> float:
    def channel(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _without_default(style: Style) -> Style:
    """The terminal's own colour ("default") left unset: Textual turns an explicit default colour that is dim into
    #000000, black on a dark terminal (found on a real terminal: the top line's counts vanished); unset, the
    terminal draws dim text in its own colour."""
    color = None if style.color is not None and style.color.is_default else style.color
    bgcolor = None if style.bgcolor is not None and style.bgcolor.is_default else style.bgcolor
    if color is style.color and bgcolor is style.bgcolor:
        return style
    return Style(color=color, bgcolor=bgcolor, bold=style.bold, dim=style.dim, italic=style.italic,
                 underline=style.underline, reverse=style.reverse, strike=style.strike, link=style.link,
                 meta=style._meta and style.meta or None)


_blends: dict[tuple[str, str, Style], Style] = {}  # by the scheme, the role and its rich style


def _blended(palette: Palette, component: str, style: Style) -> Style:
    """A role's colour with transparency ("$primary 30%", the blurred cursor of most themes) laid over the window's
    background, as Textual does for its own widgets: the rich style alone drops the transparency, and the blurred
    cursor came out as bright as the focused one."""
    key = (palette.app.theme, component, style)
    found = _blends.get(key)
    if found is not None:
        return found
    if len(_blends) > 512:  # old schemes' entries
        _blends.clear()
    styles = palette.get_component_styles(component)
    back = palette.screen.styles.background
    color, bgcolor = styles.color, styles.background
    blended = style
    if style.bgcolor is not None and 0 < bgcolor.a < 1:
        blended += Style(bgcolor=(back + bgcolor).rich_color)
    if styles.has_rule("auto_color") and styles.auto_color:
        # an "auto" colour ($text-muted is "auto 60%") contrasts with the background: Textual's partial style took
        # the hidden palette's transparent one for black, and muted text came out white on light schemes
        color = (back + bgcolor if bgcolor.a else back).get_contrast_text(color.a)
        style = blended = blended + Style(color=color.rich_color)
    if style.color is not None and 0 < color.a < 1:
        blended += Style(color=(back + color).rich_color)
    _blends[key] = blended
    return blended


# Turbo Vision's 16 colours by name, as the terminal's own ANSI colours (the 16-colour scheme) and as the values of a
# palette (Tango dark, GNOME Terminal's, for the high-colour one). A Turbo theme carries them as the variables
# $tv-<name>, so that SCHEME_CSS is written once for both
TURBO_ANSI = scheme_colours(builtin("turbo"))
TURBO_TANGO = scheme_colours(builtin("turbo-tango"))
TURBO_COLOURS = {"kram-turbo": TURBO_ANSI, "kram-turbo-tango": TURBO_TANGO}
# the 16-colour schemes: only the terminal's 16 colours, by their ANSI names. Without Textual 8.2's `ansi` flag, with
# which a theme has to bring variables Textual's own CSS needs ($ansi-background): the app turns ANSI colours on
# itself (KramApp.set_scheme), on every version alike
# Every scheme is a file (kram/tui/schemes/<id>.toml); the id is the theme's name without "kram-". The order is the
# order Settings lists them in (preferences.TUI_SCHEME)
FILE_IDS = tuple(name[len("kram-"):] for name, _ in preferences.pref(preferences.TUI_SCHEME).choices)
SCHEME_FILES = {f"kram-{file}": file for file in FILE_IDS}
ANSI_THEMES = tuple(scheme_theme(builtin(file), f"kram-{file}") for file in FILE_IDS
                    if builtin(file).kind == "ansi")
HIGH_COLOUR_THEMES = tuple(scheme_theme(builtin(file), f"kram-{file}") for file in FILE_IDS
                           if builtin(file).kind == "truecolor")
THEMES = ANSI_THEMES + HIGH_COLOUR_THEMES
# the rules of every scheme, generated from its file (kram/tui/schemes/<id>.toml; scheme_css.py): the app carries the class
# "-<theme name>" (`scheme_class`), and the rules follow the app's own CSS, so they win. The colours are theme variables,
# which each scheme's theme defines
_css: dict[str, str] = {}


def scheme_css(scheme: str) -> str:
    """The rules of one scheme, generated when it is first used: only the scheme on is in the app's stylesheet (the
    rules of all 16 are 350 kB, 0.2 s of parsing at the start). "" for a theme that has no file."""
    file = scheme_file(scheme)
    if file is None:
        return ""
    if scheme not in _css:
        _css[scheme] = generate(file, f"-{scheme}")
    return _css[scheme]


SCHEME_CLASSES = tuple(f"-kram-{file}" for file in FILE_IDS)
ANSI_SCHEMES = preferences.TUI_ANSI_SCHEMES
DEFAULT_SCHEME = preferences.TUI_SCHEME_DEFAULT
BUILTIN_IDS = frozenset(FILE_IDS)


def schemes(utf8: bool | None = None) -> tuple[tuple[str, str], ...]:
    """(theme name, label) of every scheme Settings → Colours offers, in its order: the built-ins, then the user's
    files (read now, each time). A label starts with a mark the width of one cell and a space: `own` (glyphs.py) for
    a scheme of the user's own file, one that replaces a built-in too (named as its file says), `warning` for a file
    that cannot be used (choosing it says why), blank for the system's schemes (the built-ins, a distribution's)."""
    g = glyphs(utf8)

    def label(name: str, path: Path | None) -> str:
        if path is None:
            return f"  {name}"
        own_name, usable = user_schemes.describe(path)
        if not usable:
            return f"{g.warning} {own_name}"
        return f"{g.own} {own_name}" if user_schemes.is_own(path) else f"  {own_name}"

    return (*((theme, label(builtin(file).name, user_schemes.find(file))) for theme, file in SCHEME_FILES.items()),
            *((theme, label(name, path)) for theme, name, path in user_schemes.listing(BUILTIN_IDS)))


preferences.extra_choices[preferences.TUI_SCHEME] = lambda: {theme for theme, *_ in user_schemes.listing(BUILTIN_IDS)}


def scheme_class(scheme: str) -> str:
    """The app's class for `scheme`, "-<theme name>", or "" when it has no file (so no rules of its own)."""
    return f"-{scheme}" if scheme_file(scheme) is not None else ""


_files: dict[str, Scheme] = {}  # theme name -> its scheme as last read
_overridden: set[str] = set()   # the built-ins whose scheme in _files is the user's file of the same id


def scheme_file(theme: str) -> Scheme | None:
    """The scheme of a theme as it was last read: a built-in's file when first needed, a user's file when `prepare`
    read it; None for a theme that has no file."""
    if theme not in _files and theme in SCHEME_FILES:
        _files[theme] = builtin(SCHEME_FILES[theme])
    return _files.get(theme)


def prepare(theme: str) -> Theme:
    """The Textual theme of a scheme, read from its file now if the file is the user's (the one of a scheme chosen again
    is read again; a built-in the user's file of its id replaces, too). Raises SchemeError, which says what is wrong with
    the file; the schemes known so far stay as they were."""
    file_id = user_schemes.file_id(theme)
    if theme.startswith(user_schemes.PREFIX) or (theme in SCHEME_FILES and user_schemes.find(file_id)):
        scheme = user_schemes.read(file_id)
        _files[theme] = scheme
        _css.pop(theme, None)
        if theme in SCHEME_FILES:
            _overridden.add(theme)
    elif theme in SCHEME_FILES:
        if theme in _overridden:  # the user's file of this id is gone: the built-in again
            _overridden.discard(theme)
            _files.pop(theme, None)
            _css.pop(theme, None)
    else:
        raise SchemeError(f"{theme}: no such colour scheme")
    return scheme_theme(scheme_file(theme), theme)


install_shadow(scheme_file)


def scheme_classes(scheme: str) -> set[str]:
    """Every class the app carries for `scheme`."""
    own = scheme_class(scheme)
    return {own} if own else set()


def is_ansi(scheme: str) -> bool:
    """Whether a scheme uses the terminal's 16 colours only: by its file's kind once it is read."""
    file = scheme_file(scheme)
    return file.kind == "ansi" if file is not None else scheme in ANSI_SCHEMES
