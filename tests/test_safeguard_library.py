"""tools/safeguard_library.py on a copy of a library folder of the Windows build (StudyMediaPlayer/:
the private copy of a real library, or its generated stand-in - two courses, notes with slides,
slide images, automatic backups, and rows a deleted course left behind).

The tool must copy everything, verify it, leave the library unchanged, make the copies
read-only, never overwrite an earlier copy, and refuse places that are not safe.
"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest

from conftest import PROJECT_DIR, REAL_BACKUPS, WINDOWS_LIBRARY, open_read_only, real_course_titles, source_rows

sys.path.insert(0, str(PROJECT_DIR / "tools"))
import safeguard_library as sg  # noqa: E402

SOURCE = WINDOWS_LIBRARY


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def library(tmp_path):
    """A private copy of the Windows library folder (data/ and backups/), so the project's own
    copy never gets SQLite's helper files."""
    if not (SOURCE / "data" / "study_player.db").is_file():
        pytest.skip("private StudyMediaPlayer/ (Windows library copy) not present")
    lib = tmp_path / "library"
    (lib / "data").mkdir(parents=True)
    shutil.copy2(SOURCE / "data" / "study_player.db", lib / "data" / "study_player.db")
    shutil.copytree(SOURCE / "data" / "snapshots", lib / "data" / "snapshots")
    shutil.copytree(SOURCE / "backups", lib / "backups")
    yield lib
    # The safety copies are read-only on purpose; without this pytest cannot remove its old
    # temporary folders, and every run of the suite left another set of copies behind.
    for dirpath, dirnames, filenames in os.walk(tmp_path):
        os.chmod(dirpath, 0o755)
        for name in filenames:
            path = os.path.join(dirpath, name)
            if not os.path.islink(path):
                os.chmod(path, 0o644)


def _facts():
    """What the summary must report, counted in the source: lessons and notebooks of courses that
    still exist (a deleted course's rows are left out), all notes."""
    db = SOURCE / "data" / "study_player.db"
    live = "playlist_id IN (SELECT id FROM playlists)"

    def count(sql):
        return source_rows(sql, db=db)[0][0]
    return {"courses": count("SELECT COUNT(*) FROM playlists"),
            "lessons": count(f"SELECT COUNT(*) FROM videos WHERE {live}"),
            "completed": count(f"SELECT COUNT(*) FROM videos WHERE {live} AND is_completed = 1"),
            "with_progress": count(f"SELECT COUNT(*) FROM videos WHERE {live} AND (is_completed = 1 OR last_position_ms > 0)"),
            "notes": count("SELECT COUNT(*) FROM notes"),
            "notebooks": count(f"SELECT COUNT(*) FROM course_notes WHERE {live} AND TRIM(note_text) <> ''")}


def _run(*args):
    return sg.main(["--no-default", *map(str, args)])


def _copies(dest):
    return sorted(p for p in (dest / sg.SAFETY_FOLDER).iterdir() if not p.name.startswith("."))


