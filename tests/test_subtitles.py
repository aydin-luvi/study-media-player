"""Subtitles (ui/subtitles.py) with real LibVLC in frame mode, on generated lessons: a dark 10 s
video and subtitle files written by the test. Whether a subtitle is on screen is measured on the
pictures LibVLC hands over (it draws the subtitles into them): the share of white pixels in
their lower part (the background is dark blue).
Set VERIFY_SHOT_DIR to keep PNGs."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest

import config
import database
from conftest import FFMPEG, dispose, process_events

if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
    pytest.skip("subtitle tests run on the offscreen platform (frame mode)", allow_module_level=True)

SECONDS = 10
SHOWN = 0.002            # white share above this: a subtitle line is on screen (none: 0.0)


def srt(text: str, start: str = "00:00:00,000", end: str = "00:00:10,000") -> str:
    return f"1\n{start} --> {end}\n{text}\n"


@pytest.fixture
def lesson_folder(tmp_path):
    """A folder with lesson.mp4 (and the test's subtitle files next to it)."""
    if not FFMPEG:
        pytest.skip("ffmpeg is needed to make the lesson")
    folder = tmp_path / "course"
    folder.mkdir()
    make_video(folder / "lesson.mp4")
    return folder


def make_video(path: Path):
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi",
                    "-i", f"color=c=0x203040:s=1280x720:r=25:d={SECONDS}",
                    "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "ultrafast",
                    "-tune", "stillimage", "-g", "25", "-pix_fmt", "yuv420p", "-an", str(path)],
                   check=True, timeout=120)


def wait_until(qapp, predicate, timeout_s: float, step_ms: int = 40) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        process_events(qapp, step_ms)
    return predicate()


def white_share(img: QImage) -> float:
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    hit = n = 0
    for y in range(int(img.height() * 0.55), img.height(), 3):
        for x in range(0, img.width(), 3):
            p = img.pixel(x, y)
            n += 1
            hit += all(((p >> s) & 255) > 200 for s in (16, 8, 0))
    return hit / max(1, n)


def mean_abs_diff(a: QImage, b: QImage, step: int = 3) -> float:
    a = a.convertToFormat(QImage.Format.Format_RGB32)
    b = b.convertToFormat(QImage.Format.Format_RGB32)
    total = n = 0
    for y in range(0, min(a.height(), b.height()), step):
        for x in range(0, min(a.width(), b.width()), step):
            pa, pb = a.pixel(x, y), b.pixel(x, y)
            for shift in (16, 8, 0):
                total += abs(((pa >> shift) & 255) - ((pb >> shift) & 255))
                n += 1
    return total / max(1, n)


