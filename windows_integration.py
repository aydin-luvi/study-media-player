"""Windows: the player in the Start menu, on the desktop, in "Open with" and in Settings > Apps.

Everything is per user: HKEY_CURRENT_USER and the user's own Start menu and desktop folders. No
administrator rights, nothing outside the user's account, and nothing is made the default player:
Windows lets only the user choose that ("Open with" > "Always", or Settings > Apps > Default apps,
where the player is listed once "Open with" is on).

Parts (each can be switched on and off; `apply()`):
  start_menu  a shortcut "Study Media Player" in the Start menu (searchable, pinnable)
  desktop     the same shortcut on the desktop
  open_with   the player in "Open with" for video and audio files (config.SUPPORTED_EXTENSIONS),
              "Open in Study Media Player" for folders (a course), and the player's page in
              Settings > Apps > Default apps
While any part is on, Settings > Apps lists the player; its Uninstall runs `main.py --uninstall`,
which removes these parts again (the program folder and the study library stay).

The shortcuts start `pythonw.exe main.py` of the folder this file is in (no console window) and
carry the owl icon and the AppUserModelID that `set_process_app_id()` gives the running player,
so Windows groups its windows with a pinned shortcut. A shortcut is only replaced or removed when
it carries that ID (it is ours). Standard library only; importing this module does nothing, and it
imports on every system (the tests replace `winreg` and the shortcut functions elsewhere).
"""
import ctypes
import os
import sys
import uuid
from pathlib import Path

import config

APP_NAME = config.APP_NAME
APP_ID = "StudyMediaPlayer.Player"                   # AppUserModelID of the process and shortcuts
PROG_ID = "StudyMediaPlayer.Media"
FOLDER_VERB = "StudyMediaPlayer"                     # Directory\shell\<verb>
SHORTCUT_NAME = APP_NAME + ".lnk"
DESCRIPTION = "Course-first video and audio player with timestamped notes"

CLASSES = r"Software\Classes"
CAPABILITIES = r"Software\StudyMediaPlayer\Capabilities"
REGISTERED_APPS = r"Software\RegisteredApplications"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\StudyMediaPlayer"
PARTS = ("start_menu", "desktop", "open_with")

PROJECT_DIR = Path(__file__).resolve().parent
ICON_PATH = PROJECT_DIR / "assets" / "app_icon.ico"

# Only Windows has these places; the tests switch it on elsewhere, with a stand-in registry
ENABLED = config.IS_WINDOWS
# Tests on Windows put every key under a throw-away key of their own (HKCU\<prefix>Software\...)
_REG_PREFIX = ""

# Known folders (KNOWNFOLDERID): the desktop may be moved into a cloud folder, so it is asked for, not
# assumed to be %USERPROFILE%\Desktop
_FOLDER_IDS = {
    "start_menu": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}",   # FOLDERID_Programs
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",      # FOLDERID_Desktop
}


class IntegrationError(Exception):
    """A part could not be added or removed; the message says which and why, for the user."""


# --- what is started ----------------------------------------------------------------------------

def program() -> tuple:
    """(pythonw.exe, main.py): the Python of the running player without a console window (the
    .venv's when started by start-windows.bat) and this folder's main.py."""
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    if windowless.is_file():
        exe = windowless
    return exe, PROJECT_DIR / "main.py"


def command_line(*extra: str) -> str:
    """The command Windows runs. Windows paths cannot contain '"', so quoting each part is safe."""
    exe, main = program()
    return " ".join([f'"{exe}"', f'"{main}"', *extra])


def _icon_value() -> str:
    return f'"{ICON_PATH}",0'


# --- registry helpers -------------------------------------------------------------------------

def _winreg():
    import winreg
    return winreg


def _key(path: str) -> str:
    return _REG_PREFIX + path


def _set(path: str, name: str, value, kind=None):
    reg = _winreg()
    kind = reg.REG_SZ if kind is None else kind
    with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, _key(path), 0, reg.KEY_WRITE) as key:
        reg.SetValueEx(key, name, 0, kind, value)


