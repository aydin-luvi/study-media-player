"""Help menu: every keyboard shortcut on one page (F1), and About (version, license, where the
study data is kept, the open-source components the player is built on)."""
import html

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget
)

import config
from ui.custom_dialogs import apply_dark_title_bar, plain_tooltip
from i18n import tr, tr_later

# (section, [(keys, what it does)]) - keep in sync with MainWindow's menus and keyPressEvent
SHORTCUTS = [
    (tr_later("Playback"), [
        (tr_later("Space  /  K"), tr_later("Play / pause")),
        ("J  /  L", tr_later("Back / forward by the skip step (Settings, 10 s by default)")),
        ("←  /  →", tr_later("Back / forward 5 seconds")),
        ("↑  /  ↓", tr_later("Volume up / down")),
        ("M", tr_later("Mute / unmute")),
        ("]  /  [", tr_later("Speed +0.1× / −0.1×")),
        (">  /  <", tr_later("Speed +0.25× / −0.25×")),
        ("=", tr_later("Normal speed (1×)")),
        ("Shift+N  /  Shift+P", tr_later("Next / previous lesson")),
        ("Ctrl+R", tr_later("Random lesson (review)")),
    ]),
    (tr_later("Subtitles"), [
        ("V", tr_later("Next subtitle track (or off)")),
        ("Z  /  X", tr_later("Subtitles 0.1 s earlier / later")),
        ("Shift+Z  /  Shift+X", tr_later("Subtitles 1 s earlier / later")),
    ]),
    (tr_later("Notes"), [
        ("Alt+S", tr_later("Capture the current slide (frame) into a note")),
        ("1 … 9", tr_later("Quick note into notebook 1 … 9 of the course")),
        ("Ctrl+Enter", tr_later("Save the note you are typing")),
    ]),
    (tr_later("Views"), [
        ("W", tr_later("Notes Hub (press again to go back to the player)")),
        ("G", tr_later("Course grid (press again to go back to the player)")),
        ("P", tr_later("Show / hide the playlist")),
        ("N", tr_later("Show / hide the notes drawer")),
        (tr_later("F  /  F11  /  double-click"), tr_later("Fullscreen")),
        ("Esc", tr_later("Leave fullscreen")),
        ("Ctrl+0", tr_later("Window back to a normal size, fully on the screen")),
    ]),
    (tr_later("Files & settings"), [
        ("Ctrl+O", tr_later("Open video or audio files")),
        ("Ctrl+Shift+O", tr_later("Import a folder of lessons as a course")),
        ("Ctrl+N", tr_later("New course")),
        ("Ctrl+M", tr_later("Course manager (rename, relocate, merge, delete)")),
        ("Ctrl+,", tr_later("Settings")),
        ("F1", tr_later("This list")),
        ("Ctrl+Q", tr_later("Quit")),
    ]),
]

def mac_key_names(keys: str) -> str:
    """Qt maps Ctrl to the Command key and Alt to Option on a Mac; show the keys printed there."""
    return keys.replace("Ctrl+", "⌘ ").replace("Alt+", "⌥ ").replace("Shift+", "⇧ ")


_STYLE = """
QDialog { background-color: #0D1117; }
QLabel { color: #C9D1D9; background: transparent; }
QLabel#helpTitle { color: #FFFFFF; font-size: 17px; font-weight: bold; }
QLabel#helpSection { color: #58A6FF; font-size: 13px; font-weight: bold; padding-top: 6px; }
QLabel#helpKeys {
    color: #FFFFFF; background-color: #21262D; border: 1px solid #30363D; border-radius: 5px;
    padding: 3px 8px; font-size: 12px; font-weight: 600;
}
QLabel#helpText { font-size: 12px; }
QLabel#helpNote { color: #8B949E; font-size: 11px; }
QPushButton {
    background-color: #21262D; color: #C9D1D9; border: 1px solid #30363D; border-radius: 6px;
    padding: 6px 14px; font-size: 12px; font-weight: 600;
}
QPushButton:hover { background-color: #30363D; color: #FFFFFF; border-color: #58A6FF; }
QScrollArea { border: none; background: transparent; }
"""


