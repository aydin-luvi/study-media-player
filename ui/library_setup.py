"""Choosing, finding and moving the library folder (see library_location.py).

prepare_library() runs at every start, after QApplication exists and before anything opens the
database. It returns the library folder to use, or None when the user quits:
  * first start (no library yet): the welcome dialog offers the standard folder (recommended)
    or a folder of the user's choice, which may already hold a library;
  * the chosen folder is not reachable (unplugged drive, damaged pointer file): try again,
    choose where the library is now, or quit - never a silent new, empty library;
  * a move requested in Settings: copied, checked and switched over before the database opens,
    so no file is in use; the old folder is kept as a spare copy.

Settings > Library Folder > Change... opens LibraryFolderDialog in "change" mode; every change
takes effect after a restart (restart_application), because the folder is read once at start.
This module must not import database or other UI modules that read config's paths on import.
"""
import os
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFileDialog, QFrame, QHBoxLayout,
                             QLabel, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget)

import config
import library_location as loc
from ui.custom_dialogs import DarkMessageBox, apply_dark_title_bar
from i18n import tr

_STYLE = """
QDialog { background-color: #181818; color: #FFFFFF; }
QLabel { color: #CCCCCC; font-size: 12px; background: transparent; }
QLabel#libTitle { color: #FFFFFF; font-size: 17px; font-weight: bold; }
QLabel#libIntro { color: #DDDDDD; font-size: 13px; }
QLabel#libPath { color: #FFFFFF; font-size: 12px; font-family: 'Consolas', 'Ubuntu Mono', 'Menlo', monospace;
                 background-color: #242424; border: 1px solid #333333; border-radius: 5px; padding: 5px 8px; }
QLabel#libHint { color: #9A9A9A; font-size: 11px; padding-left: 28px; }
QLabel#libOk { color: #4CAF50; font-size: 12px; font-weight: 600; }
QLabel#libProblem { color: #FF8A65; font-size: 12px; font-weight: 600; }
QLabel#libWarning { color: #E0B84C; font-size: 11px; }
QFrame#libPanel { background-color: #202020; border: 1px solid #333333; border-radius: 8px; }
QRadioButton { color: #FFFFFF; font-size: 13px; font-weight: 500; spacing: 10px; }
QRadioButton:disabled { color: #777777; }
QRadioButton::indicator { width: 16px; height: 16px; border-radius: 9px; border: 1px solid #666666;
                          background-color: #2A2A2A; }
QRadioButton::indicator:checked { background-color: #E50914; border: 1px solid #E50914; }
QPushButton#primaryButton { background-color: #E50914; color: white; font-weight: bold; border: none;
                            border-radius: 6px; padding: 8px 20px; font-size: 13px; }
QPushButton#primaryButton:hover { background-color: #F40612; }
QPushButton#primaryButton:disabled { background-color: #4A2224; color: #999999; }
QPushButton#secondaryButton { background-color: #2E2E2E; color: #CCCCCC; border: 1px solid #444444;
                              border-radius: 6px; padding: 8px 16px; font-size: 13px; }
QPushButton#secondaryButton:hover { background-color: #3E3E3E; }
QProgressBar { background-color: #2A2A2A; border: 1px solid #444444; border-radius: 5px; height: 16px;
               color: #FFFFFF; text-align: center; }
QProgressBar::chunk { background-color: #E50914; border-radius: 4px; }
"""

# Message boxes go through these names so tests can answer them
_inform = DarkMessageBox.information
_warn = DarkMessageBox.warning
_ask = DarkMessageBox.question


def _label(text: str, name: str = "", wrap: bool = True, plain: bool = True) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    if plain:
        lbl.setTextFormat(Qt.TextFormat.PlainText)   # folder names are user data
    return lbl


def _path_label(path) -> QLabel:
    lbl = _label(str(path), "libPath")
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


