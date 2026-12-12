"""Windows: Start menu / desktop shortcuts, "Open with", Settings > Apps (windows_integration.py).

Two layers:
- everywhere: the module with a stand-in registry (FakeRegistry, case-insensitive like the real
  one) and stand-in .lnk files, so the keys, values and command lines it writes, what it removes
  and what it leaves alone (other programs' entries, shortcuts it did not make) are checked on
  Linux and macOS too; plus the Settings dialog driven through its check boxes;
- on Windows only: the real registry, under a throw-away key of the test's own
  (HKCU\\Software\\StudyMediaPlayerTests\\<random>), and real .lnk files written through COM in a
  temp folder, read back through COM and, independently, through Windows Script Host
  (PowerShell's WScript.Shell). Nothing reaches the Start menu, the desktop or the real
  "Open with" lists of the computer running the tests.
"""
import os
import shlex
import subprocess
import sys
import time
import uuid
import warnings
from pathlib import Path

import pytest

import config
import macos_integration
import windows_integration as wi
from conftest import dispose, process_events


# --- a stand-in for winreg ----------------------------------------------------------------------

class FakeRegistry:
    """The parts of winreg the module uses. Keys are paths below HKEY_CURRENT_USER; names compare
    case-insensitively, as in the Windows registry."""
    HKEY_CURRENT_USER = "HKCU"
    KEY_WRITE = KEY_SET_VALUE = KEY_READ = 0
    REG_NONE, REG_SZ, REG_DWORD = 0, 1, 4

    def __init__(self):
        self.keys = {}          # lower-case path -> {"name": original path, "values": {lower: (name, value, kind)}}

    class _Handle:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _norm(self, path):
        return path.lower().strip("\\")

    def CreateKeyEx(self, root, path, reserved=0, access=0):
        parts = path.strip("\\").split("\\")
        for i in range(1, len(parts) + 1):
            sub = "\\".join(parts[:i])
            self.keys.setdefault(self._norm(sub), {"name": sub, "values": {}})
        return self._Handle(self._norm(path))

    def OpenKey(self, root, path, reserved=0, access=0):
        if self._norm(path) not in self.keys:
            raise FileNotFoundError(path)
        return self._Handle(self._norm(path))

    def SetValueEx(self, handle, name, reserved, kind, value):
        self.keys[handle.path]["values"][name.lower()] = (name, value, kind)

    def QueryValueEx(self, handle, name):
        try:
            _, value, kind = self.keys[handle.path]["values"][name.lower()]
        except KeyError:
            raise FileNotFoundError(name) from None
        return value, kind

    def DeleteValue(self, handle, name):
        try:
            del self.keys[handle.path]["values"][name.lower()]
        except KeyError:
            raise FileNotFoundError(name) from None

    def _children(self, path):
        prefix = path + "\\"
        return sorted({k[len(prefix):].split("\\")[0] for k in self.keys if k.startswith(prefix)})

    def EnumKey(self, handle, index):
        children = self._children(handle.path)
        if index >= len(children):
            raise OSError("no more keys")
        return children[index]

    def QueryInfoKey(self, handle):
        return len(self._children(handle.path)), len(self.keys[handle.path]["values"]), 0

    def DeleteKey(self, root, path):
        path = self._norm(path)
        if path not in self.keys:
            raise FileNotFoundError(path)
        if self._children(path):
            raise PermissionError("key has subkeys")
        del self.keys[path]

    # test helpers
    def value(self, path, name=""):
        entry = self.keys.get(self._norm(path))
        if not entry or name.lower() not in entry["values"]:
            return None
        return entry["values"][name.lower()][1]

    def exists(self, path):
        return self._norm(path) in self.keys


