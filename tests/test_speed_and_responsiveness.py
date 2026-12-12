"""Playback speed (0.25x - 4x incl. 2.75x, exact values, keys, kept between lessons and launches),
playback at high speed with real LibVLC (frame mode, real lecture video): pause / play keeps
the speed and the position and the sound keeps going at its pitch, and the responsiveness fixes
of 2026-11-29 (Notes Hub card reuse, notebook editor that no longer jumps while typing, grid
view, course name in the header, controls bar in a narrow window, playlist filter pills).

Run on the offscreen platform (tools/run_tests.sh). VERIFY_SHOT_DIR keeps PNGs for review.
"""
import array
import math
import os
import subprocess
import time
import wave
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtTest import QTest

import config
import database
from conftest import FFMPEG, HAVE_PRIVATE_DATA, REAL_VIDEOS, dispose, media_duration_ms, process_events

if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
    pytest.skip("these tests run on the offscreen platform", allow_module_level=True)

PA = 70          # the big course (real library copy where present, else tests/sample_library.py)


def _shot(widget, name):
    shots = os.environ.get("VERIFY_SHOT_DIR")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(shots) / name), "PNG")


def _window(qapp, width=1320, height=820, resume=False):
    from ui.main_window import MainWindow
    w = MainWindow(resume_last_lesson=resume)
    w.resize(width, height)
    w.show()
    process_events(qapp, 80)
    return w


def wait_until(qapp, predicate, timeout_s: float, step_ms: int = 20) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        process_events(qapp, step_ms)
    return predicate()


# --- the speed control -----------------------------------------------------------------------

def test_speed_panel_offers_every_quarter_step_including_2_75(qapp, courses_library):
    from ui.speed_control import PRESETS
    w = _window(qapp)
    try:
        button = w.controls_widget.speed_btn
        assert button.isVisible() and button.text() == "1×"
        button.click()
        panel = button.panel
        process_events(qapp, 50)
        assert panel.isVisible()
        print("chips:", [c.text() for c in panel.chips.values()])
        assert list(panel.chips) == list(PRESETS) and 2.75 in panel.chips and PRESETS[-1] == 4.0
        assert panel.chips[1.0].isChecked()
        panel.chips[2.75].click()
        assert w.player.playback_rate == pytest.approx(2.75)
        assert button.text() == "2.75×" and panel.value_label.text() == "2.75×"
        assert panel.chips[2.75].isChecked() and button.property("changed") == "yes"
        # inside the screen, above the button
        geo = panel.frameGeometry()
        assert geo.bottom() <= button.mapToGlobal(QPoint(0, 0)).y()
        _shot(panel, "speed_panel_2_75.png")
        _shot(w, "speed_button_on_controls.png")
        panel.close()
    finally:
        dispose(qapp, w)


def test_exact_speeds_fine_steps_and_limits(qapp, courses_library):
    w = _window(qapp)
    try:
        button = w.controls_widget.speed_btn
        button.open_panel()
        panel = button.panel
        panel.spin.setValue(1.85)                          # "Exact" box (applies on Enter)
        assert w.player.playback_rate == pytest.approx(1.85) and button.text() == "1.85×"
        assert not any(c.isChecked() for c in panel.chips.values())    # a custom speed
        QTest.keyClick(panel.slider, Qt.Key.Key_Right)     # slider: 0.05 steps
        assert w.player.playback_rate == pytest.approx(1.90)
        panel.plus_btn.click()
        assert w.player.playback_rate == pytest.approx(1.95)
        panel.reset_btn.click()
        assert w.player.playback_rate == 1.0 and panel.chips[1.0].isChecked()
        # limits: LibVLC 3 is silent outside 0.25x .. 4x
        w.player.set_rate(9.0)
        assert w.player.playback_rate == 4.0 and button.text() == "4×" and not panel.plus_btn.isEnabled()
        w.player.set_rate(0.1)
        assert w.player.playback_rate == 0.25 and not panel.minus_btn.isEnabled()
        assert panel.spin.maximum() == 4.0 and panel.slider.maximum() == 400
        panel.close()
    finally:
        dispose(qapp, w)


