"""Which .repo files Kram may delete. The helper checks the same again (repo_files_to_remove)."""
import os

from ...core.repo_files import Removal

REPO_DIR = "/etc/yum.repos.d"  # must match kram_helper.REPO_DIR


def removal(path: str, owner: str | None) -> Removal:
    if not path:
        return Removal.NO_FILE
    if owner:  # wherever it is: removing the package is what removes the repository
        return Removal.OWNED
    if os.path.dirname(os.path.normpath(path)) != REPO_DIR or not path.endswith(".repo"):
        return Removal.SYSTEM
    return Removal.ALLOWED
