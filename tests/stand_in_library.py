"""Generated stand-ins for the private test data, so that every test also runs on a public checkout
(and on GitHub's test machines), where the private copies of a real study library are missing.

The private folder (tests/conftest.py, PRIVATE_DATA) holds copies of a real library made with
the Windows version of the player. This module builds a folder with the same layout and the same
*kinds* of content - all of it invented here, nothing is read from the private copies:

    data/study_player.db           a Windows-era database: the old schema, Windows paths, a small
                                   course that lists the lessons of a big one (one of them twice,
                                   one from another folder), progress in both, notes whose slides
                                   are Windows paths, three notes whose hashtags an old version
                                   stored in the slide column, settings of the old version
    data/snapshots/                the slides of those notes
    windows_build_data/snapshots/  pictures of the Windows build, one of them a notebook picture
    backups/                       a damaged backup (pre_fix_full_backup.zip) and a good one
    StudyMediaPlayer/              a library folder of the Windows build: data/ (database, slides,
                                   thumbnails) and backups/
    real_videos/                   four lecture videos, generated with ffmpeg (built on first use)

The databases take milliseconds; the videos about a second (ffmpeg with libx264, libopus and
libvpx: the system's, or the copy of the imageio-ffmpeg package). Sizes are of the same order as
the private copies but not equal to them.
"""
import random
import shutil
import sqlite3
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

BIG_ID, SMALL_ID = 70, 25
BIG_TITLE = "Astronomy Foundations"
SMALL_TITLE = "Night Sky Workshop · Weekend Selection"
BIG_FOLDER = "E:\\Courses\\Astronomy Foundations"
OTHER_FOLDER = "F:\\Copies\\Night Sky Workshop"
WINDOWS_SNAPSHOTS = "C:\\Users\\Student\\AppData\\Roaming\\StudyMediaPlayer\\data\\snapshots"
BIG_LESSONS = 150
TOPICS = [
    "The sky as a clock", "Constellations and asterisms", "Angles on the sky", "The celestial sphere",
    "Seasons and the ecliptic", "Phases of the Moon", "Eclipses", "Kepler’s laws", "Newton and gravity",
    "Tides", "Light and colour", "Spectra and spectral lines", "Telescopes", "Detectors and cameras",
    "The Sun", "Planets of rock", "Gas giants", "Moons and rings", "Comets and asteroids",
    "Measuring distances", "Stellar magnitudes", "The life of stars", "Nebulae", "Galaxies",
    "The expanding universe", "Night-sky café: questions and answers",
]

# The four lecture videos (stand-ins for real_videos/), in course order. The tests use the last
# one for the detailed playback checks and the one before it as "another lesson".
# (lesson number, name, codec, width, height, seconds)
LECTURES = [
    (4, "Night-sky café chat", "vp9", 640, 360, 8),
    (10, "Telescopes, part 1", "h264", 1920, 1080, 10),
    (11, "Telescopes, part 2", "h264", 1920, 1080, 10),
    (12, "Telescopes, part 3", "h264", 1920, 1080, 40),
]
SLIDE_SECONDS = 5          # the long lecture shows a new "slide" every 5 s


class StandInUnavailable(RuntimeError):
    """What is needed to build a stand-in is missing (e.g. ffmpeg without libx264)."""


# --- the old (Windows-era) schema --------------------------------------------------------------

