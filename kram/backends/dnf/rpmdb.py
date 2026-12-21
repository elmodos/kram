"""Questions to the rpm database that need no libdnf5 Base: which installed packages own a file."""
from collections.abc import Iterable
from functools import cache

import rpm

from ...core.session import session_packages


def owners(paths: Iterable[str]) -> dict[str, list[str]]:
    """path -> names of the packages that own it (a file can have several), for the paths a package owns."""
    ts = rpm.TransactionSet()
    found: dict[str, list[str]] = {}
    for path in {p for p in paths if p}:
        for header in ts.dbMatch("basenames", path):
            found.setdefault(path, []).append(header[rpm.RPMTAG_NAME])
    return found


def file_owners(paths: Iterable[str]) -> dict[str, str]:
    """path -> name of the package that owns it (the first one), for the paths a package owns."""
    return {path: names[0] for path, names in owners(paths).items()}


@cache
def current_session() -> tuple[str, frozenset[str]]:
    """session_packages() of this process, read once."""
    desktop, names = session_packages(lambda paths: {name for names in owners(paths).values() for name in names})
    return desktop, frozenset(names)