def turkish_system() -> bool:
    """LibVLC guesses the characters of a non-UTF-8 file from the system language."""
    return any(os.environ.get(v, "").lower().startswith("tr") for v in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"))


def subtitle_area(w) -> QImage:
    """The newest picture LibVLC delivered (it draws the subtitles into it), without the controls
    bar and the message bar Qt paints over it."""
    return w.video_widget.frame_sink.snapshot()


def shot(w, name):
    folder = os.environ.get("VERIFY_SHOT_DIR")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        w.grab().save(str(Path(folder) / name))


@pytest.fixture
def window(qapp):
    database.initialize()
    database.set_setting("startup_lesson", "off")
    database.set_setting("autoplay_next", "false")
    from ui.main_window import MainWindow
    w = MainWindow(resume_last_lesson=False)
    w.resize(1320, 820)
    w.show()
    process_events(qapp, 200)
    yield w
    dispose(qapp, w)


def open_lesson(qapp, w, video: Path):
    """Opens the lesson (as "Open With" does) and waits until its subtitle choices are applied."""
    w.open_paths([str(video)])
    assert wait_until(qapp, lambda: w.player.is_playing() and w.video_widget.frame_sink.has_frame(), 15), (
        f"{video.name}: state {w.player.media_player.get_state()}, frame {w.video_widget.frame_sink.has_frame()}, "
        f"cueing {w.player.cueing}, cued {w.player.cued}, on the processor {w.player.decoding_in_software}")
    assert wait_until(qapp, lambda: w.subtitles._applied, 10)
    process_events(qapp, 600)               # an added file is selected a moment later
    return w.player.current_video


def reopen(qapp, w, video: Path, other: Path):
    """Another lesson, then this one again: LibVLC starts from scratch for it."""
    open_lesson(qapp, w, other)
    return open_lesson(qapp, w, video)


def test_subtitles_next_to_the_lesson_are_shown_and_can_be_turned_off(qapp, window, lesson_folder):
    """A same-name .srt is shown (LibVLC finds it); V (a real key press) turns it off, also for
    the next lessons; V again shows it; the CC button follows. The keys work with the menu bar
    hidden, as in fullscreen."""
    w = window
    (lesson_folder / "lesson.srt").write_text(srt("SUBTITLE LINE"), encoding="utf-8")
    second = lesson_folder / "second.mp4"
    make_video(second)
    (lesson_folder / "second.srt").write_text(srt("SECOND LESSON LINE"), encoding="utf-8")
    open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    shown = white_share(subtitle_area(w))
    print("same-name file: white share", shown, "tracks", w.player.subtitle_tracks())
    assert shown > SHOWN and w.controls_widget.subtitles_btn.isChecked()
    shot(w, "subtitles_shown.png")
    w.menuBar().hide()
    QTest.keyClick(w, Qt.Key.Key_V)
    process_events(qapp, 400)
    assert w.player.subtitle_track() == -1 and white_share(subtitle_area(w)) == 0.0
    assert not w.controls_widget.subtitles_btn.isChecked()
    assert database.get_setting(config.SUBTITLE_CHOICE_SETTING) == "off"
    assert w.quick_note.isVisible() and "Off" in w.quick_note.hint.text()

    open_lesson(qapp, w, second)                    # Off is kept for the next lesson
    assert w.player.subtitle_track() == -1 and white_share(subtitle_area(w)) == 0.0
    QTest.keyClick(w, Qt.Key.Key_V)                 # (on a Mac this lesson, opened with Off,
    assert wait_until(qapp, lambda: w.player.subtitle_track() >= 0      # is opened again on the
                      and white_share(subtitle_area(w)) > SHOWN, 6)     # processor first)
    assert database.get_setting(config.SUBTITLE_CHOICE_SETTING) in ("on", "")


def test_a_subtitle_file_added_by_hand_is_shown_and_remembered(qapp, window, lesson_folder, tmp_path, monkeypatch):
    """A file with another name, in another folder, is added through Playback → Subtitles →
    Add Subtitle File… (the real menu action), shown, and added again when the lesson is opened
    again. LibVLC alone shows nothing for it."""
    from PyQt6.QtWidgets import QFileDialog
    w = window
    elsewhere = tmp_path / "downloads" / "my subtitles.srt"
    elsewhere.parent.mkdir()
    elsewhere.write_text(srt("ADDED BY HAND"), encoding="utf-8")
    other = lesson_folder / "other.mp4"
    make_video(other)
    video = open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    assert w.player.subtitle_tracks() == [] and white_share(subtitle_area(w)) == 0.0
    asked = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda parent, caption, folder, filters: asked.append(folder) or (str(elsewhere), "")))
    w.subtitles.fill_menu(w.subtitles_menu, w)
    add = next(a for a in w.subtitles_menu.actions() if a.text().startswith("Add Subtitle File"))
    add.trigger()
    assert asked == [str(lesson_folder)]                  # the dialog opens in the lesson's folder
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)
    stored = json.loads(database.get_setting(config.SUBTITLE_LESSON_SETTING.format(video["id"])))
    assert stored == {"video": video["file_path"], "file": str(elsewhere.resolve()), "delay_ms": 0}
    reopen(qapp, w, lesson_folder / "lesson.mp4", other)
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)
    w.subtitles.fill_menu(w.subtitles_menu, w)
    texts = [a.text() for a in w.subtitles_menu.actions()]
    assert "Added: my subtitles.srt" in texts and len(w.player.subtitle_tracks()) == 1, texts


def menu_action(w, text):
    w.subtitles.fill_menu(w.subtitles_menu, w)
    return next((a for a in w.subtitles_menu.actions() if a.text() == text), None)


