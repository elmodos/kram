"""What the GTK front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.DIALOG_WHATS_NEW_OVER_ABOUT:
        "libadwaita's About dialog shows What's New as a page of its own, with a back button: nothing closes",
    Feature.LIST_POSITION: "the terminal front end's count in the frame of its list; a GUI list shows it by its scrollbar",
    Feature.LIST_ROW_MENU_MARKER: "the terminal front end's hint for a menu that has no mouse cue; a GUI row has its right click",
    Feature.MENU_ICONS: "GTK popover menus show no icons for ordinary items",
    Feature.SETTINGS_COLOUR_SCHEME_FILES: "the colour schemes of the terminal front end; GTK takes the desktop's theme",
    Feature.SETTINGS_TOOLBAR_STYLE: "Qt's toolbar style; GTK has no toolbar styles",
    Feature.SIDEBAR_VIEW_TITLE: "the terminal front end's title with arrows; the GUIs switch views by a click on their view buttons",
    Feature.START_EXIT_STATUS: "for a script or a shell that starts the terminal front end; a GUI is started from the desktop",
    Feature.SYSTEM_THEME_FOLLOWS_DESKTOP: "libadwaita follows the desktop's style and colour scheme",
    Feature.WINDOW_APPLY_CHIP: "the terminal front end's Apply on its top line; the GUIs have Apply in the header",
}

NO_SINGLE_PLACE = {
    Feature.TRANSLATIONS_CATALOGS: "every string of the front end goes through kram.i18n",
    Feature.WINDOW_FRACTIONAL_SCALE: "the toolkit scales the windows; no one place in Kram",
    Feature.WINDOW_KEYBOARD_ONLY: "a property of every window and dialog, not of one place",
}

UNTESTED = {
    Feature.SYSTEM_POLKIT: "the helper's requests are tested; the prompt is not",
    Feature.WINDOW_FRACTIONAL_SCALE: "checked by hand: pixelation at 125 % fixed with vector icons; the user confirms",
}

PLANNED = {}
