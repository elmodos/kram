"""What a simulated upgrade to another release found (the backend's simulate_upgrade). Plain data."""
from collections.abc import Callable
from dataclasses import dataclass, field

Report = Callable[[str, dict], None]  # (message key, its parameters); called on the thread that runs the simulation


@dataclass(slots=True)
class AuditResult:
    target: str
    resolved: bool                                  # some way of doing the upgrade exists
    blockers: list[str] = field(default_factory=list)  # why it does not work without removing packages
    upgrades: int = 0
    installs: int = 0
    removed: list[str] = field(default_factory=list)
    # removed name -> what it requires that the target does not provide
    removal_needs: dict[str, list[str]] = field(default_factory=dict)
    downgrades: list[str] = field(default_factory=list)  # "name 1.2-3 → 1.1-9"
    replaced: list[str] = field(default_factory=list)   # "name → the package taking over"
    orphaned: list[str] = field(default_factory=list)   # no package of that name in the target, nothing takes over
    empty_repos: list[str] = field(default_factory=list)
    download: int = 0
    needed: int = 0                                 # download plus what the installed system grows by
    free: int = 0