@pytest.fixture
def fake_windows(monkeypatch, tmp_path):
    """windows_integration switched on with a stand-in registry and stand-in shortcut files (a
    .lnk is a small text file here, holding the fields the module wrote). The Mac app is off, as
    on a Windows PC (main.py would take the Mac branch on a Mac)."""
    reg = FakeRegistry()
    folders = {"start_menu": tmp_path / "Start Menu" / "Programs", "desktop": tmp_path / "Desktop"}
    for folder in folders.values():
        folder.mkdir(parents=True)
    venv_scripts = tmp_path / "venv" / "Scripts"
    venv_scripts.mkdir(parents=True)
    for exe in ("python.exe", "pythonw.exe"):
        (venv_scripts / exe).write_bytes(b"")

    def write_shortcut(path, **fields):
        path.write_text(repr({k: str(v) for k, v in fields.items()}), encoding="utf-8")

    def read_shortcut(path):
        try:
            import ast
            return ast.literal_eval(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, SyntaxError):
            return {}

    monkeypatch.setattr(wi, "ENABLED", True)
    monkeypatch.setattr(macos_integration, "ENABLED", False)
    monkeypatch.setattr(wi, "_winreg", lambda: reg)
    monkeypatch.setattr(wi, "_shortcut_folder", lambda part: folders[part])
    monkeypatch.setattr(wi, "_write_shortcut", write_shortcut)
    monkeypatch.setattr(wi, "read_shortcut", read_shortcut)
    monkeypatch.setattr(wi, "_notify_shell", lambda: None)
    monkeypatch.setattr(sys, "executable", str(venv_scripts / "python.exe"))
    reg.folders = folders
    reg.pythonw = venv_scripts / "pythonw.exe"
    return reg


def _expected_command(reg, *extra):
    return " ".join([f'"{reg.pythonw}"', f'"{wi.PROJECT_DIR / "main.py"}"', *extra])


# --- everywhere: stand-in registry ------------------------------------------------------------

def test_add_all_writes_shortcuts_open_with_and_apps_entry(fake_windows):
    reg = fake_windows
    assert wi.status() == {"start_menu": False, "desktop": False, "open_with": False, "folder": None}
    assert wi.add_all() == []

    # Shortcuts: the windowless Python of the running player (pythonw.exe next to python.exe),
    # this folder's main.py, the owl icon, the taskbar identity
    for part in ("start_menu", "desktop"):
        lnk = wi.read_shortcut(reg.folders[part] / "Study Media Player.lnk")
        assert lnk == {"target": str(reg.pythonw), "arguments": f'"{wi.PROJECT_DIR / "main.py"}"',
                       "workdir": str(wi.PROJECT_DIR), "icon": str(wi.ICON_PATH),
                       "description": wi.DESCRIPTION, "app_id": wi.APP_ID}
    assert wi.ICON_PATH.is_file()

    prog = r"Software\Classes\StudyMediaPlayer.Media"
    assert reg.value(prog + r"\shell\open\command") == _expected_command(reg, '"%1"')
    assert reg.value(prog + r"\DefaultIcon") == f'"{wi.ICON_PATH}",0'
    assert reg.value(prog + r"\Application", "ApplicationName") == "Study Media Player"
    assert reg.value(prog + r"\Application", "AppUserModelID") == wi.APP_ID
    assert reg.value(prog + r"\shell\open", "FriendlyAppName") == "Study Media Player"
    for ext in config.SUPPORTED_EXTENSIONS:
        assert reg.value(rf"Software\Classes\{ext}\OpenWithProgids", wi.PROG_ID) == b""
        assert reg.value(wi.CAPABILITIES + r"\FileAssociations", ext) == wi.PROG_ID
    assert reg.value(wi.REGISTERED_APPS, "Study Media Player") == wi.CAPABILITIES
    # Nothing is made the default: no file type's own default value, no UserChoice
    assert all(reg.value(rf"Software\Classes\{ext}") is None for ext in config.SUPPORTED_EXTENSIONS)
    assert not any("userchoice" in k or "fileexts" in k for k in reg.keys)
    # Folders: "Open in Study Media Player"
    verb = r"Software\Classes\Directory\shell\StudyMediaPlayer"
    assert reg.value(verb) == "Open in Study Media Player"
    assert reg.value(verb + r"\command") == _expected_command(reg, '"%V"')
    # Settings > Apps
    assert reg.value(wi.UNINSTALL, "DisplayName") == "Study Media Player"
    assert reg.value(wi.UNINSTALL, "UninstallString") == _expected_command(reg, "--uninstall")
    assert reg.value(wi.UNINSTALL, "InstallLocation") == str(wi.PROJECT_DIR)
    assert reg.value(wi.UNINSTALL, "DisplayIcon") == str(wi.ICON_PATH)

    assert wi.status() == {"start_menu": True, "desktop": True, "open_with": True,
                           "folder": wi.PROJECT_DIR}
    # The command lines split into exactly the program, main.py and the argument
    parts = shlex.split(reg.value(prog + r"\shell\open\command").replace("\\", "/"))
    assert len(parts) == 3 and parts[2] == "%1"