def test_speed_keys_with_real_key_presses(qapp, courses_library):
    w = _window(qapp)
    try:
        w.video_widget.setFocus()
        process_events(qapp, 20)
        for _ in range(3):
            QTest.keyClick(w.video_widget, Qt.Key.Key_BracketRight)
        assert w.player.playback_rate == pytest.approx(1.3)
        QTest.keyClick(w.video_widget, Qt.Key.Key_BracketLeft)
        assert w.player.playback_rate == pytest.approx(1.2)
        QTest.keyClick(w.video_widget, Qt.Key.Key_Greater)
        assert w.player.playback_rate == pytest.approx(1.45)
        QTest.keyClick(w.video_widget, Qt.Key.Key_Less)
        QTest.keyClick(w.video_widget, Qt.Key.Key_Less)
        assert w.player.playback_rate == pytest.approx(0.95)
        QTest.keyClick(w.video_widget, Qt.Key.Key_Equal)
        assert w.player.playback_rate == 1.0
        for _ in range(20):
            QTest.keyClick(w.video_widget, Qt.Key.Key_Greater)
        assert w.player.playback_rate == 4.0                # stops at the limit
        # typing in a text field types the characters, it does not change the speed
        search = w.playlist_widget.search_input
        search.setFocus()
        QTest.keyClicks(search, "<=>")
        assert search.text() == "<=>" and w.player.playback_rate == 4.0
        assert w.controls_widget.speed_btn.text() == "4×"
    finally:
        dispose(qapp, w)


def test_speed_is_kept_for_the_next_launch(qapp, courses_library):
    w = _window(qapp)
    try:
        w.controls_widget.speed_btn.open_panel()
        w.controls_widget.speed_btn.panel.chips[2.75].click()
        w.controls_widget.speed_btn.panel.close()
        assert wait_until(qapp, lambda: database.get_setting("playback_speed") == "2.75", 3.0)
    finally:
        dispose(qapp, w)
    w = _window(qapp)
    try:
        print("restored speed:", w.player.playback_rate, w.controls_widget.speed_btn.text())
        assert w.player.playback_rate == pytest.approx(2.75)
        assert w.controls_widget.speed_btn.text() == "2.75×"
        w._step_speed(+0.10)               # saved when the window closes, even within 0.8 s
    finally:
        dispose(qapp, w)
    assert database.get_setting("playback_speed") == "2.85"


# --- high speed with real LibVLC (frame mode) --------------------------------------------------

@pytest.fixture(scope="session")
def tone_lecture(tmp_path_factory):
    """45 s of the 1080p lecture (private copies) - or a generated 720p clip - with a steady
    440 Hz tone as its sound: any gap or pitch change in LibVLC's output is measurable. Made once
    per test session."""
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    out = tmp_path_factory.mktemp("tone_lecture") / "tone_lecture.mkv"
    real = sorted(p for p in REAL_VIDEOS.glob("*") if p.suffix.lower() in config.SUPPORTED_EXTENSIONS) \
        if HAVE_PRIVATE_DATA and REAL_VIDEOS.is_dir() else []
    if not real:
        import sample_library
        return sample_library.make_tone_lecture(out, ffmpeg=FFMPEG)
    src = real[-1]
    start = max(0.0, min(media_duration_ms(src) * 0.73, media_duration_ms(src) - 46_000) / 1000)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{start:.1f}", "-t", "45", "-i", str(src),
                    "-f", "lavfi", "-t", "45", "-i", "sine=frequency=440:sample_rate=48000",
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "libopus", "-b:a", "96k",
                    "-ac", "2", str(out)], check=True, timeout=60)
    return out


