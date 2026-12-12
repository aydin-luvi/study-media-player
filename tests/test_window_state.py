"""The main window's layout follows its real state, and the window always fits its screen.

GNOME (and Ubuntu's Tiling Assistant) can change the window state on their own: Super+Left /
Right / Up take a fullscreen window out of fullscreen. The app used to keep its video-only
fullscreen layout inside the normal window, and Tiling Assistant later restored the fullscreen
size as the "normal" size: a window as big as the screen, with its resize corners outside it,
that ended up on one side of the second monitor. These tests drive the same state changes
through the window handle (the path a compositor's request takes inside Qt) on the offscreen
platform with a 1920x1080 screen (tests/conftest.py). The same sequences were also checked in a
real, headless GNOME Shell 50 session with Tiling Assistant and two 1920x1080 monitors.
"""
import os
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtTest import QTest

from conftest import dispose, process_events

if not os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen"):
    pytest.skip("these tests run on the offscreen platform", allow_module_level=True)


def _shot(widget, name):
    shots = os.environ.get("VERIFY_SHOT_DIR")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(shots) / name), "PNG")


def _window(qapp, width=1320, height=820):
    from ui.main_window import MainWindow
    w = MainWindow(resume_last_lesson=False)
    w.resize(width, height)
    w.show()
    process_events(qapp, 100)
    return w


def _layout(w):
    return {"menu": w.menuBar().isVisible(), "header": w.top_bar.isVisible(),
            "playlist": w.playlist_widget.isVisible()}


def _desktop_sets(qapp, w, state):
    """A state change requested by the desktop, not by the app (QWindow, not QWidget)."""
    w.windowHandle().setWindowStates(state)
    process_events(qapp, 150)


def test_layout_follows_state_changes_made_by_the_desktop(qapp, courses_library):
    w = _window(qapp)
    try:
        normal = {"menu": True, "header": True, "playlist": True}
        video_only = {"menu": False, "header": False, "playlist": False}
        assert _layout(w) == normal

        QTest.keyClick(w, Qt.Key.Key_F)                         # the app's own fullscreen (F)
        process_events(qapp, 150)
        print("after F:", w.isFullScreen(), _layout(w))
        assert w.isFullScreen() and _layout(w) == video_only

        # Super+Left / Super+Right: the desktop leaves fullscreen and tiles the window
        _desktop_sets(qapp, w, Qt.WindowState.WindowNoState)
        print("desktop left fullscreen:", w.isFullScreen(), _layout(w))
        assert not w.isFullScreen() and _layout(w) == normal

        # the desktop makes it fullscreen, then Super+Up maximizes it
        _desktop_sets(qapp, w, Qt.WindowState.WindowFullScreen)
        assert _layout(w) == video_only
        _desktop_sets(qapp, w, Qt.WindowState.WindowMaximized)
        print("desktop maximized:", w.isMaximized(), _layout(w))
        assert w.isMaximized() and _layout(w) == normal

        # F and Esc still work, and Esc returns to the maximized window it came from
        QTest.keyClick(w, Qt.Key.Key_F)
        process_events(qapp, 150)
        assert w.isFullScreen() and _layout(w) == video_only
        QTest.keyClick(w, Qt.Key.Key_Escape)
        process_events(qapp, 150)
        print("after Esc:", w.isMaximized(), _layout(w))
        assert w.isMaximized() and _layout(w) == normal

        # a hidden playlist stays hidden when the header comes back
        _desktop_sets(qapp, w, Qt.WindowState.WindowNoState)
        w.btn_sidebar_toggle.click()
        process_events(qapp, 100)
        _desktop_sets(qapp, w, Qt.WindowState.WindowFullScreen)
        _desktop_sets(qapp, w, Qt.WindowState.WindowNoState)
        assert _layout(w) == {"menu": True, "header": True, "playlist": False}
    finally:
        dispose(qapp, w)


def test_header_is_compacted_when_it_reappears_in_a_narrower_window(qapp, courses_library):
    """Fullscreen, then the desktop tiles the window to half a monitor: the header comes back at
    924 px and must shorten its labels instead of cutting the course name down to "Pr…"."""
    w = _window(qapp)
    try:
        full_name = w.course_combo.currentText()
        QTest.keyClick(w, Qt.Key.Key_F)
        process_events(qapp, 150)
        _desktop_sets(qapp, w, Qt.WindowState.WindowNoState)
        w.resize(924, 1010)                                     # Tiling Assistant: left half
        process_events(qapp, 300)
        bar = w.top_bar
        sticking_out = [c.objectName() or type(c).__name__ for c in bar.children()
                        if c.isWidgetType() and c.isVisible() and c.geometry().right() > bar.width()]
        print("header:", w.top_logo.text(), "|", w.course_combo.displayed_text(), "|",
              [b.text() for b in (w.new_course_btn, w.btn_sidebar_toggle, w.btn_notes_toggle)])
        _shot(w, "window_tiled_left_after_fullscreen.png")
        assert w.top_logo.text() == "🦉"                       # shortened first
        assert w.course_combo.displayed_text() == full_name   # the course name is not cut
        assert sticking_out == []
    finally:
        dispose(qapp, w)