def test_an_added_file_can_be_removed_again(qapp, window, lesson_folder, tmp_path):
    """Remove Added File (the real menu action) takes a file added by hand away from the lesson:
    LibVLC cannot drop a file it was given, so the lesson opens again where it was, now without
    the file; it stays without it the next time too. The file itself stays."""
    w = window
    added = tmp_path / "wrong subtitles.srt"
    added.write_text(srt("ADDED BY MISTAKE"), encoding="utf-8")
    other = lesson_folder / "other.mp4"
    make_video(other)
    video = open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    assert menu_action(w, "Remove Added File") is None             # nothing added yet
    assert w.subtitles.add_file(str(added))
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)
    assert wait_until(qapp, lambda: w.player.get_time() > 3500, 8)  # resumed only after 2 s
    position = w.player.get_time()
    messages = []
    w.subtitles.message.connect(messages.append)
    menu_action(w, "Remove Added File").trigger()
    assert database.get_setting(config.SUBTITLE_LESSON_SETTING.format(video["id"])) is None
    assert wait_until(qapp, lambda: w.subtitles._applied and w.player.is_playing(), 10)
    process_events(qapp, 600)
    print("after removing: tracks", w.player.subtitle_tracks(), "position", position, "->", w.player.get_time())
    assert w.player.subtitle_tracks() == [] and white_share(subtitle_area(w)) == 0.0
    assert w.player.get_time() >= position - 1000                  # opened again where it was
    assert messages == ["Subtitle file removed: wrong subtitles.srt (the lesson opened again where it was)"]
    assert menu_action(w, "Remove Added File") is None
    assert not w.controls_widget.subtitles_btn.isChecked()
    reopen(qapp, w, lesson_folder / "lesson.mp4", other)
    assert w.player.subtitle_tracks() == [] and white_share(subtitle_area(w)) == 0.0
    assert added.is_file()


def test_reset_all_subtitle_settings(qapp, window, lesson_folder, tmp_path, monkeypatch):
    """Reset All Subtitle Settings… (the real menu action) forgets every lesson's added file and
    timing and the choices for all lessons (Off, characters, size), after asking; No changes
    nothing. The open lesson opens again as it is without them: its own subtitle file (next to
    it, found by LibVLC) is shown again, at its own timing. Other settings stay."""
    from PyQt6.QtWidgets import QMessageBox
    from ui.custom_dialogs import DarkMessageBox
    w = window
    (lesson_folder / "lesson.srt").write_text(srt("OWN FILE"), encoding="utf-8")
    added = tmp_path / "extra.srt"
    added.write_text(srt("EXTRA FILE"), encoding="utf-8")
    other = lesson_folder / "other.mp4"
    make_video(other)
    assert menu_action(w, "Reset All Subtitle Settings…").isEnabled() is False   # nothing to reset
    other_video = open_lesson(qapp, w, other)
    w.subtitles.shift(2000)                                        # a timing on another lesson
    video = open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    assert w.subtitles.add_file(str(added))
    process_events(qapp, 600)
    w.subtitles.shift(-1500)
    w.subtitles.set_track(-1)                                      # Off, for all lessons
    database.set_setting(config.SUBTITLE_SIZE_SETTING, "130")
    database.set_setting("playback_speed", "1.5")                  # not a subtitle setting
    assert w.player.subtitle_track() == -1 and len(w.player.subtitle_tracks()) == 2

    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    asked = []
    monkeypatch.setattr(DarkMessageBox, "question",
                        classmethod(lambda cls, parent, title, text, *a: asked.append(title) or answers.pop(0)))
    menu_action(w, "Reset All Subtitle Settings…").trigger()       # No
    assert database.get_setting(config.SUBTITLE_CHOICE_SETTING) == "off"
    assert database.get_setting(config.SUBTITLE_LESSON_SETTING.format(video["id"])) is not None
    messages = []
    w.subtitles.message.connect(messages.append)
    menu_action(w, "Reset All Subtitle Settings…").trigger()       # Yes
    assert asked == ["Reset All Subtitle Settings"] * 2
    for key in (config.SUBTITLE_CHOICE_SETTING, config.SUBTITLE_ENCODING_SETTING, config.SUBTITLE_SIZE_SETTING,
                config.SUBTITLE_LESSON_SETTING.format(video["id"]),
                config.SUBTITLE_LESSON_SETTING.format(other_video["id"])):
        assert database.get_setting(key) is None, key
    assert database.get_setting("playback_speed") == "1.5"
    assert messages == ["All subtitle settings were reset. The size is normal again from the next start of the player."]
    assert wait_until(qapp, lambda: w.subtitles._applied and w.player.is_playing(), 10)
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)
    tracks = w.player.subtitle_tracks()
    print("after the reset: tracks", tracks, "delay", w.player.subtitle_delay_ms())
    assert len(tracks) == 1 and w.player.subtitle_delay_ms() == 0  # its own file only, own timing
    assert not menu_action(w, "Reset All Subtitle Settings…").isEnabled()


