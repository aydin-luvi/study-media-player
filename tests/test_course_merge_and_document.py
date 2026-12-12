"""Merging a course into another, and the course document (.odt) - on the Windows-era database
copy (the private copy of a real library, or its generated stand-in: tests/conftest.py).

The copy has exactly the case the merge exists for: a small course holds lessons of the big
course (the same video files) and was studied on its own (progress, notes).
"""
import hashlib
import os
import sqlite3
import xml.dom.minidom
import zipfile
from pathlib import Path

import pytest
from PyQt6.QtCore import Qt

import database
from conftest import PROJECT_DIR, dispose, open_read_only, process_events, real_course_titles

SMALL, BIG = real_course_titles()


def _course(title: str) -> int:
    return next(p["id"] for p in database.get_all_playlists() if p["title"] == title)


def _rows(sql: str, *args) -> list[dict]:
    with database.get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def _lessons(pid: int) -> dict:
    return {v["id"]: v for v in _rows("SELECT * FROM videos WHERE playlist_id = ?", pid)}


def _notes_of(pid: int) -> list[dict]:
    return _rows("SELECT n.*, v.file_path FROM notes n JOIN videos v ON v.id = n.video_id "
                 "WHERE v.playlist_id = ? ORDER BY n.id", pid)


def _dump() -> list[str]:
    with database.get_connection() as conn:
        return list(conn.iterdump())


# --- merge: database -------------------------------------------------------------------------

def test_merge_moves_notes_and_progress_into_the_big_course(real_db):
    small, big = _course(SMALL), _course(BIG)
    database.save_course_notebook(small, "Notes from the short course:\n- dark sky first")
    small_lessons, big_before = _lessons(small), _lessons(big)
    small_notes = _notes_of(small)
    total_notes = len(_rows("SELECT id FROM notes"))
    assert small_notes, "the small course has notes"

    plan = database.plan_course_merge(small, big)
    print("plan:", plan)
    assert plan["lessons"] == len(small_lessons) == plan["matched"] + plan["added"]
    assert plan["notes"] == len(small_notes)
    assert database.get_playlist(small) is not None and _lessons(big) == big_before   # planning writes nothing

    res = database.merge_courses(small, big, remove_source=True)
    print("result:", {k: v for k, v in res.items() if k != "video_map"})
    assert database.get_playlist(small) is None and res["removed_source"]
    assert Path(res["backup"]).is_file() and res["backup"].endswith("_pre_merge.db")
    after = _lessons(big)
    assert len(after) == len(big_before) + res["added"]

    # Every note survives; only notes the big course already held identically may go
    assert len(_rows("SELECT id FROM notes")) == total_notes - res["notes_duplicate"]
    moved = 0
    for n in small_notes:
        row = _rows("SELECT n.*, v.playlist_id, v.file_path AS lesson_path FROM notes n "
                    "JOIN videos v ON v.id = n.video_id WHERE n.id = ?", n["id"])
        if row:
            moved += 1
            r = row[0]
            assert r["playlist_id"] == big
            assert database._lesson_name_key(r["lesson_path"]) == database._lesson_name_key(n["file_path"])
            for key in ("timestamp_ms", "note_text", "snapshot_path", "tags", "created_at", "updated_at"):
                assert r[key] == n[key]
    assert moved == len(small_notes) - res["notes_duplicate"]

    # Progress is never lowered; the resume point is the most recently watched one
    contributions = {}
    for s in small_lessons.values():
        t_id = res["video_map"][s["id"]]
        assert t_id in after
        contributions.setdefault(t_id, []).append(s)
    forward = 0
    for t_id, sources in contributions.items():
        old = big_before.get(t_id)
        everyone = sources + ([old] if old else [])
        t = after[t_id]
        assert t["progress_pct"] == max(x["progress_pct"] for x in everyone)
        assert t["is_completed"] == max(x["is_completed"] for x in everyone)
        latest = max(everyone, key=lambda x: x["last_watched"] or "")
        assert t["last_watched"] == latest["last_watched"]
        assert t["last_position_ms"] == latest["last_position_ms"]
        if old and (t["progress_pct"] > old["progress_pct"] or t["is_completed"] > old["is_completed"]):
            forward += 1
    assert forward == res["progress_forward"]
    print(f"lessons whose progress moved forward: {forward}; notes moved: {moved}")

    notebook = database.get_course_notebook(big)
    assert notebook.rstrip().endswith("- dark sky first") and f'## From the course "{SMALL}"' in notebook

    # The safety backup still holds the small course as it was
    with open_read_only(res["backup"]) as b:
        assert b.execute("SELECT COUNT(*) FROM videos v JOIN playlists p ON p.id = v.playlist_id "
                         "WHERE p.title = ?", (SMALL,)).fetchone()[0] == len(small_lessons)


