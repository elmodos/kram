"""Settings → Preferences… (docs/PLAN.md §10 "Settings window"): a dialog with the page tree on the left (the update
sources as children of Update Sources, Settings File the last item) and the pages on the right, KPageDialog-like.
Every change applies at once, as the menus' toggles did; there is only Close.

The pages are drawn from the registry (kram.app.preferences): a checkbox per bool, radio buttons or a list per
choice, a number field per int, the columns editor where the columns are. Every widget follows the setting, so a
change elsewhere (the header's menu, the Files tab's switch, Restore Defaults) shows here at once.
"""
import html

import shiboken6
from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QUrl
from PySide6.QtGui import QFont, QIcon, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..app import preferences
from ..app import settings_window as sw
from ..app import source_settings as fields
from ..app.columns import column_title
from ..app.preferences import Pref
from ..i18n import _
from ..sources import secrets
from .files import show_in_file_manager
from .links import open_web_link
from .update_checks import UpdateChecksPage

TOOLKIT = "qt"
NAV_WIDTH = 210
SOURCE_ICON = QSize(32, 32)


def _dimmed(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    palette = label.palette()
    color = palette.color(QPalette.ColorRole.WindowText)
    color.setAlpha(170)
    palette.setColor(QPalette.ColorRole.WindowText, color)
    label.setPalette(palette)
    return label


def _block() -> QWidget:
    """A part of a page that is shown or hidden as one."""
    block = QWidget()
    lay = QVBoxLayout(block)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    return block


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


def _title(text: str) -> QLabel:
    label = QLabel(text)
    font = QFont(label.font())
    font.setPointSizeF(font.pointSizeF() * 1.35)
    label.setFont(font)
    return label


def _indented(widget: QWidget, by: int = 24) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(by, 0, 0, 0)
    row.addWidget(widget)
    return row


class PrefWidgets:
    """The widgets of the registry's settings on a page, each following its setting. `parent`: the dialog, over
    which a question or a folder chooser opens."""

    def __init__(self, parent: QWidget | None = None):
        self.parent = parent
        self.refreshers: dict[str, list] = {}  # key → functions that show the setting's value again
        self.focus: dict[str, QWidget] = {}     # key → the widget that takes the focus when the page opens at it

    def add(self, lay: QVBoxLayout, p: Pref) -> None:
        if p.kind == "bool":
            self._bool(lay, p)
        elif p.kind == "choice":
            self._choice(lay, p)
        elif p.kind == "int":
            self._int(lay, p)
        elif p.kind == "folders":
            self._folders(lay, p)
        elif p.kind == "secret":
            self._secret(lay, p)
        elif p.kind == "columns":
            editor = ColumnsEditor()
            lay.addWidget(editor)
            self.refreshers.setdefault(p.key, []).append(editor.load)
        if p.tip and p.kind != "bool":
            # feature: SETTINGS_SOURCE_HELP_LINK
            lay.addWidget(_dimmed(p.tip))
        if p.link:
            button = QPushButton(QIcon.fromTheme("internet-web-browser"), fields.link_title(p))
            button.setObjectName(p.key + "/link")
            button.clicked.connect(lambda: fields.open_link(p, lambda url: open_web_link(QUrl(url))))
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch(1)
            lay.addLayout(row)

    def changed(self, key: str) -> None:
        for refresh in self.refreshers.get(key, ()):
            refresh()

    def _bool(self, lay: QVBoxLayout, p: Pref) -> None:
        box = QCheckBox(p.label)
        box.setChecked(bool(preferences.value(p)))
        box.toggled.connect(lambda on: preferences.set_value(p, on))
        lay.addWidget(box)
        if p.tip:
            lay.addLayout(_indented(_dimmed(p.tip)))

        def load():
            if box.isChecked() != bool(preferences.value(p)):
                with QSignalBlocker(box):  # showing a restored value does not write it back
                    box.setChecked(bool(preferences.value(p)))
        self.refreshers.setdefault(p.key, []).append(load)

    def _choice(self, lay: QVBoxLayout, p: Pref) -> None:
        if len(p.choices) <= 3:  # a few: all of them in sight
            lay.addWidget(QLabel(p.label + ":"))
            group = QButtonGroup(lay)
            buttons = []
            for value, label in p.choices:
                button = QRadioButton(label)
                button.setChecked(preferences.value(p) == value)
                button.toggled.connect(lambda on, v=value: on and preferences.set_value(p, v))
                group.addButton(button)
                buttons.append((value, button))
                lay.addLayout(_indented(button, 12))

            def load():
                for value, button in buttons:
                    if button.isChecked() != (preferences.value(p) == value):
                        with QSignalBlocker(button):
                            button.setChecked(preferences.value(p) == value)
            self.refreshers.setdefault(p.key, []).append(load)
            return
        row = QHBoxLayout()
        row.addWidget(QLabel(p.label + ":"))
        combo = QComboBox()
        for value, label in p.choices:
            combo.addItem(label, value)
        combo.setCurrentIndex(combo.findData(preferences.value(p)))
        combo.currentIndexChanged.connect(lambda i: preferences.set_value(p, combo.itemData(i)))
        combo.setObjectName(p.key)
        row.addWidget(combo)
        row.addStretch(1)
        lay.addLayout(row)

        def load():
            index = combo.findData(preferences.value(p))
            if combo.currentIndex() != index:
                with QSignalBlocker(combo):
                    combo.setCurrentIndex(index)
        self.refreshers.setdefault(p.key, []).append(load)

    # feature: SETTINGS_SOURCE_FOLDERS
    def _folders(self, lay: QVBoxLayout, p: Pref) -> None:
        lay.addWidget(QLabel(fields.field_label(p) + ":"))
        tree = QTreeWidget()
        tree.setObjectName(p.key)
        tree.setColumnCount(2)
        tree.setHeaderHidden(True)
        tree.setRootIsDecorated(False)
        tree.setMaximumHeight(140)
        lay.addWidget(tree)
        add = QPushButton(QIcon.fromTheme("list-add"), fields.add_folder_label())
        remove = QPushButton(QIcon.fromTheme("list-remove"), fields.remove_folder_label())
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        lay.addLayout(row)
        filling = []

        def load():
            filling.append(True)
            folders = fields.folders(p)
            items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
            if [i.text(0) for i in items] == [f.path for f in folders]:
                # the same folders: only a Recursive box changed. Its item stays: rebuilding the list here, from the
                # item's own itemChanged, deletes it inside QTreeWidgetItem.setData, which then crashes
                for item, folder in zip(items, folders, strict=True):
                    item.setCheckState(1, Qt.CheckState.Checked if folder.recursive else Qt.CheckState.Unchecked)
                filling.pop()
                return
            tree.clear()
            for folder in folders:
                item = QTreeWidgetItem([folder.path, fields.recursive_label()])
                item.setIcon(0, QIcon.fromTheme("folder"))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(1, Qt.CheckState.Checked if folder.recursive else Qt.CheckState.Unchecked)
                item.setToolTip(1, fields.recursive_tip())
                tree.addTopLevelItem(item)
            tree.resizeColumnToContents(0)
            remove.setEnabled(bool(tree.selectedItems()))
            filling.pop()

        def ticked(item: QTreeWidgetItem, column: int) -> None:
            if not filling and column == 1:
                fields.set_recursive(p, tree.indexOfTopLevelItem(item), item.checkState(1) == Qt.CheckState.Checked)

        def choose() -> None:
            path = QFileDialog.getExistingDirectory(self.parent, fields.add_folder_label())
            if path:
                fields.add_folder(p, path)

        tree.itemChanged.connect(ticked)
        tree.itemSelectionChanged.connect(lambda: remove.setEnabled(bool(tree.selectedItems())))
        add.clicked.connect(choose)
        remove.clicked.connect(lambda: tree.currentItem() and fields.remove_folder(
            p, tree.indexOfTopLevelItem(tree.currentItem())))
        load()
        self.refreshers.setdefault(p.key, []).append(load)
        self.focus[p.key] = add

    # feature: SETTINGS_SOURCE_SECRET
    def _secret(self, lay: QVBoxLayout, p: Pref) -> None:
        lay.addWidget(QLabel(fields.field_label(p) + ":"))
        entry = QLineEdit()
        entry.setObjectName(p.key)
        entry.setEchoMode(QLineEdit.EchoMode.Password)
        show = QPushButton(fields.show_label())
        show.setCheckable(True)
        keep = QPushButton(QIcon.fromTheme("document-save"), fields.keep_label())
        forget = QPushButton(QIcon.fromTheme("edit-delete"), fields.forget_label())
        row = QHBoxLayout()
        for widget in (entry, show, keep, forget):
            row.addWidget(widget, 1 if widget is entry else 0)
        lay.addLayout(row)
        note = _dimmed("")
        lay.addWidget(note)

        def load():
            note.setText(fields.secret_note(p))
            entry.setPlaceholderText(fields.secret_placeholder(p))
            forget.setEnabled(bool(fields.secret_where(p)))
            keep.setEnabled(bool(entry.text().strip()))

        def shown(on: bool) -> None:
            entry.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
            show.setText(fields.hide_label() if on else fields.show_label())

        def save() -> None:
            value = entry.text().strip()
            if not value:
                return
            try:
                fields.keep_secret(p, value)
            except secrets.Unavailable:
                question = fields.file_question(p)
                box = QMessageBox(QMessageBox.Icon.Warning, question.title, question.text,
                                  QMessageBox.StandardButton.Cancel, self.parent)
                box.setInformativeText(question.informative)
                in_file = box.addButton(question.buttons[0].label, QMessageBox.ButtonRole.AcceptRole)
                box.setDefaultButton(QMessageBox.StandardButton.Cancel)
                box.exec()
                if box.clickedButton() is not in_file:
                    return
                fields.keep_secret(p, value, file_ok=True)
            entry.clear()

        show.toggled.connect(shown)
        entry.textChanged.connect(lambda text: keep.setEnabled(bool(text.strip())))
        entry.returnPressed.connect(save)
        keep.clicked.connect(save)
        forget.clicked.connect(lambda: fields.forget_secret(p))
        load()
        self.refreshers.setdefault(p.key, []).append(load)
        self.focus[p.key] = entry

    def _int(self, lay: QVBoxLayout, p: Pref) -> None:
        row = QHBoxLayout()
        row.addWidget(QLabel(p.label))
        spin = QSpinBox()
        spin.setRange(*p.range)
        spin.setValue(preferences.value(p))
        spin.setSuffix(preferences.suffix(p, spin.value()))
        spin.valueChanged.connect(lambda v: (spin.setSuffix(preferences.suffix(p, v)), preferences.set_value(p, v)))
        row.addWidget(spin)
        row.addStretch(1)
        lay.addLayout(row)

        def load():
            if spin.value() != preferences.value(p):
                with QSignalBlocker(spin):
                    spin.setValue(preferences.value(p))
                spin.setSuffix(preferences.suffix(p, spin.value()))
        self.refreshers.setdefault(p.key, []).append(load)


# feature: SETTINGS_COLUMNS
class ColumnsEditor(QWidget):
    """The package list's columns that may be hidden, in its order: a tick shows one, Move Up and Move Down move it.
    The list in the window follows at once (kram.qt.package_view), and this follows the list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemChanged.connect(self._ticked)
        self.list.currentRowChanged.connect(self._update_buttons)
        self.up = QPushButton(QIcon.fromTheme("go-up"), _("Move Up"))
        self.down = QPushButton(QIcon.fromTheme("go-down"), _("Move Down"))
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        buttons = QVBoxLayout()
        buttons.addWidget(self.up)
        buttons.addWidget(self.down)
        buttons.addStretch(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.list, 1)
        row.addLayout(buttons)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(_dimmed(_("Status, Origin and Package are always shown. Widths are set by dragging the "
                                "titles; right-clicking them shows and hides columns too.")))
        self._loading = False
        self.load()
        self.list.setCurrentRow(0)
        self.list.setFixedHeight(self.list.sizeHintForRow(0) * self.list.count() + 2 * self.list.frameWidth() + 4)

    def load(self) -> None:
        order, hidden = preferences.shown_columns(TOOLKIT)
        current = self.order()[self.list.currentRow()] if self.list.currentRow() >= 0 else None
        self._loading = True
        self.list.clear()
        for col in order:
            item = QListWidgetItem(column_title(col))
            item.setData(Qt.ItemDataRole.UserRole, col)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if col in hidden else Qt.CheckState.Checked)
            self.list.addItem(item)
        self._loading = False
        if current is not None:
            self.list.setCurrentRow(order.index(current))
        self._update_buttons()

    def order(self) -> list[int]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def hidden(self) -> set[int]:
        return {self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() != Qt.CheckState.Checked}

    def _save(self) -> None:
        preferences.set_shown_columns(TOOLKIT, self.order(), self.hidden())

    def _ticked(self, _item) -> None:
        if not self._loading:
            self._save()

    def move(self, by: int) -> None:
        row = self.list.currentRow()
        target = row + by
        if row < 0 or not 0 <= target < self.list.count():
            return
        order, hidden = self.order(), self.hidden()
        order.insert(target, order.pop(row))
        preferences.set_shown_columns(TOOLKIT, order, hidden)  # load() shows it, the cursor on the same column
        self._update_buttons()

    def _update_buttons(self, *_args) -> None:
        row = self.list.currentRow()
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < self.list.count() - 1)


def _page(title: str) -> tuple[QScrollArea, QVBoxLayout]:
    """A page: its title, then what `lay` gets; it scrolls when the window is short."""
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(18, 8, 12, 8)
    lay.setSpacing(8)
    lay.addWidget(_title(title))
    scroll = QScrollArea()
    scroll.setWidget(inner)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    return scroll, lay


class SettingsDialog(QDialog):
    """`mark_package(name)`: marks the package of a source that is not installed (Mark for Installation)."""

    def __init__(self, parent=None, mark_package=None):
        super().__init__(parent)
        self.setWindowTitle(sw.window_title())
        self.resize(820, 600)
        self.mark_package = mark_package
        self.prefs = PrefWidgets(self)
        self.nav = QTreeWidget()
        self.nav.setHeaderHidden(True)
        self.nav.setIconSize(QSize(22, 22))
        self.nav.setFixedWidth(NAV_WIDTH)
        self.nav.setRootIsDecorated(False)
        self.nav.setIndentation(18)
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}         # page id → its widget in the stack
        self.items: dict[str, QTreeWidgetItem] = {}  # page id → its entry in the tree
        self.update_checks: UpdateChecksPage | None = None
        self.setup_notes: dict[str, QLabel] = {}  # source id → its "Needs setup" line
        self.source_settings: dict[str, list[QWidget]] = {}  # source id → what its Check for updates hides

        # feature: SETTINGS_WINDOW
        for page in preferences.pages_for(TOOLKIT):
            item = QTreeWidgetItem([page.title])
            item.setIcon(0, QIcon.fromTheme(page.icon))
            item.setData(0, Qt.ItemDataRole.UserRole, page.id)
            self.nav.addTopLevelItem(item)
            self._add(page.id, item, self._build(page))
            if page.id == preferences.UPDATE_SOURCES:
                for source in sw.sources():
                    child = QTreeWidgetItem([source.name])
                    child.setIcon(0, QIcon.fromTheme(source.icon))
                    child.setData(0, Qt.ItemDataRole.UserRole, source.page)
                    item.addChild(child)
                    self._add(source.page, child, self._source_page(source))
                item.setExpanded(True)
        self.nav.currentItemChanged.connect(self._go)
        self.nav.setCurrentItem(self.nav.topLevelItem(0))

        body = QHBoxLayout()
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        outer = QVBoxLayout(self)
        outer.addLayout(body, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        preferences.watch(self._pref_changed)

    def _add(self, page_id: str, item: QTreeWidgetItem, widget: QWidget) -> None:
        self.items[page_id] = item
        self.pages[page_id] = widget
        self.stack.addWidget(widget)

    def show_page(self, page_id: str, focus: str = "") -> None:
        """`focus`: a setting's key, whose field takes the focus (an error's Settings…, Configure…)."""
        self.nav.setCurrentItem(self.items[page_id])
        if (widget := self.prefs.focus.get(focus)) is not None:
            page = self.pages[page_id]
            if isinstance(page, QScrollArea):
                page.ensureWidgetVisible(widget)
            widget.setFocus()

    def current_page(self) -> str:
        return self.nav.currentItem().data(0, Qt.ItemDataRole.UserRole)

    def _go(self, item: QTreeWidgetItem | None, _previous=None) -> None:
        if item is None:
            return
        page_id = item.data(0, Qt.ItemDataRole.UserRole)
        self.stack.setCurrentWidget(self.pages[page_id])
        if page_id == preferences.UPDATE_CHECKS and self.update_checks is not None:
            self.update_checks.refresh()

    def _pref_changed(self, key: str) -> None:
        if shiboken6.isValid(self):
            self.prefs.changed(key)
            if key.startswith(preferences.SOURCE_PAGE):  # turned on or off, or a required setting given
                self._show_state(key.removeprefix(preferences.SOURCE_PAGE).rpartition("/")[0])

    def _show_state(self, source_id: str) -> None:
        """A source turned on or off: its line in the Update Sources list says so."""
        source = sw.source(source_id)
        if source is not None and (note := self.setup_notes.get(source_id)) is not None:
            note.setText(sw.setup_note(source))
            note.setVisible(bool(note.text()))
        if source is not None:
            for widget in self.source_settings.get(source_id, ()):
                widget.setVisible(sw.shows_settings(source))
        for i in range(self.source_list.topLevelItemCount()):
            item = self.source_list.topLevelItem(i)
            if source is not None and item.data(0, Qt.ItemDataRole.UserRole) == source.page:
                item.setText(0, f"{source.name}\n{source.state_text}")

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowActivate and self.update_checks is not None:
            self.update_checks.refresh()  # it can change outside Kram (UpdateChecksPage)
        return super().event(event)

    def done(self, result: int) -> None:
        preferences.unwatch(self._pref_changed)
        if self.update_checks is not None:
            self.update_checks.close_page()
        super().done(result)

    # ---------------------------------------------------------------- the pages

    def _build(self, page: preferences.Page) -> QWidget:
        scroll, lay = _page(page.title)
        if page.id == preferences.UPDATE_CHECKS:
            # feature: SETTINGS_PAGE_UPDATE_CHECKS
            self.update_checks = UpdateChecksPage()
            lay.addWidget(self.update_checks)
        elif page.id == preferences.UPDATE_SOURCES:
            self._sources(lay)
        elif page.id == preferences.SETTINGS_FILE:
            self._settings_file(lay)
        else:
            # feature: SETTINGS_REGISTRY, SETTINGS_PAGE_GENERAL, SETTINGS_PAGE_APPEARANCE, SETTINGS_FILES_VIEW
            self._prefs(lay, page.id)
        lay.addStretch(1)
        return scroll

    def _prefs(self, lay: QVBoxLayout, page_id: str) -> None:
        for i, (group, prefs) in enumerate(preferences.groups(TOOLKIT, page_id)):
            if i:
                lay.addSpacing(10)
            if group:
                lay.addWidget(_heading(group))
            for p in prefs:
                self.prefs.add(lay, p)

    # feature: SETTINGS_PAGE_UPDATE_SOURCES, SOURCES_SETTINGS_STATE
    def _sources(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_dimmed(sw.pages_intro()))
        self.source_list = QTreeWidget()
        self.source_list.setHeaderHidden(True)
        self.source_list.setRootIsDecorated(False)
        self.source_list.setIconSize(SOURCE_ICON)
        for source in sw.sources():
            item = QTreeWidgetItem([f"{source.name}\n{source.state_text}"])
            item.setIcon(0, QIcon.fromTheme(source.icon))
            item.setData(0, Qt.ItemDataRole.UserRole, source.page)
            self.source_list.addTopLevelItem(item)
        self.source_list.itemActivated.connect(lambda item, _col: self.show_page(item.data(0, Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.source_list)

    # feature: SETTINGS_SOURCE_FORM
    def _source_page(self, source: sw.Source) -> QWidget:
        scroll, page_lay = _page(source.name)
        page_lay.addWidget(_dimmed(source.description))
        page_lay.addSpacing(6)
        # feature: SETTINGS_SOURCE_OFF_HIDES
        # what comes after Check for updates goes while the source is off: two blocks, around the always shown about
        hidden = self.source_settings[source.id] = [_block(), _block()]
        lay = page_lay
        # the tray switch; the tray icon that sums the sources up is kram.notifier.tray, one for both
        # feature: TRAY_SOURCES_BREAKDOWN
        for i, field in enumerate(sw.common_fields(source)):
            box = QCheckBox(field.label)
            box.setChecked(field.on)
            box.setEnabled(field.editable)
            if field.editable:
                box.toggled.connect(lambda on, key=field.key: sw.set_common(source, key, on))
            lay.addWidget(box)
            if field.tip:
                lay.addWidget(_dimmed(field.tip))
            if i == 0:
                page_lay.addWidget(hidden[0])
                lay = hidden[0].layout()
        if note := sw.source_note(source):
            lay.addWidget(_dimmed(note))
        self._about(page_lay, source)
        page_lay.addWidget(hidden[1])
        lay = hidden[1].layout()
        # feature: SOURCES_NEEDS_SETUP
        self.setup_notes[source.id] = setup = QLabel(sw.setup_note(source))
        setup.setWordWrap(True)
        setup.setStyleSheet("color: palette(link); font-weight: bold;")
        setup.setVisible(bool(setup.text()))
        lay.addWidget(setup)
        if source.state == "missing" and self.mark_package is not None:
            button = QPushButton(QIcon.fromTheme("list-add"), _("Mark for Installation"))
            button.clicked.connect(lambda: self.mark_package(source.package))
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch(1)
            page_lay.addLayout(row)
        own = preferences.groups(TOOLKIT, source.page)
        if own:
            lay.addSpacing(10)
            self._prefs(lay, source.page)
        for widget in hidden:
            widget.setVisible(sw.shows_settings(source))
        page_lay.addStretch(1)
        return scroll

    # feature: SETTINGS_SOURCE_ABOUT
    def _about(self, lay: QVBoxLayout, source: sw.Source) -> None:
        """How the source works, and its web pages: shown whether it is on or not."""
        about, links = sw.about(source), sw.about_links(source)
        if not about and not links:
            return
        lay.addSpacing(10)
        lay.addWidget(_heading(_("How it works")))
        for paragraph in about:
            label = QLabel(paragraph)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(label)
        for link in links:
            label = QLabel(f'<a href="{html.escape(link.url, quote=True)}">{html.escape(link.title, quote=False)}</a>')
            label.setToolTip(link.url)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse
                                          | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
            label.linkActivated.connect(lambda url: open_web_link(QUrl(url)))
            lay.addWidget(label)

    # feature: SETTINGS_PAGE_FILE
    def _settings_file(self, lay: QVBoxLayout) -> None:
        lay.addWidget(_heading(_("Settings file")))
        lay.addWidget(_dimmed(sw.file_intro()))
        for path, folder, note in ((sw.settings_path(), False, ""), (sw.sources_dir(), True, sw.sources_dir_note())):
            row = QHBoxLayout()
            text = QVBoxLayout()
            label = QLabel(sw.display_path(path, folder))
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setToolTip(str(path))
            # a long path is cut rather than pushing the button away
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            text.addWidget(label)
            if note:
                text.addWidget(_dimmed(note))
            row.addLayout(text, 1)
            button = QPushButton(QIcon.fromTheme("document-open-folder"), _("Open Folder"))
            button.setEnabled(path.exists())
            button.clicked.connect(lambda _on=False, p=path: show_in_file_manager(str(p)))
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            lay.addLayout(row)
        lay.addSpacing(10)
        # feature: SETTINGS_RESTORE_DEFAULTS
        lay.addWidget(_heading(_("Restore defaults")))
        lay.addWidget(_dimmed(sw.restore_intro()))
        self.restore_buttons: dict[str, QPushButton] = {}
        for page in preferences.pages_for(TOOLKIT):
            if not page.restorable:
                continue
            row = QHBoxLayout()
            text = QVBoxLayout()
            text.addWidget(QLabel(page.title))
            if page.restore_note:
                text.addWidget(_dimmed(page.restore_note))
            row.addLayout(text, 1)
            button = QPushButton(QIcon.fromTheme("edit-undo"), sw.restore_label())
            button.clicked.connect(lambda _on=False, p=page.id: preferences.restore_page(TOOLKIT, p))
            self.restore_buttons[page.id] = button
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            lay.addLayout(row)
        lay.addSpacing(10)
        self.restore_all = QPushButton(QIcon.fromTheme("edit-clear-all"), sw.restore_all_label())
        self.restore_all.clicked.connect(self.ask_restore_all)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.restore_all)
        row.addStretch(1)
        lay.addLayout(row)

    def ask_restore_all(self) -> None:
        question = sw.restore_all_question()
        answer = QMessageBox.question(self, question.title, question.text, QMessageBox.StandardButton.RestoreDefaults
                                      | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.RestoreDefaults:
            preferences.restore_all(TOOLKIT)
