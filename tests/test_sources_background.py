"""The update sources in the background check (UPDATE_SOURCES.md S5): which sources run and with what context, what is
kept of their checks, and what the tray state and kram-update-check.path get."""
import json
import os
from pathlib import Path

import pytest

from kram import notifier
from kram.sources import background, client, config, context, state
from kram.sources.manifest import load

ROOT = Path(__file__).resolve().parent.parent
ONLINE = context.Network(online=True, metered=False)


@pytest.fixture(autouse=True)
def _homes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))  # the fake source runs the checkout's SDK
    monkeypatch.setenv("KRAM_FAKE_MODE", "ok")


def run(previous=None, net=ONLINE) -> background.Result:
    return background.run(previous or {}, network=lambda: net)


def turn_on(**values) -> None:
    config.write("fake", {"enabled": True, **values})


def test_a_source_that_is_off_never_runs(sources_dir):
    result = run()
    assert result.ran == [] and result.tray == {} and not state.path("fake").exists()


def test_a_source_checked_only_by_hand_never_runs_in_the_background(sources_dir):
    turn_on(background=False)
    assert run().ran == []


def test_a_source_that_is_on_is_checked_and_counted_in_the_tray(sources_dir):
    turn_on()
    result = run()
    assert result.ran == [("fake", "timer", "result")]
    assert result.tray == {"fake": {"count": 2, "severity": "medium", "checked_at": "2026-12-03T10:15:00Z",
                                    "error": "", "name": "Fake"}}
    kept = state.read("fake")
    assert [i["name"] for i in kept["items"]] == ["One", "Platform"] and kept["trigger"] == "timer"
    assert kept["cached"] is False  # the fake answers from its cache only without the network


def test_a_source_not_counted_in_the_tray_is_still_checked(sources_dir):
    turn_on(tray=False)
    result = run()
    assert result.ran == [("fake", "timer", "result")] and result.tray == {}
    assert state.read("fake")["items"]


def test_a_failed_check_keeps_the_last_count_with_its_error(sources_dir, monkeypatch):
    turn_on()
    run()
    monkeypatch.setenv("KRAM_FAKE_MODE", "error")
    result = run()
    assert result.tray["fake"]["count"] == 2
    assert result.tray["fake"]["error"] == "Another program is using Flatpak."
    assert state.read("fake")["error_code"] == "busy"


def test_items_that_break_the_protocol_are_dropped(sources_dir, monkeypatch):
    turn_on()
    monkeypatch.setenv("KRAM_FAKE_MODE", "bad-field")
    assert run().tray["fake"]["count"] == 1  # One's fields are wrong; Platform is kept


def test_a_watched_file_that_changed_makes_it_a_watch_run(sources_dir, tmp_path):
    watched = tmp_path / "flatpak" / ".changed"
    text = (sources_dir / "fake.toml").read_text().replace(
        "network = false", f'network = false\nwatch = ["{watched}"]')
    (sources_dir / "fake.toml").write_text(text)
    turn_on()
    first = run()
    assert first.ran[0][1] == "timer" and first.watched == [watched] and first.watch["fake"] == [[str(watched), None]]
    assert run(first.watch).ran[0][1] == "timer"  # nothing changed
    watched.parent.mkdir()
    watched.touch()
    second = run(first.watch)
    assert second.ran[0][1] == "watch"
    os.utime(watched, ns=(1, 1))
    assert run(second.watch).ran[0][1] == "watch"


def test_the_context_of_a_background_run(sources_dir):
    fake = load(sources_dir / "fake.toml")
    metered = context.Network(online=True, metered=True)
    assert context.background(fake, "timer", ONLINE) == client.Context("timer", network=True)
    assert context.background(fake, "timer", context.Network(False, False)).network is False
    assert context.background(fake, "watch", metered) == client.Context("watch", network=False, metered=True)
    config.write("fake", {"skip_metered": False})
    assert context.background(fake, "timer", metered).network is True
    config.write("fake", {"skip_metered": True})
    assert context.user(metered) == client.Context("user", network=True, metered=True, interactive=True)  # D23


def test_the_checker_writes_the_sources_into_the_tray_state(sources_dir, monkeypatch):
    from kram.notifier import check
    monkeypatch.setattr(check, "fingerprint", lambda: [["/var/lib/rpm/rpmdb.sqlite", 1]])
    monkeypatch.setattr(check, "count", lambda: {"count": 0, "severity": "low", "seconds": 0.1})
    monkeypatch.setattr(check, "systemctl", lambda verb: None)
    monkeypatch.setattr(background.context, "network", lambda: ONLINE)
    watches = []
    monkeypatch.setattr(check, "sync_watches", watches.append)
    check.main()
    assert notifier.read_state()["sources"] == {}  # off
    turn_on()
    check.main()  # the system's packages unchanged: the sources still run
    saved = notifier.read_state()
    assert saved["sources"]["fake"]["count"] == 2 and saved["sources_watch"] == {"fake": []}
    assert watches == [[], []]


def test_a_source_that_breaks_the_checker_never_loses_the_count(sources_dir, monkeypatch, capsys):
    from kram.notifier import check
    monkeypatch.setattr(check, "fingerprint", lambda: [])
    monkeypatch.setattr(check, "count", lambda: {"count": 4, "severity": "low", "seconds": 0.1})
    monkeypatch.setattr(check, "systemctl", lambda verb: None)

    def broken(previous):
        raise OSError("read-only file system")
    monkeypatch.setattr(check, "check_sources", broken)
    assert check.main() == 0
    assert notifier.read_state()["count"] == 4 and "sources: OSError" in capsys.readouterr().out


def test_the_watched_files_go_to_the_path_unit_through_a_dropin(monkeypatch, tmp_path):
    from kram.notifier import control
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    ran = []
    monkeypatch.setattr(control, "_systemctl", lambda *a, **k: ran.append(a))
    paths = [Path("/var/lib/flatpak/.changed"), Path("/home/u/.local/share/flatpak/.changed")]
    assert control.sync_watches(paths) is True
    dropin = tmp_path / "config" / "systemd" / "user" / "kram-update-check.path.d" / "kram-sources.conf"
    assert dropin.read_text().splitlines()[1:] == [
        "[Path]", "PathChanged=/var/lib/flatpak/.changed", "PathChanged=/home/u/.local/share/flatpak/.changed"]
    assert ran == [("--user", "daemon-reload"), ("--user", "restart", "--no-block", "kram-update-check.path")]
    assert control.sync_watches(paths) is False and len(ran) == 2  # unchanged: systemd is left alone
    assert control.sync_watches([]) is True and not dropin.exists()
    assert control.sync_watches([]) is False


def test_the_kept_state_is_json_the_tray_can_read(sources_dir):
    turn_on()
    run()
    assert json.loads(state.path("fake").read_text())["items"][0]["fields"]["download"] == 1024
