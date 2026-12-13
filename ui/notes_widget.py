import os
from PyQt6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, QLineEdit, QPushButton, QScrollArea,
    QWidget, QFileDialog, QMenu, QApplication, QSizePolicy, QDialog, QLayout
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QPixmap, QKeySequence, QShortcut

from config import format_time
import database
from ui.custom_dialogs import DarkMessageBox, export_start_path
from ui import notebooks
from ui.notebooks import NotebookPanel
from ui.responsive_layouts import VerticalListLayout, vertical_only
from ui.snapshot_editor_dialog import SnapshotEditorDialog
from ui.smart_notes_workspace import (
    ImageViewerDialog, NoteCardList, NoteCardWidget, NoteMoment, export_course_document_with_dialog
)
from i18n import tr

def save_note_or_explain(parent, video_id, time_ms, text, snapshot_path, tags) -> bool:
    """Saves a note; when no lesson is open, its lesson is no longer in the library (removed
    meanwhile) or the database refuses it, says so instead of losing the typed text silently."""
    import sqlite3
    if not video_id:
        # Save did nothing at all here (the Notes Hub opened without a lesson, a course chosen
        # in the header): the text just stayed in the box
        DarkMessageBox.information(
            parent, tr("Note Not Saved"),
            tr("A note belongs to a moment of a lesson: open a lesson first (your text stays in the box)."))
        return False
    try:
        database.add_note(video_id, time_ms, text, snapshot_path=snapshot_path, tags=tags)
        return True
    except sqlite3.Error as e:
        gone = database.get_video_by_id(video_id) is None
        DarkMessageBox.warning(
            parent, tr("Note Not Saved"),
            (tr("This lesson is no longer in the library, so the note cannot be saved with it. "
                "Your text is still in the box: copy it before you go on.") if gone else
             tr("The note could not be saved: {error} Your text is still in the box: copy it "
                "before you go on.").format(error=e)))
        return False


