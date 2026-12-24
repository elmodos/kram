"""An update source's page in place of the package list (kram.app.other_updates.Page): its updates in a table with
the source's own columns, or, while it is off, what it does and Turn On (UPDATE_SOURCES.md S7, D21); for Other
Updates itself, a card per installed source (D25)."""
from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..app.other_updates import Card, Page, Row
from ..i18n import _
from .icons import icon
from .links import open_web_link

NOTE_ROLE = Qt.ItemDataRole.UserRole + 1  # a line under a row: not a row of its own


class _Item(QTreeWidgetItem):
    """A row that sorts by its column's type (other_updates.sort_key), not by its text."""

    def __init__(self, row: Row):
        super().__init__(row.cells)
        self.row = row

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        column = self.treeWidget().sortColumn() if self.treeWidget() else 0
        if not isinstance(other, _Item):
            return False
        return self.row.keys[column] < other.row.keys[column]


def _label(text: str = "", bold: bool = False, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if bold:
        font = QFont(label.font())
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.3)
        label.setFont(font)
    return label


# feature: SOURCES_LIST
class SourcePage(QStackedWidget):
    """`turnOn(source_id)`: Turn On of a source that is off; `openSettings(source_id, key)`: its settings page, at a
    setting's field for a `key` (Configure…, an error's Settings…); `toggled(source_id, item id)`: a row's box was
    ticked or cleared (Space, a click); `openAllSettings()`: the Update Sources page."""
    turnOn = Signal(str)
    openSettings = Signal(str, str)
    openAllSettings = Signal()  # the overview's Update Sources Settings…: the page of every source
    toggled = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.page: Page | None = None

        # a source that is on: its updates
        listing = QWidget()
        lay = QVBoxLayout(listing)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.notice = _label()
        self.notice.setContentsMargins(8, 6, 8, 6)
        self.notice.setVisible(False)
        lay.addWidget(self.notice)
        # feature: SOURCES_ERROR_ACTIONS
        self.error_settings = QPushButton(QIcon.fromTheme("configure"), _("Settings…"))
        self.error_settings.clicked.connect(
            lambda: self.page and self.openSettings.emit(self.page.source_id, self.page.error_key))
        self.error_web = QPushButton(QIcon.fromTheme("internet-web-browser"), _("Open Web Page"))
        self.error_web.clicked.connect(lambda: self.page and open_web_link(QUrl(self.page.error_url)))
        self.error_actions = QWidget()
        row = QHBoxLayout(self.error_actions)
        row.setContentsMargins(8, 0, 8, 6)
        row.addWidget(self.error_settings)
        row.addWidget(self.error_web)
        row.addStretch(1)
        self.error_actions.setVisible(False)
        lay.addWidget(self.error_actions)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setItemsExpandable(False)
        self._filling = False
        # feature: SOURCES_MARK
        self.table.itemChanged.connect(self._item_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        lay.addWidget(self.table, 1)
        self.empty = _label()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setVisible(False)
        lay.addWidget(self.empty, 1)
        self.addWidget(listing)

        # a source that is off (D21)
        off = QWidget()
        lay = QVBoxLayout(off)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)
        self.off_title = _label(bold=True)
        self.off_description = _label()
        self.off_text = _label()
        lay.addWidget(self.off_title)
        lay.addWidget(self.off_description)
        lay.addWidget(self.off_text)
        buttons = QHBoxLayout()
        self.turn_on = QPushButton(QIcon.fromTheme("system-run"), _("Turn On"))
        self.turn_on.clicked.connect(lambda: self.page and self.turnOn.emit(self.page.source_id))
        self.settings = QPushButton(QIcon.fromTheme("configure"), _("Settings…"))
        self.settings.clicked.connect(lambda: self.page and self.openSettings.emit(self.page.source_id,
                                                                                   self.page.setup_key))
        buttons.addWidget(self.turn_on)
        buttons.addWidget(self.settings)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        lay.addStretch(1)
        self.addWidget(off)

        # Other Updates itself: a card per installed source (D25)
        overview = QWidget()
        lay = QVBoxLayout(overview)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)
        self.overview_title = _label(bold=True)
        self.overview_description = _label()
        self.all_settings = QPushButton(QIcon.fromTheme("configure"), _("Update Sources Settings…"))
        self.all_settings.clicked.connect(self.openAllSettings.emit)
        head = QHBoxLayout()
        head.addWidget(self.overview_title, 1)
        head.addWidget(self.all_settings, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        lay.addWidget(self.overview_description)
        self.cards_box = QVBoxLayout()
        self.cards_box.setSpacing(10)
        lay.addLayout(self.cards_box)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(overview)
        self.addWidget(scroll)
        self.cards: list[QFrame] = []

    def show_page(self, page: Page, off_text: str = "") -> None:
        same = self.page is not None and self.page.source_id == page.source_id
        self.page = page
        if page.overview:
            self._show_overview(page)
            return
        if not page.on or page.setup:
            self.off_title.setText(page.name)
            self.off_description.setText(page.description)
            # feature: SOURCES_NEEDS_SETUP
            text = page.empty_text if page.setup else off_text
            self.off_text.setText(text)
            self.off_text.setVisible(bool(text))
            self.turn_on.setVisible(not page.on)
            self.settings.setText(_("Configure…") if page.setup else _("Settings…"))
            self.setCurrentIndex(1)
            return
        self.setCurrentIndex(0)
        lines = ([_("The last check failed: {error}").format(error=page.error)] if page.error else []) + page.warnings
        self.notice.setText("\n".join(lines))
        self.notice.setVisible(bool(lines))
        self.error_settings.setVisible(page.error_settings)
        self.error_web.setVisible(bool(page.error_url))
        self.error_actions.setVisible(page.error_settings or bool(page.error_url))
        self._fill(page, keep_sort=same)

    # feature: SOURCES_OVERVIEW
    def _show_overview(self, page: Page) -> None:
        self.overview_title.setText(page.name)
        self.overview_description.setText(page.description)
        for card in self.cards:
            self.cards_box.removeWidget(card)
            card.deleteLater()
        self.cards = [self._card(c) for c in page.cards]
        for card in self.cards:
            self.cards_box.addWidget(card)
        self.setCurrentIndex(2)

    def _card(self, card: Card) -> QFrame:
        """A source on the overview: its line with its icon, what it does, and its buttons."""
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame.source_id = card.source_id  # for the tests
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 10)
        top = QHBoxLayout()
        image = QLabel()
        image.setPixmap(icon(("theme", card.icon)).pixmap(22, 22))
        top.addWidget(image)
        title = _label(card.title)
        font = QFont(title.font())
        font.setBold(True)
        title.setFont(font)
        top.addWidget(title, 1)
        lay.addLayout(top)
        for text in (card.description, card.detail):
            if text:
                lay.addWidget(_label(text))
        buttons = QHBoxLayout()
        if not card.on:
            turn_on = QPushButton(QIcon.fromTheme("system-run"), _("Turn On"))
            turn_on.clicked.connect(lambda: self.turnOn.emit(card.source_id))
            buttons.addWidget(turn_on)
        settings = QPushButton(QIcon.fromTheme("configure"), _("Configure…") if card.setup else _("Settings…"))
        settings.clicked.connect(lambda: self.openSettings.emit(card.source_id, card.setup_key))
        buttons.addWidget(settings)
        buttons.addStretch(1)
        lay.addLayout(buttons)
        frame.buttons = [buttons.itemAt(i).widget() for i in range(buttons.count() - 1)]  # for the tests
        return frame

    # feature: SOURCES_ITEM_WEB_PAGE
    def row_menu(self, item: QTreeWidgetItem | None) -> QMenu | None:
        """A row's menu: Open Web Page, when the source gave the update a page."""
        if not isinstance(item, _Item):
            return None
        menu = QMenu(self)
        action = menu.addAction(QIcon.fromTheme("internet-web-browser"), _("Open Web Page"))
        action.setEnabled(bool(item.row.url))
        url = item.row.url
        action.triggered.connect(lambda: open_web_link(QUrl(url)))
        return menu

    def _row_menu(self, pos: QPoint) -> None:
        if (menu := self.row_menu(self.table.itemAt(pos))) is not None:
            menu.exec(self.table.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if not self._filling and column == 0 and isinstance(item, _Item) and self.page is not None:
            # once the click is handled: what the toggle does may rebuild the list, and deleting the item inside
            # its own QTreeWidgetItem.setData crashes
            source_id, row_id = self.page.source_id, item.row.id
            QTimer.singleShot(0, self, lambda: self.toggled.emit(source_id, row_id))

    def _fill(self, page: Page, keep_sort: bool) -> None:
        self._filling = True
        try:
            if keep_sort and self._update(page):
                return
            self._refill(page, keep_sort)
        finally:
            self._filling = False

    def _update(self, page: Page) -> bool:
        """The same rows again (a mark changed, a check found the same): their boxes and texts in place, so that
        the selection and the scrolling stay. False when the rows differ."""
        items = {}
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            items[item.row.id] = item
        if set(items) != {r.id for r in page.rows} or len(items) != len(page.rows):
            return False
        for row in page.rows:
            item = items[row.id]
            if (item.row.note, item.row.warning) != (row.note, row.warning):
                return False
            item.row = row
            for i, text in enumerate(row.cells):
                item.setText(i, text)
            item.setCheckState(0, Qt.CheckState.Checked if row.marked else Qt.CheckState.Unchecked)
        return True

    def _refill(self, page: Page, keep_sort: bool) -> None:
        table = self.table
        column, order = table.sortColumn(), table.header().sortIndicatorOrder()
        table.setSortingEnabled(False)
        table.clear()
        table.setColumnCount(len(page.columns))
        table.setHeaderLabels(page.columns)
        for row in page.rows:
            item = _Item(row)
            item.setIcon(0, icon(("theme", row.icon)))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked if row.marked else Qt.CheckState.Unchecked)
            # feature: SOURCES_SHADOWS_WARNING
            for text, warn in ((row.note, False), (row.warning, True)):
                if not text:
                    continue
                line = QTreeWidgetItem([("⚠ " if warn else "") + text])
                line.setData(0, NOTE_ROLE, True)
                line.setFlags(Qt.ItemFlag.ItemIsEnabled)
                font = QFont(line.font(0))
                font.setItalic(not warn)
                line.setFont(0, font)
                if warn:
                    line.setForeground(0, Qt.GlobalColor.darkYellow)
                item.addChild(line)
            table.addTopLevelItem(item)
            for i in range(item.childCount()):
                item.child(i).setFirstColumnSpanned(True)
        table.expandAll()
        table.setSortingEnabled(True)
        table.sortByColumn(column if keep_sort and column >= 0 else 0,
                           order if keep_sort else Qt.SortOrder.AscendingOrder)
        for i in range(len(page.columns)):
            table.resizeColumnToContents(i)
        empty = not page.rows
        self.empty.setText(page.empty_text)
        self.empty.setVisible(empty)
        table.setVisible(not empty)

    def row_ids(self) -> list[str]:
        """The rows' ids in the order shown (for the tests)."""
        return [self.table.topLevelItem(i).row.id for i in range(self.table.topLevelItemCount())]
