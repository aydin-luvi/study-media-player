# Architecture

Study Media Player is a PyQt6 desktop application on top of LibVLC (python-vlc), with a SQLite
database for the study library. One code base runs on Linux (Wayland and X11), Windows and macOS.

## Modules

| File | Role |
| :--- | :--- |
| `main.py` | Startup: picks the Qt backend (native Wayland / XCB), settles the library folder (`ui.library_setup.prepare_library`), single-instance guard, dependency checks, `database.initialize()`, signal handling, orderly teardown; `--check` prints what is installed |
| `library_location.py` | Where the library folder is (standard folder per OS, or the folder named in `library_location.json`), choosing a folder, moving a library (verified copy, slide paths re-pointed, old copy retired). Standard library only, no side effects on import |
| `notebook_links.py` | Picture links in notebooks (Markdown): written as a plain path when that is safe, as a file URL when the path has a space or a bracket (a Mac's `Application Support`, `C:/Users/student name`), read back in every stored form (`local_path`). Standard library only |
| `single_instance.py` | One running copy per data folder: `QLockFile` + private `QLocalServer`; a later launch hands over its files and `XDG_ACTIVATION_TOKEN`, then exits |
| `i18n.py` | The player's own texts in the user's language: `tr()` / `tr_n()` / `tr_later()`, the language chosen at startup (`STUDY_PLAYER_LANGUAGE`, the `ui_language` setting, the computer's language), month names, Qt's own translations. Standard library on import |
| `translations/` | One JSON file per language (`tr.json`: English text → Turkish text); `tools/translations.py` lists what is missing or wrong |
| `config.py` | Library paths (`LIBRARY_ROOT`, data/snapshots/thumbnails/log; `set_library_root`), VLC lookup per OS, `find_ffmpeg`, platform flags, extensions, playback speed limits, version, font substitutions |
| `database.py` | SQLite layer: schema + data migrations (and, at start, deleting thumbnails of lessons that are gone), backups (retention) / second copy (`run_offsite_backup`) / restore / recovery, relocate, course merge (`plan_course_merge` / `merge_courses`), exporters, notebooks (`get_notebooks`; id 0 = "Course Overview" in `course_notes`, others in `extra_notebooks`), `get_continue_lesson`, searches (`search_fold`: case ignored in every language, the Turkish I / ı / İ / i one letter; % and _ in a search are plain characters), course names (`course_title_in_use`; `create_playlist(unique_title=True)` numbers a folder's name when another course has it) |
| `course_document.py` | Course notes as an `.odt` (written directly as ODF: real headings, original slide files) |
| `vlc_player.py` | LibVLC wrapper (`VLCPlayer`): playback, resume, speed, subtitle tracks / delay / files, progress saving, snapshots (LibVLC's picture and file name over the video after a capture can be switched off in Settings; LibVLC reads that when it starts), safe shutdown, cue (`load_video(cue=True)`: the startup lesson paused on its resume frame); `VideoFrameSink` (frame mode) |
| `thumbnail_generator.py` | Background `QThread` running ffmpeg for 320x180 thumbnails + durations |
| `windows_integration.py` | Windows, per user: Start menu / desktop shortcuts (COM through ctypes, with the AppUserModelID the running player sets), "Open with" for media files and folders, the page in Default apps, the entry in Settings > Apps (`main.py --uninstall`); follows a moved program folder |
| `macos_integration.py` | macOS, per user: the player as an app in `~/Applications` (Launchpad, Spotlight, Dock, Finder's "Open With", a course folder dropped on its icon): an AppleScript applet compiled on the Mac by `osacompile`, its Info.plist / owl icon / start script written, signed again ad hoc; follows a moved player folder |
| `platform_utils.py` | Reveal-in-file-manager / open-folder for Windows, Linux (D-Bus FileManager1), macOS |
| `ui/main_window.py` | Main window, menus, shortcuts, view switching, media-key wiring, responsive header (`CourseComboBox`, `_fit_header`), window state / size (`_sync_layout_to_window_state`, `_check_window_fits`, Ctrl+0 `_fit_window_to_screen`) |
| `ui/video_widget.py` | The video surface: LibVLC's native window (window mode) or the painted frames of `VideoFrameSink` (frame mode); click / double-click gestures, the idle placeholder card |
| `ui/settings_dialog.py` | Settings (playback, progress rules, backups and the second copy, library folder; on Windows the Start menu / desktop / "Open with" switches, on macOS the app in the Applications folder) |
| `ui/custom_dialogs.py` | The themed dialogs (`DarkMessageBox`, `DarkInputDialog`), dark title bars, `app_icon()` |
| `ui/styles.py` | The dark theme: one application-wide Qt style sheet (`DARK_THEME`); repeated widgets such as note cards are styled by object name |
| `ui/controls_widget.py` | Controls bar over the video; hides its least needed controls in a narrow video area |
| `ui/speed_control.py` | Speed button + panel (0.25×–4×: quarter-step chips, fine slider, exact value) |
| `ui/subtitles.py` | `SubtitleController`: subtitle tracks, a file added by hand and the timing (per lesson), Off / language (for all lessons), characters of non-UTF-8 files, size; the Subtitles menu (CC button, Playback menu) and its keys V, Z, X; an added file can be removed and everything reset. On a Mac a lesson that shows subtitles is decoded on the processor (`vlc_player.SOFTWARE_DECODING_OPTIONS`): LibVLC 3 draws no subtitles into frame-mode video decoded on the graphics chip (VideoToolbox); the others keep the graphics chip |
| `ui/image_cache.py` | Downscaled images (slides, thumbnails) decoded on a worker pool, LRU-cached by path/mtime/size |
| `ui/mpris.py` | Linux MPRIS2 D-Bus service (headset / media keys, system media controls) |
| `ui/screen_inhibit.py` | Keeps the screen awake during a video: `org.freedesktop.ScreenSaver` (Linux frame mode), `caffeinate` (macOS), `SetThreadExecutionState` (Windows) |
| `ui/library_setup.py` | Welcome dialog (first start), "folder not available" dialog, Settings > Library Folder dialog, the move at startup (progress dialog, worker thread), `restart_application()` |
| `ui/offsite_backup.py` | Schedules the second copy (USB stick / cloud folder) on a daemon thread; warns once when it is overdue |
| `ui/playlist_widget.py` | Lesson list (item delegate), filters, sync |
| `ui/course_overview.py` | Course grid: icon-mode list view + `LessonCardDelegate` (paints only visible cards) |
| `ui/course_manager_dialog.py`, `ui/merge_courses_dialog.py` | Library manager (relocate, merge into); merge preview / confirmation |
| `ui/notes_widget.py`, `ui/smart_notes_workspace.py` | Notes drawer, Notes Hub, `NoteCardWidget`, `NoteCardList` (card reuse), `SlideThumbnail`, notebook editor |
| `ui/notebooks.py` | `NotebookPanel` (tabs + editor + 400 ms autosave) used by the drawer and the Notes Hub; `append_entry()` / `flush_all()` keep every view consistent |
| `ui/quick_note.py` | `QuickNoteBar`: keys 1-9 add a line to notebook 1-9 from a bar over the video |
| `ui/responsive_layouts.py` | `FlowLayout` / `TileGridLayout` (wrap instead of widening) and `VerticalListLayout` (a scrolling list is never wider than its viewport) |
| `ui/snapshot_editor_dialog.py` | Slide annotation studio |
| `ui/help_dialogs.py` | Keyboard shortcuts (F1; Mac key names on macOS) and About (license, library folder) |
| `start-windows.bat`, `start-macos.command`, `start-linux.sh` | Launchers: check Python and VLC, set up the Python packages in a private `.venv` (apt packages on Debian/Ubuntu), then start `main.py` |
| `tools/run_tests.sh` | The test suite (headless: offscreen + a private Xvfb display and D-Bus bus) |
| `tools/install_desktop_entry.sh` | Linux app-menu entry, "Open With" and the icon in every size (freedesktop icon theme) |
| `tools/safeguard_library.py` | Verified, read-only safety copy of a library (stdlib + `library_location.py` only); `--check` re-reads a copy on any system |
| `tools/migrate_windows_data.py` | Imports a library from a Windows install with path mapping (rehearsal by default) |
| `tools/translations.py` | Collects every `tr()` text of the program and the tools and compares them with `translations/<language>.json`: missing, unused, placeholders that differ, `tr()` at import time |
| `tools/make_screenshots.py` | README screenshots and the note animation (`note_demo.gif`: real key events, frames joined by ffmpeg) from the synthetic sample course (name the ones to redo: the sample videos differ by a few pixels each run) |
| `assets/` | The owl icon (`app_icon.png` 256 px, `app_icon.ico`), its small sizes in `icons/` (16-32 px: the same owl cropped tighter, so it stays recognisable), drop-down arrows |

## Rules that keep it correct

1. **Two video output modes** (`vlc_player.frame_output_wanted()`): *window mode* (Windows, X11:
   LibVLC draws into `video_widget.winId()`, the controls bar is a Tool window above it) and *frame
   mode* (native Wayland, macOS, offscreen tests: LibVLC decodes into `VideoFrameSink` buffers, Qt
   paints them, at most once per display refresh; a new frame repaints only the picture's
   rectangle, the whole area only when the picture changes place or shape, so the controls bar
   is not repainted for every frame; the controls bar is a child widget; the quick-note bar
   follows the same split). The desktop shows a tool window on its own, so the
   window-mode controls bar is only shown through `MainWindow._show_controls()`: never while the
   window is minimized or closing (a media key brought it up alone on the desktop), over the grid
   or Notes Hub, or while the desktop animates the window back from the taskbar
   (`RESTORE_ANIMATION_MS`; it arrived before the window on Windows). Wayland uses frame mode
   because GNOME renders XWayland windows at an integer scale and resamples them (blurry at
   125/150/175 %); macOS because an embedded NSView covers every Qt widget above it. In frame
   mode never call `video_widget.winId()` (a native child would cover the overlay), and never
   touch Qt or LibVLC from the sink's callbacks (LibVLC video thread). LibVLC keeps the screen
   awake only for a window of its own on Linux, so `ui/screen_inhibit.py` does it in Linux frame
   mode, on macOS and on Windows while a video plays. Window mode on native Wayland is never
   allowed (double title bar, misplaced controls).
2. **Never call LibVLC from a LibVLC event callback** (deadlock). Callbacks only emit the private
   queued signals in `VLCPlayer`; work happens on the Qt thread.
3. **Never touch LibVLC after `VLCPlayer.shutdown()`**: it swaps in `_ReleasedMediaPlayer`, and the
   teardown is time-boxed because `stop()` can block on a wedged audio stack.
4. **Stored paths may be Windows paths** (`E:\...`). Use `database._basename()` and
   `database._is_local_absolute()`; never `Path(stored).name` / `.parent` (on Linux that yields
   the whole string / `'.'`).
5. **Database access:** `with database.get_connection() as conn:` commits *and closes*. Take
   `database.create_automatic_backup(reason=...)` before any destructive operation, with a reason
   `pre_<what>` (`startup`/`auto` backups rotate after 30 plus one a week for 8 weeks and one a
   month for a year; `pre_` ones stay at least six months, the 10 newest always; Backup Now's
   `manual` ones until the user deletes them). Backups and the second copy are written with
   `VACUUM INTO` (`database._write_compact_copy`): without the empty pages of the database
   file, one self-contained file each. Integrity checking happens once in
   `initialize()`; Backup Now and Export (.zip) check what they wrote (SQLite's quick check, the
   archive read back against its checksums) before it gets its name. The second copy never
   creates the chosen folder (an unplugged USB stick must fail, not fill the system disk) and never
   deletes images there. An action that removes or
   resets study data asks with `DarkMessageBox.confirm_danger()` (red, named after the action,
   Cancel is the default, so Enter / Esc / ✕ never confirm; deleting a course with notes needs
   its name typed) and does nothing when its safety backup cannot be written
   (`ui.custom_dialogs.take_safety_backup()`). Lesson progress is recalculated only when the
   progress rules change in Settings, after saying how many lessons would lose progress.
   Removing the course or the lesson that is playing stops it first
   (`MainWindow._close_lesson_if_removed()`), and a note that cannot be saved stays in its box
   with an explanation (`notes_widget.save_note_or_explain`).
6. **Untrusted text:** file names, titles and notes are user/third-party data. HTML exports
   escape everything and carry a CSP; flash-card rows (`.tsv`) cannot gain a tab or line break; `QLabel`s showing
   note text, titles or file names use `PlainText` (a course called "HTML <p> basics" is shown as
   typed), and tooltips with titles, file names or folders go through
   `ui.custom_dialogs.plain_tooltip()`. `resolve_snapshot_path()` only ever returns image files
   inside the library (a stored path elsewhere is found by its file name in the library), never
   for names with ':' or control characters: the exporters cannot be made to embed other
   pictures of this computer. A stored picture path that leads to another
   computer (`\\server\share`, `//server/...`, `file://server/...`) is never opened unless it lies
   inside the library (`database.picture_reference_allowed()`; the notebook editor and the
   quick-note preview check it in `loadResource`): on Windows, opening one offers the user's
   sign-in to that server. The JSON export names no folders of this computer (file names, the
   pictures inside). The slide studio only draws on pictures inside the library
   (`database.is_library_image()`); picture files dropped into a notebook are copied in, like
   Insert Image does. SQLite read-only addresses are built with `Path.as_uri()`, and every
   connection runs with `trusted_schema` off. A subtitle file stored for a lesson reaches LibVLC
   only when it is a subtitle file on this computer, or on another computer inside the lesson's
   own folder (`ui.subtitles.subtitle_file_allowed()`).
7. **Notebook edits are debounced (400 ms):** call `flush_pending_saves()` before changing the
   course or notebook; pending edits remember their own course *and notebook*. Anything that
   changes a notebook outside its editor (quick note, "📋 Notebook" on a card) goes through
   `ui.notebooks.append_entry()`, which flushes every panel first; an export menu calls
   `ui.notebooks.flush_all()` when it opens (course exports include the notebooks). A hidden
   panel only marks itself stale and reloads when shown. Nothing in the panel header may change
   size while typing (the save status has a fixed size), or the tab row re-wraps and the editor
   jumps.
8. **Restores and imports validate first** (a backup with triggers, views or virtual tables,
   which the player never creates, is refused before its tables are read), keep this computer's
   second-copy settings (`database.LOCAL_SETTINGS`: a backup must not choose where the library is
   copied), check that everything they will write fits on the disk before replacing anything,
   swap atomically, never overwrite existing snapshots, skip a damaged picture instead of
   stopping halfway, and skip picture names a Windows path could escape with (`C:x.png`) or that
   name a Windows device (`NUL.png`). Before a restore the window saves what is open and stops
   the lesson (`MainWindow._before_restore`); afterwards the player always restarts, because
   views still open would write their old notebook text and positions over the restored data.
9. **Bind the video surface before playback:** `MainWindow._play_video()` calls
   `_bind_vlc_window()` first; otherwise LibVLC opens its own window.
10. **Tests destroy their windows** (`conftest.dispose()` / autouse cleanup): PyQt segfaults at
    exit when many top-level windows are left to the garbage collector.
11. **Line endings:** LF everywhere (`.gitattributes`), CRLF only for `.bat`.
12. **Signal handlers only schedule work** (`QTimer.singleShot(0, ...)`); application-wide event
    filters are removed in `closeEvent`, and `main()` destroys the window before exiting.
13. **One copy per data folder** (`single_instance.py`). Code that starts a replacement process
    must call `single_instance.release_active()` first.
14. **PyQt: hold Qt-created objects you connect lambdas to** (e.g. `nextPendingConnection()`), or
    the garbage collector silently disconnects the slot.
15. **Library-wide changes while a lesson plays** (merge): call `MainWindow._persist_study_state()`
    first, and re-point `player.current_video` before any nested event loop runs.
16. **Note lists never scroll sideways.** Rows of slides, tags and buttons use
    `ui/responsive_layouts.py`; scroll areas use `VerticalListLayout` + `vertical_only()`.
    Fixed-size buttons under the theme need `padding: 0px`.
17. **A lesson in the player is always started** (`load_video(cue=True)` for the startup lesson):
    LibVLC reports no time and has no picture for media that is only attached. Keyboard shortcuts
    are tested with real key events.
18. **Lists and views stay fast:** note lists reuse their cards (`NoteCardList`), build only the
    first screenful at once and switch their layout off while (re)filling; cards are built
    without a parent and never call `setVisible(True)` on a parentless widget (it becomes a
    top-level window). Images in lists come from `ui/image_cache.py`, never full-size decodes on
    the UI thread. Hidden views (grid, Notes Hub) refresh when shown. Per-widget style sheets are
    avoided in repeated widgets (the theme in `ui/styles.py` styles them by object name).
19. **Playback speed** is limited to `config.MIN_PLAYBACK_RATE`..`MAX_PLAYBACK_RATE` (0.25×–4×):
    LibVLC 3 outputs no sound outside that range (a test documents it). The speed is kept for
    the next lessons and saved as the `playback_speed` setting.
20. **The layout follows the window's real state, and the window fits its screen.** The desktop
    can enter or leave fullscreen and maximize on its own (GNOME, Ubuntu's Tiling Assistant:
    Super+arrow keys). `_toggle_fullscreen()` only requests a state; `changeEvent` →
    `_sync_layout_to_window_state()` switches between the fullscreen layout (video and controls
    only) and the normal one. A normal window larger than its screen, or as big as it (Tiling
    Assistant restores the fullscreen size after a fullscreen window was tiled; its resize corners
    are then off-screen), is resized by `_check_window_fits()` (450 ms after a resize, state or
    screen change; never more than once per 2 s). On Wayland the window has an explicit maximum
    size (16000x16000): with Qt's default, Qt announced "no maximum width" but a finite maximum
    height after a maximize, and GNOME then tiled the window without a width, so it stuck out past
    the screen edge. Ctrl+0 (View → Fit Window to Screen) shows the window again on Wayland (the
    compositor places it like a new window) and centres it elsewhere. The start size fits small
    screens (`default_window_size`). When video + playlist + notes drawer do not fit side by side,
    one side panel gives way to the other instead of being cut off.
21. **The library folder is settled before anything reads it.** `config` resolves it on import
    (`library_location.resolve()`: `STUDY_PLAYER_DATA_DIR`, else `library_location.json` in the
    standard folder, else the standard folder) and creates folders only when it is ready;
    `database` makes `backups/` in `initialize()`, not on import.
    `main()` runs `prepare_library()` (first start, unreachable folder, pending move) and then
    `config.set_library_root()` *before* importing `database`, `vlc_player` or UI modules: they
    read the paths on import. Code never writes a path of the library folder into settings; a
    moved library's slide paths are re-pointed by `library_location.rewrite_snapshot_paths()`
    (and `database.resolve_snapshot_path()` still finds a file by name). An unreachable folder is
    never replaced by a new, empty library without asking, and a parent folder that does not
    exist is never created (only the standard folder may get its parents). A move copies into a
    staging folder, checks every byte and the database (integrity check, row counts), switches
    `library_location.json`, then renames the old `data/` and `backups/` into
    `old library copy <date>/`. Changing the folder from Settings takes effect after
    `ui.library_setup.restart_application()`.
22. **Windows and Mac integration stay the user's own** (`windows_integration.py`,
    `macos_integration.py`). On Windows everything is per
    user (HKEY_CURRENT_USER, the user's Start menu and desktop), offered and never done silently
    (start-windows.bat asks once; Settings switches each part), and nothing is ever made the
    default player: Windows leaves that choice to the user ("Always", Default apps), and the
    player only registers so it can be chosen. Removing deletes only what the player made: shortcuts
    carrying its AppUserModelID, its own ProgID / verb / capabilities, its own value in other
    programs' `OpenWithProgids` keys (a key is deleted only when it is then empty). The program
    folder and the library are never deleted by Uninstall. Nothing is started from the current
    folder, which "Open with" sets to the opened file's folder (Downloads, say), where Windows
    looks first for a program started by name: `main.leave_document_folder()` makes file
    arguments absolute and moves to the program folder, Explorer is started by its full path, and
    `config.find_ffmpeg()` takes only an `ffmpeg.exe` from an absolute PATH folder.
    On a Mac the start file offers once to put an app into the user's own `~/Applications`
    (Settings switches it). A Mac lists only apps in Launchpad, the Dock and "Open With", and
    Finder hands an app its files as an Apple Event, so the app is an AppleScript applet
    (`on open` / `on run` / `on reopen`) that passes them to its `start-player.sh`, which starts
    `main.py` of the player folder (start-macos.command in Terminal when that is not set up). It
    is compiled on the Mac itself (nothing downloaded, so no quarantine), declares videos, audio
    and folders with the rank `Alternate` (offered, never the default), and is signed again ad
    hoc after its Info.plist, icon and script are written (they are part of the signature; the
    applet has no properties, so it never rewrites itself). It is built in a temporary folder and
    only then swapped in; an app of that name is replaced or removed only when it carries the
    player's bundle identifier.
23. **Texts the user reads go through `tr()`** (`i18n.py`), written in English with named
    `{placeholders}` (`tr("Delete “{title}”?").format(title=...)`), never pieced together from
    translated fragments (word order and endings differ: Turkish puts no ending on a course name,
    so sentences are phrased around it). `tr()` runs when a text is shown, never at import time:
    texts kept in module or class constants are marked with `tr_later()` and translated where
    shown. The language is chosen once before the first window is built, and a change in
    Settings applies after a restart (windows are not relabelled). Code never compares a shown
    text: choices carry their value as item data (`QComboBox.itemData`), dialog buttons are told
    apart by their role. Texts stored in the library stay as written (course and notebook names,
    the picture alt text `Screenshot` in notebooks); console output, logs and files written for
    other programs stay English. `tests/test_translations.py` fails on a text without a Turkish
    version, on different placeholders, on a `tr()` at import time, and on an English text in
    the main windows built in Turkish.
