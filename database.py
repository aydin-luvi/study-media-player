import sqlite3
import os
import re
import html
import json
import math
import base64
import shutil
import zipfile
import tempfile
import unicodedata
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from config import (
    DB_PATH, SNAPSHOT_DIR, IMAGE_EXTENSIONS, SUPPORTED_EXTENSIONS,
    natural_sort_key, format_time,
)
from i18n import tr, tr_later
import notebook_links

# Made by initialize(), not on import: importing this module (tools do) creates nothing, and a
# folder that cannot be made is reported in the start-up error dialog instead of a traceback.
BACKUP_DIR = Path(DB_PATH).parent.parent / "backups"
# Damaged databases are moved here (never deleted) before any automatic recovery.
QUARANTINE_DIR = BACKUP_DIR / "corrupt"

REQUIRED_TABLES = {"playlists", "videos", "notes", "course_notes", "settings"}
MAX_RESTORE_DB_BYTES = 2 * 1024 ** 3      # refuse absurd/zip-bomb restores
MAX_RESTORE_IMAGE_BYTES = 200 * 1024 ** 2
MAX_EMBED_IMAGE_BYTES = 50 * 1024 ** 2

# Picture links in notebook Markdown: group 1 the alt text, group 2 the target as stored (a plain
# path, <path> or a file URL; notebook_links.local_path() reads every form)
_MD_IMAGE_RE = notebook_links.IMAGE_LINK_RE


# --- Connections -------------------------------------------------------------

class _ClosingConnection(sqlite3.Connection):
    """`with get_connection() as conn:` commits (or rolls back) AND closes.

    The standard sqlite3 context manager only ends the transaction and leaves the
    connection open until garbage collection.
    """
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


_schema_ready = False


def search_fold(text) -> str:
    """Text as the searches compare it: without case in every language, and the Turkish I, ı, İ
    and i as one letter. SQLite's LIKE ignores the case of A-Z only, so "ödev" did not find
    "Ödevler" and "izmir" did not find "İzmir" (found 2026-12-11 with Turkish lesson titles)."""
    if text is None:
        return ""
    return unicodedata.normalize("NFC", str(text)).casefold().replace("\u0307", "").replace("ı", "i")


def _contains_pattern(query: str) -> str:
    """A LIKE pattern (with ESCAPE '\\') that finds `query` as typed: % and _ are letters."""
    q = search_fold(query.strip()).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{q}%"


def _open(path=None, timeout: float = 30.0) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or DB_PATH), timeout=timeout, factory=_ClosingConnection)
    try:
        conn.create_function("search_fold", 1, search_fold, deterministic=True)
        conn.row_factory = sqlite3.Row
        # SQL in a file's schema (CHECK constraints, defaults, indexes) may only use harmless
        # functions: the advice of SQLite's own security notes for files that come from
        # elsewhere, such as a restored backup (https://www.sqlite.org/security.html)
        conn.execute("PRAGMA trusted_schema = OFF")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")   # a damaged file fails here ("not a database")
    except BaseException:
        conn.close()   # left open, the file could not be moved aside for recovery on Windows
        raise
    return conn


def get_connection() -> sqlite3.Connection:
    """Returns a SQLite connection with dict-like rows and foreign keys enabled.

    Integrity is verified once per launch by initialize(), not on every call.
    """
    global _schema_ready
    if not _schema_ready:
        _schema_ready = True
        init_db()
    return _open()


def checkpoint_wal(db_path: Path = None):
    """Forces all WAL transactions into the main database file and truncates the WAL log."""
    target = Path(db_path) if db_path else Path(DB_PATH)
    try:
        if target.exists():
            with _open(target, timeout=5.0) as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except sqlite3.Error:
        pass


def remove_wal_and_shm(db_path: Path = None):
    """Safely flushes and truncates the WAL log (kept for backward compatibility)."""
    checkpoint_wal(db_path)


def _quick_check(path) -> list:
    """Returns the PRAGMA quick_check result rows for the database at `path`."""
    with _open(path, timeout=5.0) as conn:
        return [r[0] for r in conn.execute("PRAGMA quick_check;").fetchall()]


