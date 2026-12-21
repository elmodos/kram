"""The Qt front end: `kram` (the installed command) and `python3 -m kram.qt`."""
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QTranslator, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_ID, HOMEPAGE, __version__, instance
from ..i18n import language
from . import single_instance, theme


def main() -> int:
    gnome = theme.prepare()  # before the QApplication: it picks Qt's platform theme
    app = QApplication(sys.argv)
    app.setApplicationName("kram")
    app.setApplicationDisplayName("Kram")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("kram")  # QSettings -> ~/.config/kram/kram.conf
    app.setOrganizationDomain(HOMEPAGE.removeprefix("https://"))
    # Wayland app_id: lets Plasma match the window to the .desktop file and its icon
    app.setDesktopFileName(APP_ID)
    # installed: the hicolor theme icon; source checkout: the SVG next to the package
    source_icon = Path(__file__).resolve().parents[2] / "data" / f"{APP_ID}.svg"
    app.setWindowIcon(QIcon.fromTheme(APP_ID, QIcon(str(source_icon))))
    if gnome:  # light or dark as the session is
        theme.install(app)
    # Qt's own strings (standard buttons like Yes/No/Close/Cancel) in the same language as ours
    qt_translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if (lang := language()) and qt_translator.load(f"qtbase_{lang}", translations):
        app.installTranslator(qt_translator)
    # `kram file.rpm` (file managers: "Open with Kram"): only the installer, no main window
    files = [a for a in app.arguments()[1:] if not a.startswith("-")]
    if files:
        return install_file(files[0])
    # `kram --upgradable` (the tray icon): open on the Upgradable filter
    view = instance.UPGRADABLE if "--upgradable" in app.arguments()[1:] else ""
    if single_instance.hand_over(view):  # a Kram is already open: it shows itself
        return 0
    from .main_window import MainWindow
    win = MainWindow()
    win.show_view(view)
    win.show()
    service = single_instance.serve(win.activate_from_outside)  # noqa: F841 (kept alive while the app runs)
    return app.exec()


# feature: INSTALL_FILE_ARGUMENT
def install_file(arg: str) -> int:
    from ..backends import system_backend
    from ..core.worker import DnfWorker
    from ..ipc.client import HelperClient
    from .install_dialog import InstallDialog
    from .qt_loop import post

    path = QUrl(arg).toLocalFile() if arg.startswith("file:") else arg
    dnf, helper = DnfWorker(post), HelperClient(post)
    dialog = InstallDialog(path, system_backend().new_catalog(), dnf, helper, load_catalog=True)
    try:
        dialog.exec()
    finally:
        helper.stop()
        dnf.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
