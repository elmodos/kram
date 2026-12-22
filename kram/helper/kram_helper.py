#!/usr/bin/python3 -I
"""Privileged helper for Kram. Runs as root via pkexec.

Deliberately standalone (only the stdlib and libdnf5): pkexec runs it with a clean environment, and this file
is the security boundary, so it should stay small enough to review in one sitting. The GUI imports
`build_goal` from here so its preview resolves exactly the same goal.

Protocol: one JSON request per line on stdin, JSON event lines on stdout.
  {"op": "ping"}
  {"op": "refresh", "repos": ["<repo id>", ...]}          re-download metadata of enabled repos (only of these,
                                                           when "repos" is given; they must be enabled)
  {"op": "transaction", "install": [...], "remove": [...], "upgrade": [...], "reinstall": [...],
   "downgrade": [...], "mark_user": [...], "mark_dep": [...], "upgrade_all": false,
   "group_install": [...], "group_install_optional": [...], "group_remove": [...], "group_upgrade": [...],
   "environment_install": [...], "environment_install_optional": [...], "environment_remove": [...],
   "environment_upgrade": [...], "revert": [<transaction id>], "exclude_weak": [...], "download_only": false,
   "test": false}
                                                           exclude_weak: names never pulled in as recommendations
                                                           group_*, environment_*: comps ids, as `dnf5 group
                                                           install ...`; *_optional: with --with-optional
                                                           revert: `dnf5 history undo <id>`, alone in the request;
                                                           "skip_unavailable": true leaves out what is gone
  {"op": "local_install", "path": "/abs/file.rpm", "sha256": "<hex>", "action": "install"|"reinstall"|"downgrade",
   "exclude_weak": [...], "test": false}                  one package file; see local_install()
  {"op": "repo_set_enabled", "repos": {"<repo id>": bool}}  persist via dnf5 config-manager, then load metadata
  {"op": "copr", "action": "enable"|"disable"|"remove", "project": "owner/name", "hub": "<host>"}
  {"op": "versionlock", "action": "add"|"delete", "names": ["<package name>", ...]}
                                                           `dnf5 versionlock add|delete`; add: installed packages only
  {"op": "repo_remove", "repos": ["<repo id>", ...]}      delete their .repo files; see repo_files_to_remove()
  {"op": "mirrors", "pin": {"repo": "<repo id>", "baseurl": "https://mirror/path/"|null}, "fastestmirror": bool}
                                                           pin: the repository downloads from that mirror only
                                                           (baseurl null: back to its metalink); fastestmirror: dnf's
                                                           own option; either may be left out; see set_mirrors()
  {"op": "find_leftovers"}                                 .rpmnew/.rpmsave/.rpmorig files in /etc ("done" has "files")
  {"op": "remove_leftovers", "paths": ["/etc/...rpmsave", ...]}   see check_leftover()
  {"op": "clean_cache", "target": "dnf_packages"|"dnf_metadata"|"packagekit"}   see clean_cache()
  {"op": "answer", "id": N, "yes": bool}                   reply to a "question" event (only while asked)
  {"op": "cancel"}                                         stop a transaction or local_install while it loads the
                                                           repositories or downloads the packages, or a refresh
                                                           while it downloads the metadata; its "done" has stage
                                                           "cancelled". Ignored once the rpm transaction has started
                                                           ("rpm" event, step "prepare"), by the other requests, and
                                                           between requests
  {"op": "quit"}
Events: {"event": "log"|"resolved"|"download"|"rpm"|"question"|"done", ...}; every request ends with "done".
A scriptlet is "rpm" step "script" when it starts and step "script_done" when it ends, with its "output" (stdout and
stderr, as libdnf5 captured them) and rpm's "code": 0 fine, 1 failed but rpm went on, 2 failed (a "log" with key
"script_error" follows). The scriptlet's own exit code is not reported by rpm.
The first "rpm" event, step "prepare", has "scripts": how many scriptlets the packages bring (expected_scripts()).
The "done" of refresh, repo_set_enabled, copr enable and mirrors has "failed_repos": [{"id", "name", "error"}], the
repositories whose metadata could not be downloaded and were skipped (skip_if_unavailable); it stays ok. refresh's
also says "all_failed". A transaction logs them ("repos_skipped") before it resolves.
A "done" with stage "locked" (and "process": "dnf5 (pid 71)") means another package operation holds rpm.
A "done" with stage "packagekit" (and "reason": "offline"|"transaction") means its cache must not be touched now.
"log" events, and a failed "done" with its own message, carry an English "text"/"error" plus a "key" and "params" so
the GUI can show Kram's messages translated. What libdnf5 and dnf5 say comes as they say it: in the user's language
where dnf has a translation (pkexec keeps LANG/LC_*, and main() turns LC_MESSAGES on).
"""
import configparser
import errno
import fcntl
import glob
import hashlib
import hmac
import json
import locale
import os
import pwd
import re
import select
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time

# Specs are package names or NEVRAs. No '/', so no file paths or URLs can be smuggled in.
SPEC_RE = re.compile(r"^[A-Za-z0-9_.+:~^-]{1,256}$")
MAX_SPECS = 5000
# repo ids as dnf allows them (copr ids contain ':'); additionally checked against the configured repos
REPO_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,199}$")
# `dnf5 copr` arguments; must match kram.core.copr
# first characters alphanumeric: an argument starting with "-" would be parsed as an option
COPR_PROJECT_RE = re.compile(r"^@?[A-Za-z0-9][A-Za-z0-9_.+-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.+-]{0,99}$")
COPR_HUB_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,252}$")
COPR_DEFAULT_HUB = "copr.fedorainfracloud.org"
COPR_ACTIONS = ("enable", "disable", "remove")
# `dnf5 versionlock` package names; must match kram.backends.dnf.versionlock.NAME_RE. Never starting with "-"
LOCK_NAME_RE = re.compile(r"^[A-Za-z0-9_+][A-Za-z0-9_.+~^-]{0,255}$")
LOCK_ACTIONS = ("add", "delete")
SPEC_FIELDS = ("install", "remove", "upgrade", "reinstall", "downgrade", "mark_user", "mark_dep")
# comps group ids (`dnf5 group install <id>`); must match kram.core.marks.GROUP_ID_RE
GROUP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,199}$")
# group_* name groups, environment_* environments; *_install_optional installs with --with-optional
GROUP_FIELDS = ("group_install", "group_install_optional", "group_remove", "group_upgrade",
                "environment_install", "environment_install_optional", "environment_remove", "environment_upgrade")

# local_install: where the helper keeps its private copy of the package file while it installs it
LOCAL_DIR = "/var/cache/kram"
MAX_LOCAL_RPM = 16 << 30  # bytes; games and IDEs ship rpms of several GB
FREE_SPACE_MARGIN = 256 << 20
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LOCAL_ACTIONS = ("install", "reinstall", "downgrade")
# ioctl: copy-on-write clone (btrfs, XFS)
FICLONE = 0x40049409
# held (fcntl write lock) while libdnf5 / rpm run a transaction
TRANSACTION_LOCKS = ("/run/dnf/rpmtransaction.lock", "/usr/lib/sysimage/rpm/.rpm.lock", "/var/lib/rpm/.rpm.lock")
COPY_CHUNK = 1 << 20

# repo_remove: the only directory Kram deletes a .repo file from; /usr/share/dnf5/repos.d and /etc/distro.repos.d
# belong to the distribution
REPO_DIR = "/etc/yum.repos.d"
# where `dnf5 config-manager setopt` keeps the options it sets, e.g. a repository's "enabled"
CONFIG_MANAGER_OVERRIDES = "/etc/dnf/repos.override.d/99-config_manager.repo"
MAX_REMOVE_REPOS = 100
# a mirror's address for a pinned repository (mirrors); must match kram.backends.dnf.mirrors.BASEURL_RE. No variables, query,
# credentials or spaces: the value is written into a .repo file that root reads
BASEURL_RE = re.compile(r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?"
                        r"(?:/[A-Za-z0-9._~%+/-]*)?/$")
MIRROR_OPTIONS = ("baseurl", "metalink", "mirrorlist")

