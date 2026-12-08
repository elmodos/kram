import gc
import os

import pytest

# kram.i18n picks the language at import time; tests compare English source strings
os.environ["LANGUAGE"] = "en"


@pytest.fixture(autouse=True)
def _settings_file(tmp_path_factory, monkeypatch):
    """kram.core.settings writes to a kram.conf of the test's own, never the user's."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))


@pytest.fixture(autouse=True)
def _no_update_sources(tmp_path_factory, monkeypatch):
    """No update source is installed, whatever the system has: a test that wants some points KRAM_SOURCES_DIR at its
    own (sources_dir). Their settings, read once per run, are read again."""
    monkeypatch.setenv("KRAM_SOURCES_DIR", str(tmp_path_factory.mktemp("sources")))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))  # never the user's kept checks
    from kram.app import preferences, settings_window
    monkeypatch.setattr(settings_window, "recheck", lambda: None)  # never the user's own checker
    preferences.source_prefs.cache_clear()
    yield
    preferences.source_prefs.cache_clear()


class MemoryKeyring:
    """kram.sources.secrets.Keyring in memory: the tests never touch the user's Secret Service. `available` False is a
    terminal over ssh; `locked` a keyring waiting for its password (unlocked by a lookup that may ask)."""

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], tuple[str, str]] = {}  # (source, setting) → (label, value)
        self.available_ = True
        self.locked = False
        self.unlocks = 0

    def available(self) -> bool:
        return self.available_

    def lookup(self, source_id: str, setting_id: str, unlock: bool) -> str | None:
        from kram.sources import secrets
        if not self.available_ or (source_id, setting_id) not in self.values:
            return None
        if self.locked:
            if not unlock:
                raise secrets.Locked(f"{source_id}/{setting_id}")
            self.locked = False
            self.unlocks += 1
        return self.values[(source_id, setting_id)][1]

    def holds(self, source_id: str, setting_id: str) -> bool:
        return self.available_ and (source_id, setting_id) in self.values

    def store(self, source_id: str, setting_id: str, label: str, value: str) -> None:
        from kram.sources import secrets
        if not self.available_:
            raise secrets.Unavailable("no Secret Service")
        self.values[(source_id, setting_id)] = (label, value)

    def clear(self, source_id: str, setting_id: str) -> None:
        if self.available_:
            self.values.pop((source_id, setting_id), None)


@pytest.fixture(autouse=True)
def keyring(monkeypatch) -> MemoryKeyring:
    from kram.sources import secrets
    fake = MemoryKeyring()
    monkeypatch.setattr(secrets, "keyring", fake)
    return fake


@pytest.fixture
def sources_dir(tmp_path, monkeypatch):
    """The fake update source of tests/data/sources installed, and an incompatible one beside it."""
    import shutil
    from pathlib import Path

    from kram.app import preferences
    folder = tmp_path / "installed-sources"
    shutil.copytree(Path(__file__).parent / "data" / "sources" / "fake", folder)
    (folder / "future.toml").write_text('id = "future"\nname = "Future"\nexec = "x"\nprotocol = 9\n'
                                        'commands = ["check", "apply"]\n')
    monkeypatch.setenv("KRAM_SOURCES_DIR", str(folder))
    preferences.source_prefs.cache_clear()
    return folder


@pytest.fixture(autouse=True)
def _tui_made_up_catalog(request, monkeypatch):
    """A terminal front end's test runs its window over a small made-up catalog unless it gives one of its own
    (test_tui_window.use_catalog): never the system's, which libdnf5 would load in a second or two."""
    if request.module.__name__.startswith("test_tui"):
        try:
            import textual  # noqa: F401
        except ImportError:
            return
        from test_tui_window import snapshot, use_catalog

        from kram.tui.dialogs import wait
        monkeypatch.setattr(wait, "PAINT_SECONDS", 0)  # nothing here keeps the screen from drawing
        use_catalog(monkeypatch, snapshot(40))


@pytest.fixture(scope="module", autouse=True)
def _collect_garbage():
    """Let the garbage collector free the Qt windows and dialogs a module's tests left behind, at the module's end.

    Collected whenever the collector happens to run, in the middle of a later test, they crash PySide6 6.12
    (seen in the COPR rawhide builds).
    """
    yield
    gc.collect()


def pytest_configure(config):
    config.addinivalue_line("markers", 'feature(feature, front): this test proves the feature for the "qt" or "gtk" '
                                       "front end (docs/PARITY.md)")


def pytest_sessionfinish(session, exitstatus):
    """Delete the Qt windows and dialogs the tests left behind before the interpreter exits.

    Tests create dialogs without a parent; left to PySide6's own cleanup at exit, PySide6 6.12 with Python 3.15
    deletes them in the wrong order and segfaults after a passing run (the COPR rawhide build of 0.12.0).
    """
    import sys
    if "PySide6.QtWidgets" not in sys.modules:
        return
    import shiboken6
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    # only the windows without a parent: a dialog with one is a top-level widget too, and goes with its parent
    for widget in [w for w in app.topLevelWidgets() if w.parentWidget() is None]:
        if shiboken6.isValid(widget):
            shiboken6.delete(widget)
    gc.collect()


@pytest.fixture
def source_checks(sources_dir, monkeypatch):
    """The fake source installed and on, with a kept check of two updates (One requires Platform and shadows an
    installed system package, a note is under Platform). The checks started are collected, not run: `(OtherUpdates, source id)`, as a window
    of an earlier test may still be listening."""
    import json

    from kram.app.other_updates import OtherUpdates
    from kram.sources import config, state
    config.set_value("fake", config.ENABLED, True)
    items = [
        {"id": "one", "name": "One", "installed": "1.0", "available": "1.10", "severity": "low",
         "fields": {"branch": "stable", "installation": "user", "download": 2048}, "note": "",
         "shadows": ["bash", "not-installed"], "requires": ["platform"]},
        {"id": "platform", "name": "Platform", "installed": "", "available": "1.9", "severity": "medium",
         "fields": {"branch": "2", "installation": "system", "download": 1024}, "note": "Needed by One 1.10."},
    ]
    state.path("fake").parent.mkdir(parents=True, exist_ok=True)
    state.path("fake").write_text(json.dumps({"items": items, "checked_at": "2026-12-03T10:15:00Z", "error": "",
                                              "warnings": ["A remote has no cached data."]}))
    started = []
    monkeypatch.setattr(OtherUpdates, "_start", lambda self, run, source_id: started.append((self, source_id)))
    return started