def test_remove_all_leaves_other_programs_entries(fake_windows):
    reg = fake_windows
    # Another player's entries, before and after ours
    reg.CreateKeyEx(reg.HKEY_CURRENT_USER, r"Software\Classes\.mp4\OpenWithProgids")
    reg.SetValueEx(reg.OpenKey(0, r"Software\Classes\.mp4\OpenWithProgids"), "VLC.mp4", 0, reg.REG_NONE, b"")
    reg.CreateKeyEx(reg.HKEY_CURRENT_USER, wi.REGISTERED_APPS)
    reg.SetValueEx(reg.OpenKey(0, wi.REGISTERED_APPS), "VLC", 0, reg.REG_SZ, r"Software\Clients\Media\VLC\Capabilities")
    assert wi.add_all() == []
    assert wi.remove_all() == []

    assert reg.value(r"Software\Classes\.mp4\OpenWithProgids", "VLC.mp4") == b""
    assert reg.value(wi.REGISTERED_APPS, "VLC") == r"Software\Clients\Media\VLC\Capabilities"
    assert reg.value(wi.REGISTERED_APPS, "Study Media Player") is None
    leftovers = [k for k in reg.keys if "studymediaplayer" in k]
    assert leftovers == [], leftovers
    for ext in config.SUPPORTED_EXTENSIONS - {".mp4"}:   # keys only ours had are gone again
        assert not reg.exists(rf"Software\Classes\{ext}")
    for part in ("start_menu", "desktop"):
        assert not (reg.folders[part] / "Study Media Player.lnk").exists()
    assert wi.status() == {"start_menu": False, "desktop": False, "open_with": False, "folder": None}


def test_parts_switch_separately_and_apps_entry_follows(fake_windows):
    reg = fake_windows
    assert wi.apply(start_menu=True, desktop=False, open_with=False) == []
    assert (reg.folders["start_menu"] / "Study Media Player.lnk").is_file()
    assert not (reg.folders["desktop"] / "Study Media Player.lnk").exists()
    assert reg.value(r"Software\Classes\StudyMediaPlayer.Media\shell\open\command") is None
    assert reg.value(wi.UNINSTALL, "DisplayName") == "Study Media Player"    # any part on: listed
    assert wi.apply(start_menu=False, desktop=False, open_with=True) == []
    assert not (reg.folders["start_menu"] / "Study Media Player.lnk").exists()
    assert wi.status()["open_with"] and reg.exists(wi.UNINSTALL)
    assert wi.apply(start_menu=False, desktop=False, open_with=False) == []
    assert not reg.exists(wi.UNINSTALL)                                       # nothing on: not listed


def test_shortcuts_it_did_not_make_are_left_alone(fake_windows):
    reg = fake_windows
    users_own = reg.folders["desktop"] / "Study Media Player.lnk"
    users_own.write_text(repr({"target": r"C:\Somewhere\start-windows.bat", "app_id": ""}), encoding="utf-8")
    problems = wi.add_all()
    assert len(problems) == 1 and "did not make" in problems[0] and str(reg.folders["desktop"]) in problems[0]
    assert "start-windows.bat" in users_own.read_text(encoding="utf-8")       # untouched
    assert (reg.folders["start_menu"] / "Study Media Player.lnk").is_file()   # the rest was done
    assert wi.status()["open_with"]
    assert wi.status()["desktop"] is False
    wi.remove_all()
    assert users_own.is_file()                                                # not removed either


