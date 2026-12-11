"""Runs Kram from /src (Qt or GTK) and walks through the scenes: each one sets the window up or opens a dialog,
waits, captures the active window into /out/<scene>-<toolkit>.png and closes what it opened.

Both front ends share the Browser and name their dialog openers alike, so one list of scenes serves both.
Usage, in a session started by run.sh: python3 driver.py qt|gtk [scene ...]   (no scenes: all of them)
"""
import os
import subprocess
import sys
import traceback

sys.path.insert(0, "/src")
TK = sys.argv[1]
ONLY = set(sys.argv[2:])
OUT = "/out"
RPM = os.environ.get("RPM", "")
LOG = open(f"{OUT}/driver-{TK}.log", "w", buffering=1)


def log(*args) -> None:
    print(*args, file=LOG)


# ---------------------------------------------------------------- toolkit plumbing: later, capture, close_top, run_app

if TK == "qt":
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    import kram.qt.main_window as window_module

    def later(ms, fn) -> None:
        QTimer.singleShot(ms, fn)

    def capture(name) -> None:
        r = subprocess.run([sys.executable, "/shots/kwin_shot.py", f"{OUT}/{name}-qt.png"],
                           capture_output=True, text=True)
        log(name, r.returncode, r.stdout.strip(), r.stderr.strip()[-300:] if r.returncode else "")

    def close_top(win) -> None:
        w = QApplication.activeModalWidget() or QApplication.activeWindow()
        if w is not None and w is not win:
            w.close()

    def run_app() -> int:
        from kram.qt.__main__ import main
        sys.argv = ["kram"]
        return main()
else:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gio, GLib, Gtk

    import kram.gtk.window as window_module

    def later(ms, fn) -> None:
        def once():
            fn()
            return False
        GLib.timeout_add(ms, once)

    def capture(name) -> None:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        try:
            res = bus.call_sync("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot",
                                "org.gnome.Shell.Screenshot", "ScreenshotWindow",
                                GLib.Variant("(bbbs)", (True, False, False, f"{OUT}/{name}-gtk.png")),
                                None, Gio.DBusCallFlags.NONE, 20000, None)
            log(name, res.unpack())
        except GLib.Error as e:
            log(name, "ERROR", e)

    def close_top(win) -> None:
        if (dialog := win.get_visible_dialog()) is not None:  # Adw.Dialog: inside the main window
            dialog.force_close()
            return
        for w in Gtk.Window.list_toplevels():
            if w is not win and w.get_visible():
                w.close()

    def run_app() -> int:
        from kram.gtk import app
        return app.main(["kram"])


# ---------------------------------------------------------------- the main window, once its catalog is there

WIN = []
_init = window_module.MainWindow.__init__


def _init_and_watch(self, *args, **kwargs) -> None:
    _init(self, *args, **kwargs)
    WIN.append(self)
    self.browser.catalog_loaded.connect(_on_catalog)


window_module.MainWindow.__init__ = _init_and_watch


def _on_catalog(_snap) -> None:
    if len(WIN) == 1:
        WIN.append(None)  # started
        later(6000, lambda: next_scene(0))


# ---------------------------------------------------------------- scenes

def key_of(name):
    for r in WIN[0].browser.snapshot.rows:
        if r.name == name and r.arch in ("x86_64", "noarch"):
            return r.key
    return None


def show_package(name, tab="description"):
    def run(win):
        b = win.browser
        b.search.clear(quietly=True)
        b.sidebar.select("status", "status:all")
        b.navigate(key_of(name), remember=False)
        win.details.select_name(tab)
    return run


def view(name, tab="description"):
    def run(win):
        win.browser.show_view(name)
        win.select_first(True)
        win.details.select_name(tab)
    return run


def search(text):
    def run(win):
        from kram.core.search import Mode
        b = win.browser
        win.details.select_name("description")
        b.search.set_query(text, int(Mode.NAME_SUMMARY))
        b.search.submit()
        later(2500, lambda: win.select_first(True))
    return run


def clear_search(win) -> None:
    win.browser.search.clear()
    show_package("kram-qt", "general")(win)


def mark_and_apply(win) -> None:
    win.browser.mark_all_upgrades()
    later(1500, win.browser.apply)


def unmark(win) -> None:
    win.browser.unmark_all()


def install_file(win) -> None:
    if RPM:
        win.open_package_file(RPM)


# name, action, wait before the capture (ms), close the dialog after it, cleanup
SCENES = [
    ("main", show_package("kram-qt", "general"), 3000, False, None),
    ("upgradable", view("upgradable", "advisories"), 3000, False, None),
    ("details-general", show_package("bash", "general"), 2500, False, None),
    ("details-dependencies", show_package("bash", "dependencies"), 3000, False, None),
    ("details-files", show_package("bash", "files"), 3000, False, None),
    ("details-versions", show_package("bash", "versions"), 2500, False, None),
    ("details-changelog", show_package("bash", "changelog"), 3000, False, None),
    ("search", search("editor"), 6000, False, clear_search),
    ("apply-preview", mark_and_apply, 12000, True, unmark),
    ("repositories", lambda w: w.browser.open_repos(), 5000, True, None),
    ("copr", lambda w: w.open_copr(), 4000, True, None),
    ("package-cache", lambda w: w.open_cache(), 4000, True, None),
    ("history", lambda w: w.open_history(), 5000, True, None),
    ("preferences", lambda w: w.open_preferences(), 3000, True, None),
    ("install-file", install_file, 10000, True, None),
    ("about", lambda w: w.about(), 2500, True, None),
]


def next_scene(i: int) -> None:
    while i < len(SCENES) and ONLY and SCENES[i][0] not in ONLY:
        i += 1
    if i >= len(SCENES):
        log("done")
        later(500, lambda: os._exit(0))
        return
    name, act, wait, closes, cleanup = SCENES[i]
    win = WIN[0]
    log("scene", name)

    def go():
        try:
            act(win)  # a Qt modal dialog blocks here: the timer below fires in its event loop
        except Exception:
            log(traceback.format_exc())

    def shoot():
        capture(name)
        if closes:
            close_top(win)
        if cleanup:
            later(300, lambda: cleanup(win))
        later(1500, lambda: next_scene(i + 1))

    later(wait, shoot)
    later(0, go)


sys.exit(run_app())
