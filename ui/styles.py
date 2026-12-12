"""
Dark theme (Qt style sheet) for Study Media Player.
"""
from config import ASSETS_DIR

_BASE_DARK_THEME = """
/* Global Application Styling */
QMainWindow, QWidget#centralWidget {
    background-color: #0F0F0F;
    color: #F1F1F1;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif;
    font-size: 13px;
}

QWidget {
    background-color: transparent;
    color: #F1F1F1;
    selection-background-color: #CC0000;
    selection-color: #FFFFFF;
}

/* Tooltips */
QToolTip {
    background-color: #1F1F1F;
    color: #FFFFFF;
    border: 1px solid #3F3F3F;
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 500;
}

/* Menu Bar */
QMenuBar {
    background-color: #000000;
    color: #E0E0E0;
    border-bottom: 1px solid #1C1C1C;
    padding: 2px 6px;
}

QMenuBar::item {
    background: transparent;
    padding: 6px 12px;
    border-radius: 4px;
}

QMenuBar::item:selected {
    background-color: #222222;
    color: #FFFFFF;
}

QMenu {
    background-color: #1A1A1A;
    color: #F1F1F1;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: #2A2A2A;
    color: #FFFFFF;
}

QMenu::item:disabled {
    color: #6E6E6E;
}

QMenu::separator {
    height: 1px;
    background: #2D2D2D;
    margin: 4px 6px;
}

/* Standard Buttons */
QPushButton {
    background-color: #242424;
    color: #F1F1F1;
    border: 1px solid #383838;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
    outline: none;
}

QPushButton:hover {
    background-color: #333333;
    border-color: #4F4F4F;
    color: #FFFFFF;
}

QPushButton:pressed {
    background-color: #1A1A1A;
}

QPushButton:disabled {
    background-color: #161616;
    color: #555555;
    border-color: #222222;
}

/* Top Header Bar */
QFrame#headerFrame, QWidget#headerFrame {
    background-color: #121212;
    border-bottom: 1px solid #222222;
    padding: 6px 16px;
}

/* Top Navigation Segmented View Buttons (▶ Player, 📝 Notes Hub, ⊞ Grid) */
QPushButton#topNavBtn {
    background-color: #1F1F1F;
    color: #AAAAAA;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 600;
    outline: none;
    min-height: 18px;
}

QPushButton#topNavBtn:hover {
    background-color: #2C2C2C;
    color: #FFFFFF;
    border-color: #4A4A4A;
}

QPushButton#topNavBtn:checked {
    background-color: #FF0000;
    color: #FFFFFF;
    border: 1px solid #FF0000;
    font-weight: bold;
}

/* Header Action Buttons (+ Course, ⚙️ Manage) */
QPushButton#headerActionBtn {
    background-color: #202020;
    color: #E0E0E0;
    border: 1px solid #383838;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 500;
    outline: none;
}

QPushButton#headerActionBtn:hover {
    background-color: #2E2E2E;
    color: #FFFFFF;
    border-color: #4F4F4F;
}

/* Sidebar Toggle Buttons (Playlist, Notes) */
QPushButton#sidebarToggleBtn {
    background-color: #1F1F1F;
    color: #AAAAAA;
    border: 1px solid #333333;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
    outline: none;
}

QPushButton#sidebarToggleBtn:hover {
    background-color: #2C2C2C;
    color: #FFFFFF;
    border-color: #4A4A4A;
}

QPushButton#sidebarToggleBtn:checked {
    background-color: #2B3A4A;
    color: #3EA6FF;
    border: 1px solid #3EA6FF;
    font-weight: bold;
}

/* Primary action button (red accent) */
QPushButton#primaryButton {
    background-color: #CC0000;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    font-weight: 600;
    padding: 7px 16px;
    outline: none;
}

QPushButton#primaryButton:hover {
    background-color: #FF0000;
    color: #FFFFFF;
}

QPushButton#primaryButton:pressed {
    background-color: #990000;
    color: #FFFFFF;
}

/* Accent Green Button */
QPushButton#successButton {
    background-color: #008744;
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    font-weight: 600;
    padding: 7px 16px;
}

QPushButton#successButton:hover {
    background-color: #00B050;
}

/* Big Circular Play / Pause Action Button */
QPushButton#playButton {
    background-color: #CC0000;
    color: #FFFFFF;
    border: none;
    border-radius: 20px;
    outline: none;
    padding: 0px;
}

QPushButton#playButton:focus {
    color: #FFFFFF;
    outline: none;
    border: none;
}

QPushButton#playButton:hover {
    background-color: #FF0000;
    color: #FFFFFF;
}

QPushButton#playButton:pressed {
    background-color: #990000;
    color: #FFFFFF;
}

/* Media Control Action Buttons (Prev, Next, Volume, Fullscreen) */
QPushButton#mediaControlBtn {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px 6px;
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 600;
    outline: none;
}

/* Header Sync Action Button in Playlist Sidebar */
QPushButton#headerSyncBtn {
    background-color: #242428;
    color: #CCCCCC;
    border: 1px solid #383842;
    border-radius: 5px;
    font-size: 11px;
    font-weight: 600;
    padding: 3px 9px;
}
QPushButton#headerSyncBtn:hover {
    background-color: #2E2E36;
    border-color: #E50914;
    color: #FFFFFF;
}
QPushButton#headerSyncBtn:pressed {
    background-color: #1A1A1E;
}

QPushButton#mediaControlBtn:hover {
    background-color: rgba(255, 255, 255, 0.18);
    color: #FFFFFF;
}

QPushButton#mediaControlBtn:pressed {
    background-color: rgba(255, 255, 255, 0.3);
}

/* Media Skip Buttons (⟲ 10s, 10s ⟳) */
QPushButton#mediaSkipBtn {
    background-color: rgba(255, 255, 255, 0.1);
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-radius: 6px;
    padding: 3px 6px;
    color: #FFFFFF;
    font-size: 11.5px;
    font-weight: 600;
    outline: none;
}

QPushButton#mediaSkipBtn:hover {
    background-color: rgba(255, 255, 255, 0.22);
    border-color: rgba(255, 255, 255, 0.35);
    color: #FFFFFF;
}

QPushButton#mediaSkipBtn:pressed {
    background-color: rgba(255, 255, 255, 0.35);
}

/* Playback Speed Selector */
QComboBox#speedCombo {
    background-color: rgba(26, 26, 26, 0.75);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 6px;
    padding: 2px 6px;
    font-size: 12px;
    font-weight: 600;
}

QComboBox#speedCombo:hover {
    background-color: rgba(45, 45, 45, 0.85);
    border-color: rgba(255, 255, 255, 0.4);
}

QComboBox#speedCombo::drop-down {
    border: none;
    width: 0px;
}

/* Autoplay Toggle Button */
QPushButton#autoplayBtn {
    background-color: rgba(255, 255, 255, 0.12);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 14px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
    outline: none;
}

QPushButton#autoplayBtn:hover {
    background-color: rgba(255, 255, 255, 0.22);
}

QPushButton#autoplayBtn:checked {
    background-color: #CC0000;
    border: 1px solid #FF0000;
    color: #FFFFFF;
}

/* Subtitles button (CC); highlighted while a subtitle track is shown */
QPushButton#subtitlesBtn {
    background-color: rgba(255, 255, 255, 0.12);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 14px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: 700;
    outline: none;
}

QPushButton#subtitlesBtn:hover {
    background-color: rgba(255, 255, 255, 0.22);
}

QPushButton#subtitlesBtn:checked {
    background-color: #CC0000;
    border: 1px solid #FF0000;
    color: #FFFFFF;
}

/* Playback speed button (ui/speed_control.py); highlighted while not at normal speed */
QPushButton#speedButton {
    background-color: rgba(255, 255, 255, 0.12);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 0.2);
    border-radius: 14px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 700;
    outline: none;
}

QPushButton#speedButton:hover {
    background-color: rgba(255, 255, 255, 0.22);
}

QPushButton#speedButton[changed="yes"] {
    color: #79C0FF;
    border: 1px solid #58A6FF;
}

/* Volume Slider */
QSlider#volumeSlider::groove:horizontal {
    height: 4px;
    background: rgba(255, 255, 255, 0.3);
    border-radius: 2px;
}

QSlider#volumeSlider::sub-page:horizontal {
    background: #3EA6FF;
    border-radius: 2px;
}

QSlider#volumeSlider::handle:horizontal {
    background: #FFFFFF;
    border: 1px solid #3EA6FF;
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}

QSlider#volumeSlider::handle:horizontal:hover {
    background: #3EA6FF;
    border-color: #FFFFFF;
}

/* Text Inputs & Search Boxes */
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #121212;
    color: #F1F1F1;
    border: 1px solid #303030;
    border-radius: 6px;
    padding: 6px 10px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #3EA6FF;
    background-color: #0A0A0A;
}

/* Standard Combo Boxes */
QComboBox {
    background-color: #242424;
    color: #F1F1F1;
    border: 1px solid #383838;
    border-radius: 6px;
    padding: 5px 28px 5px 12px;
    min-width: 70px;
}

QComboBox:hover {
    background-color: #2E2E2E;
    border-color: #4F4F4F;
}

QComboBox:disabled {
    background-color: #1A1A1A;
    color: #5A5A5A;
    border-color: #2A2A2A;
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: none;
}

QComboBox::down-arrow {
    image: url("__ARROW_IMG__");
    width: 12px;
    height: 12px;
    margin-right: 8px;
}

QComboBox::down-arrow:hover {
    image: url("__ARROW_HOVER_IMG__");
}

/* Number boxes (speed, Settings, slide studio): visible up / down arrows on every dark box;
   the boxes themselves keep the colours their dialogs give them */
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border;
    width: 18px;
    border: none;
    border-left: 1px solid rgba(255, 255, 255, 0.12);
    background: transparent;
}
QAbstractSpinBox::up-button {
    subcontrol-position: top right;
    border-top-right-radius: 4px;
}
QAbstractSpinBox::down-button {
    subcontrol-position: bottom right;
    border-bottom-right-radius: 4px;
}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {
    background: rgba(255, 255, 255, 0.10);
}
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {
    background: rgba(255, 255, 255, 0.18);
}
QAbstractSpinBox::up-arrow {
    image: url("__UP_ARROW_IMG__");
    width: 12px;
    height: 12px;
}
QAbstractSpinBox::up-arrow:hover {
    image: url("__UP_ARROW_HOVER_IMG__");
}
QAbstractSpinBox::down-arrow {
    image: url("__ARROW_IMG__");
    width: 12px;
    height: 12px;
}
QAbstractSpinBox::down-arrow:hover {
    image: url("__ARROW_HOVER_IMG__");
}

QComboBox#courseCombo {
    background-color: #1E1E1E;
    color: #FFFFFF;
    border: 1px solid #383838;
    border-radius: 7px;
    padding: 6px 30px 6px 12px;
    font-size: 13px;
    font-weight: 600;
}

QComboBox#courseCombo:hover {
    background-color: #282828;
    border-color: #555555;
}

/* A ticked box shows a tick (the dialogs colour the box red; without a tick, red alone was hard
   to read as "on") */
QCheckBox::indicator:checked {
    image: url("__CHECK_IMG__");
}

/* Buttons that open a menu carry their own "▾" in the label; Qt's extra arrow in the corner
   made it two */
QPushButton::menu-indicator {
    image: none;
    width: 0px;
}

/* Drop-down lists open as a plain list under (or above) the box, every choice fully shown. Qt's
   default here put the list over the box with scroll arrows, and the list's padding was not
   counted in its height: the last choice ("Every week") was cut in half (2026-12-11). Spacing
   goes on the items, which Qt does count. */
QComboBox {
    combobox-popup: 0;
}

QComboBox QAbstractItemView {
    background-color: #1A1A1A;
    color: #F1F1F1;
    border: 1px solid #383838;
    selection-background-color: #CC0000;
    selection-color: #FFFFFF;
    padding: 0px;
    outline: none;
}

QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 0px 10px;
}

QComboBox QAbstractItemView::item:selected {
    background-color: #CC0000;
    color: #FFFFFF;
}

/* Progress Bars */
QProgressBar {
    background-color: #272727;
    border: none;
    border-radius: 4px;
    height: 8px;
    text-align: center;
    color: transparent;
}

QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FF0000, stop:1 #FF4E45);
    border-radius: 4px;
}

/* Course Progress Bar */
QProgressBar#courseProgressBar {
    height: 10px;
    border-radius: 5px;
    background-color: #1F1F1F;
}

QProgressBar#courseProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00E676, stop:1 #00B0FF);
    border-radius: 5px;
}

/* List Widgets & Scroll Areas */
QListWidget {
    background-color: #121212;
    border: 1px solid #242424;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}

QListWidget::item {
    background-color: #181818;
    border: 1px solid #242424;
    border-radius: 6px;
    margin: 3px 2px;
    padding: 4px;
}

QListWidget::item:hover {
    background-color: #222222;
    border-color: #383838;
}

QListWidget::item:selected {
    background-color: #262626;
    border-color: #FF0000;
}

/* Scrollbars */
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 0px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #3A3A3A;
    min-height: 24px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #5A5A5A;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    width: 0px;
    height: 0px;
    background: transparent;
    border: none;
}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
    border: none;
}

QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 0px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background: #3A3A3A;
    min-width: 24px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal:hover {
    background: #5A5A5A;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
    height: 0px;
    background: transparent;
    border: none;
}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
    border: none;
}

/* Filter Tab Pills (All, In Progress, Unwatched, Done, Scope Tabs) */
QPushButton#filterPill {
    background-color: #21262D;
    color: #C9D1D9;
    border: 1px solid #30363D;
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
    outline: none;
    min-height: 20px;
}

QPushButton#filterPill:hover {
    background-color: #30363D;
    color: #FFFFFF;
    border-color: #58A6FF;
}

QPushButton#filterPill:checked {
    background-color: #1F6FEB;
    color: #FFFFFF;
    border: 1px solid #388BFD;
    font-weight: bold;
}

QPushButton#filterPill:checked:hover {
    background-color: #388BFD;
    color: #FFFFFF;
    border: 1px solid #58A6FF;
}

/* Video Player Container */
QFrame#videoContainer {
    background-color: #000000;
    border: none;
    border-radius: 0px;
}

/* Playback Controls Panel */
QFrame#controlsFrame, QWidget#controlsFrame {
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 0px;
}

/* Sidebar Panels */
QFrame#sidebarFrame {
    background-color: #14171E;
    border: none;
    border-left: 1px solid #222936;
    border-radius: 0px;
    padding: 6px;
}

/* Draggable Splitters. No highlight on hover: the resize cursor already shows that the line can
   be dragged, and a blue flash every time the pointer crossed it was distracting. Only while
   the line is being dragged does it turn a quiet grey. */
QSplitter::handle:horizontal {
    background-color: #121212;
    width: 4px;
    margin: 0px;
    border: none;
}

QSplitter::handle:horizontal:pressed {
    background-color: #3A3A3A;
}
"""