def test_timing_moves_the_subtitles_and_is_remembered(qapp, window, lesson_folder):
    """Subtitles that come too early are moved later with X / Shift+X (real key presses): a line
    of 0.5-1.5 s moved by +2.5 s is gone at 1.0 s and on screen at about 3.3 s. The timing
    belongs to the lesson and comes back when it is opened again (LibVLC forgets it)."""
    w = window
    (lesson_folder / "lesson.srt").write_text(srt("TIMED LINE", "00:00:00,500", "00:00:01,500"),
                                              encoding="utf-8")
    other = lesson_folder / "other.mp4"
    make_video(other)
    video = open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    for _ in range(2):
        QTest.keyClick(w, Qt.Key.Key_X, Qt.KeyboardModifier.ShiftModifier)
    for _ in range(6):
        QTest.keyClick(w, Qt.Key.Key_X)
    QTest.keyClick(w, Qt.Key.Key_Z)
    assert w.player.subtitle_delay_ms() == 2500
    assert "2.5 s later" in w.quick_note.hint.text()

    def samples():
        w.player.seek_to_ms(0)
        found = []
        for t in (1.0, 3.3):
            assert wait_until(qapp, lambda: w.player.get_time() >= t * 1000, 10)
            found.append((round(w.player.get_time() / 1000, 2), white_share(subtitle_area(w))))
        return found
    found = samples()
    print("delay +2.5 s: (time s, white share)", found)
    assert found[0][1] == 0.0 and found[1][1] > SHOWN
    reopen(qapp, w, lesson_folder / "lesson.mp4", other)
    assert w.player.subtitle_delay_ms() == 2500
    stored = json.loads(database.get_setting(config.SUBTITLE_LESSON_SETTING.format(video["id"])))
    assert stored["delay_ms"] == 2500 and stored["file"] == ""
    w.subtitles.reset_timing()
    assert w.player.subtitle_delay_ms() == 0
    assert database.get_setting(config.SUBTITLE_LESSON_SETTING.format(video["id"])) is None


def test_characters_of_a_turkish_file_can_be_chosen(qapp, window, lesson_folder, tmp_path):
    """A Turkish subtitle saved as Windows-1254 (common for downloaded files) is drawn like the
    same text saved as UTF-8 once Characters → Turkish is chosen; the lesson opens again where it
    was. Without it, LibVLC guesses from the system language."""
    w = window
    text = "Şişli ığdır ĞÜÇ öç"
    utf8_folder = tmp_path / "utf8"
    utf8_folder.mkdir()
    make_video(utf8_folder / "lesson.mp4")
    (utf8_folder / "lesson.srt").write_text(srt(text), encoding="utf-8")
    (lesson_folder / "lesson.srt").write_bytes(srt(text).encode("cp1254"))

    def picture(video):
        open_lesson(qapp, w, video)
        w.player.pause()
        process_events(qapp, 300)
        return subtitle_area(w)
    reference = picture(utf8_folder / "lesson.mp4")
    automatic = picture(lesson_folder / "lesson.mp4")
    position = w.player.get_time()
    w.player.play()
    process_events(qapp, 200)
    w.subtitles.set_encoding("Windows-1254")
    assert database.get_setting(config.SUBTITLE_ENCODING_SETTING) == "Windows-1254"
    assert wait_until(qapp, lambda: w.subtitles._applied and w.player.is_playing(), 10)
    assert w.player.get_time() >= position - 1000              # opened again where it was
    process_events(qapp, 400)
    w.player.pause()
    process_events(qapp, 300)
    chosen = subtitle_area(w)
    d_auto, d_chosen = mean_abs_diff(reference, automatic), mean_abs_diff(reference, chosen)
    print(f"difference to the UTF-8 file: automatic {d_auto:.3f}, Turkish chosen {d_chosen:.3f}")
    shot(w, "subtitles_turkish.png")
    assert d_chosen < 0.5
    assert d_auto > 1.0 or turkish_system()                       # the test sees wrong letters


