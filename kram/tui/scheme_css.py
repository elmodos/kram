"""The CSS of a scheme, generated from a `Scheme` (kram/tui/scheme.py): one template for every scheme, in which each
colour is the style of an element of the scheme file (docs/TUI_COLOUR_SCHEMES.md).

`<<section.key.fg>>`, `.bg` and `.ts` are a style's text colour, background and text-style; a colour the file does not
give is the terminal's own (`ansi_default`). A colour name is a variable, `$tv-<name>`, which the theme defines (a 16-colour
scheme: the terminal's own colours; a truecolor one: its palette); a hex colour is written as it is.

Step 1 of the scheme files: the template is Turbo's rule set as it was, so that it says the same CSS from the Turbo
file as the code did. Rules that name one element for several widgets (all the lists of a dialog share `dialog.area`;
the three panels share `panel.packages`) are to be split by step 2.
"""
import re

from .scheme import PANELS, Scheme, Style

# Midnight Commander's names to the names of the theme variables ($tv-<name>) the Turbo schemes already had
VARIABLES = {"lightgray": "grey", "gray": "dark-grey", "brightred": "light-red", "brightgreen": "light-green",
             "brightblue": "light-blue", "brightmagenta": "light-magenta", "brightcyan": "light-cyan"}
TERMINAL = "ansi_default"

