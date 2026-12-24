"""The terminal front end's window over a made-up catalog (docs/TUI_SPEC.md §5.4, §7.1, §7.3): the package list,
its columns, scrolling, selection, sorting and empty list, and the top line.

Run with Textual's headless driver (`App.run_test`, `Pilot`): no terminal needed. Skipped without Textual.
"""
import asyncio
import threading
from types import SimpleNamespace

import pytest

pytest.importorskip("textual")

from textual.content import Content  # noqa: E402
from textual.widgets import OptionList  # noqa: E402
from tui_kit import InlineWorker, ManualClock  # noqa: E402

from kram import __version__  # noqa: E402
from kram.app import preferences, release_watch  # noqa: E402
from kram.app.browser import Browser, Wait  # noqa: E402
from kram.app.columns import COL_ADVISORY, COL_DOWNLOAD, COL_NAME, COL_REASON, COL_SIZE, COL_SUMMARY  # noqa: E402
from kram.app.parity import Feature  # noqa: E402
from kram.core.marks import Action  # noqa: E402
from kram.core.model import (  # noqa: E402
    Advisory,
    CatalogSnapshot,
    Origin,
    PkgRow,
    RepoInfo,
    Status,
    VersionLock,
)
from kram.core.search import Mode  # noqa: E402
from kram.tui import loop  # noqa: E402
from kram.tui import window as window_module  # noqa: E402
from kram.tui.app import KramApp  # noqa: E402
from kram.tui.dialogs.wait import WaitDialog  # noqa: E402
from kram.tui.package_list import Columns, name_lengths, name_width  # noqa: E402
from kram.tui.palette import role  # noqa: E402
from kram.tui.widgets import ChoiceList  # noqa: E402

WIDE, NARROW = (120, 40), (80, 24)
DAY = 86400


def rows(n: int = 300) -> list[PkgRow]:
    return [PkgRow(f"pkg{i:04d}", "x86_64", f"Summary {i}", "1.0-1" if i % 3 == 0 else "", "1.0-1", "fedora",
                   1000 * i, Origin.FEDORA, Status.INSTALLED if i % 3 == 0 else Status.NOT_INSTALLED)
            for i in range(n)]


def snapshot(n: int = 300, **kw) -> CatalogSnapshot:
    found = rows(n)
    return CatalogSnapshot(found, sum(1 for r in found if r.installed_evr), 0, 0.1,
                           descriptions=[f"Description {i}" for i in range(n)], **kw)


def use_catalog(monkeypatch, snap: CatalogSnapshot | None = None, load=None, blocked=None, threaded: bool = False,
                clock: bool = False, **more) -> SimpleNamespace:
    """The window's Browser over a made-up catalog, as tests/test_gtk.py does it; `more`: what else the catalog
    answers (`resolve` for the Apply dialog, …). Its libdnf5 jobs run on the app's thread (tests/tui_kit.py,
    InlineWorker), unless `threaded`: a job that waits for the test (a held lock, a slow load) needs the real
    worker. `clock`: the Browser's timers (the search's debounce and history) go off when the test says so
    (tests/tui_kit.py, ManualClock). The returned namespace has the inline worker and the clock once the window has
    made them."""
    snap = snap or snapshot()
    # a Reload does not ask Bodhi whether a new release is out (tests/test_tui_dialogs.py puts the check back)
    monkeypatch.setattr(release_watch.ReleaseWatcher, "check", lambda self: None)
    more.setdefault("details", lambda key: (_ for _ in ()).throw(LookupError(key)))
    catalog = SimpleNamespace(load=load or (lambda *a, **k: snap), blocked_upgrades=lambda: blocked or {}, **more)
    made = SimpleNamespace(worker=None, clock=None)
    if clock:  # the window's scheduler, which the Browser and the dialogs get; one for each window started
        def new_clock():
            made.clock = ManualClock(loop.post)
            return made.clock
        monkeypatch.setattr(loop, "TuiScheduler", new_clock)

    def browser(view, ui, scheduler, details, post, **kw):
        if not threaded:
            made.worker = kw["dnf"] = InlineWorker(post)
        return Browser(view, ui, scheduler, details, post, catalog=catalog, **kw)
    monkeypatch.setattr(window_module, "Browser", browser)
    return made


async def loaded(app, pilot) -> None:
    for _ in range(100):
        if app.main.browser.snapshot is not None and app.main.browser.filter is not None:
            break
        await pilot.pause(0.01)
    await pilot.pause()


def run(test, size=WIDE, load=True):
    app = KramApp()

    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            if load:
                await loaded(app, pilot)
            await test(app, pilot)
    asyncio.run(go())
    return app


def lines(app, n: int | None = None) -> list[str]:
    table = app.main.list
    return [table.render_line(y).text for y in range(n or table.scrollable_content_region.height)]


def top(app) -> str:
    return app.top_line.render().plain


# ---------------------------------------------------------------- the catalog (§7.1)

@pytest.mark.feature(Feature.START_EXIT_STATUS, front="tui")
@pytest.mark.parametrize("retried", [False, True])
def test_the_exit_status_tells_of_a_failed_catalog_load(monkeypatch, retried):
    works = []

    def load(*_a, **_k):
        if not works:
            raise RuntimeError("no metadata")
        return snapshot()
    use_catalog(monkeypatch, load=load)

    async def test(app, pilot):
        await pilot.pause()
        app.screen.action_cancel()  # the error's message
        await pilot.pause()
        if retried:
            works.append(1)
            app.main.browser.reload()
            await loaded(app, pilot)
        app.request_quit()
        await pilot.pause()
    assert run(test, load=False).return_code == (0 if retried else 1)