def _wav_report(path):
    """Audible duration, silent gaps inside the sound (> 30 ms) and the tone's frequency."""
    with wave.open(str(path)) as wf:
        sr, ch, n = wf.getframerate(), wf.getnchannels(), wf.getnframes()
        x = array.array("h", wf.readframes(n))[0::ch]
    win = sr // 100
    loud = [math.sqrt(sum(v * v for v in x[i:i + win]) / win) > 300 for i in range(0, len(x) - win, win)]
    if True not in loud:
        return {"audible_s": 0.0, "gaps_ms": [], "freq": 0.0}
    first, last = loud.index(True), len(loud) - 1 - loud[::-1].index(True)
    gaps, run = [], 0
    for flag in loud[first:last + 1]:
        if not flag:
            run += 1
        elif run:
            gaps.append(run * 10)
            run = 0
    seg = x[first * win:(last + 1) * win]
    zc = sum(1 for a, b in zip(seg, seg[1:]) if (a < 0) != (b < 0))
    return {"audible_s": (last - first + 1) / 100, "gaps_ms": [g for g in gaps if g > 30],
            "freq": zc / 2 / (len(seg) / sr)}


@pytest.mark.parametrize("rate", [2.75, 4.0])
def test_pause_and_play_at_high_speed_keeps_speed_position_and_sound(qapp, courses_library, tone_lecture,
                                                                    tmp_path, monkeypatch, rate):
    import vlc_player
    from ui.video_widget import VideoWidget
    wav = tmp_path / f"heard_{rate}.wav"
    monkeypatch.setenv("STUDY_PLAYER_VLC_ARGS", f"--aout=afile --audiofile-file={wav} --audiofile-wav "
                                                "--audiofile-format=s16")
    vw = VideoWidget()
    vw.resize(960, 540)
    vw.show()
    player = vlc_player.VLCPlayer()
    lesson = {"id": 0, "file_path": str(tone_lecture), "file_name": tone_lecture.name,
              "duration_ms": 0, "last_position_ms": 0}
    try:
        player.set_frame_output(vw.frame_sink)
        vw.set_has_video(True)
        player.set_rate(rate)
        assert player.load_video(lesson, resume=False, auto_play=True)
        assert wait_until(qapp, lambda: player.get_time() > 300, 10.0)
        process_events(qapp, 700)
        t0, m0 = time.monotonic(), player.get_time()
        process_events(qapp, 2000)
        speed = (player.get_time() - m0) / 1000 / (time.monotonic() - t0)
        player.pause()
        process_events(qapp, 250)
        paused_at = player.get_time()
        process_events(qapp, 700)
        still = player.get_time()
        player.play()
        assert wait_until(qapp, lambda: player.get_time() > paused_at + 50, 5.0)
        resumed_at = player.get_time()
        t1, m1 = time.monotonic(), player.get_time()
        process_events(qapp, 2000)
        speed_after = (player.get_time() - m1) / 1000 / (time.monotonic() - t1)
        rate_after = player.media_player.get_rate()
        painted = vw.frames_painted
        player.stop()
    finally:
        player.shutdown()
        dispose(qapp, vw)
    report = _wav_report(wav)
    print(f"{rate}x: speed {speed:.2f}, paused at {paused_at} (still {still}), first time after play "
          f"{resumed_at}, speed after {speed_after:.2f}, LibVLC rate after {rate_after:.2f}, "
          f"frames painted {painted}; sound {report}")
    assert speed == pytest.approx(rate, rel=0.15)
    assert still == paused_at                                     # really paused
    assert paused_at - 300 <= resumed_at <= paused_at + 1500 * rate   # continues from there
    assert rate_after == pytest.approx(rate) and speed_after == pytest.approx(rate, rel=0.2)
    assert report["audible_s"] > 3.0 and report["gaps_ms"] == []  # the sound never dropped out
    assert report["freq"] == pytest.approx(440, abs=8)            # pitch kept (not "chipmunk")


