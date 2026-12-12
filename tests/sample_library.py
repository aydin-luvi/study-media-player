"""A synthetic study library, built from scratch on any machine (no personal data): used by the
public tests and for the README screenshots (tools/make_screenshots.py).

- Course 70 "Statistics Fundamentals": 12 generated 20-second lessons (a title slide and a
  tone), progress on some of them, 36 notes with tags and 46 generated
  slide images (several notes have 2-4 slides), the "Course Overview" notebook and two more.
- Course 25 "Statistics - Exam Review": 4 of the same lesson files, studied on their own.

The ids match the two courses of the private real-library copies, so tests can use either.
Videos are generated once per directory (needs ffmpeg with libx264 and libopus: the system's or
the copy of the imageio-ffmpeg package).
"""
import math
import subprocess
from pathlib import Path

BIG_ID, SMALL_ID = 70, 25
BIG_TITLE, SMALL_TITLE = "Statistics Fundamentals", "Statistics - Exam Review"
LESSONS = [
    "Introduction and course map", "Data types and measurement", "Descriptive statistics",
    "Distributions and the normal curve", "Sampling and the central limit theorem",
    "Confidence intervals", "Hypothesis testing", "t-tests in practice", "Correlation",
    "Linear regression", "Multiple regression", "Review and exam strategy",
]
LESSON_SECONDS = 20
LESSON_FPS = 5           # a still slide: 5 pictures a second look the same and encode 6x faster than 30
TOPICS = [
    ("Mean vs. median: the median resists outliers - use it for skewed data like income.", "#important"),
    ("Standard deviation = typical distance from the mean (same unit as the data).", "#formula"),
    ("Variance is the squared SD; it adds up for independent variables.", "#formula"),
    ("68-95-99.7 rule for the normal distribution.", "#exam, #important"),
    ("A z-score says how many SDs a value is from the mean: z = (x - mean) / SD", "#formula"),
    ("Sampling distribution of the mean gets narrower with sqrt(n).", "#concept"),
    ("CLT: means of samples are ~normal for n >= 30 whatever the population looks like.", "#exam"),
    ("95% CI: mean +/- 1.96 * SE. Wider interval = more confidence, less precision.", "#formula"),
    ("p-value: chance of data at least this extreme if H0 were true - not P(H0).", "#important"),
    ("Type I error = false alarm (alpha), Type II = missed effect (beta).", "#exam"),
    ("Paired t-test for before/after on the same people.", "#concept"),
    ("Correlation is not causation - look for confounders.", "#important"),
    ("r^2 = share of the variance explained by the model.", "#formula"),
    ("Check residual plots: no pattern, constant spread.", "#question"),
]


def _slide(path: Path, title: str, seed: int):
    """A 1280x720 'lecture slide' JPEG: a title and a small chart."""
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
    img = QImage(1280, 720, QImage.Format.Format_RGB32)
    img.fill(QColor("#F4F6FA"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(0, 0, 1280, 90, QColor("#1F3A5F"))
    f = QFont()
    f.setPixelSize(40)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(40, 0, 1200, 90), Qt.AlignmentFlag.AlignVCenter, title)
    p.setPen(QPen(QColor("#333333"), 3))
    p.drawLine(120, 640, 1180, 640)
    p.drawLine(120, 640, 120, 160)
    points = []
    for i in range(60):
        x = 120 + i * 17.6
        y = 640 - 380 * math.exp(-((i - 30 + (seed % 7) - 3) ** 2) / (2 * (8 + seed % 5) ** 2))
        points.append(QPointF(x, y))
    p.setPen(QPen(QColor("#2E86DE"), 6))
    p.drawPolyline(QPolygonF(points))
    p.setPen(QPen(QColor("#E74C3C"), 3, Qt.PenStyle.DashLine))
    mid = 120 + (30 - (seed % 7) + 3) * 17.6
    p.drawLine(int(mid), 640, int(mid), 230)
    p.end()
    img.save(str(path), "JPG", 88)


def _title_slide(path: Path, number: int, name: str):
    """The picture of a generated lesson: a lecture title slide."""
    from PyQt6.QtCore import QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
    img = QImage(1280, 720, QImage.Format.Format_RGB32)
    p = QPainter(img)
    grad = QLinearGradient(0, 0, 1280, 720)
    grad.setColorAt(0, QColor("#16324F"))
    grad.setColorAt(1, QColor("#0B1726"))
    p.fillRect(img.rect(), grad)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    f = QFont()
    f.setPixelSize(34)
    p.setFont(f)
    p.setPen(QColor("#7FB3E6"))
    p.drawText(QRectF(90, 200, 1100, 60), Qt.AlignmentFlag.AlignLeft, f"Statistics Fundamentals - Lesson {number}")
    f.setPixelSize(64)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(90, 270, 1100, 240), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, name)
    p.fillRect(90, 560, 220, 8, QColor("#E74C3C"))
    p.end()
    img.save(str(path), "PNG")


