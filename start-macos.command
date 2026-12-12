#!/bin/bash
# Study Media Player - start on a Mac. Double-click this file (or run it in Terminal).
#
# Needs Python 3.10 or newer (python.org) and VLC (videolan.org, in the Applications folder).
# The first start puts the Python packages the player needs (PyQt6, python-vlc, imageio-ffmpeg;
# about 150 MB) into a private .venv folder inside this folder, after asking. Nothing else on
# the Mac is changed.
#
#   ./start-macos.command                start the player
#   ./start-macos.command --check        only check that everything is in place
cd "$(dirname "$0")" || exit 1

say() { printf '%s\n' "$*"; }
ask_yes() {   # ask_yes "question" -> 0 for yes (Enter alone means yes)
    printf '%s\nPress Enter for yes, or type N and press Enter for no: ' "$1"
    read -r answer || return 1
    case "$answer" in [nN]|[nN][oO]) return 1 ;; *) return 0 ;; esac
}
finish() {   # keeps the Terminal window readable before it is closed
    printf '\n%s\n\n' "$1"
    read -r -p "Press Enter to close this window. " _
    exit 1
}

# --- Python 3.10 or newer: python.org, Homebrew or another install; never Apple's 3.9 ---------
PY=""
for candidate in .venv/bin/python3 \
                 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
                 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
                 $(ls -d /Library/Frameworks/Python.framework/Versions/3.*/bin/python3 2>/dev/null | sort -r); do
    if [ -x "$candidate" ] && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        PY="$candidate"
        break
    fi
done
if [ -z "$PY" ]; then
    say "Python 3.10 or newer is needed, and it is not installed yet." \
        "Download the macOS installer from https://www.python.org/downloads/macos/ , install it," \
        "then double-click start-macos.command again."
    ask_yes "Open the download page now?" && open "https://www.python.org/downloads/macos/"
    finish "Waiting for Python to be installed."
fi

# --- VLC (the playback engine) -------------------------------------------------------------
if [ ! -e /Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib ] \
        && [ ! -e "$HOME/Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib" ]; then
    say "VLC media player is needed (the player uses its playback engine) and it was not found in" \
        "the Applications folder. Download it from https://www.videolan.org , open the .dmg and drag" \
        "VLC into Applications, then double-click start-macos.command again."
    ask_yes "Open the download page now?" && open "https://www.videolan.org/vlc/download-macosx.html"
    finish "Waiting for VLC to be installed."
fi

# --- the private .venv with the Python packages ------------------------------------------------
if [ "$PY" != ".venv/bin/python3" ]; then
    say "First start: the player needs a few Python packages (PyQt6, python-vlc, imageio-ffmpeg;" \
        "about 150 MB). They go into a folder named .venv inside this folder."
    [ "${1:-}" = "--check" ] && finish "Not set up yet: double-click start-macos.command to set it up."
    ask_yes "Download and set them up now?" || finish "Nothing was installed."
    "$PY" -m venv --clear .venv || finish "Could not create the .venv folder."   # --clear: a .venv of a removed Python
    PY=.venv/bin/python3
fi
if ! "$PY" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PyQt6', 'vlc', 'imageio_ffmpeg')) else 1)" 2>/dev/null; then
    "$PY" -m pip install -r requirements.txt || finish "Downloading the packages failed (internet connection?). Double-click start-macos.command to try again."
fi

if [ "${1:-}" = "--check" ]; then
    exec "$PY" main.py --check
fi
if ! "$PY" main.py --check >/dev/null 2>&1; then
    "$PY" main.py --check
    finish "Something the player needs is missing (see above)."
fi

# --- once per set-up: the app in the Applications folder (Launchpad, Spotlight, Dock, Open With)
if [ $# -eq 0 ] && [ ! -e .venv/app-offered.txt ]; then
    say ""
    say "The player can be added to the Applications folder of your account, with its owl icon." \
        "Then you find it in Launchpad and Spotlight, can keep it in the Dock and can open videos" \
        "with it from Finder (right-click a video, Open With). You do not need this file any more."
    if ask_yes "Add Study Media Player to your Applications folder?"; then
        "$PY" main.py --add-shortcuts || read -r -p "Press Enter to continue. " _
    else
        say "Nothing was added. You can add it later in the player: Settings," \
            "\"Applications Folder, Dock & Open With\"."
    fi
    say "This question is asked only once." > .venv/app-offered.txt
fi

# Started on its own, so closing this Terminal window does not close the player. Messages go
# to .venv/last-start.log (useful when something goes wrong).
nohup "$PY" main.py "$@" > .venv/last-start.log 2>&1 &
say "Study Media Player is starting. You can close this window."
