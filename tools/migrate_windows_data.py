#!/usr/bin/env python3
"""Import a Study Media Player database created on Windows into this (Linux/macOS) install.

What it does
  1. Validates the source database (integrity + required tables). The source is never modified.
  2. Copies it into the user data directory (an existing non-empty library requires
     --replace-existing and is backed up first).
  3. Copies slide snapshots from one or more folders (newest copy wins, existing files are kept).
  4. Re-links lesson files: Windows paths are translated with --map rules, otherwise found by
     file name under --search folders (only unique matches are used).
  5. Re-points note screenshots and course-notebook images to the local snapshot folder.

Before anything is replaced, the library already on this computer is compared with the source:
notes, watched lessons, notebooks and courses that are newer there than the source's last
activity are listed, and --apply refuses to replace them unless --replace-newer-work is given.

By default this is a REHEARSAL: everything runs against a temporary copy and the report shows
exactly what --apply would do.

Example (copy the Windows data folder %APPDATA%\\StudyMediaPlayer\\data to a USB stick first)
  python3 tools/migrate_windows_data.py --source /media/me/USB/data/study_player.db \\
      --map 'E:\\Courses\\Statistics=/media/me/Drive/Courses/Statistics'
  python3 tools/migrate_windows_data.py --source ... --map '...' --apply
"""
import argparse
import contextlib
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True,
                    help=r"study_player.db copied from the Windows computer (there: "
                         r"%%APPDATA%%\StudyMediaPlayer\data\study_player.db)")
    ap.add_argument("--snapshots", action="append", default=None,
                    help="Folder with snapshot images (repeatable). Default: the snapshots folder "
                         "next to the source database, if there is one")
    ap.add_argument("--map", action="append", default=[], metavar="WINDOWS_PREFIX=LOCAL_DIR",
                    help=r"Path translation, e.g. 'E:\Courses\Statistics=/media/me/Drive/Courses/Statistics' (repeatable)")
    ap.add_argument("--search", action="append", default=None,
                    help="Folder searched by file name for lessons not covered by --map (repeatable)")
    ap.add_argument("--apply", action="store_true", help="Perform the import (default: rehearsal only)")
    ap.add_argument("--replace-existing", action="store_true",
                    help="Allow replacing a non-empty library in the user data directory (it is backed up first)")
    ap.add_argument("--replace-newer-work", action="store_true",
                    help="Also replace a library that has notes or progress newer than the source "
                         "(they stay in the backup)")
    args = ap.parse_args(argv)
    if args.snapshots is None:
        beside = Path(args.source).expanduser().parent / "snapshots"
        args.snapshots = [str(beside)] if beside.is_dir() else []
    if args.search is None:
        args.search = []
    return args


def parse_maps(rules):
    maps = []
    for rule in rules:
        if "=" not in rule:
            raise SystemExit(f"--map needs WINDOWS_PREFIX=LOCAL_DIR, got: {rule!r}")
        win, local = rule.split("=", 1)
        maps.append((win.replace("\\", "/").rstrip("/").lower(), local.rstrip("/")))
    # longest prefix first
    return sorted(maps, key=lambda m: len(m[0]), reverse=True)


def translate(path, maps):
    norm = (path or "").replace("\\", "/")
    for win_prefix, local in maps:
        if norm.lower() == win_prefix or norm.lower().startswith(win_prefix + "/"):
            rest = norm[len(win_prefix):].lstrip("/")
            return os.path.join(local, *rest.split("/")) if rest else local
    return None


def stage_copy(src, dest) -> Path:
    """Copies a database and its write-ahead log (-wal), if one exists: changes the other
    computer had not yet merged into the main file live only there. The source is not opened,
    so not even SQLite's helper files appear next to it."""
    shutil.copy2(src, dest)
    wal = Path(str(src) + "-wal")
    if wal.is_file() and wal.stat().st_size > 0:
        shutil.copy2(wal, str(dest) + "-wal")
    return Path(dest)


def _read_copy(path, in_place: bool = True) -> sqlite3.Connection:
    """In-memory copy of a database (consistent even while its WAL is in use; nothing is written).
    in_place=False reads a staged copy instead, for files that must stay untouched."""
    if not in_place:
        with tempfile.TemporaryDirectory() as tmp:
            return _read_copy(stage_copy(path, Path(tmp) / "source.db"))
    src = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    mem = sqlite3.connect(":memory:")
    try:
        src.backup(mem)
    finally:
        src.close()
    # The copy's schema comes from another installation: SQL stored in it may only use harmless
    # functions, as in the player (database._open)
    mem.execute("PRAGMA trusted_schema = OFF")
    mem.row_factory = sqlite3.Row
    return mem


