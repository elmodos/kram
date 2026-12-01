"""Helpers of the Qt front end's tests: answering kram.qt.qt_ui's questions, catching the menus a window opens."""
from PySide6.QtWidgets import QMenu, QMessageBox


def answer_questions(monkeypatch, *labels: str) -> list[tuple[str, list[str]]]:
    """QtUi.ask's message boxes, answered in turn by the button whose text is the next of `labels` (without the
    mnemonic's "&"). Returns what each box said: its text and its buttons."""
    from kram.qt import qt_ui
    asked: list[tuple[str, list[str]]] = []
    left = list(labels)

    def exec_(box: QMessageBox) -> int:
        buttons = {b.text().replace("&", ""): b for b in box.buttons()}
        asked.append((box.text() + "\n" + box.informativeText(), list(buttons)))
        buttons[left.pop(0)].click()
        return 0
    monkeypatch.setattr(qt_ui.QMessageBox, "exec", exec_)
    return asked


def catch_menus(monkeypatch, *modules) -> list[QMenu]:
    """The menus the `modules` (kram.qt.main_window, …) would show with QMenu.exec, kept instead: their QMenu is one
    whose exec returns at once, with nothing chosen."""
    shown: list[QMenu] = []

    class Menu(QMenu):
        def exec(self, *_args):
            shown.append(self)
    for module in modules:
        monkeypatch.setattr(module, "QMenu", Menu)
    return shown


def entries(menu: QMenu) -> dict[str, object]:
    """A menu's actions by their text without the "&", separators left out."""
    return {a.text().replace("&", ""): a for a in menu.actions() if not a.isSeparator()}
