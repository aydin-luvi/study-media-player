from PyQt6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QPushButton, QLabel, QSlider
from PyQt6.QtCore import Qt, pyqtSignal, QRectF, QPointF
from PyQt6.QtGui import (
    QIcon, QPixmap, QPainter, QColor, QPolygonF, QBrush, QPen, QLinearGradient, QFont
)
from config import format_time
from ui.speed_control import SpeedButton
from i18n import tr

def _create_play_icon(size: int = 40, color: str = '#FFFFFF') -> QIcon:
    """Generates crisp vector play triangle icon."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    poly = QPolygonF([
        QPointF(size * 0.38, size * 0.26),
        QPointF(size * 0.72, size * 0.50),
        QPointF(size * 0.38, size * 0.74)
    ])
    p.drawPolygon(poly)
    p.end()
    return QIcon(pix)

def _create_pause_icon(size: int = 40, color: str = '#FFFFFF') -> QIcon:
    """Generates crisp vector double pause bar icon."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    bw = size * 0.12
    bh = size * 0.44
    y = (size - bh) / 2.0
    p.drawRoundedRect(QRectF(size * 0.31, y, bw, bh), 2.0, 2.0)
    p.drawRoundedRect(QRectF(size * 0.57, y, bw, bh), 2.0, 2.0)
    p.end()
    return QIcon(pix)

