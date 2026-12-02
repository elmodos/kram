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
from rich.color import Color as RichColor
from rich.style import Style
from textual.strip import Strip
from textual.theme import Theme
from textual.widget import Widget

from ..app import preferences

ROLES = ("muted", "rule", "key", "current", "header", "cursor", "cursor-blurred", "upgradable", "installed", "ok",
         "marked", "info", "danger", "badge", "frame", "frame-focus", "tint-marked", "tint-danger")
# the roles of the text on the top line and the footer. A scheme that draws those two as bars of their own colour
# (Turbo's grey) gives them their own styles there, `role(name, bar=True)`: "role--bar-<name>" in SCHEME_CSS
BAR_ROLES = ("muted", "key", "info", "danger", "marked", "badge")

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
"""


class Palette(Widget):
    """Holds the roles as component classes; never shown. The app has exactly one."""

    COMPONENT_CLASSES = {f"role--{r}" for r in ROLES} | {f"role--bar-{r}" for r in BAR_ROLES}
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
    without an app, in tests, with the scheme's real colours."""

    def __init__(self, scheme: str, ansi: bool, styles: dict[tuple[str, bool], Style]):
        self.scheme, self.ansi, self.styles = scheme, ansi, styles

    @classmethod
    def taken(cls) -> "Roles":
        """From the mounted palette, as it is now."""
        palette = _palette
        if palette is None:
            raise RuntimeError("no palette mounted")
        styles = {(name, False): role(name) for name in ROLES}
        styles.update({(name, True): role(name, bar=True) for name in BAR_ROLES})
        return cls(palette.app.theme, palette.app.ansi_color, styles)


def use_roles(roles: Roles | None) -> None:
    """What `role` answers while no palette is mounted; None: plain styles again."""
    global _static
    _static = roles


def role(name: str, bar: bool = False) -> Style:
    """The text style of a colour role in the current scheme; plain until the palette is mounted and styled. With
    NO_COLOR only the role's bold, dim, reverse and underline are left (§9.6). `bar`: text on the top line or the
    footer (BAR_ROLES), which a scheme may draw in colours of their own."""
    if name not in ROLES:
        raise KeyError(name)
    palette = _palette
    if palette is None:
        if _static is None:
            return Style()
        return _static.styles[(name, bar and name in BAR_ROLES)]
    component = f"role--{name}"
    if bar and name in BAR_ROLES and any(palette.app.has_class(c) for c in BAR_SCHEME_CLASSES):
        component = f"role--bar-{name}"
    try:
        style = palette.get_component_rich_style(component, partial=True)
    except KeyError:  # not styled yet
        return Style()
    if not palette.app.ansi_color:
        style = _blended(palette, name, style)
    else:
        style = _without_default(style)
    return style.without_color if palette.app.no_color else style


def filled(widget: Widget, strip: Strip) -> Strip:
    """A line drawn in Python (`render_line`) in the widget's own colours. Textual lays neither under such lines: a
    segment without a colour shows the terminal's default one, the terminal's own text colour and background
    (black on most terminals), whatever the scheme; only a modal screen on top put the scheme's back. The
    terminal's own colours ("default", the Terminal scheme) are left unset: they are what shows anyway."""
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
    if (base.bgcolor is not None and style.color is not None and _ansi()
            and _contrast(_rgb(style.color), _rgb(base.bgcolor)) < 4.5):
        # a 16-colour cursor with a background of its own (Turbo's black on green): a colour that would not show on
        # it is the cursor's own text colour there; the glyph still says what it is
        return base + style + Style(color=base.color or RichColor.default())
    return base + style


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


def _blended(palette: Palette, name: str, style: Style) -> Style:
    """A role's colour with transparency ("$primary 30%", the blurred cursor of most themes) laid over the window's
    background, as Textual does for its own widgets: the rich style alone drops the transparency, and the blurred
    cursor came out as bright as the focused one."""
    key = (palette.app.theme, name, style)
    found = _blends.get(key)
    if found is not None:
        return found
    if len(_blends) > 512:  # old schemes' entries
        _blends.clear()
    styles = palette.get_component_styles(f"role--{name}")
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


