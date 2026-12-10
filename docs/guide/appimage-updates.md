# Other updates: AppImage

The AppImage source updates the apps you keep as AppImage files in your own folders, from their releases on
GitHub. It is an update source like [Flatpak](other-updates.md): listed under **Other Updates**, off until you turn
it on, marked and applied with the rest.

Kram does not run any AppImage, install new apps, integrate them into the menu or remove them: Gear Lever,
AppImageLauncher or your own `.desktop` files do that, and keep working, because an update keeps the file where it
is.

## Installing and setting it up

The AppImage source is the package `kram-source-appimage`. Kram brings it along (a weak dependency, so you can
remove it); otherwise:

```sh
sudo dnf install kram-source-appimage
```

It is off until you turn it on, with **Turn On** on the page of **Other Updates**. After that, its page says *needs setup*
and **Configure…** opens its settings in Settings → Preferences… → Update Sources → AppImage. Its
**How it works** part, shown even while the source is off, links to AM, whose database the index is read from, to
the index's release and to AppImage. The settings below show while it is on:

- **GitHub token** (required). Without one, GitHub answers 60 requests an hour; with one, 5000. No scopes are
  needed: the token reads only public releases. **Create a Token…** opens GitHub's page for a new classic token;
  leave every box unticked, choose an expiry, and paste the token into the field.
- **Folders** (required): where your AppImage files are, `~/Applications` by default. *Recursive* also looks in
  the folders inside one. Hidden folders and symbolic links are skipped.
- **Only files named \*.appimage** (on by default, any case). Off, every file over 1 MB in the folders is checked
  by its header, which takes longer the first time.
- **Check in the background**, **Check every** … hours and **Do not check on a metered connection**, as for
  Flatpak.

## Where the token is kept

The token is kept in your desktop's keyring (KWallet or GNOME Keyring, through the Secret Service), as
"Kram: AppImage – GitHub token". It never goes into Kram's settings file, a log or the source's cache: Kram reads it
only to hand it to the source when it checks. Where no keyring answers (an ssh session), Kram asks first, then
keeps it in `~/.config/kram/secrets.toml`, readable only by you; the line beside the field says which.

**Forget**, beside the field, removes it from both places. Removing the package does not: the token stays in the
keyring until you forget it, in Kram or in the keyring's own window (KWallet Manager, Passwords and Keys), or with

```sh
secret-tool clear application kram source appimage setting github_token
```

Revoke it on GitHub's token page too, if you no longer need it.

## How a file is recognised

A file is updated only when Kram knows for sure which release it came from, and a new file is installed only when
GitHub publishes its checksum:

1. The app's name comes from the `.desktop` file inside the image, read without running it (`unsquashfs`, from
   `squashfs-tools`). Some AppImages also name their GitHub repository themselves; that one is tried first.
2. An index says which GitHub repositories publish an app by that name.
3. The file's SHA-256 checksum must equal the checksum GitHub publishes for an asset of one of that repository's
   releases. GitHub publishes them only for files uploaded since mid-2025; for an older release, the file's SHA-1
   must equal the one named by the `.zsync` file published beside it (most AppImages that can update themselves
   have one). A renamed file is still recognised; a file built by yourself, or from an older release without a
   `.zsync`, is not.

A file that came from a pre-release follows pre-releases; one from a release follows releases. A newer release
offers the asset whose name is the installed asset's with the new version.

Files that match nothing are only counted, in a line under the list, and so are old type 1 AppImages, which are not
supported. A file Kram cannot replace (one you have no permission to write) is listed with a note and is not
updated.

## Where the index comes from

The index of apps and their repositories is read from the database of [AM](https://github.com/ivan-hc/AM), the
AppImage package manager by Ivan Alex HC, which lists thousands of apps and where each is published. Kram uses it
only as data: it does not run AM or any of its scripts, and AM does not need to be installed.

Kram's own build makes the index from AM's database and checks it; the package ships a copy, and the source
downloads a newer one from Kram's GitHub releases when its copy is a week old. If the download fails, the copy it
has is used and the list says so.

## The list and applying

Choosing AppImage in the sidebar shows the files with a newer release: name, installed and new version, the
repository, the folder, and the download size. A row's context menu opens the release's page on GitHub.

Applying downloads the new file next to the old one, checks its size and checksum against what GitHub published,
gives it the old file's permissions and puts it in place of the old file under the same name. Until then the old
file is untouched; a failed or cancelled download leaves nothing behind. A file that changed since the check is not
replaced: check again.

## In the terminal

`kram-tui` has the same settings, list and applying. Over ssh, where no keyring answers, it offers to keep the
token in the file described above.

Back to the [README](../../README.md#user-guide).
