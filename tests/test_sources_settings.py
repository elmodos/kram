"""The update sources in the settings window, toolkit-free (UPDATE_SOURCES.md S4): the list with real states, the
common fields in the source's own file, its manifest's settings as `Pref`s of the registry."""
import tomllib

import pytest

from kram.app import preferences
from kram.app import settings_window as sw
from kram.sources import config, known, manifest


def states() -> list[tuple[str, str, str]]:
    return [(s.id, s.state, s.state_text) for s in sw.sources()]


def test_without_sources_the_list_holds_the_system_packages_only():
    assert states() == [("dnf", "builtin", "Built in · always on")]
    assert preferences.source_prefs() == ()


def test_installed_sources_are_off_until_turned_on_and_an_incompatible_one_says_why(sources_dir):
    assert states() == [("dnf", "builtin", "Built in · always on"), ("fake", "off", "Off"),
                        ("future", "incompatible", "Cannot be used")]
    future = sw.source("future")
    assert "protocol 9 is not supported" in future.description and future.manifest is None
    assert [(f.key, f.on, f.editable) for f in sw.common_fields(future)] == [("enabled", False, False),
                                                                              ("tray", False, False)]


def test_a_source_s_about_and_links_and_whether_its_settings_show(sources_dir):
    fake = sw.source("fake")
    assert sw.about(fake) == ["It runs as you and reads nothing real.", "By hand: fake --check"]
    assert sw.about_links(fake) == [sw.AboutLink("The fake's site", "https://example.org/fake")]
    assert not sw.shows_settings(fake)  # off: the rest of its page is hidden
    sw.set_common(fake, config.ENABLED, True)
    assert sw.shows_settings(sw.source("fake")) and sw.shows_settings(sw.source("dnf"))
    assert sw.about(sw.source("dnf")) == [] and sw.about_links(sw.source("future")) == []


def test_the_common_fields_go_to_the_source_s_own_file(sources_dir):
    fake = sw.source("fake")
    assert [(f.key, f.on, f.editable) for f in sw.common_fields(fake)] == [
        ("enabled", False, True), ("background", True, True), ("tray", True, True)]
    assert [f.key for f in sw.common_fields(fake, tray=False)] == ["enabled"]  # the terminal
    changed = []
    preferences.changed.connect(changed.append)
    try:
        sw.set_common(fake, config.ENABLED, True)
        sw.set_common(fake, config.BACKGROUND, False)
    finally:
        preferences.changed.disconnect(changed.append)
    assert tomllib.loads(config.path("fake").read_text()) == {"enabled": True, "background": False}
    assert changed == ["source:fake/enabled", "source:fake/background"]
    assert [sw.changed_source(k) for k in changed] == ["fake", ""]
    assert sw.source("fake").state == "on" and sw.source("fake").state_text == "On"
    with pytest.raises(ValueError):
        sw.set_common(sw.source("dnf"), config.ENABLED, False)


def test_the_background_default_comes_from_the_manifest(sources_dir):
    text = (sources_dir / "fake.toml").read_text().replace("network = false", "network = false\nbackground_check = false")
    (sources_dir / "fake.toml").write_text(text)
    assert config.common(manifest.load(sources_dir / "fake.toml")) == {"enabled": False, "tray": True,
                                                                         "background": False}


def test_the_manifest_settings_are_prefs_of_the_source_s_page(sources_dir):
    interval, metered, _folders, _token = preferences.prefs_for("qt", "source:fake")
    assert (interval.key, interval.kind, interval.default, interval.range) == ("source:fake/interval_hours", "int", 24,
                                                                              (1, 168))
    assert preferences.suffix(interval, 6) == " hours"
    assert (metered.kind, metered.label, metered.toolkits) == ("bool", "Do not check on a metered connection",
                                                               preferences.ALL)
    assert preferences.value(interval) == 24
    preferences.set_value(interval, 6)
    preferences.set_value(metered, False)
    assert tomllib.loads(config.path("fake").read_text()) == {"interval_hours": 6, "skip_metered": False}
    assert preferences.value("source:fake/interval_hours") == 6
    config.set_value("fake", "interval_hours", 1000)  # edited by hand: kept in the range
    assert preferences.value(interval) == 168


def test_restore_update_sources_resets_their_settings_but_not_whether_they_are_on(sources_dir):
    sw.set_common(sw.source("fake"), config.ENABLED, True)
    preferences.set_value("source:fake/interval_hours", 6)
    config.set_value("fake", "from_a_newer_kram", "kept")
    preferences.restore_page("qt", preferences.UPDATE_SOURCES)
    assert tomllib.loads(config.path("fake").read_text()) == {"enabled": True, "from_a_newer_kram": "kept"}


def test_a_broken_settings_file_reads_as_empty_and_is_replaced(sources_dir):
    config.path("fake").parent.mkdir(parents=True)
    config.path("fake").write_text("enabled = [")
    assert sw.source("fake").state == "off"
    preferences.set_value("source:fake/interval_hours", 2)
    assert tomllib.loads(config.path("fake").read_text()) == {"interval_hours": 2}


def test_strings_are_written_as_toml(sources_dir):
    config.set_value("fake", "note", 'a "quoted" path\\ — ü')
    assert config.read("fake")["note"] == 'a "quoted" path\\ — ü'


def test_a_known_source_not_installed_is_offered_where_its_program_is(monkeypatch, tmp_path):
    monkeypatch.delenv(manifest.ENV_DIR)
    monkeypatch.setattr(manifest, "SYSTEM_DIR", tmp_path)  # nothing installed
    monkeypatch.setattr(known.shutil, "which", lambda name: "/usr/bin/flatpak" if name == "flatpak" else None)
    [_dnf, flatpak] = sw.sources()
    assert (flatpak.id, flatpak.state, flatpak.state_text, flatpak.package) == (
        "flatpak", "missing", "Not installed", "kram-source-flatpak")
    monkeypatch.setattr(known.shutil, "which", lambda name: None)
    assert [s.id for s in sw.sources()] == ["dnf"]


def test_folders_are_written_as_an_array_of_tables(sources_dir):
    folders = [{"path": "~/Applications", "recursive": False}, {"path": '/opt/"apps"', "recursive": True}]
    config.set_value("fake", "folders", folders)
    assert tomllib.loads(config.path("fake").read_text())["folders"] == folders
    assert config.read("fake")["folders"] == folders
    config.path("fake").write_text('folders = [1, 2]\nlist = ["a"]\n')
    assert config.read("fake") == {}  # not a list of folders: dropped


def test_folders_and_secrets_are_in_the_registry_with_their_help_and_link(sources_dir):
    prefs = {p.key: p for p in preferences.source_prefs()}
    assert list(prefs) == ["source:fake/interval_hours", "source:fake/skip_metered", "source:fake/folders",
                           "source:fake/token"]
    folders, token = prefs["source:fake/folders"], prefs["source:fake/token"]
    assert (folders.kind, folders.tip, folders.link, folders.required) == ("folders", "Where to look for files.",
                                                                          None, False)
    assert (token.kind, token.tip, token.link) == ("secret", "Kept in the desktop's keyring.",
                                                   ("Create a token…", "https://example.org/tokens"))
