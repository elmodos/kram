"""The version, app id and helper path are repeated in packaging files; keep them in sync."""
import re
import tomllib
import xml.etree.ElementTree as ET
from configparser import ConfigParser
from pathlib import Path

import kram

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def test_versions_match():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    spec = re.search(r"^%global base_version\s+(\S+)", (ROOT / "packaging/kram.spec").read_text(),
                     re.MULTILINE).group(1)
    metainfo = ET.parse(DATA / f"{kram.APP_ID}.metainfo.xml").find("releases/release").get("version")
    assert kram.__version__ == pyproject == spec == metainfo


def test_app_id_and_helper_path():
    desktop = ConfigParser(interpolation=None)
    desktop.optionxform = str
    desktop.read(DATA / f"{kram.APP_ID}.desktop", encoding="utf-8")
    assert desktop["Desktop Entry"]["Icon"] == kram.APP_ID
    # file managers offer "Open with Kram" for packages, which opens only the installer
    assert desktop["Desktop Entry"]["Exec"] == "kram %f"
    assert "application/x-rpm" in desktop["Desktop Entry"]["MimeType"].split(";")
    assert (DATA / f"{kram.APP_ID}.svg").exists()
    assert ET.parse(DATA / f"{kram.APP_ID}.metainfo.xml").find("id").text == kram.APP_ID

    action = ET.parse(DATA / f"{kram.APP_ID}.policy").find("action")
    assert action.get("id") == kram.POLKIT_HELPER_ACTION
    exec_path = action.find("annotate[@key='org.freedesktop.policykit.exec.path']").text
    assert exec_path == kram.INSTALLED_HELPER
    assert "%{_libexecdir}/kram-helper" in (ROOT / "packaging/kram.spec").read_text()
    assert kram.INSTALLED_HELPER == "/usr/libexec/kram-helper"


def _desktop_entry(name):
    desktop = ConfigParser(interpolation=None)
    desktop.optionxform = str
    desktop.read(DATA / name, encoding="utf-8")
    return desktop["Desktop Entry"]


def test_xfce_settings_entry():
    main = _desktop_entry(f"{kram.APP_ID}.desktop")
    xfce = _desktop_entry(f"{kram.APP_ID}.xfce-settings.desktop")
    # the Xfce Settings Manager shows an entry only with both categories; the section is System
    categories = xfce["Categories"].split(";")
    assert {"Settings", "X-XFCE-SettingsDialog", "X-XFCE-SystemSettings"} <= set(categories)
    # Settings would take Kram out of the System menus elsewhere (Plasma's System Tools excludes it)
    assert xfce["OnlyShowIn"] == "XFCE;"
    assert "MimeType" not in xfce and xfce["Exec"] == "kram"  # the main file opens .rpm files
    # labelled with the main entry's GenericName, in every language; the same icon and other translations
    labels = {k.replace("GenericName", "Name", 1): v for k, v in main.items() if k.startswith("GenericName")}
    assert {k: v for k, v in xfce.items() if k.split("[")[0] in ("Name", "GenericName")} == labels
    same = [k for k in main if k.split("[")[0] in ("Comment", "Keywords", "Icon")]
    assert {k: xfce.get(k) for k in same} == {k: main[k] for k in same}


def test_docs_list_every_translation():
    readme = (ROOT / "README.md").read_text()
    codes = sorted(p.stem for p in (ROOT / "po").glob("*.po"))
    assert f"translations-{len(codes) + 1}%20languages" in readme  # the badge, + English
    table = (ROOT / "docs" / "TRANSLATING.md").read_text()
    listed = sorted(re.findall(r"^\| [^|]+ \| [^|]+ \| `([a-zA-Z_]+)` \|", table, re.MULTILINE))
    assert listed == codes


def test_polkit_does_not_keep_the_authorization_for_the_session():
    # auth_admin_keep would let other processes of the user drive the helper (it runs root scriptlets) for minutes
    action = ET.parse(DATA / f"{kram.APP_ID}.policy").find("action")
    assert action.find("defaults/allow_active").text == "auth_admin"


def test_user_units_run_python_isolated():
    # a user unit's working directory is the home directory: without -I, a json.py there shadows the stdlib
    units = sorted((DATA / "systemd").glob("*.service"))
    assert units
    for unit in units:
        for line in unit.read_text().splitlines():
            if line.startswith("ExecStart=") and "python3" in line:
                assert " -I " in line, f"{unit.name}: {line}"


def test_every_source_has_a_package_with_its_manifest_and_program():
    # data/sources/<id>.toml: its own subpackage holds the manifest, the program at the manifest's exec path (run
    # isolated, see the user units above) and its module, which kram-common leaves out
    from kram.sources.manifest import load
    spec = (ROOT / "packaging/kram.spec").read_text()
    manifests = sorted((DATA / "sources").glob("*.toml"))
    assert manifests
    for path in manifests:
        manifest = load(path)
        assert manifest.package == f"kram-source-{manifest.id}"
        found = re.search(rf"^%files source-{manifest.id}(?: -f (\S+))?\n(.*?)(?=^%files |^%changelog)", spec,
                          re.MULTILINE | re.DOTALL)
        lang, files = found.groups()
        # its own catalog (D17), built from kram/sources/<id>/po/ and found by %find_lang
        assert manifest.gettext_domain == manifest.package
        assert lang == f"{manifest.gettext_domain}.lang"
        assert f"%find_lang {manifest.gettext_domain}\n" in spec
        assert str(manifest.exec) == f"/usr/libexec/kram/sources/{manifest.id}"
        assert f"%{{_libexecdir}}/kram/sources/{manifest.id}\n" in files
        assert f"%{{_datadir}}/kram/sources/{manifest.id}.toml\n" in files
        assert f"%{{python3_sitelib}}/kram/sources/{manifest.id}/\n" in files
        assert f"%exclude %{{python3_sitelib}}/kram/sources/{manifest.id}/\n" in spec
        assert f"%exclude %{{_datadir}}/kram/sources/{manifest.id}.toml\n" in spec
        program = re.search(rf"^cat > %{{buildroot}}%{{_libexecdir}}/kram/sources/{manifest.id} <<'SOURCE'\n(.*?)^SOURCE$",
                            spec, re.MULTILINE | re.DOTALL).group(1)
        assert program.startswith("#!%{python3} -I\n") and f"kram.sources.{manifest.id}." in program
        # kram-common recommends every source: where its program is installed (Flatpak), or always (AppImage)
        assert re.search(rf"^Recommends:     (?:\(kram-source-{manifest.id} if \S+\)|kram-source-{manifest.id})$",
                         spec, re.MULTILINE), manifest.id
