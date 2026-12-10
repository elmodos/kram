# The AppImage source: implementation plan

The working plan for `kram-source-appimage`, an update source (see [UPDATE_SOURCES.md](UPDATE_SOURCES.md) and the
contract in [SOURCES_PROTOCOL.md](SOURCES_PROTOCOL.md)) that updates AppImage files the user keeps in their own
folders. It answers [issue #9](https://github.com/elmodos/kram/issues/9). This document is the source of truth for the
steps.

**Status (2026-12-09):** designed; A0 (this document, the protocol 1.1 additions, the parity entries) and A1 (the
manifest's `folders` and `secret` types and `help`, `required`, `link` keys; `sdk.settings` expands folders,
`sdk.secrets`; the conformance test's secret-leak check; an item's `url` validated) and A2 (`kram/sources/secrets.py`:
the Secret Service through libsecret, the file fallback, Forget; `secrets` in every request, a locked keyring never
prompted in the background; *needs setup* in the settings window's list, Other Updates and the background check;
`scripts/secrets_check.sh` runs the tests against GNOME Keyring in a container) and A3 (the three front ends: the
folders, secret and help-with-link fields, needs setup with Configure… on the source's page and the settings window,
an error's settings and web page, a row's Open Web Page; the six features out of `IN_DEVELOPMENT`) on branch
`feature/appimage-source`; A4 in part: `scripts/build_appimage_index.py` with its checks and tests, the
`appimage-index` job of `tests.yml`, `.copr/Makefile` putting the index into the SRPM as `Source1`, and
`.github/workflows/appimage-index.yml`. Still to do for A4: the workflow's first run and the first `appimage-index`
release (both need the workflow on `main`: GitHub runs scheduled and manually started workflows only from the default
branch), and a COPR snapshot build. A5: `kram/sources/appimage/index.py` (the two layers, the download when stale,
the lookup by `.desktop` and file name; `key` and `validate` moved here from the build script, which imports them)
and `inventory.py` (the walk, the ELF header and `.upd_info`, the `.desktop` through `unsquashfs`, the cache), tested
with images made by `mksquashfs` (`squashfs-tools` installed for the run by `scripts/tui_check.sh` and
`scripts/ci_tests.sh`); the package is left out of `kram-common` until A8. A6: `providers/` (`Release`, `Asset`, the
kept answers) and `providers/github.py` (the newest page of 30 for a bound file, pages of 100 when binding),
`pick.py` (binding by hash, channel, name pattern, the asset of a newer release), `source.py` with `check`; the
manifest in `packaging/sources/appimage.toml` until A8; `sdk.error` gained `setting` and `url`; tested on recorded
answers of GitHub's API (`tests/data/sources/appimage/github/`) and with the conformance test (`network` false).
A7: `replace.py` (the download beside the file, checked against size and digest, renamed over it with its mode;
the part file removed on any failure or cancel) and `apply` (the file must still be the one checked; the binding
follows the new release and hash; the plan loses the id; the last check is forgotten so that a timer's check looks
again); the conformance test with `--destructive` against a local HTTPS server (`openssl` installed for the run).
Still to do for A7: the author's OpenIDEA 0.1.33 on their machine. A8: the package `kram-source-appimage`
(`Requires: kram-common` of the same build and `squashfs-tools`; the manifest, the launcher, the index from `Source1`
as `/usr/share/kram/sources/appimage/index.json`), the manifest moved to `data/sources/`, its catalog
`kram/sources/appimage/po/` in Kram's 12 languages, the guide page `docs/guide/appimage-updates.md`. `kram-common`
recommends it always (Flatpak's only where Flatpak is): it stays off until turned on, and asks for the token then.

## 1. Decisions

| # | Decision | Date |
|---|---|---|
| A1 | No other AppImage manager is needed on the machine. Gear Lever and AppManager have their own window; AM (ivan-hc/AM) is not run either: its database is used only as data, a map from an app's name to where it is published. No script from it is ever executed. | 2026-12-07 |
| A2 | The index (name → origins) is built by Kram's CI, never on the user's machine: shipped in the RPM, refreshed weekly from a file Kram publishes. The source only downloads and reads it. If the index cannot be built or fails its checks, the build fails. | 2026-12-08 |
| A3 | An index entry holds a list of *origins*, each with a `kind` (`github` now; `gitlab`, `codeberg`, `zsync`… later). A source that does not know a kind skips it: adding a host needs no migration of the index or of the bindings. | 2026-12-08 |
| A4 | A file is bound to an origin only when its sha256 equals the digest of an asset of one of that origin's releases. The hash, not the file name, says which release is installed (a renamed file is still recognised); a wrong index entry cannot bind anything. | 2026-12-07 |
| A5 | The channel follows the installed file: a file from a pre-release follows pre-releases, one from a release follows releases. No setting. The asset of a newer release is the one whose name matches the installed asset's name with the version replaced. | 2026-12-08 |
| A6 | An update replaces the file **in place**: same path, same name, same mode, atomically (`rename` over it), after its sha256 matched the published digest. Menus, desktop files and other tools' integrations keep pointing at it. | 2026-12-07 |
| A7 | A GitHub token is required (5000 requests an hour instead of 60). It is a `secret` setting kept in the Secret Service, with a link to GitHub's page that creates one and a way to forget it. | 2026-12-08 |
| A8 | Folders are a list, each with a Recursive box; default `~/Applications`, not recursive. A box "Only files named *.appimage" (on by default, any case) limits the scan to that name; off, every file over 1 MB is checked by its header. | 2026-12-08 |
| A9 | The app's name and version come from the `.desktop` file inside the image, read with `unsquashfs` (`squashfs-tools`); the AppImage itself is never run. | 2026-12-08 |
| A10 | First version: a generic icon on the rows; a file the user cannot write gets a row with a note and cannot be marked; files that match nothing are only counted in a warning. | 2026-12-08 |
| A11 | Python, `kram/sources/appimage/`, package `kram-source-appimage`, its own gettext domain, as the Flatpak source. | 2026-12-08 |
| A12 | Out of scope: hosts other than GitHub (about 3 % of AM's entries), images unpacked into folders, installs under `/opt` or owned by root, files whose hash matches no release, installing new apps, cleanup. | 2026-12-08 |

## 2. The index

### Format

`appimage-index.json` (gzip on the wire):

```json
{"schema": 1, "built": "2026-12-08T03:00:00Z", "source": "ivan-hc/AM@<commit>",
 "apps": {
   "openidea": {"origins": [{"kind": "github", "repo": "l0ng-ai/openidea"}]},
   "proxyman": {"origins": [{"kind": "github", "repo": "ProxymanApp/proxyman-windows-linux"}]}},
 "keys": {"openidea": ["openidea"], "proxyman": ["proxyman"]}}
```

- `apps`: AM's app name → its origins. An origin of an unknown `kind` is skipped (A3).
- `keys`: a name brought to one form (lower case, without `-`, `_`, `.` and spaces) → the app names that have it, so
  "OpenIDEA" from a `.desktop` file finds `openidea`.
- `schema` changes only when the meaning of a field changes; new kinds and new fields do not change it.
- Measured 2026-12-08: 9323 apps, about 350 KB of JSON, about 70 KB compressed (an estimate). The first build
  (2026-12-08, AM f932118): 9529 apps, 1.07 MB of JSON, 229 KB compressed; its rule also takes `releases/latest`.

### Building it

`scripts/build_appimage_index.py` downloads AM's archive (`codeload.github.com/ivan-hc/AM/tar.gz/main`, not the API),
reads `programs/x86_64/*` as text and takes from each file only `APP` and `SITE`, and only when its `version=` line
asks `api.github.com/repos/<SITE>/releases` for an AppImage. Nothing from the archive is executed.

The checks, any of which fails the build:

- the result validates against the schema;
- at least 8000 apps;
- at least 90 % of the apps of the previous published index (a change of AM's format would otherwise give an almost
  empty index without an error).

### Where it is built and how it reaches the user

| Layer | Where | Made by |
|---|---|---|
| shipped | `/usr/share/kram/sources/appimage/index.json` | the spec's `Source1` is the published asset below (a URL, so the spec builds on its own: `spectool -g`, then mock; issue #10); `.copr/Makefile` (`make srpm`) downloads it, and a failed download fails the COPR build |
| fresh | `state_dir/index.json` | a scheduled workflow (`.github/workflows/appimage-index.yml`, weekly) builds and checks it, and when it changed replaces the asset `appimage-index.json.gz` of the release `appimage-index` (`gh release upload --clobber`) |

- The source downloads `https://github.com/elmodos/kram/releases/download/appimage-index/appimage-index.json.gz`
  when its copy is older than 7 days and the network is allowed. That is a plain download, not the API: it needs no
  token and costs nothing of the rate limit. A failed download keeps the copy it has and adds a warning.
- The source uses whichever of the two layers has the newer `built`.
- The release `appimage-index` is a pre-release, never "latest", and its tag never moves: replacing the asset pushes
  no tag, so `release.yml` (`v*` tags) does not fire. Creating the release the first time did create a tag; that is why
  Copr is started from `release.yml` and not by a GitHub webhook on tag creation (docs/COPR.md).
- `tests.yml` runs the script on every push, so a change of AM's format shows before a release, not on the day of
  the tag. A failed weekly run mails the author; users keep the index they have.
- The index holds facts (names and repositories) read from AM's GPL-3.0 database; `source` and the guide name AM as
  where they come from. No file of AM is shipped.

## 3. The source

### Manifest

```toml
id = "appimage"
name = "AppImage"
description = "Apps you keep as AppImage files, updated from their GitHub releases."
icon = "application-x-executable"
exec = "/usr/libexec/kram/sources/appimage"
protocol = 1
package = "kram-source-appimage"
gettext_domain = "kram-source-appimage"
network = true
commands = ["check", "apply"]

[[columns]]
id = "origin"
title = "Source"
type = "text"

[[columns]]
id = "folder"
title = "Folder"
type = "text"

[[columns]]
id = "download"
title = "Download"
type = "bytes"

[[settings]]
id = "github_token"
title = "GitHub token"
type = "secret"
default = ""
required = true
help = "No scopes are needed: the token only raises GitHub's limit of requests."
link = { title = "Create a Token…", url = "https://github.com/settings/tokens/new?description=Kram%20AppImage%20updates" }

[[settings]]
id = "folders"
title = "Folders"
type = "folders"
default = [{ path = "~/Applications", recursive = false }]
required = true

[[settings]]
id = "appimage_names_only"
title = "Only files named *.appimage"
type = "bool"
default = true

[[settings]]
id = "interval_hours"
title = "Check every"
type = "int"
default = 24
min = 1
max = 168
suffix = "hours"

[[settings]]
id = "skip_metered"
title = "Do not check on a metered connection"
type = "bool"
default = true
```

### Layout

```
kram/sources/appimage/
  __main__.py     the commands (check, apply) on top of kram.sources.sdk
  index.py        load the shipped and the fresh index, download the fresh one, look a name up
  inventory.py    walk the folders, recognise an AppImage, read ELF and .desktop, hash with a cache
  providers/
    __init__.py   Release and Asset, the provider registry by kind
    github.py     releases of a repository (token, pagination), as Release/Asset
  pick.py         which release is installed, the channel, the asset of a newer release
  replace.py      download beside the file, verify, replace in place
scripts/build_appimage_index.py
packaging/sources/appimage.toml
```

`Release` is `{tag, prerelease, published, url, assets}` and `Asset` is `{name, url, size, hashes}`, where `hashes`
holds what the host gives (`sha256` from GitHub's `digest`; a later provider may fill it from `SHA256SUMS` or the SHA-1
in a `.zsync` header). Everything after the provider works on these alone.

### State (`state_dir`)

| File | Holds |
|---|---|
| `index.json` | the fresh index (§2) |
| `files.json` | per path: size, mtime, inode, sha256, arch, name and version from `.desktop`: a file is hashed again only when it changed |
| `bindings.json` | per path: the origin, the installed release's tag, the channel, the asset's name pattern, the digest |
| `releases/<kind>/<id>.json` | the last answer of the host, for `network: false` |
| `plan.json` | per item id: what `check` found (url, size, digest, the file's size and mtime at check time) |

### Recognising a file

1. Walk each folder (recursive where its box says so): symbolic links are not followed (to folders, nor to files:
   an update replaces the file, not a link to it; the file a link points at counts where it is, in a walked
   folder), hidden folders are skipped, depth at most 8, the same file reached twice (device and inode) counts
   once.
2. A candidate: the name ends in `.appimage` in any case, or, with the box off, any regular file over 1 MB.
3. An AppImage: ELF magic and `AI\x02` at offset 8 (type 2). Type 1 images are skipped.
4. The architecture from the ELF header (`e_machine`).
5. `unsquashfs -o <offset of the squashfs> -cat` of the top `*.desktop`: `Name`, `X-AppImage-Version`. The
   `.upd_info` ELF section, when it is `gh-releases-zsync|owner|repo|…`, gives a GitHub origin directly.
6. sha256, cached in `files.json`.

### Binding a file to an origin

In this order, the first that holds:

1. the binding in `bindings.json`, while the file's sha256 is still the one bound or the one an update wrote;
2. the origin from `.upd_info`;
3. the origins of the apps the index finds for the `.desktop` name, then for the file name.

A candidate becomes a binding only when one of its releases has an asset whose digest equals the file's sha256 (A4).
That release gives the installed version (its tag), the channel (A5) and the asset's name pattern (the asset's name
with the release's version replaced by a placeholder). Files that bind to nothing are counted: "3 AppImage files were
not recognised" in `warnings`.

### `check`

For each binding: the releases of its origin (one request with the token; up to 30 releases); the newest release of
the binding's channel; in it the asset that matches the pattern and the architecture, or, if none does, the only
AppImage asset for the architecture. When that asset's digest differs from the file's sha256, it is an update:

```json
{"id": "/home/u/Applications/OpenIDEA_0.1.33_amd64.appimage",
 "name": "OpenIDEA", "installed": "0.1.33", "available": "0.1.58",
 "url": "https://github.com/l0ng-ai/openidea/releases/tag/v0.1.58",
 "fields": {"origin": "l0ng-ai/openidea", "folder": "~/Applications", "download": 131000000}}
```

- The id is the file's path: stable between `check` and `apply`, and still right after the update (A6).
- `installed` and `available` are the tags without a leading `v`.
- A file the user cannot write: the row with the note "No permission to replace this file" and no update offered.
- No token: Kram does not run the source (`required`). A refused token: the error `auth` with `setting =
  "github_token"`. The rate limit spent: the result from the cache with a warning.

### `apply`

For each id:

1. The file's size and mtime must still be those of `plan.json`; otherwise the item fails ("The file changed since
   the check").
2. Download into `.<name>.kram-part` in the same folder, with `progress` events (`download`, bytes).
3. `verify`: the part's sha256 must equal the digest; otherwise it is deleted and the item fails.
4. The part gets the old file's mode, then `os.replace()` over the old path. A running app keeps the old file open
   until it is restarted.
5. Success is the file at the old path having the new digest; `files.json` and `bindings.json` follow.

SIGTERM removes the part file; the old file is untouched until the `rename`.

## 4. What Kram needs (protocol 1.1)

Listed in [SOURCES_PROTOCOL.md](SOURCES_PROTOCOL.md) §7: the setting types `folders` and `secret`, the setting keys
`help`, `required` and `link`, the request field `secrets`, the item field `url`, the error code `auth` and the error
fields `setting` and `url`. In the front ends (all three, parity entries in `kram/app/parity.py`):

- `SETTINGS_SOURCE_FOLDERS`: the folder list with Add, Remove and a Recursive box per folder;
- `SETTINGS_SOURCE_SECRET`: the hidden entry, Show, where it is kept, Forget;
- `SETTINGS_SOURCE_HELP_LINK`: a setting's help line and its link button;
- `SOURCES_NEEDS_SETUP`: a source with an empty required setting is not run and shows Configure…;
- `SOURCES_ERROR_ACTIONS`: a source's error offers Settings… and Open Web Page;
- `SOURCES_ITEM_WEB_PAGE`: Open Web Page in the menu of a source's row that has a page.

## 5. Steps

Each step ends with the test suite green (`scripts/container_check.sh`); the branch is squash-merged into `main` when the
source works in all three front ends.

| Step | What | Done when |
|---|---|---|
| A0 | This document, the protocol 1.1 additions, the parity entries (`IN_DEVELOPMENT`, `PLANNED` in the three front ends) | committed |
| A1 | `kram/sources/manifest.py`: the new types and keys, validation, `texts()` includes `help` and the link's title; the SDK reads `folders` and `secrets`; the fake source and the conformance test learn them (the secret must not leak) | unit tests |
| A2 | `kram/sources/secrets.py`: libsecret through GI (`kram-common` gets `Requires: libsecret`), the file fallback, Forget; the client puts `secrets` in the request; the *needs setup* state in the source registry | unit tests, a container test with a Secret Service |
| A3 | The front ends: the three new form fields, needs setup with Configure… (settings page and sidebar), the error's Settings… and Open Web Page, a row's Open Web Page | markers and marked tests per front end |
| A4 | `scripts/build_appimage_index.py` with its checks and tests; `tests.yml`; `.copr/Makefile`; `appimage-index.yml` and the first `appimage-index` release | the COPR build of a snapshot carries the index; the workflow ran once |
| A5 | `inventory.py` and `index.py`: walking, recognising, `.desktop`, hash cache, index layers | tests with small images made by `mksquashfs` in the container |
| A6 | `providers/github.py`, `pick.py`, binding, `check` | tests on recorded API answers; conformance |
| A7 | `replace.py`, `apply` | `--destructive` conformance in the container; the author's OpenIDEA 0.1.33 on their machine |
| A8 | `packaging/kram.spec` subpackage (`Requires: squashfs-tools`, `kram-common >= …`), its catalog in 12 languages, the guide page (where the token lives, that removing the package leaves it in the keyring, where the index comes from) | `rpm_check.sh` |

After the release: a comment with a screenshot on [ivan-hc/AM#3127](https://github.com/ivan-hc/AM/pull/3127)
(thanks, the way Kram took instead, AM credited as the source of the index), then close it.

### Found while building (A6–A8)

- 30 releases of `l0ng-ai/openidea` cover about 15 versions (nightlies in between): binding an older file needs older
  pages. `check` asks the newest page of 30 for a bound file; for a file not bound yet, pages of 100 (at most 5)
  until one has its hash. A file that binds to nothing is searched again after a week, or when its hash changes.
- At most 5 origins are tried for a file not bound yet: `.upd_info`'s, then the index's for its `.desktop` name,
  then for its file name.
- A newer release whose asset has no digest is not offered (nothing to verify the download against); the warning
  counts them.
- The protocol has no way to say that a row cannot be marked (decision A10): a file the user cannot write has the
  note "No permission to replace this file." and `apply` refuses it (A7). A protocol field for it is a later
  addition, in all three front ends.
- Found on vbox (2026-12-09) with CPU-X 5.3.1: GitHub gives `digest` only for assets uploaded since mid-2025, so
  a file from an older release, the one most in need of an update, bound to nothing. Many projects publish a
  `.zsync` beside each AppImage (AppImageUpdate's), whose header names the whole file's `SHA-1` and `Length`. An
  asset without a digest, of the file's size, with a `.zsync` beside it, is the file when that header names the
  file's SHA-1 (`providers/zsync.py`, `pick.bind`): one ranged request of 4 KB, at most 3 a file. The inventory
  hashes SHA-1 with sha256 in the same read (cache version 2). The update itself is still offered only with a
  sha256 to check the download against. A file left unbound by the earlier rules is searched again (`rules` in
  `unbound.json`).
- The fresh index's address answers 404 until the first `appimage-index` release: not a warning, the shipped copy is
  used.
- After an update the binding keeps its channel: a file that followed pre-releases still does when the newest of
  them was a release (A7).

## 6. To verify while building

- Whether COPR's SRPM build (`make srpm`) has the network: it has; since issue #10 it downloads the published, already
  checked `appimage-index.json.gz` rather than building the index from AM's archive.
- Whether GitHub's page for a classic token keeps the name from `?description=`.
- `squashfs-tools` in the `kram-test:44` image, for `mksquashfs` in the tests.

## 7. Measurements (2026-12-07)

- AM's database: 9306 entries take an AppImage from GitHub releases; about 97 % of AppImage entries are on GitHub.
- 400 random entries, with the rules of §3: one asset chosen in 380, 9 more with several assets of the same digest
  (389, 97 %); 7 real variants (Plus, debug, `_v3`, several apps in one release) need the installed file's pattern;
  4 without an AppImage for x86_64. Against AM's own filter (its `sed`/`grep` run on the saved answers): no real
  difference; 34 differ only because AM follows pre-releases.
- The newest asset had no digest in 58 of 380 entries; all were published before mid-2025 (GitHub computes digests
  only for assets uploaded since then).
- The author's files: OpenIDEA (renamed) bound to `l0ng-ai/openidea` v0.1.33 by its hash, 0.1.58 available;
  Proxyman 26.3.0 and AppManager 3.8.0 bound and current.
- Only 11 % of AM's GitHub repositories publish a `.zsync` beside the AppImage, so `.upd_info` alone would cover little.
