"""The AppImage source's commands (docs/APPIMAGE_SOURCE.md §3, SOURCES_PROTOCOL.md §6).

- check: the AppImage files of the folders (inventory), each bound to where it is published by its sha256 (a kept
  binding while the hash is the one bound; else the origin `.upd_info` names, then those the index finds for its
  .desktop name and its file name); for each binding the newest release of its channel with an asset of the
  bound build (pick.py), the asset that replaces the file. With `network` false, from the releases kept by the last check. What `apply` needs is kept in plan.json.
- apply: for each id, the file must still be the one checked (size and mtime); the asset is downloaded beside it,
  verified against its digest and renamed over it (replace.py). The binding follows: the new release, the new hash.

Ids are the files' paths: stable between check and apply, and still right after an update (decision A6).
"""
import json
import os
import stat
import time
from datetime import UTC, datetime
from pathlib import Path

from kram.i18n import domain_translation
from kram.sources import sdk
from kram.sources.appimage import index, inventory, pick, providers, replace
from kram.sources.appimage.index import Origin
from kram.sources.appimage.providers import Asset, ProviderError, Release, github, zsync

_catalog = domain_translation("kram-source-appimage")  # its own catalog, not Kram's
_, ngettext = _catalog.gettext, _catalog.ngettext

TOKEN = "github_token"
DEFAULTS = {"folders": [{"path": "~/Applications", "recursive": False}], "appimage_names_only": True,
            "interval_hours": 24, "skip_metered": True}
LAST_CHECK = "last-check.json"
PLAN = "plan.json"
UNBOUND = "unbound.json"     # files whose hash no release had: searched again after a week, or when they change
BIND_RULES = 2               # 2: by a .zsync's SHA-1 too. A file left unbound by older rules is searched again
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