def _note_card_style() -> str:
    """Note cards (ui/smart_notes_workspace.NoteCardWidget), styled by object name. Part of the
    application theme: a style sheet set on every card (and on ~15 of its children) made
    building a notes list ~30 % slower (measured 2026-11-29)."""
    tag = "QLabel#noteTag[kind=\"{k}\"] {{ background-color: {bg}; color: {fg}; }}"
    slide = ("QPushButton#slideBtn[kind=\"{k}\"] {{ background-color: {bg}; color: {fg}; border: 1px solid {b}; }}"
             "QPushButton#slideBtn[kind=\"{k}\"]:hover {{ background-color: {hbg}; color: {hfg}; border-color: {hb}; }}")
    return "\n".join([
        "QFrame#noteCard { background-color: #1A1A1A; border: 1px solid #2C2C2C; border-radius: 8px; padding: 6px; }",
        "QFrame#noteCard:hover { border: 1px solid #444444; background-color: #1E1E1E; }",
        "QPushButton#noteTsBtn { background-color: #CC0000; color: #FFFFFF; border: none; border-radius: 4px;"
        " font-weight: bold; font-size: 11px; padding: 3px 8px; }",
        "QPushButton#noteTsBtn:hover { background-color: #FF0000; }",
        "QPushButton#noteEditBtn { background-color: #21262D; color: #C9D1D9; border: 1px solid #30363D;"
        " border-radius: 4px; padding: 3px 8px; font-size: 11px; font-weight: bold; }",
        "QPushButton#noteEditBtn:hover { background-color: #30363D; color: #58A6FF; }",
        "QPushButton#noteDelBtn { color: #8B949E; font-size: 12px; font-weight: bold; background: transparent;"
        " border: none; border-radius: 3px; padding: 0px; }",
        "QPushButton#noteDelBtn:hover { color: #FF5252; background-color: rgba(255, 82, 82, 0.18); }",
        "QLabel#noteVideoTitle { color: #8B949E; font-size: 11px; padding: 1px 0; border: none; background: transparent; }",
        "QLabel#noteTag { padding: 2px 6px; border: none; border-radius: 3px; font-size: 10px; font-weight: bold; }",
        tag.format(k="entry", bg="#133820", fg="#00E676"),
        tag.format(k="exit", bg="#381515", fg="#FF5252"),
        tag.format(k="important", bg="#423000", fg="#FFD54F"),
        tag.format(k="formula", bg="#261E3D", fg="#B388FF"),
        tag.format(k="exam", bg="#3B1212", fg="#FF8A80"),
        tag.format(k="other", bg="#1E2D3D", fg="#80D8FF"),
        "QPushButton#noteAddSlideBtn { background-color: #1F6FEB; color: #FFFFFF; border: none; border-radius: 4px;"
        " padding: 3px 8px; font-size: 10px; font-weight: bold; }",
        "QPushButton#noteAddSlideBtn:hover { background-color: #388BFD; }",
        "QPushButton#noteNotebookBtn { background-color: #21262D; color: #58A6FF; border: 1px solid #30363D;"
        " border-radius: 4px; padding: 3px 8px; font-size: 10px; font-weight: bold; }",
        "QPushButton#noteNotebookBtn:hover { background-color: #30363D; color: #79C0FF; }",
        "QLabel#noteBody { color: #F1F1F1; font-size: 13px; padding: 2px; border: none; background: transparent; }",
        "QPushButton#slideBtn { font-weight: bold; border-radius: 4px; }",
        "QPushButton#slideBtn[compact=\"no\"] { font-size: 11px; padding: 3px 8px; }",
        "QPushButton#slideBtn[compact=\"yes\"] { font-size: 10px; padding: 2px 6px; }",
        slide.format(k="copy", bg="#21262D", fg="#C9D1D9", b="#30363D", hbg="#30363D", hfg="#58A6FF", hb="#30363D"),
        slide.format(k="annotate", bg="#1E2D3D", fg="#80D8FF", b="#285065", hbg="#263B4F", hfg="#FFFFFF", hb="#285065"),
        slide.format(k="remove", bg="transparent", fg="#8B949E", b="#30363D", hbg="transparent", hfg="#FF7B72", hb="#FF7B72"),
    ])




def get_dark_theme() -> str:
    """Returns the dark theme stylesheet with dynamically resolved asset paths."""
    arrow_p = (ASSETS_DIR / "dropdown_arrow.png").resolve().as_posix()
    arrow_hover_p = (ASSETS_DIR / "dropdown_arrow_hover.png").resolve().as_posix()
    up_p = (ASSETS_DIR / "spin_up_arrow.png").resolve().as_posix()
    up_hover_p = (ASSETS_DIR / "spin_up_arrow_hover.png").resolve().as_posix()
    check_p = (ASSETS_DIR / "check_mark.png").resolve().as_posix()
    base = (_BASE_DARK_THEME.replace("__ARROW_IMG__", arrow_p).replace("__ARROW_HOVER_IMG__", arrow_hover_p)
            .replace("__UP_ARROW_IMG__", up_p).replace("__UP_ARROW_HOVER_IMG__", up_hover_p)
            .replace("__CHECK_IMG__", check_p))
    return base + "\n/* Note cards */\n" + _note_card_style() + "\n"

DARK_THEME = get_dark_theme()

