"""Capture KWin's active window into a PNG at the output's real resolution, with its decoration and shadow.

Usage: python3 kwin_shot.py out.png   (python3 is allowed to call ScreenShot2 by the .desktop file of the image)
"""
import os
import sys

from gi.repository import Gio, GLib
from PySide6.QtGui import QImage

bus = Gio.bus_get_sync(Gio.BusType.SESSION)
read_end, write_end = os.pipe()
fds = Gio.UnixFDList.new_from_array([write_end])  # the list owns write_end now
options = {k: GLib.Variant("b", True) for k in ("include-decoration", "include-shadow", "native-resolution")}
options["include-cursor"] = GLib.Variant("b", False)
result, _ = bus.call_with_unix_fd_list_sync(
    "org.kde.KWin", "/org/kde/KWin/ScreenShot2", "org.kde.KWin.ScreenShot2", "CaptureActiveWindow",
    GLib.Variant("(a{sv}h)", (options, 0)), GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, -1, fds, None)
for fd in fds.steal_fds():  # our copy of the write end: closed, so the read below sees the end of the image
    os.close(fd)
meta = result.unpack()[0]
data = bytearray()
while chunk := os.read(read_end, 1 << 20):
    data += chunk
image = QImage(bytes(data), meta["width"], meta["height"], meta["stride"], QImage.Format(meta["format"]))
if not image.save(sys.argv[1]):
    sys.exit(f"cannot write {sys.argv[1]}")
print(meta["width"], meta["height"], meta.get("scale"))
