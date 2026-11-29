"""What the terminal front end has no marker or no test for, and why (docs/PARITY.md). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

NOT_INTENDED = {
    Feature.DIALOG_NOTIFICATIONS:
        "not for a terminal: a tray icon and the desktop's notifiers mean nothing over SSH or on a machine "
        "without a desktop",
    Feature.DIALOG_NOTIFICATIONS_FEDORA_TIMER: "with Update Notifications",
    Feature.DIALOG_NOTIFICATIONS_STALE_DAYS:
        "with Update Notifications; the top line still warns after the days set in a GUI",
    Feature.ICON_NON_PIXELATED: "a terminal draws no painted icons",
    Feature.INSTANCE_ACTIVATION_TOKEN: "a terminal cannot raise another one: every kram-tui runs on its own",
    Feature.MENU_HAMBURGER: "the hamburger is a GTK header bar button",
    Feature.MENU_ICONS: "a terminal menu has no icons",
    Feature.SETTINGS_MENU_BAR: "the menu bar setting is GTK's",
    Feature.SETTINGS_TOOLBAR_STYLE: "Qt's toolbar style",
    Feature.SIDEBAR_SECTION_ICONS: "a terminal draws no icons on its section buttons",
    Feature.SYSTEM_THEME_FOLLOWS_DESKTOP: "a terminal takes its colours from the terminal emulator",
    Feature.WINDOW_FRACTIONAL_SCALE: "a terminal has no screen scale",
}

NO_SINGLE_PLACE = {
    Feature.TRANSLATIONS_CATALOGS: "every string of the front end goes through kram.i18n",
    Feature.WINDOW_KEYBOARD_ONLY: "a property of every window and dialog, not of one place",
}

UNTESTED = {
    Feature.DETAILS_FILES_SHOW_IN_FM: "no marked test",
    Feature.INSTALL_FILE_DROP: "no marked test",
    Feature.INSTANCE_TRAY: "no marked test",
    Feature.LIST_ROW_TINT: "no marked test",
    Feature.MARK_UPGRADE_SPLIT_BUTTON: "no marked test",
    Feature.MENU_BAR: "no marked test",
    Feature.SEARCH_BAR: "no marked test",
    Feature.SYSTEM_FILE_MANAGER: "no marked test",
    Feature.SYSTEM_WEB_LINKS: "no marked test",
    Feature.WINDOW_HEADER_BUTTONS: "no marked test",
}
