"""Finding rpm's leftover copies of configuration files (.rpmnew, .rpmsave, .rpmorig)."""
import os

from ...core.leftovers import Kind, Leftover, LeftoverReport
from ...helper import kram_helper
from .rpmdb import file_owners


def classify(found: list[dict], unreadable: int) -> LeftoverReport:
    """`found`: kram_helper.find_leftover_files() records, from either search."""
    owners = file_owners(os.path.splitext(f["path"])[0] for f in found if f["current"])
    files = []
    for f in found:
        current = os.path.splitext(f["path"])[0]
        if not f["current"]:
            kind = Kind.ORPHAN
        else:
            kind = Kind.NEW if f["path"].endswith(".rpmnew") else Kind.SAVED
        files.append(Leftover(f["path"], f["size"], f["mtime"], kind, owners.get(current, "")))
    return LeftoverReport(files, unreadable)


def scan(root: str = kram_helper.LEFTOVER_ROOT) -> LeftoverReport:
    return classify(*kram_helper.find_leftover_files(root))
