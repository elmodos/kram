"""The package list's columns on the settings window's Appearance page (docs/TUI_SPEC.md §10.18): which columns the
list shows, in which order, how wide. The GUIs do this in the list's header too (its context menu, dragging and
resizing); a terminal has this table for it.

A row per column after S: Package first, which is always shown and always first (it names the row), then the
hideable ones (kram.app.columns.HIDEABLE) in their order. `space` shows or hides one, `alt+↑ ↓` moves it, `<` `>`
narrow and widen it; the Summary takes the room the others leave, and Package is as wide as most names until it is
given a width. Every change goes into the setting (kram.app.preferences.TUI_COLUMNS) at once, and the list follows
it; so does this table, when the setting changes elsewhere (Restore Defaults).
"""
import json
from collections.abc import Callable

from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Static

from ..app import preferences
from ..app.columns import COL_NAME, COL_SUMMARY
from ..i18n import _, pgettext
from .package_list import RESIZABLE, WIDTH_RANGE, WIDTHS, Columns, column_label
from .palette import role
from .table import Column, Table
from .widgets import hint

STEP = 1  # cells per `<` / `>`


def saved_columns() -> Columns:
    try:
        return Columns.from_dict(json.loads(preferences.value(preferences.TUI_COLUMNS)))
    except (TypeError, ValueError):
        return Columns()


class ColumnsTable(Table):
    """↑ on the first row and ↓ on the last leave the table for the page's previous or next field."""

    def action_move(self, d: int) -> None:
        edge = self.cursor + d < 0 or self.cursor + d >= len(self.keys)
        if edge and hasattr(self.screen, "action_field"):
            self.screen.action_field(d)
        else:
            super().action_move(d)


# feature: LIST_COLUMNS, SETTINGS_COLUMNS
class ColumnsEditor(Vertical):
    """`shown_width(col)` is the width the list gives a column now (Package's, before the user gives it one)."""

    BINDINGS = [
        Binding("space", "toggle", show=False),
        Binding("alt+up", "move(-1)", show=False),
        Binding("alt+down", "move(1)", show=False),
        Binding("less_than_sign", "width(-1)", show=False),
        Binding("greater_than_sign", "width(1)", show=False),
    ]
    DEFAULT_CSS = """
    ColumnsEditor { height: auto; width: 1fr; max-width: 48; }
    ColumnsEditor #column-list { height: auto; }
    ColumnsEditor #column-keys { height: 1; }
    """

    def __init__(self, shown_width: Callable[[int], int] = lambda _col: 0, id: str | None = None):
        super().__init__(id=id)
        self.columns = saved_columns()
        self.shown_width = shown_width

    def compose(self) -> ComposeResult:
        g = self.app.glyphs
        yield ColumnsTable([Column("on", pgettext("short column header", "On"), 3, 3),
                     Column("column", pgettext("column of the list", "Column"), 12),
                     Column("width", pgettext("column width", "Width"), 6, 6, right=True)],
                    self._cell, g.ellipsis, id="column-list")
        yield Static(hint(("space", _("show")), (f"alt+{g.up} {g.down}", _("move")), ("< >", _("width"))),
                     id="column-keys", classes="muted")

    def on_mount(self) -> None:
        table = self.query_one(Table)
        table.set_rows(self.rows())
        table.styles.height = len(self.rows()) + 1
        preferences.watch(self._pref_changed)

    def on_unmount(self) -> None:
        preferences.unwatch(self._pref_changed)

    def _pref_changed(self, key: str) -> None:
        if key == preferences.TUI_COLUMNS and saved_columns() != self.columns:
            self.columns = saved_columns()
            self._show()

    def rows(self) -> list[int]:
        return [COL_NAME, *self.columns.order]

    def _cell(self, col: int, column: str) -> Text:
        c = self.columns
        match column:
            case "on":
                if col == COL_NAME:  # always shown
                    return Text("[x]", Style(dim=True))
                shown = col not in c.hidden
                return Text("[x]" if shown else "[ ]", role("marked") if shown else Style())
            case "column":
                return Text(column_label(col), Style(dim=True) if col in c.hidden else Style())
            case "width":
                if col in c.widths:
                    return Text(str(c.widths[col]))
                # the summary takes what is left, Package fits the names, until given a width
                return Text(pgettext("column width", "auto") if col in (COL_NAME, COL_SUMMARY) else
                            str(WIDTHS[col]), role("muted"))
        return Text()

    @property
    def current(self) -> int | None:
        return self.query_one(Table).current

    def _show(self) -> None:
        table = self.query_one(Table)
        table.set_rows(self.rows())
        table.redraw()

    def _changed(self) -> None:
        self._show()
        preferences.set_value(preferences.TUI_COLUMNS, json.dumps(self.columns.to_dict()))

    def action_toggle(self) -> None:
        col = self.current
        if col is None or col == COL_NAME:
            return
        self.columns.hidden ^= {col}
        self._changed()

    def action_move(self, d: int) -> None:
        col, order = self.current, self.columns.order
        if col not in order:
            return
        i = order.index(col)
        j = i + d
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            self._changed()  # the cursor stays on its column (Table.set_rows)

    def action_width(self, d: int) -> None:
        col = self.current
        if col not in RESIZABLE:
            return
        low, high = WIDTH_RANGE
        width = self.columns.widths.get(col) or (self.shown_width(col) if col == COL_NAME else WIDTHS[col])
        self.columns.widths[col] = max(low, min(high, width + d * STEP))
        self._changed()
