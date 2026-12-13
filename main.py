import os
import sys
import signal
import datetime
import traceback

import config
from i18n import tr, tr_later

LINUX_INSTALL_HINT = (
    "Install the required Ubuntu packages, then start the player again:\n\n"
    "    sudo apt install vlc python3-vlc python3-pyqt6 qt6-wayland ffmpeg libxcb-cursor0"
)
WINDOWS_VLC_HINT = tr_later(
    "Install VLC media player from https://www.videolan.org (the normal 64-bit version), then start "
    "the player again."
)
MACOS_VLC_HINT = tr_later(
    "Install VLC media player from https://www.videolan.org and drag VLC into the Applications "
    "folder, then start the player again. On a Mac with an Apple chip (M1, M2, ...), use the "
    "download for Apple Silicon or the Universal one."
)


def vlc_install_hint() -> str:
    """For the error window (in the player's language); the Linux one is also printed before Qt
    exists, so its command stays as it is and only the sentence is translated."""
    if config.IS_LINUX:
        return (tr("Install the required Ubuntu packages, then start the player again:") + "\n\n"
                "    sudo apt install vlc python3-vlc python3-pyqt6 qt6-wayland ffmpeg libxcb-cursor0")
    return tr(MACOS_VLC_HINT if config.IS_MACOS else WINDOWS_VLC_HINT)


def configure_linux_display():
    """Chooses the Qt display backend on Linux.

    Wayland sessions get native Wayland: Qt then renders at the exact display scale. Through
    XWayland, GNOME renders X11 windows at a whole-number scale and resamples them, which blurs
    text and images at 125 % / 150 % / 175 %. LibVLC 3 cannot embed into a Wayland surface, so
    there the video frames are painted by Qt (vlc_player.VideoFrameSink).
    STUDY_PLAYER_X11=1 restores the XWayland mode (LibVLC's own window, hardware decoding).
    """
    if not config.IS_LINUX:
        return
    if os.environ.get("QT_QPA_PLATFORM"):
        return  # explicit user/test choice wins
    if os.environ.get("STUDY_PLAYER_X11") == "1" and os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    elif os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
        os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"   # falls back to XWayland if qt6-wayland is missing
    elif os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"


def log_line(message: str):
    try:
        with open(config.LOG_PATH, "a", encoding="utf-8") as lf:
            lf.write(f"[{datetime.datetime.now()}] {message}\n")
    except OSError:
        pass


def _crash_logger(exctype, value, tb):
    log_line("CRASH/ERROR:\n" + "".join(traceback.format_exception(exctype, value, tb)))
    sys.__excepthook__(exctype, value, tb)
    tell_the_user_about(exctype, value)


_errors_shown = set()
_error_box = []                 # the message on screen (at most one)


def tell_the_user_about(exctype, value):
    """An error nobody expected, while the window runs: says so in a message. It used to go to
    the log only, so the action simply did nothing (an export into a folder that cannot be
    written: the save dialog closed, nothing else happened). One message at a time, and the same
    error only once, so an error that repeats (in painting, say) cannot flood the screen."""
    if issubclass(exctype, (KeyboardInterrupt, SystemExit)):
        return
    try:
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is None or not isinstance(QApplication.instance(), QApplication):
        return
    error = f"{exctype.__name__}: {value}".strip()
    if error in _errors_shown or _error_box:
        return
    _errors_shown.add(error)
    QTimer.singleShot(0, lambda: _show_error(error))


def _show_error(error: str):
    try:
        from PyQt6.QtCore import Qt
        from ui.custom_dialogs import DarkMessageBox
        box = DarkMessageBox(
            None, tr("Something Went Wrong"),
            tr("The player ran into an error, so what you just did may not have been done:\n\n"
               "{error}\n\nThe details are in the log file:\n{log}").format(error=error,
                                                                         log=config.LOG_PATH),
            icon_type="warning")
        box.setModal(False)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        _error_box.append(box)
        box.destroyed.connect(lambda *_: _error_box.clear())
        box.show()
    except Exception:
        _error_box.clear()          # never an error about the error message


