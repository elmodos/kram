"""A pinned panel's inner border dragged with the mouse (WINDOW_PANES_SAVED, §13.3): the sidebar's right border, the
details' top border. The size follows the mouse and is saved when the button is let go; the clamps are those of `<`
`>` (KramApp.panel_size_range). A press that does not move is still a click: the tabs and arrows in the border keep
working."""

from __future__ import annotations

from textual.events import Click, MouseDown, MouseMove, MouseUp


# feature: WINDOW_PANES_SAVED
class DraggedEdge:
    """Mixed into a panel; `panel_name` is "sidebar" (its right border moves) or "details" (its top border)."""

    panel_name = ""
    drag_from: int | None = None  # the size when the press began; None: no drag
    dragged = False

    def on_edge(self, x: int, y: int) -> bool:
        region = self.region
        if not region.contains(x, y):
            return False
        return x == region.right - 1 if self.panel_name == "sidebar" else y == region.y

    def size_at(self, x: int, y: int) -> int:
        """The size that puts the border under the mouse."""
        region = self.region
        return x - region.x + 1 if self.panel_name == "sidebar" else region.bottom - y

    def on_mouse_down(self, event: MouseDown) -> None:
        self.dragged = False
        if event.button != 1 or self.app.narrow or not self.on_edge(event.screen_x, event.screen_y):
            return
        self.drag_from = self.size_at(event.screen_x, event.screen_y)
        self.capture_mouse()

    def on_mouse_move(self, event: MouseMove) -> None:
        if self.drag_from is None:
            return
        size = self.size_at(event.screen_x, event.screen_y)
        if size != self.drag_from or self.dragged:
            self.dragged = True
            self.app.set_panel_size(self.panel_name, size, save=False)

    def on_mouse_up(self, event: MouseUp) -> None:
        if self.drag_from is None:
            return
        self.drag_from = None
        self.release_mouse()
        if self.dragged:
            self.app.set_panel_size(self.panel_name, self.size_at(event.screen_x, event.screen_y))

    def drag_ended(self, event: Click) -> bool:
        """For on_click: the click that ends a drag is not a click on the border."""
        if self.dragged:
            self.dragged = False
            event.stop()
            return True
        return False
