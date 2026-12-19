"""The colour schemes of the user's own files (docs/TUI_COLOUR_SCHEMES.md §6): `~/.config/kram/tui-schemes/<id>.toml`,
and a distribution's `/usr/share/kram/tui-schemes/<id>.toml`. A file's id is its name; a file of a built-in scheme's id
replaces that scheme, any other is a scheme of its own, whose theme is called `user-<id>`.

Nothing is watched: a file is read when its scheme is chosen (in Settings, when its row is highlighted), so choosing
another scheme and then this one reads it again. A file that cannot be read is an error the caller shows; the scheme
before stays.
"""
import tomllib
from pathlib import Path

from ..core import settings
from .scheme import Scheme, SchemeError, parse

SYSTEM_DIR = Path("/usr/share/kram/tui-schemes")
PREFIX = "user-"


def directories() -> list[Path]:
    """Where files are looked for, the user's first: a file of the same id in an earlier folder wins."""
    return [settings.default_path().parent / "tui-schemes", SYSTEM_DIR]


def find(file_id: str) -> Path | None:
    for folder in directories():
        path = folder / f"{file_id}.toml"
        if path.is_file():
            return path
    return None


def is_own(path: Path) -> bool:
    """Whether a scheme file is the user's own (`~/.config/kram/tui-schemes`), not the system's (the built-ins, a
    distribution's folder)."""
    return path.parent == directories()[0]


def describe(path: Path) -> tuple[str, bool]:
    """(name, usable) of a scheme file, read now: the name its file gives, or its id when it has none that can be
    read; usable False for a file choosing which would say what is wrong with it."""
    try:
        return load(path).name, True
    except SchemeError:
        pass
    try:
        name = tomllib.loads(path.read_text(encoding="utf-8")).get("scheme", {}).get("name")
    except (OSError, ValueError, AttributeError):
        name = None
    return (name.strip() if isinstance(name, str) and name.strip() else path.stem), False


def theme_name(file_id: str, builtin_ids: frozenset[str]) -> str:
    """The theme a file is: a built-in's own name for the file that replaces it, `user-<id>` for the others."""
    return f"kram-{file_id}" if file_id in builtin_ids else f"{PREFIX}{file_id}"


def file_id(theme: str) -> str:
    return theme.removeprefix(PREFIX).removeprefix("kram-")


def listing(builtin_ids: frozenset[str]) -> list[tuple[str, str, Path]]:
    """(theme name, name, path) of every file that is a scheme of its own, by name; read each time, not watched. A
    file whose name cannot be read is listed by its id, so that choosing it says what is wrong."""
    found: dict[str, tuple[str, Path]] = {}
    for folder in directories():
        try:
            paths = sorted(folder.glob("*.toml"))
        except OSError:
            continue
        for path in paths:
            if path.stem in builtin_ids or path.stem in found:
                continue
            found[path.stem] = describe(path)[0], path
    return sorted(((f"{PREFIX}{i}", name, path) for i, (name, path) in found.items()),
                  key=lambda item: item[1].lower())


def read(file_id: str) -> Scheme:
    """The file's scheme, read now. Raises SchemeError, whose message names the file and the key or line."""
    path = find(file_id)
    if path is None:
        raise SchemeError(f"{file_id}.toml: no such scheme file")
    return load(path)


def load(path: Path) -> Scheme:
    """A scheme file, checked for what would make it unusable (`--check-scheme` and the choice in Settings both). Raises
    SchemeError, whose message names the file and the key or line."""
    try:
        scheme = parse(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise SchemeError(f"{path.name}: {e.strerror or e}") from e
    except SchemeError as e:
        raise SchemeError(f"{path.name}: {e}") from e
    text = scheme.style("core", "text")
    if scheme.kind == "truecolor" and (text.fg is None or text.bg is None):
        raise SchemeError(f"{path.name}: core.text needs both colours in a scheme of kind \"truecolor\"")
    from .scheme_theme import textual_errors  # Textual's CSS parser: only when a file is read
    wrong = textual_errors(scheme)
    if wrong:
        raise SchemeError(f"{path.name}: {'; '.join(wrong)}: not a value Textual can use for that variable")
    return scheme
