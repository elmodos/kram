"""The progress dialog's log for the terminal (kram.app.progress_log): a row per event, `12:00:05 ✓ text   2.0 MB`,
its text wrapped under itself; a row that runs turns its mark and says its percentage. It follows its end, unless it is
scrolled up."""
from rich.cells import cell_len
from rich.console import Console
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.selection import Selection
from textual.strip import Strip

from ..app.progress_log import TIME_WIDTH, LogRow
from .palette import dialog_role as role

SPIN_SECONDS = 0.12
NARROW = 60        # columns below which a row says its percentage without the amount
PERCENT_WIDTH = 4  # "100%"
SIZE_WIDTH = 9     # "1000.0 MB"
ROLES = {"done": "ok", "failed": "danger", "warning": "upgradable", "skipped": "muted", "running": "key"}


class ProgressLogView(ScrollView, can_focus=True):
    """`rows`: what it shows, changed by `splice`."""

    ALLOW_SELECT = True
    # the gutter is always there: a scrollbar that comes must not change the width the lines are wrapped at
    DEFAULT_CSS = "ProgressLogView { scrollbar-gutter: stable; overflow-x: hidden; overflow-y: auto; }"

    def __init__(self, rows: list[LogRow] | None = None, id: str | None = None):
        super().__init__(id=id)
        self.rows: list[LogRow] = list(rows or [])
        self._drawn: list[list[Text] | None] = [None] * len(self.rows)  # a row's lines at `_width`; None: to be made
        self._lines: list[Text] = []
        self._width = 0
        self._frame = 0
        self._timer = None
        self._follow = True  # the end stays in sight, until it is scrolled up

    def on_mount(self) -> None:
        self._timer = self.set_interval(SPIN_SECONDS, self._turn, pause=True)
        self._lay_out()
        self.scroll_end(animate=False)

    def on_resize(self) -> None:
        self._lay_out()

    def notify_style_update(self) -> None:
        super().notify_style_update()
        self._drawn = [None] * len(self.rows)  # the roles' colours are in the lines
        if self.is_mounted:
            self._lay_out()

    @property
    def line_count(self) -> int:
        return len(self._lines)

    def reset(self, rows: list[LogRow]) -> None:
        self.rows, self._drawn = list(rows), [None] * len(rows)
        self._lay_out()

    def splice(self, at: int, removed: int, rows: list[LogRow]) -> None:
        self.rows[at:at + removed] = rows
        self._drawn[at:at + removed] = [None] * len(rows)
        if self.is_mounted:
            self._lay_out()

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        # kept, not asked for when a row comes: several come before the view has scrolled to the first
        self._follow = round(new) >= self.max_scroll_y

    def _turn(self) -> None:
        self._frame += 1
        index = len(self.rows) - 1
        while index >= 0 and self.rows[index].running:  # those are at the end
            self._drawn[index] = None
            index -= 1
        self._lay_out()

    def _lay_out(self) -> None:
        width = self.scrollable_content_region.width
        if width <= 0:
            return
        follow = self._follow and not self.is_vertical_scrollbar_grabbed  # before the new size
        if width != self._width:
            self._width, self._drawn = width, [None] * len(self.rows)
        for i, lines in enumerate(self._drawn):
            if lines is None:
                self._drawn[i] = self._draw(self.rows[i])
        self._lines = [line for lines in self._drawn for line in lines]
        self.virtual_size = Size(width, len(self._lines))
        if self._timer is not None:
            (self._timer.resume if self.rows and self.rows[-1].running else self._timer.pause)()
        if follow:
            # force: before the first layout with more lines than fit there is no scrollbar yet
            self.scroll_end(animate=False, immediate=True, x_axis=False, force=True)
        self.refresh()

    # feature: DIALOG_PROGRESS_LIVE_ROWS, DIALOG_PROGRESS_LOG_WRAP
    def _draw(self, row: LogRow) -> list[Text]:
        glyphs = self.app.glyphs
        mark = (glyphs.spinner[self._frame % len(glyphs.spinner)] if row.running else
                {"done": glyphs.yes, "failed": glyphs.no, "warning": glyphs.warning, "skipped": glyphs.item}.get(
                    row.state, ""))
        # a fixed width at the end: the lines must not jump with the numbers
        size = "" if row.percent is not None and self._width < NARROW else row.size
        end = f"{size:>{SIZE_WIDTH}}" if size else ""
        if row.percent is not None:
            end += f"{row.percent:>{PERCENT_WIDTH + (1 if end else 0)}}%"
        start = Text(f"{row.time:{TIME_WIDTH}} ", role("muted"))
        start.append(f"{mark or ' '} ", role(ROLES[row.state]) if row.state else Style())
        indent = cell_len(start.plain)
        room = max(8, self._width - indent - (cell_len(end) + 1 if end else 0))
        style = (role(ROLES[row.state]) if row.state in ("failed", "warning") else role("muted") if row.output else
                 Style())
        words = Text(_printable(row.text), style)
        out = []
        for i, line in enumerate(words.wrap(_CONSOLE, room, overflow="fold", tab_size=4) or [Text("")]):
            line.rstrip()
            text = start.copy() if not i else Text(" " * indent)
            text.append_text(line)
            if end and not i:
                text.append(" " * (self._width - cell_len(text.plain) - cell_len(end)))
                text.append(end, Style() if row.running else role("muted"))
            out.append(text)
        return out

    def render_line(self, y: int) -> Strip:
        y += self.scroll_offset.y
        base, width = self.rich_style, self.size.width
        if y >= len(self._lines):
            return Strip.blank(width, base)
        line = self._lines[y]
        selection = self.text_selection
        if selection is not None and (span := selection.get_span(y)) is not None:
            line = line.copy()
            line.stylize(self.screen.get_component_rich_style("screen--selection"), span[0],
                         len(line) if span[1] == -1 else span[1])
        segments = [Segment(s.text, base + s.style if s.style else base) for s in line.render(_CONSOLE)]
        return Strip(segments).adjust_cell_length(width, base).apply_offsets(0, y)

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        return selection.extract("\n".join(line.plain for line in self._lines)), "\n"

    def selection_updated(self, selection: Selection | None) -> None:
        self.refresh()


_CONSOLE = Console(width=1000, color_system=None)  # only to wrap and split; the colours are the styles'


def _printable(text: str) -> str:
    """Without control characters: a program's output must not reach the terminal as commands."""
    return "".join(c if c.isprintable() or c == "\t" else "\ufffd" for c in text)
