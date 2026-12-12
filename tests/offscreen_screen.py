"""Qt's headless "offscreen" platform with a common 1920x1080 monitor (offscreen_screen.json)
instead of Qt's 800x800 default screen, which is smaller than the main window: the window sizes
itself to its screen and repairs windows that do not fit it (MainWindow._check_window_fits).
Used by the tests (conftest.py) and tools/make_screenshots.py.
"""
import os
from pathlib import Path

SCREEN_FILE = Path(__file__).resolve().with_name("offscreen_screen.json")


def platform_spec() -> str:
    """The value for QT_QPA_PLATFORM, for a QApplication made in the current folder.

    Qt splits that value at every ":" and has no way to escape one. A Windows path such as
    C:\\...\\offscreen_screen.json reaches Qt as "C", and Qt ends the whole program when the first
    window is made ("Could not find platform config file C"; GitHub's Windows machine,
    2026-12-05). On Windows the file is therefore named relative to the current folder (for
    example tests\\offscreen_screen.json in the project folder), which has no drive letter."""
    path = str(SCREEN_FILE)
    if os.path.splitdrive(path)[0].endswith(":"):
        try:
            path = os.path.relpath(path)
        except ValueError:          # the current folder is on another drive
            raise RuntimeError(f"Run this from the drive the project is on ({path[:2]}): Qt's offscreen "
                               "platform cannot be given a file path with a drive letter.") from None
    if ":" in path:
        raise RuntimeError(f"Qt's offscreen platform cannot be given a path with ':' in it: {path}")
    return f"offscreen:configfile={path}"


def windows_font_folder() -> str:
    """The folder for QT_QPA_FONTDIR on Windows. There Qt's offscreen platform reads fonts from
    one folder only - by default a "fonts" folder beside Qt's libraries, which the PyQt6 packages
    do not have - and without fonts it draws every letter as a box as wide as the font is high:
    "Course Overview" became "Course Over…" and the course name did not fit 460 pixels
    (GitHub, 2026-12-05). The system's fonts give the widths the player really has there."""
    return os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
