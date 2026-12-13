"""Several notebooks per course, the quick-note bar (keys 1-9) and "continue where you left off",
on the Windows-era database copy and its lecture files where playback is involved (private copies
of a real library, or their generated stand-ins: tests/conftest.py).

Frame-mode main windows (the native Wayland path) run on the offscreen platform; the window-mode
quick-note bar is covered in test_playback_x11.py.
"""
import html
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
from conftest import FFMPEG, REAL_VIDEOS, dispose, main_lecture, process_events

PA = 70          # the big course of the Windows-era copy


def _shot(widget, name):
    folder = os.environ.get("VERIFY_SHOT_DIR")
    if folder:
        widget.grab().save(str(Path(folder) / name), "PNG")


def wait_until(qapp, predicate, timeout_s: float, step_ms: int = 50) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        process_events(qapp, step_ms)
    return predicate()


@pytest.fixture
def no_modal_dialogs(monkeypatch):
    from ui.custom_dialogs import DarkMessageBox
    shown = []
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(DarkMessageBox, name, classmethod(lambda cls, *a, **k: shown.append(a[1:]) or 0))
    return shown


def _window(qapp, resume=True, size=(1600, 900)):
    from ui.main_window import MainWindow
    w = MainWindow(resume_last_lesson=resume)
    w.resize(*size)
    w.show()
    process_events(qapp, 400)
    return w


def _watched(video_id, position_ms, when, duration_ms=None, completed=0):
    with database.get_connection() as conn:
        conn.execute("UPDATE videos SET last_position_ms = ?, last_watched = ?, is_completed = ?, "
                     "duration_ms = COALESCE(?, duration_ms) WHERE id = ?",
                     (position_ms, when, completed, duration_ms, video_id))


def _clear_watch_history():
    with database.get_connection() as conn:
        conn.execute("UPDATE videos SET last_watched = NULL")


def _real_lessons():
    """Links the big course to the lecture files; returns its lessons that now have a file."""
    res = database.relocate_playlist(PA, str(REAL_VIDEOS))
    assert res["relinked"] == sum(p.suffix.lower() in config.SUPPORTED_EXTENSIONS for p in REAL_VIDEOS.iterdir())
    return [v for v in database.get_videos(PA) if os.path.isfile(v["file_path"])]


def _resume_point(lesson, share: float) -> int:
    """A whole second at `share` of the lesson (the tests work on lectures of any length)."""
    return int(lesson["duration_ms"] * share) // 1000 * 1000


# --- notebooks: database ------------------------------------------------------------------------

def test_notebooks_order_create_rename_move_delete(real_db):
    books = database.get_notebooks(PA)
    assert [b["title"] for b in books] == ["Course Overview"] and books[0]["main"]
    ideas = database.create_notebook(PA, "  Ideas  ")
    qs = database.create_notebook(PA, "Questions")
    psy = database.create_notebook(PA, "Psychology")
    assert [b["title"] for b in database.get_notebooks(PA)] == ["Course Overview", "Ideas", "Questions", "Psychology"]
    assert database.move_notebook(psy, -1) and not database.move_notebook(ideas, -1)   # main stays first
    assert [b["id"] for b in database.get_notebooks(PA)][1:] == [ideas, psy, qs]
    database.rename_notebook(qs, "Open questions")
    with pytest.raises(ValueError):
        database.rename_notebook(database.MAIN_NOTEBOOK_ID, "x")
    with pytest.raises(ValueError):
        database.delete_notebook(database.MAIN_NOTEBOOK_ID)
    with pytest.raises(ValueError):
        database.create_notebook(PA, "   ")

    assert database.save_notebook_text(PA, ideas, "first")
    assert database.append_to_notebook(PA, ideas, "second") and database.append_to_notebook(PA, ideas, "third")
    assert database.get_notebook_text(PA, ideas) == "first\n\nsecond\n\nthird"
    main_before = database.get_course_notebook(PA)
    assert database.append_to_notebook(PA, database.MAIN_NOTEBOOK_ID, "into the overview")
    assert database.get_course_notebook(PA).endswith("into the overview")
    assert database.get_course_notebook(PA).startswith(main_before.rstrip()[:20])

    backups_before = set(database.BACKUP_DIR.glob("*.db"))
    assert database.delete_notebook(psy) == ""                       # empty: no backup needed
    backup = database.delete_notebook(ideas)                         # has text: safety backup
    new = set(database.BACKUP_DIR.glob("*.db")) - backups_before
    print("safety backup:", backup)
    assert backup and len(new) == 1 and "pre_delete_notebook" in backup
    with database._open(backup) as b:
        assert b.execute("SELECT note_text FROM extra_notebooks WHERE id = ?", (ideas,)).fetchone()[0].startswith("first")
    assert [b["title"] for b in database.get_notebooks(PA)] == ["Course Overview", "Open questions"]
    assert not database.save_notebook_text(PA, ideas, "lost?")       # a deleted notebook is not recreated


def test_deleting_a_course_takes_its_notebooks_and_old_backups_still_restore(real_db, tmp_path):
    old = tmp_path / "before_notebooks.db"
    with database._open() as conn:
        conn.execute("VACUUM INTO ?", (str(old),))
    with database._open(old) as conn:                                # a backup from an older version
        conn.execute("DROP TABLE extra_notebooks")
    database.create_notebook(PA, "Ideas")
    assert database.restore_from_backup_file(str(old))                # validated without the new table
    assert [b["title"] for b in database.get_notebooks(PA)] == ["Course Overview"]   # table recreated, empty
    nid = database.create_notebook(25, "Temp")
    database.delete_playlist(25)
    assert database.get_notebook_text(25, nid) == ""


