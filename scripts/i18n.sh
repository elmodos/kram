#!/bin/bash
# Translation maintenance (gettext). Source strings are English, in the Python code.
#   scripts/i18n.sh pot          extract strings into po/kram.pot and every source's template
#   scripts/i18n.sh update       pot + merge the templates into every catalog (a source gets Kram's languages)
#   scripts/i18n.sh new LANG     start po/LANG.po (and each source's LANG.po) from the templates
#   scripts/i18n.sh check        compile every catalog with checks (no output files)
# Kram's catalogs are po/<lang>.po; every in-tree update source has its own domain, kram-source-<id>, in
# kram/sources/<id>/po/ (its program's strings and its manifest's texts, scripts/source_pot.py).
# Running from a checkout compiles them all into kram/locale automatically (see kram/i18n.py).
set -euo pipefail
cd "$(dirname "$0")/.."

pot() {
    # kram/sources/<id>/: a source's own program, translated in its own domain (kram-source-<id>), not Kram's
    find kram -name '*.py' -not -path '*/helper/*' -not -path 'kram/sources/*/*' | sort | xargs xgettext \
        --language=Python --from-code=UTF-8 --add-comments=TRANSLATORS \
        --keyword=_ --keyword=N_ --keyword=ngettext:1,2 --keyword=pgettext:1c,2 \
        --package-name=kram --msgid-bugs-address=https://github.com/elmodos/kram/issues \
        --sort-by-file -o po/kram.pot
    echo "po/kram.pot: $(grep -c '^msgid ' po/kram.pot) strings"
    for dir in $(source_dirs); do
        mkdir -p "$dir/po"
        scripts/source_pot.py "$(basename "$dir")" "$dir/po/$(domain "$dir").pot"
        echo "$dir/po/$(domain "$dir").pot: $(grep -c '^msgid ' "$dir/po/$(domain "$dir").pot") strings"
    done
}

# the in-tree update sources: kram/sources/<id>/ with a manifest data/sources/<id>.toml
source_dirs() {
    for manifest in data/sources/*.toml; do
        echo "kram/sources/$(basename "$manifest" .toml)"
    done
}

domain() { echo "kram-source-$(basename "$1")"; }

# every catalog: po/<lang>.po and kram/sources/<id>/po/<lang>.po
catalogs() { ls po/*.po kram/sources/*/po/*.po 2>/dev/null; }

# the Plural-Forms of catalog $1 (Kram's, checked by hand) in catalog $2: msginit does not know every language
same_plurals() {
    [ -f "$1" ] || return 0
    python3 - "$1" "$2" <<'PY'
import re, sys
from pathlib import Path
field = re.compile(r'"Plural-Forms: [^"]*(?:\\n"|"\n"[^"]*\\n")', re.S)
want = field.search(Path(sys.argv[1]).read_text(encoding="utf-8")).group(0)
target = Path(sys.argv[2])
target.write_text(field.sub(lambda _m: want, target.read_text(encoding="utf-8"), count=1), encoding="utf-8")
PY
}

# merge template $1 into catalog $2, or start it in the catalog's language
merge() {
    if [ -f "$2" ]; then
        msgmerge --quiet --update --backup=none --previous "$2" "$1"
    else
        msginit --no-translator --locale="$(basename "$2" .po)" --input="$1" --output-file="$2"
        same_plurals "po/$(basename "$2")" "$2"
    fi
    echo "$2: $(msgfmt --statistics -o /dev/null "$2" 2>&1)"
}

case "${1:-}" in
    pot) pot ;;
    update)
        pot
        for po in po/*.po; do
            merge po/kram.pot "$po"
        done
        for dir in $(source_dirs); do
            for po in po/*.po; do  # Kram's languages
                merge "$dir/po/$(domain "$dir").pot" "$dir/po/$(basename "$po")"
            done
        done ;;
    new)
        lang=${2:?usage: $0 new LANG}
        pot
        msginit --no-translator --locale="$lang" --input=po/kram.pot --output-file="po/$lang.po"
        for dir in $(source_dirs); do
            merge "$dir/po/$(domain "$dir").pot" "$dir/po/$lang.po"
        done ;;
    check)
        for po in $(catalogs); do
            echo -n "$po: "
            msgfmt --check --statistics -o /dev/null "$po"
        done ;;
    *) sed -n '2,9p' "$0"; exit 2 ;;
esac
