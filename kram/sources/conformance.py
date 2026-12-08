"""Runs an update source against SOURCES_PROTOCOL.md without changing the system (§8).

    python3 -m kram.sources.conformance /usr/share/kram/sources/flatpak.toml
    python3 -m kram.sources.conformance --destructive tests/data/sources/fake/fake.toml   # in a container only

Prints one line per check and ends with status 0 when every check passed, 1 otherwise. `apply` and `cleanup` change
the system: they run only with --destructive, and the command line refuses that outside a container.
"""
import argparse
import os
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import client, validate
from .client import Context, Outcome
from .manifest import Manifest, ManifestError, load

CHECK_LIMIT = 30.0   # seconds a check with network false may take
TERM_LIMIT = 10.0    # seconds between SIGTERM and the end of the process (SOURCES_PROTOCOL.md §1)
TERM_AFTER = 0.5     # the SIGTERM test sends the signal this long after the start
UNKNOWN_FIELD = {"conformance_unknown_field": {"added_by": "a newer Kram"}}
OFFLINE = Context("user", network=False, interactive=False)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


class _Events:
    """Collects the protocol problems of the events a run sends."""
    def __init__(self) -> None:
        self.problems: list[str] = []
        self.count = 0

    def __call__(self, event: dict) -> None:
        self.count += 1
        self.problems += validate.event(event)


def _describe(out: Outcome) -> str:
    text = out.kind if out.kind != "error" else f"error {out.code}: {out.message}"
    if out.detail:
        text += f" ({out.detail})"
    if out.kind in ("crashed", "garbage", "error") and out.stderr.strip():
        text += "; the end of its log: " + out.stderr.strip().splitlines()[-1][:200]
    return text


class _Leaks:
    """The made-up value of every `secret` setting, passed in `secrets` on every run, and what the runs wrote where
    one could turn up (§3: never on stdout, stderr or in state_dir)."""
    def __init__(self, manifest: Manifest) -> None:
        token = uuid.uuid4().hex[:12]
        self.secrets = {s.id: f"conformance-{s.id}-{token}" for s in manifest.settings if s.type == "secret"}
        self.state_dir = client.state_root() / manifest.id
        self.stdout: list[bytes] = []
        self.stderr: list[str] = []

    def check(self) -> Check:
        name = "the secrets appear nowhere in stdout, stderr or state_dir"
        found = []
        for ident, value in self.secrets.items():
            where = [w for w, text in (("stdout", b"".join(self.stdout).decode(errors="replace")),
                                       ("stderr", "".join(self.stderr))) if value in text]
            where += [str(f.relative_to(self.state_dir)) for f in _files(self.state_dir) if _holds(f, value)]
            if where:
                found.append(f"{ident} in {', '.join(where)}")
        return Check(name, not found, "; ".join(found) or f"{len(self.secrets)} secret(s), {len(self.stdout)} lines")


def _files(folder: Path) -> list[Path]:
    return sorted(Path(root) / name for root, dirs, files in os.walk(folder) for name in dirs + files)


def _holds(path: Path, value: str) -> bool:
    if value in path.name:
        return True
    try:
        return path.is_file() and not path.is_symlink() and value.encode() in path.read_bytes()
    except OSError:
        return False


def run_checks(path: Path, *, destructive: bool = False, env: dict[str, str] | None = None,
               check_limit: float = CHECK_LIMIT, term_limit: float = TERM_LIMIT) -> list[Check]:
    """Every check of §8 on the source of the manifest at `path`, in order. `env` is the source's environment
    (default: what Kram gives it)."""
    try:
        manifest = load(path)
    except ManifestError as e:
        return [Check("the manifest validates", False, str(e))]
    checks = [Check("the manifest validates", True, f"{manifest.id}, {manifest.exec}")]
    if not os.access(manifest.exec, os.X_OK):
        return checks + [Check("the program can be run", False, f"{manifest.exec} is not an executable file")]
    leaks = _Leaks(manifest)

    def run(command: str, context: Context = OFFLINE, *, extra: dict | None = None,
            **kw) -> tuple[Outcome, _Events, float]:
        events = _Events()
        started = time.monotonic()
        if leaks.secrets:
            extra = {"secrets": leaks.secrets, **(extra or {})}
        out = client.run(manifest, command, context, on_event=events, env=env, term_grace=term_limit, extra=extra,
                         on_stdout=leaks.stdout.append, **kw)
        leaks.stderr.append(out.stderr)
        return out, events, time.monotonic() - started

    checks += _runs(manifest, run, destructive, check_limit, term_limit)
    if leaks.secrets:
        checks.append(leaks.check())
    return checks


