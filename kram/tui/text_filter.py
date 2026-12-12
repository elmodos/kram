"""Bold and underline switched off for a whole scheme (its file's `bold = false`, `underline = false`): a filter on
what Textual draws, so that the headings and names the code makes bold itself go plain as well."""
from functools import lru_cache

from rich.segment import Segment
from rich.style import Style
from textual.color import Color
from textual.filter import LineFilter


class PlainText(LineFilter):
    """Takes bold, underline or both off every segment."""

    def __init__(self, bold: bool, underline: bool):
        """`bold`, `underline`: whether that attribute stays."""
        super().__init__()
        self._off = Style(bold=None if bold else False, underline=None if underline else False)

    def apply(self, segments: list[Segment], background: Color) -> list[Segment]:
        off = self._off
        return [Segment(text, style + off, control) if style and (style.bold or style.underline) else
                Segment(text, style, control) for text, style, control in segments]


@lru_cache
def plain_text(bold: bool, underline: bool) -> PlainText:
    """One filter for each choice: Textual caches what a filter made of a line by the filter itself."""
    return PlainText(bold, underline)
