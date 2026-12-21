"""The tray update checker: its state file, the tray's text, and that the long-lived tray stays light."""
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from kram import notifier
from kram.app.parity import Feature  # noqa: E402  (the feature marks of the parity tests)
from kram.app.ports import FakeBus
from kram.backends import system_backend

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def test_state_round_trip(home):
    assert notifier.read_state() == {}
    notifier.write_state({"count": 3})
    assert notifier.read_state() == {"count": 3}
    assert notifier.state_file() == home / "cache" / "kram" / "update-check.json"


def test_stale_days_from_kram_settings(home):
    assert notifier.stale_days() == notifier.STALE_DAYS_DEFAULT
    conf = home / "config" / "kram" / "kram.conf"
    conf.parent.mkdir(parents=True)
    conf.write_text("[update_checker]\nstale_days=14\n")
    assert notifier.stale_days() == 14
    conf.write_text("[update_checker]\nstale_days=often\n")
    assert notifier.stale_days() == notifier.STALE_DAYS_DEFAULT


def test_tray_text(home):
    pytest.importorskip("gi.repository")
    from kram.notifier.tray import Tray

    tray = Tray.__new__(Tray)  # no D-Bus: only the text
    now = time.time()
    tray.state = {"count": 12, "severity": "high", "security": 2, "metadata_age": 3600, "checked_at": now}
    assert tray.icon() == "io.github.elmodos.Kram-update-high"
    assert tray.tooltip() == "12 updates available\n2 of them are security updates"
    tray.state = {"count": 1, "severity": "low", "security": 0, "metadata_age": 9 * 86400, "checked_at": now}
    assert tray.icon() == "io.github.elmodos.Kram-update-low"
    assert tray.tooltip() == "1 update available\nThe package information is 9 days old"


FLATPAK = {"name": "Flatpak", "count": 3, "severity": "high", "checked_at": "", "error": ""}
PIP = {"name": "pip", "count": 0, "severity": "low", "checked_at": "", "error": "pip: command not found"}


def test_the_tray_count_is_the_system_s_and_the_sources_and_the_icon_the_highest_severity():
    state = {"count": 4, "severity": "low", "sources": {"flatpak": FLATPAK, "pip": PIP}}
    assert notifier.total(state) == 7 and notifier.severity(state) == "high"
    assert [e["name"] for e in notifier.sources(state)] == ["Flatpak", "pip"]
    # a source's error does not colour the icon; a part without updates neither
    assert notifier.severity({"count": 0, "severity": "high", "sources": {"pip": {**PIP, "severity": "medium"}}}) == "low"
    assert notifier.total({"count": 0, "sources": {"flatpak": FLATPAK}}) == 3
    # a state without sources (written before them) and a broken one
    assert notifier.total({"count": 2}) == 2 and notifier.sources({"sources": [1]}) == []


@pytest.mark.feature(Feature.TRAY_SOURCES_BREAKDOWN, front="qt")
@pytest.mark.feature(Feature.TRAY_SOURCES_BREAKDOWN, front="gtk")
def test_the_tray_breaks_the_count_down_per_source(home):
    pytest.importorskip("gi.repository")
    from kram.notifier.tray import BREAKDOWN_ID, SEPARATOR_ID, Tray

    tray = Tray.__new__(Tray)
    tray.actions, tray.revision = {1: ("Open Kram", "system-software-install", None)}, 1
    tray.state = {"count": 4, "severity": "low", "security": 1, "sources": {"flatpak": FLATPAK, "pip": PIP}}
    assert tray.icon() == "io.github.elmodos.Kram-update-high"
    assert tray.tooltip() == ("7 updates available\nSystem packages: 4\n1 of them is a security update\n"
                              "Flatpak: 3\npip: the last check failed")
    menu = [c.unpack()[:2] for c in tray._menu_item(0)[2]]
    assert [i for i, _p in menu] == [BREAKDOWN_ID + i for i in range(4)] + [SEPARATOR_ID, 1]
    assert menu[3][1] == {"label": "pip: the last check failed", "enabled": False}
    assert menu[4][1] == {"type": "separator"} and menu[5][1]["label"] == "Open Kram"
    # only a source's updates: the icon is up for them
    tray.state = {"count": 0, "severity": "low", "sources": {"flatpak": FLATPAK}}
    assert tray.tooltip() == "3 updates available\nFlatpak: 3"
    # no source counted: the tooltip and the menu as before them
    tray.state = {"count": 2, "severity": "medium", "sources": {}}
    assert tray.tooltip() == "2 updates available" and [c.unpack()[0] for c in tray._menu_item(0)[2]] == [1]