def _get(path: str, name: str = ""):
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, _key(path)) as key:
            return reg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def _delete_value(path: str, name: str):
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, _key(path), 0, reg.KEY_SET_VALUE) as key:
            reg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def _delete_tree(path: str):
    """Deletes a key with everything below it (winreg.DeleteKey only takes keys without subkeys)."""
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, _key(path)) as key:
            children = []
            while True:
                try:
                    children.append(reg.EnumKey(key, len(children)))
                except OSError:
                    break
    except FileNotFoundError:
        return
    for child in children:
        _delete_tree(path + "\\" + child)
    try:
        reg.DeleteKey(reg.HKEY_CURRENT_USER, _key(path))
    except FileNotFoundError:
        pass


def _delete_if_empty(path: str):
    """Removes a key this module created (e.g. HKCU\\...\\.mkv\\OpenWithProgids) once nothing else
    is in it. Keys that hold anything of another program stay."""
    reg = _winreg()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, _key(path)) as key:
            subkeys, values, _ = reg.QueryInfoKey(key)
        if subkeys == 0 and values == 0:
            reg.DeleteKey(reg.HKEY_CURRENT_USER, _key(path))
    except OSError:
        pass


def _notify_shell():
    """Tells Explorer that file associations changed (SHCNE_ASSOCCHANGED), so "Open with" and
    the file icons update without a restart."""
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except (AttributeError, OSError):
        pass


# --- Windows shell (COM) ----------------------------------------------------------------------

def set_process_app_id():
    """Gives the running player its own taskbar identity (instead of "Python"), the one its
    shortcuts carry: pinning the window then pins the shortcut with the owl. Call before the first
    window is shown."""
    if not config.IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
    except (AttributeError, OSError):
        pass


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_uint32)]


class _PROPVARIANT(ctypes.Structure):
    """16 bytes on 32-bit, 24 on 64-bit Windows: type, 3 reserved words, an 8/16-byte union."""
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("value", ctypes.c_void_p), ("pad", ctypes.c_void_p)]


def _guid(text: str) -> _GUID:
    u = uuid.UUID(text)
    return _GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


def known_folder(part: str) -> Path:
    """The user's Start menu programs folder or desktop (SHGetKnownFolderPath)."""
    path_ptr = ctypes.c_void_p()
    folder_id = _guid(_FOLDER_IDS[part])
    shell32 = ctypes.windll.shell32
    shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_void_p)]
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    hr = shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr))
    try:
        if hr != 0 or not path_ptr.value:
            raise IntegrationError(f"Windows did not name the {part.replace('_', ' ')} folder "
                                   f"(error 0x{hr & 0xFFFFFFFF:08X}).")
        return Path(ctypes.wstring_at(path_ptr.value))
    finally:
        if path_ptr.value:
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)


def _shortcut_folder(part: str) -> Path:
    return known_folder(part)


