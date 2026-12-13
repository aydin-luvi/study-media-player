"""Quick note: a small rounded bar over the bottom of the video for adding a line to a notebook
without opening the notes drawer.

While watching, keys 1-9 open notebook 1-9 of the course (the order of the notebook tabs). The
bar shows the end of that notebook (scroll up to read more) with the cursor ready below it:
Enter adds the text as a new paragraph and closes the bar, Shift+Enter starts a new line, Esc
closes it and keeps what was typed for the next time. The video keeps playing.

Frame mode (native Wayland): a child widget of the video, painted by Qt. Window mode (X11,
Windows): LibVLC draws into a native window, so the bar is a frameless tool window above it -
the same split as the controls bar.
"""
from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QTextCursor, QTextDocument
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QTextBrowser, QVBoxLayout,
                             QWidget)

import database
import notebook_links
from ui import notebooks
from ui.image_cache import source_size
from i18n import tr

CARD_RADIUS = 14
MAX_WIDTH = 720
PREVIEW_MAX_HEIGHT = 120
CONFIRM_MS = 1100
MESSAGE_MS = 2600


class _PreviewBrowser(QTextBrowser):
    """The notebook preview; pictures on another computer are not opened
    (ui.image_cache.blocked_picture_url)."""

    def loadResource(self, kind, url):
        from ui.image_cache import blocked_picture, blocked_picture_url
        if kind == QTextDocument.ResourceType.ImageResource.value and blocked_picture_url(url):
            return blocked_picture()
        return super().loadResource(kind, url)