def test_the_catalog_shows_with_the_first_row_selected(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b = app.main.browser
        assert len(b.packages) == 300 and app.main.current_key() == ("pkg0000", "x86_64")
        assert [r.name for r in app.main.selected_rows()] == ["pkg0000"]
        assert top(app).startswith(f"Kram TUI v{__version__}  All  300")
        header, first = lines(app, 2)
        assert header.split() == ["S", "Package", app.glyphs.up, "Installed", "Latest", "Repository", "Size",
                                  "Summary"]
        assert "pkg0000" in first and "Summary 0" in first
        assert b.front_package == "kram-tui"
    run(test)


def test_loading_the_catalog_says_so_in_the_list(monkeypatch):
    go_on = threading.Event()
    snap = snapshot()

    def load(*_a, **_k):
        go_on.wait(5)
        return snap
    use_catalog(monkeypatch, load=load, threaded=True)  # the load waits for the test

    async def test(app, pilot):
        try:
            text = [line.strip() for line in lines(app)]
            assert "Loading the package catalog…" in text
            row = text.index("Loading the package catalog…")
            assert 0 < row and abs(row - len(text) // 2) <= 2  # centred
        finally:
            go_on.set()
        await loaded(app, pilot)
        assert len(app.main.browser.packages) == 300
    run(test, load=False)


def test_a_held_lock_is_waited_for_and_esc_quits(monkeypatch):
    go_on = threading.Event()

    def load(_queries, on_wait, _cancel):
        on_wait()
        go_on.wait(5)
        return snapshot()
    use_catalog(monkeypatch, load=load, threaded=True)  # the load waits for the test

    async def test(app, pilot):
        try:
            for _ in range(50):
                if app.main.waiting_for_lock:
                    break
                await pilot.pause(0.01)
            await pilot.pause()
            text = "\n".join(lines(app))
            assert "Another package manager is running: waiting" in text and "esc quit" in text
            await pilot.press("escape")
            await pilot.pause()
        finally:
            go_on.set()
    app = run(test, load=False)
    assert app.return_code == 0


# ---------------------------------------------------------------- selection (§7.3.6)

@pytest.mark.feature(Feature.LIST_MULTI_SELECT, front="tui")
def test_select_key_and_a_selection_of_several_rows(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        assert main.select_key(("pkg0010", "x86_64")) and main.current_key() == ("pkg0010", "x86_64")
        assert not main.select_key(("nothing", "x86_64"))
        await pilot.press("shift+down", "shift+down")
        assert [r.name for r in main.selected_rows()] == ["pkg0010", "pkg0011", "pkg0012"]
        table = main.list
        y = 10 - table.scroll_offset.y + 1
        margins = [table.render_line(y + i).text[0] for i in range(-1, 4)]
        assert margins == [" ", "▌", "▌", "▌", " "] or margins == [" ", "|", "|", "|", " "]
        await pilot.press("y")  # copies every selected row
        assert app.clipboard == "pkg0010 pkg0011 pkg0012"
        await pilot.press("Y")
        assert app.clipboard == "pkg0010-1.0-1.x86_64 pkg0011-1.0-1.x86_64 pkg0012-1.0-1.x86_64"
        await pilot.press("shift+up", "shift+up", "shift+up")  # past the start: the other way
        assert [r.name for r in main.selected_rows()] == ["pkg0009", "pkg0010"]
        await pilot.press("escape")
        assert [r.name for r in main.selected_rows()] == ["pkg0009"] and app.focused is table
        await pilot.press("shift+pagedown")
        assert len(main.selected_rows()) == table.rows_shown
        await pilot.press("down")  # a plain move drops the selection
        assert len(main.selected_rows()) == 1
    run(test)


def test_enter_focuses_the_details_and_alt_left_goes_back(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b = app.main.browser
        b.navigate(("pkg0042", "x86_64"))
        assert app.main.current_key() == ("pkg0042", "x86_64")
        await pilot.press("alt+left")
        assert app.main.current_key() == ("pkg0000", "x86_64")
        await pilot.press("d", "d")  # the details unpinned
        await pilot.press("enter")
        assert app.has_focus_in("details") and "details" in app.shown_panels()
    run(test)


# ---------------------------------------------------------------- columns and scrolling (§7.3.2, §7.3.3)

def test_the_summary_takes_the_room_left(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        table = app.main.list
        summary = dict(table.columns)[COL_SUMMARY]
        assert table.total_width == table.scrollable_content_region.width  # no sideways scrolling for it
        assert table.virtual_size.width <= table.scrollable_content_region.width and not table.frozen
        await pilot.resize_terminal(180, 40)
        await pilot.pause()
        assert dict(table.columns)[COL_SUMMARY] == summary + 30
    run(test, (150, 40))


def test_columns_that_do_not_fit_scroll_sideways_with_status_and_name_in_place(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        table = app.main.list
        table.set_columns(Columns(hidden=set()))  # every column: they do not fit 80 columns
        await pilot.pause()
        assert table.total_width > table.scrollable_content_region.width and table.frozen == 1 + 3 + 13
        before = lines(app, 3)
        await pilot.press("right")
        await pilot.pause()
        after = lines(app, 3)
        assert table.scroll_offset.x == 8
        frozen = table.frozen
        for old, new in zip(before, after, strict=True):
            # the last cell left out: the cursor's row has the menu's mark there (§7.3.11), which does not scroll
            assert new[:frozen] == old[:frozen] and new[frozen:-9] == old[frozen + 8:-1]
        await pilot.press("end")
        await pilot.press("left", "left")
        assert table.scroll_offset.x == 0
        assert table.show_horizontal_scrollbar
        table.set_columns(Columns())
        await pilot.resize_terminal(150, 40)  # the default columns fit
        await pilot.pause()
        assert not table.show_horizontal_scrollbar and not table.frozen
    run(test, NARROW)


def long_names() -> CatalogSnapshot:
    snap = snapshot()
    for r in snap.rows:
        r.name = f"{r.name}-with-a-name-far-longer-than-the-list-has-room-for"  # 63 characters
    return snap


def test_long_names_give_way_to_the_other_columns_in_a_wide_list(monkeypatch):
    use_catalog(monkeypatch, long_names())

    async def test(app, pilot):
        table = app.main.list
        widths = dict(table.columns)
        assert widths[COL_NAME] < 48 and widths[COL_SUMMARY] >= 20
        assert table.total_width == table.scrollable_content_region.width and not table.show_horizontal_scrollbar
        assert "Summary 0" in lines(app, 2)[1]
        app.action_toggle_panel("sidebar")  # g, g: focused, then hidden and unpinned
        await pilot.pause()
        app.action_toggle_panel("sidebar")
        await pilot.pause()  # the list is wider, the name gets the room
        assert dict(table.columns)[COL_NAME] == min(48, widths[COL_NAME] + 28 + 2)
        assert not table.show_horizontal_scrollbar
        app.action_toggle_panel("sidebar")
        await pilot.pause()
        assert dict(table.columns)[COL_NAME] == widths[COL_NAME]
        app.main.browser.sidebar.select("status", "status:installed")  # a filter change lays them out again
        await pilot.pause()
        assert dict(table.columns)[COL_NAME] == widths[COL_NAME] and not table.show_horizontal_scrollbar
    run(test, (140, 36))


def test_long_names_leave_status_and_name_in_place_in_a_narrow_list(monkeypatch):
    use_catalog(monkeypatch, long_names())

    async def test(app, pilot):
        table = app.main.list
        width = table.scrollable_content_region.width
        assert table.total_width > width and table.frozen and 2 * table.frozen <= width
        assert dict(table.columns)[COL_NAME] > 12  # what room half the list leaves it
        before = lines(app, 2)
        await pilot.press("right")
        await pilot.pause()
        frozen = table.frozen
        after = lines(app, 2)
        assert [line[:frozen] for line in after] == [line[:frozen] for line in before]
        assert "Installed" not in before[0][:frozen] and after[0][frozen:] != before[0][frozen:]
    run(test, (64, 22))


def test_the_name_column_fits_most_names():
    found = rows(100)
    for i in range(3):
        found[i].name = "x" * 80  # a few very long names push nothing away
    assert name_width(name_lengths(found, "x86_64"), list(range(100))) == 12
    found[5].arch = "i686"  # cell_text adds the arch: pkg0005.i686
    for r in found[10:]:
        r.name = "n" * 20
    assert name_lengths(found, "x86_64")[5] == 12
    assert name_width(name_lengths(found, "x86_64"), list(range(100))) == 20
    assert name_width(name_lengths(found, "x86_64"), list(range(5))) == 48  # never wider
    assert name_width([], []) == 12
    assert Columns().shown()[:2] == [0, COL_NAME]
    hidden = Columns().hidden
    assert hidden == {COL_REASON, COL_ADVISORY, COL_DOWNLOAD}


# ---------------------------------------------------------------- centre scrolling (§7.3.6, T11)

def test_centre_scrolling_on_and_off(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        table = app.main.list
        for _ in range(30):  # step by step, as ↓ does
            table.action_move(1)
        half = table.rows_shown // 2
        assert table.cursor == 30 and table.scroll_offset.y == 30 - half
        await pilot.press("home")  # the keys to the ends
        assert table.scroll_offset.y == 0
        await pilot.press("end")
        assert table.cursor == 299 and table.scroll_offset.y == 300 - table.rows_shown
        preferences.set_value(preferences.TUI_CENTRE_SCROLLING, False)
        table.action_jump(0)
        for _ in range(30):
            table.action_move(1)
        assert table.scroll_offset.y == 30 - table.rows_shown + 1  # the cursor at the bottom
        table.action_move(-1)
        assert table.scroll_offset.y == 30 - table.rows_shown + 1  # the list stays
    run(test)


def test_the_cursor_stays_above_the_details_slide_over(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        table = app.main.list
        await pilot.press("end")
        await pilot.press("d")
        await pilot.pause()
        await pilot.pause()
        inset = table.bottom_inset
        assert inset == app.slide_height() - 1 > 0
        line = table.cursor - table.scroll_offset.y + 1  # the header is line 0
        details_top = app.panel("details").region.y
        assert table.region.y + line < details_top
        await pilot.press("escape")  # the slide-over closes: the list has its lines back
        assert table.bottom_inset == 0
        preferences.set_value(preferences.TUI_CENTRE_SCROLLING, False)
        await pilot.press("d")
        await pilot.pause()
        await pilot.pause()
        line = table.cursor - table.scroll_offset.y + 1
        assert table.region.y + line < app.panel("details").region.y
    run(test, NARROW)


# ---------------------------------------------------------------- sorting (§7.3.7)

@pytest.mark.feature(Feature.LIST_SORT, front="tui")
def test_s_sorts_by_a_column_and_S_reverses(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b, table, g = app.main.browser, app.main.list, app.glyphs
        assert lines(app, 1)[0].split()[:3] == ["S", "Package", g.up]
        await pilot.press("s")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceList) and app.screen.current == COL_NAME
        choices = app.screen.query_one(OptionList)
        choices.highlighted = app.screen.values.index(COL_SIZE)
        choices.action_select()
        await pilot.pause()
        assert b.user_sort == (COL_SIZE, False)
        assert f"Size {g.up}" in lines(app, 1)[0]
        await pilot.press("S")
        assert b.user_sort == (COL_SIZE, True) and f"Size {g.down}" in lines(app, 1)[0]
        assert app.main.current_key() == ("pkg0000", "x86_64")  # the cursor stays on its row
        await pilot.press("home")
        assert app.main.current_key() == ("pkg0299", "x86_64")
        # a search keeps its ranked order until a sort is chosen
        b.search.set_query("pkg01", Mode.NAME)
        b.apply_filter()
        await pilot.pause()
        assert table.sort_shown is None and g.down not in lines(app, 1)[0]
        assert app.main.current_key() == ("pkg0102", "x86_64")  # the best match: installed ones first
        await pilot.press("S")  # the last column sort, the other way round
        assert table.sort_shown == (COL_SIZE, False) and b.user_sort == (COL_SIZE, False)
        await pilot.press("s")
        await pilot.pause()
        app.screen.action_close()
        await pilot.pause()
        assert table.sort_shown == (COL_SIZE, False)
    run(test)


# ---------------------------------------------------------------- the position (§7.3.10)

@pytest.mark.feature(Feature.LIST_POSITION, front="tui")
def test_the_bottom_border_says_where_the_cursor_is(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b, panel = app.main.browser, app.query_one("#packages")

        def hints() -> str:
            value = panel.border_subtitle  # markup in newer Textual, a Text in older ones
            return value.plain if hasattr(value, "plain") else Content.from_markup(value).plain
        assert hints().endswith("  1/300")
        await pilot.press("down", "down")
        assert hints().endswith("  3/300")
        await pilot.press("end")
        assert hints().endswith("  300/300")
        b.search.set_query("pkg01", Mode.NAME)  # a new list: the cursor back at its top
        b.apply_filter()
        await pilot.pause()
        assert hints().endswith(f"  1/{len(b.packages)}") and len(b.packages) < 300
        assert "esc clear search" in hints()
    run(test)


# ---------------------------------------------------------------- the empty list (§7.3.8)

@pytest.mark.feature(Feature.LIST_EMPTY_EXPLANATION, front="tui")
def test_the_empty_list_explains_and_its_links_are_keys(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b = app.main.browser
        b.sidebar.select("status", "status:installed")
        b.search.set_query("pkg0001", Mode.NAME)  # not installed
        b.apply_filter()
        await pilot.pause()
        assert len(b.packages) == 0
        text = [line.strip() for line in lines(app)]
        assert "Nothing found for “pkg0001” in “Installed”." in text
        assert "1 Show 1 result in “All”" in text
        assert app.main.list.check_action("link", (0,)) and not app.main.list.check_action("link", (1,))
        assert top(app).startswith(f"Kram TUI v{__version__}  “pkg0001” in Installed  0")
        await pilot.press("2")  # no second link: nothing happens
        assert b.filter.id == "status:installed"
        await pilot.press("1")
        await pilot.pause()
        assert b.filter.id == "status:all" and app.main.current_key() == ("pkg0001", "x86_64")
        assert not app.main.list.check_action("link", (0,))  # the list is not empty any more
    run(test)


# ---------------------------------------------------------------- glyphs and tints (§7.3.4, §7.3.5)

def special_snapshot() -> CatalogSnapshot:
    snap = snapshot(6)
    r = snap.rows
    r[1].status, r[1].installed_evr, r[1].candidate_evr = Status.UPGRADABLE, "1.0-1", "2.0-1"
    r[1].advisories = (Advisory("FEDORA-1", "security", "important", "Fix", 0),)
    r[2].locks = (VersionLock("evr = 1.0-1"),)
    r[2].held_evr = "3.0-1"
    r[4].status, r[4].installed_evr, r[4].candidate_evr = Status.UPGRADABLE, "1.0-1", "2.0-1"
    return snap


def status_cells(app) -> list[str]:
    table = app.main.list
    return [table.render_line(y).text[1:3] for y in range(1, 7)]


@pytest.mark.feature(Feature.LIST_LOCK_PADLOCK, front="tui")
def test_status_glyphs_on_utf8_and_letters(monkeypatch):
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    use_catalog(monkeypatch, special_snapshot(), blocked={("pkg0004", "x86_64"): "nothing provides libfoo"})

    async def test(app, pilot):
        await pilot.pause()
        # installed, upgradable with a security advisory, locked (its held-back upgrade dim and italic), blocked
        assert status_cells(app) == ["■ ", "▲s", "□L", "■ ", "▲!", "□ "]
        table = app.main.list
        latest = [s for s in table.render_line(3) if s.text.startswith("3.0-1")][0]
        assert latest.style.italic and latest.style.dim
        preferences.set_value(preferences.TUI_STATUS_GLYPHS, "letters")
        assert status_cells(app) == ["i ", "us", "pL", "i ", "u!", "p "]
        b = app.main.browser
        b.packages.marks.set(b.packages.row(5), Action.INSTALL)
        b.packages.marks.set(b.packages.row(0), Action.REMOVE)
        b.marker.changed.emit([b.packages.row(5).key, b.packages.row(0).key])
        assert status_cells(app)[5] == "+ " and status_cells(app)[0] == "- "
        assert " 2 changes marked  a apply " in top(app)  # the chip (§5.4)
    run(test)


# ---------------------------------------------------------------- the marks' chip (§5.4)

@pytest.mark.feature(Feature.WINDOW_APPLY_CHIP, front="tui")
def test_the_marks_are_a_chip_on_the_top_line_and_a_click_on_it_applies(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b, line = app.main.browser, app.top_line
        assert "marked" not in top(app)
        applied = []
        monkeypatch.setattr(app.main, "run_action", lambda action_id: applied.append(action_id))
        b.packages.marks.set(b.packages.row(1), Action.INSTALL)
        b.marker.changed.emit([b.packages.row(1).key])
        await pilot.pause()
        text = line.render()
        start = text.plain.index(" 1 change marked  a apply ")
        chip = next(s for s in text.spans if s.start == start)
        assert chip.style.reverse and chip.style.bold and chip.end == start + len(" 1 change marked  a apply ")
        await pilot.click(line, offset=(1 + start - 1, 0))  # the space before it: nothing
        assert applied == []
        await pilot.click(line, offset=(1 + start + 3, 0))  # on it (1: the line's padding)
        assert applied == ["apply"]
    run(test)


def test_letters_on_a_terminal_that_is_not_utf8(monkeypatch):
    monkeypatch.setenv("LANG", "C")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_CTYPE", raising=False)
    use_catalog(monkeypatch, special_snapshot())

    async def test(app, pilot):
        assert status_cells(app)[:3] == ["i ", "us", "pL"]
        app.main.sort(COL_NAME, True)
        assert f"Package {app.glyphs.down}" in lines(app, 1)[0] and app.glyphs.down == "v"
    run(test)


def test_marked_rows_are_tinted_in_high_colour_and_coloured_in_16(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b, table = app.main.browser, app.main.list
        b.packages.marks.set(b.packages.row(2), Action.INSTALL)
        b.packages.marks.set(b.packages.row(3), Action.REMOVE)
        b.marker.changed.emit(None)
        app.set_scheme("kram-ayu-dark")
        await pilot.pause()
        await pilot.pause()
        row = table.render_line(3)  # position 2
        assert all(s.style.bgcolor == role("tint-marked").bgcolor for s in row if s.text.strip())
        assert role("tint-marked").bgcolor is not None and role("tint-marked") != role("tint-danger")
        assert all(s.style.bgcolor == role("tint-danger").bgcolor for s in table.render_line(4) if s.text.strip())
        app.set_scheme("kram-terminal")
        await pilot.pause()
        await pilot.pause()
        name = [s for s in table.render_line(3) if s.text.startswith("pkg0002")][0]
        # the terminal's colour numbers: the drawn colour and the role's may differ in Rich's bookkeeping only
        assert name.style.color.number == role("marked").color.number
        assert name.style.bgcolor is None or name.style.bgcolor.is_default  # no tint: the colour of the name
        removal = [s for s in table.render_line(4) if s.text.startswith("pkg0003")][0]
        assert removal.style.color.number == role("danger").color.number
    run(test)


def test_the_cursor_is_reversed_with_the_focus_and_marked_without(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        table = app.main.list
        cursor = [s.style for s in table.render_line(1) if s.text.strip()]
        assert all(s.reverse for s in cursor)  # 16 colours: reverse video
        app.main.sidebar.entries.focus()  # another panel has the focus
        await pilot.pause()
        blurred = [s.style for s in table.render_line(1) if s.text.strip()]
        assert all(s.reverse and not s.underline for s in blurred)
        assert blurred[0].color != cursor[0].color  # a quieter colour than the focused cursor
    run(test)


# ---------------------------------------------------------------- filters and the top line (§5.4)

def test_a_filter_change_updates_the_list_and_the_top_line(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        b = app.main.browser
        b.sidebar.select("status", "status:installed")
        await pilot.pause()
        assert len(b.packages) == 100 and app.main.current_key() == ("pkg0000", "x86_64")
        assert top(app).startswith(f"Kram TUI v{__version__}  Installed  100")
        assert "pkg0003" in lines(app, 3)[2]
        b.sidebar.select("status", "status:all")
        await pilot.pause()
        assert len(b.packages) == 300
    run(test)


@pytest.mark.feature(Feature.WINDOW_STATUS_BAR, front="tui")
def test_the_top_line_drops_what_does_not_fit_from_the_right(monkeypatch):
    repos = [RepoInfo("fedora", "Fedora", True, Origin.FEDORA, 9 * DAY + 60),
             RepoInfo("broken", "Broken", True, Origin.THIRD_PARTY, None)]
    use_catalog(monkeypatch, snapshot(repos=repos))
    monkeypatch.setattr(window_module, "is_root", lambda: False)  # the test container runs as root: no badge

    title = f"Kram TUI v{__version__}"
    extra = len(title) - len("Kram")  # the widths below were picked for a bare "Kram"

    async def test(app, pilot):
        line = top(app)
        assert line.startswith(f"{title}  All  300")
        assert line.endswith("! The package information is 9 days old  ! 1 repository has no metadata  "
                             "Metadata: 9 d ago")
        await pilot.resize_terminal(90 + extra, 24)
        await pilot.pause()
        assert top(app).endswith("! 1 repository has no metadata") and "Metadata" not in top(app)
        await pilot.resize_terminal(50 + extra, 24)
        await pilot.pause()
        assert top(app).rstrip() == f"{title}  All  300"
        app.ui.status("Copied", 0)  # a message stands in for the counts
        assert top(app).startswith(f"Kram TUI v{__version__}  Copied")
    run(test)



def _drawn(widget) -> list:
    """The segments a widget draws, as the terminal gets them (not as an SVG screenshot paints them)."""
    from textual.geometry import Region
    return [s for strip in widget.render_lines(Region(0, 0, widget.size.width, widget.size.height))
            for s in strip if s.text.strip()]


def test_nothing_is_drawn_black_on_the_terminals_own_colours(monkeypatch):
    """With 16 colours every word follows the terminal's own colours: Textual's Footer drew its words #000000 on
    #000000, and a dim text in an explicit default colour became #000000 too (both seen on a real dark terminal).
    The footer and the top line draw no truecolor black."""
    use_catalog(monkeypatch)

    async def test(app, pilot):
        app.set_scheme("kram-terminal", save=False)
        await pilot.pause()
        app.main.browser.sidebar.select("status", "status:installed")
        await pilot.pause(0.2)
        from kram.tui.widgets import KeyFooter
        for widget in (app.query_one(KeyFooter), app.query_one("#top")):
            segments = _drawn(widget)
            assert segments
            for s in segments:
                for colour in (s.style.color, s.style.bgcolor):
                    assert colour is None or colour.is_default or colour.number is not None, (widget, s)
        words = "".join(s.text for s in _drawn(app.query_one(KeyFooter)))
        assert "Sidebar" in words or "Groups" in words or "Search" in words

    run(test)


# ---------------------------------------------------------------- the wait screen

@pytest.mark.feature(Feature.WINDOW_BUSY_DIALOG, front="tui")
@pytest.mark.feature(Feature.WINDOW_BUSY_DIALOG_QUIT, front="tui")
@pytest.mark.feature(Feature.WINDOW_BUSY_DIALOG_RESOLVING, front="tui")
def test_the_wait_screen_cannot_be_closed_and_what_it_starts_answers_to_the_app(monkeypatch):
    from test_tui_root import until
    from textual.screen import ModalScreen

    from kram.tui.dialogs import wait
    monkeypatch.setattr(wait, "PAINT_SECONDS", 0.05)  # the real path, through the app's timer

    async def test(app, pilot):
        window, results = app.main, []

        def started() -> None:
            window.hide_wait()
            app.push_screen(ModalScreen(), results.append)
        window.show_wait(Wait("Resolving dependencies…"))
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, WaitDialog) and not dialog.query_one(".buttons").display
        dialog.action_quit_kram()  # Esc: nothing, this wait cannot be quit
        await pilot.pause()
        assert app.screen is dialog
        window.show_wait(Wait("Waiting…", can_quit=True))
        assert dialog.query_one(".buttons").display
        window.show_wait(Wait("Resolving dependencies…"), started)
        await until(pilot, lambda: type(app.screen) is ModalScreen)
        app.screen.dismiss("answer")
        await until(pilot, lambda: results == ["answer"])  # not lost with the closed wait screen
        assert len(app.screen_stack) == 1
    run(test)


@pytest.mark.feature(Feature.WINDOW_BUSY_DIALOG, front="tui")
def test_the_wait_screen_is_as_wide_as_its_line(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        window = app.main
        window.show_wait(Wait("Loading the package catalog…"))
        await pilot.pause()
        dialog = app.screen
        box, title = dialog.query_one(".dialog"), dialog.query_one("#wait-title")
        short = box.outer_size.width
        assert short < app.size.width // 2 and title.size.width == len("⠋ Loading the package catalog…")
        assert title.region.x - box.region.x == box.region.right - title.region.right  # in the middle
        window.show_wait(Wait("Waiting… " * 30, can_quit=True))
        await pilot.pause()
        assert short < box.outer_size.width <= app.size.width * 0.9
        assert dialog.query_one("#wait-quit").region.right <= box.region.right

    run(test)


@pytest.mark.feature(Feature.SEARCH_RESULTS_BANNER, front="tui")
def test_the_packages_title_says_a_search_filters_the_list_and_esc_clears_it(monkeypatch):
    use_catalog(monkeypatch, snapshot(30))

    async def test(app, pilot):
        b, panel = app.main.browser, app.window.query_one("#packages")
        assert panel.border_title == "Packages" and not panel.has_class("searching")
        b.search.set_query("pkg001", int(Mode.NAME))
        b.apply_filter()
        await pilot.pause()
        assert panel.border_title == "Search results: “pkg001” in All — 10 packages"
        assert panel.has_class("searching") and "clear search" in panel.border_subtitle
        app.window.query_one("#list").focus()
        await pilot.press("escape")
        await pilot.pause()
        assert b.search.text() == "" and len(b.packages) == 30
        assert panel.border_title == "Packages" and not panel.has_class("searching")

    run(test)


# ---------------------------------------------------------------- Other Updates (UPDATE_SOURCES.md S7)

def shadowing(package: str) -> None:
    """The fake source's first update shadows `package` (the kept check of the source_checks fixture)."""
    import json

    from kram.sources import state
    kept = json.loads(state.path("fake").read_text())
    kept["items"][0]["shadows"] = [package]
    state.path("fake").write_text(json.dumps(kept))


@pytest.mark.feature(Feature.SOURCES_MARKED_NODES, front="tui")
def test_marked_has_a_child_per_source_with_marks(monkeypatch, source_checks):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        model = main.sidebar.model
        assert "status:marked:fake" not in [e.id for e in model.entries]  # nothing of a source marked
        main.browser.other.toggle("fake", "one")  # with the platform it requires
        await pilot.pause()
        ids = [e.id for e in model.entries]
        marked = ids.index("status:marked")
        assert ids[marked + 1] == "status:marked:fake" and model._last.parents[marked + 1] == marked
        lines = sidebar_lines(app)
        parent = next(line for line in lines if "Marked" in line)
        child = next(line for line in lines if line.strip().startswith("Fake") and line.rstrip().endswith("2"))
        assert child.index("Fake") > parent.index("Marked")  # indented under Marked, as in the GUIs
        model.select("status", "status:marked:fake")
        await pilot.pause()
        assert main.source_pane.display
        main.browser.other.toggle("fake", "one")  # One stays listed, unmarked, like a package in "Marked"
        await pilot.pause()
        assert main.source_pane.row_ids() == ["one", "platform"]
        main.browser.other.toggle("fake", "platform")  # the last one: the child goes, Marked is shown again
        await pilot.pause()
        assert "status:marked:fake" not in [e.id for e in model.entries]
        assert main.browser.filter.id == "status:marked" and not main.source_pane.display and main.list.display
    run(test)


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="tui")
@pytest.mark.feature(Feature.SOURCES_LIST, front="tui")
@pytest.mark.feature(Feature.SOURCES_SHADOWS_WARNING, front="tui")
def test_other_updates_shows_a_source_s_list_in_the_packages_panel(monkeypatch, source_checks):
    use_catalog(monkeypatch)
    shadowing("pkg0000")

    async def test(app, pilot):
        main = app.main
        assert "other" not in main.sidebar.model.views()  # in Status (D25)
        main.sidebar.model.select("status", "source:fake")
        await pilot.pause()
        pane = main.source_pane
        assert pane.display and not main.list.display and app.list_widget is pane
        assert app.window.query_one("#packages").border_title == "Fake"
        assert not [o for o, s in source_checks if o is main.browser.other]  # the last check's list (D29)
        assert pane.row_ids() == ["one", "platform"]
        text = [pane.table.render_line(y).text for y in range(6)]
        assert text[0].split()[:3] == ["Name", "Installed", "Available"]
        assert text[1].split()[1:4] == ["One", "1.0", "1.10"]  # after the mark's column
        assert "Takes precedence over the system package pkg0000" in text[2]
        assert text[3].split()[1:3] == ["Platform", "1.9"] and "Needed by One 1.10." in text[4]
        assert "A remote has no cached data." in str(pane.notice.render())
        pane.table.focus()
        pane.table.go(1)  # the line under One: the cursor goes on to Platform
        assert pane.table.current == ("row", "platform")
        pane.sort = (2, True)
        pane._fill()
        assert pane.row_ids() == ["one", "platform"]  # 1.10 after 1.9 by rpm's rules
        main.sidebar.model.select("status", "status:all")
        await pilot.pause()
        assert not pane.display and main.list.display
        assert app.window.query_one("#packages").border_title == "Packages"
    run(test)


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="tui")
@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="tui")
def test_a_source_that_is_off_is_left_out_and_turned_on_with_t_on_its_card(monkeypatch, source_checks):
    from kram.sources import config
    config.set_value("fake", config.ENABLED, False)
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        assert "source:fake" not in [e.id for e in main.sidebar.model.entries]
        assert not any(line.strip().startswith("Fake") for line in sidebar_lines(app))
        main.sidebar.model.select("status", "source:")
        await pilot.pause()
        pane = main.source_pane
        text = str(pane.text.render())
        assert "Fake: off" in text and "Nothing of it runs before you turn it on" in text and "turn on" in text
        pane.focus()
        await pilot.press("t")
        await pilot.pause()
        assert config.read("fake")["enabled"] is True and [o for o, s in source_checks if o is main.browser.other]
        assert "source:fake" in [e.id for e in main.sidebar.model.entries] and main.browser.filter.id == "source:"
        text = str(pane.text.render())
        assert "Fake: 2 updates" in text and "turn on" not in text  # drawn again: on
    run(test)


@pytest.mark.feature(Feature.SOURCES_OVERVIEW, front="tui")
def test_the_cards_of_other_updates_are_chosen_with_the_arrows(monkeypatch, source_checks, sources_dir):
    import shutil
    text = (sources_dir / "fake.toml").read_text().replace('id = "fake"', 'id = "second"').replace(
        'name = "Fake"', 'name = "Second"')
    (sources_dir / "second.toml").write_text(text)
    shutil.copy(sources_dir / "fake.py", sources_dir / "second.py")
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        opened, turned_on = [], []
        monkeypatch.setattr(main, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
        monkeypatch.setattr(main.browser.other, "turn_on", turned_on.append)  # turning on: the test before
        main.sidebar.model.select("status", "source:")
        await pilot.pause()
        pane = main.source_pane
        assert [c.source_id for c in pane.page.cards] == ["fake", "second"] and pane.current_card().source_id == "fake"
        pane.focus()
        await pilot.press("down")
        assert pane.current_card().source_id == "second"
        await pilot.press("o")
        assert opened == [("source:second", "")]
        await pilot.press("t")  # second is off: turned on
        assert turned_on == ["second"]
        await pilot.press("up")
        assert pane.current_card().source_id == "fake"
        g = app.glyphs  # two cards: the arrows choose
        assert f"{g.up} {g.down} choose  O update sources settings" in str(pane.text.render())
        await pilot.press("O")
        assert opened[-1] == ("update-sources", "")
    run(test)


def test_other_updates_is_not_there_without_a_source(monkeypatch):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        assert "source:" not in [e.id for e in app.main.sidebar.model.entries]
        assert "Other Updates" not in "".join(sidebar_lines(app))
    run(test)


def sidebar_lines(app) -> list[str]:
    entries = app.main.sidebar.entries
    return [entries.render_line(y).text for y in range(entries.scrollable_content_region.height)]


@pytest.mark.feature(Feature.SOURCES_SIDEBAR, front="tui")
def test_other_updates_ends_the_status_view_and_shows_the_sources(monkeypatch, source_checks):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        shown = [line.strip() for line in sidebar_lines(app)]
        at = next(i for i, line in enumerate(shown) if line.startswith(f"{app.glyphs.sources} Other Updates"))
        assert shown[at + 1].startswith("Fake") and shown[at].endswith("2")
        assert sidebar_lines(app)[at + 1].index("Fake") > sidebar_lines(app)[at].index("Other")  # indented
        main.sidebar.model.select("status", "source:")
        await pilot.pause()
        pane = main.source_pane
        text = str(pane.text.render())
        assert pane.display and "Fake: 2 updates" in text and "turn on" not in text and "choose" not in text
        assert not [o for o, s in source_checks if o is main.browser.other]
        pane.focus()
        await pilot.press("t")
        await pilot.pause()
        assert not [o for o, s in source_checks if o is main.browser.other]  # on already: nothing to turn on
    run(test)


@pytest.mark.feature(Feature.SOURCES_MARK, front="tui")
def test_a_source_s_updates_are_marked_with_space(monkeypatch, source_checks):
    from kram.tui.glyphs import UNICODE, status_glyphs
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        main.sidebar.model.select("status", "source:fake")
        await pilot.pause()
        main.browser.other._done("fake")
        pane = main.source_pane
        pane.table.focus()
        await pilot.press("space")  # on One: Platform, which it requires, too
        await pilot.pause()
        assert main.browser.other.marked_count() == 2
        symbols = status_glyphs(app.glyphs is UNICODE)
        assert pane.table.render_line(1).text.split()[0] == symbols.marks[Action.UPGRADE]
        assert pane.table.current == ("row", "one")
        await pilot.press("space")  # One alone: Platform needs nothing of it
        assert main.browser.other.marked_count() == 1
        assert pane.table.render_line(1).text.split()[0] == symbols.status[Status.UPGRADABLE]
        main.run_action("mark_upgrades")
        await pilot.pause()
        assert main.browser.other.marked_count() == 2 and "1 update of other sources marked" in top(app)
    run(test)


@pytest.mark.feature(Feature.SOURCES_MARK_MENU, front="tui")
@pytest.mark.feature(Feature.SOURCES_RELOAD_MENU, front="tui")
def test_the_u_and_f5_lists_offer_the_sources(monkeypatch, source_checks):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        await pilot.pause()
        main.mark_upgrades()
        await pilot.pause()
        assert isinstance(app.screen, ChoiceList) and app.screen.labels[-1] == "Mark All Fake Updates"
        app.screen.dismiss(app.screen.values[-1])
        await pilot.pause()
        assert main.browser.other.marked_count() == 2 and "2 updates of Fake marked" in top(app)
        opened = []  # the progress window is not opened: what it would get
        main.run_helper = lambda request, title, done, sources=None, ended=None: opened.append(
            (request, title, [j.source_id for j in sources.jobs]))
        main.reload_list()
        await pilot.pause()
        assert isinstance(app.screen, ChoiceList)
        assert app.screen.labels == ["Reload", "Reload DNF", "Check for Fake Updates"]
        app.screen.dismiss(app.screen.values[-1])
        await pilot.pause()
        assert opened == [(None, "Checking Fake for updates", ["fake"])]
    run(test)


@pytest.mark.feature(Feature.SOURCES_SIDEBAR_INDICATOR, front="tui")
def test_other_updates_says_new_until_it_is_opened(monkeypatch, source_checks):
    use_catalog(monkeypatch)

    async def test(app, pilot):
        sidebar = app.main.sidebar
        bullet = app.glyphs.bullet
        assert any(f"Other Updates {bullet} new" in line for line in sidebar_lines(app))
        assert " new" not in str(sidebar.views.render())  # in Status: on the entry alone
        sidebar.browse("origin")
        await pilot.pause()
        assert f"Status {bullet} new" in str(sidebar.views.render())
        sidebar.model.select("status", "source:")
        await pilot.pause()
        assert " new" not in str(sidebar.views.render()) and not any(" new" in line for line in sidebar_lines(app))
    run(test)


@pytest.mark.feature(Feature.SOURCES_APPLY_REVIEW, front="tui")
def test_apply_reviews_the_sources_updates_alone(monkeypatch, source_checks):
    from kram.tui.dialogs.apply import ApplyDialog, ChangeList
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        main.browser.other.toggle("fake", "platform")
        main.run_action("apply")  # no package is marked
        await pilot.pause()
        await pilot.pause()
        dialog = app.screen
        assert isinstance(dialog, ApplyDialog) and dialog.can_apply
        assert "Fake: to be updated (1)" in dialog.query_one(ChangeList).render().plain
        assert "1 update of other sources" in dialog.query_one("#summary").render().plain
        assert not dialog.query_one("#command").display and not dialog.query_one("#download-only").display
        dialog.action_cancel()
    run(test)


@pytest.mark.feature(Feature.SOURCES_APPLY_RUN, front="tui")
def test_the_progress_runs_the_sources_and_sums_them_up(monkeypatch, source_checks):
    from pathlib import Path

    from kram.tui.dialogs.progress import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    use_catalog(monkeypatch)

    async def test(app, pilot):
        other = app.main.browser.other
        other.toggle("fake", "one")
        finished = []
        dialog = ProgressDialog(None, None, "Applying changes", lambda ok, result: finished.append(ok), app.ui,
                                sources=other.apply_run(other.apply_jobs()))
        assert dialog.start()
        dialog.show()
        for _ in range(500):
            if not dialog.running:
                break
            await pilot.pause(0.02)
        await pilot.pause()
        assert "Fake: 2 updates applied" in dialog.query_one("#stage").render().plain
        assert "Updated Platform" in "\n".join(dialog.lines) and dialog.query_one("#close").display
        assert other.marked_count() == 0
        dialog.close()
        await pilot.pause()
        assert finished == [True]
    run(test)


@pytest.mark.feature(Feature.SOURCES_RELOAD_LOG, front="tui")
def test_reload_s_progress_checks_the_sources_with_their_log(monkeypatch, source_checks):
    from pathlib import Path

    from kram.tui.dialogs.progress import ProgressDialog
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent.parent))
    use_catalog(monkeypatch)

    async def test(app, pilot):
        other = app.main.browser.other
        dialog = ProgressDialog(None, None, "Refreshing metadata", lambda ok, result: None, app.ui,
                                sources=other.check_run())
        assert dialog.start()
        dialog.show()
        for _ in range(500):
            if not dialog.running:
                break
            await pilot.pause(0.02)
        await pilot.pause()
        assert "Fake: 2 updates" in dialog.query_one("#stage").render().plain
        assert "Asked the fake remote" in "\n".join(dialog.lines) and not other.checking("fake")
        dialog.close()
        await pilot.pause()
    run(test)


# ---------------------------------------------------------------- update source protocol 1.1 (APPIMAGE_SOURCE.md A3)

@pytest.mark.feature(Feature.SOURCES_NEEDS_SETUP, front="tui")
def test_a_source_that_needs_setup_offers_configure(monkeypatch, source_checks, sources_dir, keyring):
    from source_kit import TOKEN, require

    from kram.app import preferences
    from kram.sources import secrets
    from kram.tui.dialogs.settings import SettingsScreen, field_id
    require(sources_dir)
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        assert any(line.strip().startswith("Fake — needs setup") for line in sidebar_lines(app))
        main.sidebar.model.select("status", "source:fake")
        await pilot.pause()
        pane = main.source_pane
        text = str(pane.text.render())
        assert "Needs setup: Access token" in text and "configure" in text and "turn on" not in text
        assert not [o for o, s in source_checks if o is main.browser.other]
        pane.focus()
        await pilot.press("o")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SettingsScreen) and screen.page_id == "source:fake"
        assert screen.focused is screen.query_one("#" + field_id(TOKEN))  # at the field it waits for
        setup = list(screen.query(".setup"))
        assert setup and str(setup[0].render()).endswith("Access token")
        manifest = main.browser.other.manifest("fake")
        secrets.store(manifest, next(s for s in manifest.settings if s.id == "token"), "ghp_1")
        preferences.changed.emit(TOKEN)  # what Keep says
        await pilot.pause()
        assert not list(screen.query(".setup"))
        assert [s for o, s in source_checks if o is main.browser.other] == ["fake"]
        assert pane.table.display
    run(test)


@pytest.mark.feature(Feature.SOURCES_ERROR_ACTIONS, front="tui")
def test_a_source_s_error_offers_settings_and_its_page(monkeypatch, source_checks):
    from source_kit import ERROR_URL, TOKEN, fail_check
    fail_check()
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        opened, pages = [], []
        monkeypatch.setattr(main, "open_preferences", lambda page="", focus="": opened.append((page, focus)))
        app.ui.open_web_link = lambda url: pages.append(url) or True
        main.sidebar.model.select("status", "source:fake")
        await pilot.pause()
        pane = main.source_pane
        notice = str(pane.notice.render())
        assert notice.startswith("The last check failed: The token was refused.")
        assert "settings" in notice and "web page" in notice
        pane.table.focus()
        await pilot.press("o", "w")
        await pilot.pause()
        assert opened == [("source:fake", TOKEN)] and pages == [ERROR_URL]
        fail_check(setting="", url="", code="network")  # nothing to offer
        main.browser.other._done("fake")
        await pilot.pause()
        assert "web page" not in str(pane.notice.render())
        await pilot.press("w")
        assert pages == [ERROR_URL]
    run(test)


@pytest.mark.feature(Feature.SOURCES_ITEM_WEB_PAGE, front="tui")
def test_a_source_s_row_with_a_page_offers_open_web_page(monkeypatch, source_checks):
    from source_kit import ROW_URL, give_pages

    from kram.tui.widgets import PopupMenu
    give_pages()
    use_catalog(monkeypatch)

    async def test(app, pilot):
        main = app.main
        pages = []
        app.ui.open_web_link = lambda url: pages.append(url) or True
        main.sidebar.model.select("status", "source:fake")
        await pilot.pause()
        pane = main.source_pane
        pane.table.focus()
        pane.table.go(pane.table.keys.index(("row", "platform")))
        assert pane.row_menu_items() == [("Open Web Page", False)]
        pane.table.go(0)
        assert pane.row_menu_items() == [("Open Web Page", True)]
        await pilot.press("full_stop")
        await pilot.pause()
        assert isinstance(app.screen, PopupMenu) and app.screen.title_text == "One"
        await pilot.press("enter")
        await pilot.pause()
        assert pages == [ROW_URL]
    run(test)
