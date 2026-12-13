import os
import math
import time
import html
import shutil
import uuid
from pathlib import Path
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, QLineEdit, QPushButton, QScrollArea,
    QFrame, QFileDialog, QMenu, QButtonGroup, QDialog, QApplication, QSplitter,
    QLayout, QSizePolicy, QInputDialog
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QTimer, QPoint, QRect, QRectF, QMimeData, QUrl
from PyQt6.QtGui import (
    QPixmap, QCursor, QKeySequence, QImage, QDrag, QTextCursor, QTextImageFormat, QTextFormat,
    QPainter, QPainterPath, QPen, QBrush, QColor, QShortcut, QDesktopServices, QTextDocument
)

import config
from config import format_time
import database
import notebook_links
from ui.custom_dialogs import DarkMessageBox, apply_dark_title_bar, export_start_path, take_safety_backup
from ui.image_cache import blocked_picture, blocked_picture_url, image_cache, source_size
from ui.responsive_layouts import FlowLayout, TileGridLayout, VerticalListLayout, vertical_only
from ui.snapshot_editor_dialog import SnapshotEditorDialog
import course_document
from i18n import tr, tr_n


def _flush_notebooks():
    from ui.notebooks import flush_all      # imported here: ui.notebooks imports this module
    flush_all()


def copy_picture_into_library(parent, source: str, prefix: str) -> Path | None:
    """Copies a picture the user chose (Insert Image, Attach Image) into the library's slide
    folder and returns the copy. A copy that fails - disk full, no permission, the file gone
    meanwhile - is reported and leaves no half-written file (it used to end in an unhandled
    error); a file that is not a picture is refused (the slide would never be shown)."""
    suffix = Path(source).suffix.lower() or ".png"
    if suffix not in config.IMAGE_EXTENSIONS:
        DarkMessageBox.warning(parent, tr("Add Picture"), tr("Please choose a picture file (PNG, JPG, WebP, …)."))
        return None
    target = config.SNAPSHOT_DIR / f"{prefix}_{uuid.uuid4().hex[:8]}{suffix}"
    try:
        config.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    except OSError as e:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        DarkMessageBox.warning(parent, tr("Add Picture"),
                               tr("The picture could not be copied into the library:\n{e}").format(e=e))
        return None
    return target


def export_course_document_with_dialog(parent, playlist_id: int):
    """Export ▾ → Course Document (.odt): asks where to save, writes it, offers to open it."""
    playlist = database.get_playlist(playlist_id)
    if not playlist:
        return
    # Never the working directory: that is the program folder (ui.custom_dialogs.export_start_path)
    suggested = export_start_path(tr("{title} - study notes.odt").format(title=database.safe_filename(playlist['title'])))
    path, _ = QFileDialog.getSaveFileName(parent, tr("Save Course Document (.odt)"),
                                          str(suggested), tr("OpenDocument Text (*.odt)"))
    if not path:
        return
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        res = course_document.export_course_document(playlist_id, path)
    except (OSError, ValueError) as e:
        QApplication.restoreOverrideCursor()
        DarkMessageBox.warning(parent, tr("Export Failed"), tr("The document could not be written:\n{e}").format(
                                                            e=e))
        return
    QApplication.restoreOverrideCursor()
    books = (1 if res["notebook"] else 0) + res.get("extra_notebooks", 0)
    summary = (tr_n("{notes} notes from {lessons} lessons and {slides} slides, plus {n} notebook:",
                    "{notes} notes from {lessons} lessons and {slides} slides, plus {n} notebooks:", books)
               if books else tr("{notes} notes from {lessons} lessons and {slides} slides:"))
    lines = [summary.format(notes=res['notes'], lessons=res['lessons'], slides=res['slides'], n=books), res["path"]]
    if res["slides_missing"]:
        lines += ["", tr("{count} slide image(s) were not found on this computer and are left out.").format(
            count=res['slides_missing'])]
    lines += ["", tr("Open it now? Word processors open .odt files (OpenDocument text).")]
    if DarkMessageBox.question(parent, tr("Course Document Saved"), "\n".join(lines)) == DarkMessageBox.StandardButton.Yes:
        QDesktopServices.openUrl(QUrl.fromLocalFile(res["path"]))

class NoteMoment:
    """The moment of the lesson a note being written belongs to, shown on the composer's time
    button. It follows the player until you start typing (or a slide waits in the composer),
    then stays: typing for 40 s used to put the note 40 s after the moment it is about, and a
    lesson that changed meanwhile (autoplay) got the note. A click on the button takes the
    current moment instead."""

    _STYLE = """
        QPushButton { background-color: #0D1117; color: #58A6FF; font-weight: bold; font-size: 11px;
                      border: 1px solid #1F6FEB; border-radius: 4px; padding: 3px 8px; }
        QPushButton:hover { background-color: #161B22; }
        QPushButton[pinned="true"] { color: #E3B341; border-color: #D29922; }
    """

    def __init__(self, button: QPushButton, label):
        self.button, self._label = button, label        # label(ms) -> the button's text
        self.now_video, self.now_ms = None, 0
        self.pinned = None                                # (video_id, ms) while a note is written
        button.setStyleSheet(self._STYLE)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(self.take_now)
        self._show()

    def follow(self, video_id=..., ms: int = None):
        """The player's lesson / position now (the button shows it unless a note is pinned)."""
        if video_id is not ...:
            self.now_video = video_id
        if ms is not None:
            self.now_ms = ms
        if self.pinned is None:
            self._show()

    def pin(self):
        """Writing started: the note keeps this moment."""
        if self.pinned is None:
            self.pinned = (self.now_video, self.now_ms)
            self._show()

    def unpin(self):
        if self.pinned is not None:
            self.pinned = None
            self._show()

    def take_now(self):
        """The time button: the note gets the current moment."""
        if self.pinned is not None:
            self.pinned = (self.now_video, self.now_ms)
        self._show()

    def video_and_time(self):
        return self.pinned if self.pinned is not None else (self.now_video, self.now_ms)

    def _show(self):
        _video, ms = self.video_and_time()
        self.button.setText(self._label(ms))
        pinned = self.pinned is not None
        self.button.setToolTip(
            tr("The note gets this moment of the lesson: it was set when you started writing. "
               "Click to take the current moment instead.") if pinned else
            tr("The note gets the moment of the lesson where you start writing it."))
        if self.button.property("pinned") != pinned:
            self.button.setProperty("pinned", pinned)
            self.button.style().unpolish(self.button)
            self.button.style().polish(self.button)


