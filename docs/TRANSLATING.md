# Translating Kram

Kram follows the desktop's language setting. To try a language without changing the desktop:
`LANGUAGE=de python3 -m kram.qt`.

| Language | | Code | Status |
|---|---|---|---|
| Čeština | Czech | `cs` | needs review |
| Deutsch | German | `de` | needs review |
| English | English | — | source |
| Español | Spanish | `es` | needs review |
| Français | French | `fr` | needs review |
| Italiano | Italian | `it` | needs review |
| 日本語 | Japanese | `ja` | needs review |
| 한국어 | Korean | `ko` | needs review |
| Polski | Polish | `pl` | needs review |
| Português (Brasil) | Portuguese (Brazil) | `pt_BR` | needs review |
| Svenska | Swedish | `sv` | needs review |
| Українська | Ukrainian | `uk` | reviewed |
| 简体中文 | Chinese (Simplified) | `zh_CN` | needs review |

"Needs review" means a complete first pass not yet checked by a native speaker. If something reads oddly in
your language, please fix it in `po/<code>.po` and open a pull request, or just open an issue quoting the
string and a better wording. New languages are welcome too.

### Update sources

Each update source (Flatpak, in [Other updates](guide/other-updates.md)) has a catalog of its own, apart from
Kram's: `kram/sources/<id>/po/<code>.po`, the gettext domain `kram-source-<id>`. It holds the source's messages and
the texts of its manifest `data/sources/<id>.toml` (its name, description, column and setting titles). Its
languages are Kram's. These catalogs are newer than Kram's: all of them, Ukrainian too, need review.

## For developers

User-visible strings are English in the code and translated with gettext:

```python
from kram.i18n import _, ngettext, pgettext, N_

_("Reload")
ngettext("{n} package", "{n} packages", n).format(n=n)   # plurals
pgettext("package status", "Installed")                   # same English word, different translations
```

Use named `{placeholders}` with `.format()`, never f-strings inside `_()`.

- Update the template and all catalogs after changing strings: `scripts/i18n.sh update`
- An update source's program translates its own messages from its own domain, and Kram translates its manifest's
  texts with it: `kram.i18n.domain_translation("kram-source-<id>")` (a checkout's `kram/locale` first, then
  `/usr/share/locale`). `scripts/i18n.sh` extracts both into `kram/sources/<id>/po/kram-source-<id>.pot`
  (`scripts/source_pot.py`); Kram's own template leaves `kram/sources/<id>/` out.
- Start a new language: `scripts/i18n.sh new <lang>` (e.g. `nl`, `zh_TW`), then translate `po/<lang>.po` and each
  source's `kram/sources/<id>/po/<lang>.po`;
  also add the language to `data/` (`GenericName`/`Comment`/`Keywords` in both `.desktop` files, the metainfo
  `summary` and the polkit `description`/`message`)
- Validate: `scripts/i18n.sh check` (the test suite also checks that the template is current, catalogs
  are complete, and placeholders match)