def test_a_window_that_does_not_fit_the_screen_is_repaired(qapp, courses_library):
    from ui.main_window import default_window_size
    w = _window(qapp)
    try:
        avail = w.screen().availableGeometry()
        assert (avail.width(), avail.height()) == (1920, 1080)
        expected = default_window_size(avail)

        assert w._fit_timer.interval() == 450    # the check runs 450 ms after the last resize ...
        w._fit_timer.setInterval(40)             # ... here sooner: the test is about what it does

        def settle(size):
            """Resizes, then waits until the window stops changing: the check runs 40 ms after the
            resize arrives, but on GitHub's Windows machine a whole-window repaint takes ~300 ms,
            so the resize (and the check) came after a fixed 150 ms wait (2026-12-05)."""
            w.resize(*size)
            w._last_fit_fix = 0.0
            process_events(qapp, 150)
            deadline, last = time.monotonic() + 3, None
            while time.monotonic() < deadline and (w._fit_timer.isActive() or (w.width(), w.height()) != last):
                last = (w.width(), w.height())
                process_events(qapp, 50)
            return w.width(), w.height()

        # On GNOME the title bar (~40 px) sits above the contents: the restored fullscreen size
        # was 1918x1040 there. The offscreen test platform draws no title bar.
        full_h = avail.height() - 2 - w._title_bar_height()
        results = {
            "covers the screen (restored fullscreen size)": settle((1918, full_h)),
            "wider than the screen": settle((2400, 700)),
            "half a monitor, full height (tiled)": settle((958, full_h)),
            "full width, half height (tiled top)": settle((1918, 540)),
            "normal": settle((1100, 700)),
        }
        for k, v in results.items():
            print(f"{k:48s} -> {v[0]}x{v[1]}")
        assert results["covers the screen (restored fullscreen size)"] == (expected.width(), expected.height())
        assert results["wider than the screen"] == (expected.width(), 700)
        assert results["half a monitor, full height (tiled)"] == (958, full_h)
        assert results["full width, half height (tiled top)"] == (1918, 540)
        assert results["normal"] == (1100, 700)

        # a maximized window is the desktop's business
        w.showMaximized()
        process_events(qapp, 700)
        assert w.isMaximized()
    finally:
        dispose(qapp, w)


def test_window_size_fits_small_screens():
    from ui.main_window import default_window_size, MIN_WINDOW_SIZE, WAYLAND_TITLE_BAR
    for screen, expected in (((1920, 1080), (1320, 820)), ((2560, 1440), (1320, 820)),
                             ((1366, 768), (1161, 616)), ((1280, 720), (1088, 576)),
                             ((1536, 864), (1305, 698))):
        size = default_window_size(QRect(0, 0, *screen))
        print(screen, "->", size.width(), "x", size.height())
        assert (size.width(), size.height()) == expected
        assert size.width() <= screen[0] and size.height() + WAYLAND_TITLE_BAR <= screen[1]
        assert size.width() >= MIN_WINDOW_SIZE[0] and size.height() >= MIN_WINDOW_SIZE[1]


def test_ctrl_0_brings_the_window_back(qapp, courses_library):
    from ui.main_window import default_window_size
    w = _window(qapp)
    try:
        expected = default_window_size(w.screen().availableGeometry())
        QTest.keyClick(w, Qt.Key.Key_F)
        process_events(qapp, 150)
        assert w.isFullScreen()
        QTest.keyClick(w, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)   # menu bar hidden here
        process_events(qapp, 300)
        print("from fullscreen:", w.isFullScreen(), w.size(), _layout(w))
        assert not w.isFullScreen() and w.top_bar.isVisible()
        assert w.size() == QSize(expected.width(), expected.height())

        w.showMaximized()
        process_events(qapp, 150)
        QTest.keyClick(w, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)   # through the menu
        process_events(qapp, 300)
        frame = w.frameGeometry()
        print("from maximized:", w.isMaximized(), frame)
        assert not w.isMaximized()
        assert w.screen().availableGeometry().contains(frame)
    finally:
        dispose(qapp, w)


