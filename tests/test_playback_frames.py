"""End-to-end playback in *frame mode* with real LibVLC and the lecture files (private copies of a
real library, or their generated stand-ins: tests/conftest.py).

Frame mode is what native Wayland uses: LibVLC decodes into VideoFrameSink buffers and Qt paints
them (no LibVLC window). It needs no display server, so these tests run on the headless
"offscreen" platform. Set VERIFY_SHOT_DIR to keep PNGs of the rendered player.
"""
import os
import subprocess
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt
from PyQt6.QtGui import QImage

import config
import database
from conftest import FFMPEG, HAVE_PRIVATE_DATA, REAL_VIDEOS, dispose, main_lecture, media_duration_ms, process_events

if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
    pytest.skip("frame-mode tests run on the offscreen platform", allow_module_level=True)


@pytest.fixture
def no_modal_dialogs(monkeypatch):
    from ui.custom_dialogs import DarkMessageBox
    shown = []
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(DarkMessageBox, name, classmethod(lambda cls, *a, **k: shown.append(a[1:]) or 0))
    return shown


def wait_until(qapp, predicate, timeout_s: float, step_ms: int = 50) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        process_events(qapp, step_ms)
    return predicate()


def make_window(qapp):
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1320, 820)
    w.show()
    process_events(qapp, 300)
    return w


def mean_abs_diff(a: QImage, b: QImage, step: int = 7) -> float:
    a = a.convertToFormat(QImage.Format.Format_RGB32)
    b = b.convertToFormat(QImage.Format.Format_RGB32)
    total = n = 0
    for y in range(0, min(a.height(), b.height()), step):
        for x in range(0, min(a.width(), b.width()), step):
            pa, pb = a.pixel(x, y), b.pixel(x, y)
            for shift in (16, 8, 0):
                total += abs(((pa >> shift) & 255) - ((pb >> shift) & 255))
                n += 1
    return total / n


def mean_luma(img: QImage, step: int = 9) -> float:
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    vals = [QImage.pixel(img, x, y) for y in range(0, img.height(), step) for x in range(0, img.width(), step)]
    return sum(((p >> 16) & 255) * 0.299 + ((p >> 8) & 255) * 0.587 + (p & 255) * 0.114 for p in vals) / len(vals)


class PaintCounter(QObject):
    """Counts the paint events one widget receives (and collects their rectangles in `rects`)."""
    def __init__(self, widget, rects=None):
        super().__init__(widget)
        self.count = 0
        self.rects = rects
        widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:
            self.count += 1
            if self.rects is not None:
                self.rects.append(event.rect().getRect())
        return False


def check_shown_picture(w, frame: QImage, shot_name: str = ""):
    """What the window really shows of the video area (its backing store: unlike
    QWidget.grab(), which paints afresh, it keeps whatever a partial repaint left behind),
    compared with the decoded frame. Returns (mean abs diff of the picture above the controls
    bar, mean luma of the black bars beside or above it, picture rectangle)."""
    vw_ = w.video_widget
    at = vw_.mapTo(w, QPoint(0, 0))
    shown = w.screen().grabWindow(w.winId(), at.x(), at.y(), vw_.width(), vw_.height()).toImage()
    assert (shown.width(), shown.height()) == (vw_.width(), vw_.height())
    if shot_name:
        save_shot(shown, shot_name)
    target = vw_.frame_sink.frame_rect(QRectF(vw_.rect())).toAlignedRect()
    above_bar = QRect(0, 0, vw_.width(), vw_.height() - 78)
    inner = target.adjusted(2, 2, -2, -2).intersected(above_bar.adjusted(0, 0, 0, -2))
    expected = frame.scaled(target.size()).copy(inner.translated(-target.topLeft()))
    diff = mean_abs_diff(shown.copy(inner), expected)
    bars = [r for r in (QRect(0, 0, target.left() - 2, above_bar.height()),        # left of it
                        QRect(0, 0, above_bar.width(), target.top() - 2))           # above it
            if r.width() > 4 and r.height() > 4]
    assert bars, f"the picture {target.getRect()} leaves no black bar to check"
    luma = max(mean_luma(shown.copy(r), step=5) for r in bars)
    return diff, luma, target


