"""Widget-level tests (Qt offscreen platform, no display needed) on the Windows-era database copy
(the private copy of a real library, or its generated stand-in: tests/conftest.py)."""
import os
import sys
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox

import config
import database
from conftest import dispose, main_lecture, process_events, source_rows


@pytest.fixture
def window(qapp, real_db):
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1320, 820)
    w.show()
    process_events(qapp, 50)
    yield w
    dispose(qapp, w)


def test_startup_keeps_course_named_my_first_study_course(qapp, real_db):
    """The old startup code ran DELETE FROM playlists WHERE title='My First Study Course'."""
    pid = database.create_playlist("My First Study Course")
    from ui.main_window import MainWindow
    w = MainWindow()
    try:
        assert database.get_playlist(pid) is not None
        assert w.course_combo.count() == 3
    finally:
        dispose(qapp, w)


def test_closing_window_immediately_does_not_crash(qapp, real_db):
    """Regression: the 100 ms VLC window-binding timer fired after LibVLC was released
    (segfault in libvlc_media_player_set_xwindow)."""
    from ui.main_window import MainWindow
    w = MainWindow()
    w.close()
    w.player.play()                  # late callbacks on a released player are no-ops
    w.player.seek_to_ms(1000)
    process_events(qapp, 300)
    w.player.shutdown()              # idempotent
    dispose(qapp, w)


def test_window_loads_real_courses_and_flags_missing_files(window):
    """The copy's lessons have Windows paths of another computer: listed, and shown as missing."""
    assert window.course_combo.count() == 2
    lw = window.playlist_widget.list_widget
    window.playlist_widget.load_playlist(70)
    items = [lw.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lw.count())]
    print("lessons listed:", len(items), "missing:", sum(i["file_missing"] for i in items))
    assert len(items) == source_rows("SELECT COUNT(*) FROM videos WHERE playlist_id = 70")[0][0]
    assert all(i["file_missing"] for i in items)       # Windows paths, not relocated yet


def test_playlist_titles_wrap_to_two_lines_without_overflow(qapp):
    from ui.playlist_widget import VideoItemDelegate
    fm = QFontMetrics(QFont("Segoe UI", 9, QFont.Weight.Bold))
    title = "WORKSHOP  7 SERIES -OBSERVING - DEEP SKY AND PLANETS - FILTERS AND EYEPIECES  LIVE Q&A PART-3 [aB3dE5fG7hJ]"
    for width in (120, 170, 240, 400):
        text = VideoItemDelegate._two_line_elided(fm, title, width)
        lines = text.split("\n")
        assert 1 <= len(lines) <= 2
        assert all(fm.horizontalAdvance(line) <= width for line in lines), (width, lines)


def test_ctrl_enter_saves_note_in_drawer(window, qapp):
    vid = database.get_videos(70)[0]["id"]
    window.notes_widget.set_video(vid, 70)
    window.notes_widget.setVisible(True)
    before = len(database.get_notes(vid))
    edit = window.notes_widget.note_edit
    edit.setFocus()
    edit.setPlainText("Seeing = how steady the air is, rated 1 to 5")
    process_events(qapp)
    QTest.keyClick(edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    process_events(qapp)
    notes = database.get_notes(vid)
    assert len(notes) == before + 1
    assert notes[-1]["note_text"].startswith("Seeing")


def test_an_unexpected_error_is_shown_not_only_logged(window, qapp, tmp_path, monkeypatch):
    """An error nobody planned for (here: an export into a folder that does not exist) went to
    the log file only: the save dialog closed and nothing else happened. It is now said in a
    message, once (the same error again shows nothing more)."""
    import main
    from PyQt6.QtWidgets import QApplication, QFileDialog
    from ui.custom_dialogs import DarkMessageBox
    monkeypatch.setattr(sys, "excepthook", main._crash_logger)
    monkeypatch.setattr(main, "_errors_shown", set(), raising=False)
    target = tmp_path / "folder that is not there" / "cards.tsv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    window.notes_widget.set_video(database.get_videos(70)[0]["id"], 70)
    export = next(a for a in window.notes_widget.export_btn.menu().actions()
                  if a.text() == "📇 Export as Flashcards (.tsv)...")

    def messages():
        return [w for w in QApplication.topLevelWidgets()
                if isinstance(w, DarkMessageBox) and w.isVisible() and w.windowTitle() == "Something Went Wrong"]
    try:
        export.trigger()                       # through Qt, as a click on the menu item
        process_events(qapp, 100)
        shown = messages()
        assert len(shown) == 1, "the error was not shown"
        text = " ".join(lbl.text() for lbl in shown[0].findChildren(type(window.top_logo)))
        assert "FileNotFoundError" in text and str(config.LOG_PATH) in text
        shown[0].close()
        process_events(qapp, 50)
        export.trigger()                       # the same error again: no second message
        process_events(qapp, 100)
        assert messages() == []
    finally:
        for box in messages():
            box.close()
        process_events(qapp, 50)


def test_settings_are_applied_to_controls(qapp, real_db):
    database.set_setting("skip_seconds", "30")
    database.set_setting("autoplay_next", "false")
    from ui.main_window import MainWindow
    w = MainWindow()
    try:
        assert w.controls_widget.rewind_btn.text() == "⟲ 30s"
        assert w.controls_widget.forward_btn.text() == "30s ⟳"
        assert w.controls_widget._autoplay_enabled is False
        assert w._skip_seconds() == 30
        w.controls_widget.autoplay_btn.click()
        assert database.get_setting("autoplay_next") == "true"
    finally:
        dispose(qapp, w)


def test_fine_speed_steps_show_on_the_speed_button(window):
    button = window.controls_widget.speed_btn
    for _ in range(7):
        window._step_speed(+0.10)
    assert window.player.playback_rate == pytest.approx(1.7)
    assert button.text() == "1.7×" and button.property("changed") == "yes"
    window._step_speed(-0.20)
    assert button.text() == "1.5×"
    window._set_speed(1.0)
    assert button.text() == "1×" and button.property("changed") == "no"


def test_notebook_edit_is_saved_under_its_own_course(window, qapp):
    ws = window.smart_notes_workspace
    ws.set_active_video(None, 70)
    original_25 = database.get_course_notebook(25)
    ws.notebook_edit.setPlainText("Equal highs need 2+ touches - typed in course 70")
    assert ws.nb_save_timer.isActive()
    window._load_active_course(25)            # switch course before the 400 ms debounce fires
    process_events(qapp, 600)
    assert "typed in course 70" in database.get_course_notebook(70)
    assert database.get_course_notebook(25) == original_25


def test_note_card_renders_markup_as_plain_text(qapp, real_db):
    from ui.smart_notes_workspace import NoteCardWidget
    note = dict(database.get_note_by_id(database.search_notes(playlist_id=70)[0]["id"]))
    note["note_text"] = "<b>bold?</b> <img src='/etc/hosts'>"
    note["video_title"] = "<i>title</i>"
    card = NoteCardWidget(note, show_video_title=True)
    assert card.body_lbl.textFormat() == Qt.TextFormat.PlainText
    assert card.body_lbl.text() == note["note_text"]


# --- snapshot editor -----------------------------------------------------------------

def _make_slide(path: Path, fmt: str):
    img = QImage(640, 360, QImage.Format.Format_RGB32)
    img.fill(QColor("#203040"))
    assert img.save(str(path), fmt)


def _draw_rect(dlg):
    from ui.snapshot_editor_dialog import Stroke
    from PyQt6.QtCore import QPointF
    s = Stroke(Stroke.TOOL_RECT, QColor("#FF3B30"), 4)
    s.start_point, s.end_point = QPointF(50, 50), QPointF(300, 200)
    dlg.canvas.strokes.append(s)


def test_snapshot_editor_saves_png_losslessly_and_keeps_original(qapp):
    from ui.snapshot_editor_dialog import SnapshotEditorDialog
    slide = config.SNAPSHOT_DIR / "notebook_snap_test.png"
    _make_slide(slide, "PNG")
    original_bytes = slide.read_bytes()
    dlg = SnapshotEditorDialog(str(slide))
    _draw_rect(dlg)
    dlg._on_save()
    assert slide.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"          # still a real PNG
    assert (slide.parent / "originals" / slide.name).read_bytes() == original_bytes
    assert QImage(str(slide)).pixelColor(50, 120) != QColor("#203040")   # annotation baked in
    assert not list(slide.parent.glob(".*saving*"))


def test_snapshot_editor_never_draws_over_a_picture_outside_the_library(qapp, monkeypatch, tmp_path):
    """Security review (2026-12-05): a notebook link, or a path that came with a restored backup,
    can point at any picture on the computer, and saving a drawing replaced that file (and put an
    originals/ folder beside it). The studio opens only for pictures in the library."""
    from PyQt6.QtWidgets import QDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.snapshot_editor_dialog import SnapshotEditorDialog
    outside = tmp_path / "Pictures" / "holiday.png"
    outside.parent.mkdir()
    _make_slide(outside, "PNG")
    before = outside.read_bytes()
    told = []
    monkeypatch.setattr(DarkMessageBox, "information",
                        classmethod(lambda cls, parent, title, text: told.append(title)))
    dlg = SnapshotEditorDialog(str(outside))
    try:
        assert dlg.exec() == QDialog.DialogCode.Rejected.value and told == ["Picture Outside the Library"]
    finally:
        dispose(qapp, dlg)
    assert outside.read_bytes() == before and not (outside.parent / "originals").exists()
    inside = config.SNAPSHOT_DIR / "slide.png"
    _make_slide(inside, "PNG")
    assert database.is_library_image(str(inside)) and not database.is_library_image(str(outside))


def test_a_dropped_picture_file_is_copied_into_the_library(qapp, tmp_path):
    """A picture file dropped into a notebook was linked where it lay (Insert Image already copied
    it): moved or deleted, it vanished from the notebook, the backups lacked it, and annotating it
    changed the original. The notebook now gets a copy in the library; a picture that is already
    in the library is linked as before."""
    import re
    import notebook_links
    from PyQt6.QtCore import QMimeData, QUrl
    from ui.smart_notes_workspace import CourseNotebookEdit
    picture = tmp_path / "chart.png"
    _make_slide(picture, "PNG")
    in_library = config.SNAPSHOT_DIR / "slide_in_library.png"
    _make_slide(in_library, "PNG")
    edit = CourseNotebookEdit()
    try:
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(picture)), QUrl.fromLocalFile(str(in_library))])
        edit.insertFromMimeData(mime)
        links = [notebook_links.local_path(t) for t in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", edit.toMarkdown())]
        print("links:", links)
        assert len(links) == 2
        copied = Path(links[0])
        assert copied.parent == config.SNAPSHOT_DIR.resolve() and copied.read_bytes() == picture.read_bytes()
        assert Path(links[1]) == in_library.resolve()
        assert len([p for p in config.SNAPSHOT_DIR.iterdir() if p.is_file()]) == 2   # one copy, no duplicate
    finally:
        dispose(qapp, edit)


def test_titles_in_tooltips_are_shown_as_written(qapp):
    """Security review (2026-12-05): Qt decides from a tooltip's first line whether it is HTML, so a
    course or lesson named with tags was shown as formatting (or as a huge picture). Tooltips with
    titles, file names or folders go through plain_tooltip()."""
    from PyQt6.QtGui import QTextDocument
    from ui.custom_dialogs import plain_tooltip
    title = '<font size=7 color=red>FREE</font> & <img src="x.png" width=4000>'
    doc = QTextDocument()
    doc.setHtml(title)
    assert doc.toPlainText() != title                         # read as HTML, the tags vanish: what Qt did
    doc.setHtml(plain_tooltip(title + "\nsecond line"))
    assert doc.toPlainText() == title + "\nsecond line"       # every character shown as written


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux app menu")
def test_desktop_entry_writes_a_percent_sign_in_the_folder_name_as_two(tmp_path):
    """Security review (2026-12-05): in a .desktop file "%" starts a field code (%F, %U...); a
    player folder named "100% done" needs "%%" in the Exec line."""
    import shutil
    import subprocess
    from conftest import PROJECT_DIR
    project = tmp_path / "Study 100% done"
    (project / "tools").mkdir(parents=True)
    shutil.copy2(PROJECT_DIR / "tools" / "install_desktop_entry.sh", project / "tools")
    shutil.copy2(PROJECT_DIR / "start-linux.sh", project)
    shutil.copytree(PROJECT_DIR / "assets", project / "assets")
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path / "share"))
    subprocess.run(["bash", str(project / "tools" / "install_desktop_entry.sh")], env=env, check=True,
                   capture_output=True, timeout=60)
    entry = (tmp_path / "share" / "applications" / "study-media-player.desktop").read_text(encoding="utf-8")
    exec_line = next(line for line in entry.splitlines() if line.startswith("Exec="))
    assert exec_line == f'Exec="{project}/start-linux.sh" %F'.replace("100%", "100%%")


