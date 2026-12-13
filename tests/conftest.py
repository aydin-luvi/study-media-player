"""Shared test setup.

Every test session gets a private, throw-away data directory (STUDY_PLAYER_DATA_DIR), so the
real study library in ~/.local/share/StudyMediaPlayer is never read or written.

Fixtures named real_* / windows_library use copies of a real library made with the Windows
version of the player: a folder with data/, backups/, StudyMediaPlayer/, real_videos/ and
windows_build_data/, given by STUDY_PLAYER_PRIVATE_TEST_DATA (default: takeaway/private_data in
the project folder, which git ignores). These copies are private and not part of the repository.
Where they are missing (a public checkout, GitHub), tests/stand_in_library.py generates a folder
with the same layout and the same kinds of content, all invented - so every test runs everywhere.
The databases are generated when the test session starts (milliseconds), the lecture videos on
first use (a second or two). Tests read what they expect from the data itself, never from numbers
or names of the private copies. The source files are never modified.

tests/sample_library.py builds a synthetic library through the player's own code (a course of
the current version, also used for the README screenshots); courses_library / notes_library use
it where the private copies are missing.
"""
import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent


def _temp_folder(prefix: str) -> Path:
    """A new folder in the system's temp folder, as its real path. The player stores resolved
    paths; unresolved, the temp folder's name differs from them on Windows (GitHub's names the
    user folder by its old 8.3 short name, RUNNER~1) and on macOS (/var links to /private/var)."""
    return Path(tempfile.mkdtemp(prefix=prefix)).resolve()


# The library folder of the tests has a space and brackets in its name, as real ones do: every
# Mac keeps it in ~/Library/Application Support, Windows in C:/Users/<name> when the name has a space. Notebook
# pictures were broken there (2026-12-13) and no test noticed: the folder was smp_tests_xxxx.
_SESSION_DIR = str(_temp_folder("smp tests (library) "))
os.environ["STUDY_PLAYER_DATA_DIR"] = _SESSION_DIR
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("STUDY_PLAYER_LANGUAGE", None)     # tests choose their language (English by default)
if os.environ["QT_QPA_PLATFORM"] == "offscreen":
    import offscreen_screen     # a common 1920x1080 monitor instead of Qt's 800x800 default screen
    os.environ["QT_QPA_PLATFORM"] = offscreen_screen.platform_spec()
    if os.name == "nt":
        os.environ.setdefault("QT_QPA_FONTDIR", offscreen_screen.windows_font_folder())
# Tests never talk to the desktop's own D-Bus session bus: MPRIS would show up in the shell's
# media controls and the screen inhibitor would really keep the screen awake. tools/run_tests.sh
# runs them on a private bus and sets STUDY_PLAYER_TEST_BUS=1; otherwise D-Bus is unreachable.
if os.environ.get("STUDY_PLAYER_TEST_BUS") != "1":
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/study-player-tests-use-a-private-bus"
sys.path.insert(0, str(PROJECT_DIR))

import config    # noqa: E402  (must come after the environment is prepared)
import database  # noqa: E402

FFMPEG = config.find_ffmpeg()     # the system's, else the imageio-ffmpeg copy (as the player uses)
_PRIVATE_COPIES = Path(os.environ.get("STUDY_PLAYER_PRIVATE_TEST_DATA")
                       or PROJECT_DIR / "takeaway" / "private_data").expanduser()
HAVE_PRIVATE_DATA = (_PRIVATE_COPIES / "data" / "study_player.db").is_file()
if HAVE_PRIVATE_DATA:
    PRIVATE_DATA = _PRIVATE_COPIES
else:
    import stand_in_library  # noqa: E402
    PRIVATE_DATA = _temp_folder("smp_stand_ins_")
    stand_in_library.build_databases(PRIVATE_DATA)
