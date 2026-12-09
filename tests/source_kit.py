"""Helpers for the front ends' tests of update source protocol 1.1 (docs/APPIMAGE_SOURCE.md step A3): the fake source
of tests/data/sources/fake with a required setting, a failed check that offers its actions, an update with a page."""
import json
from pathlib import Path

from kram.app import preferences
from kram.sources import state

TOKEN = preferences.source_key("fake", "token")
FOLDERS = preferences.source_key("fake", "folders")
ERROR_URL = "https://example.org/help/token"
ROW_URL = "https://example.org/releases/one-1.10"


def require(sources_dir: Path, setting: str = "token") -> None:
    """The fake installed with `setting` required (its settings are read again)."""
    path = sources_dir / "fake.toml"
    marker = f'[[settings]]\nid = "{setting}"\n'
    path.write_text(path.read_text().replace(marker, marker + "required = true\n"))
    preferences.source_prefs.cache_clear()


def fail_check(setting: str = "token", url: str = ERROR_URL, code: str = "auth") -> None:
    """The kept check of `source_checks` failed: the token was refused, a page explains it."""
    kept = state.read("fake")
    kept.update(error="The token was refused.", error_code=code, error_setting=setting, error_url=url)
    state.path("fake").write_text(json.dumps(kept))


def give_pages() -> None:
    """The first update of `source_checks` has a page (its release notes)."""
    kept = state.read("fake")
    kept["items"][0]["url"] = ROW_URL
    state.path("fake").write_text(json.dumps(kept))