def _fatal(title: str, text: str):
    """Shows a blocking error dialog (falls back to stderr when no GUI is possible)."""
    print(f"[{title}] {text}", file=sys.stderr)
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, title, text)
    except Exception:
        pass
    sys.exit(1)


def install_font_substitutions():
    """Maps the Windows font names used throughout the UI to installed Linux/macOS fonts."""
    if config.IS_WINDOWS:
        return
    from PyQt6.QtGui import QFont
    for family, substitutes in config.FONT_SUBSTITUTIONS.items():
        QFont.insertSubstitutions(family, substitutes)


def install_signal_handlers(app, window):
    """Lets Ctrl+C / SIGTERM / SIGHUP close the window normally (progress is saved in closeEvent).

    Python only runs signal handlers between bytecodes, so a cheap timer keeps the
    interpreter ticking while Qt's event loop is idle.
    """
    from PyQt6.QtCore import QTimer

    def _close_and_quit():
        window.close()
        app.quit()

    def _request_quit(signum, _frame):
        # This runs between two Python bytecodes - typically inside an event filter while Qt is
        # still delivering some event. Closing the window there tears widgets down under Qt's
        # feet (segfault), so the close is only scheduled for the next event-loop iteration.
        log_line(f"Received signal {signum}, closing.")
        QTimer.singleShot(0, _close_and_quit)

    signal.signal(signal.SIGINT, _request_quit)
    signal.signal(signal.SIGTERM, _request_quit)
    if hasattr(signal, "SIGHUP"):   # the terminal that started the player was closed
        signal.signal(signal.SIGHUP, _request_quit)
    ticker = QTimer(app)
    ticker.timeout.connect(lambda: None)
    ticker.start(250)
    return ticker


def hand_over_to_running_copy(guard, activation_token: str):
    """Called when another copy holds the data folder: passes it our files and exits."""
    paths = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]
    if config.IS_WINDOWS:
        # This launch came from a click (Open with, a shortcut), so Windows lets it bring a window
        # to the front; the running copy is given that permission, or its window would only blink
        # in the taskbar
        try:
            import ctypes
            pid = int(guard.owner_pid() or 0)
            if pid > 0:     # unknown: no permission at all (-1 would hand it to any program)
                ctypes.windll.user32.AllowSetForegroundWindow(pid)
        except (AttributeError, OSError, TypeError, ValueError):
            pass
    if guard.hand_over(paths, activation_token):
        log_line(f"Already running (process {guard.owner_pid()}); handed over {len(paths)} path(s).")
        sys.exit(0)
    _fatal(tr("Already Running"),
           tr("Your study library is in use by another program (process {owner_pid}): an open Study "
              "Media Player window that did not respond, or a running library import.\n\nWait for the "
              "import to finish, or close the frozen window (or log out and back in), then start the "
              "player again. Two copies at once would overwrite each other's notes and progress.").format(
               owner_pid=guard.owner_pid()))


