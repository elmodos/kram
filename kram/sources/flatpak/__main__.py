from kram.sources import sdk  # noqa: F401, I001  (first: its SIGTERM handler before the slow imports)
from kram.sources.flatpak.source import main

main()
