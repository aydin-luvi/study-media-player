"""Course notebooks in the UI: the tab bar + editor panel shared by the notes drawer and the
Notes Hub, and the coordination that keeps every view and every quick note consistent.

A course has its "Course Overview" notebook plus any number of extra notebooks (database.py).
Typing is saved 400 ms after it stops. Anything that changes a notebook outside an editor (a quick
note, "📋 Notebook" on a note card) goes through append_entry(): it first writes every pending
edit - otherwise that delayed save would overwrite the new entry - then appends, then reloads
every view showing that notebook.
"""
import weakref

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QCursor, QFontMetrics, QTextDocument
from PyQt6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
                             QVBoxLayout, QWidget)

import database
from ui.custom_dialogs import DarkInputDialog, DarkMessageBox, plain_tooltip
from ui.responsive_layouts import FlowLayout
from ui.smart_notes_workspace import CourseNotebookEdit
from i18n import tr, tr_later

MAX_QUICK_KEYS = 9          # keys 1-9 open notebooks 1-9 of the current course

_PANELS = weakref.WeakSet()

_MENU_STYLE = """
    QMenu { background-color: #161B22; color: #C9D1D9; border: 1px solid #30363D; padding: 4px; }
    QMenu::item { padding: 6px 14px; border-radius: 4px; font-size: 11px; }
    QMenu::item:selected { background-color: #1F6FEB; color: #FFFFFF; }
    QMenu::item:disabled { color: #484F58; }
    QMenu::separator { height: 1px; background-color: #30363D; margin: 4px 6px; }
"""


def _live_panels():
    alive = []
    for panel in list(_PANELS):
        try:
            panel.objectName()          # raises once the C++ widget is gone
            alive.append(panel)
        except RuntimeError:
            _PANELS.discard(panel)
    return alive


def flush_all():
    """Writes every notebook edit that is still waiting for its 400 ms save."""
    for panel in _live_panels():
        panel.flush_pending_saves()


def notebook_changed(playlist_id: int, notebook_id: int, origin=None):
    """Reloads the views (other than `origin`) that show this notebook."""
    for panel in _live_panels():
        if panel is not origin and panel.shows(playlist_id, notebook_id) and not panel.has_pending_edit():
            panel.reload(flush=False)


def notebook_list_changed(playlist_id: int):
    """Notebooks of a course were added, renamed, moved or deleted: refresh every tab bar."""
    for panel in _live_panels():
        if panel.playlist_id == playlist_id:
            panel.refresh_tabs()


def append_entry(playlist_id: int, notebook_id: int, markdown: str) -> bool:
    """Adds a paragraph at the end of a notebook without losing edits that are being typed."""
    flush_all()
    ok = database.append_to_notebook(playlist_id, notebook_id, markdown)
    if ok:
        notebook_changed(playlist_id, notebook_id)
    return ok


def plain_text_to_markdown(text: str) -> str:
    """Typed text as the notebook editor itself would store it: one paragraph per line, and
    characters such as "-", "#" or "*" kept as typed (escaped), not turned into formatting."""
    doc = QTextDocument()
    doc.setPlainText((text or "").strip())
    return doc.toMarkdown().strip()


def quick_key_label(index: int) -> str:
    """'1'..'9' for the first nine notebooks, '' for the rest."""
    return str(index) if 1 <= index <= MAX_QUICK_KEYS else ""


