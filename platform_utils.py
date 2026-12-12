"""Operating-system integration helpers (file manager, folders) for Windows, Linux and macOS."""
import os
import subprocess
import sys

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices


def open_folder(path: str) -> bool:
    """Opens a folder in the system file manager."""
    if not path or not os.path.isdir(path):
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def windows_explorer() -> str:
    """Full path of Windows' explorer.exe (in the Windows folder)."""
    windows_dir = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    return os.path.join(windows_dir, "explorer.exe")


def _reveal_via_freedesktop_dbus(path: str) -> bool:
    """Asks the desktop's file manager (Nautilus, Dolphin, Nemo...) to select the file."""
    try:
        from PyQt6.QtDBus import QDBusConnection, QDBusInterface
    except ImportError:
        return False
    bus = QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    iface = QDBusInterface("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                           "org.freedesktop.FileManager1", bus)
    if not iface.isValid():
        return False
    reply = iface.call("ShowItems", [QUrl.fromLocalFile(path).toString()], "")
    return not reply.errorName()


def reveal_in_file_manager(path: str) -> bool:
    """Shows `path` selected in the system file manager (folder fallback)."""
    if not path or not os.path.exists(path):
        return False
    path = os.path.abspath(path)
    try:
        if sys.platform == "win32":
            # Argument list (no shell) so quotes in file names cannot inject options; the full
            # path, because Windows looks for "explorer" in the current folder first
            subprocess.Popen([windows_explorer(), "/select,", os.path.normpath(path)])
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
            return True
    except OSError:
        pass
    if _reveal_via_freedesktop_dbus(path):
        return True
    return open_folder(os.path.dirname(path))