def _default_browse_folder() -> str:
    home = Path.home()
    for candidate in (home / "Documents", home):
        if candidate.is_dir():
            return str(candidate)
    return str(home)


class LibraryFolderDialog(QDialog):
    """mode "welcome" (first start), "change" (Settings) or "missing" (folder not reachable).

    After exec() == Accepted: `action` is "use" (open an existing library or use the folder as
    it is), "move" (move the current library to `target`), "new" (start an empty library at
    `target`) or "retry" (missing mode: look for the folder again)."""

    def __init__(self, mode: str, current=None, problem: str = "", env=None, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.env = env
        self.standard = loc.standard_root(env)
        self.current = Path(current) if current else None
        self.choice = None          # library_location.Choice for the selected option
        self.problem = ""
        self.custom_folder = None   # folder picked with "Choose Folder..."
        self.action = None
        self.target = None
        self._needed_bytes = None
        self.setWindowTitle({"welcome": tr("Welcome to Study Media Player"),
                             "change": tr("Library Folder"),
                             "missing": tr("Library Folder Not Available")}[mode])
        self.setStyleSheet(_STYLE)
        self.setMinimumWidth(640)
        self._build(problem)
        if mode == "change" and self.current is not None and loc.same_path(self.current, self.standard):
            self.radio_standard.setEnabled(False)
            self.radio_standard.setText(tr("Standard folder (your library is already here)"))
            self.radio_custom.setChecked(True)
        else:
            self.radio_standard.setChecked(True)
        self._refresh()
        apply_dark_title_bar(self)

    # --- layout ---------------------------------------------------------------------------

    def _build(self, problem: str):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        title = {"welcome": tr("🦉 Welcome to Study Media Player"),
                 "change": tr("📁 Where your library is kept"),
                 "missing": tr("📁 Your library folder is not available")}[self.mode]
        lay.addWidget(_label(title, "libTitle"))

        what = tr("Your study library is everything the player keeps for you: your courses, progress, "
                  "notes, slide images and the automatic backups. Your video files are not part of it - "
                  "they stay where they are, and the player only remembers where they are.")
        if self.mode == "welcome":
            lay.addWidget(_label(tr("Choose where your study library should be kept."), "libIntro"))
            lay.addWidget(_label(what))
        elif self.mode == "change":
            lay.addWidget(_label(tr("Your library is in this folder now:"), "libIntro"))
            lay.addWidget(_path_label(self.current))
            lay.addWidget(_label(what))
        else:
            lay.addWidget(_label(problem or tr("The library folder could not be found."), "libIntro"))
            lay.addWidget(_label(
                tr("If it is on a USB stick, an external disk or a network drive, connect it and click "
                   "Try Again. If you moved the folder yourself, choose where it is now.")))

        panel = QFrame()
        panel.setObjectName("libPanel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(6)
        self.group = QButtonGroup(self)
        self.radio_standard = QRadioButton(tr("Standard folder (recommended)"))
        self.group.addButton(self.radio_standard)
        pl.addWidget(self.radio_standard)
        pl.addWidget(_label(
            tr("{standard}\nThe place this computer reserves for the player's data: private to your "
               "user account, found automatically, and not mixed with your documents. It is a hidden "
               "folder; the player's Open Folder buttons show it.").format(standard=self.standard), "libHint"))
        custom_row = QHBoxLayout()
        self.radio_custom = QRadioButton(tr("A folder I choose"))
        self.group.addButton(self.radio_custom)
        custom_row.addWidget(self.radio_custom)
        custom_row.addStretch()
        self.btn_choose = QPushButton(tr("📂 Choose Folder..."))
        self.btn_choose.setObjectName("secondaryButton")
        self.btn_choose.clicked.connect(self._choose_folder)
        custom_row.addWidget(self.btn_choose)
        pl.addLayout(custom_row)
        self.custom_hint = _label(tr("For example a folder in Documents, or on a second disk with more "
                                     "space."), "libHint")
        pl.addWidget(self.custom_hint)
        lay.addWidget(panel)
        self.group.buttonToggled.connect(lambda *_: self._refresh())

        # The result of the choice: the exact folder, what happens there, warnings
        self.result_title = _label(tr("The library folder will be:"))
        lay.addWidget(self.result_title)
        self.result_path = _path_label("")
        lay.addWidget(self.result_path)
        self.status = _label("")
        lay.addWidget(self.status)
        self.warnings = _label("", "libWarning")
        lay.addWidget(self.warnings)

        # "change" mode, empty target: move the library there, or start an empty one
        self.action_box = QWidget()
        al = QVBoxLayout(self.action_box)
        al.setContentsMargins(0, 4, 0, 0)
        al.setSpacing(4)
        self.action_group = QButtonGroup(self)
        self.radio_move = QRadioButton(tr("Move my library there (recommended)"))
        self.radio_new = QRadioButton(tr("Start a new, empty library there"))
        for r in (self.radio_move, self.radio_new):
            self.action_group.addButton(r)
        self.radio_move.setChecked(True)
        al.addWidget(self.radio_move)
        al.addWidget(_label(
            tr("Everything is copied and checked byte for byte when the player restarts, then the player "
               "uses the new folder. The old folder is kept as a spare copy until you delete it."), "libHint"))
        al.addWidget(self.radio_new)
        self.new_hint = _label("", "libHint")
        al.addWidget(self.new_hint)
        lay.addWidget(self.action_box)
        self.action_group.buttonToggled.connect(lambda *_: self._refresh())

        if self.mode == "welcome":
            lay.addWidget(_label(tr("You can change this later in Settings > Library Folder."), "libHint"))
        lay.addStretch()

        buttons = QHBoxLayout()
        if self.mode == "missing":
            retry = QPushButton(tr("🔄 Try Again"))
            retry.setObjectName("secondaryButton")
            retry.clicked.connect(self._retry)
            buttons.addWidget(retry)
        buttons.addStretch()
        cancel = QPushButton(tr("Cancel") if self.mode == "change" else tr("Quit"))
        cancel.setObjectName("secondaryButton")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.btn_ok = QPushButton(tr("Start"))
        self.btn_ok.setObjectName("primaryButton")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._confirm)
        buttons.addWidget(self.btn_ok)
        lay.addLayout(buttons)

    # --- choosing --------------------------------------------------------------------------

    def _choose_folder(self):
        start = str(self.custom_folder) if self.custom_folder else _default_browse_folder()
        folder = QFileDialog.getExistingDirectory(self, tr("Choose a Folder for Your Library"), start)
        if folder:
            self.set_custom_folder(folder)

    def set_custom_folder(self, folder):
        self.custom_folder = Path(folder)
        self.radio_custom.setChecked(True)
        self._refresh()

    def _needed(self) -> int:
        if self._needed_bytes is None:
            self._needed_bytes = loc.library_size(self.current)[1] if self.current else 0
        return self._needed_bytes

    def _refresh(self):
        self.choice, self.problem = None, ""
        folder = self.standard if self.radio_standard.isChecked() else self.custom_folder
        warnings = []
        waiting = folder is None
        if waiting:
            self.problem = tr("Click Choose Folder... to pick a folder.")
        else:
            try:
                self.choice = loc.library_root_for(folder, self.env)
            except loc.LocationError as e:
                self.problem = str(e)
        moving = False
        if self.choice is not None:
            root = self.choice.root
            moving = (self.mode == "change" and not self.choice.existing and self.radio_move.isChecked())
            if self.current is not None and loc.same_path(root, self.current):
                self.problem = (tr("This is where your library already is.") if self.mode == "change"
                                else "")
            if not self.problem and not self.choice.existing:
                self.problem = loc.target_problem(root, self.current if self.mode == "change" else None,
                                                  self._needed() if moving else 0,
                                                  create_parents=loc.same_path(root, self.standard))
            if not self.problem:
                warnings = loc.target_warnings(root)
        self.result_path.setText(str(self.choice.root) if self.choice else "-")
        self.action_box.setVisible(self.mode == "change" and self.choice is not None
                                   and not self.choice.existing and not self.problem)
        if self.current is not None:
            self.new_hint.setText(tr("Your current library stays in {current}; you can switch back "
                                     "to it here at any time.").format(current=self.current))
        if self.problem:
            self.status.setObjectName("" if waiting else "libProblem")
            self.status.setText(self.problem)
        elif self.choice.existing:
            s = loc.library_summary(self.choice.root)
            counts = (tr("{courses} course(s), {lessons} lesson(s), {notes} note(s)").format(
                          courses=s['courses'], lessons=s['lessons'], notes=s['notes'])
                      if s["readable"] else tr("its database will be checked when it opens"))
            then = (tr("The player will switch to it; your current library stays where it is.")
                    if self.mode == "change" else tr("It will be opened."))
            self.status.setObjectName("libOk")
            self.status.setText(tr("✓ This folder already holds a library ({counts}).").format(counts=counts)
                                + " " + then)
        else:
            self.status.setObjectName("libOk")
            if self.mode == "change":
                self.status.setText(tr("✓ The folder can be used.") + (
                    " " + tr("{size} will be copied.").format(size=loc._human(self._needed())) if moving else ""))
            elif self.mode == "missing":
                self.status.setObjectName("libWarning")
                self.status.setText(tr("A new, empty library would be started here. Only do this if your "
                                       "old library is lost: its notes and progress are not in it."))
            else:
                self.status.setText(tr("✓ Your library will be created here."))
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.warnings.setText("\n\n".join("⚠ " + w for w in warnings))
        self.warnings.setVisible(bool(warnings))
        self.btn_ok.setEnabled(self.choice is not None and not self.problem)
        self.btn_ok.setText(self._ok_text())
        self._fit_height()

    def _fit_height(self):
        """As tall as the contents need at the dialog's real width. adjustSize() measured the
        wrapped texts at the narrower width of sizeHint() (539 px for a 640 px wide dialog), where
        they need more lines, so the dialog came out too tall: empty space above the buttons
        (about 120 px on GNOME, 2026-12-11)."""
        lay = self.layout()
        lay.activate()
        width = self.width() if self.isVisible() else max(self.minimumWidth(), self.sizeHint().width())
        height = (lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                  else lay.totalSizeHint().height())
        self.resize(width, max(height, self.minimumHeight()))

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_height()            # the real width is known now

    def _ok_text(self) -> str:
        if self.mode == "welcome":
            return tr("Start")
        if self.choice is None or self.choice.existing:
            return tr("Open This Library") if self.mode == "missing" else tr("Switch and Restart")
        if self.mode == "missing":
            return tr("Start a New Library")
        return tr("Move and Restart") if self.radio_move.isChecked() else tr("Create and Restart")

    def _retry(self):
        self.action = "retry"
        self.accept()

    def _confirm(self):
        if self.choice is None or self.problem:
            return
        self.target = self.choice.root
        if self.choice.existing or self.mode == "welcome":
            self.action = "use"
        elif self.mode == "missing":
            self.action = "new"
        else:
            self.action = "move" if self.radio_move.isChecked() else "new"
        self.accept()


# --- applying a choice -------------------------------------------------------------------------

def apply_choice(action: str, target: Path, current=None, env=None):
    """Records the user's choice in the pointer file (and creates a new library folder).
    "move" is only requested here; the next start carries it out (run_pending_move)."""
    target = Path(target)
    if action == "move":
        loc.write_pointer(current, env, move_to=target)
        return
    if not loc.is_library(target):
        # its parent was checked by target_problem; only the standard folder may need its parents
        target.mkdir(parents=loc.same_path(target, loc.standard_root(env)), exist_ok=True)
    loc.write_pointer(target, env)


def restart_application() -> bool:
    """Closes the window (progress is saved) and starts the player again."""
    from PyQt6.QtCore import QProcess
    import single_instance
    app = QApplication.instance()
    # The program only, never the files it was started with: a video opened with "Open with"
    # was opened again after the restart (and imported into a new, empty library)
    args = [] if getattr(sys, "frozen", False) else [os.path.abspath(sys.argv[0])]
    app.closeAllWindows()                    # saves progress, releases VLC
    single_instance.release_active()        # else the new copy would hand over to us
    started = QProcess.startDetached(sys.executable, args)
    ok = started[0] if isinstance(started, tuple) else bool(started)
    if not ok:
        _warn(None, tr("Restart"),
              tr("The player could not start itself again. Please start it again yourself."))
    app.quit()
    return ok


# --- the pending move ----------------------------------------------------------------------------

class MoveProgressDialog(QDialog):
    """Runs library_location.move_library on a worker thread and shows its progress."""

    def __init__(self, src: Path, dst: Path, create_parents: bool = False, parent=None):
        super().__init__(parent)
        self.src, self.dst = src, dst
        self.create_parents = create_parents
        self.setWindowTitle(tr("Moving Your Library"))
        self.setStyleSheet(_STYLE)
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        lay.addWidget(_label(tr("📦 Moving your library"), "libTitle"))
        lay.addWidget(_label(tr("From:")))
        lay.addWidget(_path_label(src))
        lay.addWidget(_label(tr("To:")))
        lay.addWidget(_path_label(dst))
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.detail = _label(tr("Preparing..."))
        lay.addWidget(self.detail)
        lay.addWidget(_label(tr("Every file is checked after copying. Nothing in the old folder is changed "
                                "until the copy is complete."), "libHint"))
        row = QHBoxLayout()
        row.addStretch()
        self.btn_cancel = QPushButton(tr("Cancel"))
        self.btn_cancel.setObjectName("secondaryButton")
        self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        apply_dark_title_bar(self)
        self._lock = threading.Lock()
        self._state = (0, 1, "")
        self._cancel = threading.Event()
        self.report = None
        self.error = None
        self.cancelled = False
        self._thread = threading.Thread(target=self._work, name="library-move", daemon=True)
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)

    def run(self):
        self._thread.start()
        self._timer.start()
        self.exec()
        self._thread.join()
        return self.report

    def _work(self):   # worker thread: no Qt calls here
        def progress(done, total, name):
            with self._lock:
                self._state = (done, max(total, 1), name)
        try:
            self.report = loc.move_library(self.src, self.dst, progress, self._cancel.is_set,
                                           create_parents=self.create_parents)
        except loc.MoveCancelled:
            self.cancelled = True
        except Exception as e:   # shown to the user; the library stays where it was
            self.error = e

    def _tick(self):
        with self._lock:
            done, total, name = self._state
        self.bar.setValue(int(1000 * done / total))
        self.detail.setText(tr("{done} of {total}").format(done=loc._human(done), total=loc._human(total))
                            + (f"  -  {name}" if name else ""))
        if not self._thread.is_alive():
            self._timer.stop()
            super().accept()

    def reject(self):
        """Cancel (also Esc): stops the copy; the dialog closes when the worker has cleaned up."""
        self._cancel.set()
        self.btn_cancel.setEnabled(False)
        self.detail.setText(tr("Cancelling..."))


