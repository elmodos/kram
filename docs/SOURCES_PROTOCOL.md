# Update source protocol, version 1

Status: **stable** since Kram 0.18.0, which shipped the first source (Flatpak) and the conformance test (§8) built
against this document. Changes within version 1 are additions only (§7). The reasons behind the protocol are in
[UPDATE_SOURCES.md](UPDATE_SOURCES.md) and in [PLAN.md](PLAN.md) §10 "Update sources".

An *update source* checks, applies and cleans up updates of one non-dnf system (Flatpak, firmware, Plasma add-ons)
for Kram. It is a program plus a manifest. It has no user interface: Kram draws everything from the manifest and
from what the program answers, the same way in Qt, GTK and the terminal.

## 1. Rules every source keeps

1. **Runs as the user, never as root**, and never through Kram's helper. A privilege the system needs is its own
   tool's business (polkit through `flatpak-system-helper`, fwupd's daemon).
2. **Only what was asked.** `check` and `cleanup-scan` change nothing on the system. `apply` and `cleanup` touch only
   the ids they were given.
3. **Obeys its settings and the context.** It reads its settings file itself on every run (§4) and does not use the
   network when the request says so (§5).
4. **stdout is the protocol, stderr is a log.** Nothing else is written to stdout. Kram shows stderr in the progress
   log and keeps the last run's stderr for bug reports.
5. **Survives being stopped.** SIGTERM (Cancel) must leave the system consistent, as the underlying tool does on
   Ctrl+C. After 10 s Kram sends SIGKILL. A source installs its SIGTERM handler before anything slow (a Python
   source: before `import gi`); a process that dies of the SIGTERM Kram sent is reported as cancelled, not as a
   crash. Cancelling must not turn into success: a source answers `cancelled` (or the items done so far) when it
   was stopped, even if its tool reported the run as finished.

## 2. Manifest

`/usr/share/kram/sources/<id>.toml`. `<id>` is `[a-z][a-z0-9-]*` and equals the file name. Kram reads every
manifest at start-up and in the settings window; a manifest that does not parse or validate is listed as
"incompatible" with the reason, never run.

