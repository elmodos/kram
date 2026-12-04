#!/bin/bash
# The Flatpak source against a local repository (docs/UPDATE_SOURCES.md S10), in a throwaway container of the
# kram-test:44 image with flatpak added for the run (the image itself is not changed): tests/test_source_flatpak.py
# with KRAM_FLATPAK_CONTAINER=1, which builds a repository with an app and its runtimes, then checks, updates and
# cleans up the container's user installation. Nothing reaches Flathub or this computer's Flatpaks.
#
# Usage: scripts/flatpak_check.sh [pytest arguments]
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
podman run --rm -v "$src:/src:z" -w /src -e KRAM_FLATPAK_CONTAINER=1 localhost/kram-test:44 bash -c '
    dnf5 -q -y install flatpak flatpak-libs python3-gobject >/dev/null 2>&1
    python3 -m pytest -q -p no:cacheprovider tests/test_source_flatpak.py "$@"' bash "$@"