def run_pending_move(src: Path, dst: Path, env=None):
    """Carries out the move requested in Settings. Returns the library folder to use (the new one
    on success, the old one otherwise) or None when the player must quit."""
    from single_instance import InstanceGuard
    src, dst = Path(src), Path(dst)
    guard = InstanceGuard(src)
    if not guard.acquire(serve=False):
        _warn(None, tr("Library In Use"),
              tr("Your library is open in another Study Media Player window (process {owner_pid}). "
                 "Close it, then start the player again to move the library.").format(
                  owner_pid=guard.owner_pid()))
        return None
    try:
        if loc.is_library(dst):
            # An earlier move finished copying but did not switch (the computer was turned off?)
            if _ask(None, tr("Library Already There"),
                    tr("The new folder already holds a library:\n{dst}\n\nUse that library now? Choose "
                       "No to keep using the library in:\n{src}").format(dst=dst, src=src)) == DarkMessageBox.StandardButton.Yes:
                loc.write_pointer(dst, env)
                return dst
            loc.write_pointer(src, env)
            return src
        files, size = loc.library_size(src)
        to_standard = loc.same_path(dst, loc.standard_root(env))
        problem = loc.target_problem(dst, src, size, create_parents=to_standard)
        if problem:
            loc.write_pointer(src, env)
            _warn(None, tr("Library Not Moved"),
                  tr("Your library could not be moved to:\n{dst}\n\n{problem}\n\nNothing was changed; "
                     "your library is still in:\n{src}").format(dst=dst, problem=problem, src=src))
            return src
        dlg = MoveProgressDialog(src, dst, create_parents=to_standard)
        report = dlg.run()
        if report is None:
            loc.write_pointer(src, env)
            if dlg.cancelled:
                _inform(None, tr("Move Cancelled"),
                        tr("The move was cancelled. Nothing was changed; your library is still in:\n"
                           "{src}").format(src=src))
            else:
                _warn(None, tr("Library Not Moved"),
                      tr("Your library could not be moved:\n{error}\n\nNothing was changed; your "
                         "library is still in:\n{src}").format(error=dlg.error, src=src))
            return src
        loc.write_pointer(dst, env)
        try:
            old = loc.retire_old_library(src, dst)
            old_text = tr("The old copy was kept in:\n{old}\n\nDelete it once you have seen that your "
                          "courses, notes and slides are all there.").format(old=old)
        except OSError as e:
            old_text = tr("The old folder could not be renamed ({error}); it is still in:\n{src}\n"
                          "The player does not use it any more. Delete it once you have checked "
                          "everything.").format(error=e.strerror or e, src=src)
        _inform(None, tr("Library Moved"),
                tr("Your library is now in:\n{dst}\n\n{files} files ({human}) were copied and checked.\n\n"
                   "{old_text}").format(dst=dst, files=report.files, human=loc._human(report.bytes),
                                        old_text=old_text))
        return dst
    finally:
        guard.release()


