"""Update sources: programs that check, apply and clean up updates of a system other than dnf (Flatpak, firmware,
Plasma add-ons) for Kram, over the protocol in docs/SOURCES_PROTOCOL.md. The plan is docs/UPDATE_SOURCES.md.

Nothing here imports a toolkit or libdnf5. A source written in Python imports only `kram.sources.sdk` from Kram, so
this package's __init__ has no imports: importing the SDK must not pull in the rest of Kram.
"""

# the protocol versions this Kram speaks (SOURCES_PROTOCOL.md §7): a manifest outside the range is incompatible
PROTOCOL = 1
PROTOCOLS = range(1, 2)