def test_a_language_choice_is_carried_to_the_next_lesson(qapp, window, lesson_folder):
    """Two languages next to each lesson (lesson.en.srt, lesson.tr.srt): choosing Turkish in the
    menu shows it in the next lesson too."""
    w = window
    for name in ("lesson", "second"):
        if name == "second":
            make_video(lesson_folder / "second.mp4")
        (lesson_folder / f"{name}.en.srt").write_text(srt("ENGLISH"), encoding="utf-8")
        (lesson_folder / f"{name}.tr.srt").write_text(srt("TURKCE"), encoding="utf-8")
    open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    tracks = w.player.subtitle_tracks()
    print("tracks", tracks)
    from ui.subtitles import track_language
    assert sorted(track_language(n) for _, n in tracks) == ["English", "Turkish"]
    w.subtitles.fill_menu(w.subtitles_menu, w)
    turkish = next(a for a in w.subtitles_menu.actions() if a.text().endswith("[Turkish]"))
    turkish.trigger()
    assert database.get_setting(config.SUBTITLE_CHOICE_SETTING) == "lang:Turkish"
    open_lesson(qapp, w, lesson_folder / "second.mp4")
    current = dict(w.player.subtitle_tracks()).get(w.player.subtitle_track(), "")
    assert track_language(current) == "Turkish", (current, w.player.subtitle_tracks())
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 3)   # its line of now


def test_on_a_mac_lessons_with_subtitles_are_decoded_on_the_processor(qapp, window, lesson_folder, tmp_path,
                                                                     monkeypatch):
    """On a Mac (frame mode) LibVLC draws subtitles only into video decoded on the processor
    (GitHub's Apple-silicon Mac, 2026-12-12: no subtitle at all while the Intel Mac showed them).
    A lesson with a subtitle file next to it opens that way; one without opens on the graphics
    chip and is opened again on the processor, where it was, as soon as subtitles appear in it:
    a file added by hand, or a track inside the video file that LibVLC shows by itself. Run
    here with the Mac's switch on; the media options are recorded where they reach LibVLC."""
    import vlc
    import vlc_player
    w = window
    w.player.subtitles_need_software = True
    options = []
    real_add_option = vlc.Media.add_option
    monkeypatch.setattr(vlc.Media, "add_option", lambda media, option: options.append(option) or
                        real_add_option(media, option))

    def software_options():
        found = [o for o in options if o in vlc_player.SOFTWARE_DECODING_OPTIONS]
        options.clear()
        return found
    (lesson_folder / "subs").mkdir()
    (lesson_folder / "subs" / "lesson.en.srt").write_text(srt("NEXT TO IT"), encoding="utf-8")
    plain = lesson_folder / "plain.mp4"
    make_video(plain)
    inside = lesson_folder / "inside.mkv"
    (tmp_path / "inside.srt").write_text(srt("INSIDE THE FILE"), encoding="utf-8")
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(plain), "-i", str(tmp_path / "inside.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "srt", "-disposition:s:0", "default",
                    str(inside)], check=True, timeout=60)

    starts = []
    w.player.input_starting.connect(lambda video: starts.append(video["file_path"]))
    open_lesson(qapp, w, lesson_folder / "lesson.mp4")        # a file LibVLC finds in subs/
    assert w.player.decoding_in_software and software_options() == list(vlc_player.SOFTWARE_DECODING_OPTIONS)
    assert len(starts) == 1                                    # on the processor at once
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)

    open_lesson(qapp, w, plain)                                # nothing: the graphics chip
    assert not w.player.decoding_in_software and software_options() == []
    assert wait_until(qapp, lambda: w.player.get_time() > 3000, 8)
    position = w.player.get_time()
    added = tmp_path / "added.srt"
    added.write_text(srt("ADDED BY HAND"), encoding="utf-8")
    assert w.subtitles.add_file(str(added))                   # -> opened again, on the processor
    assert wait_until(qapp, lambda: w.player.decoding_in_software and w.subtitles._applied, 10)
    assert software_options() == list(vlc_player.SOFTWARE_DECODING_OPTIONS)
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)
    print("reopened for an added file at", position, "->", w.player.get_time())
    assert w.player.get_time() >= position - 1000

    open_lesson(qapp, w, inside)                               # LibVLC shows the inner track
    assert wait_until(qapp, lambda: w.player.decoding_in_software and w.subtitles._applied, 10)
    assert wait_until(qapp, lambda: w.player.subtitle_track() >= 0 and white_share(subtitle_area(w)) > SHOWN, 5)
    assert wait_until(qapp, w.controls_widget.subtitles_btn.isChecked, 2)

    two = lesson_folder / "two.mkv"                            # two inner tracks, none shown by
    (tmp_path / "second.srt").write_text(srt("SECOND TRACK LINE"), encoding="utf-8")   # itself
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(plain), "-i", str(tmp_path / "inside.srt"),
                    "-i", str(tmp_path / "second.srt"), "-map", "0", "-map", "1", "-map", "2", "-c", "copy",
                    "-c:s", "srt", "-disposition:s", "0", str(two)], check=True, timeout=60)
    open_lesson(qapp, w, two)
    tracks = w.player.subtitle_tracks()
    assert not w.player.decoding_in_software and len(tracks) == 2 and w.player.subtitle_track() == -1, tracks
    w.subtitles.set_track(*tracks[1])                          # the second one -> reopened, and
    assert wait_until(qapp, lambda: w.player.decoding_in_software and w.subtitles._applied, 10)
    assert wait_until(qapp, lambda: w.player.subtitle_track() == tracks[1][0], 3)   # the same track
    assert wait_until(qapp, lambda: white_share(subtitle_area(w)) > SHOWN, 5)

    w.subtitles.set_track(-1)                                  # Off for all lessons
    open_lesson(qapp, w, plain)                                # showed subtitles in this session:
    assert w.player.decoding_in_software                       # stays on the processor
    second = lesson_folder / "second.mp4"
    make_video(second)
    (lesson_folder / "second.srt").write_text(srt("NOT WANTED"), encoding="utf-8")
    open_lesson(qapp, w, second)                               # Off: the graphics chip
    assert not w.player.decoding_in_software and w.player.subtitle_track() == -1
    w.player.subtitles_need_software = False                   # Linux, Windows: nothing changes
    database.set_setting(config.SUBTITLE_CHOICE_SETTING, "")
    software_options()
    open_lesson(qapp, w, lesson_folder / "lesson.mp4")
    assert not w.player.decoding_in_software and software_options() == []