```toml
id = "flatpak"
name = "Flatpak"                       # English; translated through `gettext_domain`
description = "Apps and runtimes from Flatpak remotes such as Flathub."
icon = "flatpak-discover"              # freedesktop icon names, first one the theme has wins
icon_fallback = ["application-x-flatpak", "package-x-generic"]
exec = "/usr/libexec/kram/sources/flatpak"
protocol = 1                           # the major version this source speaks
package = "kram-source-flatpak"        # the RPM that brings it (Mark for Installation when it is missing)
gettext_domain = "kram-source-flatpak"   # its own catalog: name, description, column and setting titles
network = true                         # check/apply need the network: off by default, honours "metered" (§5)
commands = ["check", "apply", "cleanup-scan", "cleanup"]   # "check" and "apply" are required
watch = ["/var/lib/flatpak/.changed", "~/.local/share/flatpak/.changed"]   # a change here means "check again"

[[columns]]                            # after the three fixed ones: name, installed version, new version
id = "branch"
title = "Branch"
type = "text"

[[columns]]
id = "installation"
title = "Installation"
type = "enum"
values = { system = "System", user = "User" }

[[columns]]
id = "download"
title = "Download"
type = "bytes"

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

- **Column types**: `text`, `version` (compared with rpm's `rpmvercmp` rules, which sort Flatpak and fwupd versions
  sensibly), `bytes` (an integer), `date` (ISO 8601 date or date-time), `enum` (a key from `values`), `bool`. The
  front end formats and sorts by type; a source never sends formatted text for a typed column.
- **Setting types**: `bool`, `int` (`min`, `max`, `suffix`), `choice` (`values = { key = "Title" }`), `text`. Every
  setting has a `default`. Three settings exist for every source and are **not** declared: `enabled`, `tray`
  (counted in the tray icon) and `background` (checked in the background, or only when the user reloads); Kram reads
  those itself.
- **More setting types** (added in 1.1, see §7):
  - `folders`: a list of folders, each with its own "recursive" box. The default and the value in `settings_file` are
    an array of tables, `[{ path = "~/Applications", recursive = false }]`; `~` stands for the home folder and the
    source expands it. The front end adds a folder through the desktop's folder chooser (typed in the terminal),
    removes one, and toggles its box; the same path is not listed twice.
  - `secret`: a token or a password. Its `default` is `""`. The value is **never** written to `settings_file`: Kram
    keeps it in the desktop's Secret Service and gives it to the source in the request (§3, §4). The front end shows
    a hidden entry with a Show button, where the value is kept, and Forget.
- **Keys every setting may have** (1.1):
  - `help`: one line shown under the field, translated like the title.
  - `required` (bool, default false): an empty value (`""`, no folders, no secret) means the source cannot work yet.
    Kram then does not run it, neither in the background nor on Reload: it shows the source as *needs setup* with
    Configure…, which opens the source's settings page.
  - `link = { title = "Create a token…", url = "https://…" }`: a button beside the field that opens the page in the
    browser (in the terminal: the address, to copy). Only `https` addresses; `title` is translated.
- `about` (1.1): how the source works, shown on its settings page under the common fields: as whom it runs, what
  it reads, what the user can do by hand (the commands to run). Plain text; paragraphs are separated by an empty
  line. Translated like `description`.
- `[[links]]` (1.1), each `{ title = "Flathub", url = "https://flathub.org" }`: named web pages under `about`, such
  as the project's site and where the source's data comes from, to credit it. Only `https` addresses; `title` is
  translated. The front end opens them in the browser (in the terminal: the addresses, to copy).
- `background_check` (bool, default true): the default of the `background` setting. A source whose check is slow or
  heavy on the network for little gain (pip, npm, go: a request per package) sets it false: it is then checked only
  on Reload or with Check for … Updates, and the tray shows nothing for it rather than a count that is not fresh.
- **Translations**: Kram translates the manifest's texts through `gettext_domain`, looked up in
  `/usr/share/locale/<lang>/LC_MESSAGES/<domain>.mo`; every source has its own domain, `kram-source-<id>` for those
  in Kram's repository. The program translates its own messages (errors, notes, warnings) in the language of the
  request's environment (§3).
- Unknown keys are ignored (a newer manifest on an older Kram), unknown column or setting *types* make the manifest
  incompatible.

## 3. Running a command

Kram runs `exec <command>` with a fresh process per command, in a session of its own (a Ctrl+C in Kram's terminal
does not reach it), the working directory `$HOME`, the user's environment plus `LANGUAGE` set to Kram's language
when Kram runs translated, and stdin holding **one** JSON object, the request, closed after it.
The program answers on stdout with JSON lines, one object per line, UTF-8. The last line is the result:
`{"type": "result", ...}` or `{"type": "error", ...}`; anything before it is an event. Exit status 0 with a result,
non-zero with an error. How Kram reads the end of a run:

- no result and no error: "the source crashed", with its stderr; a result with a non-zero exit status is a crash too;
- a line that is not a JSON object with a `type`, or any line after the result: the source broke the protocol; Kram
  stops it (SIGTERM, then SIGKILL) and reports it;
- stopped by Cancel: `cancelled`, also when the process died of Kram's SIGTERM; a result given after the SIGTERM is
  kept as the part done before Cancel;
- stopped because it took too long (Kram's timeout): `timeout`, also when it answered the SIGTERM with the
  `cancelled` error.

`exec` is absolute in an installed manifest; a relative one is taken from the manifest's folder (development and
tests).

Every request carries:

```json
{
  "protocol": 1,
  "command": "check",
  "kram_version": "0.18.0",
  "settings_file": "/home/u/.config/kram/sources/flatpak.toml",
  "state_dir": "/home/u/.local/state/kram/sources/flatpak",
  "context": {"trigger": "timer", "network": true, "metered": false, "interactive": false}
}
```

- `protocol`: the version Kram speaks. A source that does not speak it answers `{"type": "error", "code":
  "protocol"}`. Kram never runs a source whose manifest `protocol` is outside its own range.
- `state_dir`: the source's own place for caches and the time of its last check (created by Kram).
- `context.trigger`: `timer` (the background check), `watch` (a watched file changed), `user` (Reload in Kram, the
  window opened), `apply`.
- `context.interactive`: a person is waiting for the answer (Kram's window). A source may then show nothing
  itself, but its tool may ask for a password through polkit.
- `secrets` (1.1): `{"<setting id>": "<value>", …}`, only the `secret` settings that have a value; the key is absent
  when the user has not given one. It travels only on stdin: never in the arguments, the environment or a file. The
  source never writes a secret to stdout, stderr or `state_dir`.

## 4. Settings

Kram writes `settings_file` (TOML, the manifest's setting ids, plus `enabled`, `tray` and `background`) from its
settings window;
the source reads it on every run and falls back to the manifest's defaults for a missing key or a missing file.
The source never writes it.

**Secrets** (1.1) are not in `settings_file`. Kram stores each in the Secret Service through libsecret (KWallet and
GNOME Keyring both provide it), labelled "Kram: <source name> – <setting title>", with the attributes
`application = "kram"`, `source = <id>`, `setting = <setting id>`. Where no Secret Service answers (a terminal over
ssh), Kram asks first, then keeps it in `~/.config/kram/secrets.toml` with mode 600, and says so beside the field.
Forget removes it from wherever it is. Turning a source off keeps its secrets; removing the source's package cannot
reach the user's keyring, which the source's guide says.

## 5. Network

`context.network` false means: do not touch the network, answer from what is cached (and say so with `"cached":
true`). Kram sets it false when there is no connection, and for a background run (`timer`, `watch`) also when the
source's `skip_metered` setting is on and NetworkManager reports a metered connection (`context.metered`). Reload
(`trigger = "user"`) is the user's own request: it ignores `skip_metered`. A source that is off, or whose
`background` setting is off, is not run in the background at all. The *interval* is the source's own business: on
`trigger = "timer"` it compares its last check in `state_dir` with `interval_hours` and answers from its cache when
the time has not come (`"cached": true`). On `trigger = "user"` it checks for real when the network is allowed.

## 6. Commands

### `check` (required)

```json
{"type": "result", "checked_at": "2026-12-03T10:15:00Z", "cached": false,
 "items": [
   {"id": "system/app/org.audacityteam.Audacity/x86_64/stable",
    "name": "Audacity", "installed": "3.7.8", "available": "3.7.9",
    "severity": "low",
    "icon": "org.audacityteam.Audacity",
    "fields": {"branch": "stable", "installation": "system", "download": 41943040},
    "note": ""}
 ]}