def detail(text: str) -> None:
    """A line of the log about the file read last, under its Reading line (Reload's details)."""
    sdk.log("    " + text)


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
        self.headers: dict[str, tuple[str, int] | None] = {}  # a .zsync's address → its header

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
                detail(_("Asking GitHub: {repo}").format(repo=origin.repo))
                try:
                    found = github.newest(origin.repo, self.token, FETCH)
                    providers.save(self.state_dir, origin, found)
                except ProviderError as e:
                    found = self._failed(origin, e)
            self.newest_of[origin] = found
        return self.newest_of[origin]

    def search(self, origin: Origin, sha256: str, size: int = 0) -> list[Release]:
        """Older releases too, until one has `sha256` (or an asset without a hash of `size`): only with the
        network."""
        if not self.network or origin.kind != "github":
            return []
        detail(_("Looking through the older releases of {repo}").format(repo=origin.repo))
        try:
            return github.search(origin.repo, self.token, sha256, get=FETCH, size=size)[0]
        except ProviderError as e:
            self._failed(origin, e)
            return []

    def zsync(self, asset: Asset) -> tuple[str, int] | None:
        """The header of a `.zsync` asset, read once a run: only with the network."""
        if not self.network:
            return None
        if asset.url not in self.headers:
            self.headers[asset.url] = zsync.header(asset.url, FETCH)
        return self.headers[asset.url]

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
    if f.update_origin:
        detail(_("Its update information names {repo}").format(repo=f.update_origin.repo))
    else:
        detail(_("No update information inside: looking it up in the index"))
    origins = candidates(f, found)
    if not origins:
        detail(_("Not in the index"))
    for origin in origins:
        if sdk.cancelled():
            return None
        binding = pick.bind(origin, releases.newest(origin) or [], f.sha256, f.size, f.sha1, releases.zsync)
        if binding is None:
            binding = pick.bind(origin, releases.search(origin, f.sha256, f.size), f.sha256, f.size, f.sha1,
                                releases.zsync)
        if binding is not None:
            detail(_("Found: {repo}, release {version}").format(repo=binding.repo,
                                                                 version=pick.shown(binding.tag, binding.asset)))
            return binding
    if origins:
        detail(_("No release there has this very file"))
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
        sdk.log(_("Downloading the index of AppImage apps"))
        if error := index.refresh(state):
            warnings.append(_("The list of AppImage apps could not be downloaded: {error}").format(error=error))
    found_index = index.current(state)
    scan = inventory.scan(settings["folders"], state, settings["appimage_names_only"], sdk.cancelled)
    if sdk.cancelled():
        sdk.error("cancelled", _("Cancelled."))
    sdk.log(ngettext("{count} AppImage file found", "{count} AppImage files found", len(scan.files)).format(
        count=len(scan.files)))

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
            sdk.log(_("Reading {file}").format(file=os.path.basename(f.path)))
            binding = kept_bindings.get(f.path)
            # a binding kept by 0.19 or older has no asset's name: bound again when there is network
            if binding is None or binding.digest != f.sha256 or (network and not binding.asset):
                before = unbound_before.get(f.path, {})
                if (before.get("sha256") == f.sha256 and before.get("rules") == BIND_RULES
                        and time.time() - before.get("at", 0) < SEARCH_AGAIN):
                    unbound[f.path] = before  # searched lately: not again
                    detail(_("Not recognised lately: not looked up again yet"))
                    continue
                binding = bind(f, found_index, releases) if network else None
                if binding is None:
                    if network:
                        unbound[f.path] = {"sha256": f.sha256, "at": int(time.time()), "rules": BIND_RULES}
                    elif f.path in unbound_before:
                        unbound[f.path] = unbound_before[f.path]
                    else:
                        unbound[f.path] = {"sha256": f.sha256, "at": 0}
                    continue
            else:
                detail(_("Known: {repo}, release {version}").format(
                    repo=binding.repo, version=pick.shown(binding.tag, binding.asset)))
            bindings[f.path] = binding
            found = pick.update(releases.newest(binding.origin) or [], binding, f.arch)
            if found is None or found[1].sha256 == f.sha256 or pick.rebuild(found[1], binding):
                detail(_("Up to date"))
                continue
            newer, asset = found
            installed, available = pick.shown(binding.tag, binding.asset), pick.shown(newer.tag, asset.name)
            if not asset.sha256:  # nothing to verify the download against: not offered
                no_digest += 1
                detail(_("Release {version} has no checksum to verify it: not offered").format(version=available))
                continue
            detail(_("Update available: {installed} → {available}").format(installed=installed, available=available))
            item = {"id": f.path, "name": f.name or binding.repo.split("/")[-1],
                    "installed": installed, "available": available,
                    "fields": {"origin": binding.repo, "folder": display_folder(f.path), "download": asset.size}}
            if newer.url:
                item["url"] = newer.url
            if not f.writable:
                item["note"] = _("No permission to replace this file.")
            items.append(item)
            plan[f.path] = {"url": asset.url, "size": asset.size, "sha256": asset.sha256, "tag": newer.tag,
                            "asset": asset.name,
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


# ---------------------------------------------------------------- apply

def _replace_one(ident: str, entry: dict) -> str:
    """Replace one file as planned; the reason as text when it failed, "" when it was replaced."""
    try:
        st = os.stat(ident)
    except OSError:
        return _("The file is not there any more.")
    if st.st_size != entry.get("file_size") or st.st_mtime_ns != entry.get("file_mtime_ns"):
        return _("The file changed since the check: check again.")
    if not inventory.writable(ident):
        return _("No permission to replace this file.")
    size = int(entry.get("size") or 0)
    if not replace.enough_space(ident, size):
        return _("Not enough free space in {folder}.").format(folder=display_folder(ident))
    part = replace.part_path(ident)
    sdk.progress(ident, "download", 0, size or None)
    try:
        replace.download(entry["url"], part, size, entry["sha256"],
                         lambda done: sdk.progress(ident, "download", done, size or None), sdk.cancelled)
        sdk.progress(ident, "install")
        replace.replace(ident, part, stat.S_IMODE(st.st_mode))
    except replace.ReplaceError as e:
        if e.reason == "cancelled":
            raise
        return {"digest": _("The download does not match the checksum GitHub published."),
                "size": _("The download is not the size GitHub published."),
                }.get(e.reason, _("The download failed: {error}").format(error=e.detail))
    except OSError as e:
        return _("The file could not be replaced: {error}").format(error=e.strerror or e)
    return ""


def apply(req: dict) -> None:
    state = sdk.state_dir(req)
    plan = _read(state / PLAN)
    bindings = pick.load(state)
    sdk.on_cancel(replace.current.cancel)  # a read waiting on the network ends at once
    ok = failed = 0
    try:
        for ident in [i for i in req.get("ids", []) if isinstance(i, str)]:
            if sdk.cancelled():
                raise replace.ReplaceError("cancelled")
            entry = plan.get(ident)
            if not isinstance(entry, dict) or not {"url", "sha256", "tag"} <= set(entry):
                failed += 1
                sdk.item(ident, False, _("This update is not known: check again."))
                continue
            if problem := _replace_one(ident, entry):
                failed += 1
                sdk.item(ident, False, problem)
                continue
            ok += 1
            del plan[ident]
            if (binding := bindings.get(ident)) is not None:
                bindings[ident] = pick.Binding(binding.kind, binding.repo, entry["tag"], binding.channel,
                                               binding.pattern, entry["sha256"],
                                               str(entry.get("asset", binding.asset)), binding.single)
            sdk.item(ident, True)
    except replace.ReplaceError:
        _after_apply(state, plan, bindings, ok)
        if ok:
            sdk.result(ok=ok, failed=failed)  # the part done before Cancel
        sdk.error("cancelled", _("Cancelled."))
    _after_apply(state, plan, bindings, ok)
    sdk.result(ok=ok, failed=failed)


def _after_apply(state: Path, plan: dict, bindings: dict[str, pick.Binding], ok: int) -> None:
    """The plan without what was done, the bindings with the new hashes; the last check forgotten, so that the next
    one, even a timer's, looks again."""
    if not ok:
        return
    _write(state / PLAN, plan)
    pick.save(state, bindings)
    (state / LAST_CHECK).unlink(missing_ok=True)


COMMANDS = {"check": check, "apply": apply}


def main() -> None:
    req = sdk.read_request()
    command = req.get("command")
    if command not in COMMANDS:
        sdk.error("internal", f"unknown command {command!r}")
    COMMANDS[command](req)
