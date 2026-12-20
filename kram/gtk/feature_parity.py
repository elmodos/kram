"""What the GTK front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.DIALOG_WHATS_NEW_OVER_ABOUT:
        "libadwaita's About dialog shows What's New as a page of its own, with a back button: nothing closes",
    Feature.LIST_POSITION: "the terminal front end's count in the frame of its list; a GUI list shows it by its scrollbar",
    Feature.MENU_ICONS: "GTK popover menus show no icons for ordinary items",
    Feature.SETTINGS_COLOUR_SCHEME_FILES: "the colour schemes of the terminal front end; GTK takes the desktop's theme",
    Feature.SETTINGS_TOOLBAR_STYLE: "Qt's toolbar style; GTK has no toolbar styles",
    Feature.SYSTEM_THEME_FOLLOWS_DESKTOP: "libadwaita follows the desktop's style and colour scheme",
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
