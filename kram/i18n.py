"""gettext setup. Source strings are English; translations live in po/<lang>.po.

The language follows the usual environment (LANGUAGE, LC_ALL, LC_MESSAGES, LANG). Importing this module
installs the translation, so module-level constants that call _() are already translated.

    from kram.i18n import _, ngettext
    _("Reload")
    ngettext("{n} package", "{n} packages", n).format(n=n)
"""
import gettext
import shutil
import subprocess
from pathlib import Path

DOMAIN = "kram"
_PACKAGE = Path(__file__).resolve().parent
_SOURCE_PO = _PACKAGE.parent / "po"          # present only when running from a source checkout
_LOCAL_LOCALEDIR = _PACKAGE / "locale"       # compiled .mo files for source checkouts (gitignored)


def _catalogs() -> list[tuple[Path, str]]:
    """A checkout's po/<lang>.po files with their domain: Kram's, and every update source's own (D17)."""
    found = [(po, DOMAIN) for po in _SOURCE_PO.glob("*.po")]
    for po_dir in (_PACKAGE / "sources").glob("*/po"):
        found += [(po, f"kram-source-{po_dir.parent.name}") for po in po_dir.glob("*.po")]
    return found


def _compile_source_translations() -> None:
    """Running from git: build missing/stale .mo files so translations work without a build step."""
    if not _SOURCE_PO.is_dir() or shutil.which("msgfmt") is None:
        return
    for po, domain in _catalogs():
        mo = _LOCAL_LOCALEDIR / po.stem / "LC_MESSAGES" / f"{domain}.mo"
        if mo.exists() and mo.stat().st_mtime >= po.stat().st_mtime:
            continue
        mo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["msgfmt", "--check", "-o", str(mo), str(po)], check=False, capture_output=True)


def domain_translation(domain: str) -> gettext.NullTranslations:
    """The catalog of `domain` in the user's language: a checkout's own first, then the system's."""
    for localedir in (_LOCAL_LOCALEDIR, None):  # None: the system default, /usr/share/locale
        t = gettext.translation(domain, localedir, fallback=True)
        if type(t) is not gettext.NullTranslations:  # found a catalog
            return t
    return gettext.NullTranslations()


_compile_source_translations()
translation = domain_translation(DOMAIN)
_ = translation.gettext
ngettext = translation.ngettext
pgettext = translation.pgettext  # pgettext(context, msg): same English word, different translations


def N_(message: str) -> str:
    """Mark a string for extraction without translating it here (translate it with _() where it is shown)."""
    return message


def language() -> str | None:
    """Language code of the active translation (e.g. "uk"), None for the English source strings."""
    info = translation.info() if type(translation) is not gettext.NullTranslations else {}
    lang = info.get("language")
    return lang or None