def test_moved_program_folder_is_followed_but_another_copy_is_not(fake_windows, tmp_path, monkeypatch):
    reg = fake_windows
    assert wi.apply(start_menu=True, desktop=False, open_with=True) == []
    assert wi.repair_if_moved() is False                    # registered folder is this one

    other_copy = tmp_path / "Other copy"
    other_copy.mkdir()
    (other_copy / "main.py").write_text("", encoding="utf-8")
    reg.SetValueEx(reg.OpenKey(0, wi.UNINSTALL), "InstallLocation", 0, reg.REG_SZ, str(other_copy))
    assert wi.repair_if_moved() is False                    # a second copy that exists: left alone
    assert reg.value(wi.UNINSTALL, "InstallLocation") == str(other_copy)

    gone = tmp_path / "Downloads" / "study-media-player-old"
    reg.SetValueEx(reg.OpenKey(0, wi.UNINSTALL), "InstallLocation", 0, reg.REG_SZ, str(gone))
    reg.SetValueEx(reg.OpenKey(0, r"Software\Classes\StudyMediaPlayer.Media\shell\open\command"), "",
                   0, reg.REG_SZ, f'"{gone}\\.venv\\Scripts\\pythonw.exe" "{gone}\\main.py" "%1"')
    assert wi.repair_if_moved() is True                     # the folder is gone: follow this copy
    assert reg.value(wi.UNINSTALL, "InstallLocation") == str(wi.PROJECT_DIR)
    assert reg.value(r"Software\Classes\StudyMediaPlayer.Media\shell\open\command") == _expected_command(reg, '"%1"')
    assert wi.status() == {"start_menu": True, "desktop": False, "open_with": True,
                           "folder": wi.PROJECT_DIR}        # the same parts as before, no more


def test_main_shortcut_commands(fake_windows, capsys):
    import main
    assert main.run_shortcut_command("--add-shortcuts") == 0
    assert "Start menu" in capsys.readouterr().out
    assert wi.status()["start_menu"] and wi.status()["open_with"]
    assert main.run_shortcut_command("--remove-shortcuts") == 0
    assert "library was not touched" in capsys.readouterr().out
    assert wi.status() == {"start_menu": False, "desktop": False, "open_with": False, "folder": None}


