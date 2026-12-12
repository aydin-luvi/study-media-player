"""One running copy per data folder (single_instance.py, main.py).

Later launches are real processes, as on the desktop: a second `main.py` (or a minimal client)
must hand its files to the running copy and exit, and a copy killed with SIGKILL must not
block the next start. Every test uses its own data folder and runtime folder.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from PyQt6.QtNetwork import QLocalSocket

from conftest import PROJECT_DIR, REAL_DB, open_read_only, process_events, source_counts
from single_instance import InstanceGuard

CLIENT = """
import sys
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication
from single_instance import InstanceGuard
app = QCoreApplication([])
guard = InstanceGuard(sys.argv[2])
if guard.acquire():
    print("acquired", flush=True)
else:
    print("handed" if guard.hand_over(sys.argv[4:], sys.argv[3]) else "no-answer", flush=True)
"""

HOLDER = """
import sys, time
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication
from single_instance import InstanceGuard
app = QCoreApplication([])
guard = InstanceGuard(sys.argv[2])
print("acquired" if guard.acquire() else "refused", flush=True)
time.sleep(60)
"""


POSIX = os.name != "nt"     # Windows: Qt's local server is a named pipe, not a socket file


@pytest.fixture
def runtime_dir(monkeypatch):
    """A private XDG_RUNTIME_DIR with a short path: a Unix socket path may hold 107 bytes on Linux
    but only 103 on macOS, whose temp folder (/var/folders/xx/<30 characters>/T/) takes 49 of
    them (the socket path came to 105 bytes there: "QLocalServer::listen: Name error").
    Windows needs no folder: there the player uses a named pipe, as it does for its users."""
    if not POSIX:
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        yield None
        return
    d = tempfile.mkdtemp(prefix="smp-rt-", dir="/tmp" if sys.platform == "darwin" else None)
    os.chmod(d, 0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", d)
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


def _text(path: Path) -> str:
    """A log or output file of the player (it writes UTF-8 on every system)."""
    return path.read_text(encoding="utf-8", errors="replace")


def run_client(qapp, data_root, token="", *paths) -> str:
    """Runs a later launch in its own process while this process's event loop serves it."""
    proc = subprocess.Popen([sys.executable, "-c", CLIENT, str(PROJECT_DIR), str(data_root), token, *paths],
                            stdout=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while proc.poll() is None and time.monotonic() < deadline:
            process_events(qapp, 20)
        return proc.stdout.read().strip()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdout.close()


def test_second_guard_is_refused_until_the_first_releases(qapp, runtime_dir, tmp_path):
    a, b, other = InstanceGuard(tmp_path), InstanceGuard(tmp_path), InstanceGuard(tmp_path / "other")
    try:
        assert a.acquire()
        assert not b.acquire()
        assert b.owner_pid() == os.getpid()
        assert (tmp_path / "instance.lock").exists()
        if POSIX:
            assert Path(a.server_name).exists() and Path(a.server_name).parent == runtime_dir
        assert other.acquire()                     # another data folder is another library
        a.release()
        assert not (tmp_path / "instance.lock").exists()
        if POSIX:
            assert not Path(a.server_name).exists()
        assert b.acquire()
    finally:
        for g in (a, b, other):
            g.release()


def test_later_launch_hands_over_files_and_activation_token(qapp, runtime_dir, tmp_path, real_video_files):
    guard = InstanceGuard(tmp_path)
    assert guard.acquire()
    received = []
    video = str(real_video_files[0])
    try:
        assert run_client(qapp, tmp_path, "token-1", video) == "handed"
        assert received == []                      # arrived before the window existed: queued
        guard.set_handler(lambda paths, token: received.append((paths, token)))
        assert received == [([video], "token-1")]
        assert run_client(qapp, tmp_path) == "handed"
        assert received[-1] == ([], "")
    finally:
        guard.release()


SLOW_CLIENT = """
import sys, time
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtNetwork import QLocalSocket
from single_instance import server_name
app = QCoreApplication([])
s = QLocalSocket()
s.connectToServer(server_name(sys.argv[2]))
s.waitForConnected(2000)
time.sleep(1.0)                      # the running copy accepts, then collects garbage, then this arrives
s.write(b'{"paths": [], "token": "late"}\\n')
s.flush()
reply = b""
while b"\\n" not in reply and s.waitForReadyRead(5000):
    reply += bytes(s.readAll())
print(reply.decode().strip(), flush=True)
"""


def test_garbage_collection_cannot_drop_a_waiting_launch(qapp, runtime_dir, tmp_path):
    """Regression: the readyRead lambda captured the accepted socket and nothing else referenced
    it; a garbage collection between accept and the message disconnected the lambda (PyQt), the
    socket stayed open and the later launch waited in vain. It hit every launch that arrived
    while the window was still being built, i.e. right after the first launch."""
    import gc
    guard = InstanceGuard(tmp_path)
    assert guard.acquire()
    received = []
    guard.set_handler(lambda paths, token: received.append((paths, token)))
    proc = subprocess.Popen([sys.executable, "-c", SLOW_CLIENT, str(PROJECT_DIR), str(tmp_path)],
                            stdout=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not guard._clients and time.monotonic() < deadline:
            process_events(qapp, 10)
        assert guard._clients, "connection not accepted"
        print("gc.collect() freed", gc.collect(), "objects")
        deadline = time.monotonic() + 15
        while proc.poll() is None and time.monotonic() < deadline:
            process_events(qapp, 20)
        assert proc.stdout.read().strip() == "ok"
        assert received == [([], "late")]
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        proc.stdout.close()
        guard.release()


def test_malformed_messages_are_dropped(qapp, runtime_dir, tmp_path):
    guard = InstanceGuard(tmp_path)
    assert guard.acquire()
    received = []
    guard.set_handler(lambda paths, token: received.append((paths, token)))
    try:
        for payload in (b"not json\n", b'["a", "list"]\n', b'{"paths": "/etc/passwd"}\n',
                        b"\xff\xfe\n", b"x" * 300_000):
            sock = QLocalSocket()
            sock.connectToServer(guard.server_name)
            assert sock.waitForConnected(2000)
            sock.write(payload)
            sock.flush()
            deadline = time.monotonic() + 3
            while sock.state() != QLocalSocket.LocalSocketState.UnconnectedState and time.monotonic() < deadline:
                process_events(qapp, 20)
            assert sock.state() == QLocalSocket.LocalSocketState.UnconnectedState, payload[:20]
            assert bytes(sock.readAll()) == b""    # no "ok" for garbage
        assert received == []
        assert run_client(qapp, tmp_path, "t", "/tmp") == "handed"   # still serving
        assert received == [(["/tmp"], "t")]
    finally:
        guard.release()


def test_lock_of_a_killed_copy_is_taken_over(qapp, runtime_dir, tmp_path):
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(PROJECT_DIR), str(tmp_path)],
                              stdout=subprocess.PIPE, text=True)
    guard = InstanceGuard(tmp_path)
    try:
        assert holder.stdout.readline().strip() == "acquired"
        assert not guard.acquire() and guard.owner_pid() == holder.pid
        holder.kill()                              # crash: no chance to clean up
        holder.wait()
        assert (tmp_path / "instance.lock").exists()
        if POSIX:                                  # its socket file stays (a pipe ends with its process)
            assert Path(guard.server_name).exists()
        assert guard.acquire()
        guard.set_handler(lambda paths, token: None)
        assert run_client(qapp, tmp_path) == "handed"   # the dead copy's socket was replaced
    finally:
        if holder.poll() is None:
            holder.kill()
        holder.wait()
        holder.stdout.close()
        guard.release()