def test_launcher_questions_say_in_words_how_to_answer():
    """The launchers asked "[Y,N]?", "[Y/n]" and "[y/N]", which people who never use a terminal
    may not read as "answer yes or no" (user, 2026-12-07). Every question now says which key
    means yes and which means no. The answers keep their meaning: Enter alone is yes on the Mac
    (the set-up stays inside the player's folder) and no on Linux (sudo installs packages)."""
    import re
    import shutil
    import subprocess
    from conftest import PROJECT_DIR
    bat = (PROJECT_DIR / "start-windows.bat").read_text(encoding="ascii")
    questions = [line.strip() for line in bat.splitlines() if line.strip().lower().startswith("choice")]
    print(*questions, sep="\n")
    assert len(questions) == 4
    assert all(q.startswith('choice /C YN /N /M "') and q.endswith('? Press Y for yes or N for no."')
               for q in questions)
    bash = shutil.which("bash")
    if sys.platform == "win32" or not bash:
        return                                  # the shell launchers are run where they are used
    for script, answers in (("start-macos.command", {"": 0, "y": 0, "n": 1, "N": 1, "no": 1}),
                            ("start-linux.sh", {"": 1, "n": 1, "y": 0, "Y": 0, "yes": 0})):
        source = (PROJECT_DIR / script).read_text(encoding="utf-8")
        ask_yes = re.search(r"^ask_yes\(\) \{.*?^\}", source, re.S | re.M).group(0)
        for typed, expected in answers.items():
            run = subprocess.run([bash, "-c", "interactive() { return 0; }\n" + ask_yes + "\nask_yes 'Set it up now?'"],
                                 input=typed + "\n", capture_output=True, encoding="utf-8", timeout=30)
            assert run.returncode == expected, (script, typed, run.stdout)
            assert run.stdout.startswith("Set it up now?\n") and "for yes" in run.stdout
            assert "for no" in run.stdout and "[" not in run.stdout
        print(script, "->", run.stdout)


def test_snapshot_editor_asks_before_discarding(qapp, monkeypatch):
    from ui.snapshot_editor_dialog import SnapshotEditorDialog
    from ui.custom_dialogs import DarkMessageBox
    slide = config.SNAPSHOT_DIR / "snap_v1_1000_test.jpg"
    _make_slide(slide, "JPG")
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    asked = []
    monkeypatch.setattr(DarkMessageBox, "question",
                        classmethod(lambda cls, *a, **k: asked.append(a) or answers.pop(0)))
    dlg = SnapshotEditorDialog(str(slide))
    rejected = []
    dlg.rejected.connect(lambda: rejected.append(True))
    _draw_rect(dlg)
    dlg.reject()                    # user answers "No" -> dialog stays open
    assert len(asked) == 1 and rejected == []
    dlg.reject()                    # user answers "Yes" -> annotations discarded
    assert len(asked) == 2 and rejected == [True]
    empty = SnapshotEditorDialog(str(slide))
    empty.reject()                  # nothing drawn -> no question
    assert len(asked) == 2


def test_position_tool_shows_risk_multiples_not_pixel_prices(qapp):
    from ui.snapshot_editor_dialog import SnapshotEditorDialog, Stroke
    from PyQt6.QtCore import QPointF
    slide = config.SNAPSHOT_DIR / "snap_v2_2000_test.jpg"
    _make_slide(slide, "JPG")
    dlg = SnapshotEditorDialog(str(slide))
    s = Stroke(Stroke.TOOL_LONG_POSITION, QColor("#00E676"))
    s.start_point = s.end_point = QPointF(100, 200)
    s.rr_entry_y, s.rr_target_y, s.rr_stop_y = 200.0, 80.0, 240.0      # 120 px reward, 40 px risk
    s.rr_x_left, s.rr_x_right = 100.0, 400.0
    dlg.canvas.strokes.append(s)
    drawn = []
    from PyQt6.QtGui import QPainter
    # Restore the class's own method descriptor afterwards: a value read through the class
    # (QPainter.drawText) is an unbound function, and putting that back broke every later
    # painter.drawText(...) call in this test process (e.g. the lesson numbers in the playlist)
    orig_descriptor = QPainter.__dict__["drawText"]
    orig = QPainter.drawText
    def spy(self, *args):
        drawn.append(args[-1] if isinstance(args[-1], str) else "")
        return orig(self, *args)
    QPainter.drawText = spy
    try:
        dlg.canvas.generate_composite_image()
    finally:
        QPainter.drawText = orig_descriptor
    print("badges:", drawn)
    assert "Target  +3.00R" in drawn and "Stop  -1.00R" in drawn and "R:R 3.00" in drawn
    assert not any("%" in t or "Level:" in t for t in drawn)


# --- shutdown guarantees -------------------------------------------------------------

def test_shutdown_cannot_hang_when_libvlc_stop_blocks(qapp, real_db):
    """A wedged audio stack makes libvlc_media_player_stop() block; closing must still finish
    (progress is saved before the teardown is attempted)."""
    import threading
    import time
    from vlc_player import VLCPlayer
    player = VLCPlayer()
    real_player = player.media_player
    release = threading.Event()

    class BlockingPlayer:
        def __getattr__(self, name):
            return getattr(real_player, name)

        def stop(self):
            release.wait(30)            # simulates the PipeWire join that never returns
            real_player.stop()

    player.media_player = BlockingPlayer()
    vid = database.get_videos(70)[0]["id"]
    player.current_video = database.get_video_by_id(vid)
    player._has_resumed = True
    player.save_current_progress(force_pos_ms=123_000)
    t0 = time.monotonic()
    clean = player.shutdown(timeout_s=0.5)
    elapsed = time.monotonic() - t0
    print(f"shutdown returned clean={clean} after {elapsed:.2f}s")
    assert clean is False and elapsed < 2.0
    assert database.get_video_by_id(vid)["last_position_ms"] == 123_000
    release.set()                       # let the helper thread finish and release LibVLC


def test_thumbnail_worker_extracts_real_frame_and_duration(qapp, real_db, real_video_files):
    import thumbnail_generator
    if not thumbnail_generator.FFMPEG_EXE:
        pytest.skip("ffmpeg not installed")
    from thumbnail_generator import ThumbnailWorker
    database.relocate_playlist(70, str(real_video_files[0].parent))
    lesson = main_lecture(database.get_videos(70))
    with database.get_connection() as conn:
        conn.execute("UPDATE videos SET duration_ms = 0 WHERE id = ?", (lesson["id"],))
    worker = ThumbnailWorker()
    ready = []
    worker.thumbnail_ready.connect(lambda vid, path: ready.append((vid, path)))
    worker.start()
    try:
        worker.enqueue(lesson["id"], lesson["file_path"], lesson["title"], 0)
        deadline = __import__("time").monotonic() + 30
        while not ready and __import__("time").monotonic() < deadline:
            process_events(qapp, 100)
    finally:
        worker.stop()
    assert ready and ready[0][0] == lesson["id"]
    img = QImage(ready[0][1])
    print("thumbnail:", ready[0][1], img.width(), "x", img.height(),
          "duration:", database.get_video_by_id(lesson["id"])["duration_ms"])
    assert (img.width(), img.height()) == (320, 180)
    assert database.get_video_by_id(lesson["id"])["duration_ms"] == pytest.approx(lesson["duration_ms"], abs=100)