TEMPLATE = """
App.<<cls>> KeyFooter, App.<<cls>> #top { background: <<bars.text.bg>>; color: <<bars.text.fg>>; }
<<roles>>/* the rest of what the 16-colour rules (`App:ansi`) say for Turbo, said for high colour too: no dimming of the window
   behind a dialog, plain frames and headers instead of blended ones */
App.<<cls>> ModalScreen { background: <<dim>>; }
<<panels>>
App.<<cls>> #views { color: <<core.header.fg>>; }
/* Turbo's dialogs and menus: grey with black text, the window behind them blue. Buttons are green with black text,
   tables and lists grey. The colours follow Borland's palettes. The rules come after the app's, so they win */
App.<<cls>> .dialog, App.<<cls>> .dialog * { color: <<dialog.text.fg>>; }
App.<<cls>> .dialog .note { color: <<dialog.note.fg>>; text-style: <<dialog.note.ts>>; }
App.<<cls>> .dialog { background: <<dialog.text.bg>>; border-title-color: <<dialog.title.fg>>; border-subtitle-color: <<dialog.hint.fg>>; }
App.<<cls>> .dialog Table { background: <<dialog.text.bg>>; }
App.<<cls>> .keys #keys-list, App.<<cls>> .search History, App.<<cls>> .search History:focus,
App.<<cls>> .dialog.progress #log, App.<<cls>> .dialog.apply #apply-scroll { background: <<dialog.area.bg>>; }
/* an input line white on blue, a cluster (checks, radios) and a choice black on cyan, the focused one white */
App.<<cls>> .dialog Input { background: <<dialog.input.bg>>; color: <<dialog.input.fg>>; }
App.<<cls>> .dialog CheckBox, App.<<cls>> .dialog Radio, App.<<cls>> .dialog Choice,
App.<<cls>> .dialog Stepper { background: <<dialog.check.bg>>; color: <<dialog.check.fg>>; }
App.<<cls>> .dialog CheckBox:focus, App.<<cls>> .dialog Radio:focus, App.<<cls>> .dialog Choice:focus,
App.<<cls>> .dialog Stepper:focus { background: <<dialog.check-focus.bg>>; color: <<dialog.check-focus.fg>>; text-style: <<dialog.check-focus.ts>>; }
App.<<cls>> .dialog, App.<<cls>> .dialog * {
    scrollbar-background: <<dialog.scrollbar-track.bg>>; scrollbar-background-hover: <<dialog.scrollbar-track.bg>>; scrollbar-background-active: <<dialog.scrollbar-track.bg>>;
    scrollbar-corner-color: <<dialog.scrollbar-track.bg>>; scrollbar-color: <<dialog.scrollbar-thumb.fg>>; scrollbar-color-hover: <<dialog.scrollbar-thumb-hover.fg>>;
    scrollbar-color-active: <<dialog.scrollbar-thumb-active.fg>>; }
/* every control in Turbo: a button is black on green, the default one bright green, the focused one white on green;
   a focused check, radio, choice, stepper or link is black on green, as a focused list entry; a list's highlighted
   entry the same while the list has the focus (without it `cursor-blurred`), in windows and dialogs alike. A field, a tab or a mode that is current: the same green */
App.<<cls>> Button { background: <<controls.button.bg>>; color: <<controls.button.fg>>; text-style: <<controls.button.ts>>; }
App.<<cls>> Button.-primary { color: <<controls.button-default.fg>>; text-style: <<controls.button-default.ts>>; }
App.<<cls>> Button.-error { color: <<controls.button-danger.fg>>; }
App.<<cls>> Button.-off { color: <<controls.button-disabled.fg>>; text-style: <<controls.button-disabled.ts>>; }
App.<<cls>> Button:focus { background: <<controls.button-focus.bg>>; color: <<controls.button-focus.fg>>; text-style: <<controls.button-focus.ts>>; }
App.<<cls>> CheckBox:focus, App.<<cls>> Radio:focus, App.<<cls>> Choice:focus,
App.<<cls>> Stepper:focus, App.<<cls>> Disclosure:focus, App.<<cls>> LinkLine:focus {
    background: <<controls.check-focus.bg>>; color: <<controls.check-focus.fg>>; text-style: <<controls.check-focus.ts>>; }
App.<<cls>> Input:focus, App.<<cls>> FilterLine:focus { background: <<controls.input-focus.bg>>; color: <<controls.input-focus.fg>>; }
App.<<cls>> OptionList > .option-list--option-highlighted {
    background: <<core.cursor-blurred.bg>>; color: <<core.cursor-blurred.fg>>; text-style: <<core.cursor-blurred.ts>>; }
App.<<cls>> OptionList:focus > .option-list--option-highlighted,
App.<<cls>> OptionList > .option-list--option-hover {
    background: <<core.cursor.bg>>; color: <<core.cursor.fg>>; text-style: <<core.cursor.ts>>; }
App.<<cls>> .dialog OptionList > .option-list--option-highlighted {
    background: <<dialog.cursor-blurred.bg>>; color: <<dialog.cursor-blurred.fg>>; text-style: <<dialog.cursor-blurred.ts>>; }
App.<<cls>> .dialog OptionList:focus > .option-list--option-highlighted,
App.<<cls>> .dialog OptionList > .option-list--option-hover {
    background: <<dialog.cursor.bg>>; color: <<dialog.cursor.fg>>; text-style: <<dialog.cursor.ts>>; }
App.<<cls>> SettingsScreen .window OptionList > .option-list--option-highlighted {
    background: <<settings.cursor-blurred.bg>>; color: <<settings.cursor-blurred.fg>>; text-style: <<settings.cursor-blurred.ts>>; }
App.<<cls>> SettingsScreen .window OptionList:focus > .option-list--option-highlighted,
App.<<cls>> SettingsScreen .window OptionList > .option-list--option-hover {
    background: <<settings.cursor.bg>>; color: <<settings.cursor.fg>>; text-style: <<settings.cursor.ts>>; }
App.<<cls>> Bar > .bar--bar, App.<<cls>> Bar > .bar--indeterminate, App.<<cls>> Bar > .bar--complete {
    color: <<controls.progress-bar.fg>>; background: <<controls.progress-bar.bg>>; }
/* the menu window as a Turbo dialog: grey all over, black text, the frame's title black. The highlighted line of the
   column that has the focus is black on green; the other column's is as a list's cursor without the focus
   (`menu.cursor-blurred`), so that one column only is lit */
App.<<cls>> .menu { background: <<menu.text.bg>>; color: <<menu.text.fg>>; border: $window-border <<menu.frame.fg>>;
                        border-title-color: <<menu.title.fg>>; border-subtitle-color: <<menu.title.fg>>; }
/* quiet text on the blue: light grey, not dim, which terminals draw too dark to read there. The panels' titles and
   hints too, but for the focused panel's (the app's rule is the stronger one) and a search's */
/* as Borland's cpColor: a hot key is red on the menu and the status line, yellow in windows and dialogs */
App.<<cls>> .menu *, App.<<cls>> .menu OptionList { background: <<menu.text.bg>>; color: <<menu.text.fg>>; }
App.<<cls>> .menu OptionList > .option-list--option, App.<<cls>> .menu OptionList > .option-list--option-disabled
{ color: <<menu.item.fg>>; background: <<menu.item.bg>>; }
App.<<cls>> .menu OptionList > .option-list--option-disabled { text-style: <<menu.item-disabled.ts>>; }
App.<<cls>> .menu OptionList > .option-list--option-highlighted {
    background: <<menu.cursor-blurred.bg>>; color: <<menu.cursor-blurred.fg>>; text-style: <<menu.cursor-blurred.ts>>; }
App.<<cls>> .menu OptionList:focus > .option-list--option-highlighted,
App.<<cls>> .menu OptionList > .option-list--option-hover {
    background: <<menu.item-selected.bg>>; color: <<menu.item-selected.fg>>; text-style: <<menu.item-selected.ts>>; }
App.<<cls>> .menu #menu-status { color: <<menu.status.fg>>; background: <<menu.status.bg>>; }
/* the settings window: a Turbo dialog too. Grey, black text, the white frame of a dialog; the lists and pages in it
   framed dark grey, black while they have the focus; its controls as a dialog's */
App.<<cls>> SettingsScreen .window { background: <<settings.text.bg>>; border-title-color: <<settings.title.fg>>;
                                         border-subtitle-color: <<settings.hint.fg>>; }
App.<<cls>> SettingsScreen .window, App.<<cls>> SettingsScreen .window * {
    color: <<settings.text.fg>>; scrollbar-background: <<settings.scrollbar-track.bg>>; scrollbar-background-hover: <<settings.scrollbar-track.bg>>;
    scrollbar-background-active: <<settings.scrollbar-track.bg>>; scrollbar-corner-color: <<settings.scrollbar-track.bg>>; scrollbar-color: <<settings.scrollbar-thumb.fg>>;
    scrollbar-color-hover: <<settings.scrollbar-thumb-hover.fg>>; scrollbar-color-active: <<settings.scrollbar-thumb-active.fg>>; }
App.<<cls>> SettingsScreen #pages, App.<<cls>> SettingsScreen #page {
    background: <<settings.pane-text.bg>>; border: $panel-border <<settings.pane-frame.fg>>; border-title-color: <<settings.pane-title.fg>>; }
App.<<cls>> SettingsScreen #pages:focus, App.<<cls>> SettingsScreen #page:focus-within {
    border: $panel-border <<settings.pane-frame-focus.fg>>; border-title-color: <<settings.pane-title-focus.fg>>; }
App.<<cls>> SettingsScreen .note, App.<<cls>> SettingsScreen .text {
    color: <<settings.note.fg>>; text-style: <<settings.note.ts>>; }
App.<<cls>> SettingsScreen OptionList > .option-list--option { color: <<settings.pane-text.fg>>; background: <<settings.pane-text.bg>>; }
App.<<cls>> SettingsScreen Input { background: <<settings.input.bg>>; color: <<settings.input.fg>>; }
App.<<cls>> SettingsScreen CheckBox, App.<<cls>> SettingsScreen Radio, App.<<cls>> SettingsScreen Choice,
App.<<cls>> SettingsScreen Stepper { background: <<settings.check.bg>>; color: <<settings.check.fg>>; }
App.<<cls>> SettingsScreen CheckBox:focus, App.<<cls>> SettingsScreen Radio:focus,
App.<<cls>> SettingsScreen Choice:focus, App.<<cls>> SettingsScreen Stepper:focus {
    background: <<settings.check-focus.bg>>; color: <<settings.check-focus.fg>>; text-style: <<settings.check-focus.ts>>; }
App.<<cls>> .menu OptionList > .option-list--separator { color: <<menu.separator.fg>>; }
/* the menus and the settings window keep their own background under the focus: Textual tints a focused list, field
   or button with the text's colour, which drew the focused column of a menu and of Preferences lighter or darker
   than the rest */
App.<<cls>> .menu *:focus, App.<<cls>> PopupMenu *:focus, App.<<cls>> ChoiceList *:focus,
App.<<cls>> SettingsScreen .window *:focus { background-tint: transparent; }
/* the context menu and the lists of choices: menus too, so the same grey, black frame and green entry */
App.<<cls>> PopupMenu > OptionList.window, App.<<cls>> ChoiceList > OptionList.window {
    background: <<menu.text.bg>>; color: <<menu.text.fg>>; border: $window-border <<menu.frame.fg>>; border-title-color: <<menu.title.fg>>;
    border-subtitle-color: <<menu.title.fg>>; scrollbar-background: <<menu.scrollbar-track.bg>>; scrollbar-color: <<menu.scrollbar-thumb.fg>>; }
App.<<cls>> PopupMenu > OptionList > .option-list--option,
App.<<cls>> ChoiceList > OptionList > .option-list--option { color: <<menu.item.fg>>; background: <<menu.item.bg>>; }
App.<<cls>> PopupMenu > OptionList > .option-list--option-disabled {
    color: <<menu.item-disabled.fg>>; background: <<menu.item-disabled.bg>>; text-style: <<menu.item-disabled.ts>>; }
App.<<cls>> PopupMenu > OptionList > .option-list--separator { color: <<menu.separator.fg>>; }
App.<<cls>> PopupMenu > OptionList > .option-list--option-highlighted,
App.<<cls>> ChoiceList > OptionList > .option-list--option-highlighted {
    background: <<menu.item-selected.bg>>; color: <<menu.item-selected.fg>>; text-style: <<menu.item-selected.ts>>; }
"""
PANEL_NAMES = ("sidebar", "packages", "details")
# one panel: the frame and the title in both states, the title of a search, and the body, which the panel carries and
# the lists in it (their own background is the theme's, the same colour) show through
PANEL_TEMPLATE = """
App.<<cls>> .panel#@ { background: <<panel.@.text.bg>>; border: $panel-border <<panel.@.frame.fg>>;
                    border-title-color: <<panel.@.title.fg>>; border-title-background: <<panel.@.title.bg>>;
                    border-title-style: <<panel.@.title.ts>>;
                    border-subtitle-color: <<panel.@.hint.fg>>; border-subtitle-style: <<panel.@.hint.ts>>; }
App.<<cls>> .panel#@:focus-within { background: <<panel.@.text-focus.bg>>; border: $panel-border <<panel.@.frame-focus.fg>>;
                    border-title-color: <<panel.@.title-focus.fg>>; border-title-background: <<panel.@.title-focus.bg>>;
                    border-title-style: <<panel.@.title-focus.ts>>;
                    border-subtitle-color: <<panel.@.hint-focus.fg>>; border-subtitle-style: <<panel.@.hint-focus.ts>>; }
App.<<cls>> .panel#@.searching, App.<<cls>> .panel#@.searching:focus-within {
    border-title-color: <<panel.@.title-search.fg>>; border-title-background: <<panel.@.title-search.bg>>;
    border-title-style: <<panel.@.title-search.ts>>; }
"""
# the detail tabs that are not the current one, while the panel has the focus: the title's chip without the focus
DETAILS_TABS = ("App.<<cls>> .panel#details > .details--tab { color: <<panel.details.title.fg>>; "
                "background: <<panel.details.title.bg>>; text-style: <<panel.details.title.ts>>; }\n")
