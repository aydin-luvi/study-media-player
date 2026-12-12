import os
import sys
import re
from pathlib import Path

from i18n import tr_later

# UTF-8 output on Windows, where a redirected stream uses the ANSI code page and cannot print
# every file name. reconfigure() changes the existing streams in place. (Wrapping their .buffer
# in a second TextIOWrapper made two objects share one buffer; whichever was garbage-collected
# first closed it for the other, and pytest's output capture crashed before running a test.)
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):   # None under pythonw.exe
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass

APP_NAME = "Study Media Player"
APP_VERSION = "1.0.0"

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

# Common VLC installation paths on Windows (Linux/macOS use the system libvlc)
WINDOWS_VLC_SEARCH_PATHS = [
    r"C:\Program Files\VideoLAN\VLC",
    r"C:\Program Files (x86)\VideoLAN\VLC",
    r"D:\Program Files\VideoLAN\VLC",
    r"D:\VLC",
    r"E:\VLC",
]


def setup_vlc_environment():
    """Locates libvlc before `import vlc`.

    - Linux: python-vlc finds the system libvlc itself (Ubuntu: `sudo apt install vlc`).
      PYTHON_VLC_LIB_PATH may point at a libvlc.so file to override it (python-vlc semantics).
    - macOS: VLC.app in /Applications (found by python-vlc) or in ~/Applications (set up here).
    - Windows: libvlc.dll is searched in the standard VideoLAN install folders.
    """
    if IS_MACOS:
        return _setup_vlc_macos()
    if not IS_WINDOWS:
        return os.environ.get("PYTHON_VLC_LIB_PATH") or None

    candidates = []
    override = os.environ.get("PYTHON_VLC_LIB_PATH")
    if override:
        candidates.append(override if os.path.isdir(override) else os.path.dirname(override))
    candidates.extend(WINDOWS_VLC_SEARCH_PATHS)

    for vlc_dir in candidates:
        if not os.path.isfile(os.path.join(vlc_dir, "libvlc.dll")):
            continue
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(vlc_dir)
            except OSError as e:
                print(f"[VLC Config] Error adding DLL directory: {e}")
        os.environ["PATH"] = vlc_dir + os.pathsep + os.environ.get("PATH", "")
        plugin_path = os.path.join(vlc_dir, "plugins")
        if os.path.isdir(plugin_path):
            os.environ["VLC_PLUGIN_PATH"] = plugin_path
        return vlc_dir

    print("[VLC Config] Warning: libvlc.dll not found in the standard VideoLAN folders.")
    return None


def _setup_vlc_macos():
    """python-vlc looks for VLC only in /Applications. A VLC in the user's own ~/Applications is
    pointed out to it here (its libvlccore loaded first, as python-vlc does for /Applications)."""
    if os.environ.get("PYTHON_VLC_LIB_PATH"):
        return os.environ["PYTHON_VLC_LIB_PATH"]
    if os.path.exists("/Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib"):
        return "/Applications/VLC.app/Contents/MacOS"
    home_vlc = Path.home() / "Applications" / "VLC.app" / "Contents" / "MacOS"
    lib, core = home_vlc / "lib" / "libvlc.dylib", home_vlc / "lib" / "libvlccore.dylib"
    if lib.exists() and core.exists():
        try:
            import ctypes
            ctypes.CDLL(str(core))
            ctypes.CDLL(str(lib))   # python-vlc would exit the program if this failed later
        except OSError as e:
            print(f"[VLC Config] {home_vlc.parent.parent} could not be loaded: {e}")
            return None
        os.environ["PYTHON_VLC_LIB_PATH"] = str(lib)
        if (home_vlc / "plugins").is_dir():
            os.environ["PYTHON_VLC_MODULE_PATH"] = str(home_vlc / "plugins")
            os.environ.setdefault("VLC_PLUGIN_PATH", str(home_vlc / "plugins"))
        return str(home_vlc)
    return None


# Perform environment setup immediately upon config import
VLC_DIR = setup_vlc_environment()

# Supported Video & Audio Formats
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".webm", ".mov", ".flv",
    ".wmv", ".m4v", ".ts", ".mts", ".m2ts", ".mpg",
    ".mpeg", ".3gp", ".ogv", ".vob"
}

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg",
    ".opus", ".wma"
}

SUPPORTED_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS

# Image types that may be attached to notes or embedded into exports
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

# Settings key: LibVLC's own picture and file name over the video after Alt+S (vlc_player)
CAPTURE_OVERLAY_SETTING = "show_capture_overlay"

