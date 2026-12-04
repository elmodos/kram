"""What Kram tells a source about the network (SOURCES_PROTOCOL.md §5; UPDATE_SOURCES.md §6, S0.4).

The connection comes from `Gio.NetworkMonitor`: one call, NetworkManager's answer where it runs, no dependency on
NetworkManager's typelib. No connection is connectivity `local`; `metered` is NetworkManager's yes or guess-yes.
"""
from dataclasses import dataclass

from . import config
from .client import Context
from .manifest import Manifest

SKIP_METERED = "skip_metered"  # the source setting that keeps background runs off a metered connection


@dataclass(frozen=True)
class Network:
    online: bool
    metered: bool


def network() -> Network:
    """The connection now. Without GLib's introspection the network is taken as there and not metered: a source then
    finds out by itself, as it does when the connection breaks during a check."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
    except (ImportError, ValueError):
        return Network(True, False)
    monitor = Gio.NetworkMonitor.get_default()
    return Network(monitor.get_connectivity() != Gio.NetworkConnectivity.LOCAL, monitor.get_network_metered())


def skips_metered(manifest: Manifest) -> bool:
    """The source's `skip_metered` setting, if it has one: its file over its manifest's default."""
    declared = next((s for s in manifest.settings if s.id == SKIP_METERED and s.type == "bool"), None)
    if declared is None:
        return False
    value = config.read(manifest.id).get(SKIP_METERED)
    return value if type(value) is bool else bool(declared.default)


def background(manifest: Manifest, trigger: str, net: Network) -> Context:
    """A run of the background checker (`timer` or `watch`): no network when there is none, nor on a metered
    connection when the source's setting says so."""
    allowed = net.online and not (net.metered and skips_metered(manifest))
    return Context(trigger, network=allowed, metered=net.metered, interactive=False)


def user(net: Network) -> Context:
    """Reload in Kram's window: the user's own request ignores `skip_metered` (D23)."""
    return Context("user", network=net.online, metered=net.metered, interactive=True)
