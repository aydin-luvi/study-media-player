import html
import sys
from pathlib import Path
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame, QMessageBox,
    QGraphicsDropShadowEffect
)
from PyQt6.QtCore import Qt, QSize, QEvent
from PyQt6.QtGui import QIcon, QColor, QKeyEvent, QMouseEvent

import config
from i18n import tr


def plain_tooltip(text: str) -> str:
    """Tooltip text that Qt shows exactly as written. Qt guesses from the first line whether a
    tooltip is HTML, so a course or file named "<b>x</b>" (or with a huge <img>) would be rendered
    as formatting. Escaped inside a paragraph, it shows literally; line breaks stay."""
    return "<p>" + html.escape(text).replace("\n", "<br>") + "</p>"


def app_icon() -> QIcon:
    """The owl in every size there is: Qt picks the closest one for each place (16 px title bar,
    24-32 px task bar, large in the dock / Alt+Tab), instead of shrinking the 256 px picture."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        path = config.APP_ICON_SIZES_DIR / f"app_icon_{size}.png"
        if path.exists():
            icon.addFile(str(path), QSize(size, size))
    if config.APP_ICON_PNG_PATH.exists():
        icon.addFile(str(config.APP_ICON_PNG_PATH), QSize(256, 256))
    return icon


def apply_dark_title_bar(window):
    """Applies Windows 10/11 DWM dark title bar attribute if on Windows with 64-bit pointer safety."""
    if sys.platform == "win32" and window:
        try:
            if not window.isVisible() and not window.windowHandle():
                return
            import ctypes
            from ctypes import wintypes
            hwnd = int(window.winId())
            if not hwnd:
                return
            dwmapi = ctypes.WinDLL("dwmapi")
            DwmSetWindowAttribute = dwmapi.DwmSetWindowAttribute
            DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPCVOID, wintypes.DWORD]
            DwmSetWindowAttribute.restype = ctypes.c_long

            DWMWA_USE_IMMERSIVE_DARK_MODE_1 = 20
            DWMWA_USE_IMMERSIVE_DARK_MODE_2 = 19
            val = ctypes.c_int(1)
            res = DwmSetWindowAttribute(
                hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE_1, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res != 0:
                DwmSetWindowAttribute(
                    hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE_2, ctypes.byref(val), ctypes.sizeof(val)
                )
        except Exception:
            pass


class SmoothFramelessDialog(QDialog):
    """
    Base dialog providing frameless floating card design with butter-smooth dragging,
    drop shadow, and keyboard controls (Escape/Enter).
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._drag_pos = None

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.MouseButton.LeftButton:
            # Let the window manager move the window (required on Wayland, where a client cannot
            # position its own windows); fall back to moving it manually where unsupported.
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent):
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent):
        self._drag_pos = None
        event.accept()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)


