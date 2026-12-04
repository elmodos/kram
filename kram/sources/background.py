"""The sources' part of the background check (kram-update-check.service, kram.notifier.check; UPDATE_SOURCES.md S5).

Every source that is on and checked in the background (D20, D22) runs its `check`, one after another, each with a
timeout, at the unit's idle priority. The trigger is `watch` when one of the files its manifest watches changed since
the last run, otherwise `timer`; how often a `timer` run really asks the network is the source's own business (its
interval, SOURCES_PROTOCOL.md §5). Sources that are off or checked only by hand never run here.
"""
import glob
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import client, config, context, state
from .manifest import Manifest, load_all

TIMEOUT = 120.0  # seconds a background check may take


@dataclass
class Result:
    tray: dict[str, dict] = field(default_factory=dict)        # id → state.summary + name: counted in the tray
    watch: dict[str, list] = field(default_factory=dict)       # id → the fingerprint of its watched files
    watched: list[Path] = field(default_factory=list)          # every watched path: for kram-update-check.path
    ran: list[tuple[str, str, str]] = field(default_factory=list)  # (id, trigger, outcome kind): for the log


def checked_in_background() -> list[Manifest]:
    out = []
    for m in load_all():
        if isinstance(m, Manifest):
            values = config.common(m)
            if values[config.ENABLED] and values[config.BACKGROUND]:
                out.append(m)
    return out


def fingerprint(paths: tuple[Path, ...]) -> list[list]:
    entries = []
    for pattern in paths:
        for p in sorted(glob.glob(str(pattern))) or [str(pattern)]:
            try:
                entries.append([p, os.stat(p).st_mtime_ns])
            except OSError:
                entries.append([p, None])  # not there (yet): its coming is a change too
    return entries


def run(previous_watch: dict[str, list], network: Callable[[], context.Network] = context.network,
        timeout: float = TIMEOUT, env: dict[str, str] | None = None) -> Result:
    result = Result()
    sources = checked_in_background()
    net = network() if sources else None
    for m in sources:
        current = fingerprint(m.watch)
        changed = m.id in previous_watch and previous_watch[m.id] != current
        trigger = "watch" if changed else "timer"
        out = client.run(m, "check", context.background(m, trigger, net), timeout=timeout, env=env)
        entry = state.record(m, out, trigger)
        result.watch[m.id] = current
        result.watched += [p for p in m.watch if p not in result.watched]
        result.ran.append((m.id, trigger, out.kind))
        if config.common(m)[config.TRAY]:
            result.tray[m.id] = {**state.summary(entry), "name": m.translate(m.name)}  # the tray reads no manifest
    return result