def test_merging_twice_while_keeping_both_courses_duplicates_nothing(real_db):
    small, big = _course(SMALL), _course(BIG)
    database.save_course_notebook(small, "Short course summary")
    small_before, small_notes_before = _lessons(small), _notes_of(small)

    first = database.merge_courses(small, big, remove_source=False)
    big_after_first = _lessons(big)
    big_notes_after_first = _notes_of(big)
    nb_after_first = database.get_course_notebook(big)
    assert first["notes_moved"] > 0 and not first["removed_source"]

    second = database.merge_courses(small, big, remove_source=False)
    print("second merge:", {k: second[k] for k in ("matched", "added", "notes_moved", "notes_duplicate",
                                                     "progress_forward", "notebook")})
    assert (second["notes_moved"], second["added"], second["progress_forward"], second["notebook"]) == (0, 0, 0, False)
    assert second["notes_duplicate"] == len(small_notes_before)
    assert _lessons(big) == big_after_first and _notes_of(big) == big_notes_after_first
    assert database.get_course_notebook(big) == nb_after_first
    # The kept course is exactly as it was
    assert _lessons(small) == small_before and _notes_of(small) == small_notes_before


def test_merge_adds_lessons_the_big_course_lacks_and_matches_moved_files(real_db):
    big = _course(BIG)
    first = min(_lessons(big).values(), key=lambda v: v["sort_order"])
    selection = database.create_playlist("Weekend selection")
    with database.get_connection() as conn:
        def lesson(path, **kw):
            name = database._basename(path)
            cur = conn.execute(
                "INSERT INTO videos (playlist_id, file_path, title, file_name, duration_ms, progress_pct, "
                "is_completed, last_position_ms, last_watched, sort_order) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (selection, path, Path(name).stem, name, kw.get("dur", 0), kw.get("pct", 0.0), 0,
                 kw.get("pos", 0), kw.get("watched"), kw.get("order", 1)))
            return cur.lastrowid
        # The same video as the big course's first lesson, but on another drive
        same = lesson("/media/usb/Course/" + first["file_name"], pct=30.0, pos=60000,
                      watched="2030-01-01 10:00:00", order=1)
        bonus = lesson("/media/usb/Extra/Bonus Q&A.mkv", dur=600000, pct=40.0, pos=240000,
                       watched="2030-01-02 10:00:00", order=2)
    database.add_note(same, 5000, "Moved to the big course", tags="#merge")
    database.add_note(bonus, 7000, "Bonus lesson note")
    last_order = max(v["sort_order"] for v in _lessons(big).values())

    res = database.merge_courses(selection, big, remove_source=True)
    assert (res["matched"], res["added"], res["notes_moved"], res["notes_with_added_lessons"]) == (1, 1, 1, 1)
    assert res["video_map"] == {same: first["id"], bonus: bonus}
    after = _lessons(big)
    assert after[bonus]["sort_order"] == last_order + 1 and after[bonus]["progress_pct"] == 40.0
    assert [n["note_text"] for n in database.get_notes(bonus)] == ["Bonus lesson note"]
    assert "Moved to the big course" in [n["note_text"] for n in database.get_notes(first["id"])]
    assert after[first["id"]]["last_position_ms"] == 60000            # watched later in the selection
    assert after[first["id"]]["progress_pct"] == max(first["progress_pct"], 30.0)


