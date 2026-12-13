"""Where the study library lives: the standard folder of this computer, or a folder the user chose.

The *library folder* holds everything the player keeps about the user's studies:

    data/study_player.db     courses, lessons, progress, notes, notebooks, settings (SQLite)
    data/snapshots/          slide images (captures, pasted images, the annotation studio's originals)
    data/thumbnails/         lesson thumbnails (can be regenerated)
    backups/                 automatic and safety backups of the database
    app_launch.log           a short start/crash log

The video files themselves are never inside it; the database only remembers their paths.

The standard folder (`standard_root()`) is the place every operating system reserves for an
application's own data, private to the user account:

    Linux    ~/.local/share/StudyMediaPlayer          ($XDG_DATA_HOME/StudyMediaPlayer)
    Windows  %APPDATA%\\StudyMediaPlayer
    macOS    ~/Library/Application Support/StudyMediaPlayer

When the user picks another folder, the standard folder keeps only `library_location.json`,
which names the chosen folder. A pending move ("move_to") is carried out by the next start,
before anything opens the database (ui/library_setup.py), so no file is in use while it is copied.

Standard library only (with the project's i18n.py for its messages, itself standard library on
import) and free of side effects on import: config.py, the app's startup and
tools/safeguard_library.py all use it. STUDY_PLAYER_DATA_DIR overrides everything (the automated
tests use it so they never touch a real library).
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from i18n import tr
import notebook_links

APP_FOLDER = "StudyMediaPlayer"
POINTER_FILE = "library_location.json"
DB_RELATIVE = Path("data") / "study_player.db"
LOG_NAME = "app_launch.log"
LOCK_NAME = "instance.lock"
OLD_COPY_PREFIX = "old library copy "
STAGING_PREFIX = ".incoming-library-"
OVERRIDE_ENV = "STUDY_PLAYER_DATA_DIR"

# Files a library folder may contain besides data/ and backups/ that are ours or the system's
_HARMLESS_NAMES = {POINTER_FILE, LOG_NAME, LOCK_NAME, ".DS_Store", "desktop.ini", "Thumbs.db",
                   ".directory", ".localized"}
_DB_SIDECARS = ("-wal", "-shm", "-journal")
_SKIP_NAMES = {LOCK_NAME, "__pycache__", ".DS_Store", "Thumbs.db", "desktop.ini"}
_CHUNK = 1024 * 1024
FREE_SPACE_MARGIN = 50 * 1024 * 1024

# Folder names of file-sync services. A database that is open while such a service replaces or
# re-uploads its files, or that two computers open at once through it, can be damaged.
_CLOUD_MARKERS = ("dropbox", "onedrive", "google drive", "googledrive", "my drive", "icloud",
                  "mobile documents", "clouddocs", "nextcloud", "owncloud", "pcloud", "sync.com",
                  "box sync", "megasync", "seafile", "syncthing")
_NETWORK_FILESYSTEMS = {"nfs", "nfs4", "cifs", "smbfs", "smb3", "fuse.sshfs", "sshfs", "9p",
                        "davfs", "fuse.davfs2", "afpfs", "ncpfs", "fuse.rclone", "fuse.gvfsd-fuse"}


class LocationError(Exception):
    """A folder cannot be used as a library folder (the message is shown to the user)."""


class MoveCancelled(Exception):
    pass


# --- where things are -------------------------------------------------------------------------

def _env(env):
    return os.environ if env is None else env


def standard_root(env=None) -> Path:
    """The operating system's place for this app's data (no side effects, never overridden)."""
    env = _env(env)
    if sys.platform == "win32":
        appdata = env.get("APPDATA")
        return (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / APP_FOLDER
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_FOLDER
    xdg_data = env.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data and os.path.isabs(xdg_data) else Path.home() / ".local" / "share"
    return base / APP_FOLDER


def override_root(env=None):
    value = _env(env).get(OVERRIDE_ENV)
    return Path(value).expanduser() if value else None


def pointer_path(env=None) -> Path:
    return standard_root(env) / POINTER_FILE


def _norm(path) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))


def same_path(a, b) -> bool:
    if a is None or b is None:
        return False
    try:
        return _norm(Path(a).resolve()) == _norm(Path(b).resolve())
    except OSError:
        return _norm(a) == _norm(b)


def is_inside(path, folder) -> bool:
    """True if `path` is `folder` or lies somewhere below it."""
    try:
        p, f = _norm(Path(path).resolve()), _norm(Path(folder).resolve())
    except OSError:
        p, f = _norm(path), _norm(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


def is_library(root) -> bool:
    """True if `root` holds a library: its database, or at least backups to recover it from."""
    root = Path(root)
    try:
        if (root / DB_RELATIVE).is_file():
            return True
        backups = root / "backups"
        return backups.is_dir() and any(backups.glob("study_player_*.db"))
    except OSError:
        return False


# --- the pointer file -------------------------------------------------------------------------

def read_pointer(env=None):
    """The pointer file's content ({"library": ..., "move_to": ...}), or None when there is none.
    Raises LocationError when it exists but cannot be read."""
    path = pointer_path(env)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise LocationError(tr("{path} could not be read ({error}).").format(path=path, error=e.strerror or e))
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("library"), str) or not data["library"]:
        raise LocationError(tr("{path} is damaged: it does not say where the library is.").format(path=path))
    return data


def write_pointer(library, env=None, move_to=None):
    """Records where the library is (and a move for the next start). The standard folder needs
    no pointer: `library` None or the standard folder without a move removes the file."""
    std = standard_root(env)
    path = std / POINTER_FILE
    if move_to is None and (library is None or same_path(library, std)):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    data = {"library": str(Path(library or std).expanduser().absolute()),
            "written": datetime.now().isoformat(timespec="seconds"),
            "note": "Written by Study Media Player: where your library folder is. "
                    "Change it in the player (Settings > Library Folder), not here."}
    if move_to is not None:
        data["move_to"] = str(Path(move_to).expanduser().absolute())
    std.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(std), prefix=".library_location.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@dataclass
class Location:
    """Result of resolve(). state:
    ok         the library folder is `root` (it may still be empty: the player fills it)
    override   STUDY_PLAYER_DATA_DIR names the folder (tests, troubleshooting)
    first_run  no library yet: the user should confirm the standard folder or choose another
    missing    the chosen folder is not reachable (unplugged drive...) or the pointer is damaged
    """
    root: Path
    state: str
    move_to: Path = None
    problem: str = ""
    chosen: bool = False          # root comes from the pointer file (not the standard folder)


def resolve(env=None) -> Location:
    override = override_root(env)
    if override is not None:
        return Location(override, "override")
    std = standard_root(env)
    try:
        pointer = read_pointer(env)
    except LocationError as e:
        return Location(std, "missing", problem=str(e))
    if pointer is None:
        return Location(std, "ok" if is_library(std) else "first_run")
    root = Path(pointer["library"]).expanduser()
    move_to = Path(pointer["move_to"]).expanduser() if pointer.get("move_to") else None
    chosen = not same_path(root, std)
    if not root.is_dir():
        return Location(root, "missing", move_to=move_to, chosen=chosen,
                        problem=tr("The folder {folder} is not available.").format(folder=root))
    return Location(root, "ok", move_to=move_to, chosen=chosen)


# --- choosing a folder ------------------------------------------------------------------------

@dataclass
class Choice:
    root: Path          # the library folder that would be used
    existing: bool      # it already holds a library (switch to it instead of creating one)


def _only_harmless_entries(folder: Path) -> bool:
    try:
        return all(e.name in _HARMLESS_NAMES or e.name.startswith((OLD_COPY_PREFIX, STAGING_PREFIX))
                   for e in folder.iterdir())
    except OSError:
        return False


def library_root_for(folder, env=None) -> Choice:
    """The library folder for a folder the user picked:
    - the folder itself (or its StudyMediaPlayer subfolder) when it already holds a library;
    - the folder itself when it is empty (or the standard folder);
    - otherwise a new StudyMediaPlayer subfolder, so the library never mixes with other files."""
    folder = Path(folder).expanduser().absolute()
    if is_library(folder):
        return Choice(folder, True)
    sub = folder / APP_FOLDER
    if is_library(sub):
        return Choice(sub, True)
    if not folder.exists() or same_path(folder, standard_root(env)) or _only_harmless_entries(folder):
        return Choice(folder, False)
    if not sub.exists() or (sub.is_dir() and _only_harmless_entries(sub)):
        return Choice(sub, False)
    raise LocationError(tr("{folder} already contains a folder named {name} that is not a "
                           "Study Media Player library. Choose an empty folder instead.").format(
                               folder=folder, name=APP_FOLDER))


def _existing_ancestor(path: Path) -> Path:
    p = Path(path).absolute()
    while not p.exists() and p.parent != p:
        p = p.parent
    return p


def library_size(root) -> tuple[int, int]:
    """(files, bytes) a move copies."""
    files = total = 0
    for src, _rel in _library_files(Path(root)):
        try:
            total += src.stat().st_size
            files += 1
        except OSError:
            pass
    db = Path(root) / DB_RELATIVE
    if db.is_file():
        files += 1
        total += sum(p.stat().st_size for p in [db] + [Path(str(db) + s) for s in _DB_SIDECARS]
                     if p.is_file())
    return files, total


def _human(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def target_problem(target, current=None, needed_bytes: int = 0, create_parents: bool = False) -> str:
    """Why `target` cannot become the library folder ('' when it can). Its parent folder must
    exist (an unplugged drive must fail, not leave a new folder on the system disk), except with
    `create_parents` (the standard folder, whose parents a new user account may not have yet)."""
    target = Path(target).expanduser().absolute()
    if current is not None:
        if same_path(target, current):
            return tr("This is where your library already is.")
        if is_inside(target, current):
            return tr("This folder is inside your current library folder. Choose a folder outside "
                      "{current}.").format(current=current)
        if is_inside(current, target):
            return tr("Your current library folder is inside this folder. Choose an empty folder, or "
                      "a folder that does not contain the current library.")
    if target.exists() and not target.is_dir():
        return tr("{target} is a file, not a folder.").format(target=target)
    parent = target if target.exists() else target.parent
    if create_parents:
        parent = _existing_ancestor(target)
    if not parent.is_dir():
        return tr("{folder} does not exist (is the drive connected?).").format(folder=parent)
    try:
        fd, probe = tempfile.mkstemp(dir=str(parent), prefix=".smp-write-test-")
        os.close(fd)
        os.unlink(probe)
    except OSError:
        return tr("The player cannot write to {folder}. Choose a folder that belongs to you.").format(folder=parent)
    if needed_bytes:
        try:
            free = shutil.disk_usage(str(_existing_ancestor(target))).free
        except OSError:
            free = None
        if free is not None and free < needed_bytes * 1.05 + FREE_SPACE_MARGIN:
            return tr("Not enough free space there: the library needs {needed}, the drive has {free} "
                      "free.").format(needed=_human(needed_bytes), free=_human(free))
    return ""


def _mount_fstype(path: Path) -> str:
    """Linux only: the file system type of the mount that holds `path` ('' if unknown)."""
    try:
        with open("/proc/self/mounts", encoding="utf-8") as f:
            mounts = [line.split()[:3] for line in f]
    except OSError:
        return ""
    best, fstype = "", ""
    p = _norm(_existing_ancestor(path))
    for _dev, mnt, typ in (m for m in mounts if len(m) == 3):
        mnt = mnt.replace("\\040", " ")
        if (p == mnt or p.startswith(mnt.rstrip("/") + "/")) and len(mnt) > len(best):
            best, fstype = mnt, typ
    return fstype


def target_warnings(target) -> list[str]:
    """Things the user should know about a folder that can be used (shown before confirming)."""
    target = Path(target).expanduser().absolute()
    text = str(target)
    lowered = [part.lower() for part in target.parts]
    warnings = []
    if any(marker in part for part in lowered for marker in _CLOUD_MARKERS):
        warnings.append(tr(
            "This looks like a cloud-synced folder. The library is a database that is open while the "
            "player runs; a sync service that replaces its files then, or a second computer opening it "
            "at the same time, can damage it. A safer way to keep a copy in the cloud: leave the "
            "library here on this computer and turn on Settings > Second copy with the cloud folder."))
    network = text.startswith("\\\\") or (sys.platform.startswith("linux")
                                          and _mount_fstype(target) in _NETWORK_FILESYSTEMS)
    if network:
        warnings.append(tr(
            "This is a network folder. The database engine the player uses (SQLite) cannot lock files "
            "reliably over a network, which can damage the library. Choose a folder on this computer."))
    removable = False
    if sys.platform == "win32":
        drive = os.path.splitdrive(text)[0].upper()
        system = (os.environ.get("SystemDrive") or "C:").upper()
        removable = bool(drive) and not drive.startswith("\\\\") and drive != system
    elif sys.platform == "darwin":
        removable = text.startswith("/Volumes/")
    else:
        removable = text.startswith(("/media/", "/run/media/", "/mnt/"))
    if removable and not network:
        warnings.append(tr(
            "This folder is on another drive (a USB stick, an external disk or a second disk). The "
            "player can only start while that drive is connected; until then it asks you to connect it."))
    return warnings


# --- moving a library -------------------------------------------------------------------------

def _library_files(root: Path):
    """(source, relative path) of every file a move copies, except the database itself (copied
    with SQLite's backup API) and its helper files. Symbolic links are not followed."""
    db = root / DB_RELATIVE
    skip = {db} | {Path(str(db) + s) for s in _DB_SIDECARS}
    out = []
    for top in ("data", "backups"):
        base = root / top
        if not base.is_dir() or base.is_symlink():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_NAMES)
            for name in sorted(filenames):
                src = Path(dirpath) / name
                if name in _SKIP_NAMES or src in skip or src.is_symlink() or not src.is_file():
                    continue
                out.append((src, src.relative_to(root)))
    log = root / LOG_NAME
    if log.is_file() and not log.is_symlink():
        out.append((log, Path(LOG_NAME)))
    return out