class _Com:
    """Minimal COM through ctypes: an IShellLinkW with its IPropertyStore and IPersistFile
    (ShObjIdl.h / PropSys.h vtable order). Used with `with`: initialises COM on this thread if
    needed and releases every interface."""

    CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
    IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
    IID_IPersistFile = "{0000010B-0000-0000-C000-000000000046}"
    IID_IPropertyStore = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
    PKEY_AppUserModel_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)
    VT_LPWSTR = 31

    def __enter__(self):
        self.ctypes = ctypes
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.restype = ctypes.c_long
        hr = ole32.CoInitializeEx(None, 0x2)            # COINIT_APARTMENTTHREADED
        self._uninit = hr in (0, 1)                     # S_OK, S_FALSE; else already set up (MTA)
        self._held = []
        link = ctypes.c_void_p()
        ole32.CoCreateInstance.restype = ctypes.c_long
        hr = ole32.CoCreateInstance(ctypes.byref(_guid(self.CLSID_ShellLink)), None, 1,
                                    ctypes.byref(_guid(self.IID_IShellLinkW)), ctypes.byref(link))
        if hr != 0:
            self.__exit__(None, None, None)
            raise IntegrationError(f"Windows could not make a shortcut (error 0x{hr & 0xFFFFFFFF:08X}).")
        self._held.append(link)
        self.link = link
        try:
            self.store = self._query(self.IID_IPropertyStore)
            self.file = self._query(self.IID_IPersistFile)
        except OSError:
            self.__exit__(None, None, None)      # __exit__ does not run when __enter__ fails
            raise
        return self

    def __exit__(self, *_exc):
        for ptr in reversed(self._held):
            self.call(ptr, 2, [], restype=self.ctypes.c_ulong)          # IUnknown::Release
        self._held = []
        if self._uninit:
            self.ctypes.windll.ole32.CoUninitialize()

    def call(self, ptr, index, argtypes, *args, restype=None):
        """Calls method `index` of the interface `ptr`; a failing HRESULT raises OSError."""
        ctypes = self.ctypes
        vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        proto = ctypes.WINFUNCTYPE(restype or ctypes.HRESULT, ctypes.c_void_p, *argtypes)
        return proto(vtable[index])(ptr, *args)

    def _query(self, iid):
        ctypes = self.ctypes
        out = ctypes.c_void_p()
        self.call(self.link, 0, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                  ctypes.byref(_guid(iid)), ctypes.byref(out))
        self._held.append(out)
        return out

    def _propkey(self):
        return _PROPERTYKEY(_guid(self.PKEY_AppUserModel_ID[0]), self.PKEY_AppUserModel_ID[1])

    # IShellLinkW: 7 SetDescription, 9 SetWorkingDirectory, 10 GetArguments, 11 SetArguments,
    # 16 GetIconLocation, 17 SetIconLocation, 20 SetPath, 3 GetPath
    def write(self, path: Path, target: Path, arguments: str, workdir: Path, icon: Path,
              description: str, app_id: str):
        ctypes = self.ctypes
        w = ctypes.c_wchar_p
        self.call(self.link, 20, [w], str(target))
        self.call(self.link, 11, [w], arguments)
        self.call(self.link, 9, [w], str(workdir))
        self.call(self.link, 7, [w], description)
        self.call(self.link, 17, [w, ctypes.c_int], str(icon), 0)
        key, value = self._propkey(), _PROPVARIANT()
        text = ctypes.create_unicode_buffer(app_id)
        value.vt = self.VT_LPWSTR
        value.value = ctypes.cast(text, ctypes.c_void_p).value
        self.call(self.store, 6, [ctypes.c_void_p, ctypes.c_void_p],          # SetValue (copies)
                  ctypes.byref(key), ctypes.byref(value))
        self.call(self.store, 7, [])                                          # Commit
        self.call(self.file, 6, [w, ctypes.c_int], str(path), 1)              # IPersistFile::Save

    def read(self, path: Path) -> dict:
        ctypes = self.ctypes
        self.call(self.file, 5, [ctypes.c_wchar_p, ctypes.c_uint32], str(path), 0)   # Load, STGM_READ
        buf = ctypes.create_unicode_buffer(32768)
        self.call(self.link, 3, [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32],
                  buf, len(buf), None, 0x4)                                 # SLGP_RAWPATH
        target = buf.value
        self.call(self.link, 10, [ctypes.c_wchar_p, ctypes.c_int], buf, len(buf))
        arguments = buf.value
        index = ctypes.c_int()
        self.call(self.link, 16, [ctypes.c_wchar_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)],
                  buf, len(buf), ctypes.byref(index))
        icon = buf.value
        key, value = self._propkey(), _PROPVARIANT()
        self.call(self.store, 5, [ctypes.c_void_p, ctypes.c_void_p], ctypes.byref(key), ctypes.byref(value))
        app_id = ""
        if value.vt == self.VT_LPWSTR and value.value:
            app_id = ctypes.wstring_at(value.value)
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))
        return {"target": target, "arguments": arguments, "icon": icon, "app_id": app_id}


def _write_shortcut(path: Path, **fields):
    with _Com() as com:
        com.write(path, **fields)