def test_exports_include_every_notebook(real_db, tmp_path):
    ideas = database.create_notebook(PA, "Ideas <b>&</b>")
    database.save_notebook_text(PA, ideas, "Compare the two eyepieces on a clear night")
    database.create_notebook(PA, "Still empty")
    md = database.export_course_study_guide_markdown(PA)
    assert "## 📒 Ideas <b>&</b>" in md and "Compare the two eyepieces on a clear night" in md and "Still empty" not in md
    page = Path(database.export_course_study_guide_html(PA, str(tmp_path / "guide.html"))).read_text(encoding="utf-8")
    assert html.escape("Ideas <b>&</b>") in page and "Ideas <b>&</b>" not in page      # escaped
    assert "Compare the two eyepieces on a clear night" in page
    data = json.loads(Path(database.export_course_to_json(PA, str(tmp_path / "c.json"), include_base64=False))
                      .read_text(encoding="utf-8"))
    assert [b["title"] for b in data["course"]["notebooks"]] == ["Course Overview", "Ideas <b>&</b>"]
    assert "Compare the two eyepieces on a clear night" in database.get_course_clipboard_notes_text(PA)
    import course_document, zipfile
    res = course_document.export_course_document(PA, str(tmp_path / "course.odt"))
    content = zipfile.ZipFile(res["path"]).read("content.xml").decode("utf-8")
    assert res["extra_notebooks"] == 1 and "Compare the two eyepieces on a clear night" in content
    assert html.escape("Notebook: Ideas <b>&</b>", quote=False) in content


