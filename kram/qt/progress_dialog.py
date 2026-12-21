"""Runs one helper request (transaction or metadata refresh) and shows its progress (kram.app.progress)."""
import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QToolButton,
    QVBoxLayout,
)

from ..app import preferences
from ..app.progress import BUSY, LOG_SHOWN_KEY, WAITING, Bar, Progress, Stage
from ..core.settings import store as settings
from ..i18n import _
from ..ipc.client import HelperClient
from .qt_ui import QtUi

ERROR_COLOR = "#c03030"
WARNING_COLOR = "#b8860b"  # readable on light and dark backgrounds


# feature: DIALOG_PROGRESS
class ProgressDialog(QDialog):
    def __init__(self, client: HelperClient, request: dict | None, title: str, parent=None, sources=None,
                 ended=None):
        """`sources` (kram.app.source_apply.SourceRun): the update sources, after the request; `request` None: those
        alone. `ended(ok)`: everything is over, the dialog still open (kram.app.progress.Progress)."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 460)
        self.client = client
        self.request = request
        # feature: DIALOG_PROGRESS_KEY_QUESTION
        # feature: SOURCES_APPLY_RUN
        # feature: DIALOG_PROGRESS_PRELOAD
        self.progress = Progress(client, request, self, QtUi(self), sources=sources, ended=ended)
        p = self.progress

        lay = QVBoxLayout(self)
        self.title = QLabel(f"<b>{title}</b>")
        lay.addWidget(self.title)
        self.stage = QLabel(_(WAITING))
        self.stage.setWordWrap(True)
        lay.addWidget(self.stage)
        self.download_label = QLabel(_("Download"))
        self.download_bar = QProgressBar()
        self.rpm_label = QLabel(_("Installation"))
        self.rpm_bar = QProgressBar()
        for w in (self.download_label, self.download_bar, self.rpm_label, self.rpm_bar):
            lay.addWidget(w)
        self.rpm_label.setVisible(p.shows_rpm)
        self.rpm_bar.setVisible(p.shows_rpm)
        self.download_label.setVisible(p.shows_download)
        self.download_bar.setVisible(p.shows_download)
        self.download_bar.setRange(0, 0)  # busy until the first download reports its size

        # feature: DIALOG_PROGRESS_LOG_COLLAPSE
        self.details = QToolButton()
        self.details.setText(_("Details"))
        self.details.setCheckable(True)
        self.details.setAutoRaise(True)
        self.details.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details.toggled.connect(lambda on: self._show_log(on, remember=True))
        lay.addWidget(self.details)
        # feature: DIALOG_PROGRESS_LOG
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        lay.addWidget(self.log, 1)
        lay.addStretch()  # takes the room of a collapsed log, under it
        self._log_height = self.height()  # the dialog's height before the log was collapsed

        # feature: DIALOG_PROGRESS_AUTO_CLOSE
        self.auto_close = QCheckBox(_("Close when finished successfully"))
        self.auto_close.setChecked(preferences.value(preferences.PROGRESS_AUTO_CLOSE))
        self.auto_close.toggled.connect(lambda on: preferences.set_value(preferences.PROGRESS_AUTO_CLOSE, on))
        lay.addWidget(self.auto_close)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.buttons.rejected.connect(self.reject)
        self.close_button = self.buttons.button(QDialogButtonBox.StandardButton.Close)
        self.close_button.setEnabled(False)
        # feature: DIALOG_PROGRESS_CANCEL_DOWNLOAD
        self.cancel_button = self.buttons.addButton(_("Cancel"), QDialogButtonBox.ButtonRole.ActionRole)
        self.cancel_button.setVisible(p.shows_cancel)
        self.cancel_button.clicked.connect(self.progress.cancel)
        lay.addWidget(self.buttons)
        self._show_log(bool(settings.get(LOG_SHOWN_KEY, True)), remember=False)

    # the outcome, for the callers
    ok = property(lambda self: self.progress.ok)
    result = property(lambda self: self.progress.result)
    running = property(lambda self: self.progress.running)

    def exec(self) -> int:
        if not self.progress.start():
            QMessageBox.warning(self.parentWidget(), self.windowTitle(), _(BUSY))
            return QDialog.DialogCode.Rejected
        return super().exec()

    # feature: DIALOG_PROGRESS_CLOSE_LOCK
    def done(self, result: int) -> None:
        if self.progress.running:  # no closing mid-transaction (Esc, window close)
            return
        self.progress.stop()
        super().done(result)

    def _show_log(self, shown: bool, remember: bool) -> None:
        """Expand or collapse "Details"; the dialog grows back to its height before, or shrinks to what is left."""
        if remember:
            settings.set(LOG_SHOWN_KEY, shown)
        if self.details.isChecked() != shown:
            self.details.blockSignals(True)
            self.details.setChecked(shown)
            self.details.blockSignals(False)
        self.details.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        if shown == self.log.isVisibleTo(self):
            return
        if not shown:
            self._log_height = self.height()
        self.log.setVisible(shown)
        self.layout().activate()
        if shown:
            self.resize(self.width(), max(self._log_height, self.sizeHint().height()))
        else:
            self.resize(self.width(), self.minimumSizeHint().height())

    def _on_event(self, ev: dict) -> None:
        self.progress.on_event(ev)

    # ---------------------------------------------------------------- ProgressView

    def show_stage(self, stage: Stage) -> None:
        if stage.kind == "done":
            self.stage.setText(f"<b>{stage.text}</b>" + (" " + stage.detail if stage.detail else ""))
        elif stage.kind in ("warning", "error"):  # feature: DIALOG_PROGRESS_REPO_WARNING
            colour = ERROR_COLOR if stage.kind == "error" else WARNING_COLOR
            self.stage.setText(f"<span style='color:{colour}'><b>{stage.text}</b> {html.escape(stage.detail)}"
                               "</span>")
            self.stage.setTextFormat(Qt.TextFormat.RichText)
        else:
            self.stage.setText(stage.text)

    @staticmethod
    def _set_bar(bar: QProgressBar, label: QLabel, value: Bar, text: str | None) -> None:
        bar.setRange(0, value.maximum)
        bar.setValue(value.value)
        if text is not None:
            label.setText(text)

    def show_download(self, bar: Bar, label: str | None) -> None:
        self._set_bar(self.download_bar, self.download_label, bar, label)

    # feature: DIALOG_PROGRESS_SCRIPTLET_STEPS
    def show_rpm(self, bar: Bar, label: str | None) -> None:
        self._set_bar(self.rpm_bar, self.rpm_label, bar, label)

    # feature: DIALOG_PROGRESS_SCRIPTLETS
    def append_log(self, line: str) -> None:
        self.log.appendPlainText(line)

    def reveal_log(self) -> None:
        if not self.log.isVisibleTo(self):
            self._show_log(True, remember=False)

    def allow_cancel(self, on: bool) -> None:
        self.cancel_button.setEnabled(on)

    def request_done(self, ok: bool) -> None:
        for w in (self.download_label, self.download_bar, self.rpm_label, self.rpm_bar, self.cancel_button):
            w.hide()
        if not self.log.isVisibleTo(self):  # collapsed: no empty area where the bars were
            self.layout().activate()
            self.resize(self.width(), self.minimumSizeHint().height())
        self.close_button.setEnabled(True)
        self.close_button.setDefault(True)
        self.close_button.setFocus()
        if ok and self.auto_close.isChecked():
            self.accept()
