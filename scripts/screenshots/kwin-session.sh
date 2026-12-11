#!/bin/bash
# Inside KWin: scale 2, then the Qt front end walks through the scenes.
export QT_QPA_PLATFORM=wayland XDG_CURRENT_DESKTOP=KDE KDE_FULL_SESSION=true KDE_SESSION_VERSION=6
kscreen-doctor output.1.scale.2 >/out/kscreen.log 2>&1
# shellcheck disable=SC2086 # SCENES: a list of names
cd /tmp && timeout 600 python3 /shots/driver.py qt $SCENES >/out/kram-qt.log 2>&1
