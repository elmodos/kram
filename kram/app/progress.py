"""A helper request's progress, from the helper's events: the line above the bars, the two bars, the log and the
OpenPGP key question; then, for Apply, the updates of the update sources, each source in turn (kram.app.source_apply,
UPDATE_SOURCES.md S8). The front end's dialog shows what `Progress` tells its `ProgressView`."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from ..core.cache import PACKAGEKIT_BLOCKED
from ..i18n import N_, _, ngettext
from .columns import human_size
from .ports import Question, Ui, view_ref
from .source_apply import SourceJob, SourceRun

STEP_TEXT = {"install": N_("Installing {nevra}"), "remove": N_("Removing {nevra}"),
             "cleanup": N_("Cleaning up the old copy of {nevra}"),
             "script": N_("Running scriptlet {script} of {nevra}")}
# libdnf5's action names in the helper's "resolved" event
RESOLVED_ACTIONS = {"Install": N_("install"), "Upgrade": N_("upgrade"), "Downgrade": N_("downgrade"),
                    "Reinstall": N_("reinstall"), "Remove": N_("remove"), "Replaced": N_("old copy"),
                    "Reason Change": N_("reason change")}
# what the package bar counts; "Replaced" (the old copy rpm erases after an upgrade, downgrade or reinstall) and
# reason changes are no package of their own
COUNTED = ("Install", "Upgrade", "Downgrade", "Reinstall", "Remove")
# Kram's own messages from the helper, by the key of a "log" event (kram_helper.log) or of a failed "done"
# (kram_helper.fail); unknown keys fall back to the English text. What dnf says is shown as it comes
HELPER_MESSAGES = {
    "no_space": N_("Not enough disk space on {mount}: {size} more is needed"),
    "command": N_("Running: {command}"),
    "loading_repos": N_("Loading repositories…"),
    "refreshing": N_("Refreshing repository metadata…"),
    "mirror_failure": N_("Mirror unavailable: {url}: {error}"),
    "script_error": N_("Scriptlet {script} of {nevra} failed"),
    "key_imported": N_("Imported key {key_id}"),
    "copying_package": N_("Copying {name}…"),
    "files_removed": N_("Files removed: {count}"),
    "file_removed": N_("Removed {path}"),
    "repo_not_changed": N_("Could not change repository {repo}"),
    "command_failed": N_("Command failed: {command}"),
    "lock_not_installed": N_("Only installed packages can be locked: {names}"),
    "files_not_removed": N_("Files not removed: {count}"),
    "file_changed": N_("{path}: the file changed after it was checked"),
    "file_not_removed": N_("{path}: {error}"),
    "not_root": N_("The helper must run as root"),
    "cancelled": N_("Cancelled. Nothing was changed."),
    "repos_skipped": N_("Repositories skipped, their metadata could not be downloaded: {names}"),
}
FAILED_NAMES_SHOWN = 3  # the repositories named on the stage line; the log has them all
SCRIPT_OUTPUT_INDENT = "    "  # a scriptlet's output in the log, under the line that says it runs
STAGE_KEYS = ("loading_repos", "refreshing")  # helper messages that also replace the line above the progress bars


LOG_SHOWN_KEY = "progress/log_shown"  # "Details" expanded; shared by every front end
WAITING = N_("Waiting for authentication…")
BUSY = N_("Another operation is still running. Try again when it has finished.")


def shows_rpm(request: dict) -> bool:
    """The Installation bar: only requests that run an rpm transaction."""
    return request.get("op") in ("transaction", "local_install")


def can_cancel(request: dict) -> bool:
    """The Cancel button: Apply changes and a package file's installation, until rpm starts (kram_helper.run_goal)."""
    return shows_rpm(request)


def shows_download(request: dict) -> bool:
    """The Download bar: everything but a cleanup that only deletes."""
    return not (request.get("op") == "clean_cache" and request.get("target") != "dnf_metadata")


@dataclass(frozen=True)
class Stage:
    """The line above the bars. `kind` "done": `text` in bold, then `detail`; "warning": the same in the warning
    colour (it went through, but not all of it); "error": "Error:" in bold, then `detail`, all in the error colour."""
    text: str
    kind: Literal["", "done", "warning", "error"] = ""
    detail: str = ""


