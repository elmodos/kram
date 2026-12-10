"""The sources' secrets (docs/SOURCES_PROTOCOL.md §3, §4, protocol 1.1) and the *needs setup* state (§2): where a
secret is kept, how it reaches a source's request, and that a source with an empty required setting never runs.

The keyring is conftest's MemoryKeyring; test_the_real_secret_service runs libsecret against a Secret Service only
where KRAM_SECRET_SERVICE_TEST=1 says one runs for the tests alone (scripts/secrets_check.sh, a container)."""
import os
import stat
import tomllib
from pathlib import Path

import pytest

from kram.app import settings_window as sw
from kram.app.other_updates import OtherUpdates
from kram.sources import background, client, config, context, manifest, secrets, state
from kram.sources.client import Context

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def fake(sources_dir) -> manifest.Manifest:
    return manifest.load(sources_dir / "fake.toml")


def token(m: manifest.Manifest) -> manifest.Setting:
    return next(s for s in m.settings if s.id == "token")


def require(sources_dir: Path, setting: str) -> manifest.Manifest:
    """The fake with `setting` (token or folders) required."""
    path = sources_dir / "fake.toml"
    text = path.read_text()
    marker = f'[[settings]]\nid = "{setting}"\n'
    path.write_text(text.replace(marker, marker + "required = true\n"))
    return manifest.load(path)


# ---------------------------------------------------------------- where a secret is kept

def test_a_secret_goes_to_the_keyring_with_its_label(fake, keyring):
    assert secrets.where("fake", "token") == "" and secrets.get("fake", "token") == ""
    assert secrets.store(fake, token(fake), "ghp_1") == secrets.KEYRING
    assert keyring.values[("fake", "token")] == ("Kram: Fake – Access token", "ghp_1")
    assert secrets.where("fake", "token") == secrets.KEYRING and secrets.get("fake", "token") == "ghp_1"
    assert not secrets.file_path().exists()


def test_without_a_secret_service_the_file_needs_the_user_s_word(fake, keyring):
    keyring.available_ = False
    assert not secrets.keyring_available()
    with pytest.raises(secrets.Unavailable):
        secrets.store(fake, token(fake), "ghp_1")
    assert not secrets.file_path().exists()
    assert secrets.store(fake, token(fake), "ghp_1", file_ok=True) == secrets.FILE
    path = secrets.file_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert tomllib.loads(path.read_text()) == {"fake": {"token": "ghp_1"}}
    assert secrets.where("fake", "token") == secrets.FILE and secrets.get("fake", "token") == "ghp_1"


def test_a_secret_kept_in_the_keyring_leaves_the_file(fake, keyring):
    keyring.available_ = False
    secrets.store(fake, token(fake), "old", file_ok=True)
    keyring.available_ = True
    assert secrets.store(fake, token(fake), "new") == secrets.KEYRING
    assert not secrets.file_path().exists()  # one place only: Forget must not leave a copy
    assert secrets.get("fake", "token") == "new"


def test_forget_removes_it_from_everywhere(fake, keyring):
    keyring.available_ = False
    secrets.store(fake, token(fake), "in-file", file_ok=True)
    secrets._set_file_value("other", "key", "kept")
    keyring.available_ = True
    keyring.values[("fake", "token")] = ("label", "in-keyring")
    secrets.forget("fake", "token")
    assert secrets.where("fake", "token") == "" and keyring.values == {}
    assert tomllib.loads(secrets.file_path().read_text()) == {"other": {"key": "kept"}}
    secrets.forget("other", "key")
    assert not secrets.file_path().exists()


def test_an_empty_value_forgets(fake, keyring):
    secrets.store(fake, token(fake), "ghp_1")
    assert secrets.store(fake, token(fake), "") == "" and secrets.where("fake", "token") == ""


def test_odd_names_and_values_survive_the_file(fake, keyring):
    keyring.available_ = False
    secrets._set_file_value("fake", 'odd "key"', 'a "quoted" \\ value — ü')
    assert secrets.get("fake", 'odd "key"') == 'a "quoted" \\ value — ü'


def test_a_broken_file_reads_as_empty(fake, keyring):
    secrets.file_path().parent.mkdir(parents=True, exist_ok=True)
    secrets.file_path().write_text("[[[")
    assert secrets.get("fake", "token") == ""


def test_a_locked_keyring_is_unlocked_only_where_someone_waits(fake, keyring):
    secrets.store(fake, token(fake), "ghp_1")
    keyring.locked = True
    assert secrets.where("fake", "token") == secrets.KEYRING  # known without unlocking
    with pytest.raises(secrets.Locked):
        secrets.for_request(fake, unlock=False)
    assert secrets.for_request(fake, unlock=True) == {"token": "ghp_1"} and keyring.unlocks == 1


# ---------------------------------------------------------------- the request

def env() -> dict[str, str]:
    return {**client.environment(), "PYTHONPATH": str(ROOT), "KRAM_FAKE_MODE": "echo"}


