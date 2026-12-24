"""The catalog of Kram's features: every feature with its description. What each front end supports is not listed here:
it is read from the front ends' own sources, from the markers next to the code and from kram/<front>/feature_parity.py
(docs/PARITY.md; the scanner is tests/parity_scan.py, the check tests/test_parity.py).

A feature is added here before it is built. Names are sorted and grouped by their prefix (the scope): APPLY_ and
DIALOG_ for dialogs, DETAILS_ for the detail tabs, LIST_ for the package list, and so on.

No toolkit is imported here: the tables are plain data, so the toolkit-free layer can hold them.
"""
from enum import Enum


class Feature(Enum):
    DETAILS_ADVISORIES_TAB = "details_advisories_tab"
    DETAILS_BLOCKED_REASON = "details_blocked_reason"
    DETAILS_CHANGELOG = "details_changelog"
    DETAILS_DESCRIPTION = "details_description"
    DETAILS_FILES_COPY_PATH = "details_files_copy_path"
    DETAILS_FILES_FILTER = "details_files_filter"
    DETAILS_FILES_LIST = "details_files_list"
    DETAILS_FILES_SHOW_IN_FM = "details_files_show_in_fm"
    DETAILS_FILES_TREE = "details_files_tree"
    DETAILS_LINKS = "details_links"
    DETAILS_REMEMBER_TAB = "details_remember_tab"
    DETAILS_TABS = "details_tabs"
    DETAILS_VERSIONS = "details_versions"
    DIALOG_ABOUT_TOOLKIT = "dialog_about_toolkit"
    DIALOG_APPLY = "dialog_apply"
    DIALOG_APPLY_CANNOT_APPLY = "dialog_apply_cannot_apply"
    DIALOG_APPLY_COMMAND = "dialog_apply_command"
    DIALOG_APPLY_CONFLICTS = "dialog_apply_conflicts"
    DIALOG_APPLY_DOWNLOAD_ONLY = "dialog_apply_download_only"
    DIALOG_APPLY_FREE_SPACE = "dialog_apply_free_space"
    DIALOG_APPLY_RECOMMENDATIONS = "dialog_apply_recommendations"
    DIALOG_APPLY_SKIPPED = "dialog_apply_skipped"
    DIALOG_CLEANUP = "dialog_cleanup"
    DIALOG_CLEANUP_CACHES = "dialog_cleanup_caches"
    DIALOG_CLEANUP_COMPARE = "dialog_cleanup_compare"
    DIALOG_CLEANUP_DELETE_UNUSED = "dialog_cleanup_delete_unused"
    DIALOG_CLEANUP_LEFTOVERS = "dialog_cleanup_leftovers"
    DIALOG_CLEANUP_SEARCH_ALL = "dialog_cleanup_search_all"
    DIALOG_COPR = "dialog_copr"
    DIALOG_COPR_ENABLE_FROM_SEARCH = "dialog_copr_enable_from_search"
    DIALOG_COPR_NO_BUILD_QUESTION = "dialog_copr_no_build_question"
    DIALOG_COPR_PACKAGES = "dialog_copr_packages"
    DIALOG_COPR_REMOVE_QUESTION = "dialog_copr_remove_question"
    DIALOG_CUSTOM_FILTERS = "dialog_custom_filters"
    DIALOG_CUSTOM_FILTERS_COUNT = "dialog_custom_filters_count"
    DIALOG_CUSTOM_FILTERS_MATCH = "dialog_custom_filters_match"
    DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW = "dialog_custom_filters_new_from_view"
    DIALOG_HISTORY = "dialog_history"
    DIALOG_HISTORY_FILTER = "dialog_history_filter"
    DIALOG_HISTORY_OPEN_PACKAGE = "dialog_history_open_package"
    DIALOG_HISTORY_UNDO = "dialog_history_undo"
    DIALOG_INSTALL_FILE = "dialog_install_file"
    DIALOG_INSTALL_FILE_CHECK = "dialog_install_file_check"
    DIALOG_INSTALL_FILE_COMMAND = "dialog_install_file_command"
    DIALOG_INSTALL_FILE_FILES = "dialog_install_file_files"
    DIALOG_INSTALL_FILE_RECOMMENDATIONS = "dialog_install_file_recommendations"
    DIALOG_MIRRORS = "dialog_mirrors"
    DIALOG_MIRRORS_APPLY_IN_PLACE = "dialog_mirrors_apply_in_place"
    DIALOG_MIRRORS_AUTOMATIC = "dialog_mirrors_automatic"
    DIALOG_MIRRORS_FASTEST = "dialog_mirrors_fastest"
    DIALOG_MIRRORS_IN_USE = "dialog_mirrors_in_use"
    DIALOG_MIRRORS_OVER_REPOSITORIES = "dialog_mirrors_over_repositories"
    DIALOG_MIRRORS_PIN = "dialog_mirrors_pin"
    DIALOG_MIRRORS_SPEED_TEST = "dialog_mirrors_speed_test"
    DIALOG_PROGRESS = "dialog_progress"
    DIALOG_PROGRESS_AUTO_CLOSE = "dialog_progress_auto_close"
    DIALOG_PROGRESS_CANCEL_DOWNLOAD = "dialog_progress_cancel_download"
    DIALOG_PROGRESS_CLOSE_LOCK = "dialog_progress_close_lock"
    DIALOG_PROGRESS_DOWNLOAD_RATE = "dialog_progress_download_rate"
    DIALOG_PROGRESS_KEY_QUESTION = "dialog_progress_key_question"
    DIALOG_PROGRESS_LIVE_ROWS = "dialog_progress_live_rows"
    DIALOG_PROGRESS_LOG = "dialog_progress_log"
    DIALOG_PROGRESS_LOG_COLLAPSE = "dialog_progress_log_collapse"
    DIALOG_PROGRESS_LOG_WRAP = "dialog_progress_log_wrap"
    DIALOG_PROGRESS_PRELOAD = "dialog_progress_preload"
    DIALOG_PROGRESS_REPO_WARNING = "dialog_progress_repo_warning"
    DIALOG_PROGRESS_SCRIPTLETS = "dialog_progress_scriptlets"
    DIALOG_PROGRESS_SCRIPTLET_STEPS = "dialog_progress_scriptlet_steps"
    DIALOG_REPOSITORIES = "dialog_repositories"
    DIALOG_REPOSITORIES_FILTER = "dialog_repositories_filter"
    DIALOG_REPOSITORIES_MIRRORS = "dialog_repositories_mirrors"
    DIALOG_REPOSITORIES_MIRROR_COLUMN = "dialog_repositories_mirror_column"
    DIALOG_REPOSITORIES_REMOVE = "dialog_repositories_remove"
    DIALOG_REPOSITORIES_REMOVE_IN_PLACE = "dialog_repositories_remove_in_place"
    DIALOG_REPOSITORIES_SHOW_AUX = "dialog_repositories_show_aux"
    DIALOG_REPOSITORIES_UPDATES_IN_PLACE = "dialog_repositories_updates_in_place"
    DIALOG_RESIZE = "dialog_resize"
    DIALOG_SIZES_SAVED = "dialog_sizes_saved"
    DIALOG_WHATS_NEW = "dialog_whats_new"
    DIALOG_WHATS_NEW_OVER_ABOUT = "dialog_whats_new_over_about"
    ICON_NON_PIXELATED = "icon_non_pixelated"
    INSTALL_FILE_ARGUMENT = "install_file_argument"
    INSTALL_FILE_DROP = "install_file_drop"
    INSTALL_FILE_OPEN_MENU = "install_file_open_menu"
    INSTANCE_ACTIVATION_TOKEN = "instance_activation_token"
    INSTANCE_TRAY = "instance_tray"
    LIST_COLUMNS = "list_columns"
    LIST_CONTEXT_MENU = "list_context_menu"
    LIST_DOUBLE_CLICK_MARK = "list_double_click_mark"
    LIST_EMPTY_EXPLANATION = "list_empty_explanation"
    LIST_LOCK_PADLOCK = "list_lock_padlock"
    LIST_MULTI_SELECT = "list_multi_select"
    LIST_POSITION = "list_position"
    LIST_ROW_MENU_MARKER = "list_row_menu_marker"
    LIST_ROW_TINT = "list_row_tint"
    LIST_SORT = "list_sort"
    LIST_STATUS_CLICK = "list_status_click"
    LIST_VERSION_LOCK = "list_version_lock"
    MARKINGS_CSV_EXPORT = "markings_csv_export"
    MARKINGS_FILE = "markings_file"
    MARK_APPLY_BUTTON = "mark_apply_button"
    MARK_INSTALL_REMOVE = "mark_install_remove"
    MARK_UNMARK_ALL = "mark_unmark_all"
    MARK_UNMARK_ONE = "mark_unmark_one"
    MARK_UNNEEDED = "mark_unneeded"
    MARK_UPGRADE_ALL = "mark_upgrade_all"
    MARK_UPGRADE_BY_ADVISORY = "mark_upgrade_by_advisory"
    MARK_UPGRADE_SPLIT_BUTTON = "mark_upgrade_split_button"
    MENU_ACCELERATORS = "menu_accelerators"
    MENU_BAR = "menu_bar"
    MENU_DOWNGRADE_SUBMENU = "menu_downgrade_submenu"
    MENU_HAMBURGER = "menu_hamburger"
    MENU_ICONS = "menu_icons"
    MENU_PACKAGE = "menu_package"
    MENU_SIDEBAR = "menu_sidebar"
    RELEASE_BUTTON = "release_button"
    RELEASE_DIALOG = "release_dialog"
    RELEASE_WATCH = "release_watch"
    SEARCH_BAR = "search_bar"
    SEARCH_FILTER_WHILE_TYPING = "search_filter_while_typing"
    SEARCH_MODES = "search_modes"
    SEARCH_RESULTS_BANNER = "search_results_banner"
    SETTINGS_COLOUR_SCHEME_FILES = "settings_colour_scheme_files"
    SETTINGS_COLUMNS = "settings_columns"
    SETTINGS_FILES_VIEW = "settings_files_view"
    SETTINGS_MENU_BAR = "settings_menu_bar"
    SETTINGS_PAGE_APPEARANCE = "settings_page_appearance"
    SETTINGS_PAGE_FILE = "settings_page_file"
    SETTINGS_PAGE_GENERAL = "settings_page_general"
    SETTINGS_PAGE_UPDATE_CHECKS = "settings_page_update_checks"
    SETTINGS_PAGE_UPDATE_SOURCES = "settings_page_update_sources"
    SETTINGS_REGISTRY = "settings_registry"
    SETTINGS_RESTORE_DEFAULTS = "settings_restore_defaults"
    SETTINGS_SOURCE_ABOUT = "settings_source_about"
    SETTINGS_SOURCE_FOLDERS = "settings_source_folders"
    SETTINGS_SOURCE_FORM = "settings_source_form"
    SETTINGS_SOURCE_HELP_LINK = "settings_source_help_link"
    SETTINGS_SOURCE_OFF_HIDES = "settings_source_off_hides"
    SETTINGS_SOURCE_SECRET = "settings_source_secret"
    SETTINGS_STATUS_CLICK = "settings_status_click"
    SETTINGS_TOOLBAR_STYLE = "settings_toolbar_style"
    SETTINGS_UPDATE_CHECKS_FEDORA_TIMER = "settings_update_checks_fedora_timer"
    SETTINGS_UPDATE_CHECKS_STALE_DAYS = "settings_update_checks_stale_days"
    SETTINGS_WATCH_RELEASES = "settings_watch_releases"
    SETTINGS_WINDOW = "settings_window"
    SIDEBAR_COUNTS = "sidebar_counts"
    SIDEBAR_CUSTOM_FILTER_EDIT = "sidebar_custom_filter_edit"
    SIDEBAR_CUSTOM_FILTER_MENU = "sidebar_custom_filter_menu"
    SIDEBAR_ENVIRONMENTS_TREE = "sidebar_environments_tree"
    SIDEBAR_GROUP_CHANGE = "sidebar_group_change"
    SIDEBAR_MARK_UPGRADES = "sidebar_mark_upgrades"
    SIDEBAR_SECTION_ICONS = "sidebar_section_icons"
    SIDEBAR_VIEW_TITLE = "sidebar_view_title"
    SIDEBAR_VIEWS = "sidebar_views"
    SOURCES_APPLY_REVIEW = "sources_apply_review"
    SOURCES_APPLY_RUN = "sources_apply_run"
    SOURCES_CLEANUP = "sources_cleanup"
    SOURCES_ERROR_ACTIONS = "sources_error_actions"
    SOURCES_ITEM_WEB_PAGE = "sources_item_web_page"
    SOURCES_LIST = "sources_list"
    SOURCES_MARK = "sources_mark"
    SOURCES_MARK_MENU = "sources_mark_menu"
    SOURCES_NEEDS_SETUP = "sources_needs_setup"
    SOURCES_OVERVIEW = "sources_overview"
    SOURCES_RELOAD_LOG = "sources_reload_log"
    SOURCES_RELOAD_MENU = "sources_reload_menu"
    SOURCES_SETTINGS_STATE = "sources_settings_state"
    SOURCES_SHADOWS_WARNING = "sources_shadows_warning"
    SOURCES_MARKED_NODES = "sources_marked_nodes"
    SOURCES_SIDEBAR = "sources_sidebar"
    SOURCES_SIDEBAR_INDICATOR = "sources_sidebar_indicator"
    START_EXIT_STATUS = "start_exit_status"
    SYSTEM_FILE_MANAGER = "system_file_manager"
    SYSTEM_POLKIT = "system_polkit"
    SYSTEM_THEME_FOLLOWS_DESKTOP = "system_theme_follows_desktop"
    SYSTEM_WEB_LINKS = "system_web_links"
    TRANSLATIONS_CATALOGS = "translations_catalogs"
    TRAY_SOURCES_BREAKDOWN = "tray_sources_breakdown"
    WINDOW_APPLY_CHIP = "window_apply_chip"
    WINDOW_BUSY_DIALOG = "window_busy_dialog"
    WINDOW_BUSY_DIALOG_QUIT = "window_busy_dialog_quit"
    WINDOW_BUSY_DIALOG_RESOLVING = "window_busy_dialog_resolving"
    WINDOW_CLOSE_PENDING = "window_close_pending"
    WINDOW_FRACTIONAL_SCALE = "window_fractional_scale"
    WINDOW_HEADER_BUTTONS = "window_header_buttons"
    WINDOW_KEYBOARD_ONLY = "window_keyboard_only"
    WINDOW_PANES_SAVED = "window_panes_saved"
    WINDOW_ROOT_INDICATOR = "window_root_indicator"
    WINDOW_STATUS_BAR = "window_status_bar"


