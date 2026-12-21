"""What the Qt front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.LIST_POSITION: "the terminal front end's count in the frame of its list; a GUI list shows it by its scrollbar",
    Feature.LIST_ROW_MENU_MARKER: "the terminal front end's hint for a menu that has no mouse cue; a GUI row has its right click",
    Feature.MENU_HAMBURGER: "the Qt front end has the menu bar only; the hamburger is GTK's (D12)",
    Feature.SETTINGS_COLOUR_SCHEME_FILES: "the colour schemes of the terminal front end; Qt takes the desktop's theme",
    Feature.SETTINGS_MENU_BAR: "a GTK setting; the Qt front end always has the menu bar",
    Feature.SIDEBAR_VIEW_TITLE: "the terminal front end's title with arrows; the GUIs switch views by a click on their view buttons",
    Feature.START_EXIT_STATUS: "for a script or a shell that starts the terminal front end; a GUI is started from the desktop",
    Feature.WINDOW_APPLY_CHIP: "the terminal front end's Apply on its top line; the GUIs have Apply in the header",
    Feature.WINDOW_ROOT_INDICATOR: "not built in the Qt front end for now; to be decided",
}

NO_SINGLE_PLACE = {
    Feature.TRANSLATIONS_CATALOGS: "every string of the front end goes through kram.i18n",
    Feature.WINDOW_FRACTIONAL_SCALE: "the toolkit scales the windows; no one place in Kram",
    Feature.WINDOW_KEYBOARD_ONLY: "a property of every window and dialog, not of one place",
}

UNTESTED = {
    Feature.SYSTEM_POLKIT: "the helper's requests are tested; the prompt is not",
    Feature.WINDOW_FRACTIONAL_SCALE: "checked by hand",
}

PLANNED = {}