def test_safety_copies_are_complete_verified_identical_and_read_only(library, tmp_path, capsys):
    usb, cloud = tmp_path / "usb", tmp_path / "cloud"
    usb.mkdir(), cloud.mkdir()
    db_before = _sha(library / "data" / "study_player.db")
    assert _run("--source", library, "--dest", usb, "--dest", cloud) == 0
    out = capsys.readouterr().out
    print(out)
    f = _facts()
    assert (f"{f['courses']} courses, {f['lessons']} lessons ({f['completed']} completed, "
            f"{f['with_progress']} with progress), {f['notes']} notes") in out

    a, b = _copies(usb)[0], _copies(cloud)[0]
    assert _sha(library / "data" / "study_player.db") == db_before            # library untouched

    # every file of the library is in the copy, byte for byte
    for sub in ("data/snapshots", "backups"):
        src_files = sorted(p.relative_to(library / sub) for p in (library / sub).rglob("*") if p.is_file())
        dst = a / "library" / sub
        assert sorted(p.relative_to(dst) for p in dst.rglob("*") if p.is_file()) == src_files
        assert all(_sha(library / sub / f) == _sha(dst / f) for f in src_files)
    # the database copy holds exactly the same rows
    with open_read_only(library / "data" / "study_player.db") as s, \
            open_read_only(a / "library" / "data" / "study_player.db") as c:
        assert list(s.iterdump()) == list(c.iterdump())
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"        # one self-contained file
        first_lines = [t.strip().splitlines()[0] for (t,) in s.execute("SELECT note_text FROM notes")]
    # every note can be read without the player
    readable = "".join(p.read_text(encoding="utf-8") for p in (a / "readable").glob("*.md"))
    assert len(first_lines) == f["notes"] and all(line in readable for line in first_lines)
    assert (a / "readable" / "progress.csv").read_text(encoding="utf-8").count("\n") == f["lessons"] + 1

    # both copies are identical and pass sha256sum's own check
    files_a = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files_a == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert all(_sha(a / f) == _sha(b / f) for f in files_a)
    if shutil.which("sha256sum"):
        for copy in (a, b):
            check = subprocess.run(["sha256sum", "-c", "--quiet", sg.MANIFEST], cwd=copy,
                                   capture_output=True, encoding="utf-8", errors="replace")
            assert check.returncode == 0, check.stdout + check.stderr

    # read-only: files cannot be changed or removed, nothing can be added (root may write anyway)
    if os.name == "nt" or os.geteuid() != 0:
        with pytest.raises(PermissionError):
            (a / "README.txt").write_text("x")
        if os.name != "nt":       # Windows ignores the read-only mark of a folder: files can be added
            with pytest.raises(PermissionError):
                (a / "library" / "new.txt").write_text("x")
        with pytest.raises(PermissionError):
            (a / "library" / "data" / "study_player.db").unlink()