def test_json_export_names_no_folders_of_this_computer(real_db, tmp_path):
    """Audit (2026-12-07): the JSON export listed the course folder, every lesson's full path and
    the slides' full paths, all holding the account name, in a file meant to be taken to other
    apps. Now lessons and pictures appear by file name, and the pictures themselves are inside."""
    (config.SNAPSHOT_DIR / "notebook_pic.png").write_bytes(b"\x89PNG notebook picture")
    (config.SNAPSHOT_DIR / "note_pic.png").write_bytes(b"\x89PNG note picture")
    picture = (config.SNAPSHOT_DIR / "notebook_pic.png").resolve().as_posix()
    database.save_course_notebook(PA, f"Look at this\n\n![Screenshot|w=400]({picture})\n")
    vid = database.get_videos(PA)[0]["id"]
    database.add_note(vid, 0, "a note with a slide", snapshot_path=str(config.SNAPSHOT_DIR / "note_pic.png"))
    data = json.loads(Path(database.export_course_to_json(PA, str(tmp_path / "c.json"))).read_text(encoding="utf-8"))

    folders = {str(config.LIBRARY_ROOT), config.LIBRARY_ROOT.as_posix(), str(Path.home())}
    folders |= {v["file_path"] for v in database.get_videos(PA)} | {database.get_playlist(PA)["folder_path"]}
    folders = {f for f in folders if f}                       # a course may have no folder

    def strings(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield key
                yield from strings(value)
        elif isinstance(node, list):
            for value in node:
                yield from strings(value)
        elif isinstance(node, str):
            yield node

    leaks = [s[:80] for s in strings(data) if not s.startswith("data:") and any(f in s for f in folders)]
    print("format", data["export_format_version"], "leaks:", leaks)
    assert leaks == []
    assert {"file_path", "folder_path", "snapshot_paths"}.isdisjoint(set(strings(data)))
    assert "![Screenshot|w=400](notebook_pic.png)" in data["course"]["notebooks"][0]["text"]
    assert data["course"]["notebook_pictures_base64"]["notebook_pic.png"].startswith("data:image/png;base64,")
    note = next(n for n in data["lessons"][0]["notes"] if n["note_text"] == "a note with a slide")
    assert note["snapshot_files"] == ["note_pic.png"] and len(note["snapshots_base64"]) == 1


# --- continue where you left off: database --------------------------------------------------

def test_continue_lesson_is_the_last_one_or_the_next_after_a_finished_one(real_db):
    _clear_watch_history()
    assert database.get_continue_lesson() is None
    lessons = database.get_videos(PA)
    a, b, c = lessons[40], lessons[41], lessons[-1]
    _watched(a["id"], 600_000, "2026-11-20 10:00:00", 1_800_000)
    _watched(b["id"], 450_000, "2026-11-20 11:00:00", 900_000)           # stopped in the middle
    got = database.get_continue_lesson()
    assert (got["id"], got["continue_reason"]) == (b["id"], "last")
    _watched(b["id"], 899_000, "2026-11-20 11:00:00", 900_000, completed=1)   # watched to the end
    got = database.get_continue_lesson()
    assert (got["id"], got["continue_reason"]) == (lessons[42]["id"], "next")
    _watched(c["id"], 5_000_000, "2026-11-20 12:00:00", 5_000_000, completed=1)   # last lesson finished
    got = database.get_continue_lesson()
    assert (got["id"], got["continue_reason"]) == (c["id"], "last")
    _watched(database.get_videos(25)[3]["id"], 60_000, "2026-11-20 13:00:00", 900_000)   # other course later
    assert database.get_continue_lesson()["playlist_id"] == 25
    assert database.get_continue_lesson(PA)["id"] == c["id"]             # per course


# --- notebook tabs in the drawer / Notes Hub -------------------------------------------------

def test_drawer_tabs_switch_notebooks_and_save_typing_in_the_right_one(qapp, real_db):
    ideas = database.create_notebook(PA, "Ideas")
    w = _window(qapp, resume=False)
    try:
        drawer = w.notes_widget
        w._load_active_course(PA)
        w._toggle_notes()
        drawer._switch_notes_tab(2)
        panel = drawer.notebook_panel
        texts = [b.text() for b in panel.tabs.buttons()]
        print("tabs:", texts)
        assert texts == ["1  Course Overview", "2  Ideas"]
        main_before = database.get_course_notebook(PA)
        panel.tabs.buttons()[1].click()
        assert panel.notebook_id == ideas and panel.editor.toPlainText() == ""
        panel.editor.setPlainText("typed in Ideas")
        assert panel.has_pending_edit()
        panel.tabs.buttons()[0].click()                 # switch before the 400 ms save
        process_events(qapp, 500)
        assert database.get_notebook_text(PA, ideas).strip() == "typed in Ideas"   # editor Markdown ends in "\n\n"
        assert database.get_course_notebook(PA) == main_before
        assert panel.notebook_id == database.MAIN_NOTEBOOK_ID
        # the Notes Hub shows the same notebooks and the same text
        w._switch_to_notes_workspace()
        hub = w.smart_notes_workspace.notebook_panel
        hub.select_notebook(ideas)
        assert hub.editor.toPlainText() == "typed in Ideas"
        process_events(qapp, 100)
        _shot(w, "notes_hub_notebooks.png")
        hub.editor.setPlainText("typed in Ideas, then edited in the Notes Hub")
        hub.flush_pending_saves()
        panel.select_notebook(ideas)
        assert panel.editor.toPlainText() == "typed in Ideas, then edited in the Notes Hub"
    finally:
        dispose(qapp, w)


def test_clearing_a_notebook_asks_keeps_a_backup_and_can_be_undone(qapp, real_db, monkeypatch):
    """"🧹 Clear Notebook" (the editor's right-click menu) asked a plain Yes/No, then
    QTextEdit.clear() also wiped the undo history and the autosave stored the empty notebook:
    the text was gone for good. Now: a red confirmation, a safety backup that holds the latest
    typing, and Ctrl+Z (a real key press) brings the text back."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QMenu
    from conftest import open_read_only
    from ui import notebooks
    from ui.notebooks import NotebookPanel
    from ui.styles import DARK_THEME
    asked, answer, entry = [], [False], []
    monkeypatch.setattr(notebooks.DarkMessageBox, "confirm_danger", classmethod(
        lambda cls, parent, title, text, action, *a: asked.append((text, action)) or answer[0]))

    def pick_clear(menu, *a):
        act = next(a for a in menu.actions() if a.text().startswith("🧹 Clear Notebook"))
        entry.append(act.isEnabled())
        if act.isEnabled():
            act.trigger()
        return act
    monkeypatch.setattr(QMenu, "exec", pick_clear)
    backups = lambda: sorted(database.BACKUP_DIR.glob("study_player_backup_*_pre_clear_notebook.db"))
    text = "Formulas worth keeping\nSecond line of them"
    panel = NotebookPanel()
    panel.setStyleSheet(DARK_THEME)
    panel.resize(340, 500)
    panel.show()
    panel.set_course(PA)
    try:
        panel.editor.setPlainText("")
        panel.editor._show_text_context_menu(QPoint(5, 5), QPoint(5, 5))
        assert entry == [False] and asked == []                  # nothing to clear
        panel.editor.setPlainText(text)                          # typed, not saved yet
        panel.editor._show_text_context_menu(QPoint(5, 5), QPoint(5, 5))
        assert entry[-1] is True and len(asked) == 1 and asked[0][1] == "Clear Notebook"
        assert f"{len(text)} characters" in asked[0][0] and database.MAIN_NOTEBOOK_TITLE in asked[0][0]
        assert panel.editor.toPlainText() == text and not backups()       # Cancel
        answer[0] = True
        panel.editor._show_text_context_menu(QPoint(5, 5), QPoint(5, 5))
        assert panel.editor.toPlainText() == ""
        panel.flush_pending_saves()
        assert database.get_notebook_text(PA, database.MAIN_NOTEBOOK_ID).strip() == ""
        (backup,) = backups()
        with open_read_only(backup) as conn:                     # it holds the typing of a moment ago
            saved = conn.execute("SELECT note_text FROM course_notes WHERE playlist_id = ?", (PA,)).fetchone()[0]
        assert "Second line of them" in saved
        panel.editor.setFocus()
        QTest.keyClick(panel.editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert panel.editor.toPlainText() == text
        panel.flush_pending_saves()
        assert "Second line of them" in database.get_notebook_text(PA, database.MAIN_NOTEBOOK_ID)
    finally:
        dispose(qapp, panel)


def test_new_rename_move_and_delete_from_the_tab_bar(qapp, real_db, monkeypatch):
    from ui import notebooks
    answers = iter(["Ideas", "Questions", "Open questions"])
    monkeypatch.setattr(notebooks.DarkInputDialog, "getText",
                        classmethod(lambda cls, *a, **k: (next(answers), True)))
    asked = []
    monkeypatch.setattr(notebooks.DarkMessageBox, "confirm_danger",
                        classmethod(lambda cls, parent, title, text, action, *a: asked.append(text) or True))
    from ui.notebooks import NotebookPanel
    from ui.styles import DARK_THEME
    panel = NotebookPanel()
    panel.setStyleSheet(DARK_THEME)
    panel.resize(340, 500)
    panel.show()
    panel.set_course(PA)
    try:
        panel.tabs.add_btn.click()
        panel.tabs.add_btn.click()
        books = database.get_notebooks(PA)
        assert [b["title"] for b in books] == ["Course Overview", "Ideas", "Questions"]
        assert panel.notebook_id == books[2]["id"]                       # the new one opens
        panel.tabs.rename_requested.emit(books[2]["id"])
        panel.tabs.move_requested.emit(books[2]["id"], -1)
        assert [b.text() for b in panel.tabs.buttons()] == ["1  Course Overview", "2  Open questions", "3  Ideas"]
        panel.editor.setPlainText("something worth keeping")
        panel.tabs.delete_requested.emit(books[2]["id"])                # pending text is written first
        assert "23 characters" in asked[-1] and "safety backup" in asked[-1]
        assert [b["title"] for b in database.get_notebooks(PA)] == ["Course Overview", "Ideas"]
        assert panel.notebook_id == database.MAIN_NOTEBOOK_ID            # back to the main notebook
        pills = panel.tabs.buttons()
        assert [b.text() for b in pills] == ["1  Course Overview", "2  Ideas"]
        assert all(b.isVisible() for b in pills) and pills[0].isChecked()
        add = panel.tabs.add_btn.geometry()
        assert add.isValid() and not any(add.intersects(b.geometry()) for b in pills)   # "＋" after them
        _shot(panel, "notebook_tabs_drawer.png")
    finally:
        dispose(qapp, panel)


def test_note_card_copies_into_the_chosen_notebook(qapp, real_db, monkeypatch):
    from PyQt6.QtWidgets import QMenu
    from ui.smart_notes_workspace import NoteCardWidget
    ideas = database.create_notebook(PA, "Ideas")
    note = next(n for n in database.search_notes(playlist_id=PA) if n["note_text"].strip())
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: [x for x in self.actions() if "Ideas" in x.text()][0])
    card = NoteCardWidget(note, show_video_title=True)
    try:
        card._on_copy_to_notebook()
        text = database.get_notebook_text(PA, ideas)
        assert note["note_text"].strip().splitlines()[0] in text and text.startswith("### 📌 [")
    finally:
        dispose(qapp, card)


def _pictures(edit) -> list:
    """The local files of the pictures an editor shows (fragments that Qt read as images)."""
    import notebook_links
    found = []
    block = edit.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fmt = it.fragment().charFormat()
            if fmt.isImageFormat():
                found.append(os.path.normcase(os.path.realpath(notebook_links.local_path(fmt.toImageFormat().name()))))
            it += 1
        block = block.next()
    return found


def _magenta_pixels(widget) -> int:
    img = widget.grab().toImage()
    return sum(1 for x in range(0, img.width(), 3) for y in range(0, img.height(), 3)
               if (c := img.pixelColor(x, y)).red() > 200 and c.blue() > 200 and c.green() < 60)


def _course_with_a_slide_note(tmp_path):
    pid = database.create_playlist("Spaces course", str(tmp_path))
    database.add_videos_to_playlist(pid, [str(tmp_path / "lesson 1.mp4")])
    vid = database.get_videos(pid)[0]["id"]
    slide = config.SNAPSHOT_DIR / "snap_spaces_1.png"
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.magenta)
    assert img.save(str(slide))
    note_id = database.add_note(vid, 12_000, "a note with a slide", str(slide))
    return pid, database.get_note_by_id(note_id), slide


def _norm(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def test_notebook_pictures_work_in_a_library_folder_with_spaces(qapp, tmp_path, monkeypatch):
    """On a Mac the library is in ~/Library/Application Support/StudyMediaPlayer, on Windows a
    user name may have a space (C:/Users/student name). Markdown ends a picture link at the space:
    every slide copied into a notebook (📋 Notebook), inserted, pasted or dropped there was shown
    as the text "![Screenshot](/Users/me/...)", and saving split that text over two lines. (The
    tests' library folder has a space and brackets in its name; it had none before.)"""
    from PyQt6.QtWidgets import QFileDialog
    from ui.smart_notes_workspace import CourseNotebookEdit, NoteCardWidget
    assert " " in str(config.SNAPSHOT_DIR) and "(" in str(config.SNAPSHOT_DIR)
    pid, note, slide = _course_with_a_slide_note(tmp_path)
    outside = tmp_path / "my chart (final).png"
    img = QImage(200, 120, QImage.Format.Format_RGB32)
    img.fill(Qt.GlobalColor.magenta)
    assert img.save(str(outside))
    card = NoteCardWidget(note, show_video_title=True)
    edit = CourseNotebookEdit()
    edit.resize(700, 900)
    again = CourseNotebookEdit()
    again.resize(700, 900)
    try:
        card._on_copy_to_notebook()                                   # 📋 Notebook on the card
        edit.set_content_markdown(database.get_notebook_text(pid, database.MAIN_NOTEBOOK_ID))
        edit.moveCursor(edit.textCursor().MoveOperation.End)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(outside), ""))
        edit._insert_image_from_file_dialog()                         # Insert Image
        shown = _pictures(edit)
        print("pictures:", shown, "\ntext:", repr(edit.toPlainText()))
        assert len(shown) == 2 and shown[0] == _norm(slide)
        assert Path(shown[1]).parent == Path(_norm(config.SNAPSHOT_DIR)) and "![" not in edit.toPlainText()
        edit.show()
        process_events(qapp, 100)
        assert _magenta_pixels(edit.viewport()) > 100                 # really drawn, not a placeholder

        database.save_notebook_text(pid, database.MAIN_NOTEBOOK_ID, edit.toMarkdown())   # as autosave does
        stored = database.get_notebook_text(pid, database.MAIN_NOTEBOOK_ID)
        print("stored:", repr(stored))
        again.set_content_markdown(stored)                            # opened again
        assert _pictures(again) == shown and "![" not in again.toPlainText()
        # the exports find both pictures (HTML: embedded; JSON: by file name)
        assert database._notebook_markdown_to_html(stored).count("data:image/") == 2
        exported = json.loads(database.export_course_to_json(pid))
        assert sorted(exported["course"]["notebook_pictures_base64"]) == sorted(Path(p).name for p in shown)
    finally:
        for widget in (card, edit, again):
            dispose(qapp, widget)


