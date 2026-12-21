"""Whether Kram may remove a repository; the backend decides (repository_removal)."""
from enum import Enum


class Removal(Enum):
    ALLOWED = "allowed"
    OWNED = "owned"      # a package's file: it comes back with the package's next update
    SYSTEM = "system"    # not the administrator's file: the distribution's own (dnf: /usr/share/dnf5/repos.d)
    NO_FILE = "no-file"  # defined without a file (command line, a plugin)
