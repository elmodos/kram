"""The colour scheme file format (kram/tui/scheme.py, docs/TUI_COLOUR_SCHEMES.md)."""
import pytest

from kram.tui import scheme as sc
from kram.tui.scheme import SchemeError, Style, parse, parse_style

HEAD = '[scheme]\nformat = 1\nname = "T"\nkind = "ansi"\n'


def test_a_style_is_fg_bg_attributes():
    assert parse_style("black;green;bold,dim", "ansi") == Style("black", "green", frozenset({"bold", "dim"}))
    assert parse_style("red", "ansi") == Style("red")
    assert parse_style(";blue", "ansi") == Style(None, "blue")
    assert parse_style("white;;bold", "ansi") == Style("white", None, frozenset({"bold"}))
    assert parse_style("default;default", "ansi") == Style()
    assert parse_style("", "ansi") == Style()


def test_a_style_prints_as_it_is_written():
    assert str(Style("black", "green", frozenset({"dim", "bold"}))) == "black;green;bold,dim"
    assert str(Style("red")) == "red"
    assert str(Style(None, "blue")) == ";blue"


@pytest.mark.parametrize("text", ["a;b;c;d", "purple", "red;;sparkly", "#12345"])
def test_a_bad_style_is_refused(text):
    with pytest.raises(SchemeError):
        parse_style(text, "truecolor")


def test_hex_needs_a_truecolor_scheme():
    assert parse_style("#3465a4;#D3D7CF", "truecolor") == Style("#3465A4", "#D3D7CF")
    with pytest.raises(SchemeError, match="ansi"):
        parse_style("#3465A4", "ansi")


def test_constants_are_used_as_dollar_names():
    s = parse(HEAD + '[constants]\ngrey = "black;lightgray"\nbar = "$grey;bold"\n'
              '[menu]\ntext = "$grey"\nitem-selected = "black;green"\nitem = "$bar"\n')
    assert s.style("menu", "text") == Style("black", "lightgray")
    assert s.style("menu", "item") == Style("black", "lightgray", frozenset({"bold"}))


def test_a_constant_must_be_defined_above_its_use():
    with pytest.raises(SchemeError, match=r"\$late"):
        parse(HEAD + '[constants]\na = "$late"\nlate = "red"\n')
    with pytest.raises(SchemeError, match=r"\$nope"):
        parse(HEAD + '[menu]\ntext = "$nope"\n')


def test_nothing_is_inherited_and_a_missing_key_is_the_terminals_own():
    s = parse(HEAD + '[core]\ntext = "white;blue"\n')
    assert s.style("core", "muted") == Style()
    assert s.style("dialog", "text") == Style()
    assert s.shadow_type("dialog") == "none"
    assert s.shadow_dim("dialog") == 50


def test_the_panel_table_is_a_shorthand_for_the_three_panels():
    s = parse(HEAD + '[panel]\nframe = "white"\ntext = "white;blue"\n[panel.details]\ntext = "black;green"\n')
    assert s.style("panel.sidebar", "frame") == Style("white")
    assert s.style("panel.packages", "text") == Style("white", "blue")
    assert s.style("panel.details", "text") == Style("black", "green")
    assert s.style("panel.details", "frame") == Style("white")


def test_without_the_panel_table_a_panel_has_only_what_it_says():
    s = parse(HEAD + '[panel.sidebar]\ntext = "white;blue"\n')
    assert "panel.packages" not in s.styles


def test_shadows():
    s = parse(HEAD + '[dialog]\nshadow-type = "drop"\nshadow = "lightgray;black"\n[menu]\nshadow-type = "dim"\n'
              'shadow-dim = 30\n')
    assert (s.shadow_type("dialog"), s.style("dialog", "shadow")) == ("drop", Style("lightgray", "black"))
    assert (s.shadow_type("menu"), s.shadow_dim("menu")) == ("dim", 30)
    for bad in ('shadow-type = "glow"', 'shadow-dim = 101', 'shadow-dim = "x"'):
        with pytest.raises(SchemeError):
            parse(HEAD + f"[dialog]\n{bad}\n")


