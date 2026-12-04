"""The update sources Kram knows of before they are installed (UPDATE_SOURCES.md S4): the settings window lists one
as "not installed", with Mark for Installation, when the program it updates is on the system and its package is not.

Its texts are Kram's own, in Kram's catalog: the source's catalog comes with its package.
"""
import shutil
from dataclasses import dataclass

from ..i18n import _


@dataclass(frozen=True)
class Known:
    id: str
    name: str
    description: str
    icon: str
    package: str
    needs: str  # the program whose presence makes the source worth offering


def known() -> tuple[Known, ...]:
    return (
        Known("flatpak", _("Flatpak"),
              _("Updates of the Flatpak apps and runtimes, of the system and your own, and cleaning up the unused "
                "ones."),
              "application-x-addon", "kram-source-flatpak", "flatpak"),
    )


def missing(installed: set[str]) -> list[Known]:
    """The known sources not among the `installed` ids whose program is on the system."""
    return [k for k in known() if k.id not in installed and shutil.which(k.needs)]
