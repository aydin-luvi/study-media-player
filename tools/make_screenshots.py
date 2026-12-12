#!/usr/bin/env python3
"""Makes the README screenshots from the synthetic sample library (tests/sample_library.py), so
no personal notes or course names ever end up in the documentation.

    python3 tools/make_screenshots.py            # writes docs/screenshots/*.png and note_demo.gif
    python3 tools/make_screenshots.py slide_studio speed_panel     # only these pictures
    python3 tools/make_screenshots.py --tr       # the player in Turkish: docs/screenshots/tr/ (README.tr.md)

note_demo.gif is the short animation at the top of the README: Alt+S captures the slide, a note
is typed and Ctrl+Enter saves it with the moment of the lesson (real key events, frames grabbed
from the window, put together by ffmpeg).

Every run generates the sample videos again, and ffmpeg's encoding differs slightly from run to
run: the player and grid pictures then differ in a few pixels without any visible change. Name
the pictures that really changed, so the others stay as they are.

Runs headless (Qt "offscreen" platform, frame mode); needs ffmpeg. Uses a throw-away data folder,
never the real library.
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
OUT = PROJECT / "docs" / "screenshots"


NAMES = ("player", "speed_panel", "notes_hub", "course_grid", "slide_studio", "note_demo")

DEMO_NOTE = "For n of 30 or more, sample means are close to normal."
DEMO_NOTE_TR = "n en az 30 ise örneklem ortalamaları normale yakındır."
DEMO_SIZE = (1200, 760)          # shown at its own size in the README: no blurry downscaling


def annotate_sample_slide(canvas, slide_no: int):
    """Draws on a sample slide what a student would mark on it: the share of values within one
    standard deviation of the mean (the slides of tests/sample_library.py show a bell curve)."""
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QColor
    from ui.snapshot_editor_dialog import Stroke
    shift = (slide_no % 7) - 3                       # where sample_library._slide puts the curve
    sd = (8 + slide_no % 5) * 17.6
    mean = 120 + (30 - shift) * 17.6
    peak = 640 - 380

    def stroke(tool, color, start, end=None, width=3, style=Qt.PenStyle.SolidLine):
        s = Stroke(tool, QColor(color), width, style)
        s.start_point, s.end_point = QPointF(*start), (QPointF(*end) if end else None)
        canvas.strokes.append(s)
        return s

    stroke(Stroke.TOOL_RECT, "#F5A623", (mean - sd, 300), (mean + sd, 640))
    stroke(Stroke.TOOL_ARROW, "#F5A623", (mean + sd + 150, 390), (mean + sd + 10, 470), width=4)
    label = stroke(Stroke.TOOL_TEXT, "#F5A623", (mean + sd + 80, 330))
    label.text, label.font_size, label.bg_style = "about 68 % of the values\nwithin one SD of the mean", 22, "dark_box"
    level = stroke(Stroke.TOOL_HLINE, "#2ECC71", (0, peak), width=2, style=Qt.PenStyle.DashLine)
    level.ta_label = "peak"
    mark = stroke(Stroke.TOOL_TEXT, "#E74C3C", (mean + 12, 560))
    mark.text, mark.font_size, mark.bg_style = "mean", 20, "solid_pill"
    canvas.selected_stroke = None
    canvas.update()


def _draw_key_hint(image, area, keys: str, text: str):
    """Draws "keys  text" as a pill near the bottom of the video area of a demo frame, so the
    animation shows which key did what (the keyboard itself is not in the picture)."""
    from PyQt6.QtCore import QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    key_font, text_font = QFont(), QFont()
    key_font.setPixelSize(22)
    key_font.setBold(True)
    text_font.setPixelSize(22)
    kf, tf = QFontMetricsF(key_font), QFontMetricsF(text_font)
    pad, gap = 16.0, 12.0
    key_w = kf.horizontalAdvance(keys) + 2 * 10 if keys else 0.0
    width = pad + key_w + (gap if keys and text else 0) + tf.horizontalAdvance(text) + pad
    height = 52.0
    x = area.x() + (area.width() - width) / 2
    y = area.y() + area.height() * 0.70
    p.setPen(QPen(QColor("#58A6FF"), 2))
    p.setBrush(QColor(13, 17, 23, 235))
    p.drawRoundedRect(QRectF(x, y, width, height), 12, 12)
    cx = x + pad
    if keys:
        p.setPen(QPen(QColor("#C9D1D9"), 1.5))
        p.setBrush(QColor("#30363D"))
        p.drawRoundedRect(QRectF(cx, y + 9, key_w, height - 18), 6, 6)
        p.setFont(key_font)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(cx, y, key_w, height), Qt.AlignmentFlag.AlignCenter, keys)
        cx += key_w + gap
    p.setFont(text_font)
    p.setPen(QColor("#E6EDF3"))
    p.drawText(QRectF(cx, y, width - (cx - x), height), Qt.AlignmentFlag.AlignVCenter, text)
    p.end()


def make_note_demo(app, window, wait, lesson, out_path: Path):
    """The README animation: the lesson is paused, Alt+S captures the slide, a note is typed and
    Ctrl+Enter saves it with the moment of the lesson. Every step is a real key event."""
    import subprocess
    import config
    from PyQt6.QtCore import QPoint, QRect, Qt
    from PyQt6.QtTest import QTest
    ffmpeg = config.find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed to put the animation together")
    window._switch_to_player_view()
    # After the slide studio closed, no window was active, so Ctrl+Enter (a window shortcut)
    # saved nothing and the animation ended with the unsaved note (2026-12-12, all pictures made
    # in one run)
    window.raise_()
    window.activateWindow()
    if window.btn_sidebar_toggle.isChecked():
        window._toggle_sidebar()                 # video and notes only: the animation stays small
    window.resize(*DEMO_SIZE)
    window.player.set_rate(1.0)                  # the speed panel picture left it at 1.75x
    if not window.notes_widget.isVisible():
        window._toggle_notes()
    window._play_video(lesson, resume=True)
    wait(1500)
    window.player.pause()
    wait(800)
    video = window.video_widget
    area = QRect(video.mapTo(window, QPoint(0, 0)), video.size())
    frames = []                                  # (picture, seconds on screen)

    def shot(seconds, keys="", text=""):
        image = window.grab().toImage()
        if keys or text:
            _draw_key_hint(image, area, keys, text)
        frames.append((image, seconds))

    shot(1.2)
    from i18n import tr
    shot(0.9, "Alt+S", tr("capture the slide"))
    notes = window.notes_widget
    notes.staged_snapshot_path = None
    QTest.keyClick(video, Qt.Key.Key_S, Qt.KeyboardModifier.AltModifier)
    end = time.monotonic() + 5
    while not notes.staged_snapshot_path and time.monotonic() < end:
        wait(50)
    if not notes.staged_snapshot_path:
        raise RuntimeError("Alt+S captured no slide")
    wait(400)
    shot(1.4, "Alt+S", tr("capture the slide"))
    notes.note_edit.setFocus()
    wait(100)
    import i18n
    note = DEMO_NOTE_TR if i18n.language() == "tr" else DEMO_NOTE
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtWidgets import QApplication

    def type_text(text):
        """QTest types ASCII only (it stops on "ö"): other letters go in as key events of their own."""
        for ch in text:
            if ch.isascii():
                QTest.keyClicks(notes.note_edit, ch)
            else:
                for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                    QApplication.sendEvent(notes.note_edit, QKeyEvent(kind, 0, Qt.KeyboardModifier.NoModifier, ch))

    for i in range(0, len(note), 2):
        type_text(note[i:i + 2])
        wait(20)
        shot(0.08, "", tr("type the note"))
    shot(0.7, "", tr("type the note"))
    shot(0.7, "Ctrl+Enter", tr("save it at this moment"))
    import database
    notes_before = len(database.get_notes(lesson["id"]))
    QTest.keyClick(notes.note_edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(notes.note_edit, Qt.Key.Key_Control)    # Qt would think Ctrl is still held
    wait(900)                                    # the new card and its slide thumbnail
    if len(database.get_notes(lesson["id"])) != notes_before + 1:
        raise RuntimeError("Ctrl+Enter saved no note: the animation would end before the save")
    shot(3.0, "Ctrl+Enter", tr("save it at this moment"))

    work = Path(tempfile.mkdtemp(prefix="smp_demo_"))
    try:
        lines = ["ffconcat version 1.0"]
        for n, (image, seconds) in enumerate(frames):
            image.save(str(work / f"f{n:03d}.png"))
            lines += [f"file 'f{n:03d}.png'", f"duration {seconds:.2f}"]
        lines.append(f"file 'f{len(frames) - 1:03d}.png'")     # ffmpeg needs the last one twice
        (work / "frames.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(work / "frames.txt"), "-vf",
                        "split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];"
                        "[b][p]paletteuse=dither=none:diff_mode=rectangle",
                        "-fps_mode", "vfr", "-loop", "0", str(out_path)], check=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return len(frames)


def main() -> int:
    global OUT
    args = [a for a in sys.argv[1:] if a != "--tr"]
    turkish = len(args) != len(sys.argv) - 1
    wanted = set(args) or set(NAMES)
    unknown = wanted - set(NAMES)
    if unknown:
        print(f"unknown picture(s): {', '.join(sorted(unknown))}; choose from {', '.join(NAMES)}")
        return 2
    tmp = tempfile.mkdtemp(prefix="smp_screens_")
    os.environ["STUDY_PLAYER_DATA_DIR"] = tmp
    sys.path[:0] = [str(PROJECT), str(PROJECT / "tests")]
    import offscreen_screen     # a common 1920x1080 monitor (Qt's default screen is smaller than the window)
    os.environ["QT_QPA_PLATFORM"] = offscreen_screen.platform_spec()
    os.environ.setdefault("STUDY_PLAYER_VLC_ARGS", "--aout=dummy")
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent/screenshots"
    import config
    import database
    import i18n
    os.environ.pop(i18n.ENV_VARIABLE, None)
    i18n.set_language("tr" if turkish else "en")     # before any window is built
    if turkish:
        OUT = OUT / "tr"
    from PyQt6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    import main as app_main
    app_main.install_font_substitutions()
    import sample_library

    def wait(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    window = None
    try:
        for d in (config.DATA_DIR, config.SNAPSHOT_DIR, config.THUMBNAIL_DIR):
            d.mkdir(parents=True, exist_ok=True)
        database.initialize()
        sample_library.build(Path(tmp) / "videos")
        database.set_setting("startup_lesson", "off")
        # Settings switch: no picture and file name over the video after Alt+S (LibVLC would show
        # a temporary folder's path in the animation)
        database.set_setting(config.CAPTURE_OVERLAY_SETTING, "false")
        OUT.mkdir(parents=True, exist_ok=True)
        from ui.main_window import MainWindow
        window = MainWindow(resume_last_lesson=False)
        window.resize(1440, 860)
        window.show()
        wait(400)
        window.course_combo.setCurrentIndex(window.course_combo.findData(sample_library.BIG_ID))
        lesson = database.get_videos(sample_library.BIG_ID)[4]
        window._play_video(lesson, resume=True)
        wait(1500)
        def save(widget, name):
            if name in wanted:
                widget.grab().save(str(OUT / f"{name}.png"))
                print("written:", OUT / f"{name}.png")

        window.player.pause()
        window._toggle_notes()
        wait(800)
        save(window, "player")
        window._toggle_notes()
        window.controls_widget.speed_btn.open_panel()
        wait(300)
        panel = window.controls_widget.speed_btn.panel
        panel.chips[1.75].click()
        wait(200)
        save(panel, "speed_panel")
        panel.close()
        window._switch_to_notes_workspace()
        wait(1500)
        save(window, "notes_hub")
        window._switch_to_grid_view()
        wait(1200)                      # thumbnails are generated in the background
        save(window, "course_grid")
        if "slide_studio" in wanted:
            from ui.snapshot_editor_dialog import SnapshotEditorDialog
            slide_no = 7
            studio = SnapshotEditorDialog(str(config.SNAPSHOT_DIR / f"sample_slide_{slide_no:03d}.jpg"), window)
            studio.resize(1600, 860)            # wide enough for its two toolbar rows on two lines
            studio.show()
            wait(400)
            annotate_sample_slide(studio.canvas, slide_no)
            wait(300)
            save(studio, "slide_studio")
            studio.canvas.strokes.clear()       # no "keep your drawing?" question on closing
            studio.done(0)
            studio.deleteLater()
        if "note_demo" in wanted:
            out = OUT / "note_demo.gif"
            count = make_note_demo(app, window, wait, lesson, out)
            print(f"written: {out} ({count} frames, {out.stat().st_size // 1024} KB)")
        return 0
    finally:
        if window is not None:
            window.close()
            window.deleteLater()
            app.processEvents()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
