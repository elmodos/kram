#!/bin/bash
# The update sources' secrets against a real Secret Service (docs/SOURCES_PROTOCOL.md §4): libsecret through GObject
# introspection, in the kram-test:44 image with GNOME Keyring on a D-Bus session of the container's own, so that the
# tests never reach the user's keyring. The keyring is created and unlocked with a made-up password first.
# Usage: scripts/secrets_check.sh
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
exec podman run --rm -v "$src:/src:z" -v kram-dnf-cache-44:/var/cache/libdnf5:Z -w /src localhost/kram-test:44 bash -c '
    set -euo pipefail
    dnf5 -q -y install libsecret gnome-keyring dbus-daemon >/dev/null 2>&1 \
        || { echo "libsecret, gnome-keyring, dbus-daemon: install failed"; exit 1; }
    # as a user: as root in a rootless container, the daemon cannot drop the capabilities it was given, and aborts
    useradd -m tester
    runuser -u tester -- dbus-run-session -- bash -euo pipefail -c "
        echo -n made-up-password | gnome-keyring-daemon --unlock --components=secrets --daemonize >/dev/null
        KRAM_SECRET_SERVICE_TEST=1 python3 -B -m pytest -q -p no:cacheprovider -rs tests/test_sources_secrets.py
    "
    echo "SECRET SERVICE CHECK PASSED"'