# Playback speed range. LibVLC 3 produces no sound outside 1/4 .. 4 times normal speed (its audio
# output drops the samples; verified with LibVLC 3.0.23: silent at 4.1x, pitch-corrected at 4.0x).
MIN_PLAYBACK_RATE = 0.25
MAX_PLAYBACK_RATE = 4.0

# Subtitles (ui/subtitles.py). Files LibVLC reads as subtitles; it finds them next to a lesson by
# itself (same name, also "name.en.srt" or a "subs" folder), others are added by hand.
SUBTITLE_EXTENSIONS = (".srt", ".vtt", ".ass", ".ssa", ".sub", ".smi")
# Characters of subtitle files that are not UTF-8 (LibVLC's "subsdec-encoding"; otherwise LibVLC
# guesses from the system language, and a Turkish Windows-1254 file showed wrong letters).
SUBTITLE_ENCODINGS = (
    ("", tr_later("Automatic")),
    ("Windows-1254", tr_later("Turkish")),
    ("Windows-1252", tr_later("Western European")),
    ("Windows-1250", tr_later("Central European")),
    ("Windows-1251", tr_later("Cyrillic")),
    ("Windows-1253", tr_later("Greek")),
    ("Windows-1257", tr_later("Baltic")),
    ("Windows-1256", tr_later("Arabic")),
    ("Windows-1255", tr_later("Hebrew")),
    ("Windows-1258", tr_later("Vietnamese")),
    ("Windows-874", tr_later("Thai")),
    ("GB18030", tr_later("Chinese, simplified")),
    ("Big5", tr_later("Chinese, traditional")),
    ("Shift_JIS", tr_later("Japanese")),
    ("CP949", tr_later("Korean")),
)
# Text size in percent of LibVLC's own (its "sub-text-scale"; read when LibVLC starts)
SUBTITLE_SIZES = ((75, tr_later("Small")), (100, tr_later("Normal")), (130, tr_later("Large")), (160, tr_later("Very large")))
SUBTITLE_STEP_MS = 100                      # Z / X; with Shift 10 times as much
SUBTITLE_CHOICE_SETTING = "subtitle_choice"         # "" (LibVLC's), "off", "lang:<Name>"
SUBTITLE_ENCODING_SETTING = "subtitle_encoding"
SUBTITLE_SIZE_SETTING = "subtitle_size"
SUBTITLE_LESSON_SETTING = "subtitles:{}"            # per lesson id: added file and timing (JSON)


def media_file_dialog_filter() -> str:
    """Qt file-dialog filter listing every supported media extension (case-insensitive on Linux)."""
    patterns = []
    for ext in sorted(SUPPORTED_EXTENSIONS):
        patterns.append(f"*{ext}")
        if not IS_WINDOWS:
            patterns.append(f"*{ext.upper()}")
    from i18n import tr
    return tr("Media Files ({patterns});;All Files (*)").format(patterns=' '.join(patterns))


def image_file_dialog_filter() -> str:
    """Qt file-dialog filter for attachable images (case-insensitive on Linux)."""
    patterns = []
    for ext in sorted(IMAGE_EXTENSIONS):
        patterns.append(f"*{ext}")
        if not IS_WINDOWS:
            patterns.append(f"*{ext.upper()}")
    from i18n import tr
    return tr("Images ({patterns})").format(patterns=' '.join(patterns))


# --- The library folder (see library_location.py) ----------------------------------------------
import library_location  # noqa: E402  (standard library only, no side effects)


def user_data_root(env=None) -> Path:
    """The library folder as recorded now (no side effects): STUDY_PLAYER_DATA_DIR, else the folder
    the user chose (library_location.json), else the standard folder of this operating system.
    `env` defaults to os.environ; tools pass a saved copy to find the real library while they
    run against a temporary one."""
    return library_location.resolve(env).root


# Where the library is and whether the user must be asked first (first start, unplugged drive,
# a move requested in Settings). main() settles that before anything opens the database and
# then calls set_library_root(); tools and tests use the library right away.
LOCATION = library_location.resolve()
STANDARD_ROOT = library_location.standard_root()
LIBRARY_ROOT = LOCATION.root
DATA_DIR = LIBRARY_ROOT / "data"
THUMBNAIL_DIR = DATA_DIR / "thumbnails"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
DB_PATH = DATA_DIR / "study_player.db"
LOG_PATH = LIBRARY_ROOT / library_location.LOG_NAME


