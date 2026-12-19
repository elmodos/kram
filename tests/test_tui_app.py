"""The terminal front end's foundation (docs/TUI_SPEC.md §4–§6, §8, §9, §10.21, §12, §13): its layout and who gets a
key, the colours, its own controls, the question dialog, the Ui port, the main loop's port and its settings.

Run with Textual's headless driver (`App.run_test`, `Pilot`): no terminal needed. Skipped without Textual.
"""
import asyncio
import threading
from types import SimpleNamespace

import pytest

pytest.importorskip("textual")

from rich.style import Style  # noqa: E402
from textual.app import App, ComposeResult  # noqa: E402
from textual.containers import Vertical  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.widgets import Input, OptionList  # noqa: E402

from kram import __version__  # noqa: E402
from kram.app import preferences  # noqa: E402
from kram.app.parity import Feature  # noqa: E402
from kram.app.ports import CANCEL, OK, Question  # noqa: E402
from kram.app.ports import Button as QuestionButton
from kram.core.marks import Action  # noqa: E402
from kram.core.model import Status  # noqa: E402
from kram.tui import glyphs, loop  # noqa: E402
from kram.tui.__main__ import parse_args  # noqa: E402
from kram.tui.app import KramApp, TooSmall  # noqa: E402
from kram.tui.dialogs.path import PathDialog, complete  # noqa: E402
from kram.tui.dialogs.question import QuestionDialog, default_button, escape_answer  # noqa: E402
from kram.tui.palette import ROLES, role  # noqa: E402
from kram.tui.widgets import Button, CheckBox, ChoiceList, hint  # noqa: E402

WIDE, NARROW = (120, 40), (80, 24)


def run(test, size=WIDE, app=None):
    """Run `test(app, pilot)` in a headless app of the given terminal size."""
    app = app or KramApp()

    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await test(app, pilot)
    asyncio.run(go())
    return app


def focused_panel(app) -> str | None:
    return next((name for name in ("sidebar", "details") if app.has_focus_in(name)), None) or (
        "list" if app.window.focused is app.list_widget else None)


# ---------------------------------------------------------------- start and keys

def test_starts_wide_with_both_panels_and_the_list_focused():
    async def test(app, pilot):
        assert app.shown_panels() == ["sidebar", "details"]
        assert focused_panel(app) == "list"
        assert app.window.query_one("#body").has_class("tall")
        assert app.window.query_one("#packages").border_title == "Packages"
    run(test)


def test_window_keys_are_off_under_a_modal_screen_and_in_a_text_field():
    async def test(app, pilot):
        assert app.check_action("toggle_panel", ("sidebar",))
        app.push_screen(ChoiceList("Views", [("a", "A"), ("b", "B")], "a"))
        await pilot.pause()
        assert app.check_action("toggle_panel", ("sidebar",)) is False
        assert app.check_action("quit", ()) is False
        await pilot.press("g")  # nothing moves under the modal screen
        assert app.shown_panels() == ["sidebar", "details"] and len(app.screen_stack) == 2
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1 and app.check_action("toggle_panel", ("sidebar",))
        # a text field in the window takes "g" as a letter
        field = Input(id="probe")
        await app.window.query_one("#main").mount(field)
        field.focus()
        await pilot.pause()
        assert app.check_action("toggle_panel", ("sidebar",)) is False
        await pilot.press("g")
        assert field.value == "g" and app.shown_panels() == ["sidebar", "details"]
        app.list_widget.focus()
        await pilot.pause()
        assert app.check_action("toggle_panel", ("sidebar",))
    run(test)


# ---------------------------------------------------------------- panels (§5.2, §6.4)

async def toggle(app, pilot, name: str) -> None:
    """`g` (the sidebar) or `d` (the details)."""
    app.action_toggle_panel(name)
    await pilot.pause()


async def back_to_list(app, pilot) -> None:
    """`Esc` in the window."""
    app.action_back_to_list()
    await pilot.pause()


def test_the_window_s_keys():
    """The keys of the window (§4.4): bound to the actions the tests call."""
    keys = {key: b.action for b in KramApp.BINDINGS for key in b.key.split(",")}
    assert keys["g"] == "toggle_panel('sidebar')" and keys["d"] == "toggle_panel('details')"
    assert keys["escape"] == "back_to_list"
    question = {b.key: b.action for b in QuestionDialog.BINDINGS}
    assert question == {"escape": "cancel", "left": "app.focus_previous", "right": "app.focus_next"}


def test_wide_a_panel_toggled_is_focused_and_unpinned_when_toggled_again():
    async def test(app, pilot):
        await toggle(app, pilot, "sidebar")
        assert focused_panel(app) == "sidebar" and app.shown_panels() == ["sidebar", "details"]
        await toggle(app, pilot, "sidebar")
        assert focused_panel(app) == "list" and app.shown_panels() == ["details"]
        assert preferences.value(preferences.TUI_PINNED) == "details"
        await toggle(app, pilot, "sidebar")  # shown and pinned again
        assert focused_panel(app) == "sidebar" and preferences.value(preferences.TUI_PINNED) == "both"
        await back_to_list(app, pilot)  # a pinned panel stays
        assert focused_panel(app) == "list" and app.shown_panels() == ["sidebar", "details"]
        await toggle(app, pilot, "details")
        await toggle(app, pilot, "details")
        assert focused_panel(app) == "list" and app.shown_panels() == ["sidebar"]
        await pilot.press("tab")
        assert focused_panel(app) in ("sidebar", "list")
    run(test)


