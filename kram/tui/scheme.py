"""The colour scheme file format of kram-tui (docs/TUI_COLOUR_SCHEMES.md): reading, resolving and checking one.

A scheme file is TOML, complete in itself: no inheritance, and what it does not say is the terminal's own colours.
This module is the data layer only: `parse(text)` gives a `Scheme` of resolved styles, `check(scheme)` the warnings a
scheme author wants. Turning a scheme into a Textual theme and CSS is not done here, and no toolkit is imported.

Names are Midnight Commander's (and Turbo Vision's): `lightgray`, `brightred`, `brown` ...; a style is the string
"fg;bg;attributes" with every part optional; a `[constants]` table names values, used as `$name` anywhere in a string.
"""
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

FORMAT = 1

COLOURS = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "lightgray", "gray", "brightred",
           "brightgreen", "yellow", "brightblue", "brightmagenta", "brightcyan", "white")
ATTRIBUTES = ("bold", "dim", "italic", "underline", "reverse", "strike")
KINDS = ("ansi", "truecolor")
SHADOW_TYPES = ("none", "drop", "dim")
SHADOW_DIM_DEFAULT = 50

ROLES = ("muted", "rule", "key", "header", "cursor", "cursor-blurred", "current", "installed", "upgradable", "ok",
         "marked", "info", "danger", "badge", "shortcut")
_SCROLLBAR = ("scrollbar-track", "scrollbar-thumb", "scrollbar-thumb-hover", "scrollbar-thumb-active")
_SHADOW = ("shadow-type", "shadow", "shadow-dim")
_FRAME = ("frame", "title", "hint", "hint-key")

# the keys of each section. A key that holds a number or a name rather than a style is listed in _PLAIN.
SECTIONS: dict[str, tuple[str, ...]] = {
    # secondary, surface, panel and boost are the colours Textual's own widgets take under those names; the text of Kram
    # never uses them. A missing surface or panel is the window's background; a missing secondary, `upgradable`
    "core": ("text", *ROLES, "tint-marked", "tint-danger", "secondary", "surface", "panel", "boost", *_SCROLLBAR),
    "bars": ("text", *ROLES, "root", "separator"),
    "panel.sidebar": ("text", "text-focus", *ROLES, "frame", "frame-focus", "title", "title-focus", "title-search",
                      "hint", "hint-focus", "hint-key", *_SCROLLBAR),
    "panel.packages": ("text", "text-focus", *ROLES, "frame", "frame-focus", "title", "title-focus", "title-search",
                       "hint", "hint-focus", "hint-key", *_SCROLLBAR),
    "panel.details": ("text", "text-focus", *ROLES, "frame", "frame-focus", "title", "title-focus", "title-search",
                      "hint", "hint-focus", "hint-key", *_SCROLLBAR),
    "dialog": ("text", *ROLES, *_FRAME, "heading", "note", "area", "area-frame", "area-frame-focus", "input", "check",
               "check-focus", *_SCROLLBAR, *_SHADOW),
    "menu": ("text", *ROLES, "frame", "title", "item", "item-disabled", "item-selected", "shortcut-selected",
             "separator", "status", *_SCROLLBAR, *_SHADOW),
    "settings": ("text", *ROLES, *_FRAME, "heading", "note", "pane-text", "pane-frame", "pane-frame-focus",
                 "pane-title", "pane-title-focus", "input", "check", "check-focus", *_SCROLLBAR, *_SHADOW),
    "controls": ("button", "button-default", "button-danger", "button-disabled", "button-focus", "check",
                 "check-focus", "check-mark", "choice", "choice-focus", "input", "input-focus", "input-placeholder",
                 "input-cursor", "input-selection", "link", "link-focus", "progress-bar", "progress-track",
                 "progress-text"),
}
_PLAIN = frozenset({"shadow-type", "shadow-dim"})
# [panel] writes the three panels alike: its keys are copied into each of them that does not have the key
PANELS = tuple(name for name in SECTIONS if name.startswith("panel."))
_SCHEME_KEYS = ("format", "name", "kind", "dark", "description", "author", "bold", "underline")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_REFERENCE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")


class SchemeError(ValueError):
    """The file cannot be used. The message names the key (`dialog.muted`) or the line of a TOML syntax error."""


@dataclass(frozen=True)
class Style:
    """One style: a colour name or #rrggbb for the text and for the background, None for the terminal's own."""

    fg: str | None = None
    bg: str | None = None
    attrs: frozenset[str] = frozenset()

    def __str__(self) -> str:
        parts = [self.fg or "", self.bg or "", ",".join(a for a in ATTRIBUTES if a in self.attrs)]
        while parts and not parts[-1]:
            parts.pop()
        return ";".join(parts)


