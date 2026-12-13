import os
import math
import copy
import shutil
from pathlib import Path
from PyQt6.QtWidgets import (
    QAbstractButton, QDialog, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QComboBox,
    QButtonGroup, QFrame, QSizePolicy, QMenu, QSpinBox, QPlainTextEdit
)
from PyQt6.QtCore import Qt, QPointF, QRectF, pyqtSignal
from PyQt6.QtGui import (
    QImage, QPainter, QPen, QBrush, QColor, QFont, QKeySequence, QCursor, QPolygonF,
    QPainterPath, QFontMetrics, QShortcut
)
from ui.custom_dialogs import DarkMessageBox, apply_dark_title_bar
from ui.responsive_layouts import FlowLayout
from i18n import tr


def _flowing(row: QHBoxLayout, spacing: int) -> FlowLayout:
    """The widgets of a toolbar row in a layout that wraps onto another line in a narrow window
    (the two rows needed ~1500 px, wider than a 1366 px laptop screen). A label stays together
    with the controls after it, up to the next label or gap."""
    flow = FlowLayout(spacing=spacing, line_spacing=6)
    group = None
    while row.count():
        item = row.takeAt(0)
        w = item.widget()
        if w is None:                      # a gap or the stretch ends a group
            group = None
            continue
        if isinstance(w, QLabel):
            group = QWidget()
            box = QHBoxLayout(group)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(spacing)
            flow.addWidget(group)
        if group is not None:
            group.layout().addWidget(w)
        else:
            flow.addWidget(w)
    return flow

class Stroke:
    """Represents a single annotation or Technical Analysis element on the slide."""
    TOOL_SELECT = "select"              # Normal Mouse Pointer / Select Mode
    TOOL_PAN = "pan"                    # Dedicated Pan / Hand Tool Mode
    TOOL_PEN = "pen"
    TOOL_HIGHLIGHTER = "highlighter"
    TOOL_TRENDLINE = "trendline"        # Straight Trend Line
    TOOL_RAY = "ray"                    # Extended Ray Line
    TOOL_HLINE = "hline"                # Horizontal Support / Resistance Level
    TOOL_FIBONACCI = "fibonacci"        # Fibonacci Retracement Auto-Levels
    TOOL_ZONE = "zone"                  # Order Block / FVG / S&D Shaded Zone
    TOOL_RISK_REWARD = "risk_reward"    # Legacy Risk:Reward Box (backward compatibility)
    TOOL_LONG_POSITION = "long_position"   # long-position tool of charting apps
    TOOL_SHORT_POSITION = "short_position" # short-position tool of charting apps
    TOOL_ARROW = "arrow"
    TOOL_RECT = "rect"
    TOOL_ELLIPSE = "ellipse"
    TOOL_TEXT = "text"
    TOOL_TA_BADGE = "ta_badge"          # SMC/TA Badges (BOS, CHoCH, FVG, OB, LIQ, EQH, EQL, OTE, TP, SL, ENTRY, EXIT)

    def __init__(self, tool_type: str, color: QColor, width: int = 3, line_style: Qt.PenStyle = Qt.PenStyle.SolidLine):
        self.tool_type = tool_type
        self.color = QColor(color)
        self.width = width
        self.line_style = line_style
        self.points = []        # list of QPointF
        self.start_point = None # QPointF
        self.end_point = None   # QPointF
        self.text = ""
        self.font_size = 20
        self.font_family = "Segoe UI"
        self.font_bold = True
        self.font_italic = False
        self.bg_style = "transparent"   # "transparent", "dark_box", "solid_pill"
        self.ta_label = ""      # e.g. "BOS", "CHoCH", "OB", "FVG", "ENTRY", "EXIT"
        
        # Interactive Position Tool attributes (stored in unscaled image coordinates)
        self.pos_type = "long"  # "long" or "short"
        self.rr_entry_y = None
        self.rr_target_y = None
        self.rr_stop_y = None
        self.rr_x_left = None
        self.rr_x_right = None


