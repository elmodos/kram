"""The shadow of a dialog (docs/TUI_COLOUR_SCHEMES.md §4): Turbo Vision's, two columns to the right of a window and one
row under it, the cells keeping their characters and taking the shadow's colours. A scheme's file says whether it has one:
`shadow-type` is `none`, `drop` or `dim`, per surface (dialog, menu, settings), and `shadow` is the style of a drop shadow.

`dim` in a truecolor scheme is not a shadow but the dimming of the window under the dialog (the screen's translucent
background: `ModalScreen { background: $background N% }` in the scheme's CSS); in a 16-colour scheme, which cannot blend,
it is a drop shadow, as Textual's own background screen would draw no more than a solid colour there.

The shadow is drawn by the modal screen's background: Textual renders the screen under a modal there (`BackgroundScreen`),
and this puts the shadow's cells over it.
"""
from rich.color import Color as RichColor
from rich.segment import Segment
from rich.style import Style
from textual.color import Color
from textual.geometry import Region
from textual.renderables.background_screen import BackgroundScreen
from textual.screen import ModalScreen
from textual.strip import Strip

from .scheme import Scheme
from .scheme import Style as SchemeStyle
from .scheme_theme import value

SURFACE_OF_BOX = (("menu", ".menu"), ("dialog", ".dialog"), ("settings", ".window"))


def drop_style(scheme: Scheme, surface: str) -> Style | None:
    """The style of the surface's drop shadow, or None when it has none: `none`, or `dim` in a truecolor scheme."""
    kind = scheme.shadow_type(surface)
    if kind == "none" or (kind == "dim" and scheme.kind == "truecolor"):
        return None
    given: SchemeStyle = scheme.style(surface, "shadow")
    return Style(color=_rich(value(scheme, given.fg)) if given.fg else None,
                 bgcolor=_rich(value(scheme, given.bg)) if given.bg else None)


def _rich(colour: str) -> RichColor:
    return Color.parse(colour).rich_color


class ShadowedBackground(BackgroundScreen):
    """The screen under a modal, with the modal's drop shadow over it."""

    def __init__(self, screen, color: Color, box: Region, style: Style):
        super().__init__(screen, color)
        self.box, self.style = box, style

    def __rich_console__(self, console, options):
        lines = list(Segment.split_lines(super().__rich_console__(console, options)))
        box, last = self.box, len(lines) - 1
        for y, line in enumerate(lines):
            if box.y < y <= box.y + box.height:
                width = sum(segment.cell_length for segment in line)
                start = box.x + 2 if y == box.y + box.height else box.right
                end = min(box.right + 2, width)
                if start < end:
                    strip = Strip(line, width)
                    shadowed = [Segment(text, (style or Style.null()) + self.style, control)
                                for text, style, control in strip.crop(start, end)]
                    line = [*strip.crop(0, start), *shadowed, *strip.crop(end, width)]
            yield from line
            if y != last:
                yield Segment.line()


def box_of(screen: ModalScreen) -> tuple[str, Region] | None:
    """The surface and the region of the window the modal screen shows, if it has one."""
    for surface, selector in SURFACE_OF_BOX:
        found = screen.query(selector)
        if found:
            if surface == "settings" and type(screen).__name__ != "SettingsScreen":
                continue
            return surface, found.first().region
    return None


def install(scheme_of) -> None:
    """Draw the shadow in every modal screen of the app. `scheme_of(theme name)` is the scheme file of the theme now
    on, or None."""
    original = ModalScreen.render

    def render(self):
        result = original(self)
        if not isinstance(result, BackgroundScreen) or isinstance(result, ShadowedBackground):
            return result
        scheme = scheme_of(self.app.theme)
        found = box_of(self) if scheme is not None else None
        if found is None:
            return result
        style = drop_style(scheme, found[0])
        if style is None:
            return result
        return ShadowedBackground(result.screen, result.color, found[1], style)

    ModalScreen.render = render

    # the screen's background is drawn once and not again when only its dialog grows (the menu's entries are put in after
    # it is shown): the shadow follows the dialog's region
    refresh_layout = ModalScreen._refresh_layout

    def _refresh_layout(self, *args, **kwargs):
        refresh_layout(self, *args, **kwargs)
        found = box_of(self) if scheme_of(self.app.theme) is not None else None
        region = found[1] if found else None
        if region != self.__dict__.get("_shadow_region"):
            self.__dict__["_shadow_region"] = region
            self.refresh()

    ModalScreen._refresh_layout = _refresh_layout