def test_uninstall_from_settings_apps(qapp, fake_windows, monkeypatch):
    """Settings > Apps > Uninstall runs `main.py --uninstall`: it asks, keeps the library and the
    program folder, removes the parts, then shows the folder so it can be deleted."""
    import main
    import platform_utils
    from PyQt6.QtWidgets import QMessageBox
    from ui.custom_dialogs import DarkMessageBox
    shown, answers = [], [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(DarkMessageBox, "question",
                        classmethod(lambda cls, parent, title, text, *a: shown.append(text) or answers.pop(0)))
    monkeypatch.setattr(DarkMessageBox, "information",
                        classmethod(lambda cls, parent, title, text: shown.append(text)))
    monkeypatch.setattr(platform_utils, "reveal_in_file_manager", lambda path: shown.append(("reveal", path)))
    assert wi.add_all() == []
    library_files = sorted(p.name for p in Path(config.LIBRARY_ROOT).iterdir())

    assert main.run_uninstall() == 0                          # "No": nothing removed
    assert str(config.LIBRARY_ROOT) in shown[0] and str(wi.PROJECT_DIR) in shown[0]
    assert wi.status()["start_menu"] and len(shown) == 1

    assert main.run_uninstall() == 0                          # "Yes"
    assert wi.status() == {"start_menu": False, "desktop": False, "open_with": False, "folder": None}
    assert "library stays" in shown[2] and shown[3] == ("reveal", str(wi.PROJECT_DIR))
    assert (wi.PROJECT_DIR / "main.py").is_file()
    assert sorted(p.name for p in Path(config.LIBRARY_ROOT).iterdir()) == library_files


def test_off_windows_nothing_is_written(monkeypatch):
    monkeypatch.setattr(wi, "ENABLED", False)
    monkeypatch.setattr(wi, "_winreg", lambda: pytest.fail("registry used"))
    assert wi.status()["folder"] is None
    assert wi.repair_if_moved() is False
    assert wi.apply(True, True, True) and "Windows only" in wi.apply(True, True, True)[0]


def test_default_apps_link_names_the_registered_app():
    assert wi.default_apps_uri() == "ms-settings:defaultapps?registeredAppUser=Study%20Media%20Player"


def test_settings_dialog_switches_the_parts(qapp, fake_windows, monkeypatch):
    """A person ticks the boxes in Settings and saves; later unticks one; and asks for the default
    player (the boxes stay as the person set them, the Windows page opens)."""
    reg = fake_windows
    opened = []
    monkeypatch.setattr(wi, "open_default_apps", lambda: opened.append(True) or True)
    from PyQt6.QtWidgets import QLabel
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert not (dlg.start_menu_cb.isChecked() or dlg.desktop_cb.isChecked() or dlg.open_with_cb.isChecked())
        assert not dlg.other_copy_lbl.isVisible()
        dlg.start_menu_cb.setChecked(True)
        dlg.open_with_cb.setChecked(True)
        assert not reg.exists(wi.UNINSTALL)                 # nothing happens before Save
        screen_h = qapp.primaryScreen().availableGeometry().height()
        assert dlg.height() <= screen_h
        clipped = [lbl.text()[:40] for lbl in dlg.findChildren(QLabel)
                   if lbl.wordWrap() and lbl.isVisible() and lbl.heightForWidth(lbl.width()) > lbl.height()]
        assert not clipped, f"word-wrapped text cut off: {clipped}"
        if os.environ.get("VERIFY_SHOT_DIR"):
            group = dlg.start_menu_cb.parentWidget()
            dlg._scroll.ensureWidgetVisible(group)
            process_events(qapp, 50)
            dlg.grab().save(str(Path(os.environ["VERIFY_SHOT_DIR"]) / "settings_windows_group.png"), "PNG")
        dlg.save_btn.click()
        process_events(qapp, 50)
    finally:
        dispose(qapp, dlg)
    assert wi.status() == {"start_menu": True, "desktop": False, "open_with": True, "folder": wi.PROJECT_DIR}

    dlg = SettingsDialog(None)
    dlg.show()
    process_events(qapp, 50)
    try:
        assert dlg.start_menu_cb.isChecked() and dlg.open_with_cb.isChecked() and not dlg.desktop_cb.isChecked()
        dlg.start_menu_cb.setChecked(False)
        dlg.open_with_cb.setChecked(False)
        dlg.btn_default_player.click()                      # puts "Open with" back on, applies, opens Windows
        assert opened and dlg.open_with_cb.isChecked()
        assert wi.status() == {"start_menu": False, "desktop": False, "open_with": True, "folder": wi.PROJECT_DIR}
        dlg.save_btn.click()
        process_events(qapp, 50)
    finally:
        dispose(qapp, dlg)
    assert wi.status()["open_with"] and not wi.status()["start_menu"]


def test_settings_dialog_has_no_windows_group_elsewhere(qapp, monkeypatch):
    monkeypatch.setattr(wi, "ENABLED", False)
    from ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(None)
    try:
        assert not hasattr(dlg, "start_menu_cb")
        dlg._save_settings()                                # saving does not touch the registry
    finally:
        dispose(qapp, dlg)


# --- programs planted next to an opened file (audit 2026-12-07) -------------------------------

def test_ffmpeg_lookup_on_windows_never_uses_the_current_folder(tmp_path, monkeypatch):
    """shutil.which searches the current folder first on Windows, even when given a path list, and
    accepts .bat / .cmd too: an ffmpeg.exe or ffmpeg.bat beside a downloaded video ran when that
    video was opened with "Open with". The lookup now takes only a real ffmpeg.exe from an
    absolute PATH folder."""
    downloads, tools, scripts = tmp_path / "Downloads", tmp_path / "ffmpeg" / "bin", tmp_path / "scripts"
    for folder in (downloads, tools, scripts):
        folder.mkdir(parents=True)
    (downloads / "ffmpeg.exe").write_bytes(b"planted")
    (scripts / "ffmpeg.bat").write_text("planted", encoding="utf-8")
    (tools / "ffmpeg.exe").write_bytes(b"real")
    monkeypatch.chdir(downloads)
    sep = os.pathsep
    assert config.ffmpeg_on_windows_path(sep.join([".", "", str(scripts), str(tools)])) == str(tools / "ffmpeg.exe")
    assert config.ffmpeg_on_windows_path(sep.join([".", "Downloads", f'"{tools}"'])) == str(tools / "ffmpeg.exe")
    assert config.ffmpeg_on_windows_path(sep.join([".", str(scripts)])) is None


def test_open_with_leaves_the_folder_of_the_opened_file(tmp_path, monkeypatch):
    """Windows starts a program opened through "Open with" in the folder of the file (Downloads,
    say), where Windows also looks first for programs started by name ("explorer"). The player
    makes its file arguments absolute and works from its own folder; Explorer is started by its
    full path."""
    import main
    import platform_utils
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "lecture.mp4").write_bytes(b"")
    monkeypatch.chdir(downloads)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.setattr(config, "IS_WINDOWS", True)
    args = main.leave_document_folder(["main.py", "lecture.mp4", "--remove-shortcuts", "not-there.mp4"])
    assert args[0] == "main.py" and args[2:] == ["--remove-shortcuts", "not-there.mp4"]
    assert os.path.isabs(args[1]) and os.path.samefile(args[1], downloads / "lecture.mp4")
    assert os.path.samefile(Path.cwd(), Path(main.__file__).parent)
    assert os.environ["NoDefaultCurrentDirectoryInExePath"] == "1"
    monkeypatch.chdir(downloads)
    monkeypatch.setattr(config, "IS_WINDOWS", False)
    assert main.leave_document_folder(["main.py", "lecture.mp4"]) == ["main.py", "lecture.mp4"]
    assert os.path.samefile(Path.cwd(), downloads)          # Linux and macOS: unchanged

    started = []
    monkeypatch.setenv("SystemRoot", "C:\\Windows")
    monkeypatch.setattr(platform_utils.sys, "platform", "win32")
    monkeypatch.setattr(platform_utils.subprocess, "Popen", lambda cmd, *a, **k: started.append(cmd))
    assert platform_utils.reveal_in_file_manager(str(downloads / "lecture.mp4"))
    monkeypatch.setattr(platform_utils.sys, "platform", sys.platform)
    assert started[0][0] == os.path.join("C:\\Windows", "explorer.exe")


