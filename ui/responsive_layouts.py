"""Layouts that never make their parent wider than the space it is given.

A QHBoxLayout asks for the sum of its children's widths. A note card that showed four slide
thumbnails side by side therefore asked for about 650 px, and the notes list inside a 320 px
drawer became wider than the drawer: a horizontal scrollbar appeared, the note text was cut off
on the right and the card's Edit button moved out of view. The layouts here wrap onto new lines
instead - their height grows with the content, their minimum width stays that of one item - and
VerticalListLayout keeps a scrolling list exactly as wide as its viewport whatever its cards ask.
"""
from PyQt6.QtCore import QPoint, QRect, QSize, Qt
from PyQt6.QtWidgets import QLayout, QVBoxLayout


class _ItemListLayout(QLayout):
    """Shared item bookkeeping for the custom layouts below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._visible():
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _visible(self):
        return [item for item in self._items if not item.isEmpty()]

    def _inner(self, rect):
        m = self.contentsMargins()
        return rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom()), m

    def _arrange(self, rect, apply):   # returns the height needed for rect.width()
        raise NotImplementedError


class FlowLayout(_ItemListLayout):
    """Items left to right at their preferred size, wrapping to a new line when the next one does
    not fit (after Qt's Flow Layout example). Used for tags and button rows."""

    def __init__(self, parent=None, spacing: int = 4, line_spacing: int = None):
        super().__init__(parent)
        self._h_space = spacing
        self._v_space = spacing if line_spacing is None else line_spacing

    def _arrange(self, rect, apply):
        r, m = self._inner(rect)
        x, y, line_h = r.x(), r.y(), 0
        for item in self._visible():
            hint = item.sizeHint()
            # An item wider than a whole line is narrowed to the line; it never overflows it
            w = min(hint.width(), r.width()) if r.width() > 0 else hint.width()
            if x > r.x() and x + w > r.x() + r.width():
                x, y, line_h = r.x(), y + line_h + self._v_space, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), QSize(w, hint.height())))
            x += w + self._h_space
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class TileGridLayout(_ItemListLayout):
    """Equal-width tiles in as many columns as fit: each tile at least `min_tile` and at most
    `max_tile` wide, a lone tile up to `max_single`. Tiles report their own height for a width
    (an image that scales plus a button row), so the grid only ever grows downwards."""

    def __init__(self, parent=None, min_tile: int = 130, max_tile: int = 230,
                 max_single: int = 320, spacing: int = 10):
        super().__init__(parent)
        self._min_tile = min_tile
        self._max_tile = max_tile
        self._max_single = max_single
        self._space = spacing

    def columns_and_tile_width(self, width: int) -> tuple[int, int]:
        n = len(self._visible())
        if n == 0:
            return 0, 0
        if width <= 0:                       # not laid out yet: assume the largest size
            width = self._max_single
        if n == 1:
            return 1, max(1, min(width, self._max_single))
        cols = max(1, min(n, (width + self._space) // (self._min_tile + self._space)))
        return cols, max(1, min(self._max_tile, (width - self._space * (cols - 1)) // cols))

    @staticmethod
    def _tile_height(item, width):
        return item.heightForWidth(width) if item.hasHeightForWidth() else item.sizeHint().height()

    def _arrange(self, rect, apply):
        r, m = self._inner(rect)
        items = self._visible()
        if not items:
            return m.top() + m.bottom()
        cols, tile_w = self.columns_and_tile_width(r.width())
        y = r.y()
        for start in range(0, len(items), cols):
            row = items[start:start + cols]
            heights = [self._tile_height(item, tile_w) for item in row]
            if apply:
                for i, (item, h) in enumerate(zip(row, heights)):
                    item.setGeometry(QRect(r.x() + i * (tile_w + self._space), y, tile_w, h))
            y += max(heights) + self._space
        return y - self._space - rect.y() + m.bottom()


class VerticalListLayout(QVBoxLayout):
    """QVBoxLayout for the content widget of a vertically scrolling QScrollArea.

    It reports no minimum width, so the scroll area always gives the list exactly the viewport's
    width: whatever a card asks for later, the list cannot become wider than what is visible and
    no horizontal scrollbar appears (a card that cannot shrink any further is squeezed or clipped
    at its right edge; buttons placed on the left stay reachable)."""

    def minimumSize(self):
        return QSize(0, super().minimumSize().height())


def vertical_only(scroll_area):
    """Turns off horizontal scrolling for a scroll area whose content uses VerticalListLayout."""
    scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll_area.setWidgetResizable(True)