def _is_valid_study_db(path) -> tuple[bool, str]:
    """Checks that `path` is a healthy SQLite file containing the study tables."""
    p = Path(path)
    try:
        with open(p, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                return False, "not a SQLite database"
        # The schema is checked first, before anything reads the tables
        with _open(p, timeout=5.0) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # The player never creates triggers, views or virtual tables. In a backup made
            # elsewhere a trigger or view would run on the player's own later queries (e.g.
            # delete every note written after a restore).
            extra = conn.execute(
                "SELECT type, name FROM sqlite_master WHERE type IN ('trigger', 'view') "
                "OR (type = 'table' AND upper(ltrim(sql)) LIKE 'CREATE VIRTUAL TABLE%')").fetchone()
        missing = REQUIRED_TABLES - tables
        if missing:
            return False, f"missing tables: {sorted(missing)}"
        if extra:
            kind = "virtual table" if extra[0] == "table" else extra[0]
            return False, f"contains a {kind} ({extra[1]}), which the player never creates"
        res = _quick_check(p)
        if res != ["ok"]:
            return False, f"integrity check failed: {res[:3]}"
        return True, "ok"
    except (OSError, sqlite3.Error) as e:
        return False, str(e)


def _sidecars(db_path: Path) -> list[Path]:
    return [Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")]


def _quarantine_database(reason: str) -> Path | None:
    """Moves the live database (and WAL/SHM) aside so it can still be inspected later."""
    db = Path(DB_PATH)
    if not db.exists():
        return None
    dest = QUARANTINE_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{reason}"
    dest.mkdir(parents=True, exist_ok=True)
    for f in [db] + _sidecars(db):
        if f.exists():
            shutil.move(str(f), str(dest / f.name))
    return dest


def _healthy_backups() -> list[Path]:
    """Backups in BACKUP_DIR, newest first."""
    backups = list(BACKUP_DIR.glob("study_player_*.db"))
    return sorted(backups, key=lambda p: p.stat().st_mtime, reverse=True)


# The backup taken when the player started: its path, "" when it could not be written, None when
# there was nothing to back up yet (the first start). Settings shows a failure.
launch_backup = None


def backups_summary() -> dict:
    """{"count", "bytes", "newest": datetime or None} of the backups folder, for Settings."""
    files = []
    for f in BACKUP_DIR.glob("study_player_backup_*.db"):
        try:
            files.append((f.stat().st_mtime, f.stat().st_size))
        except OSError:
            pass
    newest = datetime.fromtimestamp(max(t for t, _ in files)) if files else None
    return {"count": len(files), "bytes": sum(b for _, b in files), "newest": newest}


def auto_recover_corrupt_database() -> bool:
    """Repairs a damaged database: REINDEX in place, otherwise quarantine it and
    restore the newest backup that passes an integrity check."""
    print("[Database Engine] Attempting automated database recovery...")
    try:
        if Path(DB_PATH).exists():
            with _open(timeout=5.0) as fix_conn:
                fix_conn.execute("REINDEX;")
            if _quick_check(DB_PATH) == ["ok"]:
                print("[Database Engine] Database repaired in place via REINDEX.")
                return True
    except sqlite3.Error as e:
        print(f"[Database Engine] In-place REINDEX recovery failed: {e}")

    for b in _healthy_backups():
        ok, why = _is_valid_study_db(b)
        if not ok:
            print(f"[Database Engine] Skipping backup {b.name}: {why}")
            continue
        moved = _quarantine_database("corrupt")
        if moved:
            print(f"[Database Engine] Damaged database preserved in: {moved}")
        shutil.copy2(b, DB_PATH)
        print(f"[Database Engine] Restored verified backup: {b.name}")
        return True
    print("[Database Engine] Error: No healthy backups found for recovery.")
    return False


def initialize() -> dict:
    """Startup sequence: integrity check (+ recovery), rolling backup, schema & data migrations.

    Returns {"recovered": bool, "message": str | None, "backup": str}.
    """
    global _schema_ready
    status = {"recovered": False, "message": None, "backup": ""}
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)      # Settings > Open Folder shows it from day one
    if Path(DB_PATH).exists():
        try:
            healthy = _quick_check(DB_PATH) == ["ok"]
        except sqlite3.DatabaseError:
            healthy = False
        if not healthy:
            recovered = auto_recover_corrupt_database()
            status["recovered"] = recovered
            status["message"] = (
                tr("The study database was damaged and has been restored from the newest healthy "
                   "backup. The damaged copy was preserved in:\n{folder}").format(folder=QUARANTINE_DIR)
                if recovered else
                tr("The study database is damaged and no healthy backup was found. "
                   "Backups are kept in:\n{folder}").format(folder=BACKUP_DIR)
            )
        status["backup"] = create_automatic_backup(reason="startup")
        global launch_backup
        launch_backup = status["backup"]

    init_db()
    _schema_ready = True
    _run_data_migrations()
    remove_orphan_thumbnails()
    return status


_THUMBNAIL_NAME_RE = re.compile(r"^thumb_(\d+)\.jpg$")


def remove_orphan_thumbnails() -> int:
    """Deletes lesson thumbnails (thumb_<lesson id>.jpg, a cache made from the video) whose lesson
    is gone: a deleted course's would stay forever, and after restoring an older backup new
    lessons get the ids of lessons added after it, which would show the old pictures. Other
    files are not touched. Returns how many were deleted."""
    import config                              # its folder of this library (set_library_root)
    folder = Path(config.THUMBNAIL_DIR)
    try:
        names = [n for n in os.listdir(folder) if _THUMBNAIL_NAME_RE.match(n)]
    except OSError:
        return 0
    if not names:
        return 0
    with get_connection() as conn:
        ids = {r[0] for r in conn.execute("SELECT id FROM videos")}
    removed = 0
    for name in names:
        if int(_THUMBNAIL_NAME_RE.match(name).group(1)) not in ids:
            try:
                (folder / name).unlink()
                removed += 1
            except OSError:
                pass
    return removed


# --- Backups -------------------------------------------------------------------

# Backups taken at every launch ("startup") rotate. Safety backups taken before something
# destructive ("pre_restore", "pre_delete_course", ...: "pre_" + what) are kept much longer,
# because the mistake they guard against may only be noticed weeks later - by then 30 launches
# would have rotated them away: at least SAFETY_BACKUP_KEEP_DAYS, and the newest
# SAFETY_BACKUPS_ALWAYS_KEPT of them whatever their age (so the one before a rare deletion stays
# for years), but not forever: a library used for years would otherwise collect hundreds. Backups
# made with Backup Now ("manual") are the user's own and stay until the user deletes them.
ROUTINE_BACKUP_REASONS = frozenset({"startup", "auto"})
SAFETY_BACKUP_PREFIX = "pre_"
SAFETY_BACKUP_KEEP_DAYS = 183
SAFETY_BACKUPS_ALWAYS_KEPT = 10
_BACKUP_NAME_RE = re.compile(r"^study_player_backup_(\d{8}_\d{6})_\d{6}_([a-z0-9_]+)\.db$")


def _backup_info(path: Path):
    """(time, reason) from a backup file name this app wrote, otherwise None."""
    m = _BACKUP_NAME_RE.match(Path(path).name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d_%H%M%S"), m.group(2)
    except ValueError:
        return None


def routine_backups_to_prune(paths, keep_newest: int = 30, keep_weeks: int = 8, keep_months: int = 12,
                             reasons=ROUTINE_BACKUP_REASONS, now: datetime = None) -> list[Path]:
    """Routine backups outside the retention window. Kept: the `keep_newest` newest, plus the
    newest one of each of the last `keep_weeks` calendar weeks (Monday to Sunday) and
    `keep_months` calendar months. Backups with another reason, and files this app did not name,
    are never returned. The weeks are calendar weeks because this runs after every backup:
    weeks counted back from today moved their borders every day, so the newest backup of a week
    was not the newest of its week the next day and was deleted (almost no weekly backup
    survived daily starts)."""
    now = now or datetime.now()

    def week_start(day):
        return day - timedelta(days=day.weekday())
    routine = []
    for p in paths:
        info = _backup_info(p)
        if info and info[1] in reasons:
            routine.append((info[0], str(p)))
    routine.sort(reverse=True)                      # newest first
    keep = {p for _, p in routine[:keep_newest]}
    weeks, months = set(), set()
    for when, p in routine:
        week = (week_start(now.date()) - week_start(when.date())).days // 7
        month = (now.year - when.year) * 12 + now.month - when.month
        if week < keep_weeks and week not in weeks:
            weeks.add(week)
            keep.add(p)
        if month < keep_months and month not in months:
            months.add(month)
            keep.add(p)
    return [Path(p) for _, p in routine if p not in keep]


def _write_compact_copy(src_conn, target) -> None:
    """Writes a consistent copy of the open database `src_conn` to `target` (a new file), without
    the empty pages SQLite keeps inside a database file after rows are deleted: VACUUM INTO. The
    online backup API used before copies those pages too: a library copy with 61 % empty pages
    gave 717 KB backups instead of 262 KB (every backup of a library carries them). Both read
    what is still in the -wal file. The copy is one self-contained file (no -wal). SQLite before
    3.27 lacks VACUUM INTO: the backup API then."""
    target = Path(target)
    try:
        src_conn.execute("VACUUM INTO ?", (str(target),))
        return
    except sqlite3.OperationalError as e:
        if "syntax error" not in str(e).lower():
            raise
    target.unlink(missing_ok=True)
    dst = sqlite3.connect(str(target))
    try:
        src_conn.backup(dst)
        dst.execute("PRAGMA journal_mode = DELETE")
    finally:
        dst.close()


def safety_backups_to_prune(paths, keep_newest: int = SAFETY_BACKUPS_ALWAYS_KEPT,
                           keep_days: int = SAFETY_BACKUP_KEEP_DAYS, now: datetime = None) -> list[Path]:
    """Safety backups ("pre_..." reasons) older than `keep_days` that are not among the
    `keep_newest` newest safety backups. Routine and Backup Now backups, and files this app did
    not name, are never returned."""
    now = now or datetime.now()
    safety = []
    for p in paths:
        info = _backup_info(p)
        if info and info[1].startswith(SAFETY_BACKUP_PREFIX):
            safety.append((info[0], str(p)))
    safety.sort(reverse=True)                       # newest first
    return [Path(p) for when, p in safety[keep_newest:] if (now - when).days >= keep_days]


def create_automatic_backup(max_backups: int = 30, reason: str = "auto") -> str:
    """Creates a verified, timestamped backup in the backups directory.

    Routine backups are thinned out (see routine_backups_to_prune, `max_backups` newest kept),
    old safety backups too (safety_backups_to_prune); Backup Now's are kept until the user
    removes them."""
    if not Path(DB_PATH).exists():
        return ""
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_reason = re.sub(r"[^a-z0-9_]+", "", reason.lower()) or "auto"
        backup_file = BACKUP_DIR / f"study_player_backup_{ts}_{safe_reason}.db"

        with _open(timeout=10.0) as src_conn:
            _write_compact_copy(src_conn, backup_file)

        if _quick_check(backup_file) != ["ok"]:
            print(f"[Backup Warning] Backup {backup_file.name} failed its integrity check")
            backup_file.unlink(missing_ok=True)
            return ""

        existing = list(BACKUP_DIR.glob("study_player_backup_*.db"))
        for old in (routine_backups_to_prune(existing, keep_newest=max_backups)
                    + safety_backups_to_prune(existing)):
            try:
                old.unlink()
            except OSError:
                pass
        return str(backup_file)
    except (OSError, sqlite3.Error) as e:
        print(f"[Backup Error] {e}")
        return ""


def export_backup_zip(target_zip_path: str) -> bool:
    """Exports a consistent copy of the database plus all snapshots into one ZIP archive, checked
    like Backup Now checks its backup: the database copy passes SQLite's quick check before it is
    packed, and the written archive is read back (every file against its checksum, the expected
    file list) before it takes the chosen name. A damaged export (full disk, a USB stick pulled
    out, a bad sector) is never left behind as if it were good."""
    target = Path(target_zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = target.with_name(f".{target.name}.partial")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            db_copy = Path(tmp) / "study_player.db"
            with _open(timeout=10.0) as src_conn:
                _write_compact_copy(src_conn, db_copy)
            if _quick_check(db_copy) != ["ok"]:
                raise sqlite3.DatabaseError("the copy of the library failed its integrity check")
            names = ["data/study_player.db"]
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(db_copy, arcname=names[0])
                if SNAPSHOT_DIR.exists():
                    for snap in sorted(SNAPSHOT_DIR.iterdir()):
                        if snap.is_file():
                            names.append(f"data/snapshots/{snap.name}")
                            zf.write(snap, arcname=names[-1])
            with zipfile.ZipFile(tmp_zip) as zf:
                if zf.namelist() != names:
                    raise zipfile.BadZipFile("the archive does not list the files written into it")
                bad = zf.testzip()                 # reads every file back, checks its CRC-32
                if bad is not None:
                    raise zipfile.BadZipFile(f"{bad} is damaged in the written archive")
        os.replace(tmp_zip, target)
        return True
    except (OSError, sqlite3.Error, zipfile.BadZipFile, zlib.error, EOFError) as e:
        print(f"[Export Error] {e}")
        tmp_zip.unlink(missing_ok=True)
        return False


# --- Second copy in a folder the user chooses (USB stick, cloud-synced folder) --------------
# The backups above live on the same disk as the library. The second copy is a folder that
# survives a broken disk or a move to another computer. It is a mirror, not a ZIP: the database
# is small (hundreds of KB) but the slide images are tens of MB and rarely change, so each run
# copies the database plus only new or changed images (cheap for USB sticks and cloud sync).

OFFSITE_FOLDER_NAME = "StudyMediaPlayer-backup"
OFFSITE_REASON = "copy"
OFFSITE_README = """Study Media Player - second backup copy
=========================================

Study Media Player writes this folder (Settings > Data Safety). It contains:

  study_player_backup_<date>_<time>_<n>_copy.db   dated copies of your library: courses,
                                                  progress and notes
  snapshots/                                      your slide images; new and changed ones are
                                                  added, none are ever deleted here

To restore: Study Media Player > Settings > Restore Backup..., then choose the newest .db file
in this folder. Slide images that are missing on the computer are copied back from snapshots/;
images that already exist there are left untouched.

The copy is not encrypted. Keep it in a place you trust.
"""


def _parse_time(value):
    try:
        return datetime.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def get_offsite_backup_status() -> dict:
    """The second-copy folder, its interval and the outcome of the latest attempt."""
    return {
        "folder": get_setting("offsite_backup_dir", "") or "",
        "interval_days": max(1, get_int_setting("offsite_backup_interval_days", 1)),
        "since": _parse_time(get_setting("offsite_backup_since", "")),
        "last_ok": _parse_time(get_setting("offsite_backup_last_ok", "")),
        "last_error": get_setting("offsite_backup_last_error", "") or "",
        "images": get_int_setting("offsite_backup_images", 0),
    }


def set_offsite_backup_folder(folder: str):
    """Chooses the folder for the second copy ("" turns it off); the next check copies at once."""
    set_setting("offsite_backup_dir", folder or "")
    set_setting("offsite_backup_since", datetime.now().isoformat(timespec="seconds") if folder else "")
    set_setting("offsite_backup_last_ok", "")
    set_setting("offsite_backup_last_error", "")


def offsite_backup_due(now: datetime = None, status: dict = None) -> bool:
    s = status or get_offsite_backup_status()
    if not s["folder"]:
        return False
    now = now or datetime.now()
    last = s["last_ok"]
    return last is None or last > now or now - last >= timedelta(days=s["interval_days"])


def offsite_backup_overdue(now: datetime = None, status: dict = None) -> bool:
    """True once no copy has succeeded for three intervals (e.g. the USB stick stays unplugged)."""
    s = status or get_offsite_backup_status()
    if not s["folder"]:
        return False
    now = now or datetime.now()
    ref = s["last_ok"] or s["since"]
    return ref is None or now - ref >= timedelta(days=3 * s["interval_days"])


def offsite_folder_problem(folder: str) -> str:
    """Why `folder` cannot take the second copy ("" if it can)."""
    if not folder:
        return tr("No folder has been chosen.")
    p = Path(folder)
    if not p.is_dir():
        return tr("The folder is not available (is the drive connected?):\n{folder}").format(folder=folder)
    data_root = Path(DB_PATH).parent.parent.resolve()
    chosen = p.resolve()
    if chosen == data_root or data_root in chosen.parents:
        return tr("That folder is inside the player's own data folder. Choose a place outside it.")
    if not os.access(p, os.W_OK | os.X_OK):
        return tr("The folder cannot be written to:\n{folder}").format(folder=folder)
    return ""


def offsite_folder_on_same_disk(folder: str) -> bool:
    try:
        return os.stat(folder).st_dev == os.stat(Path(DB_PATH).parent).st_dev
    except OSError:
        return False


def _image_files(root: Path):
    """(file, path relative to root) for the slide images in `root` and the editor's originals/."""
    for sub in (Path(), Path("originals")):
        folder = root / sub
        if not folder.is_dir():
            continue
        for f in sorted(folder.iterdir()):
            if (not f.name.startswith(".") and not f.is_symlink() and f.is_file()
                    and f.suffix.lower() in IMAGE_EXTENSIONS):
                yield f, sub / f.name


def _same_file_data(a: Path, b: Path) -> bool:
    sa, sb = a.stat(), b.stat()
    return sa.st_size == sb.st_size and abs(sa.st_mtime - sb.st_mtime) <= 2   # FAT: 2 s steps


def _make_private(path: Path):
    if os.name != "nt":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass   # e.g. FAT/exFAT USB sticks have no permissions


def _record_offsite_result(result: dict):
    if result["folder"] != (get_setting("offsite_backup_dir", "") or ""):
        return   # the folder was changed (or turned off) while this copy ran
    if result["ok"]:
        set_setting("offsite_backup_last_ok", datetime.now().isoformat(timespec="seconds"))
        set_setting("offsite_backup_last_error", "")
        set_setting("offsite_backup_images", str(result["images_total"]))
    else:
        set_setting("offsite_backup_last_error", result["message"])


def run_offsite_backup(folder: str = None, cancelled=None) -> dict:
    """Updates the second copy in <folder>/StudyMediaPlayer-backup.

    New or changed slide images are copied first, then a verified, dated copy of the database
    (thinned out like the routine backups), so every database copy finds its images. Images are
    never deleted there: a slide removed by mistake can still be brought back. Runs on a worker
    thread; `cancelled()` is polled between files. The outcome is recorded in the settings.

    Returns {"ok", "message", "folder", "database", "images_copied", "images_total"}.
    """
    if folder is None:
        folder = get_setting("offsite_backup_dir", "") or ""
    result = {"ok": False, "message": "", "folder": folder, "database": "",
              "images_copied": 0, "images_total": 0}
    problem = offsite_folder_problem(folder)
    if problem:
        result["message"] = problem
        if folder:
            _record_offsite_result(result)
        return result

    target = Path(folder) / OFFSITE_FOLDER_NAME
    partial = None
    try:
        target.mkdir(exist_ok=True)
        _make_private(target)
        for src, rel in _image_files(SNAPSHOT_DIR):
            if cancelled and cancelled():
                result["message"] = tr("Interrupted (the player was closing).")
                return result
            dest = target / "snapshots" / rel
            result["images_total"] += 1
            if dest.is_file() and _same_file_data(src, dest):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            partial = dest.with_name(f".{dest.name}.partial")
            shutil.copyfile(src, partial)
            try:
                shutil.copystat(src, partial)
            except OSError:
                pass   # some cloud/network folders refuse timestamps; the image is still copied
            os.replace(partial, dest)
            partial = None
            result["images_copied"] += 1

        name = f"study_player_backup_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{OFFSITE_REASON}.db"
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / name
            with _open(timeout=10.0) as src_conn:
                _write_compact_copy(src_conn, local)            # one self-contained file
            if _quick_check(local) != ["ok"]:
                raise sqlite3.DatabaseError("the database copy failed its integrity check")
            partial = target / f".{name}.partial"
            shutil.copyfile(local, partial)
            os.replace(partial, target / name)
            partial = None

        for old in routine_backups_to_prune(target.glob("study_player_backup_*.db"),
                                            reasons={OFFSITE_REASON}):
            try:
                old.unlink()
            except OSError:
                pass
        readme = target / "README.txt"
        if not readme.exists():
            readme.write_text(OFFSITE_README, encoding="utf-8")
        result.update(ok=True, database=str(target / name),
                      message=tr("Copied the library and {count} new or changed slide image(s) "
                                 "to:\n{folder}").format(count=result['images_copied'], folder=target))
    except (OSError, sqlite3.Error) as e:
        result["message"] = tr("The copy failed: {error}").format(error=e)
    finally:
        if partial is not None:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
    _record_offsite_result(result)
    return result


def _missing_images(folder: Path) -> list:
    """[(source, destination, size)] of the slide images in a second copy that this library
    lacks (and that are not absurdly large)."""
    found = []
    for src, rel in _image_files(folder):
        dest = SNAPSHOT_DIR / rel
        size = src.stat().st_size
        if not dest.exists() and size <= MAX_RESTORE_IMAGE_BYTES:
            found.append((src, dest, size))
    return found


def _restore_missing_images(folder: Path) -> int:
    """Copies slide images that exist in a second copy but not here (never overwrites). An image
    that cannot be copied is skipped: the restored database is already in place."""
    restored = 0
    for src, dest, _size in _missing_images(folder):
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            restored += 1
        except OSError as e:
            print(f"[Restore Warning] image not restored: {dest.name}: {e}")
            dest.unlink(missing_ok=True)
    return restored


# Free disk space a restore leaves untouched, and why the last restore was refused (shown by the
# Settings dialog; empty when the file itself was not a valid backup)
RESTORE_SPACE_RESERVE = 64 * 1024 ** 2
last_restore_problem = ""


def _not_enough_space(needed: int) -> str:
    """A message if the library's disk has less than `needed` bytes (plus the reserve) free."""
    try:
        free = shutil.disk_usage(Path(DB_PATH).parent).free
    except OSError:
        return ""
    if free >= needed + RESTORE_SPACE_RESERVE:
        return ""
    mb = 1024 ** 2
    return tr("There is not enough free disk space for this backup: about {needed} MB are needed, "
              "{free} MB are free.").format(needed=(needed + RESTORE_SPACE_RESERVE) // mb + 1, free=free // mb)


def restore_from_backup_file(backup_path: str) -> bool:
    """Restores the database from a .db or .zip backup.

    The candidate is fully validated BEFORE the live database is touched, a pre-restore
    backup is taken, and the swap is an atomic rename. Existing snapshot files are never
    overwritten. A .db from a second copy also brings back the images in its snapshots/ folder.
    """
    global last_restore_problem
    last_restore_problem = ""
    src = Path(backup_path)
    if not src.is_file():
        return False
    staged = Path(DB_PATH).with_name(".restore_candidate.db")

    def refuse(problem: str) -> bool:
        global last_restore_problem
        last_restore_problem = problem
        print(f"[Restore Error] {problem}")
        return False

    try:
        staged.unlink(missing_ok=True)
        snapshot_members = []
        images_needed = 0
        image_folder = None
        if src.suffix.lower() == ".zip":
            with zipfile.ZipFile(src, "r") as zf:
                db_members = [i for i in zf.infolist()
                              if not i.is_dir() and _basename(i.filename) == "study_player.db"]
                if not db_members:
                    print("[Restore Error] Archive contains no study_player.db")
                    return False
                member = db_members[0]
                if member.file_size > MAX_RESTORE_DB_BYTES:
                    print("[Restore Error] Database inside archive is unreasonably large")
                    return False
                # Python's zipfile never unpacks more than the size the archive states (a lie
                # ends in a checksum error), so these sizes bound what is written
                if problem := _not_enough_space(member.file_size):
                    return refuse(problem)
                with zf.open(member) as zf_in, open(staged, "wb") as f_out:
                    shutil.copyfileobj(zf_in, f_out)
                snapshot_members = [i for i in zf.infolist() if _is_restorable_snapshot(i)
                                    and not (SNAPSHOT_DIR / _basename(i.filename)).exists()]
                images_needed = sum(i.file_size for i in snapshot_members)
        elif src.suffix.lower() == ".db":
            if problem := _not_enough_space(src.stat().st_size):
                return refuse(problem)
            shutil.copy2(src, staged)
            if (src.parent / "snapshots").is_dir():   # second copy: images sit beside the database
                image_folder = src.parent / "snapshots"
                images_needed = sum(size for _src, _dest, size in _missing_images(image_folder))
        else:
            return False

        ok, why = _is_valid_study_db(staged)
        if not ok:
            print(f"[Restore Error] Backup rejected: {why}")
            return False
        _keep_local_settings(staged)

        # Everything that will be written from here on must fit, before anything is replaced:
        # the safety backup of the current database and the slide images
        current = Path(DB_PATH).stat().st_size if Path(DB_PATH).exists() else 0
        if problem := _not_enough_space(current + images_needed):
            return refuse(problem)

        # Safety net for the current state, then atomic swap
        if Path(DB_PATH).exists():
            if not create_automatic_backup(reason="pre_restore"):
                _quarantine_database("pre_restore")
        checkpoint_wal()
        for side in _sidecars(Path(DB_PATH)):
            side.unlink(missing_ok=True)
        os.replace(staged, DB_PATH)

        if snapshot_members:
            SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(src, "r") as zf:
                for info in snapshot_members:
                    target_snap = SNAPSHOT_DIR / _basename(info.filename)
                    if target_snap.exists() or target_snap.parent != SNAPSHOT_DIR:
                        continue
                    # One damaged picture is skipped: the restored database is already in place
                    try:
                        with zf.open(info) as zf_in, open(target_snap, "xb") as f_out:
                            shutil.copyfileobj(zf_in, f_out)
                    except FileExistsError:
                        continue                      # appeared meanwhile: never overwritten
                    except (OSError, zipfile.BadZipFile) as e:
                        print(f"[Restore Warning] image not restored: {target_snap.name}: {e}")
                        target_snap.unlink(missing_ok=True)
        if image_folder is not None:
            _restore_missing_images(image_folder)

        init_db()
        _run_data_migrations()
        return True
    except (OSError, sqlite3.Error, zipfile.BadZipFile) as e:
        print(f"[Restore Error] {e}")
        return False
    finally:
        staged.unlink(missing_ok=True)


# Settings that belong to this computer rather than to the library's content. A restored backup
# (an older state, another computer's, or a file someone else made) keeps the current values:
# otherwise it could choose where the second copy of the whole library is sent.
LOCAL_SETTINGS = "offsite_backup_*"          # GLOB pattern over settings.key


def _keep_local_settings(staged: Path):
    """Gives the restore candidate this library's own LOCAL_SETTINGS (none if there are none)."""
    current = []
    if Path(DB_PATH).exists():
        try:
            with _open(timeout=10.0) as conn:
                current = [tuple(r) for r in conn.execute(
                    "SELECT key, value FROM settings WHERE key GLOB ?", (LOCAL_SETTINGS,))]
        except sqlite3.Error:
            current = []          # a damaged library is being replaced: the second copy starts off
    with _open(staged, timeout=10.0) as conn:
        conn.execute("DELETE FROM settings WHERE key GLOB ?", (LOCAL_SETTINGS,))
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", current)


# Names Windows keeps for devices, even with an extension ("NUL.png" is the null device there)
_WINDOWS_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                         *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def _safe_snapshot_name(name: str) -> bool:
    """A plain file name for the snapshot folder. No ':' (Windows reads "C:x.png" as a path on drive
    C: and "x:y.png" as a hidden stream of x), no control characters, not hidden, not a Windows
    device name (CON, NUL, COM1, ... with any extension)."""
    return (bool(name) and not name.startswith(".") and ":" not in name
            and not any(ord(c) < 32 for c in name)
            and name.split(".")[0].rstrip(" ").upper() not in _WINDOWS_DEVICE_NAMES)


def _is_restorable_snapshot(info: zipfile.ZipInfo) -> bool:
    name = _basename(info.filename)
    return (not info.is_dir()
            and "snapshots/" in info.filename.replace("\\", "/")
            and _safe_snapshot_name(name)
            and Path(name).suffix.lower() in IMAGE_EXTENSIONS
            and info.file_size <= MAX_RESTORE_IMAGE_BYTES)


# --- Schema --------------------------------------------------------------------

def init_db():
    """Initializes SQLite schema and creates tables/indexes (idempotent, non-destructive)."""
    with _open() as conn:
        cursor = conn.cursor()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            pass

        # Playlists table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                folder_path TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_accessed TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Videos table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                title TEXT NOT NULL,
                file_name TEXT NOT NULL,
                duration_ms INTEGER DEFAULT 0,
                last_position_ms INTEGER DEFAULT 0,
                progress_pct REAL DEFAULT 0.0,
                is_completed INTEGER DEFAULT 0,
                play_count INTEGER DEFAULT 0,
                last_watched TIMESTAMP,
                sort_order INTEGER DEFAULT 0,
                UNIQUE(playlist_id, file_path),
                FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE
            )
        """)

        # Notes / Bookmarks table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                note_text TEXT NOT NULL,
                snapshot_path TEXT,
                tags TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
            )
        """)

        # Safe column migrations for existing databases
        existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(notes)")}
        for col, ddl in (("snapshot_path", "TEXT"), ("tags", "TEXT DEFAULT ''"), ("updated_at", "TIMESTAMP")):
            if col not in existing_cols:
                cursor.execute(f"ALTER TABLE notes ADD COLUMN {col} {ddl}")

        # Course-wide persistent general notes table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS course_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER UNIQUE NOT NULL,
                note_text TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE
            )
        """)

        # More notebooks per course (the first one, "Course Overview", stays in course_notes so
        # older backups and older versions of the player keep working with it)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS extra_notebooks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                note_text TEXT NOT NULL DEFAULT '',
                position INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE
            )
        """)

        # Key-Value Settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        # Indexes for fast filtering on large 200+ video lists
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_playlist ON videos(playlist_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_completed ON videos(is_completed)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_video ON notes(video_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_timestamp ON notes(timestamp_ms)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_course_notes_pl ON course_notes(playlist_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_extra_notebooks_pl ON extra_notebooks(playlist_id, position)")


def _run_data_migrations():
    """One-time, idempotent data repairs (each guarded by a settings flag)."""
    with get_connection() as conn:
        flag = conn.execute("SELECT value FROM settings WHERE key = 'migration_tags_in_snapshot_v1'").fetchone()
        if flag is None:
            # An older add_note() signature stored hashtags in snapshot_path, hiding them.
            rows = conn.execute(
                "SELECT id, snapshot_path, tags FROM notes WHERE snapshot_path LIKE '#%'"
            ).fetchall()
            for r in rows:
                raw = (r["snapshot_path"] or "").strip()
                if "/" in raw or "\\" in raw:
                    continue
                moved = ", ".join(t for t in raw.split() if t)
                existing = (r["tags"] or "").strip()
                tags = f"{existing}, {moved}" if existing else moved
                conn.execute("UPDATE notes SET tags = ?, snapshot_path = NULL WHERE id = ?", (tags, r["id"]))
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('migration_tags_in_snapshot_v1', ?)",
                         (str(len(rows)),))


# --- Path helpers --------------------------------------------------------------

def _basename(path: str) -> str:
    """File name of a path written on ANY OS (Windows backslashes are not separators on Linux)."""
    return re.split(r"[\\/]", str(path).rstrip("\\/"))[-1] if path else ""


def _is_local_absolute(path: str) -> bool:
    """True if `path` is an absolute path on THIS operating system (e.g. not 'E:\\x' on Linux)."""
    return bool(path) and os.path.isabs(path) and (os.name == "nt" or not re.match(r"^[A-Za-z]:[\\/]", path))


def safe_filename(name: str, fallback: str = "untitled", max_len: int = 120) -> str:
    """Turns a course/lesson title into a safe single path component."""
    cleaned = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", str(name or ""))
    # Trimmed after shortening: Windows drops a trailing dot or space from a file name
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")[:max_len].strip(" .")
    return cleaned or fallback


def _md_slug(text: str) -> str:
    """GitHub-style heading anchor."""
    slug = re.sub(r"[^\w\- ]", "", text.lower(), flags=re.UNICODE)
    return slug.replace(" ", "-")


# --- Playlist Operations ---

def course_title_in_use(title: str, except_id: int = None) -> bool:
    """True when another course already has this name (case and the Turkish I / ı / İ / i are
    ignored, as in the searches): two courses of one name cannot be told apart in the lists."""
    key = search_fold((title or "").strip())
    with get_connection() as conn:
        rows = conn.execute("SELECT id, title FROM playlists").fetchall()
    return any(r["id"] != except_id and search_fold((r["title"] or "").strip()) == key for r in rows)


def free_course_title(title: str) -> str:
    """`title`, or "title (2)", "title (3)", ... when that name is taken: for courses named
    after their folder (two folders called "Week 1" or "Videos" made two courses of one name)."""
    base = (title or "").strip() or "Course"
    with get_connection() as conn:
        taken = {search_fold((r[0] or "").strip()) for r in conn.execute("SELECT title FROM playlists")}
    name, n = base, 2
    while search_fold(name) in taken:
        name, n = f"{base} ({n})", n + 1
    return name


def create_playlist(title: str, folder_path: str = None, unique_title: bool = False) -> int:
    """A new course. `unique_title`: the name is numbered when another course has it (names that
    come from a folder; a name the user typed is asked about instead, ui.custom_dialogs)."""
    title = free_course_title(title) if unique_title else title.strip()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO playlists (title, folder_path, last_accessed) VALUES (?, ?, CURRENT_TIMESTAMP)",
            (title, folder_path)
        )
        return cursor.lastrowid


def get_all_playlists() -> list:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM playlists ORDER BY last_accessed DESC, id DESC")
        return [dict(row) for row in cursor.fetchall()]


def get_playlist(playlist_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def touch_playlist(playlist_id: int):
    with get_connection() as conn:
        conn.execute("UPDATE playlists SET last_accessed = CURRENT_TIMESTAMP WHERE id = ?", (playlist_id,))


def course_study_data(playlist_id: int) -> dict:
    """What deleting or resetting a course would lose, for its confirmation: the number of lesson
    notes, of notebooks with text, and of lessons with any progress."""
    with get_connection() as conn:
        notes = conn.execute("SELECT COUNT(*) FROM notes n JOIN videos v ON v.id = n.video_id "
                             "WHERE v.playlist_id = ?", (playlist_id,)).fetchone()[0]
        watched = conn.execute("SELECT COUNT(*) FROM videos WHERE playlist_id = ? AND "
                               "(is_completed = 1 OR progress_pct > 0 OR last_position_ms > 0)",
                               (playlist_id,)).fetchone()[0]
    books = len(extra_notebooks_with_text(playlist_id)) + bool((get_course_notebook(playlist_id) or "").strip())
    return {"notes": int(notes), "notebooks": int(books), "watched": int(watched)}


def delete_playlist(playlist_id: int):
    """Deletes a course and (via ON DELETE CASCADE) its lesson notes. Callers take a backup first."""
    with get_connection() as conn:
        conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))