OLD_SCHEMA = """
CREATE TABLE playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    folder_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_accessed TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    title TEXT NOT NULL,
    file_name TEXT NOT NULL,
    duration_ms INTEGER DEFAULT 0,
    last_position_ms INTEGER DEFAULT 0,
    progress_pct REAL DEFAULT 0.0,
    is_completed INTEGER DEFAULT 0,
    play_count INTEGER DEFAULT 0,
    last_watched TIMESTAMP,
    sort_order INTEGER DEFAULT 0,
    UNIQUE(playlist_id, file_path),
    FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL,
    timestamp_ms INTEGER NOT NULL,
    note_text TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, snapshot_path TEXT, tags TEXT DEFAULT '', updated_at TIMESTAMP,
    FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
);
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE video_silence_intervals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
);
CREATE TABLE video_transcripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL,
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL,
    text TEXT NOT NULL,
    speaker TEXT DEFAULT '',
    words_json TEXT DEFAULT '[]',
    FOREIGN KEY (video_id) REFERENCES videos (id) ON DELETE CASCADE
);
CREATE TABLE course_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER UNIQUE NOT NULL,
    note_text TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (playlist_id) REFERENCES playlists (id) ON DELETE CASCADE
);
CREATE INDEX idx_videos_playlist ON videos(playlist_id);
CREATE INDEX idx_videos_completed ON videos(is_completed);
CREATE INDEX idx_notes_video ON notes(video_id);
CREATE INDEX idx_notes_timestamp ON notes(timestamp_ms);
CREATE INDEX idx_silence_vid ON video_silence_intervals(video_id);
CREATE INDEX idx_transcripts_video ON video_transcripts(video_id);
CREATE INDEX idx_transcripts_time ON video_transcripts(start_ms);
CREATE INDEX idx_course_notes_pl ON course_notes(playlist_id);
"""

OLD_SETTINGS = {
    "strict_progress_mode": "true", "auto_complete_threshold": "85", "auto_resume": "true",
    "autoplay_next": "true", "fullscreen_autohide_controls": "true", "skip_seconds": "10",
    "smart_speed_mode": "accelerate", "smart_speed_threshold_db": "-40",
    "smart_speed_min_duration_s": "1.0", "smart_speed_enabled": "true",
    "total_smart_speed_saved_ms": "12345",
}


# --- small helpers ------------------------------------------------------------------------------