def test_the_palette_gives_the_16_names_values_in_a_truecolor_scheme_only():
    head = HEAD.replace("ansi", "truecolor")
    s = parse(head + '[palette]\nblue = "#3465a4"\n')
    assert s.palette == {"blue": "#3465A4"}
    with pytest.raises(SchemeError):
        parse(HEAD + '[palette]\nblue = "#3465a4"\n')
    with pytest.raises(SchemeError, match="16"):
        parse(head + '[palette]\nteal = "#3465a4"\n')


@pytest.mark.parametrize("text, message", [
    ("", "scheme"),
    ('[scheme]\nformat = 2\nname = "T"\nkind = "ansi"\n', "format"),
    ('[scheme]\nformat = 1\nname = "T"\nkind = "mono"\n', "kind"),
    ('[scheme]\nformat = 1\nkind = "ansi"\n', "name"),
    ("[scheme\n", "TOML"),
])
def test_a_file_that_is_not_a_scheme_is_refused(text, message):
    with pytest.raises(SchemeError, match=message):
        parse(text)


def test_unknown_things_only_warn():
    s = parse(HEAD + 'colour = 1\n[glow]\nx = "red"\n[core]\nmuted = "red"\nsparkle = "red"\n[panel.rail]\nx = 1\n')
    assert s.style("core", "muted") == Style("red")
    assert any("glow" in w for w in s.warnings) and any("core.sparkle" in w for w in s.warnings)


def test_the_error_names_the_key():
    with pytest.raises(SchemeError, match=r"dialog\.muted"):
        parse(HEAD + '[dialog]\nmuted = "purple"\n')


def test_the_check_reports_a_text_with_no_colour_over_a_background_and_a_weak_contrast():
    s = parse(HEAD + '[dialog]\nnote = ";lightgray"\nmuted = "lightgray;white"\nkey = "black;lightgray"\n')
    notes = sc.check(s)
    assert any("dialog.note" in n and "no text colour" in n for n in notes)
    assert any("dialog.muted" in n and "contrast" in n for n in notes)
    assert not any("dialog.key" in n for n in notes)


def test_every_role_is_a_key_of_every_surface_that_draws_roles():
    for section in ("core", "bars", "panel.sidebar", "panel.packages", "panel.details", "dialog", "menu", "settings"):
        assert set(sc.ROLES) <= set(sc.SECTIONS[section]), section


def _builtin_text(name):
    return (sc.BUILTIN_DIR / f"{name}.toml").read_text(encoding="utf-8")


def test_the_builtin_turbo_files_parse_without_a_warning():
    for name in ("turbo", "turbo-tango"):
        assert sc.builtin(name).warnings == []


def test_turbo_tango_differs_from_turbo_in_its_name_its_kind_its_palette_and_what_a_16_colour_scheme_cannot_say():
    plain, tango = sc.builtin("turbo"), sc.builtin("turbo-tango")
    assert (plain.kind, tango.kind) == ("ansi", "truecolor")
    # the 16-colour one underlines the cursor of an unfocused list, dims the menu's keys and has no tints (a marked
    # row is a mark's colour) and dims a dialog's quiet text; the high-colour one has a grey cursor, whole keys, two
    # tints of its own and quiet text that is not dim
    differing = {key for sec in plain.styles for key, style in plain.styles[sec].items()
                 if tango.style(sec, key) != style}
    assert differing == {"cursor-blurred", "shortcut", "tint-marked", "tint-danger", "note"}
    assert set(plain.styles) == set(tango.styles) and plain.shadow_types == tango.shadow_types


def test_the_turbo_colours_are_the_files():
    from kram.tui.palette import TURBO_ANSI, TURBO_TANGO

    assert TURBO_ANSI["grey"] == "ansi_white" and TURBO_ANSI["dark-grey"] == "ansi_bright_black"
    assert TURBO_TANGO["blue"] == "#3465A4" and TURBO_TANGO["light-red"] == "#EF2929"
    assert len(TURBO_ANSI) == len(TURBO_TANGO) == 16


