"""macOS: the player as an app in the user's own Applications folder (Launchpad, Spotlight, the
Dock, Finder's "Open With").

A Mac lists only apps (folders named *.app) in those places, and Finder hands an app the files to
open as an Apple Event ("open documents"), not as start arguments. The app made here is an
AppleScript applet, compiled on the Mac itself by `osacompile` (part of every macOS; nothing is
downloaded, so macOS does not ask whether to trust it). Its two handlers (`APPLET_SOURCE`) pass
the files Finder gives it to `Contents/Resources/start-player.sh`, which starts `main.py` of this
folder with the private .venv's Python (or start-macos.command in Terminal when that is not set
up). A player that is already running gets the files from the new launch (single_instance.py).

Everything stays in the user's account: ~/Applications/Study Media Player.app, no administrator
rights. The app declares videos, audio and folders with the rank "Alternate": it is offered in
"Open With" and accepts a course folder dropped on its icon, but it never becomes the default
player (the user chooses that in Finder: Get Info > Open with > Change All). An app of that name
is only replaced or removed when it carries the player's bundle identifier (it is ours). After its
Info.plist, icon and start script are written, the app is signed again ("ad hoc", for this Mac),
because they are part of the applet's signature.

Standard library only; importing this module does nothing, and it imports on every system (the
tests replace `_run`, which runs osacompile, codesign and lsregister, elsewhere).
"""
import os
import plistlib
import shlex
import shutil
import struct
import subprocess
import tempfile
import xml.parsers.expat
from pathlib import Path

import config

APP_NAME = config.APP_NAME
APP_ID = "StudyMediaPlayer.Player"                   # CFBundleIdentifier; marks the app as ours
FOLDER_KEY = "StudyMediaPlayerFolder"               # Info.plist: the player folder it starts
FORMAT_KEY = "StudyMediaPlayerAppFormat"            # Info.plist: rebuilt when this changes
APP_FORMAT = 1
ICON_FILE = "app_icon"                               # Contents/Resources/app_icon.icns
START_SCRIPT = "start-player.sh"                     # Contents/Resources/start-player.sh

PROJECT_DIR = Path(__file__).resolve().parent
ASSETS = PROJECT_DIR / "assets"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
              "LaunchServices.framework/Support/lsregister")

# Only macOS has these places; the tests switch it on elsewhere, with a stand-in for the tools
ENABLED = config.IS_MACOS

# The applet. `on open` receives the files and folders of "Open With" and of a drop on the icon;
# `on run` a plain start, `on reopen` a click on its Dock icon in the moment it is still running
# (a player that runs already is only brought forward). `do shell script` returns at once only when the command's output is
# redirected and it runs in the background (Apple, Technical Note TN2065). No properties or
# globals: an applet that has them writes itself back on quit, which would break its signature.
APPLET_SOURCE = """\
-- Study Media Player: starts the player with the files Finder hands to this app.
-- Made by the player (macos_integration.py); Contents/Resources/start-player.sh names its folder.

on run
	startPlayer({})
end run

on open droppedItems
	startPlayer(droppedItems)
end open

on reopen
	startPlayer({})
end reopen

on startPlayer(theItems)
	set launcherPath to POSIX path of (path to resource "start-player.sh")
	set shellCommand to "/bin/bash " & quoted form of launcherPath
	repeat with i from 1 to count of theItems
		set shellCommand to shellCommand & " " & quoted form of (POSIX path of (item i of theItems))
	end repeat
	do shell script shellCommand & " > /dev/null 2>&1 &"
end startPlayer
"""

# What Finder may hand to the app. LSItemContentTypes covers every type macOS (or the installed
# VLC) knows as a movie or audio; the extension list covers files of a type nobody declared.
DOCUMENT_TYPES = [
    {"CFBundleTypeName": "Video or audio file", "CFBundleTypeRole": "Viewer",
     "LSHandlerRank": "Alternate", "LSItemContentTypes": ["public.movie", "public.audio"]},
    {"CFBundleTypeName": "Video or audio file (by extension)", "CFBundleTypeRole": "Viewer",
     "LSHandlerRank": "Alternate",
     "CFBundleTypeExtensions": sorted(ext.lstrip(".") for ext in config.SUPPORTED_EXTENSIONS)},
    {"CFBundleTypeName": "Course folder", "CFBundleTypeRole": "Viewer",
     "LSHandlerRank": "Alternate", "LSItemContentTypes": ["public.folder"]},
]

