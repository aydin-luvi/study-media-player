import os
import sys
from pathlib import Path
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QFileDialog, QLabel,
    QComboBox, QPushButton, QSplitter, QButtonGroup, QApplication, QSizePolicy, QStyle,
    QStyleOptionComboBox, QStylePainter, QMenu, QAbstractItemView, QAbstractSlider, QAbstractButton
)
from PyQt6.QtCore import Qt, QTimer, QEvent, QPoint, QRect, QAbstractNativeEventFilter, QSize
from PyQt6.QtGui import QAction, QKeySequence, QKeyEvent, QCursor, QShortcut

import config
from config import format_time
import database
from vlc_player import VLCPlayer
from thumbnail_generator import ThumbnailWorker

from ui.video_widget import VideoWidget
from ui.controls_widget import ControlsWidget
from ui.playlist_widget import PlaylistWidget
from ui.notes_widget import NotesWidget
from ui.smart_notes_workspace import SmartNotesWorkspace
from ui.course_overview import CourseOverviewWidget
from ui.custom_dialogs import DarkMessageBox, ask_course_name, apply_dark_title_bar, plain_tooltip
from ui.settings_dialog import SettingsDialog
from ui.course_manager_dialog import CourseManagerDialog
from ui.styles import DARK_THEME
from i18n import tr, format_date



class WindowsMediaKeyEventFilter(QAbstractNativeEventFilter):
    """
    Win32 native event filter to capture multimedia & Bluetooth headphone keys
    (WM_HOTKEY, WM_APPCOMMAND, and WM_KEYDOWN: Play/Pause, Next, Prev, Stop) with absolute
    application priority, preventing a browser or other apps in the background
    from hijacking headphone controls.
    """
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window

    def nativeEventFilter(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                if not message:
                    return False, 0
                addr = int(message)
                if addr == 0:
                    return False, 0
                import ctypes
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(addr)

                WM_HOTKEY = 0x0312
                WM_APPCOMMAND = 0x0319
                WM_KEYDOWN = 0x0100
                WM_SYSKEYDOWN = 0x0104

                # 1. Global Win32 Registered Hotkeys (Priority over background browser)
                if msg.message == WM_HOTKEY:
                    hk_id = msg.wParam
                    if hk_id in (7001, 7004, 7005):  # Play/Pause, Stop (headset toggle), Play
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.toggle_play_pause()
                        return True, 1
                    elif hk_id == 7002:  # Next Track
                        if hasattr(self.main_window, '_play_next_video'):
                            self.main_window._play_next_video()
                        return True, 1
                    elif hk_id == 7003:  # Prev Track
                        if hasattr(self.main_window, '_play_prev_video'):
                            self.main_window._play_prev_video()
                        return True, 1

                # 2. Window-level APPCOMMAND messages
                elif msg.message == WM_APPCOMMAND:
                    cmd = (msg.lParam >> 16) & 0x0FFF
                    # 14 = APPCOMMAND_MEDIA_PLAY_PAUSE, 46 = APPCOMMAND_MEDIA_PLAY, 47 = APPCOMMAND_MEDIA_PAUSE, 13 = APPCOMMAND_MEDIA_STOP
                    if cmd in (13, 14):
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.toggle_play_pause()
                        return True, 1
                    elif cmd == 46:  # APPCOMMAND_MEDIA_PLAY
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.play()
                        return True, 1
                    elif cmd == 47:  # APPCOMMAND_MEDIA_PAUSE
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.pause()
                        return True, 1
                    elif cmd == 11:  # APPCOMMAND_MEDIA_NEXTTRACK
                        if hasattr(self.main_window, '_play_next_video'):
                            self.main_window._play_next_video()
                        return True, 1
                    elif cmd == 12:  # APPCOMMAND_MEDIA_PREVIOUSTRACK
                        if hasattr(self.main_window, '_play_prev_video'):
                            self.main_window._play_prev_video()
                        return True, 1

                # 3. Direct Win32 Keydown messages (Media keys from headphones/keyboards)
                elif msg.message in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    vk = msg.wParam
                    # 0xB3 = VK_MEDIA_PLAY_PAUSE, 0xB2 = VK_MEDIA_STOP
                    if vk in (0xB3, 0xB2):
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.toggle_play_pause()
                        return True, 1
                    elif vk == 0xFA:  # VK_PLAY
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.play()
                        return True, 1
                    elif vk == 0x13:  # VK_PAUSE
                        if hasattr(self.main_window, 'player'):
                            self.main_window.player.pause()
                        return True, 1
                    elif vk == 0xB0:  # VK_MEDIA_NEXT_TRACK
                        if hasattr(self.main_window, '_play_next_video'):
                            self.main_window._play_next_video()
                        return True, 1
                    elif vk == 0xB1:  # VK_MEDIA_PREV_TRACK
                        if hasattr(self.main_window, '_play_prev_video'):
                            self.main_window._play_prev_video()
                        return True, 1
            except Exception:
                pass
        return False, 0

DEFAULT_WINDOW_SIZE = (1320, 820)
MIN_WINDOW_SIZE = (850, 520)
# Height of the title bar Qt draws itself on Wayland (window geometry reports no frame there);
# a conservative lower estimate (measured 38-40 px on GNOME 50).
WAYLAND_TITLE_BAR = 36


# In window mode (Windows, X11) the controls bar is a tool window of its own, which the desktop
# does not animate with the player: shown at once when the window comes back from the taskbar, it
# stood in its place before the window had zoomed back (seen on Windows, 2026-12-06). It waits
# this long instead: 50 ms, the user's choice after 300 ms came visibly late on Windows.
RESTORE_ANIMATION_MS = 50


def restore_animation_ms() -> int:
    """How long the floating controls bar waits after the window was restored from the taskbar:
    nothing when Windows animates no minimizing and restoring ("Animate windows when minimizing
    and maximizing" off in the performance options)."""
    if sys.platform == "win32":
        try:
            import ctypes

            class ANIMATIONINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("iMinAnimate", ctypes.c_int)]

            info = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 1)
            SPI_GETANIMATION = 0x0048
            if (ctypes.windll.user32.SystemParametersInfoW(SPI_GETANIMATION, ctypes.sizeof(info),
                                                           ctypes.byref(info), 0)
                    and not info.iMinAnimate):
                return 0
        except (AttributeError, OSError):
            pass
    return RESTORE_ANIMATION_MS


def default_window_size(available) -> QSize:
    """The normal window size for a screen area: 1320x820, or at most 85 % of a smaller screen
    (a 1366x768 laptop used to get a window taller than its screen), never below the minimum."""
    w = min(DEFAULT_WINDOW_SIZE[0], int(available.width() * 0.85))
    h = min(DEFAULT_WINDOW_SIZE[1], int(available.height() * 0.85) - WAYLAND_TITLE_BAR)
    return QSize(max(MIN_WINDOW_SIZE[0], w), max(MIN_WINDOW_SIZE[1], h))


class CourseComboBox(QComboBox):
    """The course selector in the header. It asks for the width of its longest course name
    (up to a limit) and, when the window is too narrow for that, shows the name shortened with
    "…" instead of cutting it off: a short name such as "📁 Statistics_2" used to lose its last
    letter because the size it asked for left out the style's padding."""
    MAX_WIDTH = 460
    MIN_WIDTH = 150

    def _chrome(self) -> int:
        """Width around the text: the style's padding, border and the arrow."""
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        if field.width() <= 0 or self.width() <= field.width():
            return 50
        return self.width() - field.width()

    def sizeHint(self):
        self.ensurePolished()
        fm = self.fontMetrics()
        widest = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=80)
        h = super().sizeHint().height()
        return QSize(max(self.MIN_WIDTH, min(self.MAX_WIDTH, widest + self._chrome() + 8)), h)

    def minimumSizeHint(self):
        return QSize(self.MIN_WIDTH, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        opt.currentText = self.fontMetrics().elidedText(opt.currentText, Qt.TextElideMode.ElideRight,
                                                        max(0, field.width() - 2))
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)

    def displayed_text(self) -> str:
        """The text as drawn (shortened with … if it does not fit)."""
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, opt,
                                            QStyle.SubControl.SC_ComboBoxEditField, self)
        return self.fontMetrics().elidedText(opt.currentText, Qt.TextElideMode.ElideRight,
                                             max(0, field.width() - 2))


