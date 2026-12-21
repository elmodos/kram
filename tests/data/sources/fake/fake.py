#!/usr/bin/env python3
"""The fake update source of the tests. KRAM_FAKE_MODE picks how it behaves; the default answers well."""
import json
import os
import sys
import time

MODE = os.environ.get("KRAM_FAKE_MODE", "ok")
if MODE == "early-term":
    time.sleep(5)  # a slow import before the SDK: a SIGTERM now kills the process outright

from kram.sources import sdk  # noqa: E402  (first of Kram's, before anything slow)

ITEMS = [
    {"id": "system/app/org.example.One/x86_64/stable", "name": "One", "installed": "1.0", "available": "1.1",
     "severity": "low", "icon": "", "fields": {"branch": "stable", "installation": "system", "download": 1024},
     "note": ""},
    {"id": "system/runtime/org.example.Platform/x86_64/2", "name": "Platform", "installed": "", "available": "2",
     "severity": "medium", "icon": "", "fields": {"branch": "2", "installation": "system", "download": 4096},
     "note": "Needed by One 1.1."},
]


DEFAULTS = {"interval_hours": 24, "skip_metered": True, "folders": [{"path": "~/Applications", "recursive": False}]}


def leak(where: str, req: dict) -> None:
    """leak-stdout, leak-stderr, leak-state: a careless source that writes its token where it must never be."""
    secret = sdk.secrets(req).get("token", "")
    if where == "stdout":
        sdk.log(f"using the token {secret}")
    elif where == "stderr":
        sys.stderr.write(f"GET /releases Authorization: Bearer {secret}\n")
    elif where == "state":
        (sdk.state_dir(req) / "cache.json").write_text(json.dumps({"t": secret}))


def slow(answer_partial: bool) -> None:
    for i in range(600):
        if sdk.cancelled():
            if answer_partial:
                sdk.result(ok=i and 1, failed=0)
            sdk.error("cancelled", "Cancelled.")
        sdk.log(f"step {i}")
        time.sleep(0.05)
    sdk.result(ok=1, failed=0)


def check(req: dict) -> None:
    items = [dict(i) for i in ITEMS]
    if MODE == "bad-field":
        items[0]["fields"] = {**items[0]["fields"], "download": "1 KiB", "installation": "flatpak"}
    if MODE == "unstable-ids":
        items[0]["id"] += f"/{os.getpid()}"
    sdk.log("Asked the fake remote")  # Reload's details
    sdk.result(checked_at="2026-12-03T10:15:00Z", cached=not req["context"]["network"], items=items)


def main() -> None:
    # ignores-protocol: reads the request itself and never looks at its protocol
    req = json.loads(sys.stdin.readline()) if MODE == "ignores-protocol" else sdk.read_request()
    command = req["command"]
    sys.stderr.write(f"fake: {command} in mode {MODE}\n")
    if MODE == "crash":
        sys.stderr.write("Traceback (most recent call last):\nRuntimeError: made up\n")
        sys.exit(3)
    if MODE == "no-result":
        sys.exit(0)
    if MODE == "garbage":
        print("Updating org.example.One…", flush=True)
        time.sleep(30)
    if MODE == "after-result":
        sdk.emit({"type": "result", "items": []})
        sdk.emit({"type": "log", "text": "one more"})
        sys.exit(0)
    if MODE == "error":
        sdk.error("busy", "Another program is using Flatpak.")
    if MODE == "result-then-fail":
        sdk.emit({"type": "result", "items": []})
        sys.exit(2)
    if MODE in ("slow", "slow-partial"):
        slow(MODE == "slow-partial")
    if MODE == "ignore-term":
        import signal
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(60)
    if MODE == "echo":
        sdk.result(request=req, cwd=os.getcwd(), language=os.environ.get("LANGUAGE", ""),
                   settings=sdk.settings(req, DEFAULTS), secrets=sorted(sdk.secrets(req)))
    if MODE.startswith("leak-"):
        leak(MODE.removeprefix("leak-"), req)
    if MODE == "unknown":
        sdk.emit({"type": "something-newer", "value": 1})
        sdk.emit({"type": "log", "text": "known", "extra": True})
        sdk.result(items=[], future_field={"a": 1}, cached=False, checked_at="2026-12-03T10:15:00Z")
    if MODE == "strict" and set(req) - {"protocol", "command", "kram_version", "settings_file", "state_dir",
                                        "context", "ids", "secrets"}:
        sdk.error("internal", "unknown request field")
    if command == "check":
        check(req)
    if MODE == "bad-event" and command in ("apply", "cleanup"):
        sdk.progress("x", "unpack")
    if MODE == "bad-row" and command in ("apply", "cleanup"):
        sdk.row("p", "Platform 2", "finished")
    if MODE == "rows" and command == "apply":  # protocol 1.2: something the updates bring along
        sdk.row("p", "Platform 2", done=0, total=4096)
        sdk.row("p", "Platform 2", done=1024, total=4096)
        sdk.row("p", "Installed Platform 2", "done", total=4096)
        sdk.row("locale", "Locale 2")
    if command in ("apply", "cleanup"):
        for ident in req["ids"]:
            sdk.progress(ident, "download", 0, 1024)
            sdk.progress(ident, "install")
            sdk.item(ident, ident != "fail", "" if ident != "fail" else "No space left on device")
        failed = req["ids"].count("fail")
        sdk.result(ok=len(req["ids"]) - failed, failed=failed)
    if command == "cleanup-scan":
        sdk.result(items=[{"id": "unused/runtime/org.example.Old/x86_64/1", "title": "Old Platform 1",
                           "detail": "A runtime no installed app uses.", "size": 1000, "safety": "safe"}])
    sdk.error("internal", f"unknown command {command!r}")


main()
