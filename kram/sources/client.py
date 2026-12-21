"""Runs one command of an update source and reads its answer (SOURCES_PROTOCOL.md §3).

A fresh process per command: the request goes to its stdin as one JSON object, the answer comes back on stdout as JSON
lines, events first and the result (or error) last; stderr is its log. `run` blocks until the process has ended, so it
is called from a worker thread or from the oneshot checker, never from a GUI thread. Events reach `on_event` in the
calling thread as they arrive.

Cancel and timeout stop the source with SIGTERM, then SIGKILL after TERM_GRACE seconds.
"""
import json
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .. import __version__
from ..i18n import _, language
from . import PROTOCOL, config, secrets
from .manifest import Manifest

TERM_GRACE = 10.0          # seconds between SIGTERM and SIGKILL (SOURCES_PROTOCOL.md §1)
STDERR_KEEP = 64 * 1024    # the end of the log kept for the error message and bug reports
EVENTS = ("progress", "item", "log", "row")  # what reaches on_event; other types are a newer source's additions: ignored
TRIGGERS = ("timer", "watch", "user", "apply")
LOCKED = "locked"  # Kram's own error code, never a source's: the keyring holding its secret is locked


@dataclass(frozen=True)
class Context:
    """What Kram tells the source about this run (SOURCES_PROTOCOL.md §3, §5)."""
    trigger: str            # timer, watch, user or apply
    network: bool = False   # may it use the network
    metered: bool = False
    interactive: bool = False  # a person is waiting (Kram's window)


@dataclass
class Outcome:
    """How a run ended.

    kind:
      result     the source answered with its result (`data`); with `cancelled`, the part done before Cancel
      error      the source answered with an error (`data`: code, message)
      cancelled  stopped by Cancel without a result
      timeout    stopped because it took longer than allowed
      crashed    ended without a result or an error, or could not be started
      garbage    wrote something that is not the protocol on stdout; stopped
    """
    kind: str
    data: dict = field(default_factory=dict)
    stderr: str = ""
    returncode: int | None = None
    cancelled: bool = False
    detail: str = ""        # crashed / garbage: what exactly (English, for the log)

    @property
    def ok(self) -> bool:
        return self.kind == "result"

    @property
    def code(self) -> str:
        return str(self.data.get("code", "")) if self.kind == "error" else self.kind

    @property
    def message(self) -> str:
        """One line for the user, translated."""
        if self.kind == "error":
            return str(self.data.get("message") or self.data.get("code") or _("The update source reported an error."))
        return {"result": "",
                "cancelled": _("Cancelled."),
                "timeout": _("The update source did not answer in time."),
                "crashed": _("The update source stopped unexpectedly."),
                "garbage": _("The update source gave an answer Kram cannot read.")}.get(self.kind, "")


def state_root() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "kram" / "sources"


def request(manifest: Manifest, command: str, context: Context, ids: Sequence[str] = (),
            given: dict[str, str] | None = None) -> dict:
    """The request on the source's stdin. `secrets` holds the values of its `secret` settings (protocol 1.1): `given`,
    or else those kept for it, read with the desktop's unlock prompt only when a person is waiting (secrets.Locked
    otherwise)."""
    if context.trigger not in TRIGGERS:
        raise ValueError(f"unknown trigger {context.trigger!r}")
    req = {"protocol": PROTOCOL, "command": command, "kram_version": __version__,
           "settings_file": str(config.path(manifest.id)),
           "state_dir": str(state_root() / manifest.id),
           "context": asdict(context)}
    if command in ("apply", "cleanup"):
        req["ids"] = list(ids)
    found = given if given is not None else secrets.for_request(manifest, unlock=context.interactive)
    if found:
        req["secrets"] = found  # absent when none: a source of protocol 1.0 never sees the key
    return req


def environment() -> dict[str, str]:
    env = dict(os.environ)
    if lang := language():
        env["LANGUAGE"] = lang  # the source speaks Kram's language, also where Kram's differs from the session's
    return env