# --- Windows only: the real registry (a throw-away key) and real .lnk files --------------------

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows registry and shell links")


def _still_listed(folders, limit_s=5.0):
    """(files still listed in the folders, seconds waited for them to go; 0 = gone at once).
    Windows CI, 2026-12-06: right after remove_all() reported success, a folder was not empty,
    and the check did not say what was in it. One possible reason, not confirmed: "DeleteFile
    marks a file for deletion on close" (the Windows API documentation), so a shortcut that another
    program (a virus scanner, say) still holds open can stay listed for a moment. That clears
    within the wait; a shortcut that was never removed, or any other file, does not, and the
    test then names it."""
    def listed():
        return sorted(p for folder in folders.values() for p in folder.iterdir())

    start, left = time.monotonic(), listed()
    if not left:
        return [], 0.0
    while left and time.monotonic() - start < limit_s:
        time.sleep(0.05)
        left = listed()
    return left, time.monotonic() - start


@pytest.fixture
def real_windows(monkeypatch, tmp_path):
    import winreg
    root = rf"Software\StudyMediaPlayerTests\{uuid.uuid4().hex}"
    folders = {"start_menu": tmp_path / "Programs", "desktop": tmp_path / "Desktop"}
    for folder in folders.values():
        folder.mkdir()
    monkeypatch.setattr(wi, "_REG_PREFIX", root + "\\")
    monkeypatch.setattr(wi, "_shortcut_folder", lambda part: folders[part])
    monkeypatch.setattr(wi, "_notify_shell", lambda: None)   # the test keys are not associations
    try:
        yield root, folders
    finally:
        monkeypatch.setattr(wi, "_REG_PREFIX", "")
        wi._delete_tree(root)
        wi._delete_if_empty(r"Software\StudyMediaPlayerTests")
        with pytest.raises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, root)


