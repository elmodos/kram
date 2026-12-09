"""The terminal front end's settings window (Settings → Preferences…, kram.tui.dialogs.settings): its pages, the
fields drawn from the registry, the columns and the Files tab following it, the update sources and Restore Defaults.
The window is worked through its API; keys are pressed only where the key is what is tested."""
import pytest

pytest.importorskip("textual")

from test_tui_menu import run  # noqa: E402
from test_tui_window import use_catalog  # noqa: E402
from textual.widgets import OptionList, Static  # noqa: E402

from kram.app import preferences  # noqa: E402
from kram.app.columns import COL_REASON  # noqa: E402
from kram.app.parity import Feature  # noqa: E402
from kram.sources import config  # noqa: E402
from kram.tui.dialogs.question import QuestionDialog  # noqa: E402
from kram.tui.dialogs.settings import SettingsScreen, field_id  # noqa: E402
from kram.tui.widgets import Button, CheckBox, Radio, Stepper  # noqa: E402


async def open_settings(app, pilot, page=preferences.GENERAL) -> SettingsScreen:
    app.main.open_preferences(page)
    await pilot.pause()
    assert isinstance(app.screen, SettingsScreen)
    return app.screen


def field(screen, key):
    return screen.query_one("#" + field_id(key))


def texts(screen) -> list[str]:
    return [str(w.render()) for w in screen.query_one("#page").query(Static)]


@pytest.mark.feature(Feature.SETTINGS_WINDOW, front="tui")
def test_comma_opens_the_window_and_tab_goes_between_the_list_and_the_page(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        await pilot.press("comma")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SettingsScreen)
        pages = screen.query_one("#pages", OptionList)
        lines = [pages.get_option_at_index(i).prompt.strip() if pages.get_option_at_index(i) else None
                 for i in range(pages.option_count)]
        assert [line.lstrip(app.glyphs.down + " ") for line in lines] == [
            "General", "Appearance", "Update Checks", "Update Sources", "System packages (dnf)", "Settings File"]
        assert screen.focused is pages and screen.page_id == preferences.GENERAL
        pages.highlighted = pages.get_option_index(preferences.APPEARANCE)  # moving shows the page
        await pilot.pause()
        assert screen.page_id == preferences.APPEARANCE
        await pilot.press("tab")
        assert screen.focused is field(screen, preferences.TUI_SCHEME)
        await pilot.press("down")
        assert screen.focused is field(screen, preferences.TUI_STATUS_GLYPHS)
        table = screen.query_one("#column-list")
        await pilot.press("down", "down")  # Centre scrolling, then the columns from their first row
        assert screen.focused is table and table.cursor == 0
        table.go(len(table.keys) - 1)
        await pilot.press("down")  # past the last column: the Files tab's choice
        assert screen.focused is field(screen, preferences.FILES_VIEW)
        await pilot.press("up")  # back into the columns, on their last row
        assert screen.focused is table and table.cursor == len(table.keys) - 1
        await pilot.press("tab")
        assert screen.focused is pages
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, SettingsScreen)
    run(test)


@pytest.mark.feature(Feature.SETTINGS_REGISTRY, front="tui")
@pytest.mark.feature(Feature.SETTINGS_PAGE_GENERAL, front="tui")
def test_the_general_page_is_the_registry_and_applies_at_once(monkeypatch):
    use_catalog(monkeypatch)
    monkeypatch.setattr(preferences.distro, "running_release", lambda: 44)  # on Fedora: Watch Fedora Releases

    async def test(app, pilot):
        screen = await open_settings(app, pilot)
        boxes = {b.label: b for b in screen.query_one("#page").query(CheckBox)}
        assert set(boxes) == {p.label for p in preferences.prefs_for("tui", preferences.GENERAL)}
        quit_box = boxes["Ask before quitting with changes not applied"]
        quit_box.action_toggle()
        await pilot.pause()
        assert preferences.value(preferences.TUI_CONFIRM_QUIT) is False
        preferences.set_value(preferences.PROGRESS_AUTO_CLOSE, True)  # the progress window's own checkbox
        assert boxes["Close the progress window when finished successfully"].value is True
    run(test)


