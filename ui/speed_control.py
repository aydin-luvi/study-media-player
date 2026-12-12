"""Playback speed control: a button on the controls bar that shows the speed ("1.75×") and opens
a panel with every quarter step from 0.25× to 4×, a fine slider and an exact value (0.05 steps).

Limits: 0.25× to 4×. LibVLC 3 stops producing sound outside 1/4 .. 4 times normal speed
(aout AOUT_MAX_INPUT_RATE); checked 2026-11-29 with LibVLC 3.0.23: at 4.1× the audio output
falls silent while at 4.0× it continues, pitch-corrected (scaletempo). Faster than 4× would only
be silent skimming, which this study player does not offer.
"""
from PyQt6.QtCore import Qt, QPoint, QSize, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QButtonGroup, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QPushButton, QSlider, QVBoxLayout, QWidget)

from config import MAX_PLAYBACK_RATE as MAX_RATE, MIN_PLAYBACK_RATE as MIN_RATE
from i18n import tr

NORMAL_RATE = 1.0
PRESETS = tuple(round(0.25 * i, 2) for i in range(1, 17))      # 0.25, 0.5, ... 3.75, 4.0
FINE_STEP = 0.05


def clamp_rate(rate: float) -> float:
    """`rate` limited to MIN_RATE..MAX_RATE and rounded to 0.01."""
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return NORMAL_RATE
    if rate != rate:            # NaN
        return NORMAL_RATE
    return round(max(MIN_RATE, min(MAX_RATE, rate)), 2)


def format_rate(rate: float) -> str:
    """1.0 -> "1×", 1.5 -> "1.5×", 1.75 -> "1.75×"."""
    return f"{clamp_rate(rate):.2f}".rstrip("0").rstrip(".") + "×"


_POPUP_STYLE = """
QFrame#speedPanel { background-color: #161B22; border: 1px solid #30363D; border-radius: 10px; }
QLabel#speedTitle { color: #C9D1D9; font-size: 12px; font-weight: bold; background: transparent; }
QLabel#speedValue { color: #FFFFFF; font-size: 20px; font-weight: bold; background: transparent; }
QLabel#speedHint, QLabel#speedTick { color: #8B949E; font-size: 10px; background: transparent; }
QPushButton#speedChip {
    background-color: #21262D; color: #C9D1D9; border: 1px solid #30363D; border-radius: 6px;
    padding: 0px; font-size: 12px; font-weight: 600; min-height: 26px;
}
QPushButton#speedChip:hover { background-color: #30363D; color: #FFFFFF; border-color: #58A6FF; }
QPushButton#speedChip:checked { background-color: #1F6FEB; color: #FFFFFF; border-color: #58A6FF; }
QPushButton#speedChip:focus { border-color: #58A6FF; }
QPushButton#speedStep {
    background-color: #21262D; color: #FFFFFF; border: 1px solid #30363D; border-radius: 6px;
    padding: 0px; font-size: 15px; font-weight: bold;
}
QPushButton#speedStep:hover { background-color: #30363D; border-color: #58A6FF; }
QPushButton#speedReset {
    background-color: transparent; color: #58A6FF; border: 1px solid #30363D; border-radius: 6px;
    padding: 4px 10px; font-size: 11px; font-weight: 600;
}
QPushButton#speedReset:hover { background-color: #21262D; border-color: #58A6FF; }
QDoubleSpinBox#speedSpin {
    background-color: #0D1117; color: #FFFFFF; border: 1px solid #30363D; border-radius: 6px;
    padding: 3px 6px; font-size: 12px; font-weight: 600; min-width: 74px;
}
QSlider#speedSlider::groove:horizontal { height: 4px; background: #30363D; border-radius: 2px; }
QSlider#speedSlider::sub-page:horizontal { background: #1F6FEB; border-radius: 2px; }
QSlider#speedSlider::handle:horizontal {
    background: #FFFFFF; border: 2px solid #1F6FEB; width: 14px; height: 14px; margin: -7px 0;
    border-radius: 9px;
}
"""


