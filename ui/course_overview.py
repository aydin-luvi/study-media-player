"""Course Grid Overview: every lesson of the course as a card (thumbnail, progress, title).

The grid is a list view in icon mode with a painting delegate. The previous version built one
widget tree per lesson and rebuilt all of them on every resize event: with the real 159-lesson
course, opening the grid took ~0.8 s and every resize step ~0.4 s (measured 2026-11-29). A
delegate paints only the visible cards, re-flows instantly on resize, and thumbnails are decoded
in the background (ui/image_cache.py).
"""
import math
import os

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QProgressBar,
    QListWidget, QListWidgetItem, QListView, QAbstractItemView, QStyledItemDelegate, QStyle,
    QButtonGroup,
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QRect, QRectF, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen

from config import format_time, THUMBNAIL_DIR
import database
from ui.custom_dialogs import plain_tooltip
from ui.image_cache import image_cache
from i18n import tr

CARD_W, CARD_H = 240, 220          # card size (as before)
GAP = 16                           # space between cards
THUMB_W, THUMB_H = 224, 122


def _two_lines(metrics: QFontMetrics, text: str, width: int) -> str:
    """`text` word-wrapped into at most two lines, the second elided with '…'."""
    words = text.split()
    first = ""
    while words:
        candidate = f"{first} {words[0]}".strip()
        if metrics.horizontalAdvance(candidate) > width:
            break
        first = candidate
        words.pop(0)
    if not first:
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
    if not words:
        return first
    return first + "\n" + metrics.elidedText(" ".join(words), Qt.TextElideMode.ElideRight, width)


