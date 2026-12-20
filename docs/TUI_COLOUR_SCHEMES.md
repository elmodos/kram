# kram-tui colour scheme files: design

Status: proposal (2026-12-09), nothing implemented. It replaces the sketch of 2026-11-30 (a file with the fields of
`palette._theme()`), which could not say what the Turbo work showed a scheme has to say.

Goal: a colour scheme is a data file, read at start (or when picked), from which the app builds the Textual theme, the
CSS and the role styles. The built-in schemes become such files too, so there is one path and nothing a scheme can do
that a user's file cannot. Today a scheme is a `Theme` in `kram/tui/palette.py` plus rules in `SCHEME_CSS` plus a
`GreyFilter`; Turbo needed all three.

## 1. What Turbo showed

1. **One colour per role is not enough.** Roles (`muted`, `key`, `header` ...) are one set for the whole app, made for
   the window. The same text on a grey dialog or menu has to be another colour (Borland maps a control's colour by
   what holds it: view palette → window or dialog palette → application palette). `GreyFilter` fakes that by
   rewriting light text on grey after the fact. A scheme file has to say it: **every surface carries its own full set
   of role styles**, written out (decided 2026-12-09: no remapping, no filter).
2. **A surface is more than a background.** A dialog is a background, text, frame, frame title, hint line, fields,
   scrolled areas with a frame of their own, scrollbars, buttons, checks and inputs: about 25 values that belong
   together. Today most of them are set widget by widget (`.dialog Input`, `.dialog Table`, `#log`, `#keys-list` ...
   each with its own `$surface` or `$background`).
3. **16 colours and high colour are one design.** Turbo 16 and Turbo (Tango dark) differ by 16 values only. A scheme
   says its look in the names of the 16 colours, and a high-colour file may give those names values (`[palette]`).
   Files do **not** extend one another (decided 2026-12-09): the second Turbo is a copy of the first with `kind` and
   `[palette]` changed, and a test can check that the two stay in step.
4. **Focus changes more than the frame.** An active panel may want another background; today only the frame and its
   title change.
5. **16 colours have rules of their own** (no blending, no transparency, bold may brighten a colour). The generator
   knows them (the `App:ansi` rules); a scheme author must not have to.

## 2. Format

**TOML** (decided 2026-12-09): `tomllib` is in the standard library and the sources' manifests already use it, so no
new dependency. TOML has no references, so the format has its own, resolved by a few lines of the loader before
validation: a `[constants]` table of named values, used anywhere as the string `"$name"` (a whole value, or a part of
a style: `"$ink;$grey;bold"`). A constant may use another constant defined above it; a name that is not defined, or a
cycle, refuses the file. The code sees plain values. Built-in schemes ship as files in the package
(`kram/tui/schemes/*.toml`), a user's in `~/.config/kram/tui-schemes/*.toml`.

Shaped after Midnight Commander's skins (a section per part of the screen, one style per line):

* A **style** is a string `"fg;bg;attributes"` (decided 2026-12-09: strings, not tables). Any part may be empty or `default`: that is **the terminal's own**
  (see §4); attributes are a comma list of `bold dim italic underline reverse strike`.
  `"black;green"`, `"red"`, `"white;;bold"`, `";blue"`.
* A **colour** is one of the 16 names or `#rrggbb`. The 16 names are Midnight Commander's, which are Turbo Vision's
  too: `black red green brown blue magenta cyan lightgray gray brightred brightgreen yellow brightblue brightmagenta
  brightcyan white`. A truecolor scheme may carry a `[palette]` table that gives them values; those it does not give are the
  terminal's own.
* **Sections** are the surfaces and widget groups of §3. `text` in a section is the surface's own text and
  background; every other key is an element of that surface. **A file is complete in itself:** no inheritance between
  files, between sections, or from one key to another (a `$name` is a copy made while the file is read, not an
  inheritance: the file still says every value). A key not given is the terminal's own colours (§4).