def test_the_next_lesson_keeps_the_speed(qapp, courses_library, tone_lecture, monkeypatch):
    import vlc_player
    from ui.video_widget import VideoWidget
    monkeypatch.setenv("STUDY_PLAYER_VLC_ARGS", "--aout=dummy")
    vw = VideoWidget()
    vw.resize(640, 360)
    vw.show()
    player = vlc_player.VLCPlayer()
    lesson = {"id": 0, "file_path": str(tone_lecture), "file_name": tone_lecture.name,
              "duration_ms": 0, "last_position_ms": 0}
    try:
        player.set_frame_output(vw.frame_sink)
        vw.set_has_video(True)
        player.set_rate(2.75)
        rates = []
        for _ in range(2):                                 # this lesson, then "the next one"
            assert player.load_video(lesson, resume=False, auto_play=True)
            assert wait_until(qapp, lambda: player.get_time() > 300, 10.0)
            rates.append(player.media_player.get_rate())
        player.stop()
    finally:
        player.shutdown()
        dispose(qapp, vw)
    print("LibVLC rate per lesson:", rates)
    assert rates == [pytest.approx(2.75)] * 2


def test_libvlc_is_silent_above_4x_which_is_why_the_limit_is_4x(tmp_path):
    """Documents the limit: if a future LibVLC kept the sound above 4x, MAX_PLAYBACK_RATE could
    be raised (this test would then fail and say so)."""
    import vlc
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    tone = tmp_path / "tone.mka"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-t", "20", "-i",
                    "sine=frequency=440:sample_rate=48000", "-c:a", "libopus", str(tone)],
                   check=True, timeout=30)
    rates = (4.0, 4.1)
    wavs = {rate: tmp_path / f"raw_{rate}.wav" for rate in rates}
    players = []                     # both rates play at the same time: one wait instead of two
    try:
        for rate in rates:
            inst = vlc.Instance(["--quiet", "--no-video", "--aout=afile", f"--audiofile-file={wavs[rate]}",
                                 "--audiofile-wav", "--audiofile-format=s16"])
            mp = inst.media_player_new()
            media = inst.media_new_path(str(tone))
            mp.set_media(media)
            media.release()
            players.append((rate, inst, mp))
        for _, _, mp in players:
            mp.play()
        time.sleep(0.5)
        for rate, _, mp in players:
            mp.set_rate(rate)
        time.sleep(2.5)
        for _, _, mp in players:
            mp.stop()
    finally:
        for _, inst, mp in players:
            mp.release()
            inst.release()
    audible = {}
    for rate in rates:
        with wave.open(str(wavs[rate])) as wf:
            sr, ch = wf.getframerate(), wf.getnchannels()
            x = array.array("h", wf.readframes(wf.getnframes()))[0::ch]
        tail = x[int(0.9 * sr):]                     # after the speed change took effect
        audible[rate] = sum(1 for i in range(0, len(tail) - 480, 480)
                            if max(abs(v) for v in tail[i:i + 480]) > 1000) / 100
    print("audible seconds after the change:", audible)
    assert config.MAX_PLAYBACK_RATE == 4.0
    # what is heard at 4.1x after the change is only audio decoded before it (a fraction)
    assert audible[4.0] > 1.5 and audible[4.1] < audible[4.0] / 3


# --- Notes Hub: cards are reused ---------------------------------------------------------------

def _hub(qapp, video_id):
    from ui.smart_notes_workspace import SmartNotesWorkspace
    from ui.styles import DARK_THEME
    ws = SmartNotesWorkspace()
    ws.setStyleSheet(DARK_THEME)
    ws.resize(1100, 900)
    ws.show()
    ws.set_active_video(video_id)
    assert wait_until(qapp, lambda: not ws.card_list.building(), 10.0)
    return ws


