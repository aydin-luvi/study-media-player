"""What a person sees after each thing they do, in each state of the player (audit of
2026-12-13, after a user found that a finished lesson could not be played again): pausing
twice, pausing while a lesson is still opening, Play with nothing loaded, a damaged file, a file
cut off before the length its header gives, a skip right after opening a lesson, and the
player's keys after a click on the playlist, a slider or the course menu.

Frame mode (the offscreen platform) with real LibVLC, the lecture files and real key / mouse
events; every check here failed on the code published as 1.0.0."""
import os
import subprocess
import time

import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import config
import database
from conftest import FFMPEG, REAL_VIDEOS, dispose, main_lecture, process_events

if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
    pytest.skip("frame-mode tests run on the offscreen platform", allow_module_level=True)


@pytest.fixture
def dialogs(monkeypatch):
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


def make_window(qapp, resume_last_lesson=True):
    from ui.main_window import MainWindow
    database.set_setting("autoplay_next", "false")
    w = MainWindow(resume_last_lesson=resume_last_lesson)
    w.resize(1320, 820)
    w.show()
    w.activateWindow()
    process_events(qapp, 300)
    return w


def lecture():
    database.relocate_playlist(70, str(REAL_VIDEOS))
    return main_lecture(database.get_videos(70))


def moving(qapp, w, ms=800) -> bool:
    t0 = w.player.get_time()
    process_events(qapp, ms)
    return w.player.get_time() > t0 + ms // 2


def shows_play_button(w) -> bool:
    """The controls bar offers Play (the lesson is not playing for the user)."""
    bar = w.controls_widget
    return not w._is_video_playing and bar.play_btn.icon().cacheKey() == bar._play_icon.cacheKey()


def test_pause_never_starts_a_lesson(qapp, real_db, real_video_files, dialogs):
    """LibVLC's own pause() switches: a Pause key (Windows media key, the Pause/Break key) on a
    paused lesson started it. A Pause or Space while a lesson was still opening was lost: it
    played on (Space) or played while the bar said paused (Pause). Play with nothing loaded
    switched the bar to "playing"."""
    lesson = lecture()
    w = make_window(qapp)
    try:
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.pause()
        process_events(qapp, 400)
        w.player.pause()                                   # Pause again
        assert not moving(qapp, w, 1200) and shows_play_button(w)

        w._play_video(lesson, resume=False)                # Space at once, while it opens
        QTest.keyClick(w, Qt.Key.Key_Space)
        process_events(qapp, 1500)
        assert not moving(qapp, w) and shows_play_button(w), w.player.media_player.get_state()
        QTest.keyClick(w, Qt.Key.Key_Space)                # and Space plays it again
        assert wait_until(qapp, lambda: w.player.is_playing(), 5) and moving(qapp, w)

        w._play_video(lesson, resume=False)                # a Pause (media key) while it opens
        w.player.pause()
        process_events(qapp, 1500)
        assert not moving(qapp, w) and shows_play_button(w)
    finally:
        dispose(qapp, w)

    w = make_window(qapp, resume_last_lesson=False)        # nothing loaded
    try:
        assert w.player.current_video is None
        assert w.player.play() is False
        process_events(qapp, 300)
        assert shows_play_button(w)
    finally:
        dispose(qapp, w)


