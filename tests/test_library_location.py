"""The library folder: standard folder, a folder the user chose, first start, unplugged drive, and
moving a library (library_location.py, ui/library_setup.py, Settings > Library Folder).

The move is tested on a copy of the private real-library folder where it is present, else on the
synthetic sample library; the original is never touched. Every test
gets its own "standard folder" in tmp_path, so the real one is never read or written.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import config
import library_location as loc
import notebook_links
from conftest import HAVE_PRIVATE_DATA, PROJECT_DIR, WINDOWS_LIBRARY, dispose, process_events


@pytest.fixture
def std(monkeypatch, tmp_path):
    """A private standard folder for library_location (and therefore the dialogs)."""
    root = tmp_path / "standard" / loc.APP_FOLDER
    monkeypatch.setattr(loc, "standard_root", lambda env=None: root)
    return root


NO_OVERRIDE = {}    # an environment without STUDY_PLAYER_DATA_DIR (conftest sets it for the session)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_hashes(root: Path, skip_db=True) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if skip_db and rel.startswith("data/study_player.db"):
            continue
        out[rel] = _sha(p)
    return out


def _counts(db: Path) -> dict:
    conn = sqlite3.connect(str(db))
    try:
        return loc._table_counts(conn)
    finally:
        conn.close()


def _make_local_paths(root: Path) -> int:
    """Points every slide reference of the copied database at root/data/snapshots, the way the
    player stores paths of slides it captured itself (absolute, resolved). Also adds a notebook
    image link. Returns how many paths now point into root."""
    snaps = (root / "data" / "snapshots").resolve()
    names = sorted(p.name for p in snaps.iterdir() if p.is_file())
    assert names, "the test library has slides"
    conn = sqlite3.connect(str(root / "data" / "study_player.db"))
    n = 0
    try:
        rows = conn.execute("SELECT id, snapshot_path FROM notes WHERE snapshot_path IS NOT NULL "
                            "AND snapshot_path != ''").fetchall()
        for note_id, raw in rows:
            parts = [p.strip() for p in raw.replace("\n", "||").split("||") if p.strip()]
            local = []
            for p in parts:     # old databases also hold "#tags" here (moved out on first open)
                name = re.split(r"[\\/]", p)[-1]
                if Path(name).suffix.lower() in config.IMAGE_EXTENSIONS and (snaps / name).is_file():
                    local.append(str(snaps / name))
                    n += 1
                else:
                    local.append(p)
            conn.execute("UPDATE notes SET snapshot_path = ? WHERE id = ?", ("||".join(local), note_id))
        pl = conn.execute("SELECT id FROM playlists ORDER BY id LIMIT 1").fetchone()[0]
        link = f"\n\n![slide]({(snaps / names[0]).as_posix()})\n"
        if conn.execute("SELECT 1 FROM course_notes WHERE playlist_id = ?", (pl,)).fetchone():
            conn.execute("UPDATE course_notes SET note_text = note_text || ? WHERE playlist_id = ?", (link, pl))
        else:
            conn.execute("INSERT INTO course_notes (playlist_id, note_text) VALUES (?, ?)", (pl, link))
        n += 1
        conn.commit()
    finally:
        conn.close()
    return n


@pytest.fixture
def library_folder(request, tmp_path):
    """A complete library folder (data/, snapshots, thumbnails, backups/, log) in tmp_path/src."""
    src = tmp_path / "src"
    if HAVE_PRIVATE_DATA and (WINDOWS_LIBRARY / "data" / "study_player.db").is_file():
        shutil.copytree(WINDOWS_LIBRARY, src)
    else:
        request.getfixturevalue("sample_library")   # builds into the session's data folder
        import database
        database.checkpoint_wal()
        (src / "data").mkdir(parents=True)
        shutil.copy2(config.DB_PATH, src / "data" / "study_player.db")
        shutil.copytree(config.SNAPSHOT_DIR, src / "data" / "snapshots")
        shutil.copytree(config.THUMBNAIL_DIR, src / "data" / "thumbnails")
        (src / "backups").mkdir()
        shutil.copy2(config.DB_PATH, src / "backups" / "study_player_backup_20261201_100000_000001_manual.db")
        (src / "app_launch.log").write_text("[test] launched\n")
    (src / "data" / "thumbnails").mkdir(exist_ok=True)
    return src


# --- where the library is ----------------------------------------------------------------------

def test_standard_folder_per_operating_system(monkeypatch, tmp_path):
    monkeypatch.setattr(loc.sys, "platform", "win32")
    assert loc.standard_root({"APPDATA": str(tmp_path / "Roaming")}) == tmp_path / "Roaming" / "StudyMediaPlayer"
    monkeypatch.setattr(loc.sys, "platform", "darwin")
    assert loc.standard_root({}) == Path.home() / "Library" / "Application Support" / "StudyMediaPlayer"
    monkeypatch.setattr(loc.sys, "platform", "linux")
    assert loc.standard_root({"XDG_DATA_HOME": str(tmp_path / "xdg")}) == tmp_path / "xdg" / "StudyMediaPlayer"
    assert loc.standard_root({}) == Path.home() / ".local" / "share" / "StudyMediaPlayer"
    # the XDG spec says relative paths in XDG_DATA_HOME are invalid and must be ignored
    assert loc.standard_root({"XDG_DATA_HOME": "relative/dir"}) == Path.home() / ".local" / "share" / "StudyMediaPlayer"


def test_resolve_states(std, tmp_path):
    # Nothing yet: the first start asks
    assert loc.resolve(NO_OVERRIDE).state == "first_run"
    # A library in the standard folder (every existing user): used without asking
    (std / "data").mkdir(parents=True)
    (std / "data" / "study_player.db").write_bytes(b"")
    found = loc.resolve(NO_OVERRIDE)
    assert (found.state, found.root, found.chosen) == ("ok", std, False)
    # A chosen folder
    chosen = tmp_path / "Documents" / "MyLibrary"
    chosen.mkdir(parents=True)
    loc.write_pointer(chosen, NO_OVERRIDE)
    found = loc.resolve(NO_OVERRIDE)
    assert (found.state, found.root, found.chosen) == ("ok", chosen, True)
    # ... that is not reachable (unplugged drive): never silently replaced by a new library
    shutil.rmtree(chosen)
    found = loc.resolve(NO_OVERRIDE)
    assert found.state == "missing" and found.root == chosen and str(chosen) in found.problem
    # A damaged pointer file is not guessed around either
    loc.pointer_path(NO_OVERRIDE).write_text("{not json")
    found = loc.resolve(NO_OVERRIDE)
    assert found.state == "missing" and "damaged" in found.problem
    # A move waiting for the next start
    chosen.mkdir(parents=True)
    loc.write_pointer(std, NO_OVERRIDE, move_to=chosen)
    found = loc.resolve(NO_OVERRIDE)
    assert (found.state, found.root, found.move_to) == ("ok", std, chosen)
    # STUDY_PLAYER_DATA_DIR wins over everything (the tests themselves run that way)
    over = loc.resolve({"STUDY_PLAYER_DATA_DIR": str(tmp_path / "x")})
    assert (over.state, over.root) == ("override", tmp_path / "x")


def test_pointer_file_is_written_atomically_and_removed_for_the_standard_folder(std, tmp_path):
    target = tmp_path / "lib"
    loc.write_pointer(target, NO_OVERRIDE)
    data = json.loads(loc.pointer_path(NO_OVERRIDE).read_text(encoding="utf-8"))
    assert data["library"] == str(target.absolute()) and "move_to" not in data
    assert not list(std.glob(".library_location.*"))          # no temporary file left behind
    loc.write_pointer(std, NO_OVERRIDE)                          # back to the standard folder
    assert not loc.pointer_path(NO_OVERRIDE).exists()
    loc.write_pointer(None, NO_OVERRIDE)                         # removing twice is fine
    loc.write_pointer(std, NO_OVERRIDE, move_to=target)
    assert loc.read_pointer(NO_OVERRIDE)["move_to"] == str(target.absolute())


def test_library_folder_for_a_picked_folder(std, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert loc.library_root_for(empty) == loc.Choice(empty, False)
    busy = tmp_path / "Documents"
    busy.mkdir()
    (busy / "letter.txt").write_text("x")
    assert loc.library_root_for(busy) == loc.Choice(busy / "StudyMediaPlayer", False)
    lib = tmp_path / "lib"
    (lib / "data").mkdir(parents=True)
    (lib / "data" / "study_player.db").write_bytes(b"")
    assert loc.library_root_for(lib) == loc.Choice(lib, True)
    parent = tmp_path / "parent"
    (parent / "StudyMediaPlayer" / "backups").mkdir(parents=True)
    (parent / "StudyMediaPlayer" / "backups" / "study_player_backup_20260101_000000.db").write_bytes(b"")
    (parent / "other.txt").write_text("x")
    assert loc.library_root_for(parent) == loc.Choice(parent / "StudyMediaPlayer", True)
    # The standard folder keeps only the pointer and old copies: usable as it is
    std.mkdir(parents=True)
    (std / loc.POINTER_FILE).write_text("{}")
    (std / "old library copy 2026-12-01 10.00").mkdir()
    assert loc.library_root_for(std) == loc.Choice(std, False)
    clash = tmp_path / "clash"
    (clash / "StudyMediaPlayer").mkdir(parents=True)
    (clash / "StudyMediaPlayer" / "unrelated.txt").write_text("x")
    (clash / "file.txt").write_text("x")
    with pytest.raises(loc.LocationError):
        loc.library_root_for(clash)


def test_target_problems(tmp_path, monkeypatch):
    current = tmp_path / "current"
    (current / "data").mkdir(parents=True)
    assert "already" in loc.target_problem(current, current)
    assert "inside your current library" in loc.target_problem(current / "sub", current)
    assert "current library folder is inside" in loc.target_problem(tmp_path, current)
    assert "does not exist" in loc.target_problem(tmp_path / "unplugged" / "StudyMediaPlayer", current)
    (tmp_path / "afile").write_text("x")
    assert "is a file" in loc.target_problem(tmp_path / "afile", current)
    assert loc.target_problem(tmp_path / "new", current) == ""
    # parents may be created for the standard folder only (a new user account may lack them)
    deep = tmp_path / "a" / "b" / "StudyMediaPlayer"
    assert "does not exist" in loc.target_problem(deep)
    assert loc.target_problem(deep, create_parents=True) == ""
    monkeypatch.setattr(loc.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 90, 10 * 1024 ** 2))
    assert "Not enough free space" in loc.target_problem(tmp_path / "new", current, needed_bytes=200 * 1024 ** 2)
    if os.name != "nt" and os.geteuid() != 0:
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        try:
            assert "cannot write" in loc.target_problem(locked / "lib", current)
        finally:
            locked.chmod(0o700)


def test_target_warnings_for_cloud_and_removable_folders(monkeypatch):
    assert any("cloud" in w for w in loc.target_warnings(Path.home() / "Dropbox" / "Study"))
    assert any("cloud" in w for w in loc.target_warnings(Path.home() / "OneDrive - School" / "x"))
    assert loc.target_warnings(Path.home() / "Documents" / "Study") == []
    if sys.platform.startswith("linux"):
        assert any("another drive" in w for w in loc.target_warnings(Path("/media/me/USB/Study")))


def test_library_folders_with_hash_or_percent_in_the_name_can_be_read(library_folder, tmp_path):
    """Security review (2026-12-05): read-only database addresses were written as
    "file:<path>?mode=ro", so a folder name with # % or ? was misread (# cut the path short)."""
    odd = tmp_path / ("Study #1 100%" if os.name == "nt" else "Study #1 100% ok?")
    shutil.copytree(library_folder, odd)
    summary = loc.library_summary(odd)
    assert summary["readable"] and summary == loc.library_summary(library_folder)
    sys.path.insert(0, str(PROJECT_DIR / "tools"))
    import safeguard_library as sg
    copy = tmp_path / "copy.db"
    sg.snapshot_database(odd / "data" / "study_player.db", copy)
    assert _counts(copy) == _counts(library_folder / "data" / "study_player.db")