def test_wayland_window_announces_a_finite_maximum_size(qapp, courses_library, monkeypatch):
    """With Qt's default "no maximum", GNOME later tiled the window without giving it a width
    and it stuck out past the screen edge (headless GNOME 50 + Tiling Assistant run)."""
    import ui.main_window as mw
    monkeypatch.setattr(mw.QApplication, "platformName", staticmethod(lambda: "wayland"))
    w = mw.MainWindow(resume_last_lesson=False)
    try:
        assert (w.maximumWidth(), w.maximumHeight()) == (16000, 16000)
    finally:
        dispose(qapp, w)
    monkeypatch.setattr(mw.QApplication, "platformName", staticmethod(lambda: "xcb"))
    w = mw.MainWindow(resume_last_lesson=False)
    try:
        assert w.maximumWidth() > 16000                    # other platforms are left alone
    finally:
        dispose(qapp, w)


def test_notes_drawer_is_never_cut_off_in_a_narrow_window(qapp, courses_library):
    """Video (500) + playlist (280) + notes drawer (320) need 1108 px. In a window tiled to half
    a 1920 monitor the drawer used to stick out past the right edge; now one side panel gives
    way to the other."""
    w = _window(qapp)
    try:
        def state():
            right = w.notes_widget.mapTo(w, w.notes_widget.rect().topRight()).x()
            return (w.playlist_widget.isVisible(), w.btn_sidebar_toggle.isChecked(),
                    w.notes_widget.isVisible(), w.btn_notes_toggle.isChecked(), right < w.width())

        w.btn_notes_toggle.click()
        process_events(qapp, 150)
        assert state() == (True, True, True, True, True)          # wide window: both

        w.resize(960, 1000)                                        # tiled to half a monitor
        process_events(qapp, 200)
        print("960 px:", state())
        assert state() == (False, False, True, True, True)        # playlist gives way

        w.btn_sidebar_toggle.click()                               # P: playlist back, drawer closes
        process_events(qapp, 150)
        print("P:", state()[:4])
        assert state()[:4] == (True, True, False, False)

        w.btn_notes_toggle.click()                                 # N: drawer back, playlist closes
        process_events(qapp, 150)
        assert state() == (False, False, True, True, True)

        w.resize(1320, 820)
        process_events(qapp, 150)
        w.btn_sidebar_toggle.click()
        process_events(qapp, 150)
        assert state() == (True, True, True, True, True)          # room again: both
    finally:
        dispose(qapp, w)


def test_restore_wait_follows_the_windows_animation_setting(monkeypatch):
    """Window mode: the controls bar waits RESTORE_ANIMATION_MS after the window is restored from
    the taskbar, because Windows animates the window but not the bar's own window. Without that
    animation ("Animate windows when minimizing and maximizing" off) there is nothing to wait for.
    Runs everywhere with a stand-in for the Windows API (SystemParametersInfoW)."""
    import ctypes
    import types
    import ui.main_window as mw
    calls = []

    def windows(min_animate, ok=1):
        def spi(action, size, info, flags):
            calls.append((action, size, flags))
            info._obj.iMinAnimate = min_animate          # byref(): the structure handed over
            return ok
        monkeypatch.setattr(mw.sys, "platform", "win32")
        monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(
            user32=types.SimpleNamespace(SystemParametersInfoW=spi)), raising=False)

    windows(min_animate=1)
    assert mw.restore_animation_ms() == mw.RESTORE_ANIMATION_MS > 0
    assert calls == [(0x0048, 8, 0)]                     # SPI_GETANIMATION, sizeof(ANIMATIONINFO)
    windows(min_animate=0)
    assert mw.restore_animation_ms() == 0
    windows(min_animate=0, ok=0)                         # the call failed: wait to be safe
    assert mw.restore_animation_ms() == mw.RESTORE_ANIMATION_MS
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(), raising=False)
    assert mw.restore_animation_ms() == mw.RESTORE_ANIMATION_MS
    monkeypatch.setattr(mw.sys, "platform", "linux")
    assert mw.restore_animation_ms() == mw.RESTORE_ANIMATION_MS


def test_frame_mode_controls_come_back_with_the_window(qapp, courses_library, monkeypatch):
    """Frame mode (Wayland, macOS): the controls bar is part of the window and animates with it,
    so it is back at once after a restore from the taskbar (no wait), across the video's bottom."""
    import ui.main_window as mw
    monkeypatch.setattr(mw, "restore_animation_ms", lambda: 5000)
    w = _window(qapp)
    bar = w.controls_widget
    try:
        assert not bar.isWindow()
        assert bar.isVisible()
        w.showMinimized()
        process_events(qapp, 100)
        assert w.isMinimized() and not bar.isVisible()
        w.showNormal()
        process_events(qapp, 100)
        assert not w._restore_hold.isActive()
        assert bar.isVisible() and bar.geometry().bottom() == w.video_widget.rect().bottom()
        assert bar.width() == w.video_widget.width()
    finally:
        dispose(qapp, w)
