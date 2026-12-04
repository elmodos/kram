# Feature parity between the front ends

Kram has several front ends (`qt`, `gtk`, `tui`) over one toolkit-free layer. This page explains how the features of
each are declared and checked.

- **The catalog**, `kram/app/parity.py`, says which features exist: a name and a description for each. It does not say
  who supports them.
- **Support is declared in each front end's own sources**: a marker next to the code that implements a feature, and
  `kram/<front>/feature_parity.py` for what a marker does not cover.
- **The check**, `tests/test_parity.py`, reads both (with `tests/parity_scan.py`) and fails when a front end says
  nothing about a feature. It is static (`tokenize`, `ast`): it needs no toolkit and gives the same answer everywhere.

## The catalog

- Every feature is one name in `Feature`, sorted, and prefixed by its scope: `DIALOG_` for a dialog or window,
  `DETAILS_` for the detail tabs, `LIST_` for the package list, `MARK_` for marking, `MENU_` for menus, `SETTINGS_`
  for preferences, `SIDEBAR_` for the sidebar, `SOURCES_` for update sources, `SYSTEM_` for the desktop and the helper,
  `TRAY_` for the tray icon, `WINDOW_` for the main window. A new feature takes the prefix of its scope; a feature that fits nowhere gets a new scope, not `MISC_`.
- Every feature has a description in `DESCRIPTIONS`.
- Every action of the main window and every setting names its feature in `ACTION_FEATURES` and `SETTING_FEATURES`.

## Markers

A marker is a comment next to the code that implements a feature, in `kram/qt`, `kram/gtk` or `kram/tui`:

```python
# feature: DIALOG_APPLY_DOWNLOAD_ONLY
self.download_only = QCheckBox(_("Download packages only"))

# feature-partial: SEARCH_BAR -- a dialog at the top of the screen, not a bar in the window
class SearchDialog(ModalScreen):
```

- `feature-partial` says the front end does only part of the feature, or does it differently; the note after ` -- `
  says how. A partial marker names one feature.
- A `feature` marker may name several features, separated by commas. A feature may have several markers.
- Put the marker as close to the feature as the code allows: on the widget's line inside a constructor, not above the
  whole class.
- A marker in shared code (`kram/app`, `kram/core`) is an error: it does not show that a front end uses that code.
  Where a whole flow is shared, the marker goes on the front end's part of it (for example the method that shows its
  question). Such a marker says little by itself; the test is what proves the feature there.
- A comment that looks like a marker but does not follow the form is an error, so that a typo does not go unnoticed.

## `feature_parity.py`

Each front end has a `kram/<front>/feature_parity.py` with these dicts, `Feature → why`. It is read from the source,
not imported.

| Dict | Meaning | Marker | Test mark |
|---|---|---|---|
| `NOT_INTENDED` | deliberately absent or different | no | no |
| `PLANNED` | not built yet, but wanted; not allowed in a released front end | no | no |
| `NO_SINGLE_PLACE` | built across the whole front end, so there is no line to mark | no | yes, or `UNTESTED` |
| `UNTESTED` | built, but no marked test proves it yet | yes (or `NO_SINGLE_PLACE`) | no |

`UNTESTED` is the list of debts: write the test, mark it, and remove the entry (the check fails while both are there).
Do not add to it for a new feature without a good reason.

## Proof

A feature that is built needs a test marked for the front end, or an `UNTESTED` entry:

```python
@pytest.mark.feature(Feature.DIALOG_APPLY_DOWNLOAD_ONLY, front="qt")
def test_...
```

**Mark a test for a front end only when it runs that front end's code.** A test of the shared logic with a made-up view
proves nothing about whether a front end shows the feature: leave it unmarked and keep the `UNTESTED` entry.

The check shows that a marked test exists. It does not show that the test passes, or that it checks the feature; the
test run and review do that. A test that runs only where its toolkit is installed is still looked for everywhere.

## The report

Features, statuses (`tested`, `untested`, `partial`, `not intended`, `planned`), notes, places in the code and tests:

```bash
python3 scripts/parity_report.py
```

It needs no toolkit and exits with 1 when the parity does not hold.

`scripts/release.sh` stops before it changes anything if the parity does not hold, and writes the report of the release
to `docs/FEATURES.md` (`--release X.Y.Z`: links to files, without line numbers), as part of the "Release X.Y.Z" commit.
The file is the state of the last release, not of the working tree: do not edit it. The history of the parity is
`git diff v<older> v<newer> -- docs/FEATURES.md`.

## Released and in development

`FRONTS_RELEASED` names the released front ends: nothing may be `PLANNED` in them, except a feature in
`IN_DEVELOPMENT`. `qt`, `gtk` and `tui` are released (`gtk`
since 0.12.0, as the `kram-gtk` package; `tui` since 0.15.0, as `kram-tui`). To release a front end, empty its `PLANNED` and add its name
to `FRONTS_RELEASED` in the same commit.

## Adding a feature

Do this first, before the code: the list is the plan. Give every separately visible part of a feature its own name
(a dialog, each of its buttons, a column, a status), not one entry for the whole.

1. Add the name to `Feature` in its sorted place, with its scope prefix, and its description to `DESCRIPTIONS`.
   If it is an action of the main window or a setting, name it in `ACTION_FEATURES` or `SETTING_FEATURES`: a test fails
   for an action or a setting that has no feature.
2. The check now fails for every front end. List the feature in `PLANNED` of a front end in development, or in
   `NOT_INTENDED` where it does not fit. For a released front end it stays failing until the feature is built, unless
   the feature is in `IN_DEVELOPMENT` (see above) and `PLANNED` there.
3. Build it, put the markers next to the code and mark the tests.

## A feature built on a branch

A feature that starts in the catalog while every front end is released goes into `IN_DEVELOPMENT` (`kram/app/parity.py`)
too: it may then be `PLANNED` in a released front end. `scripts/parity_report.py --release`, and so
`scripts/release.sh`, fails while `IN_DEVELOPMENT` is not empty, so no release ships half a feature. The check also
fails for a feature in `IN_DEVELOPMENT` that is `PLANNED` nowhere: drop it from there once it is built. Empty the list
before the branch is merged.

## Adding a front end

1. Add its package `kram/<name>/` and its name to `FRONT_NAMES`.
2. List every feature in `PLANNED` of its `feature_parity.py`, and move each one out as it is built.
3. The name is not released until it is in `FRONTS_RELEASED`.

Test run: `python3 -m pytest -q tests/test_parity.py` (the whole suite is best, see CONTRIBUTING.md).