# a panel's title is a chip when the file gives it a background (title, title-focus, title-search), else plain text on
# the frame; the hints in the bottom border have colours of their own (hint, hint-focus), the title's where the file
# gives none, as before the chips
TITLES = ("title", "title-focus", "title-search")
HINTS = {"hint": "title", "hint-focus": "title-focus"}
ROLE_NAMES = ("muted", "rule", "key", "header", "cursor", "cursor-blurred", "current", "installed", "upgradable", "ok",
              "marked", "info", "danger", "badge", "shortcut")
# the surfaces that draw roles, with the prefix of their component classes (`role--dialog-muted`); the window's own roles
# have none (`role--muted`)
SURFACES = {"core": "", "bars": "bar-", "dialog": "dialog-", "menu": "menu-", "settings": "settings-",
            "panel.sidebar": "panel-sidebar-", "panel.packages": "panel-packages-", "panel.details": "panel-details-"}
# a role's rule says all it has (a text-style too, `none` when the file gives no attribute), so that nothing of the
# generic rules (palette.PALETTE_CSS) is left under it; a colour the file does not give is not written: the role has none
# the roles that are a panel's: its frame, and the focused one's
ROLES_OF_THE_FRAME = (
    "App.<<cls>> Palette > .role--frame { color: <<panel.packages.frame.fg>>; }\n"
    "App.<<cls>> Palette > .role--frame-focus { color: <<panel.packages.frame-focus.fg>>; }\n"
    "App.<<cls>> Palette > .role--tint-marked { background: <<core.tint-marked.bg>>; }\n"
    "App.<<cls>> Palette > .role--tint-danger { background: <<core.tint-danger.bg>>; }\n")
