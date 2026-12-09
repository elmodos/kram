# Kram in COPR

The project exists: https://copr.fedorainfracloud.org/coprs/elmodos/Kram/ (note the capital K in the project
name). It builds `packaging/kram.spec` through `.copr/Makefile` (COPR's *make srpm* build method), for every
Fedora chroot Copr offers; the package is `noarch`. Users install it with:

```sh
sudo dnf copr enable elmodos/Kram
sudo dnf install kram
```

## How a build starts

The package is an SCM source (`https://github.com/elmodos/kram.git`, spec `packaging/kram.spec`, SRPM build
method **make srpm**, auto-rebuild on). The SRPM step runs `.copr/Makefile`: it archives the commit. The commit
tagged `v<version>` builds as a plain release (`kram-0.4.0-1`); any other commit gets a snapshot version
`0.4.0^YYYYMMDDHHMMSSgit<hash>`, which sorts after the release it follows and before the next one. `%check` runs
desktop-file-validate, appstream-util and the test suite; a failing test fails the build.

Pushing a `v*` tag starts the build: the workflow `.github/workflows/release.yml` POSTs to Copr's **custom**
webhook (project → Settings → Integrations → Custom webhook, with the package name:
`https://copr.fedorainfracloud.org/webhooks/custom/<id>/<secret>/kram/`), kept in the repository secret
`COPR_WEBHOOK_URL` (Settings → Secrets and variables → Actions). There is **no** GitHub webhook on tag creation: it
fired for every tag, and creating the release `appimage-index` (the AppImage source's index, docs/APPIMAGE_SOURCE.md)
started a snapshot build of an unreleased commit. How Copr treats the custom webhook:

- It reads nothing from the request: it builds the package's own Committish, which is empty, so the head of the
  default branch. `.copr/Makefile` builds a plain release only when that commit is tagged `v<version>`, so the
  workflow stops with an error, before the call, when `main` has moved past the tag.
- Run it again by hand (Actions → Release → Run workflow) for a missing GitHub release only; to repeat a COPR build,
  use Copr's "Rebuild" or POST to the webhook while `main` is still the tagged commit.
- Branch pushes start nothing.

Setting it up: delete the GitHub webhook of the Copr URL (repository → Settings → Webhooks), then add the secret.

For snapshots of every push to `main`, use a second project (e.g. `elmodos/Kram-nightly`, Committish `main`,
webhook with the **push** event), never `elmodos/Kram`, where a snapshot would replace the release.

## Releases

`scripts/release.sh X.Y.Z` does steps 1 and 2 on `main`: it collects the `Changelog:` trailers of the commits since
the last tag, opens them in the git editor, writes them to the spec's `%changelog` and the metainfo `<release>`,
bumps the version, commits "Release X.Y.Z", tags it and runs `scripts/rpm_check.sh`. It never pushes; it prints
the push command and how to undo. `--no-edit` keeps the items as they are, `--no-check` skips rpm_check.sh.

1. Bump the version in `pyproject.toml`, `kram/__init__.py`, `%global base_version` in `packaging/kram.spec`
   (reset `Release:` to 1, add a `%changelog` entry) and add a `<release>` to
   `data/io.github.elmodos.Kram.metainfo.xml`. `tests/test_packaging.py` fails if they disagree.
2. Commit "Release X.Y.Z", `git tag -a v<version> -m "Kram <version>"`, run `scripts/rpm_check.sh` (below),
   then `git push origin main v<version>`.
3. The tag push starts the GitHub workflow `.github/workflows/release.yml`: it publishes a GitHub release for the
   tag, then starts the Copr build (above). The release has the notes
   `scripts/release_notes.py` writes from the spec's `%changelog` for that version (and the install commands). It
   skips a tag that already has a release; Actions → Release → Run workflow, with a tag, fills in a missing one.

## Before pushing a packaging change or a release

```sh
scripts/rpm_check.sh 44 /tmp/kram-rpms   # same SRPM → RPM steps as COPR, in a container; RPMs copied out
```

It builds, installs the RPM in a clean Fedora container and checks the helper, the polkit policy and the
translations. The first run downloads the build dependencies (a few minutes); they are cached in the podman volume
`kram-dnf-cache-44`.

## Notes

- README badges: the build status and version come from Copr and update themselves; the "Fedora 43 | 44 | 45 |
  Rawhide" badge is static (shields.io can't list the project's chroots), so edit it when the chroots change.
- The metainfo screenshots point at `docs/screenshots/*.png` on `main` (raw.githubusercontent.com); replace the
  images to change them, the URLs stay the same. They are real screenshots taken on Plasma.
- Packages (one spec, one SRPM, `docs/GTK_FRONTEND.md` §10): `kram-common` (the logic, the root helper, the tray
  checker, translations), `kram-icons` (the hicolor icons; the graphical front ends require it, `kram-tui` does not),
  and one front end: `kram-qt` (`dnf install kram` installs it; it replaced the single
  `kram` package of 0.11 and older) or `kram-gtk`. They conflict; `/usr/bin/kram` is an `alternatives` link to the
  installed one. `kram-tui`, the terminal front end, has its own command `/usr/bin/kram-tui` (and a man page) and
  goes with either of them, or alone.
- Runtime dependencies: `kram-common` python3-libdnf5, python3-rpm, polkit, dnf5-plugins (for `dnf5 copr` and
  `dnf5 config-manager`), python3-gobject-base (the tray icon); `kram-icons` hicolor-icon-theme; `kram-qt` python3-pyside6;
  `kram-gtk` python3-gobject, gobject-introspection (the cairo typelib), gtk4, libadwaita ≥ 1.7; `kram-tui`
  python3-textual ≥ 4.0.