REAL_DB = PRIVATE_DATA / "data" / "study_player.db"
# The two courses of the Windows-era copies (and their stand-ins): course 70 and course 25, which
# lists the same lessons and was studied on its own. Their names come from the database.
BIG_COURSE_ID, SMALL_COURSE_ID = 70, 25


def source_rows(sql: str, *args, db: Path = None) -> list:
    """Rows of a source database (default: the Windows-era copy behind real_db), read without
    writing anything next to it (immutable: SQLite creates no -wal/-shm files)."""
    import sqlite3
    conn = sqlite3.connect(Path(db or REAL_DB).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


@contextlib.contextmanager
def open_read_only(db, immutable: bool = False):
    """A read-only connection to the SQLite file `db`, closed at the end of the `with` block.
    sqlite3's own `with` only ends the transaction and leaves the file open, which on Windows
    blocks deleting it (the next test's clean-up failed there). immutable=True for files nothing
    else writes to: SQLite then creates no -wal/-shm files next to them."""
    import sqlite3
    uri = Path(db).resolve().as_uri() + ("?mode=ro&immutable=1" if immutable else "?mode=ro")
    conn = sqlite3.connect(uri, uri=True)
    try:
        yield conn
    finally:
        conn.close()


def source_counts(db: Path = None) -> dict:
    """Courses, lessons, notes and notebooks of a source database: what a copy must still hold."""
    return {t: source_rows(f"SELECT COUNT(*) FROM {t}", db=db)[0][0]
            for t in ("playlists", "videos", "notes", "course_notes")}


def real_course_titles() -> tuple[str, str]:
    """(small, big) course titles of the Windows-era database copy (or its stand-in)."""
    import sqlite3
    try:
        titles = dict(source_rows("SELECT id, title FROM playlists WHERE id IN (?, ?)",
                                  SMALL_COURSE_ID, BIG_COURSE_ID))
    except sqlite3.Error:
        titles = {}
    return titles.get(SMALL_COURSE_ID, "small course"), titles.get(BIG_COURSE_ID, "big course")
REAL_VIDEOS = PRIVATE_DATA / "real_videos"
REAL_BACKUPS = PRIVATE_DATA / "backups"
REAL_SNAPSHOT_DIRS = [PRIVATE_DATA / "data" / "snapshots", PRIVATE_DATA / "windows_build_data" / "snapshots"]


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_SESSION_DIR, ignore_errors=True)
    if not HAVE_PRIVATE_DATA:
        shutil.rmtree(PRIVATE_DATA, ignore_errors=True)


def pytest_report_header(config):
    return ("test data: private copies of a real library (" + str(PRIVATE_DATA) + ")" if HAVE_PRIVATE_DATA
            else "test data: generated stand-ins (tests/stand_in_library.py); private copies not present")


def _remove_tree(path: Path):
    """shutil.rmtree; on Windows retried for up to a second, because a file that another thread
    or the virus scanner still has open cannot be deleted there until it is closed."""
    for attempt in range(10):
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 9:
                raise
            import time
            time.sleep(0.1)


def _wipe_data_dir():
    for p in (config.DATA_DIR, database.BACKUP_DIR):
        if p.exists():
            _remove_tree(p)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.THUMBNAIL_DIR.mkdir(parents=True, exist_ok=True)
    config.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    database.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    database._schema_ready = False


HANG_LIMIT_S = int(os.environ.get("STUDY_PLAYER_TEST_HANG_LIMIT_S", "300"))   # the slowest test takes about 10 s
_REAL_STDERR = {}


def pytest_configure(config):
    _REAL_STDERR["fd"] = os.dup(2)     # output capture is paused here: this is the terminal / CI log


@pytest.fixture(autouse=True)
def end_a_hung_test():
    """A test that hangs (a deadlock in a native library would never return) ends the run after
    HANG_LIMIT_S, printing every thread's traceback, instead of blocking it - and a GitHub
    machine billed by the minute - until something kills it."""
    import faulthandler
    faulthandler.dump_traceback_later(HANG_LIMIT_S, exit=True, file=_REAL_STDERR.get("fd", 2))
    yield
    faulthandler.cancel_dump_traceback_later()