BODIES = "App.<<cls>> PackageTable, App.<<cls>> EntryList, App.<<cls>> DetailsBody { background: transparent; }\n"
_PLACEHOLDER = re.compile(r"<<([a-z.-]+)>>")


def colour(name: str | None) -> str:
    """A colour as CSS: a variable for a name (the theme defines it), the hex as it is, the terminal's own for none."""
    if name is None:
        return TERMINAL
    if name.startswith("#"):
        return name
    return f"$tv-{VARIABLES.get(name, name)}"


def _part(style: Style, part: str) -> str:
    if part == "fg":
        return colour(style.fg)
    if part == "bg":
        return colour(style.bg)
    return " ".join(a for a in ("bold", "dim", "italic", "underline", "reverse", "strike") if a in style.attrs) or "none"


def _role_rule(scheme: Scheme, section: str, name: str) -> str:
    """A role's rule on a surface: the colours the file gives for it, then its text-style."""
    style = scheme.style(section, name)
    parts = []
    if style.bg is not None:
        parts.append(f"background: {colour(style.bg)};")
    if style.fg is not None:
        parts.append(f"color: {colour(style.fg)};")
    parts.append(f"text-style: {_part(style, 'ts')};")
    return f"App.<<cls>> Palette > .role--{SURFACES[section]}{name} {{ {' '.join(parts)} }}\n"