DESCRIPTIONS: dict[Feature, str] = {
    Feature.DETAILS_ADVISORIES_TAB: 'The advisories tab appears only for packages that have advisories',
    Feature.DETAILS_BLOCKED_REASON: 'The dependencies tab says why an upgrade is blocked, and asks for it once',
    Feature.DETAILS_CHANGELOG: 'The changelog tab of a package',
    Feature.DETAILS_DESCRIPTION: 'The description tab: summary, long description, homepage',
    Feature.DETAILS_FILES_COPY_PATH: 'Copy Path in the Files tab copies the selected paths (Ctrl+C)',
    Feature.DETAILS_FILES_FILTER: 'The Files tab filter: text anywhere in the path, or a shell pattern; matches are bold',
    Feature.DETAILS_FILES_LIST: 'The Files tab as a flat list of full paths, one per row, instead of the folder tree',
    Feature.DETAILS_FILES_SHOW_IN_FM: 'Show in File Manager for a file of the Files tab',
    Feature.DETAILS_FILES_TREE: 'The Files tab as a folder tree, every folder open, with the filter',
    Feature.DETAILS_LINKS: 'Links in the tabs: packages, dependencies and web pages',
    Feature.DETAILS_REMEMBER_TAB: 'The details tab stays the one the user chose, across sessions',
    Feature.DETAILS_TABS: 'The detail tabs: description, general, dependencies, advisories, files, versions, changelog',
    Feature.DETAILS_VERSIONS: 'The Versions tab: the versions of a package, its repository and its state',
    Feature.DIALOG_ABOUT_TOOLKIT: 'About names the front end and its toolkit version',
    Feature.DIALOG_APPLY: 'The Apply changes review: everything the transaction does, before it runs',
    Feature.DIALOG_APPLY_CANNOT_APPLY: "When nothing can be done: the problem, with 'Undo What Is Possible' and 'Show Locked Packages'",
    Feature.DIALOG_APPLY_COMMAND: "'Equivalent command': the dnf5 command the transaction runs, shown read-only",
    Feature.DIALOG_APPLY_CONFLICTS: 'Installed packages that conflict with the marked changes are offered for removal, then the review; Kram closes after it removed its own front end',
    Feature.DIALOG_APPLY_DOWNLOAD_ONLY: "Checkbox 'Download packages only': fetch the packages, install nothing",
    Feature.DIALOG_APPLY_FREE_SPACE: 'Apply stays off when the disk cannot hold the change; a download that fits is allowed',
    Feature.DIALOG_APPLY_RECOMMENDATIONS: 'Recommended packages with a checkbox each; unchecking resolves again without them',
    Feature.DIALOG_APPLY_SKIPPED: 'Marked changes the resolver left out are shown above the list',
    Feature.DIALOG_CLEANUP: 'Cleanup: the package caches and the leftover configuration files',
    Feature.DIALOG_CLEANUP_CACHES: 'Cache rows: size, number of files, Clean and Download Again',
    Feature.DIALOG_CLEANUP_COMPARE: 'Compare: a leftover file against the current one, as a coloured diff',
    Feature.DIALOG_CLEANUP_DELETE_UNUSED: 'Delete Unused: remove leftover copies whose file no longer exists, after a question',
    Feature.DIALOG_CLEANUP_LEFTOVERS: 'Leftover configuration files (.rpmsave, .rpmnew) with their date and size',
    Feature.DIALOG_CLEANUP_SEARCH_ALL: 'Search All Folders: look in the folders only root can read, as root',
    Feature.DIALOG_COPR: 'COPR repositories: the enabled projects, and search for new ones',
    Feature.DIALOG_COPR_ENABLE_FROM_SEARCH: 'Enable a search result, or the owner/project typed in the field',
    Feature.DIALOG_COPR_NO_BUILD_QUESTION: 'Asks before enabling a project that has no build for this Fedora',
    Feature.DIALOG_COPR_PACKAGES: 'Show packages of an enabled COPR project from the dialog',
    Feature.DIALOG_COPR_REMOVE_QUESTION: "Remove asks first, with 'Show packages' when installed packages come from the project",
    Feature.DIALOG_CUSTOM_FILTERS: 'Custom Filters: named lists of conditions, edited in a dialog',
    Feature.DIALOG_CUSTOM_FILTERS_COUNT: 'Live count: how many packages the filter being edited matches',
    Feature.DIALOG_CUSTOM_FILTERS_MATCH: "'Show packages that match': all conditions or any condition",
    Feature.DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW: 'New Filter From View: a filter from the current view and search text',
    Feature.DIALOG_HISTORY: 'Transaction History: the transactions, their packages, and undo',
    Feature.DIALOG_HISTORY_FILTER: 'Filter the transactions by package name',
    Feature.DIALOG_HISTORY_OPEN_PACKAGE: 'A package of a transaction opens in the main window; the history closes',
    Feature.DIALOG_HISTORY_UNDO: 'Mark Changes to Undo: marks the changes that undo the selected transaction',
    Feature.DIALOG_INSTALL_FILE: 'Install Package File: what an .rpm does, and the install button',
    Feature.DIALOG_INSTALL_FILE_CHECK: 'Reinstall checks the installed files with rpm -V first; what it repairs is listed',
    Feature.DIALOG_INSTALL_FILE_COMMAND: "'Equivalent command': sudo dnf5 install <file>, read-only",
    Feature.DIALOG_INSTALL_FILE_FILES: 'The files of the package file as a folder tree or a flat list, as the Files tab shows them, with the filter',
    Feature.DIALOG_INSTALL_FILE_RECOMMENDATIONS: 'Recommended packages of the file, with checkboxes',
    Feature.DIALOG_MIRRORS: 'Mirrors of a repository: the list its metalink gives, and pinning the repository to one',
    Feature.DIALOG_MIRRORS_APPLY_IN_PLACE: 'Use Selected Mirror, Automatic and the fastest-mirror switch run over the Mirrors window, which stays open and then shows the new state',
    Feature.DIALOG_MIRRORS_AUTOMATIC: "Automatic: the repository goes back to taking its mirrors from the list",
    Feature.DIALOG_MIRRORS_FASTEST: "Turn dnf's own fastest-mirror search on or off, for every repository",
    Feature.DIALOG_MIRRORS_IN_USE: 'The mirror the repository is pinned to is marked in the list: In use, in bold',
    Feature.DIALOG_MIRRORS_OVER_REPOSITORIES: 'Mirrors opens over Repositories, which stays open behind it',
    Feature.DIALOG_MIRRORS_PIN: 'Use Selected Mirror: pin the repository to it; asks about an out-of-date or plain http mirror',
    Feature.DIALOG_MIRRORS_SPEED_TEST: 'Test Speed: how fast each mirror answers and downloads, the quickest first; Stop',
    Feature.DIALOG_PROGRESS: 'The progress of a helper request: stage, one bar for the download and then the installation (or for each update source in turn), log; the bar and its label go away once it is over',
    Feature.DIALOG_PROGRESS_AUTO_CLOSE: "Checkbox 'Close when finished successfully', remembered",
    Feature.DIALOG_PROGRESS_CANCEL_DOWNLOAD: "Cancel while Apply changes loads the repositories or downloads the packages; nothing is changed and the marks stay. Off once the rpm transaction starts. Cancel while Reload downloads the metadata: the repositories not refreshed by then keep what they had and the update sources are not checked. Where Cancel is shown but cannot stop what runs, it is off",
    Feature.DIALOG_PROGRESS_CLOSE_LOCK: 'The dialog cannot be closed while the transaction runs (Esc, close button, window close)',
    Feature.DIALOG_PROGRESS_DOWNLOAD_RATE: 'During the download the label of the bar also says how fast it goes and about how long it still takes',
    Feature.DIALOG_PROGRESS_KEY_QUESTION: 'The GPG key question of a repository, answered in the dialog',
    Feature.DIALOG_PROGRESS_LIVE_ROWS: "The log's row of a file being downloaded, a package being installed, a scriptlet or an update of an update source (with the runtimes it brings along) is updated in place: a mark for its state before the text, its size and percentage after it. What runs is at the log's end and settles above once it is over; packages already downloaded are one row and not in the total",
    Feature.DIALOG_PROGRESS_LOG: "'Details' log of the helper's events, timestamped",
    Feature.DIALOG_PROGRESS_LOG_COLLAPSE: "'Details' collapses and expands, remembered; it expands by itself on a warning or an error",
    Feature.DIALOG_PROGRESS_LOG_WRAP: "A long line of the log is wrapped under its own text, not under its time; there is no sideways scrolling",
    Feature.DIALOG_PROGRESS_PRELOAD: "Once a run that changes the catalog is over (Apply changes, Reload, COPR, repositories, mirrors, version lock), the package catalog loads while the dialog still shows its outcome: closing it shows the new list without the wait",
    Feature.DIALOG_PROGRESS_REPO_WARNING: "Repositories whose metadata could not be downloaded (skip_if_unavailable) end the run as a warning, 'Done with errors.', that names them; the failed download's log line names its repository, Details opens and the dialog does not close by itself",
    Feature.DIALOG_PROGRESS_SCRIPTLETS: "Each rpm scriptlet that runs is a line of the log, with what it printed under it; a failed one is a warning or an error",
    Feature.DIALOG_PROGRESS_SCRIPTLET_STEPS: "The installation's part of the bar counts the packages' own scriptlets (from their headers) as steps besides the packages, and the bar is full only once the transaction is over, triggers included; its label says how many scriptlets have run",
    Feature.DIALOG_REPOSITORIES: "Repositories: enable and disable, show packages, remove the user's own",
    Feature.DIALOG_REPOSITORIES_FILTER: 'Filter the repositories by id or name',
    Feature.DIALOG_REPOSITORIES_MIRRORS: 'Mirrors… for a repository that has a list of mirrors; off, with the reason, for one that has one address',
    Feature.DIALOG_REPOSITORIES_MIRROR_COLUMN: "The Mirror column of the repositories table: Automatic, or the host of the mirror the repository is pinned to",
    Feature.DIALOG_REPOSITORIES_REMOVE: 'Remove names every repository of the file, and the packages that come from them',
    Feature.DIALOG_REPOSITORIES_REMOVE_IN_PLACE: 'Removing a repository runs over the Repositories dialog, which stays open',
    Feature.DIALOG_REPOSITORIES_SHOW_AUX: "Checkbox 'Show debuginfo and source repositories'",
    Feature.DIALOG_REPOSITORIES_UPDATES_IN_PLACE: 'After a change made from it (a removal, a mirror) the Repositories table shows the new state without closing',
    Feature.DIALOG_RESIZE: 'The dialogs are windows of their own that can be moved and resized; questions, the wait dialog and About are not',
    Feature.DIALOG_SIZES_SAVED: 'Each dialog opens at the size the user left it at',
    Feature.DIALOG_WHATS_NEW: "What's New: the release notes, newest first",
    Feature.DIALOG_WHATS_NEW_OVER_ABOUT: "What's New opens over About, which stays open behind it",
    Feature.ICON_NON_PIXELATED: 'The painted status, origin and mark icons are sharp at every screen scale',
    Feature.INSTALL_FILE_ARGUMENT: 'kram file.rpm opens the installer alone, without the main window',
    Feature.INSTALL_FILE_DROP: 'An .rpm dropped on the main window opens the installer',
    Feature.INSTALL_FILE_OPEN_MENU: 'File → Open Package File…: choose an .rpm, remembers its folder',
    Feature.INSTANCE_ACTIVATION_TOKEN: "A second start focuses the window with the desktop's activation token (Wayland)",
    Feature.INSTANCE_TRAY: "The tray's click shows the running Kram; kram --upgradable opens on the upgradable filter",
    Feature.LIST_COLUMNS: 'Columns can be shown and hidden, reordered and resized; the state is saved',
    Feature.LIST_CONTEXT_MENU: "Right-click on a row: the package's menu",
    Feature.LIST_DOUBLE_CLICK_MARK: 'Double click toggles the likely mark of the row',
    Feature.LIST_EMPTY_EXPLANATION: 'The empty list says why it is empty and links to the results',
    Feature.LIST_LOCK_PADLOCK: 'A padlock on a locked package, and the upgrade it holds back',
    Feature.LIST_MULTI_SELECT: 'Several rows selected at once; the actions apply to all of them',
    Feature.LIST_POSITION: "The list says where the cursor is: row 12 of 3253",
    Feature.LIST_ROW_MENU_MARKER: "The cursor's row says it has a menu: a … at its end, which opens it",
    Feature.LIST_ROW_TINT: "Rows with a mark are tinted with the mark's colour",
    Feature.LIST_SORT: 'Sorting by a column header, one sort at a time',
    Feature.LIST_VERSION_LOCK: 'Lock Version and Unlock Version: keep a package at its installed version',
    Feature.LIST_STATUS_CLICK: 'A click on the status cell opens the status menu, or marks the likely action',
    Feature.MARKINGS_CSV_EXPORT: 'Export the package list as CSV',
    Feature.MARKINGS_FILE: 'Save the marks to a file and read them back',
    Feature.MARK_APPLY_BUTTON: 'The Apply button: previews the transaction, then runs it after the review',
    Feature.MARK_INSTALL_REMOVE: 'Mark for installation and for removal (Ins, Del)',
    Feature.MARK_UNMARK_ALL: 'Unmark All (Ctrl+Shift+Z)',
    Feature.MARK_UNMARK_ONE: 'Unmark the selected package (Ctrl+Z)',
    Feature.MARK_UNNEEDED: 'Mark unneeded dependencies for removal: what autoremove would remove',
    Feature.MARK_UPGRADE_ALL: 'Mark All Upgrades (Ctrl+U)',
    Feature.MARK_UPGRADE_BY_ADVISORY: 'Mark upgrades by advisory kind: security, critical and important, fixes',
    Feature.MARK_UPGRADE_SPLIT_BUTTON: 'The split button next to Reload: its arrow lists the advisory kinds',
    Feature.MENU_ACCELERATORS: 'Keyboard shortcuts, as the menus show them',
    Feature.MENU_BAR: 'The menu bar: File, Edit, Package, Settings, Help',
    Feature.MENU_DOWNGRADE_SUBMENU: 'Downgrade submenu: the older versions of the selected package',
    Feature.MENU_HAMBURGER: "The header bar's main menu, hidden while the menu bar is shown",
    Feature.MENU_ICONS: 'Icons in menus',
    Feature.MENU_PACKAGE: 'Package menu: the actions of the selected row',
    Feature.MENU_SIDEBAR: "Sidebar context menu: the entry's actions",
    Feature.RELEASE_BUTTON: 'The Fedora N button: a new release is out',
    Feature.RELEASE_DIALOG: 'Fedora N dialog: check for COPR builds, log, cancel, release notes, guide, open the upgrade tool',
    Feature.RELEASE_WATCH: 'Watch Fedora Releases: asks Bodhi on Reload',
    Feature.SEARCH_BAR: 'The search field with its mode, in the header bar',
    Feature.SEARCH_FILTER_WHILE_TYPING: 'The list filters while the search text is typed; the field says so',
    Feature.SEARCH_MODES: 'Search modes: Name, Name + summary, Description, Provides, File',
    Feature.SEARCH_RESULTS_BANNER: 'A band over the list while a search filters it: the search, the sidebar entry, '
                                   'the count, Clear',
    Feature.SETTINGS_COLOUR_SCHEME_FILES:
        "Colour schemes are files (kram-tui): the built-in schemes and the user's own, in a format described in "
        "docs/TUI_COLOUR_SCHEMES.md; chosen in Appearance and read when chosen",
    Feature.SETTINGS_COLUMNS:
        "Appearance: which columns the package list shows and their order; an open window follows at once",
    Feature.SETTINGS_FILES_VIEW:
        "Appearance: the Files tab as a folder tree or a list; the open tabs and the install dialog follow at once",
    Feature.SETTINGS_MENU_BAR: "The 'Show Menu Bar' setting: the menu bar instead of the header menu",
    Feature.SETTINGS_PAGE_APPEARANCE:
        "The Appearance page: the front end's own look (toolbar, menu bar, colour scheme), the columns, the Files tab",
    Feature.SETTINGS_PAGE_FILE:
        "The Settings File page, last in the page list: where kram.conf and sources/ are, Open Folder, Restore Defaults",
    Feature.SETTINGS_PAGE_GENERAL:
        "The General page: the status click, closing the progress window, Watch Fedora Releases, asking before quitting",
    Feature.SETTINGS_PAGE_UPDATE_CHECKS:
        "The Update Checks page: the tray icon, the stale-data days, Fedora's timer, other notifiers",
    Feature.SETTINGS_PAGE_UPDATE_SOURCES:
        "The Update Sources page: the sources with their state, System packages (dnf) first, built in and always on",
    Feature.SETTINGS_REGISTRY: 'Settings come from one registry: a new setting shows up in every front end',
    Feature.SETTINGS_RESTORE_DEFAULTS:
        "Restore Defaults per page, and Restore All Defaults… after a question; sizes, the search history and the tray "
        "icon are kept",
    Feature.SETTINGS_SOURCE_ABOUT:
        "A source's page explains how it works (its manifest's about: as whom it runs, what to do by hand) and lists its "
        "named web pages (links), which open in the browser (the addresses in the terminal)",
    Feature.SETTINGS_SOURCE_FOLDERS:
        "A source's folder list setting: Add Folder… (typed in the terminal), Remove, and a Recursive box per folder",
    Feature.SETTINGS_SOURCE_FORM:
        "A source's own page: the common fields (checked, counted in the tray, checked in the background), then the "
        "form from its manifest",
    Feature.SETTINGS_SOURCE_HELP_LINK:
        "A source setting's help line under the field, and its link button that opens a web page (the address in the "
        "terminal)",
    Feature.SETTINGS_SOURCE_OFF_HIDES:
        "While a source's Check for updates is off, its page hides the rest of its settings: what is left cannot be "
        "taken for settings that work",
    Feature.SETTINGS_SOURCE_SECRET:
        "A source's secret setting (a token): a hidden entry with Show, kept in the Secret Service (or a private file "
        "after a question), where it is kept, Forget",
    Feature.SETTINGS_STATUS_CLICK: 'The setting: clicking the status icon marks the likely action',
    Feature.SETTINGS_TOOLBAR_STYLE: "Toolbar style (Qt's own setting)",
    Feature.SETTINGS_UPDATE_CHECKS_FEDORA_TIMER:
        "Turn On Fedora's Update Check: asks for the password, shows the timer's state",
    Feature.SETTINGS_UPDATE_CHECKS_STALE_DAYS: 'Warn when the package information is older than N days',
    Feature.SETTINGS_WATCH_RELEASES: 'The setting Watch Fedora Releases: the Fedora N button follows it',
    Feature.SETTINGS_WINDOW:
        "Settings → Preferences… (Ctrl+,): one window, the page list on the left, the page on the right; changes "
        "apply at once, only Close",
    Feature.SIDEBAR_COUNTS: 'The counts beside each sidebar entry',
    Feature.SIDEBAR_CUSTOM_FILTER_EDIT: 'Double click a custom filter to edit it',
    Feature.SIDEBAR_CUSTOM_FILTER_MENU: 'Custom filter menu: only the actions that make sense for a custom filter',
    Feature.SIDEBAR_ENVIRONMENTS_TREE: 'Environments as a tree of their groups',
    Feature.SIDEBAR_GROUP_CHANGE: 'Groups are installed or removed at once from the sidebar',
    Feature.SIDEBAR_MARK_UPGRADES: "The menu of Upgradable, Security updates and Bug fix updates marks the upgrades they list",
    Feature.SIDEBAR_SECTION_ICONS: 'The section buttons (status, origin, groups, environments, search, custom) have icons',
    Feature.SIDEBAR_VIEW_TITLE: "The sidebar's title steps through the views: ← Status → 1/6, its arrows clickable",
    Feature.SIDEBAR_VIEWS: "The sidebar's sections: status, origin, groups, environments, search results, custom filters",
    Feature.SOURCES_APPLY_REVIEW:
        "The Apply review has a section per update source after the system packages; Apply works with source marks only",
    Feature.SOURCES_APPLY_RUN:
        "Applying runs dnf first, then each update source in turn in the same progress window; Cancel stops the running "
        "source and skips the rest; a summary per source at the end",
    Feature.SOURCES_CLEANUP:
        "The Cleanup dialog has a section per update source: scanned on open, checked by safety, its own Clean button",
    Feature.SOURCES_ERROR_ACTIONS:
        "A source's error offers Settings… at the setting to fix (always for a refused credential) and Open Web Page",
    Feature.SOURCES_ITEM_WEB_PAGE: "Open Web Page in the menu of a source's row that has a page (its release notes)",
    Feature.SOURCES_LIST:
        "An update source's list: name, installed and new version, then the source's own columns, sorted by their type; "
        "a note under a row",
    Feature.SOURCES_MARK:
        "Marking a source's updates as packages are marked, with the updates they require; Mark All Upgrades marks them too",
    Feature.SOURCES_MARK_MENU:
        "Mark All Upgrades' arrow (the U list in a terminal) ends with Mark All <Source> Updates for each update source "
        "that is on",
    Feature.SOURCES_NEEDS_SETUP:
        "A source with an empty required setting is not run: it shows Needs Setup with Configure… in the settings and "
        "in the sidebar",
    Feature.SOURCES_OVERVIEW:
        "Other Updates itself lists every installed update source: its count or its state, what it does, and Turn On "
        "or Settings… (Configure… while it needs setup); Update Sources Settings… opens the settings of all of them",
    Feature.SOURCES_RELOAD_LOG:
        "Reload checks the update sources that are on in its progress window, after the repositories: each source's "
        "own log lines (AppImage: each file, where it is published, what GitHub said) in the details, then how many "
        "updates it has",
    Feature.SOURCES_RELOAD_MENU:
        "While an update source is on, Reload has an arrow (a list in a terminal): Reload DNF alone, then Check for "
        "<Source> Updates for each such source",
    Feature.SOURCES_SETTINGS_STATE:
        "The Update Sources page lists the installed sources with their real state: on, off, incompatible and why, not "
        "installed",
    Feature.SOURCES_SHADOWS_WARNING:
        "A warning on an update source's row when what it installs for the user shadows installed system packages",
    Feature.SOURCES_MARKED_NODES:
        "Marked has a child per update source that has updates marked, named after it with how many: it lists those "
        "updates alone (one unmarked there stays until another entry is opened), and goes with the last of them",
    Feature.SOURCES_SIDEBAR:
        "Other Updates at the end of the Status view, the update sources that are on under it with their counts (one "
        "that is off is left out: Other Updates itself turns it on); a source's context menu opens its settings",
    Feature.SOURCES_SIDEBAR_INDICATOR:
        "An attention indicator on Other Updates (and on the Status button while another view is shown) until it or a "
        "source is chosen, again for a newly installed source",
    Feature.START_EXIT_STATUS: "The command's exit status is 1 when the last catalog load or the last change failed, when the package file cannot be installed, or after a crash; 0 otherwise, a cancelled change included",
    Feature.SYSTEM_FILE_MANAGER: "Show in File Manager: reveals a file in the desktop's file manager",
    Feature.SYSTEM_POLKIT: 'Changes ask for authorization (polkit, through pkexec); the helper runs as root',
    Feature.SYSTEM_THEME_FOLLOWS_DESKTOP: 'Light and dark follow the desktop, in GNOME sessions',
    Feature.SYSTEM_WEB_LINKS: 'Web links open in the browser; only web addresses are followed',
    Feature.TRANSLATIONS_CATALOGS: 'Every string is translated in the 12 catalogs',
    Feature.TRAY_SOURCES_BREAKDOWN:
        "The tray icon also counts the update sources counted in the tray; tooltip and menu break the count down per "
        "source",
    Feature.WINDOW_APPLY_CHIP: "The marks' count on the status line is a chip with Apply's key, which applies them",
    Feature.WINDOW_BUSY_DIALOG: 'A modal dialog over the window while the package catalog loads',
    Feature.WINDOW_BUSY_DIALOG_QUIT: 'That dialog offers Quit while another package manager holds the lock',
    Feature.WINDOW_BUSY_DIALOG_RESOLVING: 'The same dialog while dependencies are resolved',
    Feature.WINDOW_CLOSE_PENDING: 'Closing the window asks about what is still running or pending',
    Feature.WINDOW_FRACTIONAL_SCALE: 'Sharp at 125 % and 150 %',
    Feature.WINDOW_HEADER_BUTTONS: 'Header: Reload, Apply, Mark upgrades, COPR, Repositories',
    Feature.WINDOW_KEYBOARD_ONLY: 'Everything reachable from the keyboard',
    Feature.WINDOW_PANES_SAVED: 'The window size and the pane dividers are saved',
    Feature.WINDOW_ROOT_INDICATOR: 'Run as root, the window says so: a ROOT badge, and in GTK a red-tinted header',
    Feature.WINDOW_STATUS_BAR: "Status bar: the number of packages, the catalog's age, the warning link",
}