class DarkInputDialog(SmoothFramelessDialog):
    """
    Modern frameless dark-themed input dialog replacing standard QInputDialog.
    Features Anatolian mascot branding, glowing active input, smooth 60fps dragging,
    and responsive keyboard navigation.
    """
    def __init__(self, parent=None, title=None, prompt=None, default_text="", echo=QLineEdit.EchoMode.Normal):
        super().__init__(parent)
        title = title or tr("New Course Playlist")
        prompt = prompt or tr("Enter Course / Subject Name:")
        self.setWindowTitle(title)
        self.setFixedWidth(480)
        self.setMinimumHeight(230)

        # Outer Layout for Drop Shadow padding
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(12, 12, 12, 12)

        self.card = QFrame(self)
        self.card.setObjectName("cardFrame")
        self.card.setStyleSheet("""
            QFrame#cardFrame {
                background-color: #1A1A1A;
                border: 1px solid #333333;
                border-radius: 12px;
            }
            QLabel#titleLabel {
                font-size: 14px;
                font-weight: 700;
                color: #FFFFFF;
            }
            QLabel#promptLabel {
                font-size: 13px;
                color: #CCCCCC;
                font-weight: 500;
            }
            QPushButton#closeBtn {
                background-color: transparent;
                color: #888888;
                border: none;
                border-radius: 6px;
                font-size: 14px;
                font-weight: bold;
                padding: 4px 8px;
            }
            QPushButton#closeBtn:hover {
                background-color: #E50914;
                color: #FFFFFF;
            }
            QLineEdit {
                background-color: #242424;
                color: #FFFFFF;
                border: 1.5px solid #404040;
                border-radius: 8px;
                padding: 9px 12px;
                font-size: 13px;
                selection-background-color: #E50914;
            }
            QLineEdit:focus {
                border: 1.5px solid #E50914;
                background-color: #282828;
            }
            QPushButton#primaryBtn {
                background-color: #E50914;
                color: #FFFFFF;
                font-weight: bold;
                border: none;
                border-radius: 7px;
                padding: 8px 22px;
                font-size: 13px;
                min-width: 80px;
            }
            QPushButton#primaryBtn:hover {
                background-color: #F40612;
            }
            QPushButton#primaryBtn:pressed {
                background-color: #B20710;
            }
            QPushButton#secondaryBtn {
                background-color: #2C2C2C;
                color: #CCCCCC;
                border: 1px solid #444444;
                border-radius: 7px;
                padding: 8px 18px;
                font-size: 13px;
                min-width: 75px;
            }
            QPushButton#secondaryBtn:hover {
                background-color: #383838;
                color: #FFFFFF;
            }
        """)

        # Soft floating shadow
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(0, 0, 0, 180))
        shadow.setOffset(0, 8)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(18, 14, 18, 16)
        card_layout.setSpacing(12)

        # Header Row with Mascot Icon and Close 'X' Button
        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        
        icon_lbl = QLabel("🦉")
        icon_lbl.setStyleSheet("font-size: 16px;")
        header_row.addWidget(icon_lbl)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("titleLabel")
        title_lbl.setTextFormat(Qt.TextFormat.PlainText)   # shown as given, never as HTML
        header_row.addWidget(title_lbl)
        header_row.addStretch()

        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.reject)
        header_row.addWidget(self.close_btn)

        card_layout.addLayout(header_row)

        # Prompt Label
        prompt_lbl = QLabel(prompt)
        prompt_lbl.setObjectName("promptLabel")
        prompt_lbl.setTextFormat(Qt.TextFormat.PlainText)
        prompt_lbl.setWordWrap(True)
        card_layout.addWidget(prompt_lbl)

        # Text Input Field
        self.input_edit = QLineEdit(default_text)
        self.input_edit.setEchoMode(echo)
        self.input_edit.returnPressed.connect(self.accept)
        card_layout.addWidget(self.input_edit)

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.setObjectName("secondaryBtn")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.ok_btn = QPushButton(tr("Confirm"))
        self.ok_btn.setObjectName("primaryBtn")
        self.ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.ok_btn)

        card_layout.addLayout(btn_row)
        outer_layout.addWidget(self.card)
        self.adjustSize()   # height follows the (wrapped) text

    def textValue(self) -> str:
        return self.input_edit.text().strip()

    @classmethod
    def getText(cls, parent=None, title=None, prompt=None, default_text="", echo=QLineEdit.EchoMode.Normal):
        dlg = cls(parent, title=title, prompt=prompt, default_text=default_text, echo=echo)
        dlg.input_edit.selectAll()
        dlg.input_edit.setFocus()
        res = dlg.exec()
        return dlg.textValue(), (res == QDialog.DialogCode.Accepted)


