"""The system's package manager behind one interface (kram.backends.base). The rest of Kram asks `system_backend()`
and imports no backend by name."""
from functools import cache

from .base import Backend


@cache
def system_backend() -> Backend:
    """The one backend of this installation, picked on the first call and kept. dnf is the only one there is: a second
    one is told apart here. Cheap: a backend loads its libraries only when it is first asked for something that needs
    them (the tray and the update check must not pay for them)."""
    from .dnf.backend import DnfBackend
    return DnfBackend()
