"""Sizes of the package caches (Settings → Package Cache). The backend counts
(measure_caches) and cleans the user's own cache, the helper cleans the others."""
import os
from dataclasses import dataclass

from ..helper import kram_helper
from ..i18n import N_

# why the helper refuses to clean PackageKit's cache (kram_helper.packagekit_blocker)
PACKAGEKIT_BLOCKED = {
    "offline": N_("An offline update is prepared. Install or cancel it first."),
    "transaction": N_("PackageKit is working right now. Try again when it has finished."),
}


@dataclass(frozen=True)
class Usage:
    size: int = 0
    files: int = 0


@dataclass(frozen=True)
class CacheReport:
    """One field per cache; None when this system does not have that cache."""
    dnf_packages: Usage | None
    dnf_metadata: Usage | None
    user: Usage | None
    packagekit: Usage | None
    packagekit_blocker: str | None
    dnf_dir: str = ""
    user_dir: str = ""
    packagekit_release: str = ""  # its only release folder; empty when there are several

    def locations(self) -> dict[str, tuple[str, str]]:
        """Field name -> (where its files are, the folder to open). The packages are spread over a folder per
        repository, and the path says so."""
        pk = kram_helper.PACKAGEKIT_CACHE
        if self.packagekit_release:
            metadata = os.path.join(pk, self.packagekit_release, "metadata")
            packagekit = (os.path.join(metadata, "*", "packages"), metadata)
        else:
            packagekit = (os.path.join(pk, "*", "metadata", "*", "packages"), pk)
        return {
            "dnf_packages": (os.path.join(self.dnf_dir, "*", "packages"), self.dnf_dir),
            "dnf_metadata": (self.dnf_dir, self.dnf_dir),
            "user": (self.user_dir, self.user_dir),
            "packagekit": packagekit,
        }