@pytest.mark.parametrize("env, expected", [
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, "wayland;xcb"),       # GNOME/KDE Wayland session
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "wayland;xcb"),
    ({"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0", "STUDY_PLAYER_X11": "1"}, "xcb"),
    ({"DISPLAY": ":0"}, "xcb"),                                                # X11 session
    ({"WAYLAND_DISPLAY": "wayland-0", "QT_QPA_PLATFORM": "offscreen"}, "offscreen"),  # explicit choice wins
    ({}, None),                                                                # console: Qt decides
])
def test_linux_display_backend_choice(monkeypatch, env, expected):
    """Wayland sessions must get native Wayland: through XWayland GNOME renders the window at a
    whole-number scale and resamples it at 125/150/175 %."""
    import main
    for var in ("WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "DISPLAY", "STUDY_PLAYER_X11", "QT_QPA_PLATFORM"):
        monkeypatch.delenv(var, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(config, "IS_LINUX", True)
    main.configure_linux_display()
    import os
    assert os.environ.get("QT_QPA_PLATFORM") == expected


def test_extra_vlc_options_are_split_like_a_command_line():
    """STUDY_PLAYER_VLC_ARGS: quotes keep a path with spaces together, and on Windows backslashes
    stay folder separators (GitHub's Windows run, 2026-12-05: the sound tests' WAV path lost them,
    so LibVLC wrote the file somewhere else)."""
    from vlc_player import extra_vlc_args
    assert extra_vlc_args(r"--aout=afile --audiofile-file=C:\Temp\sound\a.wav --audiofile-wav", windows=True) == \
        ["--aout=afile", r"--audiofile-file=C:\Temp\sound\a.wav", "--audiofile-wav"]
    assert extra_vlc_args(r'--audiofile-file="D:\My Files\a.wav" --verbose=2', windows=True) == \
        [r"--audiofile-file=D:\My Files\a.wav", "--verbose=2"]
    assert extra_vlc_args('--audiofile-file="/tmp/my dir/a.wav" --aout=afile', windows=False) == \
        ["--audiofile-file=/tmp/my dir/a.wav", "--aout=afile"]
    assert extra_vlc_args("", windows=True) == [] and extra_vlc_args("--aout=dummy") == ["--aout=dummy"]


def test_video_output_mode_follows_platform_and_override(qapp, monkeypatch):
    import vlc_player
    monkeypatch.delenv("STUDY_PLAYER_VIDEO_OUTPUT", raising=False)
    assert qapp.platformName() == "offscreen" and vlc_player.frame_output_wanted() is True
    monkeypatch.setattr(vlc_player.QGuiApplication, "platformName", staticmethod(lambda: "xcb"))
    assert vlc_player.frame_output_wanted() is False
    monkeypatch.setenv("STUDY_PLAYER_VIDEO_OUTPUT", "frames")
    assert vlc_player.frame_output_wanted() is True
    monkeypatch.setenv("STUDY_PLAYER_VIDEO_OUTPUT", "window")
    assert vlc_player.frame_output_wanted() is False
    # Window mode on native Wayland is the broken layout of the 2026-11-05 screenshot (double
    # title bar, controls bar placed by the compositor over the playlist): never allowed
    monkeypatch.setattr(vlc_player.QGuiApplication, "platformName", staticmethod(lambda: "wayland"))
    assert vlc_player.frame_output_wanted() is True
    monkeypatch.delenv("STUDY_PLAYER_VIDEO_OUTPUT")
    assert vlc_player.frame_output_wanted() is True
    # macOS paints the frames too (an embedded NSView would cover the controls bar); Windows
    # keeps LibVLC's own window
    monkeypatch.setattr(vlc_player.QGuiApplication, "platformName", staticmethod(lambda: "cocoa"))
    assert vlc_player.frame_output_wanted() is True
    monkeypatch.setattr(vlc_player.QGuiApplication, "platformName", staticmethod(lambda: "windows"))
    assert vlc_player.frame_output_wanted() is False


def test_main_window_close_removes_application_event_filter(qapp, real_db):
    """Regression: the app-wide media-key filter outlived the window and received events during
    Qt's teardown (RuntimeError + segfault at exit on Wayland)."""
    from ui.main_window import MainWindow
    w = MainWindow()
    w.show()
    process_events(qapp, 50)
    seen = []
    original = MainWindow.eventFilter
    def spy(self, watched, event):
        seen.append(event.type())
        return original(self, watched, event)
    MainWindow.eventFilter = spy
    try:
        w.close()
        process_events(qapp, 20)
        seen.clear()
        from PyQt6.QtWidgets import QLabel
        probe = QLabel("probe")                  # an unrelated widget receiving events
        probe.show()
        process_events(qapp, 50)
        dispose(qapp, probe)
        assert seen == []
    finally:
        MainWindow.eventFilter = original
        dispose(qapp, w)


def test_media_hotkeys_are_not_registered_for_a_closed_window(qapp, real_db, monkeypatch):
    """Regression (GitHub's Windows run, 2026-12-05): Windows registers system-wide media hotkeys
    150 ms after the window is made. For a window closed sooner that call made a new native window
    (its events reached the window's filter in the test above) and registered hotkeys that nothing
    unregistered. Runs everywhere with a stand-in for the Windows API."""
    import ctypes
    import types
    import ui.main_window as mw
    from ui.main_window import MainWindow
    registered, handles = [], []
    user32 = types.SimpleNamespace(IsWindow=lambda hwnd: 1,
                                   RegisterHotKey=lambda hwnd, hk_id, mods, vk: registered.append(hk_id) or 1)

    def as_windows(m, window):
        m.setattr(mw.sys, "platform", "win32")
        m.setattr(ctypes, "windll", types.SimpleNamespace(user32=user32), raising=False)
        m.setattr(window, "winId", lambda: handles.append(True) or 42)

    w = MainWindow()
    w.show()
    process_events(qapp, 20)
    try:
        with monkeypatch.context() as m:
            as_windows(m, w)
            w._register_media_hotkeys()                 # open window: the hotkeys are registered
            assert registered and handles
            w._media_hotkeys_registered.clear()
        registered.clear()
        handles.clear()
        w.close()
        with monkeypatch.context() as m:
            as_windows(m, w)
            w._register_media_hotkeys()                 # closed window: nothing happens
        assert registered == [] and handles == []
    finally:
        dispose(qapp, w)


def test_sigterm_handler_only_schedules_the_close(qapp, monkeypatch):
    """Regression: the SIGTERM/Ctrl+C handler runs between two bytecodes - in practice inside the
    app-wide event filter while Qt is delivering an event. Closing the window right there
    destroyed objects under Qt's feet (segfault in 5 of 10 logouts on native Wayland)."""
    import signal
    import main
    from PyQt6.QtWidgets import QWidget
    closed, quits = [], []

    class Win(QWidget):
        def closeEvent(self, e):
            closed.append(True)
            e.accept()

    w = Win()
    w.show()
    monkeypatch.setattr(qapp, "quit", lambda: quits.append(True))
    previous = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    ticker = main.install_signal_handlers(qapp, w)
    try:
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        assert closed == [] and quits == []          # nothing is torn down inside the handler
        process_events(qapp, 50)
        assert closed == [True] and quits == [True]  # ...but on the next event-loop iteration
    finally:
        for s, h in previous.items():
            signal.signal(s, h)
        ticker.stop()
        dispose(qapp, w)


# --- second backup copy & single instance --------------------------------------------------------

def wait_for(qapp, condition, timeout_ms: int = 15000) -> bool:
    import time
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if condition():
            return True
        process_events(qapp, 20)
    return condition()


def test_settings_second_copy_runs_in_background_and_reports(qapp, real_db, real_snapshots,
                                                            tmp_path, monkeypatch):
    import os
    from PyQt6.QtWidgets import QFileDialog
    from ui.settings_dialog import SettingsDialog
    usb = tmp_path / "USB-STICK"
    usb.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(usb))
    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert dlg.offsite_folder_lbl.text() == "Not set up"
        assert not dlg.btn_offsite_now.isEnabled() and not dlg.btn_offsite_off.isEnabled()
        dlg.btn_offsite_choose.click()
        assert database.get_offsite_backup_status()["folder"] == str(usb)
        assert wait_for(qapp, lambda: not dlg._scheduler.running)
        status = database.get_offsite_backup_status()
        text = dlg.offsite_status_lbl.text()
        print("status label:", text.replace("\n", " | "))
        assert text.startswith("✓ Last copy:") and f"({real_snapshots} slide images)" in text
        assert status["images"] == real_snapshots
        assert dlg.offsite_folder_lbl.text() == str(usb) and dlg.btn_offsite_now.isEnabled()
        dlg.offsite_interval_combo.setCurrentIndex(1)
        assert database.get_setting("offsite_backup_interval_days") == "7"
        process_events(qapp, 50)
        from PyQt6.QtWidgets import QLabel
        screen_h = qapp.primaryScreen().availableGeometry().height()
        assert dlg.height() <= screen_h
        clipped = [lbl.text()[:40] for lbl in dlg.findChildren(QLabel)
                   if lbl.wordWrap() and lbl.isVisible() and lbl.heightForWidth(lbl.width()) > lbl.height()]
        assert not clipped, f"word-wrapped text cut off: {clipped}"
        if os.environ.get("VERIFY_SHOT_DIR"):
            shots = Path(os.environ["VERIFY_SHOT_DIR"])
            dlg.grab().save(str(shots / "settings_second_copy_top.png"), "PNG")
            bar = dlg._scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
            process_events(qapp, 50)
            dlg.grab().save(str(shots / "settings_second_copy_bottom.png"), "PNG")
            print(f"screen height {screen_h}, dialog {dlg.width()}x{dlg.height()}, scroll range {bar.maximum()}")
        dlg.btn_offsite_off.click()
        assert database.get_offsite_backup_status()["folder"] == ""
        assert dlg.offsite_status_lbl.text().startswith("Off.")
    finally:
        dispose(qapp, dlg)


def test_unreachable_second_copy_warns_once_without_blocking(qapp, real_db, monkeypatch):
    from datetime import datetime, timedelta
    from ui.custom_dialogs import DarkMessageBox
    from ui.main_window import MainWindow
    database.set_offsite_backup_folder("/media/nobody/UNPLUGGED-STICK")
    database.set_setting("offsite_backup_since", (datetime.now() - timedelta(days=4)).isoformat())
    w = MainWindow()
    w.show()
    try:
        for _ in range(2):                                     # two failed hourly attempts
            assert w.offsite_backup.run_now()
            assert wait_for(qapp, lambda: not w.offsite_backup.running)
        boxes = [b for b in qapp.topLevelWidgets() if isinstance(b, DarkMessageBox) and b.isVisible()]
        assert len(boxes) == 1 and not boxes[0].isModal()
        print("notice:", boxes[0].windowTitle())
        assert boxes[0].windowTitle() == "Backup Copy Not Updated"
        import os
        if os.environ.get("VERIFY_SHOT_DIR"):
            boxes[0].grab().save(str(Path(os.environ["VERIFY_SHOT_DIR"]) / "backup_copy_overdue.png"), "PNG")
    finally:
        dispose(qapp, w)


def test_closing_window_during_a_copy_leaves_no_thread(qapp, real_db, real_snapshots, tmp_path,
                                                       monkeypatch):
    import threading
    import time
    from ui.main_window import MainWindow
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    real_copyfile = database.shutil.copyfile

    def slow_usb_stick(src, dst, *a, **kw):                   # 75 images x 0.1 s = 7.5 s in total
        time.sleep(0.1)
        return real_copyfile(src, dst, *a, **kw)
    monkeypatch.setattr(database.shutil, "copyfile", slow_usb_stick)
    w = MainWindow()
    w.show()
    assert w.offsite_backup.run_now()
    process_events(qapp, 300)
    t0 = time.perf_counter()
    dispose(qapp, w)                                           # closeEvent -> shutdown()
    closed_in = time.perf_counter() - t0
    copied = len(list((usb / database.OFFSITE_FOLDER_NAME / "snapshots").glob("*")))
    print(f"window closed {closed_in:.2f} s after the request; {copied} of {real_snapshots} images copied")
    assert closed_in < 2.0 and 0 < copied < real_snapshots
    assert not [t for t in threading.enumerate() if t.name == "offsite-backup" and t.is_alive()]
    assert not list(usb.rglob("*.partial"))
    assert database.get_offsite_backup_status()["last_error"] == ""


def test_later_launch_brings_window_forward_and_opens_its_file(qapp, real_db, real_video_files,
                                                               monkeypatch):
    import os
    from ui.main_window import MainWindow
    monkeypatch.setenv("XDG_ACTIVATION_TOKEN", "unused")      # restored after the test
    w = MainWindow()
    w.show()
    try:
        w.showMinimized()
        process_events(qapp, 50)
        video = real_video_files[0]
        w.activate_from_other_launch([str(video), "/nonexistent/file.mkv"], "token-from-the-file-manager")
        process_events(qapp, 200)
        assert os.environ["XDG_ACTIVATION_TOKEN"] in ("token-from-the-file-manager", "")  # Qt unsets it once used
        assert not w.isMinimized()
        course = [p for p in database.get_all_playlists() if p.get("folder_path") == str(video.parent.resolve())]
        assert course and w.course_combo.currentData() == course[0]["id"]
    finally:
        dispose(qapp, w)


def test_message_box_shows_names_as_plain_text(qapp):
    """Course and file names reach DarkMessageBox; a folder named like HTML must not render."""
    from PyQt6.QtWidgets import QLabel
    from ui.custom_dialogs import DarkMessageBox
    box = DarkMessageBox(None, "Missing", "<img src='/etc/x.png'><b>Course</b> could not be opened")
    try:
        lbl = box.findChild(QLabel, "textLabel")
        assert lbl.textFormat() == Qt.TextFormat.PlainText
        assert lbl.text().startswith("<img src=")
    finally:
        dispose(qapp, box)


def _handle_colour(handle) -> QColor:
    img = handle.grab().toImage()
    return img.pixelColor(img.width() // 2, img.height() // 2)


def test_lines_between_panels_do_not_light_up_under_the_pointer(qapp, courses_library):
    """The lines between video / playlist / notes drawer (and between the two halves of the
    Notes Hub) keep their colour while the pointer is over them (reported: a blue flash every
    time the mouse crossed one). Pointer moves and the press are real window events; a splitter
    that still has a :hover rule shows that the probe really sees hover colours."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QLabel, QSplitter
    from ui.main_window import MainWindow
    w = MainWindow()
    w.resize(1500, 860)
    w.show()
    control = QSplitter(Qt.Orientation.Horizontal)
    control.setHandleWidth(6)
    control.setStyleSheet("QSplitter::handle { background-color: #121212; }"
                          "QSplitter::handle:hover { background-color: #3EA6FF; }")
    control.addWidget(QLabel("left"))
    control.addWidget(QLabel("right"))
    control.resize(400, 200)
    control.show()
    try:
        assert QTest.qWaitForWindowExposed(w) and QTest.qWaitForWindowExposed(control)
        process_events(qapp, 100)

        def hover(window, handle):
            QTest.mouseMove(window.windowHandle(), QPoint(5, 5))      # away from every line
            process_events(qapp, 30)
            away = _handle_colour(handle)
            centre = handle.mapTo(window, QPoint(handle.width() // 2, handle.height() // 2))
            QTest.mouseMove(window.windowHandle(), centre)
            process_events(qapp, 30)
            assert handle.underMouse()
            return away, _handle_colour(handle), centre

        away, over, _ = hover(control, control.handle(1))
        print("control splitter: away", away.name(), "hovered", over.name())
        assert away.name() == "#121212" and over.name() == "#3ea6ff"

        player = w.player_splitter
        w._toggle_notes()                                  # the drawer is closed at start
        process_events(qapp, 100)
        assert w.notes_widget.isVisible() and w.playlist_widget.isVisible()
        for i in (1, 2):                                   # video | playlist | notes drawer
            away, over, centre = hover(w, player.handle(i))
            print(f"player splitter line {i}: away {away.name()}, hovered {over.name()}")
            assert away.name() == over.name() == "#121212"
        # while it is dragged, the line turns a quiet grey (not blue) and back on release
        QTest.mousePress(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
        process_events(qapp, 30)
        pressed = _handle_colour(player.handle(2))
        QTest.mouseRelease(w.windowHandle(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre)
        process_events(qapp, 30)
        print("pressed", pressed.name(), "released", _handle_colour(player.handle(2)).name())
        assert pressed.name() == "#3a3a3a" and _handle_colour(player.handle(2)).name() == "#121212"

        w._switch_to_notes_workspace()
        process_events(qapp, 200)
        hub = w.smart_notes_workspace.main_splitter
        away, over, _ = hover(w, hub.handle(1))
        print(f"Notes Hub line: away {away.name()}, hovered {over.name()}")
        assert away.name() == over.name() == "#2a2a2a"
    finally:
        dispose(qapp, control)
        dispose(qapp, w)


def test_import_folder_makes_one_course_per_folder(qapp, tmp_path):
    """Import Folder used to add any folder to the course that happened to be open, mixing two
    courses. Now: an empty course takes the folder, a folder that belongs to a course opens that
    course again (new files only), and any other folder becomes a new course named after it."""
    from ui.playlist_widget import PlaylistWidget
    import database
    first, second = tmp_path / "Statistics 101", tmp_path / "Linear Algebra"
    for folder, n in ((first, 3), (second, 2)):
        folder.mkdir()
        for i in range(1, n + 1):
            (folder / f"{i:02d} lesson.mp4").write_bytes(b"")
    created = []
    w = PlaylistWidget()
    w.playlist_created.connect(created.append)
    try:
        w._on_scan_folder(str(first))                         # nothing open: a new course
        a = w.current_playlist_id
        assert database.get_playlist(a)["title"] == "Statistics 101" and len(database.get_videos(a)) == 3
        w._on_scan_folder(str(second))                        # another folder: another course
        b = w.current_playlist_id
        assert b != a and database.get_playlist(b)["title"] == "Linear Algebra"
        assert len(database.get_videos(a)) == 3 and len(database.get_videos(b)) == 2
        (first / "04 lesson.mp4").write_bytes(b"")
        w._on_scan_folder(str(first))                         # the first folder again: its course
        assert w.current_playlist_id == a and len(database.get_videos(a)) == 4
        assert len(database.get_all_playlists()) == 2 and created[-1] == a
        empty = database.create_playlist("My course")        # "+ Course", then Import Folder
        w.load_playlist(empty, auto_sync=False)
        third = tmp_path / "third"
        third.mkdir()
        (third / "a.mkv").write_bytes(b"")
        w._on_scan_folder(str(third))
        assert w.current_playlist_id == empty and len(database.get_videos(empty)) == 1
        assert database.get_playlist(empty)["title"] == "My course"
    finally:
        dispose(qapp, w)


def test_screen_stays_awake_on_every_platform(qapp, monkeypatch):
    """Windows: SetThreadExecutionState on/off; macOS: a caffeinate child tied to our process
    (-w pid ends it with the player, even after a crash); Linux: D-Bus, in frame mode only
    (LibVLC does it for its own window). The OS calls are replaced by recorders here."""
    import os
    from ui import screen_inhibit as si
    calls = []

    class Kernel32:
        def SetThreadExecutionState(self, flags):
            calls.append(flags)
            return 0x80000000
    win = si.WindowsScreenInhibitor(kernel32=Kernel32())
    win.set_active(True)
    win.set_active(True)                      # idempotent: one call
    win.set_active(False)
    assert calls == [0x80000000 | 0x2 | 0x1, 0x80000000] and not win.active

    started = []

    class FakeProcess:
        def __init__(self, args, **kwargs):
            started.append(args)
            self.code = None

        def poll(self):
            return self.code

        def terminate(self):
            self.code = 0

        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(si.subprocess, "Popen", FakeProcess)
    mac = si.MacScreenInhibitor()
    mac.set_active(True)
    mac.set_active(True)
    assert mac.active and started == [["caffeinate", "-d", "-i", "-w", str(os.getpid())]]
    mac.set_active(False)
    assert not mac.active

    monkeypatch.setattr(si.sys, "platform", "darwin")
    assert isinstance(si.create_screen_inhibitor(None, frame_mode=False), si.MacScreenInhibitor)
    monkeypatch.setattr(si.sys, "platform", "linux")
    assert si.create_screen_inhibitor(None, frame_mode=False) is None
    assert isinstance(si.create_screen_inhibitor(None, frame_mode=True), si.ScreenInhibitor)


def test_shortcut_list_uses_mac_key_names():
    from ui.help_dialogs import mac_key_names
    assert mac_key_names("Ctrl+Shift+O") == "⌘ ⇧ O"
    assert mac_key_names("Alt+S") == "⌥ S"
    assert mac_key_names("Space  /  K") == "Space  /  K"


def test_check_lists_what_the_player_needs(capsys):
    import main
    code = main.run_checks()
    out = capsys.readouterr().out
    for item in ("Python", "PyQt6", "VLC engine", "ffmpeg", "Library folder", "Standard folder"):
        assert item in out
    assert (code == 0) == ("Ready to start." in out)
    assert "STUDY_PLAYER_DATA_DIR" in out          # the tests' own library folder


# --- Audit of 2026-12-07 (a review made on Windows; each test fails on the code before it) ---------

def test_settings_changes_apply_at_once(qapp, real_db):
    """Turning autoplay off in Settings had no effect until a restart (the controls bar kept its
    own copy, used when a lesson ends), and the ⟲ / ⟳ buttons kept the old skip step."""
    from ui.main_window import MainWindow
    from ui.settings_dialog import SettingsDialog
    w = MainWindow()
    started = []
    w._play_video = lambda v, resume=True: started.append(v["id"])
    w.playlist_widget.get_next_video = lambda: {"id": -1}
    try:
        for autoplay, skip in ((False, "30"), (True, "5")):
            dlg = SettingsDialog(w)
            dlg.settings_saved.connect(w._on_settings_saved)
            dlg.autoplay_cb.setChecked(autoplay)
            dlg.skip_combo.setCurrentText(f"{skip} seconds")
            dlg._save_settings()
            dispose(qapp, dlg)
            assert w.controls_widget._autoplay_enabled is autoplay
            assert w.controls_widget.autoplay_btn.text() == f"Auto: {'ON' if autoplay else 'OFF'}"
            assert w.controls_widget.rewind_btn.text() == f"⟲ {skip}s"
            started.clear()
            w._on_video_finished()
            assert started == ([-1] if autoplay else [])
    finally:
        dispose(qapp, w)


def test_capture_overlay_switch_in_settings_reaches_libvlc(qapp, real_db, monkeypatch):
    """Settings > Playback can turn off LibVLC's picture and file name over the video after Alt+S
    (2026-12-11, the user's wish; on by default, as before). LibVLC reads its options when it
    starts, so the player started after the change gets them."""
    import sqlite3
    import vlc
    import vlc_player
    from ui.settings_dialog import SettingsDialog
    assert vlc_player.capture_overlay_args() == []                    # default: LibVLC's own
    seen = []
    real_instance = vlc.Instance

    def recording_instance(*args):
        seen.append(list(args[0]) if args and isinstance(args[0], list) else list(args))
        return real_instance(*args)
    monkeypatch.setattr(vlc, "Instance", recording_instance)
    for show in (False, True):
        dlg = SettingsDialog()
        assert dlg.capture_overlay_cb.isChecked() is (not show)       # shows what is stored
        dlg.capture_overlay_cb.setChecked(show)
        dlg._save_settings()
        dispose(qapp, dlg)
        assert database.get_setting(config.CAPTURE_OVERLAY_SETTING) == ("true" if show else "false")
        player = vlc_player.VLCPlayer()
        try:
            print(f"show={show}: LibVLC options {seen[-1]}")
            assert all((a in seen[-1]) is (not show) for a in vlc_player.NO_CAPTURE_OVERLAY_ARGS)
        finally:
            player.shutdown()

    def no_library(*args, **kwargs):
        raise sqlite3.OperationalError("no such table: settings")
    monkeypatch.setattr(database, "get_bool_setting", no_library)
    assert vlc_player.capture_overlay_args() == []        # before the library exists: the default


def test_ctrl_enter_applies_the_text_in_the_slide_studio(qapp):
    """The text dialog's button says "Apply Text (Ctrl+Enter)"; the keys did nothing."""
    from ui.snapshot_editor_dialog import TextEditorDialog
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        dlg = TextEditorDialog("first line")
        dlg.show()
        dlg.activateWindow()
        QTest.qWaitForWindowActive(dlg)
        dlg.text_edit.setFocus()
        dlg.text_edit.moveCursor(dlg.text_edit.textCursor().MoveOperation.End)
        QTest.keyClick(dlg.text_edit, Qt.Key.Key_Return)                 # Enter alone: a new line
        QTest.keyClicks(dlg.text_edit, "second line")
        assert dlg.isVisible() and dlg.text_edit.toPlainText() == "first line\nsecond line"
        QTest.keyClick(dlg.text_edit, key, Qt.KeyboardModifier.ControlModifier)
        process_events(qapp)
        assert dlg.result() == dlg.DialogCode.Accepted and not dlg.isVisible(), key
        assert dlg.get_data()["text"] == "first line\nsecond line"
        dispose(qapp, dlg)


def test_titles_with_tags_are_shown_as_typed(qapp, real_db):
    """A course or lesson about HTML ("HTML <p> and <div> basics") lost its tags in the course
    header and the audio-lesson title (shown as rich text: "HTML / and / basics")."""
    from ui.playlist_widget import PlaylistWidget
    from ui.video_widget import VideoWidget
    title = "HTML <p> and <div> basics"
    pid = database.create_playlist(title)
    pw = PlaylistWidget()
    vw = VideoWidget()
    try:
        pw.load_playlist(pid)
        vw.set_audio_mode(True, title)
        for label in (pw.header_title, vw.audio_title_lbl):
            assert label.text() == title and label.textFormat() == Qt.TextFormat.PlainText
    finally:
        dispose(qapp, pw)
        dispose(qapp, vw)


def test_notebook_views_never_open_pictures_on_another_computer(qapp, real_db):
    """On Windows Qt opens file://server/share/x.png as \\\\server\\share\\x.png, and Windows offers
    the user's sign-in to that server. The notebook editor and the quick-note preview show a
    blank pixel instead; pictures in the library still load."""
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QTextDocument
    from ui.image_cache import blocked_picture_url
    from ui.quick_note import QuickNoteBar
    from ui.smart_notes_workspace import CourseNotebookEdit
    picture = config.SNAPSHOT_DIR / "mine.png"
    QImage(4, 3, QImage.Format.Format_RGB32).save(str(picture), "PNG")
    image = QTextDocument.ResourceType.ImageResource.value
    editor, bar = CourseNotebookEdit(), QuickNoteBar(None, floating=False)
    try:
        for view in (editor, bar.preview):
            for ref in ("file://attacker.example/share/a.png", "//attacker.example/share/b.png",
                        r"\\attacker.example\share\c.png", "file:////attacker.example/share/d.png"):
                url = QUrl(ref)
                assert blocked_picture_url(url), ref
                got = view.loadResource(image, url)
                assert isinstance(got, QImage) and got.size().width() == 1, (type(view).__name__, ref)
            mine = QUrl.fromLocalFile(str(picture))
            assert not blocked_picture_url(mine)
            loaded = view.loadResource(image, mine)
            assert loaded is None or not isinstance(loaded, QImage) or loaded.width() != 1
    finally:
        dispose(qapp, editor)
        dispose(qapp, bar)


def test_the_quick_note_preview_never_reads_pictures_on_another_computer(qapp, monkeypatch):
    """The quick-note preview sizes its pictures itself. That step opened every picture link of
    the notebook as a file (QImage(name)) - also \\\\server\\share\\x.png, which on Windows
    offers the user's sign-in to that server, although the preview's own loader refuses it."""
    import notebook_links
    import ui.quick_note as qn
    opened = []
    monkeypatch.setattr(qn, "QImage", lambda name="", *a: opened.append(str(name)) or QImage(), raising=False)
    real_size = getattr(qn, "source_size", None)
    monkeypatch.setattr(qn, "source_size", lambda path: opened.append(str(path)) or real_size(path),
                        raising=False)
    pid = database.create_playlist("Course")
    mine = config.SNAPSHOT_DIR / "mine.png"
    QImage(40, 30, QImage.Format.Format_RGB32).save(str(mine), "PNG")
    database.save_notebook_text(pid, database.MAIN_NOTEBOOK_ID, "\n\n".join([
        "![Screenshot](//attacker.example/share/a.png)",
        "![Screenshot](file://attacker.example/share/b.png)",
        notebook_links.image_link(mine.resolve().as_posix())]))
    from PyQt6.QtWidgets import QWidget
    host = QWidget()
    host.resize(900, 700)
    bar = qn.QuickNoteBar(host, floating=False)
    try:
        bar.open_notebook(pid, database.get_notebooks(pid)[0], 1, "Course")
        process_events(qapp, 50)
        print("opened:", opened)
        assert not [p for p in opened if database.is_network_path(p) or "attacker" in p]
        assert [p for p in opened if p.endswith("mine.png")]          # the library's picture is sized
    finally:
        dispose(qapp, host)


def test_opening_an_export_menu_saves_notebook_typing_first(qapp, real_db):
    """Course exports include the notebooks; typing still waiting for its 400 ms save is written
    as soon as an export menu opens (the .odt export already did this, the others did not)."""
    from ui.notes_widget import NotesWidget
    drawer = NotesWidget()
    try:
        drawer.set_video(database.get_videos(70)[0]["id"], 70)
        drawer.show()
        drawer._switch_notes_tab(2)
        process_events(qapp, 30)
        panel = drawer.notebook_panel
        panel.editor.setPlainText("typed just before exporting")
        assert panel.has_pending_edit()
        drawer.export_btn.menu().aboutToShow.emit()
        assert not panel.has_pending_edit()
        assert database.get_course_notebook(70).strip() == "typed just before exporting"
    finally:
        dispose(qapp, drawer)


def test_a_picture_that_cannot_be_saved_is_not_linked(qapp, real_db, monkeypatch):
    """Pasting a picture into a notebook ignored a failed save (full disk) and linked a file that
    was never written."""
    from PyQt6.QtCore import QMimeData
    from ui.custom_dialogs import DarkMessageBox
    from ui.smart_notes_workspace import CourseNotebookEdit
    warned = []
    monkeypatch.setattr(DarkMessageBox, "warning", classmethod(lambda cls, *a, **k: warned.append(a[1:]) or 0))
    monkeypatch.setattr(QImage, "save", lambda self, *a, **k: False)
    editor = CourseNotebookEdit()
    try:
        mime = QMimeData()
        mime.setImageData(QImage(8, 8, QImage.Format.Format_RGB32))
        editor.insertFromMimeData(mime)
        assert "![" not in editor.toMarkdown() and warned and "could not be saved" in warned[0][1]
        assert list(config.SNAPSHOT_DIR.glob("notebook_snap_*")) == []
    finally:
        dispose(qapp, editor)


def test_a_chosen_picture_that_cannot_be_copied_is_reported(qapp, real_db, tmp_path, monkeypatch):
    """Audit 2 (2026-12-07): Attach Image in Edit Note - and the card's Choose Image, the
    notebook's Insert Image - copied the file without catching errors, so a full disk, a file
    without permission or one deleted meanwhile ended in an unhandled error. Now the failure is
    reported, no half-written copy stays and nothing is linked; a file that is not a picture is
    refused (its slide could never be shown)."""
    import shutil
    from PyQt6.QtWidgets import QFileDialog
    from ui import smart_notes_workspace as snw
    from ui.custom_dialogs import DarkMessageBox
    warned = []
    monkeypatch.setattr(DarkMessageBox, "warning", classmethod(lambda cls, *a, **k: warned.append(a[1:]) or 0))
    picture = tmp_path / "chosen.png"
    assert QImage(32, 18, QImage.Format.Format_RGB32).save(str(picture), "PNG")
    chosen = [str(picture)]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (chosen[0], "")))
    real_copy = shutil.copy2

    def full_disk(src, dst, *a, **k):
        Path(dst).write_bytes(b"half a picture")          # a copy that stops part-way
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(snw.shutil, "copy2", full_disk)

    vid = database.get_videos(70)[0]["id"]
    note_id = database.add_note(vid, 1000, "a note")
    before = set(config.SNAPSHOT_DIR.iterdir())
    dlg = snw.EditNoteDialog("a note", "", note_id=note_id)
    card = snw.NoteCardWidget(database.get_note_by_id(note_id))
    editor = snw.CourseNotebookEdit()
    try:
        dlg._on_attach_file()
        card._on_pick_image_file()
        editor._insert_image_from_file_dialog()
        print("warnings:", warned)
        assert len(warned) == 3 and all("No space left on device" in w[1] for w in warned)
        assert dlg.snapshots == [] and not database.get_note_by_id(note_id)["snapshot_path"]
        assert "![" not in editor.toMarkdown()
        assert set(config.SNAPSHOT_DIR.iterdir()) == before          # no half-written copies

        warned.clear()
        not_a_picture = tmp_path / "notes.txt"
        not_a_picture.write_text("text", encoding="utf-8")
        chosen[0] = str(not_a_picture)
        dlg._on_attach_file()
        assert len(warned) == 1 and "picture file" in warned[0][1] and dlg.snapshots == []

        monkeypatch.setattr(snw.shutil, "copy2", real_copy)         # a copy that works is linked
        chosen[0] = str(picture)
        warned.clear()
        dlg._on_attach_file()
        assert not warned and len(dlg.snapshots) == 1
        assert Path(dlg.snapshots[0]).parent == config.SNAPSHOT_DIR.resolve()
        assert Path(dlg.snapshots[0]).read_bytes() == picture.read_bytes()
    finally:
        for widget in (dlg, card, editor):
            dispose(qapp, widget)


def test_themed_dialogs_show_titles_and_questions_as_typed(qapp):
    """Audit 2 (2026-12-07): the title of the themed message box and the title and question of the
    input dialog were rich-text labels (the message text already was plain). Every caller passes
    fixed text today; a title with a course or file name in it must still never become HTML."""
    from PyQt6.QtWidgets import QLabel
    from ui.custom_dialogs import DarkInputDialog, DarkMessageBox
    typed = "HTML <b>basics</b> & <img src=x>"
    box = DarkMessageBox(None, typed, "text")
    ask = DarkInputDialog(None, typed, typed)
    try:
        for dialog, names in ((box, ("titleLabel", "textLabel")), (ask, ("titleLabel", "promptLabel"))):
            for name in names:
                label = dialog.findChild(QLabel, name)
                assert label.textFormat() == Qt.TextFormat.PlainText, name
        assert box.findChild(QLabel, "titleLabel").text() == typed
    finally:
        dispose(qapp, box)
        dispose(qapp, ask)


def test_slide_studio_fits_a_laptop_screen(qapp, tmp_path):
    """The studio's two toolbar rows needed ~1500 px (at least 1345), so on a 1366 px laptop screen
    the window was wider than the screen and the drop-downs were cut ("Medium (4"). The rows now
    wrap; every control keeps at least the width it needs."""
    from PyQt6.QtWidgets import QComboBox
    from ui.snapshot_editor_dialog import SnapshotEditorDialog
    picture = tmp_path / "slide.png"
    QImage(1280, 720, QImage.Format.Format_RGB32).save(str(picture), "PNG")
    studio = SnapshotEditorDialog(str(picture))
    try:
        assert studio.minimumSizeHint().width() <= 1000, studio.minimumSizeHint()
        for width in (1000, 1280, 1600):
            studio.resize(width, 760)
            studio.show()
            process_events(qapp, 50)
            assert studio.width() == width
            squeezed = [(c.currentText(), c.width(), c.minimumSizeHint().width())
                        for c in studio.findChildren(QComboBox) if c.isVisible()
                        and c.width() < c.minimumSizeHint().width()]
            assert squeezed == [], (width, squeezed)
    finally:
        dispose(qapp, studio)


def test_slide_studio_bold_and_italic_buttons_show_their_letters(qapp, tmp_path):
    """The studio's B and I buttons (26 px wide) showed as an empty blue and an empty grey square
    (the README picture): the theme's 14 px padding on each side left no room for the letter, and
    the mathematical letters they used are missing in many fonts."""
    from ui.snapshot_editor_dialog import SnapshotEditorDialog
    from ui.styles import DARK_THEME
    qapp.setStyleSheet(DARK_THEME)                  # as the main window does for the whole app
    picture = tmp_path / "slide.png"
    QImage(1280, 720, QImage.Format.Format_RGB32).save(str(picture), "PNG")
    studio = SnapshotEditorDialog(str(picture))
    try:
        studio.resize(1400, 800)
        studio.show()
        process_events(qapp, 50)
        for button in (studio.btn_bold, studio.btn_italic):
            img = button.grab().toImage()
            bg = img.pixelColor(img.width() // 2, 4)                     # inside, above the letter
            ink = sum(1 for x in range(4, img.width() - 4) for y in range(4, img.height() - 4)
                      if abs(img.pixelColor(x, y).lightness() - bg.lightness()) > 90)
            print(repr(button.text()), "letter pixels:", ink)
            assert ink >= 12, (button.text(), ink)
    finally:
        dispose(qapp, studio)


def test_about_shows_the_copyright_line(qapp):
    """GPL v3 section 0: a program with a user interface shows an appropriate copyright notice."""
    from PyQt6.QtWidgets import QLabel
    from ui.help_dialogs import AboutDialog
    about = AboutDialog(None, str(config.LIBRARY_ROOT)) if AboutDialog.__init__.__code__.co_argcount > 2 else AboutDialog(None)
    try:
        texts = " ".join(lbl.text() for lbl in about.findChildren(QLabel))
        assert "Copyright © 2026 the Study Media Player authors." in texts
    finally:
        dispose(qapp, about)


# --- Dangerous actions are hard to trigger by accident (2026-12-11, the user's request) ----------

def _danger_dialog(qapp, confirm_text=None):
    from ui.custom_dialogs import DangerConfirmDialog
    dlg = DangerConfirmDialog(None, "Delete Course", "Delete it?", "Delete Course", confirm_text)
    dlg.show()
    process_events(qapp, 30)
    return dlg


def test_danger_dialog_cancels_unless_its_red_button_is_pressed(qapp):
    """Enter (wherever the focus is), Esc, ✕ and Cancel never confirm; only the red button named
    after the action does. A plain Yes/No question also answers No to Enter."""
    from PyQt6.QtWidgets import QDialog
    from ui.custom_dialogs import DarkMessageBox
    for how in ("Enter", "Enter on the red button", "Esc", "✕", "Cancel"):
        dlg = _danger_dialog(qapp)
        try:
            assert dlg.cancel_button.isDefault() and not dlg.action_button.autoDefault()
            assert dlg.action_button.text() == "Delete Course" and dlg.action_button.isEnabled()
            if how == "Enter":
                QTest.keyClick(dlg, Qt.Key.Key_Return)
            elif how == "Enter on the red button":
                dlg.action_button.setFocus()
                QTest.keyClick(dlg.action_button, Qt.Key.Key_Return)
            elif how == "Esc":
                QTest.keyClick(dlg, Qt.Key.Key_Escape)
            elif how == "✕":
                dlg.close_btn.click()
            else:
                dlg.cancel_button.click()
            process_events(qapp, 20)
            assert not dlg.confirmed and not dlg.isVisible(), how
            assert dlg.result() == QDialog.DialogCode.Rejected, how
        finally:
            dispose(qapp, dlg)
    dlg = _danger_dialog(qapp)
    try:
        dlg.action_button.click()
        assert dlg.confirmed and dlg.result() == QDialog.DialogCode.Accepted
    finally:
        dispose(qapp, dlg)
    box = DarkMessageBox(None, "Question", "Sure?", icon_type="question",
                         buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.show()
    process_events(qapp, 30)
    try:
        QTest.keyClick(box, Qt.Key.Key_Return)
        assert box.selected_button == QMessageBox.StandardButton.No
    finally:
        dispose(qapp, box)


def test_danger_dialog_with_a_name_to_type(qapp):
    """For the biggest losses the red button works only after the name is typed (case and extra
    spaces do not matter). Enter in the field confirms once the name is complete and does nothing
    before: it used to reach Cancel, so the dialog closed silently after the user typed the name."""
    from PyQt6.QtWidgets import QDialog, QLabel
    name = "Linear Algebra <b>II</b>"                 # user data: shown as typed, never as HTML
    dlg = _danger_dialog(qapp, confirm_text=name)
    try:
        prompt = next(lbl for lbl in dlg.findChildren(QLabel) if lbl.text().startswith("To confirm"))
        assert prompt.text() == f"To confirm, type: {name}"
        assert prompt.textFormat() == Qt.TextFormat.PlainText
        assert not dlg.action_button.isEnabled()
        dlg.action_button.click()
        QTest.keyClicks(dlg.confirm_edit, "Linear Algebra")
        QTest.keyClick(dlg.confirm_edit, Qt.Key.Key_Return)
        process_events(qapp, 20)
        assert dlg.isVisible() and not dlg.confirmed and not dlg.action_button.isEnabled()
        dlg.confirm_edit.clear()
        QTest.keyClicks(dlg.confirm_edit, "  linear algebra  <B>ii</B> ")
        assert dlg.action_button.isEnabled()
        QTest.keyClick(dlg.confirm_edit, Qt.Key.Key_Return)
        process_events(qapp, 20)
        assert dlg.confirmed and dlg.result() == QDialog.DialogCode.Accepted
    finally:
        dispose(qapp, dlg)


def _answer_danger_dialog(qapp, steps, seen):
    """Runs `steps(dialog)` on the red confirmation once it is open (it runs its own event loop);
    closes it in any case, so a failing step cannot leave the test waiting."""
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from ui.custom_dialogs import DangerConfirmDialog

    def act():
        dlg = QApplication.activeModalWidget()
        if not isinstance(dlg, DangerConfirmDialog):
            QTimer.singleShot(20, act)
            return
        try:
            seen.append(_dialog_text(dlg))
            steps(dlg)
        except Exception as e:                    # reported by the test (len(seen) / its content)
            seen.append(e)
        finally:
            if dlg.isVisible():
                dlg.reject()
    QTimer.singleShot(20, act)


def _dialog_text(dlg) -> str:
    from PyQt6.QtWidgets import QLabel
    return next(lbl.text() for lbl in dlg.findChildren(QLabel) if lbl.objectName() == "textLabel")


def _backups(reason: str) -> set:
    return set(database.BACKUP_DIR.glob(f"study_player_backup_*_{reason}.db"))


def test_deleting_a_course_with_notes_needs_its_name(qapp, real_db):
    """Course Library: delete and reset sit apart in a red "danger zone"; deleting a course with
    notes works only after its name is typed, and a safety backup is saved first."""
    from ui.course_manager_dialog import CourseManagerDialog
    pid = max((p["id"] for p in database.get_all_playlists()),
              key=lambda p: database.course_study_data(p)["notes"])
    data = database.course_study_data(pid)
    title = database.get_playlist(pid)["title"]
    assert data["notes"] > 0
    mgr = CourseManagerDialog(None, active_playlist_id=pid)
    mgr.show()
    process_events(qapp, 30)
    try:
        row = next(r for r in range(mgr.table.rowCount())
                   if mgr.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == pid)
        mgr.table.selectRow(row)
        assert mgr.delete_btn.text() == "🗑️ Delete Course..." and mgr.reset_btn.text() == "↺ Reset Progress..."
        seen = []

        def press_enter_then_red_button(dlg):
            assert not dlg.action_button.isEnabled()
            dlg.action_button.click()                     # nothing: the name is not typed
            QTest.keyClick(dlg, Qt.Key.Key_Return)        # cancels
        _answer_danger_dialog(qapp, press_enter_then_red_button, seen)
        mgr.delete_btn.click()
        assert database.get_playlist(pid) is not None and not _backups("pre_delete_course")
        assert f"{data['notes']} note(s)" in seen[0] and len(seen) == 1, seen

        def type_the_name(dlg):
            QTest.keyClicks(dlg.confirm_edit, title)
            dlg.action_button.click()
        _answer_danger_dialog(qapp, type_the_name, seen)
        mgr.delete_btn.click()
        assert len(seen) == 2, seen
        assert database.get_playlist(pid) is None
        (backup,) = _backups("pre_delete_course")
        from conftest import open_read_only
        with open_read_only(backup) as conn:              # the backup still has the course
            assert conn.execute("SELECT title FROM playlists WHERE id = ?", (pid,)).fetchone()[0] == title
    finally:
        dispose(qapp, mgr)


def test_course_progress_is_reset_only_from_the_course_library(window):
    """The Settings menu had "Reset Current Course Progress..." right under Preferences."""
    texts = [a.text() for m in window.menuBar().actions() if m.menu() for a in m.menu().actions()]
    assert any("Preferences" in t for t in texts)
    assert not any("Reset" in t for t in texts), texts


def test_saving_settings_recalculates_progress_only_when_the_rules_change(qapp, real_db, monkeypatch):
    """Every Settings save used to rewrite every lesson's progress. With Strict Progress Mode on,
    a completed lesson opened again at its start then lost its progress and completed mark,
    whatever setting the user had changed. Now only a change of the progress rules recalculates,
    and when that lowers anything it asks in red, with the numbers, after a safety backup."""
    from PyQt6.QtWidgets import QDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.settings_dialog import SettingsDialog
    lesson = next(v for v in database.get_videos(70) if (v["duration_ms"] or 0) > 0)
    with database.get_connection() as conn:       # completed, then opened again at its start
        conn.execute("UPDATE videos SET is_completed = 1, progress_pct = 100.0, last_position_ms = 0 "
                     "WHERE id = ?", (lesson["id"],))
    asked, answer = [], [False]
    monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(
        lambda cls, parent, title, text, action, *a: asked.append((text, action)) or answer[0]))

    def state():
        with database.get_connection() as conn:
            row = conn.execute("SELECT progress_pct, is_completed FROM videos WHERE id = ?",
                               (lesson["id"],)).fetchone()
        return (row[0], row[1])

    from ui.main_window import MainWindow
    w = MainWindow()
    try:
        for strict in ("true", "false"):          # the rules as stored: nothing recalculated
            database.set_setting("strict_progress_mode", strict)
            dlg = SettingsDialog(w)
            dlg.settings_saved.connect(w._on_settings_saved)
            dlg.skip_combo.setCurrentText("30 seconds")
            dlg._save_settings()
            assert dlg.result() == QDialog.DialogCode.Accepted
            dispose(qapp, dlg)
            assert state() == (100.0, 1) and asked == [], strict
    finally:
        dispose(qapp, w)

    threshold = database.get_float_setting("auto_complete_threshold", 90.0)
    with database.get_connection() as conn:       # what strict mode would clear, counted here
        expected = sum(1 for d, p, c in conn.execute(
            "SELECT duration_ms, last_position_ms, is_completed FROM videos WHERE duration_ms > 0")
            if c and round(min(100.0, (p or 0) * 100.0 / d), 1) < threshold)
    assert expected >= 1
    dlg = SettingsDialog()
    try:
        dlg.strict_progress_cb.setChecked(True)
        dlg._save_settings()                      # Cancel: nothing saved, the dialog stays open
        assert len(asked) == 1 and asked[0][1] == "Save and Recalculate"
        assert f"• {expected} lesson(s) would lose their completed mark" in asked[0][0], asked[0][0]
        assert database.get_setting("strict_progress_mode") == "false" and state() == (100.0, 1)
        assert dlg.result() != QDialog.DialogCode.Accepted and not _backups("pre_progress_rules")
        answer[0] = True
        dlg._save_settings()
        assert database.get_setting("strict_progress_mode") == "true" and state() == (0.0, 0)
        assert len(_backups("pre_progress_rules")) == 1
    finally:
        dispose(qapp, dlg)
    dlg = SettingsDialog()                        # lowering the limit only adds: no question
    try:
        dlg.threshold_spin.setValue(int(threshold) - 10)
        dlg._save_settings()
        assert len(asked) == 2 and database.get_float_setting("auto_complete_threshold", 0) == int(threshold) - 10
    finally:
        dispose(qapp, dlg)


def _lesson_menu(monkeypatch, panel, video_id, choice):
    """Opens the lesson's right-click menu and picks the entry starting with `choice`."""
    from PyQt6.QtWidgets import QMenu
    picked = []

    def pick(menu, *a):
        act = next(a for a in menu.actions() if a.text().startswith(choice))
        picked.append(act.text())
        return act
    monkeypatch.setattr(QMenu, "exec", pick)
    lw = panel.list_widget
    row = next(i for i in range(lw.count()) if lw.item(i).data(Qt.ItemDataRole.UserRole)["id"] == video_id)
    lw.scrollToItem(lw.item(row))
    panel._show_context_menu(lw.visualItemRect(lw.item(row)).center())
    monkeypatch.undo()
    return picked


def test_lesson_reset_and_remove_ask_in_red(window, monkeypatch):
    """"Reset Progress" in a lesson's right-click menu acted at once; "Remove from Playlist" asked
    only when the lesson had notes."""
    from ui.custom_dialogs import DarkMessageBox
    panel = window.playlist_widget
    panel.load_playlist(70)
    lessons = [v for v in database.get_videos(70) if (v["duration_ms"] or 0) > 0]
    with_notes = {r[0] for r in source_rows("SELECT DISTINCT video_id FROM notes", db=config.DB_PATH)}
    lesson = next(v for v in lessons if v["id"] not in with_notes)
    noted = next(v for v in lessons if v["id"] in with_notes)
    n_notes = len(database.get_notes(noted["id"]))
    position = lesson["duration_ms"] // 3
    database.update_video_progress(lesson["id"], position, lesson["duration_ms"])
    panel.refresh_list()
    asked, answer = [], [False]

    def stub(cls, parent, title, text, action, *a):
        asked.append((title, text, action))
        return answer[0]
    for case in ("cancel", "confirm"):
        answer[0] = case == "confirm"
        monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(stub))
        _lesson_menu(monkeypatch, panel, lesson["id"], "↺ Reset Progress")
        v = database.get_video_by_id(lesson["id"])
        assert (v["last_position_ms"] == 0) is answer[0], case
        assert asked[-1][2] == "Reset Progress" and config.format_time(position) in asked[-1][1]
    for case in ("cancel", "confirm"):
        answer[0] = case == "confirm"
        for video in (noted, lesson):
            monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(stub))
            _lesson_menu(monkeypatch, panel, video["id"], "🗑️ Remove from Course")
            assert (database.get_video_by_id(video["id"]) is None) is answer[0], (case, video is noted)
            assert asked[-1][2] == "Remove Lesson"
            if video is noted:
                assert f"{n_notes} study note(s)" in asked[-1][1]
        assert len(_backups("pre_remove_lesson")) == (1 if answer[0] else 0)