def test_narrow_panels_slide_over_one_at_a_time():
    async def test(app, pilot):
        assert app.narrow and app.shown_panels() == []
        await toggle(app, pilot, "sidebar")
        assert app.shown_panels() == ["sidebar"] and focused_panel(app) == "sidebar"
        await toggle(app, pilot, "details")  # the sidebar makes room for the details
        assert app.shown_panels() == ["details"] and focused_panel(app) == "details"
        assert app.panel("details").styles.height.value == 11
        await back_to_list(app, pilot)  # a slide-over closes
        assert app.shown_panels() == [] and focused_panel(app) == "list"
        await toggle(app, pilot, "details")
        await toggle(app, pilot, "details")
        assert app.shown_panels() == [] and focused_panel(app) == "list"
        assert preferences.value(preferences.TUI_PINNED) == "both"  # a slide-over is not a pin
    run(test, NARROW)


def test_narrow_to_wide_keeps_the_open_slide_over_as_a_pinned_panel():
    async def test(app, pilot):
        await toggle(app, pilot, "details")
        await toggle(app, pilot, "details")  # wide: the details unpinned
        assert app.shown_panels() == ["sidebar"]
        await pilot.resize_terminal(*NARROW)
        await pilot.pause()
        await toggle(app, pilot, "details")
        assert app.shown_panels() == ["details"]
        await pilot.resize_terminal(*WIDE)
        await pilot.pause()
        assert app.shown_panels() == ["sidebar", "details"] and focused_panel(app) == "details"
        assert preferences.value(preferences.TUI_PINNED) == "both"
    run(test)


def test_wide_to_narrow_hides_every_panel_but_the_focused_one():
    async def test(app, pilot):
        await toggle(app, pilot, "sidebar")
        await pilot.resize_terminal(*NARROW)
        await pilot.pause()
        assert app.shown_panels() == ["sidebar"] and focused_panel(app) == "sidebar"
        await pilot.resize_terminal(*WIDE)
        await pilot.pause()
        app.list_widget.focus()
        await pilot.resize_terminal(*NARROW)
        await pilot.pause()
        assert app.shown_panels() == [] and focused_panel(app) == "list"
    run(test)


def test_the_details_slide_over_leaves_rows_of_the_list_in_a_tiny_terminal():
    async def test(app, pilot):
        await toggle(app, pilot, "details")
        assert app.panel("details").styles.height.value == 6  # 3/5 of the 10 lines of the body
    run(test, (40, 12))


def test_a_small_terminal_shows_only_how_large_it_must_be():
    async def test(app, pilot):
        await toggle(app, pilot, "sidebar")
        await pilot.resize_terminal(39, 11)
        await pilot.pause()
        assert isinstance(app.screen, TooSmall)
        await pilot.press("d")  # nothing else reacts
        assert isinstance(app.screen, TooSmall) and app.check_action("command_palette", ()) is False
        await pilot.resize_terminal(*NARROW)
        await pilot.pause()
        assert not isinstance(app.screen, TooSmall) and len(app.screen_stack) == 1
        assert focused_panel(app) == "sidebar"  # as it was
    run(test)


def test_the_small_terminal_screen_quits_with_q():
    async def test(app, pilot):
        await pilot.press("q")
        await pilot.pause()
    app = run(test, (30, 10))
    assert app.return_code == 0


# ---------------------------------------------------------------- colours (§9)

def test_set_scheme_turns_ansi_colours_on_for_16_colour_schemes_only():
    async def test(app, pilot):
        assert app.theme == "kram-terminal" and app.ansi_color
        for scheme, ansi in (("kram-turbo", True), ("kram-ayu-dark", False), ("kram-console", True),
                             ("kram-ayu-light", False), ("kram-terminal", True)):
            app.set_scheme(scheme)
            await pilot.pause()
            assert (app.theme, app.ansi_color) == (scheme, ansi)
            assert preferences.value(preferences.TUI_SCHEME) == scheme
        app.set_scheme("kram-ayu-light", save=False)  # a preview
        assert preferences.value(preferences.TUI_SCHEME) == "kram-terminal"
    run(test)


def test_a_true_colour_scheme_picked_after_a_16_colour_one_drops_the_16_colour_styles():
    """The 16-colour cursors are reverse video, and Console underlines the blurred one. A true-colour scheme picked
    with Enter in Colours… after a 16-colour one kept them until a restart: Enter sets the previewed scheme again."""
    from kram.tui.dialogs.colours import ColoursDialog

    async def test(app, pilot):
        assert app.ansi_color
        assert role("cursor-blurred").reverse and role("cursor").reverse
        app.push_screen(ColoursDialog(app.theme))
        await pilot.pause()
        options = app.screen.query_one(OptionList)
        options.highlighted = app.screen.values.index("kram-ayu-dark")  # previewed
        await pilot.pause()
        assert app.theme == "kram-ayu-dark" and not role("cursor-blurred").underline
        options.action_select()
        await pilot.pause()
        assert app.theme == "kram-ayu-dark" and not app.ansi_color and not app.has_pseudo_class("ansi")
        assert not role("cursor-blurred").reverse and not role("cursor").reverse
        assert role("cursor-blurred").bgcolor is not None
        app.set_scheme("kram-console", save=False)
        await pilot.pause()
        assert role("cursor-blurred").underline and role("cursor").reverse
    run(test)