# rpm's copies of changed configuration files: the new default it did not apply (.rpmnew), the user's version it put
# aside (.rpmsave, .rpmorig)
LEFTOVER_SUFFIXES = (".rpmnew", ".rpmsave", ".rpmorig")
LEFTOVER_ROOT = "/etc"
MAX_LEFTOVERS = 1000

CLEAN_TARGETS = ("dnf_packages", "dnf_metadata", "packagekit")
PACKAGEKIT_CACHE = "/var/cache/PackageKit"
PACKAGEKIT_BUS_NAME = "org.freedesktop.PackageKit"
# an offline update or system upgrade is waiting for a reboot and will install rpms from PackageKit's cache
OFFLINE_MARKERS = ("/system-update", "/var/lib/PackageKit/prepared-update", "/var/lib/PackageKit/prepared-upgrade")
BUS_TIMEOUT = 5  # s

PROGRESS_INTERVAL = 0.1  # s; progress callbacks fire hundreds of times per file, the GUI needs ~10/s
MAX_SCRIPT_OUTPUT = 32 << 10  # characters of a scriptlet's output sent to the GUI: its end, where an error is

_proto = None  # private copy of the original stdout, see main()
# set when the GUI closed its end of the pipes (it crashed, was killed, or the session ended). A write to a closed pipe
# raises from inside rpm's callbacks, which aborts the process in the middle of a transaction, so from then on the
# helper discards its output and finishes the work it has started.
_gui_gone = False
# run_goal: the GUI may cancel the request (_cancellable) and has asked to (_cancelled), see cancel_requested()
_cancellable = False
_cancelled = False


def _drop_gui() -> None:
    """Route fds 1 and 2 to /dev/null: rpm scriptlets write to them directly, and a write to a closed pipe there
    would raise SIGPIPE in C code."""
    global _proto, _gui_gone
    _gui_gone = True
    null = open(os.devnull, "w")
    for fd in (1, 2):
        try:
            os.dup2(null.fileno(), fd)
        except OSError:
            pass
    # close the broken pipe here: left to the garbage collector, its flush fails again and prints a traceback
    old, _proto = _proto, null
    try:
        old.close()
    except (OSError, ValueError):
        pass


