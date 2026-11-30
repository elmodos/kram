"""The modal dialog over whatever is on top while Kram works and cannot be used (kram.app.browser.Wait)."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QProgressBar, QVBoxLayout

from ..app.browser import Wait
from ..i18n import _


# feature: WINDOW_BUSY_DIALOG, WINDOW_BUSY_DIALOG_RESOLVING
class WaitDialog(QDialog):
    quitRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kram")
        self.setModal(True)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)
        self.label = QLabel()
        self.label.setWordWrap(True)
        font = self.label.font()
        font.setBold(True)
        self.label.setFont(font)
        lay.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # busy: nothing says how far the work is
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        # feature: WINDOW_BUSY_DIALOG_QUIT
        self.buttons = QDialogButtonBox()
        self.quit_button = self.buttons.addButton(_("Quit"), QDialogButtonBox.ButtonRole.DestructiveRole)
        self.quit_button.setAutoDefault(False)
        self.quit_button.clicked.connect(self.quitRequested)
        lay.addWidget(self.buttons)

    def set_wait(self, wait: Wait) -> None:
        self.label.setText(wait.title)
        self.buttons.setVisible(wait.can_quit)
        self.adjustSize()

    def reject(self) -> None:
        """Esc and the title bar's close button do nothing: the dialog goes when the work is done."""