def test_the_check_starts_the_tray_for_a_source_s_updates_alone(home, monkeypatch):
    from kram.notifier import check

    monkeypatch.setattr(check, "fingerprint", lambda: [])
    monkeypatch.setattr(check, "count", lambda: {"count": 0, "severity": "low", "seconds": 0.1})
    verbs = []
    monkeypatch.setattr(check, "systemctl", verbs.append)
    sources = {"sources": {"flatpak": FLATPAK}, "sources_watch": {}}
    monkeypatch.setattr(check, "check_sources", lambda previous: sources)
    check.main()
    sources["sources"] = {"pip": PIP}  # an error alone shows no icon
    check.main()
    assert verbs == ["start", "stop"]


def test_kram_from_the_tray_gets_the_session_display():
    """A tray started before the desktop session told systemd its display: Kram takes it from the manager."""
    from kram.notifier.tray import launch_env
    own = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": "/run/user/1000"}
    manager = ["PATH=/usr/bin", "DISPLAY=:0", "WAYLAND_DISPLAY=wayland-0", "XAUTHORITY=/run/user/1000/xauth_x",
               "not a variable"]
    env = launch_env(own, manager, "token-1")
    assert env["DISPLAY"] == ":0" and env["WAYLAND_DISPLAY"] == "wayland-0"
    assert env["XAUTHORITY"] == "/run/user/1000/xauth_x" and env["XDG_RUNTIME_DIR"] == "/run/user/1000"
    assert env["XDG_ACTIVATION_TOKEN"] == "token-1"
    assert "XDG_ACTIVATION_TOKEN" not in launch_env(own, [], "")
    assert launch_env(own, []) == own  # systemd did not answer: the tray's own environment


