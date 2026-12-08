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

    from kram.sources import config
    use_catalog(monkeypatch)

    async def test(app, pilot):
        screen = await open_settings(app, pilot, preferences.UPDATE_SOURCES)
        assert [str(b.label) for b in screen.query_one("#page").query(Button)] == [
            "System packages (dnf)  ·  Built in · always on", "Fake  ·  Off", "future  ·  Cannot be used"]
        await screen.show_page("source:fake")
        await pilot.pause()
        boxes = list(screen.query_one("#page").query(CheckBox))
        assert [(b.label, b.value, b.enabled) for b in boxes] == [
            ("Check for updates", False, True), ("Do not check on a metered connection", True, True)]
        boxes[0].action_toggle()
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
        assert [b.label for b in screen.query_one("#page").query(CheckBox)] == [
            "Check for updates", "Do not check on a metered connection"]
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
