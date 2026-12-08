"""What the Qt front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.MENU_HAMBURGER: "the Qt front end has the menu bar only; the hamburger is GTK's (D12)",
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

PLANNED = {
    Feature.SETTINGS_SOURCE_FOLDERS: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SETTINGS_SOURCE_HELP_LINK: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SETTINGS_SOURCE_SECRET: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_ERROR_ACTIONS: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_ITEM_WEB_PAGE: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_NEEDS_SETUP: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
}
