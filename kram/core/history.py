"""The transaction history as Kram shows it, and the marks that would undo a transaction. The backend's catalog reads
it (kram.backends.dnf.history). No Qt.

Undoing a transaction of packages is not `dnf5 history undo`: it turns the transaction into ordinary marks, which
the user sees in the list, can change, and applies like any other (see `plan_undo`). A transaction that also changed
comps groups or environments is undone as `dnf5 history undo` does (libdnf5 reverts it, the group records too):
groups are not marked, and package marks alone would leave them recorded as installed."""
import pwd
from dataclasses import dataclass
from enum import Enum

from ..i18n import _
from .marks import Action
from .model import Reason


class Change(Enum):
    """What a transaction did to a package: one of the rows `history_rows` makes of its items."""
    INSTALL = "install"
    UPGRADE = "upgrade"
    DOWNGRADE = "downgrade"
    REINSTALL = "reinstall"
    REMOVE = "remove"
    OBSOLETED = "obsoleted"   # replaced by another package that obsoletes it
    REASON = "reason"         # only its install reason changed
    UNREADABLE = "unreadable" # the groups of the transaction could not be read: nothing can be undone safely


@dataclass(frozen=True, slots=True)
class HistoryTransaction:
    id: int
    start: int            # seconds since the epoch
    user_id: int
    command: str          # dnf5's command line, "kram" for Kram's transactions, "" when not recorded
    comment: str
    ok: bool              # False: the transaction failed or never finished


@dataclass(frozen=True, slots=True)
class HistoryItem:
    """A package of a transaction, as dnf records it: an upgrade is two items, the new package (UPGRADE) and the
    one it replaced (REPLACED)."""
    name: str
    arch: str
    evr: str              # "1:2.3-4.fc44", the epoch only when not 0 (as libdnf5's Package.get_evr)
    action: str           # install, upgrade, downgrade, reinstall, remove, replaced, reason, other
    reason: Reason | None
    repo_id: str
    comps: str = ""       # "group" or "environment" for a comps item: `name` is its name, `arch` its id

    @property
    def key(self) -> tuple[str, str]:
        return self.name, self.arch


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """A line of a transaction as Kram shows it: an upgrade or downgrade in one line, from the old version to the
    new one."""
    change: Change
    name: str
    arch: str
    evr: str              # the version after the transaction; for a removal, the version removed
    old_evr: str          # upgrades and downgrades: the version before, else ""
    repo_id: str
    reason: Reason | None
    comps: str = ""       # "group" or "environment": a comps row, `name` its name, `arch` its id; not a package

    @property
    def key(self) -> tuple[str, str]:
        return self.name, self.arch


