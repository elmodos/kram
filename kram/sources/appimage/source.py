"""The AppImage source's commands (docs/APPIMAGE_SOURCE.md §3, SOURCES_PROTOCOL.md §6).

- check: the AppImage files of the folders (inventory), each bound to where it is published by its sha256 (a kept
  binding while the hash is the one bound; else the origin `.upd_info` names, then those the index finds for its
  .desktop name and its file name); for each binding the newest release of its channel and the asset that replaces
  the file. With `network` false, from the releases kept by the last check. What `apply` needs is kept in plan.json.

Ids are the files' paths: stable between check and apply, and still right after an update (decision A6).
"""
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from kram.i18n import domain_translation
from kram.sources import sdk
from kram.sources.appimage import index, inventory, pick, providers
from kram.sources.appimage.index import Origin
from kram.sources.appimage.providers import ProviderError, Release, github

_catalog = domain_translation("kram-source-appimage")  # its own catalog, not Kram's
_, ngettext = _catalog.gettext, _catalog.ngettext

TOKEN = "github_token"
DEFAULTS = {"folders": [{"path": "~/Applications", "recursive": False}], "appimage_names_only": True,
            "interval_hours": 24, "skip_metered": True}
LAST_CHECK = "last-check.json"
PLAN = "plan.json"
UNBOUND = "unbound.json"     # files whose hash no release had: searched again after a week, or when they change
SEARCH_AGAIN = 7 * 24 * 3600
MAX_ORIGINS = 5              # the origins tried for a file that is not bound yet