def test_tray_does_not_load_libdnf5_or_qt():
    pytest.importorskip("gi.repository")
    code = ("import sys; import kram.notifier.tray; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('libdnf5', 'PySide6', 'rpm')))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_tray_icons_are_shipped():
    pytest.importorskip("gi.repository")
    from kram.notifier.tray import ICONS

    for name in ICONS.values():
        assert (ROOT / "data" / "icons" / f"{name}.svg").exists(), name


def test_tray_icon_path_holds_the_icons(monkeypatch):
    """The panel looks for the icons in IconThemePath too: a folder ending in "icons" with all three in it."""
    pytest.importorskip("gi.repository")
    from kram.notifier import tray

    assert tray.INSTALLED_ICON_DIR == "/usr/share/kram/icons"
    assert "%{_datadir}/kram/icons" in (ROOT / "packaging" / "kram.spec").read_text()
    monkeypatch.setattr(tray, "INSTALLED_ICON_DIR", "/nonexistent/kram/icons")  # the source checkout's folder
    folder = Path(tray.icon_dir())
    assert folder.name == "icons"
    for name in tray.ICONS.values():
        assert (folder / f"{name}.svg").exists(), name


def test_units_start_existing_modules():
    for unit in (ROOT / "data" / "systemd").iterdir():
        for line in unit.read_text().splitlines():
            if line.startswith("ExecStart="):
                module = line.split(" -m ")[1].split()[0]
                assert (ROOT / (module.replace(".", "/") + ".py")).exists(), line


@pytest.fixture
def autostart(tmp_path, monkeypatch, home):
    from kram.notifier import control

    system = tmp_path / "xdg-autostart"
    system.mkdir()
    (system / "org.kde.discover.notifier.desktop").write_text("[Desktop Entry]\nExec=DiscoverNotifier\n")
    monkeypatch.setattr(control, "SYSTEM_AUTOSTART", system)
    return home / "config" / "autostart"


def test_notifier_turned_off_and_on(autostart):
    from kram.notifier.control import NOTIFIERS

    discover, gnome = NOTIFIERS
    assert gnome.system_file() is None  # not installed: the dialog shows no row for it
    assert not discover.turned_off()
    discover.turn_off()
    override = autostart / "org.kde.discover.notifier.desktop"
    assert "Hidden=true" in override.read_text().splitlines()
    assert discover.turned_off()
    discover.turn_on()
    assert not override.exists() and not discover.turned_off()


def test_notifier_override_of_the_user_is_not_ours(autostart):
    from kram.notifier.control import NOTIFIERS

    autostart.mkdir(parents=True)
    (autostart / "org.kde.discover.notifier.desktop").write_text("[Desktop Entry]\nExec=my-own-notifier\n")
    assert not NOTIFIERS[0].turned_off()  # a file the user wrote, not a turned-off notifier


@pytest.mark.parametrize("answer, state", [("enabled", "enabled"), ("static", "enabled"), ("disabled", "disabled"),
                                           ("masked", "disabled"), ("", "missing"), ("not-found", "missing")])
def test_fedora_timer_state(monkeypatch, answer, state):
    from kram.notifier import control

    monkeypatch.setattr(control, "_systemctl", lambda *a, **k: subprocess.CompletedProcess(a, 0, answer + "\n", ""))
    assert control.fedora_timer_state() == state


@pytest.mark.parametrize("enabled", [True, False])
def test_recheck_only_when_the_checker_is_on(monkeypatch, enabled):
    from kram.notifier import control

    calls = []

    def systemctl(*args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0 if enabled else 1, "", "")
    monkeypatch.setattr(control, "_systemctl", systemctl)
    control.recheck()
    started = ("--user", "start", "--no-block", control.CHECK_SERVICE)
    assert (started in calls) is enabled  # never shows the icon of a checker the user turned off


@pytest.mark.feature(Feature.SETTINGS_PAGE_UPDATE_CHECKS, front="qt")
def test_the_update_checks_page(monkeypatch, autostart):
    pytest.importorskip("PySide6.QtWidgets")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from kram.notifier import control
    from kram.qt import update_checks as notifier_dialog

    QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(control, "checker_enabled", lambda: bool(calls) and calls[-1])
    monkeypatch.setattr(control, "set_checker_enabled", lambda on: calls.append(on) or "")
    monkeypatch.setattr(control, "fedora_timer_state", lambda: "disabled")
    dialog = notifier_dialog.UpdateChecksPage()
    assert not dialog.fedora_button.isHidden()
    assert not dialog.stale_row.isEnabled()
    dialog.enabled.setChecked(True)
    assert calls == [True] and dialog.stale_row.isEnabled()
    [row] = dialog.rows  # Discover only: GNOME Software is not "installed"
    monkeypatch.setattr(notifier_dialog, "bus", FakeBus())
    row.toggle.click()
    assert row.notifier.turned_off() and row.toggle.text() == "Turn Back On"
    row.toggle.click()
    assert not row.notifier.turned_off()


def test_the_update_checks_page_rereads_when_the_window_is_activated(monkeypatch, autostart):
    """The user may delete the override in the file manager the page opened, or turn things on elsewhere."""
    pytest.importorskip("PySide6.QtWidgets")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from kram.notifier import control
    from kram.qt import update_checks as notifier_dialog

    QApplication.instance() or QApplication([])
    enabled = [False]
    monkeypatch.setattr(control, "checker_enabled", lambda: enabled[0])
    monkeypatch.setattr(control, "set_checker_enabled", lambda on: pytest.fail("not the user's click"))
    monkeypatch.setattr(control, "fedora_timer_state", lambda: "enabled")
    monkeypatch.setattr(notifier_dialog, "bus", FakeBus())
    from kram.qt.settings_dialog import SettingsDialog
    window = SettingsDialog()
    dialog = window.update_checks
    [row] = dialog.rows
    row.toggle.click()
    assert row.toggle.text() == "Turn Back On"
    row.notifier.override().unlink()  # deleted by hand
    enabled[0] = True                 # turned on in a terminal
    QApplication.sendEvent(window, QEvent(QEvent.Type.WindowActivate))
    assert row.toggle.text() == "Turn Off"
    assert dialog.enabled.isChecked() and dialog.stale_row.isEnabled()


def test_update_check_counts_again_after_a_kram_upgrade(home, monkeypatch):
    from kram import __version__
    from kram.notifier import check

    fp = [["/var/lib/rpm/rpmdb.sqlite", 1]]
    monkeypatch.setattr(check, "fingerprint", lambda: fp)
    monkeypatch.setattr(check, "systemctl", lambda verb: None)
    counts = []
    monkeypatch.setattr(check, "count", lambda: counts.append(1) or {"count": 0, "severity": "low", "seconds": 0.1})

    notifier.write_state({"count": 3, "severity": "low", "fingerprint": fp, "version": "0.1.0"})
    check.main()
    assert counts == [1] and notifier.read_state()["version"] == __version__
    check.main()  # nothing changed since
    assert counts == [1]


def test_a_systemctl_timeout_is_a_failed_command(monkeypatch):
    from kram.notifier import control

    def hangs(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(control.subprocess, "run", hangs)
    assert control.checker_enabled() is False
    assert control.set_checker_enabled(True) == "timeout"


def test_repository_changes_outside_yum_repos_d_are_noticed(tmp_path, monkeypatch):
    from kram.notifier import check

    roots = {"override": tmp_path / "override.d", "distro": tmp_path / "distro.d",
             "distro2": tmp_path / "distro2.d", "libdnf": tmp_path / "libdnf.d"}
    for root in roots.values():
        root.mkdir()
    monkeypatch.setattr(system_backend(), "watched_files", [str(roots["override"] / "*.repo"), str(roots["distro"] / "*.repo"),
                                           str(roots["distro2"] / "*.repo"), str(roots["libdnf"] / "*")])
    before = check.fingerprint()
    for root, name in ((roots["override"], "99-config_manager.repo"), (roots["distro"], "fedora.repo"),
                       (roots["distro2"], "fedora-updates.repo"), (roots["libdnf"], "10-proxy.conf")):
        (root / name).write_text("x")
        assert check.fingerprint() != before, root
        before = check.fingerprint()


def test_the_checker_watches_the_repository_locations():
    for pattern in ("/etc/dnf/repos.override.d/*.repo", "/usr/share/dnf5/repos.d/*.repo",
                    "/etc/distro.repos.d/*.repo", "/etc/dnf/libdnf5.conf.d/*"):
        assert pattern in system_backend().watched_files


def test_notifications_without_a_toolkit(monkeypatch, autostart):
    """kram.app.notifier: turning a running notifier off stops it; a refused change is reported."""
    from kram.app.notifier import Notifications
    from kram.app.ports import RecordingUi
    from kram.notifier import control

    monkeypatch.setattr(control, "checker_enabled", lambda: False)
    monkeypatch.setattr(control, "set_checker_enabled", lambda on: "not allowed")
    monkeypatch.setattr(control, "fedora_timer_state", lambda: "disabled")
    states, killed, ui = [], [], RecordingUi()
    view = SimpleNamespace(show_state=states.append)
    n = Notifications(view, ui, FakeBus({"org.kde.discover.notifier": 42}), post=lambda fn: fn(),
                      kill=lambda pid, sig: killed.append(pid))
    n.refresh()
    [line] = states[-1].notifiers
    assert "is running" in line.text and states[-1].timer == "disabled" and not states[-1].has_tray
    n.toggle(line.notifier)
    assert killed == [42] and states[-1].notifiers[0].toggle_text == "Turn Back On"
    n.set_enabled(True)
    assert ui.kinds() == ["warn"] and ui.calls[0][2] == "not allowed"


def _notifier_dialog(monkeypatch, timer_state):
    pytest.importorskip("PySide6.QtWidgets")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from kram.notifier import control
    from kram.qt import update_checks as notifier_dialog

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(control, "checker_enabled", lambda: True)
    monkeypatch.setattr(control, "fedora_timer_state", lambda: timer_state[0])
    monkeypatch.setattr(notifier_dialog, "bus", FakeBus())
    return notifier_dialog.UpdateChecksPage()


@pytest.mark.feature(Feature.SETTINGS_UPDATE_CHECKS_STALE_DAYS, front="qt")
def test_the_days_before_the_icon_says_stale_are_set_in_the_dialog(monkeypatch, autostart):
    from kram.app import preferences
    dialog = _notifier_dialog(monkeypatch, ["enabled"])
    assert dialog.stale_row.isEnabled() and dialog.stale_days.value() == preferences.value(preferences.STALE_DAYS)
    dialog.stale_days.setValue(14)
    assert preferences.value(preferences.STALE_DAYS) == 14 and notifier.stale_days() == 14
    assert dialog.stale_days.suffix().strip() == "days"
    dialog.stale_days.setValue(1)
    assert dialog.stale_days.suffix().strip() == "day"


@pytest.mark.feature(Feature.SETTINGS_UPDATE_CHECKS_FEDORA_TIMER, front="qt")
def test_the_button_turns_fedora_s_update_check_on(monkeypatch, autostart):
    from kram.app import notifier as app_notifier
    from kram.notifier import control
    state = ["disabled"]
    dialog = _notifier_dialog(monkeypatch, state)
    ran = []

    def run(argv, post, done, **kw):
        ran.append(argv)
        state[0] = "enabled"
        done(0, "", "")
        return object()
    monkeypatch.setattr(app_notifier.proc, "run", run)
    assert not dialog.fedora_button.isHidden() and dialog.fedora_button.isEnabled()
    dialog.fedora_button.click()
    assert ran == [["systemctl", "enable", "--now", control.FEDORA_TIMER]]
    assert dialog.fedora_button.isHidden()
