"""Running an update source (docs/SOURCES_PROTOCOL.md §3–§6) against the fake one in tests/data/sources/fake: the
request it gets, the events and the result it gives, and every way it can break the protocol."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from kram.sources import client, config, manifest
from kram.sources.client import Context

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "tests" / "data" / "sources" / "fake" / "fake.toml"
CHECK = Context("user", network=True, interactive=True)


@pytest.fixture(autouse=True)
def _homes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()


def env(mode: str = "ok") -> dict[str, str]:
    """The fake runs the checkout's SDK: it needs the checkout on its path (a real source runs with python3 -I)."""
    return {**client.environment(), "PYTHONPATH": str(ROOT), "KRAM_FAKE_MODE": mode}


def run(mode: str = "ok", command: str = "check", context: Context = CHECK, **kw) -> client.Outcome:
    return client.run(manifest.load(FAKE), command, context, env=env(mode), **kw)


def test_check_returns_the_items_and_the_log():
    out = run()
    assert out.ok and out.returncode == 0 and out.message == ""
    assert [i["name"] for i in out.data["items"]] == ["One", "Platform"]
    assert out.data["cached"] is False
    assert "fake: check in mode ok" in out.stderr


def test_the_request_carries_what_the_protocol_says(tmp_path):
    out = run("echo", context=Context("timer", network=False, metered=True))
    req = out.data["request"]
    assert req["protocol"] == 1 and req["command"] == "check" and req["kram_version"]
    assert req["context"] == {"trigger": "timer", "network": False, "metered": True, "interactive": False}
    assert req["settings_file"].endswith("/kram/sources/fake.toml")
    assert req["state_dir"] == str(tmp_path / "state" / "kram" / "sources" / "fake")
    assert Path(req["state_dir"]).is_dir()  # made by Kram
    assert "ids" not in req
    assert out.data["cwd"] == str(tmp_path / "home")


def test_the_source_reads_its_settings_file_over_the_defaults(tmp_path):
    folder = config.config_dir()
    folder.mkdir(parents=True)
    (folder / "fake.toml").write_text('interval_hours = 6\nskip_metered = "no"\nenabled = true\n')
    assert run("echo").data["settings"] == {"interval_hours": 6, "skip_metered": True, "enabled": True,
                                            "folders": [{"path": str(tmp_path / "home" / "Applications"),
                                                         "recursive": False}]}


def test_the_source_reads_folders_with_the_home_expanded(tmp_path):
    folder = config.config_dir()
    folder.mkdir(parents=True)
    (folder / "fake.toml").write_text('folders = [{ path = "~/Apps", recursive = true }, { path = "/opt/apps" }, '
                                      '{ path = "~/Apps" }, { recursive = true }, "/srv"]\n')
    assert run("echo").data["settings"]["folders"] == [
        {"path": str(tmp_path / "home" / "Apps"), "recursive": True}, {"path": "/opt/apps", "recursive": False}]


def test_the_source_gets_its_secrets_in_the_request_only():
    out = run("echo", extra={"secrets": {"token": "s3cret", "empty": "", "odd": 1}})
    assert out.data["secrets"] == ["token"]  # given and a string
    assert "s3cret" not in out.stderr
    assert run("echo").data["secrets"] == []  # none given: the key is absent


def test_apply_reports_progress_and_items_as_events():
    events = []
    out = run(command="apply", context=Context("apply", network=True, interactive=True),
              ids=["a", "fail"], on_event=events.append)
    assert out.ok and out.data["ok"] == 1 and out.data["failed"] == 1
    assert [(e["type"], e.get("stage"), e.get("ok")) for e in events] == [
        ("progress", "download", None), ("progress", "install", None), ("item", None, True),
        ("progress", "download", None), ("progress", "install", None), ("item", None, False)]
    assert events[-1]["message"] == "No space left on device"


def test_unknown_events_and_fields_are_ignored():
    events = []
    out = run("unknown", on_event=events.append)
    assert out.ok and out.data["future_field"] == {"a": 1}
    assert events == [{"type": "log", "text": "known", "extra": True}]


def test_an_error_answer():
    out = run("error")
    assert (out.kind, out.code, out.message, out.returncode) == ("error", "busy", "Another program is using Flatpak.", 1)