* **Every surface that draws roles carries all of them** (`muted rule key header cursor cursor-blurred current
  installed upgradable ok marked info danger badge shortcut`): the window (`core`), the bars, each dialog kind, the
  menu. There is no table that turns one surface's colours into another's.
* A style with both colours and `reverse` (`"white;black;bold,reverse"`) shows them swapped; with `NO_COLOR` the lists
  Kram draws itself keep the reverse video. In the lists Textual draws (menu, popups, choice lists) Textual loses
  `reverse`, so the template writes the swapped colours there, without `bold`: terminals draw bold black in grey.
* `kind = "ansi"`: only the 16 names and `default` are allowed (the terminal's own palette); `kind = "truecolor"`: anything.

### A scheme in full (shortened: Turbo, 16 colours)

```toml
[scheme]
format = 1
name = "Turbo"
kind = "ansi"
dark = true

[constants]                              # named values, used as "$name"
grey_text   = "black;lightgray"
hot_key     = "red"
selected    = "black;green"
disabled    = "gray;lightgray"
frame_black = "black;lightgray"

[core]                                   # the window: white on blue
text = "white;blue"
muted = "lightgray;blue"
key = "yellow;blue;bold"
header = "white;blue;bold"
danger = "brightred;blue;bold"
cursor = "$selected"
# ... every other role

[dialog]                                 # grey: every role written for grey, nothing is remapped
text = "$grey_text"
frame = "white;lightgray"
title = "black;lightgray"
muted = "gray;lightgray"                 # what GreyFilter used to make of lightgray
key = "red;lightgray;bold"               # ... of yellow
header = "black;lightgray;bold"          # ... of white
danger = "red;lightgray;bold"            # ... of brightred
installed = "green;lightgray"            # ... of brightgreen
info = "blue;lightgray;bold"             # ... of brightcyan
cursor = "$selected"
# ... every other role, then the elements: area, area-frame, scrollbar-*

[menu]
text = "$grey_text"
frame = "$frame_black"
item = "$grey_text"
item-disabled = "$disabled"
item-selected = "$selected"
shortcut = "$hot_key"
shortcut-selected = "red;green"
# ... roles, separator, status

[controls]
button = "$selected"
button-focus = "white;green;bold"
input = "white;blue"
# ...
```

A file of 16 colours repeats the grey values in `dialog`, `menu` and `settings`; the constants keep each written once.

### The same look in high colour: Turbo (Tango dark)

The file above with `kind = "truecolor"` and a palette; nothing else differs (a test can check that):

```toml
[palette]
black = "#2E3436"
red = "#CC0000"
green = "#4E9A06"
brown = "#C4A000"
blue = "#3465A4"
# ... the other 11 names
```

## 3. The settings, extracted from today's CSS and roles

Section by section, with where each is set now. `*` is a value that exists today only as a shared default and would
become a real setting.

### core: the window

| Key | Meaning | Today |
|---|---|---|
| `text` | text and background of the window and of every panel's body | `Screen`, `$foreground`/`$background`; `PackageTable`, `EntryList`, `DetailsBody`, `FilterLine` repeat `$background` |
| `muted`, `rule`, `header` | counts, versions, hint words; separators; list and table headers | roles `muted`, `rule`, `header` |
| `key` | hot keys in hints | role `key` |
| `cursor`, `cursor-blurred` | the cursor row with and without the focus | roles; `$block-cursor-*` |
| `current` | the current tab and search mode | role `current` |
| `tint-marked`, `tint-danger` | a marked row's background (high colour only) | roles `tint-*` |
| `installed`, `upgradable`, `ok`, `info`, `marked`, `danger` | status glyphs and text | roles of the same names |
| `scrollbar-track`, `scrollbar-thumb`, `scrollbar-thumb-hover`, `scrollbar-thumb-active` | scrollbars | the `*` rule in `CSS` |
| `shadow-type`, `shadow` | the kind of shadow a dialog and a menu throw (`none`, `drop`, `dim`) and its style (§4) | none; `ModalScreen { background: $background 50% }` dims the whole window |

### bars: top line and footer

| Key | Meaning | Today |
|---|---|---|
| `text` | text and background | `#top`, `KeyFooter`; Turbo's `SCHEME_CSS` |
| `muted`, `key`, `info`, `marked`, `danger` | roles drawn on the bar | `BAR_ROLES`, `role--bar-*` |
| `root` | the ROOT badge, background and text | `role--bar-badge`, role `badge` |
| `separator`* | the rule between the top line's counts | role `rule` |

### panel: sidebar, packages, details

Every panel is a surface of its own, as a dialog is (decided 2026-12-09: full per-panel colours). `[panel]` is only a
convenience for writing the three alike (with the `$name` constants of §2; it is **not** inheritance: a file that
has `[panel.sidebar]` but no `[panel]` is complete, and a panel with no section has the terminal's own colours).
Each of `[panel.sidebar]`, `[panel.packages]`, `[panel.details]` carries the same keys, **all the roles included**
(§2), and each may be written differently:

| Key | Meaning | Today |
|---|---|---|
| `text` | the panel's text and background while it does **not** have the focus | `.panel { background: $background }` |
| `text-focus` | the same while it has the focus (`:focus-within`) | the same as unfocused |
| `muted`, `key`, `header`, `cursor`, ... (all the roles) | roles drawn in this panel | roles, one set for all |
| `cursor-blurred` | the cursor row of an unfocused panel | role `cursor-blurred` |
| `frame`, `frame-focus` | the frame | `.panel`, `.panel:focus-within` |
| `title`, `title-focus`, `title-search` | the frame's title; with a background it is a chip, and the current detail tab looks the same | `border-title-*` rules; `.panel.searching` |
| `hint`, `hint-focus`, `hint-key` | the hints in the bottom border, without and with the focus; not given, the title's (`title`, `title-focus`) | `border-subtitle-*`, role `key` |
| `scrollbar-track`, `scrollbar-thumb` | the panel's scrollbar | the `*` rule |

Roles for the focused panel: `*-focus` variants exist only for `text`, `frame`, `title` and `hint`; if a scheme wants a role to
differ with focus it uses `cursor` (focused) against `cursor-blurred`. (A full second set of roles for the focused
panel is possible, but doubles the keys for little: not in format 1.)

Before this can be a setting: the widgets inside a panel (`PackageTable`, `EntryList`, `DetailsBody`, `FilterLine`)
set `$background` themselves and must become transparent, the roles must resolve per panel (`role(name, surface)`
with a panel as a surface), and `:focus-within` has to carry the background.

### dialog: every `.dialog` window

| Key | Meaning | Today |
|---|---|---|
| `text`* | text and background of the whole dialog | none: each widget in it sets `$surface` or `$background` (`Input`, `Table`, `History`, `#log`, `#apply-scroll`, `#keys-list`, `#diff-scroll`, `#whats-new-scroll`) |
| `frame`, `title`, `hint`, `hint-key` | frame, its title, the keys in its bottom border | `.window` |
| `heading`, `note` | heading lines, quiet text | `.heading`, `.note` |
| `input`, `check`, `check-focus` | the fields, and the checks, radios, choices and steppers (a cluster) of this surface | `.dialog Input`, `.dialog CheckBox` ... |
| `area`, `area-frame`, `area-frame-focus` | a scrolled area in a dialog | `#log`, `#apply-scroll` rules |
| `scrollbar-*` | scrollbars on this surface | `*` rule |
| `muted`, `key`, `header` ... (all the roles) | the roles' colours on this surface (§2) | `GreyFilter` (`ON_GREY`) |

### menu: the Menu window, popup menus, choice lists

| Key | Meaning | Today |
|---|---|---|
| `text`, `frame`, `title` | window | `.menu`, `PopupMenu > OptionList.window`, `ChoiceList > ...` |
| `item`, `item-disabled`, `item-selected` | entries | `.option-list--option*` |
| `shortcut`, `shortcut-selected` | the key at the right of an entry | role `shortcut` |
| `separator`, `status` | the rule between groups; the help line under the menu | `.option-list--separator`, `#menu-status` |

### settings: the Preferences window

| Key | Meaning | Today |
|---|---|---|
| `text`, `frame`, `title` | the window | `SettingsScreen #settings-box` |
| `pane-body`*, `pane-frame`, `pane-frame-focus`, `pane-title`, `pane-title-focus` | the page list and the page | `#pages`, `#page` rules |
| `note`, `heading` | quiet text, group headings | `.note`, `.text`, `.heading` |

### controls

| Key | Meaning | Today |
|---|---|---|
| `button`, `button-default`, `button-danger`, `button-disabled`, `button-focus` | `Button`, `.-primary`, `.-error`, `.-off`, `:focus` | `Button` rules |
| `check`, `check-focus`, `check-mark`* | `CheckBox`, `Radio`, `Disclosure` | `CheckBox`, `Radio`, `Disclosure` |
| `choice`, `choice-focus` | `Choice`, `Stepper` | `Choice`, `Stepper` (`$panel`) |
| `input`, `input-focus`, `input-placeholder`, `input-cursor`, `input-selection` | `Input`, `FilterLine` | `Input` rules, `$input-*` |
| `link`, `link-focus` | `LinkLine`, links in documents | `LinkLine`, role `info` |
| `progress-bar`, `progress-track`, `progress-text` | `ProgressBar` | `Bar > .bar--*` |

Around 120 keys in all. A scheme gives the ones it cares about; each it leaves out is the terminal's own (§4), so
the smallest useful file is a few lines and a complete one is long.

## 4. Missing values: the terminal's own

No inheritance, no derivation (decided 2026-12-09). Every element is its own key; what a file does not say, the
terminal supplies:

* a missing or empty **fg** is the terminal's own text colour (`default`);
* a missing or empty **bg** draws nothing of its own: what is under it shows, and at the bottom of every surface is the
  terminal's own background;
* a missing **attribute** is none; so a missing `cursor` is plain text, which no one can see: a file that wants a
  visible cursor says so.

What follows from it:

* a scheme is **portable by being total**: a file that names the colours it needs for a part of the screen gets
  exactly those there, and nothing leaks in from another file or another section;
* an element laid over a surface with a background (`item` on a menu's grey) must name its fg: an empty one is the
  terminal's text colour, which may vanish on that background. `--check-scheme` warns about each such element;
* the **theme variables Textual itself needs** (`$primary`, `$error`, `$accent` ...) are taken from the elements that
  use them (`danger` gives `$error`); one with no element is `ansi_default`. Nothing in the generated CSS blends
  colours with transparency any more (`$foreground 30%`): a blend cannot be computed against the terminal's own
  colours, and 16 colours cannot show one at all;
* the ANSI rules (opaque fills, no transparency) are the generator's, for every kind of scheme alike.

**No `remap`, no filter** (decided 2026-12-09). A surface lists its own colour for every role (§2); the grey dialog's
`muted: "gray;lightgray"` is written where `GreyFilter` computed it. The file is longer, and every value is visible
and checkable (`--check-scheme` computes the contrast of each role on its surface). Implementing it needs the roles to
be resolved per surface: `role(name, surface)` for every place that draws roles (a dialog, a menu, a bar, a panel);
`GreyFilter` stays only until every place knows its surface, and is then removed.

**Shadow instead of dimming.** Turbo Vision does not blend: a window throws a shadow, 2 columns to the right and 1 row
down. The scheme says which kind (decided 2026-12-09), in `[dialog]` and `[menu]` (and `[settings]`):

```toml
shadow-type = "drop"                     # none | drop | dim
shadow = "lightgray;black"               # the style of a drop shadow; ignored by none and dim
shadow-dim = 50                          # the blend of dim, in percent; missing = 50; ignored by none and drop
```

| Type | Truecolor scheme | 16-colour scheme (`kind = "ansi"`) |
|---|---|---|
| `none` | no shadow; the window under a modal is not touched | the same |
| `drop` | the cells under the shadow are repainted with `shadow`, keeping their characters (Borland: light grey on black) | the same |
| `dim` | the cells under the shadow, **and the whole window under a modal**, are blended towards black by `shadow-dim` (0–100, a percentage written in the file; **missing = 50**) | cannot blend: **works as `drop`** with `shadow` |

So a 16-colour scheme can write either `drop` or `dim` and gets a drop shadow; the blending is for truecolor only, and
it is the only case in which the window under a dialog is dimmed (`shadow-type = "dim"`). A missing `shadow-type` is
`none`. A truecolor scheme may use any type. Textual draws no shadows itself: it needs a widget or a `LineFilter` that
knows the modal's region and repaints those cells; it is the one part of the design that is new code, not a refactor.

## 5. From a file to Textual

```
file ──parse──> validate ──resolve──> Scheme (every element: fg, bg, attrs)
                                         ├─> Theme: the standard variables ($background, $foreground, $primary ...) and
                                         │          $block-cursor-*, from core / controls
                                         ├─> variables: $k-<section>-<key>-fg / -bg for every element
                                         ├─> CSS: one template for every scheme, written with those variables
                                         └─> role styles: the Palette component classes, from the same variables
```

* **One CSS template.** `SCHEME_CSS` is already written with variables (`$tv-grey` ...) for the two Turbo schemes; the
  template is that, for every element. The `App:ansi` rules move into the generator: a `kind = "ansi"` scheme gets
  opaque fills and no blended colours by construction, not by a second set of rules to keep in step.
* **Built-ins are files, each complete.** The 16 schemes of today become 16 files, written out in full; the snapshot tests (`tests/snapshots/tui/`) must
  not change by one cell during that step: it is the proof that the generator says what the code said.
* **Roles.** `role(name)` keeps its contract; its source becomes the resolved table.
* **Validation, at load:** unknown section or key → warning, ignored; unknown colour or a hex in an `ansi` scheme →
  the scheme is refused, the message naming the key (`dialog.muted`; a TOML syntax error has its own line); contrast below 3:1 for an element's text on its background, and an
  element with no fg over a surface with a background → warning (a check mode, `kram-tui --check-scheme FILE`,
  prints all of them). A refused or missing scheme falls back to the
  default scheme (`kram-terminal`), as a saved scheme whose file is gone does today. A `[textual]` variable is
  passed to Textual as written: the file is refused when Textual's CSS (the default CSS of the widgets kram-tui has
  and the app's own) cannot be parsed with it, the variable named; if the CSS still fails as the scheme is applied, the
  scheme before stays (the default one at the start) and the top line says so.
* **Not themable:** glyphs and borders' shapes (`glyphs.py`), widths, the terminal's own
  bold-brightening (documented, so that a scheme author knows `bold` on `black` may come out grey).

## 6. Where files live and how they are chosen

* Built-in: `kram/tui/schemes/<id>.toml`, installed under the package.
* User: `~/.config/kram/tui-schemes/<id>.toml` (and `/usr/share/kram/tui-schemes/` for a distribution's); an id is the
  file's name; a user's file of a built-in's id replaces it.
* The saved scheme (`tui/scheme`) is the id. Settings → Appearance → Colour scheme lists the built-ins, then the user's
  files by their `name`; the list is read each time the window opens (no watching of the directory). A scheme of the
  user's own folder is marked `*` before its name (one that replaces a built-in too, named as its file says), a file
  that cannot be used `!`; the system's schemes (built-ins, a distribution's folder) have a blank there.
* The file's `[scheme]` keys: `format` (1; a newer one is refused), `name`, `kind`, `dark`, `description`, `author`, `bold`, `underline`.
  `bold = false` or `underline = false` (both true by default) draws nothing bold or underlined in that scheme: not
  what a style says, nor the headings and names the code makes bold itself. With `NO_COLOR` they are ignored.

* **No file watching** (decided 2026-12-09). A scheme is read once and kept in memory. It is read again when it is
  chosen: in Settings → Colour scheme the file is read when its row is highlighted (to preview it), so choosing
  another scheme and then the old one reads the file anew; or by restarting kram-tui. On a failed read the previous
  scheme stays and the error (with its line) is shown in the status line or the dialog. Applying a scheme must be
  callable at any time from one function; today it is, for picking a scheme.

## 7. Order of work

Catalogue it in `kram/app/parity.py` first (TUI only: the GUIs have their own themes), then:

1. **The model, no file yet.** A `Scheme` of elements, none derived from another; the 16 built-ins written as Python
   data in it, in full; the CSS template and role styles generated from it. Acceptance: every TUI snapshot unchanged.
2. **Panels and dialogs as one setting each** (the widgets that set `$background` themselves become transparent), so
   that `dialog.text`, `panel.body` and the per-panel focus background exist. Acceptance: the same.
3. **The files.** TOML loader with the `$name` constants, validation, the built-ins moved to files, `--check-scheme`. Acceptance: the same, plus the
   tests of §5's validation.
4. **`role(name, surface)`** and the per-surface role sets, then `GreyFilter` removed. **The shadow** (Turbo Vision's
   style) can go here or on its own.
5. **User files** in Settings (read when the row is highlighted), the fallback, the documentation of the keys (this file becomes the reference).

Steps 1 and 2 are refactors that can be released alone and are worth it for the code even if the files never come.

## 7a. Status

Done (uncommitted, worktree `turbo-scheme`):

* Step 1 in part: the parser, validator and `check()` (`kram/tui/scheme.py`); Turbo and Turbo (Tango dark) as files
  (`kram/tui/schemes/*.toml`, package data); the CSS template (`kram/tui/scheme_css.py`), which says from `turbo.toml`
  the rules `SCHEME_CSS` held before.
* Step 2 for panels: `panel.sidebar`, `panel.packages` and `panel.details` are surfaces of their own in the CSS (rules by
  id: the frame and the title in both states, the title of a search, the body in both states). The body is carried by
  the panel; `PackageTable`, `EntryList` and `DetailsBody` are transparent in Turbo. A scheme may write the three
  differently (a test does). Dialogs: the lists' background is `dialog.text` (a table) or `dialog.area` (a scrolled
  area), the menu's lists are `menu.*`.
* One visible change, intended: in Turbo (Tango dark) the focused panel's title and the hints in its border are white, as in
  the 16-colour Turbo, instead of light grey (an app rule used to beat the scheme's in 16 colours only).

* The theme: `kram/tui/scheme_theme.py` makes the Textual `Theme` of a scheme from its elements.
* `role(name, surface)`: the roles are keyed by surface (core, bars, dialog, menu, settings, panels); a widget's surface
  is found from its ancestors (`surface_of`), and `dialog_role`/`menu_role`/`settings_role` serve code that draws before
  it is mounted. `GreyFilter` is gone: the dark text on grey is written in the file for each surface.
* The shadow (`kram/tui/shadow.py`): `shadow-type`/`shadow` per surface; a drop shadow is drawn over the screen under a
  modal, two columns right and one row down from the second row, following the dialog when it resizes; `dim` in a truecolor
  scheme is the translucent background of the modal screen, `shadow-dim` percent (50 if missing); 16-colour `dim` = `drop`.

* All 16 schemes are files (`kram/tui/schemes/<id>.toml`) and every file is complete: roles and elements for the
  window, bars, three panels, dialog, menu, settings and controls. One template generates the CSS of every scheme
  (class `-<theme name>`); the surfaces' roles come from the files for all of them. The 14 were first written from the
  old themes by a script, then given their sections by a second one (a high-colour scheme: text on `surface` in
  dialogs, menus and settings, `panel` in bars, `shadow-type = "dim"` as the old 50% dimming; Default 16 colors and Console:
  the terminal's own colours, no shadow). `[core]` has `secondary`, `surface`, `panel`, `boost` (colours Textual's own
  widgets take), and `[textual]` holds raw theme variables.
* Visible change, decided: controls (buttons, checks, choices, steppers, inputs) are flat colours from the file in every
  scheme, as in Turbo, where Textual's stock tinted buttons were drawn in the 14. The snapshots of the 10 high-colour
  lists moved by one unit in a channel; the Terminal ones of the menu, search, apply, question and progress screens
  changed with the controls.
* The rules of a scheme are generated when it is first used (`palette.scheme_css`) and are a source of their own in the
  app's stylesheet (`KramApp.use_scheme_css`), which the next scheme replaces; all 16 together would be 350 kB and 0.2 s
  of parsing at start.

* User files (`kram/tui/user_schemes.py`): `~/.config/kram/tui-schemes/<id>.toml` and `/usr/share/kram/tui-schemes/`; a file
  of a built-in's id replaces it, any other is the theme `user-<id>`, listed by its `name` after the built-ins in Settings
  (the list is read each time it is built). A file is read when its scheme is chosen, which for the Colours list is when the
  row is highlighted; so choosing another and then this one reads it anew. A file that fails (TOML syntax with its line,
  an unknown colour, a hex in an `ansi` scheme, a `truecolor` scheme without both `core.text` colours) leaves the scheme
  before in place and shows the error on the top line; a saved scheme whose file is gone or wrong starts the Default 16 colors
  scheme (the error is shown for a wrong file). Feature `SETTINGS_COLOUR_SCHEME_FILES` is done in the TUI.

* `kram-tui --check-scheme FILE.toml`: the file read as Settings reads it (`user_schemes.load`); refused → the reason
  and exit status 1; usable → its warnings (`scheme.check`: contrast under 3:1, a text with no colour over a
  background; keys that are a background only are not warned about) and a summary, exit status 0.
* The Turbo snapshots and `TUI_SPEC.md` §9.4 are updated (the look approved 2026-12-11).

Not done: the inner widgets of dialogs made transparent, a reference of the keys for scheme authors (this file is it
for now).

## 8. Decisions and open questions

Decided (2026-12-09):

1. **Colour names are Midnight Commander's** (`lightgray`, `brightred`, `brown` ...).
2. **Shadow type is the scheme's:** `none`, `drop`, `dim`; a 16-colour scheme gets a drop shadow for both `drop` and
   `dim` (§4).
3. **Light and dark are separate self-contained schemes.** `[scheme] dark = true|false` is the scheme's own claim; a
   later step may detect the terminal's background and pick (or offer) a scheme with a matching `dark`.
4. **The 50% dimming of the window under a dialog goes**, except with `shadow-type = "dim"` in a truecolor scheme.
5. **No hot reload and no file watching:** a scheme is loaded once; it is read again when chosen in Settings (on highlighting its
   row), or on restart (§6).
6. **Per-panel colours in full:** each panel has its own text, focus text, roles and frame (§3).

7. **The strength of `dim` is the scheme's own:** `shadow-dim`, a percentage in its file; a missing one falls back to 50%.
8. **Autodetect of a light or dark terminal is postponed.** The `dark` flag is kept in the metadata for it.

Open: nothing for now.
