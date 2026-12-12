#!/usr/bin/env bash
# Adds "Study Media Player" to the app menu / dock of Linux desktops (GNOME, KDE, Xfce, ...) and
# to "Open With" for video and audio files.
#   tools/install_desktop_entry.sh             install (or update) the launcher
#   tools/install_desktop_entry.sh --uninstall remove what this script installed
# Writes only to your own folders, no sudo needed:
#   ~/.local/share/applications/study-media-player.desktop
#   ~/.local/share/icons/hicolor/<size>/apps/study-media-player.png (16 ... 256 px)
# Run it again after moving the project folder.
set -eu
PROJECT_DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS_DIR="$DATA_HOME/applications"
ICONS_DIR="$DATA_HOME/icons/hicolor"
ENTRY="$APPS_DIR/study-media-player.desktop"
ICON_NAME="study-media-player"
SIZES="16 24 32 48 64 128 256"

icon_source() {   # the owl at size $1 (the small sizes are cropped tighter, see assets/icons)
    if [ "$1" = 256 ]; then echo "$PROJECT_DIR/assets/app_icon.png"
    else echo "$PROJECT_DIR/assets/icons/app_icon_$1.png"; fi
}

refresh_caches() {
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$ICONS_DIR" 2>/dev/null || true
}

if [ "${1:-}" = "--uninstall" ]; then
    if [ -f "$ENTRY" ] && grep -q "^X-StudyMediaPlayer-Generated=true" "$ENTRY"; then
        rm -- "$ENTRY"
        echo "Removed $ENTRY"
    else
        echo "No launcher created by this script at $ENTRY."
    fi
    for size in $SIZES; do
        icon="$ICONS_DIR/${size}x${size}/apps/$ICON_NAME.png"
        [ -f "$icon" ] && rm -- "$icon" && echo "Removed $icon"
    done
    refresh_caches
    exit 0
fi

for size in $SIZES; do
    src="$(icon_source "$size")"
    [ -f "$src" ] || continue
    mkdir -p "$ICONS_DIR/${size}x${size}/apps"
    cp -- "$src" "$ICONS_DIR/${size}x${size}/apps/$ICON_NAME.png"
done

# Desktop Entry spec: quote the executable path; escape \ " ` $ inside it, and write % as %%
quoted_exec=$(printf '%s' "$PROJECT_DIR/start-linux.sh" | sed -e 's/[\\"`$]/\\&/g' -e 's/%/%%/g')

mkdir -p "$APPS_DIR"
chmod +x "$PROJECT_DIR/start-linux.sh"
cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Version=1.5
Name=Study Media Player
GenericName=Study Video Player
Comment=Course-first video and audio player with timestamped notes
Exec="$quoted_exec" %F
Icon=$ICON_NAME
Terminal=false
Categories=AudioVideo;Video;Player;
Keywords=video;lecture;course;notes;study;vlc;
MimeType=video/mp4;video/x-matroska;video/webm;video/x-msvideo;video/quicktime;video/x-flv;video/x-ms-wmv;video/mpeg;video/mp2t;video/3gpp;video/ogg;video/x-m4v;audio/mpeg;audio/mp4;audio/aac;audio/flac;audio/x-wav;audio/ogg;audio/opus;audio/x-ms-wma;
StartupWMClass=Study Media Player
StartupNotify=true
X-StudyMediaPlayer-Generated=true
EOF
chmod 644 "$ENTRY"

if command -v desktop-file-validate >/dev/null; then
    desktop-file-validate "$ENTRY" && echo "Launcher validated."
fi
refresh_caches

echo "Installed: $ENTRY"
echo "Open the app menu (Super key) and search \"Study Media Player\"; right-click it to pin it to the dock."
echo "Video files: right-click -> Open With -> Study Media Player."
