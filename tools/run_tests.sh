#!/usr/bin/env bash
# Runs the automated test suite. Every run uses a throw-away data directory and a private D-Bus
# session bus, so neither the real study library nor the desktop session (media controls, screen
# saver) is touched. Pass extra pytest arguments as needed, e.g. -k relocate.
#
#   tools/run_tests.sh          database + widget + frame-mode (Wayland path) tests headless, then
#                               window-mode playback on a private virtual X11 display
#                               (needs: sudo apt install python3-pytest xvfb)
set -u
cd "$(dirname "$(readlink -f "$0")")/.." || exit 1
export STUDY_PLAYER_VLC_ARGS="${STUDY_PLAYER_VLC_ARGS:---aout=dummy}"   # no sound during tests
tmp="${TMPDIR:-/tmp}"

# Private session bus; its socket lives in $tmp, so it also works where /tmp is read-only
# (some sandboxed or containerised environments). Without dbus-run-session the D-Bus tests skip
# themselves.
bus_conf="$tmp/study-player-test-bus.conf"
cat > "$bus_conf" <<EOF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:dir=$tmp</listen>
  <auth>EXTERNAL</auth>
  <apparmor mode="disabled"/>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
EOF
# pytest exit code 5 = "no tests collected" (a -k filter that matches nothing in one step)
step_status() { [ "$1" -eq 5 ] && echo 0 || echo "$1"; }
private_bus=()
command -v dbus-run-session >/dev/null && \
    private_bus=(dbus-run-session --config-file="$bus_conf" -- env STUDY_PLAYER_TEST_BUS=1)

echo "== Database, migration, merge/export, widget, notes layout, notebooks/quick notes/resume, safety copy, single-instance, library folder, speed/responsiveness, window state, Windows shortcuts / Open with, the Mac app, frame-mode (Wayland path) playback, subtitle and Turkish-text tests (headless)"
"${private_bus[@]}" env QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_database.py \
    tests/test_course_merge_and_document.py tests/test_ui_offscreen.py tests/test_single_instance.py \
    tests/test_library_location.py \
    tests/test_notes_layout.py tests/test_notebooks_and_resume.py tests/test_safeguard_library.py \
    tests/test_speed_and_responsiveness.py tests/test_window_state.py tests/test_windows_integration.py \
    tests/test_macos_integration.py tests/test_playback_frames.py tests/test_player_states.py tests/test_subtitles.py \
    tests/test_translations.py -q -p no:cacheprovider "$@"
status=$(step_status $?)

echo "== Window-mode (X11) playback, quick-note tool window + MPRIS media keys (virtual X11 display)"
if ! command -v xvfb-run >/dev/null; then
    echo "   skipped: install the virtual display first:  sudo apt install xvfb"
    exit $status
fi
xvfb_preload=()
if [ ! -w /tmp ]; then
    # Xvfb keeps its lock file in /tmp. Environments that mount /tmp read-only (some containers
    # and sandboxes) can give an LD_PRELOAD helper that redirects it.
    if [ -n "${STUDY_PLAYER_XVFB_PRELOAD:-}" ] && [ -f "$STUDY_PLAYER_XVFB_PRELOAD" ]; then
        xvfb_preload=(env LD_PRELOAD="$STUDY_PLAYER_XVFB_PRELOAD")
    else
        echo "   skipped: /tmp is read-only, and Xvfb needs it (or STUDY_PLAYER_XVFB_PRELOAD)"
        exit $status
    fi
fi
"${xvfb_preload[@]}" xvfb-run -a -s "-screen 0 1600x1000x24" env -u LD_PRELOAD \
    "${private_bus[@]}" env QT_QPA_PLATFORM=xcb python3 -m pytest tests/test_playback_x11.py \
    -q -p no:cacheprovider "$@"
x11_status=$(step_status $?)
status=$(( status || x11_status ))
exit $status