def test_the_css_of_turbo_has_every_placeholder_filled_and_both_turbo_files_say_the_same_css():
    from kram.tui.scheme_css import generate

    css = generate(sc.builtin("turbo"), "-kram-turbo")
    assert "<<" not in css and "ansi_default" not in css
    same = "-cursor-blurred", "role--shortcut", "-shortcut", "role--tint-", ".dialog .note"

    def compared(text):  # the rules the files say alike: a list's highlighted entry without the focus is cursor-blurred
        rows = text.split("\n")
        return [r for i, r in enumerate(rows) if not any(n in r for n in same)
                and not (i and rows[i - 1].endswith("> .option-list--option-highlighted {"))]
    assert compared(css) == compared(generate(sc.builtin("turbo-tango"), "-kram-turbo"))
    assert "role--shortcut { color: $tv-red; text-style: dim; }" in css
    assert "role--dialog-muted { color: $tv-dark-grey;" in css and "role--bar-badge { background: $tv-red;" in css
    assert "role--tint-marked { background: #6B8EB9; }" in generate(sc.builtin("turbo-tango"), "-kram-turbo")


def test_every_element_the_css_template_reads_is_a_key_of_its_section():
    import re

    from kram.tui.scheme_css import PANEL_TEMPLATE, ROLES_OF_THE_FRAME, TEMPLATE

    text = TEMPLATE + PANEL_TEMPLATE.replace("@", "sidebar") + ROLES_OF_THE_FRAME
    for path in set(re.findall(r"<<([a-z@.-]+)>>", text)) - {"cls", "panels", "roles", "dim"}:
        *section, key, part = path.split(".")
        assert part in ("fg", "bg", "ts") and key in sc.SECTIONS[".".join(section)], path


def test_each_panel_has_its_own_frame_title_and_body_in_the_css():
    from kram.tui.scheme_css import generate

    text = open(sc.BUILTIN_DIR / "turbo.toml", encoding="utf-8").read()
    text = text.replace("[panel]", "[panel.sidebar]\nframe = \"red\"\ntext = \"white;magenta\"\ntext-focus = \"white;cyan\"\n"
                        "title = \"red\"\ntitle-focus = \"red\"\ntitle-search = \"red\"\nframe-focus = \"red\"\n[panel]", 1)
    css = generate(parse(text), "-kram-turbo")
    sidebar = next(r for r in css.split("}") if "-kram-turbo .panel#sidebar {" in r)
    packages = next(r for r in css.split("}") if "-kram-turbo .panel#packages {" in r)
    assert "$tv-magenta" in sidebar and "$tv-red" in sidebar
    assert "$tv-blue" in packages and "$tv-magenta" not in packages
    assert ".panel#sidebar:focus-within { background: $tv-cyan" in css


# ---------------------------------------------------------------- the shadow

def _scheme(extra, kind="ansi"):
    return parse(HEAD.replace("ansi", kind) + extra)


def test_a_drop_shadow_has_the_style_of_the_file_and_none_and_a_truecolor_dim_have_none():
    from kram.tui.shadow import drop_style

    drop = _scheme('[dialog]\nshadow-type = "drop"\nshadow = "lightgray;black"\n')
    assert drop_style(drop, "dialog") is not None and drop_style(drop, "menu") is None
    assert drop_style(_scheme('[dialog]\nshadow-type = "none"\n'), "dialog") is None
    # a 16-colour scheme cannot blend: dim is a drop shadow there; a truecolor one dims the window instead
    assert drop_style(_scheme('[dialog]\nshadow-type = "dim"\nshadow = "lightgray;black"\n'), "dialog") is not None
    assert drop_style(_scheme('[dialog]\nshadow-type = "dim"\n', "truecolor"), "dialog") is None


def test_the_dimming_of_the_window_is_the_modal_screens_background():
    from kram.tui.scheme_css import generate

    def rule(extra, kind):
        css = generate(_scheme(extra, kind), "-x")
        return next(line for line in css.split("\n") if "ModalScreen" in line)

    assert "transparent" in rule('[dialog]\nshadow-type = "drop"\n', "ansi")
    assert "transparent" in rule('[dialog]\nshadow-type = "dim"\nshadow-dim = 30\n', "ansi")
    assert "$background 30%" in rule('[dialog]\nshadow-type = "dim"\nshadow-dim = 30\n', "truecolor")
    assert "$background 50%" in rule('[dialog]\nshadow-type = "dim"\n', "truecolor")  # the default
    assert "transparent" in rule('[dialog]\nshadow-type = "none"\n', "truecolor")


