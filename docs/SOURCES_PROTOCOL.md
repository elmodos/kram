# Update source protocol, version 1 (draft)

Status: **draft**, written 2026-12-03 before any code. It becomes binding when the first source (Flatpak) and the
conformance test are built against it; until then a change here needs no version bump. The reasons behind it are in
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
   Ctrl+C. After 10 s Kram sends SIGKILL.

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
gettext_domain = "kram"                # where name, description, column and setting titles are translated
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
  setting has a `default`. Two settings exist for every source and are **not** declared: `enabled` and `tray`
  (counted in the tray icon); Kram reads those itself.
- Unknown keys are ignored (a newer manifest on an older Kram), unknown column or setting *types* make the manifest
  incompatible.

## 3. Running a command

Kram runs `exec <command>` with a fresh process per command, the working directory `$HOME`, the user's
environment plus `LC_ALL`/`LANGUAGE` set to Kram's language, and stdin holding **one** JSON object, the request.
The program answers on stdout with JSON lines, one object per line, UTF-8. The last line is the result:
`{"type": "result", ...}` or `{"type": "error", ...}`; anything before it is an event. Exit status 0 with a result,
non-zero with an error; a process that exits without either is reported as "the source crashed" with its stderr.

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

## 4. Settings

Kram writes `settings_file` (TOML, the manifest's setting ids, plus `enabled` and `tray`) from its settings window;
the source reads it on every run and falls back to the manifest's defaults for a missing key or a missing file.
The source never writes it.

## 5. Network

`context.network` false means: do not touch the network, answer from what is cached (and say so with `"cached":
true`). Kram sets it false when the source is off, when `skip_metered` is on and NetworkManager reports a metered
connection (`context.metered`), and when there is no connection. The *interval* is the source's own business: on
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

- `id` is opaque to Kram and stable between `check` and `apply`.
- `severity`: `high` (security), `medium` (bug fixes), `low` (anything else, the default). The tray takes the
  highest of all sources.
- `installed`/`available` are display strings; an empty `installed` means "new, pulled in by an update" (a runtime).
- `note`: one line shown under the row (end of life, a rebase to another id, a restart needed).
- An `item` may carry `"requires": ["<id>", …]`: marking it marks those too (a runtime an app update needs).

### `apply` (required)

Request adds `"ids": [...]`. Events:

```json
{"type": "progress", "id": "…", "stage": "download", "done": 1048576, "total": 41943040}
{"type": "progress", "id": "…", "stage": "install"}
{"type": "item", "id": "…", "ok": true}
{"type": "item", "id": "…", "ok": false, "message": "No space left on device"}
{"type": "log", "text": "Updating org.audacityteam.Audacity…"}
```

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
refused), `busy` (another program holds the tool's lock: try later), `cancelled`, `internal`.

## 7. Versions

Within a major version only *additions* are allowed: new optional request fields, result fields, event types,
commands (announced in `commands`). Both sides ignore what they do not know. Removing or changing the meaning of a
field is a new major version; Kram then accepts a range (`1..2`) for at least one release.

## 8. Conformance

`python3 -m kram.sources.conformance <manifest>` runs a source against this document without changing the system:
the manifest validates; `check` with `network: false` answers within 30 s with a valid result and stable ids (run
twice); every column and field matches its type; an unknown request field is ignored; `protocol: 99` gives the
`protocol` error; SIGTERM during `check` ends the process within 10 s; nothing but JSON on stdout. `apply` and
`cleanup` are checked only with `--destructive` in a container.
