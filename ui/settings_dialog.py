from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QSpinBox, QComboBox, QPushButton,
    QGroupBox, QFrame, QWidget, QFileDialog, QScrollArea
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
import os
from datetime import datetime
from pathlib import Path
import database
from ui.custom_dialogs import DarkMessageBox, apply_dark_title_bar, app_icon, export_start_path, take_safety_backup
import config
from platform_utils import open_folder
from i18n import tr, tr_later, format_date
import i18n

class SettingsDialog(QDialog):
    """
    Modern dark-themed Settings & Preferences dialog.
    Allows configuring strict progress tracking mode, auto-complete threshold,
    playback behavior, and shortcut references.
    """
    settings_saved = pyqtSignal()
    restore_starting = pyqtSignal()     # the window saves what is open and stops the lesson

    def __init__(self, parent=None, backup_scheduler=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Settings & Study Preferences"))
        # The main window's scheduler, so a copy started here continues after the dialog closes
        from ui.offsite_backup import OffsiteBackupScheduler
        self._own_scheduler = backup_scheduler is None
        self._scheduler = backup_scheduler or OffsiteBackupScheduler(self)
        self._offsite_detached = False
        self._refit_timer = QTimer(self)          # owned by the dialog: never fires after it is gone
        self._refit_timer.setSingleShot(True)
        self._refit_timer.setInterval(0)
        self._refit_timer.timeout.connect(lambda: self._fit_to_screen(grow_only=True))
        self._scheduler.copy_started.connect(self._refresh_offsite_ui)
        self._scheduler.copy_finished.connect(self._on_offsite_copy_finished)
        # Sized from the content: font metrics differ between Windows (Segoe UI) and Linux
        self.setMinimumWidth(680)
        self.setWindowIcon(app_icon())
        apply_dark_title_bar(self)
        self.setStyleSheet("""
            QDialog {
                background-color: #181818;
                color: #FFFFFF;
            }
            QGroupBox {
                font-size: 14px;
                font-weight: 600;
                color: #FFFFFF;
                border: 1px solid #333333;
                border-radius: 8px;
                margin-top: 16px;
                padding: 18px 14px 14px 14px;
                background-color: #202020;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 10px;
                left: 14px;
                color: #E50914;
            }
            QLabel {
                color: #CCCCCC;
                font-size: 12px;
            }
            QLabel:disabled {
                color: #5A5A5A;
            }
            QLabel#descLabel {
                color: #999999;
                font-size: 11px;
                line-height: 1.4;
                padding-left: 26px;
            }
            QCheckBox {
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 500;
                spacing: 10px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #666666;
                background-color: #2A2A2A;
            }
            QCheckBox::indicator:checked {
                background-color: #E50914;
                border: 1px solid #E50914;
            }
            QSpinBox, QComboBox {
                background-color: #2A2A2A;
                color: #FFFFFF;
                border: 1px solid #444444;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 12px;
                min-height: 24px;
            }
            QSpinBox:disabled, QComboBox:disabled {
                background-color: #1E1E1E;
                color: #5A5A5A;
                border-color: #2E2E2E;
            }
            QPushButton#primaryButton {
                background-color: #E50914;
                color: white;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-size: 13px;
            }
            QPushButton#primaryButton:hover {
                background-color: #F40612;
            }
            QPushButton#secondaryButton {
                background-color: #2E2E2E;
                color: #CCCCCC;
                border: 1px solid #444444;
                border-radius: 6px;
                padding: 8px 16px;
                font-size: 13px;
            }
            QPushButton#secondaryButton:hover {
                background-color: #3E3E3E;
            }
            QPushButton#secondaryButton:disabled {
                color: #666666;
                border: 1px solid #333333;
            }
        """)

        self._init_ui()
        self._load_current_settings()
        self._fit_to_screen()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 18, 20, 18)
        main_layout.setSpacing(14)

        # Header Title
        title_label = QLabel(tr("⚙️ Settings & Study Preferences"))
        title_font = QFont()
        title_font.setPointSize(15)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_label.setStyleSheet("color: #FFFFFF; margin-bottom: 2px;")
        main_layout.addWidget(title_label)

        # The groups scroll when the screen is too short (laptops at 125-150 % scale): squeezed
        # into less height, word-wrapped labels would lose their last lines.
        self._content = QWidget()
        self._content.setObjectName("settingsContent")
        content_layout = QVBoxLayout(self._content)
        content_layout.setContentsMargins(0, 0, 6, 0)   # room for the scroll bar
        content_layout.setSpacing(14)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea, QWidget#settingsContent { background: transparent; }")
        self._scroll.setWidget(self._content)
        main_layout.addWidget(self._scroll, 1)

        # 0. Language of the player's own texts (i18n.py); applies at the next start
        language_group = QGroupBox(tr("🌐 Language"))
        language_layout = QVBoxLayout(language_group)
        language_row = QHBoxLayout()
        language_row.addWidget(QLabel(tr("Language of the player:")))
        self.language_combo = QComboBox()
        computer = dict(i18n.LANGUAGES)[i18n.system_language()]
        for code, name in i18n.LANGUAGES:
            # each language is named in itself, so it is found whatever is shown now
            self.language_combo.addItem(tr("Automatic ({language})").format(language=computer) if not code
                                        else name, code)
        language_row.addWidget(self.language_combo)
        language_row.addStretch()
        language_layout.addLayout(language_row)
        language_desc = QLabel(tr("Automatic follows the language of this computer. A change applies "
                                  "when the player starts again."))
        language_desc.setObjectName("descLabel")
        language_desc.setWordWrap(True)
        language_layout.addWidget(language_desc)
        content_layout.addWidget(language_group)

        # 1. Progress & Watched Tracking Section
        progress_group = QGroupBox(tr("Progress && Completion Tracking"))
        progress_layout = QVBoxLayout(progress_group)
        progress_layout.setContentsMargins(14, 14, 14, 14)
        progress_layout.setSpacing(8)

        # Strict Progress Mode Checkbox (Requested Feature)
        self.strict_progress_cb = QCheckBox(tr("Track exact position where left off (Strict Progress Mode)"))
        progress_layout.addWidget(self.strict_progress_cb)

        desc_label = QLabel(
            tr("• ON: Progress matches the exact percentage where you leave the video (e.g. leaving at 59% shows 59%).\n"
               "• OFF (Default): The player preserves your highest watched progress and completed status.")
        )
        desc_label.setObjectName("descLabel")
        desc_label.setWordWrap(True)
        progress_layout.addWidget(desc_label)

        # Auto-complete Threshold
        threshold_layout = QHBoxLayout()
        threshold_layout.addWidget(QLabel(tr("Auto-complete lecture when watched reaches:")))
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(50, 100)
        self.threshold_spin.setSuffix(" %")
        self.threshold_spin.setValue(90)
        self.threshold_spin.setFixedWidth(80)
        threshold_layout.addWidget(self.threshold_spin)
        threshold_layout.addStretch()
        progress_layout.addLayout(threshold_layout)

        content_layout.addWidget(progress_group)

        # 2. Playback Behavior Section
        playback_group = QGroupBox(tr("Playback && Navigation"))
        playback_layout = QVBoxLayout(playback_group)
        playback_layout.setContentsMargins(14, 14, 14, 14)
        playback_layout.setSpacing(8)

        # What the player shows when it starts
        startup_layout = QHBoxLayout()
        startup_layout.addWidget(QLabel(tr("When the player starts:")))
        self.startup_combo = QComboBox()
        for label, value in ((tr(text), v) for text, v in self.STARTUP_CHOICES):
            self.startup_combo.addItem(label, value)
        startup_layout.addWidget(self.startup_combo)
        startup_layout.addStretch()
        playback_layout.addLayout(startup_layout)

        # Auto-Resume Checkbox
        self.auto_resume_cb = QCheckBox(tr("Auto-resume playback from last position when opening a video"))
        self.auto_resume_cb.setChecked(True)
        playback_layout.addWidget(self.auto_resume_cb)

        # Autoplay Next Checkbox
        self.autoplay_cb = QCheckBox(tr("Autoplay next lecture automatically when video finishes"))
        self.autoplay_cb.setChecked(True)
        playback_layout.addWidget(self.autoplay_cb)
        
        # Auto-hide Fullscreen Controls Checkbox
        self.autohide_fullscreen_cb = QCheckBox(tr("Auto-hide playback controls in Fullscreen (shows on mouse hover)"))
        self.autohide_fullscreen_cb.setChecked(True)
        playback_layout.addWidget(self.autohide_fullscreen_cb)

        # LibVLC's own picture and file name over the video after Alt+S (vlc_player)
        self.capture_overlay_cb = QCheckBox(tr("Show the captured picture and its file name after Alt+S"))
        self.capture_overlay_cb.setChecked(True)
        playback_layout.addWidget(self.capture_overlay_cb)
        overlay_desc = QLabel(tr("VLC shows them over the video for a few seconds; the slide goes into "
                                 "your notes either way. A change applies the next time the player starts."))
        overlay_desc.setObjectName("descLabel")
        overlay_desc.setWordWrap(True)
        playback_layout.addWidget(overlay_desc)

        # Skip Step
        skip_layout = QHBoxLayout()
        skip_layout.addWidget(QLabel(tr("Skip / Rewind step size (J / L and ⟲ / ⟳ buttons):")))
        self.skip_combo = QComboBox()
        for seconds in (5, 10, 15, 30, 60):        # the number is the item's data, not its text
            self.skip_combo.addItem(tr("{seconds} seconds").format(seconds=seconds), seconds)
        self.skip_combo.setCurrentIndex(self.skip_combo.findData(10))
        self.skip_combo.setFixedWidth(120)
        skip_layout.addWidget(self.skip_combo)
        skip_layout.addStretch()
        playback_layout.addLayout(skip_layout)

        content_layout.addWidget(playback_group)

        # 3. Where the library is kept (library_location.py, ui/library_setup.py)
        library_group = QGroupBox(tr("Library Folder"))
        library_layout = QVBoxLayout(library_group)
        library_layout.setContentsMargins(14, 14, 14, 14)
        library_layout.setSpacing(8)
        library_intro = QLabel(
            tr("Your courses, progress, notes, slide images and backups are kept in this folder. Your "
               "video files are not in it: they stay where they are."))
        library_intro.setWordWrap(True)
        library_layout.addWidget(library_intro)
        self.library_path_lbl = QLabel(str(config.LIBRARY_ROOT))
        self.library_path_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.library_path_lbl.setWordWrap(True)
        self.library_path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.library_path_lbl.setStyleSheet(
            "color: #FFFFFF; background-color: #2A2A2A; border: 1px solid #3A3A3A; border-radius: 4px; "
            "padding: 5px 8px; font-size: 12px;")
        library_layout.addWidget(self.library_path_lbl)
        from ui.library_setup import library_folder_description
        self.library_kind_lbl = QLabel(library_folder_description())
        self.library_kind_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.library_kind_lbl.setWordWrap(True)
        self.library_kind_lbl.setStyleSheet("color: #999999; font-size: 11px;")
        library_layout.addWidget(self.library_kind_lbl)
        library_btn_row = QHBoxLayout()
        self.btn_open_library = QPushButton(tr("📂 Open Folder"))
        self.btn_open_library.setObjectName("secondaryButton")
        self.btn_open_library.clicked.connect(lambda: open_folder(str(config.LIBRARY_ROOT)))
        library_btn_row.addWidget(self.btn_open_library)
        self.btn_change_library = QPushButton(tr("🔀 Change Folder..."))
        self.btn_change_library.setObjectName("secondaryButton")
        self.btn_change_library.setToolTip(tr("Move the library to another folder, or open a library "
                                              "that is somewhere else"))
        self.btn_change_library.clicked.connect(self._change_library_folder)
        if config.LOCATION.state == "override":
            self.btn_change_library.setEnabled(False)
        library_btn_row.addWidget(self.btn_change_library)
        library_btn_row.addStretch()
        library_layout.addLayout(library_btn_row)
        content_layout.addWidget(library_group)

        # Windows: Start menu / desktop shortcuts and "Open with" (windows_integration.py)
        self._integration_state = None
        import windows_integration
        if windows_integration.ENABLED:
            content_layout.addWidget(self._build_windows_group())
        # macOS: the app in the Applications folder (macos_integration.py)
        self._mac_state = None
        import macos_integration
        if macos_integration.ENABLED:
            content_layout.addWidget(self._build_macos_group())

        # 4. Data Safety & Automatic Backups Section
        backup_group = QGroupBox(tr("Data Safety && Automatic Backups"))
        backup_layout = QVBoxLayout(backup_group)
        backup_layout.setContentsMargins(14, 14, 14, 14)
        backup_layout.setSpacing(8)

        # What is really in the folder: a launch backup that keeps failing (a full disk, a
        # folder without write permission) used to leave "on" in green here
        self.backup_status_lbl = QLabel()
        self.backup_status_lbl.setWordWrap(True)
        backup_layout.addWidget(self.backup_status_lbl)
        self._refresh_backup_status()

        backup_desc = QLabel(
            tr("Old backups are removed by themselves: of the backups made at every start, the "
               "newest 30 are kept, plus one per week for 8 weeks and one "
               "per month for a year. Safety backups taken before an import, restore, reset or "
               "deletion are kept for at least six months (the 10 newest always); those made with "
               "Backup Now until you delete them. A backup holds the database (notes, progress, "
               "settings); slide pictures stay in the library folder, and Export (.zip) and the "
               "second copy include them. Folder:\n{BACKUP_DIR}").format(
                   BACKUP_DIR=database.BACKUP_DIR)
        )
        backup_desc.setObjectName("descLabel")
        backup_desc.setTextFormat(Qt.TextFormat.PlainText)   # ends with a folder name
        backup_desc.setWordWrap(True)
        backup_layout.addWidget(backup_desc)

        backup_btn_row = QHBoxLayout()
        
        self.btn_create_backup = QPushButton(tr("📦 Backup Now"))
        self.btn_create_backup.setObjectName("secondaryButton")
        self.btn_create_backup.clicked.connect(self._create_instant_backup)
        backup_btn_row.addWidget(self.btn_create_backup)

        self.btn_export_backup = QPushButton(tr("📤 Export (.zip)"))
        self.btn_export_backup.setObjectName("secondaryButton")
        self.btn_export_backup.clicked.connect(self._export_backup_zip)
        backup_btn_row.addWidget(self.btn_export_backup)

        self.btn_restore_backup = QPushButton(tr("📥 Restore Backup..."))
        self.btn_restore_backup.setObjectName("secondaryButton")
        self.btn_restore_backup.clicked.connect(self._restore_backup_file)
        backup_btn_row.addWidget(self.btn_restore_backup)

        self.btn_open_folder = QPushButton(tr("📁 Open Folder"))
        self.btn_open_folder.setObjectName("secondaryButton")
        self.btn_open_folder.clicked.connect(self._open_backups_folder)
        backup_btn_row.addWidget(self.btn_open_folder)

        backup_layout.addLayout(backup_btn_row)

        # Second copy outside this disk (database.run_offsite_backup, ui/offsite_backup.py)
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setStyleSheet("color: #333333;")
        backup_layout.addWidget(separator)

        offsite_title = QLabel(tr("💾 Second copy on a USB stick or in a cloud-synced folder"))
        offsite_title.setStyleSheet("color: #FFFFFF; font-weight: 600; font-size: 13px;")
        backup_layout.addWidget(offsite_title)

        folder_row = QHBoxLayout()
        self.offsite_folder_lbl = QLabel()
        self.offsite_folder_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.offsite_folder_lbl.setWordWrap(True)
        self.offsite_folder_lbl.setStyleSheet("color: #FFFFFF; font-size: 12px;")
        folder_row.addWidget(self.offsite_folder_lbl, 1)
        self.btn_offsite_choose = QPushButton(tr("📂 Choose Folder..."))
        self.btn_offsite_choose.setObjectName("secondaryButton")
        self.btn_offsite_choose.clicked.connect(self._choose_offsite_folder)
        folder_row.addWidget(self.btn_offsite_choose)
        self.btn_offsite_off = QPushButton(tr("Turn Off"))
        self.btn_offsite_off.setObjectName("secondaryButton")
        self.btn_offsite_off.clicked.connect(self._turn_offsite_off)
        folder_row.addWidget(self.btn_offsite_off)
        backup_layout.addLayout(folder_row)

        when_row = QHBoxLayout()
        self.offsite_interval_lbl = QLabel(tr("How often:"))
        when_row.addWidget(self.offsite_interval_lbl)
        self.offsite_interval_combo = QComboBox()
        self.offsite_interval_combo.addItem(tr("Every day"), 1)
        self.offsite_interval_combo.addItem(tr("Every week"), 7)
        self.offsite_interval_combo.setFixedWidth(130)
        self.offsite_interval_combo.currentIndexChanged.connect(self._on_offsite_interval_changed)
        when_row.addWidget(self.offsite_interval_combo)
        when_row.addStretch()
        self.btn_offsite_now = QPushButton(tr("🔄 Copy Now"))
        self.btn_offsite_now.setObjectName("secondaryButton")
        self.btn_offsite_now.clicked.connect(self._run_offsite_now)
        when_row.addWidget(self.btn_offsite_now)
        backup_layout.addLayout(when_row)

        self.offsite_status_lbl = QLabel()
        self.offsite_status_lbl.setTextFormat(Qt.TextFormat.PlainText)   # paths and errors
        self.offsite_status_lbl.setWordWrap(True)
        backup_layout.addWidget(self.offsite_status_lbl)
        self.offsite_disk_lbl = QLabel(
            tr("This folder is on the same disk as the library: it guards against mistakes, but not "
               "against a broken disk unless the folder is synced to the cloud."))
        self.offsite_disk_lbl.setWordWrap(True)
        self.offsite_disk_lbl.setStyleSheet("color: #C9A227; font-size: 11px;")
        backup_layout.addWidget(self.offsite_disk_lbl)

        offsite_note = QLabel(
            tr("Copies the library and every new or changed slide image; none of the images are deleted "
               "there. To restore, use Restore Backup... and pick the newest .db file in the copy. "
               "The copy is not encrypted, so choose a place you trust.")
        )
        offsite_note.setWordWrap(True)
        offsite_note.setStyleSheet("color: #999999; font-size: 11px;")
        backup_layout.addWidget(offsite_note)
        content_layout.addWidget(backup_group)
        self._refresh_offsite_ui()

        # 5. Bottom Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setObjectName("secondaryButton")
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.cancel_btn)

        self.save_btn = QPushButton(tr("Save && Apply"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.clicked.connect(self._save_settings)
        btn_layout.addWidget(self.save_btn)

        main_layout.addLayout(btn_layout)

    def _fit_to_screen(self, grow_only: bool = False):
        """Natural height for the content at the dialog's width, capped to the screen."""
        width = self.width() if grow_only else max(self.minimumWidth(), 700)
        margins = self.layout().contentsMargins()
        inner = width - margins.left() - margins.right()
        content_h = self._content.heightForWidth(inner)
        if content_h < 0:
            content_h = self._content.sizeHint().height()
        chrome = self.layout().sizeHint().height() - self._scroll.sizeHint().height()
        screen = (self.parentWidget() or self).screen()
        # 85 %: on Wayland Qt's "available" height is the whole screen (it does not know about
        # the top bar), and the title bar comes on top: at 92 % the buttons at the bottom reached
        # the screen's edge on a 1920x1080 screen (2026-12-11, real GNOME session)
        limit = int(screen.availableGeometry().height() * 0.85) if screen else 900
        height = min(content_h + chrome + 2, limit)
        if not grow_only or height > self.height():
            self.resize(width, height)

    def _refresh_backup_status(self):
        info = database.backups_summary()
        newest = info["newest"]
        if database.launch_backup == "":
            text = tr("⚠ The backup at this start of the player could not be saved (is the disk full, "
                      "or the folder read-only?). Press Backup Now to try again.")
            color = "#FFA726"
        elif newest is None:
            text, color = tr("⚠ No backup has been saved yet. Press Backup Now."), "#FFA726"
        else:
            text = tr("🛡️ Automatic backups: on (one at every start). Newest: {newest} · {count} backups, "
                      "{size} MB").format(newest=format_date(newest, with_time=True), count=info['count'],
                                          size=f"{info['bytes'] / 1e6:.1f}")
            color = "#4CAF50"
        self.backup_status_lbl.setText(text)
        self.backup_status_lbl.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 12px;")

    def _create_instant_backup(self):
        res = database.create_automatic_backup(reason="manual")
        if res and database.launch_backup == "":
            database.launch_backup = res           # backups work again
        self._refresh_backup_status()
        if res:
            DarkMessageBox.information(
                self, tr("Backup Saved"),
                tr("Your library was saved and checked:\n\n{basename}\n\nIt is kept until you delete it "
                   "(Open Folder shows it). Slide pictures stay in the library; Export (.zip) puts "
                   "them into one file together with the library.").format(basename=os.path.basename(res)))
        else:
            DarkMessageBox.warning(self, tr("Backup Not Saved"),
                                   tr("The backup could not be saved (is the disk full?). Nothing was changed."))

    def _export_backup_zip(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Export Complete Study Backup"), export_start_path("study_player_backup.zip"), tr("ZIP Archive (*.zip)"))
        if path:
            ok = database.export_backup_zip(path)
            if ok:
                DarkMessageBox.information(self, tr("Export Succeeded"),
                                           tr("Your library and its slide pictures were saved and "
                                              "checked:\n\n{path}").format(path=path))
            else:
                DarkMessageBox.warning(self, tr("Export Not Saved"),
                                       tr("The export could not be written, or the written file did not pass "
                                          "its check (is the disk full, or was the USB stick removed?). "
                                          "Nothing was written to the file you chose. Your library is unchanged."))

    def _restore_backup_file(self):
        start = str(database.BACKUP_DIR) if database.BACKUP_DIR.is_dir() else ""
        path, _ = QFileDialog.getOpenFileName(self, tr("Select Backup to Restore"), start, tr("Backup Files (*.zip *.db)"))
        if path:
            try:
                dated = format_date(datetime.fromtimestamp(os.path.getmtime(path)), with_time=True)
            except (OSError, ValueError, OverflowError):
                dated = tr("unknown")
            text = tr("Replace your whole library with the backup “{name}” (file dated {dated})?\n\n"
                      "Courses, progress, notes and notebooks go back to how they were in that backup: "
                      "whatever you added or changed since then is no longer in the player. A safety "
                      "backup of the library as it is now is saved first, so Restore Backup… can bring "
                      "today's state back.\n\n"
                      "Only restore backups made by this player for you: a backup decides what the "
                      "player shows and exports.").format(name=os.path.basename(path), dated=dated)
            if DarkMessageBox.confirm_danger(self, tr("Restore Backup"), text, tr("Restore Backup")):
                # The window saves the lesson's position and the notebooks first (they go into
                # the safety backup) and stops the lesson, so nothing of the old library is
                # written into the restored one afterwards.
                self.restore_starting.emit()
                ok = database.restore_from_backup_file(path)
                if ok:
                    # Every view still shows the old library, and a notebook typed in now would
                    # overwrite the restored one: the player always starts again (it used to ask).
                    DarkMessageBox.information(
                        self, tr("Backup Restored"),
                        tr("The backup is restored. The player now starts again to show it."))
                    self.accept()
                    self._restart_application()
                else:
                    DarkMessageBox.warning(
                        self, tr("Restore Error"),
                        (database.last_restore_problem
                         or tr("The backup was rejected (not a valid, healthy Study Media Player database)."))
                        + " " + tr("Your current data was not changed.")
                    )

    def _build_windows_group(self) -> QGroupBox:
        import windows_integration
        group = QGroupBox(tr("Start Menu, Desktop && Open With"))
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        intro = QLabel(tr("Start the player like any other program, and open videos with it from File "
                          "Explorer. This changes only your own Windows account and needs no "
                          "administrator rights."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.start_menu_cb = QCheckBox(tr("Shortcut in the Start menu"))
        self.desktop_cb = QCheckBox(tr("Shortcut on the desktop"))
        self.open_with_cb = QCheckBox(tr('Offer the player in "Open with" for videos, audio and folders'))
        for cb in (self.start_menu_cb, self.desktop_cb, self.open_with_cb):
            layout.addWidget(cb)
        open_with_desc = QLabel(
            tr('Right-click a video, then "Open with". To use the player for every video: "Choose '
               'another app", Study Media Player, "Always" - or the button below. Folders get '
               '"Open in Study Media Player" (on Windows 11 under "Show more options").'))
        open_with_desc.setObjectName("descLabel")
        open_with_desc.setWordWrap(True)
        layout.addWidget(open_with_desc)
        self.other_copy_lbl = QLabel()
        self.other_copy_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.other_copy_lbl.setWordWrap(True)
        self.other_copy_lbl.setStyleSheet("color: #E5A50A; font-size: 11px;")
        self.other_copy_lbl.hide()
        layout.addWidget(self.other_copy_lbl)
        row = QHBoxLayout()
        self.btn_default_player = QPushButton(tr("Make It the Default Player..."))
        self.btn_default_player.setObjectName("secondaryButton")
        self.btn_default_player.setToolTip(tr("Opens Windows Settings > Default apps, where you choose "
                                              "which video and audio types the player opens"))
        self.btn_default_player.clicked.connect(self._choose_default_player)
        row.addWidget(self.btn_default_player)
        row.addStretch()
        layout.addLayout(row)
        self._refresh_windows_group()
        return group

    def _refresh_windows_group(self):
        import windows_integration
        state = windows_integration.status()
        self._integration_state = state
        self.start_menu_cb.setChecked(state["start_menu"])
        self.desktop_cb.setChecked(state["desktop"])
        self.open_with_cb.setChecked(state["open_with"])
        folder = state["folder"]
        other = folder is not None and folder != windows_integration.PROJECT_DIR
        if other:
            self.other_copy_lbl.setText(
                tr("These currently start the copy of the player in {folder}. Saving with any box "
                   "ticked makes them start this copy instead.").format(folder=folder))
        self.other_copy_lbl.setVisible(other)

    def _wanted_integration(self) -> dict:
        return {"start_menu": self.start_menu_cb.isChecked(), "desktop": self.desktop_cb.isChecked(),
                "open_with": self.open_with_cb.isChecked()}

    def _apply_windows_integration(self, force: bool = False) -> bool:
        """Applies the three boxes if they differ from what is set up (or point at another copy).
        Problems are shown; returns False when there were any."""
        if self._integration_state is None:
            return True
        import windows_integration
        wanted = self._wanted_integration()
        state = self._integration_state
        moved = state["folder"] is not None and state["folder"] != windows_integration.PROJECT_DIR
        if not force and all(wanted[p] == state[p] for p in wanted) and not (moved and any(wanted.values())):
            return True
        problems = windows_integration.apply(**wanted)
        self._refresh_windows_group()
        if problems:
            DarkMessageBox.warning(self, tr("Start Menu, Desktop and Open With"), "\n\n".join(problems))
            return False
        return True

    def _choose_default_player(self):
        """Windows decides the default player only with the user: the player must be in "Open with"
        first, then Settings > Default apps opens on its page."""
        import windows_integration
        self.open_with_cb.setChecked(True)
        if not self._apply_windows_integration():
            return
        if not windows_integration.open_default_apps():
            DarkMessageBox.information(
                self, tr("Default Player"),
                tr('Open Windows Settings > Apps > Default apps and choose "Study Media Player".'))

    def _build_macos_group(self) -> QGroupBox:
        group = QGroupBox(tr("Applications Folder, Dock && Open With"))
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        intro = QLabel(tr("Start the player like any other Mac app, and open videos with it from "
                          "Finder. The app goes into the Applications folder of your home folder; "
                          "nothing else on the Mac is changed."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.mac_app_cb = QCheckBox(tr("Study Media Player in my Applications folder"))
        layout.addWidget(self.mac_app_cb)
        mac_desc = QLabel(
            tr('It is then in Launchpad and Spotlight; drag it to the Dock to keep it there. Open a '
               'video with it: right-click the video in Finder, "Open With", Study Media Player. A '
               "course folder: drop it on the app's icon."))
        mac_desc.setObjectName("descLabel")
        mac_desc.setWordWrap(True)
        layout.addWidget(mac_desc)
        self.mac_other_copy_lbl = QLabel()
        self.mac_other_copy_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.mac_other_copy_lbl.setWordWrap(True)
        self.mac_other_copy_lbl.setStyleSheet("color: #E5A50A; font-size: 11px;")
        self.mac_other_copy_lbl.hide()
        layout.addWidget(self.mac_other_copy_lbl)
        row = QHBoxLayout()
        self.btn_show_mac_app = QPushButton(tr("Show in Finder"))
        self.btn_show_mac_app.setObjectName("secondaryButton")
        self.btn_show_mac_app.setToolTip(tr("Shows the app in the Applications folder, to drag it to the Dock"))
        self.btn_show_mac_app.clicked.connect(self._show_mac_app)
        row.addWidget(self.btn_show_mac_app)
        row.addStretch()
        layout.addLayout(row)
        self._refresh_macos_group()
        return group

    def _refresh_macos_group(self):
        import macos_integration
        state = macos_integration.status()
        self._mac_state = state
        self.mac_app_cb.setChecked(state["app"])
        self.btn_show_mac_app.setEnabled(state["app"])
        folder = state["folder"]
        other = folder is not None and folder != macos_integration.PROJECT_DIR
        if other:
            self.mac_other_copy_lbl.setText(
                tr("The app currently starts the copy of the player in {folder}. Saving with the box "
                   "ticked makes it start this copy instead.").format(folder=folder))
        self.mac_other_copy_lbl.setVisible(other)

    def _apply_macos_integration(self) -> bool:
        """Makes or removes the app when the box differs from what is there (or the app starts
        another copy). Problems are shown; returns False when there were any."""
        if self._mac_state is None:
            return True
        import macos_integration
        wanted = self.mac_app_cb.isChecked()
        state = self._mac_state
        moved = state["folder"] is not None and state["folder"] != macos_integration.PROJECT_DIR
        if wanted == state["app"] and not (moved and wanted):
            return True
        problems = macos_integration.apply(wanted)
        self._refresh_macos_group()
        if problems:
            DarkMessageBox.warning(self, tr("Applications Folder, Dock and Open With"), "\n\n".join(problems))
            return False
        return True

    def _show_mac_app(self):
        import macos_integration
        macos_integration.reveal_app()

    def _restart_application(self):
        from ui.library_setup import restart_application
        restart_application()

    def _change_library_folder(self):
        """Move the library, switch to another one, or start a new one (after a restart)."""
        from ui.library_setup import LibraryFolderDialog, apply_choice, restart_application
        dlg = LibraryFolderDialog("change", current=config.LIBRARY_ROOT, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.action:
            return
        # The other settings changed in this dialog are saved with it. New progress rules are
        # confirmed first: Cancel there used to cancel only them - the move was already recorded
        # and the player restarted into it, without the rest of the settings.
        new_rules = self._changed_progress_rules()
        if new_rules is not None and not self._confirm_progress_rules(new_rules):
            return                     # nothing changed; the dialog stays open
        try:
            apply_choice(dlg.action, dlg.target, current=config.LIBRARY_ROOT)
        except OSError as e:
            DarkMessageBox.warning(self, tr("Library Folder"), tr("The change could not be saved:\n{e}").format(
                                                               e=e))
            return
        # (a changed language needs no question either: the player starts again right away, once -
        # it used to ask, start itself again, and then start a second time here)
        self._save_settings(rules_confirmed=True, offer_restart=False)
        restart_application()

    def _open_backups_folder(self):
        open_folder(str(database.BACKUP_DIR))

    # --- second copy -------------------------------------------------------------------------

    def _refresh_offsite_ui(self):
        status = database.get_offsite_backup_status()
        folder = status["folder"]
        self.offsite_folder_lbl.setText(folder or tr("Not set up"))
        self.btn_offsite_off.setEnabled(bool(folder))
        self.btn_offsite_now.setEnabled(bool(folder) and not self._scheduler.running)
        # "How often" means nothing while there is no folder (it could be changed and seemed to
        # do something); it is kept and applies again once a folder is chosen
        self.offsite_interval_combo.setEnabled(bool(folder))
        self.offsite_interval_lbl.setEnabled(bool(folder))
        self.offsite_interval_combo.blockSignals(True)
        idx = self.offsite_interval_combo.findData(status["interval_days"])
        self.offsite_interval_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.offsite_interval_combo.blockSignals(False)
        text, color = self._offsite_status_text(status)
        self.offsite_status_lbl.setText(text)
        self.offsite_disk_lbl.setVisible(bool(folder) and database.offsite_folder_on_same_disk(folder))
        self.offsite_status_lbl.setStyleSheet(f"color: {color}; font-size: 12px;")
        if self.isVisible():   # a longer status (error, same-disk hint) may need more room,
            self._refit_timer.start()                                        # after re-layout

    def _offsite_status_text(self, status: dict) -> tuple:
        if not status["folder"]:
            return (tr("Off. A copy outside this disk keeps your notes, progress and slide images safe "
                       "if the disk fails or you move to another computer."), "#999999")
        if self._scheduler.running:
            return tr("Copying..."), "#CCCCCC"
        lines, color = [], "#4CAF50"
        if status["last_error"]:
            lines.append(tr("⚠ The last attempt failed: {error}").format(error=status['last_error']))
            color = "#FFA726"
        if status["last_ok"]:
            lines.append(tr("✓ Last copy: {when} ({images} slide images)").format(
                when=format_date(status['last_ok'], with_time=True), images=status['images']))
        elif not status["last_error"]:
            lines.append(tr("No copy yet."))
        return "\n".join(lines), color

    def _choose_offsite_folder(self):
        start = database.get_offsite_backup_status()["folder"] or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, tr("Choose a Folder for the Second Copy"), start)
        if not folder:
            return
        problem = database.offsite_folder_problem(folder)
        if problem:
            DarkMessageBox.warning(self, tr("Folder Not Usable"), problem)
            return
        database.set_offsite_backup_folder(folder)
        self._scheduler.run_now()   # the first copy starts at once (or after a running one)
        self._refresh_offsite_ui()

    def _turn_offsite_off(self):
        database.set_offsite_backup_folder("")
        self._refresh_offsite_ui()

    def _on_offsite_interval_changed(self, _index: int):
        days = self.offsite_interval_combo.currentData()
        if days:
            database.set_setting("offsite_backup_interval_days", str(days))

    def _run_offsite_now(self):
        self._scheduler.run_now()
        self._refresh_offsite_ui()

    def _on_offsite_copy_finished(self, _result: dict):
        self._refresh_offsite_ui()

    def done(self, result: int):
        if not self._offsite_detached:   # done() can run twice (accept, then close)
            self._offsite_detached = True
            self._scheduler.copy_started.disconnect(self._refresh_offsite_ui)
            self._scheduler.copy_finished.disconnect(self._on_offsite_copy_finished)
            if self._own_scheduler:
                self._scheduler.shutdown()
        super().done(result)

    STARTUP_CHOICES = [(tr_later("Show the last lesson, ready to continue"), "ready"),
                       (tr_later("Continue playing the last lesson"), "play"),
                       (tr_later("Start with no lesson open"), "off")]

    def _load_current_settings(self):
        """Loads settings from SQLite database safely."""
        idx = self.language_combo.findData(database.get_setting(i18n.SETTING, ""))
        self.language_combo.setCurrentIndex(max(0, idx))
        idx = self.startup_combo.findData(database.get_setting("startup_lesson", "ready"))
        self.startup_combo.setCurrentIndex(max(0, idx))
        strict_mode = database.get_setting("strict_progress_mode", "false").lower() == "true"
        self.strict_progress_cb.setChecked(strict_mode)

        self.threshold_spin.setValue(database.get_int_setting("auto_complete_threshold", 90))

        auto_resume = database.get_setting("auto_resume", "true").lower() == "true"
        self.auto_resume_cb.setChecked(auto_resume)

        autoplay = database.get_setting("autoplay_next", "true").lower() == "true"
        self.autoplay_cb.setChecked(autoplay)

        autohide = database.get_setting("fullscreen_autohide_controls", "true").lower() == "true"
        self.autohide_fullscreen_cb.setChecked(autohide)
        self.capture_overlay_cb.setChecked(database.get_bool_setting(config.CAPTURE_OVERLAY_SETTING, True))

        skip_sec = database.get_int_setting("skip_seconds", 10)
        idx = self.skip_combo.findData(skip_sec)
        if idx >= 0:
            self.skip_combo.setCurrentIndex(idx)

    def _changed_progress_rules(self):
        """The progress rules chosen in the dialog, or None when they are the stored ones."""
        chosen = (self.strict_progress_cb.isChecked(), float(self.threshold_spin.value()))
        return None if chosen == database.progress_rules() else chosen

    def _confirm_progress_rules(self, rules) -> bool:
        """New progress rules rewrite every lesson's progress. When that would lower progress or
        clear completed marks (Strict Progress Mode, a higher limit), it is said in red, with the
        numbers, and a safety backup is saved first. False: nothing is saved, the dialog stays."""
        change = database.preview_progress_recalculation(*rules)
        if not (change["progress_lower"] or change["completion_lost"]):
            return True
        lines = [tr("• {count} lesson(s) would show less progress than now").format(count=change['progress_lower']),
                 tr("• {count} lesson(s) would lose their completed mark").format(count=change['completion_lost'])]
        if change["completion_added"]:
            lines.append(tr("• {count} lesson(s) would become completed").format(count=change['completion_added']))
        text = (tr("The new progress rules recalculate every lesson:") + "\n" + "\n".join(lines) + "\n\n" +
                tr("Strict Progress Mode counts only the place where you left each lesson; a higher "
                   "auto-complete limit clears the completed marks below it.") + "\n\n" +
                tr("A safety backup is saved first (Restore Backup… brings today's progress back)."))
        if not DarkMessageBox.confirm_danger(self, tr("Change Progress Rules"), text, tr("Save and Recalculate")):
            return False
        return take_safety_backup(self, "pre_progress_rules", tr("Change Progress Rules"))

    def _save_settings(self, rules_confirmed: bool = False, offer_restart: bool = True) -> bool:
        """Persists settings to SQLite and emits settings_saved signal. Lesson progress is
        recalculated only when the progress rules changed (it used to happen on every save, so
        with Strict Progress Mode on any save could lower progress). False: nothing was saved."""
        new_rules = self._changed_progress_rules()
        if new_rules is not None and not rules_confirmed and not self._confirm_progress_rules(new_rules):
            return False
        database.set_setting("strict_progress_mode", "true" if self.strict_progress_cb.isChecked() else "false")
        database.set_setting("auto_complete_threshold", str(self.threshold_spin.value()))
        if new_rules is not None:
            database.recalculate_all_progress(*new_rules)
        database.set_setting("auto_resume", "true" if self.auto_resume_cb.isChecked() else "false")
        database.set_setting("startup_lesson", self.startup_combo.currentData() or "ready")
        database.set_setting("autoplay_next", "true" if self.autoplay_cb.isChecked() else "false")
        database.set_setting("fullscreen_autohide_controls", "true" if self.autohide_fullscreen_cb.isChecked() else "false")
        database.set_setting(config.CAPTURE_OVERLAY_SETTING, "true" if self.capture_overlay_cb.isChecked() else "false")
        
        database.set_setting("skip_seconds", str(self.skip_combo.currentData() or 10))
        language = self.language_combo.currentData() or ""
        language_changed = language != database.get_setting(i18n.SETTING, "")
        database.set_setting(i18n.SETTING, language)
        self._apply_windows_integration()      # Windows only; problems are shown, the rest is saved
        self._apply_macos_integration()        # macOS only; the same

        self.settings_saved.emit()
        self.accept()
        if offer_restart and language_changed and i18n.resolve(language) != i18n.language():
            # Windows are built in one language; the new one shows from the next start
            if DarkMessageBox.question(
                    self.parentWidget(), tr("Language"),
                    tr("The player shows the new language when it starts again. Start it again now?")
                    ) == DarkMessageBox.StandardButton.Yes:
                self._restart_application()
        return True