def run_checks() -> int:
    """`main.py --check`: prints whether everything the player needs is there (no window opens).
    Exit code 0 = ready to start."""
    import platform
    ok = True

    def line(label, value, good=True):
        nonlocal ok
        ok = ok and good
        print(f"  {'OK ' if good else 'MISSING'}  {label}: {value}")

    print(f"Study Media Player {config.APP_VERSION} - checking this computer")
    line("Python", f"{platform.python_version()} ({sys.executable})", sys.version_info >= (3, 10))
    line("System", f"{platform.system()} {platform.release()} ({platform.machine()})")
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        line("PyQt6 (window toolkit)", f"PyQt6 {PYQT_VERSION_STR}, Qt {QT_VERSION_STR}")
    except ImportError as e:
        line("PyQt6 (window toolkit)", f"not installed ({e})", False)
    try:
        import vlc
        version = vlc.libvlc_get_version().decode("utf-8", "replace") if getattr(vlc, "dll", None) else ""
        line("python-vlc", getattr(vlc, "__version__", "?"))
        line("VLC engine (libvlc)", version or "not found - " + vlc_install_hint(), bool(version))
    except Exception as e:   # python-vlc raises OSError/NotImplementedError without a VLC install
        line("VLC engine (libvlc)", f"not found ({e}). " + vlc_install_hint(), False)
    FFMPEG_EXE = config.find_ffmpeg()
    print(f"  {'OK ' if FFMPEG_EXE else 'note'}  ffmpeg (lesson thumbnails): "
          f"{FFMPEG_EXE or 'not found - lessons get plain placeholder pictures'}")
    location = config.LOCATION
    state = {"ok": "in use" if (location.root / "data" / "study_player.db").is_file() else "ready",
             "override": "set by STUDY_PLAYER_DATA_DIR",
             "first_run": "not created yet - the player asks where to keep it at the first start",
             "missing": f"NOT AVAILABLE ({location.problem})"}[location.state]
    print(f"  ...  Library folder: {location.root}  [{state}]")
    if location.move_to:
        print(f"  ...  A move to {location.move_to} is waiting for the next start")
    print(f"  ...  Standard folder: {config.STANDARD_ROOT}")
    print("Ready to start." if ok else "Something is missing - see above.")
    return 0 if ok else 1


SHORTCUT_COMMANDS = ("--add-shortcuts", "--remove-shortcuts")


def run_shortcut_command(command: str) -> int:
    """`main.py --add-shortcuts` / `--remove-shortcuts`, run by the start files in their window.
    Windows: the Start menu and desktop shortcuts and "Open with" (windows_integration.py).
    macOS: the app in the user's Applications folder (macos_integration.py)."""
    import macos_integration
    import windows_integration
    adding = command == "--add-shortcuts"
    if macos_integration.ENABLED:
        return _run_mac_app_command(adding)
    if not windows_integration.ENABLED:
        print("Shortcuts and \"Open with\" are set up this way on Windows and macOS only. Linux: "
              "tools/install_desktop_entry.sh", file=sys.stderr)
        return 1
    problems = windows_integration.add_all() if adding else windows_integration.remove_all()
    for problem in problems:
        print("  Note: " + problem)
    if adding:
        print("Study Media Player is now in the Start menu, on the desktop and in \"Open with\" for "
              "video and audio files.\nTo make it the player for all videos: right-click a video, "
              "Open with, Choose another app, Study Media Player, Always.")
    else:
        print("The Start menu and desktop shortcuts and the \"Open with\" entries were removed. "
              "Your study library was not touched.")
    return 1 if problems else 0


def _run_mac_app_command(adding: bool) -> int:
    import macos_integration
    problems = macos_integration.apply(adding)
    for problem in problems:
        print("  Note: " + problem)
    if problems:
        return 1
    if adding:
        print(f"Study Media Player is now an app in your Applications folder "
              f"({macos_integration.app_path().parent}).\n"
              "Find it with Spotlight (Command-Space, type Study) or in Launchpad. To keep it in the "
              "Dock, drag it from the Finder window that opens now to the Dock.\n"
              "Open a video with it: right-click the video in Finder, Open With, Study Media "
              "Player. A course folder: drop it on the app's icon.")
        macos_integration.reveal_app()
    else:
        print("The app was removed from your Applications folder. Your study library was not "
              "touched.")
    return 0


