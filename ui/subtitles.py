"""Subtitles: the tracks of a lesson (inside its video file, or files next to it that LibVLC finds
by itself: same name, "name.en.srt", a "subs" folder), a subtitle file added by hand, their
timing, the characters of files that are not UTF-8, and the text size.

LibVLC draws the subtitles; this module decides what it shows and remembers it:
  * per lesson (setting "subtitles:<lesson id>"): the file added by hand and the timing, stored
    with the lesson's file path (the id of a removed lesson can be given to a new one);
  * for every lesson: Off / on / a language (config.SUBTITLE_CHOICE_SETTING), the characters
    (a media option: the open lesson is opened again where it is) and the size (read when
    LibVLC starts, so it applies from the next start).
LibVLC forgets the timing and an added file with every new lesson and knows a lesson's tracks only
once its input runs, so they are applied then: a Qt timer polls (never a LibVLC callback, rule 2).
An added file can be removed again and everything reset (Reset All Subtitle Settings…); LibVLC
cannot take back a file it was given, so the lesson is then opened again where it is.
On a Mac (frame mode) LibVLC draws subtitles only into video decoded on the processor
(vlc_player.SOFTWARE_DECODING_OPTIONS): a lesson that will show subtitles is opened that way, and
one opened on the graphics chip is opened again where it is when subtitles appear in it.
"""
import json
import os
import re
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence
from PyQt6.QtWidgets import QFileDialog, QMenu

import config
import database
from i18n import tr

MAX_DELAY_MS = 10 * 60 * 1000             # LibVLC accepts more; nobody needs it
_LANGUAGE_RE = re.compile(r"\[([^\]]*)\]\s*$")


def track_language(name: str) -> str:
    """"Track 2 - [Turkish]" -> "Turkish"; "" when LibVLC names no language (a file in a "subs"
    folder is named by its path there: "Track 1 - [/subs/lesson]")."""
    match = _LANGUAGE_RE.search(name or "")
    language = match.group(1).strip() if match else ""
    return "" if ("/" in language or "\\" in language) else language


def subtitle_file_allowed(path: str, video_path: str = "") -> bool:
    """A subtitle file the player may give LibVLC: a file on this computer with a subtitle file
    extension. A file on another computer (\\\\server\\share\\...) only in the lesson's own folder
    or below it: on Windows, opening such a path offers the user's sign-in to that server, and a
    stored path comes from the library, which a restored backup decides (rule 6). The location
    is checked before the file is touched."""
    p = str(path or "")
    if not p.strip() or any(ord(c) < 32 for c in p) or Path(p).suffix.lower() not in config.SUBTITLE_EXTENSIONS:
        return False
    if not database._is_local_absolute(p):
        return False
    if database.is_network_path(p):
        if not video_path or not database._is_local_absolute(video_path):
            return False
        folder = os.path.normcase(os.path.normpath(os.path.dirname(video_path)))
        target = os.path.normcase(os.path.normpath(p))
        try:                                   # (commonpath writes "//nas" as "/nas")
            return os.path.commonpath([folder, target]) == os.path.commonpath([folder])
        except ValueError:                     # different drives
            return False
    return os.path.isfile(p)


# Where LibVLC looks for subtitle files of a video by itself (its sub-autodetect-path default)
AUTODETECT_FOLDERS = (".", "Subtitles", "subtitles", "Subs", "subs")


def subtitle_files_next_to(video_path: str) -> bool:
    """True when LibVLC will likely find a subtitle file for the video by itself: a subtitle file
    whose name contains the video's name, next to it or in a "subs" / "subtitles" folder there
    (LibVLC's default "fuzzy" level 3). Only used to choose how a lesson is decoded, so a guess
    is enough: a miss costs one reopening, an extra hit decoding on the processor."""
    folder, name = os.path.split(str(video_path or ""))
    stem = os.path.splitext(name)[0].lower()
    if not folder or not stem:
        return False
    for sub in AUTODETECT_FOLDERS:
        try:
            with os.scandir(os.path.join(folder, sub)) as entries:
                for entry in entries:
                    lower = entry.name.lower()
                    if stem in lower and os.path.splitext(lower)[1] in config.SUBTITLE_EXTENSIONS:
                        return True
        except OSError:
            continue
    return False