# --- moving --------------------------------------------------------------------------------------

def test_move_copies_and_verifies_everything_and_repoints_slides(library_folder, tmp_path):
    src = library_folder
    localized = _make_local_paths(src)
    before = _file_hashes(src)
    src_counts = _counts(src / "data" / "study_player.db")
    files, size = loc.library_size(src)
    # a folder name with a space and brackets (a Mac's "Application Support", "Library (2)"):
    # notebook picture links into it must stay pictures (notebook_links)
    dst = tmp_path / "chosen folder (2)" / "StudyMediaPlayer"
    (tmp_path / "chosen folder (2)").mkdir()
    calls = []
    report = loc.move_library(src, dst, progress=lambda d, t, n: calls.append((d, t)))
    print(f"\nmoved {report.files} files, {report.bytes / 1024 ** 2:.1f} MB, rows {report.rows}, "
          f"{report.rewritten_paths} slide paths re-pointed")
    assert (report.files, report.bytes) == (files, size)
    assert calls and calls[-1] == (size, size)
    assert all(a[0] <= b[0] for a, b in zip(calls, calls[1:]))         # progress never goes back
    # The original is untouched
    assert _file_hashes(src) == before
    # Every file arrived intact; the database holds the same rows and passes its check
    after = _file_hashes(dst)
    assert {k: v for k, v in after.items()} == before
    new_db = dst / "data" / "study_player.db"
    assert _counts(new_db) == src_counts == report.rows
    conn = sqlite3.connect(str(new_db))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        stored = [p for (raw,) in conn.execute("SELECT snapshot_path FROM notes WHERE snapshot_path != ''")
                  for p in raw.split("||") if os.path.isabs(p)]
        notebook = "".join(t for (t,) in conn.execute("SELECT note_text FROM course_notes"))
    finally:
        conn.close()
    assert report.rewritten_paths == localized
    new_snaps = (dst / "data" / "snapshots").resolve()
    assert stored and all(Path(p).parent == new_snaps and Path(p).is_file() for p in stored)
    links = [notebook_links.local_path(m.group(2)) for m in notebook_links.IMAGE_LINK_RE.finditer(notebook)]
    print("notebook links:", links[:3])
    assert str(src) not in notebook and links and all(Path(p).parent == new_snaps for p in links)
    assert not list(dst.glob(loc.STAGING_PREFIX + "*"))
    # The old folder is retired: no longer a library, everything kept in a dated copy
    old = loc.retire_old_library(src, dst)
    assert not loc.is_library(src) and loc.is_library(old)
    assert _file_hashes(old, skip_db=False).keys() >= {k for k in before}
    assert str(dst) in (old / "README.txt").read_text(encoding="utf-8")