class NotebookTabs(QWidget):
    """One pill per notebook ("1  Course Overview", "2  Ideas", ...) plus "＋". The pills wrap
    onto more lines in a narrow drawer instead of widening it."""
    selected = pyqtSignal(int)                 # notebook id
    add_requested = pyqtSignal()
    rename_requested = pyqtSignal(int)
    move_requested = pyqtSignal(int, int)      # notebook id, -1 / +1
    delete_requested = pyqtSignal(int)

    def __init__(self, font_px: int = 11, parent=None):
        super().__init__(parent)
        self._font_px = font_px
        self._flow = FlowLayout(self, spacing=4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = []
        self._books = []
        self.add_btn = QPushButton("＋")
        self.add_btn.setToolTip(tr("New notebook for this course"))
        self.add_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.add_btn.setStyleSheet(self._style(add=True))
        self.add_btn.clicked.connect(self.add_requested.emit)
        self._flow.addWidget(self.add_btn)
        sp = self.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Policy.Ignored)   # take the width given, wrap inside it
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

    def _style(self, add: bool = False) -> str:
        return f"""
            QPushButton {{
                background-color: {'transparent' if add else '#21262D'};
                color: {'#58A6FF' if add else '#8B949E'};
                border: 1px {'dashed' if add else 'solid'} #30363D;
                border-radius: 10px;
                padding: 3px {'8px' if add else '10px'};
                font-size: {self._font_px}px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: #30363D; color: #C9D1D9; }}
            QPushButton:checked {{ background-color: #1F6FEB; color: #FFFFFF; border-color: #58A6FF; }}
        """

    def books(self) -> list[dict]:
        return list(self._books)

    def buttons(self) -> list[QPushButton]:
        return list(self._buttons)

    def set_notebooks(self, books: list[dict], current_id: int):
        for btn in self._buttons:
            self._group.removeButton(btn)
            self._flow.removeWidget(btn)
            btn.hide()
            btn.deleteLater()
        self._buttons = []
        self._books = list(books)
        self._flow.removeWidget(self.add_btn)
        metrics = QFontMetrics(self.font())
        for index, book in enumerate(books, start=1):
            key = quick_key_label(index)
            title = metrics.elidedText(book["title"], Qt.TextElideMode.ElideRight, 150)
            btn = QPushButton(f"{key}  {title}" if key else title)
            btn.setCheckable(True)
            btn.setChecked(book["id"] == current_id)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.setStyleSheet(self._style())
            tip = tr("Notebook {index}: {title}").format(index=index, title=book['title'])
            if key:
                tip += "\n" + tr("While watching, press {key} to add a quick note to it.").format(key=key)
            tip += "\n" + (tr("Right-click: rename, move or delete.") if not book["main"] else
                           tr("The course's main notebook (always first)."))
            btn.setToolTip(plain_tooltip(tip))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.clicked.connect(lambda _=False, nid=book["id"]: self.selected.emit(nid))
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, bk=book, i=index: self._context_menu(b, bk, i, pos))
            self._group.addButton(btn)
            self._flow.addWidget(btn)
            btn.show()          # a child added to a visible widget is otherwise shown only later
            self._buttons.append(btn)
        self._flow.addWidget(self.add_btn)
        self._flow.invalidate()
        self._flow.activate()           # place the pills now, not at the next layout pass
        self.updateGeometry()

    def _context_menu(self, btn, book, index, pos):
        menu = QMenu(self)
        menu.setStyleSheet(_MENU_STYLE)
        main = book["main"]
        rename = menu.addAction(tr("✏️ Rename…"))
        rename.setEnabled(not main)
        left = menu.addAction(tr("◀ Move Left"))
        left.setEnabled(not main and index > 2)
        right = menu.addAction(tr("▶ Move Right"))
        right.setEnabled(not main and index < len(self._books))
        menu.addSeparator()
        delete = menu.addAction(tr("🗑️ Delete Notebook…"))
        delete.setEnabled(not main)
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen is rename:
            self.rename_requested.emit(book["id"])
        elif chosen is left:
            self.move_requested.emit(book["id"], -1)
        elif chosen is right:
            self.move_requested.emit(book["id"], 1)
        elif chosen is delete:
            self.delete_requested.emit(book["id"])


