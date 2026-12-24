"""The Other Updates presenter (kram.app.other_updates; UPDATE_SOURCES.md S7): its entries, a source's page, and
the marks of the sources' updates (S7b)."""
from types import SimpleNamespace

from kram.app import other_updates
from kram.app.other_updates import OtherUpdates, VersionKey, cell_text, sort_key
from kram.core.model import CatalogSnapshot
from kram.sources import config
from kram.sources.manifest import Column


def make() -> tuple[OtherUpdates, list]:
    other = OtherUpdates(lambda fn: fn(), installed_names=lambda: {"bash"})
    changed = []
    other.marks_changed.connect(changed.append)
    return other, changed


def marked(other) -> list[str]:
    return sorted(r.id for r in other.page("fake").rows if r.marked)


def test_cells_are_formatted_and_sorted_by_their_type():
    assert cell_text(Column("d", "D", "bytes"), 1536) == "1.5 kB"
    assert cell_text(Column("d", "D", "bytes"), "1 kB") == ""  # a typed column never takes text
    assert cell_text(Column("e", "E", "enum", {"user": "User"}), "user") == "User"
    assert cell_text(Column("b", "B", "bool"), True) == "Yes"
    assert cell_text(Column("t", "T", "date"), "2026-12-03") == "2026-12-03"
    assert VersionKey("1.9") < VersionKey("1.10") and not VersionKey("2") < VersionKey("1.10")
    assert sorted([sort_key(Column("v", "V", "version"), v) for v in ("1.10", "", "1.9")]) == [
        sort_key(Column("v", "V", "version"), v) for v in ("", "1.9", "1.10")]


def test_the_entries_and_a_page(source_checks):
    other, _changed = make()
    parent, entry = other.entries()  # "Other Updates" and its sources under it (D25)
    assert (parent.id, parent.label, parent.count, parent.indent) == ("source:", "Other Updates", 2, 0)
    assert (entry.id, entry.label, entry.count, entry.indent) == ("source:fake", "Fake", 2, 1)
    assert other_updates.source_of(parent) == "" and other_updates.source_of("status:all") is None
    page = other.page("fake")
    assert page.on and [r.id for r in page.rows] == ["one", "platform"]
    assert page.rows[0].warning.startswith("Takes precedence over the system package bash:")
    assert page.rows[1].note == "Needed by One 1.10." and page.warnings == ["A remote has no cached data."]
    config.set_value("fake", config.ENABLED, False)
    [parent] = other.entries()  # a source that is off is not listed: Other Updates itself turns it on
    assert parent.count == 0
    assert not other.page("fake").rows


def test_other_updates_itself_shows_a_card_per_source(source_checks):
    other, _changed = make()
    page = other.page("")
    assert page.overview and not page.on and page.name == "Other Updates" and page.total == 2
    assert page.description.startswith("Kram also updates") and page.status == "2 updates of other sources"
    [card] = page.cards
    assert (card.source_id, card.title, card.on, card.detail, card.setup) == ("fake", "Fake: 2 updates", True, "",
                                                                             False)
    assert card.description and card.icon[-1] == "package-x-generic"
    config.set_value("fake", config.ENABLED, False)
    page = other.page("")
    [card] = page.cards
    assert card.title == "Fake: off" and not card.on and page.total == 0
    assert card.detail.startswith("Nothing of it runs before you turn it on")
    other.sources = []
    assert other.entries() == []  # nothing in Status while no source is installed


def test_the_card_of_a_source_that_needs_setup_says_what_it_waits_for(source_checks, sources_dir, keyring):
    from source_kit import TOKEN, require

    require(sources_dir)
    other, _changed = make()
    [card] = other.page("").cards
    assert card.title == "Fake: needs setup" and card.detail == "Needs setup: Access token" and card.setup
    assert card.setup_key == TOKEN  # Configure… opens the settings at it