def test_turbo_s_bars_are_grey_only_while_it_is_on():
    """The drawing of Turbo's bars and cursor: tests/test_tui_draw.py. Here: the app's class and CSS follow the
    scheme, whichever way it changes."""
    from textual.color import Color

    from kram.tui.widgets import KeyFooter

    async def test(app, pilot):
        footer, top = app.query_one(KeyFooter), app.query_one("#top")
        grey = Color.parse("ansi_white")
        app.set_scheme("kram-turbo", save=False)
        await pilot.pause()
        assert app.has_class("-kram-turbo") and footer.styles.background == grey and top.styles.background == grey
        app.theme = "kram-console"  # as Textual's command palette does
        await pilot.pause()
        assert not app.has_class("-kram-turbo") and footer.styles.background != grey
        assert top.styles.background != grey
    run(test)


def test_turbo_s_roles_are_written_for_each_surface():
    """A dialog, a menu and the settings window are grey: their roles are dark ones, said by the scheme's file for
    that surface (nothing turns a light colour dark after the drawing); the window's and the panels' stay light."""
    def colour(style):
        c = style.color
        return c.number if c.triplet is None else str(c.get_truecolor().hex)

    async def test(app, pilot):
        for name, light, dark, red in (("kram-turbo", 7, 8, 1), ("kram-turbo-tango", "#d3d7cf", "#555753", "#cc0000")):
            app.set_scheme(name, save=False)
            await pilot.pause()
            assert colour(role("muted")) == light
            for surface in ("dialog", "settings"):
                assert colour(role("muted", surface=surface)) == dark
            assert colour(role("muted", surface="menu")) in (0, "#2e3436")  # a disabled entry is dim as a whole
            for surface in ("dialog", "menu", "settings"):
                assert role("key", surface=surface).bold and colour(role("key", surface=surface)) == red
            assert colour(role("muted", surface="panel.packages")) == light
            assert colour(role("key", bar=True)) == red
    run(test)


def test_a_widget_is_on_the_surface_that_holds_it():
    from kram.tui.palette import surface_of

    async def test(app, pilot):
        for panel in ("packages", "sidebar", "details"):
            assert surface_of(app.query_one(f"#{panel}")) == f"panel.{panel}"
        assert surface_of(app.query_one("#top")) == "bars"
        assert surface_of(app.query_one("#views")) == "panel.sidebar"  # inside a panel: its surface
        assert surface_of(app.screen) == "core"
    run(test)


def test_each_scheme_has_its_own_class():
    async def test(app, pilot):
        app.set_scheme("kram-turbo", save=False)
        await pilot.pause()
        assert app.has_class("-kram-turbo") and not app.has_class("-kram-turbo-tango")
        app.set_scheme("kram-turbo-tango", save=False)
        await pilot.pause()
        assert app.has_class("-kram-turbo-tango") and not app.has_class("-kram-turbo") and not app.ansi_color
        app.theme = "kram-console"
        await pilot.pause()
        assert app.has_class("-kram-console") and not app.has_class("-kram-turbo-tango")
    run(test)


def test_only_the_scheme_in_use_has_its_rules_in_the_stylesheet():
    from kram.tui.app import SCHEME_SOURCE

    async def test(app, pilot):
        for name in ("kram-turbo", "kram-ayu-dark", "kram-terminal"):
            app.set_scheme(name, save=False)
            await pilot.pause()
            css = app.stylesheet.source[SCHEME_SOURCE].content
            assert f"App.-{name} " in css
            assert all(f"App.-{other} " not in css for other in ("kram-turbo", "kram-ayu-dark", "kram-terminal")
                       if other != name)
            assert app.has_class(f"-{name}")
    run(test)


def _user_scheme(tmp_path, monkeypatch, name, text):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    folder = tmp_path / "kram" / "tui-schemes"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toml").write_text(text, encoding="utf-8")
    return folder / f"{name}.toml"


def _mine(label="Mine", text="#FFFFFF"):
    from kram.tui.scheme import BUILTIN_DIR
    return (BUILTIN_DIR / "ayu-dark.toml").read_text().replace('name = "Ayu dark"', f'name = "{label}"').replace(
        'text = "#BFBDB6"', f'text = "{text}"')


@pytest.mark.feature(Feature.SETTINGS_COLOUR_SCHEME_FILES, front="tui")
def test_a_scheme_of_the_users_file_is_listed_read_when_chosen_and_read_again(tmp_path, monkeypatch):
    from kram.tui.palette import schemes
    path = _user_scheme(tmp_path, monkeypatch, "mine", _mine())

    async def test(app, pilot):
        assert ("user-mine", "* Mine") in schemes()
        assert app.set_scheme("user-mine", save=False) and app.has_class("-user-mine")
        assert role("muted").color is not None and app.get_theme("user-mine").foreground == "#FFFFFF"
        # edited, then another scheme and this one again: the file is read anew
        path.write_text(_mine("Mine", "#00FF00"), encoding="utf-8")
        app.set_scheme("kram-console", save=False)
        await pilot.pause()
        assert not app.has_class("-user-mine")
        app.set_scheme("user-mine", save=False)
        await pilot.pause()
        assert app.get_theme("user-mine").foreground == "#00FF00"
        assert app.set_scheme("user-mine") and preferences.value(preferences.TUI_SCHEME) == "user-mine"
    run(test)