FETCH = github.fetch         # the tests put recorded answers here


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.part")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _fresh(path: Path, hours: int) -> dict | None:
    """The last check's answer while its time has not come (a timer run, SOURCES_PROTOCOL.md §5)."""
    kept = _read(path)
    try:
        at = datetime.strptime(kept["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError):
        return None
    return kept if (datetime.now(UTC) - at).total_seconds() < hours * 3600 else None


def display_folder(path: str) -> str:
    folder = os.path.dirname(path)
    home = os.path.expanduser("~")
    return "~" + folder[len(home):] if folder == home or folder.startswith(home + "/") else folder


class Releases:
    """The releases of each origin, asked once a run: from GitHub with the network, else from the last answer kept.
    A refused token stops the check (ProviderError `auth`); other failures fall back to the kept answer and are said
    once in the warnings."""

    def __init__(self, state_dir: Path, token: str, network: bool):
        self.state_dir, self.token, self.network = state_dir, token, network
        self.newest_of: dict[Origin, list[Release] | None] = {}
        self.problems: dict[str, str] = {}   # code → the first message

    def _failed(self, origin: Origin, e: ProviderError) -> list[Release] | None:
        if e.code == "auth":
            raise e
        if e.code != "missing":
            self.problems.setdefault(e.code, str(e))
        return providers.load(self.state_dir, origin)

    def newest(self, origin: Origin) -> list[Release] | None:
        if origin not in self.newest_of:
            if not self.network or origin.kind != "github":
                found = providers.load(self.state_dir, origin)
            else:
                try:
                    found = github.newest(origin.repo, self.token, FETCH)
                    providers.save(self.state_dir, origin, found)
                except ProviderError as e:
                    found = self._failed(origin, e)
            self.newest_of[origin] = found
        return self.newest_of[origin]

    def search(self, origin: Origin, sha256: str) -> list[Release]:
        """Older releases too, until one has `sha256`: only with the network."""
        if not self.network or origin.kind != "github":
            return []
        try:
            return github.search(origin.repo, self.token, sha256, get=FETCH)[0]
        except ProviderError as e:
            self._failed(origin, e)
            return []

    def warnings(self) -> list[str]:
        out = []
        if "rate" in self.problems:
            out.append(_("GitHub's limit of requests is spent: some updates are from the last check."))
        if "network" in self.problems:
            out.append(_("GitHub could not be reached: {error}").format(error=self.problems["network"]))
        return out


def candidates(f: inventory.AppFile, found: index.Index | None) -> list[Origin]:
    out: list[Origin] = []
    for origin in ([f.update_origin] if f.update_origin else []) + (
            found.lookup(f.name, os.path.basename(f.path)) if found else []):
        if origin.kind in index.KINDS and origin not in out:
            out.append(origin)
    return out[:MAX_ORIGINS]


def bind(f: inventory.AppFile, found: index.Index | None, releases: Releases) -> pick.Binding | None:
    """The binding of a file not bound yet: the first origin with a release that has its hash."""
    for origin in candidates(f, found):
        if sdk.cancelled():
            return None
        binding = pick.bind(origin, releases.newest(origin) or [], f.sha256)
        if binding is None:
            binding = pick.bind(origin, releases.search(origin, f.sha256), f.sha256)
        if binding is not None:
            return binding
    return None


def check(req: dict) -> None:
    settings = sdk.settings(req, DEFAULTS)
    state = sdk.state_dir(req)
    context = req.get("context", {})
    network = bool(context.get("network"))
    if context.get("trigger") == "timer" and (kept := _fresh(state / LAST_CHECK, settings["interval_hours"])):
        sdk.result(**kept, cached=True)
    token = sdk.secrets(req).get(TOKEN, "")
    if network and not token:  # Kram does not run it without one (required): a request made by hand
        sdk.error("auth", _("A GitHub token is needed to check for updates."), setting=TOKEN)
    warnings: list[str] = []
    if network and index.stale(state):
        if error := index.refresh(state):
            warnings.append(_("The list of AppImage apps could not be downloaded: {error}").format(error=error))
    found_index = index.current(state)
    scan = inventory.scan(settings["folders"], state, settings["appimage_names_only"], sdk.cancelled)
    if sdk.cancelled():
        sdk.error("cancelled", _("Cancelled."))

    kept_bindings = pick.load(state)
    unbound_before = _read(state / UNBOUND)
    releases = Releases(state, token, network)
    bindings: dict[str, pick.Binding] = {}
    unbound: dict[str, dict] = {}
    items: list[dict] = []
    plan: dict[str, dict] = {}
    no_digest = 0
    try:
        for f in scan.files:
            if sdk.cancelled():
                sdk.error("cancelled", _("Cancelled."))
            binding = kept_bindings.get(f.path)
            if binding is None or binding.digest != f.sha256:
                before = unbound_before.get(f.path, {})
                if before.get("sha256") == f.sha256 and time.time() - before.get("at", 0) < SEARCH_AGAIN:
                    unbound[f.path] = before  # searched lately: not again
                    continue
                binding = bind(f, found_index, releases) if network else None
                if binding is None:
                    if network:
                        unbound[f.path] = {"sha256": f.sha256, "at": int(time.time())}
                    elif f.path in unbound_before:
                        unbound[f.path] = unbound_before[f.path]
                    else:
                        unbound[f.path] = {"sha256": f.sha256, "at": 0}
                    continue
            bindings[f.path] = binding
            newer = pick.newest(releases.newest(binding.origin) or [], binding.channel)
            asset = pick.asset_for(newer, binding, f.arch) if newer is not None else None
            if asset is None or asset.sha256 == f.sha256:
                continue
            if not asset.sha256:  # nothing to verify the download against: not offered
                no_digest += 1
                continue
            item = {"id": f.path, "name": f.name or binding.repo.split("/")[-1],
                    "installed": pick.version(binding.tag), "available": pick.version(newer.tag),
                    "fields": {"origin": binding.repo, "folder": display_folder(f.path), "download": asset.size}}
            if newer.url:
                item["url"] = newer.url
            if not f.writable:
                item["note"] = _("No permission to replace this file.")
            items.append(item)
            plan[f.path] = {"url": asset.url, "size": asset.size, "sha256": asset.sha256, "tag": newer.tag,
                            "file_size": f.size, "file_mtime_ns": f.mtime_ns}
    except ProviderError:  # auth: the token was refused
        sdk.error("auth", _("GitHub refused the token: it may have expired or been revoked."), setting=TOKEN,
                  url=github.TOKEN_PAGE)

    pick.save(state, bindings)
    _write(state / UNBOUND, unbound)
    _write(state / PLAN, plan)
    warnings += releases.warnings()
    if count := len(unbound):
        warnings.append(ngettext("{count} AppImage file was not recognised.",
                                 "{count} AppImage files were not recognised.", count).format(count=count))
    if scan.type1:
        warnings.append(ngettext("{count} AppImage file is of the old type 1, which is not supported.",
                                 "{count} AppImage files are of the old type 1, which is not supported.",
                                 scan.type1).format(count=scan.type1))
    if no_digest:
        warnings.append(ngettext("{count} update has no checksum on GitHub and is not offered.",
                                 "{count} updates have no checksum on GitHub and are not offered.",
                                 no_digest).format(count=no_digest))
    answer = {"checked_at": _now(), "items": items, "warnings": warnings}
    if network:
        _write(state / LAST_CHECK, answer)
    sdk.result(**answer, cached=not network)


COMMANDS = {"check": check}


def main() -> None:
    req = sdk.read_request()
    command = req.get("command")
    if command not in COMMANDS:
        sdk.error("internal", f"unknown command {command!r}")
    COMMANDS[command](req)
