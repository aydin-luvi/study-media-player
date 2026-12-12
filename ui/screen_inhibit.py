"""Keeps the screen awake while a video plays.

Linux (frame mode): LibVLC asks the desktop not to blank the screen only for a video window of
its own (window mode, see vlc_player.frame_output_wanted). In frame mode Qt paints the video, so
without this GNOME dims, blanks and locks the screen after its idle delay in the middle of a
lecture. Uses org.freedesktop.ScreenSaver Inhibit/UnInhibit on /ScreenSaver - the same call
LibVLC makes in window mode - which GNOME (gsd-screensaver-proxy), KDE and Xfce implement. The
desktop drops the request by itself when the app exits or crashes, so it cannot outlive us.
All calls are asynchronous: a slow or missing service never blocks the UI.

macOS: LibVLC never keeps the display awake for an application that embeds it (the VLC app
does that itself), so `caffeinate -d -i -w <our process>` runs while a video plays; -w ends it
together with the player, even after a crash.

Windows: SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED) on
the UI thread while a video plays; Windows clears it when the thread ends.

create_screen_inhibitor() picks the right one; all have set_active(bool).
"""
import os
import subprocess
import sys

from PyQt6.QtCore import QMetaType, QObject

try:   # QtDBus is part of PyQt6 on Linux; the Windows wheels do not have it
    from PyQt6.QtDBus import (
        QDBusArgument, QDBusConnection, QDBusMessage, QDBusPendingCallWatcher, QDBusPendingReply,
    )
except ImportError:   # pragma: no cover - only without QtDBus
    QDBusConnection = None

SERVICE = "org.freedesktop.ScreenSaver"
OBJECT_PATH = "/ScreenSaver"
INTERFACE = "org.freedesktop.ScreenSaver"
CALL_TIMEOUT_MS = 5000


class ScreenInhibitor(QObject):
    """`set_active(True)` while a video plays, `set_active(False)` otherwise (idempotent)."""

    def __init__(self, parent=None, bus: QDBusConnection = None,
                 app_name: str = "Study Media Player", reason: str = "Playing a video"):
        super().__init__(parent)
        self._bus = bus if bus is not None else QDBusConnection.sessionBus()
        self._app_name, self._reason = app_name, reason
        self._wanted = False
        self._cookie = None      # cookie of the inhibition the desktop granted
        self._pending = None     # watcher of an Inhibit call still in flight
        self.last_error = ""

    @property
    def active(self) -> bool:
        """True while the desktop holds an inhibition for us."""
        return self._cookie is not None

    def set_active(self, wanted: bool):
        self._wanted = bool(wanted)
        if not self._bus.isConnected():
            return
        if self._wanted and self._cookie is None and self._pending is None:
            msg = QDBusMessage.createMethodCall(SERVICE, OBJECT_PATH, INTERFACE, "Inhibit")
            msg.setArguments([self._app_name, self._reason])
            self._pending = QDBusPendingCallWatcher(self._bus.asyncCall(msg, CALL_TIMEOUT_MS), self)
            self._pending.finished.connect(self._on_inhibit_reply)
        elif not self._wanted and self._cookie is not None:
            self._uninhibit()
        # a release requested while Inhibit is in flight is handled when its reply arrives

    def _on_inhibit_reply(self, watcher):
        self._pending = None
        reply = QDBusPendingReply(watcher)
        watcher.deleteLater()
        if reply.isError():
            self.last_error = reply.error().name()
            return
        self._cookie = int(reply.argumentAt(0))
        if not self._wanted:   # paused/stopped before the desktop answered
            self._uninhibit()

    def _uninhibit(self):
        cookie = QDBusArgument()
        cookie.add(self._cookie, QMetaType.Type.UInt.value)   # UnInhibit takes a uint32
        msg = QDBusMessage.createMethodCall(SERVICE, OBJECT_PATH, INTERFACE, "UnInhibit")
        msg.setArguments([cookie])
        self._bus.send(msg)
        self._cookie = None


class MacScreenInhibitor(QObject):
    """macOS: a `caffeinate` child process while a video plays."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc = None
        self.last_error = ""

    @property
    def active(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def set_active(self, wanted: bool):
        if wanted and not self.active:
            try:
                self._proc = subprocess.Popen(
                    ["caffeinate", "-d", "-i", "-w", str(os.getpid())],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as e:
                self._proc, self.last_error = None, str(e)
        elif not wanted and self._proc is not None:
            proc, self._proc = self._proc, None
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()


class WindowsScreenInhibitor(QObject):
    """Windows: SetThreadExecutionState while a video plays (call it from the UI thread only)."""
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002

    def __init__(self, parent=None, kernel32=None):
        super().__init__(parent)
        if kernel32 is None:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint]
            kernel32.SetThreadExecutionState.restype = ctypes.c_uint
        self._kernel32 = kernel32
        self._active = False
        self.last_error = ""

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, wanted: bool):
        wanted = bool(wanted)
        if wanted == self._active:
            return
        flags = self.ES_CONTINUOUS | (self.ES_DISPLAY_REQUIRED | self.ES_SYSTEM_REQUIRED if wanted else 0)
        if self._kernel32.SetThreadExecutionState(flags) == 0:
            self.last_error = "SetThreadExecutionState failed"
            return
        self._active = wanted


def create_screen_inhibitor(parent=None, frame_mode: bool = True):
    """The screen-awake helper for this platform, or None where LibVLC already does it (Linux
    window mode) or nothing is available."""
    try:
        if sys.platform == "darwin":
            return MacScreenInhibitor(parent)
        if sys.platform == "win32":
            return WindowsScreenInhibitor(parent)
        if frame_mode and QDBusConnection is not None:
            return ScreenInhibitor(parent)
    except Exception as e:   # never stop the player from starting over this
        print(f"[Screen] Keeping the screen awake is not available: {e}")
    return None