def save_shot(img, name):
    out_dir = os.environ.get("VERIFY_SHOT_DIR")
    if out_dir:
        img.save(str(Path(out_dir) / name), "PNG")


def part3_lesson():
    """Links course 70 to the lecture files and returns the main lecture (1920x1080, 30 fps)."""
    res = database.relocate_playlist(70, str(REAL_VIDEOS))
    assert res["relinked"] == sum(p.suffix.lower() in config.SUPPORTED_EXTENSIONS for p in REAL_VIDEOS.iterdir())
    return main_lecture(database.get_videos(70))


def test_frame_mode_plays_real_lecture_and_paints_true_frames(qapp, real_db, real_video_files, no_modal_dialogs):
    database.set_setting("autoplay_next", "false")
    lesson = part3_lesson()
    w = make_window(qapp)
    try:
        vw_ = w.video_widget
        sink = vw_.frame_sink
        assert vw_.uses_frame_output and w.player.uses_frame_output
        # The controls bar is an ordinary child painted over the video (no positioned top-level)
        assert not w.controls_widget.isWindow() and w.controls_widget.parent() is vw_
        assert not vw_.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)

        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1500 and sink.has_frame()
                          and not sink.needs_geometry(), 15), "no frames reached the sink"
        dur = w.player.get_duration()
        print(f"duration {dur} ms; frame buffer {sink.frame_size()}; geometry {sink._geometry}")
        assert dur == pytest.approx(lesson["duration_ms"], abs=1500)
        assert sink._geometry == (1920, 1080, 1, 1)           # ffprobe: 1920x1080, SAR 1:1
        # The decoder pads a 1080p H.264 stream (coded in 16-pixel blocks) beyond 1080 lines; the
        # sink must still get exactly the visible 1920x1080 (header probe), so LibVLC converts
        # without resampling
        assert sink.frame_size() == (1920, 1080)

        # Frame rate over 2 s of 30 fps playback: LibVLC's (decoding) and the shown one. The
        # controls bar lies below the picture here, so a new frame repaints only the picture:
        # the bar repaints for its own changes (time, seek line), not for every frame. It did
        # until 2026-12-10, ~15 widget paints per frame, which held GitHub's Intel Mac at 18 fps.
        bar = w.controls_widget
        assert sink.frame_rect(QRectF(vw_.rect())).bottom() < bar.geometry().top()
        frames, positions = [], []
        sink.frame_ready.connect(lambda: frames.append(time.monotonic()))
        w.player.position_changed.connect(lambda *_: positions.append(1))
        bar_paints = PaintCounter(bar)
        delivered_from, started = sink.frames_delivered, time.monotonic()
        process_events(qapp, 2000)
        delivered = (sink.frames_delivered - delivered_from) / (time.monotonic() - started)
        bar.removeEventFilter(bar_paints)
        fps = (len(frames) - 1) / (frames[-1] - frames[0]) if len(frames) > 1 else 0.0
        report = (f"frames: LibVLC {delivered:.1f}/s, shown {fps:.1f}/s ({len(frames)} in 2 s); controls bar "
                  f"painted {bar_paints.count} times for {len(positions)} position updates")
        print(report)
        assert fps >= 20, report
        assert bar_paints.count <= len(positions) + 2, report

        # Seek, then pause so the painted frame and both snapshots show the same picture
        target_ms = dur * 49 // 100
        w.player.seek_to_ms(target_ms)
        assert wait_until(qapp, lambda: target_ms <= w.player.get_time() <= target_ms + 4000, 8)
        process_events(qapp, 800)
        w.player.pause()
        process_events(qapp, 700)

        # Letterbox geometry: 16:9 picture centred in the video area, controls at the bottom
        target = sink.frame_rect(QRectF(vw_.rect()))
        print("video area", vw_.width(), "x", vw_.height(), "-> picture", target)
        assert target.width() / target.height() == pytest.approx(16 / 9, rel=0.005)
        assert w.controls_widget.geometry().getRect() == (0, vw_.height() - 78, vw_.width(), 78)
        assert w.controls_widget.isVisible()

        rendered = vw_.grab().toImage()
        save_shot(rendered, "50_frame_mode_video_widget.png")
        frame = sink.snapshot()
        assert (frame.width(), frame.height()) == (1920, 1080)
        picture = rendered.copy(target.toAlignedRect().adjusted(2, 2, -2, -80))   # above the controls
        expected = frame.scaled(target.toAlignedRect().size()).copy(2, 2, picture.width(), picture.height())
        diff = mean_abs_diff(picture, expected)
        print(f"painted picture vs decoded frame: mean abs diff {diff:.2f}; mean luma {mean_luma(picture):.1f}")
        assert diff < 6.0 and mean_luma(picture) > 5.0

        # The picture as the window shows it (not a fresh paint), then a new picture shape
        # (another video starting) while a frame's repaint of the old picture's rectangle is
        # still pending: the whole area is repainted, so no strip of the old picture stays and
        # none of the new one is missing. Then back, announced by a new frame, which repaints
        # the whole area at once. LibVLC goes on handing over the paused picture, so the widget
        # is taken off the frames meanwhile (each fix alone would mask the other's absence).
        ack = sink.acknowledge
        sink.frame_ready.disconnect(vw_._on_frame_ready)
        sink.frame_ready.connect(ack)
        paints = []
        regions = PaintCounter(vw_, paints)
        try:
            for step, (sar_num, sar_den) in enumerate([(1, 1), (1, 2), (1, 1)]):
                if step == 1:
                    vw_.update(vw_._picture_rect)            # what the next frame asks for
                sink.set_geometry(1920, 1080, sar_num, sar_den)
                paints.clear()
                if step == 2:
                    vw_._update_picture()                    # a frame arrives
                process_events(qapp, 300)
                diff, luma, target = check_shown_picture(w, frame, f"51_shown_step{step}_aspect_{sar_num}x{sar_den}.png")
                print(f"shown with pixel aspect {sar_num}:{sar_den}: picture {target.getRect()}, "
                      f"mean abs diff {diff:.2f}, black bars' luma {luma:.2f}; repainted {paints}")
                assert diff < 6.0 and luma < 1.0
                if step == 2:
                    assert paints[:1] == [vw_.rect().getRect()]
        finally:
            vw_.removeEventFilter(regions)
            sink.frame_ready.disconnect(ack)
            sink.frame_ready.connect(vw_._on_frame_ready)

        # LibVLC's own full-resolution snapshot (decoded independently of the sink) works in frame
        # mode and shows the same pixels: no shift, no stretch
        snap = w.player.capture_snapshot(lesson["id"], w.player.get_time())
        snap_img = QImage(snap)
        assert Path(snap).parent == config.SNAPSHOT_DIR
        assert (snap_img.width(), snap_img.height()) == (1920, 1080)
        snap_diff = mean_abs_diff(snap_img, frame, step=3)
        print(f"LibVLC snapshot vs sink frame: mean abs diff {snap_diff:.2f}")
        assert snap_diff < 2.0

        # Play to the end: completion recorded, the last frame stays visible
        finished = []
        w.player.media_finished.connect(lambda: finished.append(True))
        w.player.play()
        w.player.seek_to_ms(dur - 2500)
        assert wait_until(qapp, lambda: bool(finished), 15), "end of media not reported"
        v = database.get_video_by_id(lesson["id"])
        assert v["is_completed"] == 1 and v["progress_pct"] == 100.0
        assert no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def test_a_finished_lesson_plays_again(qapp, real_db, real_video_files, no_modal_dialogs):
    """Reported by a user after publishing (2026-12-12): once a lesson had played to its end,
    Play did nothing; it played again only after another lesson had been opened. LibVLC 3
    ignores play() and set_time() on a finished input (play() even returns 0), so the player
    opens the lesson again: Space and the Play button start it from the beginning, and a point
    chosen after the end (arrow key, a note's time) shows that point paused, as in a paused
    lesson; Play goes on from there."""
    from PyQt6.QtTest import QTest
    database.set_setting("autoplay_next", "false")
    database.set_setting("strict_progress_mode", "false")   # (strict: progress = where it is)
    lesson = part3_lesson()
    w = make_window(qapp)
    try:
        assert not w.controls_widget._autoplay_enabled
        sink, player = w.video_widget.frame_sink, w.player
        finished = []
        player.media_finished.connect(lambda: finished.append(True))

        def play_to_the_end():
            finished.clear()
            player.seek_to_ms(player.get_duration() - 1500)
            if not player.is_playing():
                player.play()
            assert wait_until(qapp, lambda: bool(finished), 15), "end of media not reported"
            process_events(qapp, 300)
            assert player.has_ended() and not w._is_video_playing

        def plays_from_the_beginning(started: float) -> bool:
            assert wait_until(qapp, lambda: player.is_playing() and player.get_time() > 1000, 10), \
                f"not playing again: {player.media_player.get_state()}, {player.get_time()} ms"
            watched_ms = (time.monotonic() - started) * 1000
            print(f"   playing again at {player.get_time()} ms, {watched_ms:.0f} ms after the request")
            return player.get_time() <= watched_ms + 1500 and w._is_video_playing

        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: player.get_time() > 1000, 15)
        dur = player.get_duration()

        play_to_the_end()
        w.activateWindow()
        started = time.monotonic()
        QTest.keyClick(w, Qt.Key.Key_Space)
        assert plays_from_the_beginning(started)
        v = database.get_video_by_id(lesson["id"])
        assert v["is_completed"] == 1 and v["progress_pct"] == 100.0   # watching again keeps it

        play_to_the_end()
        started = time.monotonic()
        QTest.mouseClick(w.controls_widget.play_btn, Qt.MouseButton.LeftButton)
        assert plays_from_the_beginning(started)

        # Left arrow after the end: 5 s back, paused there with its picture
        play_to_the_end()
        end_ms = player.get_time()
        delivered = sink.frames_delivered
        QTest.keyClick(w, Qt.Key.Key_Left)
        assert wait_until(qapp, lambda: player.cued, 10), "not opened paused at the new point"
        print(f"   ended at {end_ms} ms, Left arrow: paused at {player.get_time()} ms")
        assert end_ms - 5000 <= player.get_time() <= end_ms - 5000 + 1500
        assert sink.frames_delivered > delivered and sink.has_frame()

        # A note's time after the end: paused there, the bar shows it; Play goes on from it
        play_to_the_end()
        target = dur * 2 // 5
        w.notes_widget.seek_requested.emit(target)
        assert wait_until(qapp, lambda: player.cued, 10), "not opened paused at the note"
        paused_at = player.get_time()
        print(f"   note at {target} ms: paused at {paused_at} ms")
        assert target <= paused_at <= target + 1500
        process_events(qapp, 500)
        assert player.get_time() == paused_at and not player.is_playing() and not w._is_video_playing
        assert abs(w.controls_widget.seek_slider.value() - 1000 * paused_at / dur) <= 2
        diff, luma, _ = check_shown_picture(w, sink.snapshot())     # its picture is on screen
        save_shot(w.screen().grabWindow(w.winId()).toImage(), "61_paused_at_a_note_after_the_end.png")
        print(f"   shown vs decoded: mean abs diff {diff:.2f}, bars' luma {luma:.2f}")
        assert diff < 6.0 and luma < 1.0
        QTest.mouseClick(w.controls_widget.play_btn, Qt.MouseButton.LeftButton)
        assert wait_until(qapp, lambda: player.is_playing() and player.get_time() > paused_at + 500, 10)
        assert player.get_time() < paused_at + 5000 and w._is_video_playing
        assert no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def test_frame_mode_switches_lessons_and_shuts_down_while_playing(qapp, real_db, real_video_files, no_modal_dialogs):
    lesson = part3_lesson()
    other = [v for v in database.get_videos(70) if os.path.isfile(v["file_path"])][-2]   # the lecture before it
    w = make_window(qapp)
    try:
        sink = w.video_widget.frame_sink
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000 and sink.has_frame(), 15)
        w._play_video(other, resume=False)
        assert not sink.has_frame(), "previous lesson's frame must not be shown for the new one"
        assert wait_until(qapp, lambda: (w.player.current_video or {}).get("id") == other["id"]
                          and w.player.get_time() > 1000 and sink.has_frame()
                          and not sink.needs_geometry(), 15)
        assert sink._geometry == (1920, 1080, 1, 1)
        delivered = []
        sink.frame_ready.connect(lambda: delivered.append(1))
        t0 = time.monotonic()
        assert w.player.shutdown(timeout_s=5.0) is True       # while frames are flowing
        print(f"shutdown during playback took {time.monotonic() - t0:.2f} s")
        process_events(qapp, 100)                               # drain a signal queued before close()
        before = len(delivered)
        process_events(qapp, 500)
        assert len(delivered) == before                         # nothing emitted after close()
        assert database.get_video_by_id(other["id"])["last_position_ms"] > 0
    finally:
        dispose(qapp, w)


