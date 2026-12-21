"""The terminal front end: `kram-tui` (docs/TUI_SPEC.md §15.2) and `python3 -m kram.tui` from a source checkout."""
import argparse
import sys
from urllib.parse import unquote, urlparse

from .. import __version__
from ..i18n import _


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="kram-tui", description=_("Kram, the package manager, in a terminal."))
    parser.add_argument("--version", action="version", version=f"kram-tui {__version__}")
    # feature-partial: INSTANCE_TRAY -- kram-tui --upgradable opens on the upgradable filter; the tray starts the GUI front end
    parser.add_argument("--upgradable", action="store_true", help=_("open on the packages with an upgrade"))
    parser.add_argument("--check-scheme", metavar="FILE.toml", dest="check_scheme",
                        help=_("check a colour scheme file and print what is wrong with it, without starting"))
    parser.add_argument("file", nargs="?", metavar="FILE.rpm", help=_("install a package file"))
    return parser.parse_args(argv)


def file_path(argument: str) -> str:
    """The package file of `kram-tui FILE.rpm`; a file: URL (a file manager's "Open with") as its path, as the GUIs
    take it (kram.gtk.app.file_argument)."""
    if argument.startswith("file:"):
        return unquote(urlparse(argument).path)
    return argument


def check_scheme(path: str) -> int:
    """`kram-tui --check-scheme FILE` (docs/TUI_COLOUR_SCHEMES.md §5): what the file would be refused for, and what
    would look wrong (its contrasts), one line each. 0 when it is usable, 1 when it is refused."""
    from pathlib import Path

    from .scheme import SchemeError, check
    from .user_schemes import load
    try:
        scheme = load(Path(path))
    except SchemeError as e:
        print(f"refused: {e}")
        return 1
    notes = check(scheme)
    for note in notes:
        print(f"warning: {note}")
    print(f"{path}: {scheme.name}, {scheme.kind}, {len(notes)} warning{'' if len(notes) == 1 else 's'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.check_scheme:
        return check_scheme(args.check_scheme)
    if args.file:
        # the installer alone (§10.8), and Kram ends when it closes
        from .installer import InstallerApp  # after the arguments: --help and --version need no Textual
        app = InstallerApp(file_path(args.file))
    else:
        from .app import KramApp
        app = KramApp(upgradable=args.upgradable)
    app.run()
    return app.return_code or 0  # KramApp.exit_status, or Textual's 1 after a crash


if __name__ == "__main__":
    sys.exit(main())