def rename_playlist(playlist_id: int, new_title: str):
    with get_connection() as conn:
        conn.execute("UPDATE playlists SET title = ? WHERE id = ?", (new_title.strip(), playlist_id))


def set_playlist_folder(playlist_id: int, folder_path: str):
    """Binds a local directory path to a course playlist for automatic folder syncing."""
    with get_connection() as conn:
        conn.execute("UPDATE playlists SET folder_path = ? WHERE id = ?", (folder_path, playlist_id))


def get_playlist_folder(playlist_id: int) -> str:
    """Returns the bound directory of a playlist, or derives it from existing local video files.

    Only real absolute directories on this OS qualify, so Windows paths from an imported
    database can never resolve to the current working directory.
    """
    playlist = get_playlist(playlist_id)
    if not playlist:
        return ""
    folder = playlist.get("folder_path")
    if folder and _is_local_absolute(folder) and os.path.isdir(folder):
        return folder

    lessons = get_videos(playlist_id)
    for v in lessons:
        fp = v["file_path"]
        if not _is_local_absolute(fp):
            continue
        parent = os.path.dirname(fp)
        if parent and os.path.isdir(parent):
            derived_folder = str(Path(parent).resolve())
            # Only a course that holds the whole folder (every video and audio file in it, apart
            # from lessons removed from the course) follows it from now on. A course built by
            # hand from a few files (+ Add Videos) was tied to its first file's folder, and every
            # other video there joined it the next time it was opened.
            if not _holds_whole_folder(playlist_id, derived_folder, lessons):
                return ""
            set_playlist_folder(playlist_id, derived_folder)
            return derived_folder
    return ""


def _holds_whole_folder(playlist_id: int, folder: str, lessons: list) -> bool:
    """True when every media file directly in `folder` is a lesson of the course (or one the
    user removed from it)."""
    have = {_lesson_path_key(str(Path(v["file_path"]).resolve())) for v in lessons
            if _is_local_absolute(v["file_path"])}
    with get_connection() as conn:
        removed = _removed_lessons(conn, playlist_id)
    try:
        names = [e for e in os.scandir(folder) if e.is_file() and Path(e.name).suffix.lower() in SUPPORTED_EXTENSIONS]
    except OSError:
        return False
    for entry in names:
        path = str(Path(entry.path).resolve())
        if _lesson_path_key(path) not in have and not (_removal_keys(path, "") & removed):
            return False
    return True


def _folder_key(folder: str) -> str:
    return unicodedata.normalize("NFC", os.path.normcase(os.path.normpath(os.path.abspath(folder))))


def course_for_folder(folder: str):
    """The id of the course whose folder is `folder` (written differently counts too), or None."""
    if not folder:
        return None
    wanted = _folder_key(folder)
    for p in get_all_playlists():
        fp = p.get("folder_path")
        if fp and _is_local_absolute(fp) and _folder_key(fp) == wanted:
            return p["id"]
    return None


def _scan_media_files(folder_path: str) -> list[str]:
    found = []
    for root, _, files in os.walk(folder_path):
        for f in files:
            if Path(f).suffix.lower() in SUPPORTED_EXTENSIONS:
                found.append(os.path.join(root, f))
    return found


def sync_playlist_from_folder(playlist_id: int) -> tuple[int, str]:
    """
    Scans the bound folder for this playlist and adds any newly added video files (not the ones
    the user removed from the course).
    Preserves all existing watch progress, timestamps, study notes, and bookmarks.
    Returns (added_count, folder_path).
    """
    folder_path = get_playlist_folder(playlist_id)
    if not folder_path or not os.path.isdir(folder_path):
        return 0, folder_path

    discovered_files = _scan_media_files(folder_path)
    if not discovered_files:
        return 0, folder_path

    added_count = add_videos_to_playlist(playlist_id, discovered_files, keep_removed_out=True)
    return added_count, folder_path


# Lessons the user removed from a course stay out of it when its folder is read again (opening the
# course, Sync, importing the folder): they used to come back the next time the course was opened.
# Adding the file by hand (Add Videos, opening that file) brings it back. Stored per course as the
# path inside the course folder (so it holds after the course was moved to another drive) and the
# full path.
REMOVED_LESSONS_SETTING = "removed_lessons:{}"


def _removal_keys(path: str, course_folder: str) -> set:
    keys = {"path:" + _lesson_path_key(path)}
    if course_folder:
        root = _lesson_path_key(course_folder).rstrip("/") + "/"
        full = _lesson_path_key(path)
        if full.startswith(root):
            keys.add("in:" + full[len(root):])
    return keys


def _removed_lessons(conn, playlist_id: int) -> set:
    row = conn.execute("SELECT value FROM settings WHERE key = ?",
                       (REMOVED_LESSONS_SETTING.format(int(playlist_id)),)).fetchone()
    try:
        keys = json.loads(row[0]) if row and row[0] else []
    except ValueError:
        keys = []
    return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()


def _store_removed_lessons(conn, playlist_id: int, keys: set):
    key = REMOVED_LESSONS_SETTING.format(int(playlist_id))
    if keys:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                     (key, json.dumps(sorted(keys), ensure_ascii=False)))
    else:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def relocate_playlist(playlist_id: int, new_folder: str) -> dict:
    """Re-links lessons whose files are missing (moved drive, Windows -> Linux migration)
    to files inside `new_folder`, keeping all progress and notes.

    Matching order: same relative path under the old course folder, then a unique file name.
    Returns {"relinked", "already_ok", "missing", "conflicts"}.
    """
    result = {"relinked": 0, "already_ok": 0, "missing": 0, "conflicts": 0}
    playlist = get_playlist(playlist_id)
    if not playlist or not os.path.isdir(new_folder):
        return result
    new_folder = str(Path(new_folder).resolve())

    by_name: dict[str, list[str]] = {}
    for f in _scan_media_files(new_folder):
        by_name.setdefault(unicodedata.normalize("NFC", os.path.basename(f)).lower(), []).append(f)

    old_root = (playlist.get("folder_path") or "").replace("\\", "/").rstrip("/")
    create_automatic_backup(reason="pre_relocate")

    with get_connection() as conn:
        rows = conn.execute("SELECT id, file_path FROM videos WHERE playlist_id = ?", (playlist_id,)).fetchall()
        for r in rows:
            old_path = r["file_path"]
            if _is_local_absolute(old_path) and os.path.isfile(old_path):
                result["already_ok"] += 1
                continue

            candidate = None
            norm_old = old_path.replace("\\", "/")
            if old_root and norm_old.lower().startswith(old_root.lower() + "/"):
                rel = norm_old[len(old_root) + 1:]
                probe = os.path.join(new_folder, *rel.split("/"))
                if os.path.isfile(probe):
                    candidate = probe
            if candidate is None:
                matches = by_name.get(unicodedata.normalize("NFC", _basename(old_path)).lower(), [])
                if len(matches) == 1:
                    candidate = matches[0]
            if candidate is None:
                result["missing"] += 1
                continue

            clash = conn.execute(
                "SELECT v.id, v.progress_pct, (SELECT COUNT(*) FROM notes n WHERE n.video_id = v.id) AS n_notes "
                "FROM videos v WHERE v.playlist_id = ? AND v.file_path = ? AND v.id != ?",
                (playlist_id, candidate, r["id"])
            ).fetchone()
            if clash:
                # A duplicate row was created by a sync before relinking. Drop it only if it
                # carries no study data; otherwise leave both untouched.
                if clash["n_notes"] == 0 and (clash["progress_pct"] or 0) == 0:
                    conn.execute("DELETE FROM videos WHERE id = ?", (clash["id"],))
                else:
                    result["conflicts"] += 1
                    continue
            conn.execute("UPDATE videos SET file_path = ? WHERE id = ?", (candidate, r["id"]))
            result["relinked"] += 1

        # The course's folder changes only when lessons were found there. A folder chosen by
        # mistake (nothing matched) used to become the course's folder anyway: the next time the
        # course opened, its folder was read and every video in it joined the course.
        if result["relinked"]:
            conn.execute("UPDATE playlists SET folder_path = ? WHERE id = ?", (new_folder, playlist_id))
    return result


def count_missing_files(playlist_id: int) -> int:
    """Number of lessons whose media file does not exist on this computer."""
    return sum(1 for v in get_videos(playlist_id)
               if not (_is_local_absolute(v["file_path"]) and os.path.isfile(v["file_path"])))


# --- Merging a course into another --------------------------------------------
# Typical case: a small course holds some lessons of a big one (15 of 150) and was studied on its
# own. Merging moves its notes and progress onto the big course's copies of those lessons.

SAME_DURATION_TOLERANCE_MS = 1000   # ffmpeg and LibVLC report the same file up to ~1 ms apart


def _lesson_path_key(path: str) -> str:
    """Comparable form of a stored lesson path (Windows paths compare case-insensitively)."""
    p = unicodedata.normalize("NFC", str(path or "")).replace("\\", "/")
    return p.lower() if (os.name == "nt" or re.match(r"^[A-Za-z]:/", p)) else p


def _lesson_name_key(path: str) -> str:
    return unicodedata.normalize("NFC", _basename(path)).lower()


def _match_lessons(source_rows, target_rows) -> tuple[dict, list, int]:
    """Pairs each lesson of one course with the same lesson in another course.

    Same file path first; then the same file name if the target holds it once (the same video in
    another folder, e.g. on another drive). When the target holds the name several times, only
    the single copy with the same duration matches. Returns ({source lesson id: target lesson
    id}, [source rows without a match], number of those that matched several lessons).
    """
    by_path = {_lesson_path_key(t["file_path"]): t for t in target_rows}
    by_name = {}
    for t in target_rows:
        by_name.setdefault(_lesson_name_key(t["file_path"]), []).append(t)

    pairs, unmatched, ambiguous = {}, [], 0
    for s in source_rows:
        match = by_path.get(_lesson_path_key(s["file_path"]))
        if match is None:
            same_name = by_name.get(_lesson_name_key(s["file_path"]), [])
            if len(same_name) > 1:
                dur = s["duration_ms"] or 0
                same_dur = [t for t in same_name
                            if dur > 0 and abs((t["duration_ms"] or 0) - dur) <= SAME_DURATION_TOLERANCE_MS]
                if len(same_dur) == 1:
                    match = same_dur[0]
                else:
                    ambiguous += 1
            elif same_name:
                match = same_name[0]
        if match is None:
            unmatched.append(s)
        else:
            pairs[s["id"]] = match["id"]
    return pairs, unmatched, ambiguous


def _note_identity(n) -> tuple:
    """Two notes with the same time, text, tags and slides are the same note (merging twice
    must not duplicate anything)."""
    raw = (n["snapshot_path"] or "").replace("\n", "||")
    slides = tuple(sorted(_basename(p.strip()).lower() for p in raw.split("||") if p.strip()))
    return (n["timestamp_ms"], (n["note_text"] or "").strip(), (n["tags"] or "").strip(), slides)


