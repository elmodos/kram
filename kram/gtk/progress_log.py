"""The progress dialog's log for GTK (kram.app.progress_log): a text view, so that its text can be selected and
copied, with a paragraph per row. The time and the state's mark stand before the text on tab stops, and what wraps goes
on under the text; the amount, the bar and the percentage are drawn in the row's right margin."""
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango

from ..app.progress_log import LogRow

MARKS = {"done": "✓", "failed": "✗", "warning": "!", "skipped": "•"}
SPINNER = "◐◓◑◒"
SPIN_MS = 200
COLORS = {"done": "#2e9e4f", "failed": "#d0302c", "warning": "#b8860b"}  # readable on light and dark backgrounds
GAP = 8           # between the columns of a row
MARGIN = 6
BAR_WIDTH, BAR_HEIGHT = 70, 5


# feature: DIALOG_PROGRESS_LOG_WRAP
class ProgressLogView(Gtk.TextView):
    __gtype_name__ = "KramProgressLogView"

    def __init__(self):
        super().__init__(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=MARGIN,
                         right_margin=MARGIN, top_margin=4, bottom_margin=4)
        self.rows: list[LogRow] = []
        self._mark_x = self._measure("00:00:00") + GAP
        self._text_x = self._mark_x + max(map(self._measure, (*MARKS.values(), *SPINNER))) + GAP
        self._size_width, self._percent_width = self._measure("1000.0 MB"), self._measure("100%")
        tabs = Pango.TabArray.new(2, True)
        tabs.set_tab(0, Pango.TabAlign.LEFT, self._mark_x)
        tabs.set_tab(1, Pango.TabAlign.LEFT, self._text_x)
        buffer = self.get_buffer()
        buffer.create_tag("row", left_margin=MARGIN, indent=-self._text_x, tabs=tabs)  # Pango hangs the other lines
        buffer.create_tag("muted", foreground_rgba=_faded(self.get_color(), 0.65))
        buffer.create_tag("output", family="monospace")
        for state, colour in COLORS.items():
            buffer.create_tag(state, foreground=colour)
        self._frame, self._spin = 0, 0
        self.connect("unrealize", lambda _w: self._stop())

    def _measure(self, text: str) -> int:
        return self.create_pango_layout(text).get_pixel_size()[0]

    # ---------------------------------------------------------------- the rows

    def splice(self, at: int, removed: int, rows: list[LogRow]) -> None:
        buffer = self.get_buffer()
        for i, row in enumerate(rows[:removed]):
            old, self.rows[at + i] = self.rows[at + i], row
            if self._look(old) != self._look(row):
                self._write(at + i)
        for i, row in enumerate(rows[removed:], start=at + removed):
            if self.rows:  # an empty buffer has a line already
                where = buffer.get_end_iter() if i == len(self.rows) else buffer.get_iter_at_line(i)[1]
                buffer.insert(where, "\n")
            self.rows.insert(i, row)
            self._write(i)
        if self.rows and self.rows[-1].running and not self._spin:
            self._spin = GLib.timeout_add(SPIN_MS, self._turn)
        self.queue_draw()  # the bars

    def _look(self, row: LogRow) -> tuple:
        """What the row's paragraph is made of; the rest is drawn beside it."""
        return row.time, row.state, row.text, row.output, self._room(row)

    def _room(self, row: LogRow) -> int:
        """What the row's text leaves free on its right. It does not follow the numbers: the lines would jump."""
        if row.percent is not None:
            return GAP + BAR_WIDTH + (GAP + self._size_width if row.amount else 0) + GAP + self._percent_width
        return GAP + self._size_width if row.size else 0

    def _write(self, index: int) -> None:
        row, buffer = self.rows[index], self.get_buffer()
        start = buffer.get_iter_at_line(index)[1]
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        buffer.delete(start, end)
        mark = SPINNER[self._frame] if row.running else MARKS.get(row.state, "")
        line = ["row"]
        if room := self._room(row):
            name = f"room-{room}"
            if buffer.get_tag_table().lookup(name) is None:
                buffer.create_tag(name, right_margin=MARGIN + room)
            line.append(name)
        colour = [row.state] if row.state in COLORS else []
        words = colour if row.state in ("failed", "warning") else ["muted", "output"] if row.output else []
        for text, tags in ((row.time + "\t", ["muted"]), (mark + "\t", colour), (row.text, words)):
            if text:
                buffer.insert_with_tags_by_name(self._line_end(index), text, *line, *tags)

    def _line_end(self, index: int) -> Gtk.TextIter:
        it = self.get_buffer().get_iter_at_line(index)[1]
        if not it.ends_line():
            it.forward_to_line_end()
        return it

    def _turn(self) -> bool:
        """The next frame of the mark of every row that runs: those are at the end."""
        self._frame = (self._frame + 1) % len(SPINNER)
        buffer = self.get_buffer()
        index = len(self.rows) - 1
        while index >= 0 and self.rows[index].running:
            at = len(self.rows[index].time) + 1
            start = buffer.get_iter_at_line_offset(index, at)[1]
            tags = start.get_tags()
            buffer.delete(start, buffer.get_iter_at_line_offset(index, at + 1)[1])
            buffer.insert_with_tags(buffer.get_iter_at_line_offset(index, at)[1], SPINNER[self._frame], *tags)
            index -= 1
        if index == len(self.rows) - 1:
            self._spin = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _stop(self) -> None:
        if self._spin:
            GLib.source_remove(self._spin)
            self._spin = 0

    # ---------------------------------------------------------------- beside the text

    # feature: DIALOG_PROGRESS_LIVE_ROWS
    def do_snapshot_layer(self, layer: Gtk.TextViewLayer, snapshot: Gtk.Snapshot) -> None:
        if layer != Gtk.TextViewLayer.ABOVE_TEXT or not self.rows:
            return
        area = self.get_visible_rect()  # the layer is in the buffer's coordinates
        it, _top = self.get_line_at_y(area.y)
        for index in range(it.get_line(), len(self.rows)):
            place = self.get_iter_location(self.get_buffer().get_iter_at_line(index)[1])
            if place.y > area.y + area.height:
                break
            if self._room(self.rows[index]):
                self._draw_beside(snapshot, self.rows[index], area.x + area.width - MARGIN, place.y, place.height)

    def _draw_beside(self, snapshot: Gtk.Snapshot, row: LogRow, right: float, top: float, height: float) -> None:
        ink, percent = self.get_color(), row.percent

        def words(text: str, colour: Gdk.RGBA) -> None:
            layout = self.create_pango_layout(text)
            width, tall = layout.get_pixel_size()
            snapshot.save()
            snapshot.translate(Graphene.Point().init(right - width, top + (height - tall) / 2))
            snapshot.append_layout(layout, colour)
            snapshot.restore()

        def bar(width: float, colour: Gdk.RGBA) -> None:
            shape = Gsk.RoundedRect()
            shape.init_from_rect(Graphene.Rect().init(right - BAR_WIDTH, top + (height - BAR_HEIGHT) / 2, width,
                                                      BAR_HEIGHT), BAR_HEIGHT / 2)
            snapshot.push_rounded_clip(shape)
            snapshot.append_color(colour, shape.bounds)
            snapshot.pop()

        if percent is not None:
            words(f"{percent}%", ink)
            right -= self._percent_width + GAP
        if row.size:
            words(row.size, ink if percent is not None else _faded(ink, 0.65))
            right -= self._size_width + GAP
        if percent is not None:
            bar(BAR_WIDTH, _faded(ink, 0.18))
            if percent:
                bar(BAR_WIDTH * percent / 100, Adw.StyleManager.get_default().get_accent_color_rgba())

    def do_copy_clipboard(self) -> None:
        """Plain text, a line per row, without the tabs that line the columns up."""
        bounds = self.get_buffer().get_selection_bounds()
        if bounds:
            text = self.get_buffer().get_text(*bounds, False)
            self.get_clipboard().set("\n".join(" ".join(part for part in line.split("\t") if part)
                                               for line in text.split("\n")))


def _faded(colour: Gdk.RGBA, alpha: float) -> Gdk.RGBA:
    out = colour.copy()
    out.alpha *= alpha
    return out