@pytest.mark.feature(Feature.SETTINGS_PAGE_APPEARANCE, front="tui")
@pytest.mark.feature(Feature.SETTINGS_FILES_VIEW, front="tui")
def test_the_appearance_page_sets_the_look_and_the_files_tab(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.APPEARANCE)
        field(screen, preferences.TUI_CENTRE_SCROLLING).action_toggle()
        await pilot.pause()
        assert not app.main.list.centre
        scheme = field(screen, preferences.TUI_SCHEME)
        scheme.action_step(1)  # → in place: shown and kept at once
        await pilot.pause()
        assert app.theme == preferences.value(preferences.TUI_SCHEME) == "kram-turbo"
        files = field(screen, preferences.FILES_VIEW)
        assert isinstance(files, Radio) and files.value == "tree" and app.main.details.files.tree
        files.action_step(1)
        await pilot.pause()
        assert preferences.value(preferences.FILES_VIEW) == "list" and not app.main.details.files.tree
        app.main.details.action_files_mode()  # `f` in the Files tab
        await pilot.pause()
        assert files.value == "tree" and app.main.details.files.tree
    run(test)


@pytest.mark.feature(Feature.SETTINGS_PAGE_UPDATE_CHECKS, front="tui")
@pytest.mark.feature(Feature.SETTINGS_UPDATE_CHECKS_STALE_DAYS, front="tui")
def test_the_update_checks_page_holds_the_stale_days(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.UPDATE_CHECKS)
        days = field(screen, preferences.STALE_DAYS)
        assert isinstance(days, Stepper) and str(days.render()) == "< 7 days >"
        days.focus()
        await pilot.press("greater_than_sign")
        assert preferences.value(preferences.STALE_DAYS) == 8 and days.label == "8 days"
        await pilot.press("less_than_sign", "less_than_sign")
        assert preferences.value(preferences.STALE_DAYS) == 6
        preferences.set_value(preferences.STALE_DAYS, 30)  # restored, or set in a GUI
        assert days.value == 30
        assert not any("tray" in t for t in texts(screen))  # a terminal has none
    run(test)


@pytest.mark.feature(Feature.SETTINGS_PAGE_UPDATE_SOURCES, front="tui")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="tui")
def test_the_update_sources_list_the_system_packages_built_in(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.UPDATE_SOURCES)
        [source] = screen.query_one("#page").query(Button)
        assert source.label == "System packages (dnf)  ·  Built in · always on"
        source.action_press()
        await pilot.pause()
        assert screen.page_id == "source:dnf"
        boxes = list(screen.query_one("#page").query(CheckBox))
        assert [(b.label, b.value, b.enabled) for b in boxes] == [("Check for updates", True, False)]
        assert not any("tray" in t or "counted" in t for t in texts(screen))  # a terminal has no tray
    run(test)


@pytest.mark.feature(Feature.SOURCES_SETTINGS_STATE, front="tui")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="tui")
def test_an_installed_source_is_turned_on_and_its_form_is_its_manifest(monkeypatch, sources_dir):
    import tomllib


    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.UPDATE_SOURCES)
        assert [str(b.label) for b in screen.query_one("#page").query(Button)] == [
            "System packages (dnf)  ·  Built in · always on", "Fake  ·  Off", "future  ·  Cannot be used"]
        await screen.show_page("source:fake")
        await pilot.pause()
        boxes = list(screen.query_one("#page").query(CheckBox))
        assert [(b.label, b.value, b.enabled) for b in boxes] == [("Check for updates", False, True)]  # off: no more
        assert "How it works" in texts(screen) and "https://example.org/fake" in texts(screen)
        boxes[0].action_toggle()
        await pilot.pause()
        await pilot.pause()
        boxes = list(screen.query_one("#page").query(CheckBox))
        assert [(b.label, b.value, b.enabled) for b in boxes] == [
            ("Check for updates", True, True), ("Do not check on a metered connection", True, True),
            ("Recursive", False, True)]  # the folder of the folders field
        field(screen, "source:fake/interval_hours").set_value(6, tell=True)
        await pilot.pause()
        assert tomllib.loads(config.path("fake").read_text()) == {"enabled": True, "interval_hours": 6}
        await screen.show_page(preferences.UPDATE_SOURCES)
        await pilot.pause()
        assert "Fake  ·  On" in [str(b.label) for b in screen.query_one("#page").query(Button)]
    run(test)


