#!/usr/bin/env python3
"""Makes verified, read-only safety copies of the Study Media Player library.

Every run writes one new dated folder into <destination>/StudyMediaPlayer-Safety/ for each
destination:

  library/data/study_player.db   courses, lessons, progress, notes, course notebooks, settings:
                                 a consistent copy made with SQLite's online backup API (safe
                                 while the player is running)
  library/data/snapshots/        every slide image, including the editor's originals/
  library/backups/               the player's own automatic backups (its history)
  readable/                      every note and notebook as Markdown, plus progress.csv:
                                 readable without the player (text editor, spreadsheet)
  old_data/                      other folders with old study data given with --extra
                                 (e.g. a library copied from another computer), when given
  MANIFEST.sha256                SHA-256 of every file; check with --check <copy> (any system)
                                 or sha256sum -c MANIFEST.sha256
  README.txt                     contents, counts and how to restore

Safety rules:
  * The library is only read. The database is opened read-only (SQLite may add its usual empty
    -wal/-shm helper files next to it, exactly as the player does).
  * A copy gets its final name only after it was verified: every file re-read and compared
    with its checksum, SQLite integrity check, counts equal to the library.
  * Finished copies are made read-only. Earlier copies are never changed or deleted.
  * A destination you name must already exist (an unplugged USB stick fails instead of filling
    the system disk); only ~/Documents/StudyMediaPlayer-Safety is created on its own.

Usage (on Windows: `py tools/safeguard_library.py ...`):
  python3 tools/safeguard_library.py
        -> ~/Documents/StudyMediaPlayer-Safety
  python3 tools/safeguard_library.py --dest /media/<user>/<USB stick>
        -> the same copy also onto a USB stick, external disk or cloud-synced folder
  python3 tools/safeguard_library.py --check <a safety copy folder>
        -> re-reads that copy and says whether every file is still unchanged

The library is found the way the player finds it (STUDY_PLAYER_DATA_DIR, the folder chosen in
the player, or the standard folder); --source names another one.
"""
import argparse
import csv
import hashlib
import io
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
SAFETY_FOLDER = "StudyMediaPlayer-Safety"
MANIFEST = "MANIFEST.sha256"
SKIP_NAMES = {"__pycache__"}                       # Python caches, never user data


class SafeguardError(Exception):
    pass


# --- locations ------------------------------------------------------------------------------

def default_library_root() -> Path:
    """The player's library folder: STUDY_PLAYER_DATA_DIR, the folder chosen in the player
    (library_location.json), or the standard folder - library_location.py, which uses only the
    standard library and has no side effects (the rest of the app is never imported)."""
    sys.path.insert(0, str(PROJECT_DIR))
    try:
        import library_location
    finally:
        sys.path.remove(str(PROJECT_DIR))
    return library_location.resolve().root


