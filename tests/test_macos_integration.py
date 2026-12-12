"""macOS: the player as an app in ~/Applications (Launchpad, Spotlight, Dock, Finder's "Open With";
macos_integration.py) and the start file's one-time offer.

Two layers:
- everywhere: the module with a stand-in for osacompile / codesign / lsregister / open
  (FakeMacTools makes a bundle shaped like osacompile's droplet), so the Info.plist, icon, start
  script, signing order, replacing, removing, following a moved folder and the Settings box are
  checked on Linux and Windows too; the start script and start-macos.command run under bash;
- on macOS only: the real tools in a throw-away folder of the home folder (Spotlight indexes it;
  made in the temp folder, the app was missing from "Open With"): osacompile builds the
  applet, codesign verifies it, Launch Services lists it in "Open With" for a video, an .mkv and
  a folder, and `open -a` (the Apple Event Finder sends) makes it start the player with the file.
  Nothing reaches the real ~/Applications of the computer running the tests (conftest.py points
  every other test at a temp folder).
"""
import functools
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import config
import macos_integration as mi
import windows_integration
from conftest import dispose, process_events

BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(sys.platform == "win32" or not BASH, reason="needs bash (macOS, Linux)")


def _files(app: Path) -> dict:
    """Every file of a bundle (outside its signature) with its bytes."""
    return {p.relative_to(app).as_posix(): p.read_bytes() for p in sorted(app.rglob("*"))
            if p.is_file() and "_CodeSignature" not in p.parts}


class FakeMacTools:
    """Stands in for `macos_integration._run`: records each command; osacompile makes a bundle
    like the droplet macOS makes from a script with an `on open` handler; codesign remembers the
    files it sealed; `fail` makes a tool fail with the given message."""

    def __init__(self):
        self.calls = []
        self.fail = {}
        self.sealed = None

    def tools(self):
        return [c[0] for c in self.calls]

    def __call__(self, args, timeout=120):
        tool = Path(args[0]).name
        self.calls.append([tool] + [str(a) for a in args[1:]])
        if tool in self.fail:
            return subprocess.CompletedProcess(args, 1, "", "first line\n" + self.fail[tool] + "\n")
        if tool == "osacompile":
            out = Path(args[args.index("-o") + 1])
            contents = out / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Resources" / "Scripts").mkdir(parents=True)
            (contents / "MacOS" / "droplet").write_bytes(b"\xcf\xfa\xed\xfe applet stub")
            (contents / "PkgInfo").write_text("APPLdplt")
            (contents / "Resources" / "droplet.icns").write_bytes(b"icns script icon")
            (contents / "Resources" / "Assets.car").write_bytes(b"asset catalog")
            (contents / "Resources" / "Scripts" / "main.scpt").write_text(Path(args[-1]).read_text())
            info = {"CFBundleExecutable": "droplet", "CFBundleIconFile": "droplet",
                    "CFBundleIconName": "droplet", "CFBundleName": out.stem,
                    "CFBundleIdentifier": "com.apple.ScriptEditor.id." + out.stem.replace(" ", "-"),
                    "CFBundlePackageType": "APPL", "CFBundleSignature": "dplt",
                    "LSRequiresCarbon": True,
                    "CFBundleDocumentTypes": [{"CFBundleTypeExtensions": ["*"],
                                               "CFBundleTypeOSTypes": ["****", "fold", "disk"],
                                               "CFBundleTypeRole": "Viewer"}]}
            with open(contents / "Info.plist", "wb") as f:
                plistlib.dump(info, f, fmt=plistlib.FMT_BINARY)
        elif tool == "codesign":
            app = Path(args[-1])
            self.sealed = _files(app)
            (app / "Contents" / "_CodeSignature").mkdir(exist_ok=True)
            (app / "Contents" / "_CodeSignature" / "CodeResources").write_text("sealed")
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def fake_mac(monkeypatch, tmp_path):
    """macos_integration switched on, with ~/Applications in a temp folder (not made yet, as on a
    new Mac) and the stand-in tools. The Windows parts are off, as on a Mac."""
    tools = FakeMacTools()
    apps = tmp_path / "home" / "Applications"
    monkeypatch.setattr(mi, "ENABLED", True)
    monkeypatch.setattr(windows_integration, "ENABLED", False)
    monkeypatch.setattr(mi, "applications_folder", lambda: apps)
    monkeypatch.setattr(mi, "_run", tools)
    tools.apps = apps
    return tools


