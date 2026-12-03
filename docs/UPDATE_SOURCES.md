# Update sources: implementation plan

The working plan for update sources (Flatpak first, then fwupd, then Plasma add-ons). The design summary is in
[PLAN.md](PLAN.md) §10 "Update sources", the plugin contract in [SOURCES_PROTOCOL.md](SOURCES_PROTOCOL.md). This
document is the source of truth for the steps; keep PLAN.md's summary in step with it.

**Status (2026-12-03):** designed; the settings window it needs is released (0.17.0). No source code yet. Work goes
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
  context.py                  network/metered (NetworkManager over Gio D-Bus), trigger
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

- **S0 — spikes** (results go into §6 here):
  1. Does `list_installed_refs_for_update` use the network, and what does `Flatpak.Installation.new_system()` give
     offline (cable out, `nmcli networking off`)? Is there a cached-only path (`list_installed_refs_for_update` vs.
     `FlatpakTransaction` with `no_pull`)?
  2. `Flatpak.Transaction` from a short-lived Python process: progress signals (`new-operation`, `changed`),
     `ready` to list operations, cancel through `Gio.Cancellable` on SIGTERM; a system update with no password
     prompt as a wheel and as a non-wheel user (VM).
  3. Cleanup API: `list_unused_refs`, EOL (`get_eol`, `get_eol_rebase`), orphaned `~/.var/app` (which of the 17
     folders here are made by other apps: native-messaging hosts).
  4. NetworkManager `Metered` and `Connectivity` from Gio D-Bus without NM's typelib.
  5. Tray memory with the aggregated state (stays near 29 MB RSS: no new imports in `tray.py`).
- **S1 — parity entries** (before code): `kram/app/parity.py` PLANNED for every front end, split:
  `SOURCES_SIDEBAR` (Other Updates section + per-source entries with counts), `SOURCES_LIST` (the list with the
  plugin's columns, sorting by type), `SOURCES_MARK` (marking, Mark All Upgrades?, see Q3), `SOURCES_APPLY_REVIEW`
  (sections per source), `SOURCES_APPLY_RUN` (sequential progress, per-source summary), `SOURCES_CLEANUP` (a step per
  source in the Cleanup dialog), `SOURCES_SETTINGS_STATE` (real states in the settings list), `SETTINGS_SOURCE_FORM`
  (exists: now drawn from the manifest), `TRAY_SOURCES_BREAKDOWN` (GUI only; TUI NOT_INTENDED as the tray is).
- **S2 — protocol core**: `manifest.py`, `client.py`, `sdk.py`, the fake source, tests for every rule in
  SOURCES_PROTOCOL.md (crash, no result, garbage on stdout, timeout, cancel, unknown fields, wrong protocol).
- **S3 — conformance**: `kram.sources.conformance`; the fake source passes, a broken fake fails each check.
- **S4 — settings**: `settings_window.sources()` lists installed manifests with their state (incompatible with the
  reason, missing for known sources whose package is absent: the known list is `data/sources/*.toml` in this
  repository); a manifest's `[[settings]]` become `Pref`s with `store` = its `sources/<id>.toml`; `enabled`/`tray`
  written there too. All three front ends draw them through the existing generic code.
- **S5 — checking**: `kram/notifier/check.py` also runs `check` for every enabled source (trigger `timer`, or
  `watch` when a manifest's watched file changed: add them to the fingerprint and to `kram-update-check.path`);
  each source's result to `state_dir`; the tray state gains `sources: {id: {count, severity, checked_at, error}}`.
  Sources run one after another inside the oneshot, each with a timeout, at the unit's idle priority.
- **S6 — tray**: count = dnf + every source with `tray` on; icon by the highest severity; tooltip and menu lines
  per source; a source's error shows as one line, never as an icon change.
- **S7 — window**: `kram/app/other_updates.py`: the sidebar section (after Status? see Q1) with entries and counts
  from the state files at start and a real `check` (trigger `user`) in the background; the list view per front
  end (Qt: a QTableView over a small model; GTK: ColumnView; TUI: DataTable) with the plugin's columns; marking.
- **S8 — apply**: the review gets a section per source after the dnf sections (`ChangeSection` from source rows);
  Apply is enabled with source marks only; the run: dnf through the helper as today, then each source's `apply`
  in the same progress window, per-source summary at the end; Cancel stops the running source (SIGTERM) and skips
  the rest.
- **S9 — cleanup**: the Cleanup dialog gets one section per source that has `cleanup-scan`: scan on open (in the
  background), checkboxes by `safety`, its own Clean button (atomic per source, D10).
- **S10 — Flatpak source**: `kram/sources/flatpak/` on libflatpak (GI): check (system + user installations,
  `requires` for runtimes, EOL notes), apply through `Flatpak.Transaction`, cleanup-scan/cleanup (unused refs, data
  of removed apps as `review`). Conformance passes; a container test with a local Flatpak repo (no Flathub) for
  apply and cleanup.
- **S11 — packaging**: `kram-source-flatpak` subpackage (`Requires: kram-common = %{version}-%{release}, flatpak,
  flatpak-libs, python3-gobject-base`), files `/usr/libexec/kram/sources/flatpak`, `/usr/share/kram/sources/
  flatpak.toml`; `kram-common` gets `Suggests`? (Q5); `scripts/rpm_check.sh` installs it.
- **S12 — translations, guide, release**: new msgids in all 12 catalogs; docs/guide page; FEATURES.md; release
  notes with `Changelog:` trailers.

Later, each its own branch: **fwupd** (Fwupd-2.0 GI, `fwupd-refresh.timer` instead of the network setting,
`needs reboot` notes, severity from LVFS urgency), **Plasma add-ons** (C++ on KNewStuffCore, `.knsregistry`,
a warning that store.kde.org content is unreviewed).

## 5. Open questions (for the author, before or during the steps)

- **Q1** Where in the sidebar: a new view next to Status/Origin/Groups, or entries inside the Status view
  ("Upgradable" stays dnf only)? Proposed: its own view "Other Updates", hidden when no source is enabled.
- **Q2** Does the TUI show other updates? Proposed: yes, list and apply (they are the user's own apps), but under
  `sudo` (HOME=/root) it shows a note that these are root's Flatpaks and user installations are not seen.
- **Q3** Does "Mark All Upgrades" include sources? Proposed: no, dnf only; each source entry has its own "Mark All".
- **Q4** Column titles of an in-tree source: in Kram's own `kram` gettext domain (monorepo, one catalog set) instead
  of a catalog per plugin. Proposed: yes, `gettext_domain = "kram"` for in-tree sources.
- **Q5** How does a user find the Flatpak source: `kram-common` `Suggests: kram-source-flatpak` (dnf does not install
  Suggests by default) plus Mark for Installation in the settings window. Or `Recommends` when flatpak is installed
  (`Recommends: (kram-source-flatpak if flatpak)`)? Proposed: the rich dependency.
- **Q6** Is Flatpak "needs the network" off by default even though Discover users expect it on? Proposed: off
  (D7), and the first run of Kram with flatpak installed shows a one-time hint in the Update Sources page only.
- **Q7** An app that is running while its Flatpak update is applied: Flatpak handles it (new version on next start);
  just a note in the summary?

## 6. Spike results

(empty until S0)
