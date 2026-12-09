"""Update source manifests (docs/SOURCES_PROTOCOL.md §2): what is read, and every reason one is incompatible."""
from pathlib import Path

import pytest

from kram.sources import manifest
from kram.sources.manifest import Incompatible, Manifest, ManifestError

FAKE = Path(__file__).parent / "data" / "sources" / "fake" / "fake.toml"

MINIMAL = 'id = "src"\nname = "Src"\nexec = "/usr/libexec/kram/sources/src"\nprotocol = 1\ncommands = ["check", "apply"]\n'


def _setting(kind: str, rest: str) -> str:
    return f'[[settings]]\nid = "x"\ntitle = "X"\ntype = "{kind}"\n{rest}\n'


def write(folder: Path, text: str, name: str = "src") -> Path:
    path = folder / f"{name}.toml"
    path.write_text(text)
    return path


def test_the_fake_manifest_is_read_whole():
    m = manifest.load(FAKE)
    assert (m.id, m.name, m.protocol, m.network) == ("fake", "Fake", 1, False)
    assert m.exec == FAKE.parent / "fake.py"  # relative: next to the manifest
    assert m.commands == ("check", "apply", "cleanup-scan", "cleanup") and m.supports("cleanup-scan")
    assert [(c.id, c.type) for c in m.columns] == [("branch", "text"), ("installation", "enum"), ("download", "bytes")]
    assert m.columns[1].values == {"system": "System", "user": "User"}
    assert m.defaults() == {"interval_hours": 24, "skip_metered": True,
                            "folders": [{"path": "~/Applications", "recursive": False}]}  # a secret: never in a file
    assert (m.settings[0].min, m.settings[0].max, m.settings[0].suffix) == (1, 168, "hours")


def test_a_minimal_manifest_has_defaults(tmp_path):
    m = manifest.load(write(tmp_path, MINIMAL))
    assert m.exec == Path("/usr/libexec/kram/sources/src")
    assert (m.network, m.columns, m.settings, m.watch, m.gettext_domain) == (False, (), (), (), "")
    assert m.background_check is True
    assert m.translate("Src") == "Src"


def test_watch_paths_expand_the_home(tmp_path):
    m = manifest.load(write(tmp_path, MINIMAL + 'watch = ["~/.local/share/flatpak/.changed"]\n'))
    assert m.watch == (Path.home() / ".local/share/flatpak/.changed",)


def test_unknown_keys_and_commands_are_ignored(tmp_path):
    text = MINIMAL.replace('"apply"]', '"apply", "changelog"]') + 'newer = 1\n[newer_table]\nx = 1\n'
    assert manifest.load(write(tmp_path, text)).commands == ("check", "apply")


