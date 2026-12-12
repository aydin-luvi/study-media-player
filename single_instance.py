"""One running copy of the player per data folder.

Two copies writing to one study database overwrite each other's progress and notes (this
happened when an old copy of the project and this one shared ~/.local/share/StudyMediaPlayer).
The first copy holds a lock file in the data folder - QLockFile recognises the stale lock of a
crashed copy by its process id and takes it over - and listens on a local socket that only this
user can reach. A later launch (terminal, "Open With" in the file manager) sends its files and
its desktop activation token there and exits; the first copy opens the files and comes to the
front. GNOME only lets a window take the focus with such a token (xdg-activation).
"""
import hashlib
import json
import os
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

MAX_MESSAGE_BYTES = 256 * 1024
MAX_PATHS = 1000
CONNECT_TIMEOUT_MS = 2000
REPLY_TIMEOUT_MS = 10000   # the first copy may still be starting (database check, VLC)

_active = None   # the guard that holds the lock in this process


def server_name(data_root: Path) -> str:
    """Socket of the copy that uses `data_root`; one per data folder, so tests never collide."""
    digest = hashlib.sha256(str(Path(data_root).resolve()).encode("utf-8")).hexdigest()[:16]
    name = f"study-media-player-{digest}"
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, name + ".sock")   # per-user directory, mode 0700
    return name   # Qt: a named pipe on Windows, a socket in the temp folder elsewhere


class InstanceGuard(QObject):
    """`acquire()` is True for the first copy; a later copy calls `hand_over()` and exits."""

    def __init__(self, data_root: Path, parent=None):
        super().__init__(parent)
        self.data_root = Path(data_root)
        self.lock_path = self.data_root / "instance.lock"
        self.server_name = server_name(self.data_root)
        self._lock = QLockFile(str(self.lock_path))
        self._lock.setStaleLockTime(0)   # stale only when the owner's process is gone, never by age
        self._server = None
        self._handler = None
        self._pending = []                # requests that arrived before set_handler()
        # Accepted connections -> bytes received so far (None once answered). The guard must hold
        # them: their readyRead lambda captures the socket, and when Python's garbage collector
        # breaks that cycle PyQt disconnects the lambda while Qt keeps the socket open - the
        # later launch then waits in vain (it happened whenever it connected during startup).
        self._clients = {}

    # --- first copy ---------------------------------------------------------------------------

    def acquire(self, serve: bool = True) -> bool:
        """Takes the data folder. `serve=False` (tools that rewrite the library) only locks it:
        a player started meanwhile then reports the folder as busy instead of handing over."""
        global _active
        self.data_root.mkdir(parents=True, exist_ok=True)
        if not self._lock.tryLock(0):
            return False
        _active = self
        if not serve:
            return True
        QLocalServer.removeServer(self.server_name)   # left by a crashed copy; the lock is ours
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if server.listen(self.server_name):
            server.newConnection.connect(self._on_new_connection)
            self._server = server
        else:   # still the only copy; later launches report it as not responding
            print(f"[Single Instance] Cannot listen on {self.server_name}: {server.errorString()}")
        return True

    def set_handler(self, handler):
        """`handler(paths, activation_token)` runs for every later launch (GUI thread)."""
        self._handler = handler
        pending, self._pending = self._pending, []
        for paths, token in pending:
            handler(paths, token)

    def release(self):
        """Lets a new copy start (restart) - closes the socket and removes the lock file."""
        global _active
        if self._server is not None:
            self._server.close()
            self._server = None
        self._clients.clear()
        if self._lock.isLocked():
            self._lock.unlock()
        if _active is self:
            _active = None

    def _on_new_connection(self):
        while self._server is not None and self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            sock.setReadBufferSize(MAX_MESSAGE_BYTES)
            self._clients[sock] = bytearray()
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            sock.disconnected.connect(lambda s=sock: self._forget(s))
            if sock.bytesAvailable():
                self._on_ready_read(sock)

    def _forget(self, sock):
        if sock in self._clients:
            del self._clients[sock]
            sock.deleteLater()

    def _on_ready_read(self, sock):
        buf = self._clients.get(sock)
        if buf is None:          # already answered, or forgotten
            return
        buf += bytes(sock.readAll())
        if b"\n" not in buf:
            if len(buf) >= MAX_MESSAGE_BYTES:
                sock.abort()
            return
        self._clients[sock] = None
        try:
            msg = json.loads(bytes(buf.split(b"\n", 1)[0]).decode("utf-8"))
            if not isinstance(msg, dict) or not isinstance(msg.get("paths", []), list):
                raise ValueError("not a hand-over message")
            paths = [p for p in msg.get("paths", []) if isinstance(p, str)][:MAX_PATHS]
            token = msg.get("token", "")
            token = token if isinstance(token, str) and len(token) <= 4096 else ""
        except ValueError:   # includes JSON and UTF-8 decoding errors
            sock.abort()
            return
        sock.write(b"ok\n")
        sock.flush()
        if self._handler is not None:
            self._handler(paths, token)
        else:
            self._pending.append((paths, token))

    # --- later copy ---------------------------------------------------------------------------

    def owner_pid(self) -> int:
        ok, pid, _host, _app = self._lock.getLockInfo()
        return pid if ok else 0

    def hand_over(self, paths, token: str = "") -> bool:
        """Sends `paths` and the activation token to the running copy; True once it confirmed."""
        sock = QLocalSocket()
        sock.connectToServer(self.server_name)
        if not sock.waitForConnected(CONNECT_TIMEOUT_MS):
            return False
        message = json.dumps({"paths": list(paths)[:MAX_PATHS], "token": token or ""})
        sock.write(message.encode("utf-8") + b"\n")
        sock.flush()
        reply = b""
        while b"\n" not in reply and sock.waitForReadyRead(REPLY_TIMEOUT_MS):
            reply += bytes(sock.readAll())
        sock.disconnectFromServer()
        return reply.startswith(b"ok")


def release_active():
    """Releases this process's lock, e.g. right before it starts its own replacement."""
    if _active is not None:
        _active.release()