@pytest.mark.feature(Feature.SETTINGS_COLOUR_SCHEME_FILES, front="tui")
@pytest.mark.parametrize("utf8", [True, False])
def test_the_list_of_schemes_marks_the_users_own_files(tmp_path, monkeypatch, utf8):
    """A scheme of the user's own folder has the `own` mark before its name, one that replaces a built-in too (named
    as its file says); a file that cannot be used the warning mark; the system's (built-ins, a distribution's folder)
    a blank of the same width. The value is the theme's name, without a mark."""
    from kram.tui import glyphs, user_schemes
    from kram.tui.palette import schemes
    from kram.tui.scheme import BUILTIN_DIR
    _user_scheme(tmp_path, monkeypatch, "mine", _mine())
    _user_scheme(tmp_path, monkeypatch, "turbo", (BUILTIN_DIR / "turbo.toml").read_text().replace(
        'name = "Turbo"', 'name = "Turbo (mine)"'))
    _user_scheme(tmp_path, monkeypatch, "broken", "not toml [[")
    distro = tmp_path / "distro"
    distro.mkdir()
    (distro / "theirs.toml").write_text(_mine("Theirs"), encoding="utf-8")
    monkeypatch.setattr(user_schemes, "SYSTEM_DIR", distro)
    g = glyphs.UNICODE if utf8 else glyphs.ASCII
    listed = dict(schemes(utf8))
    assert listed["kram-turbo"] == f"{g.own} Turbo (mine)" and listed["user-mine"] == f"{g.own} Mine"
    assert listed["user-broken"] == f"{g.warning} broken"
    assert listed["kram-console"] == "  Console" and listed["user-theirs"] == "  Theirs"
    assert len(g.own) == len(g.warning) == 1
    assert {"user-mine", "user-broken", "user-theirs"} <= preferences.extra_choices[preferences.TUI_SCHEME]()


def _bad_textual():
    return _mine("Bad") + '\n[textual]\nblock-cursor-text-style = "sparkly"\n'


def test_a_bad_textual_variable_is_refused_when_chosen_at_the_start_and_by_check_scheme(tmp_path, monkeypatch,
                                                                                      capsys):
    """A `[textual]` value Textual's CSS cannot read stopped kram-tui as it applied the scheme, at its start too when
    the scheme was the saved one: it is refused as the file is read, with the variable named."""
    from kram.tui.__main__ import check_scheme
    path = _user_scheme(tmp_path, monkeypatch, "bad", _bad_textual())
    assert check_scheme(str(path)) == 1
    assert "textual.block-cursor-text-style: 'sparkly'" in capsys.readouterr().out

    async def chosen(app, pilot):
        app.set_scheme("kram-console", save=False)
        await pilot.pause()
        assert app.set_scheme("user-bad", save=False) is False
        assert app.scheme == "kram-console" and app.has_class("-kram-console")
        assert "bad.toml" in app.top_line.message and "block-cursor-text-style" in app.top_line.message
    run(chosen)
    preferences.store.set(preferences.TUI_SCHEME, "user-bad")

    async def saved(app, pilot):
        assert app.scheme == "kram-terminal" and "block-cursor-text-style" in app.top_line.message
    run(saved)


def test_a_scheme_whose_css_textual_cannot_read_leaves_the_scheme_before(tmp_path, monkeypatch):
    """What the file's check cannot foresee: the CSS fails as the scheme is applied. The scheme before stays (at the
    start, the default one), and the top line says so, instead of a stop."""
    from kram.tui import scheme_theme
    monkeypatch.setattr(scheme_theme, "textual_errors", lambda scheme: [])  # the check passes it
    _user_scheme(tmp_path, monkeypatch, "bad", _bad_textual())

    async def chosen(app, pilot):
        app.set_scheme("kram-console", save=False)
        await pilot.pause()
        assert app.set_scheme("user-bad") is False
        await pilot.pause()
        assert app.scheme == "kram-console" and app.theme == "kram-console" and app.has_class("-kram-console")
        assert preferences.value(preferences.TUI_SCHEME) != "user-bad"
        assert "bad.toml" in app.top_line.message and "[textual]" in app.top_line.message
    run(chosen)
    preferences.store.set(preferences.TUI_SCHEME, "user-bad")

    async def saved(app, pilot):
        assert app.scheme == "kram-terminal" and app.theme == "kram-terminal"
        assert "[textual]" in app.top_line.message
    run(saved)


def test_a_wrong_file_keeps_the_scheme_before_and_says_what_is_wrong(tmp_path, monkeypatch):
    _user_scheme(tmp_path, monkeypatch, "broken", "[scheme]\nformat = 1\nname = \"B\"\nkind = \"ansi\"\n[core]\n"
                 "text = \"#112233\"\n")

    async def test(app, pilot):
        app.set_scheme("kram-console", save=False)
        await pilot.pause()
        assert app.set_scheme("user-broken", save=False) is False
        assert app.scheme == "kram-console" and app.has_class("-kram-console")
        assert "broken.toml" in app.top_line.message and "core.text" in app.top_line.message
        assert app.set_scheme("user-gone", save=False) is False
    run(test)


def test_a_saved_scheme_whose_file_is_gone_or_wrong_starts_the_terminal_scheme(monkeypatch, tmp_path):
    _user_scheme(tmp_path, monkeypatch, "broken", "not toml [[")
    preferences.store.set(preferences.TUI_SCHEME, "user-gone")  # no file: as a scheme that is not known

    async def gone(app, pilot):
        assert app.scheme == "kram-terminal"
    run(gone)
    preferences.store.set(preferences.TUI_SCHEME, "user-broken")

    async def broken(app, pilot):
        assert app.scheme == "kram-terminal" and "broken.toml" in app.top_line.message
    run(broken)