def _merged_progress(target: dict, source) -> dict:
    """Progress of a lesson studied in two courses. It is never lowered (like the default progress
    mode, which keeps the highest watched percentage); the resume point is the one watched last."""
    merged = dict(target)
    if (source["last_watched"] or "") > (target["last_watched"] or ""):
        merged["last_position_ms"] = source["last_position_ms"] or 0
        merged["last_watched"] = source["last_watched"]
    merged["progress_pct"] = max(target["progress_pct"] or 0.0, source["progress_pct"] or 0.0)
    merged["is_completed"] = max(target["is_completed"] or 0, source["is_completed"] or 0)
    if not (target["duration_ms"] or 0) > 0:
        merged["duration_ms"] = source["duration_ms"] or 0
    merged["play_count"] = max(target["play_count"] or 0, source["play_count"] or 0)   # merging twice changes nothing
    return merged


def _merge_plan(conn, source_id: int, target_id: int) -> dict:
    """Works out a merge without writing anything. Keys starting with "_" carry the rows."""
    pls = {r["id"]: r for r in conn.execute(
        "SELECT id, title FROM playlists WHERE id IN (?, ?)", (source_id, target_id))}
    if source_id == target_id or len(pls) != 2:
        raise ValueError(tr("Pick two different courses that still exist."))

    order = " ORDER BY sort_order ASC, id ASC"
    src = conn.execute("SELECT * FROM videos WHERE playlist_id = ?" + order, (source_id,)).fetchall()
    tgt = conn.execute("SELECT * FROM videos WHERE playlist_id = ?" + order, (target_id,)).fetchall()
    pairs, unmatched, ambiguous = _match_lessons(src, tgt)

    notes = {}
    for n in conn.execute(
            "SELECT n.* FROM notes n JOIN videos v ON v.id = n.video_id WHERE v.playlist_id IN (?, ?) "
            "ORDER BY n.timestamp_ms ASC, n.id ASC", (source_id, target_id)):
        notes.setdefault(n["video_id"], []).append(n)

    tgt_by_id = {t["id"]: t for t in tgt}
    progress, known, moves, duplicates = {}, {}, [], 0
    for s in src:
        t_id = pairs.get(s["id"])
        if t_id is None:
            continue
        progress[t_id] = _merged_progress(progress.get(t_id) or dict(tgt_by_id[t_id]), s)
        keys = known.setdefault(t_id, {_note_identity(n) for n in notes.get(t_id, [])})
        for n in notes.get(s["id"], []):
            key = _note_identity(n)
            if key in keys:
                duplicates += 1
            else:
                keys.add(key)
                moves.append((n["id"], t_id))

    changed = {}
    for t_id, state in progress.items():
        old = tgt_by_id[t_id]
        if any(state[k] != old[k] for k in ("last_position_ms", "progress_pct", "is_completed",
                                             "duration_ms", "last_watched", "play_count")):
            changed[t_id] = state
    forward = sum(1 for t_id, st in changed.items()
                  if st["is_completed"] > (tgt_by_id[t_id]["is_completed"] or 0)
                  or st["progress_pct"] > (tgt_by_id[t_id]["progress_pct"] or 0.0))

    def _notebook(pid):
        row = conn.execute("SELECT note_text FROM course_notes WHERE playlist_id = ?", (pid,)).fetchone()
        return (row["note_text"] if row else "") or ""
    src_nb, tgt_nb = _notebook(source_id).strip(), _notebook(target_id)
    extra_books = _extra_notebooks_to_merge(conn, source_id, target_id, pls[source_id]["title"])

    return {
        "source_id": source_id, "target_id": target_id,
        "source_title": pls[source_id]["title"], "target_title": pls[target_id]["title"],
        "lessons": len(src), "target_lessons": len(tgt),
        "matched": len(pairs), "added": len(unmatched), "ambiguous": ambiguous,
        "listed_twice": len(pairs) - len(set(pairs.values())),   # entries that are the same video
        "progress_forward": forward, "progress_updated": len(changed),
        "notes": sum(len(notes.get(s["id"], [])) for s in src),
        "notes_moved": len(moves), "notes_duplicate": duplicates,
        "notes_with_added_lessons": sum(len(notes.get(s["id"], [])) for s in unmatched),
        "notebook": bool(src_nb) and src_nb not in tgt_nb,
        "extra_notebooks": len(extra_books),
        "_pairs": pairs, "_unmatched": unmatched, "_moves": moves, "_progress": changed,
        "_notebook_text": src_nb, "_target_notebook": tgt_nb, "_extra_books": extra_books,
    }


def _extra_notebooks_to_merge(conn, source_id: int, target_id: int, source_title: str) -> list[dict]:
    """The source's extra notebooks the target does not already hold identically, each with the
    title it gets there ("<title> (from <source>)" when the target has a notebook of that name)."""
    target = [(r["title"], r["note_text"] or "") for r in conn.execute(
        "SELECT title, note_text FROM extra_notebooks WHERE playlist_id = ?", (target_id,))]
    titles = {t for t, _ in target}
    out = []
    for r in conn.execute("SELECT * FROM extra_notebooks WHERE playlist_id = ? ORDER BY position, id",
                          (source_id,)):
        b = dict(r)
        suffixed = f'{b["title"]} (from {source_title})'[:NOTEBOOK_TITLE_MAX]
        if any(text == (b["note_text"] or "") and t in (b["title"], suffixed) for t, text in target):
            continue                                  # already there (an earlier merge)
        b["new_title"] = suffixed if b["title"] in titles else b["title"]
        titles.add(b["new_title"])
        out.append(b)
    return out


def merge_candidates(source_id: int) -> list[dict]:
    """The other courses, those sharing the most lessons with `source_id` first."""
    with get_connection() as conn:
        src = conn.execute("SELECT * FROM videos WHERE playlist_id = ?", (source_id,)).fetchall()
        out = []
        for p in conn.execute("SELECT id, title FROM playlists WHERE id != ? "
                              "ORDER BY last_accessed DESC, id DESC", (source_id,)).fetchall():
            tgt = conn.execute("SELECT * FROM videos WHERE playlist_id = ?", (p["id"],)).fetchall()
            # distinct lessons: two entries of the small course can be the same video
            out.append({"id": p["id"], "title": p["title"], "lessons": len(tgt),
                        "shared": len(set(_match_lessons(src, tgt)[0].values()))})
    out.sort(key=lambda c: -c["shared"])   # stable: recently used first among equals
    return out


def plan_course_merge(source_id: int, target_id: int) -> dict:
    """What merge_courses() would do, as counts (nothing is written)."""
    with get_connection() as conn:
        plan = _merge_plan(conn, source_id, target_id)
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def merge_courses(source_id: int, target_id: int, remove_source: bool = True) -> dict:
    """Merges course `source_id` into course `target_id`.

    Lessons the target already holds receive the source's notes (identical notes are not
    duplicated) and the combined progress (`_merged_progress`); lessons it lacks are added at its
    end with their notes and progress; the source's course notebook is appended to the target's
    and its extra notebooks move over (or are copied) as notebooks of the target.
    With `remove_source` the merged course is deleted afterwards (its notes have moved);
    otherwise it stays as it is and the target receives copies.

    A safety backup is taken first and everything happens in one transaction. Returns the plan's
    counts plus "backup", "removed_source" and "video_map": source lesson id -> the lesson that
    now holds its data (lets the player keep saving progress of a lesson that is playing).
    """
    with get_connection() as conn:
        _merge_plan(conn, source_id, target_id)        # validate before writing a backup
    backup = create_automatic_backup(reason="pre_merge")
    if not backup:
        raise RuntimeError(tr("The safety backup could not be written, so nothing was merged."))

    with get_connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        plan = _merge_plan(conn, source_id, target_id)

        for t_id, st in plan["_progress"].items():
            conn.execute(
                "UPDATE videos SET last_position_ms = ?, progress_pct = ?, is_completed = ?, "
                "duration_ms = ?, last_watched = ?, play_count = ? WHERE id = ?",
                (st["last_position_ms"], st["progress_pct"], st["is_completed"], st["duration_ms"],
                 st["last_watched"], st["play_count"], t_id))

        for note_id, t_id in plan["_moves"]:
            if remove_source:
                conn.execute("UPDATE notes SET video_id = ? WHERE id = ?", (t_id, note_id))
            else:
                conn.execute(
                    "INSERT INTO notes (video_id, timestamp_ms, note_text, snapshot_path, tags, created_at, updated_at) "
                    "SELECT ?, timestamp_ms, note_text, snapshot_path, tags, created_at, updated_at "
                    "FROM notes WHERE id = ?", (t_id, note_id))

        video_map = dict(plan["_pairs"])
        order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM videos WHERE playlist_id = ?",
                             (target_id,)).fetchone()[0]
        for s in plan["_unmatched"]:
            order += 1
            if remove_source:
                conn.execute("UPDATE videos SET playlist_id = ?, sort_order = ? WHERE id = ?",
                             (target_id, order, s["id"]))
                video_map[s["id"]] = s["id"]
                continue
            cur = conn.execute(
                "INSERT INTO videos (playlist_id, file_path, title, file_name, duration_ms, last_position_ms, "
                "progress_pct, is_completed, play_count, last_watched, sort_order) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (target_id, s["file_path"], s["title"], s["file_name"], s["duration_ms"],
                 s["last_position_ms"], s["progress_pct"], s["is_completed"], s["play_count"],
                 s["last_watched"], order))
            video_map[s["id"]] = cur.lastrowid
            conn.execute(
                "INSERT INTO notes (video_id, timestamp_ms, note_text, snapshot_path, tags, created_at, updated_at) "
                "SELECT ?, timestamp_ms, note_text, snapshot_path, tags, created_at, updated_at "
                "FROM notes WHERE video_id = ? ORDER BY id", (cur.lastrowid, s["id"]))

        if plan["notebook"]:
            heading = f'## From the course "{plan["source_title"]}" (merged {datetime.now():%Y-%m-%d})'
            old = plan["_target_notebook"].rstrip()
            text = (old + "\n\n" if old else "") + heading + "\n\n" + plan["_notebook_text"]
            conn.execute(
                "INSERT INTO course_notes (playlist_id, note_text, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(playlist_id) DO UPDATE SET note_text = excluded.note_text, "
                "updated_at = CURRENT_TIMESTAMP", (target_id, text))

        if plan["_extra_books"]:
            pos = conn.execute("SELECT COALESCE(MAX(position), 0) FROM extra_notebooks WHERE playlist_id = ?",
                               (target_id,)).fetchone()[0]
            for b in plan["_extra_books"]:
                pos += 1
                if remove_source:      # moved before the source is deleted (its rows cascade)
                    conn.execute("UPDATE extra_notebooks SET playlist_id = ?, title = ?, position = ? WHERE id = ?",
                                 (target_id, b["new_title"], pos, b["id"]))
                else:
                    conn.execute("INSERT INTO extra_notebooks (playlist_id, title, note_text, position, created_at, "
                                 "updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                                 (target_id, b["new_title"], b["note_text"], pos, b["created_at"], b["updated_at"]))

        if remove_source:
            # Only notes the target already holds identically may be left behind
            left = conn.execute("SELECT COUNT(*) FROM notes n JOIN videos v ON v.id = n.video_id "
                                "WHERE v.playlist_id = ?", (source_id,)).fetchone()[0]
            if left != plan["notes_duplicate"]:
                raise RuntimeError(tr("Merge check failed ({count} notes left behind); nothing was changed.").format(count=left))
            conn.execute("DELETE FROM playlists WHERE id = ?", (source_id,))
        conn.execute("UPDATE playlists SET last_accessed = CURRENT_TIMESTAMP WHERE id = ?", (target_id,))

    result = {k: v for k, v in plan.items() if not k.startswith("_")}
    result.update(backup=backup, removed_source=bool(remove_source), video_map=video_map)
    return result


# --- Video Operations ---

def add_videos_to_playlist(playlist_id: int, file_paths: list, keep_removed_out: bool = False) -> int:
    """Adds a batch of video paths to a playlist with natural sort order. Files the user chose
    themselves are added even if they were removed from the course before (and no longer count
    as removed); with `keep_removed_out` (a folder read again) removed lessons stay out."""
    if not file_paths:
        return 0

    # Folder by folder, each in natural order ("Section 2/01 Setup" after "Section 1/12 Summary"):
    # sorting by the file name alone interleaved a course whose sections each start at "01"
    sorted_paths = sorted(file_paths, key=lambda p: [natural_sort_key(part) for part in Path(p).parts])

    with get_connection() as conn:
        cursor = conn.cursor()
        row = cursor.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM videos WHERE playlist_id = ?", (playlist_id,)
        ).fetchone()
        max_order = row[0] if row else 0
        removed = _removed_lessons(conn, playlist_id)
        folder_row = conn.execute("SELECT folder_path FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        course_folder = (folder_row[0] or "") if folder_row else ""
        still_removed = set(removed)

        added_count = 0
        for p in sorted_paths:
            path_obj = Path(p)
            if removed:
                keys = _removal_keys(str(path_obj.resolve()), course_folder)
                if keys & removed:
                    if keep_removed_out:
                        continue
                    still_removed -= keys
            max_order += 1
            try:
                cursor.execute("""
                    INSERT INTO videos (playlist_id, file_path, title, file_name, sort_order)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(playlist_id, file_path) DO NOTHING
                """, (playlist_id, str(path_obj.resolve()), path_obj.stem, path_obj.name, max_order))
                if cursor.rowcount > 0:
                    added_count += 1
            except sqlite3.Error as e:
                print(f"[Add Video Warning] {p}: {e}")
        if still_removed != removed:
            _store_removed_lessons(conn, playlist_id, still_removed)
        return added_count


def get_videos(playlist_id: int, filter_type: str = "all", search_query: str = "") -> list:
    """Fetches videos for a playlist with optional filter and search query."""
    with get_connection() as conn:
        cursor = conn.cursor()
        query = """
            SELECT v.*, COUNT(n.id) as notes_count
            FROM videos v
            LEFT JOIN notes n ON v.id = n.video_id
            WHERE v.playlist_id = ?
        """
        params = [playlist_id]

        if filter_type == "unwatched":
            query += " AND v.progress_pct < 5.0 AND v.is_completed = 0"
        elif filter_type == "in_progress":
            query += " AND v.progress_pct >= 5.0 AND v.is_completed = 0"
        elif filter_type == "completed":
            query += " AND v.is_completed = 1"

        if search_query and search_query.strip():
            query += (" AND (search_fold(v.title) LIKE ? ESCAPE '\\' "
                      "OR search_fold(v.file_name) LIKE ? ESCAPE '\\')")
            like_str = _contains_pattern(search_query)
            params.extend([like_str, like_str])

        query += " GROUP BY v.id ORDER BY v.sort_order ASC, v.id ASC"
        cursor.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def get_video_by_id(video_id: int):
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT v.*, COUNT(n.id) as notes_count
            FROM videos v
            LEFT JOIN notes n ON v.id = n.video_id
            WHERE v.id = ?
            GROUP BY v.id
        """, (video_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def _read_setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def update_video_progress(video_id: int, last_position_ms: int, duration_ms: int = None, auto_complete_threshold: float = None):
    """Updates playback position. Supports both strict current position and highest progress modes."""
    with get_connection() as conn:
        cursor = conn.cursor()

        if duration_ms and duration_ms > 0:
            cursor.execute("UPDATE videos SET duration_ms = ? WHERE id = ? AND duration_ms <= 0", (duration_ms, video_id))

        cursor.execute("SELECT duration_ms, progress_pct, is_completed FROM videos WHERE id = ?", (video_id,))
        row = cursor.fetchone()
        if not row:
            return

        cur_duration = duration_ms if (duration_ms and duration_ms > 0) else row["duration_ms"]
        is_completed = row["is_completed"]

        threshold = auto_complete_threshold
        if threshold is None:
            threshold = _number(_read_setting(conn, "auto_complete_threshold", "90.0"), 90.0)
        strict_mode = _read_setting(conn, "strict_progress_mode", "false").lower() == "true"

        progress_pct = float(row["progress_pct"] or 0.0)
        if cur_duration > 0 and last_position_ms >= 0:
            new_pct = min(100.0, max(0.0, (last_position_ms / float(cur_duration)) * 100.0))
            if strict_mode:
                # Strict mode: Video progress matches exact position where left off
                progress_pct = new_pct
                is_completed = 1 if progress_pct >= threshold else 0
            else:
                # Default mode: Preserves highest watched percentage & completed status
                progress_pct = max(progress_pct, new_pct)
                if progress_pct >= threshold:
                    is_completed = 1

        cursor.execute("""
            UPDATE videos
            SET last_position_ms = ?,
                duration_ms = CASE WHEN duration_ms <= 0 AND ? > 0 THEN ? ELSE duration_ms END,
                progress_pct = ?,
                is_completed = ?,
                last_watched = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (last_position_ms, cur_duration, cur_duration, round(progress_pct, 1), is_completed, video_id))