@pytest.mark.parametrize("change, reason", [
    (lambda t: t + "[[[", "not valid TOML"),
    (lambda t: t.replace('id = "src"', 'id = "Src"'), "is not [a-z][a-z0-9-]*"),
    (lambda t: t.replace('id = "src"', 'id = "other"'), "differs from the file name"),
    (lambda t: t.replace('id = "src"\n', ""), "id must be a non-empty string"),
    (lambda t: t.replace('name = "Src"\n', ""), "name must be"),
    (lambda t: t.replace("protocol = 1", "protocol = 2"), "protocol 2 is not supported (this Kram speaks 1)"),
    (lambda t: t.replace("protocol = 1", 'protocol = "1"'), "protocol must be an integer"),
    (lambda t: t.replace('"check", ', ""), "commands must include check"),
    (lambda t: t.replace('exec = "/usr/libexec/kram/sources/src"\n', ""), "exec must be"),
    (lambda t: t + "network = 1\n", "network and background_check must be true or false"),
    (lambda t: t + "background_check = \"no\"\n", "background_check must be true or false"),
    (lambda t: t + '[[settings]]\nid = "background"\ntitle = "B"\ntype = "bool"\ndefault = true\n', "do not declare"),
    (lambda t: t + '[[columns]]\nid = "x"\ntitle = "X"\ntype = "money"\n', "unknown type 'money'"),
    (lambda t: t + '[[columns]]\nid = "name"\ntitle = "Name"\ntype = "text"\n', "fixed columns"),
    (lambda t: t + '[[columns]]\nid = "x"\ntitle = "X"\ntype = "enum"\n', "needs values"),
    (lambda t: t + '[[columns]]\nid = "x"\ntitle = "X"\ntype = "text"\n' * 2, "an id is used twice"),
    (lambda t: t + '[[settings]]\nid = "x"\ntitle = "X"\ntype = "colour"\ndefault = 1\n', "unknown type 'colour'"),
    (lambda t: t + '[[settings]]\nid = "x"\ntitle = "X"\ntype = "bool"\n', "has no default"),
    (lambda t: t + '[[settings]]\nid = "x"\ntitle = "X"\ntype = "int"\ndefault = 0\nmin = 1\n', "does not fit"),
    (lambda t: t + '[[settings]]\nid = "x"\ntitle = "X"\ntype = "bool"\ndefault = 1\n', "does not fit"),
    (lambda t: t + '[[settings]]\nid = "x"\ntitle = "X"\ntype = "choice"\ndefault = "c"\nvalues = { a = "A" }\n',
     "does not fit"),
    (lambda t: t + '[[settings]]\nid = "enabled"\ntitle = "On"\ntype = "bool"\ndefault = true\n', "do not declare"),
    # protocol 1.1: folders, secret, help, required, link
    (lambda t: t + _setting("folders", 'default = "~/Apps"'), "the default must be an array of tables"),
    (lambda t: t + _setting("folders", 'default = [{ recursive = true }]'), "a folder's path must be a non-empty"),
    (lambda t: t + _setting("folders", 'default = [{ path = "" }]'), "a folder's path must be a non-empty"),
    (lambda t: t + _setting("folders", 'default = [{ path = "~/A", recursive = "yes" }]'),
     "the folder '~/A': recursive must be true or false"),
    (lambda t: t + _setting("folders", 'default = [{ path = "~/A" }, { path = "~/A", recursive = true }]'),
     "a folder is listed twice"),
    (lambda t: t + _setting("secret", 'default = "ghp_123"'), 'the default of a secret must be ""'),
    (lambda t: t + _setting("secret", "default = 0"), 'the default of a secret must be ""'),
    (lambda t: t + _setting("secret", 'default = ""\nrequired = "yes"'), "required must be true or false"),
    (lambda t: t + _setting("secret", 'default = ""\nhelp = 1'), "help must be a string"),
    (lambda t: t + _setting("secret", 'default = ""\nlink = "https://example.org"'), "link must be a table"),
    (lambda t: t + _setting("secret", 'default = ""\nlink = { url = "https://example.org" }'),
     "link: title must be a non-empty string"),
    (lambda t: t + _setting("secret", 'default = ""\nlink = { title = "T" }'), "link: url must be a non-empty"),
    (lambda t: t + _setting("secret", 'default = ""\nlink = { title = "T", url = "http://example.org" }'),
     "link url 'http://example.org' is not an https address"),
    (lambda t: t + _setting("secret", 'default = ""\nlink = { title = "T", url = "https:/tokens" }'),
     "is not an https address"),
    (lambda t: t + 'links = "https://example.org"\n', "links must be an array of tables"),
    (lambda t: t + '[[links]]\nurl = "https://example.org"\n', "links: title must be a non-empty string"),
    (lambda t: t + '[[links]]\ntitle = "T"\nurl = "ftp://example.org"\n', "links: T: url 'ftp://example.org' is not"),
])
def test_why_a_manifest_is_incompatible(tmp_path, change, reason):
    with pytest.raises(ManifestError) as caught:
        manifest.load(write(tmp_path, change(MINIMAL)))
    assert reason in str(caught.value)


def test_load_all_lists_the_incompatible_with_the_reason(tmp_path, monkeypatch):
    write(tmp_path, MINIMAL)
    write(tmp_path, MINIMAL.replace('"src"', '"old"').replace("protocol = 1", "protocol = 0"), "old")
    (tmp_path / "notes.txt").write_text("not a manifest")
    monkeypatch.setenv(manifest.ENV_DIR, str(tmp_path))
    found = manifest.load_all()
    assert [type(f) for f in found] == [Incompatible, Manifest]
    assert found[0].id == "old" and "protocol 0" in found[0].reason


def test_no_folder_no_sources(tmp_path):
    assert manifest.load_all(tmp_path / "missing") == []


def test_a_source_checked_only_on_reload(tmp_path):
    assert manifest.load(write(tmp_path, MINIMAL + "background_check = false\n")).background_check is False


def test_the_settings_of_protocol_1_1(tmp_path):
    m = manifest.load(FAKE)
    folders, token = m.settings[2:]
    assert (folders.type, folders.default, folders.help, folders.required, folders.link) == (
        "folders", [{"path": "~/Applications", "recursive": False}], "Where to look for files.", False, None)
    assert (token.type, token.default, token.required) == ("secret", "", False)
    assert token.link == manifest.Link("Create a token…", "https://example.org/tokens")
    text = MINIMAL + _setting("folders", 'default = []\nrequired = true') + _setting(
        "secret", 'default = ""\nrequired = true').replace('"x"', '"token"')
    m = manifest.load(write(tmp_path, text))
    assert [(s.type, s.default, s.required) for s in m.settings] == [("folders", [], True), ("secret", "", True)]


def test_a_folder_default_may_omit_recursive_and_newer_keys_are_dropped(tmp_path):
    m = manifest.load(write(tmp_path, MINIMAL + _setting("folders", 'default = [{ path = "~/A", hidden = true }]')))
    assert m.settings[0].default == [{"path": "~/A", "recursive": False}]


def test_about_and_links_are_read_and_translated_like_the_description():
    m = manifest.load(FAKE)
    assert m.about == "It runs as you and reads nothing real.\n\nBy hand: fake --check\n"
    assert m.links == (manifest.Link("The fake's site", "https://example.org/fake"),)
    assert m.texts()[:4] == [m.name, m.description, m.about, "The fake's site"]


def test_texts_include_the_help_and_the_link_title():
    assert manifest.load(FAKE).texts()[-5:] == ["Folders", "Where to look for files.", "Access token",
                                                "Kept in the desktop's keyring.", "Create a token…"]
