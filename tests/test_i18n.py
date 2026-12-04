"""Translation catalogs stay in sync with the code and compile cleanly."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from kram.app.parity import Feature

ROOT = Path(__file__).resolve().parent.parent
PO_DIR = ROOT / "po"
# the in-tree update sources: each has its own catalog in kram/sources/<id>/po/ (docs/UPDATE_SOURCES.md D17)
SOURCES = sorted(p.stem for p in (ROOT / "data" / "sources").glob("*.toml"))
SOURCE_POS = sorted((ROOT / "kram" / "sources").glob("*/po/*.po"))

pytestmark = pytest.mark.skipif(shutil.which("xgettext") is None, reason="gettext tools not installed")


def msgids(pot_text: str) -> set[str]:
    """msgid (with context) of every entry, joined across continuation lines."""
    ids, cur, ctx = set(), None, ""
    for line in pot_text.splitlines() + [""]:
        if line.startswith("msgctxt "):
            ctx, cur = line[8:], "ctx"
        elif line.startswith("msgid "):
            cur, mid = "id", line[6:]
        elif line.startswith('"') and cur == "id":
            mid += line
        elif line.startswith('"') and cur == "ctx":
            ctx += line
        elif cur == "id":
            ids.add(ctx + "\x04" + mid)
            cur, ctx = None, ""
    ids.discard('\x04""')
    return ids


def own_domain(path: Path) -> bool:
    """kram/sources/<id>/: an update source's program, translated in its own domain (scripts/i18n.sh)."""
    return path.parts[:2] == ("kram", "sources") and len(path.parts) > 3


@pytest.mark.feature(Feature.TRANSLATIONS_CATALOGS, front="qt")
def test_pot_is_up_to_date(tmp_path):
    fresh = tmp_path / "kram.pot"
    sources = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "kram").rglob("*.py")
                     if "helper" not in p.parts and not own_domain(p.relative_to(ROOT)))
    subprocess.run(["xgettext", "--language=Python", "--from-code=UTF-8", "--keyword=_", "--keyword=N_",
                    "--keyword=ngettext:1,2", "--keyword=pgettext:1c,2", "-o", str(fresh), *sources],
                   cwd=ROOT, check=True)
    assert msgids(fresh.read_text()) == msgids((PO_DIR / "kram.pot").read_text()), \
        "po/kram.pot is stale: run scripts/i18n.sh update"


@pytest.mark.feature(Feature.TRANSLATIONS_CATALOGS, front="gtk")
@pytest.mark.feature(Feature.TRANSLATIONS_CATALOGS, front="tui")  # one catalog for every front end
@pytest.mark.parametrize("po", sorted(PO_DIR.glob("*.po")) + SOURCE_POS, ids=lambda p: str(p.relative_to(ROOT)))
def test_po_compiles_and_is_complete(po):
    out = subprocess.run(["msgfmt", "--check", "--statistics", "-o", "/dev/null", str(po)],
                         capture_output=True, text=True, env={"LC_ALL": "C"}, check=False)
    assert out.returncode == 0, out.stderr
    assert "untranslated" not in out.stderr and "fuzzy" not in out.stderr, out.stderr


@pytest.mark.parametrize("po", sorted(PO_DIR.glob("*.po")) + SOURCE_POS, ids=lambda p: str(p.relative_to(ROOT)))
def test_placeholders_match(po):
    """str.format placeholders in a translation must be the ones in the source, or .format() raises."""
    import polib_lite

    for entry in polib_lite.entries(po.read_text()):
        source = set(re.findall(r"\{(\w+)[^}]*\}", entry["msgid"] + entry.get("msgid_plural", "")))
        for msgstr in entry["msgstr"]:
            if msgstr:
                assert set(re.findall(r"\{(\w+)[^}]*\}", msgstr)) <= source, (entry["msgid"], msgstr)


@pytest.mark.parametrize("source", SOURCES)
def test_source_pot_is_up_to_date(source, tmp_path):
    """The program's strings and the manifest's texts, as scripts/source_pot.py extracts them."""
    fresh = tmp_path / "fresh.pot"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "source_pot.py"), source, str(fresh)], check=True)
    pot = ROOT / "kram" / "sources" / source / "po" / f"kram-source-{source}.pot"
    assert pot.exists() and msgids(fresh.read_text()) == msgids(pot.read_text()), \
        f"{pot.relative_to(ROOT)} is stale: run scripts/i18n.sh update"


@pytest.mark.parametrize("source", SOURCES)
def test_source_has_kram_languages(source):
    languages = sorted(p.stem for p in PO_DIR.glob("*.po"))
    assert sorted(p.stem for p in (ROOT / "kram" / "sources" / source / "po").glob("*.po")) == languages


@pytest.mark.parametrize("po", SOURCE_POS, ids=lambda p: str(p.relative_to(ROOT)))
def test_source_plural_forms_are_kram_ones(po):
    """msginit does not know every language's plurals: a source's catalog has the ones of Kram's, checked by hand."""
    def plurals(path: Path) -> str:
        return re.search(r"Plural-Forms: ([^\\]*)", path.read_text().replace('"\n"', "")).group(1)
    assert plurals(po) == plurals(PO_DIR / po.name)