def test_frame_mode_honours_non_square_pixels(qapp, real_video_files, tmp_path, no_modal_dialogs):
    """A 4 s excerpt of the 1920x1080 lecture re-flagged as anamorphic (SAR 4:3) must be
    displayed at 1920*4/3 : 1080, the aspect ratio every standard player would use."""
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    src = real_video_files[-1]
    clip = tmp_path / "anamorphic_excerpt.mkv"
    start = f"{media_duration_ms(src) * 0.37 / 1000:.1f}"
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", start, "-t", "4", "-i", str(src),
                    "-vf", "setsar=4/3", "-c:v", "libx264", "-preset", "ultrafast", "-an", str(clip)],
                   check=True, timeout=120)
    database.initialize()
    w = make_window(qapp)
    try:
        w.open_paths([str(clip)])
        sink = w.video_widget.frame_sink
        assert wait_until(qapp, lambda: sink.has_frame() and not sink.needs_geometry(), 15)
        print("geometry", sink._geometry)
        assert sink._geometry == (1920, 1080, 4, 3)
        target = sink.frame_rect(QRectF(0, 0, 3000, 1000))
        assert target.width() / target.height() == pytest.approx(1920 * 4 / 3 / 1080, rel=0.005)
    finally:
        dispose(qapp, w)


