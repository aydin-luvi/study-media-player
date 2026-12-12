"""MPRIS2 D-Bus service (Linux).

Desktop environments (GNOME, KDE, ...) route keyboard media keys and Bluetooth headset
buttons to the active MPRIS player even while its window is in the background - the Linux
equivalent of the Win32 global hotkeys used on Windows. It also shows the current lesson in
the system media controls. Spec: https://specifications.freedesktop.org/mpris-spec/latest/
"""
from PyQt6.QtCore import QObject, QMetaType, pyqtClassInfo, pyqtProperty, pyqtSlot
from PyQt6.QtDBus import (
    QDBusAbstractAdaptor, QDBusArgument, QDBusConnection, QDBusMessage, QDBusObjectPath,
)

import config

SERVICE_NAME = "org.mpris.MediaPlayer2.StudyMediaPlayer"
OBJECT_PATH = "/org/mpris/MediaPlayer2"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"


@pyqtClassInfo("D-Bus Interface", ROOT_IFACE)
class _RootAdaptor(QDBusAbstractAdaptor):
    def __init__(self, parent, window):
        super().__init__(parent)
        self._window = window

    @pyqtProperty(bool)
    def CanQuit(self):
        return True

    @pyqtProperty(bool)
    def CanRaise(self):
        return True

    @pyqtProperty(bool)
    def HasTrackList(self):
        return False

    @pyqtProperty(str)
    def Identity(self):
        return "Study Media Player"

    @pyqtProperty(str)
    def DesktopEntry(self):
        return "study-media-player"

    @pyqtProperty("QStringList")
    def SupportedUriSchemes(self):
        return ["file"]

    @pyqtProperty("QStringList")
    def SupportedMimeTypes(self):
        return []

    @pyqtSlot()
    def Raise(self):
        self._window.showNormal()
        self._window.raise_()
        self._window.activateWindow()

    @pyqtSlot()
    def Quit(self):
        self._window.close()


@pyqtClassInfo("D-Bus Interface", PLAYER_IFACE)
class _PlayerAdaptor(QDBusAbstractAdaptor):
    def __init__(self, parent, window):
        super().__init__(parent)
        self._window = window

    # --- methods -------------------------------------------------------------
    @pyqtSlot()
    def PlayPause(self):
        self._window.player.toggle_play_pause()

    @pyqtSlot()
    def Play(self):
        if not self._window.player.is_playing():
            self._window.player.toggle_play_pause()

    @pyqtSlot()
    def Pause(self):
        if self._window.player.is_playing():
            self._window.player.pause()

    @pyqtSlot()
    def Stop(self):
        if self._window.player.is_playing():
            self._window.player.pause()

    @pyqtSlot()
    def Next(self):
        self._window._play_next_video()

    @pyqtSlot()
    def Previous(self):
        self._window._play_prev_video()

    @pyqtSlot("qlonglong")
    def Seek(self, offset_us):
        self._window.player.seek_relative(int(offset_us) / 1_000_000)

    # --- properties ----------------------------------------------------------
    @pyqtProperty(str)
    def PlaybackStatus(self):
        return self.parent().playback_status

    @pyqtProperty(float)
    def Rate(self):
        return float(self._window.player.playback_rate)

    @pyqtProperty("QVariantMap")
    def Metadata(self):
        return self.parent().metadata()

    @pyqtProperty(float)
    def Volume(self):
        return self._window.player.current_volume / 100.0

    @pyqtProperty("qlonglong")
    def Position(self):
        return int(self._window.player.get_time()) * 1000

    @pyqtProperty(float)
    def MinimumRate(self):
        return config.MIN_PLAYBACK_RATE

    @pyqtProperty(float)
    def MaximumRate(self):
        return config.MAX_PLAYBACK_RATE

    @pyqtProperty(bool)
    def CanGoNext(self):
        return True

    @pyqtProperty(bool)
    def CanGoPrevious(self):
        return True

    @pyqtProperty(bool)
    def CanPlay(self):
        return True

    @pyqtProperty(bool)
    def CanPause(self):
        return True

    @pyqtProperty(bool)
    def CanSeek(self):
        return True

    @pyqtProperty(bool)
    def CanControl(self):
        return True


class MprisService(QObject):
    """Owns the D-Bus registration and mirrors player state to desktop media controls."""

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self.playback_status = "Stopped"
        self._root = _RootAdaptor(self, window)
        self._player = _PlayerAdaptor(self, window)
        self._bus = QDBusConnection.sessionBus()
        if not self._bus.isConnected():
            raise RuntimeError("no D-Bus session bus")
        if not self._bus.registerObject(OBJECT_PATH, self, QDBusConnection.RegisterOption.ExportAdaptors):
            raise RuntimeError("could not export MPRIS object")
        if not self._bus.registerService(SERVICE_NAME):
            self._bus.unregisterObject(OBJECT_PATH)
            raise RuntimeError(f"{SERVICE_NAME} is already taken (another instance running?)")
        window.player.state_changed.connect(self._on_state_changed)

    def metadata(self) -> dict:
        video = self._window.player.current_video
        if not video:
            return {"mpris:trackid": QDBusObjectPath("/org/mpris/MediaPlayer2/TrackList/NoTrack")}
        return {
            "mpris:trackid": QDBusObjectPath(f"/org/studymediaplayer/lesson/{int(video['id'])}"),
            "xesam:title": video.get("title", ""),
            "xesam:album": "Study Media Player",
        }

    def _on_state_changed(self, state: str):
        status = {"Playing": "Playing", "Paused": "Paused"}.get(state, "Stopped")
        self.playback_status = status
        self._emit_changed({"PlaybackStatus": status, "Metadata": self.metadata()})

    def _emit_changed(self, changed: dict):
        msg = QDBusMessage.createSignal(OBJECT_PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged")
        invalidated = QDBusArgument()
        invalidated.add([], QMetaType.Type.QStringList.value)
        msg.setArguments([PLAYER_IFACE, changed, invalidated])
        self._bus.send(msg)

    def shutdown(self):
        try:
            self._window.player.state_changed.disconnect(self._on_state_changed)
        except (TypeError, RuntimeError):
            pass
        self._bus.unregisterService(SERVICE_NAME)
        self._bus.unregisterObject(OBJECT_PATH)