def progress_rules() -> tuple[bool, float]:
    """The stored progress rules: (strict progress mode, auto-complete threshold in %)."""
    return (get_setting("strict_progress_mode", "false").lower() == "true",
            get_float_setting("auto_complete_threshold", 90.0))


def _recalculated_progress(conn, strict_mode: bool, threshold: float) -> list[tuple]:
    """(id, old pct, old completed, new pct, new completed) of every lesson with a duration, as
    the given rules would store them."""
    rows = []
    for v in conn.execute("SELECT id, duration_ms, last_position_ms, progress_pct, is_completed "
                          "FROM videos WHERE duration_ms > 0"):
        old_pct = float(v["progress_pct"] or 0.0)
        new_pct = min(100.0, max(0.0, ((v["last_position_ms"] or 0) / float(v["duration_ms"])) * 100.0))
        pct = round(new_pct if strict_mode else max(old_pct, new_pct), 1)
        rows.append((v["id"], old_pct, int(v["is_completed"] or 0), pct, 1 if pct >= threshold else 0))
    return rows


def preview_progress_recalculation(strict_mode: bool, threshold: float) -> dict:
    """What recalculate_all_progress() with these rules would change, without changing anything:
    the number of lessons whose progress would go down, that would lose / gain their completed
    mark."""
    with get_connection() as conn:
        rows = _recalculated_progress(conn, strict_mode, threshold)
    return {"progress_lower": sum(1 for _, old, _, new, _ in rows if new < round(old, 1)),
            "completion_lost": sum(1 for _, _, old, _, new in rows if old and not new),
            "completion_added": sum(1 for _, _, old, _, new in rows if new and not old)}


def recalculate_all_progress(strict_mode: bool = None, threshold: float = None):
    """Rewrites every lesson's progress and completed mark by the given progress rules (the stored
    ones by default). Strict mode, or a higher threshold, can lower progress and clear completed
    marks: the Settings dialog runs this only when the rules changed, after asking."""
    stored_strict, stored_threshold = progress_rules()
    strict_mode = stored_strict if strict_mode is None else strict_mode
    threshold = stored_threshold if threshold is None else threshold
    with get_connection() as conn:
        for vid, old_pct, old_comp, pct, comp in _recalculated_progress(conn, strict_mode, threshold):
            if pct != round(old_pct, 1) or comp != old_comp:
                conn.execute("UPDATE videos SET progress_pct = ?, is_completed = ? WHERE id = ?",
                             (pct, comp, vid))


def update_video_duration(video_id: int, duration_ms: int):
    """Sets duration if previously zero or unparsed."""
    if duration_ms <= 0:
        return
    with get_connection() as conn:
        conn.execute("UPDATE videos SET duration_ms = ? WHERE id = ? AND duration_ms <= 0", (duration_ms, video_id))


def mark_video_completed(video_id: int, is_completed: bool = True):
    """Marks a lesson completed (100 %) or not. "Undo Completed" also takes the percentage back to
    where the lesson was left (below the auto-complete limit): it stayed at 100 %, so the next
    progress save marked the lesson completed again at once (default progress mode)."""
    with get_connection() as conn:
        if is_completed:
            conn.execute("UPDATE videos SET is_completed = 1, progress_pct = 100.0 WHERE id = ?", (video_id,))
            return
        row = conn.execute("SELECT duration_ms, last_position_ms, progress_pct FROM videos WHERE id = ?",
                           (video_id,)).fetchone()
        if row is None:
            return
        threshold = _number(_read_setting(conn, "auto_complete_threshold", "90.0"), 90.0)
        pct = float(row["progress_pct"] or 0.0)
        if (row["duration_ms"] or 0) > 0:
            pct = min(pct, 100.0 * (row["last_position_ms"] or 0) / row["duration_ms"])
        pct = max(0.0, min(pct, threshold - 1.0))
        conn.execute("UPDATE videos SET is_completed = 0, progress_pct = ? WHERE id = ?",
                     (round(pct, 1), video_id))


def reset_video_progress(video_id: int):
    with get_connection() as conn:
        conn.execute("""
            UPDATE videos
            SET last_position_ms = 0,
                progress_pct = 0.0,
                is_completed = 0
            WHERE id = ?
        """, (video_id,))


def reset_playlist_progress(playlist_id: int):
    """Resets progress and completed state for all videos in a course."""
    with get_connection() as conn:
        conn.execute("""
            UPDATE videos
            SET last_position_ms = 0,
                progress_pct = 0.0,
                is_completed = 0
            WHERE playlist_id = ?
        """, (playlist_id,))


def delete_video_from_playlist(video_id: int):
    """Removes a lesson (its progress and notes) from its course; the file stays on disk and stays
    out of the course when its folder is read again (REMOVED_LESSONS_SETTING)."""
    with get_connection() as conn:
        row = conn.execute("SELECT v.playlist_id, v.file_path, p.folder_path FROM videos v "
                           "JOIN playlists p ON p.id = v.playlist_id WHERE v.id = ?", (video_id,)).fetchone()
        conn.execute("DELETE FROM videos WHERE id = ?", (video_id,))
        if row is not None:
            removed = _removed_lessons(conn, row["playlist_id"])
            _store_removed_lessons(conn, row["playlist_id"],
                                   removed | _removal_keys(row["file_path"], row["folder_path"] or ""))


def get_playlist_stats(playlist_id: int) -> dict:
    """Calculates overall course stats: completion percentage, total watched time, total duration."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT
                COUNT(*) as total_videos,
                SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END) as completed_videos,
                SUM(CASE WHEN progress_pct >= 5.0 AND is_completed = 0 THEN 1 ELSE 0 END) as in_progress_videos,
                SUM(CASE WHEN progress_pct < 5.0 AND is_completed = 0 THEN 1 ELSE 0 END) as unwatched_videos,
                COALESCE(SUM(duration_ms), 0) as total_duration_ms,
                COALESCE(SUM(CASE WHEN is_completed = 1 THEN duration_ms ELSE last_position_ms END), 0) as watched_duration_ms
            FROM videos
            WHERE playlist_id = ?
        """, (playlist_id,))
        row = cursor.fetchone()
        if not row or row["total_videos"] == 0:
            return {
                "total_videos": 0,
                "completed_videos": 0,
                "in_progress_videos": 0,
                "unwatched_videos": 0,
                "total_duration_ms": 0,
                "watched_duration_ms": 0,
                "completion_pct": 0.0
            }

        total = row["total_videos"]
        completed = row["completed_videos"]
        completion_pct = round((completed / total) * 100.0, 1) if total > 0 else 0.0

        return {
            "total_videos": total,
            "completed_videos": completed,
            "in_progress_videos": row["in_progress_videos"],
            "unwatched_videos": row["unwatched_videos"],
            "total_duration_ms": row["total_duration_ms"],
            "watched_duration_ms": row["watched_duration_ms"],
            "completion_pct": completion_pct
        }


# --- Snapshot Resolution & Study Notes Helpers ---

def resolve_snapshot_path(path: str) -> str | None:
    """Resolves a stored snapshot reference (absolute, moved, or Windows path) to a local image.

    Only image files inside the library are ever returned, so a crafted note or notebook (a
    restored backup from someone else) cannot make the exporters read and embed other files of
    this computer, pictures included. The player copies every picture it keeps into the library
    (captured slides, attached, inserted, pasted and dropped pictures); a stored path elsewhere
    is still found by its file name in the library (an old computer's or a moved library's path).
    """
    if not path or not isinstance(path, str):
        return None
    p = notebook_links.local_path(path)       # a notebook's link target may be a file URL
    if not p or p.startswith("#"):
        return None
    filename = _basename(p)
    if not _safe_snapshot_name(filename) or Path(filename).suffix.lower() not in IMAGE_EXTENSIONS:
        return None

    # 1. Stored path still valid on this machine and inside the library (a network path is
    #    judged from its text first, so one outside the library is never contacted)
    if (_is_local_absolute(p) and picture_reference_allowed(p) and os.path.isfile(p)
            and is_library_image(p)):
        return os.path.abspath(p)

    # 2. Same file name inside the active snapshots directory
    candidate = SNAPSHOT_DIR / filename
    if candidate.is_file():
        return str(candidate.resolve())

    # 3. Legacy location inside the project folder (data written by older builds)
    proj_snap = Path(__file__).resolve().parent / "data" / "snapshots" / filename
    if proj_snap.is_file():
        return str(proj_snap.resolve())

    return None


def is_network_path(ref: str) -> bool:
    """True for a picture reference that leads to another computer: \\\\server\\share\\x.png,
    //server/share/x.png, file://server/share/x.png. Windows opens such a path by contacting the
    server and offering the user's Windows sign-in (NTLM), so a note or notebook from a crafted
    backup could make the player give it away just by showing a picture."""
    s = str(ref or "").strip().replace("\\", "/")
    if s[:5].lower() == "file:":
        s = s[5:]
        if not s.startswith("//"):
            return False
        host, _, rest = s[2:].partition("/")
        return bool(host) or rest.startswith("/")      # file://server/... or file:////server/...
    return s.startswith("//")


def _within_library_text(path: str) -> bool:
    """True if `path` names a place inside the library's snapshot folder (or the legacy one),
    judged from the text alone: nothing is opened, so a network path is not contacted."""
    try:
        target = os.path.normcase(os.path.normpath(path))
    except (TypeError, ValueError):
        return False
    for root in (SNAPSHOT_DIR, Path(__file__).resolve().parent / "data" / "snapshots"):
        r = os.path.normcase(os.path.normpath(str(root))).rstrip("\\/")
        if target.startswith(r + os.sep):
            return True
    return False


def picture_reference_allowed(ref: str) -> bool:
    """A stored picture may be opened where it points when it is on this computer; a network
    path only inside the library (a library folder on a network drive is the user's choice)."""
    return not is_network_path(ref) or _within_library_text(str(ref).strip())


def is_library_image(path: str) -> bool:
    """True if `path` is inside the library's snapshot folder (or the legacy one of older builds):
    images the player may change. Pictures elsewhere stay as they are."""
    try:
        real = Path(os.path.realpath(path))
    except (OSError, ValueError):
        return False
    roots = (Path(os.path.realpath(SNAPSHOT_DIR)),
             Path(os.path.realpath(Path(__file__).resolve().parent / "data" / "snapshots")))
    return any(real == r or r in real.parents for r in roots)


def resolve_all_snapshot_paths(path_str: str) -> list[str]:
    """Universal resolver for single or multiple snapshot paths (separated by || or newlines)."""
    if not path_str or not isinstance(path_str, str):
        return []
    parts = [p.strip() for p in path_str.replace("\n", "||").split("||") if p.strip()]
    resolved = []
    for p in parts:
        res = resolve_snapshot_path(p)
        if res and res not in resolved:
            resolved.append(res)
    return resolved


# A picture link that Qt's editor kept as text: its target had a space (every Mac: "Application
# Support"; C:/Users/student name), so Markdown did not read it as a picture, and Qt saved it back
# escaped ("\![...](...)") and wrapped at a space (a line break inside the path).
# The target of such a text: an absolute path up to a picture file's extension, over single line
# breaks, through brackets of folder names ("Library (2)/"), never into another link. A span
# that is not one file (text after a link to something else) finds no file and stays as it is.
_IMAGE_SUFFIXES = "|".join(sorted(re.escape(e.lstrip(".")) for e in IMAGE_EXTENSIONS))
_TEXT_IMAGE_LINK_RE = re.compile(
    r'\\?!\[([^\]\n]*)\]\('
    r'((?:/|[A-Za-z]:[/\\]|file:)(?:(?!\]\(|!\[)[^\n]|\n(?![ \t]*\n))*?\.(?:' + _IMAGE_SUFFIXES + r')'
    r'|<[^>\n]*>|[^)\n]+)\)', re.IGNORECASE)


def localize_notebook_markdown(text: str) -> str:
    """The notebook's Markdown ready for display: each picture link points to the local file
    (a Windows path after a migration, a moved library: the matching picture in the library)
    and is written so that Markdown reads it (notebook_links.image_link_target: a path with a
    space becomes a file URL). Links that earlier versions turned into text are pictures again."""
    if not text:
        return text or ""

    def _fix(m):
        alt, target = m.group(1), notebook_links.local_path(m.group(2))
        if "\n" in target:                       # wrapped by Qt where the path had a space
            target = re.sub(r"[ \t]*\n[ \t]*", " ", target)
        if _is_local_absolute(target) and picture_reference_allowed(target) and os.path.isfile(target):
            fixed = notebook_links.image_link(target, alt)
        else:
            resolved = resolve_snapshot_path(target)
            if not resolved:
                return m.group(0)                 # not a picture of this library: left as written
            fixed = notebook_links.image_link(Path(resolved).as_posix(), alt)
        if fixed == m.group(0):
            return m.group(0)
        return fixed

    return _TEXT_IMAGE_LINK_RE.sub(_fix, text)


def add_snapshot_to_note(note_id: int, new_snapshot_path: str) -> bool:
    """Appends an additional snapshot path to an existing note, enabling multiple screenshots per note."""
    note = get_note_by_id(note_id)
    if not note:
        return False
    curr_snap = (note.get('snapshot_path') or "").strip()
    if curr_snap:
        existing_snaps = [s.strip() for s in curr_snap.replace("\n", "||").split("||") if s.strip()]
        new_name = _basename(new_snapshot_path)
        if not any(_basename(s) == new_name or s == new_snapshot_path for s in existing_snaps):
            existing_snaps.append(new_snapshot_path)
        updated_snap = "||".join(existing_snaps)
    else:
        updated_snap = new_snapshot_path

    with get_connection() as conn:
        conn.execute(
            "UPDATE notes SET snapshot_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (updated_snap, note_id)
        )
    return True


def remove_snapshot_from_note(note_id: int, snapshot_path_to_remove: str) -> bool:
    """Removes a specific snapshot path from a note."""
    note = get_note_by_id(note_id)
    if not note:
        return False
    curr_snap = (note.get('snapshot_path') or "").strip()
    if not curr_snap:
        return False
    existing_snaps = [s.strip() for s in curr_snap.replace("\n", "||").split("||") if s.strip()]
    target_name = _basename(snapshot_path_to_remove)
    filtered = [s for s in existing_snaps if _basename(s) != target_name and s != snapshot_path_to_remove]
    updated_snap = "||".join(filtered) if filtered else None
    with get_connection() as conn:
        conn.execute(
            "UPDATE notes SET snapshot_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (updated_snap, note_id)
        )
    return True


def set_note_snapshots(note_id: int, snapshot_paths: list[str]):
    """Replaces the full list of slides attached to a note."""
    joined = "||".join(p for p in snapshot_paths if p) or None
    with get_connection() as conn:
        conn.execute("UPDATE notes SET snapshot_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                     (joined, note_id))


def snapshot_to_base64_data_uri(path: str) -> str:
    """Reads a snapshot IMAGE from disk and encodes it as a base64 Data URI for HTML embedding."""
    resolved = resolve_snapshot_path(path)
    if not resolved:
        return ""
    try:
        if os.path.getsize(resolved) > MAX_EMBED_IMAGE_BYTES:
            return ""
        suffix = Path(resolved).suffix.lower()
        mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
                ".bmp": "image/bmp"}.get(suffix, "image/jpeg")
        with open(resolved, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    except OSError:
        return ""


# --- Study Notes & Bookmarks ---

def add_note(video_id: int, timestamp_ms: int, note_text: str, snapshot_path: str = None, tags: str = "") -> int:
    """Adds a note tied to a video timestamp with optional snapshot image and tags."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO notes (video_id, timestamp_ms, note_text, snapshot_path, tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (video_id, timestamp_ms, note_text.strip(), snapshot_path, (tags or "").strip())
        )
        return cursor.lastrowid


def update_note(note_id: int, note_text: str, tags: str = None, snapshot_path: str = None) -> bool:
    """Updates an existing note's text, tags, or snapshot."""
    with get_connection() as conn:
        cursor = conn.cursor()
        if tags is not None and snapshot_path is not None:
            cursor.execute(
                "UPDATE notes SET note_text = ?, tags = ?, snapshot_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (note_text.strip(), tags.strip(), snapshot_path, note_id)
            )
        elif tags is not None:
            cursor.execute(
                "UPDATE notes SET note_text = ?, tags = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (note_text.strip(), tags.strip(), note_id)
            )
        elif snapshot_path is not None:
            cursor.execute(
                "UPDATE notes SET note_text = ?, snapshot_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (note_text.strip(), snapshot_path, note_id)
            )
        else:
            cursor.execute(
                "UPDATE notes SET note_text = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (note_text.strip(), note_id)
            )
        return True


def get_note_by_id(note_id: int) -> dict:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM notes WHERE id = ?", (note_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def get_notes(video_id: int, newest_first: bool = False) -> list:
    """Fetches all notes for a specific video: by position in the video (exports), or with
    newest_first the note written last first (the drawer's Saved Bookmarks list)."""
    order = "created_at DESC, id DESC" if newest_first else "timestamp_ms ASC, id ASC"
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(f"SELECT * FROM notes WHERE video_id = ? ORDER BY {order}", (video_id,))
        return [dict(row) for row in cursor.fetchall()]


def get_course_notes(playlist_id: int) -> list:
    """Fetches all notes across all videos in a course/playlist."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT n.*, v.title AS video_title, v.file_name, v.sort_order
            FROM notes n
            JOIN videos v ON n.video_id = v.id
            WHERE v.playlist_id = ?
            ORDER BY v.sort_order ASC, n.timestamp_ms ASC
            """,
            (playlist_id,)
        )
        return [dict(row) for row in cursor.fetchall()]