# the 16-colour schemes: only the terminal's 16 colours, by their ANSI names. Without Textual 8.2's `ansi` flag, with
# which a theme has to bring variables Textual's own CSS needs ($ansi-background): the app turns ANSI colours on
# itself (KramApp.set_scheme), on every version alike
ANSI_THEMES = (
    # the terminal's own palette, background and text, so light or dark follows the terminal
    Theme(name="kram-terminal", primary="ansi_blue", secondary="ansi_cyan", accent="ansi_bright_blue",
          warning="ansi_yellow", error="ansi_red", success="ansi_green", foreground="ansi_default",
          background="ansi_default", surface="ansi_default", panel="ansi_default", boost="ansi_default", dark=False,
          variables={"block-cursor-text-style": "b", "block-cursor-blurred-text-style": "i",
                     "input-selection-background": "ansi_blue", "input-cursor-text-style": "reverse",
                     "scrollbar": "ansi_blue", "border-blurred": "ansi_blue", "border": "ansi_bright_blue"}),
    # Turbo Vision and the Turbo Pascal 7.0 IDE: yellow text on blue, white frames (the focused one bright), a grey
    # status line with red keys (SCHEME_CSS)
    Theme(name="kram-turbo", primary="ansi_bright_white", secondary="ansi_bright_cyan", accent="ansi_bright_white",
          warning="ansi_bright_cyan", error="ansi_bright_red", success="ansi_bright_green",
          foreground="ansi_bright_yellow", background="ansi_blue", surface="ansi_blue", panel="ansi_blue",
          boost="ansi_blue", dark=True,
          variables={"border": "ansi_bright_white", "border-blurred": "ansi_white", "scrollbar": "ansi_cyan",
                     "input-cursor-text-style": "reverse"}),
    Theme(name="kram-console", primary="ansi_green", secondary="ansi_cyan", accent="ansi_bright_green",
          warning="ansi_yellow", error="ansi_red", success="ansi_green", foreground="ansi_white",
          background="ansi_black", surface="ansi_black", panel="ansi_black", boost="ansi_black", dark=True,
          variables={"border": "ansi_bright_green", "border-blurred": "ansi_bright_black", "scrollbar": "ansi_green",
                     "input-cursor-text-style": "reverse"}),
)


def _theme(name: str, dark: bool, *, text: str, primary: str, secondary: str, accent: str, warning: str, error: str,
           success: str, background: str, surface: str, panel: str, line: str, selection: str, idle: str) -> Theme:
    """A high-colour theme after a known palette. The cursor is a quiet `selection` (`idle` without focus), not the
    accent: a status keeps its colour under the cursor, so it has to show on it. Text colours are 4.5:1 on the
    background and 3.5:1 on the cursor (tests/test_tui_draw.py): where a palette's own shade is paler than that, a
    lighter (dark themes) or darker (light themes) shade of the same hue stands in for it."""
    return Theme(name=name, dark=dark, primary=primary, secondary=secondary, accent=accent, warning=warning,
                 error=error, success=success, foreground=text, background=background, surface=surface, panel=panel,
                 variables={"block-cursor-background": selection, "block-cursor-foreground": text,
                            "block-cursor-text-style": "bold", "block-cursor-blurred-background": idle,
                            "block-cursor-blurred-foreground": text, "block-cursor-blurred-text-style": "none",
                            "border": accent, "border-blurred": line})