def test_same_file_name_in_two_folders_matches_only_by_duration():
    def row(i, path, dur):
        return {"id": i, "file_path": path, "duration_ms": dur}
    target = [row(1, "/a/Twin.mkv", 1_000_000), row(2, "/b/Twin.mkv", 2_000_000), row(3, "/c/Solo.mkv", 5)]
    source = [row(10, "/usb/Twin.mkv", 2_000_400),    # within 1 s of the copy in /b
              row(11, "/usb/x/Twin.mkv", 0),          # unknown duration: cannot choose
              row(12, "/c/Solo.mkv", 0),              # same path
              row(13, "/usb/SOLO.MKV", 0)]            # same name, other case and folder
    pairs, unmatched, ambiguous = database._match_lessons(source, target)
    assert pairs == {10: 2, 12: 3, 13: 3}
    assert [r["id"] for r in unmatched] == [11] and ambiguous == 1


def test_failed_merge_changes_nothing(real_db):
    small, big = _course(SMALL), _course(BIG)
    with database.get_connection() as conn:   # the very last step (removing the course) fails
        conn.execute("CREATE TRIGGER simulated_failure BEFORE DELETE ON playlists "
                     "BEGIN SELECT RAISE(ABORT, 'simulated disk failure'); END")
    before = _dump()
    with pytest.raises(sqlite3.DatabaseError, match="simulated disk failure"):
        database.merge_courses(small, big, remove_source=True)
    assert _dump() == before


def test_merge_into_itself_is_refused_before_any_backup(real_db):
    small = _course(SMALL)
    backups = set(database.BACKUP_DIR.glob("*.db"))
    with pytest.raises(ValueError):
        database.merge_courses(small, small)
    with pytest.raises(ValueError):
        database.merge_courses(small, 999_999)
    assert set(database.BACKUP_DIR.glob("*.db")) == backups


def test_merge_candidates_put_the_course_sharing_most_lessons_first(real_db):
    small, big = _course(SMALL), _course(BIG)
    database.create_playlist("Unrelated course")
    cands = database.merge_candidates(small)
    print(cands)
    assert cands[0]["id"] == big and 0 < cands[0]["shared"] <= cands[0]["lessons"]
    assert [c["title"] for c in cands][-1] == "Unrelated course" and cands[-1]["shared"] == 0


# --- merge: dialog and main window ----------------------------------------------------------------