@windows_only
def test_windows_real_registry_and_shortcuts(real_windows):
    import winreg
    root, folders = real_windows
    exe, main = wi.program()
    assert exe.name.lower() == "pythonw.exe" and exe.is_file()
    assert wi.add_all() == []

    for part in ("start_menu", "desktop"):
        lnk = folders[part] / "Study Media Player.lnk"
        fields = wi.read_shortcut(lnk)
        print(part, fields)
        assert Path(fields["target"]) == exe
        assert fields["arguments"] == f'"{main}"'
        assert Path(fields["icon"]) == wi.ICON_PATH
        assert fields["app_id"] == wi.APP_ID
        # Read independently through Windows Script Host
        script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SMP_LNK); "
                  "Write-Output $s.TargetPath; Write-Output $s.Arguments; Write-Output $s.IconLocation; "
                  "Write-Output $s.WorkingDirectory")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=60,
                             env={**os.environ, "SMP_LNK": str(lnk)}, encoding="utf-8")
        lines = out.stdout.strip().splitlines()
        print("WScript.Shell:", lines, out.stderr)
        assert Path(lines[0]) == exe and lines[1] == f'"{main}"'
        assert lines[2].lower() == f"{wi.ICON_PATH},0".lower()
        assert Path(lines[3]) == wi.PROJECT_DIR

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        rf"{root}\Software\Classes\StudyMediaPlayer.Media\shell\open\command") as key:
        assert winreg.QueryValueEx(key, "")[0] == f'"{exe}" "{main}" "%1"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\Software\Classes\.mkv\OpenWithProgids") as key:
        assert winreg.QueryValueEx(key, wi.PROG_ID)[1] == winreg.REG_NONE   # data: empty
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\{wi.UNINSTALL}") as key:
        assert winreg.QueryValueEx(key, "NoModify") == (1, winreg.REG_DWORD)
    assert wi.status() == {"start_menu": True, "desktop": True, "open_with": True, "folder": wi.PROJECT_DIR}

    assert wi.remove_all() == []
    left, waited = _still_listed(folders)
    if left:
        what = {str(p): wi.read_shortcut(p) for p in left}     # {} = could not be read
        pytest.fail(f"still there {waited:.1f} s after removing: {what}; status {wi.status()}")
    if waited:
        warnings.warn(f"the removed shortcuts were still listed for {waited:.2f} s")
    assert wi.status() == {"start_menu": False, "desktop": False, "open_with": False, "folder": None}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as key:
        assert winreg.QueryInfoKey(key)[1] == 0          # no values left at the top


@windows_only
def test_windows_known_folders_and_process_identity():
    import ctypes
    for part in ("start_menu", "desktop"):
        folder = wi.known_folder(part)
        print(part, folder)
        assert folder.is_absolute() and folder.is_dir()
    assert wi.known_folder("start_menu").name == "Programs"
    wi.set_process_app_id()
    out = ctypes.c_wchar_p()
    shell32 = ctypes.windll.shell32
    shell32.GetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.POINTER(ctypes.c_wchar_p)]
    assert shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(out)) == 0
    assert out.value == wi.APP_ID
    ctypes.windll.ole32.CoTaskMemFree(out)