def _ffmpeg():
    import config
    return config.find_ffmpeg()


def make_videos(folder: Path, ffmpeg: str = None) -> list[Path]:
    """The 12 lesson files (generated once; reused if present): a title slide with a tone.
    Needs a QApplication (the slide is drawn with QPainter). Each slide is converted once and
    repeated, and the lessons are encoded side by side (under a second in all)."""
    from concurrent.futures import ThreadPoolExecutor
    ffmpeg = ffmpeg or _ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed to build the sample library")
    folder.mkdir(parents=True, exist_ok=True)
    frames = folder / "frames"
    frames.mkdir(exist_ok=True)
    paths, jobs = [], []
    for i, name in enumerate(LESSONS, start=1):
        path = folder / f"{i:02d} - {name}.mkv"
        if not path.is_file():
            still = frames / f"lesson_{i:02d}.png"
            _title_slide(still, i, name)
            jobs.append([ffmpeg, "-v", "error", "-y", "-framerate", str(LESSON_FPS), "-i", str(still),
                         "-f", "lavfi", "-i", f"sine=frequency={330 + 20 * i}:sample_rate=48000",
                         "-vf", f"format=yuv420p,loop=loop={LESSON_FPS * LESSON_SECONDS - 1}:size=1:start=0,"
                                f"setpts=N/{LESSON_FPS}/TB",
                         "-fps_mode", "passthrough",       # keep every repeated picture (ffmpeg 7.0 dropped some)
                         "-t", str(LESSON_SECONDS), "-c:v", "libx264", "-preset", "ultrafast",
                         "-tune", "stillimage", "-g", str(LESSON_FPS),   # a key frame every second (*)
                         "-c:a", "libopus", "-b:a", "48k",
                         "-af", "volume=0.3", str(path)])
        paths.append(path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for done in pool.map(lambda args: subprocess.run(args, check=True, timeout=120), jobs):
            pass
    return paths
# (*) With x264's default of one key frame per 250 pictures, LibVLC did not start files made by the
#     ffmpeg 7.0 of imageio-ffmpeg (the clock stayed at 0); with one per second it does, with any build.


def make_tone_lecture(path: Path, seconds: int = 45, ffmpeg: str = None) -> Path:
    """A 1280x720, 30 fps lecture-like clip with a steady 440 Hz tone (playback-speed tests).
    The picture is one slide drawn once and repeated, which encodes in a fraction of a second;
    the tests measure the sound and the speed, not the picture."""
    ffmpeg = ffmpeg or _ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is needed")
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        slide = ("trim=end_frame=1,drawgrid=width=64:height=64:thickness=2:color=white@0.5,"
                 "drawbox=x=160:y=160:w=480:h=270:color=0xE74C3C:t=fill,format=yuv420p,"
                 f"loop=loop={30 * seconds - 1}:size=1:start=0,setpts=N/30/TB")
        subprocess.run([ffmpeg, "-v", "error", "-y",
                        "-f", "lavfi", "-i", "color=c=0x16324F:size=1280x720:rate=30",
                        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}",
                        "-vf", slide, "-fps_mode", "passthrough",
                        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", "-g", "30",   # (*)
                        "-c:a", "libopus", "-b:a", "96k", "-ac", "2", "-t", str(seconds), str(path)],
                       check=True, timeout=180)
    return path