def test_moved_library_opens_in_a_fresh_start_of_the_app(library_folder, tmp_path):
    """End to end without the GUI: a new Python process finds the moved library through the
    pointer file in its standard folder, opens it with database.initialize() and resolves every
    slide inside the new folder."""
    src = library_folder
    _make_local_paths(src)
    dst = tmp_path / "moved"
    loc.move_library(src, dst)
    loc.retire_old_library(src, dst)
    env = {k: v for k, v in os.environ.items() if k != "STUDY_PLAYER_DATA_DIR"}
    env.update(XDG_DATA_HOME=str(tmp_path / "xdg"), APPDATA=str(tmp_path / "appdata"),
               HOME=str(tmp_path / "home"), USERPROFILE=str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    script = (
        "import json, sys, library_location as l\n"
        "l.write_pointer(sys.argv[1])\n"
        "import config, database\n"
        "database.initialize()\n"
        "notes = [n for v in database.get_all_playlists() for n in database.get_course_notes(v['id'])]\n"
        "slides = [p for n in notes for p in database.resolve_all_snapshot_paths(n.get('snapshot_path') or '')]\n"
        "print(json.dumps({'root': str(config.LIBRARY_ROOT), 'state': config.LOCATION.state,"
        " 'standard': str(config.STANDARD_ROOT), 'notes': len(notes), 'slides': slides}))\n")
    out = subprocess.run([sys.executable, "-c", script, str(dst)], cwd=PROJECT_DIR, env=env,
                         capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert out.returncode == 0, out.stderr
    info = json.loads(out.stdout.strip().splitlines()[-1])
    print(f"\nfresh start: {info['notes']} notes, {len(info['slides'])} slides resolved in the new folder")
    assert Path(info["root"]) == dst and info["state"] == "ok"
    assert Path(info["standard"]) != dst and str(tmp_path) in info["standard"]
    assert info["notes"] > 0 and info["slides"]
    new_snaps = (dst / "data" / "snapshots").resolve()
    assert all(Path(p).resolve().parent == new_snaps for p in info["slides"])


def test_cancelled_move_changes_nothing(library_folder, tmp_path):
    src = library_folder
    before = _file_hashes(src)
    dst = tmp_path / "dst"
    seen = [0]

    def cancelled():
        seen[0] += 1
        return seen[0] > 40
    with pytest.raises(loc.MoveCancelled):
        loc.move_library(src, dst, cancelled=cancelled)
    assert _file_hashes(src) == before
    assert not loc.is_library(dst) and not (dst / "data").exists() and not list(dst.glob(".incoming*"))


def test_move_refusals_and_leftovers(library_folder, tmp_path):
    src = library_folder
    with pytest.raises(loc.LocationError, match="inside your current library"):
        loc.move_library(src, src / "data" / "inner")
    other = tmp_path / "other"
    (other / "data").mkdir(parents=True)
    (other / "data" / "study_player.db").write_bytes(b"")
    with pytest.raises(loc.LocationError, match="already holds a library"):
        loc.move_library(src, other)
    with pytest.raises(loc.LocationError, match="no library"):
        loc.move_library(tmp_path / "nothing", tmp_path / "dst")
    # A staging folder left by an interrupted attempt is cleared by the next one
    dst = tmp_path / "dst"
    (dst / (loc.STAGING_PREFIX + "20260101-000000") / "data").mkdir(parents=True)
    loc.move_library(src, dst)
    assert loc.is_library(dst) and not list(dst.glob(loc.STAGING_PREFIX + "*"))


# --- dialogs and the startup flow --------------------------------------------------------------

def test_welcome_dialog_recommends_the_standard_folder(qapp, std, tmp_path):
    from ui.library_setup import LibraryFolderDialog
    dlg = LibraryFolderDialog("welcome")
    try:
        assert dlg.radio_standard.isChecked() and dlg.btn_ok.isEnabled()
        assert dlg.result_path.text() == str(std) and "created here" in dlg.status.text()
        assert not dlg.action_box.isVisibleTo(dlg)
        busy = tmp_path / "Documents"
        busy.mkdir()
        (busy / "cv.odt").write_text("x")
        dlg.set_custom_folder(busy)
        assert dlg.radio_custom.isChecked() and dlg.result_path.text() == str(busy / "StudyMediaPlayer")
        cloud = tmp_path / "Dropbox"
        cloud.mkdir()
        dlg.set_custom_folder(cloud)
        assert dlg.warnings.isVisibleTo(dlg) and "cloud" in dlg.warnings.text()
        dlg._confirm()
        assert (dlg.action, dlg.target) == ("use", cloud)
    finally:
        dispose(qapp, dlg)


def test_welcome_dialog_opens_an_existing_library(qapp, std, library_folder):
    from ui.library_setup import LibraryFolderDialog
    s = loc.library_summary(library_folder)
    dlg = LibraryFolderDialog("welcome")
    try:
        dlg.set_custom_folder(library_folder)
        assert dlg.choice.existing and dlg.btn_ok.isEnabled()
        assert f"{s['courses']} course(s), {s['lessons']} lesson(s), {s['notes']} note(s)" in dlg.status.text()
    finally:
        dispose(qapp, dlg)


def test_change_dialog_offers_move_or_new_and_blocks_bad_targets(qapp, std, library_folder, tmp_path):
    from ui.library_setup import LibraryFolderDialog
    dlg = LibraryFolderDialog("change", current=library_folder)
    try:
        assert dlg.radio_standard.isEnabled() and dlg.radio_standard.isChecked()
        assert dlg.action_box.isVisibleTo(dlg) and dlg.btn_ok.text() == "Move and Restart"
        assert "will be copied" in dlg.status.text()
        dlg.radio_new.setChecked(True)
        assert dlg.btn_ok.text() == "Create and Restart"
        dlg.set_custom_folder(library_folder / "data")
        assert not dlg.btn_ok.isEnabled() and "inside your current library" in dlg.status.text()
        dlg.set_custom_folder(library_folder)
        assert not dlg.btn_ok.isEnabled() and "already is" in dlg.status.text()
        target = tmp_path / "newplace"
        target.mkdir()
        dlg.radio_move.setChecked(True)
        dlg.set_custom_folder(target)
        assert dlg.btn_ok.isEnabled()
        dlg._confirm()
        assert (dlg.action, dlg.target) == ("move", target)
    finally:
        dispose(qapp, dlg)
    # Already in the standard folder: that option is shown but cannot be picked again
    dlg = LibraryFolderDialog("change", current=std)
    try:
        assert not dlg.radio_standard.isEnabled() and dlg.radio_custom.isChecked()
        assert not dlg.btn_ok.isEnabled()
    finally:
        dispose(qapp, dlg)


def test_library_folder_dialog_is_as_tall_as_its_contents(qapp, std, library_folder, tmp_path):
    """The dialog had empty space above its buttons (about 120 px on GNOME, 2026-12-11):
    adjustSize() measured the wrapped texts at sizeHint()'s narrower width, where they need more
    lines. It now fits its contents at its real width, also after the choice changes."""
    from PyQt6.QtWidgets import QApplication
    from ui.library_setup import LibraryFolderDialog
    from ui.styles import DARK_THEME
    before = QApplication.instance().styleSheet()
    QApplication.instance().setStyleSheet(DARK_THEME)     # as in the player
    try:
        for mode, current in (("welcome", None), ("change", library_folder), ("missing", library_folder)):
            dlg = LibraryFolderDialog(mode, current=current, problem="The folder is not available.")
            dlg.show()
            process_events(qapp, 30)
            try:
                def spare():
                    process_events(qapp, 30)
                    return dlg.height() - dlg.layout().totalHeightForWidth(dlg.width())
                print(mode, dlg.size(), "spare", spare())
                assert abs(spare()) <= 1, (mode, dlg.size())
                if mode == "change":
                    dlg.radio_new.setChecked(True)
                    assert abs(spare()) <= 1
                    dlg.set_custom_folder(library_folder)     # a problem: the move / new choice hides
                    assert not dlg.action_box.isVisible() and abs(spare()) <= 1
            finally:
                dispose(qapp, dlg)
    finally:
        QApplication.instance().setStyleSheet(before)


def test_startup_first_run_records_the_choice(qapp, std, tmp_path, monkeypatch):
    from ui import library_setup
    chosen = tmp_path / "MyStudy"
    chosen.mkdir()

    def fake_exec(dlg):
        dlg.set_custom_folder(chosen)
        dlg._confirm()
        return 1
    monkeypatch.setattr(library_setup.LibraryFolderDialog, "exec", fake_exec)
    assert library_setup.prepare_library(NO_OVERRIDE) == chosen
    assert loc.read_pointer(NO_OVERRIDE)["library"] == str(chosen)
    # Quitting the welcome dialog quits the player and records nothing
    loc.write_pointer(None, NO_OVERRIDE)
    monkeypatch.setattr(library_setup.LibraryFolderDialog, "exec", lambda dlg: 0)
    assert library_setup.prepare_library(NO_OVERRIDE) is None
    assert loc.read_pointer(NO_OVERRIDE) is None


def test_startup_with_an_unplugged_library_retries_then_finds_it(qapp, std, tmp_path, monkeypatch):
    from ui import library_setup
    usb = tmp_path / "usb" / "StudyMediaPlayer"
    loc.write_pointer(usb, NO_OVERRIDE)
    seen = []

    def fake_exec(dlg):
        seen.append(dlg.mode)
        if len(seen) == 1:
            usb.mkdir(parents=True)          # the user plugs the drive in, then Try Again
            dlg._retry()
        return 1
    monkeypatch.setattr(library_setup.LibraryFolderDialog, "exec", fake_exec)
    assert library_setup.prepare_library(NO_OVERRIDE) == usb
    assert seen == ["missing"]


def test_startup_carries_out_a_requested_move(qapp, std, library_folder, tmp_path, monkeypatch):
    """Settings wrote a move into the pointer file; the next start copies, checks and switches
    (the real progress dialog and worker thread, message boxes answered by the test)."""
    from ui import library_setup
    messages = []
    monkeypatch.setattr(library_setup, "_inform", lambda p, t, x: messages.append((t, x)))
    monkeypatch.setattr(library_setup, "_warn", lambda p, t, x: messages.append((t, x)))
    before = _file_hashes(library_folder)
    target = tmp_path / "Documents" / "StudyMediaPlayer"
    (tmp_path / "Documents").mkdir()
    library_setup.apply_choice("move", target, current=library_folder, env=NO_OVERRIDE)
    assert loc.resolve(NO_OVERRIDE).move_to == target
    assert library_setup.prepare_library(NO_OVERRIDE) == target
    assert messages and messages[-1][0] == "Library Moved", messages
    assert loc.resolve(NO_OVERRIDE) == loc.Location(target, "ok", chosen=True)
    assert _file_hashes(target) == before
    old = [p for p in library_folder.iterdir() if p.name.startswith(loc.OLD_COPY_PREFIX)]
    assert len(old) == 1 and str(old[0]) in messages[-1][1]


def test_startup_move_to_an_unplugged_drive_keeps_the_library(qapp, std, library_folder, tmp_path,
                                                              monkeypatch):
    from ui import library_setup
    messages = []
    monkeypatch.setattr(library_setup, "_warn", lambda p, t, x: messages.append((t, x)))
    loc.write_pointer(library_folder, NO_OVERRIDE, move_to=tmp_path / "gone" / "StudyMediaPlayer")
    assert library_setup.prepare_library(NO_OVERRIDE) == library_folder
    assert messages[0][0] == "Library Not Moved" and "Nothing was changed" in messages[0][1]
    assert loc.resolve(NO_OVERRIDE).move_to is None and loc.is_library(library_folder)


def test_settings_shows_the_library_folder(qapp):
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog()
    try:
        assert dlg.library_path_lbl.text() == str(config.LIBRARY_ROOT)
        # The tests run with STUDY_PLAYER_DATA_DIR: the folder cannot be changed from here then
        assert not dlg.btn_change_library.isEnabled()
        assert "STUDY_PLAYER_DATA_DIR" in dlg.library_kind_lbl.text()
        shot_dir = os.environ.get("VERIFY_SHOT_DIR")
        if shot_dir:
            dlg.resize(760, 900)
            dlg.show()
            process_events(qapp, 200)
            dlg._scroll.ensureWidgetVisible(dlg.library_path_lbl)
            process_events(qapp, 100)
            dlg.grab().save(str(Path(shot_dir) / "settings_library_folder.png"))
    finally:
        dispose(qapp, dlg)


def test_dialog_screenshots(qapp, std, library_folder, tmp_path):
    """VERIFY_SHOT_DIR=<dir>: renders the welcome and the change dialog for visual checks."""
    shot_dir = os.environ.get("VERIFY_SHOT_DIR")
    if not shot_dir:
        pytest.skip("set VERIFY_SHOT_DIR to render the dialogs")
    from ui.library_setup import LibraryFolderDialog
    missing = LibraryFolderDialog("missing", problem=f"The folder {tmp_path / 'usb' / 'StudyMediaPlayer'} "
                                                     "is not available.")
    for name, dlg in (("welcome", LibraryFolderDialog("welcome")),
                      ("change", LibraryFolderDialog("change", current=library_folder)),
                      ("missing", missing)):
        try:
            dlg.show()
            process_events(qapp, 200)
            dlg.grab().save(str(Path(shot_dir) / f"library_{name}.png"))
        finally:
            dispose(qapp, dlg)


def test_changing_the_library_with_other_settings_changed_asks_once_and_restarts_once(qapp, monkeypatch, tmp_path):
    """Settings > Change Folder… also saves the dialog's other settings. With new progress rules,
    Cancel in their red question cancelled only them: the move was recorded anyway and the player
    restarted into it, without the other settings. With a new language it asked "start again?",
    started itself again, and then a second time. A restart never reopens the files the player
    was started with (an "Open with" video joined the new, empty library)."""
    import sys
    import database
    import ui.library_setup as library_setup
    from ui.custom_dialogs import DarkMessageBox
    from ui.settings_dialog import SettingsDialog
    database.initialize()

    class FakeFolderDialog:
        def __init__(self, *a, **k):
            self.action, self.target = "new", tmp_path / "New library"

        def exec(self):
            return library_setup.QDialog.DialogCode.Accepted

    applied, restarts, started = [], [], []
    monkeypatch.setattr(library_setup, "LibraryFolderDialog", FakeFolderDialog)
    monkeypatch.setattr(library_setup, "apply_choice", lambda *a, **k: applied.append(a))
    monkeypatch.setattr(library_setup, "restart_application", lambda: restarts.append(1))
    monkeypatch.setattr(DarkMessageBox, "question", classmethod(lambda cls, *a, **k: DarkMessageBox.StandardButton.Yes))

    dlg = SettingsDialog()
    try:
        dlg.strict_progress_cb.setChecked(not dlg.strict_progress_cb.isChecked())
        monkeypatch.setattr(dlg, "_confirm_progress_rules", lambda rules: False)      # Cancel
        dlg._change_library_folder()
        assert applied == [] and restarts == [], "the move went ahead after Cancel"
        monkeypatch.setattr(dlg, "_confirm_progress_rules", lambda rules: True)
        dlg.language_combo.setCurrentIndex(dlg.language_combo.findData("tr"))
        dlg._change_library_folder()
        assert len(applied) == 1 and restarts == [1], (applied, restarts)
    finally:
        dispose(qapp, dlg)

    monkeypatch.undo()                                   # the real restart_application again
    import single_instance
    from PyQt6.QtCore import QProcess
    monkeypatch.setattr(QProcess, "startDetached", staticmethod(lambda prog, args: started.append(args) or True))
    monkeypatch.setattr(sys, "argv", [sys.argv[0], str(tmp_path / "opened with.mp4")])
    monkeypatch.setattr(qapp, "quit", lambda: None)
    monkeypatch.setattr(qapp, "closeAllWindows", lambda: None)
    monkeypatch.setattr(single_instance, "release_active", lambda: None)
    library_setup.restart_application()
    print("restart arguments:", started)
    assert started and not any("opened with" in a for a in started[0])