```

- Events (1.1): `{"type": "log", "text": "…"}`, translated lines about what the check is doing. Kram's Reload
  checks the sources in its progress window after the repositories and shows them in its details, then the number
  of updates; a background check ignores them. A source says what helps the user see what it does: one line will
  do for a single tool asked once (Flatpak); a source that looks for each file says what it found and where
  (AppImage: the file, where it is published, what GitHub answered). Indent the lines about one thing under it.
- `id` is opaque to Kram and stable between `check` and `apply`.
- `severity`: `high` (security), `medium` (bug fixes), `low` (anything else, the default). The tray takes the
  highest of all sources.
- `installed`/`available` are display strings; an empty `installed` means "new, pulled in by an update" (a runtime).
- `note`: one line shown under the row (end of life, a rebase to another id, a restart needed).
- `url` (1.1, optional): an `https` page about the update (its release notes); the row's menu offers Open Web Page.
- The result may carry `"warnings": ["…"]`, translated lines shown with the source's entry: part of the answer is
  missing (Flatpak: a remote with no cached data while `network` is false), so "no updates" would be a lie.
- An `item` may carry `"requires": ["<id>", …]`: marking it marks those too (a runtime an app update needs).
- An `item` may carry `"shadows": ["<rpm name>", …]`: what it installs takes precedence over these system packages
  for the user (a `pip install --user` module over `python3-…`, an npm or Go binary in `~/.local/bin` or `~/go/bin`
  before `/usr/bin`). Kram shows a warning on the row, naming the packages it finds installed: updating it may change
  how programs from dnf behave. Sources of such per-user package managers list only what the user installed
  (`~/.local`, the user's prefix), never the system's.

### `apply` (required)

Request adds `"ids": [...]`. Events:

```json
{"type": "progress", "id": "…", "stage": "download", "done": 1048576, "total": 41943040}
{"type": "progress", "id": "…", "stage": "install"}
{"type": "item", "id": "…", "ok": true}
{"type": "item", "id": "…", "ok": false, "message": "No space left on device"}
{"type": "log", "text": "Updating org.audacityteam.Audacity…"}
{"type": "row", "id": "org.kde.Platform/6.9", "text": "org.kde.Platform 6.9", "state": "running", "done": 1048576, "total": 912261120}
{"type": "row", "id": "org.kde.Platform/6.9", "text": "Installed org.kde.Platform 6.9", "state": "done", "total": 912261120}
```

An item needs no more than its `progress` and `item` events: Kram makes them one line of its log, with the size and the
percentage, updated in place. A `row` (1.2) is such a line for work that is **not** an item: a runtime an update
pulls, a step that takes long.

- `id` is the row's own, in a namespace apart from the items'; the same `id` again replaces what the row said. It
  lasts for the run of the command.
- `text` is one translated line. While something downloads it is best its name alone, as for packages.
- `state`: `running`, `done`, `failed`, `warning` or `skipped`. `failed` and `warning` open the log.
- `done`/`total` are bytes, as in `progress`: both give a percentage, `done` alone only the amount; leave both out
  for work whose size is not known, and for a finished row give `total`.
- Rows still `running` when the command ends are closed by Kram: as `done` after a result, else as `skipped`.
- A row does not move the bar, which counts the items. `check` and `cleanup` may send rows too.

The result: `{"type": "result", "ok": 3, "failed": 1}`. One failed item does not stop the others unless the
underlying tool stops by itself. `stage` is `download`, `install`, `verify` or `other`; `done`/`total` are bytes or
absent.

### `cleanup-scan` (optional)

```json
{"type": "result", "items": [
   {"id": "unused/runtime/org.kde.Platform/x86_64/5.15-24.08", "title": "KDE Platform 5.15-24.08",
    "detail": "A runtime no installed app uses.", "size": 912261120,
    "safety": "safe"},
   {"id": "data/com.valvesoftware.Steam", "title": "Data of Steam (removed)",
    "detail": "~/.var/app/com.valvesoftware.Steam", "size": 342884352,
    "safety": "review"}
 ]}