def _file_name(path) -> str:
    return re.split(r"[\\/]", path or "")[-1].lower()


def _state(lesson) -> str:
    return "completed" if lesson["is_completed"] else f"{lesson['progress_pct'] or 0:.0f} %"


def newer_work(current_db, source_db) -> dict:
    """What the library on this computer holds that is newer than the source's last activity:
    notes whose text the source does not have, lessons watched, notebooks edited, and courses
    the source does not have. Both databases are only read."""
    cur, src = _read_copy(current_db), _read_copy(source_db, in_place=False)
    try:
        def one(conn, sql):
            row = conn.execute(sql).fetchone()
            return row[0] if row else None
        since = max(filter(None, [
            one(src, "SELECT MAX(last_watched) FROM videos"),
            one(src, "SELECT MAX(COALESCE(updated_at, created_at)) FROM notes"),
            one(src, "SELECT MAX(updated_at) FROM course_notes")]), default="")
        live_lesson = "video_id IN (SELECT v.id FROM videos v JOIN playlists p ON p.id = v.playlist_id)"
        src_texts = {r[0].strip() for r in src.execute("SELECT note_text FROM notes")}
        notes = [dict(r) for r in cur.execute(
            f"SELECT n.note_text, COALESCE(n.updated_at, n.created_at) AS changed, v.title AS lesson "
            f"FROM notes n JOIN videos v ON v.id = n.video_id WHERE n.{live_lesson} "
            f"AND COALESCE(n.updated_at, n.created_at) > ? ORDER BY changed", (since,))
            if r["note_text"].strip() not in src_texts]
        # Lessons opened here since then. Only those AHEAD of the source (completed here but not
        # there, or further along) are lost by an import; the rest are listed as covered.
        src_lessons = {}
        for r in src.execute("SELECT p.title AS course, v.title, v.file_path, v.progress_pct, v.is_completed "
                             "FROM videos v JOIN playlists p ON p.id = v.playlist_id"):
            src_lessons.setdefault((r["course"], _file_name(r["file_path"])), dict(r))
            src_lessons.setdefault((r["course"], "title:" + r["title"]), dict(r))
        lessons = []
        for r in cur.execute("SELECT p.title AS course, v.title AS lesson, v.file_path, v.progress_pct, "
                             "v.is_completed, v.last_watched FROM videos v JOIN playlists p ON p.id = v.playlist_id "
                             "WHERE v.last_watched > ? ORDER BY v.last_watched", (since,)):
            there = src_lessons.get((r["course"], _file_name(r["file_path"]))) or \
                src_lessons.get((r["course"], "title:" + r["lesson"]))
            ahead = there is None or (r["is_completed"] and not there["is_completed"]) or \
                (r["progress_pct"] or 0) > (there["progress_pct"] or 0) + 1
            lessons.append(dict(r, source=there, ahead=bool(ahead)))
        src_books = {r[0]: r[1] for r in src.execute(
            "SELECT p.title, c.note_text FROM course_notes c JOIN playlists p ON p.id = c.playlist_id")}
        notebooks = [r["title"] for r in cur.execute(
            "SELECT p.title, c.note_text FROM course_notes c JOIN playlists p ON p.id = c.playlist_id "
            "WHERE c.updated_at > ?", (since,)) if src_books.get(r["title"]) != r["note_text"]]
        src_titles = {r[0] for r in src.execute("SELECT title FROM playlists")}
        courses = [r["title"] for r in cur.execute("SELECT title FROM playlists") if r["title"] not in src_titles]
        # Extra notebooks (added 2026-11-21): a Windows-era source has none, so an import would
        # drop every one that holds text unless the source has it word for word
        extra_sql = ("SELECT p.title AS course, e.title, e.note_text FROM extra_notebooks e "
                     "JOIN playlists p ON p.id = e.playlist_id WHERE TRIM(e.note_text) <> ''")
        has = lambda conn: conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                        "AND name = 'extra_notebooks'").fetchone() is not None
        src_extra = {tuple(r) for r in src.execute(extra_sql)} if has(src) else set()
        extra = [f"{r['course']}' / '{r['title']}" for r in cur.execute(extra_sql)
                 if tuple(r) not in src_extra] if has(cur) else []
        ahead = [v for v in lessons if v["ahead"]]
        return {"since": since, "notes": notes, "lessons": ahead, "covered": [v for v in lessons if not v["ahead"]],
                "notebooks": notebooks, "extra_notebooks": extra, "courses": courses,
                "any": bool(notes or ahead or notebooks or extra or courses)}
    finally:
        cur.close()
        src.close()