def test_release_active_lets_a_restart_take_over(qapp, runtime_dir, tmp_path):
    import single_instance
    guard = InstanceGuard(tmp_path)
    assert guard.acquire() and single_instance._active is guard
    single_instance.release_active()
    assert single_instance._active is None and not (tmp_path / "instance.lock").exists()
    assert run_client(qapp, tmp_path) == "acquired"


def test_second_launch_of_the_app_opens_its_video_in_the_first(tmp_path, runtime_dir, real_video_files):
    """The whole app, as on the desktop: start the player, then "Open With" a lecture."""
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    shutil.copy2(REAL_DB, library / "data" / "study_player.db")
    env = dict(os.environ, STUDY_PLAYER_DATA_DIR=str(library), QT_QPA_PLATFORM="offscreen",
               STUDY_PLAYER_VLC_ARGS="--aout=dummy")
    env.pop("XDG_ACTIVATION_TOKEN", None)
    log = library / "app_launch.log"
    video = real_video_files[0]
    out = open(tmp_path / "first.out", "w")
    first = subprocess.Popen([sys.executable, "main.py"], cwd=PROJECT_DIR, env=env,
                             stdout=out, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline and first.poll() is None and \
                not (log.exists() and "Launched python=" in _text(log)):
            time.sleep(0.1)
        assert first.poll() is None and "Launched python=" in _text(log)

        t0 = time.perf_counter()
        second = subprocess.run([sys.executable, "main.py", str(video)], cwd=PROJECT_DIR,
                                env=dict(env, XDG_ACTIVATION_TOKEN="token-from-files"),
                                capture_output=True, encoding="utf-8", errors="replace", timeout=40)
        print(f"second launch exited with {second.returncode} after {time.perf_counter() - t0:.2f} s")
        assert second.returncode == 0, second.stdout + second.stderr
        assert f"(process {first.pid}); handed over 1 path(s)." in _text(log)

        folder = str(video.parent.resolve())
        found = []
        deadline = time.monotonic() + 20
        while not found and time.monotonic() < deadline:
            with open_read_only(library / "data" / "study_player.db") as c:
                found = c.execute("SELECT id FROM playlists WHERE folder_path = ?", (folder,)).fetchall()
            time.sleep(0.2)
        assert found, "the running copy did not open the handed-over lecture"
        assert first.poll() is None                # still the one running copy

        if POSIX:              # Windows has no SIGTERM: send_signal() would end it like kill()
            first.send_signal(signal.SIGTERM)
            assert first.wait(30) == 0
            assert not (library / "instance.lock").exists()
    finally:
        if first.poll() is None:
            first.kill()
        first.wait()
        out.close()


def test_windows_import_refuses_while_the_player_runs(qapp, runtime_dir, tmp_path):
    """tools/migrate_windows_data.py --apply rewrites the live database and deletes its WAL files;
    with the player open that would corrupt the library or be overwritten by its next save."""
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    env = dict(os.environ, STUDY_PLAYER_DATA_DIR=str(library))
    cmd = [sys.executable, "tools/migrate_windows_data.py", "--source", str(REAL_DB), "--apply"]
    player = InstanceGuard(library)
    assert player.acquire()
    try:
        refused = subprocess.run(cmd, cwd=PROJECT_DIR, env=env, capture_output=True, encoding="utf-8",
                                 errors="replace", timeout=120)
        print(refused.stderr.strip())
        assert refused.returncode != 0
        assert f"Study Media Player is running (process {os.getpid()})" in refused.stderr
        assert not (library / "data" / "study_player.db").exists()     # nothing was touched
    finally:
        player.release()
    done = subprocess.run(cmd, cwd=PROJECT_DIR, env=env, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    with open_read_only(library / "data" / "study_player.db") as c:
        assert c.execute("SELECT COUNT(*) FROM videos").fetchone()[0] == source_counts()["videos"]
        assert c.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == source_counts()["notes"]
    assert not (library / "instance.lock").exists()                     # released at exit


def test_player_started_during_an_import_reports_the_library_busy(tmp_path, runtime_dir):
    """An import holds the lock without a socket (acquire(serve=False)); a player started meanwhile
    must say so instead of opening the library. Its dialog would wait for a click, so the test
    reads the message from stderr and then ends the process."""
    library = tmp_path / "library"
    (library / "data").mkdir(parents=True)
    shutil.copy2(REAL_DB, library / "data" / "study_player.db")
    importer = InstanceGuard(library)
    assert importer.acquire(serve=False)
    err_path = tmp_path / "player.err"
    with open(err_path, "w") as err:
        player = subprocess.Popen([sys.executable, "main.py"], cwd=PROJECT_DIR, stdout=subprocess.DEVNULL,
                                  stderr=err, env=dict(os.environ, STUDY_PLAYER_DATA_DIR=str(library),
                                                       QT_QPA_PLATFORM="offscreen"))
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and "[Already Running]" not in _text(err_path):
                time.sleep(0.1)
            message = _text(err_path)
            print(message.strip().splitlines()[0])
            assert f"in use by another program (process {os.getpid()})" in message
            assert "Launched" not in _text(library / "app_launch.log") \
                if (library / "app_launch.log").exists() else True
        finally:
            player.kill()
            player.wait()
            importer.release()