def _close_row(dialog: QDialog, extra: list = ()) -> QHBoxLayout:
    row = QHBoxLayout()
    for btn in extra:
        row.addWidget(btn)
    row.addStretch()
    close = QPushButton(tr("Close"))
    close.setDefault(True)
    close.clicked.connect(dialog.accept)
    row.addWidget(close)
    return row


class ShortcutsDialog(QDialog):
    """All keyboard shortcuts, grouped."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Keyboard Shortcuts"))
        self.setStyleSheet(_STYLE)
        self.resize(620, 640)
        apply_dark_title_bar(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        title = QLabel(tr("⌨️ Keyboard shortcuts"))
        title.setObjectName("helpTitle")
        outer.addWidget(title)
        note = QLabel(tr("They work while the player window is active. While you type in a text field, "
                         "keys type text instead (Esc leaves the field)."))
        note.setObjectName("helpNote")
        note.setWordWrap(True)
        outer.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        row = 0
        self.rows = []
        for section, items in SHORTCUTS:
            head = QLabel(tr(section))
            head.setObjectName("helpSection")
            grid.addWidget(head, row, 0, 1, 2)
            row += 1
            for keys, text in items:
                k = QLabel(mac_key_names(tr(keys)) if config.IS_MACOS else tr(keys))
                k.setObjectName("helpKeys")
                k.setTextFormat(Qt.TextFormat.PlainText)
                t = QLabel(tr(text))
                t.setObjectName("helpText")
                t.setWordWrap(True)
                grid.addWidget(k, row, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(t, row, 1)
                self.rows.append((keys, text))
                row += 1
        grid.setRowStretch(row, 1)
        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)
        outer.addLayout(_close_row(self))


class AboutDialog(QDialog):
    """Version, license, privacy and where the data lives."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("About Study Media Player"))
        self.setStyleSheet(_STYLE)
        self.resize(560, 520)
        apply_dark_title_bar(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        title = QLabel(tr("🦉 Study Media Player {APP_VERSION}").format(APP_VERSION=config.APP_VERSION))
        title.setObjectName("helpTitle")
        lay.addWidget(title)

        data_root = str(config.LIBRARY_ROOT)
        self.data_root = data_root
        text = (
            tr("<p>A course-first video and audio player for studying: progress per lesson, "
               "timestamped notes with slide captures, notebooks and exports.</p>") +
            tr("<p><b>Your data stays on this computer.</b> The player has no account, sends nothing "
               "over the internet and collects no statistics. Notes, slides, progress and automatic "
               "backups are kept in your library folder (Settings &gt; Library Folder to move it):<br>"
               "{folder}</p>").format(folder=f"<code>{html.escape(data_root)}</code>") +
            "<p>Copyright © 2026 the Study Media Player authors.</p>" +     # the notice stays as written
            tr("<p><b>License:</b> GNU General Public License v3.0 or later. You may use, study, share "
               "and change it; copies and changed versions must stay under the same license. "
               "It comes with no warranty.</p>") +
            tr("<p><b>Built with:</b> Python, Qt 6 / PyQt6 (GPL v3), LibVLC and python-vlc "
               "(LGPL v2.1+, from the VideoLAN project), FFmpeg (thumbnails, LGPL/GPL) and "
               "SQLite.</p>")
        )
        body = QLabel(text)
        body.setTextFormat(Qt.TextFormat.RichText)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setObjectName("helpText")
        body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)   # not floating
        lay.addWidget(body, stretch=1)                                              # mid-dialog

        open_data = QPushButton(tr("📂 Open library folder"))
        open_data.setToolTip(plain_tooltip(data_root))
        open_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(data_root)))
        license_btn = QPushButton(tr("📜 License text"))
        license_btn.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl("https://www.gnu.org/licenses/gpl-3.0.html")))
        lay.addLayout(_close_row(self, [open_data, license_btn]))