# ---- clicks on the video and on the controls bar -------------------------------------------------

@pytest.fixture
def playable_lesson(request):
    """A lesson whose file exists: a real lecture (private copies) where present, else one of
    the generated lessons of the sample library."""
    if HAVE_PRIVATE_DATA and REAL_VIDEOS.is_dir():
        request.getfixturevalue("real_db")
        return part3_lesson()
    request.getfixturevalue("sample_library")
    return next(v for v in database.get_videos(70) if os.path.isfile(v["file_path"]))


def test_clicks_on_the_controls_bar_do_not_play_pause_or_go_fullscreen(qapp, playable_lesson,
                                                                       no_modal_dialogs):
    """The bar under the seek line is see-through, but clicking it (between and around the
    buttons) must neither pause the video nor, with a double click, switch to fullscreen. A
    click on the picture above the bar still plays/pauses and a double click there still goes
    fullscreen. All clicks are real window events, routed by Qt to the widget under the pointer."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtTest import QTest
    database.set_setting("autoplay_next", "false")
    w = make_window(qapp)
    left = Qt.MouseButton.LeftButton
    none = Qt.KeyboardModifier.NoModifier
    try:
        assert QTest.qWaitForWindowExposed(w)
        vw, bar = w.video_widget, w.controls_widget
        w._play_video(playable_lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() > 500, 15)
        assert bar.isVisible() and not bar.isWindow()

        # Points on the bar itself, all below the seek line: the gap between two buttons, the
        # empty middle of the button row, the left margin, and the strip under the buttons
        row_y = bar.play_btn.geometry().center().y()
        line_y = bar.seek_slider.geometry().bottom()
        gap_x = (bar.forward_btn.geometry().right() + bar.next_btn.geometry().left()) // 2
        spots = {"gap between buttons": QPoint(gap_x, row_y),
                 "middle of the button row": QPoint(bar.width() // 2, row_y),
                 "left margin": QPoint(6, row_y),
                 "strip under the buttons": QPoint(bar.width() // 3, bar.height() - 3)}
        for name, spot in spots.items():
            assert spot.y() > line_y
            at = bar.mapTo(w, spot)
            target = w.childAt(at)                       # what Qt delivers the click to
            assert target is bar or (target.parent() is bar and target.inherits("QLabel")), (name, target)
            QTest.mouseClick(w.windowHandle(), left, none, at)
            process_events(qapp, 450)                    # longer than the single-click delay (280 ms)
            print(f"click on the bar ({name}) -> playing: {w.player.is_playing()}")
            assert w.player.is_playing(), f"a click on the bar ({name}) paused the video"
        at = bar.mapTo(w, spots["middle of the button row"])
        QTest.mouseDClick(w.windowHandle(), left, none, at)
        process_events(qapp, 600)
        print("double click on the bar -> fullscreen:", w.isFullScreen(), "playing:", w.player.is_playing())
        assert not w.isFullScreen() and w.player.is_playing()

        # The picture above the bar: a click pauses, the next one plays again
        picture = vw.mapTo(w, QPoint(vw.width() // 2, vw.height() // 3))
        QTest.mouseClick(w.windowHandle(), left, none, picture)
        assert wait_until(qapp, lambda: not w.player.is_playing(), 2), "a click on the picture did not pause"
        process_events(qapp, 400)
        QTest.mouseClick(w.windowHandle(), left, none, picture)
        assert wait_until(qapp, lambda: w.player.is_playing(), 2), "a second click on the picture did not play"
        # ... and a double click there still goes fullscreen (and does not pause)
        process_events(qapp, 400)
        QTest.mouseDClick(w.windowHandle(), left, none, picture)
        assert wait_until(qapp, lambda: w.isFullScreen(), 2), "a double click on the picture did not go fullscreen"
        process_events(qapp, 400)
        assert w.player.is_playing()
        w._toggle_fullscreen()
        assert wait_until(qapp, lambda: not w.isFullScreen(), 2)
    finally:
        dispose(qapp, w)



def test_closing_from_the_window_menu_saves_position_and_notes(qapp, playable_lesson, no_modal_dialogs):
    """The desktop closes the window (Windows: a double click on the window icon at the top
    left, its window menu > Close, Alt+F4; everywhere: the title bar's X) through the same close
    request: the playing position and a notebook line typed less than 400 ms before (not yet
    auto-saved) are both saved. The request goes through the window handle, as the desktop's does."""
    database.set_setting("autoplay_next", "false")
    w = make_window(qapp)
    try:
        w._play_video(playable_lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() > 500, 15)
        duration = w.player.get_duration()
        target = duration * 6 // 10
        w.player.seek_to_ms(target)
        assert wait_until(qapp, lambda: w.player.get_time() >= target, 8)
        w._toggle_notes()
        w.notes_widget._switch_notes_tab(2)
        panel = w.notes_widget.notebook_panel
        before = database.get_course_notebook(playable_lesson["playlist_id"]) or ""
        panel.editor.setPlainText(before + "\n\ntyped just before the window was closed")
        assert panel.has_pending_edit()
        at = w.player.get_time()
        assert w.windowHandle().close()                  # the desktop's close request
        assert not w.isVisible()
        saved = database.get_video_by_id(playable_lesson["id"])["last_position_ms"]
        print(f"closed at {at} ms of {duration} ms; saved position {saved} ms")
        assert at <= saved <= at + 1500
        assert database.get_course_notebook(playable_lesson["playlist_id"]).rstrip().endswith(
            "typed just before the window was closed")
    finally:
        dispose(qapp, w)


# ---- keeping the screen awake (org.freedesktop.ScreenSaver) ------------------------------------
_PRIVATE_BUS = os.environ.get("STUDY_PLAYER_TEST_BUS") == "1"   # set by tools/run_tests.sh
# The stand-in's own bus connection stays open until the process ends (the private test bus ends
# with the test run): closing a QDBusConnection while messages are still in flight deadlocked Qt's
# event loop now and then (2 of 6 runs on 2026-12-05, always right after the close).
_FAKE_CONNECTIONS = []


def _fake_screensaver():
    """Registers a stand-in for the desktop's org.freedesktop.ScreenSaver on its own connection
    to the private test bus. Its slots have the exact D-Bus signatures (Inhibit(ss)->u,
    UnInhibit(u)), so a wrongly typed call is rejected just as GNOME's GDBus service rejects it."""
    from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSlot
    from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection

    @pyqtClassInfo("D-Bus Interface", "org.freedesktop.ScreenSaver")
    class Adaptor(QDBusAbstractAdaptor):
        def __init__(self, parent):
            super().__init__(parent)
            self.calls, self.next_cookie = [], 41

        @pyqtSlot(str, str, result="uint")
        def Inhibit(self, app_name, reason):
            self.next_cookie += 1
            self.calls.append(("Inhibit", app_name, reason, self.next_cookie))
            return self.next_cookie

        @pyqtSlot("uint")
        def UnInhibit(self, cookie):
            self.calls.append(("UnInhibit", cookie))

    conn = QDBusConnection.connectToBus(QDBusConnection.BusType.SessionBus, "fake-screensaver")
    owner = QObject()
    adaptor = Adaptor(owner)
    assert conn.registerObject("/ScreenSaver", owner, QDBusConnection.RegisterOption.ExportAdaptors)
    assert conn.registerService("org.freedesktop.ScreenSaver")

    _FAKE_CONNECTIONS.append(conn)

    def remove():                    # the service goes away; the connection stays (see above)
        conn.unregisterService("org.freedesktop.ScreenSaver")
        conn.unregisterObject("/ScreenSaver")
    return adaptor, owner, remove


@pytest.mark.dbus
@pytest.mark.skipif(not _PRIVATE_BUS, reason="needs the private test bus of tools/run_tests.sh")
def test_frame_mode_keeps_screen_awake_only_while_a_video_plays(qapp, real_db, real_video_files,
                                                               tmp_path, no_modal_dialogs):
    """LibVLC inhibits the screen saver only for a video window of its own; in frame mode the app
    must do it: on while a video plays, off on pause, end, audio-only lessons and exit."""
    from ui.screen_inhibit import ScreenInhibitor
    fake, owner, remove = _fake_screensaver()
    lesson = part3_lesson()
    w = None
    try:
        w = make_window(qapp)
        inhibitor = w._screen_inhibitor
        assert inhibitor is not None
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: inhibitor.active and w.player.get_time() > 500, 15)
        assert fake.calls == [("Inhibit", "Study Media Player", "Playing a video", 42)]

        w.player.pause()
        assert wait_until(qapp, lambda: len(fake.calls) == 2, 5)
        assert fake.calls[1] == ("UnInhibit", 42) and not inhibitor.active
        w.player.play()
        assert wait_until(qapp, lambda: inhibitor.active, 5) and fake.calls[2][3] == 43

        # The end of the lesson releases it (autoplay off: nothing else starts)
        database.set_setting("autoplay_next", "false")
        w.controls_widget._autoplay_enabled = False
        finished = []
        w.player.media_finished.connect(lambda: finished.append(True))
        w.player.seek_to_ms(w.player.get_duration() - 2000)
        assert wait_until(qapp, lambda: bool(finished), 15)
        assert wait_until(qapp, lambda: fake.calls[-1] == ("UnInhibit", 43), 5) and not inhibitor.active

        # An audio-only lesson (the lecture's own Opus track, copied) does not keep the screen on
        if FFMPEG:
            src = real_video_files[-1]
            audio = tmp_path / "lecture_audio.opus"
            start = f"{media_duration_ms(src) * 0.07 / 1000:.1f}"
            subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", start, "-t", "8", "-i", str(src),
                            "-vn", "-c:a", "copy", str(audio)], check=True, timeout=60)
            before = len(fake.calls)
            w.open_paths([str(audio)])
            assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
            assert w.video_widget.is_audio_mode and w._is_video_playing
            process_events(qapp, 300)
            assert len(fake.calls) == before and not inhibitor.active

        # Video again, then closing the window while it plays releases the inhibition
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: inhibitor.active, 15)
        cookie = fake.calls[-1][3]
        dispose(qapp, w)
        w = None
        assert wait_until(qapp, lambda: fake.calls[-1] == ("UnInhibit", cookie), 5)
        assert sum(c[0] == "Inhibit" for c in fake.calls) == sum(c[0] == "UnInhibit" for c in fake.calls)

        # A release requested while the Inhibit call is still in flight is honoured on the reply
        quick = ScreenInhibitor()
        n = len(fake.calls)
        quick.set_active(True)
        quick.set_active(False)
        assert wait_until(qapp, lambda: len(fake.calls) == n + 2, 5)
        assert fake.calls[n][0] == "Inhibit" and fake.calls[n + 1] == ("UnInhibit", fake.calls[n][3])
        assert not quick.active

        # No screen-saver service (e.g. a bare window manager): playback is unaffected, no error raised
        remove()
        remove = lambda: None
        quick.set_active(True)
        assert wait_until(qapp, lambda: quick.last_error != "", 5)
        print("without a service:", quick.last_error)
        assert not quick.active
    finally:
        if w is not None:
            dispose(qapp, w)
        remove()
        owner.deleteLater()


