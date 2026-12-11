# The package list

![The main window: the sidebar filters on the left, the package table on the right, the details of the
selected package below](../screenshots/main.png)

*The main window. Kram, installed from COPR, is selected; its details are on the General tab.*

## The table

Every package of the enabled repositories is in one table, installed or not: its status, origin, name, latest
and installed version, update type, installed size, repository and summary. Browsing and searching need no
password.

Right-click the column titles to show or hide columns. One is hidden at first: *Download size*, the size of the
package file of the latest version (empty for a package no repository has).

The origin icon tells where a package comes from: Fedora, a COPR project, a third-party repository, or a
local file with no repository at all.

*File → Export List as CSV…* saves the packages listed now, in their order, to a CSV file for a spreadsheet or
a script. It has the same columns in every language, whatever the table shows: name, arch, status, the
installed and latest version, the repository, origin, install reason, update type and advisories, the installed
and download size in bytes, the summary and the marking, if any.

The Repository column says where the latest version comes from. When an installed package came from another
repository, that one comes first: `elmodos/Kram → updates` is a COPR package whose newer version is now in
Fedora's updates.

## Update types

For a package with an upgrade, a coloured dot before the latest version and the **Update type** column tell
what the upgrade is, by the advisories Fedora publishes with its updates:

- red and orange: a security fix, rated critical, important, moderate or low;
- blue: a bug fix;
- grey: an enhancement or anything else.

The tooltip lists every advisory of the upgrade, and the **Advisories** tab under the table shows them in
full: what they fix, and links to the advisory on Bodhi and to the bugs and CVEs. The tab is there only for
packages with advisories, with a dot of the same colour in its title. When several versions came out since the installed
one, all of their advisories count: a security fix in one of them is shown even when the newest is only a bug
fix. Repositories that publish no advisories (RPM Fusion, COPR, most third-party ones) leave both empty.
Sorting by the column puts the most important upgrades first; right-click the table header to hide it.

![The Upgradable filter: 21 upgrades with their update types, the Advisories tab of audit-libs
below](../screenshots/qt/upgradable.png)

*The Upgradable filter, with the security and bug fix updates under it, and the advisory of the selected
upgrade.*

## Locking a version

*Package → Lock Version* keeps an installed package at its installed version, as `dnf5 versionlock add` does:
upgrades leave it out, whether from Kram, `dnf upgrade` or Discover, until *Package → Unlock Version*. Locking
is not marked for Apply: it changes dnf's configuration (`/etc/dnf/versionlock.toml`) at once and asks for the
password. Only installed packages can be locked. Upgrades or downgrades marked for a package are unmarked when
it is locked.

A locked package has a padlock in its status box: white on green when it is installed, grey on white for a lock
that outlived its package. When a repository has a newer version, the Latest version column shows it in grey
italics, and a ring takes the place of the update type's dot: the upgrade is there, but the lock holds it back.
The General tab shows the lock itself, and the Versions tab the versions it excludes. Locks made with
`dnf5 versionlock` in a terminal show the same way.

## Filters

The sidebar on the left narrows the table. The buttons at its bottom switch between groups of filters:

- **Status**: all, installed, not installed, upgradable (and below it the security updates and the bug fix
  updates), installed by you, unneeded dependencies, orphaned (installed but in no repository), newer than the
  repository, locked versions, marked.
- **Origin**: Fedora, COPR, third-party, local; under each, every repository on its own. Right-click an enabled
  repository and choose *Refresh Metadata* to download only its package information again, e.g. to see a new
  build in a COPR project without refreshing all the others.
- **Groups**: the comps groups; installed ones are in bold. Right-click a group to install it, or an installed
  one to upgrade or remove it, as `dnf5 group install`, `upgrade` and `remove` do. A group is not marked: Kram
  shows what the change brings and runs it at once, alone; your marked packages stay marked for later.
  Installing a group brings its mandatory and default packages; removing it removes the packages it brought,
  unless you installed them yourself or something else needs them. While a group is selected, its optional
  packages are in italics in the table: installing the group leaves them out. Mark them one by one, or choose
  *Install Group with Optional Packages…* (`dnf5 group install --with-optional`).
- **Environments**: the comps environments, such as KDE Plasma Workspaces or Fedora Workstation: a set of
  groups for a whole system. Each unfolds into its groups; the optional ones are in italics. Right-click an
  environment to install, upgrade or remove it like a group; *with Optional Groups* also brings the optional
  groups and the optional packages of every group.
- **Search results**: your earlier searches, to go back to one.
- **Custom filters**: your own filters. A filter combines name, summary, description, provided capability,
  status, origin, repository, group, install reason, architecture, size and update type. For example
  "installed by user from COPR", "unneeded dependencies over 50 MB", or, with `application()`, only what has a
  menu entry.
  Settings → New Filter from Current View… starts one from what the table shows.

## Search

Search (Ctrl+F) ranks results by relevance. The drop-down next to it chooses what to search: the name, the
name and summary, the description, a provided capability, or a file.

When nothing is found, the empty list says why and offers what would help: the same search in *All* when a
sidebar filter hid the results, a search of the descriptions when the name gave nothing, and Reload when some
repositories have no metadata, so their packages are missing.

![Search results for "editor" in name and summary: the band above the table says what was searched and
where](../screenshots/qt/search.png)

*A search for "editor" in names and summaries; the band above the table says what was searched, in which
filter, and clears it.*

## Package details

The tabs under the table show the selected package: its description, general information (origin,
repository, license, install reason, sizes), the advisories of an upgrade, its dependencies (each one
clickable), its files, every available version and the changelog.

The Files tab shows the files in their folders, every folder open, or as a list of full paths (the buttons
next to the filter switch between them). The filter field keeps the files with the text anywhere in their path,
or the ones matching a pattern such as `*.so*`, `libfoo*` or `/usr/bin/*`; what it matched is in bold, so a
file that is there only because of its folder's name is easy to tell. It stays when you select another
package, to look for the same file there. Right-click a file to copy its path or, for an installed package, to
show it in the file manager.

| Dependencies | Files | Versions |
|---|---|---|
| ![The Dependencies tab of bash: what it requires, each one a link](../screenshots/qt/details-dependencies.png) | ![The Files tab of bash: its files in their folders](../screenshots/qt/details-files.png) | ![The Versions tab of bash: the installed version and the one in the repository](../screenshots/qt/details-versions.png) |

Next: [Marking and applying changes](applying-changes.md).
