"""What the terminal front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.ICON_NON_PIXELATED: "a terminal draws no painted icons",
    Feature.INSTANCE_ACTIVATION_TOKEN: "a terminal cannot raise another one: every kram-tui runs on its own",
    Feature.MENU_HAMBURGER: "the hamburger is a GTK header bar button",
    Feature.MENU_ICONS: "a terminal menu has no icons",
    Feature.SETTINGS_MENU_BAR: "the menu bar setting is GTK's",
    Feature.SETTINGS_TOOLBAR_STYLE: "Qt's toolbar style",
    Feature.SETTINGS_UPDATE_CHECKS_FEDORA_TIMER:
        "not for a terminal: the timer feeds the tray icon, and a tray means nothing over SSH or on a machine "
        "without a desktop (Update Checks holds the stale days only)",
    Feature.SIDEBAR_SECTION_ICONS: "a terminal draws no icons on its section buttons",
    Feature.SYSTEM_THEME_FOLLOWS_DESKTOP: "a terminal takes its colours from the terminal emulator",
    Feature.TRAY_SOURCES_BREAKDOWN: "no tray in a terminal (decided 2026-11-26)",
    Feature.WINDOW_FRACTIONAL_SCALE: "a terminal has no screen scale",
}

NO_SINGLE_PLACE = {
    Feature.TRANSLATIONS_CATALOGS: "every string of the front end goes through kram.i18n",
    Feature.WINDOW_KEYBOARD_ONLY: "a property of every window and dialog, not of one place",
}

UNTESTED: dict = {}

PLANNED = {
    Feature.SETTINGS_SOURCE_FOLDERS: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SETTINGS_SOURCE_HELP_LINK: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SETTINGS_SOURCE_SECRET: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_ERROR_ACTIONS: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_ITEM_WEB_PAGE: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
    Feature.SOURCES_NEEDS_SETUP: "update source protocol 1.1, docs/APPIMAGE_SOURCE.md step A3",
}