def test_the_shadow_is_two_columns_right_of_the_window_and_one_row_under_it():
    from rich.console import Console
    from rich.segment import Segment
    from rich.style import Style as RichStyle
    from textual.color import Color
    from textual.geometry import Region

    from kram.tui.shadow import ShadowedBackground

    class Rows:  # stands for the screen under the modal: 12 columns, 6 rows of text
        def __rich_console__(self, console, options):
            for _ in range(6):
                yield Segment("abcdefghijkl")
                yield Segment.line()

    class Under:
        _compositor = Rows()

    shadow = RichStyle(color="white", bgcolor="black")
    out = ShadowedBackground(Under(), Color(0, 0, 0, 0), Region(1, 1, 5, 3), shadow)
    console = Console(width=12, color_system="truecolor", force_terminal=True)
    rows = list(Segment.split_lines(out.__rich_console__(console, console.options)))
    shadowed = [[i for i, (ch, st) in enumerate(_cells(row)) if st.bgcolor is not None] for row in rows]
    assert shadowed[0] == shadowed[1] == []       # above the window and its top edge's row: nothing
    assert shadowed[2] == shadowed[3] == [6, 7]   # beside it, from the second row: its two columns to the right
    assert shadowed[4] == [3, 4, 5, 6, 7]         # under it: from the third column to the end of the right strip
    assert shadowed[5] == []
    assert "".join(ch for ch, _ in _cells(rows[4])) == "abcdefghijkl"  # the characters stay


def _cells(row):
    """The cells of a line: (character, style)."""
    from rich.style import Style as RichStyle

    return [(ch, segment.style or RichStyle()) for segment in row for ch in segment.text]


# ---------------------------------------------------------------- every scheme is a file

def test_every_scheme_of_settings_is_a_file_that_loads_without_warnings():
    from kram.app import preferences
    from kram.tui.palette import FILE_IDS, THEMES, builtin

    assert [name for name, _ in preferences.pref(preferences.TUI_SCHEME).choices] == [f"kram-{i}" for i in FILE_IDS]
    assert {theme.name for theme in THEMES} == {f"kram-{i}" for i in FILE_IDS}
    for file in FILE_IDS:
        scheme = builtin(file)
        assert scheme.warnings == [], file
        assert (f"kram-{file}" in preferences.TUI_ANSI_SCHEMES) == (scheme.kind == "ansi"), file
        assert scheme.dark == next(t for t in THEMES if t.name == f"kram-{file}").dark, file


def test_every_scheme_states_every_surface():
    from kram.tui.palette import FILE_IDS
    from kram.tui.scheme import ROLES
    from kram.tui.scheme import builtin as parse_file

    for file in FILE_IDS:
        scheme = parse_file(file)
        for section in ("core", "bars", "dialog", "menu", "settings", "panel.sidebar", "panel.packages", "panel.details"):
            for role in ROLES:
                assert role in scheme.styles[section], (file, section, role)
        for section in ("dialog", "menu", "settings"):
            assert scheme.shadow_type(section) != "none" or scheme.kind == "ansi", (file, section)


# ---------------------------------------------------------------- kram-tui --check-scheme

def test_check_scheme_refuses_a_wrong_file_and_lists_the_warnings_of_a_usable_one(tmp_path, capsys):
    from kram.tui.__main__ import main, parse_args
    from kram.tui.scheme import BUILTIN_DIR

    assert parse_args(["--check-scheme", "x.toml"]).check_scheme == "x.toml"
    wrong = tmp_path / "wrong.toml"
    wrong.write_text("[scheme]\nformat = 1\nname = \"W\"\nkind = \"ansi\"\n[core]\ntext = \"#112233\"\n")
    assert main(["--check-scheme", str(wrong)]) == 1
    assert capsys.readouterr().out.startswith("refused: wrong.toml: core.text")
    assert main(["--check-scheme", str(BUILTIN_DIR / "turbo.toml")]) == 0
    out = capsys.readouterr().out
    assert "controls.button-default: brightgreen on green" in out and "Turbo, ansi, " in out.splitlines()[-1]
    # a key that is a background only is not a text without colour
    assert main(["--check-scheme", str(BUILTIN_DIR / "ayu-dark.toml")]) == 0
    assert "core.surface" not in capsys.readouterr().out