def _busiest_lesson(playlist_id):
    with database.get_connection() as c:
        return c.execute("SELECT n.video_id FROM notes n JOIN videos v ON v.id = n.video_id "
                         "WHERE v.playlist_id = ? GROUP BY n.video_id ORDER BY COUNT(*) DESC, n.video_id",
                         (playlist_id,)).fetchone()[0]


def test_switching_lesson_and_course_timeline_reuses_the_cards(qapp, notes_library):
    vid = _busiest_lesson(PA)
    ws = _hub(qapp, vid)
    try:
        course_cards = ws.visible_cards()
        expected = database.search_notes(playlist_id=PA)
        assert [c.note["id"] for c in course_cards] == [n["id"] for n in expected]
        timings = []
        for _ in range(3):
            t = time.perf_counter()
            ws.scope_lesson_btn.click()
            process_events(qapp, 0)
            timings.append(("lesson", (time.perf_counter() - t) * 1000))
            lesson_cards = ws.visible_cards()
            assert [c.note["id"] for c in lesson_cards] == [n["id"] for n in database.search_notes(video_id=vid)]
            assert all(any(c is k for k in course_cards) for c in lesson_cards)   # the same widgets
            assert not any(c.video_title_lbl.isVisible() for c in lesson_cards)
            t = time.perf_counter()
            ws.scope_course_btn.click()
            process_events(qapp, 0)
            timings.append(("course", (time.perf_counter() - t) * 1000))
            again = ws.visible_cards()
            assert len(again) == len(course_cards) and all(a is b for a, b in zip(again, course_cards))
        print(f"{len(course_cards)} cards; switch times (ms):", [(k, round(v, 1)) for k, v in timings])
        # measured ~10 ms (lesson) / ~40-60 ms (course) here, 70 / 1170 ms before the fix
        assert max(v for _, v in timings) < 400
        _shot(ws, "notes_hub_course_timeline.png")
    finally:
        dispose(qapp, ws)


def _search_word(playlist_id) -> str:
    """A word that is in some, but not all, of the course's notes (read from the data)."""
    from collections import Counter
    notes = database.search_notes(playlist_id=playlist_id)
    # ASCII only: QTest.keyClicks aborts on characters it cannot type (e.g. Turkish "ı")
    counts = Counter(w for n in notes for w in {w.lower() for w in n["note_text"].split()
                                                 if len(w) >= 4 and w.isascii() and w.isalpha()})
    return next(w for w, c in counts.most_common() if 1 < c < len(notes))


def test_notes_hub_search_runs_when_typing_pauses(qapp, notes_library):
    ws = _hub(qapp, _busiest_lesson(PA))
    try:
        before = len(ws.visible_cards())
        ws.search_edit.setFocus()
        word = _search_word(PA)
        QTest.keyClicks(ws.search_edit, word)
        assert len(ws.visible_cards()) == before and ws._search_timer.isActive()   # not per key
        expected = [n["id"] for n in database.search_notes(query=word, playlist_id=PA)]
        assert wait_until(qapp, lambda: [c.note["id"] for c in ws.visible_cards()] == expected, 2.0)
        print(f"a word from the notes: {len(expected)} of {before} notes")
        assert 0 < len(expected) < before
        ws.search_edit.clear()
        assert wait_until(qapp, lambda: len(ws.visible_cards()) == before, 2.0)
    finally:
        dispose(qapp, ws)


def test_slide_images_are_decoded_small_in_the_background(qapp, notes_library):
    from ui.smart_notes_workspace import SlideThumbnail
    ws = _hub(qapp, _busiest_lesson(PA))
    try:
        thumbs = [t for c in ws.visible_cards() for t in c.findChildren(SlideThumbnail)]
        assert len(thumbs) >= 40
        assert wait_until(qapp, lambda: all(t.is_loaded() for t in thumbs), 15.0)
        biggest = max(max(t._source.width(), t._source.height()) for t in thumbs)
        print(f"{len(thumbs)} slides decoded, largest decoded side {biggest} px (files are up to 1920 px)")
        assert biggest <= 2 * 320
    finally:
        dispose(qapp, ws)


