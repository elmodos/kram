"""The fields of protocol 1.1 on a source's settings page, toolkit-free (kram.app.source_settings), and what Other
Updates offers for them: Configure…, an error's actions, a row's page (docs/APPIMAGE_SOURCE.md step A3)."""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from source_kit import ERROR_URL, FOLDERS, ROW_URL, TOKEN, fail_check, give_pages, require

from kram.app import preferences
from kram.app import source_settings as fields
from kram.app.other_updates import OtherUpdates
from kram.sources import client, config, secrets, state
from kram.sources.manifest import load


def pref(key: str) -> preferences.Pref:
    return preferences.pref(key)


def test_the_new_fields_are_in_the_registry(sources_dir):
    folders, token = pref(FOLDERS), pref(TOKEN)
    assert (folders.kind, folders.tip, folders.link, folders.required) == ("folders", "Where to look for files.", None,
                                                                          False)
    assert (token.kind, token.tip, token.link) == ("secret", "Kept in the desktop's keyring.",
                                                   ("Create a token…", "https://example.org/tokens"))
    assert fields.field_label(token) == "Access token"
    require(sources_dir)
    assert fields.field_label(pref(TOKEN)) == "Access token (required)"


def test_folders_are_written_under_home_as_tilde_and_listed_once(sources_dir, tmp_path):
    p = pref(FOLDERS)
    assert fields.folders(p) == [fields.Folder("~/Applications", False)]
    changed = []
    preferences.changed.connect(changed.append)
    try:
        assert fields.add_folder(p, str(Path.home() / "Apps"))
        assert not fields.add_folder(p, "~/Apps/")  # the same folder
        assert not fields.add_folder(p, "  ")
        assert fields.add_folder(p, str(tmp_path), recursive=True)
    finally:
        preferences.changed.disconnect(changed.append)
    assert [(f.path, f.recursive) for f in fields.folders(p)] == [
        ("~/Applications", False), ("~/Apps", False), (str(tmp_path), True)]
    fields.set_recursive(p, 0, True)
    fields.remove_folder(p, 1)
    fields.remove_folder(p, 9)  # gone already: nothing
    assert config.read("fake")["folders"] == [{"path": "~/Applications", "recursive": True},
                                              {"path": str(tmp_path), "recursive": True}]
    assert changed == [FOLDERS] * 2
    assert fields.written(str(Path.home())) == "~"


def test_restore_defaults_brings_the_folders_back_and_keeps_the_secret(sources_dir, keyring):
    fields.remove_folder(pref(FOLDERS), 0)
    fields.keep_secret(pref(TOKEN), "ghp_1")
    preferences.restore_page("qt", preferences.UPDATE_SOURCES)
    assert fields.folders(pref(FOLDERS)) == [fields.Folder("~/Applications", False)]
    assert secrets.get("fake", "token") == "ghp_1"  # Forget is the only way


def test_a_secret_is_kept_and_forgotten_where_the_note_says(sources_dir, keyring):
    p = pref(TOKEN)
    assert (fields.secret_note(p), fields.secret_placeholder(p)) == ("Not set.", "")
    assert fields.keep_secret(p, " ghp_1 ") == secrets.KEYRING and secrets.get("fake", "token") == "ghp_1"
    assert fields.secret_note(p) == "Kept in the desktop's keyring."
    assert fields.secret_placeholder(p) == "Type a new one to replace it"
    fields.forget_secret(p)
    keyring.available_ = False
    with pytest.raises(secrets.Unavailable):
        fields.keep_secret(p, "ghp_2")
    question = fields.file_question(p)
    assert question.buttons[0].id == fields.KEEP_IN_FILE and question.default == "cancel"
    assert "kram/secrets.toml, readable only by you" in question.informative
    fields.keep_secret(p, "ghp_2", file_ok=True)
    assert fields.secret_note(p).startswith("Kept in ") and fields.secret_note(p).endswith("no keyring answered.")


def test_the_link_opens_only_its_https_page(sources_dir):
    opened = []
    assert fields.open_link(pref(TOKEN), lambda url: opened.append(url) or True)
    assert not fields.open_link(pref(FOLDERS), opened.append) and opened == ["https://example.org/tokens"]


# ---------------------------------------------------------------- Other Updates

def test_an_error_keeps_what_it_offers(sources_dir):
    m = load(sources_dir / "fake.toml")
    out = client.Outcome("error", data={"code": "auth", "message": "Refused.", "setting": "token", "url": ERROR_URL})
    kept = state.record(m, out, "user")
    assert (kept["error_setting"], kept["error_url"]) == ("token", ERROR_URL)
    out = client.Outcome("error", data={"code": "auth", "setting": "colour", "url": "http://example.org"})
    kept = state.record(m, out, "user")
    assert (kept["error_setting"], kept["error_url"]) == ("", "")  # not its setting, not https
    assert state.record(m, client.Outcome("result", data={"items": []}), "user")["error_url"] == ""


def test_the_page_offers_settings_at_the_field_and_the_web_page(source_checks):
    other = OtherUpdates(lambda fn: fn())
    assert not other.page("fake").error_settings
    fail_check()
    page = other.page("fake")
    assert (page.error_settings, page.error_key, page.error_url) == (True, TOKEN, ERROR_URL)
    fail_check(setting="")  # auth without a setting: Settings… still, at the page's top
    page = other.page("fake")
    assert (page.error_settings, page.error_key) == (True, "")
    fail_check(setting="", url="", code="network")
    page = other.page("fake")
    assert (page.error_settings, page.error_url) == (False, "")


def test_a_row_has_its_page(source_checks):
    give_pages()
    rows = OtherUpdates(lambda fn: fn()).page("fake").rows
    assert [r.url for r in rows] == [ROW_URL, ""]


def test_the_sidebar_menu_of_a_source_that_needs_setup_configures_it(source_checks, sources_dir):
    from kram.app.browser import Browser
    require(sources_dir)
    opened = []
    b = Browser.__new__(Browser)
    b.other = OtherUpdates(lambda fn: fn())
    b.view = SimpleNamespace(open_preferences=lambda page, focus="": opened.append((page, focus)))
    [item] = b._source_menu("fake")
    assert item.label == "Configure…"
    item.run()
    assert opened == [("source:fake", TOKEN)]
    assert b.other.page("fake").setup_key == TOKEN


def test_a_check_is_kept_by_several_threads_at_once(sources_dir, monkeypatch):
    """Two checks of a source that end together in one process: each writes a file of its own before it takes the
    other's place, so neither loses it on the way."""
    m = load(sources_dir / "fake.toml")
    together, failed = threading.Barrier(2, timeout=10), []
    write = Path.write_text

    def write_together(self, *args, **kwargs):
        out = write(self, *args, **kwargs)
        together.wait()  # both are written before the first is moved
        return out
    monkeypatch.setattr(Path, "write_text", write_together)

    def check():
        try:
            state.record(m, client.Outcome("result", data={"items": []}), "user")
        except OSError as e:
            failed.append(e)
    threads = [threading.Thread(target=check) for _i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert failed == [] and state.read("fake")["trigger"] == "user"
    assert [p.name for p in state.path("fake").parent.iterdir()] == ["fake.json"]  # nothing is left behind