def run(manifest: Manifest, command: str, context: Context, *, ids: Sequence[str] = (),
        on_event: Callable[[dict], None] | None = None, timeout: float | None = None,
        cancel: threading.Event | None = None, env: dict[str, str] | None = None,
        term_grace: float = TERM_GRACE, extra: dict | None = None,
        on_stdout: Callable[[bytes], None] | None = None, secrets_given: dict[str, str] | None = None) -> Outcome:
    """Runs `command` of the source and returns how it ended. `cancel` set stops it (SIGTERM, later SIGKILL).
    `extra` is merged into the request: the conformance test's unknown field, wrong protocol and made-up secrets.
    `on_stdout` sees every line of stdout as it came, from a reader thread: the conformance test looks for a leak.
    `secrets_given` replaces the kept secrets (the conformance test's made-up ones; the background check's, read
    without unlocking). A locked keyring where no one can unlock it ends the run as the `locked` error, Kram's own."""
    try:
        req = {**request(manifest, command, context, ids, secrets_given), **(extra or {})}
    except secrets.Locked:
        return Outcome("error", data={"type": "error", "code": LOCKED,
                                      "message": _("The keyring is locked: unlock it, then check again.")})
    Path(req["state_dir"]).mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen([str(manifest.exec), command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=Path.home(), env=env if env is not None else environment(),
                                start_new_session=True)
    except OSError as e:
        return Outcome("crashed", detail=f"cannot start {manifest.exec}: {e}")
    return _Run(proc, on_event, timeout, cancel, term_grace, on_stdout).wait(req)


class _Run:
    def __init__(self, proc: subprocess.Popen, on_event, timeout, cancel, term_grace, on_stdout=None) -> None:
        self.proc = proc
        self.on_event = on_event
        self.on_stdout = on_stdout
        self.deadline = None if timeout is None else time.monotonic() + timeout
        self.cancel = cancel or threading.Event()
        self.term_grace = term_grace
        self.lines: queue.Queue[bytes | None] = queue.Queue()
        self.stderr = bytearray()
        self.terminated = False   # Kram sent SIGTERM
        self.kill_at = 0.0
        self.cancelled = False    # because of Cancel
        self.timed_out = False

    def wait(self, req: dict) -> Outcome:
        out = threading.Thread(target=self._read_stdout, daemon=True, name="kram-source-stdout")
        out.start()
        err = threading.Thread(target=self._read_stderr, daemon=True, name="kram-source-stderr")
        err.start()
        try:
            self.proc.stdin.write(json.dumps(req).encode() + b"\n")
            self.proc.stdin.close()
        except OSError:
            pass  # it ended or closed stdin already: what it says on stdout tells the rest
        last, garbage = self._read_answer()
        if garbage:
            self._stop()
        returncode = self._reap()
        err.join(timeout=1)
        if self.on_stdout:
            out.join(timeout=1)  # every line seen, also those after a garbage one
        return self._outcome(last, garbage, returncode)

    def _read_answer(self) -> tuple[dict | None, str]:
        """The final line (result or error) and, if the source broke the protocol, why."""
        last: dict | None = None
        while True:
            line = self._next_line()
            if line is None:
                return last, ""
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                return last, f"not JSON on stdout: {line[:200]!r}"
            if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
                return last, f"not a protocol object on stdout: {line[:200]!r}"
            if last is not None:
                return last, f"a line after the {last['type']}: {line[:200]!r}"
            if obj["type"] in ("result", "error"):
                last = obj
            elif obj["type"] in EVENTS and self.on_event:
                self.on_event(obj)

    def _next_line(self) -> bytes | None:
        while True:  # Cancel and the deadline are looked at before every line: a chatty source must stop too
            if self.cancel.is_set() and not self.terminated:
                self.cancelled = True
                self._terminate()
            if self.deadline is not None and time.monotonic() > self.deadline and not self.terminated:
                self.timed_out = True
                self._terminate()
            if self.terminated and time.monotonic() > self.kill_at and self.proc.poll() is None:
                self.proc.kill()
            try:
                return self.lines.get(timeout=0.1)
            except queue.Empty:
                pass

    def _terminate(self) -> None:
        self.terminated = True
        self.kill_at = time.monotonic() + self.term_grace
        try:
            self.proc.send_signal(signal.SIGTERM)
        except ProcessLookupError:
            pass

    def _stop(self) -> None:
        """A source that broke the protocol: stop it, it is not to be trusted with the rest."""
        if self.proc.poll() is None:
            self._terminate()
            try:
                self.proc.wait(timeout=self.term_grace)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def _reap(self) -> int:
        while True:
            try:
                return self.proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                if self.cancel.is_set() and not self.terminated:
                    self.cancelled = True
                    self._terminate()
                if self.terminated and time.monotonic() > self.kill_at:
                    self.proc.kill()

    def _read_stdout(self) -> None:
        for line in self.proc.stdout:
            if self.on_stdout:
                self.on_stdout(line)
            self.lines.put(line)
        self.lines.put(None)

    def _read_stderr(self) -> None:
        while chunk := self.proc.stderr.read1(4096):
            self.stderr += chunk
            del self.stderr[:-STDERR_KEEP]

    def _outcome(self, last: dict | None, garbage: str, returncode: int) -> Outcome:
        log = self.stderr.decode(errors="replace")
        cancelled = self.cancelled
        common = {"stderr": log, "returncode": returncode, "cancelled": cancelled}
        if garbage:
            return Outcome("garbage", detail=garbage, **common)
        if last is not None and last["type"] == "error":
            if last.get("code") == "cancelled" and self.timed_out:
                return Outcome("timeout", data=last, **common)  # it answered our SIGTERM: the time ran out
            if last.get("code") == "cancelled" and cancelled:
                return Outcome("cancelled", data=last, **common)
            return Outcome("error", data=last, **common)
        if last is not None and (returncode == 0 or cancelled):
            return Outcome("result", data=last, **common)
        if self.timed_out:
            return Outcome("timeout", **common)
        if cancelled:  # killed by our SIGTERM before it could answer: still a cancel, not a crash (S0.2)
            return Outcome("cancelled", **common)
        if last is not None:
            return Outcome("crashed", detail=f"exit status {returncode} after its result", **common)
        return Outcome("crashed", detail=f"exit status {returncode} without a result", **common)
