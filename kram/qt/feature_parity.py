"""What the Qt front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.LIST_POSITION: "the terminal front end's count in the frame of its list; a GUI list shows it by its scrollbar",
    Feature.MENU_HAMBURGER: "the Qt front end has the menu bar only; the hamburger is GTK's (D12)",
    Feature.SETTINGS_COLOUR_SCHEME_FILES: "the colour schemes of the terminal front end; Qt takes the desktop's theme",
    Feature.SETTINGS_MENU_BAR: "a GTK setting; the Qt front end always has the menu bar",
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