class MainWindow(QMainWindow):
    """
    Main Application Window coordinating:
    - LibVLC Playback Engine with Zero-Shrink Video Canvas
    - Media controls overlay over the video
    - Fullscreen Mouse-Motion Auto-Hide & Wake
    - Playlist with progress per lesson
    - Study Notes & Bookmarking Panel
    - Course Grid Overview
    - Global Keyboard Shortcuts
    """
    def __init__(self, resume_last_lesson: bool = True):
        super().__init__()
        self.setWindowTitle(tr("Study Media Player"))
        # Startup: offer the lesson the user left off at (main.py passes False for "Open With")
        self._resume_last_lesson = resume_last_lesson
        self._startup_lesson = None
        self._capture_when_cued = False     # Alt+S pressed while the startup lesson was opening
        self.setMinimumSize(*MIN_WINDOW_SIZE)
        if QApplication.platformName().startswith("wayland"):
            # Without an explicit maximum, Qt announces "no maximum width" but a huge finite
            # maximum height after the window was maximized; GNOME then leaves the width to the
            # app when it tiles the window (Tiling Assistant, dragging to a screen edge), and the
            # window kept its full width, sticking out past the screen edge (tested on GNOME 50).
            self.setMaximumSize(16000, 16000)
        screen = QApplication.primaryScreen()
        self.resize(default_window_size(screen.availableGeometry()) if screen else QSize(*DEFAULT_WINDOW_SIZE))
        self._was_maximized = False
        # The layout (header, playlist, menus) follows the window's real state: GNOME / Tiling
        # Assistant can take the window out of fullscreen themselves (Super+arrow keys), which
        # used to leave the video-only fullscreen layout inside a normal window.
        self._fullscreen_layout = False
        # A normal (not maximized) window as big as the screen has its resize corners outside
        # the screen; Tiling Assistant restores such a size after a fullscreen window was tiled.
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(450)
        self._fit_timer.timeout.connect(self._check_window_fits)
        self._last_fit_fix = 0.0
        self._screen_signal_connected = False
        self._window_closed = False
        # Window mode: the controls bar waits while the window comes back from the taskbar
        # (RESTORE_ANIMATION_MS, _show_controls)
        self._restore_hold = QTimer(self)
        self._restore_hold.setSingleShot(True)
        self._restore_hold.timeout.connect(self._reposition_controls_overlay)

        # Window icon: every size of the owl (ui.custom_dialogs.app_icon)
        from ui.custom_dialogs import app_icon
        icon = app_icon()
        self.setWindowIcon(icon)

        app_inst = QApplication.instance()
        if app_inst:
            app_inst.setStyleSheet(DARK_THEME)
            app_inst.setWindowIcon(icon)
        self.setStyleSheet(DARK_THEME)

        # 1. Initialize Background Thumbnail Generator Worker
        self.thumb_worker = ThumbnailWorker()
        self.thumb_worker.start()

        # 2. Initialize LibVLC Player
        self.player = VLCPlayer(self)
        self._is_video_playing = False
        # Subtitles: tracks, a file added by hand, timing, characters, size (ui/subtitles.py). Its
        # shortcuts (V, Z, X, Shift+Z, Shift+X) belong to the window, so they also work in
        # fullscreen, where the menu bar is hidden.
        from ui.subtitles import SubtitleController
        self.subtitles = SubtitleController(self.player, self)
        for act in self.subtitles.actions.values():
            self.addAction(act)
        # Keeps the screen awake during a video where LibVLC does not (Linux frame mode, macOS,
        # Windows to be sure); see ui/screen_inhibit.py
        from ui.screen_inhibit import create_screen_inhibitor
        self._screen_inhibitor = create_screen_inhibitor(self, self.player.uses_frame_output)

        # Fullscreen Controls Auto-Hide Timer (2.5s)
        self.fullscreen_timer = QTimer(self)
        self.fullscreen_timer.setSingleShot(True)
        self.fullscreen_timer.setInterval(2500)
        self.fullscreen_timer.timeout.connect(self._on_fullscreen_timeout)

        # 3. Setup UI Layouts
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self._init_menu_bar()
        self._init_ui()
        self._connect_signals()

        # 4. Bind VLC window handle once window is rendered
        QTimer.singleShot(100, self._bind_vlc_window)

        # 5. Restore Last Session / Load Default Playlist
        self._restore_session()

        # 6. Headphone / keyboard media keys while the window is in the background:
        #    Win32 global hotkeys on Windows, MPRIS2 over D-Bus on Linux desktops.
        self._media_hotkeys_registered = []
        self._mpris = None
        if sys.platform == "win32":
            app_inst = QApplication.instance()
            if app_inst:
                self._native_media_filter = WindowsMediaKeyEventFilter(self)
                app_inst.installNativeEventFilter(self._native_media_filter)
            QTimer.singleShot(150, self._register_media_hotkeys)
        elif config.IS_LINUX:
            try:
                from ui.mpris import MprisService
                self._mpris = MprisService(self)
            except Exception as e:
                print(f"[MPRIS] Media key integration unavailable: {e}")

        # 7. Second backup copy in the folder chosen in Settings (USB stick, cloud folder)
        from ui.offsite_backup import OffsiteBackupScheduler
        self.offsite_backup = OffsiteBackupScheduler(self)
        self.offsite_backup.overdue.connect(self._on_offsite_backup_overdue)
        self.offsite_backup.start()

    def _init_menu_bar(self):
        menu_bar = self.menuBar()

        # File Menu
        file_menu = menu_bar.addMenu(tr("📁 File"))
        
        open_file_act = QAction(tr("📄 Open Video File..."), self)
        open_file_act.setShortcut(QKeySequence("Ctrl+O"))
        open_file_act.triggered.connect(self._open_file_dialog)
        file_menu.addAction(open_file_act)

        import_folder_act = QAction(tr("📂 Import Folder with Videos..."), self)
        import_folder_act.setShortcut(QKeySequence("Ctrl+Shift+O"))
        import_folder_act.triggered.connect(self._import_folder_dialog)
        file_menu.addAction(import_folder_act)

        new_course_act = QAction(tr("➕ New Course Playlist..."), self)
        new_course_act.setShortcut(QKeySequence("Ctrl+N"))
        new_course_act.triggered.connect(self._create_new_playlist)
        file_menu.addAction(new_course_act)

        manage_courses_act = QAction(tr("⚙️ Course && Subject Manager..."), self)
        manage_courses_act.setShortcut(QKeySequence("Ctrl+M"))
        manage_courses_act.triggered.connect(self._open_course_manager)
        file_menu.addAction(manage_courses_act)

        file_menu.addSeparator()
        exit_act = QAction(tr("Exit"), self)
        exit_act.setShortcut(QKeySequence("Ctrl+Q"))
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        # View Menu
        view_menu = menu_bar.addMenu(tr("👁️ View"))
        
        notes_ws_act = QAction(tr("📝 Smart Notes Workspace"), self)
        notes_ws_act.setShortcut(QKeySequence("W"))
        notes_ws_act.triggered.connect(self._toggle_notes_workspace)      # again: back to the player
        view_menu.addAction(notes_ws_act)

        toggle_grid_act = QAction(tr("⊞ Course Grid Overview"), self)
        toggle_grid_act.setShortcut(QKeySequence("G"))
        toggle_grid_act.triggered.connect(self._toggle_view_mode)          # again: back to the player
        view_menu.addAction(toggle_grid_act)

        toggle_sidebar_act = QAction(tr("📑 Toggle Playlist Sidebar"), self)
        toggle_sidebar_act.setShortcut(QKeySequence("P"))
        toggle_sidebar_act.triggered.connect(self._toggle_sidebar)
        view_menu.addAction(toggle_sidebar_act)

        toggle_notes_act = QAction(tr("📝 Toggle Notes Drawer"), self)
        toggle_notes_act.setShortcut(QKeySequence("N"))
        toggle_notes_act.triggered.connect(self._toggle_notes)
        view_menu.addAction(toggle_notes_act)

        snap_act = QAction(tr("📸 Snap Current Slide / Frame"), self)
        snap_act.setShortcut(QKeySequence("Alt+S"))
        snap_act.triggered.connect(self._on_capture_snapshot)
        view_menu.addAction(snap_act)

        view_menu.addSeparator()

        fullscreen_act = QAction(tr("⛶ Fullscreen (F11 / Double-Click)"), self)
        fullscreen_act.setShortcut(QKeySequence("F11"))
        fullscreen_act.triggered.connect(self._toggle_fullscreen)
        view_menu.addAction(fullscreen_act)

        fit_act = QAction(tr("🪟 Fit Window to Screen"), self)
        fit_act.setShortcut(QKeySequence("Ctrl+0"))
        fit_act.setToolTip(tr("Normal size, fully on the screen (if the window ever ends up too big "
                              "or partly off the screen)"))
        fit_act.triggered.connect(self._fit_window_to_screen)
        view_menu.addAction(fit_act)

        # Playback Menu
        playback_menu = menu_bar.addMenu(tr("▶ Playback"))
        
        play_act = QAction(tr("Play / Pause"), self)
        play_act.setShortcut(QKeySequence("Space"))
        play_act.triggered.connect(self.player.toggle_play_pause)
        playback_menu.addAction(play_act)

        random_act = QAction(tr("🎲 Play Random Lesson (Shuffle Review)"), self)
        random_act.setShortcut(QKeySequence("Ctrl+R"))
        random_act.triggered.connect(self._play_random_video)
        playback_menu.addAction(random_act)

        playback_menu.addSeparator()

        speed_menu = playback_menu.addMenu(tr("⏩ Playback Speed"))
        speed_panel_act = QAction(tr("Choose Speed (0.25× – 4×)…"), self)
        speed_panel_act.triggered.connect(self._open_speed_panel)
        speed_menu.addAction(speed_panel_act)
        speed_menu.addSeparator()
        # ] [ (VLC's fine steps), > < (quarter steps; on several layouts, e.g.
        # Turkish or German, [ and ] need AltGr while < and > have their own key), = normal (VLC)
        for text, keys, delta in ((tr("Faster  +0.1×"), "]", +0.10), (tr("Slower  −0.1×"), "[", -0.10),
                                  (tr("Faster  +0.25×"), ">", +0.25), (tr("Slower  −0.25×"), "<", -0.25)):
            act = QAction(text, self)
            act.setShortcut(QKeySequence(keys))
            act.triggered.connect(lambda *_, d=delta: self._step_speed(d))
            speed_menu.addAction(act)
        normal_speed_act = QAction(tr("Normal Speed (1×)"), self)
        normal_speed_act.setShortcut(QKeySequence("="))
        normal_speed_act.triggered.connect(lambda *_: self._set_speed(1.0))
        speed_menu.addAction(normal_speed_act)

        self.subtitles_menu = playback_menu.addMenu(tr("💬 Subtitles"))
        self.subtitles_menu.aboutToShow.connect(
            lambda: self.subtitles.fill_menu(self.subtitles_menu, self))
        self.subtitles.fill_menu(self.subtitles_menu, self)    # not empty before it is first opened

        playback_menu.addSeparator()

        seek_fwd_act = QAction(tr("Jump Forward (L)"), self)
        seek_fwd_act.setShortcut(QKeySequence("L"))
        seek_fwd_act.triggered.connect(lambda *_: self.player.seek_relative(self._skip_seconds()))
        playback_menu.addAction(seek_fwd_act)

        seek_back_act = QAction(tr("Jump Backward (J)"), self)
        seek_back_act.setShortcut(QKeySequence("J"))
        seek_back_act.triggered.connect(lambda *_: self.player.seek_relative(-self._skip_seconds()))
        playback_menu.addAction(seek_back_act)

        playback_menu.addSeparator()

        next_act = QAction(tr("⏭ Next Lesson"), self)
        next_act.setShortcut(QKeySequence("Shift+N"))
        next_act.triggered.connect(self._play_next_video)
        playback_menu.addAction(next_act)

        prev_act = QAction(tr("⏮ Previous Lesson"), self)
        prev_act.setShortcut(QKeySequence("Shift+P"))
        prev_act.triggered.connect(self._play_prev_video)
        playback_menu.addAction(prev_act)

        # Settings Menu
        settings_menu = menu_bar.addMenu(tr("⚙️ Settings"))

        prefs_act = QAction(tr("⚙️ Preferences && Study Settings..."), self)
        prefs_act.setShortcut(QKeySequence("Ctrl+,"))
        prefs_act.triggered.connect(self._open_settings_dialog)
        settings_menu.addAction(prefs_act)
        # Resetting a course's progress lives in ⚙️ Manage (Course Library) only, in its red
        # "danger zone": a menu item right under Preferences was one slip away (2026-12-11).

        # Help Menu
        help_menu = menu_bar.addMenu(tr("❓ Help"))
        shortcuts_act = QAction(tr("⌨️ Keyboard Shortcuts"), self)
        shortcuts_act.setShortcut(QKeySequence("F1"))
        shortcuts_act.triggered.connect(self._show_shortcuts)
        help_menu.addAction(shortcuts_act)
        about_act = QAction(tr("🦉 About Study Media Player"), self)
        about_act.triggered.connect(self._show_about)
        help_menu.addAction(about_act)

        # Every shortcut belongs to the window as well: Qt switches off the shortcuts of a hidden
        # menu bar, and fullscreen hides it (G, Shift+N / Shift+P, Ctrl+R, Ctrl+O, F1, ... did
        # nothing there, and Shift+N opened the notes drawer through keyPressEvent's N).
        def with_shortcuts(menu):
            for act in menu.actions():
                if act.menu() is not None:
                    yield from with_shortcuts(act.menu())
                elif not act.shortcut().isEmpty():
                    yield act
        for menu_act in menu_bar.actions():
            if menu_act.menu() is not None:
                self.addActions(list(with_shortcuts(menu_act.menu())))

    def _init_ui(self):
        central_widget = QWidget(self)
        central_widget.setObjectName("centralWidget")
        self.setCentralWidget(central_widget)
        
        main_vbox = QVBoxLayout(central_widget)
        main_vbox.setContentsMargins(0, 0, 0, 0)
        main_vbox.setSpacing(0)

        # 1. Top Header Bar (Course Selector, Views Switcher, Sidebar Toggles)
        self.top_bar = QWidget()
        self.top_bar.setObjectName("headerFrame")
        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(14, 6, 14, 6)
        top_layout.setSpacing(10)

        self.top_logo = QLabel(tr("🦉 Study Media Player"))
        self.top_logo.setStyleSheet("font-size: 14px; font-weight: bold; color: #FFFFFF; letter-spacing: 0.5px;")
        top_layout.addWidget(self.top_logo)

        top_layout.addSpacing(8)

        self.course_combo = CourseComboBox()
        self.course_combo.setObjectName("courseCombo")
        self.course_combo.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.course_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.course_combo.setToolTip(tr("Current course - click to switch to another course"))
        self.course_combo.currentIndexChanged.connect(self._on_course_selected)
        top_layout.addWidget(self.course_combo)

        self.new_course_btn = QPushButton(tr("+ Course"))
        self.new_course_btn.setObjectName("headerActionBtn")
        self.new_course_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.new_course_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_course_btn.setToolTip(tr("Create a new course playlist"))
        self.new_course_btn.clicked.connect(self._create_new_playlist)
        top_layout.addWidget(self.new_course_btn)

        self.manage_courses_btn = QPushButton(tr("⚙️ Manage"))
        self.manage_courses_btn.setObjectName("headerActionBtn")
        self.manage_courses_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.manage_courses_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.manage_courses_btn.setToolTip(tr("Open Course Library Manager (Rename, Delete, Create, Clean up)"))
        self.manage_courses_btn.clicked.connect(self._open_course_manager)
        top_layout.addWidget(self.manage_courses_btn)

        top_layout.addStretch()

        # View Mode Buttons (Player View vs Smart Notes Workspace vs Grid View)
        self.btn_player_view = QPushButton(tr("▶ Player"))
        self.btn_player_view.setObjectName("topNavBtn")
        self.btn_player_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_player_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_player_view.setCheckable(True)
        self.btn_player_view.setChecked(True)
        self.btn_player_view.clicked.connect(self._switch_to_player_view)
        top_layout.addWidget(self.btn_player_view)

        self.btn_notes_workspace = QPushButton(tr("📝 Notes Hub"))
        self.btn_notes_workspace.setObjectName("topNavBtn")
        self.btn_notes_workspace.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_notes_workspace.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_notes_workspace.setCheckable(True)
        self.btn_notes_workspace.setChecked(False)
        self.btn_notes_workspace.clicked.connect(self._switch_to_notes_workspace)
        top_layout.addWidget(self.btn_notes_workspace)

        self.btn_grid_view = QPushButton(tr("⊞ Grid"))
        self.btn_grid_view.setObjectName("topNavBtn")
        self.btn_grid_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_grid_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_grid_view.setCheckable(True)
        self.btn_grid_view.setChecked(False)
        self.btn_grid_view.clicked.connect(self._switch_to_grid_view)
        top_layout.addWidget(self.btn_grid_view)

        self.view_btn_group = QButtonGroup(self)
        self.view_btn_group.setExclusive(True)
        self.view_btn_group.addButton(self.btn_player_view)
        self.view_btn_group.addButton(self.btn_notes_workspace)
        self.view_btn_group.addButton(self.btn_grid_view)

        top_layout.addSpacing(8)

        # Right-side Playlist Sidebar Toggle Button
        self.btn_sidebar_toggle = QPushButton(tr("📑 Playlist (P)"))
        self.btn_sidebar_toggle.setObjectName("sidebarToggleBtn")
        self.btn_sidebar_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_sidebar_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sidebar_toggle.setCheckable(True)
        self.btn_sidebar_toggle.setChecked(True)
        self.btn_sidebar_toggle.setToolTip(tr("Show / Hide Right-Side Playlist Sidebar (P)"))
        self.btn_sidebar_toggle.clicked.connect(self._toggle_sidebar)
        top_layout.addWidget(self.btn_sidebar_toggle)

        # Study Notes Toggle Button
        self.btn_notes_toggle = QPushButton(tr("📝 Notes (N)"))
        self.btn_notes_toggle.setObjectName("sidebarToggleBtn")
        self.btn_notes_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_notes_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_notes_toggle.setCheckable(True)
        self.btn_notes_toggle.setChecked(False)
        self.btn_notes_toggle.setToolTip(tr("Toggle Study Notes & Timestamp Bookmarks Panel (N)"))
        self.btn_notes_toggle.clicked.connect(self._toggle_notes)
        top_layout.addWidget(self.btn_notes_toggle)

        main_vbox.addWidget(self.top_bar)
        # In a narrow window the header's labels shorten to their icons (tooltips stay) before
        # the course name has to be shortened: everything used to be squeezed together at the
        # minimum window width, the course name down to "📁 Pr…".
        self._header_stages = [
            [(self.top_logo, "🦉")],
            [(self.btn_sidebar_toggle, "📑 (P)"), (self.btn_notes_toggle, "📝 (N)")],
            [(self.new_course_btn, "＋"), (self.manage_courses_btn, "⚙️")],
            [(self.btn_sidebar_toggle, "📑"), (self.btn_notes_toggle, "📝")],
            [(self.btn_player_view, "▶"), (self.btn_notes_workspace, "📝"), (self.btn_grid_view, "⊞")],
        ]
        self._header_full_text = {w: w.text() for stage in self._header_stages for w, _ in stage}
        self.btn_player_view.setToolTip(tr("Player view"))
        self.btn_notes_workspace.setToolTip(tr("Notes Hub: all notes, slides and notebooks (W)"))
        self.btn_grid_view.setToolTip(tr("Course grid: every lesson at a glance (G)"))
        self.top_bar.installEventFilter(self)

        # 2. Main Stacked Views (0 = Player View, 1 = Grid Overview, 2 = Smart Notes Workspace)
        self.view_stack = QStackedWidget(self)
        main_vbox.addWidget(self.view_stack)

        # === PAGE 0: PLAYER VIEW (Zero-Shrink Layout with Floating Translucent Controls) ===
        self.player_page = QWidget()
        self.player_layout = QHBoxLayout(self.player_page)
        self.player_layout.setContentsMargins(0, 0, 0, 0)
        self.player_layout.setSpacing(0)

        self.player_splitter = QSplitter(Qt.Orientation.Horizontal, self.player_page)
        self.player_splitter.setHandleWidth(4)
        self.player_splitter.setChildrenCollapsible(False)
        self.player_splitter.splitterMoved.connect(lambda pos, idx: self._reposition_controls_overlay())

        # Left Column: Video Viewport (100% full height & width - Zero Shrink)
        self.left_col = QWidget(self.player_splitter)
        self.left_col.setObjectName("videoColumn")
        self.left_col.setMinimumWidth(500)
        self.left_col.setStyleSheet("background-color: #000000; border: none;")
        self.left_layout = QVBoxLayout(self.left_col)
        self.left_layout.setContentsMargins(0, 0, 0, 0)
        self.left_layout.setSpacing(0)

        self.video_widget = VideoWidget(self.left_col)
        self.video_widget.setMouseTracking(True)
        self.left_layout.addWidget(self.video_widget, stretch=1)

        # Media controls bar: a tool window above LibVLC's native video window,
        # or (frame mode, e.g. Wayland) a child widget painted over the video by Qt
        if self.video_widget.uses_frame_output:
            self.controls_widget = ControlsWidget(self.video_widget, floating=False)
        else:
            self.controls_widget = ControlsWidget(self)
        self.controls_widget.setMouseTracking(True)

        # Quick note bar (keys 1-9 while watching): same split as the controls bar - a child of
        # the video in frame mode, a tool window above LibVLC's native window otherwise
        from ui.quick_note import QuickNoteBar
        if self.video_widget.uses_frame_output:
            self.quick_note = QuickNoteBar(self.video_widget, floating=False)
        else:
            self.quick_note = QuickNoteBar(self, floating=True)

        # Right Column: Playlist Sidebar + Collapsible Notes
        self.playlist_widget = PlaylistWidget(self.thumb_worker)
        self.notes_widget = NotesWidget()
        self.notes_widget.setVisible(False)

        # Add all three columns to the interactive draggable splitter
        self.player_splitter.addWidget(self.left_col)
        self.player_splitter.addWidget(self.playlist_widget)
        self.player_splitter.addWidget(self.notes_widget)

        # Video gets all flexible resize expansion, sidebars retain user-chosen width
        self.player_splitter.setStretchFactor(0, 1)
        self.player_splitter.setStretchFactor(1, 0)
        self.player_splitter.setStretchFactor(2, 0)
        self.player_splitter.setSizes([850, 340, 340])

        self.player_layout.addWidget(self.player_splitter)
        self.view_stack.addWidget(self.player_page)

        # === PAGE 1: COURSE OVERVIEW GRID VIEW ===
        self.grid_overview_widget = CourseOverviewWidget()
        self.view_stack.addWidget(self.grid_overview_widget)

        # === PAGE 2: SMART NOTES WORKSPACE ===
        self.smart_notes_workspace = SmartNotesWorkspace()
        self.view_stack.addWidget(self.smart_notes_workspace)

        # Install event filters for global mouse tracking and app-wide media keys
        self.installEventFilter(self)
        self.left_col.installEventFilter(self)
        self.video_widget.installEventFilter(self)
        self.controls_widget.installEventFilter(self)
        app_inst = QApplication.instance()
        if app_inst:
            app_inst.installEventFilter(self)

    def _bind_vlc_window(self):
        """Connects LibVLC's video output to video_widget (must precede the first playback):
        the native window ID (HWND / X11 window) in window mode, the frame sink in frame mode."""
        if getattr(self, '_vlc_bound_win_id', None) is not None:
            return
        if self.video_widget.uses_frame_output:
            # winId() is deliberately never called here: a native child window would sit on
            # top of the controls overlay
            self.player.set_frame_output(self.video_widget.frame_sink)
            self._vlc_bound_win_id = 0
            return
        win_id = int(self.video_widget.winId())
        self.player.set_video_output(win_id)
        self._vlc_bound_win_id = win_id

    def _register_media_hotkeys(self):
        """Registers system-wide hotkeys for media play/pause and track skipping to override background browsers."""
        if sys.platform != "win32" or self._window_closed:
            # Runs 150 ms after the window is created. A window closed before that would get a
            # new native window here, and hotkeys that closeEvent can no longer unregister.
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            if not user32.IsWindow(hwnd):
                return
            # fsModifiers=0 is required; MOD_NOREPEAT (0x4000) causes Windows error 1409 on media keys
            VK_MEDIA_PLAY_PAUSE = 0xB3
            VK_MEDIA_NEXT_TRACK = 0xB0
            VK_MEDIA_PREV_TRACK = 0xB1
            VK_MEDIA_STOP = 0xB2
            VK_PLAY = 0xFA

            hotkeys = [
                (7001, VK_MEDIA_PLAY_PAUSE),
                (7002, VK_MEDIA_NEXT_TRACK),
                (7003, VK_MEDIA_PREV_TRACK),
                (7004, VK_MEDIA_STOP),
                (7005, VK_PLAY),
            ]
            for hk_id, vk in hotkeys:
                if user32.RegisterHotKey(hwnd, hk_id, 0, vk):
                    self._media_hotkeys_registered.append(hk_id)
        except Exception as e:
            print(f"[Media Hotkey Error] {e}")

    def _connect_signals(self):
        # VLC Player Signals -> UI
        self.player.position_changed.connect(self._on_player_position_changed)
        self.player.duration_changed.connect(self.controls_widget.set_duration)
        self.player.state_changed.connect(self._on_player_state_changed)
        self.player.seeked.connect(self._on_player_seeked)
        self.player.cue_finished.connect(self._on_player_cue_finished)
        self.player.media_finished.connect(self._on_video_finished)
        self.player.rate_changed.connect(self.controls_widget.set_speed_text)
        self._speed_save_timer = QTimer(self)
        self._speed_save_timer.setSingleShot(True)
        self._speed_save_timer.setInterval(800)
        self._speed_save_timer.timeout.connect(self._save_speed_setting)
        self.player.rate_changed.connect(self._on_rate_changed)
        self.player.volume_changed.connect(self.controls_widget.set_volume_ui)
        self.player.progress_saved.connect(self.playlist_widget.update_video_progress_ui)
        self.player.playback_error.connect(lambda msg: DarkMessageBox.warning(self, tr("Playback Error"), msg))
        self.subtitles.message.connect(self._show_subtitle_message)
        self.subtitles.reopen_requested.connect(self._reopen_current_lesson)
        self.subtitles.shown_changed.connect(self.controls_widget.set_subtitles_shown)
        self.controls_widget.subtitles_clicked.connect(self._open_subtitle_menu)

        # Video Widget Interaction
        self.video_widget.clicked.connect(self.player.toggle_play_pause)
        self.video_widget.double_clicked.connect(self._toggle_fullscreen)
        self.video_widget.mouse_moved.connect(self._on_video_mouse_activity)

        # Controls Widget -> VLC Player
        self.controls_widget.play_pause_clicked.connect(self.player.toggle_play_pause)
        self.controls_widget.skip_clicked.connect(lambda direction: self.player.seek_relative(direction * self._skip_seconds()))
        self.controls_widget.autoplay_toggled.connect(
            lambda enabled: database.set_setting("autoplay_next", "true" if enabled else "false"))
        self.controls_widget.seek_requested.connect(self.player.seek_to_ms)
        self.controls_widget.volume_changed.connect(self.player.set_volume)
        self.controls_widget.rate_changed.connect(self.player.set_rate)
        self.controls_widget.fullscreen_clicked.connect(self._toggle_fullscreen)
        self.controls_widget.vol_btn.clicked.connect(self.player.toggle_mute)
        self.controls_widget.next_video_clicked.connect(self._play_next_video)
        self.controls_widget.prev_video_clicked.connect(self._play_prev_video)

        # Playlist Sidebar Interaction
        self.playlist_widget.video_selected.connect(self._play_video)
        self.playlist_widget.lesson_removed.connect(lambda _id: self._close_lesson_if_removed())
        self.playlist_widget.playlist_created.connect(self._on_playlist_created_externally)
        self.playlist_widget.progress_reset.connect(self._lesson_progress_reset)
        self.grid_overview_widget.video_selected.connect(self._play_video)
        # (only the page used to change: the header still showed the grid, the controls bar
        # stayed hidden until the mouse moved)
        self.grid_overview_widget.switch_to_player_requested.connect(self._switch_to_player_view)

        # Study Notes Sidebar & Smart Notes Workspace
        self.notes_widget.seek_requested.connect(self.player.seek_to_ms)
        self.notes_widget.play_video_requested.connect(self._on_notes_play_video)
        # The drawer's ✕: like N (it used to leave the header's Notes button on, and the drawer
        # came back after fullscreen)
        self.notes_widget.close_requested.connect(self._close_notes_drawer)
        self.notes_widget.capture_snapshot_requested.connect(self._on_capture_snapshot)
        self.notes_widget.add_snapshot_for_note_requested.connect(self._on_add_snapshot_to_note)
        
        self.smart_notes_workspace.seek_requested.connect(self.player.seek_to_ms)
        self.smart_notes_workspace.play_video_requested.connect(self._on_notes_play_video)
        self.smart_notes_workspace.capture_snapshot_requested.connect(self._on_capture_snapshot)
        self.smart_notes_workspace.add_snapshot_for_note_requested.connect(self._on_add_snapshot_to_note)
        # The drawer and the Hub list the same notes and wait with the same captured slide
        drawer, hub = self.notes_widget, self.smart_notes_workspace
        drawer.notes_changed.connect(hub.refresh_notes)          # (the Hub waits until it is shown)
        hub.notes_changed.connect(drawer.refresh_notes)
        drawer.staged_snapshot_changed.connect(lambda path: self._mirror_staged_snapshot(hub, path))
        hub.staged_snapshot_changed.connect(lambda path: self._mirror_staged_snapshot(drawer, path))

        # Thumbnail Worker -> Playlist Delegate
        self.thumb_worker.thumbnail_ready.connect(self.playlist_widget.on_thumbnail_ready)

        # Quick notes: keys 1-9 (and the number pad) open notebook 1-9 of the course. Typing in
        # any text field still types the digit (text fields take printable keys first).
        self.quick_note.closed.connect(self._on_quick_note_closed)
        self._quick_note_shortcuts = []
        for n in range(1, 10):
            for seq in (str(n), f"Num+{n}"):
                sc = QShortcut(QKeySequence(seq), self)
                sc.setContext(Qt.ShortcutContext.WindowShortcut)
                sc.activated.connect(lambda n=n: self.open_quick_note(n))
                self._quick_note_shortcuts.append(sc)

    def _on_playlist_created_externally(self, playlist_id: int):
        self._populate_course_dropdown()
        idx = self.course_combo.findData(playlist_id)
        if idx >= 0:
            self.course_combo.setCurrentIndex(idx)
        self.grid_overview_widget.load_playlist(playlist_id)

    def _restore_session(self):
        """Loads available courses and applies persisted playback preferences."""
        autoplay = database.get_bool_setting("autoplay_next", True)
        self.controls_widget.set_autoplay_enabled(autoplay)
        speed = database.get_float_setting("playback_speed", 1.0)
        if abs(speed - 1.0) > 1e-6:
            self.player.set_rate(speed)            # the speed the user chose last time
        self.controls_widget.set_skip_seconds(self._skip_seconds())
        try:
            self._populate_course_dropdown()
        except Exception as e:
            print(f"[Session Restore Warning] {e}")
        if self._resume_last_lesson:
            self._prepare_startup_lesson()

    # --- Continue where you left off -------------------------------------------------------
    def _prepare_startup_lesson(self):
        """Shows the lesson to continue (Settings → "When the player starts"): its course, the
        lesson highlighted and scrolled into view in the playlist, and a "Continue" card on the
        video. The lesson itself is loaded paused once the video surface is bound (or played)."""
        mode = database.get_setting("startup_lesson", "ready")
        if mode not in ("ready", "play"):
            return
        lesson = database.get_continue_lesson()
        if not lesson:
            return
        pid = lesson["playlist_id"]
        idx = self.course_combo.findData(pid)
        if idx >= 0 and idx != self.course_combo.currentIndex():
            self.course_combo.setCurrentIndex(idx)          # loads that course
        self.playlist_widget.set_active_video(lesson["id"], center=True)
        self.notes_widget.set_video(lesson["id"], pid)
        self.smart_notes_workspace.set_active_video(lesson["id"], pid)
        self._startup_lesson = lesson
        title = lesson["title"]
        if not os.path.isfile(lesson.get("file_path", "")):
            self.video_widget.show_continue_card(
                title, tr("This lesson's file is not on this computer.\n"
                          "⚙️ Manage → 📍 Relocate Folder… re-links the course (progress and notes are kept)."),
                headline=tr("Your last lesson"))
            return
        resume = database.get_bool_setting("auto_resume", True)
        pos, dur = lesson.get("last_position_ms") or 0, lesson.get("duration_ms") or 0
        if lesson.get("continue_reason") == "next":
            detail = tr("Next lesson - you finished the one before it.")
        elif resume and pos > 2000 and (dur <= 0 or pos < dur - 3000):
            detail = (tr("at {time} of {duration} ({pct:.0f} %)").format(
                          time=format_time(pos), duration=format_time(dur), pct=100 * pos / dur) if dur
                      else tr("at {time}").format(time=format_time(pos)))
        else:
            detail = tr("from the beginning")
        self.video_widget.show_continue_card(title, detail + "\n" + tr("Press Space or click to continue."))
        self.setWindowTitle(tr("Study Media Player - {title}").format(title=title))
        QTimer.singleShot(150, self._load_startup_lesson)      # after _bind_vlc_window (100 ms)

    def _load_startup_lesson(self):
        lesson = self._startup_lesson
        if lesson is None or self.player.current_video is not None:
            return                       # the user (or "Open With") started something else
        if database.get_setting("startup_lesson", "ready") == "play":
            self._play_video(lesson, resume=True)
            return
        self._bind_vlc_window()
        resume = database.get_bool_setting("auto_resume", True)
        # cue: opened and paused on the resume frame, so Alt+S, J/L/arrows and note timestamps
        # work before Space (merely attached, LibVLC has no time and no picture)
        if self.player.load_video(lesson, resume=resume, auto_play=False, cue=True):
            pos, dur = lesson.get("last_position_ms") or 0, lesson.get("duration_ms") or 0
            if resume and dur > 0 and 2000 < pos < dur - 3000:
                self.controls_widget.set_position(pos, 100.0 * pos / dur)
            self._reposition_controls_overlay()
            self._show_controls()

    def _startup_card_over_loaded_lesson(self) -> bool:
        lesson, current = self._startup_lesson, self.player.current_video
        return bool(lesson and current and current.get("id") == lesson["id"])

    def _on_player_seeked(self, _ms: int):
        """Seeking the paused startup lesson (J/L, arrows, the slider): show the picture there."""
        if self._startup_card_over_loaded_lesson():
            self._reveal_started_lesson()

    def _reveal_started_lesson(self):
        """The "Continue" card gives way to the video once the startup lesson plays (or is
        seeked / captured while paused)."""
        lesson, self._startup_lesson = self._startup_lesson, None
        self.video_widget.reset_placeholder()
        if lesson and self.player.current_video and self.player.current_video.get("id") == lesson["id"]:
            if Path(lesson["file_path"]).suffix.lower() in config.AUDIO_EXTENSIONS:
                self.video_widget.set_audio_mode(True, lesson.get("title", "Audio Lesson"))
            else:
                self.video_widget.set_has_video(True)

    def _skip_seconds(self) -> int:
        """Skip / rewind step for J, L and the ⟲/⟳ buttons (Settings → Playback)."""
        return max(1, database.get_int_setting("skip_seconds", 10))

    def _step_speed(self, delta: float):
        """Speed steps from the keyboard: ] / [ ±0.1×, > / < ±0.25× (0.25× to 4×)."""
        self._set_speed(self.player.playback_rate + delta)

    def _set_speed(self, rate: float):
        """Applies a speed and shows the controls bar, so the new speed is visible."""
        self.player.set_rate(round(rate, 2))
        if self.view_stack.currentIndex() == 0:
            self._on_video_mouse_activity()

    def _open_speed_panel(self):
        self._switch_to_player_view()
        self._reposition_controls_overlay()
        self._show_controls()
        if not self.controls_widget.speed_btn.isVisible():
            return
        self.controls_widget.speed_btn.open_panel()

    def _on_rate_changed(self, rate: float):
        """The speed is kept for the next lessons and the next start (saved once it settles)."""
        self._pending_speed = rate
        self._speed_save_timer.start()

    def _save_speed_setting(self):
        rate = getattr(self, "_pending_speed", None)
        if rate is not None:
            database.set_setting("playback_speed", f"{rate:.2f}")

    def _populate_course_dropdown(self):
        try:
            self.course_combo.blockSignals(True)
            self.course_combo.clear()
            playlists = database.get_all_playlists()
            for idx, p in enumerate(playlists):
                full_title = f"📁 {p['title']}"
                self.course_combo.addItem(full_title, p['id'])
                self.course_combo.setItemData(idx, plain_tooltip(full_title), Qt.ItemDataRole.ToolTipRole)
            self.course_combo.blockSignals(False)
            self.course_combo.updateGeometry()          # the longest name may have changed

            if playlists:
                self._load_active_course(playlists[0]['id'])
        except Exception as e:
            print(f"[Populate Course Dropdown Warning] {e}")

    def _on_course_selected(self, index: int):
        playlist_id = self.course_combo.currentData()
        if playlist_id:
            self._load_active_course(playlist_id)

    def _load_active_course(self, playlist_id: int):
        # Persist any pending notebook edits under the course they were typed in
        self.notes_widget.flush_pending_saves()
        self.smart_notes_workspace.flush_pending_saves()
        self.playlist_widget.load_playlist(playlist_id)
        # Show where the user is in this course instead of the top of a 160-lesson list
        active = self.playlist_widget.active_video_id
        current = self.player.current_video or self._startup_lesson or {}
        if not active or current.get("playlist_id") != playlist_id:
            cont = database.get_continue_lesson(playlist_id)
            if cont:
                self.playlist_widget.scroll_to_video(cont["id"])
        self.grid_overview_widget.load_playlist(playlist_id)
        self.smart_notes_workspace.set_active_video(None, playlist_id)
        if hasattr(self, 'notes_widget'):
            self.notes_widget.current_playlist_id = playlist_id
            if getattr(self.notes_widget, 'active_tab_idx', 0) == 2:
                self.notes_widget._reload_course_note()
            elif getattr(self.notes_widget, 'active_tab_idx', 0) == 1:
                self.notes_widget.refresh_notes()

    def _create_new_playlist(self):
        name = ask_course_name(self, tr("New Course Playlist"), tr("Enter Course / Subject Name:"))
        if name:
            p_id = database.create_playlist(name)
            self._populate_course_dropdown()
            idx = self.course_combo.findData(p_id)
            if idx >= 0:
                self.course_combo.setCurrentIndex(idx)

    def _open_course_manager(self):
        """Opens the full Course & Subject Manager dialog."""
        curr_p_id = self.course_combo.currentData()
        dlg = CourseManagerDialog(self, active_playlist_id=curr_p_id, before_change=self._persist_study_state)
        dlg.course_selected.connect(self._on_course_manager_selected)
        dlg.courses_updated.connect(self._on_course_manager_updated)
        dlg.progress_reset.connect(self._lesson_progress_reset)
        dlg.courses_merged.connect(self._on_courses_merged)
        dlg.exec()

    def _persist_study_state(self):
        """Writes the playing lesson's position and pending notebook edits to the database, so an
        operation on the whole library (merge) includes them."""
        self.player.save_current_progress()
        self.notes_widget.flush_pending_saves()
        self.smart_notes_workspace.flush_pending_saves()

    def _before_restore(self):
        """A backup replaces the library: what is open is saved into the current one (and so into
        the safety backup taken before the restore), then the lesson stops, so its position is
        not saved into the restored library."""
        self._persist_study_state()
        self.player.stop()          # stopped, LibVLC has no time: nothing more is saved for it

    def _on_courses_merged(self, result: dict):
        """Shows the merged course. A lesson playing from the removed course keeps playing, now as
        the merged course's lesson, so its progress keeps being saved."""
        target_id = result["target_id"]
        current = self.player.current_video
        if result.get("removed_source") and current and current.get("id") in result["video_map"]:
            fresh = database.get_video_by_id(result["video_map"][current["id"]])
            if fresh:
                self.player.current_video = fresh
        self._on_course_manager_selected(target_id)
        playing = self.player.current_video
        if playing and playing.get("playlist_id") == target_id:
            self.playlist_widget.set_active_video(playing["id"])
            self.notes_widget.set_video(playing["id"], target_id)
            self.smart_notes_workspace.set_active_video(playing["id"], target_id)

    def _on_course_manager_selected(self, playlist_id: int):
        self._populate_course_dropdown()
        idx = self.course_combo.findData(playlist_id)
        if idx >= 0:
            self.course_combo.setCurrentIndex(idx)
        else:
            self._load_active_course(playlist_id)

    def _on_course_manager_updated(self):
        self._close_lesson_if_removed()
        self._populate_course_dropdown()
        self.playlist_widget.refresh_list()
        self.grid_overview_widget.refresh_grid()

    def _lesson_progress_reset(self, video_ids: list):
        """Reset Progress of the lesson in the player (or of its course): it starts over from the
        beginning. It used to play on and save its place again a moment later - the reset was
        undone without a word."""
        current = self.player.current_video
        if current and current.get("id") in video_ids:
            self.player.seek_to_ms(0)
            self.controls_widget.set_position(0, 0.0)

    def _close_lesson_if_removed(self):
        """The lesson in the player was removed from the library (its course deleted, or the
        lesson removed from it): stop it and show no lesson. It used to keep playing, and a note
        typed then was lost (FOREIGN KEY constraint failed), progress went nowhere."""
        current = self.player.current_video
        if current and database.get_video_by_id(current.get("id")) is None:
            self.player.stop()
            self.player.current_video = None
            self.player.state_changed.emit("Stopped")
            sink = getattr(self.video_widget, "frame_sink", None)
            if sink is not None:
                sink.clear()
            self.video_widget.reset_placeholder()
            self.video_widget.set_has_video(False)
            self.controls_widget.set_duration(0)
            self.controls_widget.set_position(0, 0.0)
            self.playlist_widget.active_video_id = None
            pid = self.course_combo.currentData()
            self.notes_widget.set_video(None, pid)
            self.smart_notes_workspace.set_active_video(None, pid)
            self.setWindowTitle(tr("Study Media Player"))
        startup = self._startup_lesson
        if startup and database.get_video_by_id(startup.get("id")) is None:
            self._startup_lesson = None
            self.video_widget.reset_placeholder()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
            if paths:
                self.open_paths(paths)
                event.acceptProposedAction()

    def open_paths(self, paths: list):
        """Handles opening any video files or folders dragged into the window or passed via CLI."""
        if not paths:
            return
        
        import unicodedata

        def _norm(p: str) -> str:
            # normcase lowercases only on Windows; Linux file names are case-sensitive
            return unicodedata.normalize('NFC', os.path.normcase(os.path.normpath(p)))

        first = paths[0]
        if os.path.isdir(first):
            folder = str(Path(first).resolve())
            folder_name = Path(folder).name or tr("Imported Course")
            p_id = next((pl['id'] for pl in database.get_all_playlists()
                         if pl.get('folder_path') and _norm(pl['folder_path']) == _norm(folder)), None)
            if p_id is None:
                p_id = database.create_playlist(folder_name, folder, unique_title=True)
            self.playlist_widget.load_playlist(p_id)
            self.playlist_widget.import_folder_path(folder)
            self._populate_course_dropdown()
            idx = self.course_combo.findData(p_id)
            if idx >= 0:
                self.course_combo.setCurrentIndex(idx)
            return

        # Files (double-clicked in the file manager, "Open with", dragged in, handed over by a
        # second launch): each joins the course of its own folder - made when the folder has none -
        # together with the folder's other lessons, and the first one plays. One file always did
        # this; several files used to be added to whatever course the header showed, even one that
        # had nothing to do with them.
        files = [p for p in paths if os.path.isfile(p) and Path(p).suffix.lower() in config.SUPPORTED_EXTENSIONS]
        if not files:
            DarkMessageBox.information(self, tr("Open Files"),
                                       tr("None of these is a video or audio file the player can open."))
            return
        by_folder = {}
        for f in files:
            by_folder.setdefault(str(Path(f).resolve().parent), []).append(str(Path(f).resolve()))
        all_pls = database.get_all_playlists()
        first_course = None
        for folder, chosen in by_folder.items():
            folder_name = Path(folder).name or tr("Opened Videos")
            # the course bound to this folder (or a same-named course without a folder)
            p_id = next((pl['id'] for pl in all_pls
                         if pl.get('folder_path') and _norm(pl['folder_path']) == _norm(folder)), None)
            if p_id is None:
                p_id = next((pl['id'] for pl in all_pls
                             if not pl.get('folder_path') and pl.get('title') == folder_name), None)
            if p_id is None:
                p_id = database.create_playlist(folder_name, folder, unique_title=True)
                all_pls = database.get_all_playlists()
            siblings = [str(q) for q in Path(folder).iterdir()
                        if q.is_file() and q.suffix.lower() in config.SUPPORTED_EXTENSIONS]
            # the folder's other lessons as a folder read again (lessons removed from the course
            # stay out); the files that were opened are the user's own choice
            database.add_videos_to_playlist(p_id, siblings, keep_removed_out=True)
            database.add_videos_to_playlist(p_id, chosen)
            first_course = first_course or p_id

        self._populate_course_dropdown()
        idx = self.course_combo.findData(first_course)
        if idx >= 0:
            self.course_combo.setCurrentIndex(idx)
        self._load_active_course(first_course)
        target_norm = _norm(str(Path(files[0]).resolve()))
        vids = database.get_videos(first_course)
        matching = [v for v in vids if _norm(v['file_path']) == target_norm]
        if matching:
            self._play_video(matching[0], resume=True)
        elif vids:
            self._play_video(vids[0], resume=True)

    def _open_file_dialog(self):
        """Opens file picker to play any standalone video or audio file from computer."""
        files, _ = QFileDialog.getOpenFileNames(
            self, tr("Select Media File(s) to Play"), "", config.media_file_dialog_filter()
        )
        if files:
            self.open_paths(files)

    def _play_random_video(self):
        """Picks and plays a random video from the active course (great for flashcard-style review)."""
        playlist_id = self.course_combo.currentData()
        if not playlist_id:
            return
        # Only lessons whose files are here (it could pick a missing one: a "not found" message
        # instead of a lesson), preferably not completed (it used a fixed 90 %, not the lesson's
        # completed mark) and not the one already loaded
        videos = [v for v in database.get_videos(playlist_id) if os.path.isfile(v.get('file_path', ''))]
        if not videos:
            return
        import random
        unwatched = [v for v in videos if not v.get('is_completed') and v['id'] != self.playlist_widget.active_video_id]
        chosen = random.choice(unwatched if unwatched else videos)
        self._play_video(chosen, resume=True)

    def _import_folder_dialog(self):
        self.playlist_widget._on_scan_folder()
        self.grid_overview_widget.refresh_grid()

    def _add_files_dialog(self):
        self.playlist_widget._on_add_videos()
        self.grid_overview_widget.refresh_grid()

    def _play_video(self, video: dict, resume: bool = True):
        """Loads and plays the selected video or audio file with auto-resume."""
        if not video:
            return

        # Restore standard cursor immediately upon starting playback
        QApplication.restoreOverrideCursor()
        self.setCursor(Qt.CursorShape.ArrowCursor)

        fresh_vid = database.get_video_by_id(video['id']) or video
        file_path = fresh_vid.get('file_path', '')

        if not os.path.isfile(file_path):
            DarkMessageBox.warning(
                self, tr("Lesson File Not Found"),
                tr("This lesson's file is not available on this computer:\n{file_path}\n\nIf the course "
                   "folder moved (another drive, or data imported from Windows), open ⚙️ Manage → 📍 "
                   "Relocate Folder… and pick the folder where the videos are now. Progress and "
                   "notes are kept.").format(file_path=file_path)
            )
            return

        # The lesson that is already in the player (a double click sends a click first; the grid
        # a click and an activation): it plays on where it is. It used to be opened a second
        # time - a black picture, then a jump back to the saved place. "Play from beginning"
        # (resume=False), an ended lesson and the paused startup lesson still open it.
        current = self.player.current_video
        if (resume and current and current.get("id") == fresh_vid["id"]
                and current.get("file_path") == file_path and self._startup_lesson is None
                and not self.player.cueing and not self.player.has_ended()):
            self._switch_to_player_view()
            if not self.player.is_playing_or_starting():
                self.player.play()
            return

        # Settings → "Auto-resume playback from last position"
        resume = resume and database.get_bool_setting("auto_resume", True)
        if self._startup_lesson is not None:
            self._startup_lesson = None
            self.video_widget.reset_placeholder()

        self._switch_to_player_view()

        is_audio = Path(file_path).suffix.lower() in config.AUDIO_EXTENSIONS
        if is_audio:
            self.video_widget.set_audio_mode(True, fresh_vid.get('title', 'Audio Lesson'))
        else:
            self.video_widget.set_has_video(True)

        self.playlist_widget.set_active_video(fresh_vid['id'])
        self.notes_widget.set_video(fresh_vid['id'], fresh_vid.get('playlist_id'))
        self.smart_notes_workspace.set_active_video(fresh_vid['id'], fresh_vid.get('playlist_id'))
        
        # Load in VLC - the video surface must be bound BEFORE playback starts, otherwise
        # LibVLC opens its own separate window (e.g. when launched via "Open With").
        self._bind_vlc_window()
        self.player.load_video(fresh_vid, resume=resume, auto_play=True)
        self.setWindowTitle(tr("Study Media Player - {title}").format(title=fresh_vid['title']))
        self._reposition_controls_overlay()
        self._show_controls()
        if self.isFullScreen():
            self.fullscreen_timer.start(2500)
        else:
            self.fullscreen_timer.stop()

    # --- subtitles -------------------------------------------------------------------------
    def _open_subtitle_menu(self):
        """The CC button: the Subtitles menu, opening upwards from the button."""
        btn = self.controls_widget.subtitles_btn
        menu = QMenu(self)
        self.subtitles.fill_menu(menu, self)
        size = menu.sizeHint()
        menu.exec(btn.mapToGlobal(QPoint(btn.width() - size.width(), -size.height())))
        menu.deleteLater()

    def _show_subtitle_message(self, text: str):
        """Feedback over the video (V, Z, X, the menu); elsewhere it would cover a list."""
        if self.view_stack.currentIndex() == 0:
            self.quick_note.show_message(text, 0, tr("💬 Subtitles"))
            self._reposition_quick_note()

    def _reopen_current_lesson(self):
        """Opens the lesson again where it is (the subtitle characters are a media option, read
        when a lesson is opened). A paused lesson stays paused there."""
        video = self.player.current_video
        if not video:
            return
        was_playing = self.player.is_playing_or_starting()
        # load_video saves the position first (not for a lesson only opened and paused for the
        # user: its saved position is where it reopens) and resumes from it
        if was_playing:
            self.player.load_video(video, resume=True, auto_play=True)
        else:
            self.player.load_video(video, resume=True, auto_play=False, cue=True)

    def _play_next_video(self):
        next_v = self.playlist_widget.get_next_video()
        if next_v:
            self._play_video(next_v, resume=True)

    def _play_prev_video(self):
        prev_v = self.playlist_widget.get_prev_video()
        if prev_v:
            self._play_video(prev_v, resume=True)

    def _on_video_finished(self):
        """Called when video finishes. Handles autoplay next if enabled."""
        self.playlist_widget.refresh_list()
        self.grid_overview_widget.refresh_grid()
        
        if self.controls_widget._autoplay_enabled:
            next_v = self.playlist_widget.get_next_video()
            if next_v:
                self._play_video(next_v, resume=False)

    def _on_player_position_changed(self, current_ms: int, progress_pct: float):
        self.controls_widget.set_position(current_ms, progress_pct)
        self.notes_widget.set_current_time(current_ms)
        self.smart_notes_workspace.set_current_time(current_ms)

    def _on_player_state_changed(self, state: str):
        self._is_video_playing = (state == "Playing")
        if self._is_video_playing:
            self._capture_when_cued = False
        if self._is_video_playing and self._startup_lesson is not None:
            self._reveal_started_lesson()
        self.controls_widget.set_playing_state(self._is_video_playing)
        if self._screen_inhibitor is not None:
            self._screen_inhibitor.set_active(self._is_video_playing and not self.video_widget.is_audio_mode)
        if self.isFullScreen():
            if self._is_video_playing:
                self.fullscreen_timer.start(2500)
            else:
                self._reposition_controls_overlay()
                self._show_controls()
                self.fullscreen_timer.stop()
        else:
            self._reposition_controls_overlay()
            self._show_controls()
            self.fullscreen_timer.stop()

    def _toggle_sidebar(self):
        """Toggles the right-side Playlist Sidebar (P). From the grid or the Notes Hub it goes
        back to the player with the playlist shown (it used to hide a playlist that was on)."""
        if self.view_stack.currentIndex() != 0:
            self._switch_to_player_view()
            is_vis = True
        else:
            is_vis = not self.playlist_widget.isVisible()
        if is_vis and self.notes_widget.isVisible() and not self._side_panels_fit():
            self._set_notes_visible(False)       # too narrow for both: one side panel at a time
        self._set_playlist_visible(is_vis)
        QTimer.singleShot(20, self._reposition_controls_overlay)

    def _toggle_notes(self):
        """Toggles the Study Notes & Timestamped Bookmarks drawer (N); from the grid or the Notes
        Hub: back to the player with the drawer shown."""
        if self.view_stack.currentIndex() != 0:
            self._switch_to_player_view()
            is_vis = True
        else:
            is_vis = not self.notes_widget.isVisible()
        if is_vis and self.playlist_widget.isVisible() and not self._side_panels_fit():
            self._set_playlist_visible(False)    # too narrow for both: one side panel at a time
        self._set_notes_visible(is_vis)
        if is_vis:
            self.notes_widget.note_edit.setFocus()
        QTimer.singleShot(20, self._reposition_controls_overlay)

    def _close_notes_drawer(self):
        self._set_notes_visible(False)
        QTimer.singleShot(20, self._reposition_controls_overlay)

    def _set_notes_visible(self, visible: bool):
        self._set_panel_visible(self.notes_widget, visible)
        self.btn_notes_toggle.setChecked(visible)

    def _set_playlist_visible(self, visible: bool):
        self._set_panel_visible(self.playlist_widget, visible)
        self.btn_sidebar_toggle.setChecked(visible)

    def _set_panel_visible(self, panel: QWidget, visible: bool):
        """Shows or hides a side panel. A panel hidden while it had the keyboard focus gives it
        to the video: Qt passed it on to the next widget, the course menu, which then took the
        player's keys (Up/Down switched the course)."""
        had_focus = not visible and panel.isAncestorOf(QApplication.focusWidget())
        panel.setVisible(visible)
        if had_focus:
            self.video_widget.setFocus(Qt.FocusReason.OtherFocusReason)

    def _side_panels_fit(self) -> bool:
        """Room for the video column, the playlist and the notes drawer side by side. Below
        that (e.g. a window tiled to half a monitor) the drawer used to be cut off at the
        right edge of the window."""
        need = (self.left_col.minimumWidth() + self.playlist_widget.minimumWidth()
                + self.notes_widget.minimumWidth() + 2 * self.player_splitter.handleWidth())
        return self.width() >= need

    def _fit_side_panels(self):
        """The window became too narrow for both side panels: the playlist gives way to the
        notes drawer (P brings it back and closes the drawer)."""
        if (not self._fullscreen_layout and not self.playlist_widget.isHidden()
                and not self.notes_widget.isHidden() and not self._side_panels_fit()):
            self._set_playlist_visible(False)

    def _is_app_active(self) -> bool:
        """Returns True if MainWindow or any of its child/tool windows is visible and not minimized."""
        if not self.isVisible() or self.isMinimized():
            return False
        return True

    def _show_controls(self):
        """Shows the controls bar. In window mode (Windows, X11) the bar is a tool window of its
        own, which the desktop shows wherever it is, so it may only appear together with the
        player: not while the window is minimized or closing (a media key used to bring it up
        alone on the desktop), not over the grid or the Notes Hub, and not while the desktop is
        still animating the window back from the taskbar (it arrived before the window). In
        frame mode it is part of the window and simply shown."""
        bar = self.controls_widget
        if bar.isWindow() and (self._window_closed or self._restore_hold.isActive()
                               or self.view_stack.currentIndex() != 0
                               or not self.isVisible() or self.isMinimized()):
            return
        bar.show()

    def _reposition_controls_overlay(self):
        """Positions the controls overlay smoothly at the bottom of the video viewport."""
        if not hasattr(self, 'controls_widget') or not hasattr(self, 'video_widget'):
            return
        if self.view_stack.currentIndex() != 0 or not self.isVisible() or self.isMinimized():
            if self.controls_widget.isVisible():
                self.controls_widget.hide()
            if hasattr(self, 'quick_note') and self.quick_note.isVisible():
                self.quick_note.cancel()          # keeps what was typed for next time
            return
        self._reposition_quick_note()

        if not self.controls_widget.isWindow():
            # Frame mode: child of video_widget, pinned across its bottom edge (in fullscreen
            # the video fills the screen, so this is also the bottom of the monitor)
            vw = self.video_widget
            self.controls_widget.setGeometry(0, max(0, vw.height() - 78), vw.width(), 78)
            self.controls_widget.raise_()
            hide_ok = self.isFullScreen() and self.fullscreen_timer.isActive() and self._is_video_playing
            if not hide_ok and not self.controls_widget.isVisible() and vw.width() > 0:
                self._show_controls()
        elif self.isFullScreen():
            # Fullscreen: pinned across full bottom of monitor
            self.controls_widget.setGeometry(0, max(0, self.height() - 78), self.width(), 78)
            if not self.fullscreen_timer.isActive() or not self._is_video_playing:
                if not self.controls_widget.isVisible():
                    self._show_controls()
        else:
            # Windowed: pinned across bottom of video_widget
            if self.video_widget.isVisible() and self.video_widget.width() > 0:
                tl = self.video_widget.mapToGlobal(QPoint(0, max(0, self.video_widget.height() - 78)))
                self.controls_widget.setGeometry(tl.x(), tl.y(), self.video_widget.width(), 78)
                if not self.controls_widget.isVisible():
                    self._show_controls()
            else:
                if self.controls_widget.isVisible():
                    self.controls_widget.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'notes_widget'):
            self._fit_side_panels()
        self._reposition_controls_overlay()
        if self.isVisible():
            self._fit_timer.start()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._reposition_controls_overlay()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, 'top_bar'):
            if self.isFullScreen() and not self._fullscreen_layout:
                # fullscreen requested by the desktop rather than by F / F11
                self._was_maximized = bool(event.oldState() & Qt.WindowState.WindowMaximized)
            self._sync_layout_to_window_state()
            self._fit_timer.start()
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, 'controls_widget'):
            if self.isMinimized():
                self._restore_hold.stop()
            elif event.oldState() & Qt.WindowState.WindowMinimized and self.controls_widget.isWindow():
                # Back from the taskbar: the desktop animates the window, not the bar's own window
                delay = restore_animation_ms()
                if delay > 0:
                    self._restore_hold.start(delay)
        if event.type() in (QEvent.Type.WindowStateChange, QEvent.Type.ActivationChange):
            if self.isMinimized():
                if hasattr(self, 'controls_widget') and self.controls_widget.isVisible():
                    self.controls_widget.hide()
                if hasattr(self, 'quick_note') and self.quick_note.isVisible():
                    self.quick_note.cancel()
            else:
                if self.view_stack.currentIndex() == 0 and hasattr(self, 'video_widget'):
                    self._reposition_controls_overlay()

    def showEvent(self, event):
        super().showEvent(event)
        try:
            apply_dark_title_bar(self)
        except Exception:
            pass
        QTimer.singleShot(50, self._reposition_controls_overlay)
        handle = self.windowHandle()
        if handle is not None and not self._screen_signal_connected:
            # moved to another monitor (e.g. a smaller one): the window must still fit
            handle.screenChanged.connect(lambda _screen: self._fit_timer.start())
            self._screen_signal_connected = True
        self._fit_timer.start()

    def _title_bar_height(self) -> int:
        """Height of the window's title bar: known from the frame on Windows / X11; on Wayland
        Qt draws it itself and reports no frame, so a lower estimate is used."""
        top = self.geometry().y() - self.frameGeometry().y()
        if top <= 0 and QApplication.platformName().startswith("wayland"):
            return WAYLAND_TITLE_BAR
        return max(0, top)

    def _check_window_fits(self):
        """A normal window must fit its screen with its corners reachable. Repairs a window that
        is larger than the screen (e.g. moved to a smaller monitor) or that covers the whole
        screen without being maximized (Tiling Assistant restores the fullscreen size after a
        fullscreen window was tiled: its resize corners then lie outside the screen)."""
        if not self.isVisible() or self.windowState() & (Qt.WindowState.WindowMinimized
                                                         | Qt.WindowState.WindowMaximized
                                                         | Qt.WindowState.WindowFullScreen):
            return
        screen = self.screen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        title = self._title_bar_height()
        w, h = self.width(), self.height() + title
        too_wide = w > avail.width() + 2
        too_tall = h > avail.height() + 2
        covers = w >= avail.width() - 6 and h >= avail.height() - 6
        if not (too_wide or too_tall or covers):
            return
        target = default_window_size(avail)
        if covers:
            new_w, new_h = target.width(), target.height()
        else:
            new_w = target.width() if too_wide else self.width()
            new_h = target.height() if too_tall else self.height()
        if (new_w, new_h) == (self.width(), self.height()):
            return                               # a screen smaller than the minimum size
        import time
        now = time.monotonic()
        if now - self._last_fit_fix < 2.0:      # never fight the desktop in a loop
            return
        self._last_fit_fix = now
        print(f"[Window] {self.width()}x{self.height()} did not fit the screen "
              f"{avail.width()}x{avail.height()}: now {new_w}x{new_h}")
        self.resize(new_w, new_h)

    def _fit_window_to_screen(self):
        """View → Fit Window to Screen (Ctrl+0): normal size, fully visible on the current
        monitor - the way back if the window ever ends up too big or partly off the screen."""
        if self.isFullScreen() or self.isMaximized():
            self._was_maximized = False
            self.showNormal()
        screen = self.screen() or QApplication.primaryScreen()
        avail = screen.availableGeometry()
        self.resize(default_window_size(avail))
        if QApplication.platformName().startswith("wayland"):
            # Wayland lets no application place its own window: shown again, the desktop places
            # it like a newly opened one - fully on the screen
            self.hide()
            self.show()
        else:
            frame = self.frameGeometry()
            self.move(avail.x() + max(0, (avail.width() - frame.width()) // 2),
                      avail.y() + max(0, (avail.height() - frame.height()) // 2))
        self.raise_()
        self.activateWindow()

    def hideEvent(self, event):
        if hasattr(self, 'controls_widget'):
            self.controls_widget.hide()
        super().hideEvent(event)



    def _fit_header(self):
        """Shortens header labels, stage by stage, until everything (with the full course name)
        fits the header's width."""
        bar = self.top_bar
        lay = bar.layout()
        for widget, text in self._header_full_text.items():
            widget.setText(text)
        m = lay.contentsMargins()
        available = bar.width() - m.left() - m.right()

        def needed():
            total, count = 0, 0
            for i in range(lay.count()):
                item = lay.itemAt(i)
                w = item.widget()
                # isHidden, not isVisible: when the header reappears (e.g. after fullscreen)
                # this runs before its children are shown again
                if w is not None and w.isHidden():
                    continue
                if item.spacerItem() is not None:
                    total += item.spacerItem().sizeHint().width() if item.expandingDirections() == Qt.Orientation(0) else 0
                    continue
                total += item.sizeHint().width()
                count += 1
            return total + lay.spacing() * max(0, count - 1)

        for stage in self._header_stages:
            if needed() <= available:
                break
            for widget, short in stage:
                widget.setText(short)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "top_bar", None) and event.type() in (QEvent.Type.Resize,
                                                                     QEvent.Type.Show):
            self._fit_header()
        # 1. Global Application Media Key Interception (Headphones & Keyboards)
        if event.type() == QEvent.Type.KeyPress:
            if self._is_player_key_taken_by(watched, event):
                self.keyPressEvent(event)
                return True
            key = event.key()
            if key in (Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPlay, Qt.Key.Key_MediaPause,
                       Qt.Key.Key_MediaStop, Qt.Key.Key_Play, Qt.Key.Key_Pause, Qt.Key.Key_Stop):
                if hasattr(self, 'player'):
                    self.player.toggle_play_pause()
                return True
            elif key == Qt.Key.Key_MediaNext:
                if hasattr(self, '_play_next_video'):
                    self._play_next_video()
                return True
            elif key == Qt.Key.Key_MediaPrevious:
                if hasattr(self, '_play_prev_video'):
                    self._play_prev_video()
                return True

        # 2. Mouse Activity for Fullscreen Controls
        video_w = getattr(self, 'video_widget', None)
        left_c = getattr(self, 'left_col', None)
        ctrl_w = getattr(self, 'controls_widget', None)

        if watched is not None and watched in (left_c, video_w, ctrl_w, self):
            if event.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
                self._on_video_mouse_activity()
        return super().eventFilter(watched, event)

    # The player's keys that are not menu shortcuts. A list, menu button, slider or button with the
    # keyboard focus took them for itself: after a click on a lesson the playlist jumped to a
    # lesson starting with "K", "M" or "F", the course menu switched courses with Up/Down, the
    # volume slider moved with the arrow keys (found 2026-12-13). Text fields keep them.
    _PLAYER_KEYS = (Qt.Key.Key_K, Qt.Key.Key_M, Qt.Key.Key_F, Qt.Key.Key_Left, Qt.Key.Key_Right,
                    Qt.Key.Key_Up, Qt.Key.Key_Down)
    _ARROW_KEYS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)

    def _is_player_key_taken_by(self, watched, event) -> bool:
        """A player key about to go to a widget of this window that would use it itself."""
        if event.key() not in self._PLAYER_KEYS:
            return False
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        if not isinstance(watched, (QAbstractItemView, QComboBox, QAbstractSlider, QAbstractButton)):
            return False
        if watched.window() not in (self, getattr(self, "controls_widget", None)):
            return False                         # dialogs and menus keep their keys
        if event.key() in self._ARROW_KEYS and self.view_stack.currentIndex() != 0:
            return False                         # the grid and the Notes Hub scroll with them
        return True

    def mouseMoveEvent(self, event):
        self._on_video_mouse_activity()
        super().mouseMoveEvent(event)

    def _on_video_mouse_activity(self):
        """Restores cursor and wakes up controls in fullscreen on mouse movement without any flashing."""
        if self.cursor().shape() != Qt.CursorShape.ArrowCursor:
            self.setCursor(Qt.CursorShape.ArrowCursor)

        if self.view_stack.currentIndex() == 0 and self._is_app_active():
            if self.isFullScreen():
                if not self.controls_widget.isVisible():
                    self._reposition_controls_overlay()
                    self._show_controls()
                is_playing = getattr(self, '_is_video_playing', False) or (hasattr(self, 'player') and self.player.is_playing())
                if is_playing:
                    self.fullscreen_timer.start(2500)
            else:
                self.fullscreen_timer.stop()
                if not self.controls_widget.isVisible():
                    self._reposition_controls_overlay()
                    self._show_controls()

    def _on_fullscreen_timeout(self):
        """Fires when user has been idle for 2.5 seconds during playback in fullscreen."""
        if not self.isFullScreen():
            return
        # Settings → "Auto-hide playback controls in Fullscreen"
        if not database.get_bool_setting("fullscreen_autohide_controls", True):
            return

        # Do not hide if the user is actively hovering over or interacting with controls
        if hasattr(self, 'controls_widget') and self.controls_widget.isVisible():
            ctrl = self.controls_widget
            hovered = ctrl.underMouse() or ctrl.rect().contains(ctrl.mapFromGlobal(QCursor.pos()))
            panel = getattr(ctrl.speed_btn, 'panel', None)
            if panel is not None and panel.isVisible():
                hovered = True                    # the speed panel is open: keep the bar
            if hovered or getattr(ctrl, '_is_seeking', False):
                self.fullscreen_timer.start(2000)
                return

        # Only autohide in fullscreen if video is actively playing
        is_playing = getattr(self, '_is_video_playing', False) or (hasattr(self, 'player') and self.player.is_playing())
        if is_playing:
            self.controls_widget.hide()
            self.setCursor(Qt.CursorShape.BlankCursor)

    def _toggle_fullscreen(self):
        """Toggles fullscreen video playback with F11 / F / Double-Click / Escape. The layout
        change itself follows the window state (changeEvent → _sync_layout_to_window_state), so
        it is also right when the desktop enters or leaves fullscreen on its own."""
        if self.isFullScreen():
            if getattr(self, '_was_maximized', False):
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        self._sync_layout_to_window_state()

    def _sync_layout_to_window_state(self):
        if self.isFullScreen() != self._fullscreen_layout:
            self._apply_fullscreen_layout(self.isFullScreen())

    def _apply_fullscreen_layout(self, fullscreen: bool):
        """Fullscreen layout: only the video and its controls (menus, header, playlist and notes
        hidden); normal layout: everything back as the toggles say."""
        self._fullscreen_layout = fullscreen
        if fullscreen:
            self.menuBar().setVisible(False)
            self.top_bar.setVisible(False)
            self.playlist_widget.setVisible(False)
            self.notes_widget.setVisible(False)
            is_playing = getattr(self, '_is_video_playing', False) or (hasattr(self, 'player') and self.player.is_playing())
            if is_playing:
                self.fullscreen_timer.start(2500)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.menuBar().setVisible(True)
            self.top_bar.setVisible(True)
            self.playlist_widget.setVisible(self.btn_sidebar_toggle.isChecked())
            self.notes_widget.setVisible(self.btn_notes_toggle.isChecked())
            self.fullscreen_timer.stop()
            self._fit_side_panels()
        QTimer.singleShot(50, self._reposition_controls_overlay)

    def _switch_to_player_view(self):
        """Switches display to Video Player + Playlist view."""
        self.view_stack.setCurrentIndex(0)
        self.btn_player_view.setChecked(True)
        self.btn_notes_workspace.setChecked(False)
        self.btn_grid_view.setChecked(False)
        self.playlist_widget.refresh_list()
        self._reposition_controls_overlay()
        self._show_controls()
        if hasattr(self, 'notes_widget') and getattr(self.notes_widget, 'active_tab_idx', 0) == 2:
            self.notes_widget._reload_course_note()

    def _switch_to_grid_view(self):
        """Switches display to Full-Screen Course Grid Overview."""
        self.view_stack.setCurrentIndex(1)
        self.btn_grid_view.setChecked(True)
        self.btn_player_view.setChecked(False)
        self.btn_notes_workspace.setChecked(False)
        self.controls_widget.hide()
        self._close_quick_note()
        self.grid_overview_widget.refresh_grid()

    def _switch_to_notes_workspace(self):
        """Switches display to Full Smart Notes Workspace."""
        p_id = getattr(self.playlist_widget, 'current_playlist_id', None) or self.course_combo.currentData()
        v_id = getattr(self.playlist_widget, 'active_video_id', None)
        self.view_stack.setCurrentIndex(2)
        if p_id or v_id:
            self.smart_notes_workspace.set_active_video(v_id, p_id)
        else:
            self.smart_notes_workspace.refresh_notes()
            self.smart_notes_workspace._reload_course_notebook()
        self.btn_notes_workspace.setChecked(True)
        self.btn_player_view.setChecked(False)
        self.btn_grid_view.setChecked(False)
        self.controls_widget.hide()
        self._close_quick_note()

    def _on_capture_snapshot(self):
        """Captures a high-res slide frame from video and loads it into note composers."""
        v_id = self.playlist_widget.active_video_id
        current = self.player.current_video
        if not v_id or not current:
            self._snapshot_unavailable(tr("Open a lesson first: Alt+S captures the picture of the lesson in the player."))
            return
        if Path(current.get("file_path", "")).suffix.lower() in config.AUDIO_EXTENSIONS:
            self._snapshot_unavailable(tr("This is an audio lesson: there is no picture to capture."))
            return
        if self.player.cueing:
            self._capture_when_cued = True       # the lesson is opening: capture once it is paused
            return
        cur_pos = self.player.get_time()
        snap_path = self.player.capture_snapshot(v_id, cur_pos)
        if not snap_path:
            self._snapshot_unavailable(tr("No picture to capture yet: press Space to start the lesson, then Alt+S."))
            return
        if self._startup_card_over_loaded_lesson():
            self._reveal_started_lesson()        # show the paused frame that was captured
        self.smart_notes_workspace.set_staged_snapshot(snap_path)
        self.notes_widget.set_staged_snapshot(snap_path)
        if not self.notes_widget.isVisible() and self.view_stack.currentIndex() == 0:
            self._toggle_notes()

    @staticmethod
    def _mirror_staged_snapshot(view, path):
        """The other composer follows: the slide saved with a note or removed there is not
        waiting here any more; an annotated one shows its new picture."""
        if path:
            view.set_staged_snapshot(path)
        else:
            view._clear_staged_snapshot()

    def _on_player_cue_finished(self):
        if self._capture_when_cued:
            self._capture_when_cued = False
            self._on_capture_snapshot()

    def _snapshot_unavailable(self, message: str):
        """Alt+S / Snap Slide could not capture: say why instead of doing nothing."""
        if self.view_stack.currentIndex() == 0:
            self.quick_note.show_message(message, 0, tr("📸 Snap slide"))
            self._reposition_quick_note()
        else:
            DarkMessageBox.information(self, tr("Snap Slide"), message)

    def _on_add_snapshot_to_note(self, note_id: int):
        """"+ Slide" on a note card: the picture of the lesson in the player is added to the note.
        A note of another lesson (the Hub's course timeline lists them all) is asked about first -
        it used to get the other lesson's picture without a word - and when there is no picture,
        it says why (it did nothing)."""
        note = database.get_note_by_id(note_id)
        current = self.player.current_video
        if not note:
            return
        if not current or not self.playlist_widget.active_video_id:
            self._snapshot_unavailable(tr("Open a lesson first: + Slide adds the picture of the lesson in the player."))
            return
        if Path(current.get("file_path", "")).suffix.lower() in config.AUDIO_EXTENSIONS:
            self._snapshot_unavailable(tr("This is an audio lesson: there is no picture to capture."))
            return
        if note.get("video_id") != current.get("id"):
            lesson = database.get_video_by_id(note.get("video_id")) or {}
            if DarkMessageBox.question(
                    self, tr("Add Slide"),
                    tr("The picture in the player is from “{playing}”, but this note belongs to "
                       "“{lesson}”.\n\nAdd that picture to this note anyway?").format(
                        playing=current.get("title", ""), lesson=lesson.get("title", ""))
                    ) != DarkMessageBox.StandardButton.Yes:
                return
        cur_pos = self.player.get_time()
        snap_path = self.player.capture_snapshot(current["id"], cur_pos)
        if not snap_path:
            self._snapshot_unavailable(tr("No picture to capture yet: press Space to start the lesson, then + Slide."))
            return
        if self._startup_card_over_loaded_lesson():
            self._reveal_started_lesson()
        database.add_snapshot_to_note(note_id, snap_path)
        self.notes_widget.refresh_notes()
        self.smart_notes_workspace.refresh_notes()
        if not self.notes_widget.isVisible() and self.view_stack.currentIndex() == 0:
            self._toggle_notes()

    def _on_notes_play_video(self, video_id: int, timestamp_ms: int):
        """Plays the requested video from smart notes and seeks to bookmark timestamp."""
        v = database.get_video_by_id(video_id)
        if v:
            self._switch_to_player_view()
            current = self.player.current_video
            if current and current.get("id") == video_id and os.path.isfile(v.get("file_path", "")):
                # The lesson in the player: a jump. It used to be opened again: the picture went
                # black, the lesson showed its beginning, then jumped to the note.
                self.player.seek_to_ms(timestamp_ms)
                self.player.play()
                return
            self._play_video(v, resume=False)
            # The jump belongs to this lesson only: if its file was missing (the lesson playing
            # before kept going) or another lesson starts within the delay, nothing jumps
            loaded = self.player.current_video
            if loaded and loaded.get("id") == video_id:
                QTimer.singleShot(350, lambda: self.player.current_video is loaded
                                  and self.player.seek_to_ms(timestamp_ms))

    # --- Quick notes (keys 1-9) -------------------------------------------------------------
    def _quick_note_course(self):
        current = self.player.current_video or self._startup_lesson or {}
        return current.get("playlist_id") or self.course_combo.currentData()

    def open_quick_note(self, index: int):
        """Key `index`: quick note into notebook `index` of the course being watched."""
        if self.view_stack.currentIndex() != 0:
            return
        pid = self._quick_note_course()
        playlist = database.get_playlist(pid) if pid else None
        if not playlist:
            return
        books = database.get_notebooks(pid)
        if index <= len(books):
            self.quick_note.open_notebook(pid, books[index - 1], index, playlist["title"])
        elif index == len(books) + 1:
            self.quick_note.open_create(pid, index, playlist["title"])
        else:
            n = len(books)
            self.quick_note.show_message(
                tr("There is no notebook {index} - this course has {n}. Press {value} to create the "
                   "next one.").format(index=index, n=n, value=n + 1))
        self._reposition_quick_note()

    def _reposition_quick_note(self):
        bar = getattr(self, 'quick_note', None)
        if bar is None or not bar.isVisible():
            return
        vw = self.video_widget
        if not bar.floating:
            bar.place(vw.rect())
        else:
            bar.place(QRect(vw.mapToGlobal(QPoint(0, 0)), vw.size()))

    def _close_quick_note(self):
        """Leaving the player for the grid or the Notes Hub: the quick-note bar closes (keeping
        what was typed). In window mode (Windows, X11) it is a window of its own and stayed on
        top of the grid / Hub."""
        bar = getattr(self, "quick_note", None)
        if bar is not None and not bar.isHidden():    # (frame mode: hidden with the page)
            bar.cancel()

    def _on_quick_note_closed(self):
        """Back to watching: keyboard shortcuts (Space, J, L, ...) reach the player again."""
        if self.quick_note.floating:
            self.activateWindow()
        self.video_widget.setFocus(Qt.FocusReason.OtherFocusReason)

    def _toggle_view_mode(self):
        """G: the course grid; pressed in the grid, back to the player."""
        if self.view_stack.currentIndex() == 1:
            self._switch_to_player_view()
        else:
            self._switch_to_grid_view()

    def _toggle_notes_workspace(self):
        """W: the Notes Hub; pressed in the Hub, back to the player (as F1 says)."""
        if self.view_stack.currentIndex() == 2:
            self._switch_to_player_view()
        else:
            self._switch_to_notes_workspace()

    def keyPressEvent(self, event: QKeyEvent):
        """Global Study Keyboard Shortcuts & Media Key Handlers."""
        key = event.key()
        
        # Space, K, Media Play/Pause, Headphone buttons, Stop toggle
        if key in (Qt.Key.Key_Space, Qt.Key.Key_K, 
                   Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPlay, Qt.Key.Key_MediaPause, 
                   Qt.Key.Key_MediaStop, Qt.Key.Key_Play, Qt.Key.Key_Pause, Qt.Key.Key_Stop):
            self.player.toggle_play_pause()
            event.accept()
            return
            
        elif key == Qt.Key.Key_MediaNext:
            self._play_next_video()
            event.accept()
            return

        elif key == Qt.Key.Key_MediaPrevious:
            self._play_prev_video()
            event.accept()
            return
            
        # Left Arrow: Seek -5s
        elif key == Qt.Key.Key_Left:
            self.player.seek_relative(-5)
            event.accept()
            return
            
        # Right Arrow: Seek +5s
        elif key == Qt.Key.Key_Right:
            self.player.seek_relative(5)
            event.accept()
            return
            
        # J / L: Seek by the configured skip step (default 10s)
        elif key == Qt.Key.Key_J:
            self.player.seek_relative(-self._skip_seconds())
            event.accept()
            return
        elif key == Qt.Key.Key_L:
            self.player.seek_relative(self._skip_seconds())
            event.accept()
            return
            
        # Up / Down: Volume
        elif key == Qt.Key.Key_Up:
            cur_vol = self.controls_widget.volume_slider.value()
            self.player.set_volume(cur_vol + 5)
            event.accept()
            return
        elif key == Qt.Key.Key_Down:
            cur_vol = self.controls_widget.volume_slider.value()
            self.player.set_volume(cur_vol - 5)
            event.accept()
            return
            
        # [ / ]: Fine-grained speed control (0.10x increments)
        elif key == Qt.Key.Key_BracketRight:
            self._step_speed(+0.10)
            event.accept()
            return
        elif key == Qt.Key.Key_BracketLeft:
            self._step_speed(-0.10)
            event.accept()
            return
        # > / <: quarter steps; =: normal speed (fallbacks for the menu shortcuts, e.g. in
        # fullscreen where the menu bar is hidden)
        elif key == Qt.Key.Key_Greater:
            self._step_speed(+0.25)
            event.accept()
            return
        elif key == Qt.Key.Key_Less:
            self._step_speed(-0.25)
            event.accept()
            return
        elif key == Qt.Key.Key_Equal:
            self._set_speed(1.0)
            event.accept()
            return
        # Ctrl+0: window back on screen (fallback for the menu shortcut in fullscreen)
        elif key == Qt.Key.Key_0 and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._fit_window_to_screen()
            event.accept()
            return

        # M: Mute
        elif key == Qt.Key.Key_M:
            self.player.toggle_mute()
            event.accept()
            return
            
        # F / F11 / Escape: Fullscreen Toggle
        elif key in (Qt.Key.Key_F, Qt.Key.Key_F11):
            self._toggle_fullscreen()
            event.accept()
            return
        elif key == Qt.Key.Key_Escape and self.isFullScreen():
            self._toggle_fullscreen()
            event.accept()
            return
            
        # P / N / W (the menu's actions handle them; these only run without a modifier, so a
        # Shift+N that reaches this point never opens the notes drawer)
        elif key == Qt.Key.Key_P and not event.modifiers():
            self._toggle_sidebar()
            event.accept()
            return
        elif key == Qt.Key.Key_N and not event.modifiers():
            self._toggle_notes()
            event.accept()
            return
        elif key == Qt.Key.Key_W and not event.modifiers():
            self._toggle_notes_workspace()
            event.accept()
            return

        # Alt+S: Capture Slide Snapshot
        elif (event.modifiers() & Qt.KeyboardModifier.AltModifier) and key == Qt.Key.Key_S:
            self._on_capture_snapshot()
            event.accept()
            return

        super().keyPressEvent(event)

    def _show_shortcuts(self):
        from ui.help_dialogs import ShortcutsDialog
        ShortcutsDialog(self).exec()

    def _show_about(self):
        from ui.help_dialogs import AboutDialog
        AboutDialog(self).exec()

    def _open_settings_dialog(self):
        """Opens Preferences & Study Settings modal dialog."""
        dlg = SettingsDialog(self, backup_scheduler=self.offsite_backup)
        dlg.settings_saved.connect(self._on_settings_saved)
        dlg.restore_starting.connect(self._before_restore)
        dlg.exec()

    def activate_from_other_launch(self, paths: list, activation_token: str = ""):
        """Another launch found this copy running (single_instance.py): come to the front and
        open what it was given. The token is the desktop's permission to take the focus."""
        if activation_token:
            os.environ["XDG_ACTIVATION_TOKEN"] = activation_token   # read by Qt's Wayland plugin
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        existing = [p for p in paths if os.path.exists(p)]
        if existing:
            self.open_paths(existing)

    def _on_offsite_backup_overdue(self, message: str):
        """Copies have failed for three intervals: say so once, without pausing playback."""
        last = database.get_offsite_backup_status()["last_ok"]
        first = (tr("The second copy of your library has not been updated since {date}.").format(
                     date=format_date(last)) if last
                 else tr("The second copy of your library has not been made yet."))
        box = DarkMessageBox(
            self, tr("Backup Copy Not Updated"),
            first + "\n\n" + message + "\n\n" +
            tr("Connect the drive, or choose another folder in Settings > Data Safety."),
            icon_type="warning")
        box.setModal(False)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.show()

    def _on_settings_saved(self):
        """Refreshes UI according to updated settings."""
        # Autoplay and the skip step take effect at once, not after a restart (the controls bar
        # keeps its own copy of the autoplay choice, used when a lesson ends)
        self.controls_widget.set_autoplay_enabled(database.get_bool_setting("autoplay_next", True))
        self.controls_widget.set_skip_seconds(self._skip_seconds())
        # Lesson progress is recalculated by the Settings dialog, only when the progress rules
        # changed and after asking (SettingsDialog._save_settings)
        self.playlist_widget.refresh_list()
        self.grid_overview_widget.refresh_grid()

    def closeEvent(self, event):
        """Graceful shutdown: saves notes & progress, releases VLC, hotkeys and threads."""
        self._window_closed = True
        try:
            self.notes_widget.flush_pending_saves()
            self.smart_notes_workspace.flush_pending_saves()
        except Exception as e:
            print(f"[Shutdown Warning] Could not flush notebook edits: {e}")
        if self._speed_save_timer.isActive():
            self._speed_save_timer.stop()
            self._save_speed_setting()
        from ui import image_cache
        image_cache.shutdown()                   # no thumbnail decode runs past the window
        if self._mpris is not None:
            self._mpris.shutdown()
            self._mpris = None
        if sys.platform == "win32":
            if hasattr(self, '_media_hotkeys_registered'):
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    hwnd = int(self.winId())
                    for hk_id in self._media_hotkeys_registered:
                        user32.UnregisterHotKey(hwnd, hk_id)
                except Exception:
                    pass
        if hasattr(self, 'controls_widget'):
            self.controls_widget.close()
        if hasattr(self, 'quick_note'):
            self.quick_note.close()
        if not getattr(self, '_player_released', False):
            self._player_released = True
            self.player.shutdown()
        self.thumb_worker.stop()
        self.offsite_backup.shutdown()
        # The application-wide filter (media keys) must not outlive this window: during Qt's
        # teardown it would deliver events to a half-destroyed MainWindow (segfault at exit).
        app_inst = QApplication.instance()
        if app_inst:
            app_inst.removeEventFilter(self)
            if getattr(self, '_native_media_filter', None) is not None:
                app_inst.removeNativeEventFilter(self._native_media_filter)
        event.accept()
