"""The Textual theme of a scheme (kram/tui/scheme.py): the colours Textual's own widgets and the CSS variables
(`$primary`, `$error`, `$border` ...) take from the scheme's elements, and `$tv-<name>`, the 16 names with their values.

Which element feeds which theme colour:

    foreground = core.text (text)            background, surface, panel, boost = core.text (background)
    primary = core.info        accent = panel.packages.frame-focus        secondary, warning = core.upgradable
    error = core.danger        success = core.installed
    border = panel.packages.frame-focus      border-blurred = panel.packages.frame
    scrollbar = controls.progress-bar (if given)     border-blurred = core.rule
    block-cursor-* = core.cursor, core.cursor-blurred (truecolor only: a 16-colour scheme leaves Textual's own cursor
    alone). core.secondary, core.surface, core.panel, core.boost: what they say. `[textual]`: variables as they are.
"""
from textual.theme import Theme

from .scheme import COLOURS, Scheme
from .scheme_css import VARIABLES, _part

# the 16 names as the terminal's own ANSI colours (Textual's names for them)
ANSI_NAMES = {
    "black": "ansi_black", "red": "ansi_red", "green": "ansi_green", "brown": "ansi_yellow", "blue": "ansi_blue",
    "magenta": "ansi_magenta", "cyan": "ansi_cyan", "lightgray": "ansi_white", "gray": "ansi_bright_black",
    "brightred": "ansi_bright_red", "brightgreen": "ansi_bright_green", "yellow": "ansi_bright_yellow",
    "brightblue": "ansi_bright_blue", "brightmagenta": "ansi_bright_magenta", "brightcyan": "ansi_bright_cyan",
    "white": "ansi_bright_white"}
TERMINAL = "ansi_default"


def value(scheme: Scheme, name: str | None) -> str:
    """A colour of the scheme as a Textual colour: the palette's value, or the terminal's own colour."""
    if name is None:
        return TERMINAL
    if name.startswith("#"):
        return name
    return scheme.palette.get(name) or ANSI_NAMES[name]


def colours(scheme: Scheme) -> dict[str, str]:
    """The 16 names with their values as Textual colours, by the names the CSS uses (VARIABLES: grey, dark-grey ...)."""
    return {VARIABLES.get(name, name): value(scheme, name) for name in COLOURS}


def variables(scheme: Scheme) -> dict[str, str]:
    """`tv-<name>` for each of the 16 names: the theme variables the CSS reads."""
    return {f"tv-{name}": colour for name, colour in colours(scheme).items()}


def theme(scheme: Scheme, name: str) -> Theme:
    """The scheme as a Textual theme called `name`."""
    def fg(section: str, key: str) -> str:
        return value(scheme, scheme.style(section, key).fg)

    def bg(section: str, key: str) -> str:
        return value(scheme, scheme.style(section, key).bg)

    back = bg("core", "text")
    extra = {"border": fg("panel.packages", "frame-focus"), "border-blurred": fg("core", "rule"), **variables(scheme)}
    if scheme.style("controls", "progress-bar").fg is not None:
        extra["scrollbar"] = fg("controls", "progress-bar")
    if scheme.kind == "truecolor":
        extra.update({
            "block-cursor-background": bg("core", "cursor"), "block-cursor-foreground": fg("core", "cursor"),
            "block-cursor-text-style": _part(scheme.style("core", "cursor"), "ts"),
            "block-cursor-blurred-background": bg("core", "cursor-blurred"),
            "block-cursor-blurred-foreground": fg("core", "cursor-blurred"),
            "block-cursor-blurred-text-style": _part(scheme.style("core", "cursor-blurred"), "ts")})
    extra.update(scheme.textual)
    # the terminal's own default boost would be computed from a background it has none of
    boost = bg("core", "boost") if scheme.style("core", "boost").bg is not None \
        else back if scheme.kind == "ansi" else None
    given = scheme.style("core", "secondary").fg
    return Theme(name=name, primary=fg("core", "info"), secondary=value(scheme, given) if given else fg("core", "upgradable"),
                 accent=fg("panel.packages", "frame-focus"), warning=fg("core", "upgradable"),
                 error=fg("core", "danger"), success=fg("core", "installed"), foreground=fg("core", "text"),
                 background=back, surface=bg("core", "surface") if scheme.style("core", "surface").bg else back,
                 panel=bg("core", "panel") if scheme.style("core", "panel").bg else back, boost=boost,
                 dark=scheme.dark, variables=extra)
