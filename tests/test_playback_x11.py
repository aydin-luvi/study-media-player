"""End-to-end playback on a real X11 display with real LibVLC and the lecture files (private copies
of a real library, or their generated stand-ins: tests/conftest.py).

Run on a private virtual X11 display by tools/run_tests.sh (Xvfb); skipped automatically
without an X11 display.
Set VERIFY_SHOT_DIR to keep full-screen PNG screenshots of the running player.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest

import config
import database
from conftest import FFMPEG, REAL_VIDEOS, dispose, main_lecture, process_events

pytestmark = pytest.mark.x11
if os.environ.get("QT_QPA_PLATFORM") != "xcb" or not os.environ.get("DISPLAY"):
    pytest.skip("needs an X11 display (QT_QPA_PLATFORM=xcb)", allow_module_level=True)


@pytest.fixture
def no_modal_dialogs(monkeypatch):
    """Modal message boxes would block an unattended test run; record them instead."""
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


def screenshot(qapp, name: str):
    out_dir = os.environ.get("VERIFY_SHOT_DIR")
    if not out_dir:
        return None
    path = Path(out_dir) / name
    qapp.primaryScreen().grabWindow(0).save(str(path), "PNG")
    return path


def lecture_count() -> int:
    return sum(p.suffix.lower() in config.SUPPORTED_EXTENSIONS for p in REAL_VIDEOS.iterdir())


def make_window(qapp):
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1320, 820)
    w.move(0, 0)
    w.show()
    process_events(qapp, 400)          # window mapped + VLC bound to its X11 window
    return w


def test_real_lecture_plays_seeks_snapshots_and_completes(qapp, real_db, real_video_files, no_modal_dialogs):
    database.set_setting("autoplay_next", "false")
    res = database.relocate_playlist(70, str(REAL_VIDEOS))
    assert res["relinked"] == lecture_count()
    lesson = main_lecture(database.get_videos(70))
    w = make_window(qapp)
    try:
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1500, 15), "playback did not start"
        dur = w.player.get_duration()
        vw, vh = w.player.media_player.video_get_size(0)
        print(f"playing {Path(lesson['file_path']).name}: duration {dur} ms, video {vw}x{vh}")
        assert dur == pytest.approx(lesson["duration_ms"], abs=1500)
        assert (vw, vh) != (0, 0)

        # Seek into the middle of the lecture (the first 3 frames after a seek can lag)
        target_ms = dur * 49 // 100
        w.player.seek_to_ms(target_ms)
        assert wait_until(qapp, lambda: target_ms <= w.player.get_time() <= target_ms + 4000, 8)
        process_events(qapp, 1200)
        t = w.player.get_time()
        print("position after seek:", t)
        assert target_ms <= t <= target_ms + 5000
        assert database.get_video_by_id(lesson["id"])["last_position_ms"] >= target_ms

        # Full-resolution frame capture (Alt+S path) lands in the private snapshot folder
        snap = w.player.capture_snapshot(lesson["id"], t)
        img = QImage(snap)
        print("snapshot:", snap, img.width(), "x", img.height())
        assert Path(snap).parent == config.SNAPSHOT_DIR
        assert (img.width(), img.height()) == (vw, vh)
        shot = screenshot(qapp, "10_real_playback_after_seek.png")
        if shot:
            print("screen:", shot)

        # Pause persists the position
        w.player.pause()
        process_events(qapp, 300)
        paused_at = database.get_video_by_id(lesson["id"])["last_position_ms"]
        assert abs(paused_at - w.player.get_time()) < 1500

        # Play to the end: completion is recorded on the Qt thread (no LibVLC call in the callback)
        finished = []
        w.player.media_finished.connect(lambda: finished.append(True))
        w.player.play()
        w.player.seek_to_ms(dur - 2500)
        assert wait_until(qapp, lambda: bool(finished), 15), "end of media not reported"
        v = database.get_video_by_id(lesson["id"])
        print("after end:", {k: v[k] for k in ("is_completed", "progress_pct", "last_position_ms")})
        assert v["is_completed"] == 1 and v["progress_pct"] == 100.0

        # Play after the end starts the lesson again from the beginning (LibVLC 3 ignores
        # play() on a finished input; test_playback_frames covers the other ways)
        process_events(qapp, 300)
        assert w.player.has_ended()
        started = time.monotonic()
        QTest.mouseClick(w.controls_widget.play_btn, Qt.MouseButton.LeftButton)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() > 1000, 10), \
            f"not playing again: {w.player.media_player.get_state()}, {w.player.get_time()} ms"
        print(f"played again: at {w.player.get_time()} ms, {time.monotonic() - started:.2f} s after the click")
        assert w.player.get_time() <= (time.monotonic() - started) * 1000 + 1500
        assert no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def test_dropped_folder_becomes_course_and_autoplays_next(qapp, real_video_files, no_modal_dialogs):
    database.initialize()
    database.set_setting("autoplay_next", "true")
    w = make_window(qapp)
    try:
        w.open_paths([str(REAL_VIDEOS)])
        w.open_paths([str(REAL_VIDEOS)])            # second drop must not create a duplicate course
        courses = database.get_all_playlists()
        assert len(courses) == 1 and courses[0]["title"] == REAL_VIDEOS.name
        lessons = database.get_videos(courses[0]["id"])
        assert [Path(v["file_path"]).name for v in lessons] == sorted(
            (p.name for p in real_video_files), key=config.natural_sort_key)
        w._play_video(lessons[0], resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.seek_to_ms(w.player.get_duration() - 2000)
        assert wait_until(qapp, lambda: (w.player.current_video or {}).get("id") == lessons[1]["id"]
                          and w.player.get_time() > 500, 20), "autoplay did not start the next lesson"
        assert database.get_video_by_id(lessons[0]["id"])["is_completed"] == 1
        shot = screenshot(qapp, "11_autoplay_next_lesson.png")
        if shot:
            print("screen:", shot)
    finally:
        dispose(qapp, w)


@pytest.mark.dbus
@pytest.mark.skipif(os.environ.get("STUDY_PLAYER_TEST_BUS") != "1" or not shutil.which("gdbus"),
                    reason="needs the private test bus of tools/run_tests.sh and gdbus")
def test_mpris_media_keys_control_playback(qapp, real_video_files, no_modal_dialogs):
    """Headset / keyboard media keys reach the player through MPRIS2 even when unfocused."""
    database.initialize()
    w = make_window(qapp)
    # gdbus prints typed values, so the empty "invalidated" array shows its D-Bus type (@as)
    monitor = subprocess.Popen(
        ["gdbus", "monitor", "--session", "--dest", "org.mpris.MediaPlayer2.StudyMediaPlayer"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def gdbus(*args):
        # Run the client in the background while the Qt loop keeps serving the bus
        p = subprocess.Popen(["gdbus", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert wait_until(qapp, lambda: p.poll() is not None, 10)
        out, err = p.communicate()
        assert p.returncode == 0, err
        return out.strip()

    dest = ["--session", "--dest", "org.mpris.MediaPlayer2.StudyMediaPlayer", "--object-path", "/org/mpris/MediaPlayer2"]
    try:
        assert w._mpris is not None
        intro = gdbus("introspect", *dest)
        assert "interface org.mpris.MediaPlayer2.Player" in intro and "PlayPause()" in intro
        w.open_paths([str(real_video_files[0])])
        assert wait_until(qapp, lambda: w.player.get_time() > 800, 15)
        status = lambda: gdbus("call", *dest, "--method", "org.freedesktop.DBus.Properties.Get",
                               "org.mpris.MediaPlayer2.Player", "PlaybackStatus")
        assert "Playing" in status()
        gdbus("call", *dest, "--method", "org.mpris.MediaPlayer2.Player.PlayPause")
        process_events(qapp, 300)
        assert not w.player.is_playing() and "Paused" in status()
        gdbus("call", *dest, "--method", "org.mpris.MediaPlayer2.Player.PlayPause")
        assert wait_until(qapp, w.player.is_playing, 5)
        meta = gdbus("call", *dest, "--method", "org.freedesktop.DBus.Properties.Get",
                     "org.mpris.MediaPlayer2.Player", "Metadata")
        print("MPRIS metadata:", meta[:200])
        assert "xesam:title" in meta and "objectpath '/org/studymediaplayer/lesson/" in meta
    finally:
        dispose(qapp, w)
        monitor.terminate()
        signals, _ = monitor.communicate(timeout=5)
    print("PropertiesChanged signals:", signals[-400:])
    # PropertiesChanged must carry the spec signature (s a{sv} as) or desktops ignore it
    assert "'PlaybackStatus': <'Paused'>" in signals and "@as []" in signals


def test_open_with_before_event_loop_embeds_video(qapp, real_video_files, no_modal_dialogs):
    """Regression: "Open With" / CLI launches started playback before the deferred window
    binding, so LibVLC opened its own top-level window instead of drawing inside the player."""
    database.initialize()
    from ui.main_window import MainWindow
    w = MainWindow()
    w.show()                                        # no event processing before playing
    try:
        w.open_paths([str(real_video_files[-1])])
        assert w.player.media_player.get_xwindow() == int(w.video_widget.winId())
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        assert w.player.media_player.get_xwindow() == int(w.video_widget.winId())
        shot = screenshot(qapp, "12_open_with_embedded.png")
        if shot:
            print("screen:", shot)
    finally:
        dispose(qapp, w)


def test_quick_note_bar_floats_above_the_libvlc_window(qapp, real_db, real_video_files, no_modal_dialogs):
    """Window mode: LibVLC draws into a native X11 window, so the quick-note bar must be a tool
    window of its own, placed over the bottom of the video, above the controls bar."""
    from PyQt6.QtCore import QPoint, QRect, Qt
    from PyQt6.QtTest import QTest
    database.relocate_playlist(70, str(REAL_VIDEOS))
    part3 = main_lecture(database.get_videos(70))
    w = make_window(qapp)
    try:
        assert not w.video_widget.uses_frame_output
        w._play_video(part3, resume=False)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() > 1500, 10)
        w.open_quick_note(1)
        bar = w.quick_note
        assert wait_until(qapp, bar.isVisible, 2)
        video = QRect(w.video_widget.mapToGlobal(QPoint(0, 0)), w.video_widget.size())
        print(f"bar {bar.geometry()} (tool window: {bar.isWindow()}) over video {video}")
        assert bar.isWindow() and video.contains(bar.geometry())
        assert bar.geometry().bottom() <= video.bottom() - 78          # the controls stay visible
        process_events(qapp, 300)
        screenshot(qapp, "x11_quick_note_bar.png")
        QTest.keyClicks(bar.input, "noted while the lecture plays")
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        assert database.get_course_notebook(70).rstrip().endswith("noted while the lecture plays")
        assert w.player.is_playing()                                    # the video kept playing
    finally:
        dispose(qapp, w)


def test_startup_lesson_is_paused_on_its_frame_and_alt_s_captures_it(qapp, real_db, real_video_files,
                                                                      no_modal_dialogs, tmp_path):
    """Window mode: the startup lesson is opened and paused at its resume point (LibVLC's own
    window shows that frame), so Alt+S captures it before Space, and nothing is saved over the
    position (regression 2026-11-22: the lesson was only attached, and Alt+S did nothing)."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    database.relocate_playlist(70, str(REAL_VIDEOS))
    part3 = main_lecture(database.get_videos(70))
    resume = part3["duration_ms"] * 49 // 100 // 1000 * 1000          # a whole second in the middle
    with database.get_connection() as conn:
        conn.execute("UPDATE videos SET last_watched = NULL")
        conn.execute("UPDATE videos SET last_position_ms = ?, last_watched = '2026-11-21 09:30:00' "
                     "WHERE id = ?", (resume, part3["id"]))
    w = make_window(qapp)
    try:
        assert not w.video_widget.uses_frame_output
        assert wait_until(qapp, lambda: w.player.cued, 12), "startup lesson not paused on its frame"
        t = w.player.get_time()
        print(f"window mode: paused at {t} ms, playing={w.player.is_playing()}")
        assert resume <= t <= resume + 1500 and not w.player.is_playing() and not w._is_video_playing
        process_events(qapp, 300)
        screenshot(qapp, "x11_startup_paused.png")
        w.activateWindow()
        w.video_widget.setFocus()
        QTest.keyClick(w.video_widget, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier)
        assert wait_until(qapp, lambda: bool(w.notes_widget.staged_snapshot_path), 3), "Alt+S captured nothing"
        snap = QImage(w.notes_widget.staged_snapshot_path)
        ref = tmp_path / "ffmpeg.png"
        subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{t / 1000:.3f}", "-i", part3["file_path"],
                        "-frames:v", "1", str(ref)], check=True)
        ref_img = QImage(str(ref)).convertToFormat(QImage.Format.Format_RGB32)
        snap = snap.convertToFormat(QImage.Format.Format_RGB32)
        total = n = 0
        for y in range(0, 1080, 6):
            for x in range(0, 1920, 6):
                a, b = snap.pixel(x, y), ref_img.pixel(x, y)
                total += sum(abs(((a >> s) & 255) - ((b >> s) & 255)) for s in (16, 8, 0))
                n += 3
        print(f"Alt+S {snap.width()}x{snap.height()} vs ffmpeg at {t / 1000:.2f}s: mean abs diff {total / n:.2f}")
        assert (snap.width(), snap.height()) == (1920, 1080) and total / n < 1.5
        process_events(qapp, 300)
        screenshot(qapp, "x11_startup_alt_s.png")
        assert database.get_video_by_id(part3["id"])["last_position_ms"] == resume
        assert no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def test_controls_bar_appears_only_together_with_the_player(qapp, real_video_files, no_modal_dialogs,
                                                            monkeypatch):
    """Window mode (Windows, X11): the controls bar is a tool window of its own, so the desktop
    shows it wherever and whenever it is told. Seen on Windows (2026-12-06): after a click on the
    taskbar the bar stood in its place before the window had zoomed back from the taskbar. Also
    found then: a media key while the player was minimized (or showing the grid) brought the bar
    up alone over the desktop (or over the grid)."""
    import ui.main_window as mw
    from PyQt6.QtCore import QPoint, QRect
    hold_ms = 1500                           # long, so a slow machine cannot outrun it
    monkeypatch.setattr(mw, "restore_animation_ms", lambda: hold_ms)
    database.initialize()
    database.set_setting("autoplay_next", "false")
    w = make_window(qapp)
    bar = w.controls_widget
    try:
        assert bar.isWindow()
        w.open_paths([str(real_video_files[0])])
        assert wait_until(qapp, lambda: w.player.get_time() > 800, 15)
        assert wait_until(qapp, bar.isVisible, 2)

        w.showMinimized()
        process_events(qapp, 200)
        assert w.isMinimized() and not bar.isVisible()
        w.player.pause()                        # what a media key / the headset does
        assert wait_until(qapp, lambda: not w._is_video_playing, 5)
        process_events(qapp, 200)
        assert not bar.isVisible(), "a media key brought the controls bar up alone on the desktop"
        w.player.play()
        assert wait_until(qapp, lambda: w._is_video_playing, 5)
        process_events(qapp, 200)
        assert not bar.isVisible()

        # Back from the taskbar: the bar waits until the desktop has animated the window back
        t0 = time.monotonic()
        w.showNormal()
        process_events(qapp, 100)
        w._on_video_mouse_activity()            # the pointer over the arriving window
        process_events(qapp, 100)
        assert not w.isMinimized() and not bar.isVisible(), "the bar arrived before the window"
        screenshot(qapp, "x11_restored_bar_waiting.png")
        assert wait_until(qapp, bar.isVisible, 4)
        waited = (time.monotonic() - t0) * 1000
        video = QRect(w.video_widget.mapToGlobal(QPoint(0, 0)), w.video_widget.size())
        print(f"bar shown {waited:.0f} ms after the restore (hold {hold_ms} ms) at {bar.geometry()}, video {video}")
        assert waited >= hold_ms - 50
        assert bar.geometry().bottom() == video.bottom() and bar.width() == video.width()
        process_events(qapp, 200)
        screenshot(qapp, "x11_restored_bar_back.png")

        # Grid / Notes Hub: a pause from a media key must not put the bar over them
        w._switch_to_grid_view()
        process_events(qapp, 100)
        assert not bar.isVisible()
        w.player.pause()
        assert wait_until(qapp, lambda: not w._is_video_playing, 5)
        process_events(qapp, 200)
        assert not bar.isVisible(), "the controls bar appeared over the grid"
        w._switch_to_player_view()
        process_events(qapp, 100)
        assert bar.isVisible()
    finally:
        dispose(qapp, w)