class SpeedPanel(QFrame):
    """The speed panel (a popup). Emits `rate_chosen` for every change the user makes."""
    rate_chosen = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("speedPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(_POPUP_STYLE)
        self._rate = NORMAL_RATE
        self._syncing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(tr("Playback speed"))
        title.setObjectName("speedTitle")
        head.addWidget(title)
        head.addStretch()
        self.value_label = QLabel(format_rate(NORMAL_RATE))
        self.value_label.setObjectName("speedValue")
        head.addWidget(self.value_label)
        root.addLayout(head)

        # fine slider with − / + (0.05 steps)
        fine = QHBoxLayout()
        fine.setSpacing(8)
        self.minus_btn = QPushButton("−")
        self.plus_btn = QPushButton("+")
        for btn, delta, tip in ((self.minus_btn, -FINE_STEP, tr("Slower by 0.05×")),
                                (self.plus_btn, FINE_STEP, tr("Faster by 0.05×"))):
            btn.setObjectName("speedStep")
            btn.setFixedSize(30, 30)
            btn.setToolTip(tip)
            btn.setAutoRepeat(True)
            btn.setAutoRepeatDelay(400)
            btn.setAutoRepeatInterval(90)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, d=delta: self._choose(self._rate + d))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("speedSlider")
        self.slider.setRange(round(MIN_RATE * 100), round(MAX_RATE * 100))
        self.slider.setSingleStep(round(FINE_STEP * 100))
        self.slider.setPageStep(25)
        self.slider.setMinimumWidth(190)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.setToolTip(tr("Drag for any speed between 0.25× and 4× (arrow keys: 0.05× steps)"))
        self.slider.valueChanged.connect(self._on_slider_value)
        self.slider.sliderReleased.connect(lambda: self._choose(self.slider.value() / 100.0))
        fine.addWidget(self.minus_btn)
        fine.addWidget(self.slider, stretch=1)
        fine.addWidget(self.plus_btn)
        root.addLayout(fine)

        ticks = QHBoxLayout()                  # the slider's ends (it is linear: 1× is at 20 %)
        ticks.setContentsMargins(38, 0, 38, 0)
        for text in ("0.25×", "4×"):
            lbl = QLabel(text)
            lbl.setObjectName("speedTick")
            ticks.addWidget(lbl)
            if text != "4×":
                ticks.addStretch()
        root.addLayout(ticks)

        # every quarter step
        grid = QGridLayout()
        grid.setSpacing(6)
        self.chip_group = QButtonGroup(self)
        self.chip_group.setExclusive(True)
        self.chips = {}
        for i, rate in enumerate(PRESETS):
            chip = QPushButton(format_rate(rate))
            chip.setObjectName("speedChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setMinimumWidth(54)
            chip.clicked.connect(lambda _=False, r=rate: self._choose(r))
            self.chip_group.addButton(chip)
            grid.addWidget(chip, i // 4, i % 4)
            self.chips[rate] = chip
        root.addLayout(grid)

        # exact value + reset
        exact = QHBoxLayout()
        exact.setSpacing(8)
        lbl = QLabel(tr("Exact:"))
        lbl.setObjectName("speedHint")
        exact.addWidget(lbl)
        self.spin = QDoubleSpinBox()
        self.spin.setObjectName("speedSpin")
        self.spin.setRange(MIN_RATE, MAX_RATE)
        self.spin.setSingleStep(FINE_STEP)
        self.spin.setDecimals(2)
        self.spin.setSuffix("×")
        self.spin.setKeyboardTracking(False)        # applies on Enter / arrows, not per digit
        self.spin.setToolTip(tr("Type a speed between 0.25 and 4, then press Enter"))
        self.spin.valueChanged.connect(lambda v: None if self._syncing else self._choose(v))
        exact.addWidget(self.spin)
        exact.addStretch()
        self.reset_btn = QPushButton(tr("Normal (1×)"))
        self.reset_btn.setObjectName("speedReset")
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.setToolTip(tr("Back to normal speed (=)"))
        self.reset_btn.clicked.connect(lambda: self._choose(NORMAL_RATE))
        exact.addWidget(self.reset_btn)
        root.addLayout(exact)

        hint = QLabel(tr("Kept for every lesson until you change it.\n"
                         "Keys:  ] / [  ±0.1×     > / <  ±0.25×     =  normal"))
        hint.setObjectName("speedHint")
        root.addWidget(hint)

    # --- state -------------------------------------------------------------------------------
    def rate(self) -> float:
        return self._rate

    def set_rate(self, rate: float):
        """Shows `rate` (no signal)."""
        rate = clamp_rate(rate)
        self._rate = rate
        self._syncing = True
        try:
            self.value_label.setText(format_rate(rate))
            if not self.slider.isSliderDown():
                self.slider.blockSignals(True)
                self.slider.setValue(round(rate * 100))
                self.slider.blockSignals(False)
            self.spin.blockSignals(True)
            self.spin.setValue(rate)
            self.spin.blockSignals(False)
            chip = self.chips.get(rate)
            if chip is not None:
                chip.setChecked(True)
            else:                                   # a custom speed: no chip is selected
                self.chip_group.setExclusive(False)
                for c in self.chips.values():
                    c.setChecked(False)
                self.chip_group.setExclusive(True)
            self.minus_btn.setEnabled(rate > MIN_RATE)
            self.plus_btn.setEnabled(rate < MAX_RATE)
        finally:
            self._syncing = False

    def _on_slider_value(self, value: int):
        rate = clamp_rate(value / 100.0)
        if self.slider.isSliderDown():
            self.value_label.setText(format_rate(rate))     # applied when the slider is released
        else:
            self._choose(rate)                              # keyboard / click on the groove

    def _choose(self, rate: float):
        rate = clamp_rate(round(rate / 0.01) * 0.01)
        self.set_rate(rate)
        self.rate_chosen.emit(rate)

    # --- showing -------------------------------------------------------------------------------
    def popup_above(self, anchor: QWidget):
        """Opens above `anchor` (right-aligned with it), kept inside the screen."""
        for child in self.findChildren(QWidget):     # sizes in the styled fonts, not the default
            child.ensurePolished()
        self.ensurePolished()
        self.layout().invalidate()
        self.adjustSize()
        size = self.sizeHint()
        pos = anchor.mapToGlobal(QPoint(anchor.width() - size.width(), -size.height() - 6))
        screen = anchor.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if pos.y() < area.top():                       # no room above: open below
                pos.setY(anchor.mapToGlobal(QPoint(0, anchor.height() + 6)).y())
            pos.setX(max(area.left() + 4, min(pos.x(), area.right() - size.width() - 4)))
        self.move(pos)
        self.show()
        self.slider.setFocus()


class SpeedButton(QPushButton):
    """Shows the current speed on the controls bar and opens the speed panel."""
    rate_chosen = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(format_rate(NORMAL_RATE), parent)
        self.setObjectName("speedButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setProperty("changed", "no")
        self._rate = NORMAL_RATE
        self.panel = None
        self.clicked.connect(self.open_panel)
        self._update_tip()

    def rate(self) -> float:
        return self._rate

    def set_rate(self, rate: float):
        rate = clamp_rate(rate)
        self._rate = rate
        self.setText(format_rate(rate))
        changed = "no" if abs(rate - NORMAL_RATE) < 1e-6 else "yes"
        if self.property("changed") != changed:
            self.setProperty("changed", changed)        # highlighted while not at normal speed
            self.style().unpolish(self)
            self.style().polish(self)
        self._update_tip()
        if self.panel is not None:
            self.panel.set_rate(rate)

    def _update_tip(self):
        self.setToolTip(tr("Playback speed: {format_rate} - click for 0.25× to 4×\nKeys: ] / [ "
                           "±0.1×   > / < ±0.25×   = normal speed").format(format_rate=format_rate(self._rate)))

    def open_panel(self):
        if self.panel is None:
            self.panel = SpeedPanel(self)
            self.panel.rate_chosen.connect(self._on_panel_rate)
        self.panel.set_rate(self._rate)
        self.panel.popup_above(self)

    def _on_panel_rate(self, rate: float):
        self.set_rate(rate)
        self.rate_chosen.emit(rate)

    def sizeHint(self):
        hint = super().sizeHint()
        width = self.fontMetrics().horizontalAdvance("0.25×") + 22     # never jumps with the text
        return QSize(max(hint.width(), width), hint.height())