# The owl in Apple's icon format: PNG pictures, each under its type code (1x and 2x sizes)
ICNS_ENTRIES = ((b"icp4", 16), (b"icp5", 32), (b"icp6", 64), (b"ic07", 128), (b"ic08", 256),
                (b"ic11", 32), (b"ic12", 64), (b"ic13", 256))


class IntegrationError(Exception):
    """The app could not be made or removed; the message says why, for the user."""


# --- places -------------------------------------------------------------------------------------

def applications_folder() -> Path:
    """The Applications folder of the user's home folder (Launchpad and Spotlight list it)."""
    return Path.home() / "Applications"


def app_path() -> Path:
    return applications_folder() / f"{APP_NAME}.app"


# --- the parts of the app -----------------------------------------------------------------------

def _icon_png(size: int) -> bytes:
    path = ASSETS / "app_icon.png" if size == 256 else ASSETS / "icons" / f"app_icon_{size}.png"
    return path.read_bytes()


def make_icns() -> bytes:
    """The owl as an .icns file: header, table of contents, then one PNG per entry."""
    entries = [(kind, _icon_png(size)) for kind, size in ICNS_ENTRIES]
    toc = b"TOC " + struct.pack(">I", 8 + 8 * len(entries)) + b"".join(
        kind + struct.pack(">I", 8 + len(data)) for kind, data in entries)
    body = toc + b"".join(kind + struct.pack(">I", 8 + len(data)) + data for kind, data in entries)
    return b"icns" + struct.pack(">I", 8 + len(body)) + body


def start_script(folder: Path) -> str:
    """Contents/Resources/start-player.sh: starts the player of `folder` with the given files.
    `osascript` and `open` are found on the fixed PATH of `do shell script` (/usr/bin)."""
    folder_text = shlex.quote(str(folder))
    return f"""#!/bin/bash
# Study Media Player: started by the app in the Applications folder with the files Finder handed
# it. Written by the player (macos_integration.py) when the app was made; start-macos.command in a
# moved player folder makes the app follow it.
PLAYER_FOLDER={folder_text}

if ! cd "$PLAYER_FOLDER" 2>/dev/null || [ ! -f main.py ]; then
    osascript -e 'on run argv' \\
        -e 'display alert "Study Media Player" message ("Study Media Player could not open its folder:" & return & item 1 of argv & return & return & "If the folder was moved or renamed, double-click start-macos.command in its new place once: the app then follows it. If macOS asked whether Study Media Player may use that folder, allow it in System Settings > Privacy & Security > Files and Folders.")' \\
        -e 'end run' "$PLAYER_FOLDER" >/dev/null 2>&1
    exit 1
fi

PY=.venv/bin/python3
if [ -x "$PY" ] && "$PY" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PyQt6', 'vlc', 'imageio_ffmpeg')) else 1)" 2>/dev/null; then
    exec "$PY" main.py "$@" > .venv/last-start.log 2>&1
fi
# Not set up in this folder yet, or Python was updated: the start file sets it up in Terminal
exec open -a Terminal "$PLAYER_FOLDER/start-macos.command"
"""


def _read_info(app: Path) -> dict:
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            info = plistlib.load(f)
    except (OSError, ValueError, xml.parsers.expat.ExpatError):
        return {}
    return info if isinstance(info, dict) else {}


def _is_ours(app: Path) -> bool:
    return _read_info(app).get("CFBundleIdentifier") == APP_ID


def _customize(bundle: Path):
    """Turns the applet osacompile made into the player's app: name, identifier, the file types
    for "Open With", the player folder, the owl icon and the start script."""
    contents = bundle / "Contents"
    info = _read_info(bundle)
    if not info:
        raise IntegrationError("macOS made an app without a readable Info.plist.")
    info.update({
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": APP_ID,
        "CFBundleShortVersionString": config.APP_VERSION,
        "CFBundleVersion": config.APP_VERSION,
        "CFBundleIconFile": ICON_FILE,
        "CFBundleDocumentTypes": DOCUMENT_TYPES,
        FOLDER_KEY: str(PROJECT_DIR),
        FORMAT_KEY: APP_FORMAT,
    })
    info.pop("CFBundleIconName", None)          # would choose the applet's icon in Assets.car
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(info, f)
    resources = contents / "Resources"
    resources.mkdir(exist_ok=True)
    for old_icon in list(resources.glob("*.icns")) + [resources / "Assets.car"]:
        if old_icon.is_file():
            old_icon.unlink()                   # applet.icns / droplet.icns: the script icon
    (resources / f"{ICON_FILE}.icns").write_bytes(make_icns())
    script = resources / START_SCRIPT
    script.write_text(start_script(PROJECT_DIR), encoding="utf-8")
    script.chmod(0o755)


