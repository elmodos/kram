#!/bin/bash
# In the container, as root: start KWin without a display, as the demo user, and run kwin-session.sh in it.
exec runuser -u demo -- env LANG=C.UTF-8 LANGUAGE=en XDG_RUNTIME_DIR=/tmp/xdg-demo SCENES="$SCENES" \
    RPM="$(ls /rpms/*.rpm | head -1)" bash -c 'mkdir -m700 -p "$XDG_RUNTIME_DIR"
    exec dbus-run-session -- kwin_wayland --virtual --no-lockscreen --width 3200 --height 2100 \
        --exit-with-session /shots/kwin-session.sh'