# --- Found in the audit of 2026-12-11 (the user's reports and a sweep on a real GNOME session) ----

@pytest.mark.parametrize("width", [920, 960])
def test_course_library_shows_course_names_in_full(qapp, real_db, width):
    """The name column stretched over what the "⚠ missing" counts and a fixed 280 px progress bar
    left: about 100 px, and a 12-letter name (bold, with padding) became "● …" (user's report).
    Now the names get the width they need and the progress bar column takes the rest; a name
    longer than the table allows is cut (the progress bar then at its smallest), but the other
    columns stay readable."""
    from PyQt6.QtGui import QFontMetrics
    from ui.course_manager_dialog import CourseManagerDialog
    long_name = "Statistics and Probability for Data Science - Complete Lecture Series 2026"
    database.create_playlist(long_name)
    short_name = "Statistics Fundamentals II"                  # fits now, did not fit before
    database.create_playlist(short_name)
    mgr = CourseManagerDialog(None, active_playlist_id=70)
    mgr.resize(width, 620)
    mgr.show()
    process_events(qapp, 80)
    try:
        t = mgr.table
        widths = [t.columnWidth(c) for c in range(4)]
        print("columns at", width, "px:", widths, "viewport", t.viewport().width())
        cut = []
        for r in range(t.rowCount()):
            item = t.item(r, 0)
            need = QFontMetrics(item.font()).horizontalAdvance(item.text()) + 2 * 8
            if need > widths[0]:
                cut.append(item.text())
            assert item.toolTip()                                   # the full name on hover
        print("names cut:", cut)
        assert any(long_name in n for n in cut)
        assert not any(short_name in n for n in cut)
        if cut:                     # a name is cut only when no width is left to give it
            assert widths[2] == mgr.MIN_PROGRESS_WIDTH, widths
        assert widths[2] >= mgr.MIN_PROGRESS_WIDTH
        assert sum(widths) <= t.viewport().width() + 1              # nothing pushed out of view
    finally:
        dispose(qapp, mgr)