def test_the_menu_of_a_source_offers_its_settings_not_the_filters(source_checks):
    from types import SimpleNamespace

    from kram.app import preferences
    from kram.app.browser import Browser
    from kram.core.filters import FilterEntry
    opened = []
    b = Browser.__new__(Browser)
    b.other = other_updates.OtherUpdates(lambda fn: fn())
    b.view = SimpleNamespace(open_preferences=opened.append)
    parent, entry = b.other.entries()
    [item] = b.sidebar_menu(entry)
    assert item.label == "Fake Settings…"
    item.run()
    [item] = b.sidebar_menu(parent)
    assert item.label == "Update Sources Settings…"
    item.run()
    assert opened == [preferences.SOURCE_PAGE + "fake", preferences.UPDATE_SOURCES]
    b.custom_filters, b.snapshot, b.sidebar = None, None, SimpleNamespace(current_view="status")
    assert b.sidebar_menu(FilterEntry("status:all", "All", lambda r: True))[-2:] == ["new_filter", "filters"]


# ---------------------------------------------------------------- marks (S7b)

def test_marking_an_update_marks_what_it_requires_and_unmarking_what_requires_it(source_checks):
    other, changed = make()
    other.toggle("fake", "one")
    assert marked(other) == ["one", "platform"] and changed == ["fake"]
    assert other.page("fake").status.endswith("· 2 marked")
    other.toggle("fake", "platform")  # One cannot go without it
    assert marked(other) == [] and other.marked_count() == 0
    other.toggle("fake", "platform")
    assert marked(other) == ["platform"]
    other.toggle("fake", "gone")  # not an update of the source: nothing
    assert other.marked_count() == 1


def test_mark_all_marks_every_update_of_the_sources_that_are_on(source_checks):
    other, changed = make()
    assert other.has_updates() and other.mark_all() == 2 and changed == [None]
    assert other.mark_all() == 0 and changed == [None]
    other.unmark_all()
    assert other.marked_count() == 0 and changed == [None, None]
    config.set_value("fake", config.ENABLED, False)
    assert not other.has_updates() and other.mark_all() == 0


def test_the_marks_of_updates_that_are_gone_or_of_a_source_turned_off_go(source_checks):
    import json

    from kram.app import preferences
    from kram.sources import state
    other, changed = make()
    other.mark_all()
    kept = json.loads(state.path("fake").read_text())
    kept["items"] = kept["items"][1:]  # a check without One
    state.path("fake").write_text(json.dumps(kept))
    other._done("fake")
    assert other.marked_count() == 1 and changed[-1] == "fake"
    config.set_value("fake", config.ENABLED, False)
    preferences.changed.emit(preferences.source_key("fake", config.ENABLED))
    assert other.marked_count() == 0


def test_mark_all_upgrades_marks_them_without_system_upgrades(source_checks):
    from types import SimpleNamespace

    from kram.app.browser import Browser
    status = []
    ui = SimpleNamespace(status=lambda text, ms=0: status.append(text), ask=lambda q, done: done("yes"))
    view = SimpleNamespace(apply_actions=lambda *a: None, show_source=lambda page: None, set_status=lambda t: None,
                           selected_rows=lambda: [], show_error=lambda e: None)
    b = Browser.__new__(Browser)
    b.other, b.snapshot, b.ui, b.view = other_updates.OtherUpdates(lambda fn: fn()), None, ui, view
    b.mark_all_upgrades()
    assert b.other.marked_count() == 2 and status == ["2 updates of other sources marked"]


def _browser_with_sources(status: list):
    from kram.app.browser import Browser
    ui = SimpleNamespace(status=lambda text, ms=0: status.append(text), ask=lambda q, done: done("yes"))
    view = SimpleNamespace(apply_actions=lambda *a: None, show_source=lambda page: None, set_status=lambda t: None,
                           selected_rows=lambda: [], show_error=lambda e: None)
    b = Browser.__new__(Browser)
    b.other, b.snapshot, b.ui, b.view = other_updates.OtherUpdates(lambda fn: fn()), None, ui, view
    b.helper, b._reviewing, b._source_run = SimpleNamespace(busy=False), False, None
    b.ran = []  # the progress windows opened: (request, title, sources)
    b.run_helper = lambda request, title, done=None, sources=None, reload=None: b.ran.append((request, title, sources))
    return b