def test_a_crash_keeps_the_log():
    out = run("crash")
    assert (out.kind, out.returncode) == ("crashed", 3) and not out.ok
    assert "RuntimeError: made up" in out.stderr and "without a result" in out.detail
    assert out.message == "The update source stopped unexpectedly."


def test_no_result_is_a_crash():
    out = run("no-result")
    assert (out.kind, out.returncode) == ("crashed", 0)


def test_a_result_with_a_failing_exit_status_is_a_crash():
    out = run("result-then-fail")
    assert out.kind == "crashed" and "after its result" in out.detail


def test_text_on_stdout_is_garbage_and_stops_the_source():
    started = time.monotonic()
    out = run("garbage", term_grace=0.5)
    assert out.kind == "garbage" and "not JSON" in out.detail and "Updating org.example.One" in out.detail
    assert time.monotonic() - started < 10  # it would sleep 30 s


def test_a_line_after_the_result_is_garbage():
    out = run("after-result")
    assert out.kind == "garbage" and "a line after the result" in out.detail


def test_a_source_that_cannot_be_started(tmp_path):
    text = FAKE.read_text().replace('exec = "fake.py"', f'exec = "{tmp_path / "missing"}"')
    (tmp_path / "fake.toml").write_text(text)
    out = client.run(manifest.load(tmp_path / "fake.toml"), "check", CHECK, env=env())
    assert out.kind == "crashed" and "cannot start" in out.detail


def cancel_after(seconds: float) -> threading.Event:
    event = threading.Event()
    threading.Timer(seconds, event.set).start()
    return event


def test_cancel_stops_the_source_and_it_answers_cancelled():
    started = time.monotonic()
    out = run("slow", cancel=cancel_after(0.5))
    assert (out.kind, out.cancelled, out.code, out.message) == ("cancelled", True, "cancelled", "Cancelled.")
    assert time.monotonic() - started < 5


def test_cancel_keeps_the_part_that_was_done():
    out = run("slow-partial", command="apply", context=Context("apply"), ids=["a"], cancel=cancel_after(0.5))
    assert (out.kind, out.cancelled, out.data["ok"]) == ("result", True, 1)


def test_sigterm_before_the_sdk_is_imported_is_a_cancel_not_a_crash():
    out = run("early-term", cancel=cancel_after(0.3))
    assert (out.kind, out.returncode) == ("cancelled", -15)


def test_a_source_that_ignores_sigterm_is_killed():
    started = time.monotonic()
    out = run("ignore-term", cancel=cancel_after(0.5), term_grace=0.5)
    assert (out.kind, out.returncode) == ("cancelled", -9)
    assert time.monotonic() - started < 10


def test_timeout_stops_the_source():
    out = run("slow", timeout=0.5)
    assert (out.kind, out.cancelled) == ("timeout", False)  # it answered "cancelled" to the SIGTERM: still a timeout


def test_timeout_without_an_answer():
    out = run("ignore-term", timeout=0.5, term_grace=0.5)
    assert (out.kind, out.message) == ("timeout", "The update source did not answer in time.")


def test_the_language_is_kram_s(monkeypatch):
    monkeypatch.setattr(client, "language", lambda: "uk")
    assert client.environment()["LANGUAGE"] == "uk"
    out = client.run(manifest.load(FAKE), "check", CHECK, env={**env("echo"), **client.environment()})
    assert out.data["language"] == "uk"


def test_an_unknown_trigger_is_a_programming_error():
    with pytest.raises(ValueError):
        client.request(manifest.load(FAKE), "check", Context("cron"))


def sdk_answer(request: dict) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, str(FAKE.parent / "fake.py")], input=json.dumps(request) + "\n",
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    return proc.returncode, json.loads(proc.stdout.splitlines()[-1])


def test_the_sdk_answers_a_protocol_it_does_not_speak():
    code, answer = sdk_answer({"protocol": 99, "command": "check"})
    assert code == 1 and answer["type"] == "error" and answer["code"] == "protocol"


def test_the_sdk_imports_nothing_else_from_kram():
    probe = "import sys; from kram.sources import sdk; print(sorted(m for m in sys.modules if m.startswith('kram')))"
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, cwd=ROOT, check=True)
    assert out.stdout.strip() == "['kram', 'kram.sources', 'kram.sources.sdk']"