def default_destination() -> Path:
    docs = None
    if sys.platform.startswith("linux"):
        try:
            out = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=5)
            if out.returncode == 0 and out.stdout.strip():
                docs = Path(out.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    if docs is None or docs == Path.home() or not docs.is_dir():
        docs = Path.home() / "Documents" if (Path.home() / "Documents").is_dir() else Path.home()
    return docs


def _inside(path: Path, folder: Path) -> bool:
    path, folder = path.resolve(), folder.resolve()
    return path == folder or folder in path.parents


def check_destination(dest: Path, library_root: Path, create: bool) -> Path:
    """Returns <dest>/StudyMediaPlayer-Safety (created), or raises SafeguardError."""
    if create:
        dest.mkdir(parents=True, exist_ok=True)
    if not dest.is_dir():
        raise SafeguardError(f"{dest} does not exist (is the drive plugged in and mounted?)")
    if _inside(dest, library_root):
        raise SafeguardError(f"{dest} is inside the library folder itself; choose a place outside it")
    if _inside(dest, PROJECT_DIR):
        raise SafeguardError(f"{dest} is inside the project folder; deleting or cleaning the project "
                             "would take the copy with it")
    target = dest / SAFETY_FOLDER
    target.mkdir(exist_ok=True)
    if not os.access(target, os.W_OK | os.X_OK):
        raise SafeguardError(f"{target} cannot be written to")
    return target


def same_disk(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


# --- the database ---------------------------------------------------------------------------

def _read_only_uri(db) -> str:
    """SQLite address of `db` for reading only; the path is encoded, so a folder name with
    ? # or % in it cannot be misread."""
    return Path(db).resolve().as_uri() + "?mode=ro"


def _connect_read_only(db, **kwargs) -> sqlite3.Connection:
    """Opens `db` for reading, with trusted_schema off (SQL stored in the file's schema may only
    use harmless functions, as in the player)."""
    conn = sqlite3.connect(_read_only_uri(db), uri=True, **kwargs)
    try:
        conn.execute("PRAGMA trusted_schema = OFF")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def snapshot_database(src_db: Path, dst_db: Path):
    """Consistent copy of a (possibly open, WAL-mode) database, as one self-contained file."""
    try:
        src = _connect_read_only(src_db, timeout=30)
        src.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error as e:
        raise SafeguardError(f"the library database cannot be opened: {e}")
    try:
        dst = sqlite3.connect(str(dst_db))
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")
        finally:
            dst.close()
    finally:
        src.close()


def _scalar(conn, sql, default=0):
    try:
        row = conn.execute(sql).fetchone()
        return row[0] if row and row[0] is not None else default
    except sqlite3.Error:
        return default


def _basename(path: str) -> str:
    return re.split(r"[\\/]", path.strip())[-1]


def _has_table(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def database_facts(db: Path) -> dict:
    """Integrity result and the counts that must survive every copy."""
    conn = _connect_read_only(db)
    try:
        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check")]
        # Rows of courses that were deleted stay in the file (foreign keys were not enforced in
        # older versions); they are counted apart so the numbers match what the player shows.
        live = "playlist_id IN (SELECT id FROM playlists)"
        facts = {
            "integrity": "ok" if integrity == ["ok"] else "; ".join(integrity[:5]),
            "courses": _scalar(conn, "SELECT COUNT(*) FROM playlists"),
            "lessons": _scalar(conn, f"SELECT COUNT(*) FROM videos WHERE {live}"),
            "completed": _scalar(conn, f"SELECT COUNT(*) FROM videos WHERE {live} AND is_completed = 1"),
            "with_progress": _scalar(conn, f"SELECT COUNT(*) FROM videos WHERE {live} AND "
                                           "(is_completed = 1 OR last_position_ms > 0)"),
            "notes": _scalar(conn, "SELECT COUNT(*) FROM notes"),
            "note_chars": _scalar(conn, "SELECT SUM(LENGTH(note_text)) FROM notes"),
            "notebooks": _scalar(conn, f"SELECT COUNT(*) FROM course_notes WHERE {live} "
                                       "AND TRIM(note_text) <> ''"),
            "notebook_chars": _scalar(conn, f"SELECT SUM(LENGTH(note_text)) FROM course_notes WHERE {live}"),
            "leftover_lessons": _scalar(conn, f"SELECT COUNT(*) FROM videos WHERE NOT {live}"),
            "leftover_notes": _scalar(conn, "SELECT COUNT(*) FROM notes WHERE video_id NOT IN "
                                            f"(SELECT id FROM videos WHERE {live})"),
            "leftover_notebooks": _scalar(conn, f"SELECT COUNT(*) FROM course_notes WHERE NOT {live} "
                                                "AND TRIM(note_text) <> ''"),
        }
        if _has_table(conn, "extra_notebooks"):       # more notebooks per course (2026-11-21)
            facts["notebooks"] += _scalar(conn, f"SELECT COUNT(*) FROM extra_notebooks WHERE {live} "
                                                "AND TRIM(note_text) <> ''")
            facts["notebook_chars"] += _scalar(conn, f"SELECT SUM(LENGTH(note_text)) FROM extra_notebooks WHERE {live}")
            facts["leftover_notebooks"] += _scalar(conn, f"SELECT COUNT(*) FROM extra_notebooks WHERE NOT {live} "
                                                         "AND TRIM(note_text) <> ''")
        slides = set()
        try:
            for (raw,) in conn.execute("SELECT snapshot_path FROM notes WHERE snapshot_path <> ''"):
                slides.update(_basename(p) for p in raw.split("||") if p.strip())
        except sqlite3.Error:
            pass
        facts["slides_referenced"] = sorted(slides)
        return facts
    finally:
        conn.close()


def _fmt_ms(ms) -> str:
    s = int(ms or 0) // 1000
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _safe_name(text: str, limit: int = 80) -> str:
    text = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', " ", text or "").strip(" .")
    return (text[:limit].rstrip(" .") or "untitled")


def _spreadsheet_cell(value):
    """A text cell that a spreadsheet will not run as a formula. Course and file names come from
    whoever made the course; spreadsheet programs can treat a cell that starts with = + - @
    (or a tab / line break) as a formula when progress.csv is opened, so such text gets a leading
    apostrophe, the usual neutraliser (OWASP, "CSV Injection"). Numbers stay numbers."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def readable_exports(db: Path, out_dir: Path) -> list[Path]:
    """Every course as Markdown (notebook + notes per lesson) and all progress as CSV."""
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = _connect_read_only(db)
    conn.row_factory = sqlite3.Row
    written = []
    try:
        progress = io.StringIO(newline="")
        writer = csv.writer(progress)
        writer.writerow(["course", "lesson_no", "lesson", "file_name", "duration", "position",
                         "progress_percent", "completed", "last_watched", "notes"])
        has_extra = _has_table(conn, "extra_notebooks")
        for i, pl in enumerate(conn.execute("SELECT * FROM playlists ORDER BY id"), start=1):
            lessons = conn.execute("SELECT * FROM videos WHERE playlist_id = ? ORDER BY sort_order, id",
                                   (pl["id"],)).fetchall()
            nb = conn.execute("SELECT note_text FROM course_notes WHERE playlist_id = ?",
                              (pl["id"],)).fetchone()
            notebook = (nb["note_text"] if nb else "") or ""
            note_total = 0
            body = []
            for no, v in enumerate(lessons, start=1):
                notes = conn.execute("SELECT * FROM notes WHERE video_id = ? ORDER BY timestamp_ms, id",
                                     (v["id"],)).fetchall()
                writer.writerow([_spreadsheet_cell(cell) for cell in (
                    pl["title"], no, v["title"], v["file_name"], _fmt_ms(v["duration_ms"]),
                    _fmt_ms(v["last_position_ms"]), round(v["progress_pct"] or 0, 1),
                    "yes" if v["is_completed"] else "no", v["last_watched"] or "", len(notes))])
                if not notes:
                    continue
                note_total += len(notes)
                state = "completed" if v["is_completed"] else f"{round(v['progress_pct'] or 0)} % watched"
                body.append(f"### {no}. {v['title']}  ({state})\n")
                for n in notes:
                    body.append(f"- **[{_fmt_ms(n['timestamp_ms'])}]** written {n['created_at'] or '?'}\n")
                    for line in (n["note_text"] or "").splitlines() or [""]:
                        body.append(f"    {line}\n")
                    if (n["tags"] or "").strip():
                        body.append(f"    Tags: {n['tags'].strip()}\n")
                    slides = [_basename(p) for p in (n["snapshot_path"] or "").split("||") if p.strip()]
                    if slides:
                        body.append(f"    Slides (in library/data/snapshots/): {', '.join(slides)}\n")
                    body.append("\n")
            done = sum(1 for v in lessons if v["is_completed"])
            head = [f"# {pl['title']}\n\n",
                    f"Lessons: {len(lessons)} · completed: {done} · notes: {note_total}\n\n",
                    f"Video folder: {pl['folder_path'] or '-'}\n\n"]
            if notebook.strip():
                head += ["## Course notebook\n\n", notebook.rstrip() + "\n\n"]
            if has_extra:
                for book in conn.execute("SELECT title, note_text FROM extra_notebooks WHERE playlist_id = ? "
                                         "AND TRIM(note_text) <> '' ORDER BY position, id", (pl["id"],)):
                    head += [f"## Notebook: {book['title']}\n\n", book["note_text"].rstrip() + "\n\n"]
            head += ["## Notes by lesson\n\n"] + (body or ["(no notes)\n"])
            path = out_dir / f"{i:02d} - {_safe_name(pl['title'])}.md"
            path.write_text("".join(head), encoding="utf-8")
            written.append(path)
        path = out_dir / "progress.csv"
        # newline="": the csv module already ends rows with CRLF; text mode on Windows would
        # turn that into CR CR LF (an empty line after every row in a spreadsheet)
        path.write_text(progress.getvalue(), encoding="utf-8", newline="")
        written.append(path)

        # Notes and notebook text of courses that no longer exist: invisible in the player, but
        # still in the database, so they are written out too.
        live = "playlist_id IN (SELECT id FROM playlists)"
        orphans = conn.execute(
            "SELECT n.*, v.title AS video_title FROM notes n LEFT JOIN videos v ON v.id = n.video_id "
            f"WHERE n.video_id NOT IN (SELECT id FROM videos WHERE {live}) ORDER BY n.id").fetchall()
        orphan_books = conn.execute(f"SELECT playlist_id, note_text FROM course_notes WHERE NOT {live} "
                                    "AND TRIM(note_text) <> '' ORDER BY playlist_id").fetchall()
        if has_extra:
            orphan_books += conn.execute(f"SELECT playlist_id, note_text FROM extra_notebooks WHERE NOT {live} "
                                         "AND TRIM(note_text) <> '' ORDER BY playlist_id, id").fetchall()
        if orphans or orphan_books:
            text = ["# Left over from deleted courses\n\n",
                    "These rows are still in the database but belong to courses that were removed, "
                    "so the player does not show them.\n\n"]
            for n in orphans:
                text.append(f"## Note {n['id']} - {n['video_title'] or 'lesson no longer exists'} "
                            f"@ {_fmt_ms(n['timestamp_ms'])} (written {n['created_at'] or '?'})\n\n")
                text.append((n["note_text"] or "").rstrip() + "\n\n")
            for b in orphan_books:
                text.append(f"## Notebook of removed course {b['playlist_id']}\n\n")
                text.append((b["note_text"] or "").rstrip() + "\n\n")
            path = out_dir / "zz - left over from deleted courses.md"
            path.write_text("".join(text), encoding="utf-8")
            written.append(path)
    finally:
        conn.close()
    return written


# --- files ----------------------------------------------------------------------------------

def collect_files(root: Path, prefix: str, skip_dirs=()) -> list[tuple[Path, str]]:
    """(source file, path inside the safety copy) for every regular file below root."""
    found = []
    if not root.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_NAMES and not (rel_dir == Path() and d in skip_dirs)
                             and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            src = Path(dirpath) / name
            try:
                st = os.lstat(src)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):      # no symlinks, sockets or device files
                found.append((src, (Path(prefix) / rel_dir / name).as_posix()))
    return found


def copy_and_hash(src: Path, dst: Path) -> str:
    h = hashlib.sha256()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(src, "rb") as fi, open(dst, "xb") as fo:           # "x": never overwrite anything
        for chunk in iter(lambda: fi.read(1 << 20), b""):
            h.update(chunk)
            fo.write(chunk)
        fo.flush()
        os.fsync(fo.fileno())
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass                                                       # FAT/exFAT, some cloud folders
    return h.hexdigest()


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(root: Path, hashes: dict):
    if any("\n" in rel or "\\" in rel for rel in hashes):
        raise SafeguardError("a file name contains a line break or backslash; it cannot be listed")
    text = "".join(f"{hashes[rel]}  {rel}\n" for rel in sorted(hashes))
    (root / MANIFEST).write_text(text, encoding="utf-8", newline="")   # LF on every system, as sha256sum reads it


def verify_copy(root: Path, hashes: dict, expected: dict) -> list[str]:
    """Re-reads everything in `root`; returns the problems found (empty list = verified)."""
    problems = []
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {MANIFEST}
    for rel in sorted(set(hashes) - present):
        problems.append(f"missing: {rel}")
    for rel in sorted(present - set(hashes)):
        problems.append(f"unexpected file: {rel}")
    for rel in sorted(set(hashes) & present):
        if hash_file(root / rel) != hashes[rel]:
            problems.append(f"checksum differs: {rel}")
    db = root / "library" / "data" / "study_player.db"
    if db.is_file():
        facts = database_facts(db)
        if facts["integrity"] != "ok":
            problems.append(f"database integrity check: {facts['integrity']}")
        for key, value in expected.items():
            if facts.get(key) != value:
                problems.append(f"database {key}: {facts.get(key)!r} instead of {value!r}")
    return problems


def read_manifest(root: Path) -> dict:
    """{relative path: SHA-256} as listed in a copy's MANIFEST.sha256."""
    hashes = {}
    for line in (root / MANIFEST).read_text(encoding="utf-8").splitlines():
        digest, sep, rel = line.partition("  ")
        if sep and rel:
            hashes[rel] = digest
    return hashes


def check_copy(root: Path) -> list[str]:
    """--check: re-reads a finished safety copy against its MANIFEST.sha256 (and the database's
    integrity check); returns the problems found. Works the same on every system."""
    if not (root / MANIFEST).is_file():
        return [f"not a safety copy: {root / MANIFEST} does not exist"]
    return verify_copy(root, read_manifest(root), {})


def make_read_only(root: Path):
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            try:
                os.chmod(os.path.join(dirpath, name), 0o444)
            except OSError:
                pass
        try:
            os.chmod(dirpath, 0o555)
        except OSError:
            pass


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def readme_text(made, library_root, facts, old_parts, missing_slides, file_count, total_bytes) -> str:
    lines = [
        "Study Media Player - safety copy",
        "================================",
        "",
        f"Made {made:%Y-%m-%d %H:%M:%S} from the library in:",
        f"  {library_root}",
        "",
        "What is in it",
        "  library/data/study_player.db  courses, lessons, progress, notes, course notebooks, settings",
        "  library/data/snapshots/       slide images",
        "  library/backups/              the player's own automatic backups at that moment",
        "  readable/                     notes and notebooks as Markdown, progress.csv (open without the player)",
    ]
    if old_parts:
        lines.append("  old_data/                     other folders with old study data (--extra):")
        for folder, desc in old_parts:
            lines.append(f"      {folder}/: {desc}")
    lines += [
        "  MANIFEST.sha256               checksum of every file",
        "",
        "Library contents (checked again in every copy)",
        f"  courses {facts['courses']}, lessons {facts['lessons']}, completed {facts['completed']}, "
        f"with progress {facts['with_progress']}",
        f"  notes {facts['notes']} ({facts['note_chars']} characters), course notebooks {facts['notebooks']} "
        f"({facts['notebook_chars']} characters)",
        *([f"  left over from deleted courses (not shown by the player, kept in the copy): "
            f"{facts['leftover_lessons']} lessons, {facts['leftover_notes']} notes, "
            f"{facts['leftover_notebooks']} notebooks"]
          if facts["leftover_lessons"] or facts["leftover_notes"] or facts["leftover_notebooks"] else []),
        f"  slide images referenced by notes {len(facts['slides_referenced'])}"
        + (f" ({missing_slides} of them were already missing in the library)" if missing_slides else ""),
        f"  files {file_count}, size {_human(total_bytes)}",
        "",
        "Check that nothing changed (any system; in the player's folder):",
        "  python3 tools/safeguard_library.py --check <this folder>     (Windows: py instead of python3)",
        "  or, in a terminal inside this folder on Linux:  sha256sum -c --quiet MANIFEST.sha256",
        "",
        "Restore into the player",
        "  Study Media Player > Settings > Restore Backup..., then choose",
        "  library/data/study_player.db in this folder. The player first saves its current state as a",
        "  backup, then restores; slide images it is missing are copied back from library/data/snapshots/",
        "  (existing images are never overwritten).",
        "",
        "This folder is read-only on purpose. To delete it later:",
        "  Linux, macOS:  chmod -R u+w <folder> && rm -r <folder>",
        "  Windows:       attrib -R /S /D \"<folder>\\*\"   (in a Command Prompt), then delete the folder",
        "The copy is not encrypted: keep it in a place you trust.",
        "",
    ]
    return "\n".join(lines)


# --- main flow ------------------------------------------------------------------------------

def make_safety_copy(library_root: Path, destinations: list[Path],
                     extra: list[Path] = (), log=print) -> list[Path]:
    """Writes and verifies one safety copy per destination folder (each must be prepared by
    check_destination). Returns the finished copies."""
    db = library_root / "data" / "study_player.db"
    if not db.is_file():
        raise SafeguardError(f"no library found: {db} does not exist")
    made = datetime.now()
    name = base = made.strftime("%Y-%m-%d_%H%M%S")
    n = 1
    while any((d / name).exists() or (d / f".{name}.partial").exists() for d in destinations):
        n += 1
        name = f"{base}-{n}"                     # a second run within the same second
    work = Path(tempfile.mkdtemp(prefix="smp_safeguard_"))
    try:
        # 1. Generated files: the database snapshot, readable exports, README
        gen = work / "gen"
        (gen / "library" / "data").mkdir(parents=True)
        snapshot_database(db, gen / "library" / "data" / "study_player.db")
        facts = database_facts(gen / "library" / "data" / "study_player.db")
        if facts["integrity"] != "ok":
            raise SafeguardError(f"the database copy failed SQLite's integrity check ({facts['integrity']}); "
                                 "nothing was written. Keep the library untouched and ask for help.")
        readable_exports(gen / "library" / "data" / "study_player.db", gen / "readable")
        expected = {k: v for k, v in facts.items() if k != "integrity"}
        expected["integrity"] = "ok"

        sources = collect_files(gen, "")
        sources += collect_files(library_root / "data" / "snapshots", "library/data/snapshots")
        sources += collect_files(library_root / "backups", "library/backups")
        old_parts = []
        for folder in extra:
            folder = Path(folder).expanduser()
            if not folder.is_dir():
                raise SafeguardError(f"--extra {folder} is not a folder")
            label = _safe_name(folder.name or "extra")
            part = collect_files(folder, f"old_data/{label}")
            sources += part
            old_parts.append((label, f"added with --extra from {folder}"))

        snaps_here = {_basename(rel) for _, rel in sources if rel.startswith("library/data/snapshots/")}
        missing_slides = len([s for s in facts["slides_referenced"] if s not in snaps_here])
        total = sum(src.stat().st_size for src, _ in sources)
        readme = readme_text(made, library_root, facts, old_parts, missing_slides, len(sources) + 2, total)
        (work / "README.txt").write_text(readme, encoding="utf-8")
        sources.append((work / "README.txt", "README.txt"))

        for dest in destinations:
            free = shutil.disk_usage(dest).free
            if free < total * 1.1 + 50 * 2**20:
                raise SafeguardError(f"not enough free space in {dest}: {_human(free)} free, "
                                     f"{_human(int(total * 1.1))} needed")

        log(f"Library: {facts['courses']} courses, {facts['lessons']} lessons "
            f"({facts['completed']} completed, {facts['with_progress']} with progress), "
            f"{facts['notes']} notes, {facts['notebooks']} course notebooks")
        if facts["leftover_lessons"] or facts["leftover_notes"] or facts["leftover_notebooks"]:
            log(f"Left over from deleted courses (kept too): {facts['leftover_lessons']} lessons, "
                f"{facts['leftover_notes']} notes, {facts['leftover_notebooks']} notebooks")
        log(f"Copying {len(sources)} files ({_human(total)}) to {len(destinations)} place(s)")

        # 2. First destination from the sources, every further one from the verified first copy
        finished, hashes, first = [], {}, None
        for dest in destinations:
            staging = dest / f".{name}.partial"
            final = dest / name
            if final.exists() or staging.exists():
                raise SafeguardError(f"{final} already exists")
            staging.mkdir()
            if first is None:
                for src, rel in sources:
                    hashes[rel] = copy_and_hash(src, staging / rel)
            else:
                for rel, digest in hashes.items():
                    if copy_and_hash(first / rel, staging / rel) != digest:
                        raise SafeguardError(f"{rel} changed while it was being copied to {dest}")
            write_manifest(staging, hashes)
            problems = verify_copy(staging, hashes, expected)
            if problems:
                raise SafeguardError(f"verification failed in {staging} (left there for inspection):\n  "
                                     + "\n  ".join(problems[:20]))
            os.rename(staging, final)
            make_read_only(final)
            finished.append(final)
            first = first or final
            log(f"  verified: {final}")
        return finished
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verified, read-only safety copies of the Study Media Player library.")
    ap.add_argument("--dest", action="append", default=[], metavar="FOLDER",
                    help="another place for a copy (USB stick, external disk, cloud-synced folder); "
                         "must exist. Can be given more than once.")
    ap.add_argument("--no-default", action="store_true",
                    help="do not write the copy in ~/Documents/StudyMediaPlayer-Safety")
    ap.add_argument("--source", metavar="FOLDER", help="library folder (default: the player's data folder)")
    ap.add_argument("--extra", action="append", default=[], metavar="FOLDER",
                    help="another folder with old study data to include under old_data/")
    ap.add_argument("--check", metavar="COPY",
                    help="only check an existing safety copy against its MANIFEST.sha256")
    args = ap.parse_args(argv)

    if args.check:
        root = Path(args.check).expanduser()
        try:
            problems = check_copy(root)
        except (OSError, sqlite3.Error) as e:
            problems = [str(e)]
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(f"\n{'FAILED' if problems else 'ALL FILES OK'}: {root}")
        return 1 if problems else 0

    library_root = (Path(args.source).expanduser() if args.source else default_library_root()).resolve()
    started = time.monotonic()
    try:
        if not (library_root / "data" / "study_player.db").is_file():
            raise SafeguardError(f"no library found: {library_root / 'data' / 'study_player.db'} does not exist")
        dests = []
        if not args.no_default:
            dests.append(check_destination(default_destination(), library_root, create=False))
        for d in args.dest:
            dests.append(check_destination(Path(d).expanduser(), library_root, create=False))
        if not dests:
            raise SafeguardError("no destination: give --dest or leave out --no-default")
        if len({d.resolve() for d in dests}) != len(dests):
            raise SafeguardError("the same destination was given twice")
        finished = make_safety_copy(library_root, dests, extra=args.extra)
    except (SafeguardError, OSError, sqlite3.Error) as e:
        print(f"\nFAILED: {e}", file=sys.stderr)
        return 1

    print(f"\nDone in {time.monotonic() - started:.1f} s. {len(finished)} verified, read-only "
          f"cop{'y' if len(finished) == 1 else 'ies'}:")
    for f in finished:
        where = "SAME disk as the library" if same_disk(f, library_root) else "a DIFFERENT disk"
        print(f"  {f}\n      ({where})")
    if all(same_disk(f, library_root) for f in finished):
        print("\nNote: every copy is on the same disk as the library. That protects against mistakes\n"
              "(deleted files, a broken update, a cleaned project folder), not against a failing disk\n"
              "or a lost computer. Run again with  --dest <USB stick or cloud-synced folder>  for that.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
