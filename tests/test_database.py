"""Database, migration, backup/restore and export tests on a copy of the Windows-era study
database (the private copy of a real library, or its generated stand-in: tests/conftest.py)."""
import hashlib
import os
import re
import sqlite3
import time
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

import config
import database
import notebook_links
from conftest import PROJECT_DIR, open_read_only, real_course_titles, source_counts, source_rows

_SMALL, BIG = real_course_titles()


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def counts():
    with database.get_connection() as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("playlists", "videos", "notes", "course_notes")}


def lessons_without_course(pid: int) -> int:
    """Lessons left in the copy when course `pid` is deleted."""
    return source_counts()["videos"] - source_rows("SELECT COUNT(*) FROM videos WHERE playlist_id = ?", pid)[0][0]


def notes_with_slides(pid: int) -> int:
    return source_rows("SELECT COUNT(*) FROM notes n JOIN videos v ON v.id = n.video_id "
                       "WHERE v.playlist_id = ? AND n.snapshot_path LIKE '%_:%'", pid)[0][0]


# --- startup & migrations ------------------------------------------------------

def test_initialize_real_database_keeps_all_data(real_db):
    c = counts()
    print("database counts:", c)
    assert c == source_counts() and c["playlists"] == 2 and c["notes"] > 0
    assert database._quick_check(config.DB_PATH) == ["ok"]


def test_hashtags_hidden_in_snapshot_column_are_recovered(real_db):
    """An old add_note() stored the hashtags in the slide column (e.g. "#a #b"); the migration
    moves them into the tags ("#a, #b") and clears the slide column."""
    hidden = {i: (tags or "", path) for i, path, tags in
              source_rows("SELECT id, snapshot_path, tags FROM notes WHERE snapshot_path LIKE '#%' ORDER BY id")}
    assert hidden, "the copy has notes with hashtags in the slide column"
    expected = [", ".join(filter(None, [old] + [", ".join(path.split())])) for old, path in hidden.values()]
    marks = ",".join("?" * len(hidden))
    with database.get_connection() as conn:
        rows = conn.execute(f"SELECT id, tags, snapshot_path FROM notes WHERE id IN ({marks}) ORDER BY id",
                            list(hidden)).fetchall()
        flag = conn.execute("SELECT value FROM settings WHERE key='migration_tags_in_snapshot_v1'").fetchone()[0]
    print("recovered:", [dict(r) for r in rows], "flag:", flag)
    assert [r["tags"] for r in rows] == expected
    assert all(r["snapshot_path"] is None for r in rows)
    assert flag == str(len(hidden))
    # idempotent: a second startup changes nothing
    database.initialize()
    with database.get_connection() as conn:
        again = [r["tags"] for r in conn.execute(f"SELECT tags FROM notes WHERE id IN ({marks}) ORDER BY id",
                                                 list(hidden))]
    assert again == expected


@pytest.mark.skipif(os.name == "nt", reason="on Windows these are local paths")
def test_windows_paths_never_resolve_to_working_directory(real_db, monkeypatch):
    """Regression: Path('E:\\x\\y.mkv').parent is '.' on Linux; the old code bound the course
    folder to the current directory and auto-imported every media file found there."""
    monkeypatch.chdir(PROJECT_DIR)
    for pid in (25, 70):
        before = len(database.get_videos(pid))
        assert database.get_playlist_folder(pid) == ""
        added, folder = database.sync_playlist_from_folder(pid)
        assert (added, folder) == (0, "")
        assert len(database.get_videos(pid)) == before
        assert database.get_playlist(pid)["folder_path"] != str(PROJECT_DIR)


def test_connections_are_closed_after_with_block():
    with database.get_connection() as conn:
        conn.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_query_latency_on_real_dataset(real_db):
    """The old code ran PRAGMA quick_check on every connection; measure the hot path now."""
    t0 = time.perf_counter()
    for _ in range(200):
        database.get_videos(70)
        database.get_playlist_stats(70)
    per_call_ms = (time.perf_counter() - t0) * 1000 / 400
    print(f"get_videos/get_playlist_stats on {len(database.get_videos(70))} lessons: {per_call_ms:.3f} ms per call")
    assert per_call_ms < 25


def test_progress_strict_and_highest_modes(real_db):
    vid = next(v for v in database.get_videos(70) if not v["progress_pct"] and not v["is_completed"])["id"]
    database.set_setting("strict_progress_mode", "false")
    database.set_setting("auto_complete_threshold", "90")
    database.update_video_progress(vid, 50_000, 100_000)
    database.update_video_progress(vid, 20_000, 100_000)
    v = database.get_video_by_id(vid)
    assert (v["progress_pct"], v["last_position_ms"]) == (50.0, 20_000)
    database.set_setting("strict_progress_mode", "true")
    database.update_video_progress(vid, 20_000, 100_000)
    assert database.get_video_by_id(vid)["progress_pct"] == 20.0
    database.update_video_progress(vid, 95_000, 100_000)
    assert database.get_video_by_id(vid)["is_completed"] == 1


# --- snapshots -------------------------------------------------------------------

def test_windows_snapshot_paths_resolve_by_file_name(real_db, real_snapshots):
    notes = [n for n in database.search_notes(playlist_id=70) if n["snapshot_path"]]
    resolved = {n["id"]: database.resolve_all_snapshot_paths(n["snapshot_path"]) for n in notes}
    print({k: [Path(p).name for p in v] for k, v in resolved.items()})
    assert len(notes) == notes_with_slides(70) > 0
    assert all(len(v) == 1 and Path(v[0]).is_file() for v in resolved.values())


def test_snapshot_resolver_refuses_non_images(tmp_path):
    secret = tmp_path / "id_rsa"
    secret.write_text("PRIVATE KEY")
    assert database.resolve_snapshot_path(str(secret)) is None
    assert database.resolve_snapshot_path("/etc/passwd") is None
    assert database.snapshot_to_base64_data_uri(str(config.DB_PATH)) == ""


def test_notebook_windows_image_links_are_localized(real_snapshots):
    name = next(p.name for p in config.SNAPSHOT_DIR.glob("notebook_snap_*.png"))
    old_folder = "C:/Users/Student/AppData/Roaming/StudyMediaPlayer/data/snapshots"
    md = f"Intro\n\n![Screenshot|w=300]({old_folder}/{name})\n"
    out = database.localize_notebook_markdown(md)
    m = database._MD_IMAGE_RE.search(out)
    assert m.group(1) == "Screenshot|w=300"
    assert notebook_links.local_path(m.group(2)) == (config.SNAPSHOT_DIR / name).resolve().as_posix()
    assert old_folder not in out


def test_picture_links_survive_spaces_and_brackets_in_folder_names():
    """A notebook picture link is a plain path while that is safe, otherwise a file URL: Markdown
    ends a link at a space (a Mac's ~/Library/Application Support, C:/Users/student name) or an
    unbalanced bracket. Every form reads back as the same file; a link to another computer reads
    back as a network path, which the player never opens."""
    cases = {
        "/home/user/.local/share/StudyMediaPlayer/data/snapshots/a.png": "/home/user/.local/share/StudyMediaPlayer/data/snapshots/a.png",
        "/Users/me/Library/Application Support/StudyMediaPlayer/data/snapshots/a.png":
            "file:///Users/me/Library/Application%20Support/StudyMediaPlayer/data/snapshots/a.png",
        "C:/Users/student name/AppData/Roaming/StudyMediaPlayer/data/snapshots/a.png":
            "file:///C:/Users/student%20name/AppData/Roaming/StudyMediaPlayer/data/snapshots/a.png",
        "D:/Library (2)/x #1.png": "file:///D:/Library%20%282%29/x%20%231.png",
        "/home/user/Ders Notları/a.png": "file:///home/user/Ders%20Notlar%C4%B1/a.png",
    }
    for path, target in cases.items():
        assert notebook_links.image_link_target(path) == target
        assert notebook_links.local_path(target) == path
        m = database._MD_IMAGE_RE.fullmatch(notebook_links.image_link(path, "Screenshot|w=500"))
        assert m and m.group(1) == "Screenshot|w=500" and notebook_links.local_path(m.group(2)) == path
    assert notebook_links.image_link_target("C:\\Users\\user\\a b\\x.png") == "file:///C:/Users/user/a%20b/x.png"
    assert notebook_links.local_path("<D:/a b/x.png>") == "D:/a b/x.png"
    # raw links of earlier versions (a space and brackets in the library folder's name) are read
    # as pictures, each on its own; text after a link to something else is never swallowed
    a, b = config.SNAPSHOT_DIR / "raw_a.png", config.SNAPSHOT_DIR / "raw_b.png"
    for f in (a, b):
        f.write_bytes(b"\x89PNG picture")
    raw = f"![Screenshot]({a.as_posix()}) and ![Screenshot|w=300]({b.as_posix()})"
    assert " " in a.as_posix() and "(" in a.as_posix()
    shown = database.localize_notebook_markdown(raw)
    assert [notebook_links.local_path(m.group(2)) for m in database._MD_IMAGE_RE.finditer(shown)] == [
        a.resolve().as_posix(), b.resolve().as_posix()] and " and ![Screenshot|w=300](" in shown
    other = "![chart](/srv/doc.pdf) see the slide (raw_a.png) below"
    assert database.localize_notebook_markdown(other) == other
    for remote in ("file://attacker.example/share/a%20b.png", "\\\\attacker.example\\share\\a.png"):
        assert not database.picture_reference_allowed(notebook_links.local_path(remote))
        assert database.resolve_snapshot_path(remote) is None or database.is_library_image(
            database.resolve_snapshot_path(remote))