class _QuickInput(QPlainTextEdit):
    """Enter submits, Shift+Enter is a new line, Esc cancels; grows from 1 to 4 lines;
    Page Up / Page Down scroll the notebook preview."""
    submitted = pyqtSignal()
    cancelled = pyqtSignal()
    page = pyqtSignal(int)          # -1 up, +1 down

    MAX_LINES = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().contentsChanged.connect(self._fit_height)
        self._fit_height()

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (mods & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.cancelled.emit()
            event.accept()
            return
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.page.emit(-1 if key == Qt.Key.Key_PageUp else 1)
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_height()          # the stylesheet (padding, border) is known now

    def _fit_height(self):
        self.ensurePolished()
        line = self.fontMetrics().lineSpacing()
        doc_lines = int(self.document().size().height())
        lines = max(1, min(self.MAX_LINES, doc_lines))
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if doc_lines > self.MAX_LINES
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # document margins + the frame around the viewport (border and padding of the stylesheet)
        cm = self.contentsMargins()
        frame = int(self.document().documentMargin() * 2) + cm.top() + cm.bottom()
        if self.height() == lines * line + frame:
            return
        self.setFixedHeight(lines * line + frame)
        bar = self.parent()
        while bar is not None and not isinstance(bar, QuickNoteBar):
            bar = bar.parent()
        if bar is not None:
            bar.replace()           # one more line: the bar grows upwards


class QuickNoteBar(QFrame):
    """The quick-note bar. MainWindow places it (`place()`) and gives focus back to the video
    when it emits `closed`."""
    closed = pyqtSignal()
    added = pyqtSignal(int, int)            # playlist_id, notebook_id

    def __init__(self, parent: QWidget, floating: bool):
        super().__init__(parent)
        self.floating = floating
        if floating:
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                                | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setObjectName("quickNoteBar")
        self.playlist_id = None
        self.notebook_id = None
        self._index = 0
        self._mode = "note"                 # "note" | "create" | "message"
        self._area = None                   # the video area of the last place()
        self._drafts = {}                   # (playlist_id, notebook_id) -> unsent text
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.card = QFrame(self)
        self.card.setObjectName("quickNoteCard")
        self.card.setStyleSheet(f"""
            QFrame#quickNoteCard {{
                background-color: rgba(13, 17, 23, 238);
                border: 1px solid rgba(88, 166, 255, 110);
                border-radius: {CARD_RADIUS}px;
            }}
        """)
        outer.addWidget(self.card)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(7)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.badge = QLabel("1")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setFixedSize(20, 20)
        self.badge.setStyleSheet("background-color: #1F6FEB; color: #FFFFFF; border-radius: 10px; "
                                 "font-size: 11px; font-weight: bold; padding: 0px; border: none;")
        header.addWidget(self.badge)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setStyleSheet("color: #E6EDF3; font-size: 12px; font-weight: bold; border: none; background: transparent;")
        header.addWidget(self.title)
        self.course = QLabel()
        self.course.setTextFormat(Qt.TextFormat.PlainText)
        self.course.setStyleSheet("color: #8B949E; font-size: 11px; border: none; background: transparent;")
        header.addWidget(self.course, stretch=1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._set_hint("")
        header.addWidget(self.hint, stretch=2)
        layout.addLayout(header)

        self.preview = _PreviewBrowser()
        self.preview.setOpenLinks(False)
        self.preview.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.preview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview.setStyleSheet("""
            QTextBrowser {
                background-color: transparent;
                border: none;
                border-top: 1px solid #21262D;
                color: #AEB6BF;
                font-size: 12px;
                padding: 4px 2px 0px 2px;
            }
        """)
        layout.addWidget(self.preview)

        self.input = _QuickInput()
        self.input.setStyleSheet("""
            QPlainTextEdit {
                background-color: #0D1117;
                border: 1px solid #30363D;
                border-radius: 8px;
                color: #F0F6FC;
                font-size: 13px;
                padding: 4px 8px;
            }
            QPlainTextEdit:focus { border: 1px solid #58A6FF; }
        """)
        self.input.submitted.connect(self._submit)
        self.input.cancelled.connect(self.cancel)
        self.input.page.connect(self._page_preview)
        layout.addWidget(self.input)
        self.hide()

    # --- opening ---------------------------------------------------------------------------
    def _set_hint(self, text: str, success: bool = False):
        self.hint.setText(text)
        self.hint.setStyleSheet("color: #3FB950; font-size: 11px; font-weight: bold; border: none; background: transparent;"
                                if success else "color: #8B949E; font-size: 10px; border: none; background: transparent;")

    def _header(self, index: int, title: str, course: str):
        self.badge.setText(str(index))
        self.title.setText(title)
        self.course.setText(f"·  {course}" if course else "")

    def open_notebook(self, playlist_id: int, notebook: dict, index: int, course_title: str = ""):
        """Shows notebook `notebook` (a database.get_notebooks() entry), scrolled to its end."""
        self._stash_draft()
        notebooks.flush_all()                       # the preview must include pending typing
        self._hide_timer.stop()
        self._mode = "note"
        self.playlist_id, self.notebook_id, self._index = playlist_id, notebook["id"], index
        self._header(index, notebook["title"], course_title)
        self._set_hint(tr("Enter adds  ·  Shift+Enter new line  ·  Esc closes"))
        self.preview.show()
        self.input.show()
        self.input.setPlaceholderText(tr("Add to “{title}”…").format(title=notebook['title']))
        self._load_preview()
        self.input.setPlainText(self._drafts.pop((playlist_id, notebook["id"]), ""))
        self.input.moveCursor(QTextCursor.MoveOperation.End)
        self._show_and_focus()

    def open_create(self, playlist_id: int, index: int, course_title: str = ""):
        """Key `index` is one past the last notebook: offer to create it right here."""
        self._stash_draft()
        self._hide_timer.stop()
        self._mode = "create"
        self.playlist_id, self.notebook_id, self._index = playlist_id, None, index
        self._header(index, tr("New notebook {index}").format(index=index), course_title)
        self._set_hint(tr("Enter creates it  ·  Esc closes"))
        self.preview.hide()
        self.input.show()
        self.input.clear()
        self.input.setPlaceholderText(tr("Name it (for example: Ideas) - key {index} will open it").format(
                                          index=index))
        self._show_and_focus()

    def show_message(self, text: str, index: int = 0, title: str = ""):
        """A short message in the bar's place (no input); hides by itself."""
        self._stash_draft()
        self._mode = "message"
        self._header(index or 0, title or tr("Quick note"), "")
        self.badge.setVisible(bool(index))
        self.course.setText("")
        self._set_hint(text)
        self.preview.hide()
        self.input.hide()
        self.show()
        self.raise_()
        self.replace()
        self._hide_timer.start(MESSAGE_MS)

    def _show_and_focus(self):
        self.badge.show()
        self.show()
        self.raise_()
        if self.floating:
            self.activateWindow()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.replace()

    def _load_preview(self):
        text = database.get_notebook_text(self.playlist_id, self.notebook_id)
        if text.strip():
            self.preview.setMarkdown(database.localize_notebook_markdown(text))
        else:
            self.preview.setPlainText(tr("This notebook is empty - your first line starts it."))
        self._fit_preview_images()
        QTimer.singleShot(0, self._scroll_preview_to_end)

    def _fit_preview_images(self):
        """Slides in the notebook are shown small (at most 90 px high) inside the preview."""
        max_w = max(80, self.preview.viewport().width() - 16)
        cursor = QTextCursor(self.preview.document())
        while not cursor.atEnd():
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
            fmt = cursor.charFormat()
            if fmt.isImageFormat():
                img_fmt = fmt.toImageFormat()
                # Only the header is read, and never of a picture on another computer: opening
                # \\server\\share\\... offers the user's Windows sign-in to that server (the
                # preview's loadResource refuses those already; this size check opened them)
                path = notebook_links.local_path(img_fmt.name())
                size = source_size(path) if database.picture_reference_allowed(path) else QSize()
                if size.width() > 0 and size.height() > 0:
                    w = min(size.width(), max_w, int(90 * size.width() / size.height()))
                    img_fmt.setWidth(w)
                    img_fmt.setHeight(w * size.height() / size.width())
                    cursor.setCharFormat(img_fmt)
            cursor.clearSelection()

    def _scroll_preview_to_end(self):
        bar = self.preview.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _page_preview(self, direction: int):
        bar = self.preview.verticalScrollBar()
        bar.setValue(bar.value() + direction * max(20, bar.pageStep() - 20))

    # --- closing ---------------------------------------------------------------------------
    def _stash_draft(self):
        if self.isVisible() and self._mode == "note" and self.notebook_id is not None:
            text = self.input.toPlainText()
            if text.strip():
                self._drafts[(self.playlist_id, self.notebook_id)] = text

    def cancel(self):
        """Esc: close and keep the typed text for the next time this notebook is opened."""
        self._stash_draft()
        self.input.clear()
        self.hide()
        self.closed.emit()

    def _submit(self):
        text = self.input.toPlainText().strip()
        if self._mode == "create":
            if not text:
                return
            try:
                new_id = database.create_notebook(self.playlist_id, text)
            except ValueError as e:
                self.input.setPlaceholderText(str(e))
                return
            notebooks.notebook_list_changed(self.playlist_id)
            book = next(b for b in database.get_notebooks(self.playlist_id) if b["id"] == new_id)
            self.open_notebook(self.playlist_id, book, self._index, self.course.text().lstrip("· ").strip())
            return
        if not text:
            self.cancel()
            return
        if notebooks.append_entry(self.playlist_id, self.notebook_id, notebooks.plain_text_to_markdown(text)):
            self.input.clear()
            self.added.emit(self.playlist_id, self.notebook_id)
            self._confirm(tr("✓ Added to “{title}”").format(title=self.title.text()))
        else:
            self._set_hint(tr("This notebook no longer exists - nothing was lost from the others."))
            return
        self.closed.emit()

    def _confirm(self, text: str):
        self._mode = "message"
        self._set_hint(text, success=True)
        self.preview.hide()
        self.input.hide()
        self.replace()
        self._hide_timer.start(CONFIRM_MS)

    # --- geometry --------------------------------------------------------------------------
    def _card_height(self, width: int) -> int:
        h = self.card.heightForWidth(width)
        return h if h > 0 else self.card.sizeHint().height()

    def wanted_size(self, available: QSize) -> QSize:
        """Width and height for a video area of `available` size. The preview gets what is left
        above the controls bar (at most PREVIEW_MAX_HEIGHT; hidden below 40 px)."""
        width = max(min(320, available.width() - 16), min(MAX_WIDTH, available.width() - 48))
        room = max(0, available.height() - 92 - 16)
        if self._mode == "note":
            self.preview.setVisible(False)
            without = self._card_height(width)
            preview_h = min(PREVIEW_MAX_HEIGHT, room - without - 7)
            if preview_h >= 40:
                self.preview.setFixedHeight(preview_h)
                self.preview.setVisible(True)
        return QSize(width, self._card_height(width))

    def replace(self):
        """Fits the bar to its current content in the area it was last placed in."""
        if self._area is not None and self.isVisible():
            self.place(self._area)

    def place(self, area: QRect):
        """Bottom-centre of `area` (the video, in parent or global coordinates), above the
        controls bar."""
        self._area = QRect(area)
        size = self.wanted_size(area.size())
        x = area.x() + (area.width() - size.width()) // 2
        y = area.y() + area.height() - 92 - size.height()
        self.setGeometry(QRect(QPoint(x, max(area.y() + 8, y)), size))
        if self._mode == "note":
            self._fit_preview_images()
            QTimer.singleShot(0, self._scroll_preview_to_end)
        self.raise_()