def test_a_dialogs_widget_with_a_panels_id_is_not_drawn_as_the_panel():
    """The COPR dialog's Packages button and the progress dialog's Details line have the ids of two panels: a scheme's
    panel rules are for the panels only (they drew those blue and empty)."""
    from kram.tui.widgets import Button as KramButton

    class Probe(ModalScreen):
        def compose(self) -> ComposeResult:
            with Vertical(classes="window dialog"):
                yield KramButton("Packages", id="packages")
                yield KramButton("Details", id="details")

    async def test(app, pilot):
        for name in ("kram-turbo", "kram-ayu-dark"):
            app.set_scheme(name, save=False)
            await pilot.pause()
            probe = Probe()
            await app.push_screen(probe)
            await pilot.pause()
            for panel in ("packages", "details"):
                button = probe.query_one(f"#{panel}")
                assert button.styles.background != app.panel(panel).styles.background, (name, panel)
                assert not button.styles.border_top[0], (name, panel)
            probe.dismiss()
            await pilot.pause()
    run(test)


def test_a_theme_changed_elsewhere_is_followed_and_saved():
    async def test(app, pilot):
        app.theme = "kram-turbo"  # as Textual's command palette does
        await pilot.pause()
        await pilot.pause()
        assert app.ansi_color and preferences.value(preferences.TUI_SCHEME) == "kram-turbo"
    run(test)


def test_the_saved_scheme_is_used_at_start():
    preferences.set_value(preferences.TUI_SCHEME, "kram-ayu-light")

    async def test(app, pilot):
        assert app.theme == "kram-ayu-light" and not app.ansi_color
    run(test)


def test_roles_have_styles_once_mounted():
    async def test(app, pilot):
        assert all(isinstance(role(name), Style) for name in ROLES)
        assert role("key").bold and role("key").color is not None
        assert role("muted") != Style() and role("current").reverse
        with pytest.raises(KeyError):
            role("purple")
        text = hint(("g", "hide"), ("esc", "list"))
        assert text.plain == "g hide  esc list" and text.spans[0].style == role("key")
    run(test)