def run_uninstall() -> int:
    """`main.py --uninstall`: what Uninstall in Settings > Apps runs (windows_integration.py).
    Removes the shortcuts and "Open with", never the program folder or the study library."""
    from PyQt6.QtWidgets import QApplication, QMessageBox
    import windows_integration
    from ui.custom_dialogs import DarkMessageBox, app_icon
    from platform_utils import reveal_in_file_manager
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setWindowIcon(app_icon())
    import i18n
    i18n.set_language()                  # the computer's language (it asked in English before)
    i18n.install_qt_translations(app)
    answer = DarkMessageBox.question(
        None, tr("Uninstall Study Media Player"),
        tr("Remove Study Media Player from the Start menu, the desktop, \"Open with\" and the list of "
           "apps?\n\nYour study library (courses, progress, notes, slides and backups) is kept, in:\n"
           "{LIBRARY_ROOT}\n\nThe program folder is not deleted; you can delete it yourself "
           "afterwards:\n{PROJECT_DIR}").format(LIBRARY_ROOT=config.LIBRARY_ROOT,
                                                PROJECT_DIR=windows_integration.PROJECT_DIR))
    if answer != QMessageBox.StandardButton.Yes:
        return 0
    problems = windows_integration.remove_all()
    if problems:
        DarkMessageBox.warning(None, tr("Uninstall Study Media Player"),
                               tr("Some parts could not be removed:") + "\n\n" + "\n\n".join(problems))
        return 1
    DarkMessageBox.information(
        None, tr("Uninstall Study Media Player"),
        tr("Study Media Player was removed from the Start menu, the desktop, \"Open with\" and the "
           "list of apps.\n\nThe program folder is shown next: delete it to remove the program "
           "completely (close the player first if it is open). Your study library stays where it is."))
    reveal_in_file_manager(str(windows_integration.PROJECT_DIR))
    return 0


def leave_document_folder(argv: list) -> list:
    """Windows: works from the program's own folder. A file opened with "Open with" starts the
    player in that file's folder (Downloads, say), and Windows looks for a program started by
    name in the current folder before its own folders: an ffmpeg.exe or explorer.exe placed next
    to a downloaded video would run in place of the real one. File arguments become absolute
    first, so they still name the same files. Returns the new argument list."""
    if not config.IS_WINDOWS:
        return list(argv)
    args = [argv[0]] + [os.path.abspath(a) if os.path.exists(a) else a for a in argv[1:]]
    try:
        os.chdir(os.path.dirname(os.path.abspath(__file__)))
    except OSError:
        pass
    # Python 3.12+ (shutil.which) and Windows' own lookup skip the current folder with this set
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    return args


def _show_startup_error(text: str):
    """pythonw.exe (the Start menu shortcut) has no console: a message box says what is wrong."""
    print(text, file=sys.stderr)
    if config.IS_WINDOWS and (sys.stderr is None or getattr(sys.stderr, "closed", False)):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, config.APP_NAME, 0x10)   # MB_ICONERROR
        except (AttributeError, OSError):
            pass