def test_the_request_carries_the_kept_secrets(fake, keyring, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert "secrets" not in client.request(fake, "check", Context("user"))  # none kept: the key is absent
    secrets.store(fake, token(fake), "ghp_1")
    assert client.request(fake, "check", Context("user"))["secrets"] == {"token": "ghp_1"}
    out = client.run(fake, "check", Context("user", interactive=True), env=env())
    assert out.data["secrets"] == ["token"] and out.data["request"]["secrets"] == {"token": "ghp_1"}
    assert "ghp_1" not in " ".join(os.environ.values())  # stdin only


def test_given_secrets_replace_the_kept_ones(fake, keyring):
    secrets.store(fake, token(fake), "ghp_1")
    assert client.request(fake, "check", Context("user"), given={"token": "made-up"})["secrets"] == {"token": "made-up"}
    assert "secrets" not in client.request(fake, "check", Context("user"), given={})


def test_a_locked_keyring_without_anyone_to_unlock_it_ends_the_run(fake, keyring):
    secrets.store(fake, token(fake), "ghp_1")
    keyring.locked = True
    out = client.run(fake, "check", Context("timer"), env=env())
    assert (out.kind, out.code) == ("error", client.LOCKED) and "locked" in out.message
    assert client.run(fake, "check", Context("user", interactive=True), env=env()).ok and keyring.unlocks == 1


# ---------------------------------------------------------------- needs setup

def test_nothing_required_nothing_missing(fake):
    assert config.missing(fake) == []


def test_a_required_secret_that_is_not_kept_is_missing(sources_dir, keyring):
    m = require(sources_dir, "token")
    assert [s.id for s in config.missing(m)] == ["token"]
    secrets.store(m, token(m), "ghp_1")
    keyring.locked = True
    assert config.missing(m) == []  # kept, if locked: set up


def test_required_folders_are_missing_when_the_list_is_empty(sources_dir):
    m = require(sources_dir, "folders")
    assert config.missing(m) == []  # the default has a folder
    config.set_value("fake", "folders", [])
    assert [s.id for s in config.missing(m)] == ["folders"]
    config.set_value("fake", "folders", "~/Apps")  # broken by hand: the default counts
    assert config.missing(m) == []


def test_the_settings_window_lists_a_source_that_needs_setup(sources_dir):
    require(sources_dir, "token")
    assert sw.source("fake").state == "off"  # off first: off says more
    config.set_value("fake", config.ENABLED, True)
    assert (sw.source("fake").state, sw.source("fake").state_text) == ("setup", "On · needs setup")


def test_other_updates_shows_needs_setup_and_never_checks_it(source_checks, sources_dir, keyring):
    m = require(sources_dir, "token")
    other = OtherUpdates(lambda fn: fn())
    parent, entry = other.entries()
    assert (entry.label, entry.count, entry.dim) == ("Fake — needs setup", None, True)
    assert entry.tip == "Not checked until its settings are given: Access token" and parent.count == 0
    page = other.page("fake")
    assert page.on and page.setup == ["Access token"] and page.rows == []
    assert page.status == "Fake needs setup" and page.empty_text == "Needs setup: Access token"
    assert [c.title for c in other.page("").cards] == ["Fake: needs setup"]
    other.opened("fake")
    other.reload()
    other.check("fake")
    assert other.mark_all() == 0 and not other.has_updates()
    assert source_checks == []
    secrets.store(m, token(m), "ghp_1")
    from kram.app import preferences
    preferences.changed.emit(preferences.source_key("fake", "token"))  # what the settings page says after Keep
    assert source_checks == [(other, "fake")]
    assert other.entries()[1].label == "Fake" and other.page("fake").rows


def test_a_change_of_a_setting_not_required_checks_nothing(source_checks, sources_dir):
    other = OtherUpdates(lambda fn: fn())
    from kram.app import preferences
    preferences.changed.emit(preferences.source_key("fake", "interval_hours"))
    assert source_checks == [] and other.page("fake").rows  # alive while the signal is sent: it listens weakly


# ---------------------------------------------------------------- the background check

@pytest.fixture
def background_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("KRAM_FAKE_MODE", "ok")
    config.write("fake", {"enabled": True})


def run_background(previous=None) -> background.Result:
    return background.run(previous or {}, network=lambda: context.Network(online=True, metered=False))


def test_a_source_that_needs_setup_is_not_checked_in_the_background(sources_dir, background_env):
    require(sources_dir, "token")
    assert run_background().ran == [] and not state.path("fake").exists()


def test_a_locked_keyring_leaves_the_source_for_the_next_run(sources_dir, background_env, keyring, fake):
    assert run_background().ran == [("fake", "timer", "result")]
    secrets.store(fake, token(fake), "ghp_1")
    keyring.locked = True
    result = run_background()
    assert result.ran == [("fake", "timer", client.LOCKED)] and keyring.unlocks == 0
    assert result.tray["fake"]["count"] == 2  # its last check, still counted
    keyring.locked = False
    assert run_background().ran == [("fake", "timer", "result")]


# ---------------------------------------------------------------- the real Secret Service

@pytest.mark.skipif(os.environ.get("KRAM_SECRET_SERVICE_TEST") != "1",
                    reason="a Secret Service of the tests' own: scripts/secrets_check.sh")
def test_the_real_secret_service(fake, monkeypatch):
    real = secrets.Keyring()
    monkeypatch.setattr(secrets, "keyring", real)
    assert real.available()
    assert secrets.store(fake, token(fake), "ghp_real") == secrets.KEYRING
    assert secrets.where("fake", "token") == secrets.KEYRING
    assert secrets.get("fake", "token", unlock=False) == "ghp_real"
    assert secrets.for_request(fake, unlock=False) == {"token": "ghp_real"}
    assert secrets.store(fake, token(fake), "ghp_again") == secrets.KEYRING  # replaced, not added
    assert secrets.get("fake", "token") == "ghp_again"
    secrets.forget("fake", "token")
    assert secrets.where("fake", "token") == "" and secrets.get("fake", "token") == ""
    assert not real.holds("fake", "other")
