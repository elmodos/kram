#!/bin/bash
# In the container, as root: a system bus with a stand-in for logind (GNOME Shell needs one), then GNOME Shell without a
# display, as the demo user, running gnome-session.sh.
mkdir -p /run/dbus
dbus-daemon --system --fork --nopidfile
python3 /shots/fake_logind.py &
sleep 1
exec runuser -u demo -- env LANG=C.UTF-8 LANGUAGE=en XDG_RUNTIME_DIR=/tmp/xdg-demo GSETTINGS_BACKEND=keyfile \
    XDG_SESSION_TYPE=wayland SCENES="$SCENES" RPM="$(ls /rpms/*.rpm | head -1)" \
    bash -c 'mkdir -m700 -p "$XDG_RUNTIME_DIR"; exec dbus-run-session -- /shots/gnome-session.sh'