def test_a_lesson_opened_again_while_it_is_still_opening_keeps_playing(qapp, window, lesson_folder):
    """Subtitles can ask for the lesson to be opened again (characters, a removed file, the Mac's
    processor decoding) before LibVLC has finished opening it - on GitHub's Apple-silicon Mac a
    lesson then stayed paused (2026-12-12). It plays on, as the user asked."""
    w = window
    w.open_paths([str(lesson_folder / "lesson.mp4")])
    import vlc
    state = w.player.media_player.get_state()
    assert state in (vlc.State.NothingSpecial, vlc.State.Opening, vlc.State.Buffering), state
    w._reopen_current_lesson()
    assert wait_until(qapp, lambda: w.player.is_playing() and w.video_widget.frame_sink.has_frame(), 10), (
        w.player.media_player.get_state(), w.player.cued)
    w.player.pause()                                           # paused stays paused
    assert wait_until(qapp, lambda: not w.player.is_playing(), 5)
    w._reopen_current_lesson()
    assert wait_until(qapp, lambda: w.player.cued, 10) and not w.player.is_playing()


def test_a_paused_start_is_paused_before_libvlc_says_so(qapp, window, lesson_folder, monkeypatch):
    """A lesson opened paused on its frame (the startup lesson, or one opened again while paused)
    plays muted until the frame is there, then asks LibVLC to pause, which takes effect a moment
    later. A slow Windows machine saw "playing" in that moment (2026-12-12); here LibVLC's pause
    is held back half a second."""
    import vlc
    from PyQt6.QtCore import QTimer
    w = window
    real = vlc.MediaPlayer.set_pause
    monkeypatch.setattr(vlc.MediaPlayer, "set_pause",
                        lambda mp, value: QTimer.singleShot(500, lambda: real(mp, value)) if value else real(mp, value))
    w.open_paths([str(lesson_folder / "lesson.mp4")])
    w.player.load_video(w.player.current_video, resume=True, auto_play=False, cue=True)
    assert wait_until(qapp, lambda: w.player.cued, 10)
    assert w.player.media_player.is_playing()             # LibVLC has not paused yet
    assert not w.player.is_playing()                      # for the user it is paused
    assert wait_until(qapp, lambda: w.player.media_player.get_state() == vlc.State.Paused, 3)
    assert not w.player.is_playing()
    w.player.play()
    assert wait_until(qapp, w.player.is_playing, 5)