def read_shortcut(path: Path) -> dict:
    """{"target", "arguments", "icon", "app_id"} of a .lnk file; {} when it cannot be read."""
    try:
        with _Com() as com:
            return com.read(path)
    except (OSError, IntegrationError):
        return {}


# --- the parts ----------------------------------------------------------------------------------

def _shortcut_path(part: str) -> Path:
    return _shortcut_folder(part) / SHORTCUT_NAME


def _has_shortcut(part: str) -> bool:
    try:
        path = _shortcut_path(part)
    except IntegrationError:
        return False
    return path.is_file() and read_shortcut(path).get("app_id") == APP_ID


def _add_shortcut(part: str):
    path = _shortcut_path(part)
    if path.exists() and read_shortcut(path).get("app_id") != APP_ID:
        raise IntegrationError(f'There is already a "{SHORTCUT_NAME[:-4]}" shortcut in {path.parent} '
                               "that this player did not make; it was left as it is.")
    exe, main = program()
    path.parent.mkdir(parents=True, exist_ok=True)     # the Programs folder always exists; harmless
    try:
        _write_shortcut(path, target=exe, arguments=f'"{main}"', workdir=PROJECT_DIR,
                        icon=ICON_PATH, description=DESCRIPTION, app_id=APP_ID)
    except OSError as e:
        raise IntegrationError(f"The shortcut {path} could not be written: {e}") from e


def _remove_shortcut(part: str):
    try:
        path = _shortcut_path(part)
    except IntegrationError:
        return
    if path.is_file() and read_shortcut(path).get("app_id") == APP_ID:
        try:
            path.unlink()
        except OSError as e:
            raise IntegrationError(f"The shortcut {path} could not be removed: {e}") from e


def _has_open_with() -> bool:
    return bool(_get(rf"{CLASSES}\{PROG_ID}\shell\open\command"))


def _add_open_with():
    reg = _winreg()
    prog = rf"{CLASSES}\{PROG_ID}"
    _set(prog, "", "Video or audio file")
    _set(prog + r"\DefaultIcon", "", _icon_value())
    _set(prog + r"\shell", "", "open")
    _set(prog + r"\shell\open", "FriendlyAppName", APP_NAME)
    _set(prog + r"\shell\open\command", "", command_line('"%1"'))
    # Name, icon and taskbar identity Windows shows in "Open with" and Default apps
    _set(prog + r"\Application", "ApplicationName", APP_NAME)
    _set(prog + r"\Application", "ApplicationDescription", DESCRIPTION)
    _set(prog + r"\Application", "ApplicationIcon", _icon_value())
    _set(prog + r"\Application", "AppUserModelID", APP_ID)
    for ext in sorted(config.SUPPORTED_EXTENSIONS):
        _set(rf"{CLASSES}\{ext}\OpenWithProgids", PROG_ID, b"", reg.REG_NONE)
        _set(CAPABILITIES + r"\FileAssociations", ext, PROG_ID)
    _set(CAPABILITIES, "ApplicationName", APP_NAME)
    _set(CAPABILITIES, "ApplicationDescription", DESCRIPTION)
    _set(CAPABILITIES, "ApplicationIcon", _icon_value())
    _set(REGISTERED_APPS, APP_NAME, CAPABILITIES)
    # A course is a folder: "Open in Study Media Player" in a folder's right-click menu
    verb = rf"{CLASSES}\Directory\shell\{FOLDER_VERB}"
    _set(verb, "", "Open in " + APP_NAME)
    _set(verb, "Icon", _icon_value())
    _set(verb + r"\command", "", command_line('"%V"'))


def _remove_open_with():
    for ext in sorted(config.SUPPORTED_EXTENSIONS):
        _delete_value(rf"{CLASSES}\{ext}\OpenWithProgids", PROG_ID)
        _delete_if_empty(rf"{CLASSES}\{ext}\OpenWithProgids")
        _delete_if_empty(rf"{CLASSES}\{ext}")
    _delete_value(REGISTERED_APPS, APP_NAME)
    _delete_tree(CAPABILITIES)
    _delete_if_empty(CAPABILITIES.rsplit("\\", 1)[0])    # Software\StudyMediaPlayer, if now empty
    _delete_tree(rf"{CLASSES}\Directory\shell\{FOLDER_VERB}")
    _delete_tree(rf"{CLASSES}\{PROG_ID}")


