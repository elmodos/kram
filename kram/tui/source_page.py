"""An update source's page in the Packages panel, in place of the package list (kram.app.other_updates.Page): its
updates in a table with the source's own columns, the note and the shadows warning on lines of their own under a
row; or, while it is off, what it does, `t` Turn On and `o` its settings (UPDATE_SOURCES.md S7, D13, D21)."""
from collections.abc import Hashable

from rich.segment import Segment
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.strip import Strip
from textual.widgets import Static

from ..app import preferences
from ..app.other_updates import Page, Row, sorted_rows
from ..core.marks import Action
from ..core.model import Status
from ..i18n import _
from .glyphs import UNICODE, status_glyphs
from .palette import role
from .table import Column, Table
from .widgets import ChoiceList, hint

NOTE, WARNING = "note", "warning"  # the keys of the lines under a row: (kind, row id)
LINE = "line"  # the cell of such a line: the table's whole width
MARK = "mark"  # the first column: the update's mark, as the package list's status column shows an upgrade's


class SourceTable(Table):
    """The rows and the lines under them, each line as wide as the table; the cursor steps over those lines, on the
    rows only."""

    def render_line(self, y: int) -> Strip:
        row = self.scroll_offset.y + y - 1
        if y == 0 or not 0 <= row < len(self.keys) or self.keys[row][0] == "row":
            return super().render_line(y)
        width = self.scrollable_content_region.width
        base = self.rich_style
        segments = [Segment(" ", base)] + self._cell(self.cell(self.keys[row], LINE), Column(LINE, "", 0), width - 1,
                                                     base, self.app.console)
        return Strip(segments).adjust_cell_length(width, base)

    def go(self, row: int) -> None:
        if not self.keys:
            return
        step = 1 if row >= self.cursor else -1
        row = max(0, min(len(self.keys) - 1, row))
        while 0 <= row < len(self.keys) and self.keys[row][0] != "row":
            row += step
        if not 0 <= row < len(self.keys):  # past the last row: back to it
            row -= step
            while row >= 0 and self.keys[row][0] != "row":
                row -= 1
        if row >= 0:
            super().go(row)


# feature: SOURCES_LIST
class SourcePane(Vertical, can_focus=True):
    BINDINGS = [
        Binding("t", "turn_on", _("Turn On")),
        Binding("o", "settings", _("Settings…")),
        Binding("s", "sort", _("Sort")),
        Binding("space", "toggle", _("Mark or unmark"), show=False),
    ]
    DEFAULT_CSS = """
    SourcePane { height: 1fr; display: none; }
    SourcePane > #source-notice { height: auto; padding: 0 1; }
    SourcePane > #source-text { height: auto; padding: 1 2; }
    """

    def __init__(self, main, ellipsis: str = "…", warning: str = "!", **kw):
        super().__init__(**kw)
        self.main = main
        self.page: Page | None = None
        self.rows: dict[str, Row] = {}
        self.sort: tuple[int, bool] = (0, False)
        self.warning_glyph = warning
        self.notice = Static("", id="source-notice", markup=False)
        self.table = SourceTable([], self._cell, ellipsis, id="source-table")
        self.text = Static("", id="source-text", markup=False)

    def compose(self) -> ComposeResult:
        yield self.notice
        yield self.table
        yield self.text

    # ---------------------------------------------------------------- drawing

    def show_page(self, page: Page, off_text: str = "") -> None:
        if self.page is None or self.page.source_id != page.source_id:
            self.sort = (0, False)
        self.page = page
        if not page.on:
            text = Text(page.name, "bold")
            text.append("\n\n" + "\n\n".join(t for t in (page.description, off_text) if t))
            if not page.overview:  # Other Updates itself (D25): nothing to turn on
                text.append("\n\n")
                text.append_text(hint(("t", _("turn on")), ("o", _("settings"))))
            self._show(text=text)
            return
        lines = ([_("The last check failed: {error}").format(error=page.error)] if page.error else []) + page.warnings
        self.notice.update(Text("\n".join(lines), role("danger")))
        self.notice.display = bool(lines)
        self.table.columns = [Column(MARK, "", 1, 1)] + [Column(str(i), title, max(6, len(title)), 0 if i == 0 else 12, wide=i > 2,
                                     grow=i) for i, title in enumerate(page.columns)]
        self.rows = {r.id: r for r in page.rows}
        self._fill()
        if not page.rows:
            self._show(text=Text(page.empty_text, role("muted")))
        else:
            self._show(table=True)

    def _show(self, table: bool = False, text: Text | None = None) -> None:
        self.table.display = table
        self.text.display = text is not None
        if text is not None:
            self.text.update(text)
        if not table:
            self.notice.display = self.notice.display and self.page is not None and self.page.on

    def _fill(self) -> None:
        keys: list[Hashable] = []
        column, descending = self.sort
        for row in sorted_rows(list(self.rows.values()), column, descending):
            keys.append(("row", row.id))
            if row.note:
                keys.append((NOTE, row.id))
            # feature: SOURCES_SHADOWS_WARNING
            if row.warning:
                keys.append((WARNING, row.id))
        self.table.set_rows(keys)

    def _cell(self, key: Hashable, column: str) -> Text:
        kind, row_id = key
        row = self.rows.get(row_id)
        if row is None:
            return Text("")
        if kind == "row":
            if column == MARK:
                symbols = status_glyphs(self.app.glyphs is UNICODE)  # as the package list's
                return (Text(symbols.marks[Action.UPGRADE], role("marked")) if row.marked
                        else Text(symbols.status[Status.UPGRADABLE], role("upgradable")))
            return Text(row.cells[int(column)])
        if column != LINE:
            return Text("")
        if kind == NOTE:
            return Text("  " + row.note, role("muted"))
        return Text(f"  {self.warning_glyph} {row.warning}", role("danger"))

    def row_ids(self) -> list[str]:
        """The rows' ids in the order shown (for the tests)."""
        return [row_id for kind, row_id in self.table.keys if kind == "row"]

    # ---------------------------------------------------------------- keys

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        page = self.page
        if action == "turn_on":
            return page is not None and not page.on and not page.overview
        if action == "settings":
            return page is not None and not page.overview
        if action in ("sort", "toggle"):
            return page is not None and page.on and bool(page.rows)
        return True

    # feature: SOURCES_MARK
    def action_toggle(self) -> None:
        """Space: mark the update under the cursor with what it requires, or unmark it."""
        key = self.table.current
        if self.page is not None and self.page.on and key is not None and key[0] == "row":
            self.main.browser.other.toggle(self.page.source_id, key[1])

    def on_table_clicked(self, event: Table.Clicked) -> None:
        event.stop()
        if event.column == MARK or event.chain == 2:  # a click on the mark, a double click on the row
            self.table.go(self.table.keys.index(event.key))
            self.action_toggle()

    def action_turn_on(self) -> None:
        if self.page is not None and not self.page.on and not self.page.overview:
            self.main.browser.other.turn_on(self.page.source_id)

    def action_settings(self) -> None:
        if self.page is not None and not self.page.overview:
            self.main.open_preferences(preferences.SOURCE_PAGE + self.page.source_id)

    def action_sort(self) -> None:
        """A column to sort by; the column it is sorted by again: the other way round."""
        if self.page is None:
            return
        items = list(enumerate(self.page.columns))

        def chosen(column: int | None) -> None:
            if column is not None:
                current, descending = self.sort
                self.sort = (column, not descending if column == current else False)
                self._fill()
        self.app.push_screen(ChoiceList(_("Sort by"), items, self.sort[0]), chosen)