def test_subtitle_files_on_another_computer_are_not_opened(qapp, tmp_path, monkeypatch):
    """A stored subtitle path comes from the library, which a restored backup decides. One on
    another computer is opened only from the lesson's own folder (on Windows, opening
    \\\\server\\share offers the user's sign-in to that server); only subtitle files are given
    to LibVLC."""
    from ui.subtitles import subtitle_file_allowed
    sub = tmp_path / "lesson.srt"
    sub.write_text(srt("x"), encoding="utf-8")
    assert subtitle_file_allowed(str(sub))
    for bad in ("//server/share/x.srt", "file://server/share/x.srt", str(tmp_path / "missing.srt"),
                "relative/lesson.srt", str(tmp_path / "notes.txt"), str(sub) + "\n", ""):
        assert not subtitle_file_allowed(bad), bad
    if os.name == "nt":
        assert not subtitle_file_allowed(r"\\server\share\x.srt")
    # the lesson itself is on the share: its subtitles there are fine, others are not
    assert subtitle_file_allowed("//nas/courses/math/lesson.srt", "//nas/courses/math/lesson.mp4")
    assert subtitle_file_allowed("//nas/courses/math/subs/lesson.srt", "//nas/courses/math/lesson.mp4")
    assert not subtitle_file_allowed("//other/share/lesson.srt", "//nas/courses/math/lesson.mp4")
    assert not subtitle_file_allowed("//nas/courses/lesson.srt", "//nas/courses/math/lesson.mp4")

    # A crafted lesson setting: the controller never hands the path to LibVLC
    database.initialize()
    from vlc_player import VLCPlayer
    from ui.subtitles import SubtitleController
    player = VLCPlayer()
    try:
        controller = SubtitleController(player)
        added = []
        monkeypatch.setattr(player, "add_subtitle_file", lambda path, select=True: added.append(path) or True)
        monkeypatch.setattr(player, "input_ready", lambda: True)
        lesson = {"id": 7, "file_path": str(tmp_path / "lesson.mp4")}
        player.current_video = lesson
        database.set_setting(config.SUBTITLE_LESSON_SETTING.format(7),
                             json.dumps({"video": lesson["file_path"], "file": "//server/share/x.srt", "delay_ms": 0}))
        controller._on_input_starting(lesson)
        controller._apply_when_ready()
        assert controller._applied and added == []
        assert controller.lesson_state()["file"] == "//server/share/x.srt"     # read, never opened
        database.set_setting(config.SUBTITLE_LESSON_SETTING.format(7),
                             json.dumps({"video": "/another/lesson.mp4", "file": str(sub), "delay_ms": 900}))
        assert controller.lesson_state() == {"file": "", "delay_ms": 0}       # another lesson's id
    finally:
        player.shutdown()


def test_subtitle_size_reaches_libvlc_at_its_start(qapp, monkeypatch):
    """The size is LibVLC's "sub-text-scale", read when LibVLC starts: the Size menu stores it,
    the next player gets it; nonsense in the setting gives LibVLC's own size."""
    import vlc
    import vlc_player
    database.initialize()
    assert vlc_player.subtitle_size_args() == []
    seen = []
    real_instance = vlc.Instance
    monkeypatch.setattr(vlc, "Instance", lambda args: seen.append(list(args)) or real_instance(args))
    from ui.subtitles import SubtitleController
    player = vlc_player.VLCPlayer()
    try:
        SubtitleController(player).set_size(130)
    finally:
        player.shutdown()
    assert not any(a.startswith("--sub-text-scale") for a in seen[0])
    assert vlc_player.subtitle_size_args() == ["--sub-text-scale=130"]
    player = vlc_player.VLCPlayer()
    player.shutdown()
    assert "--sub-text-scale=130" in seen[1]
    for nonsense in ("131", "abc", "-5", "100"):
        database.set_setting(config.SUBTITLE_SIZE_SETTING, nonsense)
        assert vlc_player.subtitle_size_args() == []


def test_the_subtitles_menu_without_a_lesson(qapp, window):
    """Before any lesson: the menu says so, its actions are disabled, and the keys explain."""
    w = window
    w.subtitles.fill_menu(w.subtitles_menu, w)
    acts = {a.text(): a for a in w.subtitles_menu.actions() if a.text()}
    assert "No lesson is open" in acts and not acts["Add Subtitle File…"].isEnabled()
    assert not acts["Off"].isEnabled()
    messages = []
    w.subtitles.message.connect(messages.append)
    QTest.keyClick(w, Qt.Key.Key_V)
    w.subtitles.shift(100)
    assert messages == ["Open a lesson first.", "Open a lesson first."]