def png(path: Path, width: int, height: int, seed: int) -> Path:
    """A slide-like PNG (title bar, background, a block and stripes placed by `seed`), written
    without any imaging library. Different seeds give different pictures."""
    rng = random.Random(seed)

    def colour():
        return bytes(rng.randrange(40, 230) for _ in range(3))
    bar, background, block, stripe = colour(), colour(), colour(), colour()
    bx = rng.randrange(width // 8, width // 2)
    bw = rng.randrange(width // 6, width // 3)
    plain = background * width
    with_block = background * bx + block * bw + background * (width - bx - bw)
    striped = (stripe * 4 + background * 12) * (width // 16) + background * (width % 16)
    bar_row = bar * width
    rows = []
    for y in range(height):
        if y < height // 8:
            rows.append(bar_row)
        elif height // 3 <= y < height // 3 + height // 4:
            rows.append(with_block)
        elif y % 24 < 3:
            rows.append(striped)
        else:
            rows.append(plain)
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    return path


def lesson_name(number: int) -> str:
    """The file name of lesson `number` of the big course (the lecture videos keep their names)."""
    for n, name, *_ in LECTURES:
        if n == number:
            return f"Lesson {n:03d} - {name}.mkv"
    return f"Lesson {number:03d} - {TOPICS[(number - 1) % len(TOPICS)]}.mkv"


def _when(rng: random.Random, day0: int = 0) -> str:
    day, minute = day0 + rng.randrange(0, 60), rng.randrange(8 * 60, 23 * 60)
    return f"2026-{8 + day // 30:02d}-{1 + day % 30:02d} {minute // 60:02d}:{minute % 60:02d}:{rng.randrange(60):02d}"


# --- the Windows-era database -------------------------------------------------------------------

def legacy_database(path: Path, snapshot_dir: Path) -> dict:
    """The stand-in for data/study_player.db; the slides of its notes go into `snapshot_dir`."""
    rng = random.Random(70)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(OLD_SCHEMA)
        conn.execute("PRAGMA journal_mode = WAL")          # as the old version left its database
        conn.executemany("INSERT INTO playlists (id, title, folder_path, created_at, last_accessed) "
                         "VALUES (?, ?, ?, ?, ?)",
                         [(SMALL_ID, SMALL_TITLE, None, "2026-07-02 18:20:11", "2026-10-30 21:05:40"),
                          (BIG_ID, BIG_TITLE, None, "2026-08-14 09:12:45", "2026-11-04 20:47:02")])
        lecture_seconds = {n: s for n, _, _, _, _, s in LECTURES}
        big, video_id = [], 1001
        for n in range(1, BIG_LESSONS + 1):
            name = lesson_name(n)
            duration = lecture_seconds.get(n, 0) * 1000 or rng.randrange(6, 75) * 60_000 + rng.randrange(60_000)
            row = {"id": video_id, "file_path": f"{BIG_FOLDER}\\{name}", "file_name": name,
                   "title": name[:-4], "duration_ms": duration, "sort_order": 2 * n - 1,
                   "last_position_ms": 0, "progress_pct": 0.0, "is_completed": 0, "last_watched": None}
            if n <= 16 and n not in lecture_seconds:      # watched to the end
                row.update(last_position_ms=duration - rng.randrange(500, 2500), progress_pct=100.0,
                           is_completed=1, last_watched=_when(rng))
            elif 17 <= n <= 22:                           # started
                pos = duration * rng.randrange(10, 70) // 100
                row.update(last_position_ms=pos, progress_pct=round(100 * pos / duration, 1),
                           last_watched=_when(rng, 60))
            big.append(row)
            video_id += 1
        # The small course lists every lesson of the big one: the same files, one of them also
        # from another folder (a copy), studied on its own; 14 lessons have no duration yet
        small = []
        for i, b in enumerate(big):
            row = dict(b, id=video_id, sort_order=i + 1, last_position_ms=0, progress_pct=0.0,
                       is_completed=0, last_watched=None, duration_ms=0 if i % 11 == 5 else b["duration_ms"])
            if i in (30, 31, 33, 40, 41, 52, 60, 61):     # studied here, further than in the big course
                pos = max(1, b["duration_ms"]) * rng.randrange(20, 80) // 100
                row.update(last_position_ms=pos, progress_pct=round(100 * pos / max(1, b["duration_ms"]), 1),
                           last_watched=_when(rng, 30))
            elif i in (70, 71):                            # opened, not far
                row.update(last_position_ms=4_000 + i, last_watched=_when(rng, 30))
            small.append(row)
            video_id += 1
        twin = big[44]
        small.append(dict(twin, id=video_id, file_path=f"{OTHER_FOLDER}\\{twin['file_name']}",
                          sort_order=len(small) + 1, last_position_ms=0, progress_pct=0.0,
                          is_completed=0, last_watched=None))
        cols = ("id", "playlist_id", "file_path", "title", "file_name", "duration_ms", "last_position_ms",
                "progress_pct", "is_completed", "play_count", "last_watched", "sort_order")
        conn.executemany(f"INSERT INTO videos ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                         [tuple(dict(r, playlist_id=pid, play_count=0)[c] for c in cols)
                          for pid, rows in ((BIG_ID, big), (SMALL_ID, small)) for r in rows])

        # Notes on the big course, each with one slide (a Windows path; the file is in snapshot_dir)
        texts = [
            "Altitude and azimuth: the horizon system moves with the observer.\n- zenith = 90°",
            "Sidereal day ≈ 23 h 56 min; the stars rise 4 minutes earlier every night.",
            "Retrograde motion is a viewing effect: Earth overtakes the outer planet.",
            "Kepler 3: T² ∝ a³ (years, astronomical units).\n- check with Jupiter: 11.9² ≈ 5.2³",
            "Aperture decides how much light; focal length decides the magnification.\n**Seeing** limits both.",
            "Spectral classes O B A F G K M - hot to cool. <Sun = G2>",
            "Parallax: d [pc] = 1 / p [arcsec].",
            "Hertzsprung–Russell diagram: main sequence runs from top left to bottom right.",
            "Redshift z = Δλ / λ; Hubble: v = H0 · d",
        ]
        notes, note_id = [], 41
        for k, text in enumerate(texts):
            lesson = big[3 + k * 13]
            ts = 30_000 + 47_000 * k
            name = f"snap_v{lesson['id']}_{ts}_{k:02d}a7f{k}.png"
            png(snapshot_dir / name, 640, 360, 700 + k)
            notes.append((note_id, lesson["id"], ts, text, _when(rng, 40), f"{WINDOWS_SNAPSHOTS}\\{name}", "", None))
            note_id += 1
        # Three notes of the small course, written within one second, whose hashtags an old
        # version stored in the slide column (the migration moves them into the tags)
        lesson = small[30]
        for k, (text, hidden) in enumerate([("Find the pole star from the Big Dipper.", "#orientation #north"),
                                            ("Averted vision for faint objects.", "#observing #eyes"),
                                            ("Red light keeps the eyes dark-adapted.", "#observing #light")]):
            notes.append((note_id, lesson["id"], 12_000 + 9_000 * k, text, "2026-10-12 21:14:05", hidden, "", None))
            note_id += 1
        conn.executemany("INSERT INTO notes (id, video_id, timestamp_ms, note_text, created_at, snapshot_path, "
                         "tags, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", notes)
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", OLD_SETTINGS.items())
        conn.execute("INSERT INTO course_notes (playlist_id, note_text, updated_at) VALUES (?, ?, ?)",
                     (BIG_ID, "Plan: one chapter per evening, sky check on clear nights.", "2026-10-01 20:00:00"))
        silence = [(big[0]["id"], 60_000 + 9_000 * i, 61_500 + 9_000 * i, 1_500) for i in range(40)]
        silence += [(big[1]["id"], 5_000 * i, 5_000 * i + 900, 900) for i in range(1, 4)]
        conn.executemany("INSERT INTO video_silence_intervals (video_id, start_ms, end_ms, duration_ms) "
                         "VALUES (?, ?, ?, ?)", silence)
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
    for extra in (path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        extra.unlink(missing_ok=True)
    return {"big": BIG_ID, "small": SMALL_ID, "lessons": len(big) + len(small), "notes": len(notes)}


def windows_library(folder: Path) -> Path:
    """The stand-in for StudyMediaPlayer/: a library folder of the Windows build (old schema)."""
    rng = random.Random(305)
    data = folder / "data"
    snapshots = data / "snapshots"
    db = data / "study_player.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    try:
        conn.executescript(OLD_SCHEMA)
        conn.execute("INSERT INTO playlists (id, title, folder_path) VALUES (?, ?, ?)", (BIG_ID, BIG_TITLE, BIG_FOLDER))
        conn.execute("INSERT INTO playlists (id, title, folder_path) VALUES (?, ?, NULL)", (SMALL_ID, SMALL_TITLE))
        videos = []
        for n in range(1, 121):
            pid = BIG_ID if n <= 90 else SMALL_ID
            name = lesson_name(n if pid == BIG_ID else n - 90)
            folder_path = BIG_FOLDER if pid == BIG_ID else OTHER_FOLDER
            duration = rng.randrange(5, 60) * 60_000
            done = n % 4 == 1
            pos = duration if done else (duration * rng.randrange(5, 90) // 100 if n % 4 == 2 else 0)
            videos.append((2000 + n, pid, f"{folder_path}\\{name}", name[:-4], name, duration, pos,
                           round(100 * pos / duration, 1), int(done), 1 if pos else 0,
                           _when(rng) if pos else None, n))
        conn.executemany("INSERT INTO videos (id, playlist_id, file_path, title, file_name, duration_ms, "
                         "last_position_ms, progress_pct, is_completed, play_count, last_watched, sort_order) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", videos)
        slide_counts = [1, 2, 1, 1, 3, 1, 2, 1, 0, 1, 4, 1, 2, 1, 1, 2, 1, 1, 2, 3, 1, 1, 2, 1, 1, 2, 1, 1]
        slide_no = 0
        for k, count in enumerate(slide_counts):
            video = videos[(k * 7) % 90]
            paths = []
            for _ in range(count):
                slide_no += 1
                name = f"snap_v{video[0]}_{10_000 * slide_no}_{slide_no:04x}.png"
                png(snapshots / name, 480, 270, 3000 + slide_no)
                paths.append(f"{WINDOWS_SNAPSHOTS}\\{name}")
            conn.execute("INSERT INTO notes (video_id, timestamp_ms, note_text, created_at, snapshot_path, tags) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (video[0], 15_000 * (k + 1), f"{TOPICS[k % len(TOPICS)]}: key point {k + 1}\n- detail {k + 1}",
                          _when(rng), "||".join(paths) or None, "#review" if k % 5 == 0 else ""))
        conn.executemany("INSERT INTO course_notes (playlist_id, note_text) VALUES (?, ?)",
                         [(BIG_ID, "Overview of the astronomy course."), (SMALL_ID, "Workshop checklist.")])
        # Rows of a course deleted long ago: older versions did not enforce foreign keys, so its
        # lessons, a note and its notebooks stayed in the file (the safety copy counts them apart)
        conn.executemany("INSERT INTO videos (id, playlist_id, file_path, title, file_name, sort_order) "
                         "VALUES (?, 50, ?, ?, ?, ?)",
                         [(2200 + k, f"D:\\Old course\\Part {k}.mp4", f"Part {k}", f"Part {k}.mp4", k)
                          for k in range(1, 13)])
        conn.execute("INSERT INTO notes (video_id, timestamp_ms, note_text) VALUES (2201, 5000, 'left behind')")
        conn.executemany("INSERT INTO course_notes (playlist_id, note_text) VALUES (?, ?)",
                         [(50, "Notes of a deleted course."), (52, "Another deleted course."), (54, "")])
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", OLD_SETTINGS.items())
        conn.commit()
    finally:
        conn.close()
    for k in range(3):                                         # lesson thumbnails
        png(data / "thumbnails" / f"thumb_{2001 + k}.png", 320, 180, 5000 + k)
    backups = folder / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    for k, stamp in enumerate(("20260914_101500", "20260929_175400", "20261005_055000", "20261027_164600")):
        target = backups / f"study_player_backup_{stamp}.db"
        shutil.copy2(db, target)
        with sqlite3.connect(target) as c:                     # each one a little older
            c.execute("DELETE FROM notes WHERE id > ?", (len(slide_counts) - 4 + k,))
        c.close()
    return folder


def backups_folder(folder: Path, database_file: Path) -> Path:
    """The stand-in for backups/: a full backup zip whose database is damaged (broken B-tree
    pages, as in a backup made during a disk problem), and a good backup."""
    folder.mkdir(parents=True, exist_ok=True)
    raw = bytearray(database_file.read_bytes())
    for off in range(4096, len(raw) - 1024, 4096):            # every page after the first
        raw[off + 8:off + 520] = bytes((off // 7 + i) % 251 for i in range(512))
    with zipfile.ZipFile(folder / "pre_fix_full_backup.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data/study_player.db", bytes(raw))
        z.writestr("data/snapshots/snap_broken_1.png", png(folder / ".tmp.png", 64, 36, 9).read_bytes())
    (folder / ".tmp.png").unlink()
    shutil.copy2(database_file, folder / "study_player_backup_20261020_211500_manual.db")
    return folder


def build_databases(root: Path):
    """Everything except the videos (milliseconds): data/, windows_build_data/, backups/,
    StudyMediaPlayer/."""
    legacy_database(root / "data" / "study_player.db", root / "data" / "snapshots")
    old = root / "windows_build_data" / "snapshots"
    png(old / "notebook_snap_1760000000000.png", 640, 360, 11)
    png(old / "notebook_snap_1760000300000.png", 640, 360, 12)
    for k in range(4):
        png(old / f"snap_v1{k:03d}_{k * 1000}_win{k}.png", 640, 360, 20 + k)
    backups_folder(root / "backups", root / "data" / "study_player.db")
    windows_library(root / "StudyMediaPlayer")


# --- the lecture videos -------------------------------------------------------------------------

def _check_encoders(ffmpeg: str):
    try:
        listing = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True,
                                 encoding="utf-8", errors="replace", timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise StandInUnavailable(f"ffmpeg did not run: {e}")
    missing = [e for e in ("libx264", "libopus", "libvpx-vp9") if f" {e} " not in listing]
    if missing:
        raise StandInUnavailable(f"ffmpeg without the encoders {', '.join(missing)}")


def lecture_videos(folder: Path, ffmpeg: str) -> list[Path]:
    """The stand-ins for real_videos/ (about 6 MB in total). The long lecture is a sequence of
    still 'slides' (a grid and blocks on a colour, a new one every 5 s) at 30 fps: fast to
    encode, and every picture differs clearly from the ones a slide earlier or later."""
    if not ffmpeg:
        raise StandInUnavailable("ffmpeg is needed for the lecture videos")
    _check_encoders(ffmpeg)
    folder.mkdir(parents=True, exist_ok=True)
    out, jobs = [], []
    for number, name, codec, width, height, seconds in LECTURES:
        path = folder / lesson_name(number)
        tone = f"sine=frequency={220 + 55 * number}:sample_rate=48000:duration={seconds}"
        args = [ffmpeg, "-nostdin", "-v", "error", "-y"]
        if codec == "vp9":
            args += ["-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=30:duration={seconds}",
                     "-f", "lavfi", "-i", tone, "-c:v", "libvpx-vp9", "-deadline", "realtime",
                     "-cpu-used", "8", "-b:v", "400k", "-g", "30"]
        else:
            slides = max(1, seconds // SLIDE_SECONDS) if seconds > 10 else 1
            frames = 30 * seconds // slides
            for k in range(slides):
                hue = (number * 37 + k * 71) % 360
                args += ["-f", "lavfi", "-i", f"color=c=0x{_rgb(hue)}:size={width}x{height}:rate=30"]
            args += ["-f", "lavfi", "-i", tone]
            parts = []
            for k in range(slides):
                # each slide is drawn once and then repeated (7x faster than drawing every frame)
                hue = (number * 37 + k * 71) % 360
                x, y = 160 + (k * 211) % (width - 640), 180 + (k * 97) % (height - 480)
                parts.append(f"[{k}:v]trim=end_frame=1,"
                             f"drawgrid=width={40 + 8 * k}:height={40 + 8 * k}:thickness=2:color=white@0.6,"
                             f"drawbox=x={x}:y={y}:w=480:h=300:color=0x{_rgb(hue + 180)}:t=fill,"
                             f"drawbox=x={width - x - 360}:y={height - y - 200}:w=360:h=120:color=black:t=fill,"
                             f"format=yuv420p,loop=loop={frames - 1}:size=1:start=0,setpts=N/30/TB[s{k}]")
            graph = ";".join(parts) + ";" + "".join(f"[s{k}]" for k in range(slides)) + \
                f"concat=n={slides}:v=1:a=0[v]"
            args += ["-filter_complex", graph, "-map", "[v]", "-map", f"{slides}:a",
                     "-fps_mode", "passthrough",          # keep every repeated picture (ffmpeg 7.0 dropped some)
                     "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage", "-g", "30"]
        args += ["-c:a", "libopus", "-b:a", "32k", "-ac", "2", "-t", str(seconds), str(path)]
        jobs.append(args)
        out.append(path)

    def encode(args):
        try:
            subprocess.run(args, check=True, capture_output=True, timeout=180)
        except subprocess.CalledProcessError as e:
            raise StandInUnavailable(f"ffmpeg could not make {Path(args[-1]).name}: "
                                     f"{e.stderr.decode(errors='replace')[-300:]}")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:      # side by side: the four take about a second
        list(pool.map(encode, jobs))
    return out


def _rgb(hue: int) -> str:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb((hue % 360) / 360, 0.55, 0.75)
    return f"{int(r * 255):02X}{int(g * 255):02X}{int(b * 255):02X}"