def _runs(manifest: Manifest, run, destructive: bool, check_limit: float, term_limit: float) -> list[Check]:
    checks = []
    first, events, took = run("check", timeout=check_limit)
    checks.append(_answered("check answers offline", first, events, took, check_limit))
    if not first.ok:
        return checks + _protocol_checks(run, check_limit, term_limit)
    checks.append(_valid("the check result is valid", validate.check_result(manifest, first.data)))
    second, events, took = run("check", timeout=check_limit)
    checks.append(_answered("check answers a second time", second, events, took, check_limit))
    if second.ok:
        checks.append(_stable_ids(first.data, second.data))
    checks += _protocol_checks(run, check_limit, term_limit)
    if manifest.supports("cleanup-scan"):
        checks += _cleanup_scan(manifest, run, check_limit)
    if destructive:
        checks += _destructive(manifest, run, first.data)
    return checks


def _answered(name: str, out: Outcome, events: _Events, took: float, limit: float) -> Check:
    if not out.ok:
        return Check(name, False, _describe(out))
    if events.problems:
        return Check(name, False, "; ".join(events.problems))
    return Check(name, True, f"{took:.1f} s of {limit:.0f} s")


def _valid(name: str, problems: list[str]) -> Check:
    return Check(name, not problems, "; ".join(problems[:10]) + (" …" if len(problems) > 10 else ""))


def _ids(data: dict) -> list[str]:
    return sorted(str(i.get("id")) for i in data.get("items", []) if isinstance(i, dict))


def _stable_ids(first: dict, second: dict) -> Check:
    a, b = _ids(first), _ids(second)
    if a == b:
        return Check("the ids are stable between two checks", True, f"{len(a)} items")
    changed = sorted(set(a) ^ set(b))
    return Check("the ids are stable between two checks", False, "differ: " + ", ".join(changed[:5]))


def _protocol_checks(run, check_limit: float, term_limit: float) -> list[Check]:
    checks = []
    out, events, _ = run("check", extra=UNKNOWN_FIELD, timeout=check_limit)
    checks.append(Check("an unknown request field is ignored", out.ok and not events.problems,
                        "" if out.ok else _describe(out)))
    out, _, _ = run("check", extra={"protocol": 99}, timeout=check_limit)
    checks.append(Check("protocol 99 is answered with the protocol error", out.kind == "error" and out.code == "protocol",
                        _describe(out)))
    cancel = threading.Event()
    threading.Timer(TERM_AFTER, cancel.set).start()
    out, _, took = run("check", cancel=cancel)
    if out.returncode == -9:
        checks.append(Check("SIGTERM during check ends it in time", False,
                            f"still running {term_limit:.0f} s after SIGTERM: killed"))
    elif out.kind not in ("result", "cancelled"):
        checks.append(Check("SIGTERM during check ends it in time", False, _describe(out)))
    else:
        detail = (f"ended {took - TERM_AFTER:.1f} s after SIGTERM" if out.cancelled
                  else f"answered in {took:.1f} s, before the signal")
        checks.append(Check("SIGTERM during check ends it in time", True, detail))
    return checks


def _cleanup_scan(manifest: Manifest, run, limit: float) -> list[Check]:
    out, events, took = run("cleanup-scan", timeout=limit)
    checks = [_answered("cleanup-scan answers offline", out, events, took, limit)]
    if out.ok:
        checks.append(_valid("the cleanup-scan result is valid", validate.scan_result(out.data)))
    return checks


def _destructive(manifest: Manifest, run, checked: dict) -> list[Check]:
    ids = _ids(checked)
    out, events, _ = run("apply", Context("apply", network=True, interactive=True), ids=ids)
    checks = [_valid("apply answers with valid events and result",
                     ([] if out.ok else [_describe(out)]) + events.problems
                     + (validate.apply_result(out.data) if out.ok else []))]
    if manifest.supports("cleanup"):
        scan, _, _ = run("cleanup-scan")
        safe = [i["id"] for i in scan.data.get("items", []) if isinstance(i, dict) and i.get("safety") == "safe"]
        out, events, _ = run("cleanup", Context("apply", network=True, interactive=True), ids=safe)
        checks.append(_valid("cleanup answers with valid events and result",
                             ([] if out.ok else [_describe(out)]) + events.problems
                             + (validate.apply_result(out.data) if out.ok else [])))
    return checks


def in_container() -> bool:
    return Path("/run/.containerenv").exists() or Path("/.dockerenv").exists()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m kram.sources.conformance",
                                     description="Checks an update source against docs/SOURCES_PROTOCOL.md.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--destructive", action="store_true",
                        help="also run apply (every update found) and cleanup (every safe item): in a container only")
    args = parser.parse_args(argv)
    if args.destructive and not in_container():
        parser.error("--destructive changes the system: run it in a container (podman, toolbox)")
    checks = run_checks(args.manifest, destructive=args.destructive)
    for check in checks:
        print(f"{'ok  ' if check.ok else 'FAIL'}  {check.name}" + (f": {check.detail}" if check.detail else ""))
    failed = sum(not c.ok for c in checks)
    print(f"{len(checks) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
