"""Settings → Preferences… in the terminal (docs/PLAN.md §10 "Settings window"): a full-screen window with the page
list on the left (the update sources indented under Update Sources, Settings File apart at the end) and the page on
the right. Tab goes between the two; on a page ↑ ↓ go from field to field. A number steps with `<` `>`; a choice opens a popup list (the colour
scheme a list that shows each scheme as the cursor passes it), ← → step through it in place. Changes apply at once:
there is only Esc.

The pages are drawn from the registry (kram.app.preferences), as the GUIs draw theirs: a checkbox per bool, radio
buttons or a popup list per choice, a popup list per number, the columns editor where the columns are. Every field
follows its setting, so a change elsewhere (Restore Defaults, `f` in the Files tab) shows here at once. The
settings leave the Settings menu altogether: no quick toggles are left there (decided 2026-12-03).
"""
from collections.abc import Hashable

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from ...app import preferences
from ...app import settings_window as sw
from ...app import source_settings as fields
from ...app.preferences import Pref
from ...i18n import _
from ...sources import secrets
from ..columns_editor import ColumnsEditor, ColumnsTable
from ..palette import schemes
from ..widgets import Button, CheckBox, Choice, Radio, Stepper
from ..widgets import settings_hint as hint
from .colours import ColoursDialog

TOOLKIT = "tui"
RADIO_ROOM = 40  # cells the labels of a short choice may take in a line of radio buttons; else a popup list


def field_id(key: str) -> str:
    return "pref-" + key.replace("/", "-").replace("_", "-").replace(":", "-")


class SchemeChoice(Choice):
    """The colour scheme: its popup list shows each scheme on the whole screen as the cursor passes it (Enter keeps
    it, Esc puts back the one from before); ← → step through them in place, shown at once."""

    def action_open(self) -> None:
        def chosen(value: Hashable | None) -> None:
            if value is not None:
                self.set_value(value)
        self.app.push_screen(ColoursDialog(self.value), chosen)

    def set_value(self, value: Hashable, tell: bool = False) -> None:
        super().set_value(value, tell)
        if tell:  # the scheme is the app's: it saves it (KramApp.set_scheme)
            self.app.set_scheme(value)