def ensure_library_dirs():
    """Creates data/, thumbnails/ and snapshots/ in the library folder."""
    for d in (DATA_DIR, THUMBNAIL_DIR, SNAPSHOT_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS and LOCATION.state != "override":
        # Notes, screenshots and watch history are private: owner-only access (no effect on
        # file systems without permissions, such as a FAT-formatted USB stick)
        try:
            os.chmod(LIBRARY_ROOT, 0o700)
        except OSError:
            pass


def set_library_root(root: Path):
    """Points the app at the library folder `root` (main(), before database or UI modules are
    imported: they read these paths when they are imported) and creates its folders."""
    global LIBRARY_ROOT, DATA_DIR, THUMBNAIL_DIR, SNAPSHOT_DIR, DB_PATH, LOG_PATH, LOCATION
    LIBRARY_ROOT = Path(root)
    DATA_DIR = LIBRARY_ROOT / "data"
    THUMBNAIL_DIR = DATA_DIR / "thumbnails"
    SNAPSHOT_DIR = DATA_DIR / "snapshots"
    DB_PATH = DATA_DIR / "study_player.db"
    LOG_PATH = LIBRARY_ROOT / library_location.LOG_NAME
    if LOCATION.state != "override":
        LOCATION = library_location.resolve()
    ensure_library_dirs()


def library_is_chosen() -> bool:
    """True when the library is not in the standard folder (the user chose another one)."""
    return not library_location.same_path(LIBRARY_ROOT, STANDARD_ROOT)


if LOCATION.state in ("ok", "override") and LOCATION.move_to is None:
    ensure_library_dirs()


def _resolve_assets_dir() -> Path:
    """Returns the assets directory whether running from source or PyInstaller bundle."""
    if getattr(sys, 'frozen', False):
        if hasattr(sys, '_MEIPASS'):
            p = Path(sys._MEIPASS) / "assets"
            if p.exists():
                return p
        exe_assets = Path(sys.executable).parent / "assets"
        if exe_assets.exists():
            return exe_assets
        internal_assets = Path(sys.executable).parent / "_internal" / "assets"
        if internal_assets.exists():
            return internal_assets
    return Path(__file__).resolve().parent / "assets"


ASSETS_DIR = _resolve_assets_dir()
APP_ICON_PATH = ASSETS_DIR / "app_icon.ico"
APP_ICON_PNG_PATH = ASSETS_DIR / "app_icon.png"      # the owl artwork, 256 px
# Smaller sizes made for small places (title bars, task bars): the same owl, cropped tighter
APP_ICON_SIZES_DIR = ASSETS_DIR / "icons"


def ffmpeg_on_windows_path(path_value: str = None):
    """ffmpeg.exe from a folder named in PATH, the way Windows should find it: absolute folders
    only, never the current folder (shutil.which searches that first on Windows, even when given
    a path list, so an ffmpeg.exe, .bat or .cmd beside a downloaded video would run), and only
    a real .exe."""
    for folder in (os.environ.get("PATH", "") if path_value is None else path_value).split(os.pathsep):
        folder = folder.strip().strip('"')
        if folder and os.path.isabs(folder):
            candidate = os.path.join(folder, "ffmpeg.exe")
            if os.path.isfile(candidate):
                return candidate
    return None


def find_ffmpeg():
    """ffmpeg for thumbnails and durations: the system's (Linux: `sudo apt install ffmpeg`), else
    the copy that comes with the imageio-ffmpeg package (installed by requirements.txt)."""
    import shutil
    system_ffmpeg = ffmpeg_on_windows_path() if IS_WINDOWS else shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None

# Windows-designed font names used across the UI and the Linux/macOS equivalents
# that are substituted at startup (see main.install_font_substitutions).
FONT_SUBSTITUTIONS = {
    "Segoe UI": ["Ubuntu", "Noto Sans", "Cantarell", "DejaVu Sans", "Helvetica Neue", "Arial"],
    "Consolas": ["Ubuntu Mono", "DejaVu Sans Mono", "Noto Sans Mono", "Menlo"],
    "Arial": ["Liberation Sans", "Noto Sans", "DejaVu Sans", "Helvetica"],
    "Verdana": ["DejaVu Sans", "Noto Sans"],
    "Trebuchet MS": ["Ubuntu", "Noto Sans", "DejaVu Sans"],
    "Georgia": ["Noto Serif", "DejaVu Serif", "Liberation Serif"],
    "Impact": ["Ubuntu Condensed", "Noto Sans", "DejaVu Sans"],
}


def natural_sort_key(s: str):
    """Sorts strings containing numbers in natural human order (e.g. Part 1, Part 2, Part 10)."""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', s)]


def format_time(ms: int) -> str:
    """Formats milliseconds into HH:MM:SS or MM:SS format."""
    if ms is None or ms < 0:
        return "00:00"
    total_seconds = int(ms / 1000)
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"