# the front ends: the packages under kram/ that markers belong to
FRONT_NAMES: tuple[str, ...] = ("qt", "gtk", "tui")

# the front ends that are released: nothing may be PLANNED in them
FRONTS_RELEASED: frozenset[str] = frozenset({"qt", "gtk", "tui"})

# features being built on a feature branch: they may be PLANNED in a released front end, but no release is made while
# this is not empty (scripts/parity_report.py --release). Empty it, by building the features, before the branch is merged.
IN_DEVELOPMENT: frozenset[Feature] = frozenset()


# Every action of the main window (kram.app.actions.action_defs) and every setting of the registry
# (kram.app.preferences) names the feature it belongs to. A new one without an entry fails tests/test_parity.py.
ACTION_FEATURES: dict[str, Feature] = {
    "about": Feature.DIALOG_ABOUT_TOOLKIT,
    "apply": Feature.MARK_APPLY_BUTTON,
    "back": Feature.DETAILS_LINKS,
    "cache": Feature.DIALOG_CLEANUP,
    "copr": Feature.DIALOG_COPR,
    "copy_name": Feature.MENU_PACKAGE,
    "copy_nevra": Feature.MENU_PACKAGE,
    "export_csv": Feature.MARKINGS_CSV_EXPORT,
    "filters": Feature.DIALOG_CUSTOM_FILTERS,
    "find": Feature.SEARCH_BAR,
    "history": Feature.DIALOG_HISTORY,
    "lock": Feature.LIST_VERSION_LOCK,
    "mark.install": Feature.MARK_INSTALL_REMOVE,
    "mark.mark_dep": Feature.MENU_PACKAGE,
    "mark.mark_user": Feature.MENU_PACKAGE,
    "mark.reinstall": Feature.MENU_PACKAGE,
    "mark.remove": Feature.MARK_INSTALL_REMOVE,
    "mark.upgrade": Feature.MARK_UPGRADE_ALL,
    "mark_unneeded": Feature.MARK_UNNEEDED,
    "mark_upgrades": Feature.MARK_UPGRADE_ALL,
    "mark_upgrades.fixes": Feature.MARK_UPGRADE_BY_ADVISORY,
    "mark_upgrades.security": Feature.MARK_UPGRADE_BY_ADVISORY,
    "mark_upgrades.security_high": Feature.MARK_UPGRADE_BY_ADVISORY,
    "new_filter": Feature.DIALOG_CUSTOM_FILTERS_NEW_FROM_VIEW,
    "open_file": Feature.INSTALL_FILE_OPEN_MENU,
    "preferences": Feature.SETTINGS_WINDOW,
    "properties": Feature.DETAILS_TABS,
    "quit": Feature.MENU_BAR,
    "read_marks": Feature.MARKINGS_FILE,
    "reload": Feature.WINDOW_HEADER_BUTTONS,
    "reload_cache": Feature.MENU_BAR,
    "repos": Feature.DIALOG_REPOSITORIES,
    "save_marks": Feature.MARKINGS_FILE,
    "show_in_history": Feature.DIALOG_HISTORY,
    "unlock": Feature.LIST_VERSION_LOCK,
    "unmark": Feature.MARK_UNMARK_ONE,
    "unmark_all": Feature.MARK_UNMARK_ALL,
    "why_blocked": Feature.DETAILS_BLOCKED_REASON,
}

