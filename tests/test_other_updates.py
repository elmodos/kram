"""The Other Updates presenter (kram.app.other_updates; UPDATE_SOURCES.md S7): its entries, a source's page, and
the marks of the sources' updates (S7b)."""
from kram.app import other_updates
from kram.app.other_updates import OtherUpdates, VersionKey, cell_text, sort_key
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
    [entry] = other.entries()
    assert (entry.id, entry.label, entry.count) == ("source:fake", "Fake", 2)
    page = other.page("fake")
    assert page.on and [r.id for r in page.rows] == ["one", "platform"]
    assert page.rows[0].warning.startswith("Takes precedence over the system package bash:")
    assert page.rows[1].note == "Needed by One 1.10." and page.warnings == ["A remote has no cached data."]
    config.set_value("fake", config.ENABLED, False)
    assert other.entries()[0].label == "Fake — off" and other.entries()[0].count is None
    assert not other.page("fake").rows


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


# ---------------------------------------------------------------- the attention indicator (S7c, D21)

def test_the_section_says_new_until_it_is_opened_and_again_for_a_new_source(source_checks, sources_dir):
    import shutil

    from kram.app.sidebar import SidebarModel
    sidebar = SidebarModel(scheduler=None)
    sidebar.other, _changed = make()
    assert sidebar.attention() == {"other"}
    sidebar.set_view("status")
    assert sidebar.attention() == {"other"}
    sidebar.set_view("other")  # its button clicked
    assert sidebar.attention() == set()
    sidebar.other = OtherUpdates(lambda fn: fn())  # the next start: remembered
    assert sidebar.attention() == set()
    text = (sources_dir / "fake.toml").read_text().replace('id = "fake"', 'id = "second"')
    (sources_dir / "second.toml").write_text(text)
    shutil.copy(sources_dir / "fake.py", sources_dir / "second.py")
    sidebar.other.sources = other_updates.installed()
    assert sidebar.attention() == {"other"}  # a newly installed source
    sidebar.browse("other")  # the terminal's [ ] and v
    assert sidebar.attention() == set()