def _hash_file(path: Path, cancelled=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK)
            if not chunk:
                return h.hexdigest()
            if cancelled is not None and cancelled():
                raise MoveCancelled()
            h.update(chunk)


def _copy_verified(src: Path, dst: Path, on_bytes, cancelled):
    """Copies src to dst while hashing it, then re-reads dst and compares (what is on the disk)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while True:
            chunk = fin.read(_CHUNK)
            if not chunk:
                break
            if cancelled is not None and cancelled():
                raise MoveCancelled()
            h.update(chunk)
            fout.write(chunk)
            on_bytes(len(chunk))
        fout.flush()
        os.fsync(fout.fileno())
    try:
        shutil.copystat(src, dst)
    except OSError:
        pass   # file systems without permissions/times (FAT USB sticks) keep the data anyway
    if _hash_file(dst, cancelled) != h.hexdigest():
        raise LocationError(tr("{dst} differs from {src} after copying (failing drive?).").format(dst=dst, src=src))


def _connect(target, **kwargs) -> sqlite3.Connection:
    """sqlite3.connect with trusted_schema off: SQL stored in the file's schema may only use
    harmless functions (SQLite's advice for files that may come from elsewhere, such as a library
    copied from another computer; database._open does the same)."""
    conn = sqlite3.connect(target, **kwargs)
    try:
        conn.execute("PRAGMA trusted_schema = OFF")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def _table_counts(conn) -> dict:
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: conn.execute('SELECT COUNT(*) FROM "{}"'.format(n.replace('"', '""'))).fetchone()[0]
            for n in names}


def _copy_database(src_db: Path, dst_db: Path, on_bytes, cancelled) -> dict:
    """Consistent copy (SQLite online backup, includes changes still in the -wal file), checked
    with PRAGMA integrity_check and per-table row counts. Returns the row counts."""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src = _connect(str(src_db), timeout=30)
    try:
        page_size = src.execute("PRAGMA page_size").fetchone()[0]
        dst = _connect(str(dst_db))
        try:
            def progress(_status, _remaining, _total):
                on_bytes(256 * page_size)
                if cancelled is not None and cancelled():
                    raise MoveCancelled()
            src.backup(dst, pages=256, progress=progress)
            source_counts = _table_counts(src)
            check = [r[0] for r in dst.execute("PRAGMA integrity_check")]
            if check != ["ok"]:
                raise LocationError(tr("The copied database failed its integrity check:") + " " + "; ".join(check[:3]))
            copy_counts = _table_counts(dst)
        finally:
            dst.close()
    finally:
        src.close()
    if copy_counts != source_counts:
        raise LocationError(tr("The copied database does not hold the same rows as the original."))
    return source_counts


# A notebook's picture link, split into "![alt](", the target as stored, ")" (notebook_links)
_MD_IMAGE_RE = re.compile(r'(!\[[^\]\n]*\]\()(<[^>\n]*>|[^)\n]+)(\))')


def _relocate_path(value: str, old_dirs: list[str], new_dir: Path):
    """`value` re-pointed from an old snapshots folder into new_dir, or None if it is elsewhere."""
    v = value.strip()
    if not v or not os.path.isabs(v):
        return None
    nv = os.path.normcase(os.path.normpath(v))
    for old in old_dirs:
        if nv.startswith(old + os.sep):
            rel = os.path.normpath(v)[len(old) + 1:]
            return str(new_dir / rel)
    return None


def rewrite_snapshot_paths(db_path: Path, old_root: Path, new_root: Path) -> int:
    """Points the slide paths stored in the database (notes, notebooks) from old_root's snapshots
    folder to new_root's. Returns how many paths changed. Paths elsewhere stay as they are; any
    path that does not exist any more is still found by file name (database.resolve_snapshot_path)."""
    old_dirs = set()
    for root in (Path(old_root), Path(old_root).resolve()):
        old_dirs.add(os.path.normcase(os.path.normpath(str(root / "data" / "snapshots"))))
    old_dirs = sorted(old_dirs, key=len, reverse=True)
    new_dir = Path(new_root).resolve() / "data" / "snapshots"
    changed = 0
    conn = _connect(str(db_path))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "notes" in tables:
            for note_id, raw in conn.execute(
                    "SELECT id, snapshot_path FROM notes WHERE snapshot_path IS NOT NULL").fetchall():
                parts = [p for p in raw.replace("\n", "||").split("||") if p.strip()]
                new_parts, n = [], 0
                for p in parts:
                    moved = _relocate_path(p, old_dirs, new_dir)
                    new_parts.append(moved if moved else p.strip())
                    n += moved is not None
                if n:
                    conn.execute("UPDATE notes SET snapshot_path = ? WHERE id = ?",
                                 ("||".join(new_parts), note_id))
                    changed += n
        for table in ("course_notes", "extra_notebooks"):
            if table not in tables:
                continue
            for row_id, text in conn.execute(f"SELECT id, note_text FROM {table}").fetchall():
                count = [0]

                def fix(m):
                    moved = _relocate_path(notebook_links.local_path(m.group(2)), old_dirs, new_dir)
                    if moved is None:
                        return m.group(0)
                    count[0] += 1
                    # a new folder with a space (or a bracket) is written as a file URL
                    return m.group(1) + notebook_links.image_link_target(Path(moved).as_posix()) + m.group(3)
                new_text = _MD_IMAGE_RE.sub(fix, text or "")
                if count[0]:
                    conn.execute(f"UPDATE {table} SET note_text = ? WHERE id = ?", (new_text, row_id))
                    changed += count[0]
        conn.commit()
        if [r[0] for r in conn.execute("PRAGMA integrity_check")] != ["ok"]:
            raise LocationError(tr("The copied database failed its integrity check after updating paths."))
    finally:
        conn.close()
    return changed


@dataclass
class MoveReport:
    files: int = 0
    bytes: int = 0
    rows: dict = field(default_factory=dict)
    rewritten_paths: int = 0


def move_library(src, dst, progress=None, cancelled=None, create_parents: bool = False) -> MoveReport:
    """Copies the library at `src` into the folder `dst` and checks every byte of the copy.

    Nothing at `src` is changed. The copy is assembled in a hidden staging folder inside `dst`
    and only gets its final names (data/, backups/) once complete and verified, so an
    interrupted move leaves `dst` without a half library (the staging folder is removed by the
    next attempt). `progress(done_bytes, total_bytes, current_name)` and `cancelled()` may be
    called from a worker thread. Raises LocationError (or MoveCancelled)."""
    src, dst = Path(src).absolute(), Path(dst).expanduser().absolute()
    if not is_library(src):
        raise LocationError(tr("There is no library in {folder}.").format(folder=src))
    if is_library(dst):
        raise LocationError(tr("{folder} already holds a library.").format(folder=dst))
    files, total = library_size(src)
    problem = target_problem(dst, src, total, create_parents)
    if problem:
        raise LocationError(problem)
    dst.mkdir(parents=create_parents, exist_ok=True)
    for stale in dst.glob(STAGING_PREFIX + "*"):
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale, ignore_errors=True)   # an earlier, interrupted attempt of ours
    staging = dst / f"{STAGING_PREFIX}{datetime.now():%Y%m%d-%H%M%S}"
    staging.mkdir()
    done = [0]

    def advance(n, name=""):
        done[0] = min(done[0] + n, total)
        if progress is not None:
            progress(done[0], total, name)

    report = MoveReport(files=files, bytes=total)
    try:
        db = src / DB_RELATIVE
        if db.is_file():
            report.rows = _copy_database(db, staging / DB_RELATIVE,
                                         lambda n: advance(n, "database"), cancelled)
        for path, rel in _library_files(src):
            _copy_verified(path, staging / rel, lambda n, r=rel: advance(n, r.as_posix()), cancelled)
        # data/ must exist even for a library made only of backups
        (staging / "data" / "snapshots").mkdir(parents=True, exist_ok=True)
        (staging / "data" / "thumbnails").mkdir(parents=True, exist_ok=True)
        (staging / "backups").mkdir(exist_ok=True)
        if (staging / DB_RELATIVE).is_file():
            report.rewritten_paths = rewrite_snapshot_paths(staging / DB_RELATIVE, src, dst)
        for name in ("data", "backups", LOG_NAME):
            item = staging / name
            if not item.exists():
                continue
            if (dst / name).exists():
                if name == LOG_NAME:
                    continue           # keep the log already there (the old one stays in the old copy)
                raise LocationError(tr("{path} appeared while the library was being copied.").format(path=dst / name))
            os.replace(item, dst / name)
        shutil.rmtree(staging, ignore_errors=True)
    except BaseException:
        # Our own staging folder only; data/ and backups/ were not placed yet (or the error came
        # while placing them - then the next attempt finds a library there and asks the user).
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if progress is not None:
        progress(total, total, "")
    return report


OLD_COPY_README = """This is the old copy of your Study Media Player library.