@dataclass
class Scheme:
    name: str
    kind: str
    dark: bool
    description: str = ""
    author: str = ""
    bold: bool = True       # False: nothing is drawn bold, whatever says it (the code's own headings too)
    underline: bool = True  # the same for underlines
    palette: dict[str, str] = field(default_factory=dict)
    styles: dict[str, dict[str, Style]] = field(default_factory=dict)  # section -> key -> style
    shadow_types: dict[str, str] = field(default_factory=dict)         # section -> none | drop | dim
    shadow_dims: dict[str, int] = field(default_factory=dict)          # section -> percent
    textual: dict[str, str] = field(default_factory=dict)              # Textual theme variables, as the file says them
    warnings: list[str] = field(default_factory=list)

    def style(self, section: str, key: str) -> Style:
        """The style of an element; one the file does not give is the terminal's own."""
        return self.styles.get(section, {}).get(key, Style())

    def shadow_type(self, section: str) -> str:
        return self.shadow_types.get(section, "none")

    def shadow_dim(self, section: str) -> int:
        return self.shadow_dims.get(section, SHADOW_DIM_DEFAULT)


BUILTIN_DIR = Path(__file__).parent / "schemes"


def builtin(scheme_id: str) -> Scheme:
    """A scheme shipped with kram-tui (kram/tui/schemes/<id>.toml)."""
    return parse((BUILTIN_DIR / f"{scheme_id}.toml").read_text(encoding="utf-8"))


def resolve_constants(table: dict) -> dict[str, str]:
    """The `[constants]` table with every `$name` replaced. A constant may use one defined above it."""
    done: dict[str, str] = {}
    for key, value in table.items():
        if not isinstance(value, str):
            raise SchemeError(f"constants.{key}: a string is expected")
        done[key] = _substitute(value, done, f"constants.{key}")
    return done


def _substitute(value: str, constants: dict[str, str], where: str) -> str:
    def one(match: re.Match) -> str:
        if match.group(1) not in constants:
            raise SchemeError(f"{where}: ${match.group(1)} is not defined (a constant must be above its use)")
        return constants[match.group(1)]

    return _REFERENCE.sub(one, value)


def parse_style(text: str, kind: str, where: str = "style") -> Style:
    """"fg;bg;attributes" to a Style. An empty part, or `default`, is the terminal's own."""
    parts = [part.strip() for part in text.split(";")]
    if len(parts) > 3:
        raise SchemeError(f"{where}: {text!r} has more than three parts (fg;bg;attributes)")
    parts += [""] * (3 - len(parts))
    colours = []
    for part in parts[:2]:
        if part in ("", "default"):
            colours.append(None)
        elif part in COLOURS:
            colours.append(part)
        elif _HEX.fullmatch(part):
            if kind == "ansi":
                raise SchemeError(f"{where}: {part} is a hex colour, which a scheme of kind \"ansi\" cannot use")
            colours.append(part.upper())
        else:
            raise SchemeError(f"{where}: {part!r} is not a colour (one of the 16 names, or #rrggbb)")
    attrs = [a.strip() for a in parts[2].split(",") if a.strip()]
    for attr in attrs:
        if attr not in ATTRIBUTES:
            raise SchemeError(f"{where}: {attr!r} is not an attribute ({', '.join(ATTRIBUTES)})")
    return Style(colours[0], colours[1], frozenset(attrs))