def test_a_second_run_adds_a_new_copy_and_leaves_the_first_alone(library, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    assert _run("--source", library, "--dest", usb) == 0
    first = _copies(usb)[0]
    manifest = (first / sg.MANIFEST).read_text(encoding="utf-8")
    assert _run("--source", library, "--dest", usb) == 0             # may be within the same second
    copies = _copies(usb)
    assert len(copies) == 2 and copies[0] == first
    assert (first / sg.MANIFEST).read_text(encoding="utf-8") == manifest


def test_check_tells_whether_a_copy_is_unchanged_on_any_system(library, tmp_path, capsys):
    """Audit (2026-12-07): the copy's README only gave Linux commands (sha256sum, chmod). --check
    re-reads a copy with Python on every system; the README names it and the Windows commands."""
    usb = tmp_path / "usb"
    usb.mkdir()
    assert _run("--source", library, "--dest", usb) == 0
    copy = _copies(usb)[0]
    readme = (copy / "README.txt").read_text(encoding="utf-8")
    assert "--check" in readme and "attrib -R /S /D" in readme
    capsys.readouterr()
    assert sg.main(["--check", str(copy)]) == 0
    assert "ALL FILES OK" in capsys.readouterr().out
    changed = copy / "readable" / "progress.csv"
    os.chmod(changed, 0o644)
    changed.write_text(changed.read_text(encoding="utf-8") + "x", encoding="utf-8")
    assert sg.main(["--check", str(copy)]) == 1
    out = capsys.readouterr()
    print(out.err)
    assert "checksum differs: readable/progress.csv" in out.err and "FAILED" in out.out
    assert sg.main(["--check", str(tmp_path)]) == 1                 # not a safety copy
    os.chmod(changed, 0o444)


def test_unsafe_or_missing_destinations_are_refused(library, tmp_path, capsys):
    assert _run("--source", library, "--dest", tmp_path / "unplugged_usb") == 1
    assert "does not exist" in capsys.readouterr().err
    assert _run("--source", library, "--dest", library / "data") == 1
    assert "inside the library folder" in capsys.readouterr().err
    assert _run("--source", library, "--dest", PROJECT_DIR / "tests") == 1
    assert "inside the project folder" in capsys.readouterr().err
    assert not (tmp_path / "unplugged_usb").exists()
    assert not (library / "data" / sg.SAFETY_FOLDER).exists()
    assert not (PROJECT_DIR / "tests" / sg.SAFETY_FOLDER).exists()
    assert _run("--source", tmp_path / "no_library", "--dest", tmp_path) == 1
    assert "no library found" in capsys.readouterr().err


def test_extra_folders_with_old_data_are_kept_byte_for_byte(library, tmp_path):
    if not REAL_BACKUPS.is_dir():
        pytest.skip("private backups/ not present")
    usb = tmp_path / "usb"
    usb.mkdir()
    extra = tmp_path / "old_windows_notes"
    shutil.copytree(SOURCE / "data" / "snapshots", extra)
    assert sg.main(["--no-default", "--source", str(library), "--dest", str(usb),
                    "--extra", str(REAL_BACKUPS), "--extra", str(extra)]) == 0
    copy = _copies(usb)[0]
    for src, dst in ((REAL_BACKUPS, copy / "old_data" / "backups"),
                     (extra, copy / "old_data" / "old_windows_notes")):
        names = sorted(p.relative_to(src) for p in src.rglob("*") if p.is_file())
        assert names and names == sorted(p.relative_to(dst) for p in dst.rglob("*") if p.is_file())
        assert all(_sha(src / n) == _sha(dst / n) for n in names)
    readme = (copy / "README.txt").read_text(encoding="utf-8")
    assert "old_windows_notes/: added with --extra" in readme and "backups/: added with --extra" in readme


def test_extra_notebooks_are_counted_and_readable(library, tmp_path, capsys):
    """A library made by the player since 2026-11-21 has extra notebooks next to "Course Overview"."""
    with closing(sqlite3.connect(library / "data" / "study_player.db")) as c, c:    # commit, then close
        c.execute("CREATE TABLE extra_notebooks (id INTEGER PRIMARY KEY AUTOINCREMENT, playlist_id INTEGER NOT NULL, "
                  "title TEXT NOT NULL, note_text TEXT NOT NULL DEFAULT '', position INTEGER NOT NULL DEFAULT 0, "
                  "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("INSERT INTO extra_notebooks (playlist_id, title, note_text, position) "
                  "VALUES (70, 'Ideas', 'Compare the two eyepieces on a clear night', 1)")
    usb = tmp_path / "usb"
    usb.mkdir()
    assert _run("--source", library, "--dest", usb) == 0
    f = _facts()
    assert f"{f['notes']} notes, {f['notebooks'] + 1} course notebooks" in capsys.readouterr().out
    copy = _copies(usb)[0]
    big = real_course_titles()[1]
    md = next(p for p in copy.glob("readable/*.md") if p.name.endswith(f" - {big}.md")).read_text(encoding="utf-8")
    assert "## Notebook: Ideas\n\nCompare the two eyepieces on a clear night" in md


def test_progress_csv_never_hands_a_spreadsheet_a_formula(library, tmp_path):
    """Audit 2 (2026-12-07): progress.csv wrote course, lesson and file names as they are, and
    Spreadsheet programs can run a cell that starts with = + - @ as a formula. Such text now
    starts with an apostrophe; other text and the numbers are unchanged."""
    import csv
    db = library / "data" / "study_player.db"
    planted = {"=HYPERLINK(1)": "=1+1.mp4", "+1 bonus": "plain.mp4", "-5 tips": "@SUM(1).mp4", "@me": "\tx.mp4"}
    with closing(sqlite3.connect(db)) as c, c:    # commit, then close
        ids = [r[0] for r in c.execute("SELECT id FROM videos WHERE playlist_id = 70 ORDER BY sort_order, id LIMIT 5")]
        for vid, (title, file_name) in zip(ids, planted.items()):
            c.execute("UPDATE videos SET title = ?, file_name = ? WHERE id = ?", (title, file_name, vid))
        untouched = c.execute("SELECT title, file_name FROM videos WHERE id = ?", (ids[4],)).fetchone()
    out = tmp_path / "readable"
    sg.readable_exports(db, out)
    with open(out / "progress.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    by_title = {r["lesson"]: r for r in rows}
    for title, file_name in planted.items():
        row = by_title["'" + title]
        assert row["file_name"] == ("plain.mp4" if file_name == "plain.mp4" else "'" + file_name)
        assert row["lesson_no"].isdigit() and float(row["progress_percent"]) >= 0 and row["notes"].isdigit()
    assert by_title[untouched[0]]["file_name"] == untouched[1]
    assert not any(cell[:1] in "=+-@\t\r" for r in rows for cell in r.values() if cell)