def test_settings_drop_down_lists_show_every_choice(qapp, real_db):
    """The list of "How often" (Every day / Every week) opened over the box with scroll arrows and
    showed the second choice cut in half (user's report): the list's padding was not counted in
    its height. Every drop-down in Settings now shows all its choices in full."""
    from PyQt6.QtWidgets import QComboBox
    from ui.settings_dialog import SettingsDialog
    from ui.styles import DARK_THEME
    qapp.setStyleSheet(DARK_THEME)                  # as the main window does for the whole app
    dlg = SettingsDialog()
    dlg.show()
    process_events(qapp, 50)
    try:
        combos = dlg.findChildren(QComboBox)
        assert dlg.offsite_interval_combo in combos
        for c in combos:
            c.showPopup()
            process_events(qapp, 30)
            v = c.view()
            need = sum(v.sizeHintForRow(i) for i in range(c.count()))
            print(c.objectName() or [c.itemText(i) for i in range(c.count())], "list", v.viewport().height(), "needs", need)
            assert v.viewport().height() >= need
            assert not v.verticalScrollBar().isVisible()
            c.hidePopup()
            process_events(qapp, 20)
    finally:
        dispose(qapp, dlg)


def test_settings_fit_a_screen_with_a_title_bar_and_top_bar(qapp, real_db):
    """At 92 % of the screen the Save button reached the bottom edge of a 1920x1080 GNOME screen
    (Qt does not know the top bar there, and the title bar comes on top)."""
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog()
    try:
        screen_h = dlg.screen().availableGeometry().height()
        assert dlg.height() <= 0.85 * screen_h + 1
    finally:
        dispose(qapp, dlg)


