"""The AppImage update source (docs/APPIMAGE_SOURCE.md): a program of its own that finds AppImage files in the
user's folders, binds each to where it is published by its sha256, and replaces it in place with a newer release.
It imports nothing of Kram but `kram.sources.sdk` and `kram.i18n`, as the Flatpak source.

Modules: `index` (an app's name → where it is published, built by Kram's CI from AM's database), `inventory` (the
files, recognised and hashed with a cache)."""