def get_course_notebook(playlist_id: int) -> str:
    """Returns the persistent general course note for a playlist."""
    if not playlist_id:
        return ""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT note_text FROM course_notes WHERE playlist_id = ?", (playlist_id,))
        row = cursor.fetchone()
        return row['note_text'] if row else ""


def save_course_notebook(playlist_id: int, note_text: str):
    """Saves or updates the general course note for a playlist."""
    if not playlist_id:
        return
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO course_notes (playlist_id, note_text, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(playlist_id) DO UPDATE SET
                note_text = excluded.note_text,
                updated_at = CURRENT_TIMESTAMP
        """, (playlist_id, note_text))


def search_notes(query: str = "", video_id: int = None, playlist_id: int = None, tag: str = None) -> list:
    """Searches notes by keyword, video, course playlist, or tag."""
    with get_connection() as conn:
        cursor = conn.cursor()
        sql = """
            SELECT n.*, v.title AS video_title, v.file_name, v.playlist_id
            FROM notes n
            JOIN videos v ON n.video_id = v.id
            WHERE 1=1
        """
        params = []
        if video_id is not None:
            sql += " AND n.video_id = ?"
            params.append(video_id)
        elif playlist_id is not None:
            sql += " AND v.playlist_id = ?"
            params.append(playlist_id)

        if query and query.strip():
            clean_q = query.strip().lstrip("#")
            sql += (" AND (search_fold(n.note_text) LIKE ? ESCAPE '\\' "
                    "OR search_fold(n.tags) LIKE ? ESCAPE '\\' OR search_fold(n.tags) LIKE ? ESCAPE '\\')")
            params.extend([_contains_pattern(query), _contains_pattern(query), _contains_pattern(clean_q)])

        if tag:
            clean_tag = tag.strip().lstrip("#")
            sql += " AND search_fold(n.tags) LIKE ? ESCAPE '\\'"
            params.append(_contains_pattern(clean_tag))

        if playlist_id is not None:
            sql += " ORDER BY v.sort_order ASC, v.id ASC, n.timestamp_ms ASC"
        else:
            sql += " ORDER BY n.timestamp_ms ASC"
        cursor.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]


def append_to_course_notebook(playlist_id: int, entry_text: str) -> bool:
    """Appends an entry (e.g. copied from a lesson note) into the course overview notebook."""
    current = get_course_notebook(playlist_id)
    delimiter = "\n\n" if current.strip() else ""
    updated = current + delimiter + entry_text.strip()
    save_course_notebook(playlist_id, updated)
    return True


# --- Notebooks: the course's main notebook plus any number of extra ones ---------------------
# Notebook id 0 is the main "Course Overview" notebook (table course_notes); other ids are rows
# of extra_notebooks. The order shown in the tabs is: main first, then extra ones by position;
# while watching, keys 1-9 open the notebook at that place for a quick note.

MAIN_NOTEBOOK_ID = 0
MAIN_NOTEBOOK_TITLE = tr_later("Course Overview")       # shown through tr()
NOTEBOOK_TITLE_MAX = 60


def _clean_notebook_title(title: str) -> str:
    title = " ".join((title or "").split())[:NOTEBOOK_TITLE_MAX].strip()
    if not title:
        raise ValueError(tr("A notebook needs a name."))
    return title


def get_notebooks(playlist_id: int) -> list[dict]:
    """[{"id", "title", "main", "chars"}] in tab order; the main notebook is always first."""
    if not playlist_id:
        return []
    with get_connection() as conn:
        row = conn.execute("SELECT LENGTH(note_text) FROM course_notes WHERE playlist_id = ?",
                           (playlist_id,)).fetchone()
        books = [{"id": MAIN_NOTEBOOK_ID, "title": tr(MAIN_NOTEBOOK_TITLE), "main": True,
                  "chars": (row[0] or 0) if row else 0}]
        for r in conn.execute("SELECT id, title, LENGTH(note_text) AS chars FROM extra_notebooks "
                              "WHERE playlist_id = ? ORDER BY position, id", (playlist_id,)):
            books.append({"id": r["id"], "title": r["title"], "main": False, "chars": r["chars"] or 0})
        return books


def get_notebook_text(playlist_id: int, notebook_id: int) -> str:
    if not notebook_id:
        return get_course_notebook(playlist_id)
    with get_connection() as conn:
        row = conn.execute("SELECT note_text FROM extra_notebooks WHERE id = ? AND playlist_id = ?",
                           (notebook_id, playlist_id)).fetchone()
        return (row["note_text"] if row else "") or ""


def save_notebook_text(playlist_id: int, notebook_id: int, text: str) -> bool:
    """Saves a notebook's whole text. False if that notebook no longer exists."""
    if not playlist_id:
        return False
    if not notebook_id:
        save_course_notebook(playlist_id, text)
        return True
    with get_connection() as conn:
        cur = conn.execute("UPDATE extra_notebooks SET note_text = ?, updated_at = CURRENT_TIMESTAMP "
                           "WHERE id = ? AND playlist_id = ?", (text, notebook_id, playlist_id))
        return cur.rowcount == 1


def append_to_notebook(playlist_id: int, notebook_id: int, entry_text: str) -> bool:
    """Adds `entry_text` (Markdown) as a new paragraph at the end of a notebook, in one
    transaction. Callers in the UI first write pending editor changes (ui.notebooks)."""
    entry = (entry_text or "").strip()
    if not playlist_id or not entry:
        return False
    if not notebook_id:
        return append_to_course_notebook(playlist_id, entry)
    with get_connection() as conn:
        row = conn.execute("SELECT note_text FROM extra_notebooks WHERE id = ? AND playlist_id = ?",
                           (notebook_id, playlist_id)).fetchone()
        if row is None:
            return False
        current = (row["note_text"] or "").rstrip()
        text = (current + "\n\n" if current else "") + entry
        conn.execute("UPDATE extra_notebooks SET note_text = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ?", (text, notebook_id))
        return True


def create_notebook(playlist_id: int, title: str) -> int:
    title = _clean_notebook_title(title)
    with get_connection() as conn:
        if conn.execute("SELECT 1 FROM playlists WHERE id = ?", (playlist_id,)).fetchone() is None:
            raise ValueError(tr("This course no longer exists."))
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM extra_notebooks WHERE playlist_id = ?",
                           (playlist_id,)).fetchone()[0]
        cur = conn.execute("INSERT INTO extra_notebooks (playlist_id, title, note_text, position) "
                           "VALUES (?, ?, '', ?)", (playlist_id, title, pos))
        return cur.lastrowid


def rename_notebook(notebook_id: int, title: str):
    if not notebook_id:
        raise ValueError(tr("The {title} notebook keeps its name.").format(title=tr(MAIN_NOTEBOOK_TITLE)))
    title = _clean_notebook_title(title)
    with get_connection() as conn:
        conn.execute("UPDATE extra_notebooks SET title = ? WHERE id = ?", (title, notebook_id))


def move_notebook(notebook_id: int, delta: int) -> bool:
    """Moves an extra notebook one place left (-1) or right (+1) among the extra notebooks."""
    if not notebook_id or delta not in (-1, 1):
        return False
    with get_connection() as conn:
        row = conn.execute("SELECT playlist_id FROM extra_notebooks WHERE id = ?", (notebook_id,)).fetchone()
        if row is None:
            return False
        ids = [r[0] for r in conn.execute("SELECT id FROM extra_notebooks WHERE playlist_id = ? "
                                          "ORDER BY position, id", (row[0],))]
        i = ids.index(notebook_id)
        j = i + delta
        if not 0 <= j < len(ids):
            return False
        ids[i], ids[j] = ids[j], ids[i]
        for pos, nid in enumerate(ids, start=1):
            conn.execute("UPDATE extra_notebooks SET position = ? WHERE id = ?", (pos, nid))
        return True


def delete_notebook(notebook_id: int) -> str:
    """Deletes an extra notebook. One with text gets a safety backup first (kept at least six months); if that
    backup cannot be written nothing is deleted. Returns the backup path ("" when it was empty)."""
    if not notebook_id:
        raise ValueError(tr("The {title} notebook cannot be deleted.").format(title=tr(MAIN_NOTEBOOK_TITLE)))
    with get_connection() as conn:
        row = conn.execute("SELECT note_text FROM extra_notebooks WHERE id = ?", (notebook_id,)).fetchone()
    if row is None:
        return ""
    backup = ""
    if (row["note_text"] or "").strip():
        backup = create_automatic_backup(reason="pre_delete_notebook")
        if not backup:
            raise OSError(tr("The safety backup could not be written, so the notebook was not deleted."))
    with get_connection() as conn:
        conn.execute("DELETE FROM extra_notebooks WHERE id = ?", (notebook_id,))
    return backup


def extra_notebooks_with_text(playlist_id: int) -> list[dict]:
    """The extra notebooks that contain something, in tab order: [{"id", "title", "note_text"}]."""
    with get_connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, title, note_text FROM extra_notebooks WHERE playlist_id = ? "
            "AND TRIM(note_text) <> '' ORDER BY position, id", (playlist_id,))]


# --- Where to continue ------------------------------------------------------------------------

def _watched_to_the_end(v: dict) -> bool:
    """Same rule as the player: within the last 3 seconds counts as watched to the end."""
    dur, pos = v.get("duration_ms") or 0, v.get("last_position_ms") or 0
    return dur > 0 and pos >= dur - 3000


def get_continue_lesson(playlist_id: int = None):
    """The lesson to continue with: the one watched most recently (in the whole library, or in
    one course), or - if that one was watched to the end - the lesson after it in the course.
    Returns the lesson dict plus "continue_reason" ("last" or "next"), or None if nothing of the
    library (course) has been watched yet."""
    sql = ("SELECT v.* FROM videos v JOIN playlists p ON p.id = v.playlist_id "
           "WHERE v.last_watched IS NOT NULL")
    params = []
    if playlist_id:
        sql += " AND v.playlist_id = ?"
        params.append(playlist_id)
    sql += " ORDER BY v.last_watched DESC, v.id DESC LIMIT 1"
    with get_connection() as conn:
        row = conn.execute(sql, params).fetchone()
        if row is None:
            return None
        last = dict(row)
        if _watched_to_the_end(last):
            following = [dict(r) for r in conn.execute(
                "SELECT * FROM videos WHERE playlist_id = ? AND (sort_order > ? OR (sort_order = ? AND id > ?)) "
                "ORDER BY sort_order, id",
                (last["playlist_id"], last["sort_order"], last["sort_order"], last["id"]))]
            # the next lesson whose file is here (as Next and autoplay choose); the next one when
            # none is, so the start screen says why it cannot be played
            nxt = next((v for v in following if _is_local_absolute(v["file_path"])
                        and os.path.isfile(v["file_path"])), following[0] if following else None)
            if nxt is not None:
                return dict(nxt, continue_reason="next")
        return dict(last, continue_reason="last")


def delete_note(note_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))


# --- Exporters: Markdown, wiki-linked Markdown, text to paste, flash cards, HTML ---

def _tags_list(tags: str) -> list[str]:
    return [t.strip().lstrip('#') for t in (tags or '').split(',') if t.strip().lstrip('#')]


def _copy_attachments(snapshot_paths: list[str], attachments_dir: Path) -> list[str]:
    """Copies resolved snapshots into an export folder; returns the attachment file names."""
    names = []
    for s in snapshot_paths:
        attachments_dir.mkdir(parents=True, exist_ok=True)
        dest = attachments_dir / Path(s).name
        if not dest.exists():
            shutil.copy2(s, dest)
        names.append(dest.name)
    return names


def export_notes_to_markdown(video_id: int) -> str:
    """Exports all notes for a video into formatted standard markdown."""
    video = get_video_by_id(video_id)
    if not video:
        return ""
    notes = get_notes(video_id)
    md_lines = [
        "# " + tr("Study Notes: {title}").format(title=video['title']),
        "**" + tr("File") + f"**: `{video['file_name']}`  ",
        "**" + tr("Exported") + f"**: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        "**" + tr("Total Notes") + f"**: {len(notes)}",
        "",
        "---",
        ""
    ]
    for n in notes:
        time_str = format_time(n['timestamp_ms'])
        tags_str = f" `{n['tags']}`" if n.get('tags') else ""
        md_lines.append(f"### ⏱️ [{time_str}]{tags_str}")
        for s in resolve_all_snapshot_paths(n.get('snapshot_path')):
            md_lines.append(f"![Slide / Snapshot](<{Path(s).as_posix()}>)")
            md_lines.append("")
        md_lines.append(f"{n['note_text']}")
        md_lines.append("")
    return "\n".join(md_lines)


def _wiki_note_stem(title: str) -> str:
    """A lesson's note file name for the wiki-linked export, without "_Notes.md". Besides what no
    file name may hold, '#', '^', '[', ']' and '|' go: in a wiki link ([[file#heading|label]])
    they mean a heading, a block, the link's own brackets or its label."""
    return safe_filename(re.sub(r"[#^\[\]|]", "_", str(title or "")))


def _wiki_link_label(title: str) -> str:
    """A title as the visible label of a wiki link ([[file|label]]): brackets become
    parentheses and '|' a slash, so they cannot end the link early."""
    return str(title or "").translate(str.maketrans({"[": "(", "]": ")", "|": "/"}))


def export_notes_to_wiki_markdown(video_id: int, target_dir: str = None, file_stem: str = None) -> str:
    """Exports notes as Markdown with callouts (> [!note] ⏱️ 12:45) and wiki links, for
    note-taking apps that keep notes as Markdown files in a folder. When writing to a folder,
    the slides are copied into an `attachments` sub-folder so the embeds resolve; the note file
    is `<file_stem>_Notes.md` (default: from the lesson title)."""
    video = get_video_by_id(video_id)
    if not video:
        return ""
    notes = get_notes(video_id)
    lines = [
        "---",
        f"title: {json.dumps(video['title'], ensure_ascii=False)}",
        "type: study-notes",
        f"video_file: {json.dumps(video['file_name'], ensure_ascii=False)}",
        f"created: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "tags: [study, course-notes]",
        "---",
        "",
        f"# 📚 {video['title']}",
        "",
        "> [!abstract] " + tr("Overview"),
        "> **" + tr("Total Bookmarks") + f"**: {len(notes)} | **" + tr("Duration") +
        f"**: {format_time(video.get('duration_ms', 0))}",
        "",
        "---",
        ""
    ]
    attachments_dir = Path(target_dir) / "attachments" if target_dir else None
    for n in notes:
        time_str = format_time(n['timestamp_ms'])
        tags = _tags_list(n.get('tags'))
        tags_str = " " + " ".join(f"#{t.replace(' ', '-')}" for t in tags) if tags else ""
        lines.append("> [!note] ⏱️ " + tr("Timestamp: {time}").format(time=time_str) + tags_str)
        snaps = resolve_all_snapshot_paths(n.get('snapshot_path'))
        names = _copy_attachments(snaps, attachments_dir) if attachments_dir else [Path(s).name for s in snaps]
        for name in names:
            lines.append(f"> ![[{name}]]")
            lines.append(">")
        for line in n['note_text'].splitlines():
            lines.append(f"> {line}")
        lines.append("")

    content = "\n".join(lines)
    if target_dir:
        out_path = Path(target_dir) / f"{file_stem or _wiki_note_stem(video['title'])}_Notes.md"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)
        return str(out_path)
    return content