def test_mark_all_upgrades_arrow_marks_one_source_s_updates(source_checks):
    from kram.app.actions import DynamicItem, mark_upgrades_id
    from kram.core.filters import UPGRADES_SECURITY
    status = []
    b = _browser_with_sources(status)
    items = b.mark_upgrades_items()
    assert items[:3] == ["mark_upgrades", None, mark_upgrades_id(UPGRADES_SECURITY)] and items[-2] is None
    item = items[-1]
    assert isinstance(item, DynamicItem) and item.label == "Mark All Fake Updates" and item.enabled
    item.run()
    assert b.other.marked_count() == 2 and status == ["2 updates of Fake marked"]
    config.set_value("fake", config.ENABLED, False)  # no source on: the advisory kinds alone, no line at the end
    assert not any(isinstance(i, DynamicItem) for i in b.mark_upgrades_items())


def test_reload_has_an_arrow_while_a_source_is_on(source_checks):
    status = []
    b = _browser_with_sources(status)
    assert b.has_reload_menu()
    dnf, line, fake = b.reload_items()
    assert (dnf.label, line, fake.label) == ("Reload DNF", None, "Check for Fake Updates")
    assert not dnf.enabled and fake.enabled  # no catalog yet: the check needs none
    fake.run()  # in the progress window, with its log
    [(request, title, run)] = b.ran
    assert (request, title, [j.source_id for j in run.jobs]) == (None, "Checking Fake for updates", ["fake"])
    assert not b.reload_items()[-1].enabled  # being checked
    config.set_value("fake", config.ENABLED, False)
    assert not b.has_reload_menu() and b.reload_items() == []


# ---------------------------------------------------------------- the attention indicator (S7c, D21)

def test_other_updates_says_new_until_a_source_is_chosen_and_again_for_a_new_one(source_checks, sources_dir):
    import shutil

    from kram.app.sidebar import SidebarModel
    later = []
    sidebar = SidebarModel(scheduler=SimpleNamespace(later=later.append))
    sidebar.other, _changed = make()
    sidebar.set_snapshot(CatalogSnapshot([], 0, 0, 0.0))

    def parent():
        return next(e for e in sidebar.entries if e.id == other_updates.PARENT_ID)
    assert parent().attention and sidebar.attention() == set()  # in Status: on the entry, not on the button
    sidebar.set_view("origin")
    assert sidebar.attention() == {"status"}  # another view: on the Status button
    sidebar.set_view("status")
    sidebar.chosen(sidebar.entries.index(parent()))  # chosen: seen
    later.pop()()
    assert not parent().attention and sidebar.attention() == set()
    sidebar.other = OtherUpdates(lambda fn: fn())  # the next start: remembered
    sidebar.refresh_counts()
    assert not parent().attention
    text = (sources_dir / "fake.toml").read_text().replace('id = "fake"', 'id = "second"')
    (sources_dir / "second.toml").write_text(text)
    shutil.copy(sources_dir / "fake.py", sources_dir / "second.py")
    sidebar.other.sources = other_updates.installed()
    sidebar.refresh_other()
    assert parent().attention  # a newly installed source
    assert "source:second" not in [e.id for e in sidebar.entries]  # off, as a new source is: on its card alone
    sidebar.chosen(sidebar.entries.index(parent()))
    later.pop()()
    assert not parent().attention


def test_the_status_view_ends_with_the_sources_and_a_saved_other_view_opens_it(source_checks):
    from kram.app.sidebar import SidebarModel
    sidebar = SidebarModel(scheduler=SimpleNamespace(later=lambda fn: fn()))
    sidebar.other, _changed = make()
    sidebar.set_snapshot(CatalogSnapshot([], 0, 0, 0.0))
    assert "other" not in sidebar.views()
    sidebar.select("other", "source:fake")  # sidebar/view as 0.18 saved it
    assert sidebar.current_view == "status" and sidebar.current_entry_id == "source:fake"
    ids = [e.id for e in sidebar.entries]
    assert ids[-2:] == ["source:", "source:fake"]
    parents = sidebar._last.parents
    assert parents[-1] == len(ids) - 2 and parents[-2] is None  # the source under Other Updates
    config.set_value("fake", config.ENABLED, False)  # turned off: back to Other Updates, which turns it on again
    sidebar.refresh_other()
    assert sidebar.current_entry_id == "source:" and "source:fake" not in [e.id for e in sidebar.entries]
    config.set_value("fake", config.ENABLED, True)
    sidebar.select("status", "source:fake")
    sidebar.other.sources = []  # its package removed: the list goes back to All
    sidebar.refresh_other()
    assert sidebar.current_entry_id == "status:all" and "source:" not in [e.id for e in sidebar.entries]