def test_image_cache_reloads_a_changed_file(qapp, tmp_path):
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QColor, QImage
    from ui.image_cache import image_cache
    path = tmp_path / "slide.jpg"
    img = QImage(1920, 1080, QImage.Format.Format_RGB32)
    img.fill(QColor("#FF0000"))
    img.save(str(path), "JPG")
    cache = image_cache()
    box = QSize(230, 130)
    got = []
    assert cache.request(str(path), box, lambda im: got.append(im)) is None
    assert wait_until(qapp, lambda: cache.cached(str(path), box) is not None, 5.0)
    first = cache.cached(str(path), box)
    assert first.width() <= 230 and first.height() <= 130
    assert QColor(first.pixel(10, 10)).red() > 200
    time.sleep(0.01)
    img.fill(QColor("#0000FF"))                    # e.g. the slide was annotated
    img.save(str(path), "JPG")
    os.utime(path, ns=(time.time_ns(), time.time_ns()))
    assert cache.request(str(path), box) is None   # a new version: decoded again
    assert wait_until(qapp, lambda: cache.cached(str(path), box) is not None, 5.0)
    assert QColor(cache.cached(str(path), box).pixel(10, 10)).blue() > 200


# --- the notebook editor no longer jumps while typing --------------------------------------------

@pytest.mark.parametrize("workspace_style, width", [(True, 280), (True, 372), (True, 408),
                                                    (False, 252), (False, 352), (False, 384)])
def test_notebook_editor_stays_still_while_typing(qapp, courses_library, workspace_style, width):
    """At these widths the ＋ used to wrap onto another line on every keystroke ("Saving..." and
    "Auto-saved" had different widths) and the editor jumped up and down (found 2026-11-29)."""
    from ui.notebooks import NotebookPanel
    from ui.styles import DARK_THEME
    database.create_notebook(PA, "Ideas")
    database.create_notebook(PA, "Entry rules")
    panel = NotebookPanel(workspace_style=workspace_style)
    panel.setStyleSheet(DARK_THEME)
    panel.resize(width, 500)
    panel.show()
    panel.set_course(PA)
    process_events(qapp, 20)
    try:
        ed = panel.editor
        ed.setFocus()
        ed.moveCursor(ed.textCursor().MoveOperation.End)
        where = lambda: (ed.geometry(), panel.tabs.add_btn.mapTo(panel, QPoint(0, 0)), panel.status.size())
        start = where()
        QTest.keyClick(ed, Qt.Key.Key_A)
        process_events(qapp, 5)
        typing = where()
        assert panel.status.text() == "Saving…"
        process_events(qapp, 500)
        saved = where()
        assert panel.status.text() == "✓ Saved"
        print(f"width {width}: editor {start[0].y()} / {typing[0].y()} / {saved[0].y()}, ＋ {start[1]} / {typing[1]}")
        assert start == typing == saved
        assert database.get_course_notebook(PA).rstrip().endswith("a")
    finally:
        dispose(qapp, panel)


def test_hidden_notebook_view_loads_the_text_only_when_shown(qapp, courses_library):
    """The drawer and the Notes Hub show the same notebook; a save in one used to make the other
    (hidden) one parse the whole notebook and decode its images again, on every pause in typing."""
    from ui.notebooks import NotebookPanel
    shown, hidden = NotebookPanel(), NotebookPanel()
    shown.resize(400, 400)
    shown.show()
    for p in (shown, hidden):
        p.set_course(PA)
    loads = []
    original = hidden.editor.set_content_markdown
    hidden.editor.set_content_markdown = lambda text: (loads.append(text), original(text))
    try:
        shown.editor.setPlainText("typed while the other view is hidden")
        shown.flush_pending_saves()
        process_events(qapp, 20)
        assert loads == [] and hidden.is_stale()
        hidden.resize(400, 400)
        hidden.show()
        process_events(qapp, 20)
        assert len(loads) == 1 and hidden.editor.toPlainText() == "typed while the other view is hidden"
        assert not hidden.is_stale()
    finally:
        dispose(qapp, shown)
        dispose(qapp, hidden)