class NotebookPanel(QWidget):
    """Notebook tabs, save status and the notebook editor, with debounced saving. The drawer and
    the Notes Hub each have one; a pending edit remembers the course *and* notebook it was typed
    in, so switching either first writes it to the right place."""
    SAVE_DELAY_MS = 400

    def __init__(self, workspace_style: bool = False, parent=None):
        super().__init__(parent)
        self._workspace_style = workspace_style
        self.playlist_id = None
        self.notebook_id = database.MAIN_NOTEBOOK_ID
        self._pending = None                      # (playlist_id, notebook_id) of unsaved typing
        self._selected_by_course = {}
        self._stale = False                       # hidden while its notebook changed: reload on show
        self._loaded_key = None                   # (playlist_id, notebook_id) shown in the editor
        self._loaded_text = None                  # its text as last loaded / saved

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6 if not workspace_style else 8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.tabs = NotebookTabs(font_px=12 if workspace_style else 11)
        self.tabs.selected.connect(self.select_notebook)
        self.tabs.add_requested.connect(self._on_add)
        self.tabs.rename_requested.connect(self._on_rename)
        self.tabs.move_requested.connect(self._on_move)
        self.tabs.delete_requested.connect(self._on_delete)
        header.addWidget(self.tabs, stretch=1)
        # Save status. Its size never changes: it used to switch between "Saving..." and a bold
        # "Auto-saved" of a different width on every keystroke, the tab row then had more or
        # less room, "＋" wrapped onto the next line and back, and the editor below jumped up
        # and down while the user typed (reproduced at 31 of 160 panel widths, 2026-11-29).
        self.status = QLabel()
        self.status.setObjectName("notebookSaveStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._status_state = None
        self._status_styles = {
            state: (f"QLabel#notebookSaveStatus {{ color: {color}; font-size: {self._status_px()}px; "
                    "font-weight: bold; border: none; background: transparent; padding: 4px 0px; }")
            for state, color in (("saved", "#3FB950"), ("saving", "#D29922"))}
        self.status.setStyleSheet(self._status_styles["saved"])
        header.addWidget(self.status, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        self.editor = CourseNotebookEdit(self)
        self.editor.title_provider = self.current_title
        layout.addWidget(self.editor, stretch=1)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(self.SAVE_DELAY_MS)
        self.save_timer.timeout.connect(self._save)
        self.editor.textChanged.connect(self._on_text_changed)
        self._set_status(saved=True)
        _PANELS.add(self)

    # --- state ---------------------------------------------------------------------------
    def shows(self, playlist_id: int, notebook_id: int) -> bool:
        return self.playlist_id == playlist_id and self.notebook_id == notebook_id

    def has_pending_edit(self) -> bool:
        return self.save_timer.isActive()

    def current_title(self) -> str:
        book = next((b for b in self.tabs.books() if b["id"] == self.notebook_id), None)
        return book["title"] if book else tr(database.MAIN_NOTEBOOK_TITLE)

    STATUS_TEXT = {"saved": tr_later("✓ Saved"), "saving": tr_later("Saving…")}

    def _status_px(self) -> int:
        return 11 if self._workspace_style else 10

    def _fix_status_size(self):
        """One fixed size for every state, measured in the label's own (polished) font."""
        self.status.ensurePolished()
        metrics = QFontMetrics(self.status.font())
        width = max(metrics.horizontalAdvance(tr(t)) for t in self.STATUS_TEXT.values())
        self.status.setFixedSize(width + 6, metrics.height() + 8)

    def _set_status(self, saved: bool):
        """Shows "Saving…" / "✓ Saved". Only a change of state touches the label (typing used to
        restyle it on every keystroke)."""
        state = "saved" if saved else "saving"
        if state == self._status_state:
            return
        first = self._status_state is None
        self._status_state = state
        self.status.setStyleSheet(self._status_styles[state])     # same font in both styles
        self.status.setText(tr(self.STATUS_TEXT[state]))
        self.status.setToolTip(tr("Your typing is saved automatically, 0.4 s after you stop.")
                               if saved else tr("Saving your latest typing…"))
        if first:
            self._fix_status_size()

    # --- course / notebook selection -----------------------------------------------------
    def set_course(self, playlist_id: int):
        """Shows the notebook last opened in that course (the main one the first time)."""
        self.flush_pending_saves()
        if playlist_id != self.playlist_id:
            if self.playlist_id:
                self._selected_by_course[self.playlist_id] = self.notebook_id
            self.playlist_id = playlist_id
            self.notebook_id = self._selected_by_course.get(playlist_id, database.MAIN_NOTEBOOK_ID)
        self.refresh_tabs(reload_text=False)
        self.reload(flush=False)

    def select_notebook(self, notebook_id: int):
        self.flush_pending_saves()
        self.notebook_id = notebook_id
        if self.playlist_id:
            self._selected_by_course[self.playlist_id] = notebook_id
        self.refresh_tabs(reload_text=False)
        self.reload(flush=False, force=True)

    def refresh_tabs(self, reload_text: bool = True):
        books = database.get_notebooks(self.playlist_id) if self.playlist_id else []
        if books and self.notebook_id not in {b["id"] for b in books}:
            self.flush_pending_saves()
            self.notebook_id = database.MAIN_NOTEBOOK_ID       # it was deleted elsewhere
            if reload_text:
                self.reload(flush=False)
        self.tabs.set_notebooks(books, self.notebook_id)

    def reload(self, flush: bool = True, force: bool = False):
        """Shows the notebook's saved text. A hidden panel (the drawer while the Notes Hub is
        open, the Notes Hub while watching) only notes that it is out of date and loads the text
        when it is shown again: loading parses the Markdown and decodes every embedded image,
        which used to happen on each autosave of the other view. `force` loads it now."""
        if flush:
            self.flush_pending_saves()
        if not force and not self.isVisible():
            self._stale = True
            self._set_status(saved=True)
            return
        self._stale = False
        text = database.get_notebook_text(self.playlist_id, self.notebook_id) if self.playlist_id else ""
        key = (self.playlist_id, self.notebook_id)
        if not force and key == self._loaded_key and text == self._loaded_text:
            self._set_status(saved=True)      # already showing exactly this text
            return
        self.editor.set_content_markdown(text)
        self._loaded_key, self._loaded_text = key, text
        self._set_status(saved=True)

    def is_stale(self) -> bool:
        return self._stale

    def showEvent(self, event):
        super().showEvent(event)
        if self._stale and not self.has_pending_edit():
            self.reload(flush=False)

    # --- saving --------------------------------------------------------------------------
    def _on_text_changed(self):
        self._pending = (self.playlist_id, self.notebook_id)
        self._set_status(saved=False)
        self.save_timer.start()

    def flush_pending_saves(self):
        if self.save_timer.isActive():
            self.save_timer.stop()
            self._save()

    def _save(self):
        target = self._pending or (self.playlist_id, self.notebook_id)
        self._pending = None
        if not target[0]:
            return
        text = self.editor.toMarkdown()
        database.save_notebook_text(target[0], target[1], text)
        if target == (self.playlist_id, self.notebook_id):
            self._loaded_key, self._loaded_text = target, text
        self._set_status(saved=True)
        notebook_changed(target[0], target[1], origin=self)

    # --- managing notebooks ---------------------------------------------------------------
    def _on_add(self):
        if not self.playlist_id:
            DarkMessageBox.warning(self, tr("New Notebook"), tr("Open a course first."))
            return
        index = len(self.tabs.books()) + 1
        key = quick_key_label(index)
        prompt = (tr("Name of notebook {index} (while watching, press {key} to add a quick note to it):")
                  if key else tr("Name of notebook {index}:")).format(index=index, key=key)
        name, ok = DarkInputDialog.getText(self, tr("New Notebook"), prompt)
        if not ok or not name.strip():
            return
        try:
            new_id = database.create_notebook(self.playlist_id, name)
        except ValueError as e:
            DarkMessageBox.warning(self, tr("New Notebook"), str(e))
            return
        notebook_list_changed(self.playlist_id)
        self.select_notebook(new_id)
        self.editor.setFocus()

    def _on_rename(self, notebook_id: int):
        book = next((b for b in self.tabs.books() if b["id"] == notebook_id), None)
        if not book:
            return
        name, ok = DarkInputDialog.getText(self, tr("Rename Notebook"), tr("Notebook name:"), default_text=book["title"])
        if not ok or not name.strip() or name.strip() == book["title"]:
            return
        try:
            database.rename_notebook(notebook_id, name)
        except ValueError as e:
            DarkMessageBox.warning(self, tr("Rename Notebook"), str(e))
            return
        notebook_list_changed(self.playlist_id)

    def _on_move(self, notebook_id: int, delta: int):
        flush_all()
        if database.move_notebook(notebook_id, delta):
            notebook_list_changed(self.playlist_id)

    def _on_delete(self, notebook_id: int):
        book = next((b for b in self.tabs.books() if b["id"] == notebook_id), None)
        if not book:
            return
        flush_all()
        chars = len(database.get_notebook_text(self.playlist_id, notebook_id).strip())
        text = tr("Delete the notebook “{title}”?").format(title=book['title']) + "\n\n"
        if chars:
            text += tr("Its {chars} characters are deleted with it. A safety backup of the whole "
                       "library is saved first (⚙️ Settings → Restore Backup… brings it back).").format(chars=chars)
        else:
            text += tr("It is empty.")
        if not DarkMessageBox.confirm_danger(self, tr("Delete Notebook"), text, tr("Delete Notebook")):
            return
        try:
            database.delete_notebook(notebook_id)
        except (OSError, ValueError) as e:
            DarkMessageBox.warning(self, tr("Delete Notebook"), str(e))
            return
        notebook_list_changed(self.playlist_id)
