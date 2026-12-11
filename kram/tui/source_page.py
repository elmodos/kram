"""An update source's page in the Packages panel, in place of the package list (kram.app.other_updates.Page): its
updates in a table with the source's own columns, the note and the shadows warning on lines of their own under a
row; or, while it is off, what it does, `t` Turn On and `o` its settings (UPDATE_SOURCES.md S7, D13, D21). A
source that needs setup says what it waits for, `o` Configure…; a failed check offers `o` its settings at the field
to fix and `w` its web page; a row's menu (`.`) its update's web page (protocol 1.1). Other Updates itself lists a
card per installed source (D25): `↑`/`↓` choose one, `t` turns it on, `o` opens its settings; `O` the settings of
every source (Update Sources)."""
from collections.abc import Hashable

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.strip import Strip
from textual.widgets import Static

from ..app import preferences
from ..app.other_updates import Card, Page, Row, sorted_rows
from ..core.marks import Action
from ..core.model import Status
from ..i18n import _
from .glyphs import UNICODE, status_glyphs
from .keymap import CONTEXT_KEYS
from .palette import settings_role as role
from .table import Column, Table
from .widgets import ChoiceList, PopupMenu
from .widgets import settings_hint as hint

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
        Binding("w", "web", _("Open Web Page"), show=False),
        Binding(",".join(CONTEXT_KEYS), "row_menu", _("Context menu"), show=False),
        Binding("O", "all_settings", show=False),
        Binding("up", "card(-1)", show=False),
        Binding("down", "card(1)", show=False),
    ]
    DEFAULT_CSS = """
    SourcePane { height: 1fr; display: none; overflow-y: auto; }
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
        self.card = 0  # the overview: the card `t` and `o` act on

    def compose(self) -> ComposeResult:
        yield self.notice
        yield self.table
        yield self.text

    # ---------------------------------------------------------------- drawing

    def show_page(self, page: Page, off_text: str = "") -> None:
        if self.page is None or self.page.source_id != page.source_id:
            self.sort = (0, False)
        self.page = page
        if page.overview:
            self.card = max(0, min(self.card, len(page.cards) - 1))
            self._show(text=self._overview(page))
            return
        if not page.on or page.setup:
            text = Text(page.name, "bold")
            # feature: SOURCES_NEEDS_SETUP
            more = page.empty_text if page.setup else off_text
            text.append("\n\n" + "\n\n".join(t for t in (page.description, more) if t))
            if page.setup:
                text.append("\n\n")
                text.append_text(hint(("o", _("configure"))))
            else:
                text.append("\n\n")
                text.append_text(hint(("t", _("turn on")), ("o", _("settings"))))
            self._show(text=text)
            return
        lines = ([_("The last check failed: {error}").format(error=page.error)] if page.error else []) + page.warnings
        notice = Text("\n".join(lines), role("danger"))
        # feature: SOURCES_ERROR_ACTIONS
        keys = ([("o", _("settings"))] if page.error_settings else []) + ([("w", _("web page"))] if page.error_url
                                                                          else [])
        if keys:
            notice.append("\n")
            notice.append_text(hint(*keys))
        self.notice.update(notice)
        self.notice.display = bool(lines)
        self.table.columns = [Column(MARK, "", 1, 1)] + [Column(str(i), title, max(6, len(title)), 0 if i == 0 else 12, wide=i > 2,
                                     grow=i) for i, title in enumerate(page.columns)]
        self.rows = {r.id: r for r in page.rows}
        self._fill()
        if not page.rows:
            self._show(text=Text(page.empty_text, role("muted")))
        else:
            self._show(table=True)

    # feature: SOURCES_OVERVIEW
    def _overview(self, page: Page) -> Text:
        """The description, then the cards; the current one's line stands out and ends with its keys."""
        text = Text(page.name, "bold")
        text.append("\n\n" + page.description + "\n")
        g = self.app.glyphs
        keys = ([(f"{g.up} {g.down}", _("choose"))] if len(page.cards) > 1 else []) + [("O", _("update sources settings"))]
        text.append_text(hint(*keys))
        for i, card in enumerate(page.cards):
            current = i == self.card and len(page.cards) > 1
            text.append("\n\n")
            text.append(card.title, role("current") + Style(bold=True) if current else Style(bold=True))
            for line, style in ((card.description, None), (card.detail, role("muted"))):
                if line:
                    text.append("\n" + line, style)
            if i == self.card:
                text.append("\n")
                text.append_text(hint(*self._card_keys(card)))
        return text

    @staticmethod
    def _card_keys(card: Card) -> list[tuple[str, str]]:
        if card.setup:
            return [("o", _("configure"))]
        return ([("t", _("turn on"))] if not card.on else []) + [("o", _("settings"))]

    def current_card(self) -> Card | None:
        page = self.page
        return page.cards[self.card] if page is not None and page.overview and page.cards else None

    def action_card(self, step: int) -> None:
        """`↑`/`↓`: the card above or below."""
        if self.page is not None and self.page.overview and self.page.cards:
            self.card = max(0, min(self.card + step, len(self.page.cards) - 1))
            self._show(text=self._overview(self.page))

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
        if action == "all_settings":
            return page is not None and page.overview
        if action == "card":
            return page is not None and page.overview and len(page.cards) > 1
        if page is not None and page.overview:
            card = self.current_card()
            return card is not None and (not card.on if action == "turn_on" else action == "settings")
        if action == "turn_on":
            return page is not None and not page.on
        if action == "settings":
            return page is not None
        if action == "web":
            return page is not None and bool(page.error_url)
        if action == "row_menu":
            return page is not None and page.on and bool(page.rows)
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
        if (card := self.current_card()) is not None:
            if not card.on:
                self.main.browser.other.turn_on(card.source_id)
        elif self.page is not None and not self.page.on and not self.page.overview:
            self.main.browser.other.turn_on(self.page.source_id)

    def action_settings(self) -> None:
        """`o`: the source's settings; at the field it waits for (needs setup), or at the one its error names."""
        page = self.page
        if (card := self.current_card()) is not None:
            self.main.open_preferences(preferences.SOURCE_PAGE + card.source_id, card.setup_key)
        elif page is not None and not page.overview:
            self.main.open_preferences(preferences.SOURCE_PAGE + page.source_id, page.setup_key or page.error_key)

    def action_all_settings(self) -> None:
        """`O` on the overview: the Update Sources page of the settings."""
        if self.page is not None and self.page.overview:
            self.main.open_preferences(preferences.UPDATE_SOURCES)

    def action_web(self) -> None:
        """`w`: the page the error points at."""
        if self.page is not None and self.page.error_url:
            self.app.ui.open_web_link(self.page.error_url)

    # feature: SOURCES_ITEM_WEB_PAGE
    def row_menu_items(self) -> list[tuple[str, bool]]:
        row = self.current_row()
        return [(_("Open Web Page"), row is not None and bool(row.url))]

    def current_row(self) -> Row | None:
        key = self.table.current
        return self.rows.get(key[1]) if key is not None and key[0] == "row" else None

    def action_row_menu(self) -> None:
        """`.`, the Menu key: the row's menu, next to it."""
        row = self.current_row()
        if row is None:
            return
        line = self.table.cursor - self.table.scroll_offset.y + 1
        at = (self.table.region.x + 2, self.table.region.y + line + 1)

        def chosen(i: int | None) -> None:
            if i == 0 and row.url:
                self.app.ui.open_web_link(row.url)
        self.app.push_screen(PopupMenu(row.name, self.row_menu_items(), at), chosen)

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