def build(video_dir: Path, ffmpeg: str = None):
    """Fills the current (empty) database and snapshot folder with the sample library. Needs a
    QApplication (slide images are drawn with QPainter)."""
    import config
    import database
    videos = make_videos(video_dir, ffmpeg)
    durations = LESSON_SECONDS * 1000
    with database.get_connection() as conn:
        conn.execute("INSERT INTO playlists (id, title, folder_path) VALUES (?, ?, ?)",
                     (BIG_ID, BIG_TITLE, str(video_dir.resolve())))
        conn.execute("INSERT INTO playlists (id, title, folder_path) VALUES (?, ?, NULL)",
                     (SMALL_ID, SMALL_TITLE))
    database.add_videos_to_playlist(BIG_ID, [str(v) for v in videos])
    database.add_videos_to_playlist(SMALL_ID, [str(v) for v in videos[:4]])
    big = database.get_videos(BIG_ID)
    small = database.get_videos(SMALL_ID)
    for v in big + small:
        database.update_video_duration(v["id"], durations)
    # progress: lessons 1-4 done, 5 half-way, 6 just started
    for v in big[:4]:
        database.update_video_progress(v["id"], durations, durations)
        database.mark_video_completed(v["id"], True)
    database.update_video_progress(big[4]["id"], durations // 2, durations)
    database.update_video_progress(big[5]["id"], 900, durations)
    database.update_video_progress(small[0]["id"], durations, durations)
    database.mark_video_completed(small[0]["id"], True)

    # 36 notes on course 70, 46 slides; some notes carry several slides
    config.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    slide_counts = [1, 0, 2, 1, 0, 1, 4, 1, 0, 3, 1, 1] * 3          # 36 notes, 46 slides
    slide_no = 0
    for n, count in enumerate(slide_counts):
        lesson = big[n % len(big)]
        text, tags = TOPICS[n % len(TOPICS)]
        slides = []
        for k in range(count):
            slide_no += 1
            path = config.SNAPSHOT_DIR / f"sample_slide_{slide_no:03d}.jpg"
            _slide(path, f"{LESSONS[n % len(LESSONS)]} - slide {k + 1}", slide_no)
            slides.append(str(path))
        database.add_note(lesson["id"], 2000 + 6000 * (n // len(big)) + 700 * count,
                          f"{text}\n- note {n + 1} of the sample course", "||".join(slides) or None, tags)
    database.add_note(small[1]["id"], 2000, "Exam review: write the formula sheet first.", None, "#exam")
    with database.get_connection() as conn:       # written over several days, one by one
        conn.execute("UPDATE notes SET created_at = datetime('2026-01-05 09:00:00', '+' || (id * 37) || ' minutes'), "
                     "updated_at = datetime('2026-01-05 09:00:00', '+' || (id * 37) || ' minutes')")

    database.save_course_notebook(BIG_ID, "# Statistics Fundamentals\n\n"
                                  "- Mean, median, mode: pick by the shape of the data\n"
                                  "- Always plot the data before testing\n"
                                  "- Effect size matters as much as the p-value\n")
    formulas = database.create_notebook(BIG_ID, "Formulas")
    database.save_notebook_text(BIG_ID, formulas, "z = (x - mean) / SD\n\nSE = SD / sqrt(n)\n\n"
                                                  "95% CI = mean +/- 1.96 SE\n")
    database.create_notebook(BIG_ID, "Exam questions")
    return {"videos": videos, "big": big, "small": small, "slides": slide_no}
