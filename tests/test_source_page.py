"""The Qt page of an update source (kram.qt.source_page)."""
import os
from dataclasses import replace

import pytest

pytest.importorskip("libdnf5")
pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from kram.app.other_updates import Page, Row  # noqa: E402
from kram.qt.source_page import SourcePage  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_the_list_may_be_rebuilt_by_a_click_on_its_own_box(qapp):
    """It crashed (SIGSEGV) when the toggle rebuilt the list while the clicked item was still in setData."""
    rows = [Row(id=i, name=i, icon=("package",), cells=[i, "1", "2"], keys=[i, 1, 2], marked=True)
            for i in ("a", "b")]
    page = Page("x", "X", "", True, columns=["Name", "Installed", "Available"], rows=rows)
    widget = SourcePage()
    widget.resize(800, 400)
    widget.toggled.connect(lambda _source, row_id: widget.show_page(
        replace(page, rows=[r for r in rows if r.id != row_id])))
    widget.show_page(page)
    widget.show()
    qapp.processEvents()
    rect = widget.table.visualItemRect(widget.table.topLevelItem(0))
    QTest.mouseClick(widget.table.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(rect.left() + 10, rect.center().y()))
    for _ in range(200):  # the toggle is taken up once the click is handled: a 0 ms timer
        if widget.row_ids() == ["b"]:
            break
        QTest.qWait(10)
    assert widget.row_ids() == ["b"]
    widget.close()