def _write_uninstall_entry():
    reg = _winreg()
    _set(UNINSTALL, "DisplayName", APP_NAME)
    _set(UNINSTALL, "DisplayIcon", str(ICON_PATH))
    _set(UNINSTALL, "DisplayVersion", config.APP_VERSION)
    _set(UNINSTALL, "InstallLocation", str(PROJECT_DIR))
    _set(UNINSTALL, "UninstallString", command_line("--uninstall"))
    _set(UNINSTALL, "NoModify", 1, reg.REG_DWORD)
    _set(UNINSTALL, "NoRepair", 1, reg.REG_DWORD)


# --- public -----------------------------------------------------------------------------------

def status() -> dict:
    """Which parts are on, and the program folder they start ("folder"; None when none is on)."""
    if not ENABLED:
        return {"start_menu": False, "desktop": False, "open_with": False, "folder": None}
    state = {"start_menu": _has_shortcut("start_menu"), "desktop": _has_shortcut("desktop"),
             "open_with": _has_open_with()}
    folder = _get(UNINSTALL, "InstallLocation")
    state["folder"] = Path(folder) if folder else None
    return state


def apply(start_menu: bool, desktop: bool, open_with: bool) -> list:
    """Switches each part on or off (on = written again for this folder). Returns the problems as
    messages for the user (empty: everything done); one failing part does not stop the others."""
    if not ENABLED:
        return ["Start menu, desktop and \"Open with\" entries are made on Windows only."]
    wanted = {"start_menu": start_menu, "desktop": desktop, "open_with": open_with}
    problems = []
    for part in ("start_menu", "desktop"):
        try:
            (_add_shortcut if wanted[part] else _remove_shortcut)(part)
        except IntegrationError as e:
            problems.append(str(e))
    try:
        (_add_open_with if open_with else _remove_open_with)()
    except OSError as e:
        problems.append(f'"Open with" could not be {"set up" if open_with else "removed"}: {e}')
    now = status()
    try:
        if any(now[p] for p in PARTS):
            _write_uninstall_entry()
        else:
            _delete_tree(UNINSTALL)
    except OSError as e:
        problems.append(f"The entry in Settings > Apps could not be updated: {e}")
    _notify_shell()
    return problems


def add_all() -> list:
    return apply(True, True, True)


def remove_all() -> list:
    return apply(False, False, False)


def repair_if_moved() -> bool:
    """At start: when the parts that are on start a program folder that no longer exists (the
    folder was moved or renamed), they are pointed at this copy. A second copy that still exists
    is left alone. Returns True when something was rewritten."""
    if not ENABLED:
        return False
    folder = _get(UNINSTALL, "InstallLocation")
    if not folder or Path(folder) == PROJECT_DIR or (Path(folder) / "main.py").is_file():
        return False
    state = {"open_with": _has_open_with()}
    for part in ("start_menu", "desktop"):
        # The old shortcut cannot be read back as "ours" by its target (it is gone), only by its ID
        try:
            path = _shortcut_path(part)
            state[part] = path.is_file() and read_shortcut(path).get("app_id") == APP_ID
        except IntegrationError:
            state[part] = False
    apply(state["start_menu"], state["desktop"], state["open_with"])
    return True


def default_apps_uri() -> str:
    """Settings > Apps > Default apps, on the player's page where Windows supports it
    (Windows 11 22H2 and later; older versions open the Default apps page)."""
    from urllib.parse import quote
    return "ms-settings:defaultapps?registeredAppUser=" + quote(APP_NAME)


def open_default_apps() -> bool:
    try:
        os.startfile(default_apps_uri())     # noqa: only exists on Windows
        return True
    except (AttributeError, OSError):
        try:
            os.startfile("ms-settings:defaultapps")
            return True
        except (AttributeError, OSError):
            return False