class DarkMessageBox(SmoothFramelessDialog):
    """
    Modern frameless dark-themed message and confirmation dialog.
    Provides smooth 60fps dragging, drop shadow, and clean responsive layout.
    """
    StandardButton = QMessageBox.StandardButton

    def __init__(self, parent=None, title=None, text="", icon_type="info", buttons=QMessageBox.StandardButton.Ok):
        super().__init__(parent)
        title = title or tr("Message")
        self.setWindowTitle(title)
        self.setFixedWidth(500)
        self.setMinimumHeight(220)
        self.buttons = buttons
        self.selected_button = QMessageBox.StandardButton.NoButton

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(12, 12, 12, 12)

        self.card = QFrame(self)
        self.card.setObjectName("cardFrame")
        self.card.setStyleSheet("""
            QFrame#cardFrame {
                background-color: #1A1A1A;
                border: 1px solid #333333;
                border-radius: 12px;
            }
            QLabel#titleLabel {
                font-size: 14px;
                font-weight: 700;
                color: #FFFFFF;
            }
            QLabel#textLabel {
                font-size: 13px;
                color: #DDDDDD;
                line-height: 1.4;
            }
            QPushButton#closeBtn {
                background-color: transparent;
                color: #888888;
                border: none;
                border-radius: 6px;
                font-size: 14px;
                font-weight: bold;
                padding: 4px 8px;
            }
            QPushButton#closeBtn:hover {
                background-color: #E50914;
                color: #FFFFFF;
            }
            QPushButton#primaryBtn {
                background-color: #E50914;
                color: #FFFFFF;
                font-weight: bold;
                border: none;
                border-radius: 7px;
                padding: 8px 20px;
                font-size: 13px;
                min-width: 80px;
            }
            QPushButton#primaryBtn:hover {
                background-color: #F40612;
            }
            QPushButton#primaryBtn:pressed {
                background-color: #B20710;
            }
            QPushButton#secondaryBtn {
                background-color: #2C2C2C;
                color: #CCCCCC;
                border: 1px solid #444444;
                border-radius: 7px;
                padding: 8px 18px;
                font-size: 13px;
                min-width: 75px;
            }
            QPushButton#secondaryBtn:hover {
                background-color: #383838;
                color: #FFFFFF;
            }
        """)

        # Soft floating shadow
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(0, 0, 0, 180))
        shadow.setOffset(0, 8)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(18, 14, 18, 16)
        card_layout.setSpacing(12)

        # Header Row
        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        
        badge_map = {
            "info": "ℹ️",
            "success": "✅",
            "warning": "⚠️",
            "question": "❓",
            "critical": "❌"
        }
        symbol = badge_map.get(icon_type, "ℹ️")
        
        badge_lbl = QLabel(symbol)
        badge_lbl.setStyleSheet("font-size: 18px;")
        header_row.addWidget(badge_lbl)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("titleLabel")
        title_lbl.setTextFormat(Qt.TextFormat.PlainText)   # shown as given, never as HTML
        header_row.addWidget(title_lbl)
        header_row.addStretch()

        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.reject)
        header_row.addWidget(self.close_btn)

        card_layout.addLayout(header_row)

        # Content Text
        text_lbl = QLabel(text)
        text_lbl.setObjectName("textLabel")
        text_lbl.setTextFormat(Qt.TextFormat.PlainText)   # messages carry file and course names
        text_lbl.setWordWrap(True)
        text_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(text_lbl)

        card_layout.addStretch()

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        # The buttons are told apart by what they stand for, never by their (translated) text
        self.cancel_button = self.yes_button = None
        if buttons & QMessageBox.StandardButton.Cancel or buttons & QMessageBox.StandardButton.No:
            no_role = (QMessageBox.StandardButton.No if buttons & QMessageBox.StandardButton.No
                       else QMessageBox.StandardButton.Cancel)
            no_btn = QPushButton(tr("No") if no_role == QMessageBox.StandardButton.No else tr("Cancel"))
            self.cancel_button = no_btn
            no_btn.setObjectName("secondaryBtn")
            no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            no_btn.clicked.connect(lambda: self._on_btn_clicked(no_role))
            btn_row.addWidget(no_btn)

        if buttons & QMessageBox.StandardButton.Yes or buttons & QMessageBox.StandardButton.Ok:
            yes_role = (QMessageBox.StandardButton.Yes if buttons & QMessageBox.StandardButton.Yes
                        else QMessageBox.StandardButton.Ok)
            yes_btn = QPushButton(tr("Yes") if yes_role == QMessageBox.StandardButton.Yes else tr("OK"))
            self.yes_button = yes_btn
            yes_btn.setObjectName("primaryBtn")
            yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            yes_btn.clicked.connect(lambda: self._on_btn_clicked(yes_role))
            btn_row.addWidget(yes_btn)

        card_layout.addLayout(btn_row)
        self._card_layout, self._btn_row = card_layout, btn_row
        outer_layout.addWidget(self.card)
        self.adjustSize()   # height follows the (wrapped) text

    def accept(self):
        if self.selected_button == QMessageBox.StandardButton.NoButton:
            self.selected_button = QMessageBox.StandardButton.Yes if (self.buttons & QMessageBox.StandardButton.Yes) else QMessageBox.StandardButton.Ok
        super().accept()

    def reject(self):
        if self.selected_button == QMessageBox.StandardButton.NoButton:
            self.selected_button = QMessageBox.StandardButton.No if (self.buttons & QMessageBox.StandardButton.No) else QMessageBox.StandardButton.Cancel
        super().reject()

    def _on_btn_clicked(self, btn_type):
        self.selected_button = btn_type
        if btn_type in (QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Ok):
            super().accept()
        else:
            super().reject()

    @classmethod
    def information(cls, parent, title, text):
        dlg = cls(parent, title=title, text=text, icon_type="info", buttons=QMessageBox.StandardButton.Ok)
        dlg.exec()
        return QMessageBox.StandardButton.Ok

    @classmethod
    def warning(cls, parent, title, text):
        dlg = cls(parent, title=title, text=text, icon_type="warning", buttons=QMessageBox.StandardButton.Ok)
        dlg.exec()
        return QMessageBox.StandardButton.Ok

    @classmethod
    def critical(cls, parent, title, text):
        dlg = cls(parent, title=title, text=text, icon_type="critical", buttons=QMessageBox.StandardButton.Ok)
        dlg.exec()
        return QMessageBox.StandardButton.Ok

    @classmethod
    def question(cls, parent, title, text, buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) -> QMessageBox.StandardButton:
        dlg = cls(parent, title=title, text=text, icon_type="question", buttons=buttons)
        dlg.exec()
        return dlg.selected_button

    @classmethod
    def confirm_danger(cls, parent, title, text, action_text, confirm_text=None) -> bool:
        """True only if the user pressed the red `action_text` button (see DangerConfirmDialog)."""
        dlg = DangerConfirmDialog(parent, title, text, action_text, confirm_text)
        dlg.exec()
        return dlg.confirmed