# --- course grid, header, controls bar, playlist pills ----------------------------------------------

def test_grid_view_lists_every_lesson_and_resizes_without_rebuilding(qapp, notes_library, monkeypatch):
    w = _window(qapp, resume=False)
    played = []
    monkeypatch.setattr(w, "_play_video", lambda video, resume=True: played.append(video["id"]))
    w.grid_overview_widget.video_selected.disconnect()
    w.grid_overview_widget.video_selected.connect(lambda v: w._play_video(v))
    try:
        w.course_combo.setCurrentIndex(w.course_combo.findData(PA))
        t = time.perf_counter()
        w._switch_to_grid_view()
        process_events(qapp, 0)
        open_ms = (time.perf_counter() - t) * 1000
        grid = w.grid_overview_widget.grid
        lessons = database.get_videos(PA)
        assert grid.count() == len(lessons)
        items = [grid.item(i) for i in range(grid.count())]
        repaints = []
        for _ in range(3):
            t = time.perf_counter()
            w.repaint()
            repaints.append((time.perf_counter() - t) * 1000)
        repaint_ms = sorted(repaints)[1]
        timings = []
        for width in (1000, 1320, 900, 1600):
            t = time.perf_counter()
            w.resize(width, 820)
            process_events(qapp, 0)
            w.repaint()
            timings.append((width, round((time.perf_counter() - t) * 1000, 1)))
            assert all(grid.item(i) is items[i] for i in range(grid.count()))      # not rebuilt
        # A resize step lays the cards out again and paints the window (twice: when the resize
        # is processed, and repaint()), 2.5-4 plain repaints on Linux. The limit follows this
        # machine's speed of painting: resize steps took 280-355 ms on GitHub's Windows machine
        # (the headless platform draws text with FreeType there, conftest) and 340-400 ms on its
        # Intel Mac, against 20-30 ms on Linux. Rebuilding the cards, which this guards against,
        # took ~425 ms per step on a PC that repaints this window in ~5 ms.
        limit = max(300.0, 8 * repaint_ms)
        report = (f"grid of {grid.count()} lessons: opened in {open_ms:.1f} ms, plain repaint "
                  f"{repaint_ms:.1f} ms, resizes (ms) {timings}, limit {limit:.0f} ms")
        print(report)
        assert max(ms for _, ms in timings) < limit, report
        _shot(w, "grid_view.png")
        rect = grid.visualItemRect(grid.item(2))
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        process_events(qapp, 20)
        assert played == [lessons[2]["id"]]
    finally:
        dispose(qapp, w)


def test_course_name_is_shown_in_full_or_shortened_with_an_ellipsis(qapp, courses_library):
    with database.get_connection() as c:
        c.execute("UPDATE playlists SET title = ? WHERE id = ?", ("Statistics Masterclass Part 2", PA))
    w = _window(qapp, 1320)
    try:
        w.course_combo.setCurrentIndex(w.course_combo.findData(PA))
        process_events(qapp, 30)
        shown = w.course_combo.displayed_text()
        print("1320 px window:", repr(shown), "combo width", w.course_combo.width())
        assert shown == "📁 Statistics Masterclass Part 2"
        _shot(w.top_bar, "header_course_name.png")
        long_name = "Statistics Masterclass - Advanced Regression, Sampling and Experimental Design"
        with database.get_connection() as c:
            c.execute("UPDATE playlists SET title = ? WHERE id = ?", (long_name, PA))
        w._populate_course_dropdown()
        w.course_combo.setCurrentIndex(w.course_combo.findData(PA))
        w.resize(860, 820)
        process_events(qapp, 50)
        shown = w.course_combo.displayed_text()
        print("860 px window:", repr(shown), "combo width", w.course_combo.width())
        assert shown.endswith("…") and shown.startswith("📁 Statistics")
        from ui.custom_dialogs import plain_tooltip
        assert w.course_combo.itemData(w.course_combo.currentIndex(), Qt.ItemDataRole.ToolTipRole) == \
            plain_tooltip(f"📁 {long_name}")
        _shot(w.top_bar, "header_course_name_narrow.png")
    finally:
        dispose(qapp, w)