@pytest.mark.feature(Feature.SETTINGS_WINDOW, front="tui")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_FORM, front="tui")
def test_the_cursor_walks_through_every_page_with_two_sources(monkeypatch, sources_dir):
    """Two source pages in a row have fields of the same ids: the old ones must be gone before the new are mounted."""
    use_catalog(monkeypatch)

    async def test(app, pilot):
        await pilot.press("comma")
        await pilot.pause()
        screen = app.screen
        pages = screen.query_one("#pages", OptionList)
        ids = [page_id for page_id in screen.page_ids if page_id is not None]
        assert {"source:dnf", "source:fake"} <= set(ids)
        for key, expected in [("down", i) for i in ids[1:]] + [("up", i) for i in reversed(ids[:-1])]:
            await pilot.press(key)
            await pilot.pause()
            assert screen.page_id == pages.get_option_at_index(pages.highlighted).id == expected
        for _ in range(2):  # drawn again while it is shown
            await screen.show_page("source:fake")
        await pilot.pause()
        # the source is off: only its switch is there (SETTINGS_SOURCE_OFF_HIDES), once, not twice
        assert [b.label for b in screen.query_one("#page").query(CheckBox)] == ["Check for updates"]
        config.set_value("fake", config.ENABLED, True)
        preferences.changed.emit(preferences.source_key("fake", config.ENABLED))
        await pilot.pause()
        await pilot.pause()
        assert [b.label for b in screen.query_one("#page").query(CheckBox)] == [
            "Check for updates", "Do not check on a metered connection", "Recursive"]  # and the folder's own box
    run(test)


@pytest.mark.feature(Feature.SETTINGS_PAGE_FILE, front="tui")
@pytest.mark.feature(Feature.SETTINGS_RESTORE_DEFAULTS, front="tui")
def test_the_settings_file_page_restores_defaults(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.SETTINGS_FILE)
        assert any(t.strip().endswith("kram/kram.conf") for t in texts(screen))
        preferences.set_value(preferences.STATUS_CLICK, True)
        app.set_scheme("kram-console")
        order, hidden = preferences.shown_columns("tui")
        preferences.set_shown_columns("tui", order, hidden - {COL_REASON})
        await pilot.pause()
        assert COL_REASON in [c for c, _w in app.main.list.columns]
        screen.query_one("#restore-general", Button).action_press()
        await pilot.pause()
        assert preferences.value(preferences.STATUS_CLICK) is False and app.scheme == "kram-console"
        screen.query_one("#restore-all", Button).action_press()
        await pilot.pause()
        question = app.screen
        assert isinstance(question, QuestionDialog) and "tray" not in question.question.text
        question.dismiss("cancel")
        await pilot.pause()
        assert app.scheme == "kram-console"
        screen.query_one("#restore-all", Button).action_press()
        await pilot.pause()
        app.screen.dismiss("restore")
        await pilot.pause()
        assert app.scheme == app.theme == preferences.TUI_SCHEME_DEFAULT
        assert COL_REASON not in [c for c, _w in app.main.list.columns]  # hidden by default in a terminal
    run(test)


# ---------------------------------------------------------------- update source protocol 1.1 (APPIMAGE_SOURCE.md A3)

@pytest.mark.feature(Feature.SETTINGS_SOURCE_FOLDERS, front="tui")
def test_a_source_s_folders_are_added_removed_and_recursive(monkeypatch, sources_dir, tmp_path):
    from source_kit import FOLDERS


    use_catalog(monkeypatch)
    (tmp_path / "apps").mkdir()

    async def test(app, pilot):
        chosen = [str(tmp_path / "apps"), str(tmp_path / "apps"), None]
        app.ui.choose_folder = lambda title, done: done(chosen.pop(0))
        config.set_value("fake", config.ENABLED, True)  # its settings show only while it is on
        screen = await open_settings(app, pilot, "source:fake")
        fid = field_id(FOLDERS)
        assert "~/Applications" in texts(screen)
        screen.query_one(f"#{fid}-rec-0", CheckBox).action_toggle()
        await pilot.pause()
        assert config.read("fake")["folders"] == [{"path": "~/Applications", "recursive": True}]
        for _i in range(3):  # the same folder twice: listed once; then Cancel
            screen.query_one(f"#{fid}-add", Button).action_press()
            await pilot.pause()
        assert [f["path"] for f in config.read("fake")["folders"]] == ["~/Applications", str(tmp_path / "apps")]
        assert str(tmp_path / "apps") in texts(screen)
        screen.query_one(f"#{fid}-del-0", Button).action_press()
        await pilot.pause()
        assert config.read("fake")["folders"] == [{"path": str(tmp_path / "apps"), "recursive": False}]
        assert "~/Applications" not in texts(screen)
    run(test)


