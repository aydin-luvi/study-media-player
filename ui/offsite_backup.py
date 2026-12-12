"""Keeps the second backup copy (database.run_offsite_backup) up to date in the background.

The first check runs a minute after launch, so startup and the first video stay fast, then
every hour while the player is open; a copy runs once the chosen interval has passed. Copies
run on a daemon thread: a slow USB stick never freezes the window, and a drive that hangs
cannot keep the player from exiting (shutdown() waits a bounded time, then leaves the thread
behind). If copies keep failing for three intervals (e.g. the stick stays unplugged), `overdue`
fires once per launch, so the user learns about it before the copy is needed.
"""
import threading

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

import database

FIRST_CHECK_MS = 60_000
RECHECK_MS = 3_600_000
SHUTDOWN_WAIT_S = 20.0


class OffsiteBackupScheduler(QObject):
    copy_started = pyqtSignal()
    copy_finished = pyqtSignal(dict)
    overdue = pyqtSignal(str)
    _worker_done = pyqtSignal(dict)   # emitted on the worker thread, delivered on the GUI thread

    def __init__(self, parent=None, first_check_ms: int = FIRST_CHECK_MS, recheck_ms: int = RECHECK_MS):
        super().__init__(parent)
        self._worker = None
        self._cancel = None
        self._warned = False
        self._closed = False
        self._first_check = QTimer(self)
        self._first_check.setSingleShot(True)
        self._first_check.setInterval(first_check_ms)
        self._first_check.timeout.connect(self.check)
        self._recheck = QTimer(self)
        self._recheck.setInterval(recheck_ms)
        self._recheck.timeout.connect(self.check)
        self._worker_done.connect(self._on_worker_done)

    def start(self):
        self._first_check.start()
        self._recheck.start()

    @property
    def running(self) -> bool:
        return self._worker is not None

    def check(self):
        """Starts a copy if the interval has passed."""
        if self._worker is None and database.offsite_backup_due():
            self.run_now()

    def run_now(self) -> bool:
        """Starts a copy to the chosen folder now (False if none is chosen or one is running)."""
        if self._worker is not None or self._closed:
            return False
        folder = database.get_offsite_backup_status()["folder"]
        if not folder:
            return False
        self._cancel = threading.Event()
        self._worker = threading.Thread(target=self._work, args=(folder, self._cancel),
                                        name="offsite-backup", daemon=True)
        self._worker.start()
        self.copy_started.emit()
        return True

    def _work(self, folder: str, cancel: threading.Event):
        try:
            result = database.run_offsite_backup(folder, cancelled=cancel.is_set)
        except Exception as e:   # a failure must reach the user, never vanish with the thread
            result = {"ok": False, "message": f"The copy failed: {e}", "folder": folder}
        try:
            self._worker_done.emit(result)
        except RuntimeError:
            pass   # the window was destroyed meanwhile

    def _on_worker_done(self, result: dict):
        if self._closed:
            return
        self._worker = None
        self._cancel = None
        self.copy_finished.emit(result)
        current = database.get_offsite_backup_status()["folder"]
        if current and current != result.get("folder"):
            QTimer.singleShot(0, self.check)   # the folder changed while copying: copy there too
        elif not result.get("ok") and not self._warned and database.offsite_backup_overdue():
            self._warned = True
            self.overdue.emit(result.get("message", ""))

    def shutdown(self, timeout_s: float = SHUTDOWN_WAIT_S):
        """Stops the timers and lets a running copy stop between two files."""
        self._closed = True
        self._first_check.stop()
        self._recheck.stop()
        worker, cancel = self._worker, self._cancel
        if worker is not None:
            cancel.set()
            worker.join(timeout_s)
            if worker.is_alive():
                print("[Backup Copy] The copy did not stop in time (slow drive?); exiting anyway.")
        self._worker = None
