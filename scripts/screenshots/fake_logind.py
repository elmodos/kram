"""A stand-in for systemd-logind on the container's system bus: GNOME Shell does not start without one.

It answers the few calls GNOME Shell makes at startup, as a system with no session would.
"""
from gi.repository import Gio, GLib

XML = """<node><interface name="org.freedesktop.login1.Manager">
<method name="GetSession"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
<method name="GetSessionByPID"><arg type="u" direction="in"/><arg type="o" direction="out"/></method>
<method name="ListSessions"><arg type="a(susso)" direction="out"/></method>
<method name="CanSuspend"><arg type="s" direction="out"/></method>
<method name="CanPowerOff"><arg type="s" direction="out"/></method>
<method name="CanReboot"><arg type="s" direction="out"/></method>
<method name="Inhibit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="h" direction="out"/></method>
<signal name="PrepareForSleep"><arg type="b"/></signal>
</interface></node>"""


def call(_conn, _sender, _path, _iface, method, _params, invocation) -> None:
    if method.startswith("Can"):
        invocation.return_value(GLib.Variant("(s)", ("na",)))
    elif method == "ListSessions":
        invocation.return_value(GLib.Variant("(a(susso))", ([],)))
    else:
        invocation.return_dbus_error("org.freedesktop.login1.NoSuchSession", "no session")


def acquired(conn, _name) -> None:
    interface = Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0]
    conn.register_object("/org/freedesktop/login1", interface, call, None, None)


Gio.bus_own_name(Gio.BusType.SYSTEM, "org.freedesktop.login1", Gio.BusNameOwnerFlags.NONE, acquired, None, None)
GLib.MainLoop().run()
