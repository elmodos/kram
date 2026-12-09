#!/bin/bash
# Build the RPMs the way COPR does (.copr/Makefile → SRPM → rpmbuild) in a throwaway Fedora container, install
# them and check the installed layout: kram-common with kram-qt first, then kram-gtk in place of kram-qt, then
# kram-tui next to it.
# Uncommitted changes are included.
# Usage: scripts/rpm_check.sh [release, default 44] [directory to copy the built SRPM and RPM to]
set -euo pipefail
release=${1:-44}
src=$(cd "$(dirname "$0")/.." && pwd)
out=()
if [ -n "${2:-}" ]; then
    mkdir -p "$2"
    out=(-v "$(cd "$2" && pwd):/out:Z")
fi
# downloaded packages are kept in a podman volume between runs (podman volume rm kram-dnf-cache-<release>)
exec podman run --rm "${out[@]}" -v "$src:/src:ro,Z" -v "kram-dnf-cache-$release:/var/cache/libdnf5:Z" \
        "registry.fedoraproject.org/fedora:$release" bash -euo pipefail -c '
    echo keepcache=True >> /etc/dnf/dnf.conf
    dnf5 -q -y install rpm-build make git-core "dnf5-command(builddep)" libxml2 >/dev/null 2>&1
    cp -a /src /build && cd /build
    git config --global user.email check@localhost && git config --global user.name check
    if [ -n "$(git status --porcelain)" ]; then git add -A && git commit -qm "uncommitted changes"; fi
    echo "### SRPM"
    make -s -f .copr/Makefile srpm outdir=/out
    srpm=$(ls /out/*.src.rpm) && echo "$srpm"
    echo "### build (with %check: desktop-file-validate, appstream-util, pytest incl. the GTK tests)"
    dnf5 -q -y builddep "$srpm" >/dev/null 2>&1
    # %generate_buildrequires: let rpmbuild list the dynamic BuildRequires, install them, then build
    rpmbuild -rr "$srpm" --define "_srcrpmdir /out/br" >/dev/null 2>&1 || true
    dnf5 -q -y builddep /out/br/*.buildreqs.nosrc.rpm >/dev/null 2>&1
    if ! rpmbuild --rebuild "$srpm" --define "_rpmdir /out" >/tmp/build.log 2>&1; then
        tail -60 /tmp/build.log; exit 1
    fi
    grep -E "^(warning|E:|W:)|passed|failed|validated" /tmp/build.log || true
    ls /out/noarch/kram-*.noarch.rpm
    common=$(ls /out/noarch/kram-common-*.noarch.rpm)
    echo "### install kram-common and kram-qt"
    rm -f /etc/rpm/macros.image-language-conf  # the container image skips translations (%_install_langs)
    # a local repository, so that dnf resolves kram, kram-qt and kram-gtk by name
    dnf5 -q -y install createrepo_c >/dev/null 2>&1
    mkdir /repo && cp /out/noarch/kram-*.noarch.rpm /repo/ && createrepo_c -q /repo
    printf "[kram-local]\nname=kram local\nbaseurl=file:///repo\ngpgcheck=0\n" > /etc/yum.repos.d/kram-local.repo
    dnf5 -q -y install kram >/dev/null 2>&1  # kram-qt provides kram
    rpm -qa "kram*" | sort
    # only kram-tui carries the terminal front end
    if rpm -ql kram-common kram-qt | grep "/kram/tui"; then echo "kram-common or kram-qt carries the terminal front end"; exit 1; fi
    rpm -ql kram-common kram-qt | grep -v "site-packages/kram/.*\.py$\|__pycache__"
    head -1 /usr/libexec/kram-helper
    launcher() {  # $1 = qt or gtk: /usr/bin/kram is the alternatives link to its launcher
        [ "$(readlink -f /usr/bin/kram)" = "/usr/libexec/kram/kram-$1" ] || { ls -l /usr/bin/kram; exit 1; }
        echo "/usr/bin/kram → $(readlink -f /usr/bin/kram): $(grep -m1 "^from kram" /usr/bin/kram)"
    }
    launcher qt
    python3 -c "import kram.qt.__main__"
    echo "### installed helper (as root)"
    printf "%s\n" "{\"op\":\"ping\"}" "{\"op\":\"quit\"}" | /usr/libexec/kram-helper | head -1
    echo "### local_install (as root, files of a normal user)"
    dnf5 -q download --destdir /tmp/dl hello >/dev/null 2>&1
    python3 /build/scripts/check_local_install.py "$common" /tmp/dl/hello-*.rpm
    echo "### the installer: upgrade, downgrade, kernel-like, newer in a repository (test packages)"
    (cd / && python3 /build/scripts/check_local_versions.py)
    echo "### the GUI uses the installed helper and translations"
    cd /  # not /build: that is a source checkout, and python3 -c would import kram from it
    QT_QPA_PLATFORM=offscreen LANGUAGE=uk python3 -c "
from kram.ipc.client import HelperClient, _installed
from kram.i18n import _
import kram
assert _installed(), kram.__file__
from kram.core import releases
assert releases.load()[0].version == kram.__version__  # the release notes come from the installed metainfo
print(kram.__file__, HelperClient(lambda _f: None)._command(), _(\"Reload\"))
"
    xmllint --noout --dtdvalid /usr/share/polkit-1/policyconfig-1.dtd /usr/share/polkit-1/actions/io.github.elmodos.Kram.policy 2>/dev/null \
        && echo "policy: valid" || echo "policy: xmllint/dtd not available, skipped"
    echo "### kram-gtk in place of kram-qt"
    dnf5 -q -y swap kram-qt kram-gtk >/dev/null 2>&1
    rpm -qa "kram*" | sort
    launcher gtk
    python3 -c "import kram.gtk.app"
    # software centres install kram-qt: only it has the AppStream metainfo; What is New reads the copy in kram-common
    if [ -e /usr/share/metainfo/io.github.elmodos.Kram.metainfo.xml ]; then echo "kram-gtk has AppStream metainfo"; exit 1; fi
    python3 -c "
import kram
from kram.core import releases
assert releases.load()[0].version == kram.__version__
print(\"release notes without kram-qt:\", releases.load()[0].version)
"
    echo "### kram-tui next to kram-gtk"
    dnf5 -q -y install kram-tui >/dev/null 2>&1
    rpm -qa "kram*" | sort
    rpm -ql kram-tui | grep -v "site-packages/kram/tui/.*\.py$\|__pycache__"
    launcher gtk  # kram-tui is not an alternative for /usr/bin/kram
    head -1 /usr/bin/kram-tui
    [ "$(kram-tui --version)" = "kram-tui $(python3 -c "import kram; print(kram.__version__)")" ] || { kram-tui --version; exit 1; }
    kram-tui --version
    LANGUAGE=uk kram-tui --help | sed -n 1,2p
    python3 -c "import kram.tui.app, kram.tui.installer"
    rpm -ql kram-tui | grep -q "/man1/kram-tui\.1" || { echo "kram-tui has no man page"; exit 1; }
    echo "### kram-source-flatpak: installed, it answers and passes the conformance test (read only)"
    dnf5 -q -y install kram-source-flatpak >/dev/null 2>&1
    rpm -ql kram-source-flatpak | grep -v "site-packages/kram/sources/flatpak/.*\.py$\|__pycache__"
    if rpm -ql kram-common | grep "/sources/flatpak"; then echo "kram-common carries the Flatpak source"; exit 1; fi
    head -1 /usr/libexec/kram/sources/flatpak
    python3 -m kram.sources.conformance /usr/share/kram/sources/flatpak.toml
    # its own catalogs (D17), in its package and in the languages of Kram, which translates the manifest with them
    if rpm -ql kram-source-flatpak | grep "\.pot\?$"; then echo "kram-source-flatpak carries .po files"; exit 1; fi
    [ "$(rpm -qf --qf "%{NAME}" /usr/share/locale/uk/LC_MESSAGES/kram-source-flatpak.mo)" = kram-source-flatpak ] \
        || { echo "kram-source-flatpak.mo is not in kram-source-flatpak"; exit 1; }
    [ "$(ls /usr/share/locale/*/LC_MESSAGES/kram-source-flatpak.mo | wc -l)" = "$(ls /usr/share/locale/*/LC_MESSAGES/kram.mo | wc -l)" ] \
        || { echo "kram-source-flatpak lacks a language of Kram"; exit 1; }
    LANGUAGE=uk python3 -I -c "import sys; from pathlib import Path; from kram.sources.manifest import load; print(load(Path(sys.argv[1])).translate(sys.argv[2]))" \
        /usr/share/kram/sources/flatpak.toml Branch | tee /dev/stderr | grep -qvx Branch \
        || { echo "the Flatpak manifest is not translated"; exit 1; }
    echo "### kram-source-appimage: installed with its index and catalogs, it answers the conformance test (read only)"
    rpm -q kram-source-appimage >/dev/null || { echo "kram did not bring kram-source-appimage (Recommends)"; exit 1; }
    rpm -ql kram-source-appimage | grep -v "site-packages/kram/sources/appimage/.*\.py$\|__pycache__"
    if rpm -ql kram-common | grep "/sources/appimage"; then echo "kram-common carries the AppImage source"; exit 1; fi
    rpm -q --requires kram-source-appimage | grep -q "^squashfs-tools" || { echo "kram-source-appimage lacks squashfs-tools"; exit 1; }
    head -1 /usr/libexec/kram/sources/appimage
    python3 -I -c "from kram.sources.appimage import index; i = index.read(index.SHIPPED); assert i, index.SHIPPED; print(index.SHIPPED, len(i.apps), \"apps, built\", i.built)"
    python3 -m kram.sources.conformance /usr/share/kram/sources/appimage.toml
    if rpm -ql kram-source-appimage | grep "\.pot\?$"; then echo "kram-source-appimage carries .po files"; exit 1; fi
    [ "$(ls /usr/share/locale/*/LC_MESSAGES/kram-source-appimage.mo | wc -l)" = "$(ls /usr/share/locale/*/LC_MESSAGES/kram.mo | wc -l)" ] \
        || { echo "kram-source-appimage lacks a language of Kram"; exit 1; }
    LANGUAGE=uk python3 -I -c "import sys; from pathlib import Path; from kram.sources.manifest import load; print(load(Path(sys.argv[1])).translate(sys.argv[2]))" \
        /usr/share/kram/sources/appimage.toml Folders | tee /dev/stderr | grep -qvx Folders \
        || { echo "the AppImage manifest is not translated"; exit 1; }
    echo "### what each front end pulls in"
    deps() { dnf5 -q repoquery --requires --resolve --recursive "$1" 2>/dev/null; }
    if deps kram-gtk | grep -iE "pyside|qt6-qtbase"; then echo "kram-gtk pulls in Qt"; exit 1; fi
    if deps kram-qt | grep -E "^(gtk4|libadwaita)-[0-9]"; then echo "kram-qt pulls in GTK 4"; exit 1; fi
    if deps kram-tui | grep -iE "pyside|qt6-qtbase|^(gtk4|libadwaita)-[0-9]"; then echo "kram-tui pulls in a GUI toolkit"; exit 1; fi
    if rpm -q --requires kram-common kram-tui | grep -E "hicolor|kram-icons"; then echo "kram-tui pulls in icons"; exit 1; fi
    dnf5 -q repoquery --requires kram-qt | grep -q "^kram-icons = " || { echo "kram-qt lacks kram-icons"; exit 1; }
    rpm -q --requires kram-gtk | grep -q "^kram-icons = " || { echo "kram-gtk lacks kram-icons"; exit 1; }
    echo "kram-gtk: no Qt; kram-qt: no GTK 4 / libadwaita; kram-tui: neither"
    echo "ALL CHECKS PASSED"
'