@pytest.fixture(autouse=True)
def fresh_data_dir():
    """Each test starts with an empty library, and in English (the tests read English texts; a
    test of the Turkish texts switches itself)."""
    import i18n
    i18n.set_language("en")
    _wipe_data_dir()
    yield
    _destroy_leftover_windows()
    _reset_keyboard_modifiers()
    _wipe_data_dir()
    i18n.set_language("en")


@pytest.fixture(autouse=True)
def no_app_in_the_real_applications_folder(monkeypatch, tmp_path_factory):
    """No test makes or removes an app in the Applications folder of the Mac running it: that
    folder is a throw-away one unless a test chooses its own. (On GitHub's Mac, a test of the
    Windows commands once built a real app in ~/Applications: main.py takes the Mac branch on a
    Mac.)"""
    import macos_integration
    folder = tmp_path_factory.mktemp("mac_home") / "Applications"
    monkeypatch.setattr(macos_integration, "applications_folder", lambda: folder)


def _reset_keyboard_modifiers():
    """QTest.keyClick(..., ControlModifier) leaves Qt believing Ctrl is still held (the release
    event carries the modifier). A later test's table.selectRow() then toggled the selection off
    instead of selecting (test order dependent). A click on Ctrl itself ends with no modifier."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QWidget
    app = QApplication.instance()
    if app is None or QApplication.keyboardModifiers() == Qt.KeyboardModifier.NoModifier:
        return
    from PyQt6.QtTest import QTest
    w = QWidget()
    w.show()
    for key in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift):
        QTest.keyClick(w, key)
    w.close()
    w.deleteLater()


def _destroy_leftover_windows():
    """Destroys any dialogs/windows a test left open, while Qt is still alive."""
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    from PyQt6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


@pytest.fixture
def real_db():
    """A copy of the Windows-era study database (private copy or its stand-in): two courses, the
    small one listing the lessons of the big one, Windows paths, notes with slides."""
    if not REAL_DB.is_file():
        pytest.skip("private data/study_player.db not present")
    shutil.copy2(REAL_DB, config.DB_PATH)
    database.initialize()
    return config.DB_PATH


WINDOWS_LIBRARY = PRIVATE_DATA / "StudyMediaPlayer"


@pytest.fixture
def windows_library():
    """A copy of a library folder of the Windows build (private copy or its stand-in): two
    courses, notes with up to four slides each, the slide images."""
    db = WINDOWS_LIBRARY / "data" / "study_player.db"
    if not db.is_file():
        pytest.skip("private StudyMediaPlayer/ (Windows library copy) not present")
    shutil.copy2(db, config.DB_PATH)
    for f in (WINDOWS_LIBRARY / "data" / "snapshots").iterdir():
        if f.is_file():
            shutil.copy2(f, config.SNAPSHOT_DIR / f.name)
    database.initialize()
    return config.DB_PATH


_SAMPLE_CACHE = {}


@pytest.fixture
def sample_library(qapp, tmp_path_factory):
    """The synthetic library of tests/sample_library.py (courses 70 and 25, 12 generated lessons,
    36 notes with 46 slides, notebooks). Built once per test session, then copied into each
    test's fresh data folder. Returns the folder with the lesson videos."""
    if not FFMPEG:
        pytest.skip("ffmpeg is needed to build the sample library")
    import sample_library as sl
    cache = _SAMPLE_CACHE.get("dir")
    if cache is None:
        cache = tmp_path_factory.mktemp("sample_library")
        database.initialize()
        sl.build(cache / "videos", ffmpeg=FFMPEG)
        database.checkpoint_wal()
        shutil.copy2(config.DB_PATH, cache / "study_player.db")
        shutil.copytree(config.SNAPSHOT_DIR, cache / "snapshots")
        _SAMPLE_CACHE["dir"] = cache
    else:
        shutil.copy2(cache / "study_player.db", config.DB_PATH)
        for f in (cache / "snapshots").iterdir():
            shutil.copy2(f, config.SNAPSHOT_DIR / f.name)
        database.initialize()
    return cache / "videos"


