"""The update sources in the Cleanup dialog (UPDATE_SOURCES.md S9; D10): a section per source that is on and can
clean up (`cleanup-scan` and `cleanup` in its manifest). Each is scanned when the dialog opens, in a thread of its
own; what it finds is checked by its `safety` (`safe` checked, `review` not, `info` shown and never removable), and
the section's own Clean runs the source's `cleanup` of the checked items in the progress dialog: one step per source,
never inside package work. Afterwards the source is scanned again.

Toolkit-free: `SourceCleanup` tells the Cleanup dialog's view (kram.app.cache.CleanupView) what to draw.
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from ..i18n import _, ngettext
from ..sources import client, context
from ..sources.client import Outcome
from ..sources.manifest import Manifest
from .columns import human_size
from .ports import CANCEL, Button, Question, Ui, view_ref
from .source_apply import SourceJob, SourceRun

SAFETIES = ("safe", "review", "info")


@dataclass
class CleanupItem:
    id: str
    title: str
    detail: str = ""
    size: int | None = None
    safety: str = "review"
    checked: bool = False

    @property
    def removable(self) -> bool:
        return self.safety != "info"

    @property
    def size_text(self) -> str:
        return human_size(self.size) if self.size is not None else ""


@dataclass
class SourceSection:
    source_id: str
    name: str
    icons: tuple[str, ...]
    scanning: bool = True
    error: str = ""
    items: list[CleanupItem] = field(default_factory=list)

    @property
    def checked(self) -> list[CleanupItem]:
        return [i for i in self.items if i.checked and i.removable]

    @property
    def status(self) -> str:
        """The line under the section's name."""
        if self.scanning:
            return _("Searching…")
        if self.error:
            return _("Could not search: {error}").format(error=self.error)
        if not self.items:
            return _("Nothing found.")
        size = sum(i.size or 0 for i in self.items if i.removable)
        n = len(self.items)
        return ngettext("{n} item found, {size}.", "{n} items found, {size}.", n).format(n=n, size=human_size(size))

    @property
    def selected(self) -> str:
        """What Clean removes, beside its button; "" when nothing is checked."""
        checked = self.checked
        if not checked:
            return ""
        size = sum(i.size or 0 for i in checked)
        return ngettext("{n} checked, {size}", "{n} checked, {size}", len(checked)).format(
            n=len(checked), size=human_size(size))

    @property
    def can_clean(self) -> bool:
        return not self.scanning and bool(self.checked)


def items_of(result: dict) -> list[CleanupItem]:
    """A `cleanup-scan` result's items (SOURCES_PROTOCOL.md §6): what does not fit the protocol is left out, an unknown
    safety is taken as `review` (unchecked)."""
    out = []
    for raw in result.get("items", []):
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not raw["id"]:
            continue
        safety = raw.get("safety") if raw.get("safety") in SAFETIES else "review"
        size = raw.get("size") if type(raw.get("size")) is int and raw["size"] >= 0 else None
        title = raw.get("title") if isinstance(raw.get("title"), str) and raw["title"] else raw["id"]
        detail = raw.get("detail") if isinstance(raw.get("detail"), str) else ""
        out.append(CleanupItem(raw["id"], title, detail, size, safety, checked=safety == "safe"))
    return out


class SourceCleanup:
    """`other`: kram.app.other_updates.OtherUpdates (the installed sources, the main loop's post, the network).
    `run_helper(None, title, done, sources=run)` shows a run in the progress dialog (Browser.run_helper)."""

    def __init__(self, other, view, ui: Ui, run_helper: Callable | None):
        self._other, self._view, self._ui, self._run_helper = other, view_ref(view), ui, run_helper
        self.sections: dict[str, SourceSection] = {}
        self._manifests: dict[str, Manifest] = {}
        self._closed = False

    def start(self) -> None:
        """Every source that is on and can clean up, scanned at once; the view gets their sections (maybe none)."""
        for m in self._other.sources if self._other is not None else []:
            if self._other.on(m.id) and m.supports("cleanup-scan") and m.supports("cleanup"):
                self._manifests[m.id] = m
                self.sections[m.id] = SourceSection(m.id, m.translate(m.name), self._other.icons(m))
        self._view.show_sources(list(self.sections.values()))
        for source_id in self.sections:
            self.scan(source_id)

    def close(self) -> None:
        self._closed = True  # results that arrive later are for a dialog that is gone

    # ---------------------------------------------------------------- scanning

    def scan(self, source_id: str) -> None:
        section, m = self.sections[source_id], self._manifests[source_id]
        section.scanning, section.error = True, ""
        self._show(section)
        post, network = self._other._post, self._other._network

        def run() -> None:
            out = client.run(m, "cleanup-scan", context.user(network()))
            post(lambda: self._scanned(source_id, out))
        self._start(run, source_id)

    def _start(self, run: Callable[[], None], source_id: str) -> None:
        threading.Thread(target=run, name=f"kram-source-scan-{source_id}", daemon=True).start()

    def _scanned(self, source_id: str, out: Outcome) -> None:
        if self._closed:
            return
        section = self.sections[source_id]
        section.scanning = False
        if out.ok:
            section.items = items_of(out.data)
        else:
            section.items, section.error = [], out.message + (f" ({out.detail})" if out.detail else "")
        self._show(section)

    def _show(self, section: SourceSection) -> None:
        if not self._closed:
            self._view.show_source(section)

    # ---------------------------------------------------------------- choosing and cleaning

    def set_checked(self, source_id: str, item_id: str, on: bool) -> None:
        section = self.sections.get(source_id)
        item = next((i for i in section.items if i.id == item_id), None) if section else None
        if item is None or not item.removable or item.checked == on:
            return
        item.checked = on
        self._view.set_source_clean(source_id, section.can_clean, section.selected)

    def clean(self, source_id: str) -> None:
        """Clean: the checked items, after a question when some of them may still be wanted (`review`)."""
        section = self.sections.get(source_id)
        if section is None or not section.can_clean or self._run_helper is None:
            return
        checked = section.checked
        review = [i for i in checked if i.safety == "review"]
        if not review:
            self._run(section, checked)
            return
        question = Question(
            _("Clean up {source}").format(source=section.name),
            ngettext("Remove {n} item of {source}?", "Remove {n} items of {source}?", len(checked)).format(
                n=len(checked), source=section.name),
            (Button("remove", _("Remove"), "destructive"), CANCEL),
            informative=_("Some of them may still be wanted, such as the data of a removed app:") + "\n"
            + "\n".join(i.title for i in review), default="cancel", icon="warning")
        self._ui.ask(question, lambda answer: answer == "remove" and self._run(section, checked))

    def _run(self, section: SourceSection, items: list[CleanupItem]) -> None:
        if self._closed:
            return
        job = SourceJob(section.source_id, section.name, self._manifests[section.source_id],
                        {i.id: i.title for i in items}, command="cleanup")
        run = SourceRun([job], self._other._post, self._other._network)
        self._view.set_source_clean(section.source_id, False, section.selected)
        self._run_helper(None, _("Cleaning up {source}").format(source=section.name),
                         lambda _result: self._closed or self.scan(section.source_id), sources=run)
