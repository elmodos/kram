#!/bin/bash
# In the session bus: GNOME Shell at scale 2 (--unsafe-mode: its screenshot service answers any caller), then the GTK
# front end walks through the scenes.
gsettings set org.gnome.desktop.interface scaling-factor 2
gnome-shell --headless --unsafe-mode --virtual-monitor 3200x2100 --wayland --no-x11 >/out/gnome-shell.log 2>&1 &
for _ in $(seq 60); do
    gdbus introspect --session -d org.gnome.Shell -o /org/gnome/Shell >/dev/null 2>&1 && break
    sleep 1
done
sleep 3
gdbus call --session -d org.gnome.Shell -o /org/gnome/Shell -m org.gnome.Shell.Eval 'Main.overview.hide()' >/dev/null
export WAYLAND_DISPLAY=wayland-0 GDK_BACKEND=wayland XDG_CURRENT_DESKTOP=GNOME
# shellcheck disable=SC2086 # SCENES: a list of names
cd /tmp && timeout 600 python3 /shots/driver.py gtk $SCENES >/out/kram-gtk.log 2>&1
sleep 2  # GNOME Shell writes the last file