@pytest.fixture
def courses_library(request):
    """The real database copy where present (private), else the synthetic sample library."""
    if HAVE_PRIVATE_DATA:
        return request.getfixturevalue("real_db")
    return request.getfixturevalue("sample_library")


@pytest.fixture
def notes_library(request):
    """The larger real library copy where present (private), else the sample one."""
    if HAVE_PRIVATE_DATA and (WINDOWS_LIBRARY / "data" / "study_player.db").is_file():
        return request.getfixturevalue("windows_library")
    return request.getfixturevalue("sample_library")


@pytest.fixture
def real_snapshots():
    """Copies the real slide snapshots into the private snapshot folder."""
    copied = 0
    for folder in REAL_SNAPSHOT_DIRS:
        if folder.is_dir():
            for f in folder.iterdir():
                if f.is_file() and not (config.SNAPSHOT_DIR / f.name).exists():
                    shutil.copy2(f, config.SNAPSHOT_DIR / f.name)
                    copied += 1
    if not copied:
        pytest.skip("no private snapshots available")
    return copied


_STAND_IN_VIDEOS = {}


@pytest.fixture
def real_video_files():
    """The lecture videos (private copies or their generated stand-ins) in course order. The
    last one is the lecture the detailed playback tests use (main_lecture())."""
    if not HAVE_PRIVATE_DATA and "done" not in _STAND_IN_VIDEOS:
        try:
            stand_in_library.lecture_videos(REAL_VIDEOS, FFMPEG)
            _STAND_IN_VIDEOS["done"] = True
        except stand_in_library.StandInUnavailable as e:
            _STAND_IN_VIDEOS["done"] = False
            _STAND_IN_VIDEOS["why"] = str(e)
    if _STAND_IN_VIDEOS.get("done") is False:
        pytest.skip(f"lecture stand-ins not available: {_STAND_IN_VIDEOS['why']}")
    files = sorted((p for p in REAL_VIDEOS.glob("*") if p.suffix.lower() in config.SUPPORTED_EXTENSIONS),
                   key=lambda p: config.natural_sort_key(p.name)) if REAL_VIDEOS.is_dir() else []
    if not files:
        pytest.skip("private real_videos/ not present")
    return files


def main_lecture(lessons: list) -> dict:
    """Of the lessons whose files exist, the last in course order: the lecture the detailed
    playback tests use (1920x1080, H.264, 30 fps, Opus sound, in the copies and the stand-ins)."""
    playable = [v for v in lessons if os.path.isfile(v["file_path"])]
    return playable[-1]


def media_duration_ms(path) -> int:
    """The duration ffmpeg reads from a media file's header."""
    import re
    import subprocess
    out = subprocess.run([FFMPEG, "-nostdin", "-hide_banner", "-i", str(path)], capture_output=True,
                         encoding="utf-8", errors="replace", timeout=60).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", out).groups()
    return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([sys.argv[0]])
    import main
    main.install_font_substitutions()
    yield app


def process_events(app, ms: int = 0):
    """Runs the Qt event loop for `ms` milliseconds."""
    from PyQt6.QtCore import QEventLoop, QTimer
    if ms <= 0:
        app.processEvents()
        return
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def dispose(app, widget):
    """Closes and destroys a top-level widget while Qt is alive. Leaving many windows to Python's
    garbage collector at interpreter exit segfaults in PyQt (wrappers outlive their C++ objects)."""
    from PyQt6.QtCore import QCoreApplication, QEvent
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    process_events(app, 50)