class FloatingToolBarWidget(QFrame):
    """
    Charting-app-style floating properties toolbar that appears over selected
    drawings/shapes. Allows quick color picking, line width adjustments,
    duplicating, and deleting. Can be dragged independently to any position on canvas.
    """
    color_changed = pyqtSignal(str)
    width_changed = pyqtSignal(int)
    duplicate_requested = pyqtSignal()
    delete_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("floatingToolBar")
        self._drag_start_pos = None
        self._is_dragging = False
        self.user_positioned = False

        self.setStyleSheet("""
            QFrame#floatingToolBar {
                background-color: #1A1D24;
                border: 1px solid #363C4E;
                border-radius: 8px;
                padding: 4px 6px;
            }
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 4px;
                padding: 4px 6px;
                color: #D1D4DC;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #2A2E39;
                color: #FFFFFF;
            }
            QPushButton#deleteBtn:hover {
                background-color: #F23645;
                color: #FFFFFF;
            }
        """)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(5)

        self.grip_lbl = QLabel("⋮⋮")
        self.grip_lbl.setStyleSheet("color: #787B86; font-size: 14px; font-weight: bold; padding: 0 4px;")
        self.grip_lbl.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.grip_lbl.setToolTip(tr("Drag to move toolbar anywhere on canvas"))
        layout.addWidget(self.grip_lbl)

        colors = ["#00E676", "#FF3B30", "#00E5FF", "#FFD60A", "#BF5AF2", "#FFFFFF"]
        for c in colors:
            btn = QPushButton()
            btn.setFixedSize(16, 16)
            btn.setStyleSheet(f"background-color: {c}; border-radius: 8px; border: 1px solid rgba(255,255,255,0.25);")
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _, col=c: self.color_changed.emit(col))
            layout.addWidget(btn)

        layout.addSpacing(3)

        for w in [2, 4, 6]:
            w_btn = QPushButton(tr("{w}px").format(w=w))
            w_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            w_btn.clicked.connect(lambda _, width=w: self.width_changed.emit(width))
            layout.addWidget(w_btn)

        layout.addSpacing(3)

        dup_btn = QPushButton("📋")
        dup_btn.setToolTip(tr("Duplicate (Ctrl+C / Ctrl+V)"))
        dup_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        dup_btn.clicked.connect(self.duplicate_requested.emit)
        layout.addWidget(dup_btn)

        del_btn = QPushButton("🗑️")
        del_btn.setObjectName("deleteBtn")
        del_btn.setToolTip(tr("Delete Annotation (Del)"))
        del_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        del_btn.clicked.connect(self.delete_requested.emit)
        layout.addWidget(del_btn)

        self.adjustSize()
        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.globalPosition().toPoint() - self.pos()
            self._is_dragging = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._is_dragging and self._drag_start_pos:
            self.user_positioned = True
            new_pos = event.globalPosition().toPoint() - self._drag_start_pos
            if self.parent():
                pw = self.parent().width()
                ph = self.parent().height()
                new_x = max(0, min(new_pos.x(), pw - self.width()))
                new_y = max(0, min(new_pos.y(), ph - self.height()))
                self.move(new_x, new_y)
            else:
                self.move(new_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._is_dragging = False
            self._drag_start_pos = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


class TextEditorDialog(QDialog):
    """Rich interactive modal dialog for typing and styling text annotations with live preview."""
    def __init__(self, initial_text: str = "", font_size: int = 22, font_family: str = "Segoe UI",
                 font_bold: bool = True, font_italic: bool = False, bg_style: str = "transparent",
                 color: QColor = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("📝 Text Annotation Studio"))
        apply_dark_title_bar(self)          # like every other window of the player (Windows)
        self.resize(580, 440)
        self.setStyleSheet("""
            QDialog {
                background-color: #1A1F26;
                color: #E2E8F0;
            }
            QLabel {
                color: #A0AEC0;
                font-weight: bold;
                font-size: 12px;
            }
            QPlainTextEdit {
                background-color: #12151B;
                border: 1px solid #3E4C5E;
                border-radius: 6px;
                color: #FFFFFF;
                padding: 8px;
                font-size: 14px;
            }
            QComboBox, QSpinBox {
                background-color: #262E3A;
                border: 1px solid #3E4C5E;
                border-radius: 5px;
                color: #E2E8F0;
                padding: 4px 8px;
                font-size: 12px;
            }
            QPushButton#toggleBtn {
                background-color: #262E3A;
                border: 1px solid #3E4C5E;
                color: #E2E8F0;
                padding: 4px 12px;
                border-radius: 5px;
                font-weight: bold;
            }
            QPushButton#toggleBtn:checked {
                background-color: #007AFF;
                border-color: #007AFF;
                color: #FFFFFF;
            }
            QPushButton#primaryBtn {
                background-color: #CC0000;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 6px;
                padding: 8px 18px;
            }
            QPushButton#primaryBtn:hover {
                background-color: #FF0000;
            }
        """)

        self.current_color = QColor(color) if color else QColor("#00E5FF")
        self.current_font_size = font_size
        self.current_font_family = font_family
        self.current_font_bold = font_bold
        self.current_font_italic = font_italic
        self.current_bg_style = bg_style

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Title / text area
        layout.addWidget(QLabel(tr("Annotation Text:")))
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlainText(initial_text)
        self.text_edit.setPlaceholderText(tr("Enter slide note, formula, or technical analysis annotation..."))
        self.text_edit.setFixedHeight(95)
        self.text_edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.text_edit)

        # Formatting Controls Row 1
        ctrl_row1 = QHBoxLayout()
        ctrl_row1.setSpacing(10)

        # Font Family
        ctrl_row1.addWidget(QLabel(tr("Font:")))
        self.font_family_combo = QComboBox()
        for f in ["Segoe UI", "Arial", "Consolas", "Impact", "Georgia", "Trebuchet MS", "Verdana"]:
            self.font_family_combo.addItem(f, f)
        idx = self.font_family_combo.findData(font_family)
        if idx >= 0:
            self.font_family_combo.setCurrentIndex(idx)
        self.font_family_combo.currentIndexChanged.connect(self._on_format_changed)
        ctrl_row1.addWidget(self.font_family_combo)

        # Font Size
        ctrl_row1.addWidget(QLabel(tr("Size:")))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 96)
        self.size_spin.setValue(font_size)
        self.size_spin.setSuffix(" px")
        self.size_spin.valueChanged.connect(self._on_format_changed)
        ctrl_row1.addWidget(self.size_spin)

        # Bold & Italic Toggles
        self.btn_bold = QPushButton(tr("Bold"))
        self.btn_bold.setObjectName("toggleBtn")
        self.btn_bold.setCheckable(True)
        self.btn_bold.setChecked(font_bold)
        self.btn_bold.clicked.connect(self._on_format_changed)
        ctrl_row1.addWidget(self.btn_bold)

        self.btn_italic = QPushButton(tr("Italic"))
        self.btn_italic.setObjectName("toggleBtn")
        self.btn_italic.setCheckable(True)
        self.btn_italic.setChecked(font_italic)
        self.btn_italic.clicked.connect(self._on_format_changed)
        ctrl_row1.addWidget(self.btn_italic)

        ctrl_row1.addStretch()
        layout.addLayout(ctrl_row1)

        # Formatting Controls Row 2: Background Mode & Color Swatches
        ctrl_row2 = QHBoxLayout()
        ctrl_row2.setSpacing(10)

        ctrl_row2.addWidget(QLabel(tr("Background:")))
        self.bg_combo = QComboBox()
        self.bg_combo.addItem(tr("Transparent (Outline Shadow)"), "transparent")
        self.bg_combo.addItem(tr("Dark Frame Box"), "dark_box")
        self.bg_combo.addItem(tr("Solid Color Pill"), "solid_pill")
        bg_idx = self.bg_combo.findData(bg_style)
        if bg_idx >= 0:
            self.bg_combo.setCurrentIndex(bg_idx)
        self.bg_combo.currentIndexChanged.connect(self._on_format_changed)
        ctrl_row2.addWidget(self.bg_combo)

        ctrl_row2.addSpacing(8)
        ctrl_row2.addWidget(QLabel(tr("Color:")))
        self.color_group = QButtonGroup(self)
        self.color_group.setExclusive(True)

        colors = [
            ("#00E5FF", tr("Cyan")),
            ("#FF3B30", tr("Red")),
            ("#FF9500", tr("Gold")),
            ("#FFCC00", tr("Yellow")),
            ("#00E676", tr("Green")),
            ("#007AFF", tr("Blue")),
            ("#AF52DE", tr("Purple")),
            ("#FFFFFF", tr("White")),
            ("#000000", tr("Black")),
        ]
        for hex_code, name in colors:
            btn = QPushButton()
            btn.setFixedSize(22, 22)
            btn.setCheckable(True)
            btn.setToolTip(tr("Color: {name}").format(name=name))
            is_cur = (self.current_color.name().upper() == hex_code.upper())
            btn.setChecked(is_cur)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {hex_code};
                    border: 2px solid #444444;
                    border-radius: 11px;
                }}
                QPushButton:checked {{
                    border: 2px solid #FFFFFF;
                }}
            """)
            btn.clicked.connect(lambda chk, c=hex_code: self._set_color(c))
            self.color_group.addButton(btn)
            ctrl_row2.addWidget(btn)

        ctrl_row2.addStretch()
        layout.addLayout(ctrl_row2)

        # Live Preview Banner
        layout.addWidget(QLabel(tr("Live Preview:")))
        self.preview_label = QLabel()
        self.preview_label.setTextFormat(Qt.TextFormat.PlainText)   # the slide shows it as typed
        self.preview_label.setFixedHeight(65)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet("background-color: #121418; border: 1px dashed #3E4C5E; border-radius: 6px;")
        layout.addWidget(self.preview_label)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        apply_btn = QPushButton(tr("✓ Apply Text (Ctrl+Enter)"))
        apply_btn.setObjectName("primaryBtn")
        apply_btn.clicked.connect(self.accept)
        btn_row.addWidget(apply_btn)
        # What the button promises, also while typing (Enter alone starts a new line)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self, activated=self.accept)
        layout.addLayout(btn_row)

        self._update_preview()

    def _set_color(self, hex_code: str):
        self.current_color = QColor(hex_code)
        self._update_preview()

    def _on_format_changed(self):
        self.current_font_size = self.size_spin.value()
        self.current_font_family = self.font_family_combo.currentData()
        self.current_font_bold = self.btn_bold.isChecked()
        self.current_font_italic = self.btn_italic.isChecked()
        self.current_bg_style = self.bg_combo.currentData()
        self._update_preview()

    def _update_preview(self):
        txt = self.text_edit.toPlainText().strip() or tr("Live Text Annotation Preview")
        font = QFont(self.current_font_family, min(24, max(10, self.current_font_size)))
        font.setBold(self.current_font_bold)
        font.setItalic(self.current_font_italic)
        self.preview_label.setFont(font)
        self.preview_label.setText(txt)

        col = self.current_color.name()
        if self.current_bg_style == "solid_pill":
            text_col = "#000000" if self.current_color.lightness() > 140 else "#FFFFFF"
            self.preview_label.setStyleSheet(f"background-color: {col}; color: {text_col}; border-radius: 8px; padding: 4px;")
        elif self.current_bg_style == "dark_box":
            self.preview_label.setStyleSheet(f"background-color: #0F1216; color: {col}; border: 1.5px solid {col}; border-radius: 6px; padding: 4px;")
        else:
            self.preview_label.setStyleSheet(f"background-color: #121418; color: {col}; border: 1px dashed #3E4C5E; border-radius: 6px; padding: 4px;")

    def get_data(self):
        return {
            "text": self.text_edit.toPlainText().strip(),
            "font_size": self.size_spin.value(),
            "font_family": self.font_family_combo.currentData(),
            "font_bold": self.btn_bold.isChecked(),
            "font_italic": self.btn_italic.isChecked(),
            "bg_style": self.bg_combo.currentData(),
            "color": self.current_color,
        }


class AnnotationCanvas(QWidget):
    """
    High-precision Interactive Image Drawing and Markup Canvas with Dynamic Zoom & Pan.
    Supports freehand drawing, semi-transparent highlighting, technical analysis tools
    (Trendlines, Extended Rays, Horizontal S&R Levels, Fibonacci Retracements,
    Order Block / FVG Zones, Risk:Reward setup boxes, TA badge stamps),
    draggable text annotations, smooth zoom (50% - 500%), middle/right-click panning,
    and full undo/redo history.
    """
    history_changed = pyqtSignal()
    zoom_changed = pyqtSignal(float)
    tool_changed = pyqtSignal(str)
    text_selected = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        
        self.base_image = None       # QImage original
        self.scale_factor = 1.0
        self.offset_x = 0
        self.offset_y = 0

        # Zoom & Pan State
        self.zoom_level = 1.0       # 0.5 to 5.0 (50% to 500%)
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.is_panning = False
        self.pan_start_pos = None
        self.is_space_pressed = False

        # Selection, Dragging & Handle State
        self.selected_stroke = None
        self.dragging_stroke = None
        self.active_handle = None
        self.drag_start_mouse_img_pos = None
        self.drag_start_stroke_pos = None
        self.drag_start_end_pos = None
        self.drag_start_points = []
        self.drag_start_rr_coords = {}
        self.hovered_text_stroke = None
        self.clipboard_stroke = None

        # Floating Toolbar for Selected Stroke
        self.floating_toolbar = FloatingToolBarWidget(self)
        self.floating_toolbar.color_changed.connect(self.set_color)
        self.floating_toolbar.width_changed.connect(self.set_width)
        self.floating_toolbar.duplicate_requested.connect(self.duplicate_selected_stroke)
        self.floating_toolbar.delete_requested.connect(self.delete_selected_stroke)

        # Current Drawing Tool Settings
        self.current_tool = Stroke.TOOL_PEN
        self.current_color = QColor("#FF3B30") # Vibrant Red
        self.current_width = 4
        self.current_line_style = Qt.PenStyle.SolidLine
        self.current_font_size = 20
        self.current_font_family = "Segoe UI"
        self.current_font_bold = True
        self.current_font_italic = False
        self.current_bg_style = "transparent"

        # Undo / Redo: copies of the whole drawing taken before each change (drawing, moving,
        # reshaping, colour, width, text, delete, clear). Undo used to take back only the last
        # shape drawn: a deleted shape, Clear, a move or a colour change could not be undone.
        self.strokes = []      # list of Stroke
        self.undo_stack = []   # list of list of Stroke
        self.redo_stack = []   # list of list of Stroke
        self.active_stroke = None
        self._before_drag = None
        self._drag_moved = False
        self._press_deselected = False
        self._toolbar_stroke = None

    def load_image(self, file_path_or_image):
        """Loads the slide image into canvas from file path or QImage."""
        if isinstance(file_path_or_image, QImage):
            if file_path_or_image.isNull():
                return False
            self.base_image = file_path_or_image.convertToFormat(QImage.Format.Format_ARGB32)
        elif isinstance(file_path_or_image, (str, Path)):
            p_str = str(file_path_or_image)
            if not os.path.exists(p_str):
                return False
            img = QImage(p_str)
            if img.isNull():
                return False
            self.base_image = img.convertToFormat(QImage.Format.Format_ARGB32)
        else:
            return False
        self.strokes.clear()
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.reset_zoom()
        self.update()
        self.history_changed.emit()
        return True

    def set_tool(self, tool_type: str):
        self.current_tool = tool_type
        self._restore_cursor()

    def _restore_cursor(self):
        if self.is_space_pressed or self.current_tool == Stroke.TOOL_PAN:
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        elif self.current_tool == Stroke.TOOL_SELECT:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))
        elif self.current_tool in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
            self.setCursor(QCursor(Qt.CursorShape.IBeamCursor))
        elif self.current_tool in (Stroke.TOOL_PEN, Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_HLINE, Stroke.TOOL_FIBONACCI, Stroke.TOOL_ZONE, Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD, Stroke.TOOL_ARROW, Stroke.TOOL_RECT, Stroke.TOOL_ELLIPSE):
            self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        else:
            self.setCursor(QCursor(Qt.CursorShape.ArrowCursor))

    def _update_floating_toolbar_position(self):
        if not self.selected_stroke or not self.base_image:
            self.floating_toolbar.hide()
            return
        # If user is currently dragging a stroke/drawing, DO NOT move the toolbar at all!
        if self.dragging_stroke:
            return
        rect = self._get_stroke_bounding_rect(self.selected_stroke)
        if rect.isEmpty() or not rect.isValid():
            self.floating_toolbar.hide()
            return
        w_p1 = self._image_to_widget_coords(rect.topLeft())
        w_p2 = self._image_to_widget_coords(rect.bottomRight())
        w_rect = QRectF(w_p1, w_p2).normalized()
        
        self.floating_toolbar.adjustSize()
        tb_w = self.floating_toolbar.width()
        tb_h = self.floating_toolbar.height()

        if self._toolbar_stroke is not self.selected_stroke:      # another shape: follow it
            self._toolbar_stroke = self.selected_stroke
            self.floating_toolbar.user_positioned = False
        if getattr(self.floating_toolbar, 'user_positioned', False):
            # Maintain user's manually dragged position, clamped to canvas bounds
            cur_pos = self.floating_toolbar.pos()
            tx = max(10, min(self.width() - tb_w - 10, cur_pos.x()))
            ty = max(10, min(self.height() - tb_h - 10, cur_pos.y()))
            self.floating_toolbar.move(tx, ty)
        else:
            tx = int(w_rect.center().x() - tb_w / 2.0)
            ty = int(w_rect.top() - tb_h - 12)
            tx = max(10, min(self.width() - tb_w - 10, tx))
            if ty < 10:
                ty = int(w_rect.bottom() + 12)
                ty = min(self.height() - tb_h - 10, ty)
            self.floating_toolbar.move(tx, ty)
            
        self.floating_toolbar.show()
        self.floating_toolbar.raise_()

    def copy_selected_stroke(self):
        if not self.selected_stroke:
            return
        self.clipboard_stroke = copy.deepcopy(self.selected_stroke)

    def paste_stroke(self):
        if not self.clipboard_stroke:
            return
        new_stroke = copy.deepcopy(self.clipboard_stroke)
        offset = 25.0
        if new_stroke.start_point:
            new_stroke.start_point = QPointF(new_stroke.start_point.x() + offset, new_stroke.start_point.y() + offset)
        if new_stroke.end_point:
            new_stroke.end_point = QPointF(new_stroke.end_point.x() + offset, new_stroke.end_point.y() + offset)
        if new_stroke.points:
            new_stroke.points = [QPointF(p.x() + offset, p.y() + offset) for p in new_stroke.points]
        if new_stroke.rr_entry_y is not None:
            new_stroke.rr_entry_y += offset
            new_stroke.rr_target_y += offset
            new_stroke.rr_stop_y += offset
            new_stroke.rr_x_left += offset
            new_stroke.rr_x_right += offset

        self._remember()
        self.strokes.append(new_stroke)
        self.selected_stroke = new_stroke
        self._update_floating_toolbar_position()
        self.update()
        self.history_changed.emit()

    def duplicate_selected_stroke(self):
        self.copy_selected_stroke()
        self.paste_stroke()

    def delete_selected_stroke(self):
        if self.selected_stroke and self.selected_stroke in self.strokes:
            self._remember()
            self.strokes.remove(self.selected_stroke)
            self._drop_selection()
            self.update()
            self.history_changed.emit()

    def set_color(self, color_hex: str):
        self.current_color = QColor(color_hex)
        if self.selected_stroke and self.selected_stroke.color != QColor(color_hex):
            self._remember()
            self.selected_stroke.color = QColor(color_hex)
            self.update()
            self.history_changed.emit()

    def set_width(self, width: int):
        self.current_width = max(1, width)
        if (self.selected_stroke and self.selected_stroke.tool_type not in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and self.selected_stroke.width != max(1, width)):
            self._remember()
            self.selected_stroke.width = max(1, width)
            self.update()
            self.history_changed.emit()

    def set_line_style(self, style: Qt.PenStyle):
        self.current_line_style = style
        if self.selected_stroke and self.selected_stroke.line_style != style:
            self._remember()
            self.selected_stroke.line_style = style
            self.update()
            self.history_changed.emit()

    def set_font_size(self, size: int):
        self.current_font_size = max(8, size)
        if (self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and getattr(self.selected_stroke, "font_size", None) != max(8, size)):
            self._remember()
            self.selected_stroke.font_size = max(8, size)
            self.update()
            self.history_changed.emit()

    def set_font_family(self, family: str):
        self.current_font_family = family
        if (self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and getattr(self.selected_stroke, "font_family", None) != family):
            self._remember()
            self.selected_stroke.font_family = family
            self.update()
            self.history_changed.emit()

    def set_font_bold(self, bold: bool):
        self.current_font_bold = bold
        if (self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and getattr(self.selected_stroke, "font_bold", None) != bold):
            self._remember()
            self.selected_stroke.font_bold = bold
            self.update()
            self.history_changed.emit()

    def set_font_italic(self, italic: bool):
        self.current_font_italic = italic
        if (self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and getattr(self.selected_stroke, "font_italic", None) != italic):
            self._remember()
            self.selected_stroke.font_italic = italic
            self.update()
            self.history_changed.emit()

    def set_bg_style(self, bg_style: str):
        self.current_bg_style = bg_style
        if (self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE)
                and getattr(self.selected_stroke, "bg_style", None) != bg_style):
            self._remember()
            self.selected_stroke.bg_style = bg_style
            self.update()
            self.history_changed.emit()

    def _get_stroke_font(self, stroke: Stroke, scaled: bool = False) -> QFont:
        family = getattr(stroke, 'font_family', "Segoe UI") or "Segoe UI"
        size = getattr(stroke, 'font_size', 20)
        if scaled:
            size = max(8, int(round(size * self.scale_factor)))
        font = QFont(family, size)
        font.setBold(getattr(stroke, 'font_bold', True))
        font.setItalic(getattr(stroke, 'font_italic', False))
        return font

    def stamp_ta_badge(self, text: str, color_hex: str = None):
        """Stamps a Technical Analysis marker badge onto the slide and makes it immediately draggable."""
        if not self.base_image:
            return
        color = QColor(color_hex) if color_hex else self.current_color
        stroke = Stroke(Stroke.TOOL_TA_BADGE, color, self.current_width)
        # Center in visible viewport
        center_widget = QPointF(self.width() / 2.0, self.height() / 2.0)
        img_pt = self._widget_to_image_coords(center_widget)
        stroke.start_point = img_pt
        stroke.text = text
        stroke.font_size = max(14, self.current_font_size)
        self._remember()
        self.strokes.append(stroke)
        self.selected_stroke = stroke
        self.text_selected.emit(stroke)
        self._update_floating_toolbar_position()
        self.update()
        self.history_changed.emit()

    # === ZOOM & PAN METHODS ===
    def _compute_geometry(self):
        """Computes scale factor and base offsets given current widget dimensions."""
        if not self.base_image or self.width() <= 0 or self.height() <= 0:
            return 1.0, 0.0, 0.0
        img_w = self.base_image.width()
        img_h = self.base_image.height()
        fit_scale = min(self.width() / float(img_w), self.height() / float(img_h))
        scale = fit_scale * self.zoom_level
        draw_w = img_w * scale
        draw_h = img_h * scale
        base_x = (self.width() - draw_w) / 2.0
        base_y = (self.height() - draw_h) / 2.0
        return scale, base_x, base_y

    def zoom_in(self, center_pt: QPointF = None):
        self.set_zoom(self.zoom_level * 1.25, center_pt)

    def zoom_out(self, center_pt: QPointF = None):
        self.set_zoom(self.zoom_level / 1.25, center_pt)

    def reset_zoom(self):
        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.scale_factor, base_x, base_y = self._compute_geometry()
        self.offset_x = base_x
        self.offset_y = base_y
        self.update()
        self.zoom_changed.emit(self.zoom_level)

    def set_zoom(self, new_zoom: float, center_pt: QPointF = None):
        new_zoom = max(0.5, min(5.0, new_zoom))
        if abs(new_zoom - self.zoom_level) < 0.001:
            return

        if not self.base_image or self.width() <= 0 or self.height() <= 0:
            self.zoom_level = new_zoom
            self.zoom_changed.emit(self.zoom_level)
            return

        if center_pt is None:
            center_pt = QPointF(self.width() / 2.0, self.height() / 2.0)

        # 1. Coordinate in image space under center_pt with current scale & offsets
        cur_scale, cur_base_x, cur_base_y = self._compute_geometry()
        cur_off_x = cur_base_x + self.pan_x
        cur_off_y = cur_base_y + self.pan_y
        img_x = (center_pt.x() - cur_off_x) / cur_scale if cur_scale > 0 else 0
        img_y = (center_pt.y() - cur_off_y) / cur_scale if cur_scale > 0 else 0

        # 2. Update zoom level
        self.zoom_level = new_zoom

        # 3. Recalculate pan so that (img_x, img_y) stays anchored at center_pt
        new_scale, new_base_x, new_base_y = self._compute_geometry()
        self.scale_factor = new_scale
        self.pan_x = center_pt.x() - (img_x * new_scale + new_base_x)
        self.pan_y = center_pt.y() - (img_y * new_scale + new_base_y)
        self.offset_x = new_base_x + self.pan_x
        self.offset_y = new_base_y + self.pan_y

        self.update()
        self.zoom_changed.emit(self.zoom_level)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            factor = 1.15 if delta > 0 else (1.0 / 1.15)
            pos = event.position() if hasattr(event, 'position') else QPointF(event.pos())
            self.set_zoom(self.zoom_level * factor, pos)
            event.accept()
        else:
            super().wheelEvent(event)

    HISTORY_LIMIT = 200

    def _remember(self):
        """Before a change: a copy of the drawing as it is, for Undo; a new change ends Redo."""
        self.undo_stack.append(copy.deepcopy(self.strokes))
        del self.undo_stack[:-self.HISTORY_LIMIT]
        self.redo_stack.clear()

    def _drop_selection(self):
        """Nothing selected: the floating toolbar and the text controls let go of the shape (after
        Undo / Clear they stayed on a shape that was gone, and Delete acted on it)."""
        self.selected_stroke = None
        self.dragging_stroke = None
        self.active_handle = None
        self.floating_toolbar.hide()
        self.text_selected.emit(None)

    def can_undo(self) -> bool:
        return bool(self.undo_stack)

    def can_redo(self) -> bool:
        return bool(self.redo_stack)

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.strokes)
            self.strokes = self.undo_stack.pop()
            self._drop_selection()
            self.update()
            self.history_changed.emit()

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.strokes)
            self.strokes = self.redo_stack.pop()
            self._drop_selection()
            self.update()
            self.history_changed.emit()

    def clear_all(self):
        """Clear: undoable like every other change."""
        if not self.strokes:
            return
        self._remember()
        self.strokes = []
        self._drop_selection()
        self.update()
        self.history_changed.emit()

    def _widget_to_image_coords(self, pt: QPointF) -> QPointF:
        """Converts widget pixel coordinate to actual unscaled image coordinate."""
        if not self.base_image or self.scale_factor <= 0:
            return pt
        img_x = (pt.x() - self.offset_x) / self.scale_factor
        img_y = (pt.y() - self.offset_y) / self.scale_factor
        return QPointF(img_x, img_y)

    def _image_to_widget_coords(self, pt: QPointF) -> QPointF:
        """Converts unscaled image coordinate to widget display coordinate."""
        if not self.base_image:
            return pt
        w_x = pt.x() * self.scale_factor + self.offset_x
        w_y = pt.y() * self.scale_factor + self.offset_y
        return QPointF(w_x, w_y)

    def _get_text_bounding_rect(self, stroke: Stroke) -> QRectF:
        """Calculates text bounding box in unscaled image coordinates."""
        if not stroke.start_point or not stroke.text:
            return QRectF()
        font = self._get_stroke_font(stroke, scaled=False)
        metrics = QFontMetrics(font)
        lines = stroke.text.split('\n')
        max_w = max([metrics.horizontalAdvance(l) for l in lines], default=100)
        total_h = metrics.height() * len(lines)
        if stroke.tool_type == Stroke.TOOL_TA_BADGE or getattr(stroke, 'bg_style', 'transparent') != 'transparent':
            return QRectF(stroke.start_point.x() - 8, stroke.start_point.y() - 6, max_w + 16, total_h + 12)
        return QRectF(stroke.start_point.x() - 4, stroke.start_point.y() - 4, max_w + 12, total_h + 8)

    def _get_stroke_bounding_rect(self, stroke: Stroke) -> QRectF:
        """Calculates bounding box of any stroke in unscaled image coordinates."""
        if not stroke:
            return QRectF()
        if stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
            return self._get_text_bounding_rect(stroke)
        if stroke.tool_type in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD):
            x1 = stroke.rr_x_left if stroke.rr_x_left is not None else (min(stroke.start_point.x(), stroke.end_point.x()) if stroke.start_point and stroke.end_point else 0)
            x2 = stroke.rr_x_right if stroke.rr_x_right is not None else (max(stroke.start_point.x(), stroke.end_point.x()) if stroke.start_point and stroke.end_point else 200)
            y_vals = [y for y in (stroke.rr_entry_y, stroke.rr_target_y, stroke.rr_stop_y) if y is not None]
            if not y_vals and stroke.start_point and stroke.end_point:
                y_vals = [stroke.start_point.y(), stroke.end_point.y()]
            if not y_vals:
                return QRectF()
            y1 = min(y_vals)
            y2 = max(y_vals)
            return QRectF(min(x1, x2), y1, abs(x2 - x1), y2 - y1)
        if stroke.tool_type in (Stroke.TOOL_RECT, Stroke.TOOL_ZONE, Stroke.TOOL_ELLIPSE, Stroke.TOOL_FIBONACCI):
            if stroke.start_point and stroke.end_point:
                return QRectF(stroke.start_point, stroke.end_point).normalized()
        if stroke.tool_type in (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW):
            if stroke.start_point and stroke.end_point:
                return QRectF(stroke.start_point, stroke.end_point).normalized().adjusted(-8, -8, 8, 8)
        if stroke.tool_type == Stroke.TOOL_HLINE and stroke.start_point:
            w = float(self.base_image.width()) if self.base_image else 1920.0
            return QRectF(0, stroke.start_point.y() - 10, w, 20)
        if stroke.points:
            xs = [p.x() for p in stroke.points]
            ys = [p.y() for p in stroke.points]
            return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-8, -8, 8, 8)
        return QRectF()

    def _point_to_segment_distance(self, pt: QPointF, p1: QPointF, p2: QPointF) -> float:
        dx = p2.x() - p1.x()
        dy = p2.y() - p1.y()
        l2 = dx * dx + dy * dy
        if l2 == 0.0:
            return math.hypot(pt.x() - p1.x(), pt.y() - p1.y())
        t = max(0.0, min(1.0, ((pt.x() - p1.x()) * dx + (pt.y() - p1.y()) * dy) / l2))
        proj_x = p1.x() + t * dx
        proj_y = p1.y() + t * dy
        return math.hypot(pt.x() - proj_x, pt.y() - proj_y)

    def _find_stroke_at(self, img_pt: QPointF):
        """
        Hit-tests strokes and handles at the given unscaled image coordinate.
        Returns (stroke, handle_name) where handle_name can be:
        'rr_target', 'rr_stop', 'rr_entry', 'rr_left', 'rr_right', 'rr_body', or 'body'.
        """
        tol = 12.0 / max(0.1, self.scale_factor)

        # 1. First, check handles of currently selected Position stroke
        if self.selected_stroke and self.selected_stroke.tool_type in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD):
            s = self.selected_stroke
            if s.rr_entry_y is not None and s.rr_target_y is not None and s.rr_stop_y is not None and s.rr_x_left is not None and s.rr_x_right is not None:
                mid_x = (s.rr_x_left + s.rr_x_right) / 2.0
                mid_y = (s.rr_target_y + s.rr_stop_y) / 2.0

                # Target handle (horizontal line level)
                if math.hypot(img_pt.x() - mid_x, img_pt.y() - s.rr_target_y) <= tol or (s.rr_x_left <= img_pt.x() <= s.rr_x_right and abs(img_pt.y() - s.rr_target_y) <= tol * 0.7):
                    return s, "rr_target"
                # Stop handle (horizontal line level)
                if math.hypot(img_pt.x() - mid_x, img_pt.y() - s.rr_stop_y) <= tol or (s.rr_x_left <= img_pt.x() <= s.rr_x_right and abs(img_pt.y() - s.rr_stop_y) <= tol * 0.7):
                    return s, "rr_stop"
                # Entry handle (horizontal line level)
                if math.hypot(img_pt.x() - mid_x, img_pt.y() - s.rr_entry_y) <= tol or (s.rr_x_left <= img_pt.x() <= s.rr_x_right and abs(img_pt.y() - s.rr_entry_y) <= tol * 0.7):
                    return s, "rr_entry"
                # Left border handle
                if abs(img_pt.x() - s.rr_x_left) <= tol and min(s.rr_entry_y, s.rr_target_y, s.rr_stop_y) - tol <= img_pt.y() <= max(s.rr_entry_y, s.rr_target_y, s.rr_stop_y) + tol:
                    return s, "rr_left"
                # Right border handle
                if abs(img_pt.x() - s.rr_x_right) <= tol and min(s.rr_entry_y, s.rr_target_y, s.rr_stop_y) - tol <= img_pt.y() <= max(s.rr_entry_y, s.rr_target_y, s.rr_stop_y) + tol:
                    return s, "rr_right"

        # 2. Check all strokes from top to bottom
        for stroke in reversed(self.strokes):
            tool = stroke.tool_type

            if tool in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD):
                x1 = stroke.rr_x_left if stroke.rr_x_left is not None else (min(stroke.start_point.x(), stroke.end_point.x()) if stroke.start_point and stroke.end_point else 0)
                x2 = stroke.rr_x_right if stroke.rr_x_right is not None else (max(stroke.start_point.x(), stroke.end_point.x()) if stroke.start_point and stroke.end_point else 0)
                y_vals = [y for y in (stroke.rr_entry_y, stroke.rr_target_y, stroke.rr_stop_y) if y is not None]
                if not y_vals and stroke.start_point and stroke.end_point:
                    y_vals = [stroke.start_point.y(), stroke.end_point.y()]
                if y_vals:
                    box_rect = QRectF(min(x1, x2), min(y_vals), abs(x2 - x1), max(y_vals) - min(y_vals))
                    if box_rect.contains(img_pt):
                        return stroke, "rr_body"

            elif tool in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
                rect = self._get_text_bounding_rect(stroke)
                if rect.contains(img_pt):
                    return stroke, "body"

            elif tool in (Stroke.TOOL_RECT, Stroke.TOOL_ZONE, Stroke.TOOL_ELLIPSE, Stroke.TOOL_FIBONACCI):
                if stroke.start_point and stroke.end_point:
                    rect = QRectF(stroke.start_point, stroke.end_point).normalized()
                    if rect.contains(img_pt):
                        return stroke, "body"

            elif tool in (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW):
                if stroke.start_point and stroke.end_point:
                    if self._point_to_segment_distance(img_pt, stroke.start_point, stroke.end_point) <= tol:
                        return stroke, "body"

            elif tool == Stroke.TOOL_HLINE:
                if stroke.start_point and abs(img_pt.y() - stroke.start_point.y()) <= tol:
                    return stroke, "body"

            elif tool in (Stroke.TOOL_PEN, Stroke.TOOL_HIGHLIGHTER):
                for p in stroke.points:
                    if math.hypot(img_pt.x() - p.x(), img_pt.y() - p.y()) <= tol:
                        return stroke, "body"

        return None, None

    def _find_text_stroke_at(self, img_pt: QPointF):
        """Finds topmost text annotation or TA badge at the given image coordinate."""
        for stroke in reversed(self.strokes):
            if stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE) and stroke.start_point:
                rect = self._get_text_bounding_rect(stroke)
                if rect.contains(img_pt):
                    return stroke
        return None

    def mouseDoubleClickEvent(self, event):
        """Double clicking a text annotation opens TextEditorDialog to modify text and styling."""
        if event.button() == Qt.MouseButton.LeftButton and self.base_image:
            img_pt = self._widget_to_image_coords(QPointF(event.pos()))
            text_stroke = self._find_text_stroke_at(img_pt)
            if text_stroke:
                dlg = TextEditorDialog(
                    initial_text=text_stroke.text,
                    font_size=getattr(text_stroke, 'font_size', 20),
                    font_family=getattr(text_stroke, 'font_family', "Segoe UI"),
                    font_bold=getattr(text_stroke, 'font_bold', True),
                    font_italic=getattr(text_stroke, 'font_italic', False),
                    bg_style=getattr(text_stroke, 'bg_style', 'transparent'),
                    color=text_stroke.color,
                    parent=self
                )
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    data = dlg.get_data()
                    self._remember()
                    if data["text"]:
                        text_stroke.text = data["text"]
                        text_stroke.font_size = data["font_size"]
                        text_stroke.font_family = data["font_family"]
                        text_stroke.font_bold = data["font_bold"]
                        text_stroke.font_italic = data["font_italic"]
                        text_stroke.bg_style = data["bg_style"]
                        text_stroke.color = data["color"]
                        self.selected_stroke = text_stroke
                        self.text_selected.emit(text_stroke)
                        self._update_floating_toolbar_position()
                        self.update()
                        self.history_changed.emit()
                    else:
                        if text_stroke in self.strokes:
                            self.strokes.remove(text_stroke)
                        self.selected_stroke = None
                        self.floating_toolbar.hide()
                        self.text_selected.emit(None)
                        self.update()
                        self.history_changed.emit()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if not self.base_image:
            return super().mousePressEvent(event)

        # Right-Click: Immediately cancel drawing/selection and revert to Normal Mouse / Select pointer
        if event.button() == Qt.MouseButton.RightButton:
            self.active_stroke = None
            self.dragging_stroke = None
            self.active_handle = None
            self.selected_stroke = None
            self.floating_toolbar.hide()
            self.set_tool(Stroke.TOOL_SELECT)
            self.tool_changed.emit(Stroke.TOOL_SELECT)
            self.text_selected.emit(None)
            self._restore_cursor()
            self.update()
            event.accept()
            return

        # Middle Click, Space+Left Click, or Dedicated Pan Tool starts Smooth Pan
        if event.button() == Qt.MouseButton.MiddleButton or (event.button() == Qt.MouseButton.LeftButton and (self.is_space_pressed or self.current_tool == Stroke.TOOL_PAN)):
            self.is_panning = True
            self.pan_start_pos = event.pos()
            self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            img_pt = self._widget_to_image_coords(QPointF(event.pos()))
            self._press_deselected = False

            # 1. Check if user clicked on existing annotation or handle to select/drag it
            hit_stroke, handle = self._find_stroke_at(img_pt)
            if hit_stroke:
                self._before_drag = copy.deepcopy(self.strokes)   # for Undo, if it is moved
                self._drag_moved = False
                self.selected_stroke = hit_stroke
                self.dragging_stroke = hit_stroke
                self.active_handle = handle
                self.drag_start_mouse_img_pos = img_pt
                self.drag_start_stroke_pos = QPointF(hit_stroke.start_point) if hit_stroke.start_point else QPointF(img_pt)
                self.drag_start_end_pos = QPointF(hit_stroke.end_point) if hit_stroke.end_point else None
                self.drag_start_points = [QPointF(p) for p in hit_stroke.points]
                self.drag_start_rr_coords = {
                    'entry_y': hit_stroke.rr_entry_y,
                    'target_y': hit_stroke.rr_target_y,
                    'stop_y': hit_stroke.rr_stop_y,
                    'x_left': hit_stroke.rr_x_left,
                    'x_right': hit_stroke.rr_x_right,
                }
                
                if handle in ("rr_target", "rr_stop", "rr_entry"):
                    self.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
                elif handle in ("rr_left", "rr_right"):
                    self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
                else:
                    self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))

                self._update_floating_toolbar_position()
                self.text_selected.emit(hit_stroke if hit_stroke.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE) else None)
                self.update()
                event.accept()
                return

            # Clicked outside any stroke -> deselect (a click without a drag then only deselects:
            # it used to add a dot, an empty shape or a whole position box as well)
            if self.selected_stroke:
                self._press_deselected = True
                self.selected_stroke = None
                self.floating_toolbar.hide()
                self.text_selected.emit(None)
                self.update()

            # In Pointer / Select mode, do not draw strokes on empty canvas
            if self.current_tool == Stroke.TOOL_SELECT:
                event.accept()
                return

            # 2. Text Tool: Open rich TextEditorDialog & make immediately draggable
            if self.current_tool == Stroke.TOOL_TEXT:
                dlg = TextEditorDialog(
                    initial_text="",
                    font_size=self.current_font_size,
                    font_family=self.current_font_family,
                    font_bold=self.current_font_bold,
                    font_italic=self.current_font_italic,
                    bg_style=self.current_bg_style,
                    color=self.current_color,
                    parent=self
                )
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    data = dlg.get_data()
                    if data["text"]:
                        stroke = Stroke(Stroke.TOOL_TEXT, data["color"], self.current_width, self.current_line_style)
                        stroke.start_point = img_pt
                        stroke.text = data["text"]
                        stroke.font_size = data["font_size"]
                        stroke.font_family = data["font_family"]
                        stroke.font_bold = data["font_bold"]
                        stroke.font_italic = data["font_italic"]
                        stroke.bg_style = data["bg_style"]
                        self._remember()
                        self.strokes.append(stroke)
                        # stays where it was placed (it used to follow the mouse after OK: the
                        # button was released in the text window, so the drag never ended)
                        self.selected_stroke = stroke
                        self.text_selected.emit(stroke)
                        self._update_floating_toolbar_position()
                        self.update()
                        self.history_changed.emit()
                return

            # 3. Drawing & Technical Analysis Tools (Pen, Highlighter, Trendline, Ray, H-Line, Fib, Zone, Risk:Reward, Arrow, Rect, Ellipse)
            stroke = Stroke(self.current_tool, self.current_color, self.current_width, self.current_line_style)
            stroke.start_point = img_pt
            stroke.end_point = img_pt
            stroke.points.append(img_pt)
            self.active_stroke = stroke
            self.update()

    def mouseMoveEvent(self, event):
        # 1. Canvas Panning
        if self.is_panning and self.pan_start_pos:
            delta = event.pos() - self.pan_start_pos
            self.pan_x += delta.x()
            self.pan_y += delta.y()
            self.pan_start_pos = event.pos()
            self._update_floating_toolbar_position()
            self.update()
            event.accept()
            return

        if not self.base_image:
            return super().mouseMoveEvent(event)

        img_pt = self._widget_to_image_coords(QPointF(event.pos()))

        # 2. Dragging & Repositioning Selected Stroke or Risk:Reward Handle
        if self.dragging_stroke and self.drag_start_mouse_img_pos:
            dx = img_pt.x() - self.drag_start_mouse_img_pos.x()
            dy = img_pt.y() - self.drag_start_mouse_img_pos.y()
            s = self.dragging_stroke
            if dx or dy:
                self._drag_moved = True

            if self.active_handle == "rr_target":
                s.rr_target_y = self.drag_start_rr_coords['target_y'] + dy
            elif self.active_handle == "rr_stop":
                s.rr_stop_y = self.drag_start_rr_coords['stop_y'] + dy
            elif self.active_handle == "rr_entry":
                s.rr_entry_y = self.drag_start_rr_coords['entry_y'] + dy
            elif self.active_handle == "rr_left":
                s.rr_x_left = min(self.drag_start_rr_coords['x_left'] + dx, s.rr_x_right - 20)
            elif self.active_handle == "rr_right":
                s.rr_x_right = max(self.drag_start_rr_coords['x_right'] + dx, s.rr_x_left + 20)
            elif self.active_handle == "rr_body":
                s.rr_entry_y = self.drag_start_rr_coords['entry_y'] + dy
                s.rr_target_y = self.drag_start_rr_coords['target_y'] + dy
                s.rr_stop_y = self.drag_start_rr_coords['stop_y'] + dy
                s.rr_x_left = self.drag_start_rr_coords['x_left'] + dx
                s.rr_x_right = self.drag_start_rr_coords['x_right'] + dx
                if s.start_point:
                    s.start_point = QPointF(s.rr_x_left, s.rr_entry_y)
                if s.end_point:
                    s.end_point = QPointF(s.rr_x_right, s.rr_target_y)
            else:
                # Text, Badge, Shapes, Lines, Pen
                if s.tool_type in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
                    s.start_point = QPointF(self.drag_start_stroke_pos.x() + dx, self.drag_start_stroke_pos.y() + dy)
                elif s.tool_type in (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW, Stroke.TOOL_RECT, Stroke.TOOL_ELLIPSE, Stroke.TOOL_ZONE, Stroke.TOOL_FIBONACCI):
                    if self.drag_start_stroke_pos:
                        s.start_point = QPointF(self.drag_start_stroke_pos.x() + dx, self.drag_start_stroke_pos.y() + dy)
                    if self.drag_start_end_pos:
                        s.end_point = QPointF(self.drag_start_end_pos.x() + dx, self.drag_start_end_pos.y() + dy)
                elif s.tool_type == Stroke.TOOL_HLINE:
                    if self.drag_start_stroke_pos:
                        s.start_point = QPointF(0, self.drag_start_stroke_pos.y() + dy)
                elif s.tool_type in (Stroke.TOOL_PEN, Stroke.TOOL_HIGHLIGHTER):
                    if self.drag_start_points:
                        s.points = [QPointF(p.x() + dx, p.y() + dy) for p in self.drag_start_points]

            self.update()
            event.accept()
            return

        # 3. Active Drawing / TA Tool Stroke
        if self.active_stroke:
            end_pt = img_pt
            # Angle Snapping with Shift key (0°, 45°, 90°, 135°, 180°)
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) and self.active_stroke.start_point and self.active_stroke.tool_type in (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW):
                p1 = self.active_stroke.start_point
                dx = img_pt.x() - p1.x()
                dy = img_pt.y() - p1.y()
                dist = math.hypot(dx, dy)
                if dist > 5:
                    angle = math.atan2(dy, dx)
                    snap_interval = math.pi / 4.0 # 45 degrees
                    snapped_angle = round(angle / snap_interval) * snap_interval
                    end_pt = QPointF(p1.x() + dist * math.cos(snapped_angle), p1.y() + dist * math.sin(snapped_angle))

            self.active_stroke.end_point = end_pt
            if self.active_stroke.tool_type in (Stroke.TOOL_PEN, Stroke.TOOL_HIGHLIGHTER):
                self.active_stroke.points.append(img_pt)
            self.update()
            return

        # 4. Hover Detection for Handles, Text Notes & TA Badges
        if self.current_tool == Stroke.TOOL_PAN:
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
        else:
            h_stroke, h_handle = self._find_stroke_at(img_pt)
            if h_handle in ("rr_target", "rr_stop", "rr_entry"):
                self.setCursor(QCursor(Qt.CursorShape.SizeVerCursor))
            elif h_handle in ("rr_left", "rr_right"):
                self.setCursor(QCursor(Qt.CursorShape.SizeHorCursor))
            elif h_stroke:
                self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
            else:
                self._restore_cursor()

    def mouseReleaseEvent(self, event):
        if self.is_panning:
            self.is_panning = False
            self.pan_start_pos = None
            self._restore_cursor()
            event.accept()
            return

        # Finish Dragging Annotation or Handle
        if self.dragging_stroke:
            if self._drag_moved and self._before_drag is not None:       # a move / reshape: undoable
                self.undo_stack.append(self._before_drag)
                del self.undo_stack[:-self.HISTORY_LIMIT]
                self.redo_stack.clear()
            self._before_drag = None
            self._drag_moved = False
            self.dragging_stroke = None
            self.active_handle = None
            self.drag_start_mouse_img_pos = None
            self.drag_start_stroke_pos = None
            self.drag_start_end_pos = None
            self.drag_start_points.clear()
            self.drag_start_rr_coords.clear()
            self._restore_cursor()
            self._update_floating_toolbar_position()      # follows the shape to where it went
            self.history_changed.emit()
            self.update()
            event.accept()
            return

        # Finish Drawing Stroke
        if event.button() == Qt.MouseButton.LeftButton and self.active_stroke:
            img_pt = self._widget_to_image_coords(QPointF(event.pos()))
            end_pt = img_pt
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) and self.active_stroke.start_point and self.active_stroke.tool_type in (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW):
                p1 = self.active_stroke.start_point
                dx = img_pt.x() - p1.x()
                dy = img_pt.y() - p1.y()
                dist = math.hypot(dx, dy)
                if dist > 5:
                    angle = math.atan2(dy, dx)
                    snap_interval = math.pi / 4.0
                    snapped_angle = round(angle / snap_interval) * snap_interval
                    end_pt = QPointF(p1.x() + dist * math.cos(snapped_angle), p1.y() + dist * math.sin(snapped_angle))

            self.active_stroke.end_point = end_pt
            if self.active_stroke.tool_type in (Stroke.TOOL_PEN, Stroke.TOOL_HIGHLIGHTER):
                self.active_stroke.points.append(img_pt)

            # A click without a drag: no shape that needs a size (it added invisible empty
            # rectangles, lines, ellipses), and nothing at all when the click only deselected
            start = self.active_stroke.start_point
            reach = max((math.hypot(q.x() - start.x(), q.y() - start.y())
                         for q in self.active_stroke.points + [end_pt]), default=0.0) * self.scale_factor
            sized = (Stroke.TOOL_TRENDLINE, Stroke.TOOL_RAY, Stroke.TOOL_ARROW, Stroke.TOOL_RECT,
                     Stroke.TOOL_ELLIPSE, Stroke.TOOL_ZONE, Stroke.TOOL_FIBONACCI)
            if reach < 4 and (self.active_stroke.tool_type in sized or self._press_deselected):
                self.active_stroke = None
                self.update()
                event.accept()
                return

            # Special initialization for Position Tools (Long, Short, and legacy Risk:Reward)
            if self.active_stroke.tool_type in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD) and self.active_stroke.start_point and self.active_stroke.end_point:
                p1 = self.active_stroke.start_point
                p2 = self.active_stroke.end_point
                x_min = min(p1.x(), p2.x())
                x_max = max(p1.x(), p2.x())
                if abs(x_max - x_min) < 50:
                    x_max = x_min + 220
                y_entry = p1.y()

                tool_t = self.active_stroke.tool_type
                is_dragged = (abs(p2.y() - p1.y()) >= 15)

                if tool_t == Stroke.TOOL_LONG_POSITION:
                    self.active_stroke.pos_type = "long"
                    if is_dragged:
                        y_target = p2.y() if p2.y() < y_entry else (y_entry - abs(p2.y() - y_entry))
                        target_h = max(25.0, abs(y_target - y_entry))
                        stop_h = max(20.0, target_h / 2.0)
                        y_stop = y_entry + stop_h
                    else:
                        y_target = y_entry - 100.0
                        y_stop = y_entry + 50.0

                elif tool_t == Stroke.TOOL_SHORT_POSITION:
                    self.active_stroke.pos_type = "short"
                    if is_dragged:
                        y_target = p2.y() if p2.y() > y_entry else (y_entry + abs(p2.y() - y_entry))
                        target_h = max(25.0, abs(y_target - y_entry))
                        stop_h = max(20.0, target_h / 2.0)
                        y_stop = y_entry - stop_h
                    else:
                        y_target = y_entry + 100.0
                        y_stop = y_entry - 50.0

                else: # Legacy Stroke.TOOL_RISK_REWARD
                    y_target = p2.y()
                    is_long = (y_target < y_entry)
                    self.active_stroke.pos_type = "long" if is_long else "short"
                    target_h = abs(y_target - y_entry)
                    stop_h = max(25.0, target_h / 3.0)
                    y_stop = y_entry + stop_h if is_long else y_entry - stop_h

                self.active_stroke.rr_entry_y = y_entry
                self.active_stroke.rr_target_y = y_target
                self.active_stroke.rr_stop_y = y_stop
                self.active_stroke.rr_x_left = x_min
                self.active_stroke.rr_x_right = x_max

            committed = self.active_stroke
            self._remember()
            self.strokes.append(committed)
            self.active_stroke = None
            self.selected_stroke = committed
            self._update_floating_toolbar_position()
            self.update()
            self.history_changed.emit()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # Background fill
        painter.fillRect(self.rect(), QColor("#121212"))

        if not self.base_image:
            painter.setPen(QColor("#666666"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("No image loaded"))
            return

        # Calculate Image Fit and Centering with Zoom and Pan
        self.scale_factor, base_x, base_y = self._compute_geometry()
        self.offset_x = base_x + self.pan_x
        self.offset_y = base_y + self.pan_y

        draw_w = self.base_image.width() * self.scale_factor
        draw_h = self.base_image.height() * self.scale_factor
        target_rect = QRectF(self.offset_x, self.offset_y, draw_w, draw_h)

        # Clip rendering to viewport
        painter.setClipRect(self.rect())

        # 1. Draw Base Image
        painter.drawImage(target_rect, self.base_image)

        # 2. Draw Subtle Border Around Image
        painter.setPen(QPen(QColor("#333333"), 1))
        painter.drawRect(target_rect)

        # 3. Draw All Committed & Active Strokes
        all_strokes = list(self.strokes)
        if self.active_stroke:
            all_strokes.append(self.active_stroke)

        for stroke in all_strokes:
            self._render_stroke(painter, stroke)

    def _render_stroke(self, painter: QPainter, stroke: Stroke):
        """Draws a single stroke or TA element onto the canvas viewport with scaling."""
        tool = stroke.tool_type
        scaled_width = max(1.0, stroke.width * self.scale_factor)
        line_style = stroke.line_style

        if tool == Stroke.TOOL_PEN:
            if len(stroke.points) < 2:
                return
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for i in range(len(stroke.points) - 1):
                p1 = self._image_to_widget_coords(stroke.points[i])
                p2 = self._image_to_widget_coords(stroke.points[i+1])
                painter.drawLine(p1, p2)

        elif tool == Stroke.TOOL_HIGHLIGHTER:
            if len(stroke.points) < 2:
                return
            path = QPainterPath()
            path.moveTo(self._image_to_widget_coords(stroke.points[0]))
            for pt in stroke.points[1:]:
                path.lineTo(self._image_to_widget_coords(pt))

            hl_color = QColor(stroke.color)
            hl_color.setAlpha(90)
            hl_width = max(10.0, stroke.width * 4.5 * self.scale_factor)
            pen = QPen(hl_color, hl_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        elif tool == Stroke.TOOL_TRENDLINE:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(p1, p2)
            # End handle dots
            painter.setBrush(QBrush(stroke.color))
            painter.drawEllipse(p1, 3.5, 3.5)
            painter.drawEllipse(p2, 3.5, 3.5)

        elif tool == Stroke.TOOL_RAY:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            dx = p2.x() - p1.x()
            dy = p2.y() - p1.y()
            if abs(dx) > 0.001:
                target_x = float(self.width())
                target_y = p1.y() + (dy / dx) * (target_x - p1.x())
                p_end = QPointF(target_x, target_y)
            else:
                p_end = QPointF(p1.x(), float(self.height()) if dy >= 0 else 0.0)
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(p1, p_end)
            painter.setBrush(QBrush(stroke.color))
            painter.drawEllipse(p1, 3.5, 3.5)

        elif tool == Stroke.TOOL_HLINE:
            if not stroke.start_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            y = p1.y()
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
            # Right-side label pill
            tag_text = stroke.ta_label or "S&R Level"
            pill_font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(pill_font)
            metrics = painter.fontMetrics()
            pill_w = metrics.horizontalAdvance(tag_text) + 14
            pill_rect = QRectF(self.width() - pill_w - 8, y - 10, pill_w, 20)
            painter.setBrush(QBrush(stroke.color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(pill_rect, 4, 4)
            painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, tag_text)

        elif tool == Stroke.TOOL_FIBONACCI:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            x_min = min(p1.x(), p2.x())
            x_max = max(p1.x(), p2.x())
            if abs(x_max - x_min) < 50:
                x_max = x_min + 300
            y_base = p1.y()
            y_range = p2.y() - p1.y()

            # Shaded Golden Pocket Zone (0.500 to 0.618)
            y_05 = y_base + y_range * 0.500
            y_0618 = y_base + y_range * 0.618
            gp_rect = QRectF(x_min, min(y_05, y_0618), x_max - x_min, abs(y_0618 - y_05))
            painter.setBrush(QBrush(QColor(255, 149, 0, 40)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(gp_rect)

            fib_levels = [
                (0.000, "0.000", "#AAAAAA"),
                (0.236, "0.236", "#888888"),
                (0.382, "0.382", "#00E5FF"),
                (0.500, "0.500 (EQ)", "#FFCC00"),
                (0.618, "0.618 (Golden Pocket)", "#FF9500"),
                (0.786, "0.786 (OTE)", "#FF3B30"),
                (1.000, "1.000", "#AAAAAA"),
            ]
            font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(font)

            for lvl, name, col in fib_levels:
                y_lvl = y_base + y_range * lvl
                lvl_pen = QPen(QColor(col), 1.5 if lvl in (0.5, 0.618, 0.786) else 1.0, Qt.PenStyle.DashLine if lvl==0.5 else Qt.PenStyle.SolidLine)
                painter.setPen(lvl_pen)
                painter.drawLine(QPointF(x_min, y_lvl), QPointF(x_max, y_lvl))
                painter.setPen(QColor(col))
                painter.drawText(QPointF(x_max + 6, y_lvl + 4), name)

        elif tool == Stroke.TOOL_ZONE:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            rect = QRectF(p1, p2).normalized()

            fill_color = QColor(stroke.color)
            fill_color.setAlpha(35)
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill_color))
            painter.drawRect(rect)

            # Zone label tag at top left
            tag = stroke.ta_label or "OB / FVG Zone"
            font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(font)
            metrics = painter.fontMetrics()
            tag_w = metrics.horizontalAdvance(tag) + 10
            tag_rect = QRectF(rect.x() + 4, rect.y() + 4, tag_w, 18)
            painter.setBrush(QBrush(stroke.color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(tag_rect, 3, 3)
            painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
            painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag)

        elif tool in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD):
            if stroke.rr_entry_y is not None:
                x_min_img = stroke.rr_x_left
                x_max_img = stroke.rr_x_right
                y_entry_img = stroke.rr_entry_y
                y_target_img = stroke.rr_target_y
                y_stop_img = stroke.rr_stop_y
                if stroke.tool_type == Stroke.TOOL_LONG_POSITION:
                    is_long = True
                elif stroke.tool_type == Stroke.TOOL_SHORT_POSITION:
                    is_long = False
                else:
                    is_long = (y_target_img < y_entry_img)
            elif stroke.start_point and stroke.end_point:
                x_min_img = min(stroke.start_point.x(), stroke.end_point.x())
                x_max_img = max(stroke.start_point.x(), stroke.end_point.x())
                if abs(x_max_img - x_min_img) < 40:
                    x_max_img = x_min_img + 220
                y_entry_img = stroke.start_point.y()
                if stroke.tool_type == Stroke.TOOL_LONG_POSITION:
                    is_long = True
                    y_target_img = y_entry_img - 100.0
                    y_stop_img = y_entry_img + 50.0
                elif stroke.tool_type == Stroke.TOOL_SHORT_POSITION:
                    is_long = False
                    y_target_img = y_entry_img + 100.0
                    y_stop_img = y_entry_img - 50.0
                else:
                    y_target_img = stroke.end_point.y()
                    is_long = (y_target_img < y_entry_img)
                    target_h = abs(y_target_img - y_entry_img)
                    stop_h = max(20.0, target_h / 2.0)
                    y_stop_img = y_entry_img + stop_h if is_long else y_entry_img - stop_h
                stroke.rr_entry_y = y_entry_img
                stroke.rr_target_y = y_target_img
                stroke.rr_stop_y = y_stop_img
                stroke.rr_x_left = x_min_img
                stroke.rr_x_right = x_max_img
            else:
                return

            p_entry_l = self._image_to_widget_coords(QPointF(x_min_img, y_entry_img))
            p_entry_r = self._image_to_widget_coords(QPointF(x_max_img, y_entry_img))
            p_target = self._image_to_widget_coords(QPointF(x_min_img, y_target_img))
            p_stop = self._image_to_widget_coords(QPointF(x_min_img, y_stop_img))

            w_xmin = min(p_entry_l.x(), p_entry_r.x())
            w_xmax = max(p_entry_l.x(), p_entry_r.x())
            w_y_entry = p_entry_l.y()
            w_y_target = p_target.y()
            w_y_stop = p_stop.y()

            w_box_w = max(40.0, w_xmax - w_xmin)
            w_target_top = min(w_y_entry, w_y_target)
            w_target_h = max(2.0, abs(w_y_target - w_y_entry))
            w_stop_top = min(w_y_entry, w_y_stop)
            w_stop_h = max(2.0, abs(w_y_stop - w_y_entry))

            target_rect = QRectF(w_xmin, w_target_top, w_box_w, w_target_h)
            stop_rect = QRectF(w_xmin, w_stop_top, w_box_w, w_stop_h)
            outer_box = QRectF(w_xmin, min(w_target_top, w_stop_top), w_box_w, w_target_h + w_stop_h)
            mid_x = (w_xmin + w_xmax) / 2.0

            # 1. Dual Translucent Fills (18% alpha)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(8, 153, 129, 46))) # Profit Zone Green
            painter.drawRect(target_rect)

            painter.setBrush(QBrush(QColor(242, 54, 69, 46))) # Loss Zone Red
            painter.drawRect(stop_rect)

            # 2. Outer Bounding Box (subtle 1px border)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 32), 1.0))
            painter.drawRect(outer_box)

            # 3. Level Boundary Lines
            painter.setPen(QPen(QColor("#089981"), 1.2)) # Target Line
            painter.drawLine(QPointF(w_xmin, w_y_target), QPointF(w_xmax, w_y_target))

            painter.setPen(QPen(QColor("#F23645"), 1.2)) # Stop Line
            painter.drawLine(QPointF(w_xmin, w_y_stop), QPointF(w_xmax, w_y_stop))

            painter.setPen(QPen(QColor(209, 212, 220, 200), 1.2, Qt.PenStyle.SolidLine)) # Entry Line
            painter.drawLine(QPointF(w_xmin, w_y_entry), QPointF(w_xmax, w_y_entry))

            # 4. Metrics Math
            t_diff = abs(y_target_img - y_entry_img)
            s_diff = max(0.001, abs(y_stop_img - y_entry_img))
            rr_ratio = t_diff / s_diff

            font_badge = QFont("Segoe UI", 9, QFont.Weight.Bold)
            painter.setFont(font_badge)
            fm = painter.fontMetrics()

            # 5. Target Pill Badge (Placed on Target Line)
            t_text = f"Target  +{rr_ratio:.2f}R"
            t_bw = fm.horizontalAdvance(t_text) + 16
            t_bh = 20
            t_bx = max(w_xmin + t_bw / 2.0 + 4, min(w_xmax - t_bw / 2.0 - 4, mid_x))
            t_by = w_y_target - (t_bh / 2.0)
            t_badge_rect = QRectF(t_bx - t_bw / 2.0, t_by, t_bw, t_bh)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#089981")))
            painter.drawRoundedRect(t_badge_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(t_badge_rect, Qt.AlignmentFlag.AlignCenter, t_text)

            # 6. Stop Pill Badge (Placed on Stop Line)
            s_text = "Stop  -1.00R"
            s_bw = fm.horizontalAdvance(s_text) + 16
            s_bh = 20
            s_bx = max(w_xmin + s_bw / 2.0 + 4, min(w_xmax - s_bw / 2.0 - 4, mid_x))
            s_by = w_y_stop - (s_bh / 2.0)
            s_badge_rect = QRectF(s_bx - s_bw / 2.0, s_by, s_bw, s_bh)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#F23645")))
            painter.drawRoundedRect(s_badge_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(s_badge_rect, Qt.AlignmentFlag.AlignCenter, s_text)

            # 7. Center Entry & Risk/Reward Badge (Placed on Entry Line)
            c_line1 = "LONG · Entry" if is_long else "SHORT · Entry"
            c_line2 = f"R:R {rr_ratio:.2f}"
            c_bw = max(fm.horizontalAdvance(c_line1), fm.horizontalAdvance(c_line2)) + 18
            c_bh = 28
            c_bx = max(w_xmin + c_bw / 2.0 + 4, min(w_xmax - c_bw / 2.0 - 4, mid_x))
            c_by = w_y_entry - (c_bh / 2.0)
            c_badge_rect = QRectF(c_bx - c_bw / 2.0, c_by, c_bw, c_bh)

            painter.setPen(Qt.PenStyle.NoPen)
            c_bg = QColor("#089981" if is_long else "#F23645")
            painter.setBrush(QBrush(c_bg))
            painter.drawRoundedRect(c_badge_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            r1 = QRectF(c_badge_rect.left(), c_badge_rect.top() + 1, c_bw, 13)
            r2 = QRectF(c_badge_rect.left(), c_badge_rect.top() + 14, c_bw, 13)
            painter.drawText(r1, Qt.AlignmentFlag.AlignCenter, c_line1)
            painter.drawText(r2, Qt.AlignmentFlag.AlignCenter, c_line2)

            # 8. Selection Handles (4 square anchors: 7x7 white with #2962FF border)
            if stroke == self.selected_stroke:
                handles = [
                    QPointF(w_xmin, w_y_target), # Target level anchor
                    QPointF(w_xmin, w_y_entry),  # Entry level anchor
                    QPointF(w_xmin, w_y_stop),   # Stop level anchor
                    QPointF(w_xmax, w_y_entry),  # Duration / end anchor
                ]
                for h in handles:
                    painter.setBrush(QBrush(QColor("#FFFFFF")))
                    painter.setPen(QPen(QColor("#2962FF"), 1.5))
                    painter.drawRoundedRect(QRectF(h.x() - 3.5, h.y() - 3.5, 7, 7), 1.5, 1.5)

                # Center Move Handle
                c_handle = QPointF(mid_x, (w_y_target + w_y_stop) / 2.0)
                painter.setBrush(QBrush(QColor("#2962FF")))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.2))
                painter.drawEllipse(c_handle, 4.0, 4.0)

        elif tool == Stroke.TOOL_ARROW:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.drawLine(p1, p2)

            # Draw Arrowhead
            dx = p2.x() - p1.x()
            dy = p2.y() - p1.y()
            length = math.hypot(dx, dy)
            if length > 5:
                angle = math.atan2(dy, dx)
                head_len = max(10.0, scaled_width * 3.5)
                head_angle = math.pi / 6.0

                arrow_p1 = QPointF(
                    p2.x() - head_len * math.cos(angle - head_angle),
                    p2.y() - head_len * math.sin(angle - head_angle)
                )
                arrow_p2 = QPointF(
                    p2.x() - head_len * math.cos(angle + head_angle),
                    p2.y() - head_len * math.sin(angle + head_angle)
                )

                poly = QPolygonF([p2, arrow_p1, arrow_p2])
                painter.setBrush(QBrush(stroke.color))
                painter.drawPolygon(poly)

        elif tool == Stroke.TOOL_RECT:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            rect = QRectF(p1, p2).normalized()

            fill_color = QColor(stroke.color)
            fill_color.setAlpha(25)
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill_color))
            painter.drawRect(rect)

        elif tool == Stroke.TOOL_ELLIPSE:
            if not stroke.start_point or not stroke.end_point:
                return
            p1 = self._image_to_widget_coords(stroke.start_point)
            p2 = self._image_to_widget_coords(stroke.end_point)
            rect = QRectF(p1, p2).normalized()

            fill_color = QColor(stroke.color)
            fill_color.setAlpha(20)
            pen = QPen(stroke.color, scaled_width, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(QBrush(fill_color))
            painter.drawEllipse(rect)

        elif tool in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
            if not stroke.start_point or not stroke.text:
                return
            p = self._image_to_widget_coords(stroke.start_point)
            font = self._get_stroke_font(stroke, scaled=True)
            painter.setFont(font)

            metrics = painter.fontMetrics()
            lines = stroke.text.split('\n')
            max_w = max([metrics.horizontalAdvance(l) for l in lines], default=100)
            total_h = metrics.height() * len(lines)

            # Selection / Hover Indicator (Only active during editing)
            is_selected = (stroke == self.selected_stroke)
            is_hovered = (stroke == self.hovered_text_stroke)
            if is_selected or is_hovered:
                sel_rect = QRectF(p.x() - 6, p.y() - 6, max_w + 14, total_h + 10)
                dash_pen = QPen(QColor("#3EA6FF" if is_selected else "#888888"), 1.5, Qt.PenStyle.DashLine)
                painter.setPen(dash_pen)
                painter.setBrush(QBrush(QColor(62, 166, 255, 30 if is_selected else 15)))
                painter.drawRoundedRect(sel_rect, 5, 5)

            bg_style = getattr(stroke, 'bg_style', 'transparent')
            if tool == Stroke.TOOL_TA_BADGE or bg_style == "solid_pill":
                badge_rect = QRectF(p.x() - 8, p.y() - 4, max_w + 16, total_h + 8)
                painter.setBrush(QBrush(QColor(stroke.color.red(), stroke.color.green(), stroke.color.blue(), 230)))
                painter.setPen(QPen(QColor("#FFFFFF"), 1))
                painter.drawRoundedRect(badge_rect, 6, 6)
                painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
                y_cursor = p.y() + metrics.ascent()
                for line in lines:
                    painter.drawText(QPointF(p.x(), y_cursor), line)
                    y_cursor += metrics.height()
            elif bg_style == "dark_box":
                box_rect = QRectF(p.x() - 8, p.y() - 4, max_w + 16, total_h + 8)
                painter.setBrush(QBrush(QColor(15, 18, 24, 230)))
                painter.setPen(QPen(QColor(stroke.color), 1.5))
                painter.drawRoundedRect(box_rect, 6, 6)
                painter.setPen(QPen(stroke.color))
                y_cursor = p.y() + metrics.ascent()
                for line in lines:
                    painter.drawText(QPointF(p.x(), y_cursor), line)
                    y_cursor += metrics.height()
            else:
                # Clean Transparent Background Text with subtle 1px outline/shadow
                shadow_pen = QPen(QColor(0, 0, 0, 190))
                painter.setPen(shadow_pen)
                for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (-1, -1)]:
                    y_cursor = p.y() + metrics.ascent() + dy
                    for line in lines:
                        painter.drawText(QPointF(p.x() + dx, y_cursor), line)
                        y_cursor += metrics.height()

                painter.setPen(QPen(stroke.color))
                y_cursor = p.y() + metrics.ascent()
                for line in lines:
                    painter.drawText(QPointF(p.x(), y_cursor), line)
                    y_cursor += metrics.height()

    def generate_composite_image(self) -> QImage:
        """Renders all annotations directly onto a full-resolution unscaled clone of the base image."""
        if not self.base_image:
            return QImage()

        composite = self.base_image.copy()
        painter = QPainter(composite)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        img_w = float(composite.width())
        img_h = float(composite.height())

        for stroke in self.strokes:
            tool = stroke.tool_type
            w = stroke.width
            line_style = stroke.line_style

            if tool == Stroke.TOOL_PEN:
                if len(stroke.points) < 2:
                    continue
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(len(stroke.points) - 1):
                    painter.drawLine(stroke.points[i], stroke.points[i+1])

            elif tool == Stroke.TOOL_HIGHLIGHTER:
                if len(stroke.points) < 2:
                    continue
                path = QPainterPath()
                path.moveTo(stroke.points[0])
                for pt in stroke.points[1:]:
                    path.lineTo(pt)

                hl_color = QColor(stroke.color)
                hl_color.setAlpha(90)
                pen = QPen(hl_color, w * 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)

            elif tool == Stroke.TOOL_TRENDLINE:
                if not stroke.start_point or not stroke.end_point:
                    continue
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(stroke.start_point, stroke.end_point)
                painter.setBrush(QBrush(stroke.color))
                painter.drawEllipse(stroke.start_point, 4, 4)
                painter.drawEllipse(stroke.end_point, 4, 4)

            elif tool == Stroke.TOOL_RAY:
                if not stroke.start_point or not stroke.end_point:
                    continue
                p1 = stroke.start_point
                p2 = stroke.end_point
                dx = p2.x() - p1.x()
                dy = p2.y() - p1.y()
                if abs(dx) > 0.001:
                    target_x = img_w
                    target_y = p1.y() + (dy / dx) * (target_x - p1.x())
                    p_end = QPointF(target_x, target_y)
                else:
                    p_end = QPointF(p1.x(), img_h if dy >= 0 else 0.0)
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(p1, p_end)
                painter.setBrush(QBrush(stroke.color))
                painter.drawEllipse(p1, 4, 4)

            elif tool == Stroke.TOOL_HLINE:
                if not stroke.start_point:
                    continue
                y = stroke.start_point.y()
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawLine(QPointF(0, y), QPointF(img_w, y))
                tag_text = stroke.ta_label or "S&R Level"
                pill_font = QFont("Segoe UI", 11, QFont.Weight.Bold)
                painter.setFont(pill_font)
                metrics = painter.fontMetrics()
                pill_w = metrics.horizontalAdvance(tag_text) + 16
                pill_rect = QRectF(img_w - pill_w - 10, y - 12, pill_w, 24)
                painter.setBrush(QBrush(stroke.color))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(pill_rect, 4, 4)
                painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
                painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, tag_text)

            elif tool == Stroke.TOOL_FIBONACCI:
                if not stroke.start_point or not stroke.end_point:
                    continue
                p1 = stroke.start_point
                p2 = stroke.end_point
                x_min = min(p1.x(), p2.x())
                x_max = max(p1.x(), p2.x())
                if abs(x_max - x_min) < 50:
                    x_max = x_min + 400
                y_base = p1.y()
                y_range = p2.y() - p1.y()

                y_05 = y_base + y_range * 0.500
                y_0618 = y_base + y_range * 0.618
                gp_rect = QRectF(x_min, min(y_05, y_0618), x_max - x_min, abs(y_0618 - y_05))
                painter.setBrush(QBrush(QColor(255, 149, 0, 40)))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(gp_rect)

                fib_levels = [
                    (0.000, "0.000", "#AAAAAA"),
                    (0.236, "0.236", "#888888"),
                    (0.382, "0.382", "#00E5FF"),
                    (0.500, "0.500 (EQ)", "#FFCC00"),
                    (0.618, "0.618 (Golden Pocket)", "#FF9500"),
                    (0.786, "0.786 (OTE)", "#FF3B30"),
                    (1.000, "1.000", "#AAAAAA"),
                ]
                font = QFont("Segoe UI", 11, QFont.Weight.Bold)
                painter.setFont(font)

                for lvl, name, col in fib_levels:
                    y_lvl = y_base + y_range * lvl
                    lvl_pen = QPen(QColor(col), 2.0 if lvl in (0.5, 0.618, 0.786) else 1.2, Qt.PenStyle.DashLine if lvl==0.5 else Qt.PenStyle.SolidLine)
                    painter.setPen(lvl_pen)
                    painter.drawLine(QPointF(x_min, y_lvl), QPointF(x_max, y_lvl))
                    painter.setPen(QColor(col))
                    painter.drawText(QPointF(x_max + 8, y_lvl + 5), name)

            elif tool == Stroke.TOOL_ZONE:
                if not stroke.start_point or not stroke.end_point:
                    continue
                rect = QRectF(stroke.start_point, stroke.end_point).normalized()
                fill_color = QColor(stroke.color)
                fill_color.setAlpha(35)
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
                painter.setPen(pen)
                painter.setBrush(QBrush(fill_color))
                painter.drawRect(rect)

                tag = stroke.ta_label or "OB / FVG Zone"
                font = QFont("Segoe UI", 11, QFont.Weight.Bold)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                tag_w = metrics.horizontalAdvance(tag) + 12
                tag_rect = QRectF(rect.x() + 6, rect.y() + 6, tag_w, 22)
                painter.setBrush(QBrush(stroke.color))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(tag_rect, 4, 4)
                painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
                painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, tag)

            elif tool in (Stroke.TOOL_LONG_POSITION, Stroke.TOOL_SHORT_POSITION, Stroke.TOOL_RISK_REWARD):
                if stroke.rr_entry_y is not None:
                    x_min = stroke.rr_x_left
                    x_max = stroke.rr_x_right
                    y_entry = stroke.rr_entry_y
                    y_target = stroke.rr_target_y
                    y_stop = stroke.rr_stop_y
                    if stroke.tool_type == Stroke.TOOL_LONG_POSITION:
                        is_long = True
                    elif stroke.tool_type == Stroke.TOOL_SHORT_POSITION:
                        is_long = False
                    else:
                        is_long = (y_target < y_entry)
                elif stroke.start_point and stroke.end_point:
                    p1 = stroke.start_point
                    p2 = stroke.end_point
                    x_min = min(p1.x(), p2.x())
                    x_max = max(p1.x(), p2.x())
                    if abs(x_max - x_min) < 50:
                        x_max = x_min + 250
                    y_entry = p1.y()
                    if stroke.tool_type == Stroke.TOOL_LONG_POSITION:
                        is_long = True
                        y_target = y_entry - 100.0
                        y_stop = y_entry + 50.0
                    elif stroke.tool_type == Stroke.TOOL_SHORT_POSITION:
                        is_long = False
                        y_target = y_entry + 100.0
                        y_stop = y_entry - 50.0
                    else:
                        y_target = p2.y()
                        is_long = (y_target < y_entry)
                        target_h = abs(y_target - y_entry)
                        stop_h = max(25.0, target_h / 2.0)
                        y_stop = y_entry + stop_h if is_long else y_entry - stop_h
                else:
                    continue

                box_w = max(40.0, x_max - x_min)
                target_top = min(y_entry, y_target)
                target_h = max(2.0, abs(y_target - y_entry))
                stop_top = min(y_entry, y_stop)
                stop_h = max(2.0, abs(y_stop - y_entry))

                target_rect = QRectF(x_min, target_top, box_w, target_h)
                stop_rect = QRectF(x_min, stop_top, box_w, stop_h)
                outer_box = QRectF(x_min, min(target_top, stop_top), box_w, target_h + stop_h)
                mid_x = (x_min + x_max) / 2.0

                # 1. Dual Translucent Fills (18% alpha)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor(8, 153, 129, 46))) # Profit Zone Green
                painter.drawRect(target_rect)

                painter.setBrush(QBrush(QColor(242, 54, 69, 46))) # Loss Zone Red
                painter.drawRect(stop_rect)

                # 2. Outer Bounding Box (subtle 1px border)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(255, 255, 255, 32), 1.0))
                painter.drawRect(outer_box)

                # 3. Level Boundary Lines
                painter.setPen(QPen(QColor("#089981"), 1.2))
                painter.drawLine(QPointF(x_min, y_target), QPointF(x_max, y_target))

                painter.setPen(QPen(QColor("#F23645"), 1.2))
                painter.drawLine(QPointF(x_min, y_stop), QPointF(x_max, y_stop))

                painter.setPen(QPen(QColor(209, 212, 220, 200), 1.2, Qt.PenStyle.SolidLine))
                painter.drawLine(QPointF(x_min, y_entry), QPointF(x_max, y_entry))

                # 4. Metrics Math
                t_diff = abs(y_target - y_entry)
                s_diff = max(0.001, abs(y_stop - y_entry))
                rr_ratio = t_diff / s_diff

                font_badge = QFont("Segoe UI", 10, QFont.Weight.Bold)
                painter.setFont(font_badge)
                fm = painter.fontMetrics()

                # 5. Target Pill Badge
                t_text = f"Target  +{rr_ratio:.2f}R"
                t_bw = fm.horizontalAdvance(t_text) + 18
                t_bh = 22
                t_bx = max(x_min + t_bw / 2.0 + 4, min(x_max - t_bw / 2.0 - 4, mid_x))
                t_by = y_target - (t_bh / 2.0)
                t_badge_rect = QRectF(t_bx - t_bw / 2.0, t_by, t_bw, t_bh)

                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor("#089981")))
                painter.drawRoundedRect(t_badge_rect, 4, 4)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(t_badge_rect, Qt.AlignmentFlag.AlignCenter, t_text)

                # 6. Stop Pill Badge
                s_text = "Stop  -1.00R"
                s_bw = fm.horizontalAdvance(s_text) + 18
                s_bh = 22
                s_bx = max(x_min + s_bw / 2.0 + 4, min(x_max - s_bw / 2.0 - 4, mid_x))
                s_by = y_stop - (s_bh / 2.0)
                s_badge_rect = QRectF(s_bx - s_bw / 2.0, s_by, s_bw, s_bh)

                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor("#F23645")))
                painter.drawRoundedRect(s_badge_rect, 4, 4)
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(s_badge_rect, Qt.AlignmentFlag.AlignCenter, s_text)

                # 7. Center Entry & Risk/Reward Badge
                c_line1 = "LONG · Entry" if is_long else "SHORT · Entry"
                c_line2 = f"R:R {rr_ratio:.2f}"
                c_bw = max(fm.horizontalAdvance(c_line1), fm.horizontalAdvance(c_line2)) + 20
                c_bh = 30
                c_bx = max(x_min + c_bw / 2.0 + 4, min(x_max - c_bw / 2.0 - 4, mid_x))
                c_by = y_entry - (c_bh / 2.0)
                c_badge_rect = QRectF(c_bx - c_bw / 2.0, c_by, c_bw, c_bh)

                painter.setPen(Qt.PenStyle.NoPen)
                c_bg = QColor("#089981" if is_long else "#F23645")
                painter.setBrush(QBrush(c_bg))
                painter.drawRoundedRect(c_badge_rect, 4, 4)
                painter.setPen(QColor("#FFFFFF"))
                r1 = QRectF(c_badge_rect.left(), c_badge_rect.top() + 1, c_bw, 14)
                r2 = QRectF(c_badge_rect.left(), c_badge_rect.top() + 15, c_bw, 14)
                painter.drawText(r1, Qt.AlignmentFlag.AlignCenter, c_line1)
                painter.drawText(r2, Qt.AlignmentFlag.AlignCenter, c_line2)

            elif tool == Stroke.TOOL_ARROW:
                if not stroke.start_point or not stroke.end_point:
                    continue
                p1 = stroke.start_point
                p2 = stroke.end_point
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin)
                painter.setPen(pen)
                painter.drawLine(p1, p2)

                dx = p2.x() - p1.x()
                dy = p2.y() - p1.y()
                length = math.hypot(dx, dy)
                if length > 5:
                    angle = math.atan2(dy, dx)
                    head_len = max(12.0, w * 3.5)
                    head_angle = math.pi / 6.0

                    arrow_p1 = QPointF(
                        p2.x() - head_len * math.cos(angle - head_angle),
                        p2.y() - head_len * math.sin(angle - head_angle)
                    )
                    arrow_p2 = QPointF(
                        p2.x() - head_len * math.cos(angle + head_angle),
                        p2.y() - head_len * math.sin(angle + head_angle)
                    )

                    poly = QPolygonF([p2, arrow_p1, arrow_p2])
                    painter.setBrush(QBrush(stroke.color))
                    painter.drawPolygon(poly)

            elif tool == Stroke.TOOL_RECT:
                if not stroke.start_point or not stroke.end_point:
                    continue
                rect = QRectF(stroke.start_point, stroke.end_point).normalized()
                fill_color = QColor(stroke.color)
                fill_color.setAlpha(25)
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
                painter.setPen(pen)
                painter.setBrush(QBrush(fill_color))
                painter.drawRect(rect)

            elif tool == Stroke.TOOL_ELLIPSE:
                if not stroke.start_point or not stroke.end_point:
                    continue
                rect = QRectF(stroke.start_point, stroke.end_point).normalized()
                fill_color = QColor(stroke.color)
                fill_color.setAlpha(20)
                pen = QPen(stroke.color, w, line_style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(QBrush(fill_color))
                painter.drawEllipse(rect)

            elif tool in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
                if not stroke.start_point or not stroke.text:
                    continue
                p = stroke.start_point
                font = self._get_stroke_font(stroke, scaled=False)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                lines = stroke.text.split('\n')
                max_w = max([metrics.horizontalAdvance(l) for l in lines], default=100)
                total_h = metrics.height() * len(lines)

                bg_style = getattr(stroke, 'bg_style', 'transparent')
                if tool == Stroke.TOOL_TA_BADGE or bg_style == "solid_pill":
                    badge_rect = QRectF(p.x() - 8, p.y() - 4, max_w + 16, total_h + 8)
                    painter.setBrush(QBrush(QColor(stroke.color.red(), stroke.color.green(), stroke.color.blue(), 230)))
                    painter.setPen(QPen(QColor("#FFFFFF"), 1.2))
                    painter.drawRoundedRect(badge_rect, 6, 6)
                    painter.setPen(QColor("#000000" if stroke.color.lightness() > 140 else "#FFFFFF"))
                    y_cursor = p.y() + metrics.ascent()
                    for line in lines:
                        painter.drawText(QPointF(p.x(), y_cursor), line)
                        y_cursor += metrics.height()
                elif bg_style == "dark_box":
                    box_rect = QRectF(p.x() - 8, p.y() - 4, max_w + 16, total_h + 8)
                    painter.setBrush(QBrush(QColor(15, 18, 24, 230)))
                    painter.setPen(QPen(QColor(stroke.color), 1.5))
                    painter.drawRoundedRect(box_rect, 6, 6)
                    painter.setPen(QPen(stroke.color))
                    y_cursor = p.y() + metrics.ascent()
                    for line in lines:
                        painter.drawText(QPointF(p.x(), y_cursor), line)
                        y_cursor += metrics.height()
                else:
                    shadow_pen = QPen(QColor(0, 0, 0, 190))
                    painter.setPen(shadow_pen)
                    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1), (1, 1), (-1, -1)]:
                        y_cursor = p.y() + metrics.ascent() + dy
                        for line in lines:
                            painter.drawText(QPointF(p.x() + dx, y_cursor), line)
                            y_cursor += metrics.height()

                    painter.setPen(QPen(stroke.color))
                    y_cursor = p.y() + metrics.ascent()
                    for line in lines:
                        painter.drawText(QPointF(p.x(), y_cursor), line)
                        y_cursor += metrics.height()

        painter.end()
        return composite


class SnapshotEditorDialog(QDialog):
    """
    Dedicated Studio Modal for drawing and annotating slide snapshots.
    Equipped with complete Technical Analysis charting tools:
    - Trend Lines, Extended Rays, Horizontal S&R Levels
    - Fibonacci Retracements with Golden Pocket Shading (0.618 / 0.5 / 0.786 OTE)
    - Order Block / Fair Value Gap (FVG) / Supply & Demand Shaded Zones
    - Long & Short Risk-to-Reward (R:R) Setup Boxes
    - SMC/TA Badges (BOS, CHoCH, FVG, OB, LIQ, EQH, EQL, OTE, TP, SL)
    - Solid, Dashed, and Dotted Line Styles
    - Smooth Zoom (50%-500%), Middle/Right-click Panning, Angle Snapping (Shift)
    """
    image_saved = pyqtSignal(str) # Emits the path of the saved annotated image

    def __init__(self, image_path: str, parent=None):
        super().__init__(parent)
        self.image_path = image_path
        self.setWindowTitle(tr("🎨 Technical Analysis & Chart Drawing Studio - Study Media Player"))
        self.resize(1220, 800)
        apply_dark_title_bar(self)
        self.setStyleSheet("""
            QDialog {
                background-color: #141414;
                color: #F1F1F1;
            }
        """)

        self._init_ui()
        self.canvas.load_image(image_path)

    def exec(self):
        """Opens the studio for the library's own pictures only. Saving draws over the file, and a
        picture elsewhere on the computer (a notebook link to a file, or a path that came with a
        restored backup) must never be changed."""
        import database
        if not database.is_library_image(self.image_path):
            DarkMessageBox.information(
                self.parentWidget(), tr("Picture Outside the Library"),
                tr("This picture is not in the player's library folder, so the player does not draw "
                   "on it (that would change the original file):\n{image_path}\n\nTo annotate it, add "
                   "it to the notebook again (drag it in or use Insert Image): the player then keeps "
                   "its own copy, and you can draw on that.").format(image_path=self.image_path))
            return QDialog.DialogCode.Rejected.value
        return super().exec()

    def _init_ui(self):
        self.canvas = AnnotationCanvas(self)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.history_changed.connect(self._update_history_buttons)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 8, 10, 8)
        main_layout.setSpacing(6)

        # 1. Top Two-Row Markup & Technical Analysis Toolbar
        toolbar_frame = QFrame()
        toolbar_frame.setStyleSheet("""
            QFrame {
                background-color: #1A1A1A;
                border: 1px solid #333333;
                border-radius: 8px;
                padding: 2px;
            }
            QLabel {
                color: #A0AEC0;
                font-weight: bold;
                font-size: 11px;
            }
            QPushButton#filterPill {
                background-color: #282828;
                border: 1px solid #3E3E3E;
                color: #E2E8F0;
                padding: 4px 10px;
                border-radius: 5px;
                font-size: 12px;
            }
            QPushButton#filterPill:hover {
                background-color: #333333;
                border-color: #555555;
            }
            QPushButton#filterPill:checked {
                background-color: #007AFF;
                border-color: #007AFF;
                color: #FFFFFF;
                font-weight: bold;
            }
            QComboBox {
                background-color: #282828;
                border: 1px solid #3E3E3E;
                border-radius: 5px;
                color: #E2E8F0;
                padding: 3px 8px;
                font-size: 12px;
            }
        """)
        tb_vlayout = QVBoxLayout(toolbar_frame)
        tb_vlayout.setContentsMargins(8, 6, 8, 6)
        tb_vlayout.setSpacing(6)

        # === ROW 1: DRAWING & TECHNICAL ANALYSIS TOOLS ===
        row1_layout = QHBoxLayout()
        row1_layout.setSpacing(6)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)

        tools = [
            (tr("🖱️ Pointer"), Stroke.TOOL_SELECT, False),
            (tr("✋ Pan"), Stroke.TOOL_PAN, False),
            (tr("✏️ Pen"), Stroke.TOOL_PEN, True),
            (tr("🖍️ Highl."), Stroke.TOOL_HIGHLIGHTER, False),
            (tr("📈 Trendline"), Stroke.TOOL_TRENDLINE, False),
            (tr("↗️ Ray"), Stroke.TOOL_RAY, False),
            (tr("➖ H-Level"), Stroke.TOOL_HLINE, False),
            ("📐 Fibonacci", Stroke.TOOL_FIBONACCI, False),
            ("📦 Zone / FVG", Stroke.TOOL_ZONE, False),
            ("📈 Long Pos", Stroke.TOOL_LONG_POSITION, False),
            ("📉 Short Pos", Stroke.TOOL_SHORT_POSITION, False),
            (tr("➡️ Arrow"), Stroke.TOOL_ARROW, False),
            (tr("▭ Rect"), Stroke.TOOL_RECT, False),
            (tr("⭕ Circle"), Stroke.TOOL_ELLIPSE, False),
            (tr("📝 Text"), Stroke.TOOL_TEXT, False),
        ]

        for text, tool_type, is_checked in tools:
            btn = QPushButton(text)
            btn.setObjectName("filterPill")
            btn.setCheckable(True)
            btn.setChecked(is_checked)
            btn.setProperty("tool_type", tool_type)
            btn.clicked.connect(lambda chk, t=tool_type: self.canvas.set_tool(t))
            self.tool_group.addButton(btn)
            row1_layout.addWidget(btn)

        row1_layout.addSpacing(6)

        # SMC / TA Badges Dropdown Button
        self.badges_btn = QPushButton(tr("🏷️ TA Badges ▼"))
        self.badges_btn.setObjectName("filterPill")
        self.badges_btn.setStyleSheet("""
            QPushButton {
                background-color: #2D3748;
                border: 1px solid #4A5568;
                color: #63B3ED;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #3A475C;
            }
            QPushButton::menu-indicator { image: none; width: 0px; }   /* the label has its ▼ */
        """)
        self.badges_menu = QMenu(self)
        self.badges_menu.setStyleSheet("""
            QMenu {
                background-color: #1A202C;
                border: 1px solid #4A5568;
                color: #E2E8F0;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 18px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #2B6CB0;
                color: #FFFFFF;
            }
        """)

        badges_list = [
            ("⚡ Break of Structure [BOS]", "[BOS]", "#00E5FF"),
            ("🔄 Change of Character [CHoCH]", "[CHoCH]", "#AF52DE"),
            ("📦 Fair Value Gap [FVG]", "[FVG]", "#FFD54F"),
            ("🧱 Order Block [OB]", "[OB]", "#00E676"),
            ("💰 Liquidity Sweep [LIQ $$$]", "[LIQ $$$]", "#FFCC00"),
            ("🔝 Equal Highs [EQH]", "[EQH]", "#FF5252"),
            ("🔻 Equal Lows [EQL]", "[EQL]", "#3EA6FF"),
            ("🎯 Optimal Trade Entry [OTE]", "[OTE]", "#FF9500"),
            ("🟢 Trade Entry [ENTRY]", "[ENTRY]", "#00E676"),
            ("🔴 Trade Exit [EXIT]", "[EXIT]", "#FF3B30"),
            ("🟢 Take Profit [TP]", "[TP]", "#00E676"),
            ("🔴 Stop Loss [SL]", "[SL]", "#FF3B30"),
        ]

        for label, tag, color_code in badges_list:
            act = self.badges_menu.addAction(label)
            act.triggered.connect(lambda chk, t=tag, c=color_code: self.canvas.stamp_ta_badge(t, c))

        self.badges_btn.setMenu(self.badges_menu)
        row1_layout.addWidget(self.badges_btn)

        row1_layout.addStretch()
        tb_vlayout.addLayout(_flowing(row1_layout, 6))

        # === ROW 2: STYLING, LINE STYLES & HISTORY ACTIONS ===
        row2_layout = QHBoxLayout()
        row2_layout.setSpacing(8)

        # Color Palette Swatches
        row2_layout.addWidget(QLabel(tr("Color:")))
        self.color_group = QButtonGroup(self)
        self.color_group.setExclusive(True)

        colors = [
            ("#FF3B30", tr("Red"), True),
            ("#FF9500", tr("Amber/Gold"), False),
            ("#FFCC00", tr("Yellow"), False),
            ("#00E676", tr("Green"), False),
            ("#00E5FF", tr("Cyan"), False),
            ("#007AFF", tr("Blue"), False),
            ("#AF52DE", tr("Purple"), False),
            ("#FFFFFF", tr("White"), False),
            ("#000000", tr("Black"), False),
        ]

        for hex_code, name, is_default in colors:
            btn = QPushButton()
            btn.setFixedSize(20, 20)
            btn.setCheckable(True)
            btn.setChecked(is_default)
            btn.color_hex = hex_code
            btn.setToolTip(tr("Color: {name}").format(name=name))
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {hex_code};
                    border: 2px solid #444444;
                    border-radius: 10px;
                }}
                QPushButton:checked {{
                    border: 2px solid #FFFFFF;
                }}
            """)
            btn.clicked.connect(lambda chk, c=hex_code: self.canvas.set_color(c))
            self.color_group.addButton(btn)
            row2_layout.addWidget(btn)

        row2_layout.addSpacing(6)

        # Font Family Selector
        row2_layout.addWidget(QLabel(tr("Font:")))
        self.font_family_combo = QComboBox()
        for f in ["Segoe UI", "Arial", "Consolas", "Impact", "Georgia", "Trebuchet MS"]:
            self.font_family_combo.addItem(f, f)
        self.font_family_combo.currentIndexChanged.connect(self._on_font_family_changed)
        row2_layout.addWidget(self.font_family_combo)

        # Font Size Selector (Comprehensive Range)
        row2_layout.addWidget(QLabel(tr("Size:")))
        self.font_combo = QComboBox()
        font_sizes = [10, 12, 14, 16, 18, 20, 24, 28, 32, 40, 48, 64]
        for s in font_sizes:
            self.font_combo.addItem(tr("{s}px").format(s=s), s)
        self.font_combo.setCurrentIndex(font_sizes.index(20))
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        row2_layout.addWidget(self.font_combo)

        # Bold & Italic Format Buttons: plain letters drawn bold / italic (the mathematical
        # 𝐁 / 𝐼 letters are missing in many fonts), and no padding: the theme's 14 px on each side
        # left no room for the letter in a 26 px button - both showed as empty squares
        self.btn_bold = QPushButton("B")
        self.btn_bold.setFixedSize(26, 26)
        self.btn_bold.setCheckable(True)
        self.btn_bold.setChecked(True)
        self.btn_bold.setToolTip(tr("Bold Text"))
        self.btn_bold.setStyleSheet("""
            QPushButton {
                background-color: #282828;
                border: 1px solid #3E3E3E;
                color: #E2E8F0;
                border-radius: 4px;
                padding: 0px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:checked {
                background-color: #007AFF;
                border-color: #007AFF;
                color: #FFFFFF;
            }
        """)
        self.btn_bold.clicked.connect(self._on_bold_toggled)
        row2_layout.addWidget(self.btn_bold)

        self.btn_italic = QPushButton("I")
        self.btn_italic.setFixedSize(26, 26)
        self.btn_italic.setCheckable(True)
        self.btn_italic.setChecked(False)
        self.btn_italic.setToolTip(tr("Italic Text"))
        self.btn_italic.setStyleSheet("""
            QPushButton {
                background-color: #282828;
                border: 1px solid #3E3E3E;
                color: #E2E8F0;
                border-radius: 4px;
                padding: 0px;
                font-style: italic;
                font-family: serif;
                font-size: 14px;
            }
            QPushButton:checked {
                background-color: #007AFF;
                border-color: #007AFF;
                color: #FFFFFF;
            }
        """)
        self.btn_italic.clicked.connect(self._on_italic_toggled)
        row2_layout.addWidget(self.btn_italic)

        # Text Background Style Selector
        row2_layout.addWidget(QLabel(tr("Bg:")))
        self.bg_combo = QComboBox()
        self.bg_combo.addItem(tr("Outline ▢"), "transparent")
        self.bg_combo.addItem(tr("Dark Box ■"), "dark_box")
        self.bg_combo.addItem(tr("Solid Pill 🏷️"), "solid_pill")
        self.bg_combo.currentIndexChanged.connect(self._on_bg_changed)
        row2_layout.addWidget(self.bg_combo)

        row2_layout.addSpacing(6)

        # Line Style Selector (Solid, Dashed, Dotted)
        row2_layout.addWidget(QLabel(tr("Line:")))
        self.style_combo = QComboBox()
        self.style_combo.addItem(tr("Solid ──"), Qt.PenStyle.SolidLine)
        self.style_combo.addItem(tr("Dashed ╌╌"), Qt.PenStyle.DashLine)
        self.style_combo.addItem(tr("Dotted ┈┈"), Qt.PenStyle.DotLine)
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        row2_layout.addWidget(self.style_combo)

        # Stroke Width Selector
        row2_layout.addWidget(QLabel(tr("Width:")))
        self.width_combo = QComboBox()
        self.width_combo.addItem(tr("Fine (2px)"), 2)
        self.width_combo.addItem(tr("Medium (4px)"), 4)
        self.width_combo.addItem(tr("Thick (6px)"), 6)
        self.width_combo.addItem(tr("Broad (10px)"), 10)
        self.width_combo.setCurrentIndex(1)
        self.width_combo.currentIndexChanged.connect(self._on_width_changed)
        row2_layout.addWidget(self.width_combo)

        row2_layout.addStretch()

        # History Actions
        self.undo_btn = QPushButton(tr("↩️ Undo"))
        self.undo_btn.setToolTip(tr("Undo last annotation (Ctrl+Z)"))
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._on_undo)
        row2_layout.addWidget(self.undo_btn)

        self.redo_btn = QPushButton(tr("↪️ Redo"))
        self.redo_btn.setToolTip(tr("Redo last annotation (Ctrl+Y)"))
        self.redo_btn.setEnabled(False)
        self.redo_btn.clicked.connect(self._on_redo)
        row2_layout.addWidget(self.redo_btn)

        self.clear_btn = QPushButton(tr("🗑️ Clear"))
        self.clear_btn.setToolTip(tr("Clear all annotations"))
        self.clear_btn.clicked.connect(self._on_clear)
        row2_layout.addWidget(self.clear_btn)

        tb_vlayout.addLayout(_flowing(row2_layout, 8))
        main_layout.addWidget(toolbar_frame)

        # 2. Central Canvas
        self.canvas.tool_changed.connect(self._on_tool_changed_from_canvas)
        self.canvas.text_selected.connect(self._on_text_selected)
        main_layout.addWidget(self.canvas, stretch=1)

        # 3. Bottom Action Bar
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(10)

        hint_lbl = QLabel(tr("💡 Tip: Right-Click to switch back to normal mouse pointer. Click text to change size/font/color live. Double-click to edit text. Scroll Wheel to Zoom."))
        hint_lbl.setStyleSheet("color: #888888; font-size: 12px;")
        hint_lbl.setWordWrap(True)          # wraps in a narrow window instead of widening it
        hint_lbl.setMinimumWidth(240)
        bottom_row.addWidget(hint_lbl, 1)

        bottom_row.addStretch()

        cancel_btn = QPushButton(tr("Cancel (Esc)"))
        cancel_btn.setFixedHeight(34)
        cancel_btn.clicked.connect(self.reject)
        bottom_row.addWidget(cancel_btn)

        self.save_btn = QPushButton(tr("💾 Save && Apply Annotations (Ctrl+S)"))
        self.save_btn.setObjectName("primaryButton")
        self.save_btn.setFixedHeight(34)
        self.save_btn.setStyleSheet("""
            QPushButton#primaryButton {
                background-color: #CC0000;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 6px;
                padding: 6px 16px;
            }
            QPushButton#primaryButton:hover {
                background-color: #FF0000;
            }
        """)
        self.save_btn.clicked.connect(self._on_save)
        bottom_row.addWidget(self.save_btn)

        main_layout.addLayout(bottom_row)

        # The keys belong to the slide: Space pans, Delete removes, Ctrl+Z undoes. A clicked
        # button kept the keyboard, so Space pressed it again (or pressed Save and closed the
        # studio) instead of panning. Buttons and lists are used with the mouse here.
        for control in self.findChildren(QAbstractButton) + self.findChildren(QComboBox):
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.canvas.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.canvas.setFocus()

    def _on_tool_changed_from_canvas(self, tool_type: str):
        for btn in self.tool_group.buttons():
            if btn.property("tool_type") == tool_type:
                btn.setChecked(True)
                break

    def _on_text_selected(self, stroke):
        if not stroke or stroke.tool_type not in (Stroke.TOOL_TEXT, Stroke.TOOL_TA_BADGE):
            return

        # Synchronize Font Family
        fam = getattr(stroke, 'font_family', "Segoe UI")
        idx = self.font_family_combo.findData(fam)
        if idx >= 0:
            self.font_family_combo.blockSignals(True)
            self.font_family_combo.setCurrentIndex(idx)
            self.font_family_combo.blockSignals(False)

        # Synchronize Font Size
        size = getattr(stroke, 'font_size', 20)
        idx = self.font_combo.findData(size)
        if idx >= 0:
            self.font_combo.blockSignals(True)
            self.font_combo.setCurrentIndex(idx)
            self.font_combo.blockSignals(False)

        # Synchronize Bold & Italic
        self.btn_bold.blockSignals(True)
        self.btn_bold.setChecked(getattr(stroke, 'font_bold', True))
        self.btn_bold.blockSignals(False)

        self.btn_italic.blockSignals(True)
        self.btn_italic.setChecked(getattr(stroke, 'font_italic', False))
        self.btn_italic.blockSignals(False)

        # Synchronize Background Style
        bg = getattr(stroke, 'bg_style', 'transparent')
        idx = self.bg_combo.findData(bg)
        if idx >= 0:
            self.bg_combo.blockSignals(True)
            self.bg_combo.setCurrentIndex(idx)
            self.bg_combo.blockSignals(False)

        # Synchronize Color Swatch
        col_hex = stroke.color.name().upper()
        for btn in self.color_group.buttons():
            if getattr(btn, 'color_hex', '').upper() == col_hex:
                btn.setChecked(True)
                break

    def _on_font_family_changed(self):
        f = self.font_family_combo.currentData()
        if f:
            self.canvas.set_font_family(f)

    def _on_font_changed(self):
        f = self.font_combo.currentData()
        if f:
            self.canvas.set_font_size(f)

    def _on_bold_toggled(self, checked: bool):
        self.canvas.set_font_bold(checked)

    def _on_italic_toggled(self, checked: bool):
        self.canvas.set_font_italic(checked)

    def _on_bg_changed(self):
        b = self.bg_combo.currentData()
        if b:
            self.canvas.set_bg_style(b)

    def _on_style_changed(self):
        st = self.style_combo.currentData()
        if st:
            self.canvas.set_line_style(st)

    def _on_width_changed(self):
        w = self.width_combo.currentData()
        if w:
            self.canvas.set_width(w)

    def _update_history_buttons(self):
        self.undo_btn.setEnabled(self.canvas.can_undo())
        self.redo_btn.setEnabled(self.canvas.can_redo())

    def _on_undo(self):
        self.canvas.undo()

    def _on_redo(self):
        self.canvas.redo()

    def _on_clear(self):
        reply = DarkMessageBox.question(
            self, tr("Clear All Annotations"), tr("Are you sure you want to clear all drawn annotations?"),
            DarkMessageBox.StandardButton.Yes | DarkMessageBox.StandardButton.No
        )
        if reply == DarkMessageBox.StandardButton.Yes:
            self.canvas.clear_all()

    _FORMATS = {".png": "PNG", ".jpg": "JPG", ".jpeg": "JPG", ".webp": "WEBP", ".bmp": "BMP"}

    def _on_save(self):
        """Bakes the annotations into the slide image.

        - Writes in the format that matches the file extension (PNG stays lossless).
        - Keeps the clean, un-annotated slide once in an `originals/` sub-folder.
        - Writes to a temporary file first, then atomically replaces the slide, so a crash
          or full disk can never leave a truncated image behind.
        """
        if not self.canvas.strokes:
            self._saved = True
            self.accept()
            return
        composite = self.canvas.generate_composite_image()
        if composite.isNull():
            DarkMessageBox.warning(self, tr("Save Failed"), tr("The slide image could not be rendered."))
            return

        target = Path(self.image_path)
        fmt = self._FORMATS.get(target.suffix.lower(), "PNG")
        if fmt == "JPG" and composite.hasAlphaChannel():
            composite = composite.convertToFormat(QImage.Format.Format_RGB32)
        tmp = target.with_name(f".{target.stem}.saving{target.suffix}")
        try:
            originals = target.parent / "originals"
            original_copy = originals / target.name
            if not original_copy.exists():
                originals.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, original_copy)
            if not composite.save(str(tmp), fmt, 95 if fmt in ("JPG", "WEBP") else -1):
                raise OSError("image encoder failed")
            os.replace(tmp, target)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            DarkMessageBox.warning(self, tr("Save Failed"), tr("Could not save the annotated image:\n{e}").format(
                                                            e=e))
            return

        self._saved = True
        self.image_saved.emit(self.image_path)
        self.accept()

    def reject(self):
        """Cancel / Esc / window close: confirm before discarding unsaved annotations."""
        if self.canvas.strokes and not getattr(self, "_saved", False):
            reply = DarkMessageBox.question(
                self, tr("Discard Annotations?"),
                tr("You have unsaved annotations on this slide. Close without saving them?")
            )
            if reply != DarkMessageBox.StandardButton.Yes:
                return
        super().reject()

    def keyPressEvent(self, event):
        # (Shift for 45° lines is read from each mouse event: Ctrl used to count as Shift, and a
        # release swallowed by a message box left it switched on)

        # Copy: Ctrl+C
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_C:
            self.canvas.copy_selected_stroke()
            event.accept()
            return
        # Paste: Ctrl+V
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_V:
            self.canvas.paste_stroke()
            event.accept()
            return
        # Duplicate: Ctrl+D
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_D:
            self.canvas.duplicate_selected_stroke()
            event.accept()
            return

        # Delete / Backspace: Delete selected annotation
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.canvas.selected_stroke:
            self.canvas.delete_selected_stroke()
            event.accept()
            return
        # Spacebar: Activate Pan Mode
        elif event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.canvas.is_space_pressed = True
            self.canvas._restore_cursor()
            event.accept()
            return
        # Zoom In: + or = or Key_Plus
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.canvas.zoom_in()
            event.accept()
            return
        # Zoom Out: - or Key_Minus
        elif event.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.canvas.zoom_out()
            event.accept()
            return
        # Reset Zoom / Fit: 0
        elif event.key() == Qt.Key.Key_0:
            self.canvas.reset_zoom()
            event.accept()
            return
        # Ctrl+Z: Undo
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_Z:
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._on_redo()
            else:
                self._on_undo()
            event.accept()
            return
        # Ctrl+Y: Redo
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_Y:
            self._on_redo()
            event.accept()
            return
        # Ctrl+S: Save
        elif (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_S:
            self._on_save()
            event.accept()
            return
        # Esc: Close
        elif event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.canvas.is_space_pressed = False
            self.canvas._restore_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