class ImageViewerDialog(QDialog):
    """Full-size high-res slide/snapshot image preview modal with annotation support."""
    def __init__(self, image_path: str, parent=None):
        super().__init__(parent)
        self.image_path = image_path
        apply_dark_title_bar(self)
        self.setWindowTitle(tr("📸 Slide Frame Preview - Study Media Player"))
        self.resize(1020, 640)
        self.setStyleSheet("background-color: #0A0A0A; color: #FFFFFF;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        self.img_lbl = QLabel()
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._reload_pixmap()
        layout.addWidget(self.img_lbl, stretch=1)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)

        edit_btn = QPushButton(tr("✏️ Draw && Annotate Slide (E)"))
        edit_btn.setStyleSheet("""
            QPushButton {
                background-color: #1A3020;
                color: #4CAF50;
                font-weight: bold;
                border: 1px solid #254D2E;
                border-radius: 6px;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background-color: #24422C;
            }
        """)
        edit_btn.clicked.connect(self._open_editor)
        bottom_row.addWidget(edit_btn)

        bottom_row.addStretch()

        close_btn = QPushButton(tr("Close (Esc)"))
        close_btn.setFixedHeight(34)
        close_btn.clicked.connect(self.close)
        bottom_row.addWidget(close_btn)

        layout.addLayout(bottom_row)

    def _reload_pixmap(self):
        if os.path.exists(self.image_path):
            img = QImage(self.image_path)
            if not img.isNull():
                pix = QPixmap.fromImage(img)
                self.img_lbl.setPixmap(pix.scaled(980, 560, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _open_editor(self):
        dlg = SnapshotEditorDialog(self.image_path, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._reload_pixmap()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_E:
            self._open_editor()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)


class DraggableImageLabel(QLabel):
    """
    Thumbnail label for note slides supporting:
    - Click to open fullscreen Lightbox viewer
    - Drag & drop straight into the Course Overview Notebook
    - Right-click context menu (Copy Image, Copy Markdown, Annotate, Remove)
    """
    clicked = pyqtSignal(str)
    context_menu_requested = pyqtSignal(str, QPoint)

    def __init__(self, image_path: str, parent=None):
        super().__init__(parent)
        self.image_path = image_path
        self._drag_start_pos = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
        elif event.button() == Qt.MouseButton.RightButton:
            self.context_menu_requested.emit(self.image_path, event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and self._drag_start_pos is not None:
            distance = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
            if distance >= QApplication.startDragDistance():
                if os.path.exists(self.image_path):
                    drag = QDrag(self)
                    mime = QMimeData()
                    posix = Path(self.image_path).resolve().as_posix()
                    mime.setUrls([QUrl.fromLocalFile(self.image_path)])
                    mime.setImageData(QImage(self.image_path))
                    mime.setText(notebook_links.image_link(posix))
                    drag.setMimeData(mime)
                    pix = QPixmap(self.image_path).scaled(140, 80, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    drag.setPixmap(pix)
                    drag.setHotSpot(QPoint(pix.width() // 2, pix.height() // 2))
                    drag.exec(Qt.DropAction.CopyAction)
                    self._drag_start_pos = None
                    return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_start_pos is not None:
            self._drag_start_pos = None
            self.clicked.emit(self.image_path)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class SlideThumbnail(DraggableImageLabel):
    """A note's slide image that scales with the width it is given and keeps its aspect ratio:
    at most `max_size`, and it never asks for more than MIN_WIDTH, so a card with slides is never
    wider than the notes list. Click, drag and right-click behave as in DraggableImageLabel."""
    MIN_WIDTH = 64
    RADIUS = 6

    def __init__(self, image_path: str, max_size: QSize, parent=None):
        super().__init__(image_path, parent)
        # Only the file header is read here (size and aspect ratio). The picture itself is
        # decoded in the background at the size it is shown (ui/image_cache.py): decoding every
        # full-size slide on the UI thread froze the Notes Hub for ~0.6 s per list rebuild.
        shown = source_size(image_path)
        self._source = None                    # QImage once decoded (placeholder until then)
        if shown.isValid() and shown.width() > 0 and shown.height() > 0:
            fit = shown.scaled(max_size, Qt.AspectRatioMode.KeepAspectRatio)
            self._ratio = shown.height() / shown.width()
            self._max_w = max(1, fit.width())
            app = QApplication.instance()
            dpr = max(1.0, app.devicePixelRatio()) if app else 1.0      # sharp at 125 / 200 %
            box = QSize(math.ceil(self._max_w * dpr), math.ceil(self._max_w * self._ratio * dpr))
            self._source = image_cache().request(image_path, box, self._on_image_ready)
        else:
            self._ratio = 9 / 16
            self._max_w = max_size.width()
        self._cache_key = None
        self._cache = QPixmap()
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMaximumWidth(self._max_w)

    def _on_image_ready(self, image: QImage):
        self._source = image
        self._cache_key = None
        self.update()

    def is_loaded(self) -> bool:
        return self._source is not None and not self._source.isNull()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(1, round(min(width, self._max_w) * self._ratio))

    def sizeHint(self):
        return QSize(self._max_w, self.heightForWidth(self._max_w))

    def minimumSizeHint(self):
        w = min(self.MIN_WIDTH, self._max_w)
        return QSize(w, self.heightForWidth(w))

    def _target_size(self) -> QSize:
        w = min(self.width(), self._max_w)
        h = self.heightForWidth(w)
        if h > self.height() > 0:                     # given less height: fit by height
            h = self.height()
            w = max(1, round(h / self._ratio))
        return QSize(max(1, w), max(1, h))

    def paintEvent(self, event):
        target = self._target_size()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, target.width() - 1, target.height() - 1),
                            self.RADIUS, self.RADIUS)
        painter.fillPath(path, QColor("#0D1117"))
        if self.is_loaded():
            dpr = self.devicePixelRatioF()
            key = (target.width(), target.height(), dpr)
            if key != self._cache_key:
                self._cache = QPixmap.fromImage(self._source.scaled(
                    QSize(round(target.width() * dpr), round(target.height() * dpr)),
                    Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
                self._cache.setDevicePixelRatio(dpr)
                self._cache_key = key
            painter.save()
            painter.setClipPath(path)
            painter.drawPixmap(QRect(QPoint(0, 0), target), self._cache)
            painter.restore()
        painter.setPen(QPen(QColor("#333333"), 1))
        painter.drawPath(path)
        painter.end()


class CourseNotebookEdit(QTextEdit):
    """
    Rich Course Overview Notebook Editor with word-processor-style interactive features:
    - Interactive visual corner handles for real-time drag-to-resize
    - Drag-and-drop image relocation across document paragraphs
    - Floating quick-action dimension toolbar (300px, 500px, Fit, ➖, ➕, Delete)
    - Full working right-click context menus for screenshots and text
    - Direct clipboard pasting (Ctrl+V / Context Menu) of images and text
    - Persistent image dimensions encoded cleanly in document markup (w=XXX)
    - Dynamic responsive image auto-fitting to viewport
    """
    HANDLE_SIZE = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        
        # Word-processor-style interactive image selection & resizing state
        self.selected_img_pos = None      # int document position of \ufffc
        self.resizing_handle = None       # 'TL', 'TR', 'BL', 'BR'
        self.resize_start_pos = None      # QPoint start mouse pos
        self.resize_start_w = 400         # int start width
        self.image_drag_start_pos = None  # QPoint start mouse pos on image body
        self.title_provider = None        # callable giving the notebook's name (set by its panel)

    def loadResource(self, kind, url):
        """Pictures on another computer are not opened (ui.image_cache.blocked_picture_url)."""
        if kind == QTextDocument.ResourceType.ImageResource.value and blocked_picture_url(url):
            return blocked_picture()
        return super().loadResource(kind, url)

    def paste(self):
        """Overrides paste to support both image and text clipboard data."""
        mime = QApplication.clipboard().mimeData()
        if mime is not None:                      # None when the clipboard is not available
            self.insertFromMimeData(mime)

    def insertFromMimeData(self, source: QMimeData):
        # 1. Pasted / dropped raw image data (e.g. Snipping Tool, copied note thumbnail)
        if source.hasImage():
            image = source.imageData()
            if isinstance(image, (QImage, QPixmap)):
                img = image if isinstance(image, QImage) else image.toImage()
                save_dir = config.SNAPSHOT_DIR
                save_dir.mkdir(parents=True, exist_ok=True)
                filename = f"notebook_snap_{int(time.time() * 1000)}_{uuid.uuid4().hex[:4]}.png"
                target_path = save_dir / filename
                if not img.save(str(target_path), "PNG"):      # disk full, folder not writable
                    DarkMessageBox.warning(
                        self, tr("Paste Picture"),
                        tr("The picture could not be saved in the library:\n{save_dir}").format(
                            save_dir=save_dir))
                    return

                posix_path = target_path.resolve().as_posix()
                cursor = self.textCursor()
                cursor.insertMarkdown(f"\n\n{notebook_links.image_link(posix_path)}\n\n")
                self.adjust_image_widths()
                return

        # 2. Pasted / dropped image files. A picture from elsewhere is copied into the library (as
        #    Insert Image does): the notebook keeps it when the original is moved or deleted, the
        #    backups and the second copy include it, and annotating never changes the original.
        if source.hasUrls():
            inserted = False
            for url in source.urls():
                local_path = url.toLocalFile()
                if not (local_path and Path(local_path).suffix.lower() in config.IMAGE_EXTENSIONS
                        and os.path.isfile(local_path)):
                    continue
                picture = Path(local_path)
                if not database.is_library_image(local_path):
                    try:
                        config.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
                        kept = config.SNAPSHOT_DIR / f"nb_insert_{uuid.uuid4().hex[:8]}{picture.suffix.lower()}"
                        shutil.copy2(picture, kept)
                        picture = kept
                    except OSError as e:
                        print(f"[Notebook] Could not copy {picture.name} into the library: {e}")
                        continue
                posix_path = picture.resolve().as_posix()
                cursor = self.textCursor()
                cursor.insertMarkdown(f"\n\n{notebook_links.image_link(posix_path)}\n\n")
                inserted = True
            if inserted:
                self.adjust_image_widths()
                return

        super().insertFromMimeData(source)
        self.adjust_image_widths()

    def _get_image_rect_and_char(self, pos_or_c):
        """Returns (QRect on viewport, QTextImageFormat, int doc_pos) for image."""
        if isinstance(pos_or_c, int):
            c = QTextCursor(self.document())
            c.setPosition(pos_or_c)
        else:
            c = QTextCursor(pos_or_c)

        doc_pos = c.position()
        c_sel = QTextCursor(c)
        c_sel.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        if '\ufffc' not in c_sel.selectedText() or not c_sel.charFormat().isImageFormat():
            c_sel = QTextCursor(c)
            c_sel.movePosition(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
            if '\ufffc' not in c_sel.selectedText() or not c_sel.charFormat().isImageFormat():
                return None, None, None
            doc_pos = c_sel.position()

        fmt = c_sel.charFormat()
        img_fmt = fmt.toImageFormat()
        c_pos = QTextCursor(self.document())
        c_pos.setPosition(doc_pos)
        r = self.cursorRect(c_pos)
        
        max_w = max(240, self.viewport().width() - 36)
        w = int(img_fmt.width()) if img_fmt.width() > 0 else max_w
        w = min(w, max_w)
        h = int(r.height()) if r.height() > 20 else int(w * 9 / 16)
        return QRect(r.x(), r.y(), w, h), img_fmt, doc_pos

    def _get_handle_rects(self, img_rect: QRect):
        hs = self.HANDLE_SIZE
        pad = hs // 2
        return {
            'TL': QRect(img_rect.left() - pad, img_rect.top() - pad, hs, hs),
            'TR': QRect(img_rect.right() - pad, img_rect.top() - pad, hs, hs),
            'BL': QRect(img_rect.left() - pad, img_rect.bottom() - pad, hs, hs),
            'BR': QRect(img_rect.right() - pad, img_rect.bottom() - pad, hs, hs),
        }

    def _get_handle_at_pos(self, pt: QPoint, img_rect: QRect):
        handles = self._get_handle_rects(img_rect)
        for k, r in handles.items():
            if r.adjusted(-5, -5, 5, 5).contains(pt):
                return k
        return None

    def _get_toolbar_rect(self, img_rect: QRect):
        tb_w = 260
        tb_h = 28
        tb_x = img_rect.left() + max(8, (img_rect.width() - tb_w) // 2)
        if img_rect.height() >= 65:
            tb_y = img_rect.bottom() - tb_h - 10
        else:
            tb_y = max(4, img_rect.top() - tb_h - 6)
        return QRect(tb_x, tb_y, tb_w, tb_h)

    def _get_toolbar_buttons(self, tb_rect: QRect):
        btns = {}
        x = tb_rect.left() + 58
        gap = 4
        btns['300'] = QRect(x, tb_rect.top() + 2, 32, 24)
        x += 32 + gap
        btns['500'] = QRect(x, tb_rect.top() + 2, 32, 24)
        x += 32 + gap
        btns['fit'] = QRect(x, tb_rect.top() + 2, 30, 24)
        x += 30 + gap
        btns['minus'] = QRect(x, tb_rect.top() + 2, 24, 24)
        x += 24 + gap
        btns['plus'] = QRect(x, tb_rect.top() + 2, 24, 24)
        x += 24 + gap
        btns['delete'] = QRect(x, tb_rect.top() + 2, 24, 24)
        return btns

    def _find_image_at_viewport_pos(self, pt: QPoint):
        cursor = self.cursorForPosition(pt)
        for delta in [0, 1, -1, 2, -2, 3, -3]:
            c = QTextCursor(cursor)
            c.setPosition(max(0, min(self.document().characterCount() - 1, cursor.position() + delta)))
            rect, fmt, doc_pos = self._get_image_rect_and_char(c)
            if rect and rect.adjusted(-6, -6, 6, 6).contains(pt):
                return rect, fmt, doc_pos
        return None, None, None

    def _set_image_width_at_pos(self, doc_pos: int, width: int):
        c = QTextCursor(self.document())
        c.setPosition(doc_pos)
        c.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        if '\ufffc' not in c.selectedText():
            c.setPosition(doc_pos)
            c.movePosition(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
        
        fmt = c.charFormat()
        if fmt.isImageFormat():
            img_fmt = fmt.toImageFormat()
            max_w = max(240, self.viewport().width() - 36)
            target_w = min(width, max_w) if width > 0 else max_w
            img_fmt.setWidth(target_w)
            if width > 0:
                # the chosen width is stored; a narrower view (the notes drawer) only shows it
                # smaller (it used to store the drawer's width, so the Notes Hub showed it small too)
                img_fmt.setProperty(QTextFormat.Property.ImageAltText, f"Screenshot|w={width}")
            else:
                img_fmt.setProperty(QTextFormat.Property.ImageAltText, "Screenshot")
            c.setCharFormat(img_fmt)
            self.textChanged.emit()

    def _delete_image_at_pos(self, doc_pos: int):
        c = QTextCursor(self.document())
        c.setPosition(doc_pos)
        c.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        if '\ufffc' not in c.selectedText():
            c.setPosition(doc_pos)
            c.movePosition(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
        c.deleteChar()
        self.selected_img_pos = None
        self.viewport().update()
        self.textChanged.emit()

    def paintEvent(self, event):
        super().paintEvent(event)
        
        if self.selected_img_pos is not None:
            img_rect, fmt, _ = self._get_image_rect_and_char(self.selected_img_pos)
            if not img_rect:
                self.selected_img_pos = None
                return

            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            # 1. Word-processor-style blue outline border
            pen = QPen(QColor("#3EA6FF"), 2, Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(img_rect)

            # 2. 4 Corner square handles
            handles = self._get_handle_rects(img_rect)
            painter.setPen(QPen(QColor("#1F6FEB"), 1.5))
            painter.setBrush(QBrush(QColor("#FFFFFF")))
            for h_rect in handles.values():
                painter.drawRect(h_rect)

            # 3. Floating Quick Toolbar pill
            tb_rect = self._get_toolbar_rect(img_rect)
            painter.setPen(QPen(QColor("#30363D"), 1))
            painter.setBrush(QBrush(QColor("#161B22")))
            painter.drawRoundedRect(tb_rect, 6, 6)

            # Draw size indicator
            painter.setPen(QColor("#58A6FF"))
            font = painter.font()
            font.setPointSize(9)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QRect(tb_rect.left() + 8, tb_rect.top() + 2, 46, 24), Qt.AlignmentFlag.AlignVCenter, f"{img_rect.width()}px")

            # Draw toolbar buttons
            btns = self._get_toolbar_buttons(tb_rect)
            font.setPointSize(8)
            font.setBold(False)
            painter.setFont(font)
            
            labels = {
                '300': '300',
                '500': '500',
                'fit': tr('Fit'),
                'minus': '➖',
                'plus': '➕',
                'delete': '🗑️'
            }
            for k, b_rect in btns.items():
                painter.setPen(QPen(QColor("#30363D"), 1))
                painter.setBrush(QBrush(QColor("#21262D")))
                painter.drawRoundedRect(b_rect, 4, 4)
                painter.setPen(QColor("#C9D1D9"))
                painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, labels.get(k, ''))
            
            painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.pos()
            
            # If an image is currently selected
            if self.selected_img_pos is not None:
                img_rect, fmt, doc_pos = self._get_image_rect_and_char(self.selected_img_pos)
                if img_rect:
                    # 1. Check if clicked on a corner handle to start resizing
                    handle = self._get_handle_at_pos(pt, img_rect)
                    if handle:
                        self.resizing_handle = handle
                        self.resize_start_pos = pt
                        self.resize_start_w = img_rect.width()
                        event.accept()
                        return

                    # 2. Check if clicked on quick toolbar buttons
                    tb_rect = self._get_toolbar_rect(img_rect)
                    if tb_rect.contains(pt):
                        btns = self._get_toolbar_buttons(tb_rect)
                        max_w = max(240, self.viewport().width() - 36)
                        if btns['300'].contains(pt):
                            self._set_image_width_at_pos(doc_pos, 300)
                        elif btns['500'].contains(pt):
                            self._set_image_width_at_pos(doc_pos, 500)
                        elif btns['fit'].contains(pt):
                            self._set_image_width_at_pos(doc_pos, max_w)
                        elif btns['minus'].contains(pt):
                            self._set_image_width_at_pos(doc_pos, max(120, img_rect.width() - 50))
                        elif btns['plus'].contains(pt):
                            self._set_image_width_at_pos(doc_pos, min(max_w, img_rect.width() + 50))
                        elif btns['delete'].contains(pt):
                            self._delete_image_at_pos(doc_pos)
                        self.viewport().update()
                        event.accept()
                        return

            # 3. Check if clicked on any image in document
            img_rect, fmt, doc_pos = self._find_image_at_viewport_pos(pt)
            if img_rect:
                self.selected_img_pos = doc_pos
                self.image_drag_start_pos = pt
                self.viewport().update()
                event.accept()
                return

            # 4. Clicked outside image -> deselect image
            if self.selected_img_pos is not None:
                self.selected_img_pos = None
                self.viewport().update()

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pt = event.pos()
        
        # A. Live resizing in progress
        if self.resizing_handle and self.selected_img_pos is not None:
            dx = pt.x() - self.resize_start_pos.x()
            if self.resizing_handle in ['TL', 'BL']:
                delta = -dx
            else:
                delta = dx
            max_w = max(240, self.viewport().width() - 36)
            new_w = max(100, min(max_w, self.resize_start_w + delta))
            self._set_image_width_at_pos(self.selected_img_pos, new_w)
            self.viewport().update()
            event.accept()
            return

        # B. Image relocation drag
        if self.image_drag_start_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            if (pt - self.image_drag_start_pos).manhattanLength() >= QApplication.startDragDistance():
                img_rect, fmt, doc_pos = self._get_image_rect_and_char(self.selected_img_pos)
                if img_rect and fmt:
                    drag = QDrag(self)
                    mime = QMimeData()
                    img_path = notebook_links.local_path(fmt.name())
                    mime.setData("application/x-study-image-relocate", str(doc_pos).encode())
                    mime.setText(notebook_links.image_link(
                        img_path, "Screenshot|w={width}".format(width=img_rect.width())))
                    drag.setMimeData(mime)
                    if os.path.exists(img_path):
                        pix = QPixmap(img_path).scaled(160, 90, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                        drag.setPixmap(pix)
                        drag.setHotSpot(QPoint(pix.width() // 2, pix.height() // 2))
                    drag.exec(Qt.DropAction.MoveAction)
                    self.image_drag_start_pos = None
                    return

        # C. Cursor shapes based on hover position
        if self.selected_img_pos is not None:
            img_rect, fmt, _ = self._get_image_rect_and_char(self.selected_img_pos)
            if img_rect:
                handle = self._get_handle_at_pos(pt, img_rect)
                if handle in ['TL', 'BR']:
                    self.viewport().setCursor(Qt.CursorShape.SizeFDiagCursor)
                    return
                elif handle in ['TR', 'BL']:
                    self.viewport().setCursor(Qt.CursorShape.SizeBDiagCursor)
                    return
                
                tb_rect = self._get_toolbar_rect(img_rect)
                if tb_rect.contains(pt):
                    self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                    return

                if img_rect.contains(pt):
                    self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
                    return

        # Check if hovering over any other image
        img_rect, fmt, _ = self._find_image_at_viewport_pos(pt)
        if img_rect:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.resizing_handle is not None:
            self.resizing_handle = None
            self.resize_start_pos = None
            self.viewport().update()
            self.textChanged.emit()
            event.accept()
            return
        self.image_drag_start_pos = None
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasImage() or event.mimeData().hasText() or event.mimeData().hasFormat("application/x-study-image-relocate"):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasImage() or event.mimeData().hasText() or event.mimeData().hasFormat("application/x-study-image-relocate"):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        mime = event.mimeData()
        
        # 1. Word-processor-style image relocation drop
        if mime.hasFormat("application/x-study-image-relocate"):
            old_pos = int(mime.data("application/x-study-image-relocate").data().decode())
            target_cursor = self.cursorForPosition(event.position().toPoint())
            target_pos = target_cursor.position()
            
            if target_pos != old_pos and target_pos != old_pos + 1:
                # Remove from old position
                c_old = QTextCursor(self.document())
                c_old.setPosition(old_pos)
                c_old.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
                if '\ufffc' not in c_old.selectedText():
                    c_old.setPosition(old_pos)
                    c_old.movePosition(QTextCursor.MoveOperation.PreviousCharacter, QTextCursor.MoveMode.KeepAnchor)
                c_old.deleteChar()
                
                # Insert at new target position
                c_new = self.cursorForPosition(event.position().toPoint())
                c_new.insertMarkdown(f"\n\n{mime.text()}\n\n")
                self.adjust_image_widths()
                self.selected_img_pos = c_new.position()
                self.viewport().update()
                self.textChanged.emit()
                
            event.acceptProposedAction()
            return

        # 2. External Dropping of images or URLs
        if mime.hasImage() or mime.hasUrls():
            self.insertFromMimeData(mime)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def keyPressEvent(self, event):
        if self.selected_img_pos is not None:
            if event.key() in [Qt.Key.Key_Delete, Qt.Key.Key_Backspace]:
                self._delete_image_at_pos(self.selected_img_pos)
                event.accept()
                return
            elif event.key() == Qt.Key.Key_Escape:
                self.selected_img_pos = None
                self.viewport().update()
                event.accept()
                return
            elif event.key() in [Qt.Key.Key_Plus, Qt.Key.Key_Equal]:
                img_rect, fmt, doc_pos = self._get_image_rect_and_char(self.selected_img_pos)
                if img_rect:
                    max_w = max(240, self.viewport().width() - 36)
                    self._set_image_width_at_pos(doc_pos, min(max_w, img_rect.width() + 25))
                    self.viewport().update()
                    event.accept()
                    return
            elif event.key() in [Qt.Key.Key_Minus, Qt.Key.Key_Underscore]:
                img_rect, fmt, doc_pos = self._get_image_rect_and_char(self.selected_img_pos)
                if img_rect:
                    self._set_image_width_at_pos(doc_pos, max(100, img_rect.width() - 25))
                    self.viewport().update()
                    event.accept()
                    return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        # Using event.globalPos() (NEVER event.globalPosition()) to avoid AttributeError
        img_rect, img_fmt, doc_pos = self._find_image_at_viewport_pos(event.pos())
        if img_fmt:
            self.selected_img_pos = doc_pos
            self.viewport().update()
            self._show_image_context_menu(doc_pos, img_fmt, event.globalPos())
        else:
            self._show_text_context_menu(event.pos(), event.globalPos())
        event.accept()

    def _show_image_context_menu(self, doc_pos: int, img_fmt: QTextImageFormat, global_pos: QPoint):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 4px;
                font-size: 11px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background-color: #30363D;
                margin: 4px 6px;
            }
        """)

        img_path = notebook_links.local_path(img_fmt.name())

        # 1. Resize Submenu
        resize_menu = menu.addMenu(tr("📏 Resize Screenshot"))
        resize_menu.setStyleSheet(menu.styleSheet())

        act_s = resize_menu.addAction(tr("▫️ Small (300 px)"))
        act_s.triggered.connect(lambda *_: self._set_image_width_at_pos(doc_pos, 300))

        act_m = resize_menu.addAction(tr("◻️ Medium (500 px)"))
        act_m.triggered.connect(lambda *_: self._set_image_width_at_pos(doc_pos, 500))

        act_l = resize_menu.addAction(tr("◼️ Large (750 px)"))
        act_l.triggered.connect(lambda *_: self._set_image_width_at_pos(doc_pos, 750))

        act_full = resize_menu.addAction(tr("🔲 Fit to Column (Full Width)"))
        act_full.triggered.connect(lambda *_: self._set_image_width_at_pos(doc_pos, -1))

        resize_menu.addSeparator()

        act_custom = resize_menu.addAction(tr("📐 Custom Width..."))
        act_custom.triggered.connect(lambda *_: self._prompt_custom_image_width_pos(doc_pos, img_fmt))

        menu.addSeparator()

        # 2. View Lightbox & Annotate
        if os.path.exists(img_path):
            lightbox_act = menu.addAction(tr("🔍 View Fullscreen (Lightbox)"))
            lightbox_act.triggered.connect(lambda *_: self._open_image_lightbox(img_path))

            annotate_act = menu.addAction(tr("✏️ Annotate Slide..."))
            annotate_act.triggered.connect(lambda *_: self._open_image_annotator(img_path))

            menu.addSeparator()

        # 3. Copy Image
        copy_img_act = menu.addAction(tr("📋 Copy Image to Clipboard"))
        copy_img_act.triggered.connect(lambda *_: self._copy_image_to_clipboard(img_path))

        copy_md_act = menu.addAction(tr("📝 Copy as Markdown Link"))
        copy_md_act.triggered.connect(lambda *_: QApplication.clipboard().setText(
            notebook_links.image_link(Path(img_path).resolve().as_posix())))

        menu.addSeparator()

        # 4. Delete Screenshot
        del_img_act = menu.addAction(tr("🗑️ Delete Screenshot"))
        del_img_act.triggered.connect(lambda *_: self._delete_image_at_pos(doc_pos))

        menu.exec(global_pos)

    def _show_text_context_menu(self, pos: QPoint, global_pos: QPoint):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 4px;
                font-size: 11px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background-color: #30363D;
                margin: 4px 6px;
            }
        """)

        cursor = self.cursorForPosition(pos)
        self.setTextCursor(cursor)
        has_sel = self.textCursor().hasSelection()
        cb = QApplication.clipboard()
        mime = cb.mimeData()                      # None when the clipboard is not available
        can_paste = bool(cb.text() or (mime is not None and (mime.hasImage() or mime.hasUrls())))

        paste_act = menu.addAction(tr("📥 Paste (Ctrl+V)"))
        paste_act.setEnabled(can_paste)
        paste_act.triggered.connect(lambda *_: self.paste())

        copy_act = menu.addAction(tr("📋 Copy (Ctrl+C)"))
        copy_act.setEnabled(has_sel)
        copy_act.triggered.connect(lambda *_: self.copy())

        cut_act = menu.addAction(tr("✂️ Cut (Ctrl+X)"))
        cut_act.setEnabled(has_sel)
        cut_act.triggered.connect(lambda *_: self.cut())

        menu.addSeparator()

        undo_act = menu.addAction(tr("↩️ Undo (Ctrl+Z)"))
        undo_act.setEnabled(self.document().isUndoAvailable())
        undo_act.triggered.connect(lambda *_: self.undo())

        redo_act = menu.addAction(tr("↪️ Redo (Ctrl+Y)"))
        redo_act.setEnabled(self.document().isRedoAvailable())
        redo_act.triggered.connect(lambda *_: self.redo())

        menu.addSeparator()

        insert_img_act = menu.addAction(tr("🖼️ Insert Image from File..."))
        insert_img_act.triggered.connect(self._insert_image_from_file_dialog)

        select_all_act = menu.addAction(tr("🔠 Select All (Ctrl+A)"))
        select_all_act.triggered.connect(lambda *_: self.selectAll())

        menu.addSeparator()

        clear_act = menu.addAction(tr("🧹 Clear Notebook..."))
        clear_act.setEnabled(not self.document().isEmpty())
        clear_act.triggered.connect(self._on_clear_notebook)

        menu.exec(global_pos)

    def _prompt_custom_image_width_pos(self, doc_pos: int, img_fmt: QTextImageFormat):
        current_w = int(img_fmt.width()) if img_fmt.width() > 0 else int(self.viewport().width() - 36)
        dlg = QInputDialog(self)
        apply_dark_title_bar(dlg)
        dlg.setWindowTitle(tr("📐 Custom Screenshot Width"))
        dlg.setLabelText(tr("Enter display width in pixels (100 - 2000):"))
        dlg.setIntRange(100, 2000)
        dlg.setIntValue(current_w)
        dlg.setIntStep(25)
        dlg.setStyleSheet("""
            QInputDialog {
                background-color: #161B22;
                color: #FFFFFF;
            }
            QLabel {
                color: #C9D1D9;
                font-size: 12px;
            }
            QSpinBox {
                background-color: #0D1117;
                color: #FFFFFF;
                border: 1px solid #30363D;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 13px;
            }
            QPushButton {
                background-color: #21262D;
                color: #FFFFFF;
                border: 1px solid #30363D;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #30363D;
            }
        """)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._set_image_width_at_pos(doc_pos, dlg.intValue())

    def _copy_image_to_clipboard(self, img_path: str):
        if not os.path.exists(img_path):
            return
        cb = QApplication.clipboard()
        mime = QMimeData()
        posix = Path(img_path).resolve().as_posix()
        mime.setUrls([QUrl.fromLocalFile(img_path)])
        mime.setImageData(QImage(img_path))
        mime.setText(notebook_links.image_link(posix))
        cb.setMimeData(mime)

    def _open_image_lightbox(self, img_path: str):
        if os.path.exists(img_path):
            dlg = ImageViewerDialog(img_path, self)
            dlg.exec()

    def _open_image_annotator(self, img_path: str):
        if os.path.exists(img_path):
            dlg = SnapshotEditorDialog(img_path, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                from PyQt6.QtGui import QPixmapCache
                QPixmapCache.clear()
                # Re-render to load modified pixmap
                md = self.toMarkdown()
                self.set_content_markdown(md)

    def _insert_image_from_file_dialog(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self, tr("Insert Image into Notebook"), "", config.image_file_dialog_filter()
        )
        if not fpath:
            return
        dest = copy_picture_into_library(self, fpath, "nb_insert")
        if dest:
            posix = dest.resolve().as_posix()
            cursor = self.textCursor()
            cursor.insertMarkdown(f"\n\n{notebook_links.image_link(posix)}\n\n")
            self.adjust_image_widths()

    def _on_clear_notebook(self):
        """Empties the notebook after a red confirmation and a safety backup. The text is removed
        as one edit, so Ctrl+Z brings it back (QTextEdit.clear(), used before, also wiped the undo
        history, and the autosave then stored the empty notebook)."""
        if self.document().isEmpty():
            return
        from ui import notebooks                  # imports this module: only at call time
        notebooks.flush_all()                     # the backup must hold the latest typing
        title = self.title_provider() if self.title_provider else tr(database.MAIN_NOTEBOOK_TITLE)
        plain = self.toPlainText()
        pictures = plain.count("\ufffc")         # each embedded picture is one such character
        letters = len(plain.replace("\ufffc", "").strip())
        what = (tr("{letters} characters of text and {pictures} picture(s) (the picture files stay in the "
                   "library)") if pictures else tr("{letters} characters of text")).format(
                       letters=letters, pictures=pictures)
        text = (tr("Remove everything in the notebook “{title}”?").format(title=title) + "\n\n" +
                tr("Removed: {what}. Ctrl+Z brings it back while the notebook stays open, and a "
                   "safety backup is saved first (⚙️ Settings → Restore Backup… brings it back later).").format(
                       what=what))
        if not DarkMessageBox.confirm_danger(self, tr("Clear Notebook"), text, tr("Clear Notebook")):
            return
        if not take_safety_backup(self, "pre_clear_notebook", tr("Clear Notebook")):
            return
        cursor = QTextCursor(self.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.removeSelectedText()               # one undoable step; textChanged saves it

    def adjust_image_widths(self):
        """
        Scales all embedded document images:
        - If an image has an explicit custom width (Screenshot|w=XXX or Screenshot|XXX),
          maintains that width, capped at viewport width to prevent horizontal overflow.
        - If an image has no custom width specified, fits smoothly to viewport width.
        """
        max_w = max(240, self.viewport().width() - 36)
        # Walks the document's format runs (fragments), not every character: the per-character
        # walk ran on each resize and took longer the longer the notebook got.
        changes = []
        block = self.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                it += 1
                if not frag.isValid():
                    continue
                fmt = frag.charFormat()
                if not fmt.isImageFormat():
                    continue
                img_fmt = fmt.toImageFormat()
                alt = fmt.property(QTextFormat.Property.ImageAltText) or ""
                custom_w = None
                if "|w=" in alt:
                    try:
                        custom_w = int(alt.split("|w=")[1].split()[0])
                    except Exception:
                        pass
                elif "|" in alt:
                    try:
                        custom_w = int(alt.split("|")[1].strip())
                    except Exception:
                        pass
                target_w = min(custom_w, max_w) if custom_w and custom_w > 0 else max_w
                if img_fmt.width() != target_w:
                    img_fmt.setWidth(target_w)
                    changes.append((frag.position(), frag.length(), img_fmt))
            block = block.next()
        if not changes:
            return
        was_blocked = self.blockSignals(True)
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for pos, length, img_fmt in changes:
            cursor.setPosition(pos)
            cursor.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.setCharFormat(img_fmt)
        cursor.endEditBlock()
        self.blockSignals(was_blocked)

    def set_content_markdown(self, text: str):
        """Sets markdown content and automatically formats image dimensions.

        Image links whose file moved (e.g. Windows paths after migrating to Linux) are
        re-pointed to the matching local snapshot so screenshots keep displaying.
        """
        self.blockSignals(True)
        self.setMarkdown(database.localize_notebook_markdown(text))
        self.adjust_image_widths()
        self.blockSignals(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.adjust_image_widths()


class EditNoteDialog(QDialog):
    """Clean dark modal dialog for editing existing note text, tags, and attached slides."""
    def __init__(self, note_text: str, tags: str, parent=None, note_id: int = None, snapshot_path: str = ""):
        super().__init__(parent)
        apply_dark_title_bar(self)
        self.setWindowTitle(tr("✏️ Edit Study Note"))
        self.resize(520, 480)
        self.note_id = note_id
        self.snapshots = database.resolve_all_snapshot_paths(snapshot_path) if snapshot_path else []

        self.setStyleSheet("""
            QDialog {
                background-color: #161B22;
                color: #FFFFFF;
            }
            QLabel {
                color: #A0AEC0;
                font-weight: bold;
                font-size: 12px;
            }
            QTextEdit, QLineEdit {
                background-color: #0D1117;
                border: 1px solid #30363D;
                border-radius: 6px;
                color: #FFFFFF;
                padding: 8px;
                font-size: 13px;
            }
            QTextEdit:focus, QLineEdit:focus {
                border-color: #58A6FF;
            }
            QPushButton {
                border-radius: 5px;
                padding: 6px 14px;
                font-size: 12px;
                font-weight: bold;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        layout.addWidget(QLabel(tr("Note Content:")))
        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(note_text)
        layout.addWidget(self.text_edit, stretch=1)

        layout.addWidget(QLabel(tr("Tags (comma separated):")))
        self.tags_edit = QLineEdit()
        self.tags_edit.setText(tags)
        self.tags_edit.setPlaceholderText(tr("Tags: e.g. #important, #concept (comma separated)"))
        layout.addWidget(self.tags_edit)

        # Attached Slides Section
        self.slides_header_lbl = QLabel(tr("Attached Slides / Screenshots ({count}):").format(
                                            count=len(self.snapshots)))
        layout.addWidget(self.slides_header_lbl)

        self.slides_scroll = QScrollArea()
        self.slides_scroll.setWidgetResizable(True)
        self.slides_scroll.setFixedHeight(120)
        self.slides_scroll.setStyleSheet("QScrollArea { border: 1px solid #30363D; border-radius: 6px; background-color: #0D1117; }")

        self.slides_container = QWidget()
        self.slides_container.setStyleSheet("background-color: transparent;")
        self.slides_layout = QHBoxLayout(self.slides_container)
        self.slides_layout.setContentsMargins(8, 8, 8, 8)
        self.slides_layout.setSpacing(10)
        self.slides_scroll.setWidget(self.slides_container)
        layout.addWidget(self.slides_scroll)

        self._render_slide_thumbs()

        # Slide Action Buttons
        slide_btn_row = QHBoxLayout()
        self.add_file_btn = QPushButton(tr("➕ Attach Image File..."))
        self.add_file_btn.setStyleSheet("""
            QPushButton {
                background-color: #21262D;
                color: #58A6FF;
                border: 1px solid #30363D;
                font-size: 11px;
                padding: 4px 10px;
            }
            QPushButton:hover {
                background-color: #30363D;
                color: #79C0FF;
            }
        """)
        self.add_file_btn.clicked.connect(self._on_attach_file)
        slide_btn_row.addWidget(self.add_file_btn)
        slide_btn_row.addStretch()
        layout.addLayout(slide_btn_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setStyleSheet("background-color: #21262D; color: #C9D1D9; border: 1px solid #30363D;")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton(tr("💾 Save Note"))
        save_btn.setStyleSheet("background-color: #CC0000; color: #FFFFFF; border: none;")
        save_btn.clicked.connect(self.accept)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _render_slide_thumbs(self):
        while self.slides_layout.count() > 0:
            item = self.slides_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self.snapshots:
            none_lbl = QLabel(tr("No slides attached to this note."))
            none_lbl.setStyleSheet("color: #8B949E; font-style: italic; font-size: 11px;")
            self.slides_layout.addWidget(none_lbl)
            self.slides_layout.addStretch()
            self.slides_header_lbl.setText(tr("Attached Slides / Screenshots (0):"))
            return

        self.slides_header_lbl.setText(tr("Attached Slides / Screenshots ({count}):").format(
                                           count=len(self.snapshots)))
        for p in self.snapshots:
            if not os.path.exists(p):
                continue
            thumb_box = QWidget()
            t_layout = QVBoxLayout(thumb_box)
            t_layout.setContentsMargins(0, 0, 0, 0)
            t_layout.setSpacing(2)

            lbl = QLabel()
            pix = QPixmap(p)
            if not pix.isNull():
                lbl.setPixmap(pix.scaled(90, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            lbl.setStyleSheet("border: 1px solid #444; border-radius: 4px;")
            t_layout.addWidget(lbl)

            rm_b = QPushButton(tr("✕ Remove"))
            rm_b.setToolTip(tr("Remove this slide from note"))
            rm_b.setStyleSheet("background: transparent; color: #FF7B72; font-weight: bold; border: none; font-size: 10px; padding: 1px 4px;")
            rm_b.clicked.connect(lambda _, sp=p: self._remove_slide(sp))
            t_layout.addWidget(rm_b, alignment=Qt.AlignmentFlag.AlignCenter)

            self.slides_layout.addWidget(thumb_box)

        self.slides_layout.addStretch()

    def _remove_slide(self, snap_path: str):
        if snap_path in self.snapshots:
            self.snapshots.remove(snap_path)
            self._render_slide_thumbs()

    def _on_attach_file(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self, tr("Attach Image to Note"), "", config.image_file_dialog_filter()
        )
        if not fpath:
            return
        dest_file = copy_picture_into_library(self, fpath, "slide_attached")
        if dest_file:
            self.snapshots.append(str(dest_file.resolve()))
            self._render_slide_thumbs()

    def accept(self):
        """A note keeps either some text or a slide (a slide alone is a complete note)."""
        if not self.text_edit.toPlainText().strip() and not self.snapshots:
            DarkMessageBox.information(
                self, tr("Edit Study Note"),
                tr("A note needs some text or a slide.\n\nTo remove the whole note, close this "
                   "window and use the ✕ on the note."))
            return
        super().accept()

    def get_data(self):
        return self.text_edit.toPlainText().strip(), self.tags_edit.text().strip(), "||".join(self.snapshots)


def _take_given_width(label: QLabel):
    """A word-wrapped label that takes the width it is given instead of demanding the width of
    its longest word: a long file name or URL in a note must not widen the whole card."""
    policy = label.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    policy.setHeightForWidth(True)
    label.setSizePolicy(policy)




class NoteCardWidget(QFrame):
    """Interactive Card representing a single saved smart note with timestamp, snapshot thumbnail(s), and quick actions.

    Its width always follows the notes list: slides, tags and button rows wrap and scale
    instead of asking for more room (see ui/responsive_layouts.py)."""
    seek_requested = pyqtSignal(int)
    play_video_requested = pyqtSignal(int, int) # (video_id, timestamp_ms)
    delete_requested = pyqtSignal(int) # note_id
    note_updated = pyqtSignal(dict) # note_dict
    copy_to_notebook_requested = pyqtSignal(dict) # note_dict
    add_snapshot_requested = pyqtSignal(int) # note_id

    SINGLE_SLIDE_MAX = QSize(320, 180)   # a note's only slide
    TILE_SLIDE_MAX = QSize(230, 130)     # each slide when a note has several
    TILE_MIN_WIDTH = 110                 # narrower tiles than this wrap onto another row

    def __init__(self, note: dict, show_video_title: bool = False, parent=None):
        super().__init__(parent)
        self.note = dict(note)
        # The row this card was built from: a list reuses the card while the database still
        # returns exactly this row (self.note may be refreshed by the card's own actions)
        self.source_note = dict(note)
        self.show_video_title = show_video_title
        self.setObjectName("noteCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        # Styled by the application theme (ui/styles.py, note card rules, by object name): the
        # ~15 style sheets each card used to set made building a list ~30 % slower.

        # Default size constraint: the card takes the width the notes list gives it. (A minimum-
        # size constraint made the card as wide as its widest row and pushed the list sideways.)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # 1. Top Meta Header: Timestamp and Edit on the left (always reachable, even if something
        # ever makes the card wider than the list again), Delete on the far right
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)

        # Clickable Timestamp Badge
        ts_str = format_time(self.note.get('timestamp_ms', 0))
        self.ts_btn = QPushButton(f"⏱️ {ts_str}")
        self.ts_btn.setObjectName("noteTsBtn")
        self.ts_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.ts_btn.setToolTip(tr("Click to seek video directly to this timestamp"))
        self.ts_btn.clicked.connect(self._on_seek)
        top_row.addWidget(self.ts_btn)

        # Edit Note Action Button
        self.edit_btn = QPushButton(tr("✏️ Edit"))
        self.edit_btn.setObjectName("noteEditBtn")
        self.edit_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.edit_btn.setToolTip(tr("Edit note content, tags, and attached slides"))
        self.edit_btn.clicked.connect(self._on_edit_note)
        top_row.addWidget(self.edit_btn)

        top_row.addStretch()

        # Delete Action Button
        self.del_btn = QPushButton("✕")
        self.del_btn.setFixedSize(22, 22)
        # padding: 0 (note card rules, ui/styles.py) - the theme's 6px 14px button padding left no room
        # for the glyph in a 22 px button, so the ✕ was invisible (but still clickable)
        self.del_btn.setObjectName("noteDelBtn")
        self.del_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.del_btn.setToolTip(tr("Delete this note"))
        self.del_btn.clicked.connect(self._on_delete_clicked)
        top_row.addWidget(self.del_btn)

        layout.addLayout(top_row)

        # 2. Dedicated Lesson Title Row (isolated from action buttons to prevent crowding). Always
        # built, shown in the course timeline and hidden in the one-lesson view, so a list can
        # switch between the two without rebuilding its cards.
        self.video_title_lbl = QLabel(f"🎬 <b>{html.escape(self.note.get('video_title') or '')}</b>")
        self.video_title_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.video_title_lbl.setWordWrap(True)
        _take_given_width(self.video_title_lbl)
        self.video_title_lbl.setObjectName("noteVideoTitle")
        layout.addWidget(self.video_title_lbl)
        self.set_show_video_title(show_video_title)

        # 3. Tags (below the header; they wrap onto more lines instead of widening the card)
        # Containers are created inside the card: _render_tags/_render_snapshots call
        # setVisible(True) on them before they are added to the layout, and a parentless
        # widget made visible is a top-level window - each card used to flash its slides up as
        # a separate window ("propagateSizeHints" warnings) and queue a re-layout per slide.
        self.tags_container = QWidget(self)
        self.tags_layout = FlowLayout(self.tags_container, spacing=4)
        self._render_tags()
        layout.addWidget(self.tags_container)

        # 4. Slides: one slide up to 320 px wide, several as a grid of equal tiles that wraps
        # into as many columns as fit. Images scale down with the card instead of widening it.
        self.snaps_container = QWidget(self)
        self.snaps_layout = TileGridLayout(self.snaps_container, min_tile=self.TILE_MIN_WIDTH,
                                           max_tile=self.TILE_SLIDE_MAX.width(),
                                           max_single=self.SINGLE_SLIDE_MAX.width(), spacing=10)
        self.snaps_layout.setContentsMargins(0, 2, 0, 2)
        self._render_snapshots()
        layout.addWidget(self.snaps_container)

        # 5. Quick Actions Row for Slide & Notebook
        card_tools = FlowLayout(spacing=6)
        card_tools.setContentsMargins(0, 2, 0, 2)

        # Add Snapshot / Slide Button
        self.add_snap_btn = QPushButton(tr("📸 + Slide"))
        self.add_snap_btn.setObjectName("noteAddSlideBtn")
        self.add_snap_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.add_snap_btn.setToolTip(tr("Add another screenshot / slide to this note"))
        self.add_snap_btn.clicked.connect(self._on_add_snapshot_clicked)
        card_tools.addWidget(self.add_snap_btn)

        # Copy to Notebook Action Button
        self.copy_nb_btn = QPushButton(tr("📋 Notebook"))
        self.copy_nb_btn.setObjectName("noteNotebookBtn")
        self.copy_nb_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.copy_nb_btn.setToolTip(tr("Append this note and its slides to a course notebook"))
        self.copy_nb_btn.clicked.connect(lambda: self._on_copy_to_notebook())
        card_tools.addWidget(self.copy_nb_btn)

        layout.addLayout(card_tools)

        # 6. Note Content Text
        self.body_lbl = QLabel(self.note.get('note_text', ''))
        self.body_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.body_lbl.setWordWrap(True)
        _take_given_width(self.body_lbl)
        self.body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body_lbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.body_lbl.customContextMenuRequested.connect(self._on_body_custom_context_menu)
        self.body_lbl.setObjectName("noteBody")
        layout.addWidget(self.body_lbl)
        self.body_lbl.setHidden(not self.note.get('note_text'))   # a note may be a slide alone

    def set_show_video_title(self, show: bool):
        self.show_video_title = bool(show)
        self.video_title_lbl.setVisible(self.show_video_title and bool(self.note.get('video_title')))

    @staticmethod
    def _clear(layout):
        while layout.count() > 0:
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def _render_tags(self):
        self._clear(self.tags_layout)

        tags = [t.strip() for t in self.note.get('tags', '').split(',') if t.strip()]
        if not tags:
            self.tags_container.setVisible(False)
            return

        self.tags_container.setVisible(True)
        for t in tags:
            tag_clean = t.lstrip('#')
            tag_lbl = QLabel(f"#{tag_clean}")
            tag_lbl.setTextFormat(Qt.TextFormat.PlainText)
            tag_lbl.setObjectName("noteTag")
            tag_lower = tag_clean.lower()
            kind = next((k for k, words in self._TAG_KINDS if any(w in tag_lower for w in words)), "other")
            tag_lbl.setProperty("kind", kind)
            self.tags_layout.addWidget(tag_lbl)

    _TAG_KINDS = (("entry", ("entry",)), ("exit", ("exit",)), ("important", ("important", "key")),
                  ("formula", ("formula",)), ("exam", ("exam",)))

    def _slide_button(self, text: str, tooltip: str, kind: str, compact: bool) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn.setObjectName("slideBtn")
        btn.setProperty("kind", kind)
        btn.setProperty("compact", "yes" if compact or kind == "remove" else "no")
        return btn

    def _slide_tile(self, snap_path: str, index: int, single: bool) -> QWidget:
        """One slide: the image (scales with the tile) and its Copy / Annotate / Remove buttons.
        A lone slide gets labelled buttons; tiles in a grid get compact icon buttons so that a
        narrow tile never needs more width than its image."""
        tile = QWidget(self.snaps_container)
        col = QVBoxLayout(tile)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(4)

        thumb = SlideThumbnail(snap_path, self.SINGLE_SLIDE_MAX if single else self.TILE_SLIDE_MAX)
        thumb.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        prefix = "" if single else tr("Slide {n} - ").format(n=index + 1)
        thumb.setToolTip(tr("{prefix}Click to view in Lightbox | Drag into Notebook | Right-click "
                            "for menu").format(prefix=prefix))
        thumb.clicked.connect(self._open_image_lightbox)
        thumb.context_menu_requested.connect(self._show_snap_context_menu)
        col.addWidget(thumb)

        buttons = FlowLayout(spacing=6 if single else 4)
        copy_tip = tr("Copy slide image to clipboard (Paste anywhere with Ctrl+V)")
        copy_btn = self._slide_button(tr("📋 Copy Slide") if single else "📋", copy_tip, "copy", not single)
        copy_btn.clicked.connect(lambda _, p=snap_path, b=copy_btn: self._copy_snapshot_to_clipboard(p, b))
        buttons.addWidget(copy_btn)

        annotate_btn = self._slide_button(tr("✏️ Annotate") if single else "✏️",
                                          tr("Draw on / annotate this slide"), "annotate", not single)
        annotate_btn.clicked.connect(lambda _, p=snap_path: self._open_editor(p))
        buttons.addWidget(annotate_btn)

        rm_btn = self._slide_button("✕", tr("Remove this slide from note"), "remove", not single)
        rm_btn.clicked.connect(lambda _, p=snap_path: self._remove_snapshot(p))
        buttons.addWidget(rm_btn)
        col.addLayout(buttons)
        return tile

    def _render_snapshots(self):
        self._clear(self.snaps_layout)

        snap_raw = self.note.get('snapshot_path')
        resolved_snaps = database.resolve_all_snapshot_paths(snap_raw) if snap_raw else []
        valid_snaps = [p for p in resolved_snaps if os.path.exists(p)]
        if not valid_snaps:
            self.snaps_container.setVisible(False)
            return

        self.snaps_container.setVisible(True)
        single = len(valid_snaps) == 1
        for index, snap_path in enumerate(valid_snaps):
            self.snaps_layout.addWidget(self._slide_tile(snap_path, index, single))

    def _remove_snapshot(self, path_to_remove: str):
        text = tr("Remove this slide from the note?\n\nThe note keeps its text, and the picture file "
                  "stays in the library's snapshots folder (📸 Attach Slide Screenshot… → Choose Image "
                  "from File… adds it again).")
        if DarkMessageBox.confirm_danger(self, tr("Remove Slide"), text, tr("Remove Slide")):
            database.remove_snapshot_from_note(self.note['id'], path_to_remove)
            updated = database.get_note_by_id(self.note['id'])
            if updated:
                self.note = updated
            self._render_snapshots()
            self.note_updated.emit(self.note)

    def _on_add_snapshot_clicked(self):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 4px;
                font-size: 11px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
        """)
        snap_frame_act = menu.addAction(tr("📸 Capture Current Video Frame"))
        snap_frame_act.triggered.connect(lambda *_: self.add_snapshot_requested.emit(self.note['id']))
        
        pick_file_act = menu.addAction(tr("📁 Choose Image from File..."))
        pick_file_act.triggered.connect(self._on_pick_image_file)
        
        menu.exec(self.add_snap_btn.mapToGlobal(QPoint(0, self.add_snap_btn.height())))

    def _on_pick_image_file(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self, tr("Select Image to Attach to Note"), "", config.image_file_dialog_filter()
        )
        if not fpath:
            return
        dest_file = copy_picture_into_library(self, fpath, "slide_attached")
        if dest_file:
            database.add_snapshot_to_note(self.note['id'], str(dest_file.resolve()))
            updated = database.get_note_by_id(self.note['id'])
            if updated:
                self.note = updated
            self._render_snapshots()
            self.note_updated.emit(self.note)

    def contextMenuEvent(self, event):
        self._show_card_context_menu(event.globalPosition().toPoint())
        event.accept()

    def _on_body_custom_context_menu(self, pos: QPoint):
        self._show_card_context_menu(self.body_lbl.mapToGlobal(pos))

    def _show_card_context_menu(self, global_pos: QPoint):
        """Right-click context menu for the note card."""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 4px;
                font-size: 11px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background-color: #30363D;
                margin: 4px 6px;
            }
        """)

        if hasattr(self.body_lbl, 'hasSelectedText') and self.body_lbl.hasSelectedText():
            sel_text = self.body_lbl.selectedText()
            copy_sel_act = menu.addAction(tr("📋 Copy Selected Text"))
            copy_sel_act.triggered.connect(lambda *_: QApplication.clipboard().setText(sel_text))
            menu.addSeparator()

        edit_act = menu.addAction(tr("✏️ Edit Note..."))
        edit_act.triggered.connect(lambda *_: self._on_edit_note())

        copy_nb_act = menu.addAction(tr("📋 Copy Note && Slides to a Course Notebook"))
        copy_nb_act.triggered.connect(lambda *_: self._on_copy_to_notebook(global_pos))

        menu.addSeparator()

        add_snap_act = menu.addAction(tr("📸 Attach Slide Screenshot..."))
        add_snap_act.triggered.connect(lambda *_: self._on_add_snapshot_clicked())

        copy_text_act = menu.addAction(tr("📋 Copy Entire Note Text"))
        copy_text_act.triggered.connect(lambda *_: QApplication.clipboard().setText(self.note.get('note_text', '')))

        seek_act = menu.addAction(tr("⏱️ Seek to Timestamp"))
        seek_act.triggered.connect(lambda *_: self._on_seek())

        menu.addSeparator()

        del_act = menu.addAction(tr("🗑️ Delete Note"))
        del_act.triggered.connect(lambda *_: self._on_delete_clicked())

        menu.exec(global_pos)

    def _on_delete_clicked(self):
        """Deleting a note cannot be undone in the player, so it is confirmed first (the ✕ sits
        on the same card as everything else and is easy to hit by mistake)."""
        first_line = next((ln.strip() for ln in (self.note.get('note_text') or '').splitlines() if ln.strip()), "")
        if len(first_line) > 70:
            first_line = first_line[:69] + "…"
        ts = format_time(self.note.get('timestamp_ms', 0))
        text = tr("Delete the note at {time}?").format(time=ts)
        if first_line:
            text += f"\n\n“{first_line}”"
        raw_slides = (self.note.get('snapshot_path') or '').replace("\n", "||")
        n_slides = len([p for p in raw_slides.split("||") if p.strip()])
        text += "\n\n" + (tr("The note text and its {count} slide link(s) are removed, and the player "
                             "cannot undo it. Slide picture files stay on disk.") if n_slides else
                          tr("The note text is removed, and the player cannot undo it. Slide picture "
                             "files stay on disk.")).format(count=n_slides)
        if DarkMessageBox.confirm_danger(self, tr("Delete Note"), text, tr("Delete Note")):
            self.delete_requested.emit(self.note['id'])

    def _on_seek(self):
        """The note's time: the window opens its lesson (or jumps in it, when it is the one in
        the player). Only that: a second "seek" sent along with it moved whatever lesson was in
        the player when the note's lesson could not be opened (file missing, lesson removed)."""
        self.play_video_requested.emit(self.note.get('video_id'), self.note.get('timestamp_ms', 0))

    def _open_image_lightbox(self, path: str):
        dlg = ImageViewerDialog(path, self)
        dlg.exec()
        self._render_snapshots()
        self.note_updated.emit(self.note)

    def _open_editor(self, path: str):
        dlg = SnapshotEditorDialog(path, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            from PyQt6.QtGui import QPixmapCache
            QPixmapCache.clear()
            self._render_snapshots()
            self.note_updated.emit(self.note)

    def _on_edit_note(self):
        dlg = EditNoteDialog(
            self.note.get('note_text', ''),
            self.note.get('tags', ''),
            parent=self,
            note_id=self.note.get('id'),
            snapshot_path=self.note.get('snapshot_path', '')
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_text, new_tags, new_snaps = dlg.get_data()
            if new_text or new_snaps:        # the dialog accepts nothing emptier
                database.update_note(self.note['id'], new_text, new_tags)
                database.set_note_snapshots(self.note['id'], new_snaps.split("||") if new_snaps else [])
                updated = database.get_note_by_id(self.note['id'])
                if updated:
                    self.note = updated
                self.body_lbl.setText(new_text)
                self.body_lbl.setHidden(not new_text)
                self._render_tags()
                self._render_snapshots()
                self.note_updated.emit(self.note)

    def _copy_snapshot_to_clipboard(self, snap_path: str, btn: QPushButton = None):
        """Copies the snapshot image and markdown reference to system clipboard."""
        if not os.path.exists(snap_path):
            return
        cb = QApplication.clipboard()
        mime = QMimeData()
        posix = Path(snap_path).resolve().as_posix()
        mime.setUrls([QUrl.fromLocalFile(snap_path)])
        mime.setImageData(QImage(snap_path))
        mime.setText(notebook_links.image_link(posix))
        cb.setMimeData(mime)
        if btn:
            orig_text, orig_style = btn.text(), btn.styleSheet()
            btn.setText("✓" if len(orig_text) <= 2 else tr("✓ Copied!"))
            btn.setStyleSheet("background-color: #238636; color: #FFFFFF; font-size: 10px; font-weight: bold; border-radius: 4px; padding: 2px 6px;")

            def restore():
                try:
                    btn.setText(orig_text)
                    btn.setStyleSheet(orig_style)
                except RuntimeError:
                    pass   # the card was redrawn meanwhile and this button no longer exists
            QTimer.singleShot(1500, restore)

    def _show_snap_context_menu(self, snap_path: str, global_pos: QPoint):
        """Right-click context menu on slide screenshot thumbnail."""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #161B22;
                color: #C9D1D9;
                border: 1px solid #30363D;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 14px;
                border-radius: 4px;
                font-size: 11px;
            }
            QMenu::item:selected {
                background-color: #1F6FEB;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background-color: #30363D;
                margin: 4px 6px;
            }
        """)
        copy_act = menu.addAction(tr("📋 Copy Image to Clipboard"))
        copy_act.triggered.connect(lambda *_: self._copy_snapshot_to_clipboard(snap_path))

        copy_md_act = menu.addAction(tr("📝 Copy as Markdown Link"))
        copy_md_act.triggered.connect(lambda *_: QApplication.clipboard().setText(
            notebook_links.image_link(Path(snap_path).resolve().as_posix())))

        menu.addSeparator()
        edit_act = menu.addAction(tr("✏️ Annotate Slide..."))
        edit_act.triggered.connect(lambda *_: self._open_editor(snap_path))

        view_act = menu.addAction(tr("🔍 View Fullscreen (Lightbox)"))
        view_act.triggered.connect(lambda *_: self._open_image_lightbox(snap_path))

        menu.addSeparator()
        rm_act = menu.addAction(tr("✕ Remove Slide from Note"))
        rm_act.triggered.connect(lambda *_: self._remove_snapshot(snap_path))

        menu.exec(global_pos)

    def _on_copy_to_notebook(self, global_pos: QPoint = None):
        """Copies note content and all attached screenshots into a course notebook (asks which one
        when the course has several)."""
        v_id = self.note.get('video_id')
        p_id = self.note.get('playlist_id')
        lesson_title = self.note.get('video_title')
        if not p_id and v_id:
            vid = database.get_video_by_id(v_id)
            if vid:
                p_id = vid.get('playlist_id')
                if not lesson_title:
                    lesson_title = vid.get('title')

        if not lesson_title:
            lesson_title = tr("Lesson")

        ts_str = format_time(self.note.get('timestamp_ms', 0))
        note_body = self.note.get('note_text', '').strip()
        entry_parts = [f"### 📌 [{lesson_title} @ {ts_str}]"]
        if note_body:
            entry_parts.append(note_body)

        # Include attached screenshots/slides formatted as Markdown images
        snap_raw = self.note.get('snapshot_path')
        if snap_raw:
            snaps = database.resolve_all_snapshot_paths(snap_raw)
            for s in snaps:
                if os.path.exists(s):
                    posix_path = Path(s).resolve().as_posix()
                    entry_parts.append(notebook_links.image_link(posix_path))

        tags = self.note.get('tags', '').strip()
        if tags:
            entry_parts.append("*" + tr("Tags: {tags}").format(tags=tags) + "*")

        entry_text = "\n\n".join(entry_parts) + "\n"

        if not p_id:
            DarkMessageBox.warning(self, tr("Course Notebook"), tr("This note is not associated with an active course playlist."))
            return
        books = database.get_notebooks(p_id)
        notebook_id = database.MAIN_NOTEBOOK_ID
        if len(books) > 1:                       # several notebooks: ask which one
            menu = QMenu(self)
            menu.setStyleSheet("""
                QMenu { background-color: #161B22; color: #C9D1D9; border: 1px solid #30363D; padding: 4px; }
                QMenu::item { padding: 6px 14px; border-radius: 4px; font-size: 11px; }
                QMenu::item:selected { background-color: #1F6FEB; color: #FFFFFF; }
            """)
            menu.addSection(tr("Copy note && slides into"))
            actions = {menu.addAction(f"{i}  {b['title']}" if i <= 9 else b["title"]): b["id"]
                       for i, b in enumerate(books, start=1)}
            pos = global_pos or self.copy_nb_btn.mapToGlobal(QPoint(0, self.copy_nb_btn.height()))
            chosen = menu.exec(pos)
            if chosen not in actions:
                return
            notebook_id = actions[chosen]
        from ui.notebooks import append_entry   # imported here: ui.notebooks imports this module
        if append_entry(p_id, notebook_id, entry_text):
            self.copy_nb_btn.setText("✓")

            def restore():
                try:
                    self.copy_nb_btn.setText(tr("📋 Notebook"))
                except RuntimeError:
                    pass   # the card was redrawn meanwhile
            QTimer.singleShot(1500, restore)
            self.copy_to_notebook_requested.emit(self.note)


class NoteCardList:
    """The note cards of a notes list (Notes Hub, notes drawer), kept and reused between
    refreshes: a card stays while the database returns exactly the row it was built from.
    Building a card costs ~9 ms; switching between the lesson's notes and the course timeline,
    searching or reopening the list only re-orders and shows existing cards. New cards beyond
    the first screenful are built a few at a time between events, so a long list appears at once
    and the window keeps responding while the rest is added. Cards belong to one course; another
    course starts a fresh set."""
    FIRST_BATCH = 8          # cards built immediately (more than fit on screen)
    BATCH = 4                # cards built per event-loop turn afterwards (~40 ms)

    def __init__(self, layout, empty_widget, make_card):
        self._layout = layout              # VerticalListLayout ending with a stretch
        self._empty = empty_widget
        self._make_card = make_card        # (note dict, show_title) -> NoteCardWidget
        self._cards = {}                   # note id -> card
        self._course = object()            # course of the cards in _cards
        self._slots = []                   # wanted order: card, or None while still to build
        self._todo = []                    # [(slot index, note, show_title)] still to build
        # owned by the list's widget: it dies with the list, never fires into a deleted one
        self._timer = QTimer(layout.parentWidget())
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._build_some)

    def show_notes(self, notes: list, show_title: bool, course_id, complete: bool):
        """Lists `notes` in order. `complete`: the list holds every note of the course (no
        filter), so a card whose note is missing belongs to a deleted note and is dropped."""
        self._timer.stop()
        self._todo = []
        if course_id != self._course:
            for card in list(self._cards.values()):
                self._drop(card)
            self._course = course_id
        slots, todo = [], []
        for i, n in enumerate(notes):
            card = self._cards.get(n['id'])
            if card is not None and card.source_note != n:
                self._drop(card)                            # the note changed: rebuild its card
                card = None
            if card is not None:
                card.set_show_video_title(show_title)
            else:
                todo.append((i, n, show_title))
            slots.append(card)
        listed = {id(c) for c in slots if c is not None}
        for card in list(self._cards.values()):
            if id(card) not in listed:
                if complete:
                    self._drop(card)
                else:
                    card.hide()                             # filtered out for now
        self._slots = slots
        self._todo = todo
        # build the first screenful now (in order), the rest a few at a time afterwards
        first = [t for t in todo[:self.FIRST_BATCH]]
        self._todo = todo[self.FIRST_BATCH:]
        for i, n, title in first:
            self._slots[i] = self._new_card(n, title)
        self._relist()
        if self._todo:
            self._timer.start()

    def _new_card(self, note, show_title):
        card = self._make_card(note, show_title)
        self._cards[note['id']] = card
        return card

    def _relist(self):
        """Puts the built cards into the layout in their order. The layout is switched off
        meanwhile: otherwise every card shown re-runs the layout of the whole list."""
        layout = self._layout
        layout.setEnabled(False)
        try:
            while layout.count() > 1:
                layout.takeAt(0)
            built = [c for c in self._slots if c is not None]
            self._empty.setVisible(not self._slots)
            if not self._slots:
                layout.insertWidget(0, self._empty)
            for idx, card in enumerate(built):
                layout.insertWidget(idx, card)
                card.show()
        finally:
            layout.setEnabled(True)
            layout.invalidate()
            layout.activate()

    def _build_some(self):
        """Adds the next few cards at their places (only those are inserted)."""
        batch, self._todo = self._todo[:self.BATCH], self._todo[self.BATCH:]
        layout = self._layout
        layout.setEnabled(False)
        try:
            for i, n, title in batch:
                if i < len(self._slots) and self._slots[i] is None:
                    card = self._new_card(n, title)
                    self._slots[i] = card
                    layout.insertWidget(sum(1 for c in self._slots[:i] if c is not None), card)
                    card.show()
        finally:
            layout.setEnabled(True)
            layout.invalidate()
            layout.activate()
        if self._todo:
            self._timer.start()

    def building(self) -> bool:
        """True while cards of the current list are still being added."""
        return bool(self._todo)

    def finish(self):
        """Builds every remaining card now (exports, tests)."""
        self._timer.stop()
        if self._todo:
            todo, self._todo = self._todo, []
            for i, n, title in todo:
                if i < len(self._slots) and self._slots[i] is None:
                    self._slots[i] = self._new_card(n, title)
            self._relist()

    def discard(self, note_id: int):
        card = self._cards.get(note_id)
        if card is not None:
            self._drop(card)
            self._slots = [c for c in self._slots if c is not card]

    def clear(self):
        self._timer.stop()
        self._todo = []
        for card in list(self._cards.values()):
            self._drop(card)
        self._slots = []

    def listed(self) -> list:
        layout = self._layout
        return [layout.itemAt(i).widget() for i in range(layout.count())
                if isinstance(layout.itemAt(i).widget(), NoteCardWidget)]

    def _drop(self, card):
        note_id = card.source_note.get('id')
        if self._cards.get(note_id) is card:
            del self._cards[note_id]
        card.hide()
        card.deleteLater()


class SmartNotesWorkspace(QWidget):
    """
    Dedicated Side-by-Side Smart Notes Workspace.
    Features:
    - 📸 High-res frame snapshot capture
    - ⏱️ Dynamic time-synchronized bookmarks
    - 🏷️ Quick tags (#important, #formula, #exam, #question)
    - 🔍 Live keyword & tag filtering
    - 🔮 1-Click Export to wiki-linked Markdown, text to paste, flash cards (TSV) and HTML Study Guides
    """
    seek_requested = pyqtSignal(int)
    play_video_requested = pyqtSignal(int, int) # (video_id, timestamp_ms)
    capture_snapshot_requested = pyqtSignal()   # triggers VLC snapshot
    add_snapshot_for_note_requested = pyqtSignal(int) # note_id
    # the notes drawer shows the same notes and the same waiting slide (see NotesWidget)
    notes_changed = pyqtSignal()
    staged_snapshot_changed = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active_video_id = None
        self.active_playlist_id = None
        self.current_time_ms = 0
        self.staged_snapshot_path = None
        self.scope_filter = "course" # "lesson" or "course" (default to full course timeline)
        self._notes_dirty = False        # refresh skipped while hidden; done when shown

        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(12)

        # === 1. TOP HEADER & EXPORT TOOLBAR ===
        header_layout = QHBoxLayout()
        header_layout.setSpacing(10)

        title_box = QVBoxLayout()
        title_lbl = QLabel(tr("📝 Smart Notes & Study Workspace"))
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #FFFFFF;")
        sub_lbl = QLabel(tr("Take timestamped notes, capture high-res slides, and export them for note apps, as flash cards or documents."))
        sub_lbl.setStyleSheet("font-size: 11px; color: #888888;")
        title_box.addWidget(title_lbl)
        title_box.addWidget(sub_lbl)
        header_layout.addLayout(title_box)

        header_layout.addStretch()

        # Export Dropdown Menu Button
        self.export_menu_btn = QPushButton(tr("🔮 Export Notes ▾"))
        self.export_menu_btn.setFixedHeight(34)
        self.export_menu_btn.setStyleSheet("""
            QPushButton {
                background-color: #242424;
                border: 1px solid #3E3E3E;
                border-radius: 6px;
                color: #FFFFFF;
                font-weight: 600;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background-color: #353535;
                border-color: #666666;
            }
        """)
        
        export_menu = QMenu(self)
        export_menu.setStyleSheet("background-color: #1F1F1F; color: #FFFFFF; border: 1px solid #383838;")
        
        export_course_doc_act = export_menu.addAction(tr("📝 Export Course Document for Word Processors (.odt)..."))
        export_course_doc_act.triggered.connect(self._export_course_document)

        export_course_json_act = export_menu.addAction(tr("📦 Export Full Course JSON (For Custom Note Apps)..."))
        export_course_json_act.triggered.connect(self._export_course_json)

        export_course_html_act = export_menu.addAction(tr("📑 Export Complete Course Study Guide (HTML)..."))
        export_course_html_act.triggered.connect(self._export_course_guide_html)

        export_course_md_act = export_menu.addAction(tr("📚 Export Complete Course Study Guide (Markdown .md)..."))
        export_course_md_act.triggered.connect(self._export_course_guide_md)

        export_menu.addSeparator()

        copy_notes_act = export_menu.addAction(tr("📋 Copy Notes to Paste into a Note App (Current Lesson)"))
        copy_notes_act.triggered.connect(self._export_clipboard_notes)

        wiki_md_act = export_menu.addAction(tr("🔮 Export Lesson as Wiki-Linked Markdown (.md)..."))
        wiki_md_act.triggered.connect(self._export_wiki_markdown)

        flashcards_act = export_menu.addAction(tr("📇 Export Lesson as Flashcards (.tsv)..."))
        flashcards_act.triggered.connect(self._export_flashcards)

        html_act = export_menu.addAction(tr("📄 Export Lesson Printable HTML Guide..."))
        html_act.triggered.connect(self._export_html)

        self.export_menu = export_menu
        # Course exports include the notebooks: typing still waiting for its 400 ms save is
        # written first (ui.notebooks.flush_all)
        export_menu.aboutToShow.connect(_flush_notebooks)
        self.export_menu_btn.setMenu(self.export_menu)
        self.export_menu_btn.clicked.connect(self.export_menu_btn.showMenu)
        header_layout.addWidget(self.export_menu_btn)

        main_layout.addLayout(header_layout)

        # === 2. FILTER & SEARCH TOOLBAR ===
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        # Scope Switcher (Current Lesson vs Entire Course Timeline)
        self.scope_lesson_btn = QPushButton(tr("⏱️ Current Lesson"))
        self.scope_lesson_btn.setObjectName("filterPill")
        self.scope_lesson_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scope_lesson_btn.setCheckable(True)
        self.scope_lesson_btn.setChecked(False)
        self.scope_lesson_btn.clicked.connect(lambda: self._set_scope("lesson"))
        filter_bar.addWidget(self.scope_lesson_btn)

        self.scope_course_btn = QPushButton(tr("📚 Course Timeline"))
        self.scope_course_btn.setObjectName("filterPill")
        self.scope_course_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scope_course_btn.setCheckable(True)
        self.scope_course_btn.setChecked(True)
        self.scope_course_btn.clicked.connect(lambda: self._set_scope("course"))
        filter_bar.addWidget(self.scope_course_btn)

        self.scope_group = QButtonGroup(self)
        self.scope_group.setExclusive(True)
        self.scope_group.addButton(self.scope_lesson_btn)
        self.scope_group.addButton(self.scope_course_btn)

        filter_bar.addSpacing(10)

        # Search Bar (Free text and tag search)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(tr("🔍 Search notes, tags, keywords..."))
        self.search_edit.setFixedHeight(32)
        self.search_edit.setClearButtonEnabled(True)
        # Filter once typing pauses, not on every keystroke
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refresh_notes)
        self.search_edit.textChanged.connect(self._search_timer.start)
        filter_bar.addWidget(self.search_edit, stretch=1)

        # Shows / hides the notebooks on the right. It looked like the two blue scope pills
        # beside it, as if it were a third choice of which notes to list (2026-12-11), so it is
        # styled like the header's Playlist / Notes switches and sits on the notebooks' side.
        self.scope_notebook_toggle_btn = QPushButton(tr("📌 Notebooks"))
        self.scope_notebook_toggle_btn.setObjectName("sidebarToggleBtn")
        self.scope_notebook_toggle_btn.setToolTip(tr("Show or hide the course notebooks beside the notes"))
        self.scope_notebook_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scope_notebook_toggle_btn.setCheckable(True)
        self.scope_notebook_toggle_btn.setChecked(True)
        self.scope_notebook_toggle_btn.clicked.connect(self._toggle_notebook_pane)
        filter_bar.addWidget(self.scope_notebook_toggle_btn)

        # === 3. COMPOSER CARD (TAKE NEW NOTE) ===
        composer_frame = QFrame()
        composer_frame.setStyleSheet("""
            QFrame {
                background-color: #161616;
                border: 1px solid #2E2E2E;
                border-radius: 8px;
                padding: 6px;
            }
        """)
        composer_layout = QVBoxLayout(composer_frame)
        composer_layout.setContentsMargins(10, 8, 10, 8)
        composer_layout.setSpacing(8)

        # Composer Header Row: Timestamp + Snap Button + Tags Quick Add
        comp_header = QHBoxLayout()
        comp_header.setSpacing(8)

        self.comp_ts_btn = QPushButton()
        self.moment = NoteMoment(self.comp_ts_btn, lambda ms: tr("⏱️ Bookmark at: {format_time}").format(
            format_time=format_time(ms)))
        comp_header.addWidget(self.comp_ts_btn)

        self.comp_snap_btn = QPushButton(tr("📸 Snap Current Frame (Alt+S)"))
        self.comp_snap_btn.setStyleSheet("""
            QPushButton {
                background-color: #1A3020;
                color: #4CAF50;
                font-weight: bold;
                border: 1px solid #254D2E;
                border-radius: 4px;
                padding: 4px 10px;
            }
            QPushButton:hover {
                background-color: #24422C;
                color: #81C784;
            }
        """)
        self.comp_snap_btn.clicked.connect(self._on_capture_snapshot)
        comp_header.addWidget(self.comp_snap_btn)

        comp_header.addStretch()
        composer_layout.addLayout(comp_header)

        # Snapshot Preview Thumbnail (if captured)
        self.snap_preview_widget = QWidget()
        snap_prev_layout = QHBoxLayout(self.snap_preview_widget)
        snap_prev_layout.setContentsMargins(0, 0, 0, 0)
        snap_prev_layout.setSpacing(8)
        self.snap_prev_img = QLabel()
        self.snap_prev_img.setFixedHeight(70)
        self.snap_prev_img.setStyleSheet("border: 1px solid #444; border-radius: 4px;")
        snap_prev_layout.addWidget(self.snap_prev_img)

        self.draw_snap_btn = QPushButton(tr("✏️ Draw / Annotate"))
        self.draw_snap_btn.setStyleSheet("""
            QPushButton {
                background-color: #1A3020;
                color: #4CAF50;
                font-weight: bold;
                border: 1px solid #254D2E;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #24422C;
            }
        """)
        self.draw_snap_btn.clicked.connect(self._open_staged_editor)
        snap_prev_layout.addWidget(self.draw_snap_btn)

        self.remove_snap_btn = QPushButton(tr("✕ Remove Slide"))
        self.remove_snap_btn.setStyleSheet("color: #FF6B6B; font-size: 11px;")
        self.remove_snap_btn.clicked.connect(self._discard_staged_snapshot)
        snap_prev_layout.addWidget(self.remove_snap_btn)
        snap_prev_layout.addStretch()
        self.snap_preview_widget.setVisible(False)
        composer_layout.addWidget(self.snap_preview_widget)

        # Note Text Input Area
        self.note_input = QTextEdit()
        self.note_input.setPlaceholderText(tr("✍️ Type key formula, summary, or question... (Press Ctrl+Enter to Save)"))
        self.note_input.setMinimumHeight(65)
        self.note_input.setMaximumHeight(110)
        composer_layout.addWidget(self.note_input)
        self.note_input.textChanged.connect(self._on_note_text_changed)
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = QShortcut(QKeySequence(seq), self.note_input, self._save_note)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

        # Bottom row of composer: Tag input + Save Button
        comp_bottom = QHBoxLayout()
        self.tag_input = QLineEdit()
        self.tag_input.setPlaceholderText(tr("Tags (comma separated, e.g. #important, #concept)..."))
        self.tag_input.setFixedHeight(32)
        self.tag_input.returnPressed.connect(self._save_note)
        comp_bottom.addWidget(self.tag_input, stretch=1)

        self.save_btn = QPushButton(tr("💾 Save Note (Ctrl+Enter)"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.setFixedHeight(32)
        self.save_btn.clicked.connect(self._save_note)
        comp_bottom.addWidget(self.save_btn)

        composer_layout.addLayout(comp_bottom)
        self.composer_frame = composer_frame

        # === 4. SCROLLABLE NOTES TIMELINE LIST ===
        self.scroll_area = QScrollArea()
        vertical_only(self.scroll_area)   # the list is never wider than the visible area
        self.scroll_area.setStyleSheet("QScrollArea { background-color: #121212; border: 1px solid #282828; border-radius: 8px; }")

        self.notes_container = QWidget()
        self.notes_layout = VerticalListLayout(self.notes_container)
        self.notes_layout.setContentsMargins(10, 10, 10, 10)
        self.notes_layout.setSpacing(10)
        self.notes_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.notes_layout.addStretch()

        self.empty_lbl = QLabel(tr("No study notes found for this filter. Take a note above!"))
        self.empty_lbl.setStyleSheet("color: #8B949E; font-size: 13px; padding: 20px; font-style: italic;")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.empty_lbl.setParent(self.notes_container)
        self.empty_lbl.hide()

        self.scroll_area.setWidget(self.notes_container)
        self.card_list = NoteCardList(self.notes_layout, self.empty_lbl, self._make_card)

        # === 5. COURSE NOTEBOOKS (tabs + editor, shared with the notes drawer: ui/notebooks.py) ===
        from ui.notebooks import NotebookPanel   # imported here: ui.notebooks imports this module
        self.notebook_frame = QFrame()
        self.notebook_frame.setObjectName("notebookFrame")
        # Scoped to the frame: without a selector the border and padding reached every child
        self.notebook_frame.setStyleSheet(
            "QFrame#notebookFrame { background-color: #121212; border: 1px solid #282828; border-radius: 8px; }")
        nb_layout = QVBoxLayout(self.notebook_frame)
        nb_layout.setContentsMargins(14, 14, 14, 14)
        nb_layout.setSpacing(8)

        nb_title = QLabel(tr("📌 Course Notebooks"))
        nb_title.setStyleSheet("font-size: 14px; font-weight: bold; color: #FFFFFF;")
        nb_layout.addWidget(nb_title)

        self.notebook_panel = NotebookPanel(workspace_style=True)
        self.notebook_edit = self.notebook_panel.editor             # names used elsewhere
        self.nb_save_status = self.notebook_panel.status
        self.nb_save_timer = self.notebook_panel.save_timer
        self.notebook_edit.setPlaceholderText(
            tr("Write comprehensive course notes, key formulas, summary sheets, exam prep reminders, or curriculum outlines here...\n\n"
               "• Screenshots from the left pane can be copied (📋 Copy) and pasted (Ctrl+V) or dragged and dropped right here!\n"
               "• Pressing '📋 Notebook' on any note automatically includes its screenshots and notes into a notebook.\n"
               "• ＋ adds another notebook. While watching, keys 1-9 add a quick note to notebook 1-9.")
        )
        self.notebook_edit.setStyleSheet("""
            QTextEdit {
                background-color: #161616;
                border: 1px solid #333333;
                border-radius: 6px;
                color: #F0F0F0;
                padding: 14px;
                font-size: 13px;
                line-height: 1.6;
            }
            QTextEdit:focus {
                border: 1px solid #FF0000;
            }
        """)
        nb_layout.addWidget(self.notebook_panel, stretch=1)

        # Assemble Left Column (Filters, Quick Tags, Composer, Notes Scroll Area)
        self.left_pane = QWidget()
        left_layout = QVBoxLayout(self.left_pane)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        left_layout.addLayout(filter_bar)
        left_layout.addWidget(self.composer_frame)
        left_layout.addWidget(self.scroll_area, stretch=1)

        # Assemble Two-Column Splitter (Notes Timeline on Left, Course Notebook on Right)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setHandleWidth(4)
        self.main_splitter.setStyleSheet("""
            QSplitter::handle {
                background-color: #2A2A2A;
            }
            QSplitter::handle:pressed {
                background-color: #3A3A3A;
            }
        """)
        self.main_splitter.addWidget(self.left_pane)
        self.main_splitter.addWidget(self.notebook_frame)
        self.main_splitter.setStretchFactor(0, 3)
        self.main_splitter.setStretchFactor(1, 2)
        self.main_splitter.setSizes([580, 420])

        main_layout.addWidget(self.main_splitter, stretch=1)
        self.notebook_frame.setVisible(True)

    def flush_pending_saves(self):
        """Writes a pending (debounced) notebook edit immediately."""
        self.notebook_panel.flush_pending_saves()

    def _reload_course_notebook(self):
        self.notebook_panel.flush_pending_saves()
        if not self.active_playlist_id:
            playlists = database.get_all_playlists()
            if playlists:
                self.active_playlist_id = playlists[0]['id']
        if self.active_playlist_id:
            self.notebook_panel.set_course(self.active_playlist_id)

    def showEvent(self, event):
        super().showEvent(event)
        if self._notes_dirty:
            self.refresh_notes()
        self._reload_course_notebook()

    def set_active_video(self, video_id: int, playlist_id: int = None):
        """Sets the active video for notes and refreshes view."""
        self.flush_pending_saves()
        self.active_video_id = video_id
        self.moment.follow(video_id=video_id)
        if playlist_id:
            self.active_playlist_id = playlist_id
        elif video_id:
            v = database.get_video_by_id(video_id)
            if v:
                self.active_playlist_id = v.get('playlist_id')
        self.refresh_notes()
        self._reload_course_notebook()

    def set_current_time(self, time_ms: int):
        """Syncs the current video timestamp with the note composer."""
        self.current_time_ms = time_ms
        self.moment.follow(ms=time_ms)

    def _on_note_text_changed(self):
        if self.note_input.toPlainText().strip():
            self.moment.pin()
        elif not self.staged_snapshot_path:
            self.moment.unpin()

    def set_staged_snapshot(self, snapshot_path: str):
        """Displays captured slide frame in composer."""
        if snapshot_path and os.path.exists(snapshot_path):
            self.moment.pin()                  # the note is about the captured moment
            self.staged_snapshot_path = snapshot_path
            pix = QPixmap(snapshot_path)
            self.snap_prev_img.setPixmap(pix.scaled(130, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.snap_preview_widget.setVisible(True)

    def _clear_staged_snapshot(self):
        self.staged_snapshot_path = None
        self.snap_preview_widget.setVisible(False)
        if not self.note_input.toPlainText().strip():
            self.moment.unpin()

    def _discard_staged_snapshot(self):
        """✕ Remove Slide: gone from both composers."""
        self._clear_staged_snapshot()
        self.staged_snapshot_changed.emit(None)

    def _open_staged_editor(self):
        if not self.staged_snapshot_path or not os.path.exists(self.staged_snapshot_path):
            return
        dlg = SnapshotEditorDialog(self.staged_snapshot_path, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            from PyQt6.QtGui import QPixmapCache
            QPixmapCache.clear()
            pix = QPixmap(self.staged_snapshot_path)
            self.snap_prev_img.setPixmap(pix.scaled(130, 70, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.staged_snapshot_changed.emit(self.staged_snapshot_path)

    def _on_capture_snapshot(self):
        self.capture_snapshot_requested.emit()

    def _append_tag(self, tag_str: str):
        cur = self.tag_input.text().strip()
        if cur:
            if tag_str not in cur:
                self.tag_input.setText(f"{cur}, {tag_str}")
        else:
            self.tag_input.setText(tag_str)

    def _toggle_notebook_pane(self):
        visible = not self.notebook_frame.isVisible()
        self.notebook_frame.setVisible(visible)
        self.scope_notebook_toggle_btn.setChecked(visible)
        if visible:
            self._reload_course_notebook()

    def _set_scope(self, scope: str):
        self.scope_filter = scope
        self.refresh_notes()

    def _on_note_copied_to_notebook(self, note: dict):
        if not self.notebook_frame.isVisible():
            self.notebook_frame.setVisible(True)
            self.scope_notebook_toggle_btn.setChecked(True)
        self._reload_course_notebook()

    def _save_note(self):
        text = self.note_input.toPlainText().strip()
        if not text and not self.staged_snapshot_path:
            return                     # a slide alone is a note; an empty form is not
        tags = self.tag_input.text().strip()
        from ui.notes_widget import save_note_or_explain     # imports this module
        video_id, time_ms = self.moment.video_and_time()
        if not save_note_or_explain(self, video_id, time_ms, text, self.staged_snapshot_path, tags):
            return                     # the text stays in the box

        self.note_input.clear()
        self.tag_input.clear()
        had_slide = self.staged_snapshot_path is not None
        self._clear_staged_snapshot()
        self.moment.unpin()
        self.refresh_notes()
        if had_slide:
            self.staged_snapshot_changed.emit(None)    # saved with this note: not waiting any more
        self.notes_changed.emit()

    def _show_export_menu(self):
        """Displays the export dropdown menu directly beneath the button."""
        if hasattr(self, 'export_menu') and self.export_menu:
            self.export_menu.exec(self.export_menu_btn.mapToGlobal(QPoint(0, self.export_menu_btn.height())))

    def refresh_notes(self):
        """Shows the notes for the current scope and search. Existing cards are reused while
        their note is unchanged; while the workspace is hidden the refresh waits until it is
        shown (every lesson change used to rebuild the whole hidden list)."""
        self._search_timer.stop()
        if not self.isVisible():
            self._notes_dirty = True
            return
        self._notes_dirty = False

        if not self.active_video_id and not self.active_playlist_id:
            playlists = database.get_all_playlists()
            if playlists:
                self.active_playlist_id = playlists[0]['id']

        query = self.search_edit.text().strip()

        if self.scope_filter == "lesson" and self.active_video_id:
            notes = database.search_notes(query=query, video_id=self.active_video_id)
            show_title = False
        elif self.active_playlist_id:
            notes = database.search_notes(query=query, playlist_id=self.active_playlist_id)
            show_title = True
        else:
            notes = database.search_notes(query=query)
            show_title = True

        complete = (self.scope_filter != "lesson" or not self.active_video_id) and not query
        self.card_list.show_notes(notes, show_title, self.active_playlist_id, complete)

    def _make_card(self, note: dict, show_title: bool) -> "NoteCardWidget":
        # Built without a parent: its slides and buttons are then added to a widget that is not
        # on screen yet. Under a visible parent, Qt queued a separate "show" for every slide
        # tile and each re-ran the layout of the whole list (52 slides: ~0.9 s).
        card = NoteCardWidget(note, show_video_title=show_title)
        card.seek_requested.connect(self.seek_requested.emit)
        card.play_video_requested.connect(self.play_video_requested.emit)
        card.delete_requested.connect(self._on_delete_note)
        card.note_updated.connect(self._on_card_changed)
        card.copy_to_notebook_requested.connect(self._on_note_copied_to_notebook)
        card.add_snapshot_requested.connect(self.add_snapshot_for_note_requested.emit)
        return card

    def visible_cards(self) -> list:
        """The note cards currently listed, top to bottom."""
        return self.card_list.listed()

    def _on_card_changed(self, *_):
        self.refresh_notes()
        self.notes_changed.emit()

    def _on_delete_note(self, note_id: int):
        database.delete_note(note_id)
        self.card_list.discard(note_id)
        self.refresh_notes()
        self.notes_changed.emit()

    # === EXPORT HANDLERS ===

    def _export_clipboard_notes(self):
        if self.active_video_id:
            text = database.get_clipboard_notes_text(self.active_video_id)
            title = tr("Lesson Study Notes")
        elif self.active_playlist_id:
            text = database.get_course_clipboard_notes_text(self.active_playlist_id)
            title = tr("Course Study Notes")
        else:
            DarkMessageBox.warning(self, tr("No Notes Available"), tr("Please select a course or lesson to export notes."))
            return

        if text:
            clipboard = QApplication.clipboard()
            clipboard.setText(text)
            DarkMessageBox.information(self, tr("Notes Copied"), tr("📋 {title} copied to the clipboard.\n\n"
                                                                "Press Ctrl+V in your note app to "
                                                                "paste them, with their times.").format(
                                                                 title=title))

    def _export_wiki_markdown(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Choose the Folder of Your Markdown Notes"), export_start_path())
        if not folder:
            return
        if self.active_video_id:
            out_path = database.export_notes_to_wiki_markdown(self.active_video_id, folder)
            DarkMessageBox.information(self, tr("Markdown Export Complete"), tr("🔮 Lesson notes exported as "
                                                                            "Markdown with callouts to:\n"
                                                                            "{out_path}").format(
                                                                             out_path=out_path))
        elif self.active_playlist_id:
            out_path = database.export_course_notes_to_wiki_markdown(self.active_playlist_id, folder)
            DarkMessageBox.information(self, tr("Markdown Export Complete"), tr("🔮 Course notes exported as "
                                                                            "Markdown with callouts to:\n"
                                                                            "{out_path}").format(
                                                                             out_path=out_path))
        else:
            DarkMessageBox.warning(self, tr("No Notes Available"), tr("Please select a course or lesson to export notes."))

    def _export_flashcards(self):
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Save Flashcards"), export_start_path("study_flashcards.tsv"), tr("TSV Files (*.tsv)"))
        if not file_path:
            return
        if self.active_video_id:
            database.export_notes_to_flashcards_tsv(self.active_video_id, file_path)
            DarkMessageBox.information(self, tr("Flashcards Exported"), tr("📇 Lesson flashcards exported "
                                                                       "to:\n{file_path}\n\nA flashcard "
                                                                       "program can import this "
                                                                       "tab-separated file.").format(
                                                                        file_path=file_path))
        elif self.active_playlist_id:
            database.export_course_notes_to_flashcards_tsv(self.active_playlist_id, file_path)
            DarkMessageBox.information(self, tr("Flashcards Exported"), tr("📇 Course flashcards exported "
                                                                       "to:\n{file_path}\n\nA flashcard "
                                                                       "program can import this "
                                                                       "tab-separated file.").format(
                                                                        file_path=file_path))
        else:
            DarkMessageBox.warning(self, tr("No Notes Available"), tr("Please select a course or lesson to export notes."))

    def _export_html(self):
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Save HTML Study Guide"), export_start_path("study_guide.html"), tr("HTML Files (*.html)"))
        if not file_path:
            return
        if self.active_video_id:
            database.export_notes_to_html(self.active_video_id, file_path)
            DarkMessageBox.information(self, tr("HTML Guide Export Complete"), tr("📄 Printable lesson study "
                                                                              "guide saved to:\n{file_path}").format(
                                                                               file_path=file_path))
        elif self.active_playlist_id:
            database.export_course_study_guide_html(self.active_playlist_id, file_path)
            DarkMessageBox.information(self, tr("HTML Guide Export Complete"), tr("📑 Comprehensive course study "
                                                                              "guide saved to:\n{file_path}").format(
                                                                               file_path=file_path))
        else:
            DarkMessageBox.warning(self, tr("No Notes Available"), tr("Please select a course or lesson to export notes."))

    def _export_course_guide_md(self):
        playlist_id = self.active_playlist_id
        if not playlist_id:
            all_pl = database.get_all_playlists()
            if all_pl:
                playlist_id = all_pl[0]['id']
                self.active_playlist_id = playlist_id
        if not playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export the entire course study guide."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Study Guide (Markdown)"), export_start_path("course_study_guide.md"), tr("Markdown Files (*.md)"))
        if not file_path:
            return
        out_path = database.export_course_study_guide_markdown(playlist_id, file_path)
        DarkMessageBox.information(self, tr("Course Export Complete"), tr("📚 Comprehensive Course Study "
                                                                      "Guide exported to:\n{out_path}").format(
                                                                       out_path=out_path))

    def _export_course_guide_html(self):
        playlist_id = self.active_playlist_id
        if not playlist_id:
            all_pl = database.get_all_playlists()
            if all_pl:
                playlist_id = all_pl[0]['id']
                self.active_playlist_id = playlist_id
        if not playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export the entire course study guide."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Study Guide (HTML)"), export_start_path("course_study_guide.html"), tr("HTML Files (*.html)"))
        if not file_path:
            return
        out_path = database.export_course_study_guide_html(playlist_id, file_path)
        DarkMessageBox.information(self, tr("Course Export Complete"), tr("📑 Comprehensive Course Study "
                                                                      "Guide exported to:\n{out_path}").format(
                                                                       out_path=out_path))

    def _export_course_document(self):
        self.flush_pending_saves()
        playlist_id = self.active_playlist_id
        if not playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course to export its notes."))
            return
        export_course_document_with_dialog(self, playlist_id)

    def _export_course_json(self):
        playlist_id = self.active_playlist_id
        if not playlist_id:
            all_pl = database.get_all_playlists()
            if all_pl:
                playlist_id = all_pl[0]['id']
                self.active_playlist_id = playlist_id
        if not playlist_id:
            DarkMessageBox.warning(self, tr("No Course Playlist"), tr("Please select or open a course playlist to export as JSON."))
            return
        file_path, _ = QFileDialog.getSaveFileName(self, tr("Export Course Notes (JSON)"), export_start_path("course_notes_export.json"), tr("JSON Files (*.json)"))
        if not file_path:
            return
        out_path = database.export_course_to_json(playlist_id, file_path)
        DarkMessageBox.information(self, tr("Course Export Complete"), tr("📦 Full Course JSON exported "
                                                                      "successfully to:\n{out_path}\n\n"
                                                                      "You can directly import this "
                                                                      "file into any custom note app.").format(
                                                                       out_path=out_path))