# --- startup -------------------------------------------------------------------------------------

def prepare_library(env=None):
    """Settles the library folder before the database opens (see the module docstring)."""
    location = loc.resolve(env)
    if location.state == "override":
        return location.root
    while True:
        if location.state == "first_run":
            dlg = LibraryFolderDialog("welcome", env=env)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            apply_choice("use", dlg.target, env=env)
            return dlg.target
        if location.state == "missing":
            dlg = LibraryFolderDialog("missing", current=None, problem=location.problem, env=env)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return None
            if dlg.action == "retry":
                location = loc.resolve(env)
                continue
            if dlg.action == "new" and _ask(
                    None, tr("Start a New Library?"),
                    tr("Start a new, empty library? Your existing notes and progress are in the folder "
                       "that is not available now, and they will not be in the new library.\n\n"
                       "Choose No to go back.")) != DarkMessageBox.StandardButton.Yes:
                continue
            apply_choice("use", dlg.target, env=env)
            return dlg.target
        if location.move_to is not None:
            return run_pending_move(location.root, location.move_to, env)
        return location.root


def library_folder_description() -> str:
    """One line for Settings / About: is the library in the standard folder or a chosen one."""
    if config.LOCATION.state == "override":
        return tr("Set by the STUDY_PLAYER_DATA_DIR environment variable.")
    if config.library_is_chosen():
        return tr("A folder you chose. The standard folder ({folder}) only remembers where it is.").format(
            folder=config.STANDARD_ROOT)
    return tr("The standard folder for the player's data on this computer.")
