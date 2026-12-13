import os
import sys
import shlex
import sqlite3
import ctypes
import math
import threading
import time
import uuid
from pathlib import Path
from PyQt6.QtCore import QObject, pyqtSignal, QTimer, Qt, QRectF
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
import config

# Import VLC after config setup
import vlc
import database
from i18n import tr


def frame_output_wanted() -> bool:
    """True when LibVLC should hand decoded frames to Qt instead of drawing into its own window.

    Window mode (LibVLC draws into a native child window) is used on X11 and Windows, where the
    player has always run that way. Everywhere else Qt paints the frames itself:
      * native Wayland: LibVLC 3 cannot embed into a Wayland surface, and Qt's own painting keeps
        the UI sharp at fractional display scales;
      * macOS: a native NSView inside a Qt window is drawn above every Qt widget, so the controls
        bar over the video would need a separate floating window there; painting the frames is
        the same code path the headless tests run on every platform;
      * the headless "offscreen" platform (tests, screenshots).
    STUDY_PLAYER_VIDEO_OUTPUT=window|frames overrides the choice for troubleshooting; "window"
    is ignored on Wayland, where it cannot work (LibVLC gets no X11 window, the controls bar is
    placed by the compositor and Qt draws a second title bar inside the window).
    """
    platform = QGuiApplication.platformName()
    forced = os.environ.get("STUDY_PLAYER_VIDEO_OUTPUT", "").strip().lower()
    if forced == "frames" or (forced == "window" and platform != "wayland"):
        return forced == "frames"
    return platform not in ("xcb", "windows")


# LibVLC's options for "no picture and file name over the video after a capture"
NO_CAPTURE_OVERLAY_ARGS = ("--no-osd", "--no-snapshot-preview")


def capture_overlay_args() -> list[str]:
    """After a capture (Alt+S) LibVLC shows the picture's file name and a small copy of the
    picture over the video for a few seconds ("On Screen Display" and "Display video snapshot
    preview", both on by default). Settings can turn that off; LibVLC reads its options only when
    it starts, so a change applies from the next start. The player already turns LibVLC's title
    display, keys and mouse off, so --no-osd removes only these messages."""
    try:
        show = database.get_bool_setting(config.CAPTURE_OVERLAY_SETTING, True)
    except sqlite3.Error:                  # no library yet: LibVLC's default
        show = True
    return [] if show else list(NO_CAPTURE_OVERLAY_ARGS)


def subtitle_size_args() -> list[str]:
    """The subtitle size chosen in the Subtitles menu, in percent of LibVLC's own. LibVLC reads it
    only when it starts, like the capture overlay switch."""
    try:
        size = database.get_int_setting(config.SUBTITLE_SIZE_SETTING, 100)
    except sqlite3.Error:
        size = 100
    sizes = {s for s, _ in config.SUBTITLE_SIZES}
    return [f"--sub-text-scale={size}"] if size in sizes and size != 100 else []


# LibVLC 3 draws subtitles, and its own picture after a capture, into the frames of frame mode
# (VideoFrameSink) only when the video is decoded on the processor. A Mac decodes on its graphics
# chip (VideoToolbox) when it can, and those pictures stay in the graphics chip's memory, where
# LibVLC's subtitle drawing cannot reach: vmem, which hands frames to the sink, draws no
# subpictures itself, so LibVLC blends them into the decoded picture before it is converted
# (src/video_output/video_output.c, "do_early_spu"), and its blend filter has no format for such
# pictures. Seen on GitHub's Apple-silicon Mac (2026-12-12): every subtitle test drew nothing,
# while the Intel Mac with the same VLC 3.0.24 passed them. A lesson that shows subtitles is
# therefore opened with these media options (ui/subtitles.py decides which); the others keep the
# graphics chip.
SOFTWARE_DECODING_OPTIONS = (":no-videotoolbox", ":avcodec-hw=none") if config.IS_MACOS else (":avcodec-hw=none",)


def extra_vlc_args(text: str, windows: bool = sys.platform == "win32") -> list[str]:
    """STUDY_PLAYER_VLC_ARGS as a list of options, split like a command line: quotes keep words
    together. On Windows a backslash separates folders instead of escaping the next character
    (shlex alone made --audiofile-file=C:\\Temp\\a.wav into C:Tempa.wav)."""
    return shlex.split(text.replace("\\", "\\\\") if windows else text)


# LibVLC's format callback rewrites `chroma` in place; python-vlc declares it as c_char_p
# (an immutable copy), so the prototype and its setter are declared here with a raw pointer.
_VideoFormatCb = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint))
_VideoCleanupCb = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


class _LibvlcVideoTrack(ctypes.Structure):
    _fields_ = [("height", ctypes.c_uint), ("width", ctypes.c_uint),
                ("sar_num", ctypes.c_uint), ("sar_den", ctypes.c_uint),
                ("frame_rate_num", ctypes.c_uint), ("frame_rate_den", ctypes.c_uint),
                ("orientation", ctypes.c_int)]


class _LibvlcMediaTrack(ctypes.Structure):
    # libvlc_media_track_t. python-vlc 3.0.21203 lays the audio/video/subtitle union out as three
    # separate pointers, which misplaces the video pointer, so the struct is declared here.
    _fields_ = [("codec", ctypes.c_uint32), ("original_fourcc", ctypes.c_uint32), ("id", ctypes.c_int),
                ("type", ctypes.c_int), ("profile", ctypes.c_int), ("level", ctypes.c_int),
                ("details", ctypes.c_void_p)]


_LIBVLC_TRACK_VIDEO = 1
_LIBVLC_ORIENT_TRANSPOSED_MIN = 4   # libvlc_video_orient_left_top .. right_bottom swap the axes
_libvlc_fns = {}


def _libvlc_fn(name, restype, *argtypes):
    if name not in _libvlc_fns:
        _libvlc_fns[name] = ctypes.CFUNCTYPE(restype, *argtypes)((name, vlc.dll))
    return _libvlc_fns[name]


