# Contributing to Kram

Bug reports, ideas and pull requests are welcome in the [issues](https://github.com/elmodos/kram/issues).
Translations have their own page: [docs/TRANSLATING.md](docs/TRANSLATING.md). The design and its reasoning are in
[docs/PLAN.md](docs/PLAN.md).

## Running from a checkout

Tested on Fedora 44 with KDE Plasma; any Qt-friendly desktop should work:

```sh
sudo dnf install python3-libdnf5 python3-rpm python3-pyside6 polkit gettext
python3 -m kram.qt
python3 -m kram.qt ~/Downloads/some-package.rpm   # only the installer for that file
```

The GTK 4 + libadwaita front end ([docs/GTK_FRONTEND.md](docs/GTK_FRONTEND.md)) needs libadwaita 1.7 or newer
(Fedora 43 and later) instead of PySide6:

```sh
sudo dnf install python3-libdnf5 python3-rpm python3-gobject gobject-introspection gtk4 libadwaita polkit gettext
python3 -m kram.gtk
```

Browsing and searching need no privileges. Applying changes or refreshing metadata asks for the
administrator password once per session (through `pkexec`).

## Tests and checks

```sh
python3 -m pytest          # unit tests (needs pytest; gettext for the translation tests; PySide6 for the Qt
                           # tests, gtk4 and libadwaita for the GTK ones, which start their own broadway display)
ruff check .
scripts/container_check.sh # real root transactions in a throwaway Fedora container (podman)
scripts/rpm_check.sh       # build the RPMs like COPR does, install kram-qt, then kram-gtk, check both, in a container
```

Every push to `main` runs ruff, the parity check and the whole suite on Fedora 43, 44, 45 and Rawhide
(`.github/workflows/tests.yml`). Its steps are `scripts/ci_tests.sh`, which runs the same in a container here:

```sh
podman run --rm -v "$PWD:/src:Z" -w /src registry.fedoraproject.org/fedora:44 bash scripts/ci_tests.sh
```

## Layout

- `kram/core/`, `kram/backends/`, `kram/ipc/`, `kram/helper/` and `kram/notifier/` import no Qt; `kram/core/` is where
  most logic and tests live. Background work reaches the GUI only through `kram.core.mainloop` (a `post` function that
  runs a callable on the GUI thread, and a plain `Signal`); `kram/qt/qt_loop.py` is Qt's `post`.
- `kram/helper/kram_helper.py` is the only code that runs as root. Keep it small; it is the security
  boundary.
- `kram/backends/` is the system's package manager behind one interface (`kram/backends/base.py`). Only
  `kram/backends/dnf/` and the helper import `libdnf5` or `rpm`; everything else asks `kram.backends.system_backend()`
  (`tests/test_backends.py` checks it). `kram/core/` holds the data that goes through the interface and imports no
  backend.
- All libdnf5 calls in the GUI process happen on one worker thread (`kram/core/worker.py`).
- User-visible strings are English in the code and translated with gettext; see
  [docs/TRANSLATING.md](docs/TRANSLATING.md#for-developers).

## Front ends

Kram has one toolkit-free layer and several front ends over it, so that a new one (a second GUI, a terminal
interface, or something remote) does not start from zero:

- `kram/core/`, `kram/backends/` and `kram/app/` import no GUI toolkit (`tests/test_toolkit_free.py` checks it). The
  logic lives there: the package list and its sorting, marks, search, details, the dialogs' flows, the helper's requests.
- A front end only draws and forwards. Qt is in `kram/qt/`, GTK 4 and libadwaita in `kram/gtk/`.
- The features are listed in `kram/app/parity.py`. What each front end supports is read from its own sources: a
  `# feature: NAME` comment next to the code, and `kram/<front>/feature_parity.py` for what is not built, not meant to
  be, or not tested ([docs/PARITY.md](docs/PARITY.md); `python3 scripts/parity_report.py` prints the table). A front
  end that is not released yet may have `PLANNED` features; a released one may not.
- **A feature starts in the parity list.** Before any code, add it to `kram/app/parity.py` (and to `PLANNED` for a
  front end in development that does not get it yet), then build it, mark the code and mark the tests. Split a feature
  into its parts, one entry each: a mirrors dialog is the dialog, the speed test, pinning a mirror, showing which one is
  in use, the column in the repositories table. Each part can then be followed, and be missing, on its own front end.

Nothing here makes a remote or web front end, and none is planned. The layering is there so that one could be added
without rewriting the logic.

## Building the RPM

The same steps COPR runs:

```sh
sudo dnf install rpm-build make git-core 'dnf5-command(builddep)'
make -f .copr/Makefile srpm outdir=/tmp/kram
sudo dnf builddep /tmp/kram/kram-*.src.rpm
rpmbuild --rebuild /tmp/kram/kram-*.src.rpm
sudo dnf install ~/rpmbuild/RPMS/noarch/kram-*.noarch.rpm
```

The package installs the root helper as `/usr/libexec/kram-helper` with its own polkit action
(`io.github.elmodos.Kram.helper`), the `.desktop` file, AppStream metadata and the translations.

## Packaging and COPR

- `packaging/kram.spec` is the RPM spec; `data/` has the `.desktop` file, AppStream metainfo, polkit policy
  and icon, all named after the app id `io.github.elmodos.Kram` (`kram/__init__.py`).
- How the COPR project builds and how a release is made: [docs/COPR.md](docs/COPR.md).
- `.copr/Makefile` builds an SRPM from the current commit: a plain release for the commit tagged
  `v<version>`, a `<version>^YYYYMMDDHHMMSSgitHASH` snapshot for any other commit.
- A release: bump the version (see [docs/COPR.md](docs/COPR.md#releases)), tag `v<version>`, push the tag and
  point the COPR package's Committish at it.

## Screenshots

`docs/screenshots/` holds the screenshots of the README and the [user guide](README.md#user-guide). The AppStream
metainfo links some of them by URL on `main` (Discover and GNOME Software show them), so keep their file names:
replace a file in place rather than renaming it.

`scripts/screenshots/run.sh` takes native screenshots of both desktop front ends without touching your desktop: the
Qt one in KWin with the default Breeze look, the GTK one in GNOME Shell, both at scale 2, in English, from this
checkout. One Fedora container image holds both desktops, so the two show the same packages; your theme and your
packages never appear. It writes `docs/screenshots/qt/` and `docs/screenshots/gtk/`:

```sh
scripts/screenshots/run.sh                  # both front ends, every scene
scripts/screenshots/run.sh gtk history copr # one front end, some scenes (the names: SCENES in driver.py)
```

It needs rootless podman and `/dev/dri`; the first run builds the `kram-shots:45` image. The package metadata is the
one of the day the image was built: `podman rmi kram-shots:45` takes a fresh copy on the next run. To add a scene,
add a line to `SCENES` in `scripts/screenshots/driver.py`: it calls the main window's own methods, the same in both
front ends.
