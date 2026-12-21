"""The conformance test of update sources (docs/SOURCES_PROTOCOL.md §8): the fake source passes, and each way of
breaking the protocol fails the check that is about it, and only that one."""
from pathlib import Path

import pytest

from kram.sources import client, conformance, validate
from kram.sources.manifest import load

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "tests" / "data" / "sources" / "fake" / "fake.toml"


@pytest.fixture(autouse=True)
def _homes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()


def checks(mode: str = "ok", path: Path = FAKE, **kw) -> dict[str, conformance.Check]:
    env = {**client.environment(), "PYTHONPATH": str(ROOT), "KRAM_FAKE_MODE": mode}
    return {c.name: c for c in conformance.run_checks(path, env=env, check_limit=2, term_limit=1, **kw)}


def failed(found: dict[str, conformance.Check]) -> list[str]:
    return [name for name, c in found.items() if not c.ok]


def test_the_fake_source_passes_every_check():
    found = checks()
    assert failed(found) == []
    assert "the ids are stable between two checks" in found and "the cleanup-scan result is valid" in found
    assert "apply answers with valid events and result" not in found  # only with destructive


def test_destructive_runs_apply_and_cleanup():
    found = checks(destructive=True)
    assert failed(found) == []
    assert {"apply answers with valid events and result", "cleanup answers with valid events and result"} <= set(found)


@pytest.mark.parametrize(("mode", "check"), [
    ("bad-field", "the check result is valid"),
    ("unstable-ids", "the ids are stable between two checks"),
    ("strict", "an unknown request field is ignored"),
    ("ignores-protocol", "protocol 99 is answered with the protocol error"),
])
def test_a_broken_source_fails_the_check_about_it(mode, check):
    assert failed(checks(mode)) == [check]


LEAK = "the secrets appear nowhere in stdout, stderr or state_dir"


def test_every_run_gets_a_made_up_secret():
    found = checks()
    assert found[LEAK].ok and list(found)[-1] == LEAK


@pytest.mark.parametrize(("mode", "where"), [
    ("leak-stdout", "token in stdout"),
    ("leak-stderr", "token in stderr"),
    ("leak-state", "token in cache.json"),
])
def test_a_source_that_leaks_its_secret_fails(mode, where):
    found = checks(mode)
    assert failed(found) == [LEAK]
    assert found[LEAK].detail == where


def test_a_source_without_secrets_has_no_leak_check(tmp_path):
    text = FAKE.read_text()
    (tmp_path / "fake.toml").write_text(text[:text.index('[[settings]]\nid = "token"')])
    (tmp_path / "fake.py").symlink_to(FAKE.parent / "fake.py")
    found = checks(path=tmp_path / "fake.toml")
    assert failed(found) == [] and LEAK not in found


def test_a_wrong_field_is_named():
    detail = checks("bad-field")["the check result is valid"].detail
    assert "'download' = '1 KiB' is not of type bytes" in detail and "'installation'" in detail


def test_text_on_stdout_fails():
    found = checks("garbage")
    assert not found["check answers offline"].ok and "not JSON" in found["check answers offline"].detail


def test_a_source_that_ignores_sigterm_fails():
    found = checks("ignore-term")
    assert not found["check answers offline"].ok
    assert not found["SIGTERM during check ends it in time"].ok
    assert "killed" in found["SIGTERM during check ends it in time"].detail


def test_a_bad_event_fails_apply():
    found = checks("bad-event", destructive=True)
    assert failed(found) == ["apply answers with valid events and result", "cleanup answers with valid events and result"]
    assert "stage 'unpack'" in found["apply answers with valid events and result"].detail


def test_a_broken_manifest_stops_at_once(tmp_path):
    (tmp_path / "fake.toml").write_text(FAKE.read_text().replace("protocol = 1", "protocol = 7"))
    found = checks(path=tmp_path / "fake.toml")
    assert list(found) == ["the manifest validates"] and "protocol 7" in found["the manifest validates"].detail


def test_destructive_is_refused_outside_a_container(monkeypatch, capsys):
    monkeypatch.setattr(conformance, "in_container", lambda: False)
    with pytest.raises(SystemExit) as e:
        conformance.main(["--destructive", str(FAKE)])
    assert e.value.code == 2 and "container" in capsys.readouterr().err


def test_the_command_line_reports_and_sets_the_exit_status(monkeypatch, capsys):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("KRAM_FAKE_MODE", "ok")
    assert conformance.main([str(FAKE)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "11 passed, 0 failed"
    monkeypatch.setenv("KRAM_FAKE_MODE", "strict")
    assert conformance.main([str(FAKE)]) == 1
    assert "FAIL  an unknown request field is ignored" in capsys.readouterr().out


@pytest.mark.parametrize(("item", "problem"), [
    ({"id": "a", "name": "A"}, "available is missing"),
    ({"id": "a", "name": "A", "available": "1", "severity": "urgent"}, "severity 'urgent'"),
    ({"id": "a", "name": "A", "available": "1", "fields": {"colour": "red"}}, "not a column of the manifest"),
    ({"id": "a", "name": "A", "available": "1", "requires": ["b"]}, "requires ids that are not in the list: b"),
    ({"id": "a", "name": "A", "available": "1", "shadows": "python3-requests"}, "shadows is not a list"),
    ({"id": "", "name": "A", "available": "1"}, "id is not a non-empty string"),
    ({"id": "a", "name": "A", "available": "1", "url": "http://example.org"}, "url 'http://example.org' is not an https"),
])
def test_item_problems(item, problem):
    problems = validate.check_result(load(FAKE), {"checked_at": "2026-12-03T10:15:00Z", "items": [item]})
    assert any(problem in p for p in problems), problems


def test_result_problems():
    manifest = load(FAKE)
    assert validate.check_result(manifest, {"checked_at": "2026-12-03", "items": [], "warnings": ["x"]}) == []
    problems = validate.check_result(manifest, {"checked_at": "yesterday", "cached": "no", "warnings": "x",
                                                "items": [{"id": "a", "name": "A", "available": "1"}] * 2})
    assert problems == ["checked_at is not an ISO 8601 date-time", "cached is not true or false",
                        "warnings is not a list of strings", "an item id is used twice"]
    assert validate.check_result(manifest, {"checked_at": "2026-12-03"}) == ["items is not a list"]


def test_scan_and_event_problems():
    assert validate.scan_result({"items": [{"id": "a", "title": "A", "safety": "maybe", "size": -1}]}) == [
        "item 0: size is not a number of bytes", "item 0: safety 'maybe' is not one of safe, review, info"]
    assert validate.event({"type": "item", "id": "a", "ok": "yes"}) == ["item: ok is not true or false"]
    assert validate.event({"type": "row", "id": "a", "text": "A", "state": "running", "done": 1, "total": 2}) == []
    assert validate.event({"type": "row", "id": "", "state": "finished", "total": "2"}) == [
        "row: id is not a non-empty string", "row: text is not a non-empty string",
        "row: state 'finished' is not one of running, done, failed, warning, skipped",
        "row: total is not a number of bytes"]
    assert validate.event({"type": "progress", "id": "a", "stage": "download", "done": 1.5}) == [
        "progress: done is not a number of bytes"]
    assert validate.event({"type": "something-newer"}) == []
    assert validate.apply_result({"ok": 1, "failed": -1}) == ["failed is not a count"]