class NotesWidget(QFrame):
    """
    Interactive Study Notes and Timestamped Bookmarking sidebar drawer.
    Supports time-synced bookmarks, slide snapshots, tags, and multi-format exports.
    """
    seek_requested = pyqtSignal(int)  # timestamp_ms
    play_video_requested = pyqtSignal(int, int) # video_id, timestamp_ms
    close_requested = pyqtSignal()
    capture_snapshot_requested = pyqtSignal()
    add_snapshot_for_note_requested = pyqtSignal(int) # note_id
    # The Notes Hub shows the same notes and the same captured slide: MainWindow passes these on
    # (a slide saved with a note here stayed waiting in the Hub's composer and was saved again)
    notes_changed = pyqtSignal()
    staged_snapshot_changed = pyqtSignal(object)     # the slide waiting in the composer, or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarFrame")
        self.setMinimumWidth(320)
        self.setMaximumWidth(750)
        
        self.current_video_id = None
        self.current_playlist_id = None
        self.current_time_ms = 0
        self.staged_snapshot_path = None
        self.active_tab_idx = 0
        
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        # 1. Header Bar
        header_layout = QHBoxLayout()
        header_layout.setSpacing(6)

        title = QLabel(tr("📝 Study Notes"))
        title.setStyleSheet("font-size: 14px; font-weight: bold; color: #FFFFFF;")
        header_layout.addWidget(title)
        
        header_layout.addStretch()

        # Export Menu Button
        self.export_btn = QPushButton(tr("🔮 Export ▾"))
        self.export_btn.setObjectName("filterPill")
        self.export_btn.setToolTip(tr("Export notes: for note-taking apps, as flash cards, Markdown or a document"))
        self.export_btn.setStyleSheet("""
            QPushButton {
                background-color: #21262D;
                border: 1px solid #30363D;
                color: #C9D1D9;
                padding: 4px 10px;
                border-radius: 5px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #30363D;
                color: #58A6FF;
            }
        """)
        
        export_menu = QMenu(self)
        export_menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 16px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
        """)
        
        copy_notes_act = export_menu.addAction(tr("📋 Copy Notes (to paste into a note app)"))
        copy_notes_act.triggered.connect(self._on_copy_notes)

        wiki_md_act = export_menu.addAction(tr("🔮 Export as Wiki-Linked Markdown (.md)..."))
        wiki_md_act.triggered.connect(self._on_export_wiki_markdown)

        flashcards_act = export_menu.addAction(tr("📇 Export as Flashcards (.tsv)..."))
        flashcards_act.triggered.connect(self._on_export_flashcards)

        md_act = export_menu.addAction(tr("📄 Standard Markdown (.md)..."))
        md_act.triggered.connect(self._on_export_markdown)

        export_menu.addSeparator()

        course_doc_act = export_menu.addAction(tr("📝 Course Document for Word Processors (.odt)..."))
        course_doc_act.triggered.connect(self._on_export_course_document)

        course_md_act = export_menu.addAction(tr("📚 Export Course Study Guide (.md)..."))
        course_md_act.triggered.connect(self._on_export_course_guide_md)

        course_json_act = export_menu.addAction(tr("📦 Export Course JSON (For Note Apps)..."))
        course_json_act.triggered.connect(self._on_export_course_json)

        course_html_act = export_menu.addAction(tr("📑 Export Course Study Guide (.html)..."))
        course_html_act.triggered.connect(self._on_export_course_guide_html)

        # Course exports include the notebooks: typing still waiting for its 400 ms save is
        # written first
        export_menu.aboutToShow.connect(notebooks.flush_all)
        self.export_btn.setMenu(export_menu)
        self.export_btn.clicked.connect(self.export_btn.showMenu)
        header_layout.addWidget(self.export_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(26, 26)
        self.close_btn.setToolTip(tr("Close Notes Drawer (N)"))
        self.close_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                color: #8B949E;
                font-size: 14px;
                font-weight: bold;
                border-radius: 13px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #21262D;
                color: #FF7B72;
            }
        """)
        self.close_btn.clicked.connect(self.close_requested.emit)
        header_layout.addWidget(self.close_btn)

        main_layout.addLayout(header_layout)

        # Tab Selector: [ ⏱️ Lesson Notes ] [ 📚 Course Timeline ] [ 📌 Notebook ]
        tab_layout = QHBoxLayout()
        tab_layout.setSpacing(4)

        tab_style = """
            QPushButton {
                background-color: #21262D;
                color: #8B949E;
                border: 1px solid #30363D;
                border-radius: 5px;
                padding: 5px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:checked {
                background-color: #1F6FEB;
                color: #FFFFFF;
                border-color: #58A6FF;
            }
        """

        self.btn_tab_lesson = QPushButton(tr("⏱️ Lesson"))
        self.btn_tab_lesson.setCheckable(True)
        self.btn_tab_lesson.setChecked(True)
        self.btn_tab_lesson.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_lesson.setStyleSheet(tab_style)
        self.btn_tab_lesson.clicked.connect(lambda: self._switch_notes_tab(0))
        tab_layout.addWidget(self.btn_tab_lesson, stretch=1)

        self.btn_tab_timeline = QPushButton(tr("📚 Course Timeline"))
        self.btn_tab_timeline.setCheckable(True)
        self.btn_tab_timeline.setChecked(False)
        self.btn_tab_timeline.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_timeline.setStyleSheet(tab_style)
        self.btn_tab_timeline.clicked.connect(lambda: self._switch_notes_tab(1))
        tab_layout.addWidget(self.btn_tab_timeline, stretch=1)

        self.btn_tab_course = QPushButton(tr("📌 Notebook"))
        self.btn_tab_course.setCheckable(True)
        self.btn_tab_course.setChecked(False)
        self.btn_tab_course.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_course.setStyleSheet(tab_style)
        self.btn_tab_course.clicked.connect(lambda: self._switch_notes_tab(2))
        tab_layout.addWidget(self.btn_tab_course, stretch=1)

        main_layout.addLayout(tab_layout)

        # Tab Page 1: Lesson Notes Container
        self.lesson_container = QWidget()
        lesson_layout = QVBoxLayout(self.lesson_container)
        lesson_layout.setContentsMargins(0, 0, 0, 0)
        lesson_layout.setSpacing(8)

        # 2. Add Note Input Section (Compact Sleek Composer Card)
        input_container = QFrame()
        input_container.setObjectName("notesComposer")
        input_container.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        input_container.setStyleSheet("""
            QFrame#notesComposer {
                background-color: #161B22;
                border: 1px solid #30363D;
                border-radius: 8px;
                padding: 4px;
            }
        """)
        input_layout = QVBoxLayout(input_container)
        input_layout.setContentsMargins(8, 8, 8, 8)
        input_layout.setSpacing(6)

        # Top tools in composer: Bookmark timestamp + Snap button
        comp_tools = QHBoxLayout()
        comp_tools.setSpacing(6)

        self.ts_label = QPushButton()
        self.moment = NoteMoment(self.ts_label, lambda ms: tr("⏱️ Bookmark: {format_time}").format(
            format_time=format_time(ms)))
        comp_tools.addWidget(self.ts_label)

        comp_tools.addStretch()

        self.snap_btn = QPushButton(tr("📸 Snap Slide"))
        self.snap_btn.setToolTip(tr("Capture current video frame (Alt+S)"))
        self.snap_btn.setStyleSheet("""
            QPushButton {
                background-color: #238636;
                color: #FFFFFF;
                font-weight: bold;
                border: none;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #2EA043;
            }
        """)
        self.snap_btn.clicked.connect(self.capture_snapshot_requested.emit)
        comp_tools.addWidget(self.snap_btn)
        input_layout.addLayout(comp_tools)

        # Staged Snapshot Preview
        self.snap_preview = QWidget()
        sp_layout = QHBoxLayout(self.snap_preview)
        sp_layout.setContentsMargins(0, 2, 0, 2)
        sp_layout.setSpacing(6)
        self.snap_img = QLabel()
        self.snap_img.setFixedHeight(48)
        self.snap_img.setStyleSheet("border: 1px solid #30363D; border-radius: 4px; background-color: #0D1117;")
        sp_layout.addWidget(self.snap_img)

        self.draw_snap_btn = QPushButton(tr("✏️ Draw && Annotate"))
        self.draw_snap_btn.setStyleSheet("""
            QPushButton {
                background-color: #1F6FEB;
                color: #FFFFFF;
                font-weight: bold;
                border: none;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #388BFD;
            }
        """)
        self.draw_snap_btn.clicked.connect(self._open_staged_editor)
        sp_layout.addWidget(self.draw_snap_btn)

        rem_btn = QPushButton("✕")
        rem_btn.setToolTip(tr("Remove snapshot"))
        rem_btn.setStyleSheet("color: #FF7B72; font-weight: bold; background: transparent; border: none; font-size: 12px;")
        rem_btn.clicked.connect(self._discard_staged_snapshot)
        sp_layout.addWidget(rem_btn)
        sp_layout.addStretch()
        self.snap_preview.setVisible(False)
        input_layout.addWidget(self.snap_preview)

        # Note Text Edit
        self.note_edit = QTextEdit()
        self.note_edit.setPlaceholderText(tr("Write key concept, formula, or question here..."))
        self.note_edit.setFixedHeight(72)
        self.note_edit.setStyleSheet("""
            QTextEdit {
                background-color: #0D1117;
                border: 1px solid #30363D;
                border-radius: 5px;
                color: #C9D1D9;
                padding: 6px;
                font-size: 12px;
            }
            QTextEdit:focus {
                border: 1px solid #58A6FF;
            }
        """)
        input_layout.addWidget(self.note_edit)
        self.note_edit.textChanged.connect(self._on_note_text_changed)
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = QShortcut(QKeySequence(seq), self.note_edit, self._on_save_note)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

        # Tag Input + Save Button
        bottom_box = QHBoxLayout()
        bottom_box.setSpacing(6)

        self.tag_edit = QLineEdit()
        self.tag_edit.setPlaceholderText(tr("Tags: #important #formula"))
        self.tag_edit.setFixedHeight(28)
        self.tag_edit.setStyleSheet("""
            QLineEdit {
                background-color: #0D1117;
                border: 1px solid #30363D;
                border-radius: 5px;
                color: #8B949E;
                padding: 2px 8px;
                font-size: 11px;
            }
            QLineEdit:focus {
                border: 1px solid #58A6FF;
                color: #C9D1D9;
            }
        """)
        self.tag_edit.returnPressed.connect(self._on_save_note)
        bottom_box.addWidget(self.tag_edit, stretch=1)

        self.save_note_btn = QPushButton(tr("+ Save (Ctrl+Enter)"))
        self.save_note_btn.setFixedHeight(28)
        self.save_note_btn.setToolTip(tr("Save bookmark note (Ctrl+Enter)"))
        self.save_note_btn.setStyleSheet("""
            QPushButton {
                background-color: #CC0000;
                color: #FFFFFF;
                font-weight: bold;
                border: none;
                border-radius: 5px;
                padding: 2px 14px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #FF0000;
            }
        """)
        self.save_note_btn.clicked.connect(self._on_save_note)
        bottom_box.addWidget(self.save_note_btn)

        input_layout.addLayout(bottom_box)
        lesson_layout.addWidget(input_container)

        # 3. Saved Bookmarks Header
        self.notes_label = QLabel(tr("📌 Saved Bookmarks (0)"))
        self.notes_label.setStyleSheet("color: #8B949E; font-size: 12px; font-weight: bold; margin-top: 2px;")
        lesson_layout.addWidget(self.notes_label)

        # 4. Notes Scroll Area: scrolls vertically only. Its list always has the drawer's width,
        # whatever a card contains (several slides used to push it sideways, Edit out of view).
        self.notes_scroll = QScrollArea()
        vertical_only(self.notes_scroll)
        self.notes_scroll.setStyleSheet("""
            QScrollArea {
                background-color: #0D1117;
                border: 1px solid #21262D;
                border-radius: 6px;
            }
        """)

        self.notes_container = QWidget()
        self.notes_container_layout = VerticalListLayout(self.notes_container)
        self.notes_container_layout.setContentsMargins(6, 6, 6, 6)
        self.notes_container_layout.setSpacing(6)
        self.notes_container_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.notes_container_layout.addStretch()

        self.notes_scroll.setWidget(self.notes_container)
        self.empty_lbl = QLabel(tr("📌 No study bookmarks yet.\n\nType notes above and click '+ Save' or '📸 Snap Slide' to bookmark key moments!"))
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setStyleSheet("color: #8B949E; font-size: 12px; padding: 24px; line-height: 1.4;")
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setParent(self.notes_container)
        self.empty_lbl.hide()
        # Cards are reused between refreshes (ui/smart_notes_workspace.NoteCardList)
        self.card_list = NoteCardList(self.notes_container_layout, self.empty_lbl, self._make_card)
        self._scroll_top_timer = QTimer(self)
        self._scroll_top_timer.setSingleShot(True)
        self._scroll_top_timer.setInterval(10)
        self._scroll_top_timer.timeout.connect(lambda: self.notes_scroll.verticalScrollBar().setValue(0))
        lesson_layout.addWidget(self.notes_scroll, stretch=1)
        main_layout.addWidget(self.lesson_container, stretch=1)

        # Tab Page 2: Course-wide Notebook Container
        self.course_container = QWidget()
        course_layout = QVBoxLayout(self.course_container)
        course_layout.setContentsMargins(0, 0, 0, 0)
        course_layout.setSpacing(6)

        # Notebook tabs ("1  Course Overview", "2  Ideas", ...), save status and the editor. The
        # same panel (ui/notebooks.py) sits in the Notes Hub; a quick note (keys 1-9) or a copied
        # note reaches both views.
        self.notebook_panel = NotebookPanel(workspace_style=False)
        self.course_note_edit = self.notebook_panel.editor          # names used elsewhere
        self.course_save_status = self.notebook_panel.status
        self.course_save_timer = self.notebook_panel.save_timer
        self.course_note_edit.setPlaceholderText(
            tr("Write comprehensive course notes, key formulas, summary sheets, exam prep reminders, or curriculum outlines here...\n\n"
               "• Paste or drag-and-drop slide screenshots directly into this notebook.\n"
               "• ＋ adds another notebook. While watching, keys 1-9 add a quick note to notebook 1-9.")
        )
        self.course_note_edit.setStyleSheet("""
            QTextEdit {
                background-color: #0D1117;
                border: 1px solid #30363D;
                border-radius: 6px;
                color: #C9D1D9;
                padding: 10px;
                font-size: 12px;
                line-height: 1.5;
            }
            QTextEdit:focus {
                border: 1px solid #58A6FF;
            }
        """)
        course_layout.addWidget(self.notebook_panel, stretch=1)

        main_layout.addWidget(self.course_container, stretch=1)
        self.course_container.setVisible(False)

    def _switch_notes_tab(self, tab_idx: int):
        self.active_tab_idx = tab_idx
        self.btn_tab_lesson.setChecked(tab_idx == 0)
        self.btn_tab_timeline.setChecked(tab_idx == 1)
        self.btn_tab_course.setChecked(tab_idx == 2)
        is_notebook = (tab_idx == 2)
        self.lesson_container.setVisible(not is_notebook)
        self.course_container.setVisible(is_notebook)
        if is_notebook:
            self._reload_course_note()
        else:
            self.refresh_notes()

    def flush_pending_saves(self):
        """Writes a pending (debounced) notebook edit immediately."""
        self.notebook_panel.flush_pending_saves()

    def _reload_course_note(self):
        """Shows the current course's notebooks (writing any pending edit first)."""
        self.notebook_panel.flush_pending_saves()
        if self.current_playlist_id:
            self.notebook_panel.set_course(self.current_playlist_id)

    def set_video(self, video_id: int, playlist_id: int = None):
        self.flush_pending_saves()
        self.current_video_id = video_id
        self.moment.follow(video_id=video_id)
        if playlist_id:
            self.current_playlist_id = playlist_id
        elif video_id:
            vid = database.get_video_by_id(video_id)
            if vid:
                self.current_playlist_id = vid.get('playlist_id')
        self.refresh_notes()
        if self.course_container.isVisible():
            self._reload_course_note()

    def set_current_time(self, time_ms: int):
        self.current_time_ms = time_ms
        self.moment.follow(ms=time_ms)

    def _on_note_text_changed(self):
        if self.note_edit.toPlainText().strip():
            self.moment.pin()
        elif not self.staged_snapshot_path:
            self.moment.unpin()

    def set_staged_snapshot(self, snapshot_path: str):
        if snapshot_path and os.path.exists(snapshot_path):
            self.moment.pin()                  # the note is about the captured moment
            self.staged_snapshot_path = snapshot_path
            pix = QPixmap(snapshot_path)
            self.snap_img.setPixmap(pix.scaled(85, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.snap_preview.setVisible(True)

    def _clear_staged_snapshot(self):
        self.staged_snapshot_path = None
        self.snap_preview.setVisible(False)
        if not self.note_edit.toPlainText().strip():
            self.moment.unpin()

    def _discard_staged_snapshot(self):
        """✕ on the waiting slide: gone from both composers."""
        self._clear_staged_snapshot()
        self.staged_snapshot_changed.emit(None)

    def refresh_notes(self):
        is_timeline = (getattr(self, 'active_tab_idx', 0) == 1)

        if is_timeline:
            if not self.current_playlist_id and self.current_video_id:
                v = database.get_video_by_id(self.current_video_id)
                if v:
                    self.current_playlist_id = v.get('playlist_id')
            if not self.current_playlist_id:
                win = self.window()
                if hasattr(win, 'course_combo') and win.course_combo.currentData():
                    self.current_playlist_id = win.course_combo.currentData()
            notes = database.search_notes(playlist_id=self.current_playlist_id) if self.current_playlist_id else []
            self.notes_label.setText(tr("📚 Course Timeline ({count})").format(count=len(notes)))
            show_title = True
            complete = True
        else:
            if self.current_video_id:
                # The note written last comes first, right under the composer
                notes = sorted(database.search_notes(video_id=self.current_video_id),
                               key=lambda n: (n.get('created_at') or '', n['id']), reverse=True)
                self.notes_label.setText(
                    (tr("📌 Saved Bookmarks ({count}) · newest first") if len(notes) > 1
                     else tr("📌 Saved Bookmarks ({count})")).format(count=len(notes)))
            else:
                notes = []
                self.notes_label.setText(tr("📌 Saved Bookmarks (0)"))
            show_title = False
            complete = False
        self.card_list.show_notes(notes, show_title, self.current_playlist_id, complete)

        # Scroll to the top: the newest bookmark (lesson tab) / the first lesson (timeline). The
        # timer belongs to this widget, so it cannot fire after the drawer is gone.
        if notes:
            self._scroll_top_timer.start()

    def _make_card(self, note: dict, show_title: bool):
        # Built without a parent: its slides and buttons are then added to a widget that is not
        # on screen yet. Under a visible parent, Qt queued a separate "show" for every slide
        # tile and each re-ran the layout of the whole list (52 slides: ~0.9 s).
        card = NoteCardWidget(note, show_video_title=show_title)
        card.seek_requested.connect(self.seek_requested.emit)
        card.play_video_requested.connect(self.play_video_requested.emit)
        card.delete_requested.connect(self._on_delete_note)
        card.note_updated.connect(self._on_card_changed)
        card.copy_to_notebook_requested.connect(lambda _: self._reload_course_note())
        card.add_snapshot_requested.connect(self.add_snapshot_for_note_requested.emit)
        return card

    def _show_empty_state(self):
        self.card_list.show_notes([], False, self.current_playlist_id, False)

    def _open_lightbox(self, path: str):
        dlg = ImageViewerDialog(path, self)
        dlg.exec()
        self.refresh_notes()

    def _on_card_changed(self, *_):
        self.refresh_notes()
        self.notes_changed.emit()

    def _open_staged_editor(self):
        if not self.staged_snapshot_path or not os.path.exists(self.staged_snapshot_path):
            return
        dlg = SnapshotEditorDialog(self.staged_snapshot_path, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            from PyQt6.QtGui import QPixmapCache
            QPixmapCache.clear()
            pix = QPixmap(self.staged_snapshot_path)
            self.snap_img.setPixmap(pix.scaled(85, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.staged_snapshot_changed.emit(self.staged_snapshot_path)     # its thumbnail there too

    def _open_item_editor(self, path: str):
        if not path or not os.path.exists(path):
            return
        dlg = SnapshotEditorDialog(path, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            from PyQt6.QtGui import QPixmapCache
            QPixmapCache.clear()
            self.refresh_notes()

    def _append_tag(self, tag_str: str):
        cur = self.tag_edit.text().strip()
        if cur:
            if tag_str not in cur:
                self.tag_edit.setText(f"{cur}, {tag_str}")
        else:
            self.tag_edit.setText(tag_str)

    def _on_save_note(self):
        text = self.note_edit.toPlainText().strip()
        if not text and not self.staged_snapshot_path:
            return                     # a slide alone is a note; an empty form is not
        tags = self.tag_edit.text().strip()
        video_id, time_ms = self.moment.video_and_time()
        if not save_note_or_explain(self, video_id, time_ms, text, self.staged_snapshot_path, tags):
            return                     # the text stays in the box
        self.note_edit.clear()
        self.tag_edit.clear()
        had_slide = self.staged_snapshot_path is not None
        self._clear_staged_snapshot()
        self.moment.unpin()
        self.refresh_notes()
        if had_slide:
            self.staged_snapshot_changed.emit(None)    # saved with this note: not waiting any more
        self.notes_changed.emit()

    def _on_delete_note(self, note_id: int):
        database.delete_note(note_id)
        self.card_list.discard(note_id)
        self.refresh_notes()
        self.notes_changed.emit()

    def _on_copy_notes(self):
        if not self.current_video_id:
            return
        text = database.get_clipboard_notes_text(self.current_video_id)
        if text:
            QApplication.clipboard().setText(text)
            DarkMessageBox.information(self, tr("Notes Copied"), tr("📋 Study notes copied to the clipboard.\n\nPress Ctrl+V in your note app to paste them."))

    def _on_export_wiki_markdown(self):
        if not self.current_video_id:
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Choose the Folder of Your Markdown Notes"), export_start_path())
        if folder:
            out_path = database.export_notes_to_wiki_markdown(self.current_video_id, folder)
            DarkMessageBox.information(self, tr("Export Complete"), tr("🔮 Notes exported to:\n{out_path}").format(
                                                                    out_path=out_path))

    def _on_export_flashcards(self):
        if not self.current_video_id:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Save Flashcards"), export_start_path("study_flashcards.tsv"), tr("TSV (*.tsv)"))
        if file_path:
            database.export_notes_to_flashcards_tsv(self.current_video_id, file_path)
            DarkMessageBox.information(self, tr("Export Complete"), tr("📇 Flashcards exported to:\n"
                                                                   "{file_path}\n\nA flashcard program "
                                                                   "can import this tab-separated "
                                                                   "file.").format(
                                                                    file_path=file_path))

    def _on_export_markdown(self):
        if not self.current_video_id:
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Save Markdown"), export_start_path("study_notes.md"), tr("Markdown (*.md)"))
        if file_path:
            md = database.export_notes_to_markdown(self.current_video_id)
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(md)
            DarkMessageBox.information(self, tr("Export Complete"), tr("📄 Markdown saved to:\n{file_path}").format(
                                                                    file_path=file_path))

    def _on_export_course_document(self):
        if not self.current_playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course to export its notes."))
            return
        self.flush_pending_saves()
        export_course_document_with_dialog(self, self.current_playlist_id)

    def _on_export_course_guide_md(self):
        if not self.current_playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export the entire course study guide."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Study Guide (Markdown)"), export_start_path("course_study_guide.md"), tr("Markdown (*.md)"))
        if file_path:
            out_path = database.export_course_study_guide_markdown(self.current_playlist_id, file_path)
            DarkMessageBox.information(self, tr("Export Complete"), tr("📚 Course Study Guide exported "
                                                                   "to:\n{out_path}").format(
                                                                    out_path=out_path))

    def _on_export_course_guide_html(self):
        if not self.current_playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export the entire course study guide."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Study Guide (HTML)"), export_start_path("course_study_guide.html"), tr("HTML (*.html)"))
        if file_path:
            out_path = database.export_course_study_guide_html(self.current_playlist_id, file_path)
            DarkMessageBox.information(self, tr("Export Complete"), tr("📑 Course Study Guide exported "
                                                                   "to:\n{out_path}").format(
                                                                    out_path=out_path))

    def _on_export_course_json(self):
        if not self.current_playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export as JSON."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Notes (JSON)"), export_start_path("course_notes_export.json"), tr("JSON (*.json)"))
        if file_path:
            out_path = database.export_course_to_json(self.current_playlist_id, file_path)
            DarkMessageBox.information(self, tr("Export Complete"), tr("📦 Full Course JSON exported to:\n"
                                                                   "{out_path}\n\nYou can directly "
                                                                   "import this file into any custom "
                                                                   "note app.").format(
                                                                    out_path=out_path))