class ClickableSlider(QSlider):
    """
    Seek bar drawn with anti-aliased vector shapes.
    Draws smooth red progress line, 60fps hardware-rendered hover timestamp pill, and dynamic knob.
    """
    seek_started = pyqtSignal()
    seek_progress = pyqtSignal(int)   # 0 - 1000
    seek_finished = pyqtSignal(int)   # 0 - 1000

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setRange(0, 1000)
        self.setValue(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self._is_dragging = False
        self._is_hovered = False
        self._hover_x = -1
        self._hover_time_str = ""
        self._duration_ms = 0

    def set_duration_ms(self, dur_ms: int):
        self._duration_ms = dur_ms

    def enterEvent(self, event):
        self._is_hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._is_hovered = False
        self._hover_x = -1
        self._hover_time_str = ""
        self.update()
        super().leaveEvent(event)

    def _val_from_mouse_x(self, x: int) -> int:
        w = max(1, self.width())
        x_clamped = max(0, min(w, x))
        ratio = x_clamped / float(w)
        return int(self.minimum() + ratio * (self.maximum() - self.minimum()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = True
            self._hover_x = int(event.position().x())
            val = self._val_from_mouse_x(self._hover_x)
            self.setValue(val)
            self.seek_started.emit()
            self.seek_progress.emit(val)
            if self._duration_ms > 0:
                ratio = val / float(max(1, self.maximum()))
                ms = int(ratio * self._duration_ms)
                self._hover_time_str = format_time(ms)
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._hover_x = int(event.position().x())
        if self._duration_ms > 0:
            val = self._val_from_mouse_x(self._hover_x)
            ratio = val / float(max(1, self.maximum()))
            ms = int(ratio * self._duration_ms)
            self._hover_time_str = format_time(ms)
        else:
            self._hover_time_str = ""

        if self._is_dragging:
            val = self._val_from_mouse_x(self._hover_x)
            self.setValue(val)
            self.seek_progress.emit(val)

        self.update()
        if not self._is_dragging:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._is_dragging and event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = False
            self._hover_x = int(event.position().x())
            val = self._val_from_mouse_x(self._hover_x)
            self.setValue(val)
            self.seek_finished.emit(val)
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if w <= 0 or h <= 0:
            return

        val = self.value()
        max_val = max(1, self.maximum())
        ratio = max(0.0, min(1.0, val / float(max_val)))

        is_active = (self._is_hovered or self._is_dragging)
        bar_h = 5.0 if is_active else 3.5
        handle_radius = 6.5 if is_active else 0.0
        
        # Center bar with at least 3px margin from bottom so knob is NEVER clipped
        bar_y = h - 3.0 - (handle_radius if is_active else 4.0) - (bar_h / 2.0)

        # 1. Background Track (Semi-transparent white/grey)
        painter.setBrush(QBrush(QColor(255, 255, 255, 60)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(0, bar_y, w, bar_h), bar_h / 2.0, bar_h / 2.0)

        # 2. Hover preview track if hovered
        if is_active and self._hover_x > 0:
            hover_w = max(0.0, min(w, float(self._hover_x)))
            painter.setBrush(QBrush(QColor(255, 255, 255, 95)))
            painter.drawRoundedRect(QRectF(0, bar_y, hover_w, bar_h), bar_h / 2.0, bar_h / 2.0)

        # 3. Played part (red #FF0000)
        prog_w = w * ratio
        if prog_w > 0:
            painter.setBrush(QBrush(QColor("#FF0000")))
            painter.drawRoundedRect(QRectF(0, bar_y, prog_w, bar_h), bar_h / 2.0, bar_h / 2.0)

        # 4. Scrubber Handle Knob (100% full circle, completely unclipped)
        if is_active and handle_radius > 0:
            handle_x = max(handle_radius + 1.0, min(w - handle_radius - 1.0, prog_w))
            handle_y = bar_y + (bar_h / 2.0)
            painter.setBrush(QBrush(QColor("#FF0000")))
            painter.setPen(QPen(QColor("#FFFFFF"), 1.5))
            painter.drawEllipse(QPointF(handle_x, handle_y), handle_radius, handle_radius)

        # 5. Time pill above the pointer while hovering or dragging
        if is_active and self._hover_time_str and self._hover_x >= 0:
            pill_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(pill_font)
            metrics = painter.fontMetrics()
            text_w = metrics.horizontalAdvance(self._hover_time_str)
            pill_w = float(text_w + 14)
            pill_h = 17.0
            pill_x = max(4.0, min(w - pill_w - 4.0, float(self._hover_x) - (pill_w / 2.0)))
            pill_y = 1.0

            # Dark glass pill background with subtle glow border
            painter.setBrush(QBrush(QColor(16, 16, 16, 235)))
            painter.setPen(QPen(QColor(255, 255, 255, 60), 1.0))
            painter.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), 4.0, 4.0)

            # Crisp white timestamp text
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(QRectF(pill_x, pill_y + 0.5, pill_w, pill_h), Qt.AlignmentFlag.AlignCenter, self._hover_time_str)

        painter.end()


class ControlsWidget(QFrame):
    """
    Media controls bar over the video:
    Renders a frameless translucent overlay on top of the LibVLC video surface with
    a rich dark-scrim gradient, high-precision seekbar, crisp play/pause action button,
    skip controls, playback speed selector, volume slider, and fullscreen trigger.
    """
    play_pause_clicked = pyqtSignal()
    skip_clicked = pyqtSignal(int)          # direction: -1 = rewind, +1 = forward (step is a setting)
    seek_requested = pyqtSignal(int)        # target ms
    volume_changed = pyqtSignal(int)        # 0-100
    rate_changed = pyqtSignal(float)        # 0.25 - 4.0 (ui/speed_control.py)
    autoplay_toggled = pyqtSignal(bool)
    notes_toggled = pyqtSignal()
    fullscreen_clicked = pyqtSignal()
    next_video_clicked = pyqtSignal()
    prev_video_clicked = pyqtSignal()
    subtitles_clicked = pyqtSignal()        # the CC button: the window opens the Subtitles menu

    def __init__(self, parent=None, floating: bool = True):
        super().__init__(parent)
        self.setObjectName("controlsFrame")
        
        if floating:
            # Window mode: LibVLC's native video window would cover any child widget, so the bar
            # is an owned frameless tool window stacked above it - but NEVER above other
            # applications (browser, file explorer, etc.)
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        # Frame mode: a plain child of the video widget (Wayland lets no client position its own
        # top-level windows), painted over the video by Qt.
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(78)

        self._is_seeking = False
        self._duration_ms = 0
        self._autoplay_enabled = True
        
        from ui.styles import DARK_THEME
        self.setStyleSheet(DARK_THEME)
        
        self._init_ui()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Translucent gradient: transparent at the top -> 94 % dark at the bottom
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
        gradient.setColorAt(0.2, QColor(0, 0, 0, 90))
        gradient.setColorAt(0.5, QColor(0, 0, 0, 180))
        gradient.setColorAt(1.0, QColor(0, 0, 0, 240))
        painter.fillRect(self.rect(), gradient)
        painter.end()

    # Clicks on the bar itself (below the seek line, between and around the buttons) do nothing.
    # In frame mode the bar is a child of the video widget, and Qt passes a click that a widget
    # ignores on to its parent: there it played/paused the video, and a double click toggled
    # fullscreen. The buttons and the seek bar handle their own clicks before this.
    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 2, 16, 6)
        main_layout.setSpacing(2)

        # 1. Top row: seek bar with its time pill
        self.seek_slider = ClickableSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setFixedHeight(30)
        self.seek_slider.seek_started.connect(self._on_seek_started)
        self.seek_slider.seek_progress.connect(self._on_seek_progress)
        self.seek_slider.seek_finished.connect(self._on_seek_finished)
        main_layout.addWidget(self.seek_slider)

        # 2. Bottom Row: Control Buttons & Indicators
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        btn_layout.setContentsMargins(0, 0, 0, 0)

        # Prev Button
        self.prev_btn = QPushButton("⏮")
        self.prev_btn.setObjectName("mediaControlBtn")
        self.prev_btn.setFixedSize(32, 32)
        self.prev_btn.setToolTip(tr("Previous Video (Shift+P)"))
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(self.prev_video_clicked.emit)
        btn_layout.addWidget(self.prev_btn)

        # -10s Button
        self.rewind_btn = QPushButton("⟲ 10s")
        self.rewind_btn.setObjectName("mediaSkipBtn")
        self.rewind_btn.setFixedSize(56, 32)
        self.rewind_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rewind_btn.clicked.connect(lambda: self.skip_clicked.emit(-1))
        btn_layout.addWidget(self.rewind_btn)

        # Play / Pause Button (Dedicated 40px circular red button)
        self._play_icon = _create_play_icon(40, '#FFFFFF')
        self._pause_icon = _create_pause_icon(40, '#FFFFFF')
        self.play_btn = QPushButton()
        self.play_btn.setObjectName("playButton")
        self.play_btn.setIcon(self._play_icon)
        self.play_btn.setIconSize(self.play_btn.sizeHint())
        self.play_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.play_btn.setFixedSize(40, 40)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.setToolTip(tr("Play / Pause (Space or K)"))
        self.play_btn.clicked.connect(self.play_pause_clicked.emit)
        btn_layout.addWidget(self.play_btn)

        # +10s Button
        self.forward_btn = QPushButton("10s ⟳")
        self.forward_btn.setObjectName("mediaSkipBtn")
        self.forward_btn.setFixedSize(56, 32)
        self.forward_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.forward_btn.clicked.connect(lambda: self.skip_clicked.emit(1))
        btn_layout.addWidget(self.forward_btn)

        # Next Button
        self.next_btn = QPushButton("⏭")
        self.next_btn.setObjectName("mediaControlBtn")
        self.next_btn.setFixedSize(32, 32)
        self.next_btn.setToolTip(tr("Next Video (Shift+N)"))
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self.next_video_clicked.emit)
        btn_layout.addWidget(self.next_btn)

        # Time Label (00:00 / 00:00)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")
        self.time_label.setStyleSheet("color: #E0E0E0; font-size: 12px; font-weight: 600; min-width: 95px; padding-left: 4px;")
        btn_layout.addWidget(self.time_label)

        btn_layout.addStretch()

        # Playback speed: shows the speed, opens the speed panel (0.25x - 4x)
        self.speed_btn = SpeedButton()
        self.speed_btn.setFixedHeight(28)
        self.speed_btn.rate_chosen.connect(self.rate_changed.emit)
        btn_layout.addWidget(self.speed_btn)

        # Subtitles (ui/subtitles.py): highlighted while a subtitle track is shown
        self.subtitles_btn = QPushButton(tr("CC"))
        self.subtitles_btn.setObjectName("subtitlesBtn")
        self.subtitles_btn.setCheckable(True)
        self.subtitles_btn.setFixedHeight(28)
        self.subtitles_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.subtitles_btn.setToolTip(tr("Subtitles: tracks, add a file, timing (V: next track, "
                                         "Z / X: earlier / later)"))
        self.subtitles_btn.clicked.connect(self._on_subtitles_clicked)
        btn_layout.addWidget(self.subtitles_btn)

        # Autoplay Toggle
        self.autoplay_btn = QPushButton(tr("Auto: ON"))
        self.autoplay_btn.setObjectName("autoplayBtn")
        self.autoplay_btn.setCheckable(True)
        self.autoplay_btn.setChecked(True)
        self.autoplay_btn.setFixedWidth(78)
        self.autoplay_btn.setFixedHeight(28)
        self.autoplay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.autoplay_btn.setToolTip(tr("Automatically play next video in playlist"))
        self.autoplay_btn.clicked.connect(self._on_autoplay_toggled)
        btn_layout.addWidget(self.autoplay_btn)

        # Volume Controls
        self.vol_btn = QPushButton("🔊")
        self.vol_btn.setObjectName("mediaControlBtn")
        self.vol_btn.setFixedSize(32, 32)
        self.vol_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.vol_btn.setToolTip(tr("Mute / Unmute (M)\nVolume: ↑ / ↓ keys or the mouse wheel here"))
        self.vol_btn.installEventFilter(self)          # wheel over the button changes the volume
        btn_layout.addWidget(self.vol_btn)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setObjectName("volumeSlider")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_slider.setFixedWidth(70)
        self.volume_slider.setFixedHeight(28)
        self.volume_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.volume_slider.setToolTip(tr("Volume (↑ / ↓)"))
        self.volume_slider.valueChanged.connect(self.volume_changed.emit)
        btn_layout.addWidget(self.volume_slider)

        # Fullscreen Button
        self.fullscreen_btn = QPushButton("⛶")
        self.fullscreen_btn.setObjectName("mediaControlBtn")
        self.fullscreen_btn.setFixedSize(32, 32)
        self.fullscreen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fullscreen_btn.setToolTip(tr("Toggle Fullscreen (F11 / Double-Click)"))
        self.fullscreen_btn.clicked.connect(self.fullscreen_clicked.emit)
        btn_layout.addWidget(self.fullscreen_btn)

        main_layout.addLayout(btn_layout)
        self._btn_layout = btn_layout
        # In a narrow video area these give way first (in this order) instead of overlapping
        # the others; each stays reachable: volume via 🔊 (wheel) and ↑/↓, autoplay in
        # Settings, previous/next via Shift+P / Shift+N and the playlist.
        self._row_widgets = [self.prev_btn, self.rewind_btn, self.play_btn, self.forward_btn,
                             self.next_btn, self.time_label, self.speed_btn, self.subtitles_btn,
                             self.autoplay_btn, self.vol_btn, self.volume_slider, self.fullscreen_btn]
        # (subtitles: V, Z / X and Playback → Subtitles)
        self._collapsible = [(self.volume_slider,), (self.subtitles_btn,), (self.autoplay_btn,),
                             (self.prev_btn, self.next_btn)]
        self.set_skip_seconds(10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_controls()

    def _fit_controls(self):
        """Hides the least needed controls when the bar is too narrow for all of them."""
        m = self.layout().contentsMargins()
        available = self.width() - m.left() - m.right()
        spacing = self._btn_layout.spacing()

        def width_of(w):
            return max(w.minimumWidth(), w.sizeHint().width())

        hidden = set()
        def needed():
            shown = [w for w in self._row_widgets if w not in hidden]
            return sum(width_of(w) for w in shown) + spacing * len(shown)
        for group in self._collapsible:
            if needed() <= available:
                break
            hidden.update(group)
        for group in self._collapsible:
            for w in group:
                w.setVisible(w not in hidden)

    def eventFilter(self, watched, event):
        if watched is self.vol_btn and event.type() == event.Type.Wheel:
            steps = event.angleDelta().y() / 120.0
            if steps:
                self.volume_slider.setValue(int(self.volume_slider.value() + 5 * steps))
            return True
        return super().eventFilter(watched, event)

    def _on_subtitles_clicked(self):
        self.subtitles_btn.setChecked(not self.subtitles_btn.isChecked())   # the state, not the click
        self.subtitles_clicked.emit()

    def set_subtitles_shown(self, shown: bool):
        self.subtitles_btn.setChecked(bool(shown))

    def set_skip_seconds(self, seconds: int):
        """Updates the ⟲ / ⟳ button labels to the configured skip step."""
        self.rewind_btn.setText(f"⟲ {seconds}s")
        self.forward_btn.setText(f"{seconds}s ⟳")
        self.rewind_btn.setToolTip(tr("Rewind {seconds} seconds (J)").format(seconds=seconds))
        self.forward_btn.setToolTip(tr("Forward {seconds} seconds (L)").format(seconds=seconds))

    def set_autoplay_enabled(self, enabled: bool):
        """Applies the persisted autoplay preference without re-emitting it."""
        self._autoplay_enabled = bool(enabled)
        self.autoplay_btn.blockSignals(True)
        self.autoplay_btn.setChecked(self._autoplay_enabled)
        self.autoplay_btn.blockSignals(False)
        self.autoplay_btn.setText((tr("Auto: ON") if self._autoplay_enabled else tr("Auto: OFF")))

    def set_duration(self, duration_ms: int):
        self._duration_ms = duration_ms
        self.seek_slider.set_duration_ms(duration_ms)
        cur_pos_ms = self._slider_val_to_ms(self.seek_slider.value())
        self._update_time_label(cur_pos_ms, duration_ms)

    def set_position(self, current_ms: int, progress_pct: float):
        if not self._is_seeking:
            val = int(progress_pct * 10)
            self.seek_slider.setValue(val)
            self._update_time_label(current_ms, self._duration_ms)

    def set_playing_state(self, is_playing: bool):
        self.play_btn.setIcon(self._pause_icon if is_playing else self._play_icon)
        self.play_btn.setToolTip(tr("Pause (Space or K)") if is_playing else tr("Play (Space or K)"))

    def set_speed_text(self, rate: float):
        """Shows the player's speed on the speed button (and in its panel if open)."""
        self.speed_btn.set_rate(rate)

    def set_volume_ui(self, volume: int):
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(volume)
        self.volume_slider.blockSignals(False)
        self.vol_btn.setText("🔇" if volume == 0 else "🔊")

    def _update_time_label(self, current_ms: int, total_ms: int):
        cur_str = format_time(current_ms)
        tot_str = format_time(total_ms)
        self.time_label.setText(f"{cur_str} / {tot_str}")

    def _slider_val_to_ms(self, val: int) -> int:
        dur = self._duration_ms
        if dur <= 0:
            main_win = self.window()
            if hasattr(main_win, 'player'):
                dur = main_win.player.get_duration() or main_win.player.current_duration_ms
                if dur > 0:
                    self._duration_ms = dur
                    self.seek_slider.set_duration_ms(dur)
        if dur > 0:
            return int((val / 1000.0) * dur)
        return 0

    def _on_seek_started(self):
        self._is_seeking = True

    def _on_seek_progress(self, val: int):
        if self._duration_ms > 0:
            target_ms = self._slider_val_to_ms(val)
            self._update_time_label(target_ms, self._duration_ms)

    def _on_seek_finished(self, val: int):
        self._is_seeking = False
        target_ms = self._slider_val_to_ms(val)
        self.seek_requested.emit(target_ms)

    def _on_autoplay_toggled(self):
        self._autoplay_enabled = self.autoplay_btn.isChecked()
        self.autoplay_btn.setText((tr("Auto: ON") if self._autoplay_enabled else tr("Auto: OFF")))
        self.autoplay_toggled.emit(self._autoplay_enabled)