def test_no_color_drops_the_colours_of_the_roles(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    preferences.set_value(preferences.TUI_SCHEME, "kram-ayu-dark")

    async def test(app, pilot):
        assert app.theme == "kram-terminal"  # the default scheme, whatever was saved
        assert role("key").bold and role("key").color is None
    run(test)


# ---------------------------------------------------------------- glyphs (§4.4, §7.3.4, §9.6)

def test_utf8_is_read_from_the_locale_variables():
    assert glyphs.is_utf8({"LANG": "uk_UA.UTF-8"})
    assert glyphs.is_utf8({"LC_ALL": "en_US.utf8", "LANG": "C"})
    assert not glyphs.is_utf8({"LANG": "C"})
    assert not glyphs.is_utf8({})
    assert not glyphs.is_utf8({"LANG": "de_DE.ISO-8859-1"})
    assert not glyphs.is_utf8({"LANG": "C", "LC_CTYPE": "C.UTF-8"})  # Python's own coercion of the C locale
    assert glyphs.is_utf8({"LC_ALL": "C.UTF-8"})


def test_glyph_sets_for_utf8_and_not():
    assert glyphs.glyphs(True).panel_border == "solid" and glyphs.glyphs(True).modal_border == "double"
    assert (glyphs.glyphs(True).left, glyphs.glyphs(True).ellipsis) == ("←", "…")
    assert glyphs.glyphs(False).panel_border == "ascii" and glyphs.glyphs(False).modal_border == "ascii"
    assert (glyphs.glyphs(False).left, glyphs.glyphs(False).right, glyphs.glyphs(False).ellipsis) == ("<-", "->",
                                                                                                    "...")
    symbols = glyphs.status_glyphs(utf8=True, setting="auto")
    assert symbols.status[Status.UPGRADABLE] == "▲" and symbols.marks[Action.UPGRADE] == "↑"
    assert glyphs.status_glyphs(utf8=True, setting="letters").status[Status.UPGRADABLE] == "u"
    letters = glyphs.status_glyphs(utf8=False, setting="auto")
    assert letters.status[Status.INSTALLED] == "i" and letters.marks[Action.DOWNGRADE] == "v"
    for glyph_set in (symbols, letters):
        assert set(glyph_set.status) == set(Status) and set(glyph_set.marks) == set(Action)
    assert all(c.isascii() for c in [*letters.status.values(), *letters.marks.values()])


def test_ascii_borders_on_a_terminal_that_is_not_utf8(monkeypatch):
    monkeypatch.setenv("LANG", "C")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_CTYPE", raising=False)

    async def test(app, pilot):
        assert app.panel("sidebar").styles.border_top[0] == "ascii"
    run(test)


def test_box_borders_on_a_utf8_terminal(monkeypatch):
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")

    async def test(app, pilot):
        assert app.panel("sidebar").styles.border_top[0] == "solid"
        app.push_screen(ChoiceList("Views", [("a", "A")]))
        await pilot.pause()
        assert app.screen.query_one(".window").styles.border_top[0] == "double"
    run(test)


# ---------------------------------------------------------------- controls (§8)

class Controls(App):
    def __init__(self):
        super().__init__()
        self.events: list[tuple] = []

    def compose(self) -> ComposeResult:
        yield Button("Apply", id="apply", variant="primary")
        yield Button("Off", id="off", disabled=True)
        yield CheckBox("Download only", id="box")
        yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.events.append(("pressed", event.button.id))

    def on_check_box_changed(self, event: CheckBox.Changed) -> None:
        self.events.append(("changed", event.value))


def test_button_and_checkbox_keys_and_a_disabled_button_skipped_by_tab():
    async def test(app, pilot):
        apply = app.query_one("#apply", Button)
        apply.focus()
        await pilot.press("enter", "space")
        await pilot.press("tab")
        assert app.focused.id == "box"  # past the disabled one
        await pilot.press("space", "enter")
        box = app.query_one("#box", CheckBox)
        assert box.render().plain == "[ ] Download only" and not box.value
        await pilot.press("space")
        assert box.render().plain == "[x] Download only"
        await pilot.press("tab")
        assert app.focused.id == "cancel"
        off = app.query_one("#off", Button)
        off.action_press()
        await pilot.pause()
        assert app.events == [("pressed", "apply"), ("pressed", "apply"), ("changed", True), ("changed", False),
                              ("changed", True)]
        assert off.render().plain == "< Off >" and off.has_class("-off") and not off.can_focus
        app.query_one("#cancel", Button).set_enabled(False)  # a focused button that goes off gives up the focus
        await pilot.pause()
        assert app.focused is not None and app.focused.id != "cancel"
        off.set_enabled(True)
        assert off.can_focus and not off.has_class("-off")
    run(test, app=Controls())


def test_choice_list_returns_the_chosen_value():
    chosen = []

    async def test(app, pilot):
        app.push_screen(ChoiceList("Colours", [("a", "A"), ("b", "B"), ("c", "C")], "b"), chosen.append)
        await pilot.pause()
        options = app.screen.query_one(OptionList)
        assert options.highlighted == 1  # at the current value
        options.highlighted = 2
        options.action_select()  # Enter
        await pilot.pause()
        app.push_screen(ChoiceList("Colours", [("a", "A")]), chosen.append)
        await pilot.pause()
        app.screen.action_close()  # Esc
        await pilot.pause()
    run(test)
    assert chosen == ["c", None]


# ---------------------------------------------------------------- the question dialog (§10.21) and the Ui port

def test_the_default_button_and_the_escape_answer():
    """The focused button: the question's default, else its first accepting one, else its first. Esc: its first
    rejecting button, else None (§10.21)."""
    plain_question = Question("Remove", "Remove vim?")
    assert (default_button(plain_question), escape_answer(plain_question)) == ("yes", "no")
    assert default_button(Question("Remove", "Remove vim?", default="no")) == "no"
    custom = Question("Keys", "Import the key?", buttons=(QuestionButton("import", "Import", "destructive"), CANCEL))
    assert (default_button(custom), escape_answer(custom)) == ("import", "cancel")
    show = Question("Show", "Show them?", buttons=(OK, QuestionButton("show", "Show")))
    assert (default_button(show), escape_answer(show)) == ("ok", None)


def test_the_question_dialog_focuses_its_default_button_and_returns_the_one_pressed():
    answers = []

    async def test(app, pilot):
        app.ui.ask(Question("Remove", "Remove vim?", default="no"), answers.append)
        await pilot.pause()
        assert isinstance(app.screen, QuestionDialog) and app.ui.is_modal_open()
        assert app.check_action("toggle_panel", ("sidebar",)) is False
        assert app.screen.focused.render().plain == "< No >"
        app.screen.query(Button).first().action_press()  # Yes
        await pilot.pause()
        assert not app.ui.is_modal_open()
        app.ui.ask(Question("Show", "Show them?", buttons=(OK, QuestionButton("show", "Show"))), answers.append)
        await pilot.pause()
        app.screen.action_cancel()  # Esc
        await pilot.pause()
        assert not app.ui.is_modal_open()
    run(test)
    assert answers == ["yes", None]



def test_messages_and_status():
    async def test(app, pilot):
        app.ui.error("Failed", "It did not work.", informative="Try again.", details="a long log")
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, QuestionDialog) and [b.render().plain for b in dialog.query(Button)] == ["< OK >"]
        dialog.action_cancel()
        await pilot.pause()
        app.ui.status("Loading", 0)
        assert app.window.query_one("#top").render().plain.startswith(f"Kram TUI v{__version__}  Loading")
        app.ui.copy_text("vim-enhanced")
        assert app.clipboard == "vim-enhanced"
        assert app.window.query_one("#top").render().plain.startswith(f"Kram TUI v{__version__}  Copied")
    run(test)