@dataclass(frozen=True)
class Bar:
    """`maximum` 0: busy, without a value."""
    value: int
    maximum: int


BUSY_BAR = Bar(0, 0)


class ProgressView(Protocol):
    def show_stage(self, stage: Stage) -> None: ...

    def show_download(self, bar: Bar, label: str | None) -> None:
        """`label` None: the label stays as it is."""
        ...

    def show_rpm(self, bar: Bar, label: str | None) -> None: ...

    def append_log(self, line: str) -> None: ...

    def reveal_log(self) -> None:
        """Expand a collapsed "Details" for a warning or an error, without changing the remembered choice."""
        ...

    def allow_cancel(self, on: bool) -> None:
        """The Cancel button, which a dialog shows only where `Progress.shows_cancel` says, is usable while `on`. Off
        when the user cancels, when the rpm transaction starts and when the request is over; on again when the
        update sources start after dnf."""
        ...

    def request_done(self, ok: bool) -> None:
        """The request is over: the bars, their labels and Cancel go away (they would read as work still going on),
        and the dialog may close now (and closes itself after a success, if the user wants)."""
        ...


class Progress:
    def __init__(self, client, request: dict | None, view: ProgressView, ui: Ui,
                 now: Callable[[], datetime] = datetime.now, sources: SourceRun | None = None,
                 ended: Callable[[bool], None] | None = None):
        """`client`: kram.ipc.client.HelperClient. `ui` asks the key question. `sources`: the update sources to
        apply after the request went well; `request` None: those alone, without the helper. `ended(ok)`: once
        everything is over (the request and the sources after it), before the dialog may close; `ok`: the helper's
        request went well."""
        self.client, self.request, self._view, self._ui, self._now = client, request or {}, view_ref(view), ui, now
        self._ended = ended
        self.sources = sources if sources is not None and sources.jobs else None
        self.helper = request is not None
        self.ok = False  # the helper's request went well (no request: True once the sources ran)
        self.sources_ok = True  # every update of the sources was applied
        self.result: dict = {}  # the helper's final "done" event
        self.running = True
        self._downloads: dict[int, tuple[float, float]] = {}  # id -> (done, total)
        self._download_names: dict[int, str] = {}  # id -> what it downloads (a repository's name, a package)
        self.warning: Stage | None = None  # it went through with errors: repositories skipped (REPO_WARNING)
        self._rpm_count = 0
        self._rpm_position = 0  # the packages rpm has started
        # the packages' own scriptlets (kram_helper.expected_scripts): steps of the Installation bar besides the
        # packages; triggers are not among them
        self._scripts = 0
        self._scripts_done = 0
        self._rpm_over = False  # the transaction is over: only now is the bar full
        # from the "resolved" event: rpm counts the erase of a replaced copy as a step of its own, so the bar
        # counts packages instead, and that erase is not shown as a removal
        self._replaced: set[str] = set()
        self._packages = 0
        self._started: set[tuple[str, str]] = set()
        self._last_logged: tuple[str, str] | None = None  # (step, nevra) of the last rpm line in the log
        self._connected = False  # the helper's signals reach this only while it is running the request
        self.cancellable = can_cancel(self.request) if self.helper else self.sources is not None  # Cancel works now
        self.cancelling = False  # the user cancelled; the helper has not said yet whether it stopped in time
        self._in_sources = False
        self._done_count = 0  # the updates of the running source that have ended
        # what the dialog shows
        # checks after Reload: their log and the busy bar, nothing to count
        self.checks = self.sources is not None and all(j.command == "check" for j in self.sources.jobs)
        self.shows_rpm = shows_rpm(self.request) or (self.sources is not None and not self.checks)
        self.shows_download = (shows_download(self.request) if self.helper else False) or self.sources is not None
        self.shows_cancel = (can_cancel(self.request) if self.helper else False) or self.sources is not None

    def start(self) -> bool:
        """Send the request. False when the helper is busy with another one: nothing is connected then, since a
        progress left connected to the helper would answer its questions for the rest of the session. Without a
        request: the update sources start."""
        if not self.helper:
            self._start_sources()
            return True
        if not self.client.request(self.request):
            return False
        self.client.event.connect(self.on_event)
        self.client.failed.connect(self.on_failed)
        self._connected = True
        return True

    def cancel(self) -> None:
        """The Cancel button: the helper stops the download, and its "done" says so. Too late once rpm has started:
        the button is off by then, but a click may cross the helper's word that it starts."""
        if not (self.cancellable and self.running):
            return
        self._no_cancel()
        self.cancelling = True
        if self._in_sources:
            self.sources.cancel()
        else:
            self.client.cancel()
        self._view.show_stage(Stage(_("Cancelling…")))
        self._append(_("Cancelling…"))

    def _no_cancel(self) -> None:
        if self.cancellable:
            self.cancellable = False
            self._view.allow_cancel(False)

    def stop(self) -> None:
        if self._connected:
            self._connected = False
            self.client.event.disconnect(self.on_event)
            self.client.failed.disconnect(self.on_failed)

    def _append(self, text: str) -> None:
        self._view.append_log(f"{self._now():%H:%M:%S}  {text}")

    def on_event(self, ev: dict) -> None:
        kind = ev.get("event")
        if kind == "log":
            if ev.get("key") == "script_error":
                self._append(_("ERROR: {message}").format(message=helper_text(ev, "text")))
                self._view.reveal_log()
            else:
                self._append(helper_text(ev, "text"))
            if ev.get("key") in STAGE_KEYS and not self.cancelling:  # the password was accepted: say what runs instead
                self._view.show_stage(Stage(helper_text(ev, "text")))
        elif kind == "resolved":
            n = len(ev["items"])
            if not self.cancelling:  # "Cancelling…" stays
                self._view.show_stage(Stage(ngettext("The transaction has {n} package. Downloading…",
                                                     "The transaction has {n} packages. Downloading…", n).format(n=n)))
            width = max((len(action_text(i["action"])) for i in ev["items"]), default=0)
            for item in ev["items"]:
                self._append(f"{action_text(item['action']):>{width}}  {item['nevra']}")
            self._replaced = {i["nevra"] for i in ev["items"] if i["action"] == "Replaced"}
            self._packages = sum(1 for i in ev["items"] if i["action"] in COUNTED)
        elif kind == "download":
            self._on_download(ev)
        elif kind == "rpm":
            self._on_rpm(ev)
        elif kind == "question":
            self._on_question(ev)
        elif kind == "done":
            self._finish(ev)

    def _on_download(self, ev: dict) -> None:
        i = ev["id"]
        if "name" in ev:
            self._download_names[i] = ev["name"]
            self._append(_("Downloading {name}").format(name=ev["name"]))
        if ev.get("end"):
            _done, total = self._downloads.get(i, (0, 0))
            self._downloads[i] = (total, total)
            if not ev.get("ok") and not ev.get("cancelled"):
                name = self._download_names.get(i)
                self._append(_("Download failed: {name}: {error}").format(name=name, error=ev.get("msg")) if name
                             else _("Download failed: {error}").format(error=ev.get("msg")))
        else:
            self._downloads[i] = (ev.get("done", 0), ev.get("total", 0))
        done = sum(d for d, _t in self._downloads.values())
        total = sum(t for _d, t in self._downloads.values())
        if total > 0:
            # a full bar reads as "finished": the servers that have not said their size yet are not in `total`, and
            # the metadata still has to be read afterwards
            self._view.show_download(Bar(int(1000 * done / total), 0 if done >= total else 1000),
                                     _("Downloaded {done} of {total}").format(done=human_size(int(done)),
                                                                              total=human_size(int(total))))

    def _on_rpm(self, ev: dict) -> None:
        step = ev.get("step")
        self._no_cancel()
        if self.cancelling:
            self.cancelling = False
            self._append(_("Too late to cancel: the installation has already started."))
        self._view.show_download(Bar(1000, 1000), None)
        if step == "prepare":
            if "scripts" in ev:  # the helper's own; rpm's transaction_start says "prepare" again without it
                self._scripts = max(0, int(ev["scripts"]))
            self._view.show_stage(Stage(_("Preparing the rpm transaction…")))
        elif step == "element":
            # libdnf5 numbers the transaction elements from 0
            if not self._packages:  # no "resolved" event: rpm's own steps are all there is
                self._rpm_count = ev["count"]
                self._set_rpm_position(ev["index"] + 1)
        elif step in STEP_TEXT:
            if step == "remove" and ev["nevra"] in self._replaced:
                step = "cleanup"
            elif step in ("install", "remove") and self._packages:
                self._started.add((step, ev["nevra"]))
                self._rpm_count = self._packages
                self._set_rpm_position(len(self._started))
            text = _(STEP_TEXT[step]).format(nevra=ev["nevra"], script=ev.get("script", ""))
            self._view.show_stage(Stage(text))
            if step == "script":
                self._append(text)
            # "start" and the first "progress" of a package both come with done == 0: log it once
            elif ev.get("done") == 0 and self._last_logged != (step, ev["nevra"]):
                self._last_logged = (step, ev["nevra"])
                self._append(text)
        elif step == "script_done":
            self._on_script_done(ev)
            if "trigger" not in str(ev.get("script", "")):  # another package's trigger is not in the count
                self._scripts_done += 1
                if self._packages and not self._rpm_count:  # a %pretrans runs before the first package
                    self._rpm_count = self._packages
                self._set_rpm_position(self._rpm_position)

    def _on_script_done(self, ev: dict) -> None:
        """What the scriptlet printed, under the line that said it runs; rpm's code 1 is a failure it went on
        after (a critical one, 2, is the helper's "script_error" log that follows)."""
        for line in ev.get("output", "").splitlines():
            if line.strip():
                self._append(SCRIPT_OUTPUT_INDENT + line.rstrip())
        if ev.get("code") == 1:
            self._append(_("WARNING: {message}").format(
                message=_("Scriptlet {script} of {nevra} failed; rpm went on with the transaction").format(
                    script=ev.get("script", ""), nevra=ev.get("nevra", ""))))
            self._view.reveal_log()

    def _set_rpm_position(self, position: int) -> None:
        """The Installation bar: the packages started and the scriptlets ended, of both counts; it is full only once
        the transaction is over (the triggers that follow are not counted)."""
        self._rpm_position = position
        count, scripts = self._rpm_count, self._scripts
        index, done = min(position, count), min(self._scripts_done, scripts)
        steps = max(count + scripts, 1)
        value = steps if self._rpm_over else min(index + done, steps - 1)
        label = (_("Package {index} of {count}, scriptlet {done} of {scripts}").format(
                     index=index, count=count, done=done, scripts=scripts) if scripts
                 else _("Package {index} of {count}").format(index=index, count=count))
        self._view.show_rpm(Bar(value, steps), label)

    def _on_question(self, ev: dict) -> None:
        if ev.get("kind") != "gpg_key":
            self.client.answer(ev["id"], False)
            return
        when = datetime.fromtimestamp(ev["timestamp"]).strftime("%Y-%m-%d") if ev.get("timestamp") else "?"
        text = _("Import the OpenPGP key used to verify packages?\n\n"
                 "User: {user}\nFingerprint: {fingerprint}\nCreated: {created}\nFrom: {url}").format(
            user=", ".join(ev.get("user_ids", [])), fingerprint=ev.get("fingerprint"), created=when, url=ev.get("url"))

        def answered(answer: str | None) -> None:
            yes = answer == "yes"
            self._append((_("Key {key_id}: importing") if yes else _("Key {key_id}: rejected")).format(
                key_id=ev.get("key_id")))
            self.client.answer(ev["id"], yes)
        self._ui.ask(Question(_("Import key"), text), answered)

    def _finish(self, ev: dict) -> None:
        self.running = False
        self.ok = bool(ev.get("ok"))
        self.result = ev
        self._no_cancel()
        self.cancelling = False
        if ev.get("stage") == "cancelled":
            self._view.show_download(Bar(0, 1), None)  # stops the busy animation
            self._view.show_stage(Stage(_("Cancelled."), "done", _("Nothing was changed.")))
            self._append(_("Cancelled. Nothing was changed."))
        elif self.ok:
            self._view.show_download(Bar(1, 1), None)
            if self._rpm_count:
                self._rpm_over = True
                self._scripts_done = self._scripts  # a scriptlet rpm skipped is not left owing
                self._set_rpm_position(self._rpm_count)
            else:
                self._view.show_rpm(Bar(1, 1), None)
            self.warning = repo_warning(ev)
            if self.warning is not None:
                self._view.show_stage(self.warning)
                names = ", ".join(str(r.get("name") or r.get("id") or "?") for r in ev["failed_repos"])
                self._append(self.warning.text + " " + _(HELPER_MESSAGES["repos_skipped"]).format(names=names))
                self._view.reveal_log()
            else:
                self._view.show_stage(Stage(_("Done."), "done", _("Packages downloaded.") if ev.get("download_only")
                                            else ""))
                self._append(_("Done."))
        else:
            error = helper_text(ev, "error") or _("unknown error")
            if ev.get("stage") == "locked":
                error = _("Another package operation is running: {process}. Try again when it has finished.").format(
                    process=ev.get("process", "?"))
            elif ev.get("stage") == "packagekit" and ev.get("reason") in PACKAGEKIT_BLOCKED:
                error = _(PACKAGEKIT_BLOCKED[ev["reason"]])
            self._show_error(error, ev.get("details") or [])
        if self.sources is not None:
            if (self.ok and not ev.get("download_only")) or (self.checks and ev.get("stage") != "cancelled"):
                self._start_sources()  # the sources are checked even when the repositories could not be refreshed
                return
            self._skip_sources(_("The updates of other sources are not applied: the package changes did not go "
                                 "through.") if not self.ok else
                               _("The updates of other sources are not applied when the packages are only "
                                 "downloaded."))
        self._request_done(self.ok)

    def on_failed(self, message: str) -> None:
        self.running = False
        self._no_cancel()
        self._show_error(message, [])
        if self.sources is not None:
            self._skip_sources(_("The other update sources were not checked.") if self.checks else
                               _("The updates of other sources are not applied: the package changes did not go "
                                 "through."))
        self._request_done(False)

    # ---------------------------------------------------------------- the update sources (S8)

    def _skip_sources(self, why: str) -> None:
        self.sources_ok = False
        self._append(why)

    def _start_sources(self) -> None:
        self.running = True
        self._in_sources = True
        self.cancellable = True
        self._view.allow_cancel(True)
        # at once: without the helper, the dialog would still say it waits for the authentication
        if not self._failed():
            self._view.show_stage(Stage(self.sources.jobs[0].started_text()))
        self.sources.start(self)

    def _failed(self) -> bool:
        """The helper's request failed and its error is shown: the checks that follow keep to the log."""
        return self.helper and not self.ok

    def source_started(self, job: SourceJob, index: int) -> None:
        self._done_count = 0
        if not self.cancelling and not self._failed():
            self._view.show_stage(Stage(job.started_text()))
        self._append(job.started_text())
        if job.command == "check":
            self._view.show_download(BUSY_BAR, job.name)
            return
        self._view.show_download(BUSY_BAR, _("Download"))
        self._set_items(job)

    def _set_items(self, job: SourceJob) -> None:
        count = len(job.names)
        self._view.show_rpm(Bar(min(self._done_count, count), max(count, 1)),
                            job.position_text(min(self._done_count + 1, count), count))

    def source_event(self, job: SourceJob, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "log":
            self._append(str(ev.get("text", "")))
        elif kind == "progress":
            name = job.item_name(str(ev.get("id", "")))
            stage = ev.get("stage")
            text = job.stage_text(stage, name)
            if not self.cancelling:
                self._view.show_stage(Stage(f"{job.name}: {text}"))
            done, total = ev.get("done"), ev.get("total")
            if stage == "download" and type(total) is int and total > 0 and type(done) is int:
                self._view.show_download(Bar(int(1000 * min(done, total) / total), 0 if done >= total else 1000),
                                         _("Downloaded {done} of {total}").format(done=human_size(done),
                                                                                  total=human_size(total)))
            elif stage != "download":
                self._view.show_download(Bar(1, 1), None)
        elif kind == "item":
            name = job.item_name(str(ev.get("id", "")))
            self._done_count += 1
            if ev.get("ok") is True:
                self._append(job.item_text(name))
            else:
                message = str(ev.get("message") or "") or _("unknown error")
                self._append(_("ERROR: {message}").format(message=f"{name}: {message}"))
                self._view.reveal_log()
            self._set_items(job)

    def source_ended(self, job: SourceJob) -> None:
        out = job.outcome
        if out is not None and not out.ok:
            self._append(_("ERROR: {message}").format(message=job.summary()))
            if out.detail:
                self._append("  " + out.detail)
            for line in out.stderr.splitlines()[-10:]:
                if line.strip():
                    self._append("  " + line.rstrip())
            self._view.reveal_log()

    def sources_done(self, cancelled: bool) -> None:
        self.running = False
        self._in_sources = False
        self._no_cancel()
        self.cancelling = False
        jobs = self.sources.jobs
        self.sources_ok = all(j.ok for j in jobs)
        if not self.helper:
            self.ok = True
        if self.checks and not self.ok:  # the repositories failed: that error stays, the checks are in the log
            for job in jobs:
                self._append(job.summary())
            self._request_done(False)
            return
        for job in jobs:
            self._append(job.summary())
        summary = "; ".join(j.summary() for j in jobs) + "."
        self._view.show_download(Bar(1, 1) if self.sources_ok else Bar(0, 1), None)
        if cancelled:
            self._view.show_stage(Stage(_("Cancelled."), "done", summary))
        elif self.sources_ok and self.warning is not None:  # the skipped repositories are still the news
            self._view.show_stage(Stage(self.warning.text, "warning", f"{self.warning.detail} {summary}"))
        elif self.sources_ok:
            self._view.show_stage(Stage(_("Done."), "done", summary))
        else:
            self._view.show_stage(Stage(_("Error:"), "error", summary))
            self._view.reveal_log()
        self._request_done(self.ok and self.sources_ok)

    def _request_done(self, ok: bool) -> None:
        """First `ended`, then the view: the view may close the dialog at once (Close when finished
        successfully), and what `ended` started is then already under way."""
        if self._ended is not None:
            ended, self._ended = self._ended, None
            ended(self.ok)
        # with a warning the dialog stays open, though it went through: Close when finished successfully waits
        self._view.request_done(ok and self.warning is None)

    def _show_error(self, message: str, details: list[str]) -> None:
        self._view.show_download(Bar(0, 1), None)  # stops the busy animation
        self._view.show_stage(Stage(_("Error:"), "error", (message.splitlines() or [_("unknown error")])[0]))
        self._append(_("ERROR: {message}").format(message=message))
        for d in details:
            self._append("  " + d)
        self._view.reveal_log()


def repo_warning(ev: dict) -> Stage | None:
    """A "done" that went through with repositories skipped (kram_helper.failed_repos): the warning that names them,
    or None."""
    failed = [r for r in ev.get("failed_repos") or () if isinstance(r, dict)]
    if not failed:
        return None
    if ev.get("all_failed"):
        return Stage(_("Done with errors."), "warning",
                     _("No repository could be refreshed: check the network connection."))
    names = [str(r.get("name") or r.get("id") or "?") for r in failed]
    shown = ", ".join(names[:FAILED_NAMES_SHOWN]) + ("…" if len(names) > FAILED_NAMES_SHOWN else "")
    return Stage(_("Done with errors."), "warning",
                 ngettext("Could not refresh {n} repository: {names}", "Could not refresh {n} repositories: {names}",
                          len(names)).format(n=len(names), names=shown))


def helper_text(ev: dict, field: str) -> str:
    """A helper message translated by its key, else its English `field` ("text" of a log, "error" of a done)."""
    template = HELPER_MESSAGES.get(ev.get("key"))
    if template is None:
        return ev.get(field, "")
    try:
        return _(template).format(**ev.get("params", {}))
    except (KeyError, IndexError):  # a translation with wrong placeholders must not break the log
        return ev.get(field, "")


def action_text(action: str) -> str:
    return _(RESOLVED_ACTIONS[action]) if action in RESOLVED_ACTIONS else action