def main():
    sys.argv[:] = leave_document_folder(sys.argv)
    if "--check" in sys.argv[1:]:
        sys.exit(run_checks())
    for command in SHORTCUT_COMMANDS:
        if command in sys.argv[1:]:
            sys.exit(run_shortcut_command(command))
    configure_linux_display()
    sys.excepthook = _crash_logger
    # Read before Qt starts: the desktop's permission for our window to take the focus
    activation_token = os.environ.get("XDG_ACTIVATION_TOKEN", "")

    try:
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtCore import Qt
    except ImportError:
        _show_startup_error("PyQt6 is not installed.\n" + (LINUX_INSTALL_HINT if config.IS_LINUX else
                            "Start the player with start-windows.bat (Windows) or start-macos.command "
                            "(Mac): they install what is missing."))
        sys.exit(1)

    if "--uninstall" in sys.argv[1:]:
        sys.exit(run_uninstall())
    # The player's own taskbar identity (not "Python"), the one its Start menu shortcut carries
    import windows_integration
    windows_integration.set_process_app_id()

    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    # The computer's language until the library is open (the first-start and library-folder
    # windows come before it); then the one chosen in Settings, before any other window exists
    import i18n
    i18n.set_language()
    i18n.install_qt_translations(app)
    app.setApplicationName("Study Media Player")
    app.setOrganizationName("StudyMediaPlayer")
    app.setDesktopFileName("study-media-player")  # matches the installed .desktop entry
    from ui.custom_dialogs import app_icon
    app.setWindowIcon(app_icon())
    install_font_substitutions()

    # Where the library is: asked at the first start, when the chosen folder is not reachable,
    # and a move requested in Settings happens here - all before anything opens the database
    from ui.library_setup import prepare_library
    library_root = prepare_library()
    if library_root is None:
        sys.exit(0)
    config.set_library_root(library_root)

    # One copy per library folder (single_instance.py); a later launch hands over its files
    from single_instance import InstanceGuard
    guard = InstanceGuard(config.LIBRARY_ROOT)
    if not guard.acquire():
        hand_over_to_running_copy(guard, activation_token)

    # LibVLC must be present before any UI is built
    try:
        from vlc_player import libvlc_available
    except Exception as e:  # python-vlc missing, or it found no VLC installation
        _fatal(tr("VLC Not Found"), tr("The VLC playback engine could not be loaded ({error}).").format(
               error=f"{type(e).__name__}: {e}") + "\n\n" + vlc_install_hint())
    if not libvlc_available():
        _fatal(tr("VLC Not Found"), tr("LibVLC (the VLC playback engine) was not found on this computer.")
               + "\n\n" + vlc_install_hint())

    # Integrity check, rolling backup, schema & data migrations
    import database
    try:
        db_status = database.initialize()
    except Exception as e:
        _fatal(tr("Database Error"), tr("The study database could not be opened:\n{e}\n\nBackups are in:\n"
                                    "{BACKUP_DIR}").format(e=e, BACKUP_DIR=database.BACKUP_DIR))

    i18n.set_language(database.get_setting(i18n.SETTING, ""))
    i18n.install_qt_translations(app)

    log_line(f"Launched python={sys.executable}, platform={app.platformName()}, "
             f"DB={config.DB_PATH}, playlists={len(database.get_all_playlists())}")

    from ui.main_window import MainWindow
    from ui.custom_dialogs import apply_dark_title_bar, DarkMessageBox

    # Files or folders passed by the file manager ("Open With") or on the command line; without
    # any, the window offers the lesson the user left off at
    args_paths = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]

    # Create and display main window
    window = MainWindow(resume_last_lesson=not args_paths)
    window.show()
    apply_dark_title_bar(window)
    _ticker = install_signal_handlers(app, window)
    guard.set_handler(window.activate_from_other_launch)

    if db_status.get("message"):
        DarkMessageBox.warning(window, tr("Database Recovery"), db_status["message"])

    if windows_integration.ENABLED:
        # The program folder was moved: its shortcuts and "Open with" follow it
        try:
            if windows_integration.repair_if_moved():
                log_line(f"Shortcuts and 'Open with' now start {windows_integration.PROJECT_DIR}")
        except Exception as e:   # never stop the player for this
            log_line(f"Could not update the shortcuts: {type(e).__name__}: {e}")
    import macos_integration
    if macos_integration.ENABLED:
        # The player folder was moved (or the app is from an older version): the app follows it
        try:
            if macos_integration.repair_if_moved():
                log_line(f"The app in the Applications folder now starts {macos_integration.PROJECT_DIR}")
        except Exception as e:   # never stop the player for this
            log_line(f"Could not update the app in the Applications folder: {type(e).__name__}: {e}")

    # If launched with video file(s) or folder argument (file manager "Open With" or CLI):
    # open them once the event loop runs and the window is mapped
    if args_paths:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, lambda: window.open_paths(args_paths))

    exit_code = app.exec()
    # Destroy the window while Qt is fully alive; left to interpreter shutdown, PyQt deletes
    # objects in arbitrary order and late events can reach half-destroyed widgets.
    from PyQt6.QtCore import QCoreApplication, QEvent
    if window.isVisible():
        window.close()   # an exit path that bypassed closeEvent still saves progress
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    guard.release()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