def parse(text: str) -> Scheme:
    """A scheme file's text to a Scheme. Raises SchemeError; unknown sections and keys only warn."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise SchemeError(f"not valid TOML: {e}") from e
    meta = data.pop("scheme", None)
    if not isinstance(meta, dict):
        raise SchemeError("the [scheme] table is missing")
    if meta.get("format") != FORMAT:
        raise SchemeError(f"scheme.format is {meta.get('format')!r}; this kram-tui reads format {FORMAT}")
    kind = meta.get("kind")
    if kind not in KINDS:
        raise SchemeError(f"scheme.kind must be one of {', '.join(KINDS)}")
    if not isinstance(meta.get("name"), str) or not meta["name"].strip():
        raise SchemeError("scheme.name is missing")
    if not isinstance(meta.get("dark", True), bool):
        raise SchemeError("scheme.dark must be true or false")
    scheme = Scheme(meta["name"].strip(), kind, meta.get("dark", True), str(meta.get("description", "")),
                    str(meta.get("author", "")))
    for key in ("bold", "underline"):
        if not isinstance(meta.get(key, True), bool):
            raise SchemeError(f"scheme.{key} must be true or false")
        setattr(scheme, key, meta.get(key, True))
    for key in meta:
        if key not in _SCHEME_KEYS:
            scheme.warnings.append(f"scheme.{key}: unknown key, ignored")

    constants = resolve_constants(data.pop("constants", {}))
    palette = data.pop("palette", {})
    if palette and kind == "ansi":
        raise SchemeError("palette: a scheme of kind \"ansi\" uses the terminal's own colours and has no palette")
    for name, value in palette.items():
        if name not in COLOURS:
            raise SchemeError(f"palette.{name}: not one of the 16 colour names")
        if not isinstance(value, str) or not _HEX.fullmatch(value):
            raise SchemeError(f"palette.{name}: #rrggbb is expected")
        scheme.palette[name] = value.upper()

    raw = data.pop("textual", {})
    if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
        raise SchemeError("textual: a table of strings is expected")
    scheme.textual = dict(raw)
    _spread_panel(data, scheme)
    for section, table in data.items():
        if section not in SECTIONS:
            scheme.warnings.append(f"{section}: unknown section, ignored")
            continue
        if not isinstance(table, dict):
            raise SchemeError(f"{section}: a table is expected")
        _read_section(scheme, section, table, constants)
    return scheme


def _spread_panel(data: dict, scheme: Scheme) -> None:
    """The `[panel]` table: its own keys are a shorthand for writing the three panels alike (copied into each panel
    that does not have the key itself), and `[panel.sidebar]`, `[panel.packages]`, `[panel.details]` are the panels."""
    common = data.pop("panel", None)
    if common is None:
        return
    if not isinstance(common, dict):
        raise SchemeError("panel: a table is expected")
    shared = {k: v for k, v in common.items() if not isinstance(v, dict)}
    for key, value in common.items():
        if isinstance(value, dict) and key not in PANELS_SHORT:
            scheme.warnings.append(f"panel.{key}: unknown panel, ignored")
    for short in PANELS_SHORT:
        own = common.get(short)
        if own is not None or shared:
            data[f"panel.{short}"] = {**shared, **(own or {})}


PANELS_SHORT = tuple(name.split(".", 1)[1] for name in PANELS)


def _read_section(scheme: Scheme, section: str, table: dict, constants: dict[str, str]) -> None:
    allowed = SECTIONS[section]
    out = scheme.styles.setdefault(section, {})
    for key, value in table.items():
        where = f"{section}.{key}"
        if key not in allowed:
            scheme.warnings.append(f"{where}: unknown key, ignored")
            continue
        if key == "shadow-type":
            if value not in SHADOW_TYPES:
                raise SchemeError(f"{where}: one of {', '.join(SHADOW_TYPES)} is expected")
            scheme.shadow_types[section] = value
        elif key == "shadow-dim":
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
                raise SchemeError(f"{where}: a number from 0 to 100 is expected")
            scheme.shadow_dims[section] = value
        else:
            if not isinstance(value, str):
                raise SchemeError(f"{where}: a string \"fg;bg;attributes\" is expected")
            out[key] = parse_style(_substitute(value, constants, where), scheme.kind, where)


# The contrast below which a text is hard to read (WCAG's 3:1 for large text; the rules of §5)
MIN_CONTRAST = 3.0
_BUILTIN_RGB = {  # a rough rendering of the 16 names, for the contrast of a scheme that has no palette
    "black": (0, 0, 0), "red": (170, 0, 0), "green": (0, 170, 0), "brown": (170, 85, 0), "blue": (0, 0, 170),
    "magenta": (170, 0, 170), "cyan": (0, 170, 170), "lightgray": (170, 170, 170), "gray": (85, 85, 85),
    "brightred": (255, 85, 85), "brightgreen": (85, 255, 85), "yellow": (255, 255, 85),
    "brightblue": (85, 85, 255), "brightmagenta": (255, 85, 255), "brightcyan": (85, 255, 255),
    "white": (255, 255, 255)}


def _rgb(colour: str, palette: dict[str, str]) -> tuple[int, int, int]:
    value = palette.get(colour) or (colour if colour.startswith("#") else None)
    if value:
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    return _BUILTIN_RGB[colour]


def _luminance(rgb: tuple[int, int, int]) -> float:
    def lin(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str, palette: dict[str, str]) -> float:
    la, lb = _luminance(_rgb(a, palette)), _luminance(_rgb(b, palette))
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def check(scheme: Scheme) -> list[str]:
    """What a scheme author wants to know (kram-tui --check-scheme): the warnings of the load, a text with no colour of
    its own over a background (it is the terminal's, and may vanish), and a text under MIN_CONTRAST on its
    background. A style with both colours is checked; one with a background only is not."""
    notes = list(scheme.warnings)
    for section, keys in scheme.styles.items():
        for key, style in keys.items():
            if style.bg is None or "reverse" in style.attrs:
                continue
            if style.fg is None:
                # a background only, by design: the tints, the tracks, and the colours Textual's own widgets take
                if key not in ("tint-marked", "tint-danger", "area", "scrollbar-track", "progress-track", "surface",
                               "panel", "boost"):
                    notes.append(f"{section}.{key}: no text colour over {style.bg}: the terminal's own is used")
            elif contrast(style.fg, style.bg, scheme.palette) < MIN_CONTRAST:
                notes.append(f"{section}.{key}: {style.fg} on {style.bg} has a contrast of "
                             f"{contrast(style.fg, style.bg, scheme.palette):.1f}:1")
    return notes
