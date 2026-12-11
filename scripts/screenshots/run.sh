#!/bin/bash
# Native screenshots, without touching the host's desktop: the Qt front end in KWin with the default Breeze look and the
# GTK one in GNOME Shell, both at scale 2, with the same packages (one Fedora image holds both desktops). Kram runs from
# this checkout, as a normal user, in English. The captures replace docs/screenshots/qt/ and docs/screenshots/gtk/.
# Usage: scripts/screenshots/run.sh [qt|gtk|both] [scene ...]   (scenes: SCENES in driver.py; none: all)
# Needs rootless podman and /dev/dri. The first run builds the image (a few minutes, ~2 GB).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/../.." && pwd)
image=kram-shots:45
which=${1:-both}
shift || true
case $which in qt) sessions=(kwin) ;; gtk) sessions=(gnome) ;; both) sessions=(kwin gnome) ;;
    *) echo "usage: $0 [qt|gtk|both] [scene ...]" >&2; exit 2 ;; esac

podman build -q -t "$image" -f "$here/Containerfile" "$here" >/dev/null
out=$(mktemp -d)
chmod 777 "$out"  # written by the container's demo user

run() {
    # seccomp: glycin, which writes GNOME Shell's PNGs, runs its loaders in bubblewrap
    podman run --rm --device /dev/dri --security-opt seccomp=unconfined --security-opt label=disable \
        -e SCENES="$*" -v "$src:/src:ro" -v "$here:/shots:ro" -v "$out:/out" "$image" "/shots/$session.sh" \
        >"$out/$session-run.log" 2>&1
}
pids=()
for session in "${sessions[@]}"; do
    run "$@" &
    pids+=($!)
done
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done

count=0
for tk in qt gtk; do
    for f in "$out"/*-"$tk".png; do
        [ -s "$f" ] || continue
        mkdir -p "$src/docs/screenshots/$tk"
        cp "$f" "$src/docs/screenshots/$tk/$(basename "$f" "-$tk.png").png"
        count=$((count + 1))
    done
done
echo "$count screenshots in docs/screenshots/{qt,gtk}/"
# the AppStream metainfo links these by URL on main (Discover and GNOME Software show them): same names, new pictures
for name in main apply-preview copr install-file; do
    if [ -s "$out/$name-qt.png" ]; then cp "$out/$name-qt.png" "$src/docs/screenshots/$name.png"; fi
done
if [ "$failed" = 1 ] || grep -q -E 'Traceback|ERROR' "$out"/driver-*.log 2>/dev/null; then
    echo "something failed: the logs are in $out" >&2
    exit 1
fi
rm -rf "$out"
