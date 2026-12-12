import time

from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QRectF
from PyQt6.QtGui import QPainter, QColor, QMouseEvent

from vlc_player import VideoFrameSink, frame_output_wanted
from i18n import tr, tr_later


class VideoWidget(QFrame):
    """
    Video surface for LibVLC, in one of two modes:
    - window mode (Windows, X11): LibVLC draws into this widget's native window (HWND / XID);
    - frame mode (native Wayland, offscreen): LibVLC decodes into `frame_sink` and this widget
      paints the frames, so overlays are ordinary child widgets and the UI stays sharp at
      fractional display scales.
    Also provides mouse gestures (click-to-toggle, double-click-fullscreen) and the idle placeholder.
    """
    clicked = pyqtSignal()
    double_clicked = pyqtSignal()
    mouse_moved = pyqtSignal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("videoContainer")
        self.setStyleSheet("background-color: #0A0A0C; border: none; border-radius: 0px;")
        
        # Optimize for video rendering and zero-flicker dragging
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        
        # State
        self.has_active_video = False
        self.is_audio_mode = False
        self.audio_title = ""

        self.frame_sink = VideoFrameSink(self) if frame_output_wanted() else None
        # Frame mode paints at most once per display refresh: at 3-4x speed LibVLC delivers
        # 90-120 frames/s, more than a 60 Hz screen can show, and painting each one took up to
        # half of the UI thread (measured 2026-11-29). The newest frame is always the one shown.
        self._next_paint_at = 0.0
        self._paint_timer = QTimer(self)
        self._paint_timer.setSingleShot(True)
        self._paint_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._paint_timer.timeout.connect(self._update_picture)
        self.frames_painted = 0
        # Where the last frame was drawn (widget pixels). A new frame repaints only that
        # rectangle: repainting the whole widget also repainted the controls bar and its buttons
        # for every frame, although they had not changed (14.7 widget paints per frame against
        # 1.7, measured 2026-12-10; on GitHub's Intel Mac, where painting widgets is slow, that
        # held playback at 18 frames per second).
        self._picture_rect = None
        if self.frame_sink is not None:
            self.frame_sink.frame_ready.connect(self._on_frame_ready)
        
        # Single click vs Double click debouncing timer (synced with OS double-click speed)
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._emit_single_click)
        
        # Placeholder Overlay
        self._init_placeholder()

    def _emit_single_click(self):
        self.clicked.emit()

    def _init_placeholder(self):
        self.layout = QVBoxLayout(self)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.placeholder_widget = QWidget(self)
        ph_layout = QVBoxLayout(self.placeholder_widget)
        ph_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ph_layout.setSpacing(10)
        
        self.logo_label = QLabel(self.DEFAULT_HEADLINE)
        self.logo_label.setTextFormat(Qt.TextFormat.PlainText)
        self.logo_label.setStyleSheet("font-size: 20px; font-weight: 600; color: #F59E0B;")
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        self.hint_label = QLabel(tr(self.DEFAULT_HINT))
        self.hint_label.setTextFormat(Qt.TextFormat.PlainText)
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("font-size: 13px; color: #8B949E;")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        
        # Lesson title of the "Continue where you left off" card (hidden otherwise)
        self.lesson_label = QLabel()
        self.lesson_label.setTextFormat(Qt.TextFormat.PlainText)
        self.lesson_label.setWordWrap(True)
        self.lesson_label.setMaximumWidth(560)
        self.lesson_label.setStyleSheet("font-size: 15px; font-weight: 600; color: #F0F6FC;")
        self.lesson_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lesson_label.setVisible(False)

        ph_layout.addWidget(self.logo_label)
        ph_layout.addWidget(self.lesson_label, alignment=Qt.AlignmentFlag.AlignHCenter)
        ph_layout.addWidget(self.hint_label)
        
        self.layout.addWidget(self.placeholder_widget)

        # Audio Playing Badge Overlay
        self.audio_widget = QWidget(self)
        aud_layout = QVBoxLayout(self.audio_widget)
        aud_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        aud_layout.setSpacing(12)

        self.audio_icon_lbl = QLabel("🎧 🦉")
        self.audio_icon_lbl.setStyleSheet("font-size: 42px; color: #F59E0B;")
        self.audio_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.audio_title_lbl = QLabel(tr("Audio Lesson"))
        self.audio_title_lbl.setTextFormat(Qt.TextFormat.PlainText)   # lesson titles are file names
        self.audio_title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #FFFFFF;")
        self.audio_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.audio_sub_lbl = QLabel(tr("High-Fidelity Audio Playback • Study Mode Active"))
        self.audio_sub_lbl.setStyleSheet("font-size: 12px; color: #888888;")
        self.audio_sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        aud_layout.addWidget(self.audio_icon_lbl)
        aud_layout.addWidget(self.audio_title_lbl)
        aud_layout.addWidget(self.audio_sub_lbl)

        self.layout.addWidget(self.audio_widget)
        self.audio_widget.setVisible(False)

    @property
    def uses_frame_output(self) -> bool:
        return self.frame_sink is not None

    def _on_frame_ready(self):
        self.frame_sink.acknowledge()
        if not self.has_active_video or self.is_audio_mode or self._paint_timer.isActive():
            return                       # a paint is already due; it will show this frame
        wait = self._next_paint_at - time.monotonic()
        if wait <= 0:
            self._update_picture()
        else:
            self._paint_timer.start(max(1, int(wait * 1000)))

    def _update_picture(self):
        """Schedules the paint of a new frame: only the picture's rectangle while it keeps its
        place and size; the whole widget otherwise (first frame, new video shape or widget size),
        so the black bars around the picture are drawn again too."""
        target = self.frame_sink.frame_rect(QRectF(self.rect()))
        if target is not None and target.toAlignedRect() == self._picture_rect:
            self.update(self._picture_rect)
        else:
            self.update()

    def _paint_interval(self) -> float:
        screen = self.screen()
        hz = screen.refreshRate() if screen is not None else 60.0
        if not 20.0 <= hz <= 500.0:
            hz = 60.0
        return 0.9 / hz                   # a little under one refresh: never miss a refresh slot

    def paintEvent(self, event):
        drawn = None
        if not self.has_active_video or self.is_audio_mode:
            painter = QPainter(self)
            painter.fillRect(event.rect(), QColor("#0A0A0C"))
            painter.end()
        elif self.frame_sink is not None:
            painter = QPainter(self)
            painter.fillRect(event.rect(), QColor("#000000"))
            target = self.frame_sink.paint(painter, QRectF(self.rect()))
            painter.end()
            if target is not None:
                self.frames_painted += 1
                self._next_paint_at = time.monotonic() + self._paint_interval()
                drawn = target.toAlignedRect()
        previous, self._picture_rect = self._picture_rect, drawn
        # The picture moved or changed size during a partial repaint (a new video's shape
        # arrived in between): parts of the old or new picture may lie outside what was just
        # repainted, so everything is repainted once.
        if drawn is not None and drawn != previous:
            changed = drawn if previous is None else drawn | previous
            if not event.rect().contains(changed):
                self.update()

    DEFAULT_HEADLINE = "🦉 Study Media Player"
    DEFAULT_HINT = tr_later("Select a lecture or audio lesson to begin studying")

    def show_continue_card(self, title: str, detail: str, headline: str = ""):
        """The idle placeholder as a "Continue" card: lesson title plus where it continues."""
        self.has_active_video = False
        self.is_audio_mode = False
        self.audio_widget.setVisible(False)
        self.logo_label.setText(headline or tr("▶ Continue where you left off"))
        self.lesson_label.setText(title)
        self.lesson_label.setVisible(True)
        self.hint_label.setText(detail)
        self.placeholder_widget.setVisible(True)
        self.update()

    def reset_placeholder(self):
        self.logo_label.setText(self.DEFAULT_HEADLINE)
        self.lesson_label.setVisible(False)
        self.lesson_label.clear()
        self.hint_label.setText(tr(self.DEFAULT_HINT))

    def set_has_video(self, has_video: bool):
        self.has_active_video = has_video
        self.is_audio_mode = False
        self.placeholder_widget.setVisible(not has_video)
        self.audio_widget.setVisible(False)
        self.update()

    def set_audio_mode(self, is_audio: bool, title: str = ""):
        self.is_audio_mode = is_audio
        self.has_active_video = is_audio
        self.audio_title = title
        self.placeholder_widget.setVisible(not is_audio)
        self.audio_widget.setVisible(is_audio)
        if is_audio:
            self.audio_title_lbl.setText(title or tr("Audio Lesson"))
        self.update()

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            # A single click acts after 280 ms, so a double click can cancel it
            self._click_timer.setInterval(280)
            self._click_timer.start()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            # Cancel any pending single-click play/pause so double-clicking never stops playback
            self._click_timer.stop()
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        self.mouse_moved.emit()
        super().mouseMoveEvent(event)