def _delay_text(ms: int) -> str:
    if ms == 0:
        return tr("as in the file")
    return (tr("{seconds:.1f} s later") if ms > 0 else tr("{seconds:.1f} s earlier")).format(seconds=abs(ms) / 1000)


class SubtitleController(QObject):
    """One per main window. `actions` are the keyboard shortcuts (V, Z, X, Shift+Z, Shift+X): the
    window adds them to itself, so they also work in fullscreen, where the menu bar is hidden."""
    message = pyqtSignal(str)            # a short line for the user, shown over the video
    shown_changed = pyqtSignal(bool)     # a subtitle track is shown or not (the CC button)
    reopen_requested = pyqtSignal()      # the characters changed: open the lesson again where it is

    POLL_MS = 100
    WAIT_FOR_INPUT_S = 15.0

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.player = player
        self.player.subtitle_encoding = self.encoding()
        self._video = None                 # the lesson the player opened last
        self._deadline = 0.0
        self._applied = False              # its stored choices are given to LibVLC
        self._shown = False
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._apply_when_ready)
        self._state_timer = QTimer(self)   # LibVLC selects an added file a moment later
        self._state_timer.setSingleShot(True)
        self._state_timer.setInterval(400)
        self._state_timer.timeout.connect(self._emit_shown)
        player.input_starting.connect(self._on_input_starting)
        self._software_lessons = set()     # lessons that showed subtitles: on the processor
        self._track_after_reopen = None    # the track chosen when the lesson was reopened for it
        player.software_decoding_wanted = self._software_wanted

        self.actions = {}
        step = config.SUBTITLE_STEP_MS
        for key, text, shortcut, slot in (
                ("cycle", tr("Next Subtitle Track"), "V", self.cycle),
                ("earlier", tr("Show Earlier ({seconds} s)").format(seconds=f"{step / 1000:.1f}"), "Z",
                 lambda: self.shift(-step)),
                ("later", tr("Show Later ({seconds} s)").format(seconds=f"{step / 1000:.1f}"), "X",
                 lambda: self.shift(step)),
                ("earlier_more", tr("Show Earlier ({seconds} s)").format(seconds=f"{10 * step / 1000:.0f}"),
                 "Shift+Z", lambda: self.shift(-10 * step)),
                ("later_more", tr("Show Later ({seconds} s)").format(seconds=f"{10 * step / 1000:.0f}"),
                 "Shift+X", lambda: self.shift(10 * step))):
            act = QAction(text, parent)
            act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(lambda *_, f=slot: f())
            self.actions[key] = act

    # --- stored choices ---------------------------------------------------------------------
    @staticmethod
    def choice() -> str:
        value = database.get_setting(config.SUBTITLE_CHOICE_SETTING, "") or ""
        return value if value in ("", "off", "on") or value.startswith("lang:") else ""

    @staticmethod
    def encoding() -> str:
        value = database.get_setting(config.SUBTITLE_ENCODING_SETTING, "") or ""
        return value if value in {code for code, _ in config.SUBTITLE_ENCODINGS} else ""

    @staticmethod
    def size() -> int:
        value = database.get_int_setting(config.SUBTITLE_SIZE_SETTING, 100)
        return value if value in {s for s, _ in config.SUBTITLE_SIZES} else 100

    def _lesson_key(self) -> str:
        return config.SUBTITLE_LESSON_SETTING.format(int(self._video["id"]))

    def lesson_state(self, video: dict = None) -> dict:
        """{"file": added subtitle file or "", "delay_ms": timing} of the open lesson (or of
        `video`)."""
        state = {"file": "", "delay_ms": 0}
        video = video or self._video
        if not video or not video.get("id"):
            return state
        try:
            data = json.loads(database.get_setting(config.SUBTITLE_LESSON_SETTING.format(int(video["id"])), "")
                              or "{}")
        except ValueError:
            return state
        if not isinstance(data, dict) or data.get("video") != video.get("file_path"):
            return state                       # another lesson had this id
        if isinstance(data.get("file"), str):
            state["file"] = data["file"]
        if isinstance(data.get("delay_ms"), int) and not isinstance(data.get("delay_ms"), bool):
            state["delay_ms"] = max(-MAX_DELAY_MS, min(MAX_DELAY_MS, data["delay_ms"]))
        return state

    def _save_lesson_state(self, **changes):
        state = self.lesson_state()
        state.update(changes)
        if state["file"] or state["delay_ms"]:
            database.set_setting(self._lesson_key(), json.dumps(
                {"video": self._video.get("file_path"), "file": state["file"], "delay_ms": state["delay_ms"]}))
        else:
            database.delete_setting(self._lesson_key())

    # --- decoding on the processor (Mac) ------------------------------------------------------
    def _software_wanted(self, video: dict) -> bool:
        """Asked by the player as `video` opens: open it decoded on the processor? Only where
        subtitles need it, and only when the lesson will show subtitles: one that showed them in
        this session, or (subtitles not Off) one with an added file or a subtitle file LibVLC
        finds next to it. Subtitles inside the video file show up only once it runs: then
        _reopen_on_processor."""
        if not self.player.subtitles_need_software or not video or not video.get("id"):
            return False
        if int(video["id"]) in self._software_lessons:
            return True
        if self.choice() == "off":
            return False
        added = self.lesson_state(video)["file"]
        return bool((added and subtitle_file_allowed(added, video.get("file_path", "")))
                    or subtitle_files_next_to(video.get("file_path", "")))

    def _reopen_on_processor(self, track_id: int = None) -> bool:
        """When subtitles are to show in a lesson opened on the graphics chip: opens it again
        where it is, decoded on the processor, with `track_id` chosen. True when it did (the
        reopened lesson applies the stored choices)."""
        if (not self.player.subtitles_need_software or self.player.decoding_in_software
                or not self._lesson_is_open()):
            return False
        self._software_lessons.add(int(self._video["id"]))
        self._track_after_reopen = track_id
        self.reopen_requested.emit()
        return True

    # --- a lesson opens ---------------------------------------------------------------------
    def _on_input_starting(self, video: dict):
        self._video = dict(video)
        self._applied = False
        self._deadline = time.monotonic() + self.WAIT_FOR_INPUT_S
        self._timer.start()
        self._set_shown(False)

    def _lesson_is_open(self) -> bool:
        current = self.player.current_video
        return bool(self._video and current and current.get("id") == self._video.get("id"))

    def _apply_when_ready(self):
        if not self._lesson_is_open() or time.monotonic() > self._deadline:
            self._timer.stop()
            return
        if not self.player.input_ready():
            return
        self._timer.stop()
        state, choice = self.lesson_state(), self.choice()
        if state["delay_ms"]:
            self.player.set_subtitle_delay_ms(state["delay_ms"])
        added = state["file"] and subtitle_file_allowed(state["file"], self._video.get("file_path", ""))
        if added:
            self.player.add_subtitle_file(state["file"], select=choice != "off")
        if not added or choice == "off":
            self._apply_choice(choice)
        track, self._track_after_reopen = self._track_after_reopen, None
        if track is not None and track in dict(self.player.subtitle_tracks()):
            self.player.set_subtitle_track(track)
            self.player.show_current_subtitle()
        self._applied = True
        self._state_timer.start()

    def _apply_choice(self, choice: str):
        tracks = self.player.subtitle_tracks()
        if choice == "off":
            if self.player.subtitle_track() >= 0:
                self.player.set_subtitle_track(-1)
        elif choice.startswith("lang:"):
            wanted = choice[5:]
            match = next((tid for tid, name in tracks if track_language(name) == wanted), None)
            if match is not None and self.player.subtitle_track() != match:
                self.player.set_subtitle_track(match)
                self.player.show_current_subtitle()
        elif choice == "on" and tracks and self.player.subtitle_track() < 0:
            self.player.set_subtitle_track(tracks[0][0])
            self.player.show_current_subtitle()

    def _emit_shown(self):
        shown = self.player.subtitle_track() >= 0
        if shown and self._reopen_on_processor(self.player.subtitle_track()):
            return                             # (inside the video file, chosen by LibVLC)
        self._set_shown(shown)

    def _set_shown(self, shown: bool):
        if shown != self._shown:
            self._shown = shown
            self.shown_changed.emit(shown)

    def is_shown(self) -> bool:
        return self._shown

    # --- what the user does -----------------------------------------------------------------
    def _need_lesson(self) -> bool:
        if self._lesson_is_open():
            return True
        self.message.emit(tr("Open a lesson first."))
        return False

    def set_track(self, track_id: int, name: str = ""):
        """Shows track `track_id` (-1: none) and keeps the choice for the next lessons: Off, its
        language, or simply "on"."""
        if not self._need_lesson():
            return
        reopened = track_id >= 0 and self._applied and self._reopen_on_processor(track_id)
        if not reopened:
            self.player.set_subtitle_track(track_id)
        if track_id >= 0 and self._applied and not reopened:
            self.player.show_current_subtitle()
        if track_id < 0:
            database.set_setting(config.SUBTITLE_CHOICE_SETTING, "off")
            self.message.emit(tr("Subtitles: Off"))
        else:
            language = track_language(name)
            database.set_setting(config.SUBTITLE_CHOICE_SETTING, f"lang:{language}" if language else "on")
            self.message.emit(tr("Subtitles: {name}").format(name=name))
        self._set_shown(track_id >= 0)

    def cycle(self):
        """V: Off → the first track → the next ... → Off."""
        if not self._need_lesson():
            return
        if not self._applied:
            self.message.emit(tr("The lesson is still opening."))
            return
        tracks = self.player.subtitle_tracks()
        if not tracks:
            self.message.emit(tr("This lesson has no subtitles. Add a file: Playback → Subtitles → "
                                 "Add Subtitle File…"))
            return
        order = [(-1, "")] + tracks
        ids = [tid for tid, _ in order]
        current = self.player.subtitle_track()
        nxt = order[(ids.index(current) + 1) % len(order)] if current in ids else order[1]
        self.set_track(*nxt)

    def shift(self, ms: int):
        """Z / X: subtitles earlier / later (for a file that does not match the lesson's sound)."""
        if not self._need_lesson():
            return
        delay = max(-MAX_DELAY_MS, min(MAX_DELAY_MS, self.lesson_state()["delay_ms"] + int(ms)))
        self._set_delay(delay)

    def reset_timing(self):
        if self._need_lesson():
            self._set_delay(0)

    def _set_delay(self, delay: int):
        self._save_lesson_state(delay_ms=delay)
        if self._applied:                      # otherwise the lesson's start applies it
            self.player.set_subtitle_delay_ms(delay)
        text = (tr("Subtitle timing: {delay_text}") if self._shown or delay == 0 else
                tr("Subtitle timing: {delay_text} (no subtitles shown now: V shows them)"))
        self.message.emit(text.format(delay_text=_delay_text(delay)))

    def add_file(self, path: str) -> bool:
        """Adds a subtitle file to the open lesson, shows it, and adds it again whenever the
        lesson is opened."""
        if not self._need_lesson():
            return False
        video_path = self._video.get("file_path", "")
        if Path(path).suffix.lower() not in config.SUBTITLE_EXTENSIONS:
            self.message.emit(tr("That is not a subtitle file ({extensions}).").format(
                extensions=", ".join(config.SUBTITLE_EXTENSIONS)))
            return False
        if not subtitle_file_allowed(path, video_path):
            self.message.emit(tr("This file cannot be used: subtitles on another computer only from "
                                 "the lesson's own folder. Copy the file to this computer first."))
            return False
        path = str(Path(path).resolve()) if not database.is_network_path(path) else path
        self._save_lesson_state(file=path)
        if self.choice() == "off":             # the user wants subtitles now
            database.set_setting(config.SUBTITLE_CHOICE_SETTING, "")
        if self._applied and self._reopen_on_processor():
            pass                               # the reopened lesson adds the stored file
        elif self._applied:
            if not self.player.add_subtitle_file(path, select=True):
                self.message.emit(tr("The player could not open this subtitle file."))
                return False
            # its track appears a moment later; then show the line of the current moment
            QTimer.singleShot(400, self.player.show_current_subtitle)
        self.message.emit(tr("Subtitles: {name}").format(name=Path(path).name))
        self._state_timer.start()
        return True

    def remove_file(self):
        """Forgets the file added to the open lesson. LibVLC cannot take back a file it was
        given, so a lesson that shows it is opened again where it is (without it)."""
        if not self._need_lesson():
            return
        added = self.lesson_state()["file"]
        if not added:
            return
        self._save_lesson_state(file="")
        name = Path(added).name
        if self._applied:
            self.reopen_requested.emit()
            self.message.emit(tr("Subtitle file removed: {name} (the lesson opened again where it "
                                 "was)").format(name=name))
        else:                                  # the lesson is still opening: it never gets it
            self.message.emit(tr("Subtitle file removed: {name}").format(name=name))

    def anything_to_reset(self) -> bool:
        return bool(self.choice() or self.encoding() or self.size() != 100
                    or database.setting_keys_starting_with(config.SUBTITLE_LESSON_SETTING.format("")))

    def reset_all(self, parent=None) -> bool:
        """After asking: every subtitle choice back to its start: the files added to lessons and
        their timings are forgotten (the files themselves stay), Off / a language, the characters
        and the size become automatic / normal again. The open lesson is opened again where it
        is when it showed any of it; the size applies from the next start (as when chosen)."""
        from ui.custom_dialogs import DarkMessageBox
        from PyQt6.QtWidgets import QMessageBox
        if not self.anything_to_reset():
            return False
        answer = DarkMessageBox.question(
            parent, tr("Reset All Subtitle Settings"),
            tr("Every subtitle setting goes back to how it was at the start:\n\n"
               "• the subtitle files added to lessons are forgotten (the files themselves stay where "
               "they are),\n"
               "• the timing of every lesson is as in its file again,\n"
               "• Off / language, characters and size are automatic again.\n\n"
               "Reset them?"))
        if answer != QMessageBox.StandardButton.Yes:
            return False
        lesson = self._lesson_is_open()
        state = self.lesson_state() if lesson else {"file": "", "delay_ms": 0}
        shown_differently = bool(state["file"] or state["delay_ms"] or self.choice() or self.encoding())
        size_changed = self.size() != 100
        database.delete_settings_starting_with(config.SUBTITLE_LESSON_SETTING.format(""))
        for key in (config.SUBTITLE_CHOICE_SETTING, config.SUBTITLE_ENCODING_SETTING,
                    config.SUBTITLE_SIZE_SETTING):
            database.delete_setting(key)
        self.player.subtitle_encoding = ""
        if lesson and self._applied and shown_differently:
            self.reopen_requested.emit()
        text = (tr("All subtitle settings were reset. The size is normal again from the next start "
                   "of the player.") if size_changed else tr("All subtitle settings were reset."))
        self.message.emit(text)
        return True

    def choose_file(self, parent):
        if not self._need_lesson():
            return
        folder = os.path.dirname(self._video.get("file_path", ""))
        patterns = " ".join(f"*{ext}" for ext in config.SUBTITLE_EXTENSIONS)
        path, _ = QFileDialog.getOpenFileName(parent, tr("Add Subtitle File"), folder if os.path.isdir(folder) else "",
                                              tr("Subtitles ({patterns});;All files (*)").format(
                                                  patterns=patterns))
        if path:
            self.add_file(path)

    def set_encoding(self, code: str):
        if code not in {c for c, _ in config.SUBTITLE_ENCODINGS} or code == self.encoding():
            return
        database.set_setting(config.SUBTITLE_ENCODING_SETTING, code)
        self.player.subtitle_encoding = code
        label = tr(dict(config.SUBTITLE_ENCODINGS)[code])
        if self._lesson_is_open():
            self.reopen_requested.emit()
            self.message.emit(tr("Subtitle characters: {label} (the lesson opened again where it was)").format(
                                  label=label))
        else:
            self.message.emit(tr("Subtitle characters: {label}").format(label=label))

    def set_size(self, size: int):
        if size not in {s for s, _ in config.SUBTITLE_SIZES} or size == self.size():
            return
        database.set_setting(config.SUBTITLE_SIZE_SETTING, str(size))
        label = tr(dict(config.SUBTITLE_SIZES)[size])
        self.message.emit(tr("Subtitle size: {label}, from the next start of the player.").format(
                              label=label))

    # --- the menu (Playback → Subtitles, and the CC button) -------------------------------
    def fill_menu(self, menu: QMenu, parent_widget=None):
        """(Re)fills `menu` with the open lesson's tracks and the subtitle choices."""
        menu.clear()
        lesson = self._lesson_is_open()
        tracks = self.player.subtitle_tracks() if lesson else []
        current = self.player.subtitle_track() if lesson else -1
        group = QActionGroup(menu)
        off = menu.addAction(tr("Off"))
        off.setCheckable(True)
        off.setChecked(lesson and current < 0)
        off.setEnabled(lesson)
        off.triggered.connect(lambda *_: self.set_track(-1))
        group.addAction(off)
        for tid, name in tracks:
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(tid == current)
            act.triggered.connect(lambda *_, t=tid, n=name: self.set_track(t, n))
            group.addAction(act)
        if not lesson:
            menu.addAction(tr("No lesson is open")).setEnabled(False)
        elif not tracks:
            menu.addAction(tr("This lesson has no subtitles yet")).setEnabled(False)
        menu.addAction(self.actions["cycle"])
        menu.addSeparator()
        add = menu.addAction(tr("Add Subtitle File…"))
        add.setEnabled(lesson)
        add.triggered.connect(lambda *_: self.choose_file(parent_widget))
        added = self.lesson_state()["file"] if lesson else ""
        if added:
            shown = menu.addAction(tr("Added: {name}").format(name=Path(added).name))
            shown.setEnabled(False)
            remove = menu.addAction(tr("Remove Added File"))
            remove.triggered.connect(lambda *_: self.remove_file())

        menu.addSeparator()
        delay = self.lesson_state()["delay_ms"] if lesson else 0
        timing = menu.addAction(tr("Timing: {delay_text}").format(delay_text=_delay_text(delay)))
        timing.setEnabled(False)
        for key in ("earlier", "later", "earlier_more", "later_more"):
            menu.addAction(self.actions[key])  # stay enabled: they are the window's keys too
        reset = menu.addAction(tr("Reset Timing"))
        reset.setEnabled(lesson and delay != 0)
        reset.triggered.connect(lambda *_: self.reset_timing())

        menu.addSeparator()
        chars = menu.addMenu(tr("Characters (files that are not UTF-8)"))
        chars_group = QActionGroup(chars)
        for code, label in config.SUBTITLE_ENCODINGS:
            act = chars.addAction(tr(label) if not code else f"{tr(label)} ({code})")
            act.setCheckable(True)
            act.setChecked(code == self.encoding())
            act.triggered.connect(lambda *_, c=code: self.set_encoding(c))
            chars_group.addAction(act)
        sizes = menu.addMenu(tr("Size (from the next start)"))
        size_group = QActionGroup(sizes)
        for size, label in config.SUBTITLE_SIZES:
            act = sizes.addAction(f"{tr(label)} ({size} %)")
            act.setCheckable(True)
            act.setChecked(size == self.size())
            act.triggered.connect(lambda *_, s=size: self.set_size(s))
            size_group.addAction(act)

        menu.addSeparator()
        reset_all = menu.addAction(tr("Reset All Subtitle Settings…"))
        reset_all.setEnabled(self.anything_to_reset())
        reset_all.triggered.connect(lambda *_: self.reset_all(parent_widget))