def test_merge_dialog_previews_then_the_playing_lesson_follows_the_merge(qapp, real_db, monkeypatch):
    from ui.course_manager_dialog import CourseManagerDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.main_window import MainWindow
    from ui.merge_courses_dialog import MergeCoursesDialog, merge_summary

    small, big = _course(SMALL), _course(BIG)
    plan = database.plan_course_merge(small, big)
    candidates = database.merge_candidates(small)
    playing = _rows("SELECT * FROM videos WHERE playlist_id = ? AND id IN (SELECT video_id FROM notes)", small)[0]
    shots = Path(os.environ["VERIFY_SHOT_DIR"]) if os.environ.get("VERIFY_SHOT_DIR") else None

    w = MainWindow()
    w.resize(1320, 820)
    w.show()
    process_events(qapp, 50)
    w.player.current_video = database.get_video_by_id(playing["id"])   # a lesson of the small course plays

    seen = {}

    def run_dialog(dlg):
        dlg.show()
        process_events(qapp, 50)
        seen["target"] = dlg.target_combo.currentData()
        seen["combo"] = dlg.target_combo.currentText()
        seen["preview"] = dlg.preview_label.text()
        dlg.remove_cb.setChecked(False)
        process_events(qapp, 20)
        seen["keep_preview"] = dlg.preview_label.text()
        dlg.remove_cb.setChecked(True)
        process_events(qapp, 20)
        if shots:
            dlg.grab().save(str(shots / "merge_dialog.png"), "PNG")
        from PyQt6.QtWidgets import QLabel
        seen["clipped"] = [lbl.text()[:40] for lbl in dlg.findChildren(QLabel) if lbl.wordWrap()
                           and lbl.isVisible() and lbl.heightForWidth(lbl.width()) > lbl.height()]
        dlg._merge()
        return dlg.result()

    infos = []
    monkeypatch.setattr(MergeCoursesDialog, "exec", run_dialog)
    monkeypatch.setattr(DarkMessageBox, "information",
                        classmethod(lambda cls, parent, title, text: infos.append((title, text))))
    mgr = CourseManagerDialog(w, active_playlist_id=small, before_change=w._persist_study_state)
    mgr.courses_merged.connect(w._on_courses_merged)
    mgr.show()
    try:
        row = next(r for r in range(mgr.table.rowCount())
                   if mgr.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == small)
        mgr.table.selectRow(row)
        process_events(qapp, 20)
        if shots:
            mgr.grab().save(str(shots / "course_manager_merge_button.png"), "PNG")
        assert mgr.merge_btn.isEnabled()
        mgr.merge_btn.click()
        process_events(qapp, 50)

        print("preview:\n" + seen["preview"])
        assert seen["target"] == big and not seen["clipped"]
        assert seen["combo"] == f"{BIG}   ({candidates[0]['shared']} lessons in common)"
        assert candidates[0]["shared"] <= candidates[0]["lessons"]
        first_line = (f"All {plan['lessons']} lessons of “{SMALL}” are in “{BIG}”."
                      if plan["matched"] == plan["lessons"] else
                      f"{plan['matched']} of the {plan['lessons']} lessons of “{SMALL}” are in “{BIG}”.")
        assert seen["preview"].startswith("• " + first_line)
        assert f"Notes: {plan['notes_moved']} " in seen["preview"]
        if plan["listed_twice"]:
            assert f"lists {plan['listed_twice']} video" in seen["preview"]
        assert f"Progress: {plan['progress_forward']} lessons move forward" in seen["preview"]
        assert f"“{SMALL}” is then removed." in seen["preview"]
        assert f"“{SMALL}” stays as it is." in seen["keep_preview"] and "are copied" in seen["keep_preview"]

        assert database.get_playlist(small) is None and mgr.table.rowCount() == 1
        assert infos and infos[0][0] == "Courses Merged"
        print("summary:\n" + infos[0][1])
        assert w.course_combo.currentData() == big
        now = w.player.current_video
        assert now["playlist_id"] == big and database._lesson_name_key(now["file_path"]) == \
            database._lesson_name_key(playing["file_path"])
        # Progress saved from now on lands on the big course's lesson
        w.player.save_current_progress(force_pos_ms=123_456)
        assert database.get_video_by_id(now["id"])["last_position_ms"] == 123_456
        if shots:
            res = dict(plan, removed_source=True, backup="x", video_map={})
            box = DarkMessageBox(None, "Courses Merged", merge_summary(res))
            box.show()
            process_events(qapp, 50)
            box.grab().save(str(shots / "merge_summary.png"), "PNG")
            dispose(qapp, box)
    finally:
        dispose(qapp, mgr)
        dispose(qapp, w)


# --- course document (.odt) -----------------------------------------------------------------

def _odt(path: str):
    z = zipfile.ZipFile(path)
    assert z.testzip() is None
    first = z.infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype") == b"application/vnd.oasis.opendocument.text"
    for part in ("styles.xml", "meta.xml", "META-INF/manifest.xml"):
        xml.dom.minidom.parseString(z.read(part))
    return z, xml.dom.minidom.parseString(z.read("content.xml"))