class DangerConfirmDialog(DarkMessageBox):
    """Confirmation for actions that remove or reset study data: a red frame, the action named on
    its own red button, and Cancel as the default. Enter, Esc and the window's ✕ cancel, so a key
    pressed by habit never deletes anything. For the biggest losses (`confirm_text`, e.g. a course
    title) the button works only once that text has been typed."""

    def __init__(self, parent, title, text, action_text, confirm_text=None):
        super().__init__(parent, title=title, text=text, icon_type="warning",
                         buttons=QMessageBox.StandardButton.Cancel)
        self.confirmed = False
        self.card.setStyleSheet(self.card.styleSheet() + """
            QFrame#cardFrame { border: 2px solid #E50914; }
            QPushButton#dangerBtn {
                background-color: #B20710; color: #FFFFFF; font-weight: bold; border: none;
                border-radius: 7px; padding: 8px 18px; font-size: 13px; min-width: 80px;
            }
            QPushButton#dangerBtn:hover { background-color: #E50914; }
            QPushButton#dangerBtn:disabled { background-color: #3A1A1A; color: #8A6A6A; }
            QLineEdit#confirmEdit {
                background-color: #0D1117; color: #FFFFFF; border: 1px solid #5A1E1E;
                border-radius: 6px; padding: 6px 8px; font-size: 13px;
            }
        """)
        self.confirm_edit = None
        self._confirm_text = (confirm_text or "").strip()
        if self._confirm_text:
            prompt = QLabel(tr("To confirm, type: {confirm_text}").format(confirm_text=self._confirm_text))
            prompt.setTextFormat(Qt.TextFormat.PlainText)       # course titles are user data
            prompt.setWordWrap(True)
            prompt.setObjectName("textLabel")
            self.confirm_edit = QLineEdit()
            self.confirm_edit.setObjectName("confirmEdit")
            self.confirm_edit.setPlaceholderText(self._confirm_text)
            index = self._card_layout.indexOf(self._btn_row)
            if index > 0 and self._card_layout.itemAt(index - 1).spacerItem() is not None:
                index -= 1                        # right under the text, above the stretch
            self._card_layout.insertWidget(index, prompt)
            self._card_layout.insertWidget(index + 1, self.confirm_edit)
        self.action_button = QPushButton(action_text)
        self.action_button.setObjectName("dangerBtn")
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_button.setAutoDefault(False)          # Enter never presses it
        self.action_button.clicked.connect(self._on_confirmed)
        self._btn_row.addWidget(self.action_button)
        self.cancel_button.setDefault(True)
        if self.confirm_edit is not None:
            self.action_button.setEnabled(False)
            self.confirm_edit.textChanged.connect(self._check_typed)
            self.confirm_edit.installEventFilter(self)
        self.adjustSize()

    def showEvent(self, event):
        super().showEvent(event)
        (self.confirm_edit or self.cancel_button).setFocus()

    def eventFilter(self, obj, event):
        """Enter in the text field: having typed the name is a deliberate answer, so it confirms;
        with anything else typed it does nothing (it used to reach the default button, Cancel,
        and the dialog closed without a word after the user had typed the name)."""
        if (obj is self.confirm_edit and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            self._on_confirmed()
            return True
        return super().eventFilter(obj, event)

    def _check_typed(self, typed: str):
        self.action_button.setEnabled(" ".join(typed.split()).casefold()
                                      == " ".join(self._confirm_text.split()).casefold())

    def _on_confirmed(self):
        if self.action_button.isEnabled():
            self.confirmed = True
            QDialog.accept(self)

    def accept(self):
        """Any route to "accept" but the red button cancels."""
        if not self.confirmed:
            self.reject()
            return
        QDialog.accept(self)


def take_safety_backup(parent, reason: str, title: str) -> bool:
    """Saves a safety backup (kept six months or longer: database.safety_backups_to_prune) before
    study data is removed or reset. False, after telling the user, when it could not be written:
    then nothing is changed.
    `database` is imported here, not at the top: these dialogs are also shown before the library
    folder is settled (rule 21)."""
    import database
    if database.create_automatic_backup(reason=reason):
        return True
    DarkMessageBox.warning(parent, title, tr("The safety backup could not be saved (is the disk full?), "
                              "so nothing was changed."))
    return False


def ask_course_name(parent, title: str, prompt: str, default_text: str = "", except_id: int = None):
    """A course name typed by the user, or None when cancelled. A name another course already
    has (case and the Turkish I ignored) is allowed only after saying so, because the two courses
    then cannot be told apart in the course lists; "Choose Another Name" (the default) opens the
    field again with the typed text."""
    import database
    text = default_text
    while True:
        name, ok = DarkInputDialog.getText(parent, title, prompt, default_text=text)
        name = (name or "").strip()
        if not ok or not name:
            return None
        if not database.course_title_in_use(name, except_id=except_id):
            return name
        box = DarkMessageBox(parent, title=tr("Name Already Used"),
                             text=tr("Another course is already called “{name}”. Two courses with "
                                     "the same name are hard to tell apart in the course lists.\n\n"
                                     "Use this name anyway?").format(name=name),
                             icon_type="question",
                             buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.yes_button.setText(tr("Use This Name"))
        box.yes_button.setAutoDefault(False)
        box.cancel_button.setText(tr("Choose Another Name"))
        box.cancel_button.setDefault(True)
        box.adjustSize()
        box.exec()
        if box.selected_button == QMessageBox.StandardButton.Yes:
            return name
        text = name


def export_start_path(file_name: str = "") -> str:
    """Where a Save / Choose Folder dialog for an export starts: the user's Documents folder (as
    the system names it: QStandardPaths, so a Documents folder moved to OneDrive is found), else
    the home folder. A bare file name started in the current folder - the program folder, so an
    export saved there was deleted with it when a new version replaced that folder."""
    from PyQt6.QtCore import QStandardPaths
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
                  or Path.home())
    if not folder.is_dir():
        folder = Path.home()
    return str(folder / file_name) if file_name else str(folder)