def test_opening_a_source_s_list_shows_its_last_check_and_runs_nothing(source_checks):
    """D29: also the list a window restores at start; a source never checked waits for Reload."""
    from kram.sources import state
    other, _changed = make()
    page = other.page("fake")
    assert [r.id for r in page.rows] == ["one", "platform"] and source_checks == []
    state.path("fake").unlink()
    page = other.page("fake")
    assert page.rows == [] and page.empty_text == "Not checked yet" and source_checks == []
    other.reload()
    assert source_checks == [(other, "fake")]


def test_reload_s_action_checks_the_sources_whatever_qt_gives_it(source_checks):
    """Qt calls a slot with `checked`: Reload's sources are keyword only."""
    import inspect

    from kram.app.browser import Browser
    assert inspect.signature(Browser.refresh_metadata).parameters["sources"].kind is inspect.Parameter.KEYWORD_ONLY
    b = _browser_with_sources([])
    b.refresh_metadata()
    [(request, _title, run)] = b.ran
    assert request == {"op": "refresh"} and [j.source_id for j in run.jobs] == ["fake"]


def test_marked_has_a_child_per_source_with_marks_and_lists_them_alone(source_checks):
    from kram.app.sidebar import SidebarModel
    status = []
    b = _browser_with_sources(status)
    assert b.other.marked_entries() == []  # nothing marked: no child
    b.other.toggle("fake", "one")  # with the platform it requires
    [child] = b.other.marked_entries()
    assert (child.id, child.label, child.count, child.indent) == ("status:marked:fake", "Fake", 2, 1)
    assert other_updates.source_of(child) == "fake" and other_updates.marked_only(child)
    assert not other_updates.marked_only("source:fake") and other_updates.source_of("status:marked") is None
    assert [r.id for r in b.other.page("fake").rows] == ["one", "platform"]
    b.other.toggle("fake", "one")  # unmarks One; the platform it required stays
    assert [r.id for r in b.other.page("fake", marked_only=True).rows] == ["platform"]
    # in the sidebar: right after Marked, before Other Updates
    sidebar = SidebarModel(SimpleNamespace(later=lambda fn: fn()))
    sidebar.other, sidebar.marked = b.other, set()
    sidebar._snap = SimpleNamespace(rows=[])
    ids = [e.id for e in sidebar._status_entries()]
    assert ids[-4:] == ["status:marked", "status:marked:fake", "source:", "source:fake"]
    b.other.toggle("fake", "platform")
    assert "status:marked:fake" not in [e.id for e in sidebar._status_entries()]


def test_an_update_unmarked_under_marked_stays_listed_until_another_entry_is_opened(source_checks):
    b = _browser_with_sources([])
    shown = []
    b.view.show_source = lambda page: shown.append(page and [(r.id, r.marked) for r in page.rows])
    b.details_loader = SimpleNamespace(clear=lambda: None)
    b.packages = SimpleNamespace(optional=frozenset())
    b.search = SimpleNamespace(cancel_pending=lambda: None)
    b.sidebar = SimpleNamespace(refresh_other=lambda: None)
    b.update_actions = lambda: None
    b.filter = None
    b.other.marks_changed.connect(b._other_marks_changed)
    b.other.mark_all()
    [under_marked] = b.other.marked_entries()
    b._on_filter(under_marked)
    assert shown[-1] == [("one", True), ("platform", True)]
    b.other.toggle("fake", "one")
    assert shown[-1] == [("one", False), ("platform", True)]
    b.other.toggle("fake", "one")
    assert shown[-1] == [("one", True), ("platform", True)]
    b.other.toggle("fake", "one")
    other_entry = b.other.entries()[1]
    b._on_filter(other_entry)
    b._on_filter(under_marked)
    assert shown[-1] == [("platform", True)]
