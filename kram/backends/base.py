"""What Kram needs from the system's package manager: the `Backend` interface, its `Catalog`, and `Capabilities`.

The interface holds what the callers in kram.app, the front ends and the update checker really use, no more. The data
that goes through it is defined in kram.core (model, history, mirrors, local_rpm, …), which no backend is imported
from. Requests that need root do not go through here but through the helper (kram.ipc, kram.helper).
"""
from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:  # the update check imports this module every time: it must not pay for these
    from ..core.cache import CacheReport
    from ..core.history import HistoryItem, HistoryTransaction, PackageState
    from ..core.leftovers import LeftoverReport
    from ..core.local_rpm import LocalRpm, VerifyResult
    from ..core.mainloop import Post
    from ..core.mirrors import Mirror, MirrorSource, Probe, SpeedTest
    from ..core.model import CatalogSnapshot, LocalTarget, PkgDetails, RepoInfo, TransactionPreview
    from ..core.net import NetError, Request
    from ..core.repo_files import Removal
    from ..core.upgrade_audit import AuditResult, Report

Key = tuple[str, str]  # PkgRow.key: (name, arch)

# UpdateSummary.severity, from the highest advisory type among the upgrades
LOW, MEDIUM, HIGH = "low", "medium", "high"


class Cancelled(Exception):
    """A job ended because its `cancel` event was set: the application is closing, or the user cancelled it."""


@dataclass(frozen=True)
class Capabilities:
    """The features of Kram that not every package manager has. What a backend lacks is not offered to the user, and
    the methods for it are never called."""
    groups: bool = False              # package groups that can be installed, upgraded and removed (comps)
    environments: bool = False        # whole desktops made of groups
    copr: bool = False                # Settings → COPR
    mirrors: bool = False             # choosing among a repository's mirrors: mirror_source and what follows it
    advisories: bool = False          # an upgrade's type and severity: security, bug fix, enhancement
    upgrade_simulation: bool = False  # what moving to the next release would do: simulate_upgrade


@dataclass(frozen=True)
class UpdateSummary:
    count: int
    severity: str               # LOW, MEDIUM or HIGH
    security: int               # how many of the `count` packages fix a security advisory
    metadata_age: int | None    # seconds since the newest repository refresh; None: no metadata at all


class Catalog(Protocol):
    """The packages of the system and its repositories. Not thread-safe: `load` first, and every method on the one
    worker thread (kram.core.worker); only `capabilities_ready` may be read from any thread."""

    # ---- the list
    def load(self, provides: Iterable[tuple[str, bool]] = (), on_wait: Callable[[], None] | None = None,
             cancel: threading.Event | None = None) -> CatalogSnapshot:
        """`provides`: the (capability, is a glob) questions of the custom filters, answered in the snapshot.
        `on_wait`: called when another package manager holds the lock. `cancel`: ends such a wait (Cancelled)."""
        ...

    def blocked_upgrades(self) -> dict[Key, str]:
        """The upgrades that cannot be installed now -> why ("" when it is not known yet, see blocked_reason)."""
        ...

    def blocked_reason(self, key: Key) -> str: ...

    def upgradable_groups(self, keys: Iterable[str]) -> set[str]:
        """Those of the installed groups and environments (GroupInfo.key) that an upgrade would change."""
        ...

    def repo_package_counts(self) -> Counter[str]: ...

    # ---- one package, searches
    def details(self, key: Key) -> PkgDetails: ...

    @property
    def capabilities_ready(self) -> bool:
        """Whether a Provides search runs at once, or first has to build its index."""
        ...

    def search_provides(self, text: str) -> list[Key]: ...

    def provides_keys(self, capability: str, glob: bool) -> frozenset[Key]: ...

    def search_files(self, text: str) -> list[Key]: ...

    def find_provider(self, reldep: str) -> Key | None: ...

    # ---- transactions, dry-run; the requests are the helper's
    def resolve(self, request: dict, sizes: bool = True) -> TransactionPreview: ...

    def removal_dependents(self, remove: list[str]) -> list[Key]:
        """The installed packages that would have to go with `remove`."""
        ...

    def conflict_removals(self, request: dict) -> list[Key]:
        """The installed packages whose removal would make a `request` that does not resolve possible."""
        ...

    # ---- a package file
    def open_local(self, path: str) -> LocalTarget: ...

    def resolve_local(self, path: str, action: str, exclude_weak: list[str], sizes: bool = True
                      ) -> TransactionPreview: ...

    def forget_local(self) -> None: ...

    # ---- history
    def history(self) -> list[HistoryTransaction]:
        """The transactions, the newest first, without their packages."""
        ...

    def history_items(self, ids: list[int]) -> dict[int, tuple[HistoryItem, ...]]: ...

    def package_states(self, keys: Iterable[Key]) -> dict[Key, PackageState]:
        """What the system has now of these packages, for planning an undo."""
        ...


