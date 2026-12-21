"""The Flatpak source's commands (SOURCES_PROTOCOL.md §6), on libflatpak through GObject introspection.

- check: with the network, `list_installed_refs_for_update` of every installation (system ones and the user's), and
  a dry transaction whose `ready` answers False: it says which new runtimes the updates pull (items of their own that
  the apps' updates `require`) and the download sizes, without downloading anything. Without the network, the
  installed refs against the remotes' cached summaries (`ONLY_CACHED`), by commit: `list_installed_refs_for_update`
  would silently under-report offline (UPDATE_SOURCES.md S0.1). A remote with no cached summary is a warning, a
  disabled one (the origin of a .flatpakref) is skipped. End of life from the cached remote ref is the row's note.
- apply and cleanup: a `Flatpak.Transaction` per installation, its operations reported as the protocol's events.
  Before the system installation is changed, polkit is asked without interaction: from a session that cannot show a
  password dialog (ssh) Flatpak would refuse only after the download (S0.6), so the answer is `denied` at once.
- cleanup-scan: unused runtimes (safe), the data in ~/.var/app of apps no longer installed (review), the old
  versions of updated apps in `<installation>/.removed` and the pinned runtimes (info).

Ids: `<installation>/<ref>` for updates ("system/app/org.example.App/x86_64/stable", "user/…"; another system
installation is "system-<id>"); `unused/<installation>/<ref>`, `data/<app id>`, `removed/<installation>`,
`pinned/<installation>` for cleanup.
"""
import gzip
import json
import os
import shutil
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import gi

gi.require_version("Flatpak", "1.0")
from gi.repository import Flatpak, Gio, GLib  # noqa: E402

from kram.i18n import domain_translation  # noqa: E402
from kram.sources import sdk  # noqa: E402

_catalog = domain_translation("kram-source-flatpak")  # its own catalog (D17), not Kram's
_, ngettext, pgettext = _catalog.gettext, _catalog.ngettext, _catalog.pgettext

DEFAULTS = {"interval_hours": 24, "skip_metered": True}
LAST_CHECK = "last-check.json"  # in the state folder: the answer of the last check with the network
NATIVE_MESSAGING = ("NativeMessagingHosts", "native-messaging-hosts", "plasma-browser-integration-host")
# ^ what plasma-browser-integration writes into every browser's folder, installed or not
POLKIT = ("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
          "org.freedesktop.PolicyKit1.Authority")
ACTION = "org.freedesktop.Flatpak.{kind}-{what}"

cancellable = Gio.Cancellable()
sdk.on_cancel(cancellable.cancel)


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- installations and refs

def installations() -> list[tuple[str, Flatpak.Installation]]:
    """(key, installation): the system ones ("system" for the default), then the user's."""
    out = []
    try:
        for inst in Flatpak.get_system_installations(cancellable):
            out.append(("system" if inst.get_id() == "default" else f"system-{inst.get_id()}", inst))
    except GLib.Error as e:
        _raise_cancelled(e)
    try:
        out.append(("user", Flatpak.Installation.new_user(cancellable)))
    except GLib.Error as e:
        _raise_cancelled(e)
    return out


def _raise_cancelled(error: GLib.Error) -> None:
    if cancellable.is_cancelled() or error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
        raise Cancelled


def ref_parts(ref: str) -> tuple[str, str, str, str]:
    """"app/org.example.App/x86_64/stable" → (kind, name, arch, branch)."""
    kind, name, arch, branch = (ref.split("/", 3) + ["", "", "", ""])[:4]
    return kind, name, arch, branch


def short_name(ref: str) -> str:
    """"runtime/org.example.Platform/x86_64/24.08" → "org.example.Platform 24.08"."""
    _kind, name, _arch, branch = ref_parts(ref)
    return f"{name} {branch}".rstrip()


def kind_of(ref: str) -> Flatpak.RefKind:
    return Flatpak.RefKind.APP if ref.startswith("app/") else Flatpak.RefKind.RUNTIME


def installation_type(key: str) -> str:
    return "user" if key == "user" else "system"


def installation_name(key: str) -> str:
    """The installation in a message: translated, unlike the `installation` column's key."""
    return pgettext("installation", "user") if key == "user" else pgettext("installation", "system")


