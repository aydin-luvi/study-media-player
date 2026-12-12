"""Small versions of images (note slides, lesson thumbnails), decoded off the UI thread and kept
in memory, so lists of cards appear at once instead of freezing the window.

Measured 2026-11-29 on a copy of the real library: switching the Notes Hub between "Current
Lesson" and "Course Timeline" took about 1.2 s, half of it decoding 52 full-size slides (1920x1080
JPEGs, ~10 ms each) on the UI thread, again on every switch. Here:
- QImageReader.setScaledSize lets the JPEG decoder skip most of the work (it decodes at 1/2,
  1/4 or 1/8 size directly), and the result is no bigger than the size actually shown;
- decoding runs on a small worker pool; widgets paint a placeholder until their image arrives;
- decoded images stay in an LRU cache (64 MB) keyed by path, modification time, file size and
  target size, so a slide that is annotated (file rewritten) is decoded again, and nothing else.

Threading: workers only read files and build QImages (thread-safe); results come back to the UI
thread through a queued signal. Widgets register a bound method and are held weakly, so a card
that was deleted meanwhile is simply skipped.
"""
import os
import weakref
from collections import OrderedDict

from PyQt6 import sip
from PyQt6.QtCore import QObject, QRunnable, QSize, QThreadPool, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QImage, QImageIOHandler, QImageReader
from PyQt6.QtWidgets import QApplication

CACHE_BUDGET_BYTES = 64 * 1024 * 1024
WORKERS = 2                     # leave the other cores to LibVLC's decoder


def blocked_picture_url(url: QUrl) -> bool:
    """For the rich-text views of notebooks (editor, quick-note preview): True for a picture
    address that leads to another computer outside the library (\\\\server\\share, //server/...,
    file://server/...). Qt would open it as a Windows network path, and Windows would offer the
    user's sign-in to that server. Web addresses are never downloaded by Qt's text views."""
    if url.scheme() not in ("", "file"):
        return False
    import database
    path = url.path(QUrl.ComponentFormattingOption.FullyDecoded)
    ref = f"//{url.host()}{path}" if url.host() else path
    return not database.picture_reference_allowed(ref)


def blocked_picture() -> QImage:
    """What a text view shows instead of a blocked picture: one transparent pixel."""
    img = QImage(1, 1, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    return img


def image_key(path: str, size: QSize):
    """Cache key: the file's identity (path, mtime, size) plus the requested size; None if the
    file cannot be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (path, st.st_mtime_ns, st.st_size, size.width(), size.height())


def source_size(path: str) -> QSize:
    """Pixel size of the image as it will be displayed (EXIF rotation applied), read from the
    file header only; an invalid QSize if unreadable."""
    reader = QImageReader(path)
    size = reader.size()
    if size.isValid() and reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
        size.transpose()
    return size


def load_scaled(path: str, box: QSize) -> QImage:
    """`path` decoded at most `box` large (aspect ratio kept; never enlarged)."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    rotated = bool(reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90)
    if size.isValid() and box.isValid():
        shown = size.transposed() if rotated else size
        fit = shown.scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
        if fit.width() < shown.width():
            # the scaled size applies before the rotation
            reader.setScaledSize(fit.transposed() if rotated else fit)
    image = reader.read()
    if image.isNull():
        return QImage()
    if image.format() not in (QImage.Format.Format_RGB32, QImage.Format.Format_ARGB32_Premultiplied):
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied
                                      if image.hasAlphaChannel() else QImage.Format.Format_RGB32)
    return image


class _Job(QRunnable):
    def __init__(self, cache, key, path, box):
        super().__init__()
        self._cache, self._key, self._path, self._box = cache, key, path, box

    def run(self):
        try:
            image = load_scaled(self._path, self._box)
        except Exception:                       # unreadable / truncated file: show the placeholder
            image = QImage()
        try:
            self._cache._finished.emit(self._key, image)
        except RuntimeError:                    # the cache was destroyed during shutdown
            pass


class ImageCache(QObject):
    _finished = pyqtSignal(object, QImage)      # emitted on a worker thread, delivered queued

    def __init__(self, parent=None, budget_bytes: int = CACHE_BUDGET_BYTES):
        super().__init__(parent)
        self._budget = budget_bytes
        self._images = OrderedDict()            # key -> QImage (most recently used last)
        self._bytes = 0
        self._waiting = {}                      # key -> [WeakMethod]
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(WORKERS)
        self._pool.setExpiryTimeout(3000)       # idle workers end soon (no threads left behind)
        self._finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        self._closed = False

    # --- public ----------------------------------------------------------------------------
    def request(self, path: str, box: QSize, callback=None):
        """The image now if cached, else None; `callback(image)` is then called on the UI thread
        once it has been decoded (a bound method is held weakly: a widget deleted meanwhile is
        skipped)."""
        key = image_key(path, box)
        if key is None:
            return None
        image = self._images.get(key)
        if image is not None:
            self._images.move_to_end(key)
            return image
        if self._closed:
            return None
        listeners = self._waiting.get(key)
        if callback is not None:
            try:
                ref = weakref.WeakMethod(callback)      # a widget's method: held weakly
            except TypeError:
                ref = (lambda cb=callback: cb)          # a plain function: held until called
            if listeners is None:
                self._waiting[key] = [ref]
            else:
                listeners.append(ref)
        if listeners is None:
            self._pool.start(_Job(self, key, path, box))
        return None

    def cached(self, path: str, box: QSize):
        key = image_key(path, box)
        return self._images.get(key) if key else None

    def wait_idle(self, msecs: int = 5000) -> bool:
        """Blocks until queued decodes have run (tests); results arrive with the next events."""
        return self._pool.waitForDone(msecs)

    def clear(self):
        self._images.clear()
        self._bytes = 0

    def shutdown(self):
        """Drops queued work and waits (briefly) for running decodes; later requests do nothing."""
        self._closed = True
        self._pool.clear()
        self._pool.waitForDone(2000)
        self._waiting.clear()

    # --- internals -------------------------------------------------------------------------
    def _on_finished(self, key, image):
        listeners = self._waiting.pop(key, [])
        if image.isNull():
            return
        self._images[key] = image
        self._images.move_to_end(key)
        self._bytes += image.sizeInBytes()
        while self._bytes > self._budget and len(self._images) > 1:
            _, old = self._images.popitem(last=False)
            self._bytes -= old.sizeInBytes()
        for ref in listeners:
            method = ref()
            if method is None:
                continue
            owner = getattr(method, "__self__", None)
            if owner is not None and isinstance(owner, sip.simplewrapper) and sip.isdeleted(owner):
                continue
            method(image)


_instance = None


def image_cache() -> ImageCache:
    """The application's cache (created on first use, owned by the QApplication)."""
    global _instance
    if _instance is None or sip.isdeleted(_instance) or _instance._closed:
        if _instance is not None and not sip.isdeleted(_instance):
            _instance.deleteLater()
        _instance = ImageCache(QApplication.instance())
    return _instance


def shutdown():
    """Called when the main window closes: no decode keeps running into the interpreter's exit."""
    if _instance is not None and not sip.isdeleted(_instance):
        _instance.shutdown()
