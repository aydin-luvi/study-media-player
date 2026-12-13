import os
from pathlib import Path
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QProgressBar, QWidget, QFileDialog
)
from PyQt6.QtCore import Qt, pyqtSignal, QEvent
from PyQt6.QtGui import QColor, QFont, QFontMetrics
from ui.custom_dialogs import DarkMessageBox, ask_course_name, apply_dark_title_bar, plain_tooltip, take_safety_backup
from ui.merge_courses_dialog import MergeCoursesDialog, merge_summary

import config
import database
from i18n import tr, tr_n

class CourseManagerDialog(QDialog):
    """
    Comprehensive Course & Subject Playlist Manager.
    Allows creating, renaming, deleting, importing into, and resetting study courses.
    """
    course_selected = pyqtSignal(int)
    courses_updated = pyqtSignal()
    progress_reset = pyqtSignal(list)      # lesson ids whose progress was reset
    courses_merged = pyqtSignal(dict)   # database.merge_courses() result

    def __init__(self, parent=None, active_playlist_id=None, before_change=None):
        super().__init__(parent)
        self.active_playlist_id = active_playlist_id
        # Called before the library changes underneath the main window (saves progress / edits)
        self._before_change = before_change
        self.setWindowTitle(tr("📁 Course & Subject Playlist Manager"))
        self.setMinimumSize(920, 580)
        self.resize(960, 620)
        apply_dark_title_bar(self)
        self.setStyleSheet("""
            QDialog {
                background-color: #0F0F0F;
                color: #FFFFFF;
            }
            QLabel {
                color: #FFFFFF;
            }
            QPushButton {
                background-color: #272727;
                color: #F1F1F1;
                border: 1px solid #383838;
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #383838;
                border-color: #4F4F4F;
                color: #FFFFFF;
            }
            QPushButton#primaryButton {
                background-color: #CC0000;
                color: #FFFFFF;
                border: none;
                font-weight: bold;
            }
            QPushButton#primaryButton:hover {
                background-color: #FF0000;
            }
        """)
        self._init_ui()
        self._load_courses()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # 1. Header Banner
        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        
        title_lbl = QLabel(tr("📁 Course & Subject Library"))
        title_lbl.setStyleSheet("font-size: 22px; font-weight: bold; color: #FFFFFF;")
        header_layout.addWidget(title_lbl)

        sub_lbl = QLabel(tr("Manage your video courses, track study hours, rename subjects, and clean up test playlists."))
        sub_lbl.setStyleSheet("font-size: 13px; color: #AAAAAA;")
        header_layout.addWidget(sub_lbl)

        layout.addLayout(header_layout)

        # 2. Main Content: Table + Side Action Buttons
        content_layout = QHBoxLayout()
        content_layout.setSpacing(16)

        # Course Table
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([tr("Course Name"), tr("Lessons"), tr("Completion Progress"), tr("Time Studied")])
        # The course name comes first: its column is as wide as the longest name needs (as far as
        # the table allows) and the progress bar takes what is left. With the name column
        # stretching instead, the "⚠ missing" counts and a fixed 280 px bar left it about 100 px
        # and a 12-letter name such as "● Linear_Maths" became "● …" (reported 2026-12-11).
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.viewport().installEventFilter(self)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #141414;
                border: 1px solid #282828;
                border-radius: 8px;
                padding: 4px;
            }
            QTableWidget::item {
                padding: 10px 8px;
                border-bottom: 1px solid #202020;
                color: #E0E0E0;
            }
            QTableWidget::item:selected {
                background-color: #262626;
                color: #FFFFFF;
            }
            QHeaderView::section {
                background-color: #1C1C1C;
                color: #AAAAAA;
                padding: 8px;
                font-weight: bold;
                border: none;
                border-bottom: 2px solid #333333;
            }
        """)
        self.table.itemDoubleClicked.connect(self._on_open_selected)
        self.table.itemSelectionChanged.connect(self._update_button_states)
        content_layout.addWidget(self.table, stretch=1)

        # Side Action Buttons
        btn_box = QVBoxLayout()
        btn_box.setSpacing(10)

        self.open_btn = QPushButton(tr("▶ Open && Study"))
        self.open_btn.setObjectName("primaryButton")
        self.open_btn.setFixedHeight(38)
        self.open_btn.setToolTip(tr("Switch active workspace to this course and open Player"))
        self.open_btn.clicked.connect(self._on_open_selected)
        btn_box.addWidget(self.open_btn)

        self.new_btn = QPushButton(tr("➕ New Course..."))
        self.new_btn.setFixedHeight(34)
        self.new_btn.clicked.connect(self._on_create_course)
        btn_box.addWidget(self.new_btn)

        self.import_btn = QPushButton(tr("📂 Import Folder..."))
        self.import_btn.setFixedHeight(34)
        self.import_btn.clicked.connect(self._on_import_folder)
        btn_box.addWidget(self.import_btn)

        self.sync_btn = QPushButton(tr("🔄 Sync Folder"))
        self.sync_btn.setFixedHeight(34)
        self.sync_btn.setToolTip(tr("Rescan course folder on disk to index any newly added videos"))
        self.sync_btn.clicked.connect(self._on_sync_course)
        btn_box.addWidget(self.sync_btn)

        self.relocate_btn = QPushButton(tr("📍 Relocate Folder..."))
        self.relocate_btn.setFixedHeight(34)
        self.relocate_btn.setToolTip(
            tr("Videos moved (other drive, or data imported from Windows)? Pick the folder where they "
               "are now - lessons are re-linked by file name and keep their progress and notes.")
        )
        self.relocate_btn.clicked.connect(self._on_relocate_course)
        btn_box.addWidget(self.relocate_btn)

        self.rename_btn = QPushButton(tr("✏️ Rename Course..."))
        self.rename_btn.setFixedHeight(34)
        self.rename_btn.clicked.connect(self._on_rename_course)
        btn_box.addWidget(self.rename_btn)

        self.merge_btn = QPushButton(tr("🔀 Merge Into..."))
        self.merge_btn.setFixedHeight(34)
        self.merge_btn.setToolTip(
            tr("This course holds lessons of a bigger course? Move its notes and watch progress onto "
               "the bigger course's copies of those lessons.")
        )
        self.merge_btn.clicked.connect(self._on_merge_course)
        btn_box.addWidget(self.merge_btn)

        # Danger zone: set apart, red, and each action asks with a red confirmation
        btn_box.addSpacing(16)
        danger_lbl = QLabel(tr("Danger zone"))
        danger_lbl.setObjectName("dangerZoneLabel")
        danger_lbl.setStyleSheet("color: #FF6B6B; font-size: 11px; font-weight: bold;")
        btn_box.addWidget(danger_lbl)
        danger_style = ("QPushButton { background-color: #2A0E0E; color: #FF6B6B; border: 1px solid #8A1F1F; } "
                        "QPushButton:hover { background-color: #5A1A1A; color: #FFFFFF; }")

        self.reset_btn = QPushButton(tr("↺ Reset Progress..."))
        self.reset_btn.setStyleSheet(danger_style)
        self.reset_btn.setFixedHeight(34)
        self.reset_btn.setToolTip(tr("Marks every lesson of the course as unwatched (notes stay)"))
        self.reset_btn.clicked.connect(self._on_reset_progress)
        btn_box.addWidget(self.reset_btn)

        self.delete_btn = QPushButton(tr("🗑️ Delete Course..."))
        self.delete_btn.setStyleSheet(danger_style)
        self.delete_btn.setFixedHeight(34)
        self.delete_btn.setToolTip(tr("Removes the course with its progress and notes (your video files on disk are safe)"))
        self.delete_btn.clicked.connect(self._on_delete_course)
        btn_box.addWidget(self.delete_btn)

        btn_box.addStretch()

        self.close_btn = QPushButton(tr("Close"))
        self.close_btn.setFixedHeight(34)
        self.close_btn.clicked.connect(self.accept)
        btn_box.addWidget(self.close_btn)

        content_layout.addLayout(btn_box)
        layout.addLayout(content_layout)

    def _load_courses(self):
        """Populates the courses table with metrics and progress bars."""
        playlists = database.get_all_playlists()
        self.table.setRowCount(len(playlists))

        selected_row = 0
        for row, p in enumerate(playlists):
            p_id = p['id']
            stats = database.get_playlist_stats(p_id)
            total_vids = stats['total_videos']
            comp_vids = stats['completed_videos']
            pct = stats['completion_pct']
            tot_dur = config.format_time(stats['total_duration_ms'])
            wat_dur = config.format_time(stats['watched_duration_ms'])

            # 1. Course Name (with active indicator if currently loaded)
            is_active = (p_id == self.active_playlist_id)
            prefix = "● " if is_active else "📁 "
            title_item = QTableWidgetItem(f"{prefix}{p['title']}")
            title_item.setData(Qt.ItemDataRole.UserRole, p_id)
            title_item.setToolTip(plain_tooltip(p['title']))
            if is_active:
                title_item.setForeground(QColor("#FF4D4D"))
                title_item.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
                selected_row = row
            else:
                title_item.setFont(QFont("Segoe UI", 10))
            self.table.setItem(row, 0, title_item)

            # 2. Lessons count (+ files that are not available on this computer)
            missing = database.count_missing_files(p_id)
            lessons_text = tr_n("{n} lesson", "{n} lessons", total_vids).format(n=total_vids) + (
                "  " + tr("⚠ {count} missing").format(count=missing) if missing else "")
            lessons_item = QTableWidgetItem(lessons_text)
            if missing:
                lessons_item.setForeground(QColor("#D29922"))
                lessons_item.setToolTip(tr("Some lesson files were not found. Use 📍 Relocate Folder... to re-link them."))
            lessons_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, lessons_item)

            # 3. Completion Progress Widget (Bar + Text)
            prog_widget = QWidget()
            prog_layout = QHBoxLayout(prog_widget)
            prog_layout.setContentsMargins(4, 2, 4, 2)
            prog_layout.setSpacing(8)

            p_bar = QProgressBar()
            p_bar.setFixedHeight(8)
            p_bar.setRange(0, 100)
            p_bar.setValue(int(pct))
            p_bar.setTextVisible(False)
            if pct >= 100.0:
                p_bar.setStyleSheet("QProgressBar::chunk { background-color: #00E676; border-radius: 4px; }")
            else:
                p_bar.setStyleSheet("QProgressBar::chunk { background-color: #FF0000; border-radius: 4px; }")
            
            p_lbl = QLabel(tr("{done}/{total} ({pct:.0f}%)").format(done=comp_vids, total=total_vids, pct=pct))
            p_lbl.setStyleSheet("font-size: 11px; color: #CCCCCC; font-weight: bold; background: transparent; border: none;")
            p_lbl.setFixedWidth(105)

            prog_layout.addWidget(p_bar, stretch=1)
            prog_layout.addWidget(p_lbl)
            self.table.setCellWidget(row, 2, prog_widget)

            # 4. Time Studied
            time_item = QTableWidgetItem(f"{wat_dur} / {tot_dur}")
            time_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            time_item.setFont(QFont("Segoe UI", 9))
            self.table.setItem(row, 3, time_item)

        if playlists:
            self.table.selectRow(selected_row)
        self._fit_columns()
        self._update_button_states()

    NAME_PADDING = 2 * 8 + 12          # the items' padding (style sheet) and a little air
    MIN_PROGRESS_WIDTH = 160           # bar + "61/159 (38%)"

    def _fit_columns(self):
        """Gives the course name column the width its longest name needs, as far as the table
        allows; the progress bar column stretches over the rest."""
        t = self.table
        needed = max([QFontMetrics(t.item(r, 0).font()).horizontalAdvance(t.item(r, 0).text())
                      for r in range(t.rowCount()) if t.item(r, 0)] or [0]) + self.NAME_PADDING
        header_needed = QFontMetrics(t.horizontalHeader().font()).horizontalAdvance(tr("Course Name")) + 40
        others = sum(t.columnWidth(c) for c in (1, 3)) + self.MIN_PROGRESS_WIDTH
        room = t.viewport().width() - others
        t.setColumnWidth(0, max(header_needed, min(max(needed, header_needed), room)))

    def eventFilter(self, obj, event):
        if obj is self.table.viewport() and event.type() == QEvent.Type.Resize:
            self._fit_columns()
        return super().eventFilter(obj, event)

    def _get_selected_playlist_ids(self) -> list:
        """Returns list of playlist IDs for all currently selected rows."""
        selected_rows = sorted(set(index.row() for index in self.table.selectedIndexes()))
        ids = []
        for row in selected_rows:
            item = self.table.item(row, 0)
            if item:
                p_id = item.data(Qt.ItemDataRole.UserRole)
                if p_id is not None:
                    ids.append(p_id)
        return ids

    def _get_selected_playlist_id(self) -> int:
        ids = self._get_selected_playlist_ids()
        return ids[0] if ids else None

    def _update_button_states(self):
        selected_ids = self._get_selected_playlist_ids()
        count = len(selected_ids)
        self.open_btn.setEnabled(count == 1)
        self.sync_btn.setEnabled(count == 1)
        self.relocate_btn.setEnabled(count == 1)
        self.rename_btn.setEnabled(count == 1)
        self.merge_btn.setEnabled(count == 1 and self.table.rowCount() > 1)
        self.reset_btn.setEnabled(count >= 1)
        self.delete_btn.setEnabled(count >= 1)

        if count > 1:
            self.reset_btn.setText(tr("↺ Reset Progress ({count})...").format(count=count))
            self.delete_btn.setText(tr("🗑️ Delete Courses ({count})...").format(count=count))
        else:
            self.reset_btn.setText(tr("↺ Reset Progress..."))
            self.delete_btn.setText(tr("🗑️ Delete Course..."))

    def _on_sync_course(self):
        p_id = self._get_selected_playlist_id()
        if not p_id:
            return
        added, folder = database.sync_playlist_from_folder(p_id)
        if not folder or not os.path.exists(folder):
            folder = QFileDialog.getExistingDirectory(self, tr("Select Course Folder to Bind and Sync"))
            if folder:
                database.set_playlist_folder(p_id, folder)
                added, folder = database.sync_playlist_from_folder(p_id)
            else:
                return

        self._load_courses()
        self.courses_updated.emit()
        pl = database.get_playlist(p_id)
        c_title = pl["title"] if pl else tr("Course")
        folder_display = Path(folder).name or folder

        if added > 0:
            DarkMessageBox.information(
                self, 
                tr("Course Synced"),
                tr("Successfully synced with folder:\n{folder}\n\nFound and added {added} new lesson(s) "
                   "to '{c_title}'.").format(folder=folder, added=added, c_title=c_title)
            )
        else:
            DarkMessageBox.information(
                self, 
                tr("Course Up to Date"),
                tr("All video lessons in folder '{folder_display}' are already indexed in "
                   "'{c_title}'.").format(folder_display=folder_display, c_title=c_title)
            )

    def _on_relocate_course(self):
        p_id = self._get_selected_playlist_id()
        if not p_id:
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Select the Folder Where This Course's Videos Are Now"))
        if not folder:
            return
        if self._before_change:
            self._before_change()          # the lesson's place and notebook typing go into the backup
        res = database.relocate_playlist(p_id, folder)
        self._load_courses()
        self.courses_updated.emit()
        text = tr("Re-linked: {relinked}   Already OK: {already_ok}\nStill missing: {missing}   Skipped "
                  "(duplicate with notes): {conflicts}\n\nA backup of your study database was taken "
                  "before re-linking.").format(relinked=res['relinked'], already_ok=res['already_ok'],
                                               missing=res['missing'], conflicts=res['conflicts'])
        if not res["relinked"] and res["missing"]:
            text += "\n\n" + tr("None of the missing lessons is in that folder, so the course keeps its "
                                 "folder. Choose the folder that holds the course's videos.")
        DarkMessageBox.information(self, tr("Relocate Folder"), text)

    def _on_open_selected(self):
        p_id = self._get_selected_playlist_id()
        if p_id:
            self.course_selected.emit(p_id)
            self.accept()

    def _on_create_course(self):
        name = ask_course_name(self, tr("Create New Course"), tr("Enter Course / Subject Name:"))
        if name:
            new_id = database.create_playlist(name)
            self.active_playlist_id = new_id
            self._load_courses()
            self.courses_updated.emit()

    def _on_import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Select Folder Containing Video Lectures"))
        if not folder:
            return
        # A folder that already is a course opens that course (it used to become a second course
        # of the same videos, "Week 1 (2)", splitting progress and notes between the two)
        existing = database.course_for_folder(folder)
        if existing:
            added, _ = database.sync_playlist_from_folder(existing)
            self.active_playlist_id = existing
            self._load_courses()
            self.courses_updated.emit()
            title = (database.get_playlist(existing) or {}).get("title", "")
            DarkMessageBox.information(self, tr("Import Complete"), tr(
                "This folder already is the course “{title}”; {count} new video(s) were added to it.").format(
                    title=title, count=added))
            return

        new_id = database.create_playlist(Path(folder).name or tr("New Imported Course"), folder,
                                          unique_title=True)
        folder_name = database.get_playlist(new_id)["title"]

        video_files = database._scan_media_files(folder)
        if video_files:
            database.add_videos_to_playlist(new_id, video_files)
            
        self.active_playlist_id = new_id
        self._load_courses()
        self.courses_updated.emit()
        DarkMessageBox.information(self, tr("Import Complete"), tr("Imported {count} video lessons into "
                                                               "'{folder_name}'.").format(
                                                                count=len(video_files),
                                                                folder_name=folder_name))

    def _on_rename_course(self):
        p_id = self._get_selected_playlist_id()
        if not p_id:
            return
        p = database.get_playlist(p_id)
        if not p:
            return
        
        new_name = ask_course_name(self, tr("Rename Course"), tr("Enter new course title:"),
                                   default_text=p['title'], except_id=p_id)
        if new_name:
            database.rename_playlist(p_id, new_name)
            self._load_courses()
            self.courses_updated.emit()

    def _on_merge_course(self):
        p_id = self._get_selected_playlist_id()
        if not p_id:
            return
        if self._before_change:
            self._before_change()
        dlg = MergeCoursesDialog(self, p_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_info:
            return
        res = dlg.result_info
        if res["removed_source"] and self.active_playlist_id == p_id:
            self.active_playlist_id = res["target_id"]
        self._load_courses()
        # Before any message box: its event loop would let the player save progress to a lesson
        # of the removed course
        self.courses_merged.emit(res)
        DarkMessageBox.information(self, tr("Courses Merged"), merge_summary(res))

    def _on_reset_progress(self):
        selected_ids = self._get_selected_playlist_ids()
        if not selected_ids:
            return
        watched = sum(database.course_study_data(p)["watched"] for p in selected_ids)
        if len(selected_ids) == 1:
            p = database.get_playlist(selected_ids[0])
            question = tr("Reset the progress of the course “{title}”?").format(title=p['title'] if p else "")
            action = tr("Reset Progress")
        else:
            question = tr("Reset the progress of the {count} selected courses?").format(count=len(selected_ids))
            action = tr("Reset {count} Courses").format(count=len(selected_ids))
        msg = (question + "\n\n" +
               tr_n("{n} lesson with progress goes back to unwatched: its place, its percentage and its "
                    "completed mark are lost.",
                    "{n} lessons with progress go back to unwatched: their place, their percentage and "
                    "their completed mark are lost.", watched).format(n=watched) + " " +
               tr("Notes, slides and notebooks stay.") + "\n\n" +
               tr("A safety backup is saved first (⚙️ Settings → Restore Backup… brings it back)."))
        if not DarkMessageBox.confirm_danger(self, tr("Reset Course Progress"), msg, action):
            return
        if self._before_change:
            self._before_change()          # the safety backup includes the last seconds of study
        if not take_safety_backup(self, "pre_reset", tr("Reset Course Progress")):
            return
        lessons = [v["id"] for p_id in selected_ids for v in database.get_videos(p_id)]
        for p_id in selected_ids:
            database.reset_playlist_progress(p_id)
        self._load_courses()
        self.courses_updated.emit()
        self.progress_reset.emit(lessons)

    def _on_delete_course(self):
        selected_ids = self._get_selected_playlist_ids()
        if not selected_ids:
            return
        data = [database.course_study_data(p) for p in selected_ids]
        notes, books = sum(d["notes"] for d in data), sum(d["notebooks"] for d in data)
        if len(selected_ids) == 1:
            p = database.get_playlist(selected_ids[0])
            title = p['title'] if p else ""
            question = tr("Delete the course “{title}” from the library?").format(title=title)
            removed = tr("Removed with it: {notes} note(s), {books} notebook(s) with text, and all progress.")
            action, word = tr("Delete Course"), title
        else:
            question = tr("Delete the {count} selected courses from the library?").format(count=len(selected_ids))
            removed = tr("Removed with them: {notes} note(s), {books} notebook(s) with text, and all progress.")
            action = word = tr("Delete {count} Courses").format(count=len(selected_ids))
        msg = (question + "\n\n" + removed.format(notes=notes, books=books) + " " +
               tr("Your video files on disk are NOT deleted.") + "\n\n" +
               tr("A safety backup is saved first (⚙️ Settings → Restore Backup… brings it back)."))
        # Notes or notebooks are hours of work: the name has to be typed before the button works
        confirm_text = word if (notes or books) else None
        if not DarkMessageBox.confirm_danger(self, tr("Delete Course"), msg, action, confirm_text):
            return
        if self._before_change:
            self._before_change()          # notebook typing and the lesson's place go into the backup
        if not take_safety_backup(self, "pre_delete_course", tr("Delete Course")):
            return
        for p_id in selected_ids:
            database.delete_playlist(p_id)

        # If we deleted the active course, pick next available
        playlists = database.get_all_playlists()
        self.active_playlist_id = playlists[0]['id'] if playlists else None

        self._load_courses()
        self.courses_updated.emit()
        if self.active_playlist_id:
            self.course_selected.emit(self.active_playlist_id)