def user_name(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except (KeyError, OverflowError):
        return str(uid)


def command_label(command: str) -> str:
    return "Kram" if command == "kram" else command


def history_rows(items: tuple[HistoryItem, ...]) -> list[HistoryRow]:
    """The items of a transaction as Kram shows them: an upgrade or downgrade with the package it replaced in one
    row, a replaced package nothing of its name took the place of as obsoleted. Sorted by name."""
    replaced: dict[str, list[HistoryItem]] = {}
    for i in items:
        if i.action == "replaced":
            replaced.setdefault(i.name, []).append(i)
    rows = []
    comps = {"install": Change.INSTALL, "upgrade": Change.UPGRADE, "remove": Change.REMOVE, "reason": Change.REASON}
    for i in items:
        if i.comps == "unreadable":
            rows.append(HistoryRow(Change.UNREADABLE, "", "", "", "", "", None))
        elif i.comps:
            if i.action in comps:
                rows.append(HistoryRow(comps[i.action], i.name, i.arch, "", "", "", i.reason, comps=i.comps))
        elif i.action in ("upgrade", "downgrade", "reinstall"):
            olds = replaced.get(i.name, [])
            # the same arch first; an upgrade that changes the arch (noarch -> x86_64) replaced the other one
            old = next((o for o in olds if o.arch == i.arch), olds[0] if olds else None)
            if old is not None:
                olds.remove(old)
            change = {"upgrade": Change.UPGRADE, "downgrade": Change.DOWNGRADE, "reinstall": Change.REINSTALL}[i.action]
            rows.append(HistoryRow(change, i.name, i.arch, i.evr, old.evr if old and i.action != "reinstall" else "",
                                   i.repo_id, i.reason))
        elif i.action in ("install", "remove", "reason"):
            change = {"install": Change.INSTALL, "remove": Change.REMOVE, "reason": Change.REASON}[i.action]
            rows.append(HistoryRow(change, i.name, i.arch, i.evr, "", i.repo_id, i.reason))
    rows += [HistoryRow(Change.OBSOLETED, o.name, o.arch, o.evr, "", o.repo_id, o.reason)
             for olds in replaced.values() for o in olds]
    rows.sort(key=lambda r: (r.name, r.arch))
    return rows


def change_counts(rows: list[HistoryRow]) -> dict[Change, int]:
    """Per change, the packages (comps rows are not counted)."""
    counts: dict[Change, int] = {}
    for r in rows:
        if not r.comps and r.change is not Change.UNREADABLE:
            counts[r.change] = counts.get(r.change, 0) + 1
    return counts


def changes_comps(rows: list[HistoryRow]) -> bool:
    """Whether the transaction changed comps groups or environments: then it is undone by reverting it."""
    return any(r.comps for r in rows)


# ---------------------------------------------------------------- undo


@dataclass(frozen=True, slots=True)
class UndoStep:
    """A mark that undoes a row of the transaction. `instead_of`: the version the transaction removed, when another
    one is installed back because that one is no longer in the repositories."""
    key: tuple[str, str]
    action: Action
    evr: str = ""
    instead_of: str = ""


@dataclass(frozen=True, slots=True)
class UndoProblem:
    """A row of the transaction that cannot be undone, and why."""
    package: str          # name.arch
    why: str


@dataclass(frozen=True, slots=True)
class PackageState:
    """What the system has of a name.arch now: its installed versions (several for installonly packages such as the
    kernel), the versions in the enabled repositories, the newest of them, and the install reason."""
    installed: tuple[str, ...] = ()
    available: frozenset[str] = frozenset()
    candidate: str = ""
    reason: Reason | None = None
    installonly: bool = False  # kernels and the like: several versions are kept side by side


def plan_undo(rows: list[HistoryRow], state: dict[tuple[str, str], PackageState]) -> tuple[list[UndoStep],
                                                                                          list[UndoProblem]]:
    """The marks that take the system back to where it was before the transaction, as far as the repositories
    still allow, and the rows that cannot be undone. A package the transaction touched and something changed since
    is left alone: undoing it would undo the later change too."""
    steps: list[UndoStep] = []
    problems: list[UndoProblem] = []

    def problem(row: HistoryRow, why: str) -> None:
        problems.append(UndoProblem(f"{row.name}.{row.arch}", why))

    def changed_since(row: HistoryRow, now: PackageState) -> bool:
        if row.evr in now.installed:
            return False
        if now.installed:
            problem(row, _("changed since: {version} is installed now").format(version=", ".join(now.installed)))
        else:
            problem(row, _("removed since"))
        return True

    for row in rows:
        if row.comps:
            continue  # not a package: a transaction with comps rows is reverted instead, see changes_comps
        now = state.get(row.key, PackageState())
        if row.change is Change.REINSTALL:
            continue  # the same version before and after: nothing to undo
        if row.change is Change.INSTALL:
            if changed_since(row, now):
                continue
            if len(now.installed) > 1:
                # installonly (kernel): a removal mark takes name.arch, which would remove every version
                problem(row, _("several versions are installed; remove this one with dnf5 remove"))
            else:
                steps.append(UndoStep(row.key, Action.REMOVE))
        elif row.change in (Change.UPGRADE, Change.DOWNGRADE):
            if changed_since(row, now):
                continue
            if not row.old_evr:
                problem(row, _("the version it replaced is not recorded"))
            elif row.old_evr not in now.available:
                problem(row, _("version {version} is no longer in the repositories").format(version=row.old_evr))
            elif row.change is Change.UPGRADE:
                steps.append(UndoStep(row.key, Action.DOWNGRADE, row.old_evr))
            elif row.old_evr == now.candidate:
                steps.append(UndoStep(row.key, Action.UPGRADE))
            else:
                # Kram upgrades to the newest version only
                problem(row, _("version {version} is not the newest one in the repositories").format(
                    version=row.old_evr))
        elif row.change is Change.REMOVE:
            if row.evr in now.installed:
                problem(row, _("installed again since"))
            elif now.installed and not now.installonly:
                changed_since(row, now)  # another version of a package that keeps only one
            elif row.evr in now.available:
                steps.append(UndoStep(row.key, Action.INSTALL, row.evr))
            elif now.candidate:
                steps.append(UndoStep(row.key, Action.INSTALL, now.candidate, instead_of=row.evr))
            else:
                problem(row, _("no longer in the repositories"))
        elif row.change is Change.UNREADABLE:
            problem(row, _("the groups it changed could not be read"))
        elif row.change is Change.OBSOLETED:
            problem(row, _("replaced by another package that obsoletes it"))
        elif row.change is Change.REASON:
            if not now.installed:
                problem(row, _("removed since"))
            elif now.reason is not row.reason:
                continue  # changed again since, or already back
            elif row.reason is Reason.USER:
                steps.append(UndoStep(row.key, Action.MARK_DEP))
            elif row.reason in (Reason.DEPENDENCY, Reason.WEAK):
                steps.append(UndoStep(row.key, Action.MARK_USER))
            else:  # a group or external reason: Kram has no mark that sets it back
                problem(row, _("its install reason cannot be set back"))
    return steps, problems