def get_clipboard_notes_text(video_id: int) -> str:
    """A lesson's notes as formatted Markdown, copied with one click to paste into a note app."""
    video = get_video_by_id(video_id)
    if not video:
        return ""
    notes = get_notes(video_id)
    lines = [
        "# 📚 " + tr("Study Notes: {title}").format(title=video['title']),
        "**" + tr("File") + f"**: `{video['file_name']}` | **" + tr("Date") +
        f"**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "---",
        ""
    ]
    for n in notes:
        time_str = format_time(n['timestamp_ms'])
        tags_str = f" ({n['tags']})" if n.get('tags') else ""
        lines.append(f"### ⏱️ {time_str}{tags_str}")
        for s in resolve_all_snapshot_paths(n.get('snapshot_path')):
            lines.append(f"![Slide Snapshot](<{Path(s).as_posix()}>)")
        lines.append(f"> {n['note_text']}")
        lines.append("")
    return "\n".join(lines)


def _flashcard_field(text: str) -> str:
    """Plain text -> safe single-line flash-card field (flashcard programs may render HTML)."""
    return html.escape(text or "").replace("\t", "    ").replace("\r", "").replace("\n", "<br>")


def _flashcard_row(title: str, note: dict) -> str:
    time_str = format_time(note['timestamp_ms'])
    # A tab or line break in any field would start a new column or a new card (whose front is
    # rendered as HTML): picture names lose them, tags become single words
    pictures = [re.sub(r"[\t\r\n]+", " ", Path(s).name)
                for s in resolve_all_snapshot_paths(note.get('snapshot_path'))]
    front_img = "".join(f'<img src="{html.escape(name)}"><br>' for name in pictures)
    front = f"<b>{_flashcard_field(title)}</b><br>{front_img}⏱️ <code>{time_str}</code>"
    back = _flashcard_field(note['note_text'])
    tags = " ".join(re.sub(r"\s+", "-", t) for t in _tags_list(note.get('tags'))) or "study-media-player"
    return f"{front}\t{back}\t{tags}"


def export_notes_to_flashcards_tsv(video_id: int, target_file: str = None) -> str:
    """Exports notes as tab-separated flash cards (front: picture + time, back: the note)."""
    video = get_video_by_id(video_id)
    if not video:
        return ""
    tsv_lines = ["#separator:tab", "#html:true", "#tags column:3"]
    tsv_lines.extend(_flashcard_row(video['title'], n) for n in get_notes(video_id))
    content = "\n".join(tsv_lines)
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(content)
        return str(target_file)
    return content


def get_course_clipboard_notes_text(playlist_id: int) -> str:
    """A whole course's notes as formatted Markdown, to paste into a note app."""
    playlist = get_playlist(playlist_id)
    if not playlist:
        return ""
    videos = get_videos(playlist_id)
    lines = [
        "# 📚 " + tr("Course Study Notes: {title}").format(title=playlist['title']),
        "**" + tr("Course") + f"**: `{playlist['title']}` | **" + tr("Date") +
        f"**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "---",
        ""
    ]
    course_nb = get_course_notebook(playlist_id)
    if course_nb and course_nb.strip():
        lines.append("## 📌 " + tr("Course Synthesis Notebook"))
        lines.append(localize_notebook_markdown(course_nb.strip()))
        lines.append("")
        lines.append("---")
        lines.append("")
    for book in extra_notebooks_with_text(playlist_id):
        lines.extend([f"## 📒 {book['title']}", localize_notebook_markdown(book["note_text"].strip()),
                      "", "---", ""])

    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v['id'])
        if not v_notes:
            continue
        lines.append("## 🎬 " + tr("Lesson {n}: {title}").format(n=v_idx, title=v['title']))
        for n in v_notes:
            time_str = format_time(n['timestamp_ms'])
            tags_str = f" ({n['tags']})" if n.get('tags') else ""
            lines.append(f"### ⏱️ {time_str}{tags_str}")
            for s in resolve_all_snapshot_paths(n.get('snapshot_path')):
                lines.append(f"![Slide Snapshot](<{Path(s).as_posix()}>)")
            lines.append(f"> {n['note_text']}")
            lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


def export_course_notes_to_flashcards_tsv(playlist_id: int, target_file: str = None) -> str:
    """Exports the notes of every lesson of a course as tab-separated flash cards."""
    playlist = get_playlist(playlist_id)
    if not playlist:
        return ""
    tsv_lines = ["#separator:tab", "#html:true", "#tags column:3"]
    for v in get_videos(playlist_id):
        tsv_lines.extend(_flashcard_row(v['title'], n) for n in get_notes(v['id']))
    content = "\n".join(tsv_lines)
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(content)
        return str(target_file)
    return content


def export_course_notes_to_wiki_markdown(playlist_id: int, target_dir: str = None) -> str:
    """Exports a course's notes into a folder as Markdown with callouts and wiki links."""
    playlist = get_playlist(playlist_id)
    if not playlist or not target_dir:
        return ""
    videos = get_videos(playlist_id)
    folder = Path(target_dir) / f"{safe_filename(playlist['title'])}_Notes"
    folder.mkdir(parents=True, exist_ok=True)
    course_nb = get_course_notebook(playlist_id)
    nb_lines = (localize_notebook_markdown(course_nb.strip()).splitlines()
                if course_nb and course_nb.strip() else [tr("No course overview notes added yet.")])
    idx_lines = [
        "---",
        f"title: {json.dumps(playlist['title'], ensure_ascii=False)}",
        "type: course-compendium",
        f"created: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "tags: [study, course]",
        "---",
        f"# 📚 {playlist['title']}",
        "",
        "> [!abstract] " + tr("Course Notebook"),
        *[f"> {line}" for line in nb_lines],
        "",
        *[line for book in extra_notebooks_with_text(playlist_id)
          for line in (f"> [!note] {book['title']}",
                       *[f"> {ln}" for ln in localize_notebook_markdown(book["note_text"].strip()).splitlines()],
                       "")],
        "## 🎬 " + tr("Lessons"),
        ""
    ]
    # Lessons often share a title ("Introduction" in every section folder): each gets a file of
    # its own, "Introduction (2)" and so on. Compared without case, as Windows and macOS do.
    used = set()
    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v['id'])
        if v_notes:
            stem = base = _wiki_note_stem(v['title'])
            n = 1
            while stem.casefold() in used:
                n += 1
                stem = f"{base} ({n})"
            used.add(stem.casefold())
            export_notes_to_wiki_markdown(v['id'], str(folder), file_stem=stem)
            idx_lines.append(f"- [[{stem}_Notes|" + tr("Lesson {n}: {title}").format(n=v_idx, title=_wiki_link_label(v['title']))
                             + "]] " + tr("({count} notes)").format(count=len(v_notes)))
    idx_path = folder / f"00_{safe_filename(playlist['title'])}_Index.md"
    with open(idx_path, "w", encoding="utf-8") as f:
        f.write("\n".join(idx_lines))
    return str(folder)


def _note_body_html(text: str) -> str:
    return html.escape(text or "").replace("\n", "<br>")


def _tags_html(tags: str, classify: bool = False) -> str:
    out = []
    for t in _tags_list(tags):
        cls = "tag"
        if classify:
            t_lower = t.lower()
            if "entry" in t_lower:
                cls += " tag-entry"
            elif "exit" in t_lower or "stop" in t_lower:
                cls += " tag-exit"
            elif "important" in t_lower or "key" in t_lower:
                cls += " tag-important"
            else:
                cls += " tag-default"
        out.append(f'<span class="{cls}">#{html.escape(t)}</span>')
    return "".join(out)


def _notebook_markdown_to_html(md_text: str) -> str:
    """Escapes notebook text and inlines its screenshot links as embedded images (read as the
    editor reads them: localize_notebook_markdown)."""
    md_text = localize_notebook_markdown(md_text or "")
    parts = []
    last = 0
    for m in _MD_IMAGE_RE.finditer(md_text):
        parts.append(_note_body_html(md_text[last:m.start()]))
        data_uri = snapshot_to_base64_data_uri(m.group(2).strip())
        if data_uri:
            parts.append(
                '<div class="notebook-img" style="margin: 12px 0; text-align: center;">'
                f'<img src="{data_uri}" alt="{html.escape(m.group(1).split("|")[0])}" '
                'style="max-width: 100%; border-radius: 6px; box-shadow: 0 4px 12px rgba(0,0,0,0.5);"></div>'
            )
        last = m.end()
    parts.append(_note_body_html(md_text[last:]))
    return "".join(parts)