@pytest.mark.feature(Feature.SETTINGS_SOURCE_SECRET, front="tui")
def test_a_source_s_secret_is_kept_hidden_and_forgotten(monkeypatch, sources_dir, keyring):
    from source_kit import TOKEN
    from textual.widgets import Input

    from kram.app import source_settings
    from kram.sources import secrets
    use_catalog(monkeypatch)

    async def test(app, pilot):
        config.set_value("fake", config.ENABLED, True)  # its settings show only while it is on
        screen = await open_settings(app, pilot, "source:fake")
        fid = field_id(TOKEN)
        note = lambda: str(screen.query_one(f"#{fid}-note", Static).render())  # noqa: E731
        button = lambda name: screen.query_one(f"#{fid}-{name}", Button)  # noqa: E731
        entry = screen.query_one("#" + fid, Input)
        assert entry.password and note() == "Not set." and not button("forget").enabled
        button("show").action_press()
        await pilot.pause()
        assert not entry.password and str(button("show").label) == "Hide"
        entry.value = "ghp_1"
        button("keep").action_press()
        await pilot.pause()
        assert keyring.values[("fake", "token")][1] == "ghp_1"
        entry = screen.query_one("#" + fid, Input)  # the field drawn again
        assert entry.value == "" and entry.placeholder == "Type a new one to replace it"
        assert note() == "Kept in the desktop's keyring." and button("forget").enabled
        assert "token" not in config.read("fake")  # never in the settings file
        button("forget").action_press()
        await pilot.pause()
        assert keyring.values == {} and note() == "Not set."

        keyring.available_ = False  # no Secret Service: the file, after a question
        answers = [None, source_settings.KEEP_IN_FILE]
        asked = []
        app.ui.ask = lambda question, done: asked.append(question.title) or done(answers.pop(0))
        entry = screen.query_one("#" + fid, Input)
        entry.value = "ghp_2"
        entry.focus()
        await pilot.press("enter")  # Cancel
        assert secrets.where("fake", "token") == "" and entry.value == "ghp_2"
        await pilot.press("enter")  # Keep in a File
        await pilot.pause()
        assert asked == ["Keep It in a File?"] * 2 and secrets.where("fake", "token") == secrets.FILE
        assert note().startswith("Kept in ") and "readable only by you" in note()
    run(test)


@pytest.mark.feature(Feature.SETTINGS_SOURCE_HELP_LINK, front="tui")
def test_a_source_setting_s_help_and_link(monkeypatch, sources_dir):
    from source_kit import TOKEN
    use_catalog(monkeypatch)

    async def test(app, pilot):
        opened = []
        app.ui.open_web_link = lambda url: opened.append(url) or True
        config.set_value("fake", config.ENABLED, True)  # its settings show only while it is on
        screen = await open_settings(app, pilot, "source:fake")
        shown = texts(screen)
        assert "Where to look for files." in shown and "https://example.org/tokens" in shown
        link = screen.query_one(f"#{field_id(TOKEN)}-link", Button)
        assert str(link.label) == "Create a token…"
        link.action_press()
        await pilot.pause()
        assert opened == ["https://example.org/tokens"]
    run(test)


@pytest.mark.feature(Feature.SETTINGS_SOURCE_OFF_HIDES, front="tui")
@pytest.mark.feature(Feature.SETTINGS_SOURCE_ABOUT, front="tui")
def test_a_source_that_is_off_shows_how_it_works_but_not_its_settings(monkeypatch, sources_dir):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        opened = []
        app.ui.open_web_link = lambda url: opened.append(url) or True
        screen = await open_settings(app, pilot, "source:fake")
        shown = texts(screen)
        assert shown[shown.index("How it works"):] == [
            "How it works", "It runs as you and reads nothing real.", "By hand: fake --check",
            "https://example.org/fake"]  # and nothing of its form
        link = screen.query_one("#about-link-0", Button)
        assert str(link.label) == "The fake's site"
        link.action_press()
        await pilot.pause()
        assert opened == ["https://example.org/fake"]
        config.set_value("fake", config.ENABLED, True)
        preferences.changed.emit(preferences.source_key("fake", config.ENABLED))
        await pilot.pause()
        await pilot.pause()
        assert "Where to look for files." in texts(screen) and "How it works" in texts(screen)
    run(test)