def report_newer_work(current_db, source_db) -> dict:
    print(f"\n-- The library already on this computer: {current_db}")
    if not Path(current_db).is_file():
        print("   (none yet)")
        return {"any": False}
    try:
        w = newer_work(current_db, source_db)
    except sqlite3.Error as e:   # e.g. a damaged source; it is validated (and rejected) below
        print(f"   could not compare: {e}")
        return {"any": False}
    print(f"   newest activity in the source: {w['since'] or '(none)'}")
    for v in w["covered"]:
        print(f"   - opened here {v['last_watched']}, but the source has it at least as far: [{v['course']}] "
              f"'{v['lesson']}' (here {_state(v)}, source {_state(v['source'])})")
    if not w["any"]:
        print("   Nothing in it is newer than the source: replacing it loses nothing.")
        return w
    print("   NEWER THAN THE SOURCE (an import replaces these; they stay in the pre-import backup):")
    for n in w["notes"]:
        print(f"   - note ({n['changed']}) on '{n['lesson']}': {n['note_text'][:60]!r}")
    for v in w["lessons"]:
        there = f"source {_state(v['source'])}" if v["source"] else "not in the source"
        print(f"   - lesson watched {v['last_watched']}: [{v['course']}] '{v['lesson']}' "
              f"(here {_state(v)}, {there})")
    for t in w["notebooks"]:
        print(f"   - course notebook edited: '{t}'")
    for t in w.get("extra_notebooks", []):
        print(f"   - notebook the source does not have: '{t}'")
    for t in w["courses"]:
        print(f"   - course not in the source: '{t}'")
    return w


