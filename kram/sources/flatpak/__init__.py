"""The Flatpak update source (docs/UPDATE_SOURCES.md S10): a program of its own, run by Kram's client as
`python3 -I -m kram.sources.flatpak <command>`; its manifest is data/sources/flatpak.toml. It imports nothing of Kram
but `kram.sources.sdk`, so that it could live in another repository unchanged (UPDATE_SOURCES.md §3)."""