# --- backups, restore, recovery -------------------------------------------------

def test_the_backups_folder_is_made_at_start_up_not_on_import(tmp_path):
    """Audit 2 (2026-12-07): importing database.py created the backups folder (tools import it;
    the library folder is settled first, rule 21). Now initialize() makes it - where a folder that
    cannot be made is reported in the start-up error dialog - and Settings > Open Folder still
    finds it on the first day, before any backup exists."""
    import subprocess
    import sys
    lib = tmp_path / "library"
    lib.mkdir()
    code = ("import sys, config, database\n"
            "print('after import:', (config.LIBRARY_ROOT / 'backups').is_dir())\n"
            "database.initialize()\n"
            "print('after initialize:', database.BACKUP_DIR.is_dir(), list(database.BACKUP_DIR.iterdir()) == [])\n")
    env = dict(os.environ, STUDY_PLAYER_DATA_DIR=str(lib))
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_DIR, env=env, capture_output=True,
                         encoding="utf-8", errors="replace", timeout=120)
    print(out.stdout, out.stderr[-2000:])
    assert out.returncode == 0
    assert "after import: False" in out.stdout and "after initialize: True True" in out.stdout


def test_rolling_backups_are_verified_and_capped(real_db):
    for _ in range(33):
        assert database.create_automatic_backup(max_backups=30, reason="startup")
    backups = list(database.BACKUP_DIR.glob("study_player_backup_*.db"))
    assert len(backups) == 30
    assert all(database._quick_check(b) == ["ok"] for b in backups[:3])


def test_safety_backups_survive_any_number_of_launches(real_db):
    """Regression: every launch adds a startup backup and only the newest 30 of ANY kind were
    kept, so the backup taken before an import or a course deletion vanished after 30 launches."""
    safety = [database.create_automatic_backup(reason=r)
              for r in ("pre_migration", "pre_delete_course", "pre_restore", "manual")]
    foreign = database.BACKUP_DIR / "study_player_backup_from_an_old_version.db"
    foreign.write_bytes(Path(safety[0]).read_bytes())
    for _ in range(40):
        assert database.create_automatic_backup(reason="startup")
    names = {p.name for p in database.BACKUP_DIR.glob("study_player_backup_*.db")}
    assert all(Path(s).name in names for s in safety)
    assert foreign.name in names                       # files we did not name are never touched
    assert sum(n.endswith("_startup.db") for n in names) == 30


