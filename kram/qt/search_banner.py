"""The band over the package list while a search filters it (kram.app.search.SearchBanner): what was searched, where,
how many packages were found, and Clear."""
from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QWidget

from ..app.search import SearchBanner
from ..i18n import _


# feature: SEARCH_RESULTS_BANNER
class SearchResultsBanner(QFrame):
    """Hidden until `show_banner` gets a banner. The colour is the theme's selection colour, lightened over the
    window's, so it follows light and dark themes alike."""

    def __init__(self, clear: Callable[[], None], parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("searchResultsBanner")
        self.setAutoFillBackground(True)
        self.label = QLabel()
        font = self.label.font()
        font.setBold(True)
        self.label.setFont(font)
        self.clear_button = QToolButton()
        self.clear_button.setText(_("Clear Search"))
        self.clear_button.setIcon(QIcon.fromTheme("edit-clear"))
        self.clear_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.clear_button.setAutoRaise(True)
        self.clear_button.clicked.connect(clear)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 4, 2)
        row.addWidget(self.label, 1)
        row.addWidget(self.clear_button)
        self._colour()
        self.hide()

    def show_banner(self, banner: SearchBanner | None) -> None:
        if banner is None:
            self.hide()
            return
        self.label.setText(banner.text)
        self.show()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not getattr(self, "_colouring", False):
            self._colour()

    def _colour(self) -> None:
        """The selection colour at 35 % over the window colour (the parent's palette: ours is the one changed)."""
        base = (self.parentWidget() or self).palette()
        window, highlight = base.color(QPalette.ColorRole.Window), base.color(QPalette.ColorRole.Highlight)
        mixed = QColor.fromRgbF(*(w + (h - w) * 0.35
                                  for w, h in zip(window.getRgbF()[:3], highlight.getRgbF()[:3], strict=True)))
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, mixed)
        self._colouring = True
        try:
            self.setPalette(palette)
        finally:
            self._colouring = False