def test_notebook_pictures_saved_as_text_by_1_0_0_are_pictures_again(qapp, tmp_path):
    """Notebooks written with 1.0.0 in such a folder hold the picture as escaped text, its path
    broken over lines; they show the picture again (and are saved fixed the next time)."""
    from PyQt6.QtWidgets import QTextEdit
    from ui.quick_note import QuickNoteBar
    from ui.smart_notes_workspace import CourseNotebookEdit
    pid, _note, slide = _course_with_a_slide_note(tmp_path)
    from PyQt6.QtWidgets import QWidget
    old = QTextEdit()
    edit = CourseNotebookEdit()
    edit.resize(700, 600)
    host = QWidget()
    host.resize(900, 700)
    bar = QuickNoteBar(host, floating=False)
    try:
        old.setMarkdown("Before\n\n![Screenshot](" + Path(slide).resolve().as_posix() + ")\n\nAfter\n")
        stored = old.toMarkdown()                                     # what 1.0.0 saved
        print("1.0.0 stored:", repr(stored))
        assert "\\![Screenshot]" in stored and not _pictures(old)
        database.save_notebook_text(pid, database.MAIN_NOTEBOOK_ID, stored)
        edit.set_content_markdown(database.get_notebook_text(pid, database.MAIN_NOTEBOOK_ID))
        assert _pictures(edit) == [_norm(slide)]
        assert edit.toPlainText().replace("\ufffc", "").split() == ["Before", "After"]
        bar.open_notebook(pid, database.get_notebooks(pid)[0], 1, "Spaces course")
        assert _pictures(bar.preview) == [_norm(slide)]               # the quick-note preview too
    finally:
        for widget in (old, edit, host):
            dispose(qapp, widget)