def _style(dom, tag: str, style: str) -> list:
    return [e for e in dom.getElementsByTagName(tag) if e.getAttribute("text:style-name") == style]


def _text(node) -> str:
    if node.nodeType == node.TEXT_NODE:
        return node.data
    return "".join(_text(c) for c in node.childNodes)


def test_course_document_has_every_note_and_the_original_slides(qapp, real_db, real_snapshots, tmp_path):
    import course_document
    big = _course(BIG)
    notes = database.get_course_notes(big)
    notebook = database.get_course_notebook(big)
    res = course_document.export_course_document(big, str(tmp_path / f"{BIG} notes"))
    print(res)
    assert res["path"].endswith(f"{BIG} notes.odt") and not list(tmp_path.glob("*.partial"))
    z, dom = _odt(res["path"])

    headings = dom.getElementsByTagName("text:h")
    assert _text(headings[0]) == BIG and headings[0].getAttribute("text:outline-level") == "1"
    lessons = {n["video_id"] for n in notes}
    level2 = [h for h in headings if h.getAttribute("text:outline-level") == "2"]
    assert len(level2) == len(lessons) + (1 if notebook.strip() else 0) == res["lessons"] + (1 if notebook.strip() else 0)
    assert len(_style(dom, "text:p", "Note_20_Time")) == len(notes) == res["notes"]
    body = _text(dom)
    for n in notes:
        first_line = next(l.strip() for l in n["note_text"].splitlines() if l.strip()).lstrip("-*• ").strip()
        assert first_line in body

    # Slides: the original files, byte for byte, each listed in the manifest
    wanted = {}
    for n in notes:
        for p in database.resolve_all_snapshot_paths(n["snapshot_path"]):
            wanted[hashlib.sha256(Path(p).read_bytes()).hexdigest()] = p
    pictures = [name for name in z.namelist() if name.startswith("Pictures/")]
    got = {hashlib.sha256(z.read(name)).hexdigest() for name in pictures}
    assert got == set(wanted) and len(pictures) == res["slides"]
    manifest = z.read("META-INF/manifest.xml").decode()
    assert all(f'"{name}"' in manifest for name in pictures)
    frames = dom.getElementsByTagName("draw:frame")
    assert frames and all(float(f.getAttribute("svg:width")[:-2]) <= course_document.SLIDE_MAX_WIDTH_CM for f in frames)
    print(f"{len(level2)} level-2 headings, {len(notes)} notes, {len(pictures)} slides, "
          f"{res['slides_missing']} missing")


def test_course_document_keeps_markup_as_text_and_embeds_only_slides(qapp, real_db, tmp_path):
    import course_document
    pid = database.create_playlist("<b>Course</b> & co")
    with database.get_connection() as conn:
        vid = conn.execute("INSERT INTO videos (playlist_id, file_path, title, file_name, sort_order) "
                           "VALUES (?, ?, ?, ?, 1)", (pid, "/x/7-<script>.mkv", "7-<script>alert(1)</script>",
                                                       "7-<script>.mkv")).lastrowid
    secret = tmp_path / "private.txt"
    secret.write_text("not an image")
    database.add_note(vid, 61_000, "Line <i>one</i> & \x01bell\n- first point\n\n  indented   spaces",
                      snapshot_path=f"{secret}||/nonexistent/slide.png", tags="#a, b")
    database.save_course_notebook(pid, "# Plan\n**bold** and *italic* \\- dash\n![x](/etc/passwd)")
    res = course_document.export_course_document(pid, str(tmp_path / "doc.odt"))
    z, dom = _odt(res["path"])
    body = _text(dom)
    assert not dom.getElementsByTagName("script") and not dom.getElementsByTagName("b")
    assert "<b>Course</b> & co" in body and "Lesson 1: 7-<script>alert(1)</script>" in body
    assert "Line <i>one</i> & bell" in body and "\x01" not in body
    assert [_text(p) for p in _style(dom, "text:p", "Note_20_Bullet")] == ["•first point"]
    assert [_text(s) for s in _style(dom, "text:span", "Strong_20_Emphasis")] == ["bold"]
    assert [_text(s) for s in _style(dom, "text:span", "Emphasis")] == ["italic"]
    assert "- dash" in body and "#a" in body and "#b" in body
    assert not [n for n in z.namelist() if n.startswith("Pictures/")]
    assert res["slides"] == 0 and res["slides_missing"] == 3