class Input:
    """The GUI's request lines from `fd` (stdin), read without Python's buffering: `cancel_requested` looks for a
    cancel from inside the download callbacks, without blocking, and must not leave a line in a buffer it cannot
    see. Lines it reads that are no cancel wait here for `readline`."""

    def __init__(self, fd: int = 0):
        self._fd = fd
        self._buffer = b""
        self._lines: list[bytes] = []
        self._eof = False

    def _read(self) -> None:
        try:
            chunk = os.read(self._fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            self._eof = True
            if self._buffer:  # a last line without its newline
                self._lines.append(self._buffer)
                self._buffer = b""
            return
        *lines, self._buffer = (self._buffer + chunk).split(b"\n")
        self._lines.extend(line + b"\n" for line in lines)

    def readline(self) -> str:
        """The next line with its newline, blocking; "" at the end of the input."""
        while not self._lines and not self._eof:
            self._read()
        return self._lines.pop(0).decode(errors="replace") if self._lines else ""

    def take_cancel(self) -> bool:
        """Read what has arrived, without blocking; True if it holds a cancel, which is taken out."""
        while not self._eof:
            try:
                ready, _w, _x = select.select([self._fd], [], [], 0)
            except (OSError, ValueError):
                break
            if not ready:
                break
            self._read()
        kept = [line for line in self._lines if not is_cancel(line)]
        found = len(kept) != len(self._lines)
        self._lines = kept
        return found


def is_cancel(line: str | bytes) -> bool:
    try:
        req = json.loads(line)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False
    return isinstance(req, dict) and req.get("op") == "cancel"


_input = Input()


def cancel_requested() -> bool:
    """Whether the GUI has cancelled the request, while it may (`_cancellable`). Cheap enough for every download
    callback: one select() without a timeout."""
    global _cancelled
    if not _cancellable:
        return False
    if not _cancelled:
        _cancelled = _input.take_cancel()
    return _cancelled


def emit(event: str, **fields) -> None:
    if _gui_gone:
        return
    try:
        _proto.write(json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n")
        _proto.flush()
    except (OSError, ValueError):  # BrokenPipeError, or a closed file
        _drop_gui()


def log(key: str, template: str, **params) -> None:
    emit("log", key=key, params=params, text=template.format(**params))


def fail(stage: str, key: str, template: str, details: list[str] | None = None, **params) -> None:
    """A failed "done" with a message of Kram's own, translated by the GUI like the "log" events."""
    extra = {"details": details} if details else {}
    emit("done", ok=False, stage=stage, key=key, params=params, error=template.format(**params), **extra)


class ProtocolError(Exception):
    pass


def human_size(n: int) -> str:
    """As the GUI writes sizes (kram.app.columns.human_size): for the messages sent from here."""
    if n < 1024:
        return f"{n} B"
    size = float(n)
    for unit in ("kB", "MB", "GB"):
        size /= 1024
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
    return f"{n} B"


def mount_point(path: str) -> str:
    """The mount point of the filesystem `path` is on; a path that does not exist yet (a fresh cache) counts as on
    the filesystem of its nearest existing parent."""
    p = os.path.realpath(path)
    while not os.path.exists(p):
        p = os.path.dirname(p)
    while not os.path.ismount(p):
        p = os.path.dirname(p)
    return p


def space_shortfall(download: int, install: int, cache_dir: str, root: str = "/") -> list[tuple[str, int]]:
    """[(mount point, bytes missing)] for a transaction that downloads `download` bytes into `cache_dir` and then
    takes `install` more bytes on `root` (net: what it installs less what it removes). On one filesystem both
    count together: the downloaded packages stay in the cache until the transaction is done. Shared with the GUI's
    review; rpm checks again, per file system, before it changes anything."""
    needs: dict[int, list] = {}
    for path, n in ((cache_dir, download), (root, install)):
        if n > 0:
            mount = mount_point(path)
            needs.setdefault(os.stat(mount).st_dev, [mount, 0])[1] += n
    missing = []
    for mount, n in needs.values():
        st = os.statvfs(mount)
        free = st.f_bavail * st.f_frsize
        if n > free:
            missing.append((mount, n - free))
    return missing


def transaction_space(tr, cache_dir_of=lambda path: path) -> tuple[int, int]:
    """(bytes still to download, net bytes installed) of a resolved libdnf5 transaction. Packages already in the
    cache are not downloaded again; `cache_dir_of` maps a package's cache path to where the helper keeps it (the GUI
    resolves as a user, with a cache of its own)."""
    import libdnf5

    T = libdnf5.transaction
    inbound = (T.TransactionItemAction_INSTALL, T.TransactionItemAction_UPGRADE, T.TransactionItemAction_DOWNGRADE,
               T.TransactionItemAction_REINSTALL)
    outbound = (T.TransactionItemAction_REPLACED, T.TransactionItemAction_REMOVE)
    download = install = 0
    for tp in tr.get_transaction_packages():
        p, act = tp.get_package(), tp.get_action()
        if act in inbound:
            install += p.get_install_size()
            if not os.path.exists(cache_dir_of(p.get_package_path())):
                download += p.get_download_size()
        elif act in outbound:
            install -= p.get_install_size()
    return download, install


def specs(req: dict, field: str) -> list[str]:
    value = req.get(field, [])
    if not isinstance(value, list) or len(value) > MAX_SPECS:
        raise ProtocolError(f"{field}: expected a list of at most {MAX_SPECS} specs")
    for s in value:
        if not isinstance(s, str) or not SPEC_RE.match(s):
            raise ProtocolError(f"{field}: invalid package spec {s!r}")
    return value


def group_ids(req: dict, field: str) -> list[str]:
    value = req.get(field, [])
    if not isinstance(value, list) or len(value) > MAX_SPECS:
        raise ProtocolError(f"{field}: expected a list of at most {MAX_SPECS} group ids")
    for s in value:
        if not isinstance(s, str) or not GROUP_ID_RE.match(s):
            raise ProtocolError(f"{field}: invalid group id {s!r}")
    return value


def revert_ids(req: dict) -> list[int]:
    value = req.get("revert", [])
    if not isinstance(value, list) or len(value) > 1 or not all(
            type(v) is int and 0 < v < 1 << 62 for v in value):
        raise ProtocolError("revert: expected a list of one transaction id")
    return value


def check_bools(req: dict, *keys: str) -> None:
    """A flag that is not a real boolean is refused: "upgrade_all": "false" would otherwise upgrade everything."""
    for key in keys:
        if key in req and not isinstance(req[key], bool):
            raise ProtocolError(f"{key}: expected true or false")


def validate(req: dict) -> dict[str, list]:
    check_bools(req, "upgrade_all", "test", "download_only")
    fields: dict[str, list] = {f: specs(req, f) for f in SPEC_FIELDS}
    fields |= {f: group_ids(req, f) for f in GROUP_FIELDS}
    fields["revert"] = revert_ids(req)
    if fields["revert"] and (req.get("upgrade_all") or any(v for f, v in fields.items() if f != "revert")):
        raise ProtocolError("revert: a transaction is reverted alone")
    if not isinstance(req.get("skip_unavailable", False), bool):
        raise ProtocolError("skip_unavailable: expected true or false")
    if not (req.get("upgrade_all") or any(fields.values())):
        raise ProtocolError("empty transaction")
    fields["exclude_weak"] = specs(req, "exclude_weak")
    return fields


def build_goal(base, req: dict):
    """Request -> libdnf5 Goal. Shared with the GUI's unprivileged preview.

    `exclude_weak` is added to the base's exclude_from_weak config (`dnf --setopt=exclude_from_weak=`): those
    packages are not installed as recommendations, but still as hard dependencies, and the solver does not swap
    in another alternative of an "(a or b)" recommendation. A long-lived base must restore the option itself."""
    import libdnf5

    fields = validate(req)
    upgrade_all = bool(req.get("upgrade_all"))
    if fields["exclude_weak"]:
        config = base.get_config()
        config.exclude_from_weak = (*config.exclude_from_weak, *fields["exclude_weak"])
    goal = libdnf5.base.Goal(base)
    if fields["revert"]:
        # `dnf5 history undo`: the packages and the comps groups and environments back as they were
        tid = fields["revert"][0]
        transactions = libdnf5.transaction.TransactionHistory(base).list_transactions(tid, tid)
        if len(transactions) != 1:
            raise ProtocolError(f"revert: no transaction {tid}")
        settings = libdnf5.base.GoalJobSettings()
        # `dnf5 history undo --skip-unavailable`: what needs a version no repository has any more is left out
        settings.set_skip_unavailable(bool(req.get("skip_unavailable")))
        goal.add_revert_transactions(transactions, settings)
        return goal
    for s in fields["install"]:
        goal.add_install(s)
    for s in fields["upgrade"]:
        goal.add_upgrade(s)
    for s in fields["reinstall"]:
        goal.add_reinstall(s)
    for s in fields["downgrade"]:
        goal.add_downgrade(s)
    for s in fields["remove"]:
        goal.add_remove(s)
    for s in fields["mark_user"]:
        goal.add_rpm_reason_change(s, libdnf5.transaction.TransactionItemReason_USER)
    for s in fields["mark_dep"]:
        goal.add_rpm_reason_change(s, libdnf5.transaction.TransactionItemReason_DEPENDENCY)
    if any(fields[f] for f in GROUP_FIELDS):
        # by id only, groups and environments apart: "kde-desktop" must not also match an environment or a
        # translated group name. Package types stay the configured default (mandatory, default, conditional), as
        # with `dnf5 group install`, unless optional ones are asked for: those also bring an environment's optional
        # groups, as --with-optional does
        comps = libdnf5.comps
        with_optional = (comps.PackageType_MANDATORY | comps.PackageType_DEFAULT | comps.PackageType_CONDITIONAL
                         | comps.PackageType_OPTIONAL)
        user = libdnf5.transaction.TransactionItemReason_USER

        def settings(environments: bool, optional: bool = False):
            s = libdnf5.base.GoalJobSettings()
            s.set_group_with_id(True)
            s.set_group_with_name(False)
            s.set_group_search_groups(not environments)
            s.set_group_search_environments(environments)
            if optional:
                s.set_group_package_types(with_optional)
            return s
        for kind, environments in (("group", False), ("environment", True)):
            for gid in fields[f"{kind}_install"]:
                goal.add_group_install(gid, user, settings(environments))
            for gid in fields[f"{kind}_install_optional"]:
                goal.add_group_install(gid, user, settings(environments, optional=True))
            for gid in fields[f"{kind}_upgrade"]:
                goal.add_group_upgrade(gid, settings(environments))
            for gid in fields[f"{kind}_remove"]:
                goal.add_group_remove(gid, user, settings(environments))
    if upgrade_all:
        goal.add_rpm_upgrade()
    return goal


def validate_local(req: dict) -> tuple[str, str, str, list[str]]:
    path, digest, action = req.get("path"), req.get("sha256"), req.get("action", "install")
    check_bools(req, "test")
    if not isinstance(path, str) or not path.startswith("/") or not path.endswith(".rpm") \
            or len(path) > 4096 or "\0" in path:
        raise ProtocolError("path: expected an absolute path to a .rpm file")
    if not isinstance(digest, str) or not SHA256_RE.match(digest):
        raise ProtocolError("sha256: expected 64 lowercase hex digits")
    if action not in LOCAL_ACTIONS:
        raise ProtocolError(f"action: expected one of {', '.join(LOCAL_ACTIONS)}")
    return path, digest, action, specs(req, "exclude_weak")


def cmdline_package(base, path: str):
    """Add a package file to the base's @commandline repo and return its Package."""
    import libdnf5

    # libdnf5 makes <cachedir>/@commandline-<hash>/packages even for a local file; the catalog's Base points at
    # the root-owned system cache, so for a normal user the repo is created in their own cache instead
    config = base.get_config()
    system = config.cachedir
    if os.geteuid() != 0:
        config.cachedir = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "kram", "cmdline")
    try:
        base.get_repo_sack().add_cmdline_packages([path])  # its returned map is opaque in the Python bindings
    finally:
        config.cachedir = system
    query = libdnf5.rpm.PackageQuery(base)
    query.filter_repo_id(["@commandline"])
    found = [p for p in query if p.get_package_path() == path]
    if not found:
        raise LocalFileError("not an rpm package")
    return found[-1]


def local_goal(base, package, action: str, exclude_weak: list[str]):
    """A package from `cmdline_package` -> Goal. Shared with the GUI's preview of the file; `exclude_weak` as in
    `build_goal`."""
    import libdnf5

    if exclude_weak:
        config = base.get_config()
        config.exclude_from_weak = (*config.exclude_from_weak, *exclude_weak)
    goal = libdnf5.base.Goal(base)
    {"install": goal.add_rpm_install, "reinstall": goal.add_rpm_reinstall,
     "downgrade": goal.add_rpm_downgrade}[action](package)
    return goal


class LocalFileError(Exception):
    pass


def open_as_caller(path: str) -> tuple[int, int]:
    """Open `path` with the rights of the user who ran pkexec, never with root's: (fd, size).

    The path comes from the GUI, so root must not read a file the user could not read themselves. A symlink as
    the last component, a FIFO or a device is refused too."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    if os.geteuid() != 0:
        fd = os.open(path, flags)
    else:
        try:
            user = pwd.getpwuid(int(os.environ["PKEXEC_UID"]))
        except (KeyError, ValueError) as e:
            raise LocalFileError("unknown caller (PKEXEC_UID)") from e
        groups = os.getgroups()
        os.setgroups(os.getgrouplist(user.pw_name, user.pw_gid))
        os.setegid(user.pw_gid)
        os.seteuid(user.pw_uid)
        try:
            fd = os.open(path, flags)
        finally:
            os.seteuid(0)
            os.setegid(0)
            os.setgroups(groups)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_LOCAL_RPM:
        os.close(fd)
        raise LocalFileError("not a regular file" if not stat.S_ISREG(st.st_mode) else "file too large")
    return fd, st.st_size


def _write_all(fd: int, data: bytes) -> None:
    """os.write may write less than it was given (it does on a full disk): write until all of it is written."""
    view = memoryview(data)
    while view:
        try:
            n = os.write(fd, view)
        except OSError as e:
            if e.errno == errno.ENOSPC:
                raise LocalFileError(f"not enough free space in {LOCAL_DIR} for a copy of the package") from None
            raise
        view = view[n:]


def clone_file(src: int, size: int, workdir: str) -> tuple[str, str]:
    """Private copy of the open file in `workdir`: (path, sha256 of the copy).

    A reflink is instant and takes no space; otherwise copy, after checking the free space. The hash is of the
    copy, which the user can no longer change, so it is exactly what gets installed."""
    dst = os.path.join(workdir, "package.rpm")
    out = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    digest = hashlib.sha256()
    try:
        try:
            fcntl.ioctl(out, FICLONE, src)
        except OSError:
            vfs = os.statvfs(workdir)
            if vfs.f_bavail * vfs.f_frsize < size + FREE_SPACE_MARGIN:
                raise LocalFileError(f"not enough free space in {LOCAL_DIR} for a copy of the package") from None
            copied = 0
            while chunk := os.read(src, COPY_CHUNK):
                copied += len(chunk)
                if copied > MAX_LOCAL_RPM:
                    raise LocalFileError("file too large") from None
                digest.update(chunk)
                _write_all(out, chunk)
            return dst, digest.hexdigest()
    finally:
        os.close(out)
    if os.stat(dst).st_size > MAX_LOCAL_RPM:
        raise LocalFileError("file too large")
    with open(dst, "rb") as f:
        while chunk := f.read(COPY_CHUNK):
            digest.update(chunk)
    return dst, digest.hexdigest()


def private_workdir() -> str:
    os.makedirs(LOCAL_DIR, mode=0o700, exist_ok=True)
    st = os.lstat(LOCAL_DIR)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
        raise LocalFileError(f"{LOCAL_DIR} must be a directory owned by root with mode 0700")
    return tempfile.mkdtemp(prefix="local-", dir=LOCAL_DIR)


def make_base(download_cb=None, load=True):
    import libdnf5
    base = libdnf5.base.Base()
    base.load_config()
    base.setup()
    if download_cb is not None:
        base.set_download_callbacks(libdnf5.repo.DownloadCallbacksUniquePtr(download_cb))
    base.get_repo_sack().create_repos_from_system_configuration()
    if load:
        base.get_repo_sack().load_repos()
    return base


def ask(question_id: int, **fields) -> bool:
    """Send a question and block until the GUI answers it. Anything else, or EOF, means no."""
    if _gui_gone:
        return False
    emit("question", id=question_id, **fields)
    if _gui_gone:  # the question could not be sent: nobody is there to answer it
        return False
    global _cancelled
    line = _input.readline()
    while is_cancel(line):  # sent before the question reached the GUI: the request stops after the answer
        _cancelled = True
        line = _input.readline()
    try:
        reply = json.loads(line)
    except json.JSONDecodeError:
        return False
    return isinstance(reply, dict) and reply.get("op") == "answer" and reply.get("id") == question_id \
        and reply.get("yes") is True


def refresh(req: dict | None = None) -> None:
    """Expire the enabled repos (or only those in "repos") and load them: the expired ones download their metadata
    again, the rest load from the cache."""
    only = (req or {}).get("repos")
    if only is not None:
        if not isinstance(only, list) or not 0 < len(only) <= 500:
            raise ProtocolError("repos: expected a non-empty list of repo ids")
        for repo_id in only:
            if not isinstance(repo_id, str) or not REPO_ID_RE.match(repo_id):
                raise ProtocolError(f"repos: invalid repo id {repo_id!r}")
    import libdnf5
    download_cb = DownloadProgress()
    base = make_base(download_cb, load=False)
    enabled = [repo for repo in libdnf5.repo.RepoQuery(base) if repo.is_enabled()]
    if only is not None:
        missing = sorted(set(only) - {repo.get_id() for repo in enabled})
        if missing:
            raise ProtocolError(f"repos: not enabled: {', '.join(missing)}")
        enabled = [repo for repo in enabled if repo.get_id() in only]
    for repo in enabled:
        repo.expire()
    log("refreshing", "Refreshing repository metadata…")
    # the GUI may cancel while the metadata downloads: an unreachable mirror can keep librepo waiting for its
    # timeout. The repositories not refreshed by then keep the metadata they had
    if not run_cancellable(base.get_repo_sack().load_repos, emit_refresh_cancelled):
        return
    failed = failed_repos(base, download_cb)
    emit("done", ok=True, failed_repos=failed, all_failed=bool(failed) and len(failed) >= len(enabled))


def run_cancellable(work, cancelled) -> bool:
    """Run `work()` while the GUI may cancel (cancel_requested); False after a cancel, whose "done" `cancelled()`
    has sent. The download callbacks abort on a cancel: libdnf5 then raises, or skips the repositories it could not
    load (skip_if_unavailable) without a word, so a cancel is looked for after `work` either way."""
    global _cancellable, _cancelled
    _cancellable, _cancelled = True, False
    try:
        work()
        stopped = cancel_requested()
    except Exception:
        if not cancel_requested():
            raise
        stopped = True  # libdnf5's error for the aborted download says nothing the user does not know
    finally:
        _cancellable = False
    if stopped:
        cancelled()
    return not stopped


def failed_repos(base, download_cb) -> list[dict]:
    """The enabled repositories whose metadata download ended in an error. Fedora sets skip_if_unavailable, so
    libdnf5 skips them without raising: only the download callbacks tell, by the description, which is the
    repository's name (its id when it has none)."""
    import libdnf5
    errors: dict[str, str] = {}
    for description, error in download_cb.failed:
        errors.setdefault(description, error)
    found = []
    for repo in libdnf5.repo.RepoQuery(base):
        if not repo.is_enabled() or repo.get_id() == "@System":
            continue
        key = next((k for k in (repo.get_name(), repo.get_id()) if k in errors), None)
        if key is not None:
            found.append({"id": repo.get_id(), "name": repo.get_name() or repo.get_id(), "error": errors[key]})
    return found


def run_command(argv: list[str]) -> bool:
    """Run a dnf5 subcommand (argv only, never a shell); its output goes to the log."""
    log("command", "Running: {command}", command=" ".join(argv))
    proc = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    for line in (proc.stdout + proc.stderr).splitlines():
        if line.strip():
            emit("log", text=line)
    return proc.returncode == 0


def load_metadata() -> list[dict]:
    """Load (downloading what is missing) metadata of the enabled repos, e.g. after enabling one: the repositories
    that could not be downloaded (failed_repos), for the "done"."""
    log("loading_repos", "Loading repositories…")
    download_cb = DownloadProgress()
    return failed_repos(make_base(download_cb), download_cb)


def set_repos_enabled(req: dict) -> None:
    repos = req.get("repos")
    if not isinstance(repos, dict) or not 0 < len(repos) <= 500:
        raise ProtocolError("repos: expected a non-empty object of repo id -> bool")
    for repo_id, enabled in repos.items():
        if not REPO_ID_RE.match(repo_id) or not isinstance(enabled, bool):
            raise ProtocolError(f"repos: invalid entry {repo_id!r}")
    import libdnf5
    # keep `base` referenced while iterating: RepoQuery holds weak pointers into it, and a collected Base
    # makes libdnf5 abort on "Dereferencing an invalidated WeakPtr"
    base = make_base(load=False)
    known = {r.get_id() for r in libdnf5.repo.RepoQuery(base)}
    unknown = sorted(set(repos) - known)
    if unknown:
        raise ProtocolError(f"repos: not configured: {', '.join(unknown)}")
    for repo_id, enabled in sorted(repos.items()):
        if not run_command(["dnf5", "-q", "-y", "config-manager", "setopt", f"{repo_id}.enabled={int(enabled)}"]):
            fail("config", "repo_not_changed", "Could not change repository {repo}", repo=repo_id)
            return
    failed = []
    if any(repos.values()):
        failed = load_metadata()
    emit("done", ok=True, failed_repos=failed)


def set_mirrors(req: dict) -> None:
    """Pin a repository to one mirror, or let libdnf5 choose again; switch dnf's fastestmirror option.

    Pinning is what a person does by hand: `baseurl` is the mirror and the `metalink` and `mirrorlist` are emptied,
    through `dnf5 config-manager`, so it lands in the same override file as every other change of Kram and is as easy
    to undo with `unsetopt`. The repository gets a cache of its own for the new address, so its metadata is
    downloaded again (not when only fastestmirror changed)."""
    pin, fastest = req.get("pin"), req.get("fastestmirror")
    if pin is None and fastest is None:
        raise ProtocolError("mirrors: nothing to change")
    if fastest is not None and not isinstance(fastest, bool):
        raise ProtocolError("mirrors: fastestmirror must be true or false")
    if pin is not None:
        if not isinstance(pin, dict):
            raise ProtocolError("mirrors: pin must be an object")
        repo_id, baseurl = pin.get("repo"), pin.get("baseurl")
        if not isinstance(repo_id, str) or not REPO_ID_RE.match(repo_id):
            raise ProtocolError(f"mirrors: invalid repo id {repo_id!r}")
        if baseurl is not None and (not isinstance(baseurl, str) or not BASEURL_RE.match(baseurl)):
            raise ProtocolError(f"mirrors: invalid baseurl {baseurl!r}")
        import libdnf5
        base = make_base(load=False)  # keep it referenced: RepoQuery holds weak pointers into it
        if repo_id not in {r.get_id() for r in libdnf5.repo.RepoQuery(base)}:
            raise ProtocolError(f"mirrors: not configured: {repo_id}")
        if baseurl is None:
            argv = ["unsetopt", *(f"{repo_id}.{name}" for name in MIRROR_OPTIONS)]
        else:
            argv = ["setopt", f"{repo_id}.baseurl={baseurl}", f"{repo_id}.metalink=", f"{repo_id}.mirrorlist="]
        if not run_command(["dnf5", "-q", "-y", "config-manager", *argv]):
            fail("config", "mirror_not_changed", "Could not change the mirror of {repo}", repo=repo_id)
            return
    if fastest is not None:
        option = "setopt" if fastest else "unsetopt"
        if not run_command(["dnf5", "-q", "-y", "config-manager", option, f"fastestmirror{'=1' if fastest else ''}"]):
            fail("config", "fastestmirror_not_changed", "Could not change the fastest mirror option")
            return
    failed = []
    if pin is not None:
        failed = load_metadata()
    emit("done", ok=True, failed_repos=failed)


def copr(req: dict) -> None:
    action, project, hub = req.get("action"), req.get("project"), req.get("hub") or COPR_DEFAULT_HUB
    if action not in COPR_ACTIONS:
        raise ProtocolError(f"copr: unknown action {action!r}")
    if not isinstance(project, str) or not COPR_PROJECT_RE.match(project):
        raise ProtocolError(f"copr: invalid project {project!r}")
    if not isinstance(hub, str) or not COPR_HUB_RE.match(hub):
        raise ProtocolError(f"copr: invalid hub {hub!r}")
    argv = ["dnf5", "-y", "copr"]
    if hub != COPR_DEFAULT_HUB:
        argv.append(f"--hub={hub}")
    if not run_command(argv := [*argv, action, project]):
        fail("copr", "command_failed", "Command failed: {command}", command=" ".join(argv))
        return
    failed = []
    if action == "enable":
        failed = load_metadata()
    emit("done", ok=True, failed_repos=failed)


def versionlock(req: dict) -> None:
    """Lock installed packages to their installed versions, or remove every lock entry of the names.

    `dnf5 versionlock add` on a package that is not installed locks it to every version the repositories have, which
    locks nothing: such names are refused."""
    action, names = req.get("action"), req.get("names")
    if action not in LOCK_ACTIONS:
        raise ProtocolError(f"versionlock: unknown action {action!r}")
    if not isinstance(names, list) or not 0 < len(names) <= MAX_SPECS:
        raise ProtocolError(f"versionlock: expected a list of 1 to {MAX_SPECS} package names")
    for name in names:
        if not isinstance(name, str) or not LOCK_NAME_RE.match(name):
            raise ProtocolError(f"versionlock: invalid package name {name!r}")
    names = sorted(set(names))
    if action == "add":
        missing = [n for n in names if subprocess.run(["rpm", "-q", "--quiet", n], stdin=subprocess.DEVNULL,
                                                      check=False).returncode != 0]
        if missing:
            fail("versionlock", "lock_not_installed", "Only installed packages can be locked: {names}",
                 names=", ".join(missing))
            return
    if not run_command(argv := ["dnf5", "-y", "versionlock", action, *names]):
        fail("versionlock", "command_failed", "Command failed: {command}", command=" ".join(argv))
        return
    emit("done", ok=True)


def rpm_owner(path: str) -> str | None:
    """Name of the package that owns `path`, None if none does."""
    proc = subprocess.run(["rpm", "-qf", "--qf", "%{NAME}\\n", "--", path], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=False)
    return (proc.stdout.split("\n", 1)[0].strip() or None) if proc.returncode == 0 else None


def repo_files_to_remove(requested: set[str], configured: dict[str, str], owner=rpm_owner,
                         repo_dir: str = REPO_DIR) -> list[str]:
    """The .repo files that removing the `requested` repo ids deletes (`configured`: repo id -> its file).

    Only a plain file of the user's own, right in `repo_dir`, that no package owns (a package's file comes back
    with its next update), and only when every repository it configures is requested: the GUI has shown the user
    all of them."""
    unknown = sorted(requested - configured.keys())
    if unknown:
        raise ProtocolError(f"repos: not configured: {', '.join(unknown)}")
    files = sorted({configured[r] for r in requested})
    for path in files:
        if os.path.normpath(path) != path or os.path.dirname(path) != repo_dir or not path.endswith(".repo"):
            raise ProtocolError(f"repos: {path or 'no file'} is not a file in {repo_dir}")
        try:
            st = os.lstat(path)
        except OSError as e:
            raise ProtocolError(f"repos: {path}: {e.strerror}") from e
        if not stat.S_ISREG(st.st_mode):
            raise ProtocolError(f"repos: {path} is not a regular file")
        others = sorted(r for r, p in configured.items() if p == path and r not in requested)
        if others:
            raise ProtocolError(f"repos: {path} also configures {', '.join(others)}")
        if package := owner(path):
            raise ProtocolError(f"repos: {path} belongs to the package {package}")
    return files


def overridden_options(repo_ids: set[str], path: str = CONFIG_MANAGER_OVERRIDES) -> list[str]:
    """`repo.option` names that `dnf5 config-manager setopt` has set for these repositories."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        return []
    return [f"{section}.{key}" for section in parser.sections() if section in repo_ids for key in parser[section]]


def remove_repos(req: dict) -> None:
    repos = req.get("repos")
    if (not isinstance(repos, list) or not 0 < len(repos) <= MAX_REMOVE_REPOS
            or not all(isinstance(r, str) and REPO_ID_RE.match(r) for r in repos)):
        raise ProtocolError(f"repos: expected a list of at most {MAX_REMOVE_REPOS} repo ids")
    import libdnf5
    base = make_base(load=False)  # referenced while iterating, see set_repos_enabled
    configured = {r.get_id(): r.get_repo_file_path() for r in libdnf5.repo.RepoQuery(base)}
    requested = set(repos)
    files = repo_files_to_remove(requested, configured)
    # while the repositories still exist: config-manager refuses options of an unknown one. A leftover only
    # clutters the file, so a failure here does not stop the removal
    if options := overridden_options(requested):
        run_command(["dnf5", "-q", "-y", "config-manager", "unsetopt", *options])
    for path in files:
        try:
            os.unlink(path)
        except OSError as e:
            fail("remove", "file_not_removed", "{path}: {error}", path=path, error=e.strerror)
            return
        log("file_removed", "Removed {path}", path=path)
    emit("done", ok=True)


def find_leftover_files(root: str = LEFTOVER_ROOT) -> tuple[list[dict], int]:
    """rpm's leftover copies below `root` (not following symlinks, not leaving its file system), and the number of
    folders that could not be read. Shared with the GUI, which searches what a normal user can read.

    Each file: path, size, mtime, and whether the file it is a copy of exists ("current"), which only a search
    that could read the folder can tell."""
    found, unreadable = [], [0]
    root_dev = os.lstat(root).st_dev if os.path.isdir(root) else None

    def skipped(_error: OSError) -> None:
        unreadable[0] += 1

    for directory, subdirs, names in os.walk(root, onerror=skipped):
        subdirs[:] = [d for d in subdirs if _same_device(os.path.join(directory, d), root_dev)]
        for name in names:
            if not name.endswith(LEFTOVER_SUFFIXES):
                continue
            path = os.path.join(directory, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) and len(found) < MAX_LEFTOVERS:
                found.append({"path": path, "size": st.st_size, "mtime": int(st.st_mtime),
                              "current": os.path.lexists(os.path.splitext(path)[0])})
    return sorted(found, key=lambda f: f["path"]), unreadable[0]


def _same_device(path: str, device: int | None) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_dev == device


def check_leftover(path: object, owner=rpm_owner, root: str = LEFTOVER_ROOT) -> str:
    """`path` if it is a leftover the helper may delete: a plain file below `root`, reached without a symlink, with
    one of rpm's suffixes, and owned by no package (rpm owns a few .rpmnew-looking files on purpose)."""
    if not isinstance(path, str) or not path.endswith(LEFTOVER_SUFFIXES) or not path.startswith(root + "/"):
        raise ProtocolError(f"paths: {path!r} is not a leftover in {root}")
    if os.path.normpath(path) != path or os.path.realpath(path) != path:
        raise ProtocolError(f"paths: {path} is not a plain path")
    try:
        st = os.lstat(path)
    except OSError as e:
        raise ProtocolError(f"paths: {path}: {e.strerror}") from e
    if not stat.S_ISREG(st.st_mode):
        raise ProtocolError(f"paths: {path} is not a regular file")
    if package := owner(path):
        raise ProtocolError(f"paths: {path} belongs to the package {package}")
    return path


def find_leftovers() -> None:
    files, unreadable = find_leftover_files()
    emit("done", ok=True, files=files, unreadable=unreadable)


def _unlink_leftover(path: str) -> None:
    """Delete a checked leftover through its directory fds. Each component is opened with O_NOFOLLOW from the root,
    so a directory swapped for a symlink after check_leftover() is refused rather than followed."""
    names = os.path.normpath(path).split(os.sep)[1:]
    fds = [os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)]
    try:
        for name in names[:-1]:
            fds.append(os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
        parent, basename = fds[-1], names[-1]
        if not stat.S_ISREG(os.lstat(basename, dir_fd=parent).st_mode):  # recheck: the name may have changed
            raise OSError(errno.EISDIR, "not a regular file", path)
        os.unlink(basename, dir_fd=parent)
    finally:
        for fd in fds:
            os.close(fd)


def remove_leftovers(req: dict) -> None:
    paths = req.get("paths")
    if not isinstance(paths, list) or not 0 < len(paths) <= MAX_LEFTOVERS:
        raise ProtocolError(f"paths: expected a list of at most {MAX_LEFTOVERS} paths")
    checked = [check_leftover(p) for p in paths]  # all of them before deleting any
    removed, failed = 0, []
    for path in checked:
        try:
            _unlink_leftover(path)
        except OSError as e:
            failed.append(f"{path}: {e.strerror}")
            continue
        log("file_removed", "Removed {path}", path=path)
        removed += 1
    if failed:
        fail("remove", "files_not_removed", "Files not removed: {count}", details=failed, count=len(failed))
    else:
        emit("done", ok=True)


def packagekit_rpms() -> list[tuple[str, int]]:
    """(path, size) of the downloaded packages in PackageKit's cache. Its metadata is left alone: a running daemon
    and Discover keep using it. Shared with the GUI, so the size it shows is what cleaning frees."""
    found = []
    for path in glob.glob(os.path.join(PACKAGEKIT_CACHE, "*", "metadata", "*", "packages", "*.rpm")):
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            found.append((path, st.st_size))
    return found


def _bus_call(*args: str) -> str | None:
    """Reply of a system bus method as busctl prints it ("b true"), None if the call failed."""
    try:
        proc = subprocess.run(["busctl", "--system", "call", *args], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=BUS_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def packagekit_blocker() -> str | None:
    """Why PackageKit's cache must not be cleaned now: "offline", "transaction", or None. Shared with the GUI."""
    if any(os.path.lexists(marker) for marker in OFFLINE_MARKERS):
        return "offline"
    # only a daemon that already runs is asked: the method call alone would start it through D-Bus activation
    if _bus_call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", "s",
                 PACKAGEKIT_BUS_NAME) != "b true":
        return None
    running = _bus_call(PACKAGEKIT_BUS_NAME, "/org/freedesktop/PackageKit", PACKAGEKIT_BUS_NAME, "GetTransactionList")
    return None if running == "ao 0" else "transaction"


def clean_packagekit() -> None:
    if reason := packagekit_blocker():
        emit("done", ok=False, stage="packagekit", reason=reason, error=f"PackageKit's cache is in use: {reason}")
        return
    removed, failed = 0, []
    for path, _size in packagekit_rpms():
        try:
            os.unlink(path)
        except OSError as e:
            failed.append(f"{path}: {e.strerror}")
        else:
            removed += 1
    log("files_removed", "Files removed: {count}", count=removed)
    if failed:
        fail("clean", "files_not_removed", "Files not removed: {count}", details=failed, count=len(failed))
    else:
        emit("done", ok=True)


def clean_cache(req: dict) -> None:
    """Clean one of a fixed set of caches; the GUI never names a path. "dnf_metadata" downloads the metadata again
    right away, because the GUI reads only this cache and would have no available packages without it."""
    target = req.get("target")
    if target not in CLEAN_TARGETS:
        raise ProtocolError(f"target: expected one of {', '.join(CLEAN_TARGETS)}")
    if holder := lock_holder():
        emit_locked(holder)
    elif target == "packagekit":
        clean_packagekit()
    elif not run_command(argv := ["dnf5", "clean", *(("packages",) if target == "dnf_packages"
                                                     else ("metadata", "dbcache"))]):
        fail("clean", "command_failed", "Command failed: {command}", command=" ".join(argv))
    elif target == "dnf_metadata":
        refresh()
    else:
        emit("done", ok=True)


def run_transaction(req: dict) -> None:
    validate(req)  # before the slow repo loading
    run_goal(lambda base: build_goal(base, req), test=bool(req.get("test")),
             download_only=bool(req.get("download_only")))


def local_install(req: dict) -> None:
    """Install one package file: opened with the caller's rights, cloned into a root-only directory, and
    installed only if the copy's sha256 is the one the GUI showed the user."""
    path, expected, action, exclude_weak = validate_local(req)
    try:
        fd, size = open_as_caller(path)
    except (OSError, LocalFileError) as e:
        emit("done", ok=False, stage="file", error=f"{path}: {getattr(e, 'strerror', None) or e}")
        return
    workdir = None
    try:
        workdir = private_workdir()
        log("copying_package", "Copying {name}…", name=os.path.basename(path))
        copy, actual = clone_file(fd, size, workdir)
        if not hmac.compare_digest(actual, expected):
            fail("file", "file_changed", "{path}: the file changed after it was checked", path=path)
            return
        run_goal(lambda base: local_goal(base, cmdline_package(base, copy), action, exclude_weak),
                 test=bool(req.get("test")), download_only=False)
    except LocalFileError as e:
        emit("done", ok=False, stage="file", error=f"{path}: {e}")
    finally:
        os.close(fd)
        if workdir is not None:
            shutil.rmtree(workdir, ignore_errors=True)


def lock_holder() -> str | None:
    """Another process running a package transaction ("dnf5 (pid 71)"), or None. Only asks (F_GETLK): taking
    the lock, even briefly, could make that transaction fail. Without this check rpm reports a busy database as
    "Signature verification failed"."""
    for path in TRANSACTION_LOCKS:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            continue
        try:
            # struct flock: l_type, l_whence, l_start, l_len, l_pid (native alignment, padded to its C size)
            query = struct.pack("hhqqi", fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0)
            query += bytes(struct.calcsize("hhqqi0q") - len(query))
            answer = fcntl.fcntl(fd, fcntl.F_GETLK, query)
        except OSError:
            continue
        finally:
            os.close(fd)
        kind, _whence, _start, _len, pid = struct.unpack_from("hhqqi", answer)
        if kind != fcntl.F_UNLCK:
            try:
                with open(f"/proc/{pid}/comm") as f:
                    name = f.read().strip()
            except OSError:
                name = "?"
            return f"{name} (pid {pid})"
    return None


def emit_locked(holder: str) -> None:
    emit("done", ok=False, stage="locked", process=holder,
         error=f"Another package operation is running: {holder}. Try again when it has finished.")


def run_goal(make_goal, test: bool, download_only: bool) -> None:
    import libdnf5
    global _cancellable, _cancelled

    if (holder := lock_holder()) and not download_only:
        emit_locked(holder)
        return

    # Keep Python references: the UniquePtr owns only the C++ side, and if the Python object is collected
    # libdnf5 calls into a dead director and aborts the whole process.
    download_cb, rpm_cb, key_cb = DownloadProgress(), RpmProgress(), KeyImport()
    # until the rpm transaction starts, the GUI may cancel: the download callbacks then abort the download, and
    # nothing on the system has changed
    _cancellable, _cancelled = True, False
    try:
        # the Base too: the transaction only points to it, and libdnf5 aborts the process if it is freed first
        base, tr = _resolve_and_download(make_goal, download_only, download_cb, key_cb)
    except Exception:
        if not cancel_requested():
            raise
        tr = None
        emit_cancelled()  # libdnf5's error for the aborted download says nothing the user does not know
    finally:
        _cancellable = False
    if tr is None:
        return

    # the GUI's cancel is off from here on; rpm's own transaction_start says it again. "scripts": the scriptlets the
    # packages bring, steps of the installation besides the packages
    emit("rpm", step="prepare", scripts=expected_scripts(tr))
    if holder := lock_holder():  # it may have started while this one resolved and downloaded
        emit_locked(holder)
        return
    rpm_cb.transaction = tr  # the scriptlets' output (get_last_script_output)
    tr.set_callbacks(libdnf5.rpm.TransactionCallbacksUniquePtr(rpm_cb))
    tr.set_description("kram")
    result = _run_uninterrupted(tr, test)
    if result != libdnf5.base.Transaction.TransactionRunResult_SUCCESS:
        problems = list(tr.get_transaction_problems()) + list(tr.get_gpg_signature_problems())
        emit("done", ok=False, stage="run", error=libdnf5.base.Transaction.transaction_result_to_string(result),
             details=problems)
        return
    emit("done", ok=True, test=test)


def _resolve_and_download(make_goal, download_only: bool, download_cb, key_cb):
    """Load the repositories, resolve and download: (the Base, the resolved transaction ready to run), the
    transaction None after its "done" was sent (a failure, a cancel, or a download only)."""
    import libdnf5

    log("loading_repos", "Loading repositories…")
    base = make_base(download_cb)
    if download_cb is not None and (skipped := failed_repos(base, download_cb)):
        log("repos_skipped", "Repositories skipped, their metadata could not be downloaded: {names}",
            names=", ".join(r["name"] for r in skipped))
    for repo in libdnf5.repo.RepoQuery(base):
        repo.set_callbacks(libdnf5.repo.RepoCallbacksUniquePtr(key_cb.for_repo()))
    if cancel_requested():
        emit_cancelled()
        return base, None

    tr = make_goal(base).resolve()
    if tr.get_problems() != libdnf5.base.GoalProblem_NO_PROBLEM:
        emit("done", ok=False, stage="resolve", error="\n".join(tr.get_resolve_logs_as_strings()))
        return base, None
    emit("resolved", items=[
        {"action": libdnf5.base.transaction.transaction_item_action_to_string(tp.get_action()),
         "nevra": tp.get_package().get_nevra()}
        for tp in tr.get_transaction_packages()
    ])

    download, install = transaction_space(tr)
    if short := space_shortfall(download, 0 if download_only else install, base.get_config().cachedir):
        mount, missing = short[0]
        fail("space", "no_space", "Not enough disk space on {mount}: {size} more is needed",
             details=[f"{m}: {human_size(n)}" for m, n in short], mount=mount, size=human_size(missing))
        return base, None

    if cancel_requested():
        emit_cancelled()
        return base, None
    tr.download()
    if cancel_requested():  # after the last callback: the packages are here, but the user asked to stop
        emit_cancelled()
        return base, None
    if download_only:
        emit("done", ok=True, download_only=True)
        return base, None
    return base, tr


INBOUND_SCRIPTS = ("PRETRANS", "PREIN", "POSTIN", "POSTTRANS")
OUTBOUND_SCRIPTS = ("PREUN", "POSTUN", "PREUNTRANS", "POSTUNTRANS")  # the last two: rpm 4.20 and later


def expected_scripts(tr) -> int:
    """The scriptlets the transaction's packages bring, from their headers: of an installed package's file (it is
    downloaded by now), of a removed or replaced one in the rpmdb. Triggers, which other packages may bring, cannot be
    known in advance and are not in it; a header that cannot be read counts none."""
    import libdnf5
    import rpm
    ts = rpm.TransactionSet()
    ts.setVSFlags(rpm._RPMVSF_NOSIGNATURES | rpm._RPMVSF_NODIGESTS)  # only the script tags are read
    count = 0
    for tp in tr.get_transaction_packages():
        action = libdnf5.base.transaction.transaction_item_action_to_string(tp.get_action())
        pkg = tp.get_package()
        try:
            if action in ("Install", "Upgrade", "Downgrade", "Reinstall"):
                with open(pkg.get_package_path(), "rb") as f:
                    header, tags = ts.hdrFromFdno(f.fileno()), INBOUND_SCRIPTS
            elif action in ("Remove", "Replaced"):
                header, tags = next(iter(ts.dbMatch(rpm.RPMDBI_PACKAGES, pkg.get_rpmdbid()))), OUTBOUND_SCRIPTS
            else:
                continue
        except (OSError, rpm.error, StopIteration):
            continue
        count += sum(1 for tag in tags if hasattr(rpm, f"RPMTAG_{tag}") and header[getattr(rpm, f"RPMTAG_{tag}")])
    return count


def emit_cancelled() -> None:
    fail("cancelled", "cancelled", "Cancelled. Nothing was changed.")


def emit_refresh_cancelled() -> None:
    """A refresh's cancel: the repositories whose download had finished are refreshed already."""
    fail("cancelled", "refresh_cancelled",
         "Cancelled. Repositories that were not refreshed keep the metadata they had.")


def _run_uninterrupted(tr, test: bool):
    """Run the transaction with SIGHUP, SIGINT and SIGTERM ignored. Stopping rpm in the middle leaves the rpmdb and
    the files half-changed, which is worse than a delayed exit; the handlers come back afterwards. SIGKILL cannot be
    helped."""
    stop_signals = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
    previous = {sig: signal.signal(sig, signal.SIG_IGN) for sig in stop_signals}
    try:
        return tr.test() if test else tr.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


class _Throttle:
    """Lets a progress event through when enough time has passed, or when it is the first or the last one."""

    def __init__(self):
        self._last: dict = {}

    def __call__(self, key, done, total) -> bool:
        now = time.monotonic()
        last = self._last.get(key)
        if last is not None and done < total and now - last < PROGRESS_INTERVAL:
            return False
        self._last[key] = now
        return True


def _guarded(default):
    """An exception escaping a SWIG director callback calls std::terminate; turn it into a log event instead."""
    def wrap(fn):
        def guarded(*args):
            try:
                result = fn(*args)
            except Exception as e:  # noqa: BLE001
                # this runs inside a libdnf5 callback: an exception here must not escape, and the log must not fail
                try:
                    emit("log", text=f"callback {fn.__name__} failed: {type(e).__name__}: {e}")
                except BaseException:  # noqa: BLE001
                    pass
                return default
            return default if result is None else result
        guarded.__name__ = fn.__name__
        return guarded
    return wrap


def _callbacks():
    """Callback classes need libdnf5, which is imported lazily so `ping` stays fast."""
    import libdnf5
    OK, ABORT = libdnf5.repo.DownloadCallbacks.OK, libdnf5.repo.DownloadCallbacks.ABORT
    ALREADY_EXISTS = libdnf5.repo.DownloadCallbacks.TransferStatus_ALREADYEXISTS

    class DownloadProgress(libdnf5.repo.DownloadCallbacks):
        def __init__(self):
            super().__init__()
            self._next = 0
            self._throttle = _Throttle()
            self.names: dict[int, str] = {}  # download id -> its description (a repository's name, a package)
            self.failed: list[tuple[str, str]] = []  # (description, error) of the downloads that ended in an error

        @_guarded(0)
        def add_new_download(self, user_data, description, total_to_download):
            # the returned int comes back as user_cb_data in progress()/end()
            self._next += 1
            self.names[self._next] = description
            emit("download", id=self._next, name=description, total=total_to_download, done=0)
            return self._next

        @_guarded(OK)
        def progress(self, user_cb_data, total_to_download, downloaded):
            # librepo calls this about once a second even while nothing arrives, so a cancel is never kept waiting
            # long; ABORT stops every download of the batch, and the call that started it raises
            if cancel_requested():
                return ABORT
            # metadata downloads report total=0 until the size is known; nothing to show yet
            if total_to_download > 0 and self._throttle(user_cb_data, downloaded, total_to_download):
                emit("download", id=user_cb_data, total=total_to_download, done=downloaded)
            return OK

        @_guarded(OK)
        def end(self, user_cb_data, status, msg):
            failed = status == libdnf5.repo.DownloadCallbacks.TransferStatus_ERROR
            if failed and cancel_requested():  # every unfinished download ends "interrupted": no error of its own
                emit("download", id=user_cb_data, end=True, ok=False, cancelled=True, msg="")
            else:
                if failed:
                    self.failed.append((self.names.get(user_cb_data, ""), msg or ""))
                # a package that is in the cache already is announced and ends at once, without any progress
                cached = {"cached": True} if status == ALREADY_EXISTS else {}
                emit("download", id=user_cb_data, end=True, ok=not failed, msg=msg or "", **cached)
            return OK

        @_guarded(OK)
        def mirror_failure(self, user_cb_data, msg, url, metadata):
            if not cancel_requested():  # the abort itself reads as a failure of the mirror
                log("mirror_failure", "Mirror unavailable: {url}: {error}", url=url, error=msg)
            return OK

    class RpmProgress(libdnf5.rpm.TransactionCallbacks):
        def __init__(self):
            super().__init__()
            self._throttle = _Throttle()
            self.transaction = None  # set before it runs
            self._stopped = None  # (nevra, type) of the last scriptlet script_stop reported

        @_guarded(None)
        def transaction_start(self, total):
            emit("rpm", step="prepare", total=total)

        @_guarded(None)
        def install_start(self, item, total):
            emit("rpm", step="install", nevra=item.get_package().get_nevra(), done=0, total=total)

        @_guarded(None)
        def install_progress(self, item, amount, total):
            if self._throttle(item.get_package().get_nevra(), amount, total):
                emit("rpm", step="install", nevra=item.get_package().get_nevra(), done=amount, total=total)

        @_guarded(None)
        def uninstall_start(self, item, total):
            emit("rpm", step="remove", nevra=item.get_package().get_nevra(), done=0, total=total)

        @_guarded(None)
        def uninstall_progress(self, item, amount, total):
            if self._throttle(item.get_package().get_nevra(), amount, total):
                emit("rpm", step="remove", nevra=item.get_package().get_nevra(), done=amount, total=total)

        @_guarded(None)
        def elem_progress(self, item, amount, total):
            emit("rpm", step="element", nevra=item.get_package().get_nevra(), index=amount, count=total)

        @_guarded(None)
        def script_start(self, item, nevra, type):
            emit("rpm", step="script", nevra=libdnf5.rpm.to_full_nevra_string(nevra),
                 script=libdnf5.rpm.TransactionCallbacks.script_type_to_string(type))

        @_guarded(None)
        def script_stop(self, item, nevra, type, return_code):
            self._script_done(nevra, type, return_code)

        @_guarded(None)
        def script_error(self, item, nevra, type, return_code):
            # libdnf5 calls script_stop first, with the same output: sent once
            if self._stopped != (libdnf5.rpm.to_full_nevra_string(nevra), type):
                self._script_done(nevra, type, return_code)
            log("script_error", "Scriptlet {script} of {nevra} failed",
                script=libdnf5.rpm.TransactionCallbacks.script_type_to_string(type),
                nevra=libdnf5.rpm.to_full_nevra_string(nevra))

        def _script_done(self, nevra, type, return_code) -> None:
            full = libdnf5.rpm.to_full_nevra_string(nevra)
            self._stopped = (full, type)
            output = self.transaction.get_last_script_output() if self.transaction is not None else ""
            if len(output) > MAX_SCRIPT_OUTPUT:
                output = "…" + output[-MAX_SCRIPT_OUTPUT:]
            emit("rpm", step="script_done", nevra=full,
                 script=libdnf5.rpm.TransactionCallbacks.script_type_to_string(type), code=return_code, output=output)

    class RepoKeyCallbacks(libdnf5.repo.RepoCallbacks):
        def __init__(self, owner):
            super().__init__()
            self._owner = owner

        @_guarded(False)
        def repokey_import(self, key_info):
            return self._owner.ask(key_info)

        @_guarded(None)
        def repokey_imported(self, key_info):
            log("key_imported", "Imported key {key_id}", key_id=key_info.get_short_key_id())

    class KeyImport:
        """One question per key per transaction, shared by all repos."""

        def __init__(self):
            self._per_repo = []   # keep the director objects alive (see run_transaction)
            self._answers = {}
            self._next_id = 0

        def for_repo(self):
            cb = RepoKeyCallbacks(self)
            self._per_repo.append(cb)
            return cb

        def ask(self, key_info) -> bool:
            fp = key_info.get_fingerprint()
            if fp not in self._answers:
                self._next_id += 1
                self._answers[fp] = ask(self._next_id, kind="gpg_key", key_id=key_info.get_short_key_id(),
                                        fingerprint=fp, user_ids=list(key_info.get_user_ids()),
                                        url=key_info.get_url(), timestamp=key_info.get_timestamp())
            return self._answers[fp]

    return DownloadProgress, RpmProgress, KeyImport


def main() -> int:
    global _proto, DownloadProgress, RpmProgress, KeyImport
    # rpm scriptlets and libdnf5 may write to fd 1; keep a private copy for the protocol and point fd 1 at stderr.
    _proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    # libdnf5's messages in the user's language, like those of the GUI's own libdnf5 (Qt turns the locale on there).
    # Only LC_MESSAGES: numbers and dates keep the C formats the protocol and libdnf5's config parsing expect
    try:
        locale.setlocale(locale.LC_MESSAGES, "")
    except locale.Error:  # LANG names a locale that is not installed
        pass
    if os.geteuid() != 0 and "--allow-non-root" not in sys.argv:
        fail("startup", "not_root", "The helper must run as root")
        return 1
    while line := _input.readline():
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ProtocolError("request must be an object")
            op = req.get("op")
            if op == "cancel":  # too late: the request it was meant for has ended
                continue
            if op == "ping":
                emit("done", ok=True, uid=os.geteuid())
            elif op in ("transaction", "local_install", "refresh", "repo_set_enabled", "copr", "clean_cache",
                        "repo_remove", "find_leftovers", "remove_leftovers", "versionlock",
                        "mirrors"):
                if "DownloadProgress" not in globals():
                    DownloadProgress, RpmProgress, KeyImport = _callbacks()
                {"transaction": run_transaction, "local_install": local_install, "refresh": refresh,
                 "repo_set_enabled": set_repos_enabled, "copr": copr, "clean_cache": clean_cache,
                 "versionlock": versionlock, "mirrors": set_mirrors,
                 "repo_remove": remove_repos, "find_leftovers": lambda _r: find_leftovers(),
                 "remove_leftovers": remove_leftovers}[op](req)
                if _gui_gone:  # the transaction is finished and no one is listening: exit cleanly
                    return 0
            elif op == "quit":
                return 0
            else:
                raise ProtocolError(f"unknown op {op!r}")
        except (ProtocolError, json.JSONDecodeError) as e:
            emit("done", ok=False, stage="protocol", error=str(e))
        except Exception as e:  # noqa: BLE001 - libdnf5 raises many types; report, keep serving
            emit("done", ok=False, stage="exception", error=f"{type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
