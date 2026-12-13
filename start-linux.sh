#!/usr/bin/env bash
# Study Media Player - start on Linux.
#
#   ./start-linux.sh                 start the player
#   ./start-linux.sh lecture.mkv     open a file, or a folder of lessons as a course
#   ./start-linux.sh --check         only check that everything the player needs is installed
#
# Ubuntu, Debian, Linux Mint and other apt-based systems: the player uses the system's own
# packages (signed and kept up to date by the distribution). Anything missing is listed with the
# exact apt command, and in a terminal you are asked whether to install it (sudo asks for your
# password). Other distributions: the Python parts go into a private .venv folder inside this
# folder (after asking); VLC itself comes from the distribution.
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1

say() { printf '%s\n' "$*"; }
interactive() { [ -t 0 ] && [ -t 1 ]; }
ask_yes() {   # ask_yes "question" -> 0 for yes (Enter alone means no)
    interactive || return 1
    printf '%s\nType Y and press Enter for yes, or just press Enter for no: ' "$1"
    read -r answer || return 1
    case "$answer" in [yY]|[yY][eE][sS]) return 0 ;; *) return 1 ;; esac
}
fail() {
    printf '\n%s\n' "$1"
    command -v notify-send >/dev/null && notify-send "Study Media Player" "$1" 2>/dev/null
    exit 1
}

check_only=0
[ "${1:-}" = "--check" ] && check_only=1

# --- Python 3.10 or newer ---------------------------------------------------------------------
PY=""
if [ -x .venv/bin/python ] && .venv/bin/python -c 'import sys' 2>/dev/null; then
    PY=.venv/bin/python               # set up by an earlier start (and its Python still works)
elif command -v python3 >/dev/null; then
    PY=python3
fi
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    fail "Python 3.10 or newer is needed. Install it with your distribution's package manager (Ubuntu: sudo apt install python3)."
fi

# --- apt-based systems: the distribution's packages -----------------------------------------
if [ "$PY" = python3 ] && command -v apt-get >/dev/null; then
    missing=()
    "$PY" -c "import PyQt6.QtWidgets" 2>/dev/null || missing+=(python3-pyqt6)
    if ! "$PY" -c "import vlc" 2>/dev/null; then
        missing+=(python3-vlc vlc)
    elif ! "$PY" -c "import vlc, sys; sys.exit(0 if getattr(vlc, 'dll', None) else 1)" 2>/dev/null; then
        missing+=(vlc)
    fi
    if command -v ldconfig >/dev/null && ! ldconfig -p 2>/dev/null | grep -q "libxcb-cursor.so.0"; then
        missing+=(libxcb-cursor0)
    fi
    # Wayland sessions: without Qt's Wayland plugin the player falls back to XWayland, which
    # GNOME renders blurry at fractional display scales (125 %, 150 %, 175 %). python3-pyqt6
    # does not bring it, so it is asked for together with PyQt6 on a fresh system (it used to
    # take a second round of sudo on the next start).
    if [ -n "${WAYLAND_DISPLAY:-}" ] && ! "$PY" -c "import PyQt6.QtCore" 2>/dev/null; then
        missing+=(qt6-wayland)
    elif [ -n "${WAYLAND_DISPLAY:-}" ] && ! "$PY" -c "
import sys
from pathlib import Path
from PyQt6.QtCore import QLibraryInfo
d = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)) / 'platforms'
sys.exit(0 if any(d.glob('libqwayland*.so')) else 1)" 2>/dev/null; then
        missing+=(qt6-wayland)
    fi
    command -v ffmpeg >/dev/null || missing+=(ffmpeg)

    if [ ${#missing[@]} -gt 0 ]; then
        printf '%s\n\n    %s\n\n' "Study Media Player needs a few packages that are not installed yet:" \
            "sudo apt install ${missing[*]}"
        if [ $check_only = 0 ] && ask_yes "Install them now? (sudo asks for your password)"; then
            sudo apt install "${missing[@]}" || fail "The installation did not finish. Run the command above yourself, then start ./start-linux.sh again."
        else
            fail "Run that command once (copy it into a terminal), then start ./start-linux.sh again."
        fi
    fi
    exec "$PY" main.py "$@"
fi

# --- other distributions: a private .venv inside this folder ----------------------------------
if [ "$PY" = python3 ]; then
    say "The Python packages the player needs (PyQt6, python-vlc, imageio-ffmpeg; about 150 MB)" \
        "go into a private folder (.venv) inside this folder; nothing else on the computer changes."
    [ $check_only = 1 ] && fail "Not set up yet: start ./start-linux.sh without --check to set it up."
    ask_yes "Download and set them up now?" || fail "Nothing was installed. Start ./start-linux.sh again in a terminal to set up the player."
    python3 -m venv --clear .venv || fail "Could not create .venv (Debian/Ubuntu: sudo apt install python3-venv)."
    PY=.venv/bin/python
fi
if ! "$PY" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PyQt6', 'vlc', 'imageio_ffmpeg')) else 1)" 2>/dev/null; then
    "$PY" -m pip install -r requirements.txt || fail "Downloading the Python packages failed (internet connection?). Start ./start-linux.sh again to retry."
fi
if ! "$PY" -c "import vlc, sys; sys.exit(0 if getattr(vlc, 'dll', None) else 1)" 2>/dev/null; then
    fail "VLC is not installed. Install it from your distribution (Fedora: sudo dnf install vlc, Arch: sudo pacman -S vlc, openSUSE: sudo zypper install vlc), then start ./start-linux.sh again."
fi
exec "$PY" main.py "$@"