# --- quick notes (keys 1-9) --------------------------------------------------------------------

def test_quick_note_keys_open_the_bar_add_the_text_and_hand_back_the_keys(qapp, real_db):
    ideas = database.create_notebook(PA, "Ideas")
    database.save_notebook_text(PA, ideas, "\n\n".join(f"line {i}" for i in range(1, 31)))
    w = _window(qapp, resume=False)
    try:
        w._load_active_course(PA)
        w.video_widget.setFocus()
        process_events(qapp, 50)
        QTest.keyClick(w.video_widget, Qt.Key.Key_2)
        process_events(qapp, 100)
        bar, vw = w.quick_note, w.video_widget
        sb = bar.preview.verticalScrollBar()
        print(f"bar {bar.geometry()} in video {vw.size()}, preview scroll {sb.value()}/{sb.maximum()}")
        assert bar.isVisible() and not bar.isWindow() and bar.title.text() == "Ideas"
        assert bar.input.hasFocus() and sb.maximum() > 0 and sb.value() == sb.maximum()   # end of the notebook
        g = bar.geometry()
        assert vw.rect().contains(g) and g.bottom() <= vw.height() - 78       # above the controls bar
        QTest.keyClicks(bar.input, "1) Space and 3 stay in the text")     # digits and Space are typed
        assert bar.isVisible() and bar.input.toPlainText() == "1) Space and 3 stay in the text"
        _shot(w, "quick_note_bar.png")
        QTest.keyClick(bar.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        QTest.keyClicks(bar.input, "- second line")
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        process_events(qapp, 50)
        from PyQt6.QtGui import QTextDocument
        doc = QTextDocument()
        doc.setMarkdown(database.get_notebook_text(PA, ideas))
        print("notebook ends with:", repr(doc.toPlainText()[-60:]))
        assert doc.toPlainText().endswith("line 30\n1) Space and 3 stay in the text\n- second line")
        assert vw.hasFocus()
        process_events(qapp, 1300)
        assert not bar.isVisible()

        # Esc keeps the draft for the next time
        QTest.keyClick(vw, Qt.Key.Key_1)
        QTest.keyClicks(bar.input, "half a thought")
        QTest.keyClick(bar.input, Qt.Key.Key_Escape)
        assert not bar.isVisible()
        QTest.keyClick(vw, Qt.Key.Key_1)
        assert bar.title.text() == "Course Overview" and bar.input.toPlainText() == "half a thought"
        QTest.keyClick(bar.input, Qt.Key.Key_Escape)

        # a digit typed into a text field stays there
        w._toggle_notes()
        w.notes_widget.note_edit.setFocus()
        QTest.keyClicks(w.notes_widget.note_edit, "3 touches")
        assert w.notes_widget.note_edit.toPlainText() == "3 touches" and not bar.isVisible()
    finally:
        dispose(qapp, w)


def test_quick_note_creates_the_next_notebook_and_explains_missing_ones(qapp, real_db):
    w = _window(qapp, resume=False)
    try:
        w._load_active_course(PA)
        bar = w.quick_note
        w.open_quick_note(5)
        assert bar.isVisible() and "no notebook 5" in bar.hint.text() and not bar.input.isVisible()
        w.open_quick_note(2)
        assert bar._mode == "create" and bar.title.text() == "New notebook 2"
        QTest.keyClicks(bar.input, "Ideas")
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        assert [b["title"] for b in database.get_notebooks(PA)] == ["Course Overview", "Ideas"]
        assert bar._mode == "note" and bar.title.text() == "Ideas" and bar.input.hasFocus()
        QTest.keyClicks(bar.input, "first idea")
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        nid = database.get_notebooks(PA)[1]["id"]
        assert database.get_notebook_text(PA, nid) == "first idea"
    finally:
        dispose(qapp, w)


def test_quick_note_keeps_text_still_being_typed_in_the_drawer(qapp, real_db):
    """The drawer saves 400 ms after typing stops; a quick note in between must not be
    overwritten by that delayed save (nor the other way round)."""
    w = _window(qapp, resume=False)
    try:
        w._load_active_course(PA)
        w._toggle_notes()
        w.notes_widget._switch_notes_tab(2)
        editor = w.notes_widget.course_note_edit
        from PyQt6.QtGui import QTextCursor
        editor.moveCursor(QTextCursor.MoveOperation.End)
        editor.insertPlainText("\ntyped in the drawer")
        assert w.notes_widget.notebook_panel.has_pending_edit()
        w.open_quick_note(1)
        QTest.keyClicks(w.quick_note.input, "added from the quick note")
        QTest.keyClick(w.quick_note.input, Qt.Key.Key_Return)
        process_events(qapp, 600)
        text = database.get_course_notebook(PA)
        assert "typed in the drawer" in text and text.rstrip().endswith("added from the quick note")
        assert editor.toPlainText().rstrip().endswith("added from the quick note")   # the drawer shows it
    finally:
        dispose(qapp, w)


# --- continue where you left off: the window ---------------------------------------------------

def test_startup_shows_the_last_lesson_ready_and_space_continues(qapp, real_db, real_video_files, no_modal_dialogs):
    part3 = main_lecture(_real_lessons())
    start = _resume_point(part3, 0.33)
    _clear_watch_history()
    _watched(part3["id"], start, "2026-11-21 09:30:00")
    w = _window(qapp)
    try:
        lw = w.playlist_widget.list_widget
        row = next(i for i in range(lw.count()) if lw.item(i).data(Qt.ItemDataRole.UserRole)["id"] == part3["id"])
        rect = lw.visualItemRect(lw.item(row))
        print(f"course {w.course_combo.currentData()}, lesson row {row} of {lw.count()}, item y {rect.y()} "
              f"in viewport {lw.viewport().height()}, card {w.video_widget.hint_label.text()!r}")
        assert w.course_combo.currentData() == PA and w.playlist_widget.active_video_id == part3["id"]
        assert lw.viewport().rect().contains(rect.center())                    # scrolled into view
        assert w.video_widget.placeholder_widget.isVisible()
        assert w.video_widget.lesson_label.text() == part3["title"]
        assert w.video_widget.hint_label.text().startswith(f"at {start // 60_000:02d}:{start // 1000 % 60:02d}")
        assert wait_until(qapp, lambda: w.player.current_video is not None, 3)
        assert w.player.current_video["id"] == part3["id"] and not w.player.is_playing()
        _shot(w, "startup_continue_card.png")
        w.video_widget.setFocus()
        QTest.keyClick(w.video_widget, Qt.Key.Key_Space)
        assert wait_until(qapp, lambda: w.player.is_playing() and w.player.get_time() >= start, 8)
        print("continued at", w.player.get_time(), "ms")
        assert not w.video_widget.placeholder_widget.isVisible()
        assert no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def _ffmpeg_frame(path, seconds, folder):
    """The frame at `seconds`, decoded independently of LibVLC."""
    out = Path(folder) / f"ffmpeg_{seconds:.3f}.png"
    subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{seconds:.3f}", "-i", path,
                    "-frames:v", "1", str(out)], check=True)
    return QImage(str(out))