@pytest.mark.parametrize("video_width", [500, 560, 640, 720, 900])
def test_controls_bar_never_overlaps_in_a_narrow_video_area(qapp, courses_library, video_width):
    w = _window(qapp, 1600, 860)
    try:
        w._toggle_notes()
        others = w.player_splitter.width() - video_width - 2 * w.player_splitter.handleWidth()
        w.player_splitter.setSizes([video_width, others // 2, others - others // 2])
        process_events(qapp, 80)
        w._reposition_controls_overlay()
        process_events(qapp, 30)
        bar = w.controls_widget
        row = [x for x in bar._row_widgets if x.isVisible()]
        rects = [QRect(x.mapTo(bar, QPoint(0, 0)), x.size()) for x in row]
        overlaps = [(a.objectName() or type(a).__name__, b.objectName() or type(b).__name__)
                    for i, (a, ra) in enumerate(zip(row, rects)) for b, rb in zip(row[i + 1:], rects[i + 1:])
                    if ra.intersects(rb)]
        outside = [x.objectName() for x, r in zip(row, rects) if r.right() > bar.width() or r.left() < 0]
        hidden = [x.objectName() or x.text() for x in bar._row_widgets if not x.isVisible()]
        print(f"video {w.left_col.width()} px, bar {bar.width()} px: hidden {hidden}")
        assert overlaps == [] and outside == []
        assert bar.play_btn.isVisible() and bar.speed_btn.isVisible() and bar.time_label.isVisible()
        assert bar.fullscreen_btn.isVisible() and bar.vol_btn.isVisible()
        _shot(w, f"controls_bar_{video_width}px.png")
    finally:
        dispose(qapp, w)


def test_playlist_filter_pills_are_all_visible_in_a_narrow_sidebar(qapp, courses_library):
    w = _window(qapp, 1320)
    try:
        pl = w.playlist_widget
        w.player_splitter.setSizes([w.player_splitter.width() - 290, 290, 0])
        process_events(qapp, 50)
        box = pl.filter_container
        pills = [pl.pill_all, pl.pill_in_progress, pl.pill_unwatched, pl.pill_completed]
        for p in pills:
            r = QRect(p.mapTo(box, QPoint(0, 0)), p.size())
            print(p.text(), r, "container", box.size())
            assert p.isVisible() and box.rect().contains(r)
        _shot(pl, "playlist_pills_narrow.png")
    finally:
        dispose(qapp, w)


def test_shortcut_list_matches_the_menus(qapp, courses_library):
    from PyQt6.QtGui import QAction
    from ui.help_dialogs import ShortcutsDialog
    w = _window(qapp)
    dlg = ShortcutsDialog(w)
    try:
        listed = " ".join(keys for keys, _ in dlg.rows).replace(" ", "")
        missing = []
        for act in w.findChildren(QAction):
            seq = act.shortcut().toString()
            if seq and seq.replace(" ", "") not in listed:
                missing.append((act.text(), seq))
        print("menu shortcuts not in the list:", missing)
        assert missing == []
        _shot(dlg, "keyboard_shortcuts.png")
    finally:
        dlg.close()
        dispose(qapp, w)
