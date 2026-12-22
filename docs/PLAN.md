# Kram — a Synaptic-style package manager for Fedora

Repository: https://github.com/elmodos/kram · App ID: `io.github.elmodos.Kram`

MVP plan. Goal: give a long-time Debian user on Fedora the same feeling Synaptic gives — the full
package list, full control, and nothing happens until you press "Apply".

## 1. Principles (what we do and what we don't)

- **One dense tool window**: menu, toolbar, filter sidebar, table, detail tabs, status bar. No "store",
  cards, screenshots, ratings or animations.
- **Mark → review → apply.** Clicking a checkbox only *marks* an action. Nothing is installed or removed
  until "Apply" is pressed and the full list of changes, dependencies included, has been shown.
- **Honesty**: the GUI shows what `dnf5` would do and can print the equivalent command
  (`dnf5 install … remove …`), for trust and for copying into a terminal.
- **Speed**: start-up ≤ 2–3 s on a warm cache, search is instant (≤ 50 ms per keystroke).
- **The GUI never runs as root.** Only a small helper does, for the duration of a transaction.
- **English source strings, translated with gettext** (see §9).

## 2. Technology

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.14 (system) | libdnf5 bindings are packaged, nothing to build |
| GUI | **PySide6 (Qt 6)** | native Breeze look on KDE; `QTreeView` + a custom model handles 100k rows virtually; classic widgets (menus, toolbars, splitters) without libadwaita's mobile-first patterns |
| Package backend | **`python3-libdnf5`** (direct bindings) | the same logic as `dnf5`; reading works without root from the system cache |
| Privileges | **pkexec + our own helper** (JSON over stdin/stdout) + polkit policy | full control over progress and errors; one password prompt per session |
| COPR | `dnf5 copr …` through the helper + Copr API (`/api_3/`) for project search | the plugin already generates correct .repo files per chroot |
| Translations | **gettext** (`po/*.po`), Qt's own `qtbase_*.qm` for standard buttons | standard on Linux, supported by Weblate / Fedora's translation platform, works in non-Qt code |
| Tests | pytest, a fake backend; real transactions in a throwaway Fedora container | |
| Quality | ruff | |
| Packaging | RPM spec + our own COPR | installs like everything else |

Alternatives and why not (for now):
- **GTK4 + libadwaita** pushes towards the mobile HIG with no classic menu bar; looks foreign on KDE.
  GTK3 is a dead end.
- **dnf5daemon-server (D-Bus)** is the official route (dnfdragora uses it), but it is not installed by
  default, its API is still moving, it does not cover COPR, and progress/errors are harder to control.
  The transaction side is kept small so it can be swapped for dnf5daemon later.

### Measured on the development machine (Fedora 44, dnf5 5.4.6)
- `load_repos()` without root, `cache_only=True`: **~1.2 s**; a full query: ~1 s.
- **109,171** NEVRAs in the sack, **70,319** unique names, 73,247 "latest x86_64+noarch".
- 3,090 installed. `from_repo_id` of installed packages: `updates`, `fedora`, a hash like `6ecc2dfa…`
  (packages from the Anaconda installation image), `<unknown>` (not recorded), `@commandline` (installed
  from a local .rpm), `copr:…`, third-party repos → origin classification is real and useful (§4).

## 3. Architecture

```
┌──────────────── GUI process (user) ──────────────────────────────┐
│  Qt MainWindow ── app.Browser ── PackageList ── filters / search  │
│        │                    ▲                                     │
│        ▼                    │ snapshot (list[PkgRow])             │
│  MarkSet (marked actions) ─ │ ── Catalog (worker thread, libdnf5) │
│        │     resolve() for the preview (no root, no downloads)    │
└────────┼──────────────────────────────────────────────────────────┘
         │ pkexec kram_helper.py   (JSON lines over stdin/stdout)
┌────────▼──────── helper (root, lives for the session) ────────────┐
│ refresh | transaction{install,remove,upgrade,downgrade,reinstall, │
│ mark_user,mark_dep} | (M4: copr, repo enable/disable)             │
│ → events: download, rpm step, scriptlet, question, log, done      │
└───────────────────────────────────────────────────────────────────┘
```

Key decisions:
- **libdnf5 lives on one worker thread** (`Base` is not thread-safe). The GUI receives a *flat snapshot*
  of plain dataclasses, no SWIG objects. Details (dependencies, files, changelog) are lazy queries on the
  same thread.
- **One row = `name.arch`**, not a NEVRA. Inside: installed version, best available version, and the list
  of all versions (the "Versions" tab). Other arches (i686) are shown only when installed.
- **The goal is built once, by one function** (`kram.helper.kram_helper.build_goal`): the GUI resolves it
  unprivileged for the preview dialog, the helper resolves and runs the same request.
- **The helper is small and dumb**: it validates JSON requests against a whitelist, accepts no file paths
  or arbitrary arguments. It is the security boundary — review it separately.
- After every transaction or refresh the catalog reloads in the background, keeping cursor and filter.

### Repository layout
```
kram/
  __init__.py      # APP_ID, homepage
  __main__.py      # QApplication setup, translators
  i18n.py          # gettext setup: _(), ngettext(), pgettext(), N_()
  instance.py      # the single-instance D-Bus contract (names only; Qt side: ui/single_instance.py)
  core/            # no toolkit; unit-tested
    mainloop.py    # Post (run on the GUI thread) and a plain Signal: all the backend needs from a toolkit
    worker.py      # DnfWorker: the one libdnf5 thread, results posted back to the GUI thread
    model.py       # PkgRow, Origin, Status, details/preview dataclasses
    origin.py      # origin classification
    filters.py     # sidebar Status / Origin / Groups filters
    search.py      # ranked in-memory search
    marks.py       # MarkSet, allowed actions
    history.py     # a transaction's rows, planning an undo
    settings.py    # kram.conf, read and written in QSettings' INI format without Qt
    net.py, proc.py  # HTTP requests and programs on threads of their own, answers through Post (stdlib only)
    …              # copr, distro, releases, custom_filters, …, and the data a backend answers with: cache, leftovers,
                   # local_rpm, mirrors (with the speed test), repo_files, upgrade_audit
  backends/        # the system's package manager; the only code besides the helper that imports libdnf5 or rpm
    __init__.py    # system_backend(): the one backend of this installation, picked at the first call
    base.py        # the interface: Backend, its Catalog, Capabilities
    dnf/           # libdnf5 and rpm (tests/test_backends.py: nobody else imports them, nor this package)
      backend.py   # DnfBackend: imports the modules below when it is asked for something
      catalog.py   # libdnf5 → PkgRow snapshot, lazy details, resolve(), provides/file search
      updates.py, versionlock.py, history.py, upgrade_audit.py, provides_index.py   # libdnf5
      rpmdb.py, evr.py, local_rpm.py                                                # rpm
      cache.py, leftovers.py, mirrors.py, repo_files.py, command.py (the equivalent dnf5 command)
  app/             # no toolkit: what the window and the dialogs show and do (tests/test_toolkit_free.py)
    ports.py       # what a front end provides: Ui (questions, file dialogs, links), Bus, view_ref
    scheduler.py   # the Scheduler port (timers, idle calls); FakeScheduler for tests
    browser.py     # Browser: the main window's state and flows (mark, apply, reload, undo, quit)
    package_list.py, columns.py, sidebar.py, search.py, details.py, status.py, actions.py, preferences.py
    doc.py         # the small document model of the detail tabs and texts (Qt renders it: ui/doc_html.py)
    icons.py       # what the icons mean (IconRef), colours; the front ends draw them
    apply_review.py, progress.py, history.py, install.py, upgrade.py, copr.py, repos.py, cache.py,
    notifier.py, filters_edit.py, custom_filters.py, release_watch.py   # one logic module per dialog
  ipc/client.py    # pkexec'd helper process, event stream (subprocess + reader threads, no Qt)
  helper/kram_helper.py   # the root process (standalone: stdlib + libdnf5 only)
  notifier/        # the tray update checker: check.py, tray.py (Gio, no Qt), control.py
  ui/              # the Qt front end: widgets that draw what kram/app decides and forward what the user does;
                   # qt_loop.py (Post and Scheduler for Qt), qt_ui.py (the Ui port), doc_html.py, icons.py
po/                # kram.pot + one <lang>.po per translation
data/              # .desktop, AppStream metainfo, polkit policy, icon, systemd user units
packaging/kram.spec
.copr/Makefile     # SRPM for COPR's "make srpm" build method
scripts/           # i18n.sh, container_check.sh, rpm_check.sh, helper_driver.py, check_local_*.py
tests/
docs/              # this plan, the GTK front end plan, COPR notes, README screenshots
```
Packaging: `data/io.github.elmodos.Kram.{policy,desktop,metainfo.xml,svg}`, `packaging/kram.spec`,
`.copr/Makefile` (M5).

## 4. Data model and statuses (the "S" column)

Status icon (Synaptic-style box with colour/glyph):

| Status | Meaning |
|---|---|
| ☐ | not installed |
| ■ | installed, up to date |
| ■↑ | installed, an upgrade is available |
| ■↓ | installed version is newer than any repository has (local build, version withdrawn) |
| ■? | installed, no enabled repository provides it ("orphaned") |
| ■· | installed as a dependency and no longer needed (autoremove candidate) |
| marks | + install, ↑ upgrade, ↓ downgrade, R reinstall, ✕ remove, U/D install reason |
| 🔒 | dnf's version lock holds the package (§10, "Version lock"): a padlock in place of the glyph |

A separate narrow **Origin** column (second column, like the Ubuntu icon in Synaptic):

| Origin | Rule |
|---|---|
| Fedora (official) | `fedora`, `updates`, `updates-testing`, `fedora-cisco-openh264`, the Anaconda installer repo (hash id / `anaconda`) |
| COPR | `repo_id` starts with `copr:` → shown as `owner/project` |
| Third-party | any other repo (rpmfusion, google-chrome, vscode…), with the repo name |
| Local | `@commandline` |
| Unknown | `<unknown>`: dnf did not record where it came from |

For installed packages the origin is where it was installed *from*; for others, where it would come from.
The list of "official" repos should move to a config file (RHEL/CentOS Stream later).

Table columns: S · Origin · Package · Installed version · Latest version · Update type · Repository · Size ·
Summary. Sortable by any column; widths and order are saved.

Update types (0.7): `kram.backends.dnf.updates.upgrade_advisories` reads the advisories (updateinfo) of the versions
between the installed one and the newest available, as `dnf5 advisory list --updates`, and each upgradable
`PkgRow` carries them, the most important first (`Advisory.level`: the severity of a security advisory, else
its type). Shown as a dot before the latest version, the Update type column, an Advisories details tab (only for rows
with advisories, the dot in its title), Status →
Security updates / Bug fix updates, a custom filter field, and the ways to mark upgrades under the arrow of
Mark All Upgrades. The tray checker counts with the same function.

## 5. UI (MVP)

Laid out like Synaptic:

- **Menu**: File (Reload, Reload from cache, Quit) · Edit (Mark Upgrades ▸, Unmark All, Apply, Copy,
  Find) · Package (mark for install/upgrade/reinstall/removal, downgrade to…, install reason, unmark,
  Properties, Back) · Settings (Repositories, COPR) · Help.
- **Toolbar**: Reload · Mark All Upgrades · Apply · Properties · Repositories · search mode + field.
- **Sidebar** with view buttons below it (as in Synaptic):
  - *Status*: All / Installed / Not installed / Upgradable / Installed by user / Unneeded dependencies /
    Orphaned / Newer than repository / Marked. Each has a painted box, the same as the list's status column, so
    the view doubles as its legend.
  - *Origin*: Fedora / COPR (each project) / Third-party (each repo) / Local / Unknown.
  - *Groups*: comps groups and environments (Fedora's equivalent of "Sections"; the RPM `Group` tag is dead). Icons
    come from the system icon theme through a table of group ids with an obvious icon (comps has no icons; the
    dated comps-extras pixmaps are not used), a generic icon otherwise; installed groups are bold. A group's
    right-click menu runs `dnf5 group install` / `upgrade` / `remove` after the review (marked until 2026-11-19).
  - *Environments* (2026-11-19): comps environments in a view of their own, a tree of their groups.
  - *Search results*: query history.
  - *Custom filters*: user-defined condition lists (2026-11-04).
- **Table**: clicking the status box opens the action menu, as in Synaptic; double click installs/upgrades
  or unmarks. Settings → "Clicking the status icon marks the likely action" (off by default, like Synaptic's
  option; issue #5, 2026-11-12) makes the click do what double click does and opens the menu only where there
  is no obvious change (an installed package without an upgrade): removal is never one click. Multi-selection applies an action to all rows it fits. Marked rows are tinted.
- **Detail tabs**: Description · General (NEVRA, repos, license, URL, packager, build date, sizes, install
  reason) · Dependencies (Requires / Recommends / Suggests / Required by / Conflicts / Obsoletes / Provides,
  clickable) · Files (a folder tree or a list, with a filter) · Versions (all installed and available) · Changelog.
- **Status bar**: "N listed, M installed, K upgrades. X to install/upgrade, Y to remove." + metadata age.
- **Apply dialog**: tree of changes (dependencies and unneeded removals listed separately), download size
  and disk space change, the equivalent dnf5 command, "download only". Removing essential packages
  (kernel-core, systemd, dnf5, …) shows a red warning.
- **Progress window**: download and rpm progress, current step, expandable log, "close when finished".

Keyboard: `Ctrl+F` search, `Ctrl+R`/`F5` reload, `Ctrl+P` apply, `Ctrl+U` mark upgrades, `Ins` install,
`Del` remove, `Ctrl+Z` unmark, `Alt+←` back.

## 6. Search (that works)

The pain with dnfdragora is search through separate backend queries over fixed fields. Here:

- After loading, an **in-memory index** over ~70k `name.arch`: lowercased name, summary, description.
- **Incremental search** while typing (150 ms debounce) within the current sidebar filter.
- Modes: *Name* (default) · *Name + summary* · *Description* · *Provides* (libdnf5 `filter_provides`, part of a name and globs through an index, see Speed below) ·
  *File* (`filter_file`, e.g. `/usr/bin/foo` or `*/libfoo.so*`).
- Syntax: several words = AND; `^name` / `name$` anchors; `*` / `?` globs.
- **Ranking**: exact name → name prefix → name substring → summary → description; within a tier installed
  first, then shorter names. The first row is "the package you meant".
- Clicking a column header sorts the results instead (Synaptic behaviour); a new query ranks again.

**Speed** (2026-11-15, after the window felt slow on a ThinkPad X220 and froze on Provides searches). libdnf5's
calls hold Python's GIL until they return, so one running on the dnf thread stops the window just the same: a
background thread alone fixes nothing, only shorter libdnf5 calls do. A script measured load, typing, package
details and Provides searches, with how long the window stops each time ("frozen"); it was removed on 2026-11-21,
its work done (in git history: `scripts/perf_search.py`).
- *Package details*: "required by" asked libdnf5 for every capability of the package; kernel-core has 16k kernel
  symbols, 6.7 s with the window frozen whenever the cursor landed on it (typing `kernel-` did). Now only the
  capabilities some installed package requires are asked about (`Catalog._required_names`, rich dependencies taken
  apart): 0.03 s, the same answer for every one of 3093 installed packages.
- *Provides by part of a name or a glob*: libdnf5 scans every capability in the pool, 0.7-1 s frozen per query
  (and each typed pause queued another). Now an index of capability names -> catalog rows
  (`kram/backends/dnf/provides_index.py`), built on the first such search: 1.6 s and ~160 MB here, in short calls that leave
  the window running; then 20-40 ms per search. It covers the versions the catalog shows (installed and candidate):
  an older build that provided something the current one dropped no longer counts. Exact names, and anything with
  a version ("python(abi) = 3.14"), still go to libdnf5, which is fast for them. A search typed over before the dnf
  thread got to it is skipped.
- *Typing*: when the text only grows, the next search looks at the rows the last one found (`NarrowingSearch`).
  The rows the sidebar filter lets in are kept between keystrokes (36 ms of a 45 ms keystroke went into working
  them out again), except for "Marked", which follows the marks.
- *The list itself* (2026-11-16, after measuring on the X220: first characters 330-560 ms, clearing a search
  319 ms): QTreeView rebuilt an item for every row on each model reset, 240 ms for 68k rows here; QTableView keeps
  nothing per row, 40 ms whatever the count. `kram/qt/package_view.py` sets it up to look like the tree view (same
  row height, left-aligned movable columns, no grid) and takes its saved column layout. Here: worst keystroke
  240-410 ms -> 50-95 ms, clearing 200-245 ms -> 25-40 ms.
- Not done: the catalog load stops the window for ~1 s here (2.6 s on the X220). It is one libdnf5 call,
  `load_repos`, 0.9 s of it reading the installed packages from rpmdb, which libdnf5 caches only where root may
  write. Only libdnf5 in a process of its own would avoid that.

## 7. COPR and repositories (M4)

**Repositories** dialog (Settings → Repositories): every repo from `/etc/yum.repos.d` — enabled checkbox,
id, name, package count, file, priority, enable/disable buttons. debuginfo/source collapsed by default.

**COPR** dialog:
- Enabled projects (from `copr:` repos): owner/project, enabled, package count, how many are installed.
- **Add**: `owner/project` field + "Search" (Copr API `/api_3/project/search`) with results (name,
  description, whether a chroot exists for the running Fedora).
- **Enable / Disable / Remove** → the helper runs `dnf5 copr enable|disable|remove`.
- Before removing: "N packages are installed from this COPR — they will become orphaned; show them?".
- When adding: a one-line note that COPR projects are not reviewed by Fedora.

## 8. Privileged helper and security

- Installed as `/usr/libexec/kram-helper`, started with `pkexec`, polkit action
  `io.github.elmodos.Kram.helper` with `auth_admin_keep`. During development the generic
  `org.freedesktop.policykit.exec` action is used.
- Protocol: JSON lines (documented at the top of `kram_helper.py`). Requests: `ping`, `refresh`,
  `transaction{install,remove,upgrade,reinstall,downgrade,mark_user,mark_dep,upgrade_all,download_only}`,
  `answer`, `quit`. Events: `log`, `resolved`, `download`, `rpm`, `question` (OpenPGP key import: the GUI
  shows the fingerprint and asks), `done{ok,error}`.
- Validation: known ops only, package specs matched by a regex (no `/`), no file paths from the GUI
  (local .rpm files: a separate `local_install` request, §10).
- The helper does not translate: pkexec strips the locale. `log` events carry an English text plus a key
  and parameters, and the GUI shows the translated message.

## 9. Translations

- Source strings are English, marked with `_()`, `ngettext()` (plurals), `pgettext()` (same English word,
  different meaning) and `N_()` (mark only) from `kram.i18n`.
- `po/kram.pot` is the template, `po/<lang>.po` the translations. `scripts/i18n.sh update` re-extracts
  and merges; `scripts/i18n.sh new <lang>` starts a new language; `scripts/i18n.sh check` validates.
- When running from a checkout, `kram.i18n` compiles `po/*.po` into `kram/locale/` (gitignored) on start.
- Every update source has its own domain `kram-source-<id>` (its messages and its manifest's texts), with the
  catalogs in `kram/sources/<id>/po/` in Kram's languages; `scripts/i18n.sh` handles them with Kram's, the spec
  installs them in the source's subpackage (docs/UPDATE_SOURCES.md D17).
- Tests fail if the template is stale, a catalog is incomplete or has fuzzy entries, or a translation uses
  `{placeholders}` that the source does not have.
- The language follows the environment (`LANGUAGE`, `LC_ALL`, `LC_MESSAGES`, `LANG`).

## 10. Milestones

**M0 — spike.** Confirm: libdnf5 on a worker thread + a PySide6 model with 70k rows (smooth scrolling),
`Goal.resolve()` without root, the helper running a transaction through pkexec with streamed progress.

M0 results (2026-11-03):
- ✅ Catalog: 70,561 rows (`name.arch`), 1.7–2.2 s without root on a warm cache. Statuses come from
  libdnf5's `filter_upgradable/extras/unneeded/userinstalled`, no hand-written EVR comparison.
- ✅ Qt: a custom `QAbstractTableModel` over 70k rows, ~17 ms per page scrolled (offscreen); name
  substring filter ~5 ms.
- ✅ libdnf5 on one thread (`ThreadPoolExecutor(max_workers=1)`), results delivered via a Qt signal.
- ✅ `Goal.resolve()` without root (fish → + ncurses-term).
- ✅ Helper: JSON-lines protocol, spec validation, streamed download events.
- ⚠️ SWIG trap: the Python callback object must be kept referenced, otherwise it is garbage collected and
  libdnf5 aborts with `std::terminate`. An exception escaping a callback also kills the process → every
  callback is wrapped in `_guarded`. `add_new_download` must return an `int`.
- ✅ Real run through `pkexec` (uid 0) + `Transaction.test()`: resolve → download → rpm test OK.
  In test mode the rpm callbacks (`install_*`, `script_*`) are not called; in a real transaction
  (container, M3) they are.

**M1 — read-only browser.** Main window, all table columns, statuses and origins, Status/Origin sidebar,
Description/General/Dependencies/Versions tabs, status bar.

M1 (2026-11-03): ✅ menus/toolbar/sidebar (Status; Origin broken down per COPR project and third-party
repo), sorting by any column, detail tabs incl. "required by" and clickable dependencies (jump to the
providing package, Alt+← back), all installed/available versions, changelog, metadata age, window /
columns / filter saved in `~/.config/kram/kram.conf`. Uninstalled `-debuginfo`/`-debugsource` hidden.

**M2 — search.** Index, modes, ranking, search history in the sidebar, benchmark.

M2 (2026-11-03): ✅ ranked search (exact → prefix → substring → summary → description; then installed,
shorter, alphabetical), AND terms, `^`/`$`/`*`/`?`, modes Name / Name + summary / Description
(descriptions load with the catalog, +0.1 s) / Provides / File (libdnf5 on the worker thread, stale
results dropped). Header click sorts results, a new query ranks again, an empty one restores the user's
column sort. Search history in the sidebar (Enter or 1.5 s idle, up to 30, persisted). Version columns
use RPM ordering. Timing: 20–45 ms typical query, ~130 ms for one letter (69k results; 150 ms debounce).
The Provides `*word*` fallback needs ≥ 3 characters (a libdnf5 query cannot be cancelled).

**M3 — transactions.** MarkSet, action menu, Mark All Upgrades, preview with dependencies, helper,
progress, reload afterwards, metadata refresh, install reason, OpenPGP keys.

M3 (2026-11-03): ✅ marks (install / upgrade / reinstall / downgrade to a version / remove / install
reason), status-box action menu, double click, Mark All Upgrades, "Marked" filter, status bar counts.
Apply → unprivileged resolve with the helper's own `build_goal` → changes dialog (groups, dependencies,
sizes, essential-package warning, equivalent command, download only) → helper through pkexec (lives for
the session, one password) → download / rpm / scriptlet progress, log, key import confirmation.
"Reload" refreshes metadata through the helper; "Reload from cache" needs no root.
Verified with real root transactions in a Fedora 44 container: `scripts/container_check.sh` (install with
key import, reason change, reinstall, removal with unneeded dependencies, unsatisfiable request,
download only, refresh).

**i18n (2026-11-03)**: ✅ all strings English + gettext, Ukrainian catalog complete (§9).

**M4 — repositories and COPR.** The dialogs from §7.

M4 (2026-11-03): ✅ Settings → Repositories: every configured repo with an enabled checkbox, package
count, priority, origin and file; debuginfo/source hidden by default; changes are persisted by the helper
with `dnf5 config-manager setopt <id>.enabled=…` (written to `/etc/dnf/repos.override.d/`, the `.repo`
files are untouched) and new repos' metadata is loaded right away. Settings → COPR: enabled projects with
package and installed counts; enable / disable / remove (warns how many installed packages will be
orphaned and can show them) and "show packages"; search through the Copr API ranked by name, marking
whether each project builds for the running Fedora/arch; an exact `owner/project` can be enabled without
searching. The Copr search API is slow (10–20 s per query, whatever the limit), hence a 60 s timeout.
Helper arguments are validated so nothing starting with `-` reaches `dnf5` as an option. Verified in the
container (`scripts/container_check.sh`): repo disable/enable, unknown repo rejected, COPR enable /
setopt on a COPR id / disable / remove, non-existent COPR project fails cleanly.

**M5 — polish and packaging.** comps groups in the sidebar, save/load marks to a file, RPM spec, .desktop,
metainfo, polkit policy, our own COPR, README with screenshots.

M5 (2026-11-03): ✅ Groups view: user-visible comps groups (translated names when the metadata has the
language; installed groups get the installed box; description as a tooltip). File → Save Markings / Read
Markings: plain text, `<action> <name>.<arch> [<version>]` per line; reading adds to the current marks and
reports lines that are invalid or no longer apply. Packaging: `packaging/kram.spec` (pyproject macros;
`%check` runs desktop-file-validate, appstream-util and the test suite), `data/` (desktop file, metainfo,
polkit policy with its own action for `/usr/libexec/kram-helper`, icon), `.copr/Makefile` for COPR's
*make srpm* method. An installed Kram starts `pkexec /usr/libexec/kram-helper` (Kram's own polkit message);
a source checkout still runs its own helper through `pkexec python3`. `scripts/rpm_check.sh` builds the
SRPM and RPM the way COPR does in a container, installs it and checks the layout and the helper.
COPR project: https://copr.fedorainfracloud.org/coprs/elmodos/Kram/ (2026-11-04), installed and upgraded
through Kram itself. README screenshots (`docs/screenshots/`) are real Plasma screenshots.

**Custom filters (2026-11-04)**: ✅ Settings → Custom Filters (or right-click the sidebar): named filters of
conditions on name, name or summary, description, provided capability, status, origin, repository, group, install reason,
architecture and installed size, matching all or any; a live count while editing; "New Filter from Current
View" turns the sidebar selection plus the search into conditions. Stored as JSON in kram.conf
(`filters/custom`), compiled to in-memory predicates (`kram/core/custom_filters.py`).
A Provides condition (exact, "is not", or a glob; added 2026-11-09) needs libdnf5, which lives on its own thread, while
filters run on the GUI thread: the catalog load answers the saved filters' capabilities into `CatalogSnapshot.provides`,
and the editor asks for new ones in the background ("Counting…"). `application()` is what rpm-build gives a package with
a `.desktop` file in `/usr/share/applications`: it means "has a menu entry", so it leaves out terminal programs.

**After the MVP**: offline system upgrades (`dnf5 offline`), dnf-automatic settings, in-app language override.

**Version lock** (designed and built 2026-11-19). `dnf5 versionlock`, as Synaptic's "Lock Version".
- **What libdnf5 does by itself**: the lock lives in `/etc/dnf/versionlock.toml`, and while loading libdnf5 leaves the
  versions it excludes out of every query. A locked package therefore has no upgrade, its candidate is the locked
  version, Mark All Upgrades and the tray checker (which watches the file) skip it with no code of ours. What the lock
  holds back is only visible through `PackageSack.get_versionlock_excludes()` (`kram/backends/dnf/versionlock.py`); a
  `PackageQuery` built from that set applies the excludes again and comes out empty, so it is filtered by hand.
  `get_versionlock_config()` must stay referenced while its entries are read, or their strings are garbage.
- **Row**: `PkgRow.locks` (the entries for the name, globs such as `kernel*` included), `held_evr` (the newest
  excluded version newer than the installed one and the candidate) and `held_advisories` (counted like an upgrade's,
  `updates.advisories_up_to`). Held advisories are kept apart from `advisories`: Security updates and the ways to mark
  upgrades must not count an upgrade that cannot be installed.
- **Look**: a padlock in place of the status glyph (white on the green installed box; grey on the empty box for a lock
  left without its package), the held version in grey italics in the Latest version column with a ring instead of the
  advisory dot, greyed update type; the tooltips, the General tab (the entries and dnf's comment), the Versions tab
  ("excluded by the version lock", left out of Downgrade to Version) and the Advisories tab (what stays out). Status →
  Locked versions (shown even while empty, so that the feature can be found) and a "Version locked" status in custom filters. A mark still shows over it.
- **Changing it**: Package → Lock Version / Unlock Version, at once through the helper (`{"op": "versionlock",
  "action": "add"|"delete", "names": [...]}` → `dnf5 versionlock add|delete`), then a reload; not marked for Apply,
  since nothing is installed. Names never start with "-". `add` on a package that is not installed locks it to every
  version the repositories have, which locks nothing, so the helper refuses names `rpm -q` does not know. Locking
  unmarks the upgrade and downgrade marks of those packages and says so. Unlock deletes every entry of the name.
- **Apply**: a resolve problem caused by the lock (libdnf5's `GoalProblem_EXCLUDED_VERSIONLOCK`, or the solver naming
  "versionlock") adds a hint and a "Show Locked Packages" button to the error.
- Checked in a container (`scripts/container_check.sh`): a package installed from `fedora` while `updates` has a
  newer one, locked, the catalog's row and versions, the resolve problem, unlocked again; a name that is not
  installed is refused.
- Not done: `dnf5 versionlock exclude` (keep away one bad version) from Kram; such entries made in a terminal show
  as locks with their conditions.

**Transaction history** (designed and built 2026-11-19; decided against on 2026-11-04, taken up again for parity
with dnf-ui, whose 0.8.4 only browses the history). File → Transaction History… (Ctrl+H), a window of its own, not
modal; Package → Show in History opens it filtered by the package's name.
- **Reading**: libdnf5's `TransactionHistory` on the worker thread, no root (`transaction_history.sqlite` is world
  readable); `kram/backends/dnf/history.py`. The transactions alone take ~5 ms; their packages ~5 ms per transaction (1.1 s for
  216 on the development machine), so they load in chunks of 25 jobs after the list shows, the current one first, and
  other worker jobs (search) get their turn in between. The comps groups of a transaction are left out: the Python
  binding returns an unwrapped vector for them.
- **Look**: transactions (id, date, change counts, user, command line; "kram" shows as Kram, failed ones with an error
  icon) above their packages (action icon as the marks', name.arch, "old → new" version, repository, reason). An
  upgrade is two items in dnf's record (UPGRADE + REPLACED): shown as one row; a REPLACED of another name is shown
  as obsoleted. A filter by package name hides the transactions without it and shows it in bold.
- **Undo is marks, not `dnf5 history undo`**: *Mark Changes to Undo* turns the transaction into ordinary marks (added
  to the current ones), shows the Marked list, and Apply does the rest; no new helper operation, the user sees and can
  change every step. `plan_undo`: an install → remove; an upgrade → downgrade to the old version, if a repository still
  has it; a downgrade → upgrade, only when the old version is the newest one; a removal → install that version, or the
  newest with a note; a reason change → the opposite mark. A package changed again since is left alone (undoing it
  would undo the later change too), and so is an installonly package with several versions installed (a removal mark
  takes name.arch). What cannot be undone is listed with the reason. The main limit: Fedora keeps only the newest
  update, so undoing upgrades mostly fails; installs and removals undo almost always.
- **Transactions with comps changes are reverted** (2026-11-19, after a VM test: undoing an environment install by
  marks removed its 1042 packages but left the environment and its groups recorded as installed; removing the
  environment then also took `bolt`, installed with the image). libdnf5's Python bindings return a transaction's comps
  items as an unusable SWIG pointer, so `read_comps` reads them from the history database (read-only). Such a
  transaction is undone with `Goal.add_revert_transactions` (helper request `revert`, alone; `dnf5 history undo`):
  packages and records together, after the review, without marks.
- Not done: `dnf5 history rollback` (everything after a transaction) and redo; undoing several transactions at once.

**Sleep during a long download** (idea, 2026-11-10, not built: the user decided it is not needed yet). The rpm
transaction is already covered: `rpm-plugin-systemd-inhibit` (a Recommends of python3-dnf, installed on a default
Fedora) takes a logind lock `idle:sleep:shutdown`, mode `block`, while `tr.run()` works; Plasma's battery widget shows
it as "RPM blocks sleep and screen locking". Not covered: `tr.download()` before it, up to several GB on a system
upgrade, and any system without the plugin. If it turns out to matter:
- The GUI takes `org.freedesktop.login1.Manager.Inhibit("idle:sleep", "Kram", <reason>, "block")` through QtDBus
  (PySide6 returns the file descriptor as `QDBusUnixFileDescriptor`) and holds it for the whole change operation, from
  the request to the helper until its `done`. It overlaps with rpm's lock, which does no harm.
- No `shutdown` lock (rpm's plugin has it during the transaction, and a download restarts cleanly), no checkbox, and
  only for the operations that change the system: apply, local install, COPR and repository changes, not a refresh or
  a cache clean.
- An ordinary active session may take these locks without a password (polkit `org.freedesktop.login1.inhibit-block-sleep`
  is `yes` for it), and logind drops the lock when Kram dies.
- Cannot be tested in the container (no logind): test the calls with a fake bus and check `systemd-inhibit --list`
  by hand during a real apply.

**Changelog in the app** (requested 2026-11-07, not designed yet): show what changed in each version somewhere
in Kram. Source: commits that change something a user can notice end with `Changelog: <Area>: <change>` git
trailers (from c4ed714 on), read with `git log vA..vB --format='%(trailers:key=Changelog,valueonly)'`; the
release step will collect them into a file shipped with the package (and the metainfo `<release>` notes).

**Cache** (after the MVP, planned 2026-11-07, designed 2026-11-09): Settings → "Package Cache…", a small dialog
with one row per cache in a framed list, cells separated by lines as in Discover: icon, name, one-line description,
size, file count where it means something, and its own button. Not on the toolbar. It opens wide enough for one
line per description and can shrink: the text wraps, and the list scrolls when the window is too low.
- **Sizes need no password**: every cache is readable by a normal user (except PackageKit's `tmpdir.*`
  directories, which are left out of the count). They are counted on a background thread and again after each
  clean. A row whose directory does not exist is hidden; an empty cache disables its button.
- **DNF: downloaded packages** (`/var/cache/libdnf5/*/packages`): `dnf5 clean packages` through the helper. With
  `keepcache=False` (the default) packages go away after a successful transaction; what is here comes from
  interrupted transactions and "download only".
- **DNF: repository metadata** (the rest of `/var/cache/libdnf5`): one action, "Download Again…", with a
  confirmation (traffic, needs the internet): `dnf5 clean metadata dbcache`, then the normal refresh, then a
  catalog reload. It cannot be a plain clean: the catalog reads only this cache (`cacheonly="all"`), so without
  metadata every available package disappears. Marks survive the reload; if the download fails (no network),
  marks on packages that are no longer available are dropped and the usual "N repositories have no metadata"
  warning shows. For a damaged cache and leftovers of removed repositories; normal updating stays in "Reload".
- **DNF cache of your user** (`~/.cache/libdnf5`): `dnf5 clean all` without the helper. Only `dnf` run as the user
  writes here; Kram itself reads the system cache.
- **Discover / GNOME Software** (`/var/cache/PackageKit`): rpms they download for offline updates and do not clean
  up (3.5 GB, 467 rpms on the author's laptop, 2026-11-07). Removes only `*/metadata/*/packages/*.rpm` (3.3 of those
  3.5 GB): the metadata stays intact for a running daemon and Discover. Regular files only, no symlinks followed.
  Disabled with an explanation while an offline update or upgrade is prepared (`/system-update`,
  `/var/lib/PackageKit/prepared-update`, `/var/lib/PackageKit/prepared-upgrade`) or PackageKit runs a transaction.
- **Helper**: `{"op": "clean_cache", "target": "dnf_packages"|"dnf_metadata"|"packagekit"}`. No paths from the GUI.
  It checks `lock_holder()` first (stage "locked") and repeats the PackageKit checks itself.
- **Buttons per row, not checkboxes and one Clean**: the actions differ (root or not, one downloads again).
  Only the metadata action asks for confirmation: the rest is harmless and `pkexec` already asks for the password.
- **As built (2026-11-09)**: an active PackageKit transaction is found with `GetTransactionList` over D-Bus, asked
  only if the name already has an owner, so the check does not start the daemon (with a real daemon in a container:
  `ao 0` when idle, refused during `pkcon refresh force`). `dnf5 clean packages` and `clean metadata dbcache` also
  empty the directories of repositories that no longer exist. `scripts/container_check.sh` covers the helper's three
  targets and cleaning a user's cache. Each row also shows where its files are: a link that opens the folder in the
  file manager (`*/packages` for the packages, spread over a folder per repository, opens the cache's top folder;
  PackageKit's path names its release folder when there is only one).
- **Rules for dialogs that came out of this** (`tests/test_main_window.py`): an action that needs the catalog is
  disabled until it has loaded, not silently ignored; a progress dialog is a child of the dialog that started it, so
  the window manager keeps it on top; the line above the bars stops saying "Waiting for authentication" as soon as
  the helper reports work.

No per-version pruning ("remove already upgraded packages"): with `keepcache=False` dnf keeps none, and for
PackageKit cleaning all its rpms is simpler.

**New Fedora release** (designed 2026-11-09): Kram tells that a new major release exists and audits what moving to it
would do. It never offers the upgrade itself: that is too much responsibility.
- **Setting**: Settings → "Watch Fedora Releases", a checkbox, on by default. Its tooltip says Kram asks Bodhi.
- **Source of truth**: Bodhi, `https://bodhi.fedoraproject.org/releases/?rows_per_page=100&exclude_archived=true` (under
  a second, 12 kB). Keep `id_prefix == "FEDORA"`, `state == "current"` and a numeric `version`: 43, 44 and 45 on
  2026-11-09, while F46 is `pending`. `eol` gives the end of support. `fedoraproject.org/releases.json` mixes in "45 Beta".
- **When**: only on Reload, not on "Reload from cache" and not at start. From the GUI process with
  `QNetworkAccessManager`, as the Copr search does; no helper. A failed request is silent and the last result stays.
- **Which systems**: `/etc/os-release` with `ID=fedora` and a numeric `VERSION_ID`; nothing on Rawhide, ELN or derivatives.
- **Target**: the newest current release above the running one, at most +2, the longest jump Fedora supports.
- **Toolbar button**: after COPR, hidden unless there is a target, text "Fedora 45", tooltip "Fedora 45 is available, you
  have 44". Icon `fedora-logo-icon` (fedora-logos), falling back to `system-upgrade`. The result is kept between runs in
  the settings and goes away when the system reaches that release or the setting is turned off.
- **Dialog**: the end of support of the running release, then the audit. Kram has no upgrade action of its own and no
  command to copy: links to the official upgrade guide and release notes, and a button beside them, at the bottom left, that hands over to the program
  that can upgrade, opened on its updates page: "Open Discover" (`plasma-discover --mode Update`) or "Open GNOME Software"
  (`gnome-software --mode=updates`). If both are installed, the one matching `XDG_CURRENT_DESKTOP`; if neither, no button.
- **Audit, COPR part**: runs when the dialog opens. For each enabled COPR project, whether it has a `fedora-45-<arch>`
  chroot, with its installed package count (`/api_3/project`, 4 projects in 4.3 s).
- **Audit, simulation**: starts with a "Check" button, because it downloads metadata (82 MB and 68 s on the author's
  laptop; resolving takes 2 s). A separate libdnf5 Base on the dnf thread with `releasever` set to the target and its
  own cache directory, unprivileged, `Goal.add_rpm_distro_sync()`, resolved and never run: first without
  `allow_erasing`, whose problems are the blockers, then with it for what the upgrade would do. It shows blockers, what
  is removed (without the rotation of old kernels; each with what it requires that the target does not provide),
  packages the target has no package of that name for, told apart by
  what really happens (replaced by another package through Obsoletes, as libgit2 by libgit2_1.9, or staying as they are
  with no updates; a mere change of arch is an upgrade), downgrades,
  enabled repositories without packages for the target, and the download size against free disk space.
  The result stays in memory for the session; the metadata is deleted when the dialog closes.
- **Prototype on the author's laptop** (Fedora 44 → 45): all 16 repositories and 4 COPR projects have builds, yet the
  upgrade does not resolve without erasing: `VirtualBox-7.2` needs `libvpx.so.9`. With erasing: 2993 upgrades, 50 installs,
  20 downgrades, 5366 MB, and 18 installed packages have nothing in 45. So the COPR check alone would have said "fine".
- **As built (2026-11-09)**: `kram/core/distro.py` (Bodhi, the target, the upgrade program), `kram/backends/dnf/upgrade_audit.py`
  (the simulation; it deletes its metadata as soon as it has the answer, not when the dialog closes, so closing the dialog
  during a check leaves nothing behind), `kram/qt/upgrade_dialog.py` (kept for the session, so a finished check stays).
  A check holds the dnf thread for as long as its download takes, so the dialog cannot be closed meanwhile (it is modal:
  the rest of Kram waits with it, and nothing looks broken for no visible reason). Cancel stops the transfers through
  libdnf5's download callbacks and deletes the metadata, in 3 s against a server that accepts and then says nothing; the
  last seconds, reading and resolving, cannot be interrupted. A log under the results follows it, as in the progress
  dialog: each repository started and finished, mirror failures and the steps of the resolve. After 5 s of silence it says
  what is still downloading, and the bar shows the known bytes.

**Local .rpm installer** (designed 2026-11-07, target 0.2.0; was postponed for security reasons on 2026-11-05).
A gdebi-style dialog for one package file.
- **Opening it**: File → "Open Package File…" and dropping an `.rpm` on the main window (window-modal over it);
  `kram /path/file.rpm` shows only the dialog, no main window. The existing .desktop file gets `Exec=kram %f`
  and `MimeType=application/x-rpm;`, so file managers offer "Open with Kram" and the menu keeps one entry.
  The dialog is a self-contained component (catalog, dnf thread, helper client), the parent window is optional.
  It shows a busy state while the catalog loads.
- **One file only.** A vendor who ships an app as several rpms should publish a repository.
- **Marks in the main window are left alone**: the transaction holds only this package and what it pulls in; a
  line says "N marks in the main window are not part of this and stay". While any modal dialog is open or a
  transaction runs, the main window ignores dropped files and disables the menu action (an explicit check, not
  only Qt modality). A second Kram process started from a file manager meets the rpm lock and gets a plain
  "another package operation is running" error.
- **Header**: name, full version and arch, summary, a coloured state line, signature (signed by the Fedora key /
  a repo's key, unknown key, unsigned; the last two are a warning, since dnf5 does not check local packages by
  default), hints: "also available from repository X (version Y)", "gets no updates unless it adds a repo".
- **States and the main button**: not installed → Install ("N more packages, download X MB, takes Y MB");
  older installed → Upgrade (1.2 → 1.3); newer installed → Downgrade (with a warning); the same version →
  Reinstall (the main window can only reinstall a version a repo still has) plus the `rpm -V` result ("3 files
  missing or changed"; unreadable files listed apart as "could not check"; the buttons are disabled and the
  status bar says what runs while it checks); not installable → only Close, with the solver's reason or the
  wrong arch. No "Remove" here: removing installed packages belongs to the main window.
- **Tabs**: Description, Details (license, URL, vendor, packager, build date, sizes), Dependencies (requires,
  plus what the resolved transaction actually brings), Files, Changelog, **Scripts** (`%pre`/`%post`/triggers:
  code that runs as root; the header says so when there are any). Read from the file's header with python3-rpm.
- **No separate confirmation**: the dialog already lists the changes; the button goes to pkexec and the normal
  progress dialog.
- **Helper**: a new request `{"op": "local_install", "path": ..., "sha256": ..., "exclude_weak": [...], "action":
  "install"|"reinstall"|"downgrade"}`. The helper opens the file with the caller's rights (`setgroups`,
  `setegid`, `seteuid` to `PKEXEC_UID`; `O_NOFOLLOW`; a regular file ending in `.rpm`; a size limit), clones it
  into its own 0700 directory (reflink via `FICLONE`, instant on btrfs and XFS, a plain copy otherwise, after
  checking free space), hashes the copy while copying and refuses if it differs from what the dialog showed,
  then resolves with `add_cmdline_packages` on the copy and removes it afterwards. So root never reads a file
  the user cannot (checked in a container: another user's file, a symlink, a FIFO and a root-group file are all
  refused), and exactly the reviewed file is installed. Signature state comes from `rpmkeys -Kv` (an OpenPGP
  line with OK / NOKEY, or none for an unsigned package).

**Choosing recommended packages** (done 2026-11-07): one shared widget for the installer and the normal apply
dialog. A checkbox per *recommendation* (a `Recommends:` of a package in the transaction), not per package: a
recommendation can be a choice like `(libvirt-daemon-kvm or libvirt-daemon-qemu)`. Unchecking one puts every
package that provides it into libdnf5's `exclude_from_weak` (`dnf5 --setopt=exclude_from_weak=a,b`): those are not
installed as weak dependencies, but still as hard ones ("still installed: something else requires it"), and the
solver does not swap in the other alternative. User excludes were tried first and did exactly that swap
(virt-manager: 1.1 GB → 2.4 GB with every qemu arch). The rest still installs with the "weak dependency" reason,
so autoremove stays correct. The marked packages' own recommendations come first; those of dependencies go in a
collapsed group, packages pulled in by their own `Supplements:` get a row each. Every toggle resolves again on
the dnf thread (~0.4 s); the first preview also resolves once without each direct recommendation (up to 10) to show
what it adds with everything it pulls in. The catalog's long-lived base restores `exclude_from_weak` after each
resolve. Requests carry `"exclude_weak": [names]` (validated like other specs); the equivalent command shows the
`--setopt`. Initial state: what the solver picked with `install_weak_deps`.

**Order**: recommended-packages widget in the apply dialog (done) → helper `local_install` with container tests
(done) → installer dialog inside the main window (done, translated along the way: the tests require complete
catalogs) → the dialog-only mode and .desktop (done 2026-11-08: `kram file.rpm` loads the catalog in the dialog;
the helper refuses with stage "locked" while another process holds rpm's transaction lock, found with F_GETLK,
because rpm itself then reports "Signature verification failed"); the cache dialog later. README and metainfo with the release.

As built (2026-11-08), beyond the design above: the Dependencies tab marks each requirement as installed (by which
package), provided by the file itself, coming with this transaction, not installed, or unavailable; a kernel-like
(installonly) file is "installed next to" the old version, not an upgrade; a newer version in a repository is a
warning ("the next system update will install it over this one"); the progress log calls rpm's erase of a
replaced copy "cleaning up the old copy" and counts packages, not rpm steps. Checked in a container with built test
packages: install, upgrade, downgrade, reinstall, installonly, unsatisfiable, foreign arch, newer in a repo
(`scripts/check_local_versions.py`).

**Tray update checker** (designed and built 2026-11-12…14 from user feedback, released in 0.5.0). A separate small
program in the main kram package (no subpackage), off by default, enabled from a new tab in Kram's Settings: for
people who don't use Discover and its notifier, and light enough for weak computers. Kram itself does not stay in
memory for this.
- **No network.** It only reads `/var/cache/libdnf5` (cacheonly, like the catalog), which `dnf-makecache.timer`
  (shipped and enabled by dnf5, runs as root every 3 h on AC power, re-downloads after `metadata_expire` = 48 h)
  or Kram's Reload keeps fresh. Metered connections are therefore not its concern.
- **Recount on change, not on a schedule**: when a repository's `repomd.xml` or rpm's database changes. After an
  update (from Kram, the terminal or Discover) the count drops to zero and the icon hides; Kram needs no IPC for it.
- **The icon is shown exactly when upgrades exist**, nothing else (no snoozing). Kram's box with an
  upward arrow instead of the checkbox, red when a security update is among them, amber for bug fixes only, green
  otherwise (`data/icons/io.github.elmodos.Kram-update-{high,medium,low}.svg`, installed into hicolor); the count
  in the tooltip. Breeze's `update-high` & co. were the first idea, but only Breeze and Papirus have them: on
  Xfce with Adwaita the item was empty (2026-11-14), and the desktop says nothing about the icon theme. Menu: Open Kram, Settings… (Kram's tab). No "Check now" (removed
  2026-11-14): a check only re-reads the cache, which looks like asking the servers; fresh metadata is Kram's Reload. Click (built 2026-11-14): a running Kram owns the bus name
  `io.github.elmodos.Kram` (kram/instance.py, the names the tray imports too) and gets `Activate("upgradable", token)`, otherwise `kram --upgradable`
  starts in its own systemd scope; a second `kram` hands its request over and exits. The panel's XDG activation
  token (`ProvideXdgActivationToken`) goes along so that Wayland focuses the window. Kram becomes
  single-instance; while a dialog is open over the main window, both come to the front and the filter stays.
- **The count comes from a module shared with Kram's "Upgradable" filter**, so both always show the same number.
- **Stale cache**: older than N days (a setting; users may refresh weekly or less often) → the tooltip says so
  instead of claiming there is nothing to update. Kram's tab also says when `dnf-makecache.timer` is disabled.
- **No tray**: Kram's tab shows a warning when the session has no StatusNotifierWatcher (GNOME without the
  AppIndicator extension, LXDE: lxpanel only has the old XEmbed tray, checked 2026-11-14). No dependency on it:
  the user's choice. Without a watcher for 60 s the tray process exits; the hourly check starts it again.
  No XEmbed fallback (decided 2026-11-14): it needs GTK or Qt in the tray process, and Fedora has no SNI bridge
  for lxpanel (no `indicator-application`, no `snixembed`; its "Indicator applets" plugin showed nothing).
- **Fedora does the refreshing, Kram only reads.** The Settings tab says so: the background refresh is Fedora's
  `dnf-makecache.timer`, not Kram's; when the timer is disabled, a button turns that system service on (systemd
  over D-Bus, password via polkit `manage-unit-files`).
- **Plasma's "Software Update" page does not control that timer.** It stores DiscoverNotifier's settings
  (`~/.config/PlasmaDiscoverUpdates`: notification interval, unattended updates; `discoverrc`: offline updates),
  and DiscoverNotifier refreshes PackageKit's own cache (`/var/cache/PackageKit`) itself. Kram does not write those
  files. With the checker and the timer, Discover is not needed for update checks.
- **Processes** (proposal): systemd user units, enabled from Kram without a password (`systemctl --user`). A timer
  (at login, then hourly) and a path unit on `/var/lib/rpm/rpmdb.sqlite` start a oneshot check: it compares the
  mtimes of `repomd.xml` files and the rpm database with the last run and exits in milliseconds when nothing
  changed; otherwise it counts with libdnf5 and exits. It starts the tray service when there are upgrades and
  stops it when there are none. Between checks only systemd (always running anyway) waits.
  Units shipped in `/usr/lib/systemd/user/`, none enabled by default: `kram-update-check.service` (oneshot,
  `CPUWeight=idle`, `Nice=19`, `IOSchedulingClass=idle` so a count never slows the user down),
  `kram-update-check.timer`, `kram-update-check.path`, and `kram-tray.service` (`PartOf=graphical-session.target`),
  which is never enabled, only started and stopped by the check. To verify on light desktops (Xfce, LXQt, …): the
  user manager must know `DISPLAY`/`WAYLAND_DISPLAY` and reach `graphical-session.target`, as Plasma does.
- **DiscoverNotifier running** (it owns `org.kde.discover.notifier` on the session bus, autostarted from
  `/etc/xdg/autostart/org.kde.discover.notifier.desktop`): Kram's tab says that both would check for updates
  (two icons, PackageKit downloading its own copy of the metadata), and that the user can simply keep Discover's
  and leave Kram's off, or turn Discover's off (a `~/.config/autostart` override with `Hidden=true`, reversible).
  Buttons: "Turn off" (writes the override; the system file belongs to the package and cannot be deleted), "Show
  in file manager", and, because the running notifier stays until the next login, "Stop it now" (SIGTERM to the
  process owning the bus name). "Turn back on" removes the override. GNOME Software's background service is
  detected the same way, by its bus name.
- **Not checked**: a new Fedora release (decided 2026-11-12).
- **Deferred past the first version**: desktop notifications. They need to remember which upgrades were already
  announced, or they would repeat after every metadata refresh. A custom icon name in the settings tab (a text
  field with a live preview), for advanced users who want their theme's icon; they know a Qt preview may differ
  from a GTK panel.
- Measured (2026-11-12, this machine, 12 upgrades): a count from the system cache with valid `.solv` files takes
  0.7 s and 228 MB peak, then the process exits; when the `.solv` files are stale the XML is parsed, 3.2 s and
  294 MB. A resident tray process: PySide6 `QSystemTrayIcon` 77 MB RSS, a bare StatusNotifierItem over Gio D-Bus
  (python3-gobject) 29 MB RSS. So: the count runs in a short-lived process, and the tray process lives only
  while upgrades exist.

**Comps groups as transactions** (2026-11-15). Stage 1: a group in the sidebar is marked for install (not
installed), upgrade or removal (installed) from its right-click menu. Group marks live in the `MarkSet` next to the
package marks (`set_group`, keyed by group id), so Apply, Unmark All, the quit question and Save Markings
(`install @kde-apps`) cover them; a reload drops marks that no longer apply. The request gets `group_install`,
`group_upgrade`, `group_remove` (ids, checked against `GROUP_ID_RE` in the helper); `build_goal` calls
`add_group_*` matching by id only, groups only (no environments, no translated names), with the configured package
types (mandatory, default, conditional), as `dnf5 group install` does. The preview lists the groups first and the
packages they bring or take with reason "group" in their own sections. "Mark Group for Upgrade" is enabled only for
groups that `dnf5 group upgrade` would change: after each load a background job resolves a group upgrade for every
installed group (~0.1 s each, 0.6 s for 7 groups here) and sets `GroupInfo.upgradable`; until then the item is
disabled with "Checking for upgrades…", and marks read from a file are kept. Measured on this machine: removing an
installed group removes its packages (reason group), their unneeded dependencies (clean) and changes install
reasons of the rest.

Stage 2 (2026-11-19): environments, in an Environments view of their own beside Groups (a different level: an
environment is a set of groups). The sidebar is a QTreeWidget: each environment folds its groups, the ones
`dnf5 group install` installs (mandatory and default) and then the optional ones in italics; groups hidden from
the Groups view ("core", "standard") show there. No "All environments" entry: it would only be all packages.
Counts go by package name (~300 entries over 70k rows). An environment's packages are those of the groups it
installs; it goes to the helper as `environment_*` with only environments searched.
Stage 3, same day: optional packages. Choosing them one by one is plain package marking, so no dialog: while a
group or environment is selected the table shows its optional packages in italics, and "…with Optional
Packages" (for an environment "…with Optional Groups") installs with `--with-optional` (`*_install_optional`:
every package type, which also brings an environment's optional groups).
Groups are no longer marked (user feedback, 2026-11-19): a group mark could not show in Status → Marked, which
lists packages. The group menu runs the change at once, after the review dialog, alone: the marked packages are
not added to it (a conflict among them would block the group for reasons the user did not ask about) and stay
marked. Markings files lose their group lines (`install @kde-apps` from 0.9/0.10 reads as an invalid line).

**Free space before a transaction** (2026-11-19, after an environment install on a small VM disk downloaded
3.7 GB and then failed in rpm's disk check). `kram_helper.space_shortfall` compares what is still to download
(packages not in the system cache) and the net install size with the free space of the cache's and /'s
filesystems, together when they are one. The review shows the shortfall and keeps Apply off, except for
"Download packages only" when the download fits; the helper checks again before downloading (`no_space`). rpm's
own check per filesystem stays the last word.
Known limits, not handled yet (2026-11-19): a separate /usr or /var is counted as /; btrfs compression makes dnf's
sizes larger than what is written (a false "not enough"); snapper snapshots taken around the transaction use space
the check does not see; the helper runs as root and may use the blocks reserved for root, while the check counts
only what users may (f_bavail). Mostly the check refuses too early rather than too late.

**Group removal safeguards** (2026-11-19). A hidden group ("core", "standard", under an environment) has no removal
of its own. The review flags removals that a removed group or environment takes although the package was installed
before it (`PreviewItem.before`: the package's rpm install time against the group's last install in the history
database), and warns when the desktop of the running session goes (kram.core.session: the owner of the session's
.desktop file, plus a table by XDG_CURRENT_DESKTOP). Undoing a transaction with groups that cannot be reverted whole
offers `--skip-unavailable`, only when that resolves: a transaction whose environment was removed since cannot be
reverted at all ("Cannot perform Remove action for Environment … because it is not installed"), checked in a
container.

**A GTK front end for GNOME** (discussed 2026-11-21; the full plan is `docs/GTK_FRONTEND.md`). Kram on GNOME looks
like the Qt app it is, and part of the GNOME audience stays away. Decided: no widget wrapper over Qt and GTK (nor
wxWidgets, which is one and GTK 3 only on Linux), but two native front ends over one toolkit-free layer. Phase 1 moves
everything that is not widgets out of the Qt code (`kram/ui`, now `kram/qt`) into `kram/app` (settings store, timers, user-interaction ports in
continuation style, actions and menus as data, a document model instead of HTML, network and processes without Qt),
with no visible change; phase 2 is a GTK 4 + libadwaita front end, after spikes. Its look, from a mockup: header bar
with a hamburger menu, a classic menu bar as a setting hidden by default, the sidebar's views as a vertical
`Adw.ToggleGroup`. Settings are declared once and picked up by both front ends. Phase 1 (ending with `kram/ui` renamed to
`kram/qt`) is merged into `main` without a release of its own and ships with the next release; the GTK front end is built on a branch until full parity and released together
with the package split: `kram-common` + `kram-qt` / `kram-gtk`, conflicting with each other, if a container test shows
that `dnf upgrade` moves an installed `kram` to `kram-qt` and keeps the tray checker on; otherwise `kram` (Qt) +
`kram-gtk`.

**Update sources: Flatpak, Plasma add-ons, firmware** (discussed 2026-11-25 and 2026-12-03; the core and the Flatpak source built 2026-12-03/04 on their own branch, S0–S12, not released yet; fwupd and Plasma add-ons later; steps in `docs/UPDATE_SOURCES.md`, contract in `docs/SOURCES_PROTOCOL.md`, user guide `docs/guide/other-updates.md`). People who
use Kram still open Discover to update Flatpak apps and Plasma add-ons; to keep them, Kram checks and applies those
updates through plugins. This narrows, not reverses, the decision of 2026-11-07 (no Flatpak or other package
systems): Kram does not become a front end for them — no search, no installing new apps — it only updates and
tidies up what is already installed. Names: an *update source* (plugin), not a *backend*.
- **Out-of-process, headless plugins.** A plugin is a program, not a Python module Kram imports: a manifest in
  `/usr/share/kram/sources/<id>.toml` (id, name, icon, executable in `/usr/libexec/kram/sources/`, protocol version,
  whether it needs the network, columns, settings, files to watch) and a program that speaks JSON lines on
  stdin/stdout. Why: the Plasma add-on source needs KNewStuff's C++ library (no CLI for updates, no Python
  bindings), so the protocol must not care about the language; the tray stays light because it only reads state
  files and never loads a plugin; a crashing plugin does not take Kram down; and plugins carry no UI code, so Qt, GTK
  and the TUI draw every source with one generic view and parity holds by construction.
- **Protocol** (versioned, Kram accepts a range such as `1..1`; a plugin outside it shows as "incompatible" in the
  settings and is not run): `check` (the list of updates), `apply <ids>` (progress events), `cancel`; optional
  `cleanup-scan` / `cleanup <ids>`, later `changelog`. A conformance test (`python3 -m kram.sources.conformance
  <exec>`) checks a plugin against the spec; the spec itself goes to `docs/SOURCES_PROTOCOL.md`.
- **Columns come from the plugin**, since every system has other fields (Flatpak: branch, system/user
  installation; KNewStuff: category, store page). Name, installed version and new version are mandatory; each
  column has a fixed value type (text, version, bytes, date, enum, bool) so every front end sorts and formats
  alike. Column titles are translated in the plugin's own gettext catalog.
- **Settings: Kram writes them, the plugin reads and obeys them.** The manifest declares each setting (type,
  default, limits): check interval, skip on a metered connection, and so on. Kram draws the form from it in its
  settings window and stores the values in `~/.config/kram/sources/<id>.toml`; the plugin reads that file on every
  run. Kram itself reads only the common ones (enabled, counted in the tray).
- **Never through Kram's root helper.** Plugins run as the user; privileges are their own tool's business
  (`flatpak-system-helper` + polkit — on Fedora the wheel group installs and removes system Flatpaks without a
  password, update still to check; KNewStuff installs into `~/.local`). The helper's audited surface does not grow.
- **Checking.** Sources that need the network are off by default, have their own interval (daily rather than
  hourly) and skip metered connections (NetworkManager's `Metered`). The dnf checker stays offline as it is.
  Measured 2026-11-25: `flatpak remote-ls --updates --cached` still took 22 s, so "cached" is not offline. A plugin
  names files to watch, so a change made elsewhere is picked up without the network (Flatpak:
  `/var/lib/flatpak/.changed`, `~/.local/share/flatpak/.changed`). Low priority as the dnf check (`Nice=19`, idle
  I/O). Each source keeps its state in `~/.local/state/kram/sources/<id>.json`.
- **Tray: one icon** (decided). Severity is the highest of all sources (dnf security → red; sources without
  severity count as low); tooltip and menu break the count down ("System: 12 (3 security) · Flatpak: 4 · Plasma:
  2"). Each source has a "count in the tray" setting.
- **Window.** Not mixed into the dnf table (its filters, dependencies and columns mean nothing there): a sidebar
  section "Other updates" with one entry per source ("Flatpak (4)"), each a plain list with the plugin's columns.
  Updates are marked like packages; one Apply, its review split into sections (System packages, Flatpak, …).
- **Applying: one after another**, dnf first, then each source in turn. Parallel is possible (no shared locks) but
  gigabytes of Flatpak runtimes would share the line with dnf for no gain, and progress, cancel and failure handling
  get muddled. A failing source does not stop the others; the end shows a summary per source. Parallel downloads
  only if someone asks. **No unattended updates**: only the check runs in the background; a tray menu entry may
  open the review, never apply.
- **Cleanup goes to the Cleanup dialog** (decided 2026-12-03), not into package work: each source's cleanup is a
  separate step there, atomic and independent of dnf's transactions; nothing is removed without a review list.
  Examples found on the development machine: Flatpak — runtimes and extensions nothing uses (`flatpak uninstall
  --unused`), data of removed apps in `~/.var/app` (17 folders; 9 are data, 487 MB and 342 MB among them, 8 are
  made by plasma-browser-integration's native messaging, S0.3; so only offer a list, never "delete all"), end-of-life
  runtimes still in use (a warning only); KNewStuff — registry entries whose files are gone (three icon themes
  removed by hand still listed in `knsregistry`), Plasma 5 widgets Plasma 6 does not load; Snap (not installed
  here) — disabled old revisions, `refresh.retain`; fwupd — next to nothing, so cleanup stays optional in the
  protocol.
- **Sources, in order**: Flatpak (CLI covers everything, no root) → fwupd (D-Bus, `fwupd-refresh.timer`, offline like
  dnf; the timer is disabled by default) → Plasma add-ons (a small C++ program on KNSCore; store.kde.org content is
  unreviewed code, warn as Discover does).
- **Monorepo for now** (decided): every source lives in this repository and ships as a subpackage
  (`kram-source-flatpak`, …) from the same spec and COPR project. Separate repositories are not planned; the
  versioned protocol and the conformance test keep that door open.
- **First step: settings** — done: the settings window below, released in 0.17.0. Next: the steps in
  `docs/UPDATE_SOURCES.md` (spikes, parity entries, protocol core, then Flatpak), against the draft contract in
  `docs/SOURCES_PROTOCOL.md`. Both written 2026-12-03; UPDATE_SOURCES.md is the source of truth for the steps and
  the open questions.

**Settings window** (designed 2026-12-03, built 2026-12-03 on its own branch; the first step of the update sources).
Decided while building: no search field in any front end (five short pages); GTK reorders the columns with drag
handles (Alt+↑ ↓ from the keyboard), Qt with Move Up / Move Down; the terminal opens the window with `,`. One window, Settings →
Preferences… (Ctrl+,), in all three front ends, replaces the preferences in the Settings menu and the Update
Notifications dialog. Changes apply at once (no OK/Cancel, only Close), as the menu's toggles do today.
- **Inventory it is built from** (2026-12-03): the registry's preferences (status click, Watch Fedora Releases;
  Qt's toolbar style, GTK's menu bar; the TUI's scheme, centre scrolling, status glyphs, confirm quit); the Update
  Notifications dialog (tray checker, stale days, `dnf-makecache.timer`, Discover / GNOME Software notifiers);
  checkboxes kept inside other views (`progress/auto_close`, `details/files-view`, the package list's columns).
- **Pages**:
  1. *General* — Packages: status click, close the progress window when done (also kept in the progress window
     itself: the same key); Fedora: Watch Fedora Releases (on Fedora only); Quitting: ask before quitting with
     changes not applied (TUI).
  2. *Appearance* — Qt: toolbar style; GTK: menu bar; TUI: colour scheme (a list with a preview instead of the
     separate Colours… dialog), status glyphs, centre scrolling. Package list: which columns are shown and their
     order (all front ends; the GUIs' header context menu stays too). Files tab: folder tree or list (also kept as
     the switch in the tab itself). Both must apply live to an open window and the install dialog: the front ends
     read `details/files-view` and the columns once today, so they follow `preferences.changed` instead. Qt keeps
     its columns inside the `table/header-v2` blob: the shown columns and their order move to a key both the
     window and the settings page can read (as `gtk/columns`), widths may stay in the blob.
  3. *Update Checks* — the Update Notifications dialog as it is. The TUI shows only the stale days there (no tray
     in a terminal, decided 2026-11-26).
  4. *Update Sources* — the list of sources, "System (dnf)" first, built in and always on; each with its state
     (enabled, off, incompatible protocol and why, not installed). A source opens a subpage: the common fields
     Kram reads itself (enabled, counted in the tray), then the form drawn from the plugin's manifest. A known
     source that is not installed (`kram-source-flatpak`, …) has "Mark for Installation", which marks its package
     in the main list.
  5. *Settings File* (decided 2026-12-03, the same in all three front ends), the last entry of the page list (set
     apart at the bottom in GTK and the TUI, simply the last item of the tree in Qt): the paths of `kram.conf` and of `sources/` with Open Folder (the TUI shows the paths only); Restore
     Defaults per page (General, Appearance, Update Checks, Update Sources: every source's own settings), then
     "Restore All Defaults…", which asks first. Window and panel sizes and the search history are kept; the tray
     icon is not turned off by a restore. Under `sudo` in the TUI it also says whose settings these are.
- **Stays in separate windows** (decided): Repositories, COPR, Mirrors, Package Cache/Cleanup, Custom Filters —
  tools that change the system or have their own edit-then-apply flow, as in Synaptic. The Settings menu becomes:
  Preferences…, then Repositories…, COPR…, Package Cache…, Custom Filters…, New Filter…. Update Notifications…
  goes away. dnf.conf's global options (fastestmirror, parallel downloads, installonly_limit, keepcache) are not
  in the window; a system-wide page would be a separate decision.
- **The same shape everywhere** (mock-ups rendered 2026-12-03): the page list on the left, the page on the right,
  Settings File last in the list. No page switcher at the top: long titles and new pages do not fit
  there.
- **Qt**: a dialog with a page tree (icons) on the left and a stacked widget on the right, KPageDialog-like; the
  sources are child entries of Update Sources in the tree (decided); Settings File is the tree's last top-level item
  (decided: no separate list just to look like GTK); only Close at the bottom.
- **GTK**: as GNOME Settings, not `Adw.PreferencesDialog` (its tabs at the top do not scale): a window with
  an `Adw.NavigationSplitView`, a `navigation-sidebar` list on the left and `Adw.PreferencesPage`s with
  `SwitchRow`/`ComboRow`/`SpinRow` on the right. Update Sources opens a second-level sidebar (decided; as GNOME
  Settings' former "Devices"): back arrow, "All Sources" (the overview), then one entry per source with its state;
  a source not installed shows a status page with Mark for Installation. On a narrow window the split view folds
  into one column by itself.
- **TUI**: the preferences leave the Settings menu altogether (decided), no quick toggles left there; Colours… and
  Columns… become parts of the Appearance page. A full-screen window: the page list on the left (the sources
  indented under Update Sources, as in Qt), the page on the right, Tab between them, a popup list for a choice.
- **Registry**: `Pref.section` becomes `page` + `group`; a `PAGES` registry (order, title, icon, toolkits); a
  `store` per preference (`kram.conf` or the source's `sources/<id>.toml`) so a manifest's settings become `Pref`s
  drawn by the same generic code. Pages with their own logic (Update Checks, the source list) are presenters in
  `kram/app`, as `Notifications` is now. Layout keys (panel sizes, pins) and state (search history, folders,
  geometry) stay out of the window.
- **Parity first**: `SETTINGS_WINDOW`, one entry per page, `SETTINGS_COLUMNS`, `SETTINGS_FILES_VIEW`,
  `SETTINGS_SOURCE_FORM`, `SETTINGS_PAGE_FILE`, `SETTINGS_RESTORE_DEFAULTS`; the `DIALOG_NOTIFICATIONS_*` entries
  move to the Update Checks page.

**Metadata refresh failures read as success** (bug, analysed 2026-12-08; fixed 2026-12-21 on feature/refresh-failures, `DIALOG_PROGRESS_REPO_WARNING`: the helper names the failed repositories from the download callbacks — `is_expired()` is not reliable without an explicit expire —, the stage is a warning; the tray checker's own refresh is unchanged). Reload with no network
(or a repository whose server is down) ends with "Done." in bold: the log has a dozen "Mirror unavailable: …" lines and
"Download failed: Usable URL not found, …", nothing in the error colour, and Details is not opened by itself.
- **Cause, helper**: `refresh()` expires the repos, calls `load_repos()` and always sends `done ok=True`. Fedora
  ships `skip_if_unavailable=True` (`/usr/share/dnf5/libdnf.conf.d/20-fedora-defaults.conf`, and every COPR
  `.repo`), so libdnf5 skips a repository it cannot download instead of raising: the helper never learns which
  repositories failed. The same holds for `load_metadata()` (after enabling a repository, adding a COPR, …) and for
  the metadata loading before a transaction.
- **Cause, presenter** (`kram/app/progress.py`, shared by all three front ends): a `download` event that ends with
  `ok=False` only appends "Download failed: {error}" — without the repository's name (`add_new_download` sent it as
  `name`, it is not kept by id) and without `reveal_log()`; `_finish()` only knows the helper's `ok`.
- **Proposed**: the helper collects the failed metadata downloads (id → name from `DownloadProgress`, or after
  `load_repos()` the repos still `is_expired()`; check in the container which one libdnf5 5.4 makes reliable, and
  whether a skipped repo keeps its old cache) and sends them in `done` (`failed_repos: [{id, name, error}]`).
  `ok` stays True (the rest refreshed, as dnf5 says "Ignoring repositories: …"), but the stage becomes a warning:
  "Done with errors." / "Could not refresh {n} repositories: fedora, updates…", Details opens, the failed line names
  its repository, and "Close after success" does not close the window. Everything offline: "No network connection:
  repository metadata was not refreshed." For a transaction the same list goes into the log before the resolve, so
  "nothing provides …" from a skipped repository is explainable.
- **Open**: a new `Stage` kind "warning" (its colour in Qt/GTK/TUI) or "done" with the error colour for the detail;
  whether the tray checker's own refresh shows it too; parity entry and translations of the new strings.
- **Tests**: a helper test with `skip_if_unavailable` and an unreachable `baseurl` in the container; presenter tests
  for `done` with `failed_repos` (stage, reveal, no auto-close).

**Scriptlets count as progress steps** (asked 2026-12-13; done 2026-12-21 on feature/scriptlet-steps, `DIALOG_PROGRESS_SCRIPTLET_STEPS`: the helper counts the packages' own scriptlets from their headers and sends them with "prepare"; the bar stays short of full until "done", since triggers of other packages cannot be counted). The Installation bar counts packages only:
it moves when a package's install or removal starts (`_set_rpm_position` in `kram/app/progress.py`), so it shows
100% while scriptlets are still to run — `%post` of the last package, `%posttrans`, file triggers — and these can
take long. A full bar reads as "finished".
- **Wanted**: post-install and other package scripts are steps of their own in the total, so the bar reaches 100%
  only when the last one has ended.
- **Open**: the number of scriptlets is not in the "resolved" event, and whether it can be known before the
  transaction runs (package headers, triggers of already installed packages) is not checked. If it cannot: a
  separate phase after the last package, or a share of the bar held back for it. Check in the test container which
  `script_start`/`script_stop` events libdnf5 sends and when.
- **Scope**: the presenter is shared by all three front ends; parity entry and tests first.

**The progress log shows each file's download** (asked 2026-12-21; step 1 on feature/live-log,
`DIALOG_PROGRESS_LIVE_ROWS`, `DIALOG_PROGRESS_LOG_WRAP`, `DIALOG_PROGRESS_DOWNLOAD_RATE`). The log is a list of rows
instead of text (`kram/app/progress_log.py`, after Synaptic): a row put again under the same key is replaced in place,
one without a key is a plain line. What runs stays at the end; a finished row settles above it.
- **What libdnf5 tells** (probed with 5.4 in the test container): every package is announced at once with its name and
  size, three are downloaded at a time; a cached package ends at once with `ALREADYEXISTS`; a repository's metadata is
  one download whose total grows with each file, so it has an amount and no percentage; no URL.
- **One bar** (decided 2026-12-21): the installation's own bar was empty while packages were downloaded, and the
  download's stood full while rpm ran. The download is now the first half, rpm the second; each source starts again.
- **Step 2, the update sources** (done 2026-12-21): an item's `progress` and `item` events already say everything, so
  Kram makes a row of them for every source (AppImage needed no change). The new `row` event (protocol 1.2) is for
  work that is no item: Flatpak sends one for each runtime, locale or extension an update brings along.

**The update type is out of sight in GTK, and long advisory tooltips** (found 2026-12-22 on issue #13; done 2026-12-22,
released in 0.21.2).
- **Column order in GTK**: the *Update type* column is shown by default, but it is last, after *Summary*, past the
  window's right edge. Qt moves it after *Latest version*, and *Download size* after *Installed size*
  (`kram/qt/package_view.py`); GTK keeps the columns in the order of their numbers (`DEFAULT_COLUMNS["gtk"]` in
  `kram/app/columns.py`, `kram/gtk/package_list.py`). The new default is not enough: GTK saves the column order on
  every close (`_save_settings` in `kram/gtk/window.py`), so existing users have the old one saved. Move the two
  once when they are still the last two; any other order stays as the user left it.
- **Long tooltips**: an advisory covering many packages has all of them in its title, and `advisory_tip`
  (`kram/app/columns.py`) puts the whole title in the tooltip, which then covers half of the screen. Cut a long title
  to a line or two; the Advisories tab has the full text.

**Reasonable, but not planned unless users ask for it** (2026-11-06): moving transactions from our helper to
dnf5daemon, or supporting both. For: no root code of our own, standard dnf polkit actions, local .rpm and
offline upgrades come almost for free. Against: dnf5daemon 5.4 has no `mark` (install reason) and cannot add
repositories (COPR), so the helper would stay anyway; `auth_admin_keep` asks again every few minutes instead of
once per session; `dnf5daemon-server` is not installed by default; the `v0` API changes between dnf5
versions; D-Bus with complex types is awkward from PySide6; harder to test in containers. Both at once only
makes sense as a migration path.

**Decided: Arch-based distributions are not supported** (2026-12-18). Kram's model does not fit Arch and its
derivatives (EndeavourOS, CachyOS, Manjaro), so there is no pacman backend and no AUR support:

| Arch principle | What Kram does | Conflict |
|---|---|---|
| Partial upgrades are unsupported (only `pacman -Syu`) | marking one package for upgrade is the core gesture | the core gesture would have to go |
| `pacman -Sy` without upgrading is unsafe | Reload refreshes metadata, then Install is the usual flow | the usual flow causes partial upgrades |
| Read Arch News before upgrading (manual interventions) | Mark All Upgrades → Apply in two clicks | skips the step Arch requires |
| The AUR is unsupported; the user reads every PKGBUILD | installing would look like any other package | one click contradicts the review |
| Repositories keep no old versions | downgrades from the repositories | only from the pacman cache or the Arch Linux Archive |

Arch would need a different product (a viewer plus full upgrades), and its derivatives already have pamac and
Octopi. The `.pacnew` handling would have fit (like Cleanup's `.rpmnew`), and a rolling distribution simply has
no release upgrade; neither changes the decision. Answer requests for Arch with these reasons. Still open: a
backend layer for apt (Debian 13, Ubuntu 26.04 and later, Linux Mint), which keeps the mark → review → apply model.

**An apt backend: Kram on Debian, Ubuntu and Linux Mint** (planned 2026-12-18; nothing designed in detail or
built). Synaptic was written for apt, so the model carries over almost one to one: marks, review, apply, Status and
Origin, Lock Version, unneeded dependencies. The way there is a backend layer that dnf goes through first.
Mockups of the window with plugins (the preferred variant: one tab per catalog, the system's packages first):
https://claude.ai/artifact/NXHBBUNYFYFydjHW8Kjf3v

*Principles.* A backend is native: a Python class in Kram's process with its own root helper, not a plugin over
the sources protocol (68k rows, resolve and file search need the library in process). Exactly one system backend
per installation, found at start (`/usr/bin/dnf5`, `/usr/bin/apt-get` with python-apt). The front ends see only the
backend interface and its capabilities: a view, menu item or dialog that the backend cannot fill is not shown.
`parity.py` entries get a capability condition, so that feature_parity does not ask apt for comps environments.

*Where it runs* (QA2, decided 2026-12-21; versions from the distributions' archives, nothing run there yet).

| Needs | Debian 12 | Ubuntu 24.04 | Debian 13 | Ubuntu 26.04 |
|---|---|---|---|---|
| Python | 3.11 | 3.12 | 3.13 | 3.14 |
| PySide6 | none | none | 6.8 | 6.10 |
| libadwaita (1.7 today) / GTK | 1.2 / 4.8 | 1.5 / 4.14 | 1.7 / 4.18 | 1.9 / 4.22 |
| Textual (4.0 today) | 0.1.13 | 0.1.13 | 2.1.2 | 2.1.2 |
| python-apt | 2.6 | 2.7 | 3.0 | 3.1 |

- **All three front ends:** Debian 13, Ubuntu 26.04 and later, and the Linux Mint built on it.
- **GTK and TUI, no Qt:** Ubuntu 24.04 and Mint 22. They have no PySide6; bundling it (75-90 MB, Qt updates on us) or
  a second set of bindings (PyQt6 on Qt 6.4) is not worth it. GTK needs fallbacks for libadwaita 1.5 and GTK 4.14:
  `Adw.ToggleGroup` in the sidebar, `Adw.Spinner` in the wait dialog, CSS `var()` and `color-mix()`.
- **Debian 12 is not supported:** libadwaita 1.2 lacks what nearly every GTK window is built on (`Adw.AlertDialog`,
  `Adw.ToolbarView`, `Adw.NavigationSplitView`). The TUI alone could be added if users ask.
- **Textual is bundled everywhere:** no target ships 4.0. It is pure Python; its other dependencies are packaged in
  all the supported releases.
- **New code stays compatible with Python 3.12**, and `requires-python` is lowered to it.

*Concepts.*

| Kram today (dnf) | apt |
|---|---|
| libdnf5 on the worker thread | python-apt (`apt.Cache`, `apt_pkg.DepCache`) on the same worker |
| row key `name.arch`, EVR | `name:arch` (multiarch: i386 shown only when installed), dpkg version order |
| install reason user / dependency / weak / group / external | manual / auto (`apt-mark`); Recommends pulled in are auto |
| Unneeded dependencies (`dnf autoremove`) | the same (`apt autoremove`) |
| Repositories: `.repo` files; COPR | deb822 `.sources` and legacy `.list`, components; PPA on Ubuntu in place of COPR |
| Groups / Environments (comps) | Sections (Synaptic's own view); tasksel tasks as Environments: open |
| update types from updateinfo (Bodhi) | security only, by origin (`*-security`, `Debian-Security`); no severity, no bugfix type |
| Lock Version (versionlock) | `apt-mark hold`; pins in `/etc/apt/preferences.d` shown read-only |
| History and undo (dnf history database) | `/var/log/apt/history.log` (+ rotated `.gz`), read-only; undo as marks |
| Cleanup `.rpmnew` / `.rpmsave` | `.dpkg-dist`, `.dpkg-old`, `.dpkg-new`, `.ucf-*` |
| Package Cache | `/var/cache/apt/archives`, `apt clean` / `autoclean` |
| local `.rpm` installer | local `.deb` (gdebi-style; `apt.debfile.DebPackage`), one file only as today |
| New Fedora release (we never upgrade) | Ubuntu's meta-release / Mint's mintupgrade / a new Debian stable: report and hand over |
| Mirrors… | Ubuntu: per-country archive; Debian: deb.debian.org is a CDN. Probably not offered: open |
| tray checker watches the rpm database | watches `/var/lib/dpkg/status`, `/var/lib/apt/lists`, `/etc/apt` |
| the dnf lock | `/var/lib/dpkg/lock-frontend`: unattended-upgrades often holds it, so the wait dialog says who |

*Steps* (each its own release; none changes what Fedora users see until the last).

1. **B0, the backend seam.** `kram/backends/base.py` (the `Backend` protocol and `Capabilities`), the dnf code
   moved to `kram/backends/dnf/`, the helper split into a common frame (JSON lines, `emit`, `ask`, cancel, free
   space) and dnf operations. The row model becomes generic: an opaque key, versions compared by the backend,
   a generic reason with the backend's label, backend fields (`arch`, advisories, held version) in extras;
   backend columns declared like a source manifest's `Column`. Packaging: `kram-common` without libdnf5, a new
   `kram-backend-dnf`. The whole test suite and feature_parity are the safety net. The largest step: the 39
   modules of `kram/app` read `PkgRow` fields directly. Built in four parts, each reviewed before the next: the
   interface and the move, the row model, the helper, the packaging.
   - *Part 1, as built (2026-12-21):* `system_backend()` gives the one `Backend`. Its methods are what the callers
     already used of the dnf modules; `new_catalog()` makes the `Catalog`, which keeps its methods. The data that goes
     through the interface stayed in `kram/core`, which imports no backend. Making the backend loads neither library,
     so the update check stays cheap when nothing changed. `Capabilities` (groups, environments, COPR, mirrors,
     advisories, upgrade simulation) is declared, and nothing asks for it yet: dnf has them all.
   - *Still dnf's or Fedora's outside the backend:* the row model (`name.arch`, EVR, `Reason`, `Origin` and the repo
     ids in `core/origin.py`), `marks.spec`, the request fields and the helper's events; `core/copr.py` and
     `core/distro.py` (Fedora's releases, Bodhi) with their dialogs; the fields of `CacheReport` and `LocalRpm`; the
     list of essential packages in `app/apply_review.py`; texts that name dnf, rpm or Fedora.
2. **B1, catalog tabs** from the mockups, with the update sources as level-0 catalogs (the Flatpak source checks
   that the interface is really generic before apt needs it).
3. **B2, apt read-only.** Snapshot from `apt.Cache`, Status / Origin / Sections, details (Description, General,
   Dependencies, Versions; Files for installed packages from dpkg's lists; Changelog from `/usr/share/doc`, the
   network one only on request), search by name and description, Provides through virtual packages.
4. **B3, apt transactions.** `kram-helper-apt` under pkexec with its own polkit action: marks on a `DepCache`,
   the problem resolver for the review, download and dpkg progress (status fd) as today's events, cancel during
   downloads only. Configuration files: dpkg's `--force-confdef --force-confold`, so the new versions land as
   `.dpkg-dist` and Cleanup offers them. debconf: open (below).
5. **B4, sources.** Repositories dialog over deb822 and `.list` files (enable, disable, components, remove);
   PPA add and remove on Ubuntu, with the signing key in `/etc/apt/keyrings`, in place of COPR.
6. **B5, the rest.** Hold, history and undo, Package Cache, Cleanup, the local `.deb` installer, release
   reporting, the tray checker, translations of the new strings.
7. **B6, packaging and tests.** A `debian/` directory, containers `debian:trixie` and `ubuntu:26.04` next to
   `kram-test:44`, helper tests in them, a channel for the packages (below).

*Open questions.*
- **QA1** debconf during a transaction: a GUI frontend (`debconf-kde`, `gnome`), our own question dialog through
  the passthrough frontend, or `noninteractive` with defaults and a note in the log. The TUI over ssh rules out a
  GUI-only answer.
- **QA2** Lowest versions: decided, see *Where it runs*.
- **QA3** Linux Mint has its own Software Sources and Update Manager: does Kram edit sources there, or hand over
  to mintsources?
- **QA4** Distribution channel: openSUSE Build Service (Debian and Ubuntu from one place), a Launchpad PPA, or an
  own apt repository; Debian proper later.
- **QA5** tasksel tasks as Environments, or no Environments view on apt.
- **QA6** The product's name line: "a Synaptic-style package manager for Fedora" in the README, metainfo and this
  plan becomes "…for Fedora, Debian and Ubuntu" only when B6 ships.
- Snap on Ubuntu is not part of this plan: if ever, it is a plugin like Flatpak.


## 11. Risks

| Risk | Mitigation |
|---|---|
| libdnf5 SWIG bindings are fragile (segfaults, leaks, objects outliving `Base`) | all of libdnf5 on one thread; the GUI only holds copies; callbacks kept referenced and guarded |
| Stale metadata cache (the GUI reads the system cache without root) | metadata age in the status bar; "Reload" refreshes through the helper |
| GUI and helper resolving differently (repos changed in between) | one shared goal builder; the helper resolves again and shows its own result in the log |
| Changelog/filelists are not downloaded by dnf5 by default | tabs say so; a setting could enable `optional_metadata_types` |
| Modularity / protected packages / dnf5 limits | resolver errors are shown verbatim, no "simplification" |
| 100k rows in Qt | a custom `QAbstractTableModel` over an index list, no `QStandardItemModel` |

## 12. Open questions

1. ~~Project name~~ — **Kram** (Ukrainian *крам*: goods, one's household stuff). Repository
   https://github.com/elmodos/kram, app ID `io.github.elmodos.Kram` (`kram/__init__.py`).
2. ~~KDE-specific integration (KNotification about updates in the tray)~~ — a separate tray update checker,
   see "Tray update checker" in section 10.
3. Should debuginfo/source packages be shown at all (default: no).