def generate(scheme: Scheme, cls: str) -> str:
    """The scheme's rules, for an app that has the class `cls`."""
    def widget_style(section: str, key: str) -> Style:
        """The style of a widget's own rule. Textual loses `reverse` in the lists it draws itself (a later style with
        no reverse replaces it), so a reverse style with both colours is written with them swapped. The roles keep
        it as the file says: Kram draws those, and NO_COLOR leaves them the reverse video only. A swapped style is
        not bold: terminals draw bold black text in grey."""
        if section in PANELS and key in HINTS and key not in scheme.styles.get(section, {}):
            key = HINTS[key]
        style = scheme.style(section, key)
        if "reverse" in style.attrs and style.fg is not None and style.bg is not None:
            return Style(style.bg, style.fg, style.attrs - {"reverse", "bold"})
        return style

    def one(match: re.Match) -> str:
        path = match.group(1)
        if path == "cls":
            return cls
        section, key, part = path.rsplit(".", 2) if path.count(".") > 2 else (path.split(".")[0], *path.split(".")[1:])
        if part not in ("fg", "bg", "ts"):
            raise KeyError(path)
        style = widget_style(section, key)
        if part == "bg" and key in TITLES and style.bg is None:
            return "transparent"  # no chip: the frame's line shows under the title, as it did
        return _part(style, part)

    panels = "".join(PANEL_TEMPLATE.replace("@", name) for name in PANEL_NAMES) + DETAILS_TABS + BODIES
    roles = "".join(_role_rule(scheme, section, name) for section in SURFACES if section in scheme.styles
                    for name in ROLE_NAMES) + ROLES_OF_THE_FRAME
    # a truecolor scheme with `dim` dims the window under a dialog; otherwise nothing is laid over it (a shadow, or none)
    dim = f"$background {scheme.shadow_dim('dialog')}%" \
        if scheme.kind == "truecolor" and scheme.shadow_type("dialog") == "dim" else "transparent"
    return _PLACEHOLDER.sub(one, TEMPLATE.replace("<<panels>>", panels).replace("<<roles>>", roles)
                            .replace("<<dim>>", dim))