def main(argv=None):
    args = parse_args(argv)
    maps = parse_maps(args.map)
    user_env = dict(os.environ)    # before a rehearsal points the data folder elsewhere

    rehearsal_dir = None
    if not args.apply:
        rehearsal_dir = tempfile.mkdtemp(prefix="smp_migration_rehearsal_")
        os.environ["STUDY_PLAYER_DATA_DIR"] = rehearsal_dir
    sys.path.insert(0, str(PROJECT_DIR))
    import config
    if config.LOCATION.state == "missing" or config.LOCATION.move_to is not None:
        raise SystemExit("The player's library folder is not ready (" + (config.LOCATION.problem or
                         "a move is waiting") + "). Start the player once first.")
    config.set_library_root(config.LIBRARY_ROOT)
    import database

    if not rehearsal_dir:
        # --apply rewrites the live library (and its WAL files): never while the player has it
        # open, and the player must not start until the import is done.
        import atexit
        from single_instance import InstanceGuard
        guard = InstanceGuard(Path(config.DB_PATH).parent.parent)
        if not guard.acquire(serve=False):
            raise SystemExit(f"Study Media Player is running (process {guard.owner_pid()}). "
                             "Close it, then run the import again.")
        atexit.register(guard.release)

    mode = "REHEARSAL (nothing is changed - add --apply to import)" if rehearsal_dir else "APPLY"
    print(f"== Study Media Player: Windows data import [{mode}]")
    print(f"   source database : {args.source}")
    print(f"   target database : {config.DB_PATH}")

    src = Path(args.source)
    if not src.is_file():
        raise SystemExit(f"Source database not found: {src}")
    current_db = config.user_data_root(user_env) / "data" / "study_player.db"
    work = report_newer_work(current_db, src)
    if work["any"] and not rehearsal_dir and not args.replace_newer_work:
        raise SystemExit("\nNothing was changed: the library on this computer has the newer work listed "
                         "above. Re-run with --replace-newer-work to replace it anyway.")
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "source_copy.db"
        stage_copy(src, staged)            # all reads happen on a copy
        ok, why = database._is_valid_study_db(staged)
        if not ok:
            raise SystemExit(f"Source database rejected: {why}")

        target = Path(config.DB_PATH)
        if target.exists():
            with database._open(target) as conn:
                n_existing = conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0] \
                    if conn.execute("SELECT name FROM sqlite_master WHERE name='playlists'").fetchone() else 0
            if n_existing and not args.replace_existing:
                raise SystemExit(f"The target library already contains {n_existing} course(s). "
                                 "Re-run with --replace-existing (it is backed up first) to replace it.")
            backup = database.create_automatic_backup(reason="pre_migration")
            print(f"   existing target backed up to: {backup or '(empty database, nothing to back up)'}")
            database.checkpoint_wal()
            for side in database._sidecars(target):
                side.unlink(missing_ok=True)

        with contextlib.closing(sqlite3.connect(str(staged))) as s_conn, \
                contextlib.closing(sqlite3.connect(str(target))) as t_conn:
            s_conn.backup(t_conn)

    status = database.initialize()
    if status.get("message"):
        print("   WARNING:", status["message"])

    # --- snapshots -----------------------------------------------------------
    newest = {}
    for folder in args.snapshots:
        if not Path(folder).is_dir():
            print(f"   (skipping missing snapshot folder: {folder})")
            continue
        for f in Path(folder).iterdir():
            if f.is_file() and f.suffix.lower() in config.IMAGE_EXTENSIONS:
                if f.name not in newest or f.stat().st_mtime > newest[f.name].stat().st_mtime:
                    newest[f.name] = f
    copied = kept = 0
    for name, f in sorted(newest.items()):
        dest = config.SNAPSHOT_DIR / name
        if dest.exists():
            kept += 1
            continue
        shutil.copy2(f, dest)
        copied += 1
    print(f"\n-- Snapshots: {copied} copied, {kept} already present (from {len(args.snapshots)} folder(s))")

    # --- lesson files --------------------------------------------------------
    by_name = {}
    for root in args.search:
        for f in database._scan_media_files(root):
            by_name.setdefault(os.path.basename(f).lower(), []).append(f)

    print("\n-- Courses")
    with database.get_connection() as conn:
        for pl in conn.execute("SELECT id, title, folder_path FROM playlists ORDER BY id").fetchall():
            rows = conn.execute("SELECT id, file_path FROM videos WHERE playlist_id = ?", (pl["id"],)).fetchall()
            relinked = ok_now = missing = 0
            parents = set()
            for r in rows:
                old = r["file_path"]
                if database._is_local_absolute(old) and os.path.isfile(old):
                    ok_now += 1
                    parents.add(os.path.dirname(old))
                    continue
                cand = translate(old, maps)
                if not (cand and os.path.isfile(cand)):
                    matches = by_name.get(database._basename(old).lower(), [])
                    cand = matches[0] if len(matches) == 1 else None
                if cand is None:
                    missing += 1
                    continue
                clash = conn.execute("SELECT id FROM videos WHERE playlist_id = ? AND file_path = ? AND id != ?",
                                     (pl["id"], cand, r["id"])).fetchone()
                if clash:
                    missing += 1
                    continue
                conn.execute("UPDATE videos SET file_path = ? WHERE id = ?", (cand, r["id"]))
                relinked += 1
                parents.add(os.path.dirname(cand))

            folder = translate(pl["folder_path"], maps) if pl["folder_path"] else None
            if not (folder and os.path.isdir(folder)):
                folder = None
                # Derive a folder only when it is unambiguous; a partial match must not
                # replace the course's real (not yet mapped) folder.
                if len(parents) == 1 and (not pl["folder_path"] or missing == 0):
                    folder = parents.pop()
            if folder:
                conn.execute("UPDATE playlists SET folder_path = ? WHERE id = ?", (folder, pl["id"]))
            print(f"   [{pl['id']}] {pl['title']}: {len(rows)} lessons | relinked {relinked} | "
                  f"already local {ok_now} | still missing {missing} | folder -> {folder or '(unchanged)'}")

    # --- note screenshots & notebooks ---------------------------------------
    fixed_snaps = unresolved = 0
    with database.get_connection() as conn:
        for n in conn.execute("SELECT id, snapshot_path FROM notes WHERE snapshot_path IS NOT NULL").fetchall():
            parts = [p.strip() for p in n["snapshot_path"].replace("\n", "||").split("||") if p.strip()]
            new_parts = []
            for p in parts:
                res = database.resolve_snapshot_path(p)
                new_parts.append(res or p)
                fixed_snaps += int(bool(res) and res != p)
                unresolved += int(not res)
            conn.execute("UPDATE notes SET snapshot_path = ? WHERE id = ?", ("||".join(new_parts), n["id"]))
        nb_fixed = 0
        for nb in conn.execute("SELECT playlist_id, note_text FROM course_notes").fetchall():
            localized = database.localize_notebook_markdown(nb["note_text"])
            if localized != nb["note_text"]:
                conn.execute("UPDATE course_notes SET note_text = ? WHERE playlist_id = ?", (localized, nb["playlist_id"]))
                nb_fixed += 1
        n_notes = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
        tag_fix = conn.execute("SELECT value FROM settings WHERE key = 'migration_tags_in_snapshot_v1'").fetchone()
    print(f"\n-- Notes: {n_notes} total | screenshot links re-pointed {fixed_snaps} | unresolved {unresolved} | "
          f"notes whose hashtags were recovered {tag_fix[0] if tag_fix else 0}")
    print(f"-- Course notebooks with re-pointed images: {nb_fixed}")

    if rehearsal_dir:
        shutil.rmtree(rehearsal_dir, ignore_errors=True)
        print("\nRehearsal finished - nothing was changed. Re-run with --apply to import.")
    else:
        print(f"\nImport finished. Library: {config.DB_PATH}")
        print("Lessons still missing can be re-linked later in the app: ⚙️ Manage → 📍 Relocate Folder...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