def test_routine_retention_keeps_weeks_and_months_back():
    """One launch per day for 400 days, thinned after every launch as create_automatic_backup
    does: the newest 30 + one per week (8 weeks) + one per month (12) remain. Weeks were counted
    back from today, so their borders moved every day: a backup that was the newest of its week
    yesterday was not today, and with thinning after every launch almost no weekly backup
    survived (only a pruning of all 400 at once, as this test did before, kept them)."""
    from datetime import datetime, timedelta
    start = datetime(2025, 10, 1, 20, 0)
    kept_names, ages = set(), {}
    for day in range(400):
        when = start + timedelta(days=day)
        name = f"study_player_backup_{when.strftime('%Y%m%d_%H%M%S')}_000000_startup.db"
        ages[name] = when
        kept_names.add(name)
        kept_names -= {p.name for p in database.routine_backups_to_prune([Path(n) for n in kept_names], now=when)}
    now = when
    kept = sorted((now - ages[n]).days for n in kept_names)
    print(f"kept {len(kept)} of 400 daily backups; ages in days: {kept}")
    others = ["study_player_backup_20250101_090000_000000_pre_migration.db",
              "study_player_backup_20250101_090000_000000_manual.db", "notes.db"]
    assert not {p.name for p in database.routine_backups_to_prune([Path(n) for n in others], now=now)}
    assert set(range(30)) <= set(kept)                                  # the newest 30

    def week_start(d):
        return d - timedelta(days=d.weekday())
    weeks = {(week_start(now.date()) - week_start((now - timedelta(days=d)).date())).days // 7 for d in kept}
    assert weeks >= set(range(8))                                       # every one of 8 weeks
    months = {(now.year - (now - timedelta(days=d)).year) * 12 + now.month - (now - timedelta(days=d)).month
              for d in kept}
    assert months >= set(range(12))                                     # every one of 12 months
    assert max(kept) < 366 and len(kept) <= 30 + 8 + 12


def test_backups_leave_out_the_empty_pages_of_the_database():
    """SQLite keeps the pages of deleted rows inside the database file; the backup API copied
    them into every backup (a library copy had 61 % empty pages). Backups are now compact, hold
    everything (also what is still in the -wal file) and are one self-contained file."""
    database.initialize()
    with database.get_connection() as conn:
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)",
                         [(f"filler{i}", "x" * 3000) for i in range(400)])
    with database.get_connection() as conn:
        conn.execute("DELETE FROM settings WHERE key LIKE 'filler%'")
    database.set_setting("written_last", "still in the wal file")
    with database.get_connection() as conn:
        pages, free = (conn.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count"))
    backup = Path(database.create_automatic_backup(reason="manual"))
    con = sqlite3.connect(backup)
    try:
        b_pages, b_free = (con.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count"))
        value = con.execute("SELECT value FROM settings WHERE key = 'written_last'").fetchone()
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        con.close()
    print(f"database: {pages} pages, {free} empty; backup: {b_pages} pages, {b_free} empty, "
          f"{backup.stat().st_size} bytes, journal {mode}")
    assert free > 300 and b_free == 0 and b_pages < pages - 300
    assert value == ("still in the wal file",) and mode == "delete"
    assert database._quick_check(backup) == ["ok"]


def test_backups_without_vacuum_into_use_the_backup_api(tmp_path):
    """SQLite before 3.27 has no VACUUM INTO (a syntax error there): the copy is then made with
    the backup API, still as one self-contained file. Other errors are not hidden."""
    database.initialize()
    database.set_setting("kept", "yes")

    class OldSqlite:
        def __init__(self, conn, error):
            self.conn, self.error = conn, error

        def execute(self, sql, *args):
            if sql.upper().startswith("VACUUM INTO"):
                raise sqlite3.OperationalError(self.error)
            return self.conn.execute(sql, *args)

        def backup(self, *args, **kwargs):
            return self.conn.backup(*args, **kwargs)
    target = tmp_path / "copy.db"
    with database.get_connection() as conn:
        database._write_compact_copy(OldSqlite(conn, 'near "INTO": syntax error'), target)
        with pytest.raises(sqlite3.OperationalError):
            database._write_compact_copy(OldSqlite(conn, "disk I/O error"), tmp_path / "other.db")
    con = sqlite3.connect(target)
    try:
        assert con.execute("SELECT value FROM settings WHERE key = 'kept'").fetchone() == ("yes",)
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        con.close()


def test_old_safety_backups_are_removed_but_never_the_newest_ten(real_db):
    """Safety backups ("pre_...") stay at least six months, and the 10 newest whatever their age:
    a library used for years does not collect hundreds of them, and the backup before a rare
    deletion stays. Real backup files; the old ones are given old names (the time in the name is
    what counts). Backup Now ("manual"), routine and foreign files are not touched by this rule."""
    from datetime import datetime, timedelta
    now = datetime.now()
    real = Path(database.create_automatic_backup(reason="pre_delete_course"))
    content = real.read_bytes()

    def planted(days_old: float, reason: str) -> Path:
        when = now - timedelta(days=days_old)
        path = database.BACKUP_DIR / f"study_player_backup_{when.strftime('%Y%m%d_%H%M%S')}_000000_{reason}.db"
        path.write_bytes(content)
        return path
    # 14 old safety backups (200 .. 590 days old), 3 recent ones, one ancient Backup Now
    old = [planted(200 + 30 * i, "pre_remove_lesson") for i in range(14)]
    recent = [planted(d, "pre_reset") for d in (1, 40, 150)]
    manual = planted(900, "manual")
    foreign = database.BACKUP_DIR / "study_player_backup_from_an_old_version.db"
    foreign.write_bytes(content)
    assert database.create_automatic_backup(reason="startup")          # the pruning runs here
    names = {p.name for p in database.BACKUP_DIR.glob("study_player_backup_*.db")}
    kept_old = [p for p in old if p.name in names]
    print(f"old safety backups kept: {len(kept_old)} of {len(old)}; recent kept: "
          f"{sum(p.name in names for p in recent)} of {len(recent)}")
    assert real.name in names and all(p.name in names for p in recent)   # younger than six months
    assert kept_old == old[:10 - 1 - len(recent)]                          # the newest 10 in all
    assert manual.name in names and foreign.name in names
    # with nothing older than six months, nothing goes, however many there are
    assert database.safety_backups_to_prune([p for p in recent] * 5 + [real], now=now) == []


def test_thumbnails_of_removed_lessons_are_deleted_at_start(courses_library):
    """A deleted course's lesson thumbnails were never deleted, and after restoring an older
    backup a new lesson got the id (and so the thumbnail) of a lesson added after that backup.
    initialize() deletes thumbnails whose lesson is gone and nothing else."""
    with database.get_connection() as conn:
        ids = sorted(r[0] for r in conn.execute("SELECT id FROM videos"))
    folder = config.THUMBNAIL_DIR
    folder.mkdir(parents=True, exist_ok=True)
    picture = b"\xff\xd8" + b"x" * 2000
    kept = [folder / f"thumb_{i}.jpg" for i in ids[:3]]
    orphans = [folder / f"thumb_{ids[-1] + n}.jpg" for n in (1, 2, 500)]
    others = [folder / "thumb_12.png", folder / "my picture.jpg", folder / "thumb_x.jpg"]
    for f in kept + orphans + others:
        f.write_bytes(picture)
    database.initialize()
    assert all(f.exists() for f in kept + others)
    assert not any(f.exists() for f in orphans)
    assert database.remove_orphan_thumbnails() == 0


def test_settings_by_prefix_take_the_prefix_literally():
    database.initialize()
    for key in ("subtitles:1", "subtitles:22", "subtitlesX", "subtitle_choice", "a_b", "axb"):
        database.set_setting(key, "v")
    assert database.setting_keys_starting_with("subtitles:") == ["subtitles:1", "subtitles:22"]
    assert database.setting_keys_starting_with("a_") == ["a_b"]          # "_" is not a wildcard
    assert database.delete_settings_starting_with("subtitles:") == 2
    assert database.get_setting("subtitlesX") == "v" and database.get_setting("subtitle_choice") == "v"
    with pytest.raises(ValueError):
        database.delete_settings_starting_with("")


# --- second copy (USB stick / cloud folder) ----------------------------------------------------

def mirror_of(folder) -> Path:
    return Path(folder) / database.OFFSITE_FOLDER_NAME


def snapshot_images() -> list[Path]:
    return [f for f in config.SNAPSHOT_DIR.iterdir()
            if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in config.IMAGE_EXTENSIONS]


def test_second_copy_mirrors_library_then_only_changes(real_db, real_snapshots, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    assert database.offsite_backup_due()
    images = snapshot_images()
    t0 = time.perf_counter()
    first = database.run_offsite_backup()
    print(f"first copy: {first['images_copied']} images in {time.perf_counter() - t0:.2f} s")
    assert first["ok"], first["message"]
    assert first["images_copied"] == first["images_total"] == len(images)
    mirror = mirror_of(usb)
    sample = images[len(images) // 2]
    assert sha256(mirror / "snapshots" / sample.name) == sha256(sample)
    db_copy = Path(first["database"])
    assert db_copy.parent == mirror and database._is_valid_study_db(db_copy) == (True, "ok")
    assert not Path(str(db_copy) + "-wal").exists()            # one self-contained file
    with open_read_only(db_copy, immutable=True) as c:
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert c.execute("SELECT COUNT(*) FROM videos").fetchone()[0] == source_counts()["videos"]
        assert c.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == source_counts()["notes"]
    assert (mirror / "README.txt").is_file()
    status = database.get_offsite_backup_status()
    assert status["last_ok"] and status["last_error"] == "" and status["images"] == len(images)
    assert not database.offsite_backup_due()

    t0 = time.perf_counter()
    second = database.run_offsite_backup()
    print(f"second copy (nothing changed): {second['images_copied']} images in {time.perf_counter() - t0:.2f} s")
    assert second["ok"] and second["images_copied"] == 0

    edited = images[0]                                          # the annotation studio rewrites in place
    edited.write_bytes(edited.read_bytes() + b"annotated")
    os.utime(edited, (time.time() + 10, time.time() + 10))
    third = database.run_offsite_backup()
    assert third["ok"] and third["images_copied"] == 1
    assert sha256(mirror / "snapshots" / edited.name) == sha256(edited)
    assert len(list(mirror.glob("study_player_backup_*_copy.db"))) == 3
    assert not list(mirror.rglob("*.partial"))


def test_restore_from_second_copy_brings_back_lessons_and_images(real_db, real_snapshots, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    result = database.run_offsite_backup()
    assert result["ok"]
    lost = sorted(snapshot_images())[:3]                         # disk trouble: lessons and slides gone
    for f in lost:
        f.unlink()
    kept_local = sorted(snapshot_images())[0]
    kept_local.write_bytes(b"newer local version")
    database.delete_playlist(70)
    assert counts()["videos"] == lessons_without_course(70)
    assert database.restore_from_backup_file(result["database"])
    assert counts() == source_counts()
    assert all(f.exists() for f in lost)
    assert kept_local.read_bytes() == b"newer local version"     # existing images never overwritten


def test_second_copy_never_creates_a_missing_folder(real_db, tmp_path):
    from datetime import datetime, timedelta
    unplugged = tmp_path / "media" / "USB-STICK"
    database.set_offsite_backup_folder(str(unplugged))
    result = database.run_offsite_backup()
    assert not result["ok"] and "not available" in result["message"]
    assert not unplugged.exists() and not unplugged.parent.exists()
    status = database.get_offsite_backup_status()
    assert "not available" in status["last_error"] and status["last_ok"] is None
    assert database.offsite_backup_due()                        # retried at the next check
    now = datetime.now()
    assert not database.offsite_backup_overdue(now + timedelta(days=2))
    assert database.offsite_backup_overdue(now + timedelta(days=3, minutes=1))
    database.set_setting("offsite_backup_interval_days", "7")
    assert not database.offsite_backup_overdue(now + timedelta(days=20))
    inside = config.DATA_DIR / "inside"
    inside.mkdir()
    assert "inside the player's own data folder" in database.offsite_folder_problem(str(inside))
    assert database.offsite_folder_problem(str(config.DATA_DIR.parent))


def test_second_copy_failure_leaves_no_partial_files(real_db, real_snapshots, tmp_path, monkeypatch):
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    real_copyfile, calls = database.shutil.copyfile, []

    def disk_full_on_third_file(src, dst, *a, **kw):
        calls.append(dst)
        if len(calls) == 3:
            Path(dst).write_bytes(b"half")
            raise OSError(28, "No space left on device")
        return real_copyfile(src, dst, *a, **kw)
    monkeypatch.setattr(database.shutil, "copyfile", disk_full_on_third_file)
    result = database.run_offsite_backup()
    assert not result["ok"] and "No space left" in result["message"]
    assert not list(mirror_of(usb).rglob("*.partial"))
    assert not list(mirror_of(usb).glob("*.db"))
    assert "No space left" in database.get_offsite_backup_status()["last_error"]
    monkeypatch.setattr(database.shutil, "copyfile", real_copyfile)
    again = database.run_offsite_backup()                       # space freed: the next run completes
    assert again["ok"] and again["images_total"] == len(snapshot_images())
    assert database.get_offsite_backup_status()["last_error"] == ""


def test_second_copy_stops_between_files_when_cancelled(real_db, real_snapshots, tmp_path):
    usb = tmp_path / "usb"
    usb.mkdir()
    database.set_offsite_backup_folder(str(usb))
    polls = []
    result = database.run_offsite_backup(cancelled=lambda: polls.append(1) or len(polls) > 5)
    assert not result["ok"] and result["images_copied"] == 5
    assert not list(mirror_of(usb).glob("*.db"))
    status = database.get_offsite_backup_status()
    assert status["last_error"] == "" and status["last_ok"] is None   # an interruption is no failure


def test_restore_rejects_invalid_file_and_keeps_live_db(real_db, tmp_path):
    bogus = tmp_path / "evil.db"
    bogus.write_bytes(b"not a database" * 100)
    before = sha256(config.DB_PATH)
    assert database.restore_from_backup_file(str(bogus)) is False
    database.checkpoint_wal()
    assert sha256(config.DB_PATH) == before


def test_restore_rejects_corrupt_windows_backup_zip(real_db):
    """A full backup zip from the Windows version whose database has broken B-tree pages."""
    from conftest import REAL_BACKUPS
    z = REAL_BACKUPS / "pre_fix_full_backup.zip"
    if not z.is_file():
        pytest.skip("backup zip not present")
    before = counts()
    assert database.restore_from_backup_file(str(z)) is False
    assert counts() == before


def test_export_then_restore_roundtrip(real_db, real_snapshots, tmp_path):
    archive = tmp_path / "export.zip"
    assert database.export_backup_zip(str(archive))
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert "data/study_player.db" in names
    assert sum(n.startswith("data/snapshots/") for n in names) == real_snapshots
    database.delete_playlist(70)
    assert counts()["videos"] == lessons_without_course(70)
    assert database.restore_from_backup_file(str(archive))
    assert counts() == source_counts()
    assert list(database.BACKUP_DIR.glob("*_pre_restore.db")), "pre-restore safety backup missing"


def test_restore_zip_cannot_escape_snapshot_folder(real_db, tmp_path):
    archive = tmp_path / "crafted.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        zf.writestr("data/snapshots/../../../../escaped.png", b"\x89PNG fake")
        zf.writestr("data/snapshots/notes.txt", b"not an image")
    existing = config.SNAPSHOT_DIR / "keep.png"
    existing.write_bytes(b"original")
    zf2 = tmp_path / "overwrite.zip"
    with zipfile.ZipFile(zf2, "w") as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        zf.writestr("data/snapshots/keep.png", b"replacement")
    assert database.restore_from_backup_file(str(archive))
    assert database.restore_from_backup_file(str(zf2))
    assert (config.SNAPSHOT_DIR / "escaped.png").exists()            # flattened into the folder
    assert not (tmp_path.parent / "escaped.png").exists()
    assert not (config.SNAPSHOT_DIR / "notes.txt").exists()          # images only
    assert existing.read_bytes() == b"original"                       # never overwritten


def _crafted_backup(tmp_path, sql: str) -> Path:
    """A copy of the current library with `sql` run in it: a backup made by someone else."""
    import shutil
    database.checkpoint_wal()
    crafted = tmp_path / "crafted.db"
    shutil.copy2(config.DB_PATH, crafted)
    with closing(sqlite3.connect(crafted)) as c:
        c.executescript(sql)
    return crafted


def test_a_restored_backup_cannot_choose_where_the_second_copy_goes(real_db, tmp_path):
    """Security review (2026-12-05): the second copy's folder was a setting inside the database, so
    a backup made by someone else could send every later copy of the library to a folder of their
    choosing. A restore keeps this library's own second-copy settings."""
    mine = tmp_path / "my_usb_stick"
    mine.mkdir()
    database.set_offsite_backup_folder(str(mine))
    before = database.get_offsite_backup_status()
    crafted = _crafted_backup(tmp_path, "UPDATE settings SET value = '/somewhere/else' WHERE key = 'offsite_backup_dir';"
                                        "DELETE FROM settings WHERE key = 'offsite_backup_since';")
    assert database.restore_from_backup_file(str(crafted))
    assert database.get_offsite_backup_status() == before
    database.set_offsite_backup_folder("")             # no second copy here: a restore does not start one
    assert database.restore_from_backup_file(str(crafted))
    assert database.get_offsite_backup_status()["folder"] == ""


@pytest.mark.parametrize("extra", ["CREATE TRIGGER wipe AFTER UPDATE ON videos BEGIN DELETE FROM notes; END;",
                                   "CREATE VIEW everything AS SELECT * FROM notes;"])
def test_a_backup_with_its_own_triggers_or_views_is_refused(real_db, tmp_path, extra):
    """Security review (2026-12-05): the player never creates triggers or views. In a backup made
    elsewhere a trigger would run on the player's own later queries (here: delete every note as
    soon as a lesson's progress is saved)."""
    crafted = _crafted_backup(tmp_path, extra)
    ok, why = database._is_valid_study_db(crafted)
    assert not ok and ("trigger" in why or "view" in why), why
    before = counts()
    assert database.restore_from_backup_file(str(crafted)) is False
    assert counts() == before


def test_restore_skips_picture_names_with_a_drive_or_control_characters(real_db, tmp_path):
    """Security review (2026-12-05): on Windows "C:x.png" joined to the snapshot folder is a path on
    drive C, outside the library, and "a:b.png" a hidden stream of the file "a". Names with ':' or
    control characters are skipped everywhere (no picture the player makes has them)."""
    archive = tmp_path / "crafted.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        for name in ("C:planted.png", "a:b.png", "line\nbreak.png", "fine.png"):
            zf.writestr(f"data/snapshots/{name}", b"\x89PNG fake")
    assert database.restore_from_backup_file(str(archive))
    assert sorted(p.name for p in config.SNAPSHOT_DIR.iterdir()) == ["fine.png"]
    assert not (Path.cwd() / "planted.png").exists()
    for stored in ("C:planted.png", r"D:\x\C:planted.png", "a:b.png", "line\nbreak.png"):
        assert database.resolve_snapshot_path(stored) is None
    assert database.resolve_snapshot_path(r"E:\old\snapshots\fine.png") == str((config.SNAPSHOT_DIR / "fine.png").resolve())


def test_corrupt_database_is_quarantined_and_recovered(real_db):
    good = database.create_automatic_backup(reason="known_good")
    assert good
    database.checkpoint_wal()
    raw = bytearray(config.DB_PATH.read_bytes())
    for off in range(4096, len(raw) - 4096, 8192):        # damage B-tree pages
        raw[off:off + 512] = os.urandom(512)
    config.DB_PATH.write_bytes(bytes(raw))
    database._schema_ready = False
    status = database.initialize()
    print("recovery status:", status)
    assert status["recovered"] is True
    quarantined = list(database.QUARANTINE_DIR.glob("*/study_player.db"))
    assert quarantined, "damaged database must be preserved, not deleted"
    assert counts() == source_counts()


def test_a_damaged_file_is_closed_before_it_is_moved_aside(real_db):
    """Regression (2026-12-05): on a damaged file a PRAGMA in database._open() failed and the
    connection stayed open. Linux moves an open file anyway; Windows cannot, so the recovery
    would have failed there. No handle to the damaged file may stay open."""
    assert database.create_automatic_backup(reason="known_good")
    config.DB_PATH.write_bytes(os.urandom(64 * 1024))              # not a database at all
    database._schema_ready = False
    status = database.initialize()
    assert status["recovered"] is True and counts() == source_counts()
    quarantined = {str(q.resolve()) for q in database.QUARANTINE_DIR.glob("*/study_player.db")}
    assert quarantined
    if os.path.isdir("/proc/self/fd"):                              # Linux: every open file of this process
        still_open = {os.path.realpath(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd")}
        assert not quarantined & still_open


# --- relocation ---------------------------------------------------------------------

def test_relocate_relinks_real_lessons_and_keeps_progress(real_db, real_video_files):
    names = {p.name for p in real_video_files}
    before = {v["id"]: v for v in database.get_videos(70)}
    targets = {vid for vid, v in before.items() if database._basename(v["file_path"]) in names}
    res = database.relocate_playlist(70, str(real_video_files[0].parent))
    print("relocate result:", res)
    assert targets and res == {"relinked": len(targets), "already_ok": 0, "missing": len(before) - len(targets),
                               "conflicts": 0}
    after = {v["id"]: v for v in database.get_videos(70)}
    for vid in targets:
        assert os.path.isfile(after[vid]["file_path"])
        for key in ("progress_pct", "is_completed", "last_position_ms", "notes_count"):
            assert after[vid][key] == before[vid][key]
    assert database.count_missing_files(70) == len(before) - len(targets)
    assert list(database.BACKUP_DIR.glob("*_pre_relocate.db"))


def test_relocate_to_a_folder_without_the_lessons_keeps_the_course_folder(real_db, tmp_path):
    """Relocate Folder… with the wrong folder chosen (nothing of the course in it) still made it the
    course's folder: the next time the course was opened, its folder was read and every video in
    that folder joined the course."""
    wrong = tmp_path / "Holiday videos"
    wrong.mkdir()
    for name in ("beach.mp4", "party.mkv"):
        (wrong / name).write_bytes(b"\x00")
    folder_before = database.get_playlist(70)["folder_path"]
    lessons_before = len(database.get_videos(70))
    res = database.relocate_playlist(70, str(wrong))
    print("relocate result:", res)
    assert res["relinked"] == 0 and res["missing"] > 0
    assert database.get_playlist(70)["folder_path"] == folder_before
    database.sync_playlist_from_folder(70)              # what opening the course does
    assert len(database.get_videos(70)) == lessons_before


def test_a_course_in_section_folders_keeps_the_sections_in_order(tmp_path):
    """Courses often come as one folder per section, each numbered from 01. Importing sorted the
    lessons by file name only, so the sections were interleaved: 01 of every section first, then
    02 of every section, ..."""
    course = tmp_path / "Course"
    layout = {"Section 1 - Basics": ["01 Welcome.mp4", "02 Tools.mp4", "10 Summary.mp4"],
              "Section 2 - Practice": ["01 Setup.mp4", "02 First steps.mp4"],
              "Section 10 - Extras": ["01 Bonus.mp4"]}
    for folder, files in layout.items():
        (course / folder).mkdir(parents=True)
        for name in files:
            (course / folder / name).write_bytes(b"\x00")
    (course / "00 Read me first.mp4").write_bytes(b"\x00")
    pid = database.create_playlist("Course", str(course))
    database.add_videos_to_playlist(pid, database._scan_media_files(str(course)))
    order = [Path(v["file_path"]).relative_to(course.resolve()).as_posix() for v in database.get_videos(pid)]
    print(order)
    assert order == ["00 Read me first.mp4",
                     "Section 1 - Basics/01 Welcome.mp4", "Section 1 - Basics/02 Tools.mp4",
                     "Section 1 - Basics/10 Summary.mp4",
                     "Section 2 - Practice/01 Setup.mp4", "Section 2 - Practice/02 First steps.mp4",
                     "Section 10 - Extras/01 Bonus.mp4"]


def test_a_course_built_by_hand_keeps_only_the_files_picked(tmp_path):
    """A course made with + Add Videos from a few files of a folder was tied to that folder, so
    the next time it opened every other video there joined it (3 picked of 50 in Downloads: all
    50). It keeps what was picked now; a course that holds the whole folder still follows it, so
    new lessons put there appear by themselves."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    for name in ("talk.mp4", "movie.mkv", "song.mp3", "notes.txt"):
        (downloads / name).write_bytes(b"\x00")
    picked = database.create_playlist("Exam prep")
    database.add_videos_to_playlist(picked, [str(downloads / "talk.mp4")])
    database.sync_playlist_from_folder(picked)                  # what opening the course does
    assert [v["file_name"] for v in database.get_videos(picked)] == ["talk.mp4"]
    assert not database.get_playlist(picked)["folder_path"]

    whole = database.create_playlist("Everything")
    database.add_videos_to_playlist(whole, [str(downloads / n) for n in ("talk.mp4", "movie.mkv", "song.mp3")])
    database.sync_playlist_from_folder(whole)
    assert database.get_playlist(whole)["folder_path"] == str(downloads.resolve())
    (downloads / "new lesson.mp4").write_bytes(b"\x00")
    database.sync_playlist_from_folder(whole)
    assert "new lesson.mp4" in [v["file_name"] for v in database.get_videos(whole)]


# --- exports -------------------------------------------------------------------------

XSS_TITLE = '<script>alert("t")</script>'
XSS_NOTE = 'A <img src=x onerror=alert(1)> & "quoted"\nsecond\tline'


def _xss_course(tmp_path):
    pid = database.create_playlist(XSS_TITLE)
    name = XSS_TITLE.replace("/", "_")
    # Windows does not allow < > " in file names: there the lesson gets its markup in the database,
    # as in a library made on Linux and opened on Windows
    media = tmp_path / (f"{name}.mp4" if os.name != "nt" else "lesson.mp4")
    media.write_bytes(b"\x00")
    database.add_videos_to_playlist(pid, [str(media)])
    vid = database.get_videos(pid)[0]["id"]
    if os.name == "nt":
        with database.get_connection() as conn:
            conn.execute("UPDATE videos SET title = ?, file_name = ? WHERE id = ?", (name, f"{name}.mp4", vid))
    database.add_note(vid, 61_000, XSS_NOTE, tags="#key, <b>x</b>")
    database.save_course_notebook(pid, "Notes <script>bad()</script>\n\n![x](/etc/passwd)")
    return pid, vid


def test_html_exports_escape_user_content(tmp_path):
    pid, vid = _xss_course(tmp_path)
    for doc in (database.export_course_study_guide_html(pid), database.export_notes_to_html(vid)):
        assert "<script>alert" not in doc and "<script>bad" not in doc
        assert "<img src=x" not in doc
        assert "&lt;img src=x onerror=alert(1)&gt;" in doc
        assert "Content-Security-Policy" in doc
        assert "root:" not in doc          # /etc/passwd was not embedded


def test_flashcard_export_keeps_three_columns(tmp_path):
    pid, vid = _xss_course(tmp_path)
    rows = database.export_course_notes_to_flashcards_tsv(pid).splitlines()[3:]
    assert len(rows) == 1 and rows[0].count("\t") == 2
    assert "&lt;img" in rows[0]


def test_flashcard_tags_cannot_start_a_new_card(tmp_path):
    """Security review (2026-12-05): a tab or line break inside a tag (possible in a restored
    backup; the tag field itself cannot take one) ended the row, and the next 'card' had raw HTML
    on its front, which flashcard programs render."""
    pid, vid = _xss_course(tmp_path)
    with database.get_connection() as conn:
        conn.execute("UPDATE notes SET tags = ? WHERE video_id = ?",
                     ("ok\n<img src=x onerror=alert(1)>\tback\tt, two words", vid))
    rows = database.export_course_notes_to_flashcards_tsv(pid).splitlines()[3:]
    assert len(rows) == 1 and rows[0].count("\t") == 2
    assert rows[0].split("\t")[2] == "ok-<img-src=x-onerror=alert(1)>-back-t two-words"


def test_wiki_markdown_export_stays_inside_target(tmp_path, real_db, real_snapshots):
    database.rename_playlist(70, "../../escape attempt")
    out = Path(database.export_course_notes_to_wiki_markdown(70, str(tmp_path / "vault")))
    assert out.resolve().is_relative_to((tmp_path / "vault").resolve())
    attachments = list(out.glob("attachments/*"))
    md_files = list(out.glob("*.md"))
    print("wiki markdown files:", len(md_files), "attachments:", len(attachments))
    assert len(attachments) == notes_with_slides(70) > 0 and len(md_files) >= 2
    for md in md_files:
        for link in re.findall(r"!\[\[([^\]]+)\]\]", md.read_text(encoding="utf-8")):
            assert (out / "attachments" / link).is_file()


def test_markdown_toc_anchors_match_headings(real_db):
    md = database.export_course_study_guide_markdown(70)
    anchors = re.findall(r"\]\(#([^)]+)\)", md)
    headings = {database._md_slug(h) for h in re.findall(r"^## (.+)$", md, re.M)}
    assert anchors and all(a in headings for a in anchors)


# --- Windows import: never replace newer work unasked -----------------------------------------

def run_import(library, *extra):
    import subprocess, sys
    env = dict(os.environ, STUDY_PLAYER_DATA_DIR=str(library))
    return subprocess.run([sys.executable, "tools/migrate_windows_data.py", "--source", str(REAL_SOURCE),
                           *extra], cwd=PROJECT_DIR, env=env, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=300)


from conftest import REAL_DB as REAL_SOURCE  # noqa: E402


def test_import_lists_and_protects_work_newer_than_the_source(real_db, tmp_path):
    """The library on this computer was imported from an older copy and then used: a note, a
    watched lesson and a notebook edit made here must be listed, and --apply must refuse to
    replace them unless explicitly told to (the copy that is imported is older)."""
    import shutil
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    with database.get_connection() as conn:
        vid = conn.execute("SELECT id FROM videos WHERE playlist_id = 70 AND is_completed = 0 "
                           "AND progress_pct = 0 ORDER BY sort_order LIMIT 1").fetchone()[0]
    database.add_note(vid, 61_000, "Note written on Ubuntu after the import")
    database.update_video_progress(vid, 600_000, 1_200_000)
    database.save_course_notebook(70, database.get_course_notebook(70) + "\n- added on Ubuntu")
    database.checkpoint_wal()
    shutil.copy2(config.DB_PATH, library / "data" / "study_player.db")
    before = sha256(library / "data" / "study_player.db")

    rehearsal = run_import(library)
    print(rehearsal.stdout[rehearsal.stdout.index("-- The library already"):rehearsal.stdout.index("-- Snapshots")])
    assert rehearsal.returncode == 0
    assert "Note written on Ubuntu after the import" in rehearsal.stdout
    assert len(re.findall(r"- lesson watched [0-9: -]+: \[" + re.escape(BIG) + r"\] ", rehearsal.stdout)) == 1
    assert "(here 50 %, source 0 %)" in rehearsal.stdout
    assert f"- course notebook edited: '{BIG}'" in rehearsal.stdout

    refused = run_import(library, "--apply", "--replace-existing")
    assert refused.returncode != 0 and "--replace-newer-work" in refused.stderr
    assert sha256(library / "data" / "study_player.db") == before          # untouched
    assert not list((library / "backups").glob("*pre_migration*"))

    forced = run_import(library, "--apply", "--replace-existing", "--replace-newer-work")
    assert forced.returncode == 0, forced.stderr
    backups = list((library / "backups").glob("*_pre_migration.db"))
    assert len(backups) == 1
    with open_read_only(backups[0], immutable=True) as c:                              # nothing is lost
        assert c.execute("SELECT COUNT(*) FROM notes WHERE note_text LIKE '%on Ubuntu%'").fetchone()[0] == 1


def test_import_over_an_untouched_copy_reports_nothing_newer(real_db, tmp_path):
    import shutil
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    shutil.copy2(REAL_SOURCE, library / "data" / "study_player.db")
    rehearsal = run_import(library)
    assert rehearsal.returncode == 0
    assert "Nothing in it is newer than the source: replacing it loses nothing." in rehearsal.stdout
    applied = run_import(library, "--apply", "--replace-existing")
    assert applied.returncode == 0, applied.stderr
    assert "Import finished." in applied.stdout


def test_import_reads_unsaved_wal_changes_and_leaves_the_source_folder_untouched(real_db, tmp_path):
    """A database copied while the Windows player had it open keeps its newest changes in the
    -wal file next to it. The import must include them, and must not create files next to the
    source (opening a WAL database in place - even read-only - creates -wal/-shm files)."""
    import shutil
    source_dir = tmp_path / "copied_from_windows"
    source_dir.mkdir()
    open_db = tmp_path / "open" / "study_player.db"
    open_db.parent.mkdir()
    shutil.copy2(REAL_SOURCE, open_db)
    conn = sqlite3.connect(str(open_db))
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA wal_autocheckpoint = 0")
        vid = conn.execute("SELECT id FROM videos WHERE playlist_id = 70 LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO notes (video_id, timestamp_ms, note_text) VALUES (?, 1000, ?)",
                     (vid, "Only in the WAL file"))
        conn.commit()
        for f in open_db.parent.iterdir():                 # copied while still open
            shutil.copy2(f, source_dir / f.name)
    finally:
        conn.close()
    source = source_dir / "study_player.db"
    assert (source_dir / "study_player.db-wal").stat().st_size > 0
    before = {f.name: sha256(f) for f in source_dir.iterdir()}
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    import subprocess, sys
    done = subprocess.run([sys.executable, "tools/migrate_windows_data.py", "--source", str(source), "--apply"],
                          cwd=PROJECT_DIR, env=dict(os.environ, STUDY_PLAYER_DATA_DIR=str(library)),
                          capture_output=True, encoding="utf-8", errors="replace", timeout=300)
    assert done.returncode == 0, done.stderr
    assert f"-- Notes: {source_counts()['notes'] + 1} total" in done.stdout
    with open_read_only(library / "data" / "study_player.db") as c:
        assert c.execute("SELECT COUNT(*) FROM notes WHERE note_text = 'Only in the WAL file'").fetchone()[0] == 1
    assert {f.name: sha256(f) for f in source_dir.iterdir()} == before


def test_lessons_only_reopened_here_do_not_block_the_import(real_db, tmp_path):
    """The user's case (2026-11-10): after the import, lessons the source has completed were opened
    again - strict progress mode then shows 0 %. Replacing loses nothing, so --apply goes ahead."""
    import shutil
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    with database.get_connection() as conn:
        done = [r[0] for r in conn.execute("SELECT id FROM videos WHERE playlist_id = 70 AND is_completed = 1 "
                                           "ORDER BY sort_order LIMIT 2")]
        conn.execute("UPDATE videos SET progress_pct = 0, last_position_ms = 0, is_completed = 0, "
                     "last_watched = CURRENT_TIMESTAMP WHERE id = ?", (done[0],))   # reopened, strict mode
        conn.execute("UPDATE videos SET last_watched = CURRENT_TIMESTAMP WHERE id = ?", (done[1],))
    database.checkpoint_wal()
    shutil.copy2(config.DB_PATH, library / "data" / "study_player.db")
    rehearsal = run_import(library)
    report = rehearsal.stdout[rehearsal.stdout.index("-- The library already"):rehearsal.stdout.index("-- Snapshots")]
    print(report)
    assert report.count(f"but the source has it at least as far: [{BIG}]") == 2
    assert "(here 0 %, source completed)" in report and "(here completed, source completed)" in report
    assert "NEWER THAN THE SOURCE" not in report
    assert "Nothing in it is newer than the source: replacing it loses nothing." in report
    applied = run_import(library, "--apply", "--replace-existing")
    assert applied.returncode == 0, applied.stderr
    with open_read_only(library / "data" / "study_player.db") as c:
        assert c.execute("SELECT is_completed FROM videos WHERE id = ?", (done[0],)).fetchone()[0] == 1


def test_notes_newest_first_for_bookmarks_by_time_for_exports(real_db):
    """The drawer lists the note written last first; exports keep the order of the video.
    The copy has a lesson with three notes written within the same second."""
    with database.get_connection() as conn:
        vid = conn.execute("SELECT video_id FROM notes GROUP BY video_id, created_at "
                           "HAVING COUNT(*) >= 3 LIMIT 1").fetchone()[0]
    by_time = database.get_notes(vid)
    newest = database.get_notes(vid, newest_first=True)
    print("by time:", [(n["id"], n["timestamp_ms"]) for n in by_time],
          "newest first:", [(n["id"], n["created_at"]) for n in newest])
    assert [n["timestamp_ms"] for n in by_time] == sorted(n["timestamp_ms"] for n in by_time)
    assert [n["id"] for n in newest] == sorted((n["id"] for n in newest), reverse=True)   # same second: id
    later = database.add_note(vid, 0, "written last, at the start of the video")
    assert database.get_notes(vid, newest_first=True)[0]["id"] == later
    assert database.get_notes(vid)[0]["id"] == later            # timestamp 0 sorts first by time too


def test_import_protects_extra_notebooks_the_source_does_not_have(real_db, tmp_path):
    """Windows-era copies have only the "Course Overview" notebook; an import must not drop the
    extra notebooks made on this computer without being told to (they stay in the backup)."""
    import shutil
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    shutil.copy2(REAL_SOURCE, library / "data" / "study_player.db")   # = the source, plus notebooks:
    with closing(sqlite3.connect(library / "data" / "study_player.db")) as c, c:    # commit, then close
        c.execute("CREATE TABLE extra_notebooks (id INTEGER PRIMARY KEY AUTOINCREMENT, playlist_id INTEGER NOT NULL, "
                  "title TEXT NOT NULL, note_text TEXT NOT NULL DEFAULT '', position INTEGER NOT NULL DEFAULT 0, "
                  "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("INSERT INTO extra_notebooks (playlist_id, title, note_text, position) "
                  "VALUES (70, 'Ideas', 'Compare the two eyepieces on a clear night', 1), (70, 'Empty', '', 2)")
    rehearsal = run_import(library)
    print(rehearsal.stdout[rehearsal.stdout.index("-- The library already"):rehearsal.stdout.index("-- Snapshots")])
    assert f"- notebook the source does not have: '{BIG}' / 'Ideas'" in rehearsal.stdout
    assert "'Empty'" not in rehearsal.stdout
    refused = run_import(library, "--apply", "--replace-existing")
    assert refused.returncode != 0 and "--replace-newer-work" in refused.stderr


# --- Audit of 2026-12-07 (a review made on Windows; each test fails on the code before it) ---------

def test_settings_that_are_no_number_fall_back_to_the_default(real_db):
    """A restored or hand-edited database may hold anything in a setting. Text that is no number
    used to stop the progress code (ValueError on every progress save during playback), and
    "inf" stopped the Settings dialog (OverflowError)."""
    vid = database.get_videos(70)[0]["id"]
    for bad in ("not-a-number", "nan", "inf", "-inf", ""):
        database.set_setting("auto_complete_threshold", bad)
        database.set_setting("skip_seconds", bad)
        assert database.get_float_setting("auto_complete_threshold", 90.0) == 90.0
        assert database.get_int_setting("skip_seconds", 10) == 10
        database.recalculate_all_progress()
        database.update_video_progress(vid, 1000, 2000)
    database.set_setting("auto_complete_threshold", "85")
    assert database.get_float_setting("auto_complete_threshold", 90.0) == 85.0


def test_wiki_markdown_course_export_gives_lessons_with_the_same_title_their_own_files(tmp_path):
    """The lesson title is the file name, so "Introduction" in every section folder is common. All
    of them wrote "Introduction_Notes.md": each lesson overwrote the one before. Windows and macOS
    compare file names without case; '#' in a wiki link means a heading."""
    database.initialize()
    pid = database.create_playlist("Same Titles")
    names = ["Section 1/Introduction.mp4", "Section 2/Introduction.mp4", "Section 3/introduction.mp4",
             "Section 4/Introduction (2).mp4", "Section 5/Part #2 [draft].mp4"]
    files = []
    for name in names:
        f = tmp_path / "course" / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")
        files.append(str(f))
    database.add_videos_to_playlist(pid, files)
    lessons = database.get_videos(pid)
    for i, v in enumerate(lessons):
        database.add_note(v["id"], 1000 * i, f"note of lesson {i + 1} ({v['title']})")
    out = Path(database.export_course_notes_to_wiki_markdown(pid, str(tmp_path / "export")))
    notes_files = sorted(p.name for p in out.glob("*_Notes.md"))
    print("files:", notes_files)
    assert len({n.casefold() for n in notes_files}) == len(lessons)
    text = "\n".join(p.read_text(encoding="utf-8") for p in out.glob("*_Notes.md"))
    for i in range(len(lessons)):
        assert f"note of lesson {i + 1} " in text
    index = next(out.glob("00_*_Index.md")).read_text(encoding="utf-8")
    links = re.findall(r"\[\[([^|\]]+)\|", index)
    assert sorted(f"{link}.md" for link in links) == notes_files
    assert not any(c in link for link in links for c in "#^[]|")


def test_network_picture_paths_are_never_opened(real_db, monkeypatch):
    """On Windows, opening \\\\server\\share\\x.png contacts that server and offers the user's
    Windows sign-in. A note or notebook from a crafted backup could point there; such a path is
    not opened (a picture of the same name in the library is still found), unless it lies inside
    the library itself (a library folder on a network drive)."""
    for ref, network in [(r"\\attacker\share\slide.png", True), ("//attacker/share/slide.png", True),
                         ("file://attacker/share/slide.png", True), ("file:////attacker/share/slide.png", True),
                         (r"\\?\UNC\attacker\share\slide.png", True),
                         ("file:///C:/Users/me/slide.png", False), (r"C:\Users\me\slide.png", False),
                         ("/home/me/slide.png", False), ("slide.png", False)]:
        assert database.is_network_path(ref) is network, ref
    (config.SNAPSHOT_DIR / "slide.png").write_bytes(b"\x89PNG fake")
    opened = []
    real_isfile = os.path.isfile
    monkeypatch.setattr(database.os.path, "isfile", lambda p: opened.append(str(p)) or real_isfile(p))
    for ref in ("//attacker/share/slide.png", r"\\attacker\share\slide.png", "file://attacker/share/slide.png"):
        assert database.resolve_snapshot_path(ref) == str((config.SNAPSHOT_DIR / "slide.png").resolve())
        md = database.localize_notebook_markdown(f"before ![Screenshot]({ref}) after")
        assert "attacker" not in md
    print("opened:", opened)
    assert not any("attacker" in p for p in opened)
    monkeypatch.setattr(database, "SNAPSHOT_DIR", Path("//nas/share/Library/data/snapshots"))
    assert database.picture_reference_allowed("//nas/share/Library/data/snapshots/a.png")
    assert not database.picture_reference_allowed("//nas/share/Library/data/snapshots/../../../other/a.png")
    assert not database.picture_reference_allowed("//attacker/share/Library/data/snapshots/a.png")


def _tiny_png(marker: bytes) -> bytes:
    """A valid 1x1 PNG carrying `marker` in a text chunk, so its bytes are recognisable."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"tEXt", b"marker\x00" + marker) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
            + chunk(b"IEND", b""))


def test_exports_never_read_pictures_outside_the_library(real_db, tmp_path):
    """Audit 2 (2026-12-07): a note or notebook from a restored backup could name any picture on
    this computer (C:/Users/<name>/Pictures/...), and the HTML, JSON and .odt exports embedded it.
    Only pictures inside the library are read now; a stored path elsewhere is still found by its
    file name in the library (the path of an old computer or of a moved library)."""
    import base64
    import course_document
    outside = tmp_path / "Pictures" / "private_holiday.png"
    outside.parent.mkdir()
    outside.write_bytes(_tiny_png(b"outside the library"))
    secret = base64.b64encode(outside.read_bytes()).decode("ascii")
    lesson = database.get_videos(70)[0]
    database.add_note(lesson["id"], 1000, "a note whose slide lies elsewhere", snapshot_path=str(outside))
    database.save_course_notebook(70, f"Overview\n\n![Screenshot]({outside.as_posix()})\n")

    assert database.resolve_snapshot_path(str(outside)) is None
    exports = {"lesson html": database.export_notes_to_html(lesson["id"]),
               "course html": database.export_course_study_guide_html(70),
               "course json": database.export_course_to_json(70)}
    for name, text in exports.items():
        assert text and secret not in text, name
    result = course_document.export_course_document(70, str(tmp_path / "course.odt"))
    with zipfile.ZipFile(result["path"]) as odt:
        embedded = [odt.read(n) for n in odt.namelist() if n.startswith("Pictures/")]
    print("odt:", result, "embedded pictures:", len(embedded))
    assert outside.read_bytes() not in embedded and result["slides_missing"] >= 2

    # Inside the library: found by its stored path, or by the file name of a path elsewhere
    inside = config.SNAPSHOT_DIR / "inside.png"
    inside.write_bytes(_tiny_png(b"inside"))
    assert database.resolve_snapshot_path(str(inside)) == str(inside.resolve())
    same_name = config.SNAPSHOT_DIR / outside.name
    same_name.write_bytes(_tiny_png(b"the library's own copy"))
    assert database.resolve_snapshot_path(str(outside)) == str(same_name.resolve())
    assert base64.b64encode(same_name.read_bytes()).decode("ascii") in database.export_course_to_json(70)


def test_restore_refuses_a_backup_the_disk_has_no_room_for(real_db, tmp_path, monkeypatch):
    """The database used to be replaced first and the pictures copied afterwards: a full disk in
    between left a half-done restore that was reported as failed. Now everything that will be
    written must fit before anything is replaced, and the Settings dialog says why."""
    import collections
    import shutil
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        zf.writestr("data/snapshots/big.png", b"\x89PNG" + b"\0" * (4 << 20))
    before = counts()
    real_disk_usage = shutil.disk_usage
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(database.shutil, "disk_usage",
                        lambda p: usage(1 << 40, 0, config.DB_PATH.stat().st_size + (65 << 20)))
    assert database.restore_from_backup_file(str(archive)) is False
    print("refused:", database.last_restore_problem)
    assert "disk space" in database.last_restore_problem
    assert counts() == before and not (config.SNAPSHOT_DIR / "big.png").exists()
    monkeypatch.setattr(database.shutil, "disk_usage", real_disk_usage)
    assert database.restore_from_backup_file(str(archive))
    assert database.last_restore_problem == "" and (config.SNAPSHOT_DIR / "big.png").is_file()


def test_restore_keeps_the_database_when_one_picture_is_damaged(real_db, tmp_path):
    """A picture with a broken checksum stopped the restore after the database had been replaced
    (reported as failed, "your current data was not changed"). It is skipped now, and no
    half-written file is left."""
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        zf.writestr("data/snapshots/damaged.png", b"\x89PNG" + b"D" * 4000)
        zf.writestr("data/snapshots/fine.png", b"\x89PNG fine")
    raw = bytearray(archive.read_bytes())
    at = raw.index(b"D" * 4000)
    raw[at + 2000] ^= 0xFF                                  # the stored bytes no longer match the CRC
    archive.write_bytes(bytes(raw))
    database.add_note(database.get_videos(70)[0]["id"], 0, "written after the backup")
    assert database.restore_from_backup_file(str(archive))
    assert sorted(p.name for p in config.SNAPSHOT_DIR.iterdir()) == ["fine.png"]
    assert counts() == source_counts()                      # the backup's database is in place


def test_restore_skips_windows_device_names(real_db, tmp_path):
    """On Windows "NUL.png" is the null device and "COM1.png" a serial port, whatever the
    extension: such picture names are skipped (the player never makes them)."""
    for name, ok in [("CON.png", False), ("nul.png", False), ("COM1.jpg", False), ("LPT9.png", False),
                     ("con .png", False), ("aux.tar.png", False), ("CONSOLE.png", True), ("icon.png", True)]:
        assert database._safe_snapshot_name(name) is ok, name
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(config.DB_PATH, "data/study_player.db")
        for name in ("NUL.png", "COM1.png", "fine.png"):
            zf.writestr(f"data/snapshots/{name}", b"\x89PNG fake")
    assert database.restore_from_backup_file(str(archive))
    assert sorted(p.name for p in config.SNAPSHOT_DIR.iterdir()) == ["fine.png"]


def test_a_backup_with_a_virtual_table_is_refused_before_it_is_read(real_db, tmp_path, monkeypatch):
    """The schema is checked before the integrity check reads the tables, virtual tables are
    refused like triggers and views, and schema SQL may only use harmless functions
    (trusted_schema off, SQLite's advice for files from elsewhere)."""
    with database.get_connection() as conn:
        assert conn.execute("PRAGMA trusted_schema").fetchone()[0] == 0
    read = []
    monkeypatch.setattr(database, "_quick_check", lambda p: read.append(p) or ["ok"])
    for sql in ("CREATE VIRTUAL TABLE planted USING fts5(x);",
                "CREATE TRIGGER wipe AFTER UPDATE ON videos BEGIN DELETE FROM notes; END;"):
        crafted = _crafted_backup(tmp_path, sql)
        ok, why = database._is_valid_study_db(crafted)
        print(why)
        assert not ok and ("virtual table" in why or "trigger" in why)
        crafted.unlink()
    assert read == []
    assert database._is_valid_study_db(config.DB_PATH) == (True, "ok") and read == [config.DB_PATH]


def test_library_moves_and_tools_read_databases_with_trusted_schema_off(real_db):
    """Audit 2 (2026-12-07): rule 6 says every connection runs with trusted_schema off, but the
    library move (which also counts a library found in a folder the user picks), the safety-copy
    tool and the Windows import opened theirs without it."""
    import sys
    import library_location
    tools = str(PROJECT_DIR / "tools")
    sys.path.insert(0, tools)
    try:
        import migrate_windows_data
        import safeguard_library
    finally:
        sys.path.remove(tools)
    conns = [library_location._connect(str(config.DB_PATH)),
             safeguard_library._connect_read_only(config.DB_PATH),
             migrate_windows_data._read_copy(config.DB_PATH)]
    try:
        assert [c.execute("PRAGMA trusted_schema").fetchone()[0] for c in conns] == [0, 0, 0]
        assert conns[2].execute("SELECT COUNT(*) FROM videos").fetchone()[0] == source_counts()["videos"]
    finally:
        for c in conns:
            c.close()


def test_file_names_from_titles_end_without_a_dot(tmp_path):
    """Windows drops a trailing dot or space from a file name: a title cut at the length limit
    must not end in one (the name written and the name linked would differ)."""
    name = database.safe_filename("a" * 119 + ". and more", max_len=120)
    assert name == "a" * 119
    assert database.safe_filename(" .hidden. ") == "hidden"
    assert database.safe_filename("...") == "untitled"


def test_flashcards_without_tags_carry_the_players_name(real_db, tmp_path):
    vid = database.get_videos(70)[0]["id"]
    database.add_note(vid, 0, "a card without tags")
    tsv = database.export_notes_to_flashcards_tsv(vid)
    row = next(line for line in tsv.splitlines() if "a card without tags" in line)
    assert row.split("\t")[2] == "study-media-player"


def test_progress_preview_counts_what_the_recalculation_changes(real_db):
    """Settings asks before new progress rules lower progress or clear completed marks; its numbers
    come from preview_progress_recalculation(), which must change nothing and count exactly what
    recalculate_all_progress() then changes."""
    lessons = [v for v in database.get_videos(70) if (v["duration_ms"] or 0) > 0]
    states = [(1, 100.0, 0.0), (0, 50.0, 0.5), (1, 95.0, 0.95), (0, 30.0, 0.8), (1, 92.0, 0.6)]
    assert len(lessons) >= len(states)
    with database.get_connection() as conn:       # completed and opened again, half watched, ...
        for v, (done, pct, share) in zip(lessons, states):
            conn.execute("UPDATE videos SET is_completed = ?, progress_pct = ?, last_position_ms = ? "
                         "WHERE id = ?", (done, pct, int(v["duration_ms"] * share), v["id"]))

    def snapshot():
        with database.get_connection() as conn:
            return {r[0]: (r[1], r[2]) for r in
                    conn.execute("SELECT id, progress_pct, is_completed FROM videos")}
    for strict, threshold in ((True, 90.0), (False, 97.0), (False, 50.0), (True, 99.0), (False, 90.0)):
        before = snapshot()
        preview = database.preview_progress_recalculation(strict, threshold)
        assert snapshot() == before
        database.recalculate_all_progress(strict, threshold)
        after = snapshot()
        counted = {"progress_lower": sum(1 for k in before if after[k][0] < before[k][0]),
                   "completion_lost": sum(1 for k in before if before[k][1] and not after[k][1]),
                   "completion_added": sum(1 for k in before if after[k][1] and not before[k][1])}
        print(strict, threshold, preview)
        assert preview == counted, (strict, threshold)
        assert database.preview_progress_recalculation(strict, threshold) == dict.fromkeys(counted, 0)


def test_searches_ignore_case_in_every_language(tmp_path):
    """SQLite's LIKE ignores the case of A-Z only: "ödev" found no "Ödevler", "izmir" no
    "İzmir", and % or _ in a search matched anything (found in the audit of 2026-12-11)."""
    database.initialize()
    pid = database.create_playlist("Search")
    titles = ["Ödevler ve Çözümler", "İzmir Gezisi", "IRMAK kıyısı", "Plain lesson", "Rate 50% off", "file_name"]
    with database.get_connection() as conn:
        for i, t in enumerate(titles):
            conn.execute("INSERT INTO videos (playlist_id, title, file_path, file_name) VALUES (?, ?, ?, ?)",
                         (pid, t, str(tmp_path / f"{i}.mp4"), f"{i}.mp4"))
    found = lambda q: sorted(v["title"] for v in database.get_videos(pid, search_query=q))
    assert found("ödev") == found("ÖDEV") == ["Ödevler ve Çözümler"]
    assert found("çözüm") == ["Ödevler ve Çözümler"]
    assert found("izmir") == found("İZMİR") == found("Izmir") == ["İzmir Gezisi"]
    assert found("ırmak") == found("irmak") == ["IRMAK kıyısı"]
    assert found("50%") == ["Rate 50% off"] and found("_") == ["file_name"]
    vid = database.get_videos(pid, search_query="plain")[0]["id"]
    database.add_note(vid, 1000, "Şişli DİKKAT: önemli", tags="#Önemli")
    assert len(database.search_notes(query="şişli")) == len(database.search_notes(query="dikkat")) == 1
    assert len(database.search_notes(query="#önemli")) == 1 and len(database.search_notes(tag="ÖNEMLİ")) == 1
    assert database.search_notes(query="%") == []


def test_course_names_already_used(tmp_path):
    """Names are compared like the searches compare text (case, Turkish I); folder names are
    numbered instead of making two courses of one name."""
    database.initialize()
    first = database.create_playlist("İzmir Notes")
    assert database.course_title_in_use("izmir notes") and database.course_title_in_use(" IZMIR NOTES ")
    assert not database.course_title_in_use("izmir notes", except_id=first)
    assert not database.course_title_in_use("Izmir")
    assert database.free_course_title("Week 1") == "Week 1"
    ids = [database.create_playlist("Week 1", str(tmp_path / x / "Week 1"), unique_title=True) for x in "abc"]
    assert [database.get_playlist(i)["title"] for i in ids] == ["Week 1", "Week 1 (2)", "Week 1 (3)"]
    database.create_playlist("Week 1", unique_title=False)           # typed and confirmed: kept
    assert [p["title"] for p in database.get_all_playlists()].count("Week 1") == 2


def test_export_zip_is_checked_before_it_gets_its_name(real_db, tmp_path, monkeypatch):
    """Backup Now checks the backup it writes; Export (.zip) did not: an archive damaged while it
    was written (full disk, USB stick pulled out, bad sector) got the chosen name as if it were
    good. Simulated here by one changed byte inside the packed database."""
    target = tmp_path / "export.zip"
    real_close = zipfile.ZipFile.close

    def damaging_close(self):
        writing, name = self.mode == "w" and self.fp is not None, self.filename   # __del__ closes again
        real_close(self)
        if writing:
            with zipfile.ZipFile(name) as zf:
                start = zf.getinfo("data/study_player.db").header_offset + 30 + len("data/study_player.db")
            with open(name, "r+b") as f:
                f.seek(start + 200)
                b = f.read(1)
                f.seek(start + 200)
                f.write(bytes([b[0] ^ 0xFF]))

    monkeypatch.setattr(zipfile.ZipFile, "close", damaging_close)
    assert database.export_backup_zip(str(target)) is False
    assert not target.exists() and not list(tmp_path.glob(".*"))
    monkeypatch.setattr(zipfile.ZipFile, "close", real_close)
    monkeypatch.setattr(database, "_quick_check", lambda path: ["*** in database main ***"])
    assert database.export_backup_zip(str(target)) is False and not target.exists()
    monkeypatch.undo()
    assert database.export_backup_zip(str(target)) is True
    with zipfile.ZipFile(target) as zf:
        assert zf.testzip() is None
        assert len(zf.namelist()) == 1 + sum(1 for f in config.SNAPSHOT_DIR.iterdir() if f.is_file())


def test_undo_completed_sticks(real_db):
    """"Undo Completed" left the percentage at 100 %, so in the default progress mode the next
    progress save (a few seconds of watching) marked the lesson completed again."""
    database.set_setting("strict_progress_mode", "false")
    v = next(x for x in database.get_videos(70) if (x["duration_ms"] or 0) > 0)
    dur = v["duration_ms"]
    database.update_video_progress(v["id"], dur // 10, dur)          # watched a tenth
    database.mark_video_completed(v["id"], True)
    assert database.get_video_by_id(v["id"])["progress_pct"] == 100.0
    database.mark_video_completed(v["id"], False)
    after = database.get_video_by_id(v["id"])
    assert after["is_completed"] == 0 and after["progress_pct"] <= 10.1
    database.update_video_progress(v["id"], dur // 5, dur)           # watches on a little
    again = database.get_video_by_id(v["id"])
    assert again["is_completed"] == 0 and 19.0 < again["progress_pct"] < 21.0


def test_a_removed_lesson_stays_out_of_its_course(tmp_path):
    """Remove from Course deleted the lesson, but opening the course read its folder again
    (sync_playlist_from_folder) and added the file back at the end of the list. It now stays out,
    also after the course folder was moved; adding the file by hand brings it back."""
    database.initialize()
    folder = tmp_path / "Course"
    folder.mkdir()
    for name in ("01 intro.mp4", "02 basics.mp4", "03 extra.mp4"):
        (folder / name).write_bytes(b"x")
    pid = database.create_playlist("Course", str(folder))
    assert database.sync_playlist_from_folder(pid)[0] == 3
    extra = next(v for v in database.get_videos(pid) if v["file_name"] == "03 extra.mp4")
    database.delete_video_from_playlist(extra["id"])

    def names():
        return [v["file_name"] for v in database.get_videos(pid)]
    assert database.sync_playlist_from_folder(pid)[0] == 0          # the course is opened again
    assert names() == ["01 intro.mp4", "02 basics.mp4"]

    moved = tmp_path / "Other drive" / "Course"                     # the course folder moved
    moved.parent.mkdir()
    folder.rename(moved)
    database.relocate_playlist(pid, str(moved))
    assert database.sync_playlist_from_folder(pid)[0] == 0
    assert names() == ["01 intro.mp4", "02 basics.mp4"]

    (moved / "04 new.mp4").write_bytes(b"x")                        # a new file still comes in
    assert database.sync_playlist_from_folder(pid)[0] == 1
    assert database.add_videos_to_playlist(pid, [str(moved / "03 extra.mp4")]) == 1   # by hand
    assert database.sync_playlist_from_folder(pid)[0] == 0
    assert sorted(names()) == ["01 intro.mp4", "02 basics.mp4", "03 extra.mp4", "04 new.mp4"]
    database.delete_video_from_playlist(next(v["id"] for v in database.get_videos(pid)
                                             if v["file_name"] == "03 extra.mp4"))
    database.sync_playlist_from_folder(pid)
    assert "03 extra.mp4" not in names()                            # removed again: out again


def test_continue_skips_a_lesson_whose_file_is_missing(tmp_path):
    """After a lesson watched to the end, the start screen offers the next lesson; it offered the
    next one even when its file was missing ("not on this computer") while the one after it was
    there. Now the next lesson whose file exists, as Next and autoplay choose."""
    database.initialize()
    folder = tmp_path / "Course"
    folder.mkdir()
    for name in ("01.mp4", "02.mp4", "03.mp4"):
        (folder / name).write_bytes(b"x")
    pid = database.create_playlist("Course", str(folder))
    database.sync_playlist_from_folder(pid)
    first, second, third = database.get_videos(pid)
    (folder / "02.mp4").unlink()                                  # its file is gone
    database.update_video_progress(first["id"], 60_000, 60_000)   # the first watched to the end
    nxt = database.get_continue_lesson(pid)
    assert nxt["id"] == third["id"] and nxt["continue_reason"] == "next"
    (folder / "03.mp4").unlink()                                  # nothing playable follows
    assert database.get_continue_lesson(pid)["id"] == second["id"]