@pytest.mark.feature(Feature.SYSTEM_WEB_LINKS, front="tui")
@pytest.mark.feature(Feature.SYSTEM_FILE_MANAGER, front="tui")
def test_links_without_a_desktop_are_copied(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    async def test(app, pilot):
        assert app.ui.open_web_link("file:///etc/passwd") is False and app.clipboard == ""
        assert app.ui.open_web_link("https://example.org/") is True and app.clipboard == "https://example.org/"
        app.ui.show_in_file_manager("/usr/bin/vim")
        assert app.clipboard == "/usr/bin/vim"
        assert "copied" in app.window.query_one("#top").render().plain
    run(test)


@pytest.mark.feature(Feature.SYSTEM_WEB_LINKS, front="tui")
@pytest.mark.feature(Feature.SYSTEM_FILE_MANAGER, front="tui")
def test_links_with_a_desktop_go_to_xdg_open(monkeypatch):
    """With a desktop a web link opens in the browser and a file shows in its folder, both by xdg-open; nothing is
    copied."""
    monkeypatch.setattr("kram.tui.ui_port.has_desktop", lambda environ=None: True)
    spawned = []
    monkeypatch.setattr("kram.tui.ui_port.spawn_detached", lambda argv: spawned.append(argv) or True)

    async def test(app, pilot):
        assert app.ui.open_web_link("https://example.org/") is True
        app.ui.show_in_file_manager("/usr/bin/vim")
        assert spawned == [["xdg-open", "https://example.org/"], ["xdg-open", "/usr/bin"]]
        assert app.clipboard == ""
    run(test)


def test_path_completion(tmp_path):
    (tmp_path / "marks.txt").write_text("")
    (tmp_path / "markings").mkdir()
    (tmp_path / "other.rpm").write_text("")
    (tmp_path / ".hidden").write_text("")
    base = f"{tmp_path}/"
    assert complete(base + "mark") == (base + "mark", ["markings/", "marks.txt"])
    assert complete(base + "markin") == (base + "markings/", [])
    assert complete(base + "o") == (base + "other.rpm", [])
    assert complete(base, ["*.rpm"]) == (base, ["markings/", "other.rpm"])
    assert complete(base + ".") == (base + ".hidden", [])
    assert complete(base + "nothing") == (base + "nothing", [])
    assert complete("~") == ("~/", [])


def test_choosing_files(tmp_path):
    existing = tmp_path / "kram-markings.txt"
    existing.write_text("")
    chosen = []

    async def test(app, pilot):
        app.ui.choose_open_file("Read Markings", str(tmp_path), "Text files (*.txt)", chosen.append)
        await pilot.pause()
        field = app.screen.query_one(Input)
        assert isinstance(app.screen, PathDialog) and field.value == f"{tmp_path}/"
        app.screen.action_complete()  # Tab: the only matching file
        assert field.value == str(existing)
        app.screen.accept()  # Enter
        await pilot.pause()
        app.ui.choose_save_file("Save Markings", str(existing), "", chosen.append)
        await pilot.pause()
        app.screen.accept()  # it exists: asked first, Cancel focused
        await pilot.pause()
        assert isinstance(app.screen, QuestionDialog) and app.screen.focused.render().plain == "< Cancel >"
        app.screen.dismiss("replace")
        await pilot.pause()
        app.ui.choose_save_file("Save Markings", str(tmp_path / "missing" / "x.txt"), "", chosen.append)
        await pilot.pause()
        app.screen.accept()  # no such folder: it stays open
        await pilot.pause()
        assert isinstance(app.screen, PathDialog)
        assert "No such folder" in str(app.screen.query_one("#path-status").render())
        app.screen.dismiss(None)  # Esc
        await pilot.pause()
    run(test)
    assert chosen == [str(existing), str(existing), None]


# ---------------------------------------------------------------- the main loop's port

def test_post_from_another_thread_runs_on_the_apps_thread():
    seen = []

    async def test(app, pilot):
        me = threading.get_ident()
        worker = threading.Thread(target=lambda: loop.post(lambda: seen.append(threading.get_ident())))
        worker.start()
        worker.join()
        loop.post(lambda: seen.append("same thread"))
        for _ in range(20):
            if len(seen) == 2:
                break
            await pilot.pause(0.01)
        assert seen == [me, "same thread"]
    run(test)


def test_a_posted_call_that_comes_due_while_the_app_closes_is_dropped():
    """A worker's result (the catalog loaded) delivered after the screens were taken down raised ScreenStackError."""
    seen = []
    app = SimpleNamespace(screen_stack=[], is_running=True)
    loop._while_open(app, lambda: seen.append("closed"))()
    app.screen_stack.append("screen")
    loop._while_open(app, lambda: seen.append("open"))()
    app.is_running = False  # shutting down: the screens are still there, their widgets going
    loop._while_open(app, lambda: seen.append("shutting down"))()
    assert seen == ["open"]


def test_scheduler_timers():
    fired = []

    async def test(app, pilot):
        scheduler = loop.TuiScheduler()
        timer = scheduler.timer(20, lambda: fired.append("timer"))
        assert not timer.active
        timer.start()
        assert timer.active
        await pilot.pause(0.1)
        assert fired == ["timer"] and not timer.active
        timer.start()
        timer.stop()
        assert not timer.active
        await pilot.pause(0.1)
        assert fired == ["timer"]
        scheduler.later(lambda: fired.append("later"))
        await pilot.pause()
        assert fired == ["timer", "later"]
    run(test)


# ---------------------------------------------------------------- settings (§13)

def test_tui_settings_are_the_terminals_own_and_saved():
    tui = {p.key for p in preferences.prefs_for("tui")}
    own = {preferences.TUI_SCHEME, preferences.TUI_CENTRE_SCROLLING, preferences.TUI_STATUS_GLYPHS,
           preferences.TUI_CONFIRM_QUIT, preferences.TUI_SIDEBAR_WIDTH, preferences.TUI_DETAILS_HEIGHT,
           preferences.TUI_PINNED, preferences.TUI_COLUMNS}
    # and the shared ones that mean something in a terminal (§13.1)
    assert tui == own | {preferences.STATUS_CLICK, preferences.WATCH_RELEASES, preferences.PROGRESS_AUTO_CLOSE,
                         preferences.FILES_VIEW, preferences.STALE_DAYS}
    for gui in ("qt", "gtk"):
        assert not {p.key for p in preferences.PREFS if gui in p.toolkits} & own
    assert preferences.value(preferences.TUI_CENTRE_SCROLLING) is True
    preferences.set_value(preferences.TUI_CENTRE_SCROLLING, False)
    preferences.set_value(preferences.TUI_SIDEBAR_WIDTH, 500)
    preferences.store.sync()
    assert preferences.value(preferences.TUI_CENTRE_SCROLLING) is False
    assert preferences.value(preferences.TUI_SIDEBAR_WIDTH) == 60  # its largest
    assert "[tui]\ncentre_scrolling=false" in preferences.store.path.read_text()


def test_saved_panel_sizes_are_used():
    preferences.set_value(preferences.TUI_SIDEBAR_WIDTH, 34)
    preferences.set_value(preferences.TUI_PINNED, "sidebar")

    async def test(app, pilot):
        assert app.panel("sidebar").styles.width.value == 34 and app.shown_panels() == ["sidebar"]
    run(test)


# ---------------------------------------------------------------- the command line (§15.2)

def test_command_line(capsys):
    assert parse_args(["--upgradable"]).upgradable and parse_args(["x.rpm"]).file == "x.rpm"
    with pytest.raises(SystemExit) as stop:
        parse_args(["--version"])
    assert stop.value.code == 0 and "kram-tui" in capsys.readouterr().out
    app = KramApp(upgradable=True, file=None)
    assert app.upgradable and app.file is None


@pytest.mark.feature(Feature.INSTANCE_TRAY, front="tui")
def test_kram_tui_upgradable_opens_on_the_upgradable_filter(monkeypatch):
    """`kram-tui --upgradable`, what the tray's notification would open: Status → Upgradable once loaded."""
    from test_tui_window import loaded, snapshot, use_catalog
    use_catalog(monkeypatch, snapshot(6))

    async def test(app, pilot):
        await loaded(app, pilot)
        sidebar = app.main.browser.sidebar
        assert sidebar.current_view == "status" and sidebar.current_entry_id == "status:upgradable"
    args = parse_args(["--upgradable"])
    run(test, app=KramApp(upgradable=args.upgradable, file=args.file))  # as main() starts it


def test_a_modal_window_is_transparent_in_16_colours():
    async def test(app, pilot):
        class Probe(ModalScreen):
            def compose(self) -> ComposeResult:
                yield Vertical()
        app.push_screen(Probe())
        await pilot.pause()
        assert app.screen.styles.background.a == 0
        app.set_scheme("kram-ayu-dark")
        await pilot.pause()
        await pilot.pause()
        assert app.screen.styles.background.a > 0
    run(test)


def test_lines_drawn_in_python_are_in_the_schemes_colours():
    """Textual lays no colours under `render_line`'s segments: without `palette.filled` the panels showed the
    terminal's own background (black) and text colour in every scheme; only a modal screen put the scheme's back."""
    async def test(app, pilot):
        for scheme in ("kram-ayu-light", "kram-turbo"):
            app.set_scheme(scheme)
            await pilot.pause()
            await pilot.pause()
            for name in ("EntryList", "PackageTable", "DetailsBody"):
                widget = app.window.query_one(name)
                assert widget.rich_style.bgcolor is not None
                for y in range(widget.size.height):  # the cursor's line has a background of its own
                    assert all(s.style and s.style.bgcolor and s.style.color
                               for s in widget.render_line(y) if s.text), (scheme, name, y)
        app.set_scheme("kram-terminal")  # the terminal's own background: left unset
        await pilot.pause()
        await pilot.pause()
        assert all(s.style is None or s.style.bgcolor is None
                   for s in app.window.query_one("EntryList").render_line(5))
    run(test)


def test_a_coloured_glyph_under_the_16_colour_cursor_keeps_its_colour():
    """The 16-colour cursor is reverse video: a glyph's colour goes to the background, which reverse shows as the
    text's colour, on the cursor's background (the green "installed" box came out as a green block)."""
    from rich.color import Color

    from kram.tui.palette import over
    cursor = Style(color="bright_white", bgcolor="blue", reverse=True, bold=True)
    green = Style(color="green")
    assert over(cursor, green) == Style(color="bright_white", bgcolor="green", reverse=True, bold=True)
    assert over(Style(reverse=True), green) == Style(color=Color.default(), bgcolor="green", reverse=True)
    assert over(cursor, Style(dim=True)) == cursor + Style(dim=True)  # no colour of its own: nothing to move
    assert over(Style(bgcolor="blue"), green) == Style(bgcolor="blue") + green  # high colour: no reverse
    # high colour: a glyph keeps its colour under the cursor, however little it shows there
    cursor = Style(color="#ffffff", bgcolor="#88c0d0")
    assert over(cursor, Style(color="#a3be8c")).color == Style.parse("#a3be8c").color


def test_muted_text_contrasts_with_light_and_dark_schemes():
    """$text-muted is "auto 60%": against the hidden palette's transparent background it came out white, unreadable
    on light schemes."""
    from kram.tui.palette import HIGH_COLOUR_THEMES, _contrast

    async def test(app, pilot):
        for scheme in (theme.name for theme in HIGH_COLOUR_THEMES):
            app.set_scheme(scheme, save=False)
            await pilot.pause()
            await pilot.pause()
            back = app.screen.styles.background.rich_color
            assert _contrast(role("muted").color, back) >= 3, scheme
            cursor = role("cursor")
            assert _contrast(cursor.color, cursor.bgcolor) >= 3, scheme
    run(test)