# feature: SETTINGS_WINDOW
class SettingsScreen(ModalScreen):
    BINDINGS = [
        Binding("escape", "close", show=False),
        Binding("tab,shift+tab", "switch", show=False, priority=True),
        Binding("up", "field(-1)", show=False),
        Binding("down", "field(1)", show=False),
    ]
    DEFAULT_CSS = """
    SettingsScreen #settings-box { width: 100%; height: 100%; padding: 0 1; }
    SettingsScreen #pages { width: 32; height: 100%; border: $panel-border $foreground 30%; padding: 0 1;
                            border-title-color: $text-muted; background: $surface; }
    SettingsScreen #pages:focus { border: $panel-border $accent; border-title-color: $accent; }
    SettingsScreen #page { width: 1fr; height: 100%; border: $panel-border $foreground 30%; padding: 0 1;
                           border-title-color: $text-muted; }
    SettingsScreen #page:focus-within { border: $panel-border $accent; border-title-color: $accent; }
    SettingsScreen .heading { text-style: bold; margin-top: 1; }
    SettingsScreen .heading.first { margin-top: 0; }
    SettingsScreen .note { color: $text-muted; padding-left: 4; }
    SettingsScreen .text { color: $text-muted; }
    SettingsScreen .row { height: 1; width: 100%; }
    SettingsScreen .row > .label { width: auto; padding-right: 2; }
    SettingsScreen .gap { margin-top: 1; }
    SettingsScreen .restore-row { height: auto; width: 100%; }
    SettingsScreen .restore-note { width: 1fr; padding-left: 2; }
    SettingsScreen .setup { color: $warning; text-style: bold; margin-top: 1; }
    SettingsScreen .folder { height: 1; width: 100%; padding-left: 2; }
    SettingsScreen .folder > .path { width: 1fr; padding: 0 2; }
    SettingsScreen .secret { height: 1; width: 100%; }
    SettingsScreen .secret > Input { width: 1fr; height: 1; border: none; padding: 0 1; }
    SettingsScreen .secret > Button { margin-left: 1; }
    App:ansi SettingsScreen .note, App:ansi SettingsScreen .text { color: $foreground; text-style: dim; }
    App:ansi SettingsScreen #pages { background: $background; }
    """

    def __init__(self, page: str = preferences.GENERAL, focus: str = ""):
        super().__init__()
        self.page_ids: list[str | None] = []     # the page list's lines, None for its rule
        self.page_id = page
        self.focus_key = focus  # a setting's key whose field takes the focus first (an error's Settings…, Configure…)
        self.actions: dict[str, tuple] = {}  # a button's or a box's id → (what it does, Pref, index): the 1.1 fields
        self.fields: dict[str, tuple[Pref, Widget]] = {}  # field id → its setting and widget
        self.common: dict[str, tuple[sw.Source, str]] = {}  # a source's common field: checkbox id → (source, key)
        self.about_links: dict[str, str] = {}  # a source's web page: button id → address

    def compose(self) -> ComposeResult:
        box = Vertical(classes="window", id="settings-box")
        box.border_title = sw.window_title()
        with box, Horizontal():
            yield OptionList(id="pages")
            yield VerticalScroll(id="page")

    async def on_mount(self) -> None:
        pages = self.query_one("#pages", OptionList)
        pages.border_title = _("Pages")
        g = self.app.glyphs
        options: list[Option | None] = []
        for page in preferences.pages_for(TOOLKIT):
            if page.id == preferences.SETTINGS_FILE:
                options.append(None)
                self.page_ids.append(None)
            prefix = f"{g.down} " if page.id == preferences.UPDATE_SOURCES else "  "
            options.append(Option(prefix + page.title, id=page.id))
            self.page_ids.append(page.id)
            if page.id == preferences.UPDATE_SOURCES:
                for source in sw.sources():
                    options.append(Option("    " + source.name, id=source.page))
                    self.page_ids.append(source.page)
        pages.add_options(options)
        preferences.watch(self._pref_changed)
        await self.show_page(self.page_id)
        pages.focus()
        if self.focus_key:
            self.call_after_refresh(self.focus_field, self.focus_key)

    def focus_field(self, key: str) -> None:
        """The field of a setting (a folder list: its Add Folder…), on screen and focused."""
        fid = field_id(key)
        found = [w for w in self.page_fields() if w.id in (fid, fid + "-add")]
        if found:
            found[0].focus()
            found[0].scroll_visible()
            self._hints()

    def on_unmount(self) -> None:
        preferences.unwatch(self._pref_changed)

    # ---------------------------------------------------------------- the pages

    async def show_page(self, page_id: str) -> None:
        pages = self.query_one("#pages", OptionList)
        index = pages.get_option_index(page_id)
        if pages.highlighted != index:
            pages.highlighted = index  # comes back through on_option_list_option_highlighted
        await self._draw(page_id)

    async def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        event.stop()
        if event.option.id != self.page_id or not self.query_one("#page").children:
            await self._draw(event.option.id)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.focus_page()

    async def _draw(self, page_id: str) -> None:
        self.page_id = page_id
        page = self.query_one("#page", VerticalScroll)
        async with page.batch():  # one draw at a time, nothing painted half done
            # the old fields must be gone before the new ones are mounted: their ids may be the same
            await page.remove_children()
            self.fields = {}
            self.common = {}
            self.actions = {}
            self.about_links = {}
            if page_id.startswith(preferences.SOURCE_PAGE):
                source = next(s for s in sw.sources() if s.page == page_id)
                page.border_title = source.name
                widgets = self._source_page(source)
            else:
                page.border_title = preferences.page(page_id).title
                widgets = {preferences.UPDATE_CHECKS: self._update_checks, preferences.UPDATE_SOURCES: self._sources,
                           preferences.SETTINGS_FILE: self._settings_file}.get(page_id, lambda: self._prefs(page_id))()
            await page.mount_all(widgets)
        self._hints()

    def _prefs(self, page_id: str) -> list[Widget]:
        out: list[Widget] = []
        for i, (group, prefs) in enumerate(preferences.groups(TOOLKIT, page_id)):
            if group:
                out.append(Static(group, classes="heading first" if i == 0 else "heading"))
            elif i:
                out.append(Static("", classes="row"))
            for p in prefs:
                out += self._field(p)
        return out

    # feature: SETTINGS_REGISTRY, SETTINGS_PAGE_GENERAL, SETTINGS_PAGE_APPEARANCE
    def _field(self, p: Pref) -> list[Widget]:
        fid = field_id(p.key)
        value = preferences.value(p)
        if p.kind == "bool":
            widget: Widget = CheckBox(p.label, bool(value), id=fid)
            out: list[Widget] = [widget]
        elif p.kind == "folders":
            out = self._folders(p, fid)
            widget = out[-1]
        elif p.kind == "secret":
            out, widget = self._secret(p, fid)
        elif p.kind == "columns":
            main = getattr(self.app, "main", None)

            def shown_width(col: int) -> int:
                return next((w for c, w in main.list.columns if c == col), 0) if main is not None else 0
            # feature: SETTINGS_COLUMNS
            widget = ColumnsEditor(shown_width, id=fid)
            out = [widget]
        else:
            if p.key == preferences.TUI_SCHEME:
                widget = SchemeChoice(schemes(), value, p.label, id=fid)
            elif p.kind == "choice" and len(p.choices) <= 3 and sum(len(label) + 6 for _v, label in p.choices) <= RADIO_ROOM:
                # feature: SETTINGS_FILES_VIEW
                widget = Radio(p.choices, value, id=fid)
            elif p.kind == "choice":
                widget = Choice(p.choices, value, p.label, id=fid)
            else:  # an int: stepped in place with < >
                widget = Stepper(value, *p.range, lambda n, p=p: f"{n}{preferences.suffix(p, n)}", id=fid)
            out = [Horizontal(Static(p.label, classes="label"), widget, classes="row")]
        self.fields[fid] = (p, widget)
        if p.tip:
            # feature: SETTINGS_SOURCE_HELP_LINK
            out.append(Static(p.tip, classes="note"))
        if p.link:  # the address too: a terminal without a desktop copies it
            out.append(Horizontal(Button(fields.link_title(p), id=fid + "-link"),
                                  Static(p.link[1], classes="text restore-note"), classes="restore-row"))
            self.actions[fid + "-link"] = ("link", p, 0)
        return out

    # feature: SETTINGS_SOURCE_FOLDERS
    def _folders(self, p: Pref, fid: str) -> list[Widget]:
        out: list[Widget] = [Static(fields.field_label(p) + ":", classes="row")]
        found = fields.folders(p)
        for i, folder in enumerate(found):
            box = CheckBox(fields.recursive_label(), folder.recursive, id=f"{fid}-rec-{i}")
            remove = Button(fields.remove_folder_label(), id=f"{fid}-del-{i}")
            out.append(Horizontal(box, Static(folder.path, classes="path", markup=False), remove, classes="folder"))
            self.actions[box.id] = ("recursive", p, i)
            self.actions[remove.id] = ("remove", p, i)
        if not found:
            out.append(Static(fields.no_folders_text(), classes="note"))
        add = Button(fields.add_folder_label(), id=fid + "-add")
        self.actions[add.id] = ("add", p, 0)
        return out + [add]

    # feature: SETTINGS_SOURCE_SECRET
    def _secret(self, p: Pref, fid: str) -> tuple[list[Widget], Input]:
        entry = Input(password=True, placeholder=fields.secret_placeholder(p), id=fid)
        buttons = [Button(fields.show_label(), id=fid + "-show"), Button(fields.keep_label(), id=fid + "-keep"),
                   Button(fields.forget_label(), id=fid + "-forget", disabled=not fields.secret_where(p))]
        for button, what in zip(buttons, ("show", "keep", "forget"), strict=True):
            self.actions[button.id] = (what, p, 0)
        return [Static(fields.field_label(p) + ":", classes="row"),
                Horizontal(entry, *buttons, classes="secret"),
                Static(fields.secret_note(p), id=fid + "-note", classes="note")], entry

    def _press(self, what: str, p: Pref, index: int) -> None:
        """A button of the 1.1 fields."""
        fid = field_id(p.key)
        if what == "link":
            fields.open_link(p, self.app.ui.open_web_link)
        elif what == "add":
            self.app.ui.choose_folder(fields.add_folder_label(), lambda path: path and fields.add_folder(p, path))
        elif what == "remove":
            fields.remove_folder(p, index)
        elif what == "show":
            entry = self.query_one("#" + fid, Input)
            entry.password = not entry.password
            self.query_one("#" + fid + "-show", Button).set_label(
                fields.show_label() if entry.password else fields.hide_label())
        elif what == "keep":
            self._keep(p)
        elif what == "forget":
            fields.forget_secret(p)

    def _keep(self, p: Pref, file_ok: bool = False) -> None:
        entry = self.query_one("#" + field_id(p.key), Input)
        value = entry.value.strip()
        if not value:
            return
        try:
            fields.keep_secret(p, value, file_ok=file_ok)
        except secrets.Unavailable:
            self.app.ui.ask(fields.file_question(p), lambda answer: answer == fields.KEEP_IN_FILE and self._keep(p, True))
            return
        entry.value = ""

    def on_input_submitted(self, event: Input.Submitted) -> None:
        field = self.fields.get(event.input.id or "")
        if field is not None and field[0].kind == "secret":
            event.stop()
            self._keep(field[0])

    def _pref_changed(self, key: str) -> None:
        for p, widget in self.fields.values():
            if p.key == key and isinstance(widget, (CheckBox, Choice, Radio, Stepper)):
                widget.set_value(bool(preferences.value(p)) if p.kind == "bool" else preferences.value(p))
        # a folder list, a secret, a required setting or turning on (the needs setup line): the page drawn again, the
        # focus kept
        shown = [p for p, _w in self.fields.values()]
        redraw = any(p.key == key and (p.kind in ("folders", "secret") or p.required) for p in shown)
        if redraw or key == self.page_id + "/enabled":  # turned on or off: the rest shown or hidden
            focused = self.focused.id if self.focused is not None and self.query_one("#page").has_focus_within else None
            self.call_later(self._redraw, self.page_id, focused)

    async def _redraw(self, page_id: str, focused: str | None) -> None:
        """The page drawn again where it is: its widgets gone first, as the new ones have their ids."""
        if page_id != self.page_id:
            return
        await self._draw(page_id)  # removes the old widgets itself
        if focused:
            self.call_after_refresh(self._refocus, focused)

    def _refocus(self, widget_id: str) -> None:
        found = [w for w in self.page_fields() if w.id == widget_id]
        if not found and "-" in widget_id:  # a folder's Remove that went: the field's Add Folder…
            stem = widget_id.rsplit("-", 2)[0]
            found = [w for w in self.page_fields() if w.id == stem + "-add"]
        if found:
            found[0].focus()

    def on_check_box_changed(self, event: CheckBox.Changed) -> None:
        if (action := self.actions.get(event.control.id or "")) is not None:  # a folder's Recursive
            event.stop()
            fields.set_recursive(action[1], action[2], event.value)
            return
        if (common := self.common.get(event.control.id or "")) is not None:
            event.stop()
            sw.set_common(*common, event.value)
            return
        self._set(event, event.value)

    def on_choice_changed(self, event: Choice.Changed) -> None:
        self._set(event, event.value)

    def on_radio_changed(self, event: Radio.Changed) -> None:
        self._set(event, event.value)

    def on_stepper_changed(self, event: Stepper.Changed) -> None:
        self._set(event, event.value)

    def _set(self, event, value) -> None:
        event.stop()
        field = self.fields.get(event.control.id or "")
        if field is not None and field[0].key != preferences.TUI_SCHEME:  # the scheme: SchemeChoice
            preferences.set_value(field[0], value)

    # feature-partial: SETTINGS_PAGE_UPDATE_CHECKS -- the stale days only, no word of a tray (decided 2026-11-26)
    def _update_checks(self) -> list[Widget]:
        # feature: SETTINGS_UPDATE_CHECKS_STALE_DAYS
        return [*self._prefs(preferences.UPDATE_CHECKS),
                Static(_("The top line says so when the package information is older; Reload refreshes it."),
                       classes="text gap")]

    # feature: SETTINGS_PAGE_UPDATE_SOURCES, SOURCES_SETTINGS_STATE
    def _sources(self) -> list[Widget]:
        out: list[Widget] = [Static(sw.pages_intro(), classes="text")]
        for source in sw.sources():
            out.append(Button(f"{source.name}  ·  {source.state_text}", id="open-" + field_id(source.page),
                              classes="gap"))
        return out

    # feature: SETTINGS_SOURCE_FORM
    def _source_page(self, source: sw.Source) -> list[Widget]:
        out: list[Widget] = [Static(source.description, classes="text")]
        # feature: SETTINGS_SOURCE_OFF_HIDES
        shows = sw.shows_settings(source)  # the page is drawn again when Check for updates changes
        for i, field in enumerate(sw.common_fields(source, tray=False)):
            if i and not shows:
                break
            box = CheckBox(field.label, field.on, id=f"common-{i}", classes="gap" if i == 0 else "")
            box.set_enabled(field.editable)
            out.append(box)
            self.common[box.id] = (source, field.key)
            if field.tip:
                out.append(Static(field.tip, classes="note"))
        if note := sw.source_note(source, tray=False):
            out.append(Static(note, classes="note"))
        out += self._about(source)
        if not shows:
            return out
        if setup := sw.setup_note(source):
            # feature: SOURCES_NEEDS_SETUP
            out.append(Static(setup, classes="setup"))
        out += self._prefs(source.page)
        return out

    # feature: SETTINGS_SOURCE_ABOUT
    def _about(self, source: sw.Source) -> list[Widget]:
        """How the source works, and its web pages (the address beside, to copy): shown whether it is on or not."""
        about, links = sw.about(source), sw.about_links(source)
        if not about and not links:
            return []
        out: list[Widget] = [Static(_("How it works"), classes="heading")]
        out += [Static(paragraph, classes="text") for paragraph in about]
        for i, link in enumerate(links):
            button_id = f"about-link-{i}"
            self.about_links[button_id] = link.url
            out.append(Horizontal(Button(link.title, id=button_id),
                                  Static(link.url, classes="text restore-note"), classes="restore-row"))
        return out

    # feature-partial: SETTINGS_PAGE_FILE -- the paths only: a terminal opens no file manager
    def _settings_file(self) -> list[Widget]:
        out: list[Widget] = [Static(_("Settings file"), classes="heading first"),
                             Static(sw.file_intro(), classes="text")]
        if owner := sw.owner_note():
            out.append(Static(owner, classes="text"))
        out.append(Static("  " + sw.display_path(sw.settings_path()), classes="gap"))
        out.append(Static("  " + sw.display_path(sw.sources_dir(), True)))
        out.append(Static(sw.sources_dir_note(), classes="note"))
        # feature: SETTINGS_RESTORE_DEFAULTS
        out += [Static(_("Restore defaults"), classes="heading"), Static(sw.restore_intro(), classes="text"),
                Static("", classes="row")]
        for page in preferences.pages_for(TOOLKIT):
            if page.restorable:
                label = f"{sw.restore_label()}: {page.title}"
                out.append(Horizontal(Button(label, id="restore-" + page.id),
                                      Static(page.restore_note if page.id != preferences.UPDATE_CHECKS else "",
                                             classes="text restore-note"), classes="restore-row"))
        out.append(Button(sw.restore_all_label(), id="restore-all", variant="error", classes="gap"))
        return out

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        button_id = event.button.id or ""
        if (action := self.actions.get(button_id)) is not None:
            self._press(*action)
        elif (url := self.about_links.get(button_id)) is not None:
            self.app.ui.open_web_link(url)
        elif button_id == "restore-all":
            self.app.ui.ask(sw.restore_all_question(tray=False),
                            lambda answer: answer == sw.RESTORE and preferences.restore_all(TOOLKIT))
        elif button_id.startswith("restore-"):
            preferences.restore_page(TOOLKIT, button_id.removeprefix("restore-"))
            self.app.ui.status(_("Restored: {page}").format(page=preferences.page(
                button_id.removeprefix("restore-")).title), 3000)
        elif button_id.startswith("open-"):
            page_id = next(s.page for s in sw.sources() if "open-" + field_id(s.page) == button_id)
            await self.show_page(page_id)
            self.focus_page()

    # ---------------------------------------------------------------- keys

    def _hints(self) -> None:
        g = self.app.glyphs
        pairs = [("tab", _("pages") if self.query_one("#page").has_focus_within else _("page")),
                 (f"{g.up} {g.down}", _("move")), ("esc", _("close"))]
        self.query_one("#settings-box").border_subtitle = hint(*pairs)

    def on_descendant_focus(self, _event) -> None:
        self._hints()

    def page_fields(self) -> list[Widget]:
        return [w for w in self.query_one("#page").query("*") if w.can_focus and w.display]

    def focus_page(self) -> None:
        fields = self.page_fields()
        if fields:
            fields[0].focus()
        self._hints()

    def action_switch(self) -> None:
        """Tab: from the page list to the page and back."""
        if self.query_one("#pages").has_focus and self.page_fields():
            self.focus_page()
        else:
            self.query_one("#pages").focus()
            self._hints()

    def action_field(self, d: int) -> None:
        """↑ ↓ on a page: the previous or next field (the columns' table keeps its own ↑ ↓: a focused widget's keys
        come first)."""
        fields = self.page_fields()
        if self.focused not in fields:
            return
        i = fields.index(self.focused) + d
        if 0 <= i < len(fields):
            target = fields[i]
            if isinstance(target, ColumnsTable):  # entered from above: its first row; from below: its last
                target.go(0 if d > 0 else len(target.keys) - 1)
            target.focus()
            target.scroll_visible()

    def action_close(self) -> None:
        self.dismiss(None)