def test_restoring_a_backup_saves_and_stops_first_then_always_restarts(qapp, real_db, monkeypatch):
    """After a restore the player asked whether to restart; without a restart every view still
    showed the old library, and the open notebook or the playing lesson could be saved over the
    restored one. Now the window saves what is open (into the safety backup), stops the lesson,
    the backup is restored and the player starts again."""
    from PyQt6.QtWidgets import QFileDialog
    import ui.library_setup as library_setup
    from ui.custom_dialogs import DarkMessageBox
    from ui.main_window import MainWindow
    from ui.settings_dialog import SettingsDialog
    backup = database.create_automatic_backup(reason="manual")
    later = database.create_playlist("Made after the backup")
    w = MainWindow()
    calls, told = [], []
    monkeypatch.setattr(w, "_persist_study_state", lambda: calls.append("save what is open"))
    monkeypatch.setattr(w.player, "stop", lambda: calls.append("stop the lesson"))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (backup, "")))
    monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(lambda cls, *a: calls.append("asked") or True))
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, p, title, text: told.append(text) or 0))
    monkeypatch.setattr(library_setup, "restart_application", lambda: calls.append("restart") or True)
    try:
        dlg = SettingsDialog(w, backup_scheduler=w.offsite_backup)
        dlg.restore_starting.connect(w._before_restore)
        dlg._restore_backup_file()
        assert calls == ["asked", "save what is open", "stop the lesson", "restart"]
        assert database.get_playlist(later) is None                   # the backup's library
        assert "starts again" in told[-1]
        import inspect
        assert "restore_starting.connect(self._before_restore)" in inspect.getsource(MainWindow._open_settings_dialog)
    finally:
        dispose(qapp, w)


def test_ticked_boxes_show_a_tick(qapp):
    """Ticked boxes were only filled red (hard to read as "on"); the theme now draws a tick."""
    from ui.styles import DARK_THEME
    import re
    path = re.search(r'QCheckBox::indicator:checked \{\s*image: url\("([^"]+)"\)', DARK_THEME).group(1)
    assert Path(path).is_file() and Path(path).name == "check_mark.png"


def test_removing_the_playing_lesson_or_its_course_closes_it(qapp, sample_library, monkeypatch):
    """Deleting the course of the lesson that was playing (or removing that lesson) left it
    playing; a note typed then raised "FOREIGN KEY constraint failed" and the text was lost.
    Now the player stops and shows no lesson; a note for a lesson that is gone keeps its text
    and says why it was not saved."""
    from ui.course_manager_dialog import CourseManagerDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.main_window import MainWindow
    warned = []
    monkeypatch.setattr(DarkMessageBox, "confirm_danger", classmethod(lambda cls, *a: True))
    monkeypatch.setattr(DarkMessageBox, "warning", classmethod(lambda cls, p, t, text: warned.append((t, text)) or 0))
    w = MainWindow()
    w.resize(1320, 820)
    w.show()
    process_events(qapp, 200)
    try:
        lessons = [v for v in database.get_videos(70) if os.path.isfile(v["file_path"])]
        w._play_video(lessons[0], resume=False)
        process_events(qapp, 800)
        assert w.player.is_playing()
        w.playlist_widget._confirm_remove_lesson(database.get_video_by_id(lessons[0]["id"]))
        process_events(qapp, 200)
        assert w.player.current_video is None and not w.player.is_playing()
        assert w.windowTitle() == "Study Media Player"

        w._play_video(lessons[1], resume=False)
        process_events(qapp, 800)
        mgr = CourseManagerDialog(w, active_playlist_id=70, before_change=w._persist_study_state)
        mgr.courses_updated.connect(w._on_course_manager_updated)
        row = next(r for r in range(mgr.table.rowCount()) if mgr.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == 70)
        mgr.table.selectRow(row)
        mgr._on_delete_course()
        process_events(qapp, 200)
        assert database.get_playlist(70) is None
        assert w.player.current_video is None and not w.player.is_playing()
        assert w.notes_widget.current_video_id is None

        # A note for a lesson that is gone (e.g. removed by another window of the drawer's view)
        w.notes_widget.set_video(lessons[1]["id"])
        w.notes_widget.note_edit.setPlainText("keep me")
        w.notes_widget._on_save_note()
        assert warned and "no longer in the library" in warned[-1][1]
        assert w.notes_widget.note_edit.toPlainText() == "keep me"
    finally:
        dispose(qapp, w)


def test_settings_say_when_backups_fail(qapp, real_db, monkeypatch):
    """Settings said "Automatic backups: on" in green whether or not the backup at the start had
    been written (a full disk, a read-only folder). Now it shows the newest backup, and a failure
    in orange until Backup Now works again."""
    from ui.custom_dialogs import DarkMessageBox
    from ui.settings_dialog import SettingsDialog
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, *a: 0))
    monkeypatch.setattr(DarkMessageBox, "warning", classmethod(lambda cls, *a: 0))
    files = list(database.BACKUP_DIR.glob("study_player_backup_*.db"))
    dlg = SettingsDialog()
    try:
        text = dlg.backup_status_lbl.text()
        assert f"{len(files)} backups" in text and "Newest:" in text, text
    finally:
        dispose(qapp, dlg)
    monkeypatch.setattr(database, "launch_backup", "")
    dlg = SettingsDialog()
    try:
        assert dlg.backup_status_lbl.text().startswith("⚠ The backup at this start")
        dlg._create_instant_backup()
        assert "Newest:" in dlg.backup_status_lbl.text()
    finally:
        dispose(qapp, dlg)