def test_a_delayed_jump_lands_only_in_its_own_lesson(qapp, real_db, real_video_files, no_modal_dialogs):
    """Audit 2 (2026-12-07): two jumps run a moment after a lesson is started - a note's time
    (350 ms after "play at this note") and the saved position (200 ms after a stopped lesson is
    started again) - and they went to whatever lesson was in the player by then: the lesson that
    kept playing when the note's lesson file was missing, or the next lesson the user picked."""
    lesson = part3_lesson()
    other = [v for v in database.get_videos(70) if os.path.isfile(v["file_path"])][-2]   # the lecture before it
    missing = next(v for v in database.get_videos(70) if not os.path.isfile(v["file_path"]))
    lesson_ms, other_ms = media_duration_ms(lesson["file_path"]), media_duration_ms(other["file_path"])
    w = make_window(qapp)

    def playing(video):
        return (w.player.current_video or {}).get("id") == video["id"]
    try:
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: playing(lesson) and w.player.get_time() > 1000, 15)

        # 1. A note of a lesson whose file is missing: the warning, and the lesson goes on
        note_time = lesson_ms * 3 // 4
        w._on_notes_play_video(missing["id"], note_time)
        process_events(qapp, 900)
        print("missing file:", no_modal_dialogs[-1][0], "| position", w.player.get_time(), "of", lesson_ms)
        assert no_modal_dialogs[-1][0] == "Lesson File Not Found"
        assert playing(lesson) and w.player.get_time() < note_time // 2

        # 2. "Play at this note", then at once another lesson: the other lesson starts at its start
        w._on_notes_play_video(lesson["id"], note_time)
        w._play_video(other, resume=False)
        process_events(qapp, 900)
        print("next lesson picked at once:", w.player.get_time(), "of", other_ms)
        assert playing(other) and w.player.get_time() < min(note_time, other_ms) // 2

        # 3. A stopped lesson started again (back to its saved position after 200 ms), then at
        #    once another lesson: that one starts at its start too
        saved = other_ms * 3 // 5
        w.player.seek_to_ms(saved)
        assert wait_until(qapp, lambda: w.player.get_time() >= saved, 8)
        w.player.stop()
        assert w.player.last_saved_time_ms >= saved
        w.player.play()
        w._play_video(lesson, resume=False)
        process_events(qapp, 700)
        print("after a restarted lesson:", w.player.get_time(), "of", lesson_ms, "| saved", saved)
        assert playing(lesson) and w.player.get_time() < min(saved, lesson_ms) // 2

        # The jumps still work where they belong
        w._on_notes_play_video(lesson["id"], note_time)
        assert wait_until(qapp, lambda: w.player.get_time() >= note_time, 8)
    finally:
        dispose(qapp, w)
