# Other updates: Flatpak

Kram also updates what other package systems installed, so that you do not need a second program for them. Each
system is an *update source*, listed under **Other Updates** at the end of the sidebar's Status view, after
Marked. The first one is Flatpak: the apps and runtimes of the system installation and of your user.

AppImage files have a source of their own: [Other updates: AppImage](appimage-updates.md).

Kram only updates and tidies up what is already installed. It does not search for or install new Flatpak apps:
GNOME Software, Discover or `flatpak install` do that.

## Installing and turning it on

The Flatpak source is the package `kram-source-flatpak`. Kram brings it along where Flatpak is installed (a weak
dependency, so you can remove it); otherwise Settings → Preferences… → Update Sources offers *Mark for
Installation*.

Every source is **off** until you turn it on: before that, it does not check, the tray icon does not count it, and
none of its programs runs. A source that is off is not listed in the sidebar, so one you keep off adds nothing
there. Choose **Other Updates** itself: it shows every installed source with its count or its state, what it does,
and **Turn On** (or **Settings…** once it is on); **Update Sources Settings…** at its top opens the settings of all
of them. A source you turn on appears under Other Updates; one you turn off goes back to this page. Other Updates
says *new* (a red dot) until you choose it or one of its sources, and again when another source is installed; while
another view is shown, the Status button says so. In a terminal, `↑`/`↓` choose a source on that page, `t` turns it
on, `o` opens its settings and `O` those of all of them.

Right-click a source for its settings, or Other Updates for the Update Sources settings.

Its settings are in Settings → Preferences… → Update Sources → Flatpak. While **Check for updates** is off, that
page shows only that box and **How it works**: what the source does, as whom it runs, the `flatpak` commands that
do the same by hand, and links to Flatpak and Flathub. Turned on, the rest appears:

- **Check in the background**, and how often (**Check every** … hours, daily by default). A background check
  skips a metered connection (**Do not check on a metered connection**); *Reload* checks anyway, because you
  asked for it.
- **Count its updates in the tray icon**: the [tray icon](update-notifications.md) then shows a line for
  Flatpak in its tooltip and menu.

## The list of updates

Choosing Flatpak in the sidebar shows its updates with their own columns: name, installed and new version,
branch, kind (app or runtime), installation (system or user) and remote, and the download size. Where the remote
has no release version for an update (runtimes, mostly), the two commits are shown instead. Notes on a row say
when a runtime has reached its end of life, and what replaces it.

An update that needs a runtime you do not have yet brings it along: the runtime is listed as "New: needed by an
update" and is marked together with the update.

## Applying

Updates are marked like packages, one by one or with **Mark All Upgrades**, which marks the upgradable packages
and every turned-on source's updates. The arrow next to it also offers **Mark All Flatpak Updates**, one line per
source that is on. While a source is on, **Reload** has an arrow too: **Reload DNF** refreshes the packages alone,
**Check for Flatpak Updates** checks that source alone; Reload itself does all of it. In `kram-tui`, `U` and `F5`
open these lists.

Marked shows what the sources will update too: a source with updates marked appears under **Marked** with how many,
and choosing it lists those updates alone. Unmark the last one and it goes.

**Reload** checks the sources that are on after the repositories, in the same window: its **Details** show what
each source did (AppImage: every file, where it is published and what GitHub answered), then how many updates
it has. **Apply** reviews the package changes first, then each source's updates;
they are applied in the same progress window, after the packages, one source after another. Each update has its own
line in the log, with its size and how much of it is there, and so has a runtime that Flatpak brings along with an
app; the progress bar starts again for each source and counts its updates. A source that fails
does not stop the others, and the end shows a summary per source. Cancel stops the source that is running.

Flatpak runs as you, never with Kram's root helper. Changes to the system installation go through Flatpak's own
permission check (polkit): on Fedora, a member of the wheel group updates system apps without a password; a new
runtime, or a removal, may ask for it. From an ssh session Flatpak does not let anyone without administrator
rights change the system installation: Kram asks before downloading anything and says so, and `flatpak update` in
a terminal of your desktop session does it.

## Cleanup

The [Cleanup](package-cache.md) dialog has a Flatpak section, cleaned up on its own with its *Clean* button:

- **Runtimes no app uses** any more, as `flatpak uninstall --unused`.
- **Data of removed apps** in `~/.var/app`: not checked by default, since some of it may still be wanted. Look
  at each before cleaning it up.
- For your information only: the old versions Flatpak keeps while an updated app may still run (removed by the
  next update), and the runtimes installed by hand, which Flatpak never counts as unused.

## In the terminal

`kram-tui` has the same entries, marking, applying and cleanup.

Back to the [README](../../README.md#user-guide).
