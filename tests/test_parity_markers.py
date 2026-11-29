"""The feature markers of the front ends (parity_scan): the pilot features hold parity, and the scanner catches what
would break it. While kram.app.parity still has its tables, both must say the same."""
import parity_scan
import pytest

from kram.app.parity import FRONTS, Feature, Support

NAME = "DIALOG_APPLY_COMMAND"
ONE = frozenset({Feature.DIALOG_APPLY_COMMAND})


def test_the_front_ends_hold_parity():
    found = parity_scan.problems(parity_scan.scan_tree())
    assert not found, "\n".join(found)


def test_the_markers_agree_with_the_tables():
    scan = parity_scan.scan_tree()
    expected = {"tested": Support.SUPPORTED, "untested": Support.PARTIAL, "partial": Support.PARTIAL,
                "not intended": Support.NOT_INTENDED, "planned": Support.PLANNED}
    differ = [(front, f.name, parity_scan.cell(scan, front, f.name).status, FRONTS[front][f].support.name)
              for front in FRONTS for f in parity_scan.PILOT
              if expected.get(parity_scan.cell(scan, front, f.name).status) is not FRONTS[front][f].support]
    assert not differ, f"(front, feature, by markers, in kram.app.parity): {differ}"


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


def test_unknown_and_not_yet_moved_names_are_errors(tmp_path):
    code = "# feature: DIALOG_APLY, SEARCH_BAR\n"
    found = _problems(_tree(tmp_path, {"qt": code}, tested=ALL))
    assert "unknown feature: DIALOG_APLY" in found and "SEARCH_BAR, which is not moved to markers yet" in found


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