# --- The user's decisions of 2026-12-12 on what the audit noticed --------------------------------

def test_grid_and_list_say_completed_and_show_missing_files(qapp, tmp_path):
    """The lesson list's filter said "Done" where its cards, the grid's filter and the menus say
    "Completed", and the grid's cards said "✔ Done". A lesson whose file is gone looked like any
    other in the grid (the list says "⚠ File not found"). One word now, and both views say it."""
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QPainter
    from PyQt6.QtWidgets import QStyleOptionViewItem
    from ui.course_overview import CARD_H, CARD_W, GAP, CourseOverviewWidget
    from ui.playlist_widget import PlaylistWidget
    database.initialize()
    pid = database.create_playlist("Words")
    (tmp_path / "here.mp4").write_bytes(b"")
    with database.get_connection() as conn:
        for name in ("here.mp4", "gone.mp4"):
            conn.execute("INSERT INTO videos (playlist_id, title, file_path, file_name) VALUES (?, ?, ?, ?)",
                         (pid, name, str(tmp_path / name), name))
    ids = {v["title"]: v["id"] for v in database.get_videos(pid)}
    database.mark_video_completed(ids["here.mp4"], True)
    grid, plist = CourseOverviewWidget(), PlaylistWidget()
    grid.resize(900, 600)
    grid.show()
    plist.show()
    grid.load_playlist(pid)
    plist.load_playlist(pid, auto_sync=False)
    process_events(qapp, 50)
    try:
        assert grid.pill_completed.text() == "Completed"
        assert plist.pill_completed.text() == "Completed (1)"

        class Recorder(QPainter):
            def drawText(self, *args):
                texts.append(args[-1])
                return super().drawText(*args)

        painted = {}
        for r in range(grid.grid.count()):
            item = grid.grid.item(r)
            texts = []
            image = QImage(CARD_W + GAP, CARD_H + GAP, QImage.Format.Format_ARGB32)
            painter = Recorder(image)
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, CARD_W + GAP, CARD_H + GAP)
            grid.grid.itemDelegate().paint(painter, option, grid.grid.indexFromItem(item))
            painter.end()
            painted[item.data(Qt.ItemDataRole.UserRole)["title"]] = (texts, item.toolTip())
        print(painted)
        assert "✔ Completed" in painted["here.mp4"][0]
        assert "⚠ File not found" in painted["gone.mp4"][0]
        assert "File not found on this computer" in painted["gone.mp4"][1]
        assert "not found" not in painted["here.mp4"][1]
        assert not any("Done" in t for texts, _ in painted.values() for t in texts)
    finally:
        dispose(qapp, grid)
        dispose(qapp, plist)


def test_how_often_is_off_while_there_is_no_second_copy(qapp, real_db, tmp_path):
    """"How often" could be changed while the second copy was off, as if it did something."""
    from ui.settings_dialog import SettingsDialog
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    dlg = SettingsDialog()
    try:
        assert dlg.offsite_interval_combo.isEnabled() and dlg.offsite_interval_lbl.isEnabled()
        dlg._turn_offsite_off()
        assert not dlg.offsite_interval_combo.isEnabled() and not dlg.offsite_interval_lbl.isEnabled()
    finally:
        dispose(qapp, dlg)
    dlg = SettingsDialog()                       # opened while it is off
    try:
        assert not dlg.offsite_interval_combo.isEnabled()
    finally:
        dispose(qapp, dlg)


def test_notes_hub_notebook_switch_is_not_a_third_scope(qapp, real_db):
    """In the Notes Hub, "Course Timeline" and "Notebook" were both blue pills side by side, so
    they looked like one three-way choice of which notes to list; "Notebook" only shows or hides
    the notebooks on the right. It now looks like the header's panel switches and sits after
    the search box, on the notebooks' side."""
    from ui.smart_notes_workspace import SmartNotesWorkspace
    ws = SmartNotesWorkspace()
    ws.resize(1400, 800)
    ws.show()
    process_events(qapp, 50)
    try:
        toggle = ws.scope_notebook_toggle_btn
        assert toggle.objectName() != ws.scope_course_btn.objectName()
        assert toggle.objectName() == "sidebarToggleBtn"
        assert toggle not in ws.scope_group.buttons()
        x = lambda w: w.mapTo(ws, w.rect().topLeft()).x()
        assert x(toggle) > x(ws.search_edit) > x(ws.scope_course_btn)
        assert toggle.isChecked() and ws.notebook_frame.isVisible()
        toggle.click()
        assert not toggle.isChecked() and not ws.notebook_frame.isVisible()
        assert ws.scope_course_btn.isChecked()        # the list's scope is untouched
        toggle.click()
        assert toggle.isChecked() and ws.notebook_frame.isVisible()
    finally:
        dispose(qapp, ws)


def test_a_course_name_already_used_is_asked_about(qapp, real_db, monkeypatch, tmp_path):
    """Two courses could get the same name without a word, and folders with the same name (two
    "Week 1" folders) made two courses of one name. A typed name now asks first ("Choose Another
    Name" is the default and opens the field again with the text); a folder's name is numbered."""
    from PyQt6.QtWidgets import QFileDialog
    from ui import custom_dialogs
    from ui.course_manager_dialog import CourseManagerDialog
    existing = database.get_playlist(70)["title"]
    typed, asked = [], []

    def fake_get_text(parent, title, prompt, default_text=""):
        asked.append(default_text)
        return typed.pop(0), True

    def fake_exec(box):
        answer = answers.pop(0)
        texts = {b.text() for b in box.findChildren(custom_dialogs.QPushButton)}
        assert {"Use This Name", "Choose Another Name"} <= texts, texts
        box.selected_button = answer
        return 0

    monkeypatch.setattr(custom_dialogs.DarkInputDialog, "getText", staticmethod(fake_get_text))
    monkeypatch.setattr(custom_dialogs.DarkMessageBox, "exec", fake_exec)
    Yes, No = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
    mgr = CourseManagerDialog(None, active_playlist_id=70)
    try:
        # Create: the same name in other letters' case -> asked; "Choose Another Name" -> new name
        typed[:], answers = [existing.upper(), "Brand New Course"], [No]
        before = len(database.get_all_playlists())
        mgr._on_create_course()
        assert asked == ["", existing.upper()] and not answers
        titles = [p["title"] for p in database.get_all_playlists()]
        assert len(titles) == before + 1 and "Brand New Course" in titles
        # Renaming a course to its own name with other capitals is no question
        row = next(r for r in range(mgr.table.rowCount())
                   if mgr.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == 70)
        mgr.table.selectRow(row)
        typed[:], answers = [existing.lower()], []
        mgr._on_rename_course()
        assert database.get_playlist(70)["title"] == existing.lower()
        # Create again with the used name, kept on purpose
        typed[:], answers = [existing], [Yes]
        mgr._on_create_course()
        assert not answers
        same = [p for p in database.get_all_playlists()
                if database.search_fold(p["title"]) == database.search_fold(existing)]
        assert len(same) == 2
        # Folders with the same name become "Week 1" and "Week 1 (2)"
        monkeypatch.setattr(custom_dialogs.DarkMessageBox, "information", classmethod(lambda cls, *a: 0))
        for parent in ("a", "b"):
            folder = tmp_path / parent / "Week 1"
            folder.mkdir(parents=True)
            monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, f=folder: str(f)))
            mgr._on_import_folder()
        titles = [p["title"] for p in database.get_all_playlists()]
        assert "Week 1" in titles and "Week 1 (2)" in titles
    finally:
        dispose(qapp, mgr)


def test_course_library_import_of_a_folder_that_already_is_a_course(qapp, tmp_path, monkeypatch):
    """Course Library → Import Folder made a second course of a folder that already was one
    ("Week 1 (2)", the same videos twice, progress and notes split between them); the playlist's
    own Import Folder and dragging a folder already reused the course."""
    from PyQt6.QtWidgets import QFileDialog
    from ui.course_manager_dialog import CourseManagerDialog
    from ui.custom_dialogs import DarkMessageBox
    database.initialize()
    folder = tmp_path / "Week 1"
    folder.mkdir()
    (folder / "01 start.mp4").write_bytes(b"x")
    shown = []
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, *a, **k: shown.append(a[1:]) or 0))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(folder)))
    mgr = CourseManagerDialog(None)
    try:
        mgr._on_import_folder()
        assert [p["title"] for p in database.get_all_playlists()] == ["Week 1"]
        (folder / "02 next.mp4").write_bytes(b"x")
        mgr._on_import_folder()                               # the same folder again
        courses = database.get_all_playlists()
        assert [p["title"] for p in courses] == ["Week 1"]
        assert [v["file_name"] for v in database.get_videos(courses[0]["id"])] == ["01 start.mp4", "02 next.mp4"]
        assert "already" in shown[-1][1]
    finally:
        dispose(qapp, mgr)


# --- audit 2 (2026-12-13): views, shortcuts, drawer and Notes Hub in step ----------------------

def _key(qapp, w, key, mod=Qt.KeyboardModifier.NoModifier):
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    QTest.keyClick(QApplication.focusWidget() or w, key, mod)
    process_events(qapp, 60)


def test_every_shortcut_works_in_fullscreen_and_w_g_go_back(qapp, window, monkeypatch):
    """Qt switches off the shortcuts of a hidden menu bar, and fullscreen hides it: G, Shift+N /
    Shift+P, Ctrl+R, F1, ... did nothing there, and Shift+N opened the notes drawer (the window's
    own N). W (and now G) pressed again goes back to the player, as F1's list says; W did not."""
    from ui.course_manager_dialog import CourseManagerDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.help_dialogs import ShortcutsDialog
    from ui.settings_dialog import SettingsDialog
    for cls in (ShortcutsDialog, SettingsDialog, CourseManagerDialog):
        monkeypatch.setattr(cls, "exec", lambda self, *a: 0)          # modal: would wait for a click
    for name in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(DarkMessageBox, name, classmethod(lambda cls, *a, **k: 0))
    w = window
    fired = []
    for act in w.actions():
        act.triggered.connect(lambda *_, a=act: fired.append(a.shortcut().toString()))
    w.video_widget.setFocus()
    _key(qapp, w, Qt.Key.Key_W)
    assert w.view_stack.currentIndex() == 2
    w.smart_notes_workspace.setFocus()                 # not in a text field
    _key(qapp, w, Qt.Key.Key_W)
    assert w.view_stack.currentIndex() == 0, "W again goes back to the player"
    _key(qapp, w, Qt.Key.Key_G)
    assert w.view_stack.currentIndex() == 1
    _key(qapp, w, Qt.Key.Key_G)
    assert w.view_stack.currentIndex() == 0, "G again goes back to the player"

    w._toggle_fullscreen()
    process_events(qapp, 300)
    assert w.isFullScreen() and not w.menuBar().isVisible()
    w.video_widget.setFocus()
    drawer_before = w.notes_widget.isVisible()
    fired.clear()
    for key, mod in ((Qt.Key.Key_N, Qt.KeyboardModifier.ShiftModifier),
                     (Qt.Key.Key_P, Qt.KeyboardModifier.ShiftModifier),
                     (Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier),
                     (Qt.Key.Key_F1, Qt.KeyboardModifier.NoModifier),
                     (Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier),
                     (Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)):
        w.activateWindow()
        w.video_widget.setFocus()
        _key(qapp, w, key, mod)
    print("fired in fullscreen:", fired)
    assert fired == ["Shift+N", "Shift+P", "Ctrl+R", "F1", "Ctrl+,", "Ctrl+M"]
    assert w.notes_widget.isVisible() == drawer_before                # Shift+N is not N
    if w.isFullScreen():
        w.video_widget.setFocus()
        _key(qapp, w, Qt.Key.Key_G)
        assert w.view_stack.currentIndex() == 1
        w._toggle_fullscreen()
        process_events(qapp, 300)


def test_playlist_and_notes_buttons_from_the_grid_or_hub_show_their_panel(qapp, window):
    """On the grid, the header's "Playlist (P)" (lit, as the playlist was on) went back to the
    player and HID the playlist; N in the Notes Hub did the same to the notes drawer."""
    w = window
    w._set_playlist_visible(True)
    w._switch_to_grid_view()
    process_events(qapp, 50)
    w.btn_sidebar_toggle.click()
    process_events(qapp, 100)
    assert w.view_stack.currentIndex() == 0 and w.playlist_widget.isVisible()
    assert w.btn_sidebar_toggle.isChecked() and w.btn_player_view.isChecked()
    w._set_notes_visible(True)
    w._switch_to_notes_workspace()
    process_events(qapp, 50)
    w.btn_notes_toggle.click()
    process_events(qapp, 100)
    assert w.view_stack.currentIndex() == 0 and w.notes_widget.isVisible()
    assert not w.btn_notes_workspace.isChecked()
    w.btn_notes_toggle.click()                            # on the player it still toggles
    process_events(qapp, 100)
    assert not w.notes_widget.isVisible()


