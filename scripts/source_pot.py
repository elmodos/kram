#!/usr/bin/python3
"""The template of an in-tree update source's own catalog (docs/UPDATE_SOURCES.md D17): the strings of its program
(kram/sources/<id>/) and the texts of its manifest (data/sources/<id>.toml) that Kram shows through gettext_domain.

    scripts/source_pot.py flatpak kram/sources/flatpak/po/kram-source-flatpak.pot

Called by scripts/i18n.sh, and by tests/test_i18n.py to see whether the template is current.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kram.sources.manifest import load  # noqa: E402

HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n'
KEYWORDS = ["--keyword=_", "--keyword=N_", "--keyword=ngettext:1,2", "--keyword=pgettext:1c,2"]


def po_string(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def manifest_entries(ident: str) -> str:
    """The manifest's texts as PO entries, each with the line it is on."""
    path = ROOT / "data" / "sources" / f"{ident}.toml"
    lines = path.read_text(encoding="utf-8").splitlines()
    entries = []
    for text in load(path).texts():
        line = next((n for n, line in enumerate(lines, 1) if po_string(text) in line), 0)
        entries.append(f"#: {path.relative_to(ROOT)}:{line}\nmsgid {po_string(text)}\nmsgstr \"\"\n")
    return HEADER + "\n" + "\n".join(entries)


def main(ident: str, out: Path) -> None:
    program = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "kram" / "sources" / ident).rglob("*.py"))
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "manifest.po"
        manifest.write_text(manifest_entries(ident), encoding="utf-8")
        # no --language: the .py files are Python, the manifest's entries PO (their references are kept)
        subprocess.run(["xgettext", "--from-code=UTF-8", "--add-comments=TRANSLATORS", *KEYWORDS,
                        f"--package-name=kram-source-{ident}",
                        "--msgid-bugs-address=https://github.com/elmodos/kram/issues",
                        "-o", str(out.resolve()), *program, str(manifest)], cwd=ROOT, check=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], Path(sys.argv[2]))
