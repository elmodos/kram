"""Feature parity between the front ends (docs/PARITY.md): every feature of kram.app.parity is marked in each front
end's code or its absence is explained, and is proved by a marked test or listed as untested. And what the scanner
(parity_scan) catches.

Markers and test marks are read from the sources, not from a collected run: this works without any toolkit installed,
so the check is the same on a machine without GTK as in the container."""
import parity_scan
import pytest

from kram.app import preferences
from kram.app.actions import action_defs
from kram.app.parity import ACTION_FEATURES, DESCRIPTIONS, SETTING_FEATURES, Feature

NAME = "DIALOG_APPLY_COMMAND"
ONE = frozenset({Feature.DIALOG_APPLY_COMMAND})


def test_the_front_ends_hold_parity():
    found = parity_scan.problems(parity_scan.scan_tree())
    assert not found, "\n".join(found)


def test_every_feature_has_a_description():
    assert set(DESCRIPTIONS) == set(Feature)


def _tree(tmp_path, code: dict[str, str] | None = None, excuses: dict[str, str] | None = None,
          tested: tuple[str, ...] = ()) -> parity_scan.Scan:
    """A project with `code` in each front end (default: the marker), `excuses` as its feature_parity.py, and a
    marked test for the front ends in `tested`."""
    for front in ("app", "qt", "gtk", "tui"):
        folder = tmp_path / "kram" / front
        folder.mkdir(parents=True)
        text = (code or {}).get(front, "" if front == "app" else f"# feature: {NAME}\ndef show():\n    pass\n")
        (folder / "code.py").write_text(text)
        if front in (excuses or {}):
            (folder / "feature_parity.py").write_text(excuses[front])
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("".join(
        f'@pytest.mark.feature(Feature.{NAME}, front="{front}")\ndef test_{front}():\n    pass\n' for front in tested))
    return parity_scan.scan_tree(tmp_path)


def _problems(scan: parity_scan.Scan) -> str:
    return "\n".join(parity_scan.problems(scan, ONE, released=frozenset({"qt", "gtk"})))


ALL = ("qt", "gtk", "tui")


def test_marked_and_tested_holds_and_the_report_says_where(tmp_path):
    scan = _tree(tmp_path, tested=ALL)
    assert _problems(scan) == ""
    text = parity_scan.report(scan, ONE)
    assert f"| {NAME} | tested | tested | tested |" in text
    assert "- code: kram/qt/code.py:1 `show`" in text and "- test: tests/test_x.py::test_qt" in text


def test_the_scope_is_the_innermost_around_the_marker(tmp_path):
    code = f"class Dialog:\n    def __init__(self):\n        x = 1\n        # feature: {NAME}\n        self.x = x\n"
    scan = _tree(tmp_path, {"qt": code}, tested=ALL)
    assert [(p.line, p.scope) for p in scan.places["qt", NAME]] == [(4, "Dialog.__init__")]


def test_a_front_end_without_the_feature_breaks_parity(tmp_path):
    assert f"gtk: {NAME} is not implemented" in _problems(_tree(tmp_path, {"gtk": ""}, tested=("qt", "tui")))


@pytest.mark.parametrize("text", [f"# Feature: {NAME}", f"# features: {NAME}", f"#feature: {NAME}",
                                  f"# feature-partial: {NAME}", f"# feature: {NAME} and more"])
def test_a_comment_that_only_looks_like_a_marker_is_an_error(tmp_path, text):
    assert "not a feature marker" in _problems(_tree(tmp_path, {"qt": text + "\n"}, tested=ALL))


def test_text_in_a_string_is_not_a_marker(tmp_path):
    scan = _tree(tmp_path, {"qt": f's = "# feature: {NAME}"\n'}, tested=ALL)
    assert ("qt", NAME) not in scan.places


def test_a_marker_in_shared_code_is_an_error(tmp_path):
    assert "markers belong to a front end" in _problems(_tree(tmp_path, {"app": f"# feature: {NAME}\n"}, tested=ALL))


def test_unknown_names_are_errors(tmp_path):
    found = _problems(_tree(tmp_path, {"qt": "# feature: DIALOG_APLY\n"}, tested=ALL))
    assert "unknown feature: DIALOG_APLY" in found


@pytest.mark.parametrize("mark", [f'Feature.{NAME}', f'Feature.{NAME}, front="kde"', f'"{NAME}", front="qt"'])
def test_a_malformed_test_mark_is_an_error(tmp_path, mark):
    _tree(tmp_path, tested=ALL)
    (tmp_path / "tests" / "test_y.py").write_text(f"@pytest.mark.feature({mark})\ndef test_y():\n    pass\n")
    assert "tests/test_y.py:1: write the mark as" in _problems(parity_scan.scan_tree(tmp_path))