def _mean_abs_diff(a, b, step=5):
    a = a.convertToFormat(QImage.Format.Format_RGB32)
    b = b.convertToFormat(QImage.Format.Format_RGB32).scaled(a.size())
    total = n = 0
    for y in range(0, a.height(), step):
        for x in range(0, a.width(), step):
            pa, pb = a.pixel(x, y), b.pixel(x, y)
            for shift in (16, 8, 0):
                total += abs(((pa >> shift) & 255) - ((pb >> shift) & 255))
                n += 1
    return total / n


# Mean difference between LibVLC's capture and ffmpeg's own decoding of the same frame: at most
# 0.25 on Linux (both use the system's libavcodec), 1.5 on macOS, where VLC.app converts colours
# with its own libraries (GitHub, 2026-12-05). A frame of another slide differs by more than 4.
SAME_FRAME = 3.0


def _alt_s(qapp, w, picture_expected=True):
    """Alt+S as the keyboard sends it (through Qt's shortcut map, not a direct call). The capture
    usually arrives within 300 ms; a slow machine (GitHub's) gets up to 5 s."""
    w.notes_widget.staged_snapshot_path = None
    QTest.keyClick(w.video_widget, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier)
    process_events(qapp, 300)
    if picture_expected and not w.notes_widget.staged_snapshot_path:
        wait_until(qapp, lambda: w.notes_widget.staged_snapshot_path, 5)
    return w.notes_widget.staged_snapshot_path