def _cached_remote_ref(inst: Flatpak.Installation, remote: str, ref: str):
    kind, name, arch, branch = ref_parts(ref)
    try:
        return inst.fetch_remote_ref_sync_full(remote, kind_of(ref), name, arch, branch,
                                               Flatpak.QueryFlags.ONLY_CACHED, cancellable)
    except GLib.Error as e:
        _raise_cancelled(e)
        return None


def eol_note(remote_ref) -> str:
    if remote_ref is None:
        return ""
    if rebase := remote_ref.get_eol_rebase():
        return _("End of life: replaced by {ref}.").format(ref=rebase)
    if eol := remote_ref.get_eol():
        return _("End of life: {reason}").format(reason=eol)
    return ""


class Appstream:
    """The newest release version of each app, from a remote's cached appstream data; read once per remote, for
    the apps asked about only."""

    def __init__(self) -> None:
        self._versions: dict[tuple[str, str], dict[str, str]] = {}

    def version(self, key: str, inst: Flatpak.Installation, remote: str, app: str) -> str:
        if (key, remote) not in self._versions:
            self._versions[(key, remote)] = self._read(inst, remote)
        return self._versions[(key, remote)].get(app, "")

    @staticmethod
    def _read(inst: Flatpak.Installation, remote: str) -> dict[str, str]:
        try:
            folder = inst.get_remote_by_name(remote, cancellable).get_appstream_dir(None)
        except GLib.Error as e:
            _raise_cancelled(e)
            return {}
        if folder is None or folder.get_path() is None:
            return {}
        path = Path(folder.get_path())
        candidates = [path / "appstream.xml.gz", path / "appstream.xml"]
        source = next((p for p in candidates if p.is_file()), None)
        if source is None:
            return {}
        versions: dict[str, str] = {}
        try:
            with (gzip.open(source) if source.suffix == ".gz" else open(source, "rb")) as f:
                for _event, element in ET.iterparse(f):
                    if element.tag != "component":
                        continue
                    ident = (element.findtext("id") or "").removesuffix(".desktop")
                    release = element.find("releases/release")
                    if ident and release is not None and release.get("version"):
                        versions.setdefault(ident, release.get("version"))
                    element.clear()
        except (OSError, ET.ParseError, EOFError):
            return versions
        return versions


def _short(commit: str | None) -> str:
    return (commit or "")[:10]


def versions(installed: str, available: str, old_commit: str, new_commit: str) -> tuple[str, str]:
    """The row's two versions: the apps' release versions where both are known, otherwise both commits, so that the
    row never compares a version with a commit (a runtime has no release in appstream). A rebuild with the same
    version shows the commits after it."""
    if installed and available:
        if installed == available and old_commit != new_commit:
            return f"{installed} ({_short(old_commit)})", f"{available} ({_short(new_commit)})"
        return installed, available
    return _short(old_commit), _short(new_commit)


# ---------------------------------------------------------------- check