SETTING_FEATURES: dict[str, Feature] = {
    "details/files-view": Feature.SETTINGS_FILES_VIEW,
    "distro/watch": Feature.SETTINGS_WATCH_RELEASES,
    "gtk/columns": Feature.SETTINGS_COLUMNS,
    "gtk/menubar": Feature.SETTINGS_MENU_BAR,
    "progress/auto_close": Feature.DIALOG_PROGRESS_AUTO_CLOSE,
    "qt/columns": Feature.SETTINGS_COLUMNS,
    "table/status_click": Feature.SETTINGS_STATUS_CLICK,
    "toolbar/style": Feature.SETTINGS_TOOLBAR_STYLE,
    "tui/centre_scrolling": Feature.SETTINGS_REGISTRY,
    "tui/columns": Feature.SETTINGS_COLUMNS,
    "tui/confirm_quit": Feature.WINDOW_CLOSE_PENDING,
    "tui/details_height": Feature.WINDOW_PANES_SAVED,
    "tui/pinned": Feature.WINDOW_PANES_SAVED,
    "tui/scheme": Feature.SETTINGS_REGISTRY,
    "tui/sidebar_width": Feature.WINDOW_PANES_SAVED,
    "tui/status_glyphs": Feature.SETTINGS_REGISTRY,
    "update_checker/stale_days": Feature.SETTINGS_UPDATE_CHECKS_STALE_DAYS,
}