def test_a_release_report_links_files_without_line_numbers(tmp_path):
    scan = _tree(tmp_path, tested=ALL)
    text = parity_scan.report(scan, ONE, version="1.2.3", released=frozenset({"qt"}))
    assert text.startswith("# Features of Kram 1.2.3\n") and "| gtk (in development) |" in text
    assert "- code: [kram/qt/code.py](../kram/qt/code.py) `show`" in text and "code.py:1" not in text


def test_no_test_needs_a_reason_which_goes_once_there_is_a_test(tmp_path):
    why = {"gtk": f'UNTESTED = {{Feature.{NAME}: "no widget test"}}\n'}
    assert f"gtk: {NAME} has no test" in _problems(_tree(tmp_path / "a", tested=("qt", "tui")))
    assert _problems(_tree(tmp_path / "b", excuses=why, tested=("qt", "tui"))) == ""
    assert "drop it from UNTESTED" in _problems(_tree(tmp_path / "c", excuses=why, tested=ALL))


def test_not_intended_stands_for_the_marker_and_contradicts_one(tmp_path):
    why = {"tui": f'NOT_INTENDED = {{Feature.{NAME}: "no such thing in a terminal"}}\n'}
    scan = _tree(tmp_path / "a", {"tui": ""}, why, tested=("qt", "gtk"))
    assert _problems(scan) == "" and parity_scan.cell(scan, "tui", NAME).status == "not intended"
    assert "and has a marker" in _problems(_tree(tmp_path / "b", excuses=why, tested=("qt", "gtk")))


def test_planned_is_only_for_a_front_end_not_released(tmp_path):
    planned = f'PLANNED = {{Feature.{NAME}: "next"}}\n'
    assert _problems(_tree(tmp_path / "a", {"tui": ""}, {"tui": planned}, tested=("qt", "gtk"))) == ""
    assert "PLANNED in a released" in _problems(
        _tree(tmp_path / "b", {"gtk": ""}, {"gtk": planned}, tested=("qt", "tui")))


def test_a_feature_in_development_may_be_planned_in_a_released_front_end_but_not_released(tmp_path):
    planned = f'PLANNED = {{Feature.{NAME}: "next"}}\n'
    scan = _tree(tmp_path / "a", {"gtk": ""}, {"gtk": planned}, tested=("qt", "tui"))
    released = frozenset({"qt", "gtk"})
    assert parity_scan.problems(scan, ONE, released, in_development=ONE) == []
    assert "still in development" in "\n".join(parity_scan.problems(scan, ONE, released, in_development=ONE, release=True))
    built = _tree(tmp_path / "b", tested=ALL)
    assert "PLANNED nowhere: drop it from IN_DEVELOPMENT" in "\n".join(
        parity_scan.problems(built, ONE, released, in_development=ONE))


def test_a_feature_with_no_single_place_still_needs_a_test(tmp_path):
    why = {"qt": f'NO_SINGLE_PLACE = {{Feature.{NAME}: "every widget"}}\n'}
    assert _problems(_tree(tmp_path / "a", {"qt": ""}, why, tested=ALL)) == ""
    assert f"qt: {NAME} has no test" in _problems(_tree(tmp_path / "b", {"qt": ""}, why, tested=("gtk", "tui")))


@pytest.mark.parametrize("text, error", [
    (f'UNTESTED = {{Feature.{NAME}: " "}}\n', "does not say why"),
    (f'UNTESTD = {{Feature.{NAME}: "x"}}\n', "only the dicts"),
    (f'UNTESTED = {{"{NAME}": "x"}}\n', "to a string"),
])
def test_a_malformed_list_is_an_error(tmp_path, text, error):
    assert error in _problems(_tree(tmp_path, excuses={"qt": text}, tested=ALL))


def test_every_action_names_its_feature():
    """A menu action or a button of the main window is a feature; a new one needs an entry in ACTION_FEATURES."""
    actions = {d.id for d in action_defs()}
    assert not actions - set(ACTION_FEATURES), f"actions without a feature: {sorted(actions - set(ACTION_FEATURES))}"
    assert not set(ACTION_FEATURES) - actions, f"entries for no action: {sorted(set(ACTION_FEATURES) - actions)}"
    assert all(isinstance(f, Feature) for f in ACTION_FEATURES.values())


def test_every_setting_names_its_feature():
    keys = {p.key for p in preferences.PREFS}
    assert not keys - set(SETTING_FEATURES), f"settings without a feature: {sorted(keys - set(SETTING_FEATURES))}"
    assert not set(SETTING_FEATURES) - keys, f"entries for no setting: {sorted(set(SETTING_FEATURES) - keys)}"
    assert all(isinstance(f, Feature) for f in SETTING_FEATURES.values())