def test_a_damaged_file_and_a_cut_off_file(qapp, real_db, real_video_files, tmp_path, dialogs):
    """A damaged file: LibVLC reports no error, it just ends at 0 s - the player showed black,
    said nothing and marked the lesson completed. A file that ends before the length in its
    header (an unfinished download): the bar kept saying "playing", the screen was kept awake,
    and the next press of that button started the lesson from the beginning."""
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    broken = tmp_path / "damaged lesson.mp4"
    broken.write_bytes(bytes((i * 7919) % 251 for i in range(300_000)))
    w = make_window(qapp, resume_last_lesson=False)
    try:
        w.open_paths([str(broken)])
        assert wait_until(qapp, lambda: bool(dialogs), 10), "no message for a file that cannot be played"
        assert dialogs[-1][0] == "Playback Error" and broken.name in dialogs[-1][1]
        lesson_id = w.player.current_video["id"]
        assert database.get_video_by_id(lesson_id)["is_completed"] == 0
        assert shows_play_button(w)
        QTest.mouseClick(w.controls_widget.play_btn, Qt.MouseButton.LeftButton)
        assert wait_until(qapp, lambda: len(dialogs) == 2, 10), "Play did nothing"   # tried again
        assert database.get_video_by_id(lesson_id)["is_completed"] == 0
    finally:
        dispose(qapp, w)

    src = real_video_files[-1]
    cut = tmp_path / "cut off lesson.mkv"
    start = f"{media_duration_s(src) * 0.05:.1f}"
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-ss", start, "-t", "20", "-i", str(src),
                    "-c", "copy", str(cut)], check=True, timeout=120)
    data = cut.read_bytes()
    cut.write_bytes(data[: len(data) * 55 // 100])
    shown_before = len(dialogs)
    w = make_window(qapp, resume_last_lesson=False)
    try:
        finished = []
        w.player.media_finished.connect(lambda: finished.append(True))
        w.open_paths([str(cut)])
        assert wait_until(qapp, lambda: w.player.get_time() > 500, 15)
        header_ms = w.player.get_duration()
        w.player.seek_to_ms(header_ms * 2 // 5)
        assert wait_until(qapp, lambda: bool(finished), 20), "the end was not reported"
        process_events(qapp, 300)
        ended_at = w.player.media_player.get_time()
        print(f"header {header_ms} ms, the file ends at {ended_at} ms")
        assert ended_at < header_ms - 3000
        v = database.get_video_by_id(w.player.current_video["id"])
        assert shows_play_button(w)
        assert v["is_completed"] == 0 and abs(v["last_position_ms"] - ended_at) < 1500
        assert w._screen_inhibitor is None or not w._screen_inhibitor.active
        assert len(dialogs) == shown_before
    finally:
        dispose(qapp, w)


def media_duration_s(path) -> float:
    from conftest import media_duration_ms
    return media_duration_ms(path) / 1000


def test_a_skip_right_after_opening_a_lesson(qapp, real_db, real_video_files, dialogs):
    """→ pressed while a lesson was still opening: LibVLC says 0 s then, and the jump to the
    saved place came afterwards and undid the skip."""
    lesson = lecture()
    saved = lesson["duration_ms"] * 3 // 10
    database.update_video_progress(lesson["id"], saved, lesson["duration_ms"])
    w = make_window(qapp)
    try:
        started = time.monotonic()
        w._play_video(lesson, resume=True)
        QTest.keyClick(w, Qt.Key.Key_Right)
        assert wait_until(qapp, lambda: w.player.get_time() > saved, 10)
        process_events(qapp, 1000)
        watched = (time.monotonic() - started) * 1000
        t = w.player.get_time()
        print(f"saved {saved} ms, → at once: at {t} ms after {watched:.0f} ms")
        assert saved + 5000 - 500 <= t <= saved + 5000 + watched + 500
    finally:
        dispose(qapp, w)


PLAYER_KEYS = (("K", Qt.Key.Key_K, lambda w, seeks: w.player.play_wanted),
               ("M", Qt.Key.Key_M, lambda w, seeks: w.player.is_muted),
               ("F", Qt.Key.Key_F, lambda w, seeks: w.isFullScreen()),
               ("F", Qt.Key.Key_F, lambda w, seeks: w.isFullScreen()),
               ("→", Qt.Key.Key_Right, lambda w, seeks: len(seeks)),
               ("←", Qt.Key.Key_Left, lambda w, seeks: len(seeks)),
               ("↓", Qt.Key.Key_Down, lambda w, seeks: w.player.current_volume),
               ("↑", Qt.Key.Key_Up, lambda w, seeks: w.player.current_volume))


def keys_that_did_nothing(qapp, w) -> list:
    """Each player key, sent where the keyboard focus is (where a real key press goes); the
    effects are read from the player's own state, not from the moving playback time."""
    seeks = []
    w.player.seeked.connect(seeks.append)
    w.player.set_volume(50)
    dead = []
    try:
        for name, key, probe in PLAYER_KEYS:
            before = probe(w, seeks)
            target = QApplication.focusWidget() or w
            QTest.keyClick(target, key)
            process_events(qapp, 150)
            if probe(w, seeks) == before:
                dead.append(f"{name} (to {type(target).__name__})")
    finally:
        w.player.seeked.disconnect(seeks.append)
    return dead


def test_the_player_keys_work_wherever_the_focus_is(qapp, real_db, real_video_files, dialogs):
    """After a click on a lesson in the playlist, the list kept the keyboard focus and took K, M,
    F, → and ↑ / ↓ for itself (it jumped to a lesson starting with that letter); the volume
    slider took the arrow keys; closing the notes drawer gave the focus to the course menu, where
    ↑ / ↓ switched the course. The drawer's ✕ left the header's Notes button on (the drawer came
    back after fullscreen), and the grid's "Back to Player" left the header on the grid."""
    lesson = lecture()
    w = make_window(qapp)
    try:
        lw = w.playlist_widget.list_widget
        item = next(lw.item(i) for i in range(lw.count())
                    if (lw.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("id") == lesson["id"])
        lw.scrollToItem(item)
        process_events(qapp, 100)
        QTest.mouseClick(lw.viewport(), Qt.MouseButton.LeftButton, pos=lw.visualItemRect(item).center())
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.seek_to_ms(w.player.get_duration() // 3)
        process_events(qapp, 500)
        assert QApplication.focusWidget() is lw
        assert keys_that_did_nothing(qapp, w) == []

        s = w.controls_widget.volume_slider
        QTest.mouseClick(s, Qt.MouseButton.LeftButton, pos=QPoint(s.width() * 3 // 4, s.height() // 2))
        process_events(qapp, 300)
        assert keys_that_did_nothing(qapp, w) == []

        course = w.course_combo.currentData()
        QTest.mouseClick(w.btn_notes_toggle, Qt.MouseButton.LeftButton)       # open: typing in it
        process_events(qapp, 300)
        QTest.mouseClick(w.notes_widget.close_btn, Qt.MouseButton.LeftButton)  # its ✕
        process_events(qapp, 300)
        assert not w.notes_widget.isVisible() and not w.btn_notes_toggle.isChecked()
        assert keys_that_did_nothing(qapp, w) == []
        assert w.course_combo.currentData() == course and not w.notes_widget.isVisible()

        w._switch_to_grid_view()
        process_events(qapp, 300)
        QTest.mouseClick(w.grid_overview_widget.back_to_player_btn, Qt.MouseButton.LeftButton)
        process_events(qapp, 300)
        assert w.view_stack.currentIndex() == 0 and w.btn_player_view.isChecked()
        assert not w.btn_grid_view.isChecked() and w.controls_widget.isVisible()
        assert dialogs == []
    finally:
        dispose(qapp, w)


def test_next_and_autoplay_follow_the_playing_course(qapp, real_db, real_video_files, dialogs):
    """Next, Previous and autoplay took the course shown in the list: with another course chosen
    in the header while a lesson played, autoplay stopped at its end and Next did nothing. They
    also went to a lesson whose file is missing (autoplay stopped with a "not found" dialog)."""
    database.relocate_playlist(70, str(REAL_VIDEOS))
    course = database.get_videos(70)
    playable = [i for i, v in enumerate(course) if os.path.isfile(v["file_path"])]
    a = playable[0]
    after = course[a + 1]
    if os.path.isfile(after["file_path"]):              # make the lesson after it a missing one
        with database.get_connection() as conn:
            conn.execute("UPDATE videos SET file_path = ? WHERE id = ?",
                         (str(REAL_VIDEOS / "gone" / "lesson that is not here.mp4"), after["id"]))
    c = next(v for v in course[a + 2:] if os.path.isfile(v["file_path"]))
    database.set_setting("autoplay_next", "true")
    w = make_window(qapp)
    try:
        w.controls_widget.set_autoplay_enabled(True)
        w._play_video(course[a], resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        other = next(w.course_combo.itemData(i) for i in range(w.course_combo.count())
                     if w.course_combo.itemData(i) != 70)
        w.course_combo.setCurrentIndex(w.course_combo.findData(other))   # browsing another course
        process_events(qapp, 200)
        assert w.playlist_widget.get_next_video()["id"] == c["id"]
        assert w.playlist_widget.get_prev_video() is None or \
            w.playlist_widget.get_prev_video()["playlist_id"] == 70
        w.player.seek_to_ms(w.player.get_duration() - 1500)
        assert wait_until(qapp, lambda: (w.player.current_video or {}).get("id") == c["id"]
                          and w.player.get_time() > 300, 15), "autoplay did not go on"
        assert dialogs == []
    finally:
        dispose(qapp, w)


def test_a_note_of_the_lesson_in_the_player_is_a_jump(qapp, real_db, real_video_files, dialogs):
    """Clicking a note's time opened its lesson again even when it was the lesson in the player:
    the picture went black, the lesson showed its first second, then jumped to the note."""
    lesson = lecture()
    w = make_window(qapp)
    try:
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.pause()
        target = lesson["duration_ms"] * 3 // 5
        note_id = database.add_note(lesson["id"], target, "a moment to come back to")
        w.notes_widget.set_video(lesson["id"], lesson["playlist_id"])
        reopened = []
        w.player.input_starting.connect(lambda *_: reopened.append(1))
        card = next(c for c in w.notes_widget.card_list.listed() if c.note["id"] == note_id)
        QTest.mouseClick(card.ts_btn, Qt.MouseButton.LeftButton)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() > target, 5)
        assert reopened == [] and target <= w.player.get_time() < target + 3000
        assert w.video_widget.frame_sink.has_frame()
    finally:
        dispose(qapp, w)


def test_a_note_of_a_lesson_that_cannot_open_leaves_the_playing_lesson_alone(qapp, real_db, real_video_files,
                                                                           tmp_path, dialogs):
    """A note's time sent "open its lesson" and, at once, "jump to the time" to the player. When
    the note's lesson could not be opened (its file missing), the lesson playing went on - and
    jumped to the other lesson's note time."""
    lesson = lecture()
    database.add_videos_to_playlist(lesson["playlist_id"], [str(tmp_path / "moved away.mp4")])
    gone = next(v for v in database.get_videos(lesson["playlist_id"]) if v["file_name"] == "moved away.mp4")
    w = make_window(qapp)
    try:
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.pause()
        process_events(qapp, 300)
        before = w.player.get_time()
        far = lesson["duration_ms"] * 4 // 5
        note_id = database.add_note(gone["id"], far, "a note of the lesson whose file moved")
        w.notes_widget.set_video(gone["id"], gone["playlist_id"])
        card = next(c for c in w.notes_widget.card_list.listed() if c.note["id"] == note_id)
        QTest.mouseClick(card.ts_btn, Qt.MouseButton.LeftButton)
        process_events(qapp, 800)
        print("dialogs:", [d[0] for d in dialogs], "time before", before, "after", w.player.get_time())
        assert dialogs and "not available" in dialogs[-1][1]           # it says why it did not open
        assert w.player.current_video["id"] == lesson["id"]
        assert abs(w.player.get_time() - before) < 2000, "the playing lesson jumped to the other note's time"
    finally:
        dispose(qapp, w)


def test_a_double_click_on_the_playing_lesson_does_not_open_it_again(qapp, real_db, real_video_files, dialogs):
    """A double click in the list (or on a grid card) is a click and then a double click: the
    lesson was opened twice - the picture went black and it jumped back to its saved place. A
    click on the lesson in the player now lets it play on (a paused one plays)."""
    lesson = lecture()
    w = make_window(qapp)
    try:
        w._load_active_course(lesson["playlist_id"])
        w._play_video(lesson, resume=False)
        assert wait_until(qapp, lambda: w.player.get_time() > 2500, 15)
        reopened = []
        w.player.input_starting.connect(lambda *_: reopened.append(1))
        lw = w.playlist_widget.list_widget
        item = next(lw.item(i) for i in range(lw.count())
                    if (lw.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("id") == lesson["id"])
        lw.scrollToItem(item)
        process_events(qapp, 50)
        spot = lw.visualItemRect(item).center()
        before = w.player.get_time()
        QTest.mouseClick(lw.viewport(), Qt.MouseButton.LeftButton, pos=spot)
        QTest.mouseDClick(lw.viewport(), Qt.MouseButton.LeftButton, pos=spot)
        process_events(qapp, 800)
        print("reopened:", len(reopened), "time", before, "->", w.player.get_time())
        assert reopened == [] and w.player.get_time() >= before
        w.player.pause()
        process_events(qapp, 300)
        QTest.mouseClick(lw.viewport(), Qt.MouseButton.LeftButton, pos=spot)    # a paused one plays
        assert wait_until(qapp, lambda: w.player.is_playing(), 5) and reopened == []
    finally:
        dispose(qapp, w)


def test_reset_progress_of_the_playing_lesson_and_slides_for_another_lessons_note(qapp, real_db, real_video_files,
                                                                                tmp_path, dialogs, monkeypatch):
    """Reset Progress on the lesson that was playing: it played on and saved its place again a
    moment later, so the reset was undone without a word; now it starts over. "+ Slide" on a note
    of another lesson attached the playing lesson's picture without a word; now it asks."""
    from ui.custom_dialogs import DarkMessageBox
    lesson = lecture()
    other = next(v for v in database.get_videos(lesson["playlist_id"]) if v["id"] != lesson["id"])
    monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(lambda cls, *a, **k: True))
    answers, asked = [DarkMessageBox.StandardButton.No], []
    monkeypatch.setattr(DarkMessageBox, "question",
                        classmethod(lambda cls, parent, title, text, *a: asked.append(text) or answers[0]))
    w = make_window(qapp)
    try:
        w._load_active_course(lesson["playlist_id"])
        w._play_video(lesson, resume=False)
        target = lesson["duration_ms"] // 2
        assert wait_until(qapp, lambda: w.player.get_time() > 1000, 15)
        w.player.seek_to_ms(target)
        assert wait_until(qapp, lambda: w.player.get_time() > target, 10)
        w.player.save_current_progress()
        assert database.get_video_by_id(lesson["id"])["last_position_ms"] >= target
        row = next(v for v in database.get_videos(lesson["playlist_id"]) if v["id"] == lesson["id"])
        w.playlist_widget._confirm_reset_lesson(row)
        process_events(qapp, 1500)
        w.player.save_current_progress()                       # what the player does every few seconds
        saved = database.get_video_by_id(lesson["id"])
        print("after reset: player", w.player.get_time(), "saved", saved["last_position_ms"], saved["progress_pct"])
        assert w.player.get_time() < target // 2 and saved["last_position_ms"] < target // 2

        note_id = database.add_note(other["id"], 5_000, "a note of another lesson")
        w.player.pause()
        process_events(qapp, 300)
        w._on_add_snapshot_to_note(note_id)                    # answered No
        assert asked and other["title"] in asked[-1]
        assert not (database.get_note_by_id(note_id).get("snapshot_path") or "").strip()
        answers[0] = DarkMessageBox.StandardButton.Yes
        w._on_add_snapshot_to_note(note_id)
        assert (database.get_note_by_id(note_id).get("snapshot_path") or "").strip()
        own = database.add_note(lesson["id"], 5_000, "a note of the playing lesson")
        asked.clear()
        w._on_add_snapshot_to_note(own)                        # its own lesson: no question
        assert asked == [] and (database.get_note_by_id(own).get("snapshot_path") or "").strip()
    finally:
        dispose(qapp, w)