def export_notes_to_html(video_id: int, target_file: str = None) -> str:
    """Generates an HTML study cheat sheet ready for printing or web viewing."""
    video = get_video_by_id(video_id)
    if not video:
        return ""
    notes = get_notes(video_id)
    title = html.escape(video['title'])

    html_cards = []
    for n in notes:
        time_str = format_time(n['timestamp_ms'])
        img_html = "".join(
            f'<div class="snap"><img src="{uri}" alt="Slide Frame"></div>'
            for uri in (snapshot_to_base64_data_uri(s) for s in resolve_all_snapshot_paths(n.get('snapshot_path')))
            if uri
        )
        html_cards.append(f"""
        <div class="note-card">
            <div class="note-header">
                <span class="ts-badge">⏱️ {time_str}</span>
                <div class="tags">{_tags_html(n.get('tags'))}</div>
            </div>
            {img_html}
            <div class="note-body">{_note_body_html(n['note_text'])}</div>
        </div>
        """)

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>Study Notes - {title}</title>
<style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Ubuntu, Roboto, Helvetica, Arial, sans-serif; background: #0F0F0F; color: #E0E0E0; margin: 0; padding: 30px; }}
    .container {{ max-width: 900px; margin: 0 auto; }}
    h1 {{ color: #FFFFFF; border-bottom: 2px solid #CC0000; padding-bottom: 8px; }}
    .meta {{ color: #AAAAAA; font-size: 14px; margin-bottom: 24px; }}
    .note-card {{ background: #1C1C1C; border: 1px solid #333333; border-radius: 8px; padding: 16px; margin-bottom: 20px; }}
    .note-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }}
    .ts-badge {{ background: #CC0000; color: #FFFFFF; padding: 4px 10px; border-radius: 4px; font-weight: bold; font-size: 13px; }}
    .tag {{ background: #2A2A2A; color: #3EA6FF; padding: 2px 8px; border-radius: 4px; font-size: 12px; margin-left: 6px; }}
    .snap img {{ max-width: 100%; height: auto; border-radius: 6px; border: 1px solid #2C2C2C; margin-bottom: 12px; }}
    .note-body {{ font-size: 15px; line-height: 1.5; color: #F1F1F1; }}
    @media print {{
        body {{ background: #FFFFFF; color: #000000; }}
        .note-card {{ border: 1px solid #CCCCCC; background: #FAFAFA; }}
        .ts-badge {{ background: #333333; }}
    }}
</style>
</head>
<body>
<div class="container">
    <h1>📚 Study Notes: {title}</h1>
    <div class="meta"><b>File:</b> {html.escape(video['file_name'])} | <b>Total Bookmarks:</b> {len(notes)} | <b>Exported:</b> {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
    {"".join(html_cards)}
</div>
</body>
</html>"""
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(html_doc)
        return str(target_file)
    return html_doc


def export_course_study_guide_markdown(playlist_id: int, target_file: str = None) -> str:
    """Exports all notes from all lessons in a course into a single master markdown compendium."""
    playlist = get_playlist(playlist_id)
    if not playlist:
        return ""
    videos = get_videos(playlist_id)

    md_lines = [
        "# 📚 " + tr("{title} - Master Study Compendium").format(title=playlist['title']),
        "**" + tr("Course Title") + f"**: `{playlist['title']}`  ",
        "**" + tr("Total Lessons") + f"**: {len(videos)}  ",
        "**" + tr("Exported") + f"**: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        "",
        "## 📋 " + tr("Table of Contents"),
        ""
    ]

    course_nb = localize_notebook_markdown(get_course_notebook(playlist_id))
    nb_heading = "📌 " + tr("Course Overview & Synthesis Notebook")
    if course_nb.strip():
        md_lines.append(f"- [{nb_heading}](#{_md_slug(nb_heading)})")
    extra_books = extra_notebooks_with_text(playlist_id)
    for book in extra_books:
        heading = f"📒 {book['title']}"
        md_lines.append(f"- [{heading}](#{_md_slug(heading)})")

    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v['id'])
        if v_notes:
            label = tr("Lesson {n}: {title}").format(n=v_idx, title=v['title'])
            heading = f"🎬 {label}"
            md_lines.append(f"- [{label}](#{_md_slug(heading)}) " + tr("({count} notes)").format(count=len(v_notes)))

    md_lines.extend(["", "---", ""])

    if course_nb.strip():
        md_lines.extend([f"## {nb_heading}", "", course_nb.strip(), "", "---", ""])
    for book in extra_books:
        md_lines.extend([f"## 📒 {book['title']}", "",
                         localize_notebook_markdown(book["note_text"]).strip(), "", "---", ""])

    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v['id'])
        if not v_notes:
            continue
        dur_str = format_time(v.get('duration_ms', 0))
        md_lines.extend([
            "## 🎬 " + tr("Lesson {n}: {title}").format(n=v_idx, title=v['title']),
            "**" + tr("File") + f"**: `{v['file_name']}` | **" + tr("Duration") + f"**: `{dur_str}` | **" +
            tr("Lesson Bookmarks") + f"**: {len(v_notes)}",
            ""
        ])

        for n in v_notes:
            t_str = format_time(n['timestamp_ms'])
            tag_badges = " ".join(f"`#{t}`" for t in _tags_list(n.get('tags')))
            tags_display = f" | {tag_badges}" if tag_badges else ""
            md_lines.append(f"### ⏱️ [{t_str}]{tags_display}")
            for s in resolve_all_snapshot_paths(n.get('snapshot_path')):
                md_lines.append(f"![Slide / Snapshot](<{Path(s).as_posix()}>)")
                md_lines.append("")
            md_lines.append(f"{n['note_text']}")
            md_lines.append("")

        md_lines.append("---")
        md_lines.append("")

    content = "\n".join(md_lines)
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(content)
        return str(target_file)
    return content


def _picture_names_only(md_text: str) -> str:
    """Notebook Markdown with each picture link reduced to the file name (no folders). The links
    are read as the editor reads them first (localize_notebook_markdown): a raw path with a space
    or a bracket otherwise left part of the folder in the export."""
    return _MD_IMAGE_RE.sub(
        lambda m: f"![{m.group(1)}]({_basename(notebook_links.local_path(m.group(2)))})",
        localize_notebook_markdown(md_text or ""))


def export_course_to_json(playlist_id: int, target_file: str = None, include_base64: bool = True) -> str:
    """Exports all notes, bookmarks, slides, and course overview notes into a structured, universal JSON format for custom note applications.

    The file names no folders of this computer (they hold the user's account name, and the file
    may be shared): lessons and pictures appear by file name; with `include_base64` the pictures
    themselves are inside (notes: snapshots_base64, notebooks: notebook_pictures_base64 by name)."""
    playlist = get_playlist(playlist_id)
    if not playlist:
        return "{}"
    videos = get_videos(playlist_id)
    course_nb = get_course_notebook(playlist_id)
    books = [(tr(MAIN_NOTEBOOK_TITLE), course_nb or "")] + [
        (b["title"], b["note_text"]) for b in extra_notebooks_with_text(playlist_id)]
    notebook_pictures = {}
    if include_base64:
        for _title, text in books:
            for m in _MD_IMAGE_RE.finditer(localize_notebook_markdown(text)):
                name = _basename(notebook_links.local_path(m.group(2)))
                if name not in notebook_pictures:
                    uri = snapshot_to_base64_data_uri(m.group(2).strip())
                    if uri:
                        notebook_pictures[name] = uri

    course_data = {
        "export_format_version": "2.0",          # 2.0: file names instead of folder paths
        "exported_at": datetime.now().isoformat(),
        "course": {
            "id": playlist["id"],
            "title": playlist["title"],
            "folder_name": _basename(playlist.get("folder_path") or ""),
            "created_at": str(playlist.get("created_at", "")),
            "overview_notebook": _picture_names_only(course_nb),
            "notebooks": [{"title": title, "text": _picture_names_only(text)} for title, text in books],
            "notebook_pictures_base64": notebook_pictures,
        },
        "total_lessons": len(videos),
        "total_notes": 0,
        "lessons": []
    }

    total_notes = 0
    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v["id"])
        total_notes += len(v_notes)

        lesson_dict = {
            "lesson_id": v["id"],
            "lesson_order": v_idx,
            "title": v["title"],
            "file_name": v["file_name"],
            "duration_ms": v.get("duration_ms", 0),
            "duration_formatted": format_time(v.get("duration_ms", 0)),
            "notes_count": len(v_notes),
            "notes": []
        }

        for n in v_notes:
            snap_paths = resolve_all_snapshot_paths(n.get("snapshot_path"))
            snaps_b64 = []
            if include_base64:
                for sp in snap_paths:
                    uri = snapshot_to_base64_data_uri(sp)
                    if uri:
                        snaps_b64.append(uri)

            lesson_dict["notes"].append({
                "note_id": n["id"],
                "timestamp_ms": n["timestamp_ms"],
                "timestamp_formatted": format_time(n["timestamp_ms"]),
                "note_text": n["note_text"],
                "tags": _tags_list(n.get('tags')),
                "created_at": str(n.get("created_at", "")),
                "updated_at": str(n.get("updated_at", "")),
                "snapshot_files": [Path(sp).name for sp in snap_paths],
                "snapshots_base64": snaps_b64
            })

        course_data["lessons"].append(lesson_dict)

    course_data["total_notes"] = total_notes

    json_str = json.dumps(course_data, indent=2, ensure_ascii=False)
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(json_str)
        return str(target_file)
    return json_str


def export_course_study_guide_html(playlist_id: int, target_file: str = None) -> str:
    """Generates a self-contained, interactive & printable HTML study sheet for an entire course.

    All course/lesson/note text is HTML-escaped (file names such as `<script>.mp4` stay inert),
    and a Content-Security-Policy restricts the page to its own inline script and data: images.
    """
    playlist = get_playlist(playlist_id)
    if not playlist:
        return ""
    videos = get_videos(playlist_id)
    course_title = html.escape(playlist['title'])

    sections_html = []
    toc_html = []
    total_notes_count = 0

    course_nb = get_course_notebook(playlist_id)
    nb_section_html = ""
    if course_nb.strip():
        nb_body = _notebook_markdown_to_html(course_nb.strip())
        nb_section_html = f"""
        <div class="lesson-section" id="course-notebook" ondragover="handleDragOver(event)" ondrop="handleDrop(event, 'course-notebook')">
            <div class="lesson-header">
                <h2>📌 Course Overview Notebook</h2>
            </div>
            <div class="cards-container">
                <div class="note-card notebook-card" id="card-nb-root">
                    <div class="note-body">{nb_body}</div>
                </div>
            </div>
        </div>
        """
        toc_html.append('<li><a href="#course-notebook">📌 Course Overview Notebook</a></li>')
    for book in extra_notebooks_with_text(playlist_id):
        anchor = f"notebook-{int(book['id'])}"
        title = html.escape(book["title"])
        nb_section_html += f"""
        <div class="lesson-section" id="{anchor}">
            <div class="lesson-header">
                <h2>📒 {title}</h2>
            </div>
            <div class="cards-container">
                <div class="note-card notebook-card">
                    <div class="note-body">{_notebook_markdown_to_html(book["note_text"].strip())}</div>
                </div>
            </div>
        </div>
        """
        toc_html.append(f'<li><a href="#{anchor}">📒 {title}</a></li>')

    for v_idx, v in enumerate(videos, 1):
        v_notes = get_notes(v['id'])
        if not v_notes:
            continue
        total_notes_count += len(v_notes)
        section_id = f"lesson-{v_idx}"
        v_title = html.escape(v["title"])
        toc_html.append(f'<li><a href="#{section_id}">Lesson {v_idx}: {v_title} ({len(v_notes)} notes)</a></li>')

        dur_str = format_time(v.get('duration_ms', 0))
        cards_html = []
        for n in v_notes:
            time_str = format_time(n['timestamp_ms'])
            img_html = "".join(
                f'<div class="snap"><img src="{uri}" alt="Slide Frame"></div>'
                for uri in (snapshot_to_base64_data_uri(s) for s in resolve_all_snapshot_paths(n.get('snapshot_path')))
                if uri
            )
            card_id = f"card-note-{int(n['id'])}"
            cards_html.append(f"""
            <div class="note-card" id="{card_id}" draggable="true" ondragstart="handleDragStart(event)" ondragend="handleDragEnd(event)">
                <div class="note-header">
                    <div class="drag-handle" title="Drag to rearrange note">⋮⋮</div>
                    <span class="ts-badge">⏱️ {time_str}</span>
                    <div class="tags">{_tags_html(n.get('tags'), classify=True)}</div>
                </div>
                {img_html}
                <div class="note-body">{_note_body_html(n['note_text'])}</div>
            </div>
            """)

        sections_html.append(f"""
        <div class="lesson-section" id="{section_id}" ondragover="handleDragOver(event)" ondrop="handleDrop(event, '{section_id}')">
            <div class="lesson-header">
                <h2>🎬 Lesson {v_idx}: {v_title}</h2>
                <div class="lesson-meta"><b>File:</b> {html.escape(v['file_name'])} | <b>Duration:</b> {dur_str} | <b>Bookmarks:</b> {len(v_notes)}</div>
            </div>
            <div class="cards-container">
                {"".join(cards_html)}
            </div>
        </div>
        """)

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>{course_title} - Interactive Course Study Sheet</title>
<style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Ubuntu, Roboto, Helvetica, Arial, sans-serif; background: #0C0D10; color: #E0E0E0; margin: 0; padding: 0; }}

    /* Sticky Top Toolbar */
    .top-toolbar {{
        position: sticky;
        top: 0;
        z-index: 1000;
        background: #16181F;
        border-bottom: 1px solid #282C37;
        padding: 10px 24px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        box-shadow: 0 4px 12px rgba(0,0,0,0.5);
    }}
    .toolbar-left {{ display: flex; align-items: center; gap: 12px; }}
    .toolbar-title {{ font-size: 15px; font-weight: bold; color: #FFFFFF; display: flex; align-items: center; gap: 8px; }}
    .toolbar-right {{ display: flex; align-items: center; gap: 10px; }}

    .btn {{
        background: #21262D;
        color: #C9D1D9;
        border: 1px solid #30363D;
        border-radius: 6px;
        padding: 6px 14px;
        font-size: 12px;
        font-weight: 600;
        cursor: pointer;
        transition: all 0.15s ease;
        display: inline-flex;
        align-items: center;
        gap: 6px;
    }}
    .btn:hover {{ background: #30363D; color: #FFFFFF; border-color: #58A6FF; }}
    .btn.active {{ background: #1F6FEB; color: #FFFFFF; border-color: #388BFD; }}
    .btn-print {{ background: #238636; color: #FFFFFF; border-color: #2EA043; }}
    .btn-print:hover {{ background: #2EA043; }}

    .search-input {{
        background: #0D1117;
        color: #C9D1D9;
        border: 1px solid #30363D;
        border-radius: 6px;
        padding: 6px 12px;
        font-size: 12px;
        width: 220px;
    }}
    .search-input:focus {{ border-color: #58A6FF; outline: none; }}

    /* Main Container Modes */
    .container {{ max-width: 1040px; margin: 0 auto; padding: 28px 20px; transition: max-width 0.3s ease; }}

    /* Board Mode: Expansive Horizontal / Grid Layout */
    .container.board-mode {{
        max-width: 98% !important;
        display: flex;
        flex-direction: row;
        gap: 20px;
        overflow-x: auto;
        padding-bottom: 40px;
    }}
    .container.board-mode .toc-box, .container.board-mode .header-box {{ display: none; }}
    .container.board-mode .lesson-section {{
        min-width: 360px;
        max-width: 400px;
        flex: 0 0 380px;
        background: #12141A;
        border: 1px solid #262B35;
        border-radius: 10px;
        padding: 14px;
        margin-bottom: 0;
    }}
    .container.board-mode .cards-container {{
        display: flex;
        flex-direction: column;
        gap: 12px;
        min-height: 200px;
    }}

    .header-box {{ border-bottom: 2px solid #E50914; padding-bottom: 16px; margin-bottom: 24px; }}
    h1 {{ color: #FFFFFF; font-size: 26px; margin: 0 0 8px 0; }}
    .meta {{ color: #8E9297; font-size: 13px; }}

    .toc-box {{ background: #14161B; border: 1px solid #232730; border-radius: 8px; padding: 16px 20px; margin-bottom: 30px; }}
    .toc-box h3 {{ color: #FFFFFF; margin-top: 0; font-size: 15px; }}
    .toc-box ul {{ margin: 0; padding-left: 20px; line-height: 1.8; }}
    .toc-box a {{ color: #58A6FF; text-decoration: none; }}
    .toc-box a:hover {{ text-decoration: underline; }}

    .lesson-section {{ margin-bottom: 36px; border-bottom: 1px solid #20242C; padding-bottom: 20px; transition: background-color 0.2s; }}
    .lesson-section.drag-over {{ background: rgba(88, 166, 255, 0.08); border-radius: 8px; }}
    .lesson-header {{ margin-bottom: 14px; }}
    .lesson-header h2 {{ color: #FFFFFF; font-size: 18px; margin: 0 0 4px 0; border-left: 4px solid #E50914; padding-left: 10px; }}
    .lesson-meta {{ color: #888888; font-size: 12px; padding-left: 14px; }}

    .cards-container {{ display: flex; flex-direction: column; gap: 14px; }}

    /* Note Card with Screenshot On Top & Note Content Underneath */
    .note-card {{
        background: #16181F;
        border: 1px solid #262B35;
        border-radius: 8px;
        padding: 14px;
        cursor: grab;
        transition: transform 0.15s, box-shadow 0.15s, border-color 0.15s;
    }}
    .note-card:active {{ cursor: grabbing; }}
    .note-card.dragging {{
        opacity: 0.4;
        transform: scale(0.98);
        border: 2px dashed #58A6FF;
    }}
    .note-card:hover {{
        border-color: #444D5E;
        box-shadow: 0 4px 14px rgba(0,0,0,0.3);
    }}
    .notebook-card {{ border-left: 4px solid #3EA6FF; background: #12141A; }}

    .note-header {{ display: flex; justify-content: flex-start; align-items: center; margin-bottom: 10px; gap: 8px; }}
    .drag-handle {{ color: #6E7681; font-size: 14px; cursor: grab; user-select: none; padding-right: 4px; }}
    .ts-badge {{ background: #CC0000; color: #FFFFFF; padding: 3px 8px; border-radius: 4px; font-weight: bold; font-size: 11px; }}
    .tags {{ display: flex; gap: 4px; flex-wrap: wrap; margin-left: auto; }}
    .tag {{ padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: bold; }}
    .tag-entry {{ background: #0D3820; color: #00E676; border: 1px solid #145A32; }}
    .tag-exit {{ background: #3E1414; color: #FF5252; border: 1px solid #641E1E; }}
    .tag-important {{ background: #382E0B; color: #FFD54F; border: 1px solid #5D4037; }}
    .tag-default {{ background: #1A2634; color: #80D8FF; border: 1px solid #243447; }}

    .snap {{ margin-bottom: 10px; text-align: left; }}
    .snap img {{ max-width: 100%; height: auto; border-radius: 6px; border: 1px solid #2A2F3B; display: block; }}
    .note-body {{ font-size: 13.5px; line-height: 1.55; color: #F1F1F1; word-wrap: break-word; }}

    /* Print Formatting */
    @media print {{
        .top-toolbar {{ display: none !important; }}
        body {{ background: #FFFFFF; color: #000000; padding: 0; }}
        .container {{ max-width: 100% !important; margin: 0; padding: 12px; display: block !important; }}
        .toc-box, .note-card {{ border: 1px solid #CCCCCC; background: #FAFAFA; box-shadow: none; break-inside: avoid; page-break-inside: avoid; }}
        .ts-badge {{ background: #222222; color: #FFFFFF; }}
        .tag {{ border: 1px solid #AAAAAA; color: #222222; background: #EEEEEE; }}
        .lesson-header h2 {{ border-left-color: #333333; color: #000000; }}
        .note-body {{ color: #000000; }}
        .drag-handle {{ display: none; }}
        .lesson-section {{ break-inside: auto; page-break-after: auto; border-bottom: 1px solid #DDDDDD; margin-bottom: 20px; }}
        .snap img {{ border: 1px solid #AAAAAA; }}
    }}
</style>
</head>
<body>

<div class="top-toolbar">
    <div class="toolbar-left">
        <span class="toolbar-title">📚 {course_title} Study Sheet</span>
    </div>
    <div class="toolbar-right">
        <input type="text" id="searchInput" class="search-input" placeholder="🔍 Search notes or tags..." oninput="filterNotes()">
        <button class="btn active" id="btnLinear" onclick="switchView('linear')">📄 Document View</button>
        <button class="btn" id="btnBoard" onclick="switchView('board')">📌 Draggable Board</button>
        <button class="btn btn-print" onclick="window.print()">🖨️ Print / Save PDF</button>
    </div>
</div>

<div class="container" id="mainContainer">
    <div class="header-box">
        <h1>📚 {course_title} - Course Study Compendium</h1>
        <div class="meta"><b>Total Lessons:</b> {len(videos)} | <b>Total Bookmarked Moments:</b> {total_notes_count} | <b>Exported:</b> {datetime.now().strftime('%Y-%m-%d %H:%M')}</div>
    </div>
    <div class="toc-box">
        <h3>📋 Table of Contents</h3>
        <ul>
            {"".join(toc_html)}
        </ul>
    </div>
    {nb_section_html}
    {"".join(sections_html)}
</div>

<script>
let draggedItem = null;

function handleDragStart(e) {{
    draggedItem = e.currentTarget;
    e.currentTarget.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', e.currentTarget.id);
}}

function handleDragEnd(e) {{
    if (draggedItem) {{
        draggedItem.classList.remove('dragging');
        draggedItem = null;
    }}
    document.querySelectorAll('.lesson-section').forEach(sec => sec.classList.remove('drag-over'));
}}

function handleDragOver(e) {{
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    const section = e.currentTarget;
    section.classList.add('drag-over');
}}

function handleDrop(e, targetSectionId) {{
    e.preventDefault();
    const section = document.getElementById(targetSectionId);
    if (!section) return;
    section.classList.remove('drag-over');

    const cardId = e.dataTransfer.getData('text/plain');
    const card = document.getElementById(cardId);
    const container = section.querySelector('.cards-container');
    if (card && container) {{
        container.appendChild(card);
    }}
}}

function switchView(mode) {{
    const cont = document.getElementById('mainContainer');
    const btnL = document.getElementById('btnLinear');
    const btnB = document.getElementById('btnBoard');
    if (mode === 'board') {{
        cont.classList.add('board-mode');
        btnB.classList.add('active');
        btnL.classList.remove('active');
    }} else {{
        cont.classList.remove('board-mode');
        btnL.classList.add('active');
        btnB.classList.remove('active');
    }}
}}

function filterNotes() {{
    const query = document.getElementById('searchInput').value.toLowerCase().trim();
    const cards = document.querySelectorAll('.note-card');
    cards.forEach(card => {{
        const text = card.innerText.toLowerCase();
        if (!query || text.includes(query)) {{
            card.style.display = '';
        }} else {{
            card.style.display = 'none';
        }}
    }});
}}
</script>

</body>
</html>"""
    if target_file:
        with open(target_file, "w", encoding="utf-8") as f:
            f.write(html_doc)
        return str(target_file)
    return html_doc


# --- Settings ---

def get_setting(key: str, default: str = None) -> str:
    with get_connection() as conn:
        return _read_setting(conn, key, default)


def get_bool_setting(key: str, default: bool) -> bool:
    return (get_setting(key, "true" if default else "false") or "").lower() == "true"


def _number(text, default: float) -> float:
    """A stored setting as a finite number; `default` for text that is no number ("abc", "nan",
    "inf": a restored or hand-edited database may hold anything)."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def get_int_setting(key: str, default: int) -> int:
    return int(_number(get_setting(key, str(default)), default))


def get_float_setting(key: str, default: float) -> float:
    return _number(get_setting(key, str(default)), default)


def set_setting(key: str, value: str):
    with get_connection() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))


def delete_setting(key: str):
    with get_connection() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def setting_keys_starting_with(prefix: str) -> list[str]:
    """Keys of the settings whose name starts with `prefix` exactly (no LIKE: "_" and "%" in a
    prefix are plain characters)."""
    with get_connection() as conn:
        return [r[0] for r in conn.execute(
            "SELECT key FROM settings WHERE substr(key, 1, length(?)) = ? ORDER BY key", (prefix, prefix))]


def delete_settings_starting_with(prefix: str) -> int:
    """Deletes the settings whose name starts with `prefix` exactly; returns how many."""
    if not prefix:
        raise ValueError("an empty prefix would delete every setting")
    with get_connection() as conn:
        return conn.execute("DELETE FROM settings WHERE substr(key, 1, length(?)) = ?",
                            (prefix, prefix)).rowcount
