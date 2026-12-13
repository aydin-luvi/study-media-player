import os
from pathlib import Path
from PyQt6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QProgressBar, QListWidget,
    QListWidgetItem, QAbstractItemView, QMenu, QFileDialog, QButtonGroup, QStyle,
    QStyledItemDelegate, QWidget, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QRect, QPoint
from PyQt6.QtGui import QPainter, QColor, QFont, QPixmap, QPen, QBrush

import config
from config import format_time, THUMBNAIL_DIR
import database
from platform_utils import reveal_in_file_manager
from ui.custom_dialogs import DarkMessageBox, take_safety_backup
from ui.responsive_layouts import FlowLayout
from i18n import tr

class VideoItemDelegate(QStyledItemDelegate):
    """
    QStyledItemDelegate that paints the lesson cards:
    - Video Thumbnail with Duration badge
    - Red Watched Progress Bar underneath the thumbnail
    - Title, Status Badge (Unwatched / In Progress % / Completed), and Notes count
    - Smooth 60 FPS scrolling even with 500+ videos
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cached_pixmaps = {}
        self._thumb_mtime = {}          # video id -> mtime of the thumbnail file in the cache

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 78)

    def update_thumbnail(self, video_id: int, thumb_path: str):
        """A thumbnail exists (or was just made). It is decoded when its row is painted, and only
        if the file changed: every list refresh used to decode all thumbnails of the course
        again (159 JPEGs, ~0.1 s per refresh / search keystroke)."""
        try:
            mtime = os.stat(thumb_path).st_mtime_ns
        except OSError:
            return
        if self._thumb_mtime.get(video_id) != mtime:
            self._thumb_mtime[video_id] = mtime
            self.cached_pixmaps.pop(video_id, None)

    def paint(self, painter: QPainter, option, index):
        video = index.data(Qt.ItemDataRole.UserRole)
        if not video:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = option.rect
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        is_active = video.get('is_active', False)

        # 1. Background Card
        if is_active:
            bg_color = QColor("#2A1515") if is_selected else QColor("#221010")
            border_color = QColor("#FF0000")
        elif is_selected:
            bg_color = QColor("#282828")
            border_color = QColor("#444444")
        elif is_hovered:
            bg_color = QColor("#1F1F1F")
            border_color = QColor("#333333")
        else:
            bg_color = QColor("#161616")
            border_color = QColor("#242424")

        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1))
        card_rect = rect.adjusted(3, 2, -3, -2)
        painter.drawRoundedRect(card_rect, 6, 6)

        # 2. Index Number (#1, #2...)
        index_num = index.row() + 1
        painter.setPen(QColor("#8B949E"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.drawText(card_rect.left() + 4, card_rect.top() + 36, f"{index_num}")

        # 3. Thumbnail Box
        thumb_x = card_rect.left() + 24
        thumb_y = card_rect.top() + 8
        thumb_w = 92
        thumb_h = 52
        thumb_rect = QRect(thumb_x, thumb_y, thumb_w, thumb_h)

        video_id = video['id']
        pix = self.cached_pixmaps.get(video_id)
        if not pix:
            thumb_file = THUMBNAIL_DIR / f"thumb_{video_id}.jpg"
            if thumb_file.exists():
                pix = QPixmap(str(thumb_file)).scaled(
                    thumb_w, thumb_h, 
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding, 
                    Qt.TransformationMode.SmoothTransformation
                )
                self.cached_pixmaps[video_id] = pix
                try:
                    self._thumb_mtime[video_id] = thumb_file.stat().st_mtime_ns
                except OSError:
                    pass

        if pix and not pix.isNull():
            painter.setClipRect(thumb_rect)
            painter.drawPixmap(thumb_x, thumb_y, pix)
            painter.setClipping(False)
        else:
            painter.setBrush(QBrush(QColor("#202020")))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(thumb_rect, 4, 4)
            painter.setPen(QColor("#555555"))
            painter.setFont(QFont("Segoe UI", 12))
            painter.drawText(thumb_rect, Qt.AlignmentFlag.AlignCenter, "▶")

        # Duration Badge (Bottom-right of thumbnail)
        dur_ms = video.get('duration_ms', 0)
        if dur_ms > 0:
            dur_str = format_time(dur_ms)
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            badge_w = len(dur_str) * 6 + 10
            badge_rect = QRect(thumb_x + thumb_w - badge_w - 4, thumb_y + thumb_h - 18, badge_w, 14)
            painter.setBrush(QBrush(QColor(0, 0, 0, 190)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 3, 3)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, dur_str)

        # 4. Red progress bar along the bottom of the thumbnail
        progress_pct = float(video.get('progress_pct', 0.0))
        is_completed = bool(video.get('is_completed', 0))

        bar_h = 4
        bar_y = thumb_y + thumb_h - bar_h
        
        # Background bar
        painter.setBrush(QBrush(QColor(60, 60, 60, 200)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(thumb_x, bar_y, thumb_w, bar_h)

        # Filled progress chunk (green = completed by the Settings rules; a fixed 90 % drew a full
        # green bar under "92% watched" when the limit was set higher)
        if is_completed:
            fill_w = thumb_w
            painter.setBrush(QBrush(QColor("#00E676"))) # Green for Completed
            painter.drawRect(thumb_x, bar_y, fill_w, bar_h)
        elif progress_pct > 0:
            fill_w = max(4, int((progress_pct / 100.0) * thumb_w))
            painter.setBrush(QBrush(QColor("#FF0000")))
            painter.drawRect(thumb_x, bar_y, fill_w, bar_h)

        # 5. Video Title & Info Text
        text_x = thumb_x + thumb_w + 10
        text_w = card_rect.right() - text_x - 6
        
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold if (is_active or is_selected) else QFont.Weight.Medium))
        painter.setPen(QColor("#FFFFFF") if is_active or is_selected else QColor("#E0E0E0"))
        
        title_text = video.get('title', video.get('file_name', 'Untitled'))
        title_rect = QRect(text_x, card_rect.top() + 6, text_w, 40)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                         self._two_line_elided(painter.fontMetrics(), title_text, text_w))

        # 6. Status Badge & Notes info
        info_y = card_rect.top() + 58
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        
        if video.get('file_missing'):
            status_text = tr("⚠ File not found")
            painter.setPen(QColor("#D29922"))
        elif is_active:
            status_text = (tr("▶ NOW PLAYING ({pct:.0f}%)").format(pct=progress_pct) if progress_pct > 0
                           else tr("▶ NOW PLAYING"))
            painter.setPen(QColor("#FF3333"))
        elif is_completed:
            status_text = tr("✔ Completed")
            painter.setPen(QColor("#00E676"))
        elif progress_pct >= 5.0:
            status_text = tr("▶ {pct:.0f}% watched").format(pct=progress_pct)
            painter.setPen(QColor("#FF7043"))
        else:
            status_text = tr("Unwatched")
            painter.setPen(QColor("#888888"))

        notes_count = video.get('notes_count', 0)
        # shortened only where it would reach the notes badge (a fixed 40 px reserve cut
        # "▶ NOW PLAYING (54%)" to "(5…" with room left before the badge)
        badge = f"📝{notes_count}" if notes_count > 0 else ""
        badge_x = card_rect.right() - 6 - (painter.fontMetrics().horizontalAdvance(badge) if badge else 0)
        status_w = max(10, (badge_x - 8 if badge else text_x + text_w) - text_x)
        painter.drawText(text_x, info_y, painter.fontMetrics().elidedText(
            status_text, Qt.TextElideMode.ElideRight, status_w))

        # Notes count badge, right-aligned
        if badge:
            painter.setPen(QColor("#3EA6FF"))
            painter.drawText(badge_x, info_y, badge)

        painter.restore()

    @staticmethod
    def _two_line_elided(metrics, text: str, width: int) -> str:
        """Word-wraps `text` into at most two lines, eliding the second with '…'."""
        if width <= 10:
            return ""
        words = text.split()
        first = ""
        while words:
            candidate = f"{first} {words[0]}".strip()
            if metrics.horizontalAdvance(candidate) > width:
                break
            first = candidate
            words.pop(0)
        if not first:  # a single very long word
            return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
        if not words:
            return first
        second = metrics.elidedText(" ".join(words), Qt.TextElideMode.ElideRight, width)
        return f"{first}\n{second}"

class PlaylistWidget(QFrame):
    """
    Playlist sidebar and course manager:
    - Overall Course Completion statistics & progress bar
    - Instant real-time search & filter pills (All / In Progress / Unwatched / Completed)
    - Fast 60fps card list with watched percentages and thumbnails
    - Context actions (Add videos, Scan folder, Resume, Mark completed)
    """
    video_selected = pyqtSignal(dict, bool)  # (video_dict, resume_flag)
    lesson_removed = pyqtSignal(int)         # a lesson was removed from its course (lesson id)
    playlist_stats_updated = pyqtSignal(dict)

    def __init__(self, thumbnail_worker=None, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarFrame")
        self.setMinimumWidth(280)
        self.setMaximumWidth(750)
        
        self.current_playlist_id = None
        self.active_video_id = None
        self.filter_mode = "all"
        self.thumbnail_worker = thumbnail_worker
        
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # 1. Course Stats Header Row
        header_top_row = QHBoxLayout()
        header_top_row.setSpacing(6)

        self.header_title = QLabel(tr("Course Playlist"))
        self.header_title.setTextFormat(Qt.TextFormat.PlainText)   # "HTML <p> basics" stays as typed
        self.header_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #FFFFFF;")
        header_top_row.addWidget(self.header_title)
        header_top_row.addStretch()

        self.sync_btn = QPushButton(tr("🔄 Sync"))
        self.sync_btn.setObjectName("headerSyncBtn")
        self.sync_btn.setToolTip(tr("Rescan course folder for newly added videos"))
        self.sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_btn.clicked.connect(self._on_sync_folder_clicked)
        header_top_row.addWidget(self.sync_btn)

        layout.addLayout(header_top_row)

        # Stats info text
        self.stats_label = QLabel(tr("0 / 0 Completed (0%)"))
        self.stats_label.setStyleSheet("font-size: 11px; color: #AAAAAA;")
        layout.addWidget(self.stats_label)

        # Overall Course Progress Bar
        self.course_progress_bar = QProgressBar()
        self.course_progress_bar.setObjectName("courseProgressBar")
        self.course_progress_bar.setRange(0, 100)
        self.course_progress_bar.setValue(0)
        layout.addWidget(self.course_progress_bar)

        # 2. Action Buttons (Add Videos / Scan Folder)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        
        self.add_btn = QPushButton(tr("+ Add Videos"))
        self.add_btn.setToolTip(tr("Add individual video files"))
        self.add_btn.clicked.connect(self._on_add_videos)
        btn_row.addWidget(self.add_btn)

        self.scan_folder_btn = QPushButton(tr("📁 Import Folder"))
        self.scan_folder_btn.setObjectName("primaryButton")
        self.scan_folder_btn.setToolTip(tr("Import folder containing video lessons"))
        self.scan_folder_btn.clicked.connect(self._on_scan_folder)
        btn_row.addWidget(self.scan_folder_btn)

        layout.addLayout(btn_row)

        # 3. Search Bar
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(tr("🔍 Search lessons..."))
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search_input)

        # 4. Filter Pills (All / In Progress / Unwatched / Completed). They wrap onto a second
        # line in a narrow sidebar: in a sideways-scrolling row the last pill was cut off at the
        # default width and nothing showed that the row could scroll. The last one says
        # "Completed" like the lesson cards, the course grid and the menus (it said "Done").
        filter_container = QWidget()
        filter_container.setObjectName("playlistFilterContainer")
        filter_container.setStyleSheet("QWidget#playlistFilterContainer { background: transparent; border: none; }")
        filter_layout = FlowLayout(filter_container, spacing=6)
        filter_layout.setContentsMargins(0, 2, 0, 2)
        sp = filter_container.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Policy.Ignored)      # take the width given, wrap inside it
        sp.setHeightForWidth(True)
        filter_container.setSizePolicy(sp)
        self.filter_container = filter_container
        
        self.pill_group = QButtonGroup(self)
        self.pill_group.setExclusive(True)

        self.pill_all = QPushButton(tr("All"))
        self.pill_all.setObjectName("filterPill")
        self.pill_all.setCheckable(True)
        self.pill_all.setChecked(True)
        self.pill_all.clicked.connect(lambda: self._set_filter("all"))
        self.pill_group.addButton(self.pill_all)
        filter_layout.addWidget(self.pill_all)

        self.pill_in_progress = QPushButton(tr("In Progress"))
        self.pill_in_progress.setObjectName("filterPill")
        self.pill_in_progress.setCheckable(True)
        self.pill_in_progress.clicked.connect(lambda: self._set_filter("in_progress"))
        self.pill_group.addButton(self.pill_in_progress)
        filter_layout.addWidget(self.pill_in_progress)

        self.pill_unwatched = QPushButton(tr("Unwatched"))
        self.pill_unwatched.setObjectName("filterPill")
        self.pill_unwatched.setCheckable(True)
        self.pill_unwatched.clicked.connect(lambda: self._set_filter("unwatched"))
        self.pill_group.addButton(self.pill_unwatched)
        filter_layout.addWidget(self.pill_unwatched)

        self.pill_completed = QPushButton(tr("Completed"))
        self.pill_completed.setObjectName("filterPill")
        self.pill_completed.setCheckable(True)
        self.pill_completed.clicked.connect(lambda: self._set_filter("completed"))
        self.pill_group.addButton(self.pill_completed)
        filter_layout.addWidget(self.pill_completed)
        for pill in (self.pill_all, self.pill_in_progress, self.pill_unwatched, self.pill_completed):
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(filter_container)

        # 5. Video List View with Custom Delegate
        self.list_widget = QListWidget()
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self._show_context_menu)
        
        self.delegate = VideoItemDelegate(self.list_widget)
        self.list_widget.setItemDelegate(self.delegate)
        self.list_widget.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        
        layout.addWidget(self.list_widget)

    def load_playlist(self, playlist_id: int, auto_sync: bool = True):
        same_course = playlist_id == self.current_playlist_id
        self.current_playlist_id = playlist_id
        try:
            pl = database.get_playlist(playlist_id)
            if pl:
                self.header_title.setText(pl['title'])
                database.touch_playlist(playlist_id)
                if auto_sync:
                    added, _ = database.sync_playlist_from_folder(playlist_id)
                    if added > 0:
                        self.playlist_created.emit(playlist_id)
        except Exception as e:
            print(f"[Playlist Widget Warning] {e}")
        self.refresh_list(keep_position=same_course)

    def _on_sync_folder_clicked(self):
        if not self.current_playlist_id:
            DarkMessageBox.warning(self, tr("No Course Selected"), tr("Please select or create a course playlist first."))
            return

        added_count, folder_path = database.sync_playlist_from_folder(self.current_playlist_id)

        # If no folder was bound yet, prompt user to select one
        if not folder_path or not os.path.exists(folder_path):
            folder_path = QFileDialog.getExistingDirectory(self, tr("Select Course Folder to Bind and Sync"))
            if folder_path:
                database.set_playlist_folder(self.current_playlist_id, folder_path)
                added_count, folder_path = database.sync_playlist_from_folder(self.current_playlist_id)
            else:
                return

        pl = database.get_playlist(self.current_playlist_id)
        course_name = pl["title"] if pl else tr("Course")
        folder_display = Path(folder_path).name or folder_path

        self.refresh_list()
        self.playlist_created.emit(self.current_playlist_id)

        if added_count > 0:
            DarkMessageBox.information(
                self,
                tr("Course Synced"),
                tr("Successfully synced with folder:\n{folder_path}\n\nFound and added {added_count} "
                   "new lesson(s) to '{course_name}'.").format(folder_path=folder_path,
                                                               added_count=added_count,
                                                               course_name=course_name)
            )
        else:
            DarkMessageBox.information(
                self,
                tr("Course Up to Date"),
                tr("All video lessons in folder '{folder_display}' are already indexed in "
                   "'{course_name}'.").format(folder_display=folder_display, course_name=course_name)
            )

    def refresh_list(self, keep_position: bool = True):
        """Reloads the lessons. The list stays where it was (it used to jump back to lesson 1
        after every refresh - a video ending, switching back to the player); a new filter or
        search starts at the top (keep_position=False)."""
        if not self.current_playlist_id:
            return
        scroll_value = self.list_widget.verticalScrollBar().value() if keep_position else 0

        query = self.search_input.text().strip()
        try:
            videos = database.get_videos(self.current_playlist_id, self.filter_mode, query)
            stats = database.get_playlist_stats(self.current_playlist_id)
        except Exception as e:
            # Corruption is repaired at startup (with the damaged file preserved); never swap
            # the database underneath a running session.
            print(f"[Playlist Load Error] {e}")
            videos = []
            stats = {'total_videos': 0, 'completed_videos': 0, 'completion_pct': 0.0, 'total_duration_ms': 0, 'watched_duration_ms': 0, 'in_progress_videos': 0, 'unwatched_videos': 0}


        # Update stats header
        total = stats['total_videos']
        comp = stats['completed_videos']
        pct = stats['completion_pct']
        tot_dur = format_time(stats['total_duration_ms'])
        wat_dur = format_time(stats['watched_duration_ms'])

        self.stats_label.setText(tr("{comp} / {total} Completed ({pct:.0f}%) • {wat_dur} / {tot_dur} "
                                    "studied").format(comp=comp, total=total, pct=pct, wat_dur=wat_dur,
                                                      tot_dur=tot_dur))
        self.course_progress_bar.setValue(int(pct))
        self.playlist_stats_updated.emit(stats)

        # Update filter pill counts
        self.pill_all.setText(tr("All ({total})").format(total=total))
        self.pill_in_progress.setText(tr("In Progress ({in_progress_videos})").format(
                                          in_progress_videos=stats['in_progress_videos']))
        self.pill_unwatched.setText(tr("Unwatched ({unwatched_videos})").format(
                                        unwatched_videos=stats['unwatched_videos']))
        self.pill_completed.setText(tr("Completed ({comp})").format(comp=comp))

        # Repopulate list
        self.list_widget.clear()
        for v in videos:
            v_copy = dict(v)
            v_copy['is_active'] = (v['id'] == self.active_video_id)
            v_copy['file_missing'] = not os.path.isfile(v['file_path'])
            
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, v_copy)
            if v_copy['file_missing']:
                item.setToolTip(tr("File not found on this computer:\n{file_path}\n\n⚙️ Manage → 📍 "
                                   "Relocate Folder… re-links it (progress and notes are kept).").format(
                                    file_path=v['file_path']))
            item.setSizeHint(QSize(self.list_widget.width() - 20, 80))
            self.list_widget.addItem(item)

            # Request thumbnail generation in background
            if self.thumbnail_worker and not v_copy['file_missing']:
                self.thumbnail_worker.enqueue(v['id'], v['file_path'], v['title'], v['duration_ms'])

        self.list_widget.doItemsLayout()          # the scroll range must exist before it is set
        self.list_widget.verticalScrollBar().setValue(scroll_value)

    def set_active_video(self, video_id: int, center: bool = False):
        """Marks the lesson that is loaded and brings it into view (centred with `center`)."""
        self.active_video_id = video_id
        active_item = None
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            v = item.data(Qt.ItemDataRole.UserRole)
            if v:
                v['is_active'] = (v['id'] == video_id)
                item.setData(Qt.ItemDataRole.UserRole, v)
                if v['is_active']:
                    active_item = item
        if active_item is not None:
            self._scroll_to_item(active_item, center)
        self.list_widget.viewport().update()

    def scroll_to_video(self, video_id: int):
        """Centres a lesson in the list without selecting or loading it."""
        for i in range(self.list_widget.count()):
            v = self.list_widget.item(i).data(Qt.ItemDataRole.UserRole)
            if v and v['id'] == video_id:
                self._scroll_to_item(self.list_widget.item(i), center=True)
                return True
        return False

    def _scroll_to_item(self, item, center: bool):
        self.list_widget.doItemsLayout()
        hint = (QAbstractItemView.ScrollHint.PositionAtCenter if center
                else QAbstractItemView.ScrollHint.EnsureVisible)
        self.list_widget.scrollToItem(item, hint)

    def update_video_progress_ui(self, video_id: int, pos_ms: int, duration_ms: int, pct: float):
        """Updates in-memory list item and course stats dynamically without full reload."""
        threshold = database.get_float_setting("auto_complete_threshold", 90.0)
        strict_mode = (database.get_setting("strict_progress_mode", "false").lower() == "true")
        is_completed = (pct >= threshold)
        
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            v = item.data(Qt.ItemDataRole.UserRole)
            if v and v['id'] == video_id:
                v['last_position_ms'] = pos_ms
                v['duration_ms'] = duration_ms
                v['progress_pct'] = round(pct, 1)
                if strict_mode:
                    v['is_completed'] = 1 if is_completed else 0
                else:
                    v['is_completed'] = 1 if (is_completed or v.get('is_completed', 0)) else 0
                item.setData(Qt.ItemDataRole.UserRole, v)
                break
        self.list_widget.viewport().update()

        if self.current_playlist_id:
            stats = database.get_playlist_stats(self.current_playlist_id)
            total = stats['total_videos']
            comp = stats['completed_videos']
            p = stats['completion_pct']
            tot_dur = format_time(stats['total_duration_ms'])
            wat_dur = format_time(stats['watched_duration_ms'])
            self.stats_label.setText(tr("{comp} / {total} Completed ({p:.0f}%) • {wat_dur} / "
                                        "{tot_dur} studied").format(comp=comp, total=total, p=p,
                                                                    wat_dur=wat_dur, tot_dur=tot_dur))
            self.course_progress_bar.setValue(int(p))

    def get_next_video(self) -> dict:
        """The lesson after the one loaded (Next, autoplay)."""
        return self._neighbour(+1)

    def get_prev_video(self) -> dict:
        """The lesson before the one loaded (Previous)."""
        return self._neighbour(-1)

    def _neighbour(self, step: int) -> dict:
        """The lesson after (+1) or before (-1) the loaded one in the loaded lesson's own course:
        the list may show another course meanwhile (autoplay used to stop there, and Next did
        nothing). Lessons whose files are missing are passed over; the first of them is offered
        only when no playable lesson follows, so its message says why nothing plays (autoplay
        used to stop at a missing file with a dialog). Without a loaded lesson, Next is the
        first lesson of the course shown."""
        active = self.active_video_id
        loaded = database.get_video_by_id(active) if active else None
        pid = loaded["playlist_id"] if loaded else self.current_playlist_id
        if not pid:
            return None
        videos = database.get_videos(pid)
        ids = [v["id"] for v in videos]
        if active in ids:
            i = ids.index(active)
            candidates = videos[i + 1:] if step > 0 else videos[:i][::-1]
        elif step > 0 and not active:
            candidates = videos
        else:
            return None
        for v in candidates:
            if os.path.isfile(v["file_path"]):
                return v
        return candidates[0] if candidates else None

    def on_thumbnail_ready(self, video_id: int, thumb_path: str):
        self.delegate.update_thumbnail(video_id, thumb_path)
        self.list_widget.viewport().update()

    def _set_filter(self, mode: str):
        self.filter_mode = mode
        self.refresh_list(keep_position=False)

    def _on_search_changed(self, text: str):
        self.refresh_list(keep_position=False)

    def _on_item_clicked(self, item: QListWidgetItem):
        video = item.data(Qt.ItemDataRole.UserRole)
        if video:
            self.video_selected.emit(video, True)

    def _on_item_double_clicked(self, item: QListWidgetItem):
        video = item.data(Qt.ItemDataRole.UserRole)
        if video:
            self.video_selected.emit(video, True)

    playlist_created = pyqtSignal(int)
    # lessons whose progress was reset here: the one in the player starts over (it saved its place
    # again within seconds, so the reset was undone)
    progress_reset = pyqtSignal(list)

    def _on_add_videos(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, tr("Select Video Lessons"), "", config.media_file_dialog_filter()
        )
        if not files:
            return
            
        first_parent = Path(files[0]).parent.name or tr("My Video Course")
        # The course is not tied to the files' folder here: it keeps what was picked (it was tied
        # to the first file's folder, and that folder's other videos joined it on the next
        # opening). Picking a whole folder ties it later (database.get_playlist_folder).
        if not self.current_playlist_id:
            self.current_playlist_id = database.create_playlist(first_parent, None, unique_title=True)
            self.playlist_created.emit(self.current_playlist_id)

        added = database.add_videos_to_playlist(self.current_playlist_id, files)
        self.refresh_list()

    def import_folder_path(self, folder_path: str):
        """Imports a folder programmatically (via Drag & Drop or CLI)."""
        if not folder_path or not os.path.exists(folder_path):
            return
        self._on_scan_folder(folder_path=folder_path)

    def _on_scan_folder(self, folder_path=None):
        if not folder_path:
            folder_path = QFileDialog.getExistingDirectory(self, tr("Select Course Folder Containing Videos"))
        if not folder_path:
            return
            
        video_files = database._scan_media_files(folder_path)

        if not video_files:
            DarkMessageBox.warning(self, tr("No Videos Found"), tr("No supported video files (.mp4, .mkv, .avi, etc.) found in that folder."))
            return

        # A folder is one course. It goes into the current course only when that course is still
        # empty or already belongs to this folder; a folder that belongs to another course opens
        # that course, and any other folder becomes a new course named after it (it used to be
        # added to whatever course was open, mixing two courses).
        target = self._course_for_folder(folder_path)
        if target is None:
            folder_name = Path(folder_path).name or tr("Imported Course")
            self.current_playlist_id = database.create_playlist(folder_name, folder_path, unique_title=True)
            database.add_videos_to_playlist(self.current_playlist_id, video_files)
            self.playlist_created.emit(self.current_playlist_id)
            self.refresh_list()
            return
        if target != self.current_playlist_id:
            self.current_playlist_id = target
            self.playlist_created.emit(target)
        database.set_playlist_folder(self.current_playlist_id, folder_path)

        # (the course's own folder read again: lessons removed from it stay out)
        added = database.add_videos_to_playlist(self.current_playlist_id, video_files, keep_removed_out=True)
        self.refresh_list()

    def _course_for_folder(self, folder_path: str):
        """The course an imported folder belongs to (see _on_scan_folder), or None for a new one."""
        import unicodedata

        def norm(p: str) -> str:
            return unicodedata.normalize("NFC", os.path.normcase(os.path.normpath(os.path.abspath(p))))
        wanted = norm(folder_path)
        for pl in database.get_all_playlists():
            if pl.get("folder_path") and database._is_local_absolute(pl["folder_path"]) \
                    and norm(pl["folder_path"]) == wanted:
                return pl["id"]
        if self.current_playlist_id and not database.get_videos(self.current_playlist_id):
            return self.current_playlist_id
        return None

    def _show_context_menu(self, pos: QPoint):
        item = self.list_widget.itemAt(pos)
        if not item:
            return
        video = item.data(Qt.ItemDataRole.UserRole)
        if not video:
            return

        menu = QMenu(self)
        
        resume_act = menu.addAction(tr("▶ Resume from last position"))
        start_act = menu.addAction(tr("⏮ Play from beginning"))
        menu.addSeparator()
        
        comp_act = menu.addAction(tr("✔ Mark as Completed") if not video.get('is_completed') else tr("Undo Completed"))
        reset_act = menu.addAction(tr("↺ Reset Progress (Mark Unwatched)..."))
        menu.addSeparator()
        
        explore_act = menu.addAction(tr("📁 Show in File Manager"))
        del_act = menu.addAction(tr("🗑️ Remove from Course..."))

        action = menu.exec(self.list_widget.mapToGlobal(pos))
        if action == resume_act:
            self.video_selected.emit(video, True)
        elif action == start_act:
            self.video_selected.emit(video, False)
        elif action == comp_act:
            new_val = not bool(video.get('is_completed', 0))
            database.mark_video_completed(video['id'], new_val)
            self.refresh_list()
        elif action == reset_act:
            self._confirm_reset_lesson(video)
        elif action == explore_act:
            if not reveal_in_file_manager(video['file_path']):
                DarkMessageBox.warning(self, tr("File Not Found"), tr("The lesson file is not available:\n"
                                                                  "{file_path}").format(
                                                                   file_path=video['file_path']))
        elif action == del_act:
            self._confirm_remove_lesson(video)

    def _confirm_reset_lesson(self, video: dict):
        """Resetting a lesson loses its place and completed mark: asked in red, never by habit."""
        pos = int(video.get('last_position_ms') or 0)
        pct = float(video.get('progress_pct') or 0.0)
        lost = [tr("its place ({time})").format(time=format_time(pos)) if pos > 0 else "",
                tr("its progress ({pct:.0f} %)").format(pct=pct) if pct > 0 else "",
                tr("its completed mark") if video.get('is_completed') else ""]
        lost = [x for x in lost if x]
        text = tr("Reset the progress of “{title}”?").format(title=video.get('title', '')) + "\n\n"
        text += ((tr("Lost: {items}.").format(items=", ".join(lost)) + " ") if lost else
                 tr("It has no progress yet.") + " ") + tr("Its notes stay. The player cannot undo this.")
        if DarkMessageBox.confirm_danger(self, tr("Reset Lesson Progress"), text, tr("Reset Progress")):
            database.reset_video_progress(video['id'])
            self.refresh_list()
            self.progress_reset.emit([video['id']])

    def _confirm_remove_lesson(self, video: dict):
        """Removing a lesson deletes its progress and notes from the library (the file stays)."""
        n_notes = int(video.get('notes_count') or 0)
        text = tr("Remove “{title}” from this course?").format(title=video.get('title', '')) + "\n\n"
        if n_notes:
            text += tr("Its progress and its {count} study note(s) are removed too. A safety backup "
                       "is saved first (⚙️ Settings → Restore Backup… brings it back).").format(count=n_notes)
        else:
            text += tr("Its progress is removed too (it has no notes).")
        text += "\n\n" + tr("The video file on disk is not touched. It stays out of this course; "
                             "+ Add Videos brings it back.")
        if not DarkMessageBox.confirm_danger(self, tr("Remove Lesson"), text, tr("Remove Lesson")):
            return
        if n_notes and not take_safety_backup(self, "pre_remove_lesson", tr("Remove Lesson")):
            return
        database.delete_video_from_playlist(video['id'])
        self.refresh_list()
        self.lesson_removed.emit(video['id'])