On {date} the library was moved to:
    {new}

The player no longer uses this folder. Everything in it was copied to the new folder and checked
byte for byte. Delete this folder once you have seen that your courses, notes and slides are all
there in the player. Until then it is a spare safety copy.
"""


def retire_old_library(src, dst, now=None) -> Path:
    """After a move: puts the old data/, backups/ and log into "<src>/old library copy <date>/"
    with a README, so `src` no longer looks like a library and nothing writes into it by mistake."""
    src = Path(src)
    now = now or datetime.now()
    old = src / f"{OLD_COPY_PREFIX}{now:%Y-%m-%d %H.%M}"
    n = 2
    while old.exists():
        old = src / f"{OLD_COPY_PREFIX}{now:%Y-%m-%d %H.%M} ({n})"
        n += 1
    old.mkdir()
    for name in ("data", "backups", LOG_NAME):
        if (src / name).exists():
            os.replace(src / name, old / name)
    (old / "README.txt").write_text(
        OLD_COPY_README.format(date=now.strftime("%Y-%m-%d %H:%M"), new=dst), encoding="utf-8")
    return old


def library_summary(root) -> dict:
    """Counts shown when the user picks a folder that already holds a library (read-only)."""
    db = Path(root) / DB_RELATIVE
    out = {"courses": 0, "lessons": 0, "notes": 0, "readable": False}
    if not db.is_file():
        return out
    try:
        conn = _connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            for key, table in (("courses", "playlists"), ("lessons", "videos"), ("notes", "notes")):
                out[key] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            out["readable"] = True
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return out
