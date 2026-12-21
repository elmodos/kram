"""The progress dialog's log for Qt (kram.app.progress_log): a text edit, so that its text can be selected and copied,
with a paragraph per row. The time and the state's mark stand before the text on tab stops, and what wraps goes on under
the text; the amount, the bar and the percentage are painted in the row's right margin."""
from PySide6.QtCore import QMimeData, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QFontMetrics,
    QPainter,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextOption,
)
from PySide6.QtWidgets import QTextEdit

from ..app.progress_log import LogRow

MARKS = {"done": "✓", "failed": "✗", "warning": "!", "skipped": "•"}
SPINNER = "◐◓◑◒"
SPIN_MS = 200
COLORS = {"done": "#3a9a4a", "failed": "#c03030", "warning": "#b8860b"}  # readable on light and dark backgrounds
GAP = 8           # between the columns of a row
BAR_WIDTH, BAR_HEIGHT = 70, 5


# feature: DIALOG_PROGRESS_LOG_WRAP
class ProgressLogEdit(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setUndoRedoEnabled(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows: list[LogRow] = []
        fm = QFontMetrics(self.font())
        self._mark_x = fm.horizontalAdvance("00:00:00") + GAP
        self._text_x = self._mark_x + max(map(fm.horizontalAdvance, (*MARKS.values(), *SPINNER))) + GAP
        self._size_width = fm.horizontalAdvance("1000.0 MB")
        self._percent_width = fm.horizontalAdvance("100%")
        self._follow = True  # the end stays in sight, until the user scrolls up
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(lambda v: setattr(self, "_follow", v >= bar.maximum() - 4))
        bar.rangeChanged.connect(lambda _low, high: self._follow and bar.setValue(high))
        self._frame = 0
        self._spin = QTimer(self)
        self._spin.setInterval(SPIN_MS)
        self._spin.timeout.connect(self._turn)

    # ---------------------------------------------------------------- the rows

    def splice(self, at: int, removed: int, rows: list[LogRow]) -> None:
        cursor = QTextCursor(self.document())
        follow = self._follow
        cursor.beginEditBlock()
        for i, row in enumerate(rows[:removed]):
            old, self.rows[at + i] = self.rows[at + i], row
            if self._look(old) != self._look(row):
                self._write(cursor, at + i)
        for i, row in enumerate(rows[removed:], start=at + removed):
            if not self.rows:
                cursor.movePosition(QTextCursor.MoveOperation.Start)  # an empty document has a paragraph already
            elif i == len(self.rows):
                cursor.movePosition(QTextCursor.MoveOperation.End)
                cursor.insertBlock()
            else:
                cursor.setPosition(self.document().findBlockByNumber(i).position())
                cursor.insertBlock()
            self.rows.insert(i, row)
            self._write(cursor, i)
        cursor.endEditBlock()
        if follow:  # an edit may have moved the view
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())
        if any(r.running for r in self.rows[-len(rows):]) and not self._spin.isActive():
            self._spin.start()
        self.viewport().update()  # the bars

    def _look(self, row: LogRow) -> tuple:
        """What the row's paragraph is made of; the rest is painted beside it."""
        return row.time, row.state, row.text, row.output, self._room(row)

    def _room(self, row: LogRow) -> int:
        """What the row's text leaves free on its right. It does not follow the numbers: the lines would jump."""
        if row.percent is not None:
            return GAP + BAR_WIDTH + (GAP + self._size_width if row.amount else 0) + GAP + self._percent_width
        return GAP + self._size_width if row.size else 0

    def _mark(self, row: LogRow) -> str:
        return SPINNER[self._frame] if row.running else MARKS.get(row.state, "")

    def _write(self, cursor: QTextCursor, index: int) -> None:
        row = self.rows[index]
        block = QTextBlockFormat()
        block.setLeftMargin(self._text_x)
        block.setTextIndent(-self._text_x)
        block.setRightMargin(self._room(row))
        block.setTabPositions([QTextOption.Tab(x, QTextOption.TabType.LeftTab) for x in (self._mark_x, self._text_x)])
        cursor.setPosition(self.document().findBlockByNumber(index).position())
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.setBlockFormat(block)
        muted, mark, text = QTextCharFormat(), QTextCharFormat(), QTextCharFormat()
        muted.setForeground(self.palette().placeholderText())
        if row.state in COLORS:
            mark.setForeground(QColor(COLORS[row.state]))
        if row.state in ("failed", "warning"):
            text = mark
        elif row.output:
            text.setForeground(self.palette().placeholderText())
            text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        cursor.insertText(row.time + "\t", muted)
        cursor.insertText(self._mark(row) + "\t", mark)
        cursor.insertText(row.text, text)

    def _turn(self) -> None:
        """The next frame of the mark of every row that runs: those are at the end."""
        self._frame = (self._frame + 1) % len(SPINNER)
        cursor = QTextCursor(self.document())
        index = len(self.rows) - 1
        while index >= 0 and self.rows[index].running:
            cursor.setPosition(self.document().findBlockByNumber(index).position() + len(self.rows[index].time) + 1)
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(SPINNER[self._frame])
            index -= 1
        if index == len(self.rows) - 1:
            self._spin.stop()

    # ---------------------------------------------------------------- beside the text

    # feature: DIALOG_PROGRESS_LIVE_ROWS
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        offset = self.verticalScrollBar().value()
        block = self.cursorForPosition(self.viewport().rect().topLeft()).block()
        while block.isValid() and block.blockNumber() < len(self.rows):
            top = self.document().documentLayout().blockBoundingRect(block).top() - offset
            if top > self.viewport().height():
                break
            row = self.rows[block.blockNumber()]
            if self._room(row):
                self._paint_beside(painter, row, block, top)
            block = block.next()

    def _paint_beside(self, painter: QPainter, row: LogRow, block: QTextBlock, top: float) -> None:
        height = block.layout().lineAt(0).height()
        right = self.viewport().width() - self.document().documentMargin()
        end = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        palette = self.palette()
        percent = row.percent
        painter.setPen(palette.placeholderText().color() if percent is None else palette.text().color())
        if percent is not None:
            painter.drawText(QRectF(right - self._percent_width, top, self._percent_width, height), end, f"{percent}%")
            right -= self._percent_width + GAP
        if row.size:
            painter.drawText(QRectF(right - self._size_width, top, self._size_width, height), end, row.size)
            right -= self._size_width + GAP
        if percent is not None:
            bar = QRectF(right - BAR_WIDTH, top + (height - BAR_HEIGHT) / 2, BAR_WIDTH, BAR_HEIGHT)
            groove = palette.text().color()
            groove.setAlphaF(0.18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(groove)
            painter.drawRoundedRect(bar, BAR_HEIGHT / 2, BAR_HEIGHT / 2)
            bar.setWidth(BAR_WIDTH * percent / 100)
            painter.setBrush(palette.highlight())
            painter.drawRoundedRect(bar, BAR_HEIGHT / 2, BAR_HEIGHT / 2)

    def createMimeDataFromSelection(self) -> QMimeData:
        """Plain text, a line per row, without the tabs that line the columns up."""
        data = QMimeData()
        text = self.textCursor().selectedText().replace("\u2029", "\n")
        data.setText("\n".join(" ".join(part for part in line.split("\t") if part) for line in text.split("\n")))
        return data
