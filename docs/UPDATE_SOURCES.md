# Update sources: implementation plan

The working plan for update sources (Flatpak first, then fwupd, then Plasma add-ons). The design summary is in
[PLAN.md](PLAN.md) §10 "Update sources", the plugin contract in [SOURCES_PROTOCOL.md](SOURCES_PROTOCOL.md). This
document is the source of truth for the steps; keep PLAN.md's summary in step with it. The AppImage source has its
own plan, [APPIMAGE_SOURCE.md](APPIMAGE_SOURCE.md).

**Status (2026-12-04):** designed; the settings window it needs is released (0.17.0); S0 spikes done (§6), S1 parity
entries in (`IN_DEVELOPMENT`), S2 protocol core in `kram/sources/` (manifest, client, SDK, fake source), S3 conformance test
(`python3 -m kram.sources.conformance`), S4 sources in the settings window, S5 sources in
the background check, S6 sources in the tray icon, S7a the Other Updates section and a source's list in the
window, S7b marking the sources' updates, S7c the section's attention indicator, S8 applying them, S9 their cleanup
(`IN_DEVELOPMENT` is empty again: every planned feature is built), S10 the Flatpak source (`kram/sources/flatpak/`),
S11 its package `kram-source-flatpak` (tried on the VM: Qt and GTK apply an update that pulls new runtimes), S12 its
catalogs in 12 languages and the user guide page; next: the release (version and push are the author's call). Work goes
on its own branch (`feature/update-sources`), squash-merged into `main` when the first source reaches parity in all
three front ends.

## 1. Decisions

| # | Decision | Date |
|---|---|---|
| D1 | Kram *updates and tidies up* what other systems installed; it does not search or install new apps there. Narrows the 2026-11-07 "no Flatpak" decision. | 2026-11-25 |
| D2 | Out-of-process, headless plugins: manifest + program over JSON lines; no UI code in a plugin. | 2026-11-25 |
| D3 | Never through Kram's root helper; plugins run as the user. | 2026-11-25 |
| D4 | One tray icon for all sources, highest severity wins, breakdown in tooltip and menu. | 2026-12-03 |
| D5 | Columns come from the plugin (fixed value types). | 2026-12-03 |
| D6 | Settings: declared in the manifest, written by Kram's settings window, read and obeyed by the plugin. | 2026-12-03 |
| D7 | Sources that need the network are off by default, have their own interval, skip metered connections. | 2026-12-03 |
| D8 | Monorepo: every source in this repository, one subpackage each (`kram-source-<id>`). | 2026-12-03 |
| D9 | Apply runs dnf first, then each source in turn; no parallel apply, no unattended updates. | 2026-11-25 |
| D10 | Cleanup lives in the Cleanup dialog, a separate atomic step per source, never inside package work. | 2026-12-03 |
| D11 | Not mixed into the dnf table: a sidebar section "Other Updates", one entry per source. | 2026-11-25 |
| D12 | Order of sources: Flatpak → fwupd → Plasma add-ons (KNewStuff, C++). | 2026-11-25 |
| D13 | The TUI shows other updates too: list, marks, apply, cleanup (Q2). | 2026-12-03 |
| D14 | Mark All Upgrades marks the sources' updates too (Q3). | 2026-12-03 |
| D15 | Parity entries before code with all front ends released: `IN_DEVELOPMENT` in `parity.py` lets them be `PLANNED`, and no release is made while it is not empty. | 2026-12-03 |
| D16 | The sidebar section is "Other Updates", after Custom Filters, a puzzle-piece icon: `plugins-symbolic` (Breeze; Papirus inherits it), then `application-x-addon-symbolic` (Adwaita, Papirus). | 2026-12-03 |
| D17 | Every source has its own gettext catalog (`kram-source-<id>`), in-tree sources too. | 2026-12-03 |
| D18 | `kram-common`: `Recommends: (kram-source-flatpak if flatpak)`. | 2026-12-03 |
| D19 | The apply summary names the apps that were running: updated on their next start. | 2026-12-03 |
| D20 | Every source is off until the user turns it on; nothing of a source runs before (Q6). | 2026-12-03 |
| D21 | Discovery: Other Updates shows installed sources that are off, with Turn On; its button has an attention indicator until clicked, again for each newly installed source (Q8). | 2026-12-03 |
| D22 | A common `background` setting per source (checked in the background, or only on Reload; D29), its default from the manifest's `background_check`; for a source that is not checked in the background the tray shows nothing. For pip, npm, go and the like. | 2026-12-03 |
| D23 | Reload ignores `skip_metered`: it is the user's own request; only background runs skip metered connections. | 2026-12-03 |
| D24 | Generic per-user package managers: an item may say which system packages it shadows (`shadows`); Kram warns on the row. Such sources list only what the user installed. | 2026-12-03 |
| D25 | Other Updates moves into the Status view: a parent entry "Other Updates" after "Marked", the sources as its children (as "Upgradable" has its advisories); the separate view button goes. Revises D11, D16, D21. Built 2026-12-08 (`feature/other-updates-status`). | 2026-12-08 |
| D26 | Reload checks the sources that are on in its progress window, one after another after the repositories (even when those failed), their `log` lines in the details and the number of updates at the end; Check for <Source> Updates (Reload's arrow) checks that source alone in the same window; the background and opening a source's list stay silent. | 2026-12-09 |
| D27 | "Marked" has a child per source that has updates marked, with their count; it lists those updates alone and goes with the last mark; an update unmarked there stays listed until another entry is opened, as a package in "Marked" does. Marked's own count stays the packages' (it filters them). | 2026-12-09 |
| D28 | A source that is off is not in the sidebar: one the user keeps off adds nothing there. Other Updates itself shows a card per installed source: its count or its state, what it does, Turn On or Settings… (Configure… while it needs setup). A source turned off while its list is shown goes back to Other Updates. Revises D21, D25. | 2026-12-10 |
| D29 | Opening a source's list runs nothing, also when the window restores it at start: it shows the last check Kram kept (from Reload, Check for … Updates or the background checker), or "Not checked yet" until the user checks. Only the user's own action checks from the window: Reload, Check for … Updates, turning a source on or giving its setup, and the check after an apply. Revises D22. | 2026-12-10 |

## 2. What is already there

- **Settings window** (0.17.0): `kram/app/preferences.py` has the *Update Sources* page (`UPDATE_SOURCES`) and
  per-source pages (`SOURCE_PAGE + id`, already collected from `PREFS` at line ~326); `Pref.store` is meant to point at
  `sources/<id>.toml`. `kram/app/settings_window.py` has `Source` with the states `builtin/on/off/incompatible/
  missing`, `common_fields()` (enabled, tray), `sources_dir()`, and today returns only "System packages (dnf)".
  Qt, GTK and TUI already draw the list and a source's subpage from that data; Mark for Installation for a missing
  source exists in Qt only (`kram/qt/settings_dialog.py`), GTK and the TUI need it in S4.
- **Parity entries** that exist: `SETTINGS_PAGE_UPDATE_SOURCES`, `SETTINGS_SOURCE_FORM` (`kram/app/parity.py`).
- **Tray checker**: `kram/notifier/check.py` (oneshot, fingerprint of watched files, `--force`), `tray.py` (Gio SNI,
  watches `~/.cache/kram/update-check.json`), units in `data/systemd/`. The state is one dict for dnf.
- **Cleanup dialog**: `kram/app/cache.py` (`Cleanup` presenter, `CleanupView` port, caches + leftovers).
- **Apply review**: `kram/app/apply_review.py` (`ChangeSection`s from a dnf `TransactionPreview`).
- **Measured** (2026-11-25 … 12-03, the development machine): `flatpak remote-ls --updates --cached` 22 s;
  libflatpak through GI (`Flatpak.Installation.list_installed_refs_for_update`) 2.1 s for 34 updates (system
  installation 34, user 0); polkit: `app-update`, `runtime-update`, `update-remote`, `appstream-update` are
  `allow_active=yes` (no password), uninstall is `auth_admin_keep` but Fedora's rule lets the wheel group do it
  without one. `Flatpak-1.0.typelib` is in `flatpak-libs`, `Fwupd-2.0.typelib` in `fwupd`.

## 3. Layout

```
kram/sources/                 toolkit-free, no libdnf5, no Qt/GTK
  __init__.py
  manifest.py                 load + validate /usr/share/kram/sources/*.toml (and KRAM_SOURCES_DIR for tests)
  client.py                   run a command: request in, events out (callback), timeout, SIGTERM/SIGKILL
  state.py                    ~/.local/state/kram/sources/<id>/ + the aggregated tray state
  context.py                  network/metered (Gio.NetworkMonitor, §6 S0.4), trigger
  conformance.py              python3 -m kram.sources.conformance <manifest> (SOURCES_PROTOCOL.md §8)
  sdk.py                      stdlib-only helpers for Python sources: read request, emit events, settings file
  flatpak/                    the Flatpak source (program + manifest), libflatpak through GI
kram/app/other_updates.py     presenter: sidebar entries, rows, marks, Apply sections for sources
data/sources/flatpak.toml     installed to /usr/share/kram/sources/
tests/data/sources/fake/      a fake source (shell or Python) for every test that is not about Flatpak itself
```

A Python source may import only `kram.sources.sdk` from Kram (stdlib only), so it stays a separate program that
could move to another repository without changes; it runs with `python3 -I`.

## 4. Steps

Each step is one commit on the branch (or a few), with tests; parity markers as `CONTRIBUTING.md` says.

- **S0 — spikes** (done 2026-12-03, results in §6):
  1. Does `list_installed_refs_for_update` use the network, and what does `Flatpak.Installation.new_system()` give
     offline (cable out, `nmcli networking off`)? Is there a cached-only path (`list_installed_refs_for_update` vs.
     `FlatpakTransaction` with `no_pull`)?
  2. `Flatpak.Transaction` from a short-lived Python process: progress signals (`new-operation`, `changed`),
     `ready` to list operations, cancel through `Gio.Cancellable` on SIGTERM; a system update with no password
     prompt as a wheel and as a non-wheel user (VM).
  3. Cleanup API: `list_unused_refs`, EOL (`get_eol`, `get_eol_rebase`), orphaned `~/.var/app` (which of the 17
     folders here are made by other apps: native-messaging hosts).
  4. NetworkManager `Metered` and `Connectivity` from Gio D-Bus without NM's typelib.
  5. Tray memory with the aggregated state (no new imports in `tray.py`).
- **S1 — parity entries** (before code): `kram/app/parity.py` PLANNED for every front end, split:
  `SOURCES_SIDEBAR` (Other Updates section + per-source entries with counts), `SOURCES_SIDEBAR_INDICATOR`
  (the attention indicator, D21; added after Q8), `SOURCES_SHADOWS_WARNING` (D24), `SOURCES_LIST` (the list with the
  plugin's columns, sorting by type), `SOURCES_MARK` (marking; Mark All Upgrades includes them, D14), `SOURCES_APPLY_REVIEW`
  (sections per source), `SOURCES_APPLY_RUN` (sequential progress, per-source summary), `SOURCES_CLEANUP` (a step per
  source in the Cleanup dialog), `SOURCES_SETTINGS_STATE` (real states in the settings list), `SETTINGS_SOURCE_FORM`
  (exists: now drawn from the manifest), `TRAY_SOURCES_BREAKDOWN` (GUI only; TUI NOT_INTENDED as the tray is).
- **S2 — protocol core** (done 2026-12-03): `manifest.py`, `client.py`, `sdk.py`, the fake source, tests for every rule in
  SOURCES_PROTOCOL.md (crash, no result, garbage on stdout, timeout, cancel, unknown fields, wrong protocol).
  After S0.2: a process that dies of the SIGTERM Kram sent is `cancelled`, not a crash; `sdk.py` installs its
  SIGTERM handler on import, so a Python source imports it before `gi`.
- **S3 — conformance** (done 2026-12-03): `kram.sources.conformance` and `kram/sources/validate.py` (the answer checks
  Kram reuses to drop rows it cannot show); the fake source passes, a broken fake fails each check. The SIGTERM check
  only bites on a source still working 0.5 s after the start; `--destructive` is refused outside a container.
- **S4 — settings** (done 2026-12-03): `settings_window.sources()` lists installed manifests with their state (on, off,
  incompatible with the reason; then the known sources whose program is on the system and whose package is not,
  "not installed"). The known list is `kram/sources/known.py`, not data files: its texts must be translated before
  the source's own catalog is installed, so they are Kram's. A manifest's `[[settings]]` become `Pref`s
  (`preferences.source_prefs()`, read once per run) with `store` = its `sources/<id>.toml` (`kram/sources/config.py`);
  `enabled`/`background`/`tray` are written there too (`background` defaults to the manifest's `background_check`,
  D22); the terminal shows `enabled` only. Restore Defaults of Update Sources resets the sources' own settings, not
  whether they are on. All three front ends draw them through the existing generic code. A `text` setting is not
  drawn yet: no front end has a text field and no source declares one.
- **S5 — checking** (done 2026-12-03): `kram/notifier/check.py`, after the system's packages, runs `check` for every
  source that is on and whose `background` is on (D20, D22), in `kram/sources/background.py`: one after another
  inside the oneshot, each with a 120 s timeout, at the unit's idle priority. The trigger is `watch` when a file of
  the manifest's `watch` changed since the last run (its fingerprint is kept in the tray state, `sources_watch`),
  otherwise `timer`; the context comes from `kram/sources/context.py` (`Gio.NetworkMonitor`, S0.4; no network on a
  metered connection when the source's `skip_metered` is on). The watched files go to `kram-update-check.path`
  through a drop-in, `~/.config/systemd/user/kram-update-check.path.d/kram-sources.conf`, rewritten (and the path
  unit restarted) only when the list changes. Each check is kept by Kram in `~/.local/state/kram/sources/<id>.json`
  (`kram/sources/state.py`, beside the source's own `<id>/`): the items that pass `validate`, the warnings, and on a
  failure the last good items with the error. The tray state gains `sources: {id: {count, severity, checked_at,
  error}}` for the sources whose `tray` is on, so the tray reads JSON only (S0.5). Turning a source on or off, or
  its background or tray, in the settings window starts a check at once. A source that breaks never costs the
  count of the system's packages.
- **S6 — tray** (done 2026-12-04): the count is the system's upgrades plus every source in the state's `sources`
  (those with `tray` and `background` on, D22), the icon the highest severity of the parts that have updates
  (`kram.notifier.total`, `severity`, `sources`, read by both the checker and the tray). The checker starts the
  tray for a source's updates alone. When a source is counted, the tooltip and the menu break the count down:
  "System packages: N" (with its security updates), then "<name>: N" per source with updates and "<name>: the last
  check failed" per source whose last check failed: one line, never another icon. The menu's lines are not
  clickable yet (S7 opens the source's list) and come before a separator and Open Kram; the layout's revision grows
  with every new state. The checker writes each source's translated name, so the tray reads no manifest. Without
  sources the tooltip and the menu are as before.
- **S7 — window**, in three commits:
  - **S7a — the section and the list** (done 2026-12-04; `SOURCES_SIDEBAR`, `SOURCES_LIST`, `SOURCES_SHADOWS_WARNING`):
    `kram/app/other_updates.py` (`OtherUpdates`, `Page`, `Row`), owned by the `Browser`. The sidebar's view "Other
    Updates" (`other`, after Custom filters, D16; `SidebarModel.views()`) is there while a usable source is installed
    (an incompatible one is left to the settings window); an entry per source, sorted by name: "Flatpak (3)" when
    on, from Kram's record of its last check (`state.py`), "Flatpak — off" (dim) when off. Choosing an entry shows
    the source's `Page` in place of the package list, and hides the details (a source's row has no package details):
    a source that is off says what it does and that nothing of it runs before, with Turn On (the settings window's
    own `set_common`, so the tray hears of it) and Settings…; a source that is on lists its updates, the three
    fixed columns and its own, formatted and sorted by their type (`cell_text`, `sort_key`: versions by rpm's
    rules, sizes as numbers), with the failed check's error and the source's warnings over the list, the note and
    the shadows warning (D24, the installed packages it names) on lines of their own under the row. Opening a
    source's list runs nothing, it shows the last check (D29); Reload checks every source that is on (trigger `user`, D22, D23), in its
    progress window after the repositories (D26); turning a source on (here or in the settings window) checks it at once. The search does
    not filter a source's list; the status line says its count and when it was checked. Qt: a `QTreeWidget` (the
    lines under a row are spanned children); GTK: a `Gtk.ColumnView` over a `Gtk.SortListModel` (the lines are in
    the name cell); TUI: Kram's own `Table` in the Packages panel (the lines span the table; `t` Turn On, `o`
    Settings, `s` sort).
    Found on the way: the settings windows of Qt and GTK wrote a restored default back into the file when they
    showed it (a spin box's change signal); they no longer do.
  - **S7b — marks** (done 2026-12-04; `SOURCES_MARK`): `OtherUpdates.marks` (source id → item ids), kept for the
    run. Marking an update marks what it `requires`, transitively; unmarking one unmarks the marked updates that
    require it. Mark All Upgrades marks every update of every source that is on (D14) and says how many beside the
    packages; Unmark All clears them; quitting asks about them as about the packages' marks. Marks of updates a check
    no longer lists, and of a source turned off, go. The source's status line says how many are marked; Apply does
    not take them yet (S8). Qt: a check box in the name column (a click, Space); GTK: a check button in the name
    cell (a click, Enter or a double click on the row); TUI: the first column shows the upgrade's mark glyph or the
    upgradable one, as the package list does (Space, a click on it, a double click).
  - **S7c — the attention indicator** (done 2026-12-04; `SOURCES_SIDEBAR_INDICATOR`, D21):
    `OtherUpdates.attention()` while an installed source's id is not in `sidebar/sources_seen` of kram.conf (state,
    not a setting of the registry); opening the section (its button, the terminal's `[ ]` or `v`, a restored view)
    adds the installed ones (`seen()`), so a newly installed source brings it back. Never told by colour alone:
    Qt: a red dot on the button's icon, "Other Updates, new" as its accessible name and a tooltip; GTK: the toggle
    gets a child of its own (an `Adw.Toggle` has no CSS class) with a red `●` whose accessible label is "new", and a
    tooltip; TUI: "● new" in the danger colour after the name in the list of views and in the `v` list.
- **S8 — apply** (done 2026-12-04; `SOURCES_APPLY_REVIEW`, `SOURCES_APPLY_RUN`, D9): the review gets a section
  per source after the dnf sections (`apply_review.source_sections`: "Flatpak: to be updated (n)", each update with
  installed → available and the source's name in the repository column); Apply is enabled with source marks only.
  Such a review has no sizes, no equivalent command and no "Download packages only"; `ApplyReview.result()` is `{}`
  when there are no package changes to run (also when the marked packages turned out to be in place). The run
  (`kram/app/source_apply.py`): `OtherUpdates.apply_jobs()` → a `SourceRun` that `Progress` starts after the
  helper's `done` went well (without a helper request: at once), each source's `apply` in turn in one worker thread,
  its events back on the main loop: the line above the bar says what is downloaded or installed, the bar
  starts again for each source and counts its updates (the bytes of a download are half of its update), every update has one line in the
  log, from its download to "Updated …" (or "ERROR: …", which opens the log), and so has what it brings along (`row` events). A failed or cancelled dnf part, or "Download packages only", skips the sources
  and the log says why. At the end a line per source ("Fake: 2 updates applied, 1 failed", "…: skipped", the
  source's error with the end of its stderr); the dialog closes by itself only when everything went well. Cancel is
  on again for the sources: it stops the running source (SIGTERM, then SIGKILL after 10 s) and skips the rest.
  Afterwards the applied updates lose their marks and every source that ran is checked again (D22). The names of
  the apps that were running (D19) are left to the Flatpak source (S10).
- **S9 — cleanup** (done 2026-12-04; `SOURCES_CLEANUP`, D10): the Cleanup dialog gets one section per source that
  is on and has `cleanup-scan` and `cleanup` (`kram/app/source_cleanup.py`, `Cleanup.sources`), between the caches
  and the leftover files. Each is scanned when the dialog opens, in a thread of its own (trigger `user`); its status
  line says "Searching…", what it found and its size, or why the scan failed. The items get a box by `safety`:
  `safe` checked, `review` not, `info` shown with a box that cannot be ticked ("Shown for your information").
  The section's own "Clean…" (with "N checked, size" beside it) runs the source's `cleanup` of the checked items
  in the progress dialog, through the same `SourceRun` as Apply (`SourceJob.command` "cleanup": "Cleaning up
  Fake…", "Removed …", "Fake: 1 item removed"), over the Cleanup dialog; when `review` items are checked it asks
  first, naming them. Afterwards the source is scanned again. Qt: a section like the leftovers' with a check box
  per item; GTK: a preferences group per source with the Clean button in its header; TUI: a table per source
  (`[x]`, `[ ]`, `-`; Space or a click ticks), the item under the cursor described under it.
- **S10 — Flatpak source** (done 2026-12-04): `kram/sources/flatpak/` on libflatpak (GI), run as
  `python3 -I -m kram.sources.flatpak`, manifest `data/sources/flatpak.toml`: check (system + user installations,
  `requires` for runtimes, EOL notes), apply through `Flatpak.Transaction`, cleanup-scan/cleanup (unused refs, data
  of removed apps as `review`). Tests in `tests/test_source_flatpak.py`: the helpers; conformance against the
  computer's own Flatpaks, read only (check with `network` false, cleanup-scan); and, in a container only
  (`scripts/flatpak_check.sh`, flatpak added to a throwaway kram-test:44 container), the whole cycle against a local
  repository served on 127.0.0.1 (Flatpak caches no summary of a `file://` remote, so the offline check would see
  nothing): an app update that needs a new runtime (`requires`), apply of both, cleanup of the old runtime and of
  a removed app's data, `conformance --destructive`. As built:
  - Ids `<installation>/<ref>` ("system", "system-<id>" for another system installation, "user"); cleanup ids
    `unused/<installation>/<ref>`, `data/<app id>`, and the `info` items `removed/<installation>`,
    `pinned/<installation>`.
  - Versions: the apps' release versions (installed: `get_appdata_version`; available: the remote's cached
    appstream data) where both are known, otherwise both commits (10 characters), so that a row never compares a
    version with a commit (runtimes have no release in appstream); a rebuild with the same version shows the
    commits after it.
  - A `timer` check answers from the last network check (`last-check.json` in the state folder) while it is
    younger than `interval_hours`.
  - polkit, deviating from "`set_no_interaction(True)`" below: an action polkit allows runs without interaction;
    a challenge from a local session (logind's `Remote` is false, or the process has no session of its own) runs
    the transaction with interaction, so that the session's agent asks for the password (as `flatpak update`
    does); a challenge from a remote session, or a no, is `denied` at once. Without a system bus the check is
    left to Flatpak. Not covered by the tests (the container has no polkit): checked by hand later.
  - Its strings are in its own domain (`kram-source-flatpak`), not in Kram's catalog: `scripts/i18n.sh` skips
    `kram/sources/<id>/`. The catalogs come with S12.

  From the spikes (§6):
  - check with `network` true: `list_installed_refs_for_update` (≈1 s, also catches related refs); with `network`
    false: installed refs against `list_remote_refs_sync_full(…, ONLY_CACHED)` by commit (≈0.3 s), never
    `list_installed_refs_for_update`, which silently under-reports offline. A remote without a cached summary is a
    `warnings` line, not "no updates"; disabled remotes (bundle origins) are skipped. EOL notes from the cached
    remote ref (`get_eol`, `get_eol_rebase`).
  - apply: `set_no_interaction(True)`; the `operation-error` handler stops on a cancelled error, and the source
    checks `cancellable.is_cancelled()` after `run()`; `ready` returning False lists what an update pulls (new
    runtimes for `requires`, download sizes) without downloading; hide PyGObject's `g_value_get_flags` warning of
    `operation-done` from stderr. An update that pulls a new runtime, and every cleanup of the system installation,
    asks a non-wheel user for a password (`runtime-install`, `*-uninstall` are `auth_admin_keep`). From a remote
    session (ssh, the TUI over ssh) every system action is refused **after** the download (S0.6: 1.6 GB fetched,
    then "Deploy not allowed"): before apply or cleanup of the system installation the source asks polkit
    (`CheckAuthorization` on `org.freedesktop.PolicyKit1.Authority`, no interaction) for the actions its operations
    need and answers `denied` at once when the answer is neither yes nor a challenge an agent can show. The
    `operation-error` handler also counts "Skipping … due to previous error": `run()` returns success then too.
  - cleanup-scan: pinned runtimes are never unused (say so); `~/.var/app` folders holding only native-messaging
    host files (plasma-browser-integration) are skipped, not offered; `<installation>/.removed/` is an `info` item
    with its size (freed by the next update, Q7).
- **S11 — packaging** (done 2026-12-04): `kram-source-flatpak` subpackage (`Requires: kram-common =
  %{version}-%{release}, flatpak, flatpak-libs, python3-gobject-base`), files `/usr/libexec/kram/sources/flatpak`
  (a launcher written by the spec: `#!python3 -I`, the SDK imported first), `/usr/share/kram/sources/flatpak.toml`,
  the module `kram/sources/flatpak/` (left out of `kram-common`); `kram-common` gets
  `Recommends: (kram-source-flatpak if flatpak)` (D18); `scripts/rpm_check.sh` installs it and runs the read-only
  conformance test against the installed source; `tests/test_packaging.py` checks every manifest in
  `data/sources/` against its subpackage. The catalogs (`/usr/share/locale/*/LC_MESSAGES/kram-source-flatpak.mo`)
  come with S12. `rpm_check.sh` needs a real checkout: in a worktree (`.git` is a file) clone the branch first.
- **S12 — translations, guide, release** (done 2026-12-04): Kram's new msgids were already in its 12 catalogs.
  The source's own catalog, `kram/sources/flatpak/po/` (the same 12 languages and Plural-Forms as Kram's, all
  unreviewed, uk too, D17): `scripts/source_pot.py` extracts the program's strings and the manifest's texts
  (`Manifest.texts()`: name, description, column titles and enum values, setting titles, suffixes and choices)
  into `kram-source-flatpak.pot`; `scripts/i18n.sh pot|update|new|check` handle it with Kram's (`update` starts a
  missing language with Kram's Plural-Forms). `kram.i18n.domain_translation()` looks in a checkout's
  `kram/locale` first (compiled there on start, as Kram's), then `/usr/share/locale`; the source and
  `Manifest.translate` use it. The spec compiles `kram/sources/*/po/*.po` into
  `/usr/share/locale/*/LC_MESSAGES/kram-source-<id>.mo`, owned by the subpackage (`%find_lang`).
  `tests/test_i18n.py`: the source's template is current, its catalogs are Kram's languages, compile, are complete,
  have Kram's Plural-Forms and matching placeholders; `tests/test_packaging.py`: `gettext_domain` is the package
  name and its `.lang` file is the subpackage's. The installation in a message is now translated
  (`installation_name`: "system" / "user" with the context `installation`), not the column's key.
  Docs: docs/guide/other-updates.md (linked from the README's features and user guide), docs/TRANSLATING.md,
  PLAN.md §9 and §10. FEATURES.md, the %changelog entry and the metainfo `<release>` come from `scripts/release.sh`
  (parity report, `Changelog:` trailers) when the release is made.

Follow-ups after the release:

- **High priority — the context menu of a source's entry** (asked 2026-12-08; done 2026-12-08 on
  `feature/other-updates-status`: `Browser._source_menu`, "<name> Settings…" on a source, "Update Sources
  Settings…" on Other Updates itself, nothing else): right-clicking an entry of Other
  Updates ("Flatpak (12)", ids `source:<id>`) shows today the generic tail of `Browser.sidebar_menu` (New Filter
  from Current View…, Custom Filters…), which means nothing for a source's list (it is not a package view, the
  search does not filter it). For a source entry drop both and offer instead "<name> Settings…", which opens the
  settings window at that source's page (the same as the Settings… button of its off page). The menu is built once
  in `kram/app/browser.py` and drawn by all three front ends, so the change belongs there; check whether the section
  header itself (no entry) should lose the filter items too. Parity: an entry or a note under `SOURCES_SIDEBAR`.
- **Other Updates inside the Status view** (asked 2026-12-08; revises D11, D16, D21; done 2026-12-08 on
  `feature/other-updates-status`, as built below the list of questions): drop the separate "Other
  Updates" view button and show the sources' entries in the Status view, after "Marked". Two shapes the author
  offered:
  1. the sources as top-level entries after "Marked", with a separator between the package entries and them;
  2. one parent entry "Other Updates" after "Marked", the sources as its children, as "Upgradable" has "Security" and
     "Bug Fix" under it.

  What exists today: every front end already draws children of the entry above them (`FilterEntry.indent`,
  `Listing.parents` in `kram/app/sidebar.py`; Qt a `QTreeWidget`, GTK a `Gtk.TreeListModel`, TUI its own lines),
  so shape 2 needs no new widget code. No front end has a separator in the sidebar list: shape 1 needs a new kind
  of row in all three (a `QTreeWidget` has no separator item; GTK a header or a styled row; TUI a line that the
  cursor skips). **Decided 2026-12-08: shape 2, the subtree** (D25). Still to settle: what choosing the parent itself
  shows (a summary of every source with its count, or the first source's list); whether the parent's count is the
  sum of the sources' updates; where the attention indicator (D21) goes now that there is no button (on the parent
  entry, and on the Status button while that view is not shown?); the TUI's `[ ]`/`v` view list loses an entry;
  `sidebar/view` saved as `other` must map to `status` on start. Parity: `SOURCES_SIDEBAR`,
  `SOURCES_SIDEBAR_INDICATOR` change in all three front ends.

  As built (the questions answered by me, open to the author's change): Other Updates is the entry `source:` (the
  source "", `other_updates.PARENT_ID`), its sources `source:<id>` with `indent=1`, appended by
  `SidebarModel._status_entries` after the packages' entries while a source is installed. Choosing it shows the
  overview (`OtherUpdates.overview()`): its description and a card per installed source (`Page.cards`, D28): the
  line ("Flatpak: 12 updates", "…: off", "…: needs setup", "…: not checked yet", "…: the last check failed"), what
  the source does, and Turn On / Settings… / Configure…; a source that is off has no entry of its own; its count
  is the sum of the updates of the sources that are on; the status line is "N updates of other sources". The
  indicator: `FilterEntry.attention` on Other Updates (Qt the red dot on its icon and "…, new" as its accessible
  text; GTK a red `●` labelled "new" after the label; TUI "● new" in the danger colour), and the Status button's
  (the former view button's code) while another view is shown; choosing Other Updates or a source marks the
  installed sources seen. `RETIRED_VIEWS` maps a saved `other` view to `status`; a source that goes away while its
  list is shown leaves the list on All.

Later, each its own branch: **fwupd** (Fwupd-2.0 GI, `fwupd-refresh.timer` instead of the network setting,
`needs reboot` notes, severity from LVFS urgency), **Plasma add-ons** (C++ on KNewStuffCore, `.knsregistry`,
a warning that store.kde.org content is unreviewed).

## 5. Open questions (for the author, before or during the steps)

- ~~**Q1**~~ Where in the sidebar? **Its own section after Custom Filters, "Other Updates"** (uk "Інші оновлення"),
  with a plug-in icon, a puzzle piece (D16). Not "third-party" or "other sources": Kram only updates there (D1),
  Flatpak and firmware are not third-party, and "sources" is close to the Origin view. Shown when a source is
  installed, see Q8.
- ~~**Q2**~~ Does the TUI show other updates? **Yes** (D13). Under `sudo` (HOME=/root) it shows a note that these
  are root's Flatpaks and user installations are not seen.
- ~~**Q3**~~ Does "Mark All Upgrades" include sources? **Yes** (D14): it marks dnf's upgrades and every enabled
  source's updates (with what they require).
- ~~**Q4**~~ Translations of a source (name, description, column and setting titles, its messages): **a catalog of its
  own per source** (D17), `gettext_domain = "kram-source-<id>"`, also for in-tree sources.
- ~~**Q5**~~ How does a user find the Flatpak source? **`kram-common` has `Recommends: (kram-source-flatpak if
  flatpak)`** (D18): installed by default where Flatpak is, removable; Mark for Installation stays in the settings
  window.
- ~~**Q6**~~ Is a source off by default? **Yes, every source, and only the user turns it on** (D20): until then
  Kram runs none of its commands (no check, no apply, no cleanup scan), whether it needs the network or not.
- ~~**Q8**~~ How does a user learn that the feature exists? (Kram has no first-run dialog, and What's New opens only
  from About.) **Decided (D21):**
  - the Other Updates section is shown as soon as a source is **installed** (with D18: every Flatpak user), not only
    when one is enabled. A source that is off is an entry "Flatpak — off" without a count; choosing it shows, instead
    of the list, what the source does, that it checks over the network once a day and skips metered connections,
    that nothing is checked before it is turned on, **Turn On**, and a link to its settings page;
  - the section's button carries an **attention indicator** (static, no blinking) until the user clicks it. A click
    remembers the installed sources as seen (their ids in `kram.conf`, state rather than a setting); a newly
    installed source is not in that list, so the indicator comes back for it;
  - the indicator per front end, whichever fits and stays accessible (never colour alone: the accessible name says
    "new"): Qt — a red dot at the start or end of the text, or in place of the icon; GTK — the same dot, or the
    button styled as an alert (another border or background colour through a CSS class, as the `root` class
    tints the header bar; check whether an `Adw.Toggle` can carry it, otherwise its `child`); TUI — a coloured `●`
    before the name.
- ~~**Q7**~~ An app that is running while its Flatpak update is applied: Flatpak deploys the new version beside it,
  the running one goes on, the next start is new. **The summary says so per running app** ("Telegram is updated on
  its next start", D19). The old deploy moves to `<installation>/.removed/` and stays there until the next update
  that deploys something (S0.6: not when the app exits, not on a no-op update, not on the next start). The 1.1 GB
  in `/var/lib/flatpak/.removed/` here (an old GNOME Platform, 2026-11-10) waits for the next system Flatpak update:
  cleanup-scan shows it as `info` ("freed by the next update"), nothing to delete.

## 6. Spike results

S0 ran on 2026-12-03 on the development machine: Fedora 45 KDE, flatpak 1.18.6, python3 3.15.2, polkit 127; 52
refs in the system installation (Flathub + Fedora's OCI remote), 1 in the user one. The scripts were throwaway (not
in the repository); the commands that matter are quoted. Transactions ran only in a container
(`registry.fedoraproject.org/fedora:45` + `flatpak flatpak-libs python3-gobject-base ostree`), against a local repo
served over HTTP: a fake runtime `org.test.Platform//1` and an app `org.test.Hello//stable` of 400 random files
(100 MB) in two versions, the server throttled so that a pull takes about 3 s. No update was applied on the host.

### S0.1 — does the update check use the network? (yes)

- `Flatpak.Installation.list_installed_refs_for_update(None)`, system + user: **0.98 s** for 34 updates (2.1 s on
  2026-11-25). It **opens HTTPS connections** to Flathub's CDN (`ss -tnp` during the call: two `ESTAB` to
  `146.75.117.91:443` from the process) to refresh the summary index, then refreshes
  `~/.cache/flatpak/system-cache/summaries/flathub.idx` and the `.sub` file (7.9 MB). For the system installation
  run as a user, the summary cache lives in the user's `~/.cache/flatpak/system-cache/`, not in `/var/lib/flatpak`.
- **Offline it does not fail, it lies**: in a network namespace with the uid kept
  (`unshare -U --map-current-user -n python3 …`) it returns after 0.1 s with **1 update instead of 34**, printing one
  `Warning: Treating remote fetch error as non-fatal since <ref> is already installed: No such ref … in remote
  flathub` per ref to stderr. A source must never call it with `context.network` false, and must not trust it when
  the network is flaky.
- **A cached-only path exists**: `list_installed_refs(None)`, grouped by origin, then
  `list_remote_refs_sync_full(remote, Flatpak.QueryFlags.ONLY_CACHED, None)` and a comparison of
  `get_commit()`: **0.27 s**, the same answer with and without the network (33 updates), no connection. The one
  missing against the online call is `runtime/org.gnome.Platform/x86_64/49`, whose own commit is unchanged
  (installed = cached remote = `2bb946ea…`): the online call also lists a ref when one of its *related* refs (a
  locale or GL extension) needs pulling. The source must add that case (related refs) to the cached path, or accept it
  as known until the next online check.
- When a remote has no cached summary, `ONLY_CACHED` raises `No cached summary for remote 'flathub'` (seen with
  `unshare -rn`, where the uid becomes 0 and the cache path moves to `/var/lib/flatpak/repo/tmp/cache`, which is
  empty here). Disabled remotes (origins of `.flatpakref` installs: `naps2-origin`, five `*craft-origin` in the user
  installation) raise `Can't fetch summary from disabled remote`: those refs have no updates and are skipped quietly.
- `FlatpakTransaction` with `no_pull` was not needed for checking: `ready` returning `False` (S0.2) is the way to
  see what an update would do, and it needs the network anyway.

### S0.2 — `Flatpak.Transaction` from a short-lived process (works; cancel needs care)

- `Flatpak.Transaction.new_for_installation(inst, cancellable)`, `set_no_interaction(True)`, `add_update(ref,
  None, None)` / `add_install(remote, ref, None)` / `add_uninstall(ref)`, `run(cancellable)`.
- **`ready`** fires before anything is downloaded with `get_operations()`: type (`install`/`update`/`uninstall`),
  ref, `get_download_size()`, `get_installed_size()` (an install of the app listed the runtime it pulls in as its own
  operation). Returning `False` from `ready` makes `run()` raise `FLATPAK_ERROR_ABORTED` ("Aborted by user", code 4)
  with nothing downloaded (`repo/tmp` stayed 8 KB): a cheap preview of what an apply would pull (new runtimes →
  `requires`).
- **`new-operation(op, progress)`**: `progress.set_update_frequency(200)`, then `changed` gives `get_status()` (ostree's
  text: `Downloading files: 169/410 43.8 MB (43.8 MB/s)`), `get_progress()` (percent), `get_bytes_transferred()`,
  `get_is_estimating()`: 20 `changed` signals for a 100 MB install over 3.4 s. `operation-done(op, commit, result)`
  and `operation-error(op, error, details)` per operation. Each `operation-done` callback prints a harmless GLib
  warning `g_value_get_flags: assertion 'G_VALUE_HOLDS_FLAGS (value)' failed` (the `result` flags argument through
  PyGObject): the source must keep its stderr free of it or Kram's log fills with it (ignore the argument, or filter).
- **Cancel on SIGTERM**: a Python `signal.signal(SIGTERM, lambda *a: cancellable.cancel())` handler runs at the next
  `changed` callback; the process ended **110 ms** after SIGTERM, the pull stopped with `operation-error`
  "While pulling … Operation was cancelled", the installed commit stayed the old one (consistent).
  Two traps:
  1. **`run()` then returned success**, because the `operation-error` handler returned `True` ("continue"). The
     handler must return `False` when `error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED)` or the
     cancellable is cancelled, and the source must check `cancellable.is_cancelled()` after `run()` before it
     answers `ok`.
  2. **SIGTERM 50 ms after start killed the process** (exit 143): the handler was not installed yet, `import gi` +
  `Flatpak` takes longer. A source installs its SIGTERM handler before its heavy imports, and Kram's client treats
  "killed by SIGTERM after Kram sent it" as `cancelled`, not as a crash.
  Python only runs the handler between callbacks; in a long phase without `changed` (deploy) it waits, which is what
  the 10 s SIGKILL in SOURCES_PROTOCOL.md §1 is for (ostree writes are atomic: a kill leaves the old commit).
- **A cancelled pull resumes**: the 89 MB already fetched stayed in `/var/lib/flatpak/repo/tmp/staging-…`, and the
  next update fetched only the rest (12 MB, 0.46 s).
- **User installation as a non-root user** (`su tester`): install, update and uninstall work the same, no helper.
- **Not run on the host**: a system update from the session (through `flatpak-system-helper` and polkit). Polkit on
  this machine: `app-update`, `runtime-update`, `modify-repo` are `allow_active=yes`, `allow_any=auth_admin`;
  `app-install`, `runtime-install`, `app-uninstall`, `runtime-uninstall` are `auth_admin_keep`, and
  `/usr/share/polkit-1/rules.d/org.freedesktop.Flatpak.rules` returns YES for them to an active local **wheel** user.
  So: an update of what is installed needs no password for anyone in an active session; an update that **pulls a
  new runtime** (`runtime-install`) and a cleanup (`*-uninstall`) ask a non-wheel user for the administrator
  password; from a timer (no active session) every system action needs `auth_admin`, which fits D9 (no unattended
  updates). Checked on a VM in S0.6, for a wheel and a non-wheel user.

### S0.3 — cleanup API (read-only here)

- `list_unused_refs(None, None)`: **0** in both installations here (0.06 s). In the container, after uninstalling an
  app whose runtime came in as its dependency, it returned that runtime; a runtime installed **explicitly** by the
  user is *pinned* (flatpak ≥ 1.9, `flatpak pin`) and is never listed as unused. Cleanup must say so rather than
  promise every runtime.
- EOL: `get_eol()` / `get_eol_rebase()` work on **cached** remote refs (`fetch_remote_ref_sync_full(…,
  ONLY_CACHED)`), offline: 2590 of the 19128 cached Flathub refs carry an EOL text, 523 a rebase target (e.g.
  `app/org.gyunaev.Birdtray` → `app/com.ulduzsoft.Birdtray`). None of the installed refs here is end of life, so
  `info` cleanup items and the `note` of a row could not be seen with real data; `end-of-lifed` /
  `end-of-lifed-with-rebase` signals of the transaction were not triggered either.
- `~/.var/app` has **44** folders, **17** without an installed app (both installations):
  - **8 are made by another program**, `plasma-browser-integration` 6.8.3: `com.google.Chrome`,
    `com.google.ChromeDev`, `com.microsoft.Edge`, `io.github.ungoogled_software.ungoogled_chromium`,
    `io.gitlab.librewolf-community`, `net.waterfox.waterfox`, `org.chromium.Chromium`, `org.mozilla.firefox`,
    each holding only an executable `plasma-browser-integration-host` and `org.kde.plasma.browser_integration.json`
    under `config/<browser>/NativeMessagingHosts/` or `.<browser>/native-messaging-hosts/`; 0 MB; the host file is
    rewritten at each session start (mtime 2026-11-29 on a folder from 2026-08-20), so deleting it would bring it back.
    The scan skips a folder whose files are only these (no `.ld.so`, `cache`, `data` that `flatpak run` creates).
  - **9 are data of removed apps**: `com.anthropic.Claude` 487 MB, `com.valvesoftware.Steam` 342 MB,
    `io.missioncenter.MissionCenter` 3.6 MB, `org.kde.klickety` 3.3 MB, `net.sourceforge.lgames.LTris` 2.3 MB,
    `ai.storyteller.pdfcraft` 2.2 MB, `org.ghidra_sre.Ghidra` 0.6 MB, `org.filezillaproject.Filezilla` 0.4 MB,
    `org.gnome.Tetravex` 0.1 MB: these are `review` items (unchecked).

### S0.4 — NetworkManager without its typelib (works)

- `Gio.bus_get_sync(SYSTEM)` + `call_sync("org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager",
  "org.freedesktop.DBus.Properties", "GetAll", ("org.freedesktop.NetworkManager",))`: **3 ms**; `Metered` 4
  (`guess-no`), `Connectivity` 4 (`full`), `ConnectivityCheckEnabled`, `State` 70, `NetworkingEnabled`. Metered values:
  0 unknown, 1 yes, 2 no, 3 guess-yes, 4 guess-no; *guess-yes* (a phone's hotspot) counts as metered.
- `Gio.NetworkMonitor.get_default()` gives the same with no D-Bus code: here `GNetworkMonitorNM`,
  `get_network_metered()` False (it treats yes and guess-yes as metered), `get_connectivity()` `full`. Without a
  system bus it falls back to `GNetworkMonitorSystemd` (available False, connectivity `local`), and the raw call
  fails with `Could not connect`.
- **Decision for `context.py`**: `Gio.NetworkMonitor` (one call, portal-aware, no NM dependency); no connection =
  connectivity `none` or `local`; `metered` from `get_network_metered()`. A network namespace does not show "offline"
  this way (NM reports the host), so tests fake the monitor rather than the network.

### S0.5 — tray memory (no new imports needed)

- `import kram.notifier.tray` from this checkout (Python 3.15.2): 11.8 → **32.5 MB** RSS (+162 modules). Reading an
  aggregated state with three sources 1000 times (`json`, already imported) added **0 modules and 0 MB**. The
  installed tray (0.17.1) after half an hour: **34.3 MB** (`VmRSS`). The 29 MB of the tray's design notes (PLAN.md §10) was
  measured earlier on another Python; the budget is "no new imports", not a number.
- `tomllib` would add 0.13 MB: so the **checker** applies each source's `tray` setting when it writes the aggregated
  state, and the tray reads JSON only (S5).

### S0.6 — system installation on a VM (wheel and non-wheel user)

Run 2026-12-03 on the author's VirtualBox VM (`ssh vbox`): Fedora 45 KDE, flatpak 1.18.4, the wheel user logged in
on its screen (Wayland session, `Active=yes`, `Remote=no`), no Flatpaks installed before, no sudo used. Everything
installed was removed afterwards (0 refs, remotes `fedora` and `flathub` as before).

- **How to act as the active local session from ssh**: `systemd-run --user --wait --pipe …`. A process of a user
  unit has no session of its own, so polkit takes the user's display session: `pkcheck --action-id
  org.freedesktop.Flatpak.runtime-install --process $$` says yes there, and for all seven Flatpak actions against
  `plasmashell`'s pid. From the ssh session itself (`Remote=yes`) all seven are a challenge (exit 2): the wheel rule
  wants `subject.local`, and `allow_active` does not count for a remote session.
- **Over ssh** (T4): `flatpak install --system -y org.gnome.Mines` fetched **1.6 GB** into
  `/var/tmp/flatpak-cache-*` and only then failed with "Flatpak system operation Deploy not allowed for user". Hence
  the polkit check before apply in S10.
- Without root, `flatpak update --commit=<older>` is refused ("Can't update to a specific commit without root
  permissions"), and the system helper refuses a remote without GPG ("Can't pull from untrusted non-gpg verified
  remote"), so the updates were made with a local repo signed by a throwaway key (`build-export --gpg-sign`,
  `remote-modify --gpg-import`) served on `127.0.0.1`. Both refusals came back as `operation-error` while `run()`
  returned success.
- From a short-lived Python process (`Flatpak.Transaction`, the S0.2 script), as the active wheel user:
  - install of an app with its runtime (`app-install`, `runtime-install`): no password, 1.2 s;
  - **T1**, an update that needs a new runtime: `ready` listed `install runtime/…/2` as its own operation before
    `update app/…`; no password, 1.1 s;
  - **T2**, a plain update (`app-update`): no password.
- **T3**, cleanup: `list_unused_refs` gave the replaced runtimes (GNOME Platform 50 with its locale, GL 25.08 and
  codecs extensions after Calculator moved on; later the test runtime); `flatpak uninstall --unused` removed them
  without a password.
- **Q7**: an app running during its update keeps its old files (`/proc/<pid>/root/app` still had version 6 after the
  update to 7); the old deploy went to `/var/lib/flatpak/.removed/` and stayed there after the app exited, after a
  no-op `flatpak update`, and after the next start. It was deleted by the **next update that deployed something**.
- **A non-wheel user** (`mock`, logged in on the VM's screen, reached as `ssh vbox-mock`), `pkcheck` from its active
  local session: `app-update`, `runtime-update`, `modify-repo`, `update-remote`, `appstream-update` yes;
  `app-install`, `runtime-install`, `app-uninstall`, `runtime-uninstall`, `configure-remote` the administrator's
  password (`auth_admin_keep`: `pkcheck` says yes for a few minutes after the password was given, which is what it
  first showed for `runtime-install`). So for a non-wheel user T2 needs no password, T1 (a new runtime) and T3
  (cleanup) do. From ssh all of them need it.
- As `mock`, `flatpak remote-add`/`remote-delete` (`configure-remote`, not `modify-repo`) opened the KDE polkit
  dialog on the VM's screen ("Authentication is required to configure software repositories", as the wheel user
  `elmodos`); the author gave the password, the test remote was deleted right after. A `Flatpak.Transaction` with
  `set_no_interaction(True)` was refused at its **first** operation in 0.13 s ("Deploy not allowed for user"),
  after fetching only that operation (the 2 MB runtime, not the 50 MB app): with no interaction the refusal comes
  early, unlike the CLI over ssh (1.6 GB). `run()` again returned success.
- T1–T3 were not run as `mock`: each needs the administrator's password, and what it installed could not be removed
  without it either.