def _info(app: Path) -> dict:
    with open(app / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f)


def _staging_folders() -> set:
    return set(Path(tempfile.gettempdir()).glob("study-media-player-app-*"))


def _icns_entries(data: bytes) -> list:
    """(type, PNG width, PNG height) of each picture of an .icns file; checks every length."""
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    entries, pos = [], 8
    while pos < len(data):
        kind, length = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
        assert length >= 8 and pos + length <= len(data), f"{kind} runs past the end"
        payload = data[pos + 8:pos + length]
        if kind != b"TOC ":
            assert payload[:8] == b"\x89PNG\r\n\x1a\n", f"{kind} is not a PNG"
            entries.append((kind, *struct.unpack(">II", payload[16:24])))
        pos += length
    assert pos == len(data)
    return entries


# --- everywhere: stand-in tools -------------------------------------------------------------------

def test_add_makes_the_app_for_this_folder(fake_mac, qapp):
    tools = fake_mac
    before = _staging_folders()
    assert mi.status() == {"app": False, "folder": None}
    assert mi.apply(True) == []
    app = tools.apps / "Study Media Player.app"
    assert mi.app_path() == app and app.is_dir()
    assert mi.status() == {"app": True, "folder": mi.PROJECT_DIR}
    assert tools.tools() == ["osacompile", "codesign", "lsregister"]
    assert tools.calls[1] == ["codesign", "--force", "--sign", "-", tools.calls[0][2]]
    assert tools.calls[2] == ["lsregister", "-f", str(app)]

    info = _info(app)
    assert info["CFBundleIdentifier"] == mi.APP_ID
    assert info["CFBundleName"] == info["CFBundleDisplayName"] == config.APP_NAME
    assert info["CFBundleShortVersionString"] == config.APP_VERSION
    assert info["CFBundleExecutable"] == "droplet"                 # osacompile's applet stays
    assert info[mi.FOLDER_KEY] == str(mi.PROJECT_DIR) and info[mi.FORMAT_KEY] == mi.APP_FORMAT
    assert info["CFBundleIconFile"] == "app_icon" and "CFBundleIconName" not in info
    types = info["CFBundleDocumentTypes"]
    assert all(t["LSHandlerRank"] == "Alternate" for t in types)   # offered, never the default
    content_types = [ct for t in types for ct in t.get("LSItemContentTypes", [])]
    assert {"public.movie", "public.audio", "public.folder"} <= set(content_types)
    extensions = [e for t in types for e in t.get("CFBundleTypeExtensions", [])]
    assert sorted("." + e for e in extensions) == sorted(config.SUPPORTED_EXTENSIONS)
    assert "****" not in str(types)                                 # not offered for every file

    resources = app / "Contents" / "Resources"
    assert sorted(p.name for p in resources.iterdir()) == ["Scripts", "app_icon.icns", "start-player.sh"]
    assert os.access(resources / "start-player.sh", os.X_OK) or sys.platform == "win32"
    script = (resources / "start-player.sh").read_text(encoding="utf-8")
    assert str(mi.PROJECT_DIR) in script and 'main.py "$@"' in script
    applet = (resources / "Scripts" / "main.scpt").read_text()
    assert applet == mi.APPLET_SOURCE
    for part in ("on run", "on open droppedItems", "on reopen", 'path to resource "start-player.sh"',
                 "quoted form of (POSIX path of (item i of theItems))", '" > /dev/null 2>&1 &"'):
        assert part in applet
    assert "property " not in applet and "global " not in applet

    # Signed last: nothing changed after codesign sealed the files
    assert tools.sealed == _files(app)
    assert _staging_folders() == before                             # the build folder is gone

    # The icon: the owl's PNG sizes under Apple's type codes, each a picture Qt can read
    from PyQt6.QtGui import QImage
    icns = (resources / "app_icon.icns").read_bytes()
    assert [(k, w) for k, w, h in _icns_entries(icns)] == list(mi.ICNS_ENTRIES)
    assert all(w == h for _, w, h in _icns_entries(icns))
    pos = 8
    while pos < len(icns):
        length = struct.unpack(">I", icns[pos + 4:pos + 8])[0]
        if icns[pos:pos + 4] != b"TOC ":
            assert not QImage.fromData(icns[pos + 8:pos + length]).isNull()
        pos += length


