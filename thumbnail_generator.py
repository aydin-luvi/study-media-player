import os
import sys
import time
import re
import hashlib
import subprocess
from pathlib import Path
from PyQt6.QtCore import QThread, pyqtSignal, QMutex, QWaitCondition
from PyQt6.QtGui import QImage, QPainter, QColor, QFont, QLinearGradient, QPolygon
from PyQt6.QtCore import QPoint
from config import THUMBNAIL_DIR, find_ffmpeg
import database

FFMPEG_EXE = find_ffmpeg()

class ThumbnailWorker(QThread):
    """
    Ultra-fast, 100% silent background worker that extracts video thumbnail frames
    and parses exact video durations without popping up windows or interrupting playback.
    """
    thumbnail_ready = pyqtSignal(int, str)  # (video_id, thumbnail_file_path)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue = []
        self._mutex = QMutex()
        self._cond = QWaitCondition()
        self._running = True
        self._proc = None   # ffmpeg child currently running (killed on stop)

    def enqueue(self, video_id: int, file_path: str, title: str = "", duration_ms: int = 0):
        """Adds a video to the thumbnail generation queue."""
        self._mutex.lock()
        thumb_name = f"thumb_{video_id}.jpg"
        target_path = str(THUMBNAIL_DIR / thumb_name)
        
        # If already exists and valid size, signal immediately
        if os.path.exists(target_path) and os.path.getsize(target_path) > 1000:
            self._mutex.unlock()
            self.thumbnail_ready.emit(video_id, target_path)
            return

        item = {
            "video_id": video_id,
            "file_path": file_path,
            "title": title or Path(file_path).stem,
            "duration_ms": duration_ms,
            "target_path": target_path
        }
        self._queue.append(item)
        self._cond.wakeOne()
        self._mutex.unlock()

    def stop(self):
        self._mutex.lock()
        self._running = False
        self._queue.clear()
        self._cond.wakeOne()
        proc = self._proc
        self._mutex.unlock()
        if proc is not None and proc.poll() is None:
            proc.kill()                 # never leave an orphaned ffmpeg behind
        if not self.wait(5000):
            print("[Thumbnail Worker] Worker did not stop within 5 s")

    def run(self):
        while self._running:
            self._mutex.lock()
            while not self._queue and self._running:
                self._cond.wait(self._mutex)
            
            if not self._running:
                self._mutex.unlock()
                break
                
            item = self._queue.pop(0)
            self._mutex.unlock()

            video_id = item["video_id"]
            file_path = item["file_path"]
            target_path = item["target_path"]
            title = item["title"]
            duration_ms = item["duration_ms"]

            success = False
            
            # 1. Attempt ultra-fast silent FFmpeg snapshot & duration extraction
            if FFMPEG_EXE and os.path.exists(file_path):
                try:
                    success, extracted_dur = self._extract_ffmpeg_snapshot(file_path, target_path, duration_ms)
                    if extracted_dur > 0:
                        database.update_video_duration(video_id, extracted_dur)
                except Exception:
                    success = False

            # 2. Fallback to clean styled placeholder card if ffmpeg unavailable or failed
            if not success or not os.path.exists(target_path) or os.path.getsize(target_path) < 500:
                self._generate_styled_card(title, target_path)
                success = True

            if success and os.path.exists(target_path):
                self.thumbnail_ready.emit(video_id, target_path)
                
            # Yield CPU
            time.sleep(0.02)

    def _extract_ffmpeg_snapshot(self, file_path: str, target_path: str, duration_ms: int):
        """Silently extracts a 320x180 thumbnail and computes exact video duration."""
        try:
            # 0x08000000 = CREATE_NO_WINDOW on Windows
            creation_flags = 0x08000000 if sys.platform == "win32" else 0
            
            # Seek timestamp (5s or 10% into video)
            seek_str = "00:00:05"
            if duration_ms > 20000:
                sec = min(int(duration_ms / 10000), 30)
                seek_str = f"00:00:{sec:02d}"

            cmd = [
                FFMPEG_EXE,
                "-nostdin",
                "-hide_banner",
                "-loglevel", "info",
                "-ss", seek_str,
                # a lesson file is read from disk only: a playlist disguised as a video cannot
                # make ffmpeg fetch addresses on the network or other files
                "-protocol_whitelist", "file,pipe",
                "-i", file_path,
                "-vframes", "1",
                "-vf", "scale=320:180:force_original_aspect_ratio=increase,crop=320:180",
                "-y", target_path
            ]
            
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags,
            )
            self._mutex.lock()
            self._proc = proc
            self._mutex.unlock()
            try:
                _, stderr = proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return False, 0
            finally:
                self._mutex.lock()
                self._proc = None
                self._mutex.unlock()

            # Parse video duration from stderr
            extracted_dur_ms = 0
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", stderr)
            if m:
                h, mn, s = m.groups()
                extracted_dur_ms = int(float(h)*3600000 + float(mn)*60000 + float(s)*1000)

            return (proc.returncode == 0 and os.path.exists(target_path)), extracted_dur_ms
        except Exception:
            return False, 0

    def _generate_styled_card(self, title: str, target_path: str):
        """Generates a placeholder card image for lessons without a thumbnail."""
        width, height = 320, 180
        img = QImage(width, height, QImage.Format.Format_RGB32)
        
        painter = QPainter(img)
        # Background gradient based on title hash
        h = int(hashlib.md5(title.encode('utf-8'), usedforsecurity=False).hexdigest()[:6], 16) % 360
        grad = QLinearGradient(0, 0, width, height)
        grad.setColorAt(0.0, QColor.fromHsv(h, 90, 40))
        grad.setColorAt(1.0, QColor.fromHsv((h + 40) % 360, 120, 20))
        painter.fillRect(0, 0, width, height, grad)
        
        # Center Play Icon
        painter.setPen(QColor(255, 255, 255, 80))
        painter.setBrush(QColor(255, 255, 255, 30))
        center_x, center_y = width // 2, height // 2 - 10
        painter.drawEllipse(center_x - 24, center_y - 24, 48, 48)
        
        # Triangle play symbol
        painter.setPen(QColor(255, 255, 255, 220))
        painter.setBrush(QColor(255, 255, 255, 220))
        points = [
            QPoint(center_x - 8, center_y - 12),
            QPoint(center_x + 12, center_y),
            QPoint(center_x - 8, center_y + 12)
        ]
        painter.drawPolygon(QPolygon(points))
        
        # Draw Title snippet at bottom
        painter.setPen(QColor(240, 240, 240, 220))
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        painter.setFont(font)
        display_title = title if len(title) <= 30 else title[:28] + "..."
        painter.drawText(12, height - 16, display_title)
        
        painter.end()
        img.save(target_path, "JPG", 85)