def test_export_menu_saves_the_document_outside_the_project(qapp, real_db, tmp_path, monkeypatch):
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import QFileDialog
    from ui.custom_dialogs import DarkMessageBox
    from ui.main_window import MainWindow
    asked, questions, opened = [], [], []
    target = tmp_path / f"{BIG}.odt"

    def save_dialog(parent, caption, suggested, filters):
        asked.append(suggested)
        return str(target), filters
    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_dialog)
    monkeypatch.setattr(DarkMessageBox, "question", classmethod(
        lambda cls, parent, title, text, *a: questions.append(text) or DarkMessageBox.StandardButton.No))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url))
    w = MainWindow()
    try:
        big = _course(BIG)
        w._on_course_manager_selected(big)
        for menu in (w.smart_notes_workspace.export_menu, w.notes_widget.export_btn.menu()):
            action = next(a for a in menu.actions() if ".odt" in a.text())
            target.unlink(missing_ok=True)
            action.trigger()
            assert target.is_file()
        assert len(asked) == 2 and all(not s.startswith(str(PROJECT_DIR)) for s in asked)
        assert asked[0].endswith(f"{database.safe_filename(BIG)} - study notes.odt")
        assert "notes from" in questions[0] and not opened
    finally:
        dispose(qapp, w)


def test_merge_moves_extra_notebooks_before_the_source_is_deleted(real_db):
    """Extra notebooks belong to their course (ON DELETE CASCADE): a merge that removes the
    small course must move them to the big course first, renaming one that clashes."""
    small, big = _course(SMALL), _course(BIG)
    ideas = database.create_notebook(small, "Ideas")
    database.save_notebook_text(small, ideas, "Compare the two eyepieces on a clear night")
    database.create_notebook(small, "Empty one")
    database.save_notebook_text(big, database.create_notebook(big, "Ideas"), "Big course ideas")
    plan = database.plan_course_merge(small, big)
    assert plan["extra_notebooks"] == 2
    res = database.merge_courses(small, big, remove_source=True)
    assert res["removed_source"] and res["extra_notebooks"] == 2
    books = database.get_notebooks(big)
    print("notebooks of the big course:", [(b["title"], b["chars"]) for b in books])
    titles = [b["title"] for b in books]
    assert titles == ["Course Overview", "Ideas", f"Ideas (from {SMALL})", "Empty one"]
    moved = next(b for b in books if b["title"] == f"Ideas (from {SMALL})")
    assert database.get_notebook_text(big, moved["id"]) == "Compare the two eyepieces on a clear night"
    assert _rows("SELECT * FROM extra_notebooks WHERE playlist_id = ?", small) == []


def test_merging_twice_while_keeping_both_courses_copies_notebooks_once(real_db):
    small, big = _course(SMALL), _course(BIG)
    database.save_notebook_text(small, database.create_notebook(small, "Questions"), "Why do stars twinkle and planets not?")
    first = database.merge_courses(small, big, remove_source=False)
    second = database.merge_courses(small, big, remove_source=False)
    assert (first["extra_notebooks"], second["extra_notebooks"]) == (1, 0)
    assert [b["title"] for b in database.get_notebooks(big)] == ["Course Overview", "Questions"]
    assert [b["title"] for b in database.get_notebooks(small)] == ["Course Overview", "Questions"]
