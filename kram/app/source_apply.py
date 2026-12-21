"""Applying the marked updates of the update sources (UPDATE_SOURCES.md S8; D9): after dnf, each source's `apply`
in turn, never two at once, in a worker thread (a source's `cleanup` from the Cleanup dialog runs the same way, S9); what they report comes back on the main loop to a `Listener` (the
progress of kram.app.progress). Cancel stops the running source (SIGTERM, then SIGKILL) and skips the rest.

Toolkit-free; the source's own words (its log, an item's message, an error) are shown as they come.
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ..core.mainloop import Post
from ..i18n import N_, _, ngettext
from ..sources import client
from ..sources.client import Context, Outcome
from ..sources.context import Network
from ..sources.manifest import Manifest

# an item's stage in a "progress" event (SOURCES_PROTOCOL.md §6)
STAGE_TEXT = {"download": N_("Downloading {name}"), "install": N_("Installing {name}"),
              "verify": N_("Verifying {name}"), "other": N_("Updating {name}")}


@dataclass
class SourceJob:
    """One source's part of an Apply: its marked updates, by id, with the names the list shows; or of a cleanup:
    the items checked in the Cleanup dialog (`command` "cleanup"); or its check after Reload (`command` "check", no
    names: its log is shown, then how many updates it has)."""
    source_id: str
    name: str
    manifest: Manifest
    names: dict[str, str]                  # id → name, in the order of the names
    command: str = "apply"
    applied: set[str] = field(default_factory=set)   # what its "item" events said went well
    failed: dict[str, str] = field(default_factory=dict)  # id → the source's message
    outcome: Outcome | None = None         # None: not run (skipped after Cancel, or not reached)

    @property
    def ids(self) -> list[str]:
        return list(self.names)

    def item_name(self, item_id: str) -> str:
        return self.names.get(item_id, item_id)

    def summary(self) -> str:
        """One line for the end of the run: what came of this source."""
        out = self.outcome
        if out is None:
            return _("{source}: skipped").format(source=self.name)
        if out.kind == "cancelled":
            return _("{source}: cancelled").format(source=self.name)
        if out.ok and self.command == "check":
            n = sum(isinstance(i, dict) for i in out.data.get("items", []) or [])
            if out.cancelled:
                return _("{source}: cancelled").format(source=self.name)
            if not n:
                return _("{source}: no updates").format(source=self.name)
            return ngettext("{source}: {n} update", "{source}: {n} updates", n).format(source=self.name, n=n)
        if out.ok:
            ok, failed = _count(out.data.get("ok"), len(self.applied)), _count(out.data.get("failed"), len(self.failed))
            if self.command == "cleanup":
                text = ngettext("{source}: {n} item removed", "{source}: {n} items removed", ok).format(
                    source=self.name, n=ok)
            else:
                text = ngettext("{source}: {n} update applied", "{source}: {n} updates applied", ok).format(
                    source=self.name, n=ok)
            if failed:
                text += ", " + ngettext("{n} failed", "{n} failed", failed).format(n=failed)
            if out.cancelled:
                text += ", " + _("then cancelled")
            return text
        return _("{source}: {error}").format(source=self.name, error=out.message)

    def started_text(self) -> str:
        if self.command == "check":
            return _("Checking {source} for updates…").format(source=self.name)
        return (_("Cleaning up {source}…") if self.command == "cleanup" else _("Updating {source}…")).format(
            source=self.name)

    def stage_text(self, stage: object, name: str) -> str:
        """What a "progress" event says is going on."""
        if self.command == "cleanup":
            return _("Removing {name}").format(name=name)
        return _(STAGE_TEXT.get(stage, STAGE_TEXT["other"])).format(name=name)

    def item_text(self, name: str) -> str:
        """An item that went well, for the log."""
        return (_("Removed {name}") if self.command == "cleanup" else _("Updated {name}")).format(name=name)

    def position_text(self, index: int, count: int) -> str:
        """The bar's label."""
        return (_("{source}: item {index} of {count}") if self.command == "cleanup" else
                _("{source}: update {index} of {count}")).format(source=self.name, index=index, count=count)

    @property
    def ok(self) -> bool:
        """Everything it was asked for was applied."""
        out = self.outcome
        return out is not None and out.ok and not out.cancelled and not self.failed and not out.data.get("failed")

    def done_ids(self) -> set[str]:
        """The updates that were applied: the ones its items said so, or all of them when a result without failures
        came without item events."""
        if self.applied or self.outcome is None or not self.outcome.ok:
            return set(self.applied)
        return set() if self.failed or self.outcome.data.get("failed") or self.outcome.cancelled else set(self.names)


def _count(value: object, fallback: int) -> int:
    return value if type(value) is int and value >= 0 else fallback


class Listener(Protocol):
    """What a run tells, on the main loop."""

    def source_started(self, job: SourceJob, index: int) -> None: ...

    def source_event(self, job: SourceJob, event: dict) -> None: ...

    def source_ended(self, job: SourceJob) -> None: ...

    def sources_done(self, cancelled: bool) -> None: ...


class SourceRun:
    """`finished(jobs)` once every job has ended or was skipped, on the main loop and before the listener hears it:
    the owner (kram.app.other_updates) drops the marks of what was applied and checks the sources again."""

    def __init__(self, jobs: list[SourceJob], post: Post, network: Callable[[], Network],
                 finished: Callable[[list[SourceJob]], None] = lambda _jobs: None,
                 ended: Callable[[SourceJob], None] = lambda _job: None):
        """`ended(job)`: as each job ends, before the listener hears it."""
        self.jobs = jobs
        self._post, self._network, self._finished, self._job_ended = post, network, finished, ended
        self._cancel = threading.Event()
        self._listener: Listener | None = None
        self.running = False

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def start(self, listener: Listener) -> None:
        self._listener = listener
        self.running = True
        self._start(self._run)

    def cancel(self) -> None:
        self._cancel.set()

    def _start(self, run: Callable[[], None]) -> None:
        threading.Thread(target=run, name="kram-source-apply", daemon=True).start()

    def _run(self) -> None:
        net = self._network()
        checks = self.jobs and all(j.command == "check" for j in self.jobs)
        ctx = Context("user" if checks else "apply", network=net.online, metered=net.metered, interactive=True)
        try:
            for index, job in enumerate(self.jobs):
                if self._cancel.is_set():
                    break
                self._post(lambda j=job, i=index: self._listener.source_started(j, i))

                def event(ev: dict, j=job) -> None:
                    self._post(lambda: self._on_event(j, ev))
                outcome = client.run(job.manifest, job.command, ctx, ids=job.ids, on_event=event, cancel=self._cancel)
                self._post(lambda j=job, o=outcome: self._ended(j, o))
        finally:
            self._post(self._done)

    def _on_event(self, job: SourceJob, ev: dict) -> None:
        if ev.get("type") == "item" and isinstance(ev.get("id"), str):
            if ev.get("ok") is True:
                job.applied.add(ev["id"])
                job.failed.pop(ev["id"], None)
            else:
                job.failed[ev["id"]] = str(ev.get("message") or "")
        self._listener.source_event(job, ev)

    def _ended(self, job: SourceJob, outcome: Outcome) -> None:
        job.outcome = outcome
        self._job_ended(job)
        self._listener.source_ended(job)

    def _done(self) -> None:
        self.running = False
        self._finished(self.jobs)
        self._listener.sources_done(self._cancel.is_set())