```

`safety`: `safe` (checked by default in the Cleanup dialog), `review` (unchecked: may still be wanted, e.g. data of
a removed app), `info` (shown, never removable: an end-of-life runtime still in use).

### `cleanup` (optional)

Request adds `"ids"`; events and result as `apply`.

### Errors

`{"type": "error", "code": "…", "message": "…"}`, the message translated. Codes: `protocol`, `unavailable` (the
tool is not installed or not running: `flatpak` missing, fwupd's daemon not reachable), `network`, `denied` (polkit
refused), `busy` (another program holds the tool's lock: try later), `cancelled`, `internal`, and from 1.1 `auth`
(a credential from the settings was refused, such as a revoked token).

An error may carry (1.1) `"setting": "<setting id>"`, the setting to fix: Kram offers Settings…, which opens the
source's page at that field (always for `auth`); and `"url": "https://…"`, a page that explains or fixes it: Kram
offers Open Web Page. Kram never opens either by itself.

## 7. Versions

Within a major version only *additions* are allowed: new optional request fields, result fields, event types,
commands (announced in `commands`). Both sides ignore what they do not know. Removing or changing the meaning of a
field is a new major version; Kram then accepts a range (`1..2`) for at least one release.

A new setting or column *type* is an addition too, but an older Kram lists a manifest that uses it as incompatible
(§2): a source that needs one requires the Kram that knows it in its package (`Requires: kram-common >= …`).

| Minor | Kram | Added |
|---|---|---|
| 1.0 | 0.18.0 | everything above that is not marked |
| 1.1 | 0.19.0 | setting types `folders` and `secret`; setting keys `help`, `required`, `link`; manifest keys `about` and `links`; `log` events of `check`; request field `secrets`; item field `url`; error code `auth`; error fields `setting` and `url` |
| 1.2 | next | `row` events; an older Kram ignores them |

## 8. Conformance

`python3 -m kram.sources.conformance <manifest>` runs a source against this document without changing the system:
the manifest validates; `check` with `network: false` answers within 30 s with a valid result and stable ids (run
twice); every column and field matches its type; an unknown request field is ignored; `protocol: 99` gives the
`protocol` error; SIGTERM during `check` ends the process within 10 s; nothing but JSON on stdout; a made-up value
of every `secret` setting, passed in `secrets`, appears nowhere in stdout, stderr or `state_dir`. `apply` and
`cleanup` are checked only with `--destructive` in a container.
