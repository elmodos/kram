#!/bin/bash
# The test run of .github/workflows/tests.yml, as root in a Fedora container: install what the tests need, then ruff,
# the parity check and the whole suite. The same locally, on any release:
#   podman run --rm -v "$PWD:/src:Z" -w /src registry.fedoraproject.org/fedora:44 bash scripts/ci_tests.sh
set -euo pipefail

echo "### Fedora $(rpm -E %fedora), packages"
# what tests/ imports and calls: libdnf5 and rpm, the front ends' toolkits (GTK through its broadway display server,
# in gtk4; Textual for the terminal one), gettext for the catalogs, the desktop file and AppStream checkers,
# squashfs-tools and openssl for the AppImage source's images and its local HTTPS server
dnf5 -y -q install python3-libdnf5 python3-rpm python3-pytest python3-pyside6 python3-gobject gtk4 libadwaita \
    python3-textual gettext libglvnd-egl fontconfig desktop-file-utils libappstream-glib ruff squashfs-tools openssl >/dev/null
rpm -q --qf '%{name}-%{version}\n' python3 python3-libdnf5 python3-pyside6 python3-textual gtk4 libadwaita ruff

echo "### the modules the tests would otherwise skip"
# tests/ skip a module that is missing (pytest.importorskip): here that would hide a whole front end
python3 - <<'EOF'
import libdnf5, rpm, textual  # noqa: F401
from PySide6 import QtCore, QtWidgets  # noqa: F401
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402
assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 7), "libadwaita >= 1.7 (Adw.ToggleGroup)"
print("libdnf5, rpm, Textual, PySide6, GTK 4 and libadwaita", f"{Adw.get_major_version()}.{Adw.get_minor_version()}")
EOF

export QT_QPA_PLATFORM=offscreen
echo "### ruff"
ruff check .
echo "### feature parity (docs/PARITY.md)"
python3 -m pytest -q tests/test_parity.py
# the terminal front end's tests in a process of their own: on Python 3.15 with PySide6 6.11 imported in the same
# process, Textual's workers fail ("'lazy_import' object is not callable"). kram-tui never imports PySide6
echo "### pytest, without the terminal front end"
python3 -m pytest -q -rfs --ignore-glob='*/test_tui*.py'
echo "### pytest, the terminal front end"
python3 -m pytest -q -rfs tests/test_tui*.py