def test_remove_deletes_only_our_app(fake_mac):
    tools = fake_mac
    assert mi.apply(True) == []
    other = tools.apps / "Other Player.app" / "Contents"
    other.mkdir(parents=True)
    (other / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.example.other"}))
    tools.calls.clear()
    assert mi.apply(False) == []
    assert not mi.app_path().exists()
    assert tools.calls == [["lsregister", "-u", str(mi.app_path())]]
    assert (other / "Info.plist").is_file()
    assert mi.status() == {"app": False, "folder": None}
    assert mi.apply(False) == []                                    # nothing there: nothing to do


def test_an_app_it_did_not_make_is_left_alone(fake_mac):
    tools = fake_mac
    foreign = tools.apps / "Study Media Player.app" / "Contents"
    foreign.mkdir(parents=True)
    plist = plistlib.dumps({"CFBundleIdentifier": "org.example.someone-else"})
    (foreign / "Info.plist").write_bytes(plist)
    for on in (True, False):
        problems = mi.apply(on)
        assert len(problems) == 1 and ("did not make" in problems[0] or "not made by" in problems[0])
        assert (foreign / "Info.plist").read_bytes() == plist
    assert tools.calls == []
    assert mi.status() == {"app": False, "folder": None}
    assert mi.repair_if_moved() is False


@pytest.mark.parametrize("tool", ["osacompile", "codesign"])
def test_a_failed_build_keeps_the_app_that_was_there(fake_mac, tool):
    tools = fake_mac
    assert mi.apply(True) == []
    app = mi.app_path()
    files = _files(app)
    before = _staging_folders()
    tools.fail[tool] = "error: something went wrong"
    problems = mi.apply(True)
    assert problems == [f"macOS could not {'make' if tool == 'osacompile' else 'sign'} the app "
                        f"({tool}: error: something went wrong)."]
    assert _files(app) == files and _info(app)["CFBundleIdentifier"] == mi.APP_ID
    assert _staging_folders() == before


def test_a_failed_swap_puts_the_old_app_back(fake_mac, monkeypatch):
    assert mi.apply(True) == []
    app = mi.app_path()
    files = _files(app)
    real_move = shutil.move

    def move(src, dst):
        if Path(dst) == app and Path(src).name == app.name:       # the new app, not the old one
            raise PermissionError("not allowed")
        return real_move(src, dst)

    monkeypatch.setattr(mi.shutil, "move", move)
    problems = mi.apply(True)
    assert len(problems) == 1 and "could not be written" in problems[0] and "not allowed" in problems[0]
    monkeypatch.setattr(mi.shutil, "move", real_move)
    assert _files(app) == files


def test_moved_player_folder_is_followed_but_another_copy_is_not(fake_mac, tmp_path, monkeypatch):
    real_dir = mi.PROJECT_DIR
    old_copy = tmp_path / "old copy"
    old_copy.mkdir()
    (old_copy / "main.py").write_text("")
    monkeypatch.setattr(mi, "PROJECT_DIR", old_copy)
    assert mi.apply(True) == []
    monkeypatch.setattr(mi, "PROJECT_DIR", real_dir)
    assert mi.status()["folder"] == old_copy
    assert mi.repair_if_moved() is False                    # the other copy still exists
    assert mi.status()["folder"] == old_copy
    (old_copy / "main.py").unlink()                         # moved away / renamed
    assert mi.repair_if_moved() is True
    assert mi.status() == {"app": True, "folder": real_dir}
    script = (mi.app_path() / "Contents" / "Resources" / "start-player.sh").read_text(encoding="utf-8")
    assert str(real_dir) in script and str(old_copy) not in script
    fake_mac.calls.clear()
    assert mi.repair_if_moved() is False                    # up to date: nothing is rebuilt
    assert fake_mac.calls == []
    monkeypatch.setattr(mi, "APP_FORMAT", mi.APP_FORMAT + 1)
    assert mi.repair_if_moved() is True                     # an app of an older version
    assert _info(mi.app_path())[mi.FORMAT_KEY] == mi.APP_FORMAT


def test_main_shortcut_commands_make_the_mac_app(fake_mac, capsys):
    import main
    assert main.run_shortcut_command("--add-shortcuts") == 0
    out = capsys.readouterr().out
    assert "Applications folder" in out and "Open With" in out
    assert fake_mac.calls[-1] == ["open", "-R", str(mi.app_path())]   # Finder shows it for the Dock
    assert mi.status()["app"]
    assert main.run_shortcut_command("--remove-shortcuts") == 0
    assert "library was not touched" in capsys.readouterr().out
    assert mi.status() == {"app": False, "folder": None}
    fake_mac.fail["osacompile"] = "error: no"
    assert main.run_shortcut_command("--add-shortcuts") == 1
    assert "Note: macOS could not make the app" in capsys.readouterr().out


def test_off_macos_nothing_is_made(monkeypatch):
    monkeypatch.setattr(mi, "ENABLED", False)
    monkeypatch.setattr(mi, "_run", lambda *a, **k: pytest.fail("a macOS tool was run"))
    assert mi.status() == {"app": False, "folder": None}
    assert mi.repair_if_moved() is False
    assert mi.apply(True) == ["The app in the Applications folder is made on macOS only."]


def test_settings_dialog_switches_the_app(qapp, fake_mac, tmp_path, monkeypatch):
    """A person ticks the box in Settings and saves; later sees that the app starts another copy;
    then unticks it."""
    shown = []
    monkeypatch.setattr(mi, "reveal_app", lambda: shown.append("reveal"))
    from PyQt6.QtWidgets import QLabel
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert not dlg.mac_app_cb.isChecked() and not dlg.btn_show_mac_app.isEnabled()
        assert not dlg.mac_other_copy_lbl.isVisible()
        dlg.mac_app_cb.setChecked(True)
        assert not mi.app_path().exists()                   # nothing happens before Save
        assert dlg.height() <= qapp.primaryScreen().availableGeometry().height()
        clipped = [lbl.text()[:40] for lbl in dlg.findChildren(QLabel)
                   if lbl.wordWrap() and lbl.isVisible() and lbl.heightForWidth(lbl.width()) > lbl.height()]
        assert not clipped, f"word-wrapped text cut off: {clipped}"
        if os.environ.get("VERIFY_SHOT_DIR"):
            dlg._scroll.ensureWidgetVisible(dlg.mac_app_cb.parentWidget())
            process_events(qapp, 50)
            dlg.grab().save(str(Path(os.environ["VERIFY_SHOT_DIR"]) / "settings_macos_group.png"), "PNG")
        dlg.save_btn.click()
        process_events(qapp, 50)
    finally:
        dispose(qapp, dlg)
    assert mi.status() == {"app": True, "folder": mi.PROJECT_DIR}

    # The app now starts another copy of the player (one that still exists)
    real_dir = mi.PROJECT_DIR
    other = tmp_path / "other copy"
    other.mkdir()
    (other / "main.py").write_text("")
    monkeypatch.setattr(mi, "PROJECT_DIR", other)
    assert mi.apply(True) == []
    monkeypatch.setattr(mi, "PROJECT_DIR", real_dir)
    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert dlg.mac_app_cb.isChecked() and dlg.btn_show_mac_app.isEnabled()
        assert dlg.mac_other_copy_lbl.isVisible() and str(other) in dlg.mac_other_copy_lbl.text()
        dlg.btn_show_mac_app.click()
        assert shown == ["reveal"]
        dlg.save_btn.click()                                # ticked: now starts this copy
        process_events(qapp, 50)
    finally:
        dispose(qapp, dlg)
    assert mi.status() == {"app": True, "folder": real_dir}

    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert not dlg.mac_other_copy_lbl.isVisible()
        dlg.mac_app_cb.setChecked(False)
        dlg.save_btn.click()
        process_events(qapp, 50)
    finally:
        dispose(qapp, dlg)
    assert mi.status() == {"app": False, "folder": None}


def test_settings_dialog_has_no_mac_group_elsewhere(qapp, monkeypatch):
    monkeypatch.setattr(mi, "ENABLED", False)
    monkeypatch.setattr(mi, "_run", lambda *a, **k: pytest.fail("a macOS tool was run"))
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(None)
    try:
        assert not hasattr(dlg, "mac_app_cb")
        dlg._save_settings()
    finally:
        dispose(qapp, dlg)


# --- the start script of the app and start-macos.command, under bash ------------------------------

def _fake_program(path: Path, record: Path, exit_code: int = 0):
    """A stand-in program: writes its folder and arguments (one per line) to `record`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n"
                    f"{{ echo \"[$(basename \"$0\")] $PWD\"; printf '%s\\n' \"$@\"; echo ---; }} >> '{record}'\n"
                    f"exit {exit_code}\n")
    path.chmod(0o755)


def _calls(record: Path) -> list:
    """The recorded runs as lists: [program, folder, argument, ...]."""
    if not record.exists():
        return []
    runs, current = [], []
    for line in record.read_text(encoding="utf-8").splitlines():
        if line == "---":
            runs.append(current)
            current = []
        elif not current and line.startswith("["):
            name, folder = line[1:].split("] ", 1)
            current = [name, folder]
        else:
            current.append(line)
    return runs


@needs_bash
def test_start_script_starts_the_player_with_the_files_finder_handed_over(fake_mac, tmp_path, monkeypatch):
    tmp_path = Path(os.path.realpath(tmp_path))       # the folder the programs see as theirs
    player = tmp_path / "it's a player folder"
    player.mkdir()
    (player / "main.py").write_text("")
    record = tmp_path / "calls.txt"
    _fake_program(player / ".venv" / "bin" / "python3", record)
    fake_bin = tmp_path / "bin"
    for tool in ("open", "osascript"):
        _fake_program(fake_bin / tool, record)
    monkeypatch.setattr(mi, "PROJECT_DIR", player)
    assert mi.apply(True) == []
    script = mi.app_path() / "Contents" / "Resources" / "start-player.sh"
    env = dict(os.environ, PATH=f"{fake_bin}:/usr/bin:/bin")
    files = [str(tmp_path / "a lesson's video.mp4"), str(tmp_path / "course folder") + "/"]

    def run(*args):
        record.unlink(missing_ok=True)
        return subprocess.run([BASH, str(script), *args], env=env, capture_output=True, text=True, timeout=30)

    assert run(*files).returncode == 0
    calls = _calls(record)
    assert calls[0][:3] == ["python3", str(player), "-c"]      # the set-up check
    assert calls[1] == ["python3", str(player), "main.py", *files]
    assert (player / ".venv" / "last-start.log").is_file()

    assert run().returncode == 0                                # a plain start from the Dock
    assert _calls(record)[1] == ["python3", str(player), "main.py"]

    _fake_program(player / ".venv" / "bin" / "python3", record, exit_code=1)   # packages missing
    assert run(files[0]).returncode == 0
    assert _calls(record)[-1] == ["open", str(player), "-a", "Terminal", str(player / "start-macos.command")]

    shutil.rmtree(player)                                       # the folder was moved away
    result = run(files[0])
    assert result.returncode == 1
    alert = _calls(record)
    assert len(alert) == 1 and alert[0][0] == "osascript" and alert[0][-1] == str(player)
    assert any("display alert" in part for part in alert[0])


def _launcher_folder(tmp_path: Path) -> tuple:
    """A player folder holding only start-macos.command, set up already (a stand-in .venv
    Python), a home folder with VLC in ~/Applications, and a stand-in `open`."""
    tmp_path = Path(os.path.realpath(tmp_path))
    player = tmp_path / "player"
    player.mkdir()
    shutil.copy2(Path(config.__file__).resolve().parent / "start-macos.command", player)
    record = tmp_path / "calls.txt"
    _fake_program(player / ".venv" / "bin" / "python3", record)
    home = tmp_path / "home"
    vlc_lib = home / "Applications" / "VLC.app" / "Contents" / "MacOS" / "lib"
    vlc_lib.mkdir(parents=True)
    (vlc_lib / "libvlc.dylib").write_bytes(b"")
    fake_bin = tmp_path / "bin"
    _fake_program(fake_bin / "open", record)
    env = dict(os.environ, HOME=str(home), PATH=f"{fake_bin}:/usr/bin:/bin")
    return player, record, env


def _player_runs(record: Path) -> list:
    """The main.py runs of the stand-in Python (not its -c checks), as argument lists."""
    return [c[2:] for c in _calls(record) if c[0] == "python3" and c[2:3] == ["main.py"]]


def _wait_for_start(record: Path, count: int):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if [r for r in _player_runs(record) if r == ["main.py"]][count - 1:]:
            return
        time.sleep(0.05)
    pytest.fail(f"the player was not started: {_calls(record)}")


@needs_bash
def test_start_file_offers_the_app_once(tmp_path):
    player, record, env = _launcher_folder(tmp_path)
    launcher = player / "start-macos.command"
    question = "Add Study Media Player to your Applications folder?"

    first = subprocess.run([BASH, str(launcher)], input="\n", env=env, capture_output=True,
                           text=True, timeout=60)                  # Enter: yes
    assert first.returncode == 0, first.stdout + first.stderr
    assert question in first.stdout and "Press Enter for yes" in first.stdout
    _wait_for_start(record, 1)
    runs = _player_runs(record)
    assert runs[:3] == [["main.py", "--check"], ["main.py", "--add-shortcuts"], ["main.py"]]
    assert (player / ".venv" / "app-offered.txt").is_file()

    second = subprocess.run([BASH, str(launcher)], input="", env=env, capture_output=True,
                            text=True, timeout=60)
    assert second.returncode == 0 and question not in second.stdout
    _wait_for_start(record, 2)
    assert _player_runs(record).count(["main.py", "--add-shortcuts"]) == 1


@needs_bash
def test_start_file_app_offer_can_be_declined(tmp_path):
    player, record, env = _launcher_folder(tmp_path)
    result = subprocess.run([BASH, str(player / "start-macos.command")], input="n\n", env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0
    assert "Nothing was added" in result.stdout and "Applications Folder, Dock & Open With" in result.stdout
    _wait_for_start(record, 1)
    assert ["main.py", "--add-shortcuts"] not in _player_runs(record)
    assert (player / ".venv" / "app-offered.txt").is_file()


# --- on macOS only: the real tools ------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _core_services():
    """CoreFoundation and CoreServices through ctypes, with the signatures used here."""
    import ctypes
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cs = ctypes.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                                           ctypes.c_long, ctypes.c_bool]
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cs.LSCopyApplicationURLsForURL.restype = ctypes.c_void_p
    cs.LSCopyApplicationURLsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    cs.LSCopyApplicationURLsForBundleIdentifier.restype = ctypes.c_void_p
    cs.LSCopyApplicationURLsForBundleIdentifier.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cf.CFURLGetFileSystemRepresentation.restype = ctypes.c_bool
    cf.CFURLGetFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                                    ctypes.c_char_p, ctypes.c_long]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    return ctypes, cf, cs


def _app_paths(urls) -> list:
    """The paths in a CFArray of app URLs (which is released here)."""
    ctypes, cf, _ = _core_services()
    found = []
    if urls:
        for i in range(cf.CFArrayGetCount(urls)):
            buf = ctypes.create_string_buffer(4096)
            if cf.CFURLGetFileSystemRepresentation(cf.CFArrayGetValueAtIndex(urls, i), True, buf, 4096):
                found.append(os.path.realpath(os.fsdecode(buf.value)))
        cf.CFRelease(urls)
    return found


def _open_with_apps(path: Path) -> list:
    """The apps Finder lists in "Open With" for `path` (Launch Services)."""
    _, cf, cs = _core_services()
    raw = os.fsencode(str(path))
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), path.is_dir())
    try:
        return _app_paths(cs.LSCopyApplicationURLsForURL(url, 0xFFFFFFFF))     # kLSRolesAll
    finally:
        cf.CFRelease(url)


def _apps_with_bundle_id(bundle_id: str) -> list:
    """Where Launch Services knows apps with this bundle identifier."""
    _, cf, cs = _core_services()
    name = cf.CFStringCreateWithCString(None, bundle_id.encode(), 0x08000100)   # UTF-8
    try:
        return _app_paths(cs.LSCopyApplicationURLsForBundleIdentifier(name, None))
    finally:
        cf.CFRelease(name)


def _launch_services_report(app: Path) -> str:
    """What Launch Services and Spotlight know about the app: for the message of a failed check,
    so that one run on GitHub's Mac says why."""
    def output(*args, limit=1500):
        try:
            r = subprocess.run([str(a) for a in args], capture_output=True, text=True,
                               errors="replace", timeout=180)
        except (OSError, subprocess.SubprocessError) as e:
            return f"{type(e).__name__}: {e}"
        text = (r.stdout + r.stderr).strip()
        return f"exit {r.returncode}" + (f": {text[-limit:]}" if text else "")

    lines = [f"Launch Services knows {mi.APP_ID} at: {_apps_with_bundle_id(mi.APP_ID)}",
             f"lsregister -f (again): {output(mi.LSREGISTER, '-f', app)}",
             f"Spotlight, that volume: {output('/usr/bin/mdutil', '-s', app.parent)}",
             "Spotlight, the app: " + output("/usr/bin/mdls", "-name", "kMDItemCFBundleIdentifier",
                                             "-name", "kMDItemContentType", app)]
    try:
        dump = subprocess.run([mi.LSREGISTER, "-dump"], capture_output=True, text=True,
                              errors="replace", timeout=300).stdout
        records = [r for r in re.split(r"\n-{20,}\n", dump) if str(app) in r or mi.APP_ID in r]
        lines.append(f"lsregister -dump: {len(records)} record(s) name the app")
        lines += [r[:4000] for r in records[:3]]
    except (OSError, subprocess.SubprocessError) as e:
        lines.append(f"lsregister -dump: {type(e).__name__}: {e}")
    return "\n".join(lines)


def _wait_until_quit(app: Path):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if subprocess.run(["/usr/bin/pgrep", "-f", str(app / "Contents" / "MacOS")],
                          capture_output=True).returncode != 0:
            return
        time.sleep(0.2)
    pytest.fail("the applet is still running")


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS (osacompile, codesign, Launch Services)")
def test_macos_real_app_is_offered_and_opens_files(monkeypatch):
    # A throw-away folder in the home folder, not in the temp folder: made in the temp folder
    # (/private/var/folders), the app was missing from "Open With" on GitHub's macOS 26 (VLC was
    # listed) although osacompile, codesign and plutil had accepted it. Since macOS 14 Launch
    # Services fills "Open With" from Spotlight's index, apps in folders Spotlight leaves out
    # are missing there, and Spotlight does not reliably index the temp folder (the likely
    # cause; not documented by Apple). The real app goes to ~/Applications, which Spotlight
    # indexes. A failure prints what both know (the report).
    base = Path(tempfile.mkdtemp(prefix="Study Media Player test ", dir=Path.home())).resolve()
    apps = base / "Applications"
    player = base / "player's folder"
    player.mkdir()
    (player / "main.py").write_text("")
    record = base / "calls.txt"
    _fake_program(player / ".venv" / "bin" / "python3", record)
    monkeypatch.setattr(mi, "ENABLED", True)
    monkeypatch.setattr(mi, "applications_folder", lambda: apps)
    monkeypatch.setattr(mi, "PROJECT_DIR", player)
    app = apps / "Study Media Player.app"
    missing, report = [], ""
    try:
        assert mi.apply(True) == []
        check = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "--verbose=2", str(app)],
                               capture_output=True, text=True, timeout=60)
        assert check.returncode == 0, check.stderr
        lint = subprocess.run(["/usr/bin/plutil", "-lint", str(app / "Contents" / "Info.plist")],
                              capture_output=True, text=True, timeout=60)
        assert lint.returncode == 0, lint.stdout + lint.stderr

        # Listed in "Open With" before it ever ran (starting an app registers it, too). Spotlight
        # may first have to see the new folder: up to 90 s in all.
        video = base / "a lesson's video.mp4"
        video.write_bytes(b"")
        mkv = base / "lesson.mkv"
        mkv.write_bytes(b"")
        course = base / "course folder"
        course.mkdir()
        items = (video, mkv, course)
        deadline = time.monotonic() + 90
        for item in items:
            while str(app) not in _open_with_apps(item) and time.monotonic() < deadline:
                time.sleep(0.5)
            if str(app) not in _open_with_apps(item):
                missing.append(item.name)
        if missing:
            report = _launch_services_report(app)

        def started_with(*args):
            record.unlink(missing_ok=True)
            subprocess.run(["/usr/bin/open", "-a", str(app), *args], check=True, timeout=60)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                runs = [c[2:] for c in _calls(record) if c[2:3] == ["main.py"]]
                if runs:
                    return runs[0]
                time.sleep(0.2)
            pytest.fail(f"the app did not start the player: {_calls(record)}"
                        + (f'\n(also not in "Open With" for {missing})\n{report}' if missing else ""))

        assert started_with(str(video)) == ["main.py", str(video)]      # Finder's "Open With"
        _wait_until_quit(app)                    # the applet quits once it has started the player
        assert started_with() == ["main.py"]                             # a click in the Dock
        _wait_until_quit(app)
        assert _calls(record)[0][1] == str(player)

        # Made again after it ran (a moved folder, a newer version): replaced, still valid
        assert mi.apply(True) == []
        check = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)],
                               capture_output=True, text=True, timeout=60)
        assert check.returncode == 0, check.stderr
        dropped = started_with(str(course))                             # a course folder dropped on it
        assert dropped[0] == "main.py" and [d.rstrip("/") for d in dropped[1:]] == [str(course)]
        _wait_until_quit(app)
        if missing:
            report += "\nListed once the app had run, for: " + str(
                [item.name for item in items if str(app) in _open_with_apps(item)])
    finally:
        problems = mi.apply(False)
        subprocess.run(["/usr/bin/pkill", "-f", str(app / "Contents" / "MacOS")], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)
    assert problems == [] and not app.exists()
    assert not missing, f'not in "Open With" for {missing}\n{report}'