def check(req: dict) -> None:
    settings = sdk.settings(req, DEFAULTS)
    context = req.get("context", {})
    network = bool(context.get("network"))
    last = sdk.state_dir(req) / LAST_CHECK
    if context.get("trigger") == "timer" and (kept := _fresh(last, settings["interval_hours"])) is not None:
        sdk.result(**kept, cached=True)  # its time has not come (SOURCES_PROTOCOL.md §5)
    items: list[dict] = []
    warnings: list[str] = []
    appstream = Appstream()
    try:
        found_installations = installations()
        names = ", ".join(installation_name(key) for key, _inst in found_installations)
        # one line for Reload's details (SOURCES_PROTOCOL.md §6: a check may log)
        sdk.log((_("Asking the remotes for updates of the installations: {names}") if network else
                 _("Offline: comparing the installations with the remotes' cached data: {names}")).format(names=names))
        for key, inst in found_installations:
            found, lines = (online if network else offline)(key, inst, appstream)
            items += found
            warnings += lines
    except Cancelled:
        sdk.error("cancelled", _("Cancelled."))
    answer = {"checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "items": items, "warnings": warnings}
    if network:
        try:
            last.parent.mkdir(parents=True, exist_ok=True)
            last.write_text(json.dumps(answer), encoding="utf-8")
        except OSError:
            pass
    sdk.result(**answer, cached=not network)


def _fresh(path: Path, hours: int) -> dict | None:
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
        when = datetime.strptime(kept["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    age = (datetime.now(UTC) - when).total_seconds()
    return kept if 0 <= age < hours * 3600 and isinstance(kept.get("items"), list) else None


def _item(key: str, inst: Flatpak.Installation, ref: str, origin: str, installed: str, available: str,
          download: int | None, note: str, name: str = "") -> dict:
    kind, app, _arch, branch = ref_parts(ref)
    fields: dict = {"branch": branch, "kind": "app" if kind == "app" else "runtime",
                    "installation": installation_type(key), "origin": origin}
    if download is not None:
        fields["download"] = download
    return {"id": f"{key}/{ref}", "name": name or app, "installed": installed, "available": available,
            "severity": "low", "icon": app if kind == "app" else "", "fields": fields, "note": note}


def online(key: str, inst: Flatpak.Installation, appstream: Appstream) -> tuple[list[dict], list[str]]:
    try:
        refs = inst.list_installed_refs_for_update(cancellable)
    except GLib.Error as e:
        _raise_cancelled(e)
        return [], [_("{installation}: the updates could not be checked: {error}").format(
            installation=installation_name(key), error=e.message)]
    if not refs:
        return [], []
    operations = preview(inst, [r.format_ref() for r in refs])
    sizes = {op.get_ref(): op.get_download_size() for op in operations}
    new = [op for op in operations if op.get_operation_type() == Flatpak.TransactionOperationType.INSTALL]
    new_refs = {op.get_ref() for op in new}
    items = []
    for ref in refs:
        name = ref.format_ref()
        remote_ref = _cached_remote_ref(inst, ref.get_origin(), name)
        op = next((o for o in operations if o.get_ref() == name), None)
        new_commit = (op.get_commit() if op else "") or (remote_ref.get_commit() if remote_ref else "") or ""
        installed, available = versions(
            ref.get_appdata_version() or "",
            appstream.version(key, inst, ref.get_origin(), ref.get_name()) if name.startswith("app/") else "",
            ref.get_commit(), new_commit)
        item = _item(key, inst, name, ref.get_origin(), installed, available,
                     sizes.get(name, remote_ref.get_download_size() if remote_ref else None),
                     eol_note(remote_ref), ref.get_appdata_name() or "")
        if op is not None and (runtime := needed_runtime(op)) in new_refs:
            item["requires"] = [f"{key}/{runtime}"]
        items.append(item)
    for op in new:
        ref = op.get_ref()
        items.append(_item(key, inst, ref, op.get_remote(), "", _short(op.get_commit()), op.get_download_size(),
                           _("New: needed by an update."), ""))
    return items, []


def needed_runtime(op: Flatpak.TransactionOperation) -> str:
    """The runtime an app's new version runs on ("runtime/org.gnome.Platform/x86_64/49"), from its metadata."""
    metadata = op.get_metadata()
    if metadata is None:
        return ""
    try:
        return "runtime/" + metadata.get_string("Application", "runtime")
    except GLib.Error:
        return ""


def preview(inst: Flatpak.Installation, refs: list[str]) -> list:
    """What updating `refs` would do, from a transaction stopped at `ready`: nothing is downloaded (S0.2)."""
    operations: list = []
    try:
        transaction = Flatpak.Transaction.new_for_installation(inst, cancellable)
        transaction.set_no_interaction(True)
        for ref in refs:
            transaction.add_update(ref, None, None)

        def ready(t) -> bool:
            operations.extend(t.get_operations())
            return False
        transaction.connect("ready", ready)
        transaction.run(cancellable)
    except GLib.Error as e:
        _raise_cancelled(e)  # ABORTED: what `ready` returning False ends with; anything else: no preview
    return operations


def offline(key: str, inst: Flatpak.Installation, appstream: Appstream) -> tuple[list[dict], list[str]]:
    try:
        installed = inst.list_installed_refs(cancellable)
    except GLib.Error as e:
        _raise_cancelled(e)
        return [], [_("{installation}: the installed apps could not be read: {error}").format(
            installation=installation_name(key), error=e.message)]
    by_origin: dict[str, list] = {}
    for ref in installed:
        by_origin.setdefault(ref.get_origin(), []).append(ref)
    items, warnings = [], []
    for origin, refs in sorted(by_origin.items()):
        try:
            remote = inst.get_remote_by_name(origin, cancellable)
        except GLib.Error as e:
            _raise_cancelled(e)
            continue
        if remote.get_disabled():
            continue  # the origin of a .flatpakref: nothing to update from
        try:
            cached = {r.format_ref(): r for r in inst.list_remote_refs_sync_full(
                origin, Flatpak.QueryFlags.ONLY_CACHED, cancellable)}
        except GLib.Error as e:
            _raise_cancelled(e)
            warnings.append(_("{remote}: no cached data; its updates are known after the next check over the "
                              "network.").format(remote=origin))
            continue
        for ref in refs:
            name = ref.format_ref()
            remote_ref = cached.get(name)
            if remote_ref is None or not remote_ref.get_commit() or remote_ref.get_commit() == ref.get_commit():
                continue
            installed, available = versions(
                ref.get_appdata_version() or "",
                appstream.version(key, inst, origin, ref.get_name()) if name.startswith("app/") else "",
                ref.get_commit(), remote_ref.get_commit())
            items.append(_item(key, inst, name, origin, installed, available,remote_ref.get_download_size() or None, eol_note(remote_ref),
                               ref.get_appdata_name() or ""))
    return items, warnings


# ---------------------------------------------------------------- polkit

def system_permission(actions: set[str]) -> bool | None:
    """Ask polkit, without interaction, whether this process may do `actions` on the system installation. True:
    allowed; False: a password dialog can ask (a local session); None: refused here (a remote session, or no). Where
    polkit cannot be asked (no system bus) it is left to Flatpak: True."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, cancellable)
    except GLib.Error:
        return True
    subject = ("unix-process", {"pid": GLib.Variant("u", os.getpid()), "start-time": GLib.Variant("t", 0)})
    challenge = False
    for action in sorted(actions):
        try:
            reply = bus.call_sync(*POLKIT, "CheckAuthorization",
                                  GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 0, "")),
                                  GLib.VariantType("((bba{ss}))"), Gio.DBusCallFlags.NONE, 10000, cancellable)
        except GLib.Error as e:
            _raise_cancelled(e)
            return True
        allowed, can_ask, _details = reply.unpack()[0]
        if allowed:
            continue
        if not can_ask:
            return None
        challenge = True
    if challenge and remote_session(bus):
        return None
    return not challenge


def remote_session(bus: Gio.DBusConnection) -> bool:
    """This process runs in a session over the network (ssh): no polkit agent there can show a dialog."""
    try:
        path = bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                             "GetSessionByPID", GLib.Variant("(u)", (os.getpid(),)), GLib.VariantType("(o)"),
                             Gio.DBusCallFlags.NONE, 5000, cancellable).unpack()[0]
        remote = bus.call_sync("org.freedesktop.login1", path, "org.freedesktop.DBus.Properties", "Get",
                               GLib.Variant("(ss)", ("org.freedesktop.login1.Session", "Remote")),
                               GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, cancellable).unpack()[0]
    except GLib.Error:
        return False  # no session of its own (a user unit): polkit takes the user's display session
    return bool(remote)


DENIED = _("Flatpak does not allow changing the system installation from here: it needs a local session (not ssh) "
           "or an administrator. In a terminal: flatpak update")


# ---------------------------------------------------------------- transactions (apply, cleanup)

def operation_text(op, over: bool) -> str:
    """What the transaction does with a ref, or did (`over`)."""
    kinds = Flatpak.TransactionOperationType
    texts = {kinds.UPDATE: (_("Updating {name}"), _("Updated {name}")),
             kinds.UNINSTALL: (_("Removing {name}"), _("Removed {name}"))}
    working, done = texts.get(op.get_operation_type(), (_("Installing {name}"), _("Installed {name}")))
    return (done if over else working).format(name=short_name(op.get_ref()))


class Run:
    """The protocol's events of one transaction: `wanted` maps a ref to the item id it was asked for; what else the
    transaction does (a runtime it pulls, a locale) is a row of its own in Kram's log (protocol 1.2)."""

    def __init__(self, wanted: dict[str, str]):
        self.wanted = wanted
        self.ok: set[str] = set()
        self.failed: dict[str, str] = {}
        self.sizes: dict[str, int | None] = {}  # ref → the download of what was not asked for

    def run(self, inst: Flatpak.Installation, add: Callable[[Flatpak.Transaction], None], interaction: bool) -> None:
        transaction = Flatpak.Transaction.new_for_installation(inst, cancellable)
        transaction.set_no_interaction(not interaction)
        add(transaction)
        transaction.connect("new-operation", self._new_operation)
        transaction.connect("operation-done", self._done)
        transaction.connect("operation-error", self._error)
        try:
            transaction.run(cancellable)
        except GLib.Error as e:
            _raise_cancelled(e)
            for ident in self.wanted.values():
                if ident not in self.ok and ident not in self.failed:
                    self._fail(ident, e.message)
        if cancellable.is_cancelled():  # run() may return success after a cancelled pull (S0.2)
            raise Cancelled
        for ident in self.wanted.values():  # no operation for it: every item asked for gets its answer
            if ident not in self.ok and ident not in self.failed:
                self._fail(ident, _("Flatpak had nothing to do for it: already done, or no longer available."))

    def _new_operation(self, _transaction, op, progress) -> None:
        ident = self.wanted.get(op.get_ref())
        total = op.get_download_size() or None
        if ident is None:
            self._other_operation(op, progress, total)
            return
        if op.get_operation_type() == Flatpak.TransactionOperationType.UNINSTALL:
            sdk.progress(ident, "other")
            return
        sdk.progress(ident, "download", 0, total) if total else sdk.progress(ident, "download")
        progress.set_update_frequency(300)

        def changed(p) -> None:
            done = p.get_bytes_transferred()
            if total and done >= total or p.get_progress() >= 100:
                sdk.progress(ident, "install")
            else:
                sdk.progress(ident, "download", done, total) if total else sdk.progress(ident, "download")
        progress.connect("changed", changed)

    def _other_operation(self, op, progress, total: int | None) -> None:
        """What the updates bring along: the name while it downloads, as Kram shows its packages, then what is done
        with it."""
        ref = op.get_ref()
        self.sizes[ref] = total
        working = operation_text(op, over=False)
        if op.get_operation_type() == Flatpak.TransactionOperationType.UNINSTALL:
            sdk.row(ref, working)
            return
        sdk.row(ref, short_name(ref), done=0, total=total)
        progress.set_update_frequency(300)

        def changed(p) -> None:
            done = p.get_bytes_transferred()
            if total and done >= total or p.get_progress() >= 100:
                sdk.row(ref, working)
            else:
                sdk.row(ref, short_name(ref), done=done, total=total)
        progress.connect("changed", changed)

    def _done(self, _transaction, op, _commit, _result) -> None:
        ident = self.wanted.get(op.get_ref())
        if ident is None:
            sdk.row(op.get_ref(), operation_text(op, over=True), "done", total=self.sizes.get(op.get_ref()))
        elif ident not in self.failed:
            self.ok.add(ident)
            sdk.item(ident, True)

    def _error(self, _transaction, op, error, _details) -> bool:
        if cancellable.is_cancelled() or error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
            return False  # stop: a "continue" here would make run() report success (S0.2)
        ident = self.wanted.get(op.get_ref())
        if ident is not None:
            self._fail(ident, error.message)
        else:
            sdk.row(op.get_ref(), _("ERROR: {ref}: {error}").format(ref=short_name(op.get_ref()), error=error.message),
                    "failed")
        return True  # the other operations go on; "Skipping … due to previous error" comes here too

    def _fail(self, ident: str, message: str) -> None:
        self.failed[ident] = message
        sdk.item(ident, False, message)


def _hide_flags_warning() -> None:
    """Each `operation-done` makes PyGObject print a harmless g_value_get_flags assertion (S0.2): Kram's log would
    fill with it."""
    def handler(domain, level, message, _data=None) -> None:
        if "g_value_get_flags" not in (message or ""):
            GLib.log_default_handler(domain, level, message, None)
    GLib.log_set_handler("GLib-GObject", GLib.LogLevelFlags.LEVEL_CRITICAL | GLib.LogLevelFlags.LEVEL_WARNING,
                         handler, None)


def _by_installation(ids: list[str], prefix: str = "") -> dict[str, list[tuple[str, str]]]:
    """item ids → installation key → [(item id, ref)]."""
    out: dict[str, list[tuple[str, str]]] = {}
    for ident in ids:
        key, _sep, ref = ident.removeprefix(prefix).partition("/")
        if ref:
            out.setdefault(key, []).append((ident, ref))
    return out


def _transactions(groups: dict[str, list[tuple[str, str]]], add: Callable, kinds: Callable[[str, str], str],
                  counts: Run) -> None:
    """One transaction per installation; the system ones after polkit said they may run."""
    found = dict(installations())
    for key, wanted in groups.items():
        inst = found.get(key)
        if inst is None:
            for ident, _ref in wanted:
                counts._fail(ident, _("The installation is not there."))
            continue
        interaction = False
        if key != "user":
            actions = {kinds(ref, key) for _ident, ref in wanted}
            allowed = system_permission(actions)
            if allowed is None:
                sdk.error("denied", DENIED)
            interaction = not allowed
        run = Run({ref: ident for ident, ref in wanted})
        try:
            run.run(inst, lambda t, w=wanted, i=inst: add(t, i, w), interaction)
        finally:
            counts.ok |= run.ok
            counts.failed.update(run.failed)


def apply(req: dict) -> None:
    _hide_flags_warning()
    counts = Run({})

    def add(transaction: Flatpak.Transaction, inst: Flatpak.Installation, wanted) -> None:
        installed = {r.format_ref() for r in inst.list_installed_refs(cancellable)}
        for _ident, ref in wanted:
            if ref in installed:
                transaction.add_update(ref, None, None)
            elif (remote := _remote_with(inst, ref)) is not None:
                transaction.add_install(remote, ref, None)  # a new runtime an update needs

    def kinds(ref: str, key: str) -> str:
        kind = "app" if ref.startswith("app/") else "runtime"
        installed = {r.format_ref() for r in dict(installations())[key].list_installed_refs(cancellable)}
        return ACTION.format(kind=kind, what="update" if ref in installed else "install")
    try:
        _transactions(_by_installation(req.get("ids", [])), add, kinds, counts)
    except Cancelled:
        _answer_cancelled(counts)
    sdk.result(ok=len(counts.ok), failed=len(counts.failed))


def _answer_cancelled(counts: Run) -> None:
    if counts.ok:
        sdk.result(ok=len(counts.ok), failed=len(counts.failed))  # the part done before Cancel
    sdk.error("cancelled", _("Cancelled."))


def _remote_with(inst: Flatpak.Installation, ref: str) -> str | None:
    for remote in inst.list_remotes(cancellable):
        if not remote.get_disabled() and _cached_remote_ref(inst, remote.get_name(), ref) is not None:
            return remote.get_name()
    return None


# ---------------------------------------------------------------- cleanup-scan, cleanup

def du(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path, onerror=lambda _e: None):
        for name in files + dirs:
            try:
                total += os.lstat(os.path.join(root, name)).st_blocks * 512
            except OSError:
                pass
    return total


def only_native_messaging(folder: Path) -> bool:
    """plasma-browser-integration's files alone: it writes them again at the next login (S0.3)."""
    files = [Path(root, name) for root, _dirs, names in os.walk(folder) for name in names]
    return bool(files) and all(any(part in NATIVE_MESSAGING for part in f.relative_to(folder).parts) for f in files)


def var_app() -> Path:
    return Path.home() / ".var" / "app"


def installed_apps(found: list[tuple[str, Flatpak.Installation]]) -> set[str]:
    names = set()
    for _key, inst in found:
        try:
            names |= {r.get_name() for r in inst.list_installed_refs_by_kind(Flatpak.RefKind.APP, cancellable)}
        except GLib.Error as e:
            _raise_cancelled(e)
    return names


def cleanup_scan(_req: dict) -> None:
    items: list[dict] = []
    try:
        found = installations()
        for key, inst in found:
            items += _unused(key, inst)
        apps = installed_apps(found)
        if var_app().is_dir():
            for folder in sorted(var_app().iterdir()):
                if folder.is_dir() and not folder.is_symlink() and folder.name not in apps \
                        and not only_native_messaging(folder):
                    items.append({"id": f"data/{folder.name}",
                                  "title": _("Data of {app} (removed)").format(app=folder.name),
                                  "detail": str(folder), "size": du(folder), "safety": "review"})
        for key, inst in found:
            removed = Path(inst.get_path().get_path()) / ".removed"
            if removed.is_dir() and any(removed.iterdir()):
                items.append({"id": f"removed/{key}", "title": _("Old versions of updated apps ({installation})")
                              .format(installation=installation_name(key)),
                              "detail": _("Kept while they may still run; removed by the next update that installs "
                                          "something."), "size": du(removed), "safety": "info"})
    except Cancelled:
        sdk.error("cancelled", _("Cancelled."))
    sdk.result(items=items)


def _unused(key: str, inst: Flatpak.Installation) -> list[dict]:
    items = []
    try:
        unused = inst.list_unused_refs(None, cancellable)
        pinned = inst.list_pinned_refs(None, cancellable)
    except GLib.Error as e:
        _raise_cancelled(e)
        return []
    for ref in unused:
        _kind, name, _arch, branch = ref_parts(ref.format_ref())
        items.append({"id": f"unused/{key}/{ref.format_ref()}", "title": f"{ref.get_appdata_name() or name} {branch}",
                      "detail": _("Not used by any installed app ({installation}).").format(
                          installation=installation_name(key)),
                      "size": ref.get_installed_size(), "safety": "safe"})
    if pinned:
        items.append({"id": f"pinned/{key}", "title": ngettext(
            "{n} pinned runtime ({installation})", "{n} pinned runtimes ({installation})", len(pinned)).format(
            n=len(pinned), installation=installation_name(key)),
            "detail": _("Installed by hand, so never counted as unused: {refs}. Remove one with “flatpak uninstall” "
                        "when no app needs it.").format(refs=", ".join(r.format_ref() for r in pinned)),
            "safety": "info"})
    return items


def cleanup(req: dict) -> None:
    _hide_flags_warning()
    ids = [i for i in req.get("ids", []) if isinstance(i, str)]
    counts = Run({})
    try:
        unused = _by_installation([i for i in ids if i.startswith("unused/")], "unused/")
        # back to the item ids the request used
        unused = {key: [(f"unused/{ident}", ref) for ident, ref in wanted] for key, wanted in unused.items()}

        def add(transaction, _inst, wanted) -> None:
            for _ident, ref in wanted:
                transaction.add_uninstall(ref)

        def kinds(ref: str, _key: str) -> str:
            return ACTION.format(kind="app" if ref.startswith("app/") else "runtime", what="uninstall")
        _transactions(unused, add, kinds, counts)
        found = installations()
        apps = installed_apps(found)
        for ident in ids:
            if ident.startswith("data/"):
                if sdk.cancelled():
                    raise Cancelled
                _remove_data(ident, apps, counts)
            elif not ident.startswith("unused/"):
                counts._fail(ident, _("This is shown for your information: it cannot be removed here."))
    except Cancelled:
        _answer_cancelled(counts)
    sdk.result(ok=len(counts.ok), failed=len(counts.failed))


def _remove_data(ident: str, apps: set[str], counts: Run) -> None:
    app = ident.removeprefix("data/")
    folder = var_app() / app
    if not app or "/" in app or app in (".", "..") or app in apps:
        counts._fail(ident, _("{app} is installed: its data stays.").format(app=app))
        return
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != var_app().resolve():
        counts._fail(ident, _("{path} is not a folder of ~/.var/app.").format(path=folder))
        return
    sdk.progress(ident, "other")
    try:
        shutil.rmtree(folder)
    except OSError as e:
        counts._fail(ident, f"{folder}: {e.strerror or e}")
        return
    counts.ok.add(ident)
    sdk.item(ident, True)


COMMANDS = {"check": check, "apply": apply, "cleanup-scan": cleanup_scan, "cleanup": cleanup}


def main() -> None:
    req = sdk.read_request()
    command = req.get("command")
    if command not in COMMANDS:
        sdk.error("internal", f"unknown command {command!r}")
    try:
        COMMANDS[command](req)
    except GLib.Error as e:
        if cancellable.is_cancelled():
            sdk.error("cancelled", _("Cancelled."))
        sdk.error("internal", e.message)