# --- macOS tools ----------------------------------------------------------------------------------

def _run(args: list, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _tool_message(result: subprocess.CompletedProcess) -> str:
    text = (result.stderr or result.stdout or "").strip()
    return text.splitlines()[-1] if text else f"exit status {result.returncode}"


def _lsregister(flag: str, app: Path):
    """Tells Launch Services about the app at once (-f) or that it is gone (-u), so Finder's
    "Open With" is up to date without logging out. Launch Services also finds it on its own."""
    try:
        _run([LSREGISTER, flag, str(app)], timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _build(target: Path):
    """Makes the app in a temporary folder and only then puts it in place (an existing app of
    ours stays as it was when anything fails)."""
    target.parent.mkdir(parents=True, exist_ok=True)       # ~/Applications may not exist yet
    staging = Path(tempfile.mkdtemp(prefix="study-media-player-app-"))
    try:
        source = staging / "start.applescript"
        source.write_text(APPLET_SOURCE, encoding="utf-8")
        built = staging / target.name
        result = _run(["/usr/bin/osacompile", "-o", str(built), str(source)])
        if result.returncode != 0 or not (built / "Contents" / "Info.plist").is_file():
            raise IntegrationError(f"macOS could not make the app (osacompile: {_tool_message(result)}).")
        _customize(built)
        result = _run(["/usr/bin/codesign", "--force", "--sign", "-", str(built)])
        if result.returncode != 0:
            raise IntegrationError(f"macOS could not sign the app (codesign: {_tool_message(result)}).")
        previous = None
        if os.path.lexists(target):
            previous = staging / "previous.app"
            shutil.move(str(target), str(previous))
        try:
            shutil.move(str(built), str(target))
        except OSError:
            if previous is not None and not os.path.lexists(target):
                shutil.move(str(previous), str(target))        # the old app goes back
            raise
    except OSError as e:
        raise IntegrationError(f"The app {target} could not be written: {e}") from e
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _lsregister("-f", target)


def _add():
    app = app_path()
    if os.path.lexists(app) and not _is_ours(app):
        raise IntegrationError(f'There is already an app "{app.name}" in {app.parent} that this '
                               "player did not make; it was left as it is.")
    _build(app)


def _remove():
    app = app_path()
    if not os.path.lexists(app):
        return
    if not _is_ours(app):
        raise IntegrationError(f'The app "{app.name}" in {app.parent} was not made by this player; '
                               "it was left as it is.")
    _lsregister("-u", app)
    try:
        shutil.rmtree(app)
    except OSError as e:
        raise IntegrationError(f"The app {app} could not be removed ({e}). Drag it from the "
                               "Applications folder to the Trash instead.") from e


# --- public -----------------------------------------------------------------------------------

def status() -> dict:
    """{"app": whether our app is in the Applications folder, "folder": the player folder it
    starts (None when there is no app)}."""
    app = app_path() if ENABLED else None
    if app is None or not app.is_dir() or not _is_ours(app):
        return {"app": False, "folder": None}
    folder = _read_info(app).get(FOLDER_KEY)
    return {"app": True, "folder": Path(folder) if isinstance(folder, str) and folder else None}


def apply(on: bool) -> list:
    """Makes the app for this folder (again) or removes it. Returns the problems as messages for
    the user (empty: done)."""
    if not ENABLED:
        return ["The app in the Applications folder is made on macOS only."]
    try:
        (_add if on else _remove)()
    except IntegrationError as e:
        return [str(e)]
    except (OSError, subprocess.SubprocessError) as e:
        return [f"The app could not be {'made' if on else 'removed'}: {e}"]
    return []


def add_all() -> list:
    return apply(True)


def remove_all() -> list:
    return apply(False)


def reveal_app():
    """Shows the app selected in Finder (to drag it to the Dock)."""
    try:
        _run(["/usr/bin/open", "-R", str(app_path())], timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def repair_if_moved() -> bool:
    """At start: when our app starts a player folder that no longer exists (moved or renamed),
    or was made by an older version of this module, it is made again for this folder. An app
    that starts another copy which still exists is left alone. Returns True when rebuilt."""
    if not ENABLED:
        return False
    app = app_path()
    if not app.is_dir() or not _is_ours(app):
        return False
    info = _read_info(app)
    folder = info.get(FOLDER_KEY)
    folder = Path(folder) if isinstance(folder, str) and folder else None
    if folder is not None and folder != PROJECT_DIR and (folder / "main.py").is_file():
        return False
    if folder == PROJECT_DIR and info.get(FORMAT_KEY) == APP_FORMAT:
        return False
    _build(app)
    return True