def test_drawer_and_notes_hub_share_the_captured_slide_and_the_notes(qapp, window, monkeypatch):
    """Alt+S puts the slide into both composers. Saved with a note in the drawer, it stayed
    waiting in the Notes Hub, and the next note written there got the same slide again; a note
    written, changed or deleted in one view stayed out of date in the other. Save without an open
    lesson did nothing at all; it says why now (the text stays)."""
    from ui.custom_dialogs import DarkMessageBox
    told = []
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, *a, **k: told.append(a[2]) or 0))
    w = window
    w.playlist_widget.active_video_id = None           # no lesson open (the start offers one)
    w._switch_to_notes_workspace()
    process_events(qapp, 50)
    w.smart_notes_workspace.note_input.setPlainText("typed before opening a lesson")
    w.smart_notes_workspace._save_note()
    assert told and "open a lesson first" in told[-1]
    assert w.smart_notes_workspace.note_input.toPlainText() == "typed before opening a lesson"
    w.smart_notes_workspace.note_input.clear()
    w._switch_to_player_view()

    video = database.get_videos(70)[0]
    w.playlist_widget.set_active_video(video["id"])   # as when its lesson is open
    w.notes_widget.set_video(video["id"], 70)
    w.smart_notes_workspace.set_active_video(video["id"], 70)
    slide = config.SNAPSHOT_DIR / "staged.png"
    _make_slide(slide, "PNG")
    w.notes_widget.set_staged_snapshot(str(slide))
    w.smart_notes_workspace.set_staged_snapshot(str(slide))
    before = len(database.search_notes(video_id=video["id"]))

    w._set_notes_visible(True)
    w.notes_widget.note_edit.setPlainText("written in the drawer")
    w.notes_widget._on_save_note()
    assert w.notes_widget.staged_snapshot_path is None
    assert w.smart_notes_workspace.staged_snapshot_path is None, "the Hub still offered the saved slide"

    w._switch_to_notes_workspace()
    process_events(qapp, 100)
    hub = w.smart_notes_workspace
    hub.note_input.setPlainText("written in the Hub")
    hub._save_note()
    notes = database.search_notes(video_id=video["id"])
    assert len(notes) == before + 2
    newest = next(n for n in notes if n["note_text"] == "written in the Hub")
    assert not (newest.get("snapshot_path") or "").strip(), "the slide was attached a second time"

    w._switch_to_player_view()
    process_events(qapp, 100)
    listed = {c.note["id"] for c in w.notes_widget.card_list.listed()}
    assert newest["id"] in listed, "the drawer did not show the note written in the Hub"
    hub._on_delete_note(newest["id"])
    listed = {c.note["id"] for c in w.notes_widget.card_list.listed()}
    assert newest["id"] not in listed, "the drawer still showed the deleted note"


def test_a_note_keeps_the_moment_where_writing_started(qapp, real_db):
    """A note's time was the moment it was SAVED: typing for 40 s put it 40 s late, and a lesson
    that changed meanwhile (autoplay) got the note. The moment is now set when writing starts
    (or a slide is captured) and shown in orange; a click on the time takes the current moment;
    an emptied box follows the player again. Both composers: the drawer and the Notes Hub."""
    from ui.notes_widget import NotesWidget
    from ui.smart_notes_workspace import SmartNotesWorkspace
    lessons = database.get_videos(70)
    first, second = lessons[0]["id"], lessons[1]["id"]
    drawer, hub = NotesWidget(), SmartNotesWorkspace()
    try:
        for view, edit, save, set_lesson in ((drawer, drawer.note_edit, drawer._on_save_note, drawer.set_video),
                                            (hub, hub.note_input, hub._save_note, hub.set_active_video)):
            set_lesson(first, 70)
            view.set_current_time(61_000)
            edit.setPlainText("the idea I want to remember")
            view.set_current_time(101_000)                   # 40 s of typing
            assert view.moment.button.text().endswith("01:01") and view.moment.button.property("pinned")
            set_lesson(second, 70)                           # autoplay opened the next lesson
            view.set_current_time(5_000)
            save()
            note = max(database.search_notes(playlist_id=70), key=lambda n: n["id"])
            print(type(view).__name__, "saved at", note["timestamp_ms"], "in lesson", note["video_id"])
            assert (note["video_id"], note["timestamp_ms"], note["note_text"]) == (first, 61_000,
                                                                                 "the idea I want to remember")
            assert view.moment.button.text().endswith("00:05") and not view.moment.button.property("pinned")
            # a click on the time takes the current moment; an emptied box follows the player again
            edit.setPlainText("second thought")
            view.set_current_time(9_000)
            view.moment.button.click()
            assert view.moment.video_and_time() == (second, 9_000)
            edit.clear()
            view.set_current_time(12_000)
            assert view.moment.video_and_time() == (second, 12_000) and view.moment.button.text().endswith("00:12")
    finally:
        dispose(qapp, drawer)
        dispose(qapp, hub)


def test_slide_studio_undo_selection_clicks_and_keys(qapp, tmp_path, monkeypatch):
    """The slide studio with real mouse and key events (audit 2026-12-13). Before: Undo took back
    only the last shape drawn (a move, Delete or Clear could not be undone) and left the toolbar
    on a shape that was gone; the floating toolbar stopped following after its first shape; a
    click without a drag added an empty shape, also when it only deselected; a text followed the
    mouse after OK; Ctrl snapped lines like Shift; Space pressed the tool button clicked last."""
    from PyQt6.QtCore import QPoint, QPointF
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QDialog
    import ui.snapshot_editor_dialog as sed
    picture = tmp_path / "slide.png"
    _make_slide(picture, "PNG")
    monkeypatch.setattr(sed.DarkMessageBox, "question",
                        classmethod(lambda cls, *a, **k: sed.DarkMessageBox.StandardButton.Yes))
    studio = sed.SnapshotEditorDialog(str(picture))
    canvas = studio.canvas
    left = Qt.MouseButton.LeftButton

    def at(x, y) -> QPoint:                       # a point of the picture, in the canvas
        return canvas._image_to_widget_coords(QPointF(x, y)).toPoint()

    def drag(a, b, mod=Qt.KeyboardModifier.NoModifier):
        QTest.mousePress(canvas, left, mod, a)
        for i in range(1, 6):
            QTest.mouseMove(canvas, a + (b - a) * i / 5)
        QTest.mouseRelease(canvas, left, mod, b)
        process_events(qapp, 20)

    def tool(kind):
        button = next(b for b in studio.tool_group.buttons() if b.property("tool_type") == kind)
        QTest.mouseClick(button, left)                          # a real click (it may take focus)
        process_events(qapp, 10)

    def shapes():
        return [(x.tool_type, x.start_point.x(), x.start_point.y(), x.end_point.x(), x.end_point.y())
                for x in canvas.strokes]

    try:
        studio.resize(1400, 860)
        studio.show()
        process_events(qapp, 100)
        tool(sed.Stroke.TOOL_RECT)
        drag(at(100, 100), at(200, 160))
        drag(at(400, 220), at(520, 300))
        assert len(canvas.strokes) == 2
        first, second = canvas.strokes
        # the floating toolbar follows the shape that is selected
        QTest.mouseClick(canvas, left, pos=at(150, 130))
        process_events(qapp, 20)
        bar_at_first = canvas.floating_toolbar.pos()
        QTest.mouseClick(canvas, left, pos=at(460, 260))
        process_events(qapp, 20)
        assert canvas.selected_stroke is second and canvas.floating_toolbar.pos() != bar_at_first
        # a move is undone and redone; Undo lets go of the selection
        before = QPointF(second.start_point)
        drag(at(460, 260), at(500, 280))
        assert second.start_point != before
        studio._on_undo()
        assert canvas.strokes[1].start_point == before and canvas.selected_stroke is None
        assert not canvas.floating_toolbar.isVisible()
        studio._on_redo()
        assert canvas.strokes[1].start_point != before
        # Delete and Clear are undone too, back to exactly what was there
        drawn = shapes()
        QTest.mouseClick(canvas, left, pos=at(150, 130))
        QTest.keyClick(canvas, Qt.Key.Key_Delete)
        assert len(canvas.strokes) == 1
        QTest.keyClick(canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert shapes() == drawn
        studio._on_clear()
        assert canvas.strokes == [] and canvas.selected_stroke is None
        studio._on_undo()
        assert shapes() == drawn
        # clicks without a drag add nothing: one that deselects, and one with a size tool
        QTest.mouseClick(canvas, left, pos=at(150, 130))
        tool(sed.Stroke.TOOL_LONG_POSITION)
        QTest.mouseClick(canvas, left, pos=at(600, 120))           # only deselects
        tool(sed.Stroke.TOOL_RECT)
        QTest.mouseClick(canvas, left, pos=at(600, 120))           # nothing to size
        assert len(canvas.strokes) == 2, [s.tool_type for s in canvas.strokes]
        # Ctrl is not Shift: a line drawn with Ctrl held keeps its angle
        tool(sed.Stroke.TOOL_TRENDLINE)
        QTest.keyPress(studio, Qt.Key.Key_Control)
        drag(at(100, 320), at(300, 350), Qt.KeyboardModifier.ControlModifier)
        QTest.keyRelease(studio, Qt.Key.Key_Control)
        line = canvas.strokes[-1]
        assert abs(line.end_point.y() - line.start_point.y()) > 15, "Ctrl snapped the line flat"
        # a placed text stays where it was placed
        monkeypatch.setattr(sed.TextEditorDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
        monkeypatch.setattr(sed.TextEditorDialog, "get_data", lambda self: {
            "text": "remember this", "font_size": 20, "font_family": "Sans", "font_bold": True,
            "font_italic": False, "bg_style": "transparent", "color": QColor("#FFFFFF")})
        tool(sed.Stroke.TOOL_TEXT)
        QTest.mousePress(canvas, left, Qt.KeyboardModifier.NoModifier, at(300, 60))
        placed = QPointF(canvas.strokes[-1].start_point)
        QTest.mouseMove(canvas, at(500, 300))                      # the mouse button is up
        process_events(qapp, 20)
        assert canvas.strokes[-1].text == "remember this" and canvas.strokes[-1].start_point == placed
        # Space after clicking a tool button pans; it does not press a button
        tool(sed.Stroke.TOOL_PEN)
        studio.activateWindow()
        QTest.keyPress(qapp.focusWidget() or studio, Qt.Key.Key_Space)
        assert canvas.is_space_pressed, f"Space went to {type(qapp.focusWidget()).__name__}"
        QTest.keyRelease(qapp.focusWidget() or studio, Qt.Key.Key_Space)
    finally:
        studio._saved = True                                       # no "discard?" question
        dispose(qapp, studio)


def test_exports_start_in_documents_and_the_quick_note_closes_with_the_player(qapp, window, monkeypatch, tmp_path):
    """Export save dialogs suggested a bare file name, so they opened in the current folder - the
    program folder, where an export was deleted with the old version when a new one replaced it.
    The quick-note bar is a window of its own on Windows / X11 and stayed over the grid / Hub."""
    from PyQt6.QtWidgets import QFileDialog
    from ui.custom_dialogs import export_start_path
    import ui.settings_dialog as settings_dialog
    start = export_start_path("study_player_backup.zip")
    assert os.path.isabs(start) and Path(start).parent != Path.cwd() and Path(start).parent.is_dir()
    asked = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: asked.append(a[2]) or ("", "")))
    dlg = settings_dialog.SettingsDialog()
    try:
        dlg._export_backup_zip()
        assert asked == [start]
    finally:
        dispose(qapp, dlg)

    w = window
    w._switch_to_player_view()
    w.video_widget.setFocus()
    process_events(qapp, 30)
    w.open_quick_note(1)
    process_events(qapp, 50)
    assert w.quick_note.isVisible()
    w.btn_grid_view.click()
    process_events(qapp, 50)
    assert w.quick_note.isHidden(), "the quick-note bar stayed open over the grid"


def test_several_opened_files_join_their_own_folders_courses(qapp, window, tmp_path, monkeypatch):
    """One opened file makes its folder a course (or opens that course) and plays. Several files
    (dragged in together, "Open with" on a selection) were added to whatever course the header
    showed, even one that had nothing to do with them; now each goes to its own folder's course,
    like one file. A file the player cannot open is not added to anything."""
    from ui.custom_dialogs import DarkMessageBox
    w = window
    a, b = tmp_path / "Course A", tmp_path / "Course B"
    for folder, names in ((a, ["01 intro.mp4", "02 next.mp4", "notes.txt"]), (b, ["01 other.mkv"])):
        folder.mkdir()
        for name in names:
            (folder / name).write_bytes(b"\x00")
    shown = w.course_combo.currentData()
    before = len(database.get_videos(shown))
    played, told = [], []
    monkeypatch.setattr(w, "_play_video", lambda v, resume=True: played.append(v["file_name"]))
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, p, t, text, *a: told.append(text) or 0))
    w.open_paths([str(a / "02 next.mp4"), str(b / "01 other.mkv"), str(a / "notes.txt")])
    process_events(qapp, 50)
    course_a, course_b = database.course_for_folder(str(a)), database.course_for_folder(str(b))
    assert course_a and course_b and shown not in (course_a, course_b)
    assert [v["file_name"] for v in database.get_videos(course_a)] == ["01 intro.mp4", "02 next.mp4"]
    assert [v["file_name"] for v in database.get_videos(course_b)] == ["01 other.mkv"]
    assert len(database.get_videos(shown)) == before, "the course in the header got the files"
    assert played == ["02 next.mp4"] and w.course_combo.currentData() == course_a
    courses = len(database.get_all_playlists())
    w.open_paths([str(a / "notes.txt")])
    assert told and len(database.get_all_playlists()) == courses
    assert "notes.txt" not in [v["file_name"] for v in database.get_videos(course_a)]