HIGH_COLOUR_THEMES = (
    # github.com/ayu-theme/ayu-colors
    _theme("kram-ayu-dark", True, text="#BFBDB6", primary="#59C2FF", secondary="#95E6CB", accent="#E6B450",
           warning="#FF8F40", error="#F07178", success="#AAD94C", background="#0B0E14", surface="#0F131A",
           panel="#131721", line="#2D333F", selection="#253340", idle="#1A2029"),
    # ayu light's own accent colours are too pale for text on its white: darker shades
    _theme("kram-ayu-light", False, text="#5C6166", primary="#2C7AB1", secondary="#2F7F66", accent="#876A00",
           warning="#B25415", error="#CA4646", success="#547A00", background="#FCFCFC", surface="#F3F4F5",
           panel="#EBEEF0", line="#C8CCD0", selection="#D6E6F5", idle="#E8ECF0"),
    # catppuccin.com/palette: Mocha as it is; Latte's blue, peach and green in darker shades
    _theme("kram-catppuccin-mocha", True, text="#CDD6F4", primary="#89B4FA", secondary="#94E2D5", accent="#CBA6F7",
           warning="#FAB387", error="#F38BA8", success="#A6E3A1", background="#1E1E2E", surface="#181825",
           panel="#11111B", line="#45475A", selection="#313244", idle="#282839"),
    _theme("kram-catppuccin-latte", False, text="#4C4F69", primary="#0F5CF4", secondary="#179299", accent="#8839EF",
           warning="#B74301", error="#D20F39", success="#307820", background="#EFF1F5", surface="#E6E9EF",
           panel="#DCE0E8", line="#BCC0CC", selection="#CCD0DA", idle="#DCE0E8"),
    # draculatheme.com/spec; its red lighter
    _theme("kram-dracula", True, text="#F8F8F2", primary="#BD93F9", secondary="#8BE9FD", accent="#FF79C6",
           warning="#FFB86C", error="#FF7979", success="#50FA7B", background="#282A36", surface="#21222C",
           panel="#343746", line="#6272A4", selection="#44475A", idle="#343746"),
    # github.com/morhetz/gruvbox: the dark one's bright colours (red lighter), the light one's dark colours (yellow
    # and green darker)
    _theme("kram-gruvbox-dark", True, text="#EBDBB2", primary="#83A598", secondary="#8EC07C", accent="#FABD2F",
           warning="#FE8019", error="#FB5643", success="#B8BB26", background="#282828", surface="#32302F",
           panel="#3C3836", line="#504945", selection="#3C3836", idle="#32302F"),
    _theme("kram-gruvbox-light", False, text="#3C3836", primary="#076678", secondary="#427B58", accent="#956110",
           warning="#AF3A03", error="#9D0006", success="#74700D", background="#FBF1C7", surface="#F2E5BC",
           panel="#EBDBB2", line="#BDAE93", selection="#EBDBB2", idle="#F2E5BC"),
    # Monokai as Sublime Text ships it; its pink (the error colour) lighter
    _theme("kram-monokai", True, text="#F8F8F2", primary="#66D9EF", secondary="#AE81FF", accent="#E6DB74",
           warning="#FD971F", error="#FB75A6", success="#A6E22E", background="#272822", surface="#2D2E27",
           panel="#3E3D32", line="#75715E", selection="#49483E", idle="#3E3D32"),
    # rosepinetheme.com/palette: no green in it, so foam (pine on Dawn) is the installed colour, as in its git
    # colours; Dawn's iris, foam, gold and love darker
    _theme("kram-rose-pine", True, text="#E0DEF4", primary="#C4A7E7", secondary="#31748F", accent="#EBBCBA",
           warning="#F6C177", error="#EB6F92", success="#9CCFD8", background="#191724", surface="#1F1D2E",
           panel="#26233A", line="#524F67", selection="#403D52", idle="#26233A"),
    _theme("kram-rose-pine-dawn", False, text="#575279", primary="#7E649B", secondary="#467881", accent="#286983",
           warning="#9E6210", error="#AB526C", success="#467881", background="#FAF4ED", surface="#FFFAF3",
           panel="#F2E9E1", line="#CECACD", selection="#DFDAD9", idle="#F2E9E1"),
    # the Tango palette (GNOME Terminal's Tango dark and light): light shades on aluminium, dark ones on white; on
    # the dark one blue, red and plum lighter, on the light one orange and green darker
    _theme("kram-tango-dark", True, text="#D3D7CF", primary="#81A9D4", secondary="#BF9BBB", accent="#FCE94F",
           warning="#FCAF3E", error="#F68383", success="#8AE234", background="#2E3436", surface="#383E40",
           panel="#41474A", line="#555753", selection="#454C4F", idle="#3A4143"),
    _theme("kram-tango-light", False, text="#2E3436", primary="#204A87", secondary="#3465A4", accent="#5C3566",
           warning="#BF5500", error="#A40000", success="#448605", background="#FFFFFF", surface="#F7F7F5",
           panel="#EEEEEC", line="#BABDB6", selection="#E4E7E1", idle="#EEEEEC"),
)
THEMES = ANSI_THEMES + HIGH_COLOUR_THEMES
# what a scheme's theme variables cannot say: the app carries the class "-<theme name>" (`scheme_class`), and these
# rules follow the app's own CSS. Turbo Vision: the menu bar (our top line) and the status line grey, black text,
# red keys; the cursor black on green. The terminal's own colours: a progress bar's track (drawn in its background
# colour, $surface) grey, not the terminal's default, which Textual 8.2 draws as blanks
SCHEME_CSS = """
App.-kram-turbo KeyFooter, App.-kram-turbo #top { background: ansi_white; color: ansi_black; }
App.-kram-turbo Palette > .role--bar-muted { color: ansi_black; }
App.-kram-turbo Palette > .role--bar-key { color: ansi_red; }
App.-kram-turbo Palette > .role--bar-info { color: ansi_black; text-style: bold; }
App.-kram-turbo Palette > .role--bar-marked { color: ansi_black; text-style: bold; }
App.-kram-turbo Palette > .role--bar-danger { color: ansi_red; text-style: bold; }
App.-kram-turbo Palette > .role--bar-badge { background: ansi_red; color: ansi_bright_white; text-style: bold; }
App.-kram-turbo Palette > .role--cursor { background: ansi_green; color: ansi_black; text-style: none; }
App.-kram-terminal Bar > .bar--bar, App.-kram-terminal Bar > .bar--indeterminate,
App.-kram-terminal Bar > .bar--complete { background: ansi_bright_black; }
"""
SCHEME_CLASSES = ("-kram-turbo", "-kram-terminal")
# the schemes among them whose top line and footer have role--bar-<name> styles of their own (BAR_ROLES)
BAR_SCHEME_CLASSES = ("-kram-turbo",)
ANSI_SCHEMES = preferences.TUI_ANSI_SCHEMES
DEFAULT_SCHEME = preferences.TUI_SCHEME_DEFAULT


def schemes() -> tuple[tuple[str, str], ...]:
    """(theme name, label) of every scheme Settings → Colours offers, in its order."""
    return preferences.pref(preferences.TUI_SCHEME).choices


def scheme_class(scheme: str) -> str:
    """The app's class for `scheme`, one of SCHEME_CLASSES, or "" when it has no rules of its own."""
    name = f"-{scheme}"
    return name if name in SCHEME_CLASSES else ""


def is_ansi(scheme: str) -> bool:
    return scheme in ANSI_SCHEMES