def test_startup_lesson_is_paused_on_its_frame_so_alt_s_and_seeking_work(
        qapp, real_db, real_video_files, no_modal_dialogs, tmp_path):
    """Regression 2026-11-22: the startup lesson was attached to LibVLC but never started, so
    Alt+S captured nothing, and J/L/arrows counted from 0:00 and saved that over the real
    position. Now it is opened and paused on the frame where it continues."""
    if not FFMPEG:
        pytest.skip("ffmpeg not installed")
    part3 = main_lecture(_real_lessons())
    resume, other = _resume_point(part3, 0.49), _resume_point(part3, 0.37)   # on different slides
    _clear_watch_history()
    _watched(part3["id"], resume, "2026-11-21 09:30:00")
    w = _window(qapp)
    try:
        p = w.player
        assert wait_until(qapp, lambda: p.cued, 12), f"not paused on the frame (state {p.media_player.get_state()})"
        t = p.get_time()
        print(f"paused at {t} ms; composer timestamp {w.notes_widget.current_time_ms}; "
              f"card visible {w.video_widget.placeholder_widget.isVisible()}")
        assert not p.is_playing() and not w._is_video_playing                  # the user hears nothing
        assert resume <= t <= resume + 1500 and w.notes_widget.current_time_ms == t
        assert w.video_widget.placeholder_widget.isVisible()                   # the card stays
        assert database.get_video_by_id(part3["id"])["last_position_ms"] == resume

        # Alt+S captures the paused frame (compared with ffmpeg's frame at the same time)
        w.video_widget.setFocus()
        snap = _alt_s(qapp, w)
        assert snap, "Alt+S captured nothing"
        img = QImage(snap)
        here = _mean_abs_diff(img, _ffmpeg_frame(part3["file_path"], t / 1000, tmp_path))
        elsewhere = _mean_abs_diff(img, _ffmpeg_frame(part3["file_path"], other / 1000, tmp_path))
        print(f"Alt+S {img.width()}x{img.height()}: vs ffmpeg at {t / 1000:.2f}s {here:.2f}, "
              f"at {other / 1000:.0f}s {elsewhere:.2f}")
        assert (img.width(), img.height()) == (1920, 1080) and here < SAME_FRAME and elsewhere > max(4.0, 5 * here)
        assert not w.video_widget.placeholder_widget.isVisible() and w.video_widget.has_active_video
        assert w.notes_widget.isVisible() and w.notes_widget.snap_preview.isVisible()
        _shot(w, "startup_alt_s.png")

        # Seeking while paused (the slider) shows and captures the new picture
        p.seek_to_ms(other)
        assert wait_until(qapp, lambda: other <= p.get_time() < other + 1000, 5)
        process_events(qapp, 600)
        img2 = QImage(_alt_s(qapp, w))
        t2 = p.get_time()
        here2 = _mean_abs_diff(img2, _ffmpeg_frame(part3["file_path"], t2 / 1000, tmp_path))
        before2 = _mean_abs_diff(img2, img)
        print(f"after a paused seek to {t2} ms: vs ffmpeg {here2:.2f}, vs the first capture {before2:.2f}")
        assert here2 < SAME_FRAME and before2 > 4.0 and not p.is_playing()

        # J / L count from the position on screen (they used to start from 0:00)
        QTest.keyClick(w.video_widget, Qt.Key.Key_L)
        assert wait_until(qapp, lambda: abs(p.get_time() - (t2 + 10_000)) < 300, 5), p.get_time()
        assert abs(database.get_video_by_id(part3["id"])["last_position_ms"] - (t2 + 10_000)) < 300

        # Space continues there; Alt+S while playing still works
        QTest.keyClick(w.video_widget, Qt.Key.Key_Space)
        assert wait_until(qapp, lambda: p.is_playing() and p.get_time() > t2 + 10_500, 6)
        assert _alt_s(qapp, w) and no_modal_dialogs == []
    finally:
        dispose(qapp, w)


def _changed_share(a, b, step=4, limit=40):
    """Share of sampled pixels whose colour changed by more than `limit` in some channel."""
    a = a.convertToFormat(QImage.Format.Format_RGB32)
    b = b.convertToFormat(QImage.Format.Format_RGB32)
    changed = n = 0
    for y in range(0, min(a.height(), b.height()), step):
        for x in range(0, min(a.width(), b.width()), step):
            pa, pb = a.pixel(x, y), b.pixel(x, y)
            n += 1
            changed += any(abs(((pa >> s) & 255) - ((pb >> s) & 255)) > limit for s in (16, 8, 0))
    return changed / n