class Backend(Protocol):
    """A package manager. Making one is cheap and loads no library. The methods that read the system are slow and
    belong on a worker thread; those marked "any thread" are quick and read nothing."""

    capabilities: Capabilities
    # glob patterns of the files that change when the packages or the repositories do: what the update checker
    # compares before it counts again
    watched_files: tuple[str, ...]

    @property
    def compare_versions(self) -> Callable[[str, str], int]:
        """Negative, 0 or positive, as for a sort. Any thread. A property that returns the function: a table sort
        calls it a few hundred thousand times."""
        ...

    def new_catalog(self) -> Catalog:
        """Loads the package manager's library, not yet any package."""
        ...

    def equivalent_command(self, request: dict) -> str:
        """The command lines that do what the helper's `request` does, one per line. Any thread."""
        ...

    # ---- the update checker
    def update_summary(self) -> UpdateSummary:
        """The upgrades that can be installed now, from the cached metadata: no network."""
        ...

    def is_lock_error(self, error: BaseException) -> bool:
        """`error` (of update_summary) says that another package manager holds the lock. Any thread."""
        ...

    # ---- the installed system
    def file_owners(self, paths: Iterable[str]) -> dict[str, str]:
        """path -> name of the package that owns it, for the paths a package owns."""
        ...

    def current_session(self) -> tuple[str, frozenset[str]]:
        """(the running desktop's name, the packages it cannot run without). Read once, by `Catalog.load`: any thread
        after that."""
        ...

    # ---- a package file
    def read_local_package(self, path: str) -> LocalRpm:
        """Header, signature and checksum; hashes the whole file. Any worker thread, not only the catalog's."""
        ...

    def verify_command(self, package: LocalRpm) -> list[str]:
        """The program that checks the installed files of `package`, run as the user. Any thread."""
        ...

    def parse_verify(self, output: str) -> VerifyResult: ...

    # ---- cleanup
    def measure_caches(self) -> CacheReport: ...

    def clean_user_cache(self) -> None: ...

    def find_leftovers(self) -> LeftoverReport: ...

    def classify_leftovers(self, found: list[dict], unreadable: int) -> LeftoverReport:
        """The report of what the helper found with root's rights."""
        ...

    # ---- repositories
    def repository_removal(self, path: str, owner: str | None) -> Removal:
        """Whether the repository configured in the file `path`, which the package `owner` owns, can be removed. Any
        thread."""
        ...

    def mirror_source(self, repo: RepoInfo, variables: Mapping[str, str]) -> MirrorSource | None:
        """Where `repo` takes its mirrors from; None when it has a single address. Any thread."""
        ...

    def fetch_mirrors(self, source: MirrorSource, *, post: Post, done: Callable[[list[Mirror]], None],
                      failed: Callable[[NetError], None]) -> Request:
        """Asks on a thread of its own; `done` or `failed` through `post`. Any thread."""
        ...

    def speed_test(self, mirrors: list[Mirror], post: Post, on_probe: Callable[[Mirror, Probe], None],
                   on_done: Callable[[], None]) -> SpeedTest:
        """Not started yet. Any thread."""
        ...

    # ---- the next release
    def simulate_upgrade(self, target: str, cancel: threading.Event, report: Report) -> AuditResult:
        """What moving to the release `target` would do, never run. Downloads metadata; `report` follows it. Raises
        Cancelled once `cancel` is set."""
        ...