class LessonCardDelegate(QStyledItemDelegate):
    """Paints one lesson card: thumbnail with progress bar, title (two lines), duration and
    status. Thumbnails come from the background image cache; the view repaints when one
    arrives."""

    def __init__(self, view):
        super().__init__(view)
        self._view = view
        self._title_font = QFont()
        self._title_font.setPixelSize(11)
        self._title_font.setBold(True)
        self._small_font = QFont()
        self._small_font.setPixelSize(10)
        self._small_bold = QFont(self._small_font)
        self._small_bold.setBold(True)

    def sizeHint(self, option, index):
        return QSize(CARD_W + GAP, CARD_H + GAP)

    def _thumb_ready(self, _image):
        self._view.viewport().update()

    def paint(self, painter: QPainter, option, index):
        video = index.data(Qt.ItemDataRole.UserRole)
        if not video:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        cell = option.rect
        card = QRect(cell.x() + GAP // 2, cell.y() + GAP // 2, CARD_W, CARD_H)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus) and \
            bool(option.state & QStyle.StateFlag.State_Selected)

        # card
        painter.setBrush(QColor("#222222" if hovered else "#181818"))
        painter.setPen(QPen(QColor("#FF0000" if hovered or focused else "#282828"), 1))
        painter.drawRoundedRect(QRectF(card).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        # thumbnail
        thumb = QRect(card.x() + 8, card.y() + 8, THUMB_W, THUMB_H)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(thumb), 6, 6)
        painter.fillPath(clip, QColor("#0A0A0A"))
        dpr = painter.device().devicePixelRatioF() if painter.device() else 1.0
        path = str(THUMBNAIL_DIR / f"thumb_{video['id']}.jpg")
        box = QSize(math.ceil(THUMB_W * dpr), math.ceil(THUMB_W * 9 / 16 * dpr))
        image = image_cache().request(path, box, self._thumb_ready)
        if image is not None and not image.isNull():
            # centre-crop to the thumbnail box
            scaled = QSize(image.width(), image.height())
            scaled.scale(thumb.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            target = QRect(0, 0, scaled.width(), scaled.height())
            target.moveCenter(thumb.center())
            painter.save()
            painter.setClipPath(clip)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(target, image)
            painter.restore()
        else:
            painter.setPen(QColor("#555555"))
            f = QFont()
            f.setPixelSize(24)
            painter.setFont(f)
            painter.drawText(thumb, Qt.AlignmentFlag.AlignCenter, "▶")

        # progress bar under the thumbnail
        pct = float(video.get('progress_pct') or 0.0)
        done = bool(video.get('is_completed'))
        bar = QRect(thumb.x(), thumb.bottom() + 1, THUMB_W, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#272727"))
        painter.drawRect(bar)
        if done or pct > 0:
            fill = bar.adjusted(0, 0, 0, 0)
            fill.setWidth(THUMB_W if done else max(3, int(THUMB_W * min(100.0, pct) / 100.0)))
            painter.setBrush(QColor("#00E676" if done else "#FF0000"))
            painter.drawRect(fill)

        # title
        text_x, text_w = card.x() + 8, CARD_W - 16
        painter.setFont(self._title_font)
        painter.setPen(QColor("#FFFFFF"))
        title = video.get('title') or video.get('file_name') or tr("Untitled")
        title_rect = QRect(text_x, bar.bottom() + 8, text_w, 34)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                         _two_lines(QFontMetrics(self._title_font), title, text_w))

        # footer: duration | status
        foot = QRect(text_x, card.bottom() - 24, text_w, 16)
        dur = video.get('duration_ms') or 0
        painter.setFont(self._small_font)
        painter.setPen(QColor("#8B949E"))
        if dur > 0:
            painter.drawText(foot, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, format_time(dur))
        if video.get('file_missing'):
            status, color = tr("⚠ File not found"), "#D29922"       # as in the lesson list
        elif done:
            status, color = tr("✔ Completed"), "#00E676"
        elif pct >= 5.0:
            status, color = tr("{pct:.0f}%").format(pct=pct), "#FF5252"
        else:
            status, color = tr("Unwatched"), "#8B949E"
        painter.setFont(self._small_bold)
        painter.setPen(QColor(color))
        painter.drawText(foot, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, status)
        notes = video.get('notes_count') or 0
        if notes:
            painter.setPen(QColor("#3EA6FF"))
            painter.drawText(foot, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, f"📝 {notes}")
        painter.restore()


class _CardGrid(QListWidget):
    """Icon-mode list that keeps its columns centred in the available width."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._centre()

    def _centre(self):
        cell = self.gridSize().width()
        if cell <= 0:
            return
        available = self.viewport().width() + self.viewportMargins().left()
        cols = max(1, available // cell)
        pad = max(0, (available - cols * cell) // 2)
        if pad != self.viewportMargins().left():
            self.setViewportMargins(pad, 0, 0, 0)


class CourseOverviewWidget(QWidget):
    """Full-screen grid dashboard displaying all course videos and overall progress."""
    video_selected = pyqtSignal(dict)
    switch_to_player_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_playlist_id = None
        self.filter_mode = "all"
        self._cached_videos = []
        self._dirty = False
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(24, 16, 24, 16)
        main_layout.setSpacing(14)

        # Top Header Bar
        top_bar = QHBoxLayout()
        self.course_title = QLabel(tr("Course Overview"))
        self.course_title.setObjectName("sectionTitle")
        self.course_title.setTextFormat(Qt.TextFormat.PlainText)
        self.course_title.setStyleSheet("font-size: 18px; font-weight: bold; color: #FFFFFF;")
        top_bar.addWidget(self.course_title, stretch=1)

        self.back_to_player_btn = QPushButton(tr("▶ Back to Player"))
        self.back_to_player_btn.setObjectName("headerActionBtn")
        self.back_to_player_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_to_player_btn.clicked.connect(self.switch_to_player_requested.emit)
        top_bar.addWidget(self.back_to_player_btn)
        main_layout.addLayout(top_bar)

        # Overall Stats Banner (selectors scoped to the frame: an unscoped rule used to draw a
        # border and padding around the text and the bar inside it as well)
        self.stats_banner = QFrame()
        self.stats_banner.setObjectName("statsBanner")
        self.stats_banner.setStyleSheet(
            "QFrame#statsBanner { background-color: #181818; border-radius: 8px; border: 1px solid #282828; }")
        sb_layout = QVBoxLayout(self.stats_banner)
        sb_layout.setContentsMargins(16, 12, 16, 14)
        sb_layout.setSpacing(10)
        self.stats_text = QLabel(tr("0 / 0 Completed (0%)"))
        self.stats_text.setWordWrap(True)
        self.stats_text.setStyleSheet("font-size: 14px; color: #E0E0E0; font-weight: bold; background: transparent;")
        sb_layout.addWidget(self.stats_text)
        self.course_bar = QProgressBar()
        self.course_bar.setObjectName("courseProgressBar")
        self.course_bar.setRange(0, 100)
        self.course_bar.setValue(0)
        self.course_bar.setTextVisible(False)
        sb_layout.addWidget(self.course_bar)
        main_layout.addWidget(self.stats_banner)

        # Filter and Search Row
        ctrl_row = QHBoxLayout()
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(tr("🔍 Search lessons in course..."))
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMinimumWidth(180)
        self.search_box.setMaximumWidth(320)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refresh_grid)
        self.search_box.textChanged.connect(self._search_timer.start)
        ctrl_row.addWidget(self.search_box, stretch=1)
        ctrl_row.addStretch()

        self.pill_group = QButtonGroup(self)
        self.pill_group.setExclusive(True)
        self.pills = {}
        for mode, label in (("all", tr("All")), ("in_progress", tr("In Progress")),
                            ("unwatched", tr("Unwatched")), ("completed", tr("Completed"))):
            pill = QPushButton(label)
            pill.setObjectName("filterPill")
            pill.setCheckable(True)
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.clicked.connect(lambda _=False, m=mode: self._set_filter(m))
            self.pill_group.addButton(pill)
            ctrl_row.addWidget(pill)
            self.pills[mode] = pill
        self.pills["all"].setChecked(True)
        # names kept for callers / tests
        self.pill_all, self.pill_in_progress = self.pills["all"], self.pills["in_progress"]
        self.pill_unwatched, self.pill_completed = self.pills["unwatched"], self.pills["completed"]
        main_layout.addLayout(ctrl_row)

        # The grid
        self.grid = _CardGrid()
        self.grid.setObjectName("lessonGrid")
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setFlow(QListView.Flow.LeftToRight)
        self.grid.setWrapping(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setGridSize(QSize(CARD_W + GAP, CARD_H + GAP))
        self.grid.setSpacing(0)
        self.grid.setMouseTracking(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.verticalScrollBar().setSingleStep(24)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.grid.setFrameShape(QFrame.Shape.NoFrame)
        self.grid.setStyleSheet("QListWidget#lessonGrid { background: transparent; border: none; }"
                                "QListWidget#lessonGrid::item { background: transparent; border: none; }")
        self.grid.setCursor(Qt.CursorShape.PointingHandCursor)
        self.grid.setItemDelegate(LessonCardDelegate(self.grid))
        self.grid.itemClicked.connect(self._on_item_activated)
        self.grid.itemActivated.connect(self._on_item_activated)     # Enter on a focused card
        main_layout.addWidget(self.grid, stretch=1)

        self.empty_lbl = QLabel(tr("No lessons match this filter."))
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setStyleSheet("color: #8B949E; font-size: 13px; padding: 24px;")
        self.empty_lbl.hide()
        main_layout.addWidget(self.empty_lbl)

    # --- data ----------------------------------------------------------------------------
    def load_playlist(self, playlist_id: int):
        self.current_playlist_id = playlist_id
        pl = database.get_playlist(playlist_id)
        if pl:
            self.course_title.setText(tr("Course: {title}").format(title=pl['title']))
            self.course_title.setToolTip(plain_tooltip(pl['title']))
        self.refresh_grid()

    def showEvent(self, event):
        super().showEvent(event)
        # Always current when it appears (progress changes while watching are not pushed here)
        self.refresh_grid()

    def refresh_grid(self):
        """Reloads the cards; while the grid is hidden this waits until it is shown."""
        self._search_timer.stop()
        if not self.current_playlist_id:
            return
        if not self.isVisible():
            self._dirty = True
            return
        self._dirty = False
        query = self.search_box.text().strip()
        self._cached_videos = database.get_videos(self.current_playlist_id, self.filter_mode, query)
        stats = database.get_playlist_stats(self.current_playlist_id)

        comp, total, pct = stats['completed_videos'], stats['total_videos'], stats['completion_pct']
        tot_dur, wat_dur = format_time(stats['total_duration_ms']), format_time(stats['watched_duration_ms'])
        self.stats_text.setText(tr("Course Progress: {comp}/{total} Lessons Completed ({pct:.0f}%) • "
                                   "Studied: {wat_dur} / {tot_dur}").format(comp=comp, total=total,
                                                                            pct=pct, wat_dur=wat_dur,
                                                                            tot_dur=tot_dur))
        self.course_bar.setValue(int(pct))
        self._fill_grid()

    def _fill_grid(self):
        scroll = self.grid.verticalScrollBar().value()
        self.grid.setUpdatesEnabled(False)
        try:
            self.grid.clear()
            for v in self._cached_videos:
                title = v.get('title') or v.get('file_name') or tr("Untitled")
                item = QListWidgetItem(title)            # text: type-ahead search, screen readers
                video = dict(v)
                # A lesson whose file is gone says so, as in the lesson list (the grid showed it
                # like any other lesson, and opening it only then failed)
                video['file_missing'] = not os.path.isfile(v.get('file_path') or "")
                item.setData(Qt.ItemDataRole.UserRole, video)
                item.setToolTip(plain_tooltip(
                    title + "\n\n" + tr("File not found on this computer:\n{file_path}\n\n⚙️ Manage → "
                                         "📍 Relocate Folder… re-links it (progress and notes are "
                                         "kept).").format(file_path=v.get('file_path') or '')
                    if video['file_missing'] else title))
                item.setSizeHint(QSize(CARD_W + GAP, CARD_H + GAP))
                self.grid.addItem(item)
        finally:
            self.grid.setUpdatesEnabled(True)
        self.grid.verticalScrollBar().setValue(scroll)
        self.grid._centre()
        empty = not self._cached_videos
        self.grid.setVisible(not empty)
        self.empty_lbl.setVisible(empty)

    def card_count(self) -> int:
        return self.grid.count()

    # --- interaction -----------------------------------------------------------------------
    def _on_item_activated(self, item: QListWidgetItem):
        """Plays the card's lesson; the window switches to the player when it starts. (It used to
        switch here as well: a card whose file is missing said "not found" and then left the grid
        anyway.)"""
        video = item.data(Qt.ItemDataRole.UserRole)
        if video:
            self.video_selected.emit(video)

    def _set_filter(self, mode: str):
        self.filter_mode = mode
        self.pills[mode].setChecked(True)
        self.refresh_grid()