def test_capture_overlay_can_be_turned_off(qapp, real_db, real_video_files, no_modal_dialogs):
    """After Alt+S LibVLC draws the picture's file name and a small copy of the picture over the
    video. With the Settings switch off (2026-12-11) the picture on screen stays as it was; with
    it on (the default) the same check sees the overlay, so the check can tell the two apart.
    The lesson is decoded on the processor: on a Mac decoding on the graphics chip, LibVLC draws
    no overlay into the frames at all (GitHub's Apple-silicon Mac, 2026-12-12; the user accepted
    that, the player's own "Snap slide" message still shows - see vlc_player.SOFTWARE_DECODING_OPTIONS)."""
    part3 = main_lecture(_real_lessons())
    start = _resume_point(part3, 0.49)
    shares = {}
    for show in (True, False):
        database.set_setting(config.CAPTURE_OVERLAY_SETTING, "true" if show else "false")
        _watched(part3["id"], start, "2026-11-21 09:30:00")
        w = _window(qapp, resume=False)
        try:
            p = w.player
            p.software_decoding_wanted = lambda video: True
            if not w.notes_widget.isVisible():
                w._toggle_notes()              # Alt+S would open it and move the video
            w._play_video(part3, resume=True)
            assert wait_until(qapp, lambda: p.is_playing() and p.get_time() > start, 12)
            p.pause()
            assert wait_until(qapp, lambda: not p.is_playing(), 5)
            process_events(qapp, 800)
            before = w.video_widget.grab().toImage()
            w.video_widget.setFocus()
            assert _alt_s(qapp, w), "Alt+S captured nothing"
            share, deadline = 0.0, time.monotonic() + 2.5
            while time.monotonic() < deadline:
                process_events(qapp, 150)
                share = max(share, _changed_share(before, w.video_widget.grab().toImage()))
            shares[show] = share
            _shot(w, f"capture_overlay_{'on' if show else 'off'}.png")
        finally:
            dispose(qapp, w)
    print(f"share of the video area changed after Alt+S: overlay on {shares[True]:.4f}, "
          f"off {shares[False]:.4f}")
    assert shares[True] > 0.005 and shares[False] < 0.0005


def test_restarting_without_watching_keeps_the_position_and_early_alt_s_waits(qapp, real_db, real_video_files):
    """The paused frame lies ~0.2 s past the saved point: opening and closing the player must not
    move the position. Alt+S pressed while the lesson is still opening captures once it is ready."""
    part3 = main_lecture(_real_lessons())
    resume = _resume_point(part3, 0.49)
    _clear_watch_history()
    _watched(part3["id"], resume, "2026-11-21 09:30:00")
    for launch in range(3):
        w = _window(qapp)
        try:
            if launch == 2:
                assert wait_until(qapp, lambda: w.player.cueing, 3)
                w.video_widget.setFocus()
                QTest.keyClick(w.video_widget, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier)
                assert wait_until(qapp, lambda: bool(w.notes_widget.staged_snapshot_path), 12)
                print("Alt+S during opening captured", Path(w.notes_widget.staged_snapshot_path).name)
            assert wait_until(qapp, lambda: w.player.cued, 12)
        finally:
            dispose(qapp, w)
        pos = database.get_video_by_id(part3["id"])["last_position_ms"]
        print(f"launch {launch + 1}: saved position {pos}")
        assert pos == resume


def test_alt_s_without_a_picture_says_why(qapp, real_db):
    w = _window(qapp, resume=False)
    try:
        w.video_widget.setFocus()
        assert _alt_s(qapp, w, picture_expected=False) is None
        bar = w.quick_note
        print("message:", bar.hint.text())
        assert bar.isVisible() and "Open a lesson first" in bar.hint.text()
    finally:
        dispose(qapp, w)


def test_startup_offers_the_next_lesson_after_a_finished_one(qapp, real_db, real_video_files, no_modal_dialogs):
    _real_lessons()
    order = database.get_videos(PA)
    real = [os.path.isfile(v["file_path"]) for v in order]
    i = next(i for i in range(len(order) - 1) if real[i] and real[i + 1])   # two lectures in a row
    first, nxt = order[i], order[i + 1]
    _clear_watch_history()
    _watched(first["id"], 1_000_000, "2026-11-21 09:30:00", 1_000_000, completed=1)
    w = _window(qapp)
    try:
        assert w.playlist_widget.active_video_id == nxt["id"]
        assert w.video_widget.hint_label.text().startswith("Next lesson")
    finally:
        dispose(qapp, w)


def test_open_with_and_the_off_setting_start_without_a_lesson(qapp, real_db):
    w = _window(qapp, resume=False)
    try:
        assert w.playlist_widget.active_video_id is None and not w.video_widget.lesson_label.isVisible()
    finally:
        dispose(qapp, w)
    database.set_setting("startup_lesson", "off")
    w = _window(qapp)
    try:
        assert w.playlist_widget.active_video_id is None
    finally:
        dispose(qapp, w)


def test_lesson_list_keeps_its_place_and_shows_the_course_position(qapp, real_db):
    _clear_watch_history()
    target = database.get_videos(PA)[120]
    _watched(target["id"], 300_000, "2026-11-21 08:00:00", 1_200_000)
    w = _window(qapp, resume=False)
    try:
        w._load_active_course(25)
        w._load_active_course(PA)                         # switching courses: list at lesson 121
        lw = w.playlist_widget.list_widget
        row = next(i for i in range(lw.count()) if lw.item(i).data(Qt.ItemDataRole.UserRole)["id"] == target["id"])
        assert lw.viewport().rect().contains(lw.visualItemRect(lw.item(row)).center())
        value = lw.verticalScrollBar().value()
        print("scroll position at lesson 121:", value)
        assert value > 0
        w.playlist_widget.refresh_list()                  # e.g. a video ended
        assert lw.verticalScrollBar().value() == value
        w._switch_to_grid_view()
        w._switch_to_player_view()
        assert lw.verticalScrollBar().value() == value
        w.playlist_widget._set_filter("unwatched")        # a new filter starts at the top
        assert lw.verticalScrollBar().value() == 0
    finally:
        dispose(qapp, w)