def media_video_geometry(media):
    """(width, height, sar_num, sar_den) of `media`'s first video track as displayed (rotation
    applied, SAR 1:1 if unknown), or None. Needs a parsed or playing media."""
    track_pp = ctypes.POINTER(ctypes.POINTER(_LibvlcMediaTrack))()
    tracks_get = _libvlc_fn("libvlc_media_tracks_get", ctypes.c_uint, ctypes.c_void_p,
                            ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_LibvlcMediaTrack))))
    tracks_release = _libvlc_fn("libvlc_media_tracks_release", None,
                                ctypes.POINTER(ctypes.POINTER(_LibvlcMediaTrack)), ctypes.c_uint)
    count = tracks_get(media, ctypes.byref(track_pp))
    try:
        for i in range(count):
            track = track_pp[i].contents
            if track.type != _LIBVLC_TRACK_VIDEO or not track.details:
                continue
            video = ctypes.cast(track.details, ctypes.POINTER(_LibvlcVideoTrack)).contents
            if not (video.width and video.height):
                continue
            w, h = video.width, video.height
            sar_num, sar_den = (video.sar_num, video.sar_den) if video.sar_num and video.sar_den else (1, 1)
            if video.orientation >= _LIBVLC_ORIENT_TRANSPOSED_MIN:
                w, h, sar_num, sar_den = h, w, sar_den, sar_num
            g = math.gcd(sar_num, sar_den)
            return (w, h, sar_num // g, sar_den // g)
    finally:
        if count:
            tracks_release(track_pp, count)
    return None


class VideoFrameSink(QObject):
    """LibVLC "memory" video output: LibVLC decodes into buffers owned here, Qt paints them.

    Threading: the setup/cleanup/lock/unlock/display callbacks run on LibVLC's video output
    thread. They only touch the buffer bookkeeping below (under `_mutex`) and announce new
    frames through the queued `frame_ready` signal - never a Qt widget, never LibVLC.

    Three RGB32 buffers rotate: LibVLC always writes into one that is neither the newest
    finished frame nor the one Qt is painting, so a frame is never shown half-written.
    """
    frame_ready = pyqtSignal()

    BUFFERS = 3
    MAX_WIDTH, MAX_HEIGHT = 2560, 1600   # larger sources (4K) are halved by LibVLC while converting

    def __init__(self, parent=None):
        # Give it a Qt parent: a parentless QObject is destroyed by Python's garbage collector at
        # interpreter exit, possibly after QApplication (segfault on exit).
        super().__init__(parent)
        self._mutex = threading.Lock()
        self._bufs = []
        self._w = self._h = self._pitch = 0
        self._latest = None            # index of the newest complete frame
        self._painting = None          # index Qt is reading right now
        self._notify_pending = False
        self._expected = None          # visible (width, height) of the media about to play
        self._geometry = None          # (width, height, sar_num, sar_den) of the playing video
        self._closed = False
        self.frames_delivered = 0      # frames LibVLC has finished (painted ones: VideoWidget)
        # ctypes callback objects must stay referenced for as long as LibVLC may call them
        self._c_setup = _VideoFormatCb(self._on_setup)
        self._c_cleanup = _VideoCleanupCb(self._on_cleanup)
        self._c_lock = vlc.CallbackDecorators.VideoLockCb(self._on_lock)
        self._c_unlock = vlc.CallbackDecorators.VideoUnlockCb(self._on_unlock)
        self._c_display = vlc.CallbackDecorators.VideoDisplayCb(self._on_display)

    def attach(self, media_player):
        """Routes `media_player`'s video into this sink. Must happen before playback starts."""
        set_format_cbs = _libvlc_fn("libvlc_video_set_format_callbacks", None,
                                    ctypes.c_void_p, _VideoFormatCb, _VideoCleanupCb)
        set_format_cbs(media_player, self._c_setup, self._c_cleanup)
        media_player.video_set_callbacks(self._c_lock, self._c_unlock, self._c_display, None)

    # ---- LibVLC video output thread ------------------------------------------------------
    def _on_setup(self, opaque, chroma, width, height, pitches, lines):
        # LibVLC offers the decoder's buffer size, which can include alignment padding
        # (1920x1080 H.264 arrives as 1920x1088 or 1920x1090), and then scales the visible
        # picture to whatever size is returned here. Asking for the exact visible size (known
        # from the file header) keeps the conversion free of any resampling.
        w, h = int(width[0]), int(height[0])
        if w <= 0 or h <= 0:
            return 0
        with self._mutex:
            expected = self._expected
        if expected and expected[0] <= w < expected[0] + 64 and expected[1] <= h < expected[1] + 64:
            w, h = expected
        while w > self.MAX_WIDTH or h > self.MAX_HEIGHT:
            w, h = max(2, (w // 2) & ~1), max(2, (h // 2) & ~1)
        ctypes.memmove(chroma, b"RV32", 4)   # 0xFFRRGGBB, the same layout as QImage.Format_RGB32
        width[0], height[0] = w, h
        pitch = w * 4
        pitches[0], lines[0] = pitch, h
        bufs = [(ctypes.c_ubyte * (pitch * h))() for _ in range(self.BUFFERS)]
        with self._mutex:
            self._bufs = bufs
            self._w, self._h, self._pitch = w, h, pitch
            self._latest = None
            self._painting = None
        return 1   # LibVLC requests one picture at a time; lock() picks the buffer each time

    def _on_cleanup(self, opaque):
        pass   # buffers stay alive so the last frame can still be shown (e.g. at the end)

    def _on_lock(self, opaque, planes):
        with self._mutex:
            busy = (self._latest, self._painting)
            index = next(i for i in range(self.BUFFERS) if i not in busy)
            address = ctypes.addressof(self._bufs[index])
        planes[0] = address
        return index + 1   # picture id handed back to display()

    def _on_unlock(self, opaque, picture, planes):
        pass

    def _on_display(self, opaque, picture):
        index = (picture or 0) - 1
        with self._mutex:
            if not 0 <= index < len(self._bufs):
                return
            self._latest = index
            self.frames_delivered += 1
            notify = not (self._notify_pending or self._closed)
            self._notify_pending = True
        if notify:
            self.frame_ready.emit()

    # ---- Qt thread -------------------------------------------------------------------------
    def acknowledge(self):
        """Called by the consumer for each `frame_ready`; re-arms the (coalesced) signal."""
        with self._mutex:
            self._notify_pending = False

    def expect_size(self, width: int, height: int):
        """Visible size of the media about to play (0, 0 if unknown); used by the next setup."""
        with self._mutex:
            self._expected = (int(width), int(height)) if width > 0 and height > 0 else None

    def clear(self):
        """Forgets the current picture (new media / stop) so a stale frame is never shown."""
        with self._mutex:
            self._latest = None
            self._geometry = None

    def close(self):
        """No more notifications; LibVLC may still finish its teardown safely."""
        with self._mutex:
            self._closed = True

    def has_frame(self) -> bool:
        with self._mutex:
            return self._latest is not None

    def frame_size(self):
        """(width, height) of the frame buffers LibVLC renders into."""
        with self._mutex:
            return self._w, self._h

    def needs_geometry(self) -> bool:
        with self._mutex:
            return self._latest is not None and self._geometry is None

    def set_geometry(self, width: int, height: int, sar_num: int = 1, sar_den: int = 1):
        with self._mutex:
            self._geometry = (width, height, sar_num or 1, sar_den or 1)

    def frame_rect(self, area: QRectF):
        """Target rectangle of the newest frame letterboxed into `area`, or None."""
        with self._mutex:
            if self._latest is None:
                return None
            return self._fit(area)

    def _fit(self, area: QRectF):
        # The buffer always holds the whole visible picture; only its display aspect
        # (pixel aspect ratio, or a buffer that had to keep the padded size) needs correcting.
        if self._geometry:
            vis_w, vis_h, sar_num, sar_den = self._geometry
            aspect = vis_w * sar_num / (vis_h * sar_den)
        else:
            aspect = self._w / self._h
        aw, ah = area.width(), area.height()
        if aw <= 0 or ah <= 0:
            return None
        if aw / ah > aspect:
            tw, th = ah * aspect, ah
        else:
            tw, th = aw, aw / aspect
        return QRectF(area.x() + (aw - tw) / 2.0, area.y() + (ah - th) / 2.0, tw, th)

    def paint(self, painter: QPainter, area: QRectF):
        """Draws the newest frame letterboxed into `area`. Returns the rectangle it was drawn
        into, or None if there is no frame."""
        with self._mutex:
            if self._latest is None:
                return None
            index = self._latest
            self._painting = index
            bufs, w, h, pitch = self._bufs, self._w, self._h, self._pitch
            target = self._fit(area)
        try:
            if target is None:
                return None
            image = QImage(bufs[index], w, h, pitch, QImage.Format.Format_RGB32)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(target, image)
            return target
        finally:
            with self._mutex:
                self._painting = None

    def snapshot(self) -> QImage:
        """Copy of the newest frame buffer (null image if there is none)."""
        with self._mutex:
            if self._latest is None:
                return QImage()
            return QImage(self._bufs[self._latest], self._w, self._h, self._pitch,
                          QImage.Format.Format_RGB32).copy()


class _ReleasedMediaPlayer:
    """Stands in for a released LibVLC player: late timer callbacks (resume seek, bookmark
    seek, window binding) become harmless no-ops instead of use-after-free crashes."""
    def __getattr__(self, name):
        return lambda *args, **kwargs: -1 if name in ("get_time", "get_length") else 0


def libvlc_available() -> bool:
    """True if python-vlc found a loadable libvlc (python-vlc imports fine even without one)."""
    try:
        return getattr(vlc, "dll", None) is not None and bool(vlc.libvlc_get_version())
    except Exception:
        return False


class VLCPlayer(QObject):
    """
    High-level LibVLC wrapper with PyQt6 signal integration.
    Handles media playback, time tracking, auto-resume, rate control, and DB persistence.
    """
    # Signals
    position_changed = pyqtSignal(int, float)       # (current_ms, percentage 0.0-100.0)
    duration_changed = pyqtSignal(int)               # (duration_ms)
    state_changed = pyqtSignal(str)                  # ("Playing", "Paused", "Stopped", "Finished")
    media_finished = pyqtSignal()
    volume_changed = pyqtSignal(int)                # (volume 0-100)
    rate_changed = pyqtSignal(float)                # (playback rate e.g. 1.5)
    progress_saved = pyqtSignal(int, int, int, float) # (video_id, pos_ms, duration_ms, pct)
    playback_error = pyqtSignal(str)                # human-readable message
    seeked = pyqtSignal(int)                        # a seek was requested (target ms)
    cue_finished = pyqtSignal()                     # load_video(cue=True): paused on the resume frame
    input_starting = pyqtSignal(dict)               # a lesson's input starts: opened, or played
                                                    # again after a stop (LibVLC forgets the
                                                    # subtitle timing and added files then)

    # Internal: LibVLC event callbacks run on a LibVLC thread and must not call LibVLC
    # functions (deadlock risk). They only emit these, handled on the Qt main thread.
    _vlc_end_reached = pyqtSignal()
    _vlc_error = pyqtSignal()
    _vlc_playing = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # How video reaches the screen: LibVLC's own child window, or frames painted by Qt
        # (native Wayland). Decided once, before any media is played.
        self.uses_frame_output = frame_output_wanted()
        self._frame_sink = None
        # Subtitles need decoding on the processor (SOFTWARE_DECODING_OPTIONS): frame mode on a
        # Mac. `software_decoding_wanted(video)` (set by ui.subtitles) decides per lesson when it
        # opens; `decoding_in_software` says how the open lesson was opened.
        self.subtitles_need_software = self.uses_frame_output and config.IS_MACOS
        self.software_decoding_wanted = None
        self.decoding_in_software = False
        self.play_wanted = False      # play() was the last word (not pause, stop or a cue)
        # Pause asked for while LibVLC was still opening the lesson: it cannot pause yet (its
        # pause() would play, set_pause() would stop it), so it is paused when it starts playing
        self._pause_when_playing = False

        # VLC Instance and Player
        vlc_args = [
            "--no-xlib",              # Qt owns the X connection; VLC renders via XCB only
            "--quiet",
            "--no-video-title-show",
            "--no-mouse-events",
            "--no-keyboard-events",
            # Hardware decoding needs a LibVLC video window; frame output decodes in software
            # (STUDY_PLAYER_VLC_ARGS="--avcodec-hw=any" re-enables the GPU decoder attempts).
            "--avcodec-hw=none" if self.uses_frame_output else "--avcodec-hw=any",
            "--file-caching=1500"
        ]
        vlc_args += capture_overlay_args()     # Settings: picture and file name after Alt+S
        vlc_args += subtitle_size_args()       # Subtitles menu: text size
        # Optional extra LibVLC options for troubleshooting or headless tests,
        # e.g. STUDY_PLAYER_VLC_ARGS="--verbose=2" or "--aout=dummy"
        vlc_args += extra_vlc_args(os.environ.get("STUDY_PLAYER_VLC_ARGS", ""))
        self.instance = vlc.Instance(vlc_args)
        if self.instance is None:
            raise RuntimeError("LibVLC failed to initialize (check the VLC installation).")
        self.media_player = self.instance.media_player_new()

        # Current playback tracking
        self.current_video = None  # Dict with video details from database
        self.current_duration_ms = 0
        self.is_muted = False
        self.current_volume = 100
        self.previous_volume = 100
        self.playback_rate = 1.0
        self._target_resume_ms = 0
        self._has_resumed = False
        self.last_saved_time_ms = 0
        self._auto_save_counter = 0
        self._audio_sync_counter = 0
        # Characters of subtitle files that are not UTF-8 (one of config.SUBTITLE_ENCODINGS; ""
        # = LibVLC's guess). A media option, so it applies to the lessons opened after a change.
        self.subtitle_encoding = ""

        # UI Poll Timer (updates position slider & timestamps smoothly)
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(250)  # 4 times per second
        self.poll_timer.timeout.connect(self._on_poll)

        # load_video(cue=True): the lesson is opened muted and paused once a frame at the resume
        # point is on screen (see _start_cue). `cueing`: still opening; `cued`: paused there and
        # not played since, so nothing about the lesson has changed and nothing is saved.
        self.cueing = False
        self.cued = False
        self._cue_timer = QTimer(self)
        self._cue_timer.setInterval(25)
        self._cue_timer.timeout.connect(self._on_cue_tick)
        self._cue_deadline = 0.0
        self._cue_seeked = False
        self._cue_from_ms = 0
        self._frames_seen = 0
        self._cue_frames_at = 0

        self._vlc_end_reached.connect(self._handle_end_reached, Qt.ConnectionType.QueuedConnection)
        self._vlc_error.connect(self._handle_vlc_error, Qt.ConnectionType.QueuedConnection)
        self._vlc_playing.connect(self._handle_playing, Qt.ConnectionType.QueuedConnection)

        # Connect VLC Event Manager
        self._setup_vlc_events()

    def set_video_output(self, win_id):
        """Attaches VLC video output to the native window handle (HWND / X11 window / NSView)."""
        if sys.platform.startswith("win"):
            self.media_player.set_hwnd(int(win_id))
        elif sys.platform.startswith("linux"):
            self.media_player.set_xwindow(int(win_id))
        elif sys.platform.startswith("darwin"):
            self.media_player.set_nsobject(int(win_id))

        try:
            self.media_player.video_set_mouse_input(False)
            self.media_player.video_set_key_input(False)
        except Exception:
            pass

    def set_frame_output(self, sink: VideoFrameSink):
        """Routes decoded frames to `sink` (painted by Qt) instead of a LibVLC window."""
        if self._frame_sink is not None or isinstance(self.media_player, _ReleasedMediaPlayer):
            return
        self._frame_sink = sink
        sink.attach(self.media_player)
        sink.frame_ready.connect(self._update_frame_geometry)
        sink.frame_ready.connect(self._count_frame)

    def _count_frame(self):
        self._frames_seen += 1

    def _update_frame_geometry(self):
        """Qt thread: tells the sink the displayed size and pixel aspect of the playing video."""
        sink = self._frame_sink
        if sink is None or not sink.needs_geometry():
            return
        geometry = None
        try:
            media = self.media_player.get_media()   # new reference
        except Exception:
            media = None
        if media:
            try:
                geometry = media_video_geometry(media)
            finally:
                media.release()
        if geometry is None:
            try:
                w, h = self.media_player.video_get_size(0)
            except Exception:
                return
            if w <= 0 or h <= 0:
                return
            geometry = (w, h, 1, 1)
        sink.set_geometry(*geometry)

    @staticmethod
    def _probe_video_size(media, timeout_s: float = 0.3):
        """Visible (width, height) from the file header, or (0, 0). Local files take ~10-40 ms;
        a slow (sleeping) drive just falls back to aspect-corrected scaling."""
        try:
            media.parse_with_options(vlc.MediaParseFlag.local, int(timeout_s * 1000))
            deadline = time.monotonic() + timeout_s
            while media.get_parsed_status() == 0 and time.monotonic() < deadline:
                time.sleep(0.003)
            geometry = media_video_geometry(media)
        except Exception:
            geometry = None
        return geometry[:2] if geometry else (0, 0)

    def _setup_vlc_events(self):
        """Attaches callbacks to VLC event manager."""
        events = self.media_player.event_manager()
        events.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_vlc_end_reached)
        events.event_attach(vlc.EventType.MediaPlayerEncounteredError, self._on_vlc_error)
        events.event_attach(vlc.EventType.MediaPlayerPlaying, self._on_vlc_playing)

    def _on_vlc_end_reached(self, event):
        """LibVLC thread: hand off to the Qt thread."""
        self._vlc_end_reached.emit()

    def _on_vlc_error(self, event):
        """LibVLC thread: hand off to the Qt thread."""
        self._vlc_error.emit()

    def _on_vlc_playing(self, event):
        """LibVLC thread: hand off to the Qt thread."""
        self._vlc_playing.emit()

    def _handle_playing(self):
        """Qt thread: LibVLC started playing. A pause asked for while it was opening is done now."""
        if self._pause_when_playing:
            self._pause_when_playing = False
            if (not self.play_wanted and not self.cueing
                    and self.media_player.get_state() == vlc.State.Playing):
                self.media_player.set_pause(1)

    def _handle_end_reached(self):
        """Qt thread: called when the media finished playing."""
        if self.media_player.get_state() != vlc.State.Ended:
            return                       # the end of an input that is gone (another lesson opened)
        if self.cueing:                  # only opened, never watched: not a finished lesson
            self._cancel_cue()
            return
        cur_t = self.media_player.get_time()
        if cur_t <= 0:
            # Nothing could be read (a damaged file, or not a video at all): LibVLC reports no
            # error for such files, it just ends. Not a finished lesson.
            self._report_unplayable()
            return
        dur = self.get_duration() or self.current_duration_ms
        if self.current_video:
            if dur > 5000 and cur_t < dur - 3000:
                # The file ends before the length in its header (cut off, a download that did
                # not finish): it is over, but only what was watched counts
                self.save_current_progress()
            else:
                database.mark_video_completed(self.current_video['id'], True)
                if self.current_duration_ms > 0:
                    database.update_video_progress(
                        self.current_video['id'],
                        self.current_duration_ms,
                        self.current_duration_ms
                    )
                    self.progress_saved.emit(self.current_video['id'], self.current_duration_ms, self.current_duration_ms, 100.0)
        self.state_changed.emit("Finished")
        self.media_finished.emit()

    def _handle_vlc_error(self):
        if self.media_player.get_state() != vlc.State.Error:
            return                       # an error of an input that is gone (another lesson opened)
        self._report_unplayable()

    def _report_unplayable(self):
        self._cancel_cue()
        self.play_wanted = False
        name = self.current_video.get('file_name', '') if self.current_video else ''
        self.state_changed.emit("Stopped")
        self.playback_error.emit(tr("VLC could not play this file:\n{name}").format(name=name))

    def load_video(self, video_dict: dict, resume: bool = True, auto_play: bool = True,
                   cue: bool = False):
        """Loads a video record from the database and optionally resumes position.

        `cue` (with auto_play=False): open the lesson paused on the frame where it resumes, so
        its position, seeking and snapshots (Alt+S) work before the user presses Play. Without
        it the media is only attached and LibVLC reports no time and has no picture."""
        if not video_dict or not os.path.isfile(video_dict.get('file_path', '')):
            print(f"[VLC Player] File not found: {video_dict.get('file_path') if video_dict else None}")
            return False

        # Save previous video progress before switching
        self.save_current_progress()
        self._cancel_cue()
        self._pause_when_playing = False

        # Always fetch freshest record from DB
        fresh_vid = database.get_video_by_id(video_dict['id']) or video_dict
        self.current_video = fresh_vid
        file_path = fresh_vid['file_path']

        # Initial duration setup
        known_dur = fresh_vid.get('duration_ms', 0)
        self.current_duration_ms = known_dur
        if known_dur > 0:
            self.duration_changed.emit(known_dur)

        # Resume timestamp calculation
        last_pos = fresh_vid.get('last_position_ms', 0)
        self.last_saved_time_ms = last_pos

        # Resume if last position is valid and not at the very end
        if resume and last_pos > 2000 and (known_dur == 0 or last_pos < known_dur - 3000):
            self._target_resume_ms = last_pos
        else:
            self._target_resume_ms = 0

        self._has_resumed = False
        self._audio_sync_counter = 5

        # Create VLC Media
        media = self.instance.media_new_path(file_path)
        if self.subtitle_encoding in {code for code, _ in config.SUBTITLE_ENCODINGS if code}:
            media.add_option(f":subsdec-encoding={self.subtitle_encoding}")
        wanted = self.software_decoding_wanted
        self.decoding_in_software = bool(wanted and wanted(fresh_vid))
        if self.decoding_in_software:
            for option in SOFTWARE_DECODING_OPTIONS:
                media.add_option(option)
        if self._frame_sink is not None:
            self._frame_sink.expect_size(*self._probe_video_size(media))
        self.media_player.set_media(media)   # synchronously stops the previous input
        media.release()
        if self._frame_sink is not None:
            self._frame_sink.clear()   # never show the previous lesson's last frame

        # Restore playback rate
        self.media_player.set_rate(self.playback_rate)
        self.input_starting.emit(fresh_vid)

        if auto_play:
            self.play()
        elif cue:
            self._start_cue()

        return True

    # --- cue: opened and paused at the resume point (startup "Continue" lesson) ---------------
    CUE_TIMEOUT_S = 10.0
    CUE_ADVANCE_MS = 200       # played past the resume point before pausing (frames are on screen)

    def _start_cue(self):
        """Plays the loaded lesson muted until a frame at the resume point is displayed, then
        pauses. No state_changed is emitted, so the UI keeps showing a lesson that has not
        started. (LibVLC's own :start-paused option was tried: paused that way the reported time
        is 0 and no snapshot can be taken at a later resume point; the option also sticks to
        the media, so a replay would start paused again.)"""
        self.cueing, self.cued, self._cue_seeked = True, False, False
        self.play_wanted = False
        self.media_player.audio_set_mute(True)
        if self.media_player.play() != 0:
            self._cancel_cue()
            return
        self._cue_deadline = time.monotonic() + self.CUE_TIMEOUT_S
        self._cue_timer.start()

    def _on_cue_tick(self):
        mp = self.media_player
        state = mp.get_state()
        if state in (vlc.State.Stopped, vlc.State.Ended, vlc.State.Error):
            self._cancel_cue()
            return
        if time.monotonic() > self._cue_deadline:
            if state == vlc.State.Playing:            # never keep playing unheard
                mp.set_pause(1)
                self._finish_cue()
            else:
                self._cancel_cue()
            return
        if state != vlc.State.Playing or mp.get_length() <= 0:
            return
        target = self._target_resume_ms
        if not self._cue_seeked:
            self._cue_seeked = True
            if target > 0:
                mp.set_time(int(target))
            self._cue_from_ms = target
            self._cue_frames_at = self._frames_seen
            return
        if mp.get_time() < self._cue_from_ms + self.CUE_ADVANCE_MS:
            return
        has_picture = mp.video_get_track_count() > 0
        if self._frame_sink is not None and has_picture and self._frames_seen - self._cue_frames_at < 2:
            return                                     # frame mode: wait for real frames
        mp.set_pause(1)
        self._finish_cue()

    def _finish_cue(self):
        self._cue_timer.stop()
        self.cueing, self.cued = False, True
        self._has_resumed = True                       # the resume seek is done
        self.media_player.audio_set_mute(self.is_muted)
        t = self._known_time()
        dur = self.get_duration() or self.current_duration_ms
        if dur > 0:
            self.position_changed.emit(t, min(100.0, 100.0 * t / dur))
        self.cue_finished.emit()

    def _cancel_cue(self):
        """Stops a cue in progress (another lesson, Play, Pause, Stop, an error, shutdown)."""
        self._cue_timer.stop()
        if self.cueing and not isinstance(self.media_player, _ReleasedMediaPlayer):
            self.media_player.audio_set_mute(self.is_muted)
        self.cueing = self.cued = False

    def _known_time(self) -> int:
        """The current position; while a cue is still opening or the jump to the saved position
        is still to come (LibVLC says 0 while it opens a lesson), or when LibVLC has no time
        (nothing started, stopped), the position the lesson is at for the user."""
        if self.cueing or (not self._has_resumed and self._target_resume_ms > 0):
            return self._target_resume_ms
        t = self.media_player.get_time()
        return t if t >= 0 else max(0, self.last_saved_time_ms)

    def has_ended(self) -> bool:
        """The lesson's input is over: it played to its end, or could not be played. LibVLC 3
        keeps such an input and ignores play() on it (and returns 0) and set_time() (the
        reported time changes, nothing plays; checked with 3.0.23), so the lesson has to be
        opened again."""
        return bool(self.current_video) and self.media_player.get_state() in (vlc.State.Ended,
                                                                                vlc.State.Error)

    def play(self):
        """Starts or resumes playback. A lesson that played to its end starts again from the
        beginning (one that could not be played is tried again)."""
        if not self.current_video:
            return False                       # nothing loaded (e.g. a media Play key at start)
        if self.has_ended():
            return self.load_video(self.current_video, resume=False, auto_play=True)
        self.play_wanted = True
        self._pause_when_playing = False
        if self.cueing and self._cue_seeked:
            self._has_resumed = True          # the cue already jumped to the resume point
        self._cancel_cue()
        state = self.media_player.get_state()
        if state == vlc.State.Paused:
            self.media_player.set_pause(0)
            res = 0
        elif state == vlc.State.Stopped and self.current_video:
            self.input_starting.emit(self.current_video)
            res = self.media_player.play()
            saved_ms = getattr(self, 'last_saved_time_ms', 0)
            if saved_ms > 0:
                lesson = self.current_video          # not the next lesson, if one loads meanwhile
                QTimer.singleShot(200, lambda: self.current_video is lesson and self.seek_to_ms(saved_ms))
        else:
            res = self.media_player.play()

        # Ensure unmuted audio output and volume are applied immediately
        if not self.is_muted:
            self.media_player.audio_set_mute(False)
            self.media_player.audio_set_volume(int(self.current_volume))

        if not self.poll_timer.isActive():
            self.poll_timer.start()
        self.state_changed.emit("Playing")
        return res == 0

    def pause(self):
        """Pauses playback. Never starts it: LibVLC's own pause() plays a lesson that is not
        playing (a paused one, or one still opening), so a Pause key on a paused lesson used to
        start it."""
        self.play_wanted = False
        mp = self.media_player
        state = mp.get_state()
        if state == vlc.State.Playing or (state == vlc.State.Buffering and mp.can_pause()):
            mp.set_pause(1)
        elif (state in (vlc.State.NothingSpecial, vlc.State.Opening, vlc.State.Buffering)
              and self.current_video and not self.cueing):
            self._pause_when_playing = True     # still opening: paused once it plays
        self.save_current_progress()
        self.state_changed.emit("Paused")

    def toggle_play_pause(self):
        """Toggles between Play and Pause."""
        if not self.current_video:
            return
        if self.cueing:                       # still opening muted: the user wants to watch
            self.play()
            return
        if self.is_playing_or_starting():     # also a lesson still opening to play
            self.pause()
        else:
            self.play()

    def stop(self):
        """Stops playback and saves position."""
        self.play_wanted = False
        self._pause_when_playing = False
        self.save_current_progress()
        self._cancel_cue()
        self.poll_timer.stop()
        self.media_player.stop()
        if self._frame_sink is not None:
            self._frame_sink.clear()
        self.state_changed.emit("Stopped")

    def shutdown(self, timeout_s: float = 5.0) -> bool:
        """Persists progress, then stops and releases LibVLC (idempotent).

        libvlc_media_player_stop() is synchronous and waits for the decoder and audio
        threads; a wedged audio stack (PipeWire restart, Bluetooth drop-out) would otherwise
        freeze the window on close. The progress is saved first, so the teardown runs on a
        helper thread and is abandoned after `timeout_s`. Returns True on a clean teardown.
        """
        if isinstance(self.media_player, _ReleasedMediaPlayer):
            return True
        self.save_current_progress()
        self._cancel_cue()
        self.poll_timer.stop()
        player, instance = self.media_player, self.instance
        self.media_player = _ReleasedMediaPlayer()
        self.instance = _ReleasedMediaPlayer()
        # The frame sink's buffers and ctypes callbacks are referenced by the teardown closure,
        # so they outlive LibVLC's video thread even if the teardown is abandoned below.
        sink = self._frame_sink
        if sink is not None:
            sink.close()

        def _teardown():
            try:
                player.event_manager().event_detach(vlc.EventType.MediaPlayerEndReached)
                player.event_manager().event_detach(vlc.EventType.MediaPlayerEncounteredError)
                player.event_manager().event_detach(vlc.EventType.MediaPlayerPlaying)
            except Exception:
                pass
            player.stop()
            player.release()
            instance.release()
            _ = sink

        worker = threading.Thread(target=_teardown, name="libvlc-teardown", daemon=True)
        worker.start()
        worker.join(timeout_s)
        self.state_changed.emit("Stopped")
        if worker.is_alive():
            print(f"[VLC Player] LibVLC did not stop within {timeout_s:.0f}s (audio/video output "
                  "blocked); progress was saved, continuing shutdown.")
            return False
        return True

    def seek_to_ms(self, ms: int):
        """Seeks to an exact millisecond position reliably across the entire length."""
        if ms < 0:
            ms = 0
        if self.has_ended():
            # Played to its end: opened again and paused at the new point (the cue below jumps
            # there), as a paused lesson shows the point it is moved to; Play goes on from it
            self.load_video(self.current_video, resume=False, auto_play=False, cue=True)

        dur = self.current_duration_ms
        if dur <= 0:
            dur = self.get_duration()
            if dur > 0:
                self.current_duration_ms = dur
                self.duration_changed.emit(dur)

        if dur > 0:
            # Clamp to [0, duration]
            ms = min(ms, max(0, dur - 500))
        if self.cueing:
            # Still opening: the cue jumps there instead of to the saved position
            self._target_resume_ms, self._cue_seeked = int(ms), False
        elif not self._has_resumed and self._target_resume_ms > 0:
            # The jump to the saved position has not happened yet (the lesson is opening): it
            # goes here instead, or it would undo this seek (an arrow key right after a click)
            self._target_resume_ms = int(ms)
        if dur > 0:
            ratio = max(0.0, min(1.0, ms / float(dur)))
            self.media_player.set_time(int(ms))
            pct = ratio * 100.0
            self.position_changed.emit(ms, pct)
            self.save_current_progress(force_pos_ms=ms)
        else:
            self.media_player.set_time(int(ms))
        self.seeked.emit(int(ms))

    def seek_relative(self, seconds: int):
        """Seeks forward or backward by the specified number of seconds, from the position the
        user sees (LibVLC reports no time for a lesson that has not started)."""
        target = self._known_time() + (seconds * 1000)
        self.seek_to_ms(target)

    def set_rate(self, rate: float):
        """Sets the playback speed multiplier (0.25 - 4.0, e.g. 1.25, 1.85, 2.75). It stays for
        the next lessons (load_video applies it) and through pause / play."""
        rate = round(max(config.MIN_PLAYBACK_RATE, min(config.MAX_PLAYBACK_RATE, float(rate))), 2)
        self.playback_rate = rate
        self.media_player.set_rate(rate)
        self.rate_changed.emit(rate)

    def set_volume(self, volume: int):
        """Sets volume from 0 to 100."""
        volume = max(0, min(100, int(volume)))
        self.current_volume = volume
        if volume > 0:
            self.previous_volume = volume
            self.is_muted = False
            self.media_player.audio_set_mute(False)
        else:
            self.is_muted = True
            self.media_player.audio_set_mute(True)
        self.media_player.audio_set_volume(volume)
        self.volume_changed.emit(volume)

    def toggle_mute(self):
        """Toggles mute on/off."""
        if self.is_muted:
            target = self.previous_volume if self.previous_volume > 0 else 100
            self.is_muted = False
            self.current_volume = target
            self.media_player.audio_set_mute(False)
            self.media_player.audio_set_volume(target)
            self.volume_changed.emit(target)
        else:
            self.previous_volume = self.current_volume if self.current_volume > 0 else 100
            self.is_muted = True
            self.media_player.audio_set_mute(True)
            self.volume_changed.emit(0)

    # --- subtitles (ui/subtitles.py decides; these only talk to LibVLC, on the Qt thread) ------
    def input_ready(self) -> bool:
        """The lesson's input runs (playing, paused or still cueing): its tracks are known."""
        state = self.media_player.get_state()
        return state in (vlc.State.Playing, vlc.State.Paused) and self.media_player.get_length() > 0

    def subtitle_tracks(self) -> list[tuple[int, str]]:
        """[(track id, LibVLC's name, e.g. "Track 1 - [English]")], without "Disable"."""
        tracks = []
        for track_id, name in self.media_player.video_get_spu_description() or []:
            if track_id >= 0:
                tracks.append((track_id, name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)))
        return tracks

    def subtitle_track(self) -> int:
        """The shown subtitle track's id; -1 when none is shown."""
        if isinstance(self.media_player, _ReleasedMediaPlayer):
            return -1
        current = self.media_player.video_get_spu()
        return current if isinstance(current, int) and current >= 0 else -1

    def set_subtitle_track(self, track_id: int) -> bool:
        return self.media_player.video_set_spu(int(track_id)) == 0

    def show_current_subtitle(self):
        """A subtitle track chosen while a lesson runs starts at its next line: the lines before
        were read and dropped while it was off. Jumping to the position the lesson is at makes
        LibVLC read the current line again."""
        t = self.media_player.get_time()
        if t >= 0 and not self.cueing and self.input_ready():
            self.media_player.set_time(int(t))

    def add_subtitle_file(self, path: str, select: bool = True) -> bool:
        """Adds a subtitle file to the lesson that is open (LibVLC lists it as one more track)."""
        uri = Path(path).resolve().as_uri()
        return self.media_player.add_slave(vlc.MediaSlaveType.subtitle, uri, bool(select)) == 0

    def subtitle_delay_ms(self) -> int:
        delay = self.media_player.video_get_spu_delay()
        return int(delay) // 1000 if isinstance(delay, int) else 0

    def set_subtitle_delay_ms(self, ms: int) -> bool:
        """Positive: subtitles appear later. LibVLC sets it back to 0 for every new lesson."""
        return self.media_player.video_set_spu_delay(int(ms) * 1000) == 0

    def get_time(self) -> int:
        """Returns current playback time in ms."""
        t = self.media_player.get_time()
        return max(0, t)

    def get_duration(self) -> int:
        """Returns duration in ms."""
        d = self.media_player.get_length()
        return max(0, d)

    def is_playing(self) -> bool:
        """Playing for the user (a cue that is still opening plays muted but is not, and a
        finished cue is paused even while LibVLC still reports playing: its pause takes effect
        a moment later, which a slow Windows machine showed on 2026-12-12)."""
        return bool(self.media_player.is_playing()) and not self.cueing and not self.cued

    def is_playing_or_starting(self) -> bool:
        """Playing, or started to play and LibVLC is still opening the lesson (a slower Mac
        took longer there than the subtitles needed to ask for the lesson to be opened again)."""
        if self.is_playing():
            return True
        return self.play_wanted and not self.cueing and self.media_player.get_state() in (
            vlc.State.NothingSpecial, vlc.State.Opening, vlc.State.Buffering)

    def save_current_progress(self, force_pos_ms: int = None):
        """Persists current playback position to SQLite database and notifies UI."""
        if not self.current_video or not self.current_video.get('id'):
            return

        # Protect against overwriting saved position before resume seek finishes
        if not self._has_resumed and self._target_resume_ms > 0 and force_pos_ms is None:
            return
        # Opened and paused for the user but not watched: nothing changed (and the paused
        # frame lies a little past the saved point, so saving would creep forward per launch)
        if (self.cueing or self.cued) and force_pos_ms is None:
            return

        cur_time = force_pos_ms if force_pos_ms is not None else self.get_time()
        duration = self.get_duration()
        if duration <= 0:
            duration = self.current_duration_ms

        if cur_time > 0 or force_pos_ms is not None:
            self.last_saved_time_ms = cur_time if cur_time > 0 else (force_pos_ms or 0)
            database.update_video_progress(self.current_video['id'], cur_time, duration)
            pct = (cur_time / float(duration)) * 100.0 if duration > 0 else 0.0
            self.progress_saved.emit(self.current_video['id'], cur_time, duration, pct)

    def _on_poll(self):
        """Periodic poll timer handler for UI updates, audio sync & auto-resume."""
        cur_time = self.get_time()
        duration = self.get_duration()
        if duration <= 0:
            duration = self.current_duration_ms

        # Handle initial duration discovery
        if duration > 0 and duration != self.current_duration_ms:
            self.current_duration_ms = duration
            self.duration_changed.emit(duration)
            if self.current_video and self.current_video.get('id'):
                database.update_video_duration(self.current_video['id'], duration)

        # Handle active audio channel synchronization
        if self._audio_sync_counter > 0:
            self._audio_sync_counter -= 1
            if not self.is_muted:
                self.media_player.audio_set_mute(False)
                self.media_player.audio_set_volume(self.current_volume)
                # Check that audio track is selected
                cur_track = self.media_player.audio_get_track()
                if cur_track <= 0:
                    tracks = self.media_player.audio_get_track_description()
                    if tracks and len(tracks) > 1:
                        self.media_player.audio_set_track(tracks[1][0])

        # Handle auto-resume to last position
        if not self._has_resumed and self._target_resume_ms > 0 and duration > 0:
            self._has_resumed = True
            self.media_player.set_time(int(self._target_resume_ms))
            cur_time = self._target_resume_ms

        # Emit position updates
        if duration > 0:
            pct = min(100.0, max(0.0, (cur_time / float(duration)) * 100.0))
            self.position_changed.emit(cur_time, pct)

        # Periodic auto-save every ~2 seconds (8 ticks)
        self._auto_save_counter += 1
        if self._auto_save_counter >= 8:
            self._auto_save_counter = 0
            if self.is_playing():
                self.save_current_progress()

    def capture_snapshot(self, video_id: int = None, timestamp_ms: int = None) -> str:
        """Captures a full-resolution frame snapshot from the active video."""
        vid_id = video_id if video_id is not None else (self.current_video['id'] if self.current_video else 0)
        ts = timestamp_ms if timestamp_ms is not None else self.get_time()

        snap_dir = config.SNAPSHOT_DIR
        snap_dir.mkdir(parents=True, exist_ok=True)

        filename = f"snap_v{vid_id}_{int(ts)}_{uuid.uuid4().hex[:6]}.jpg"
        out_file = snap_dir / filename

        # Take snapshot via LibVLC (0 for native video width & height)
        res = self.media_player.video_take_snapshot(0, str(out_file.resolve()), 0, 0)
        if res == 0 and out_file.is_file():
            return str(out_file.resolve())
        return None
