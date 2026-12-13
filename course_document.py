"""A course's notes as an OpenDocument text file (.odt), the standard format word processors open.

The document has real headings (course → lessons, Heading 1 / Heading 2) so the office app's
navigator, outline and "Insert table of contents" work, each lesson note with its time, tags
and text, and every slide embedded as the original image file (no re-encoding). The ODF package is
written directly (no extra dependency); all text is escaped and only image files resolved by
database.resolve_snapshot_path() are embedded.
"""
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import database
from config import format_time
from i18n import tr, tr_n

SLIDE_MAX_WIDTH_CM = 16.0        # A4 (21 cm) minus 2 cm margins leaves 17 cm of text width
SLIDE_MAX_HEIGHT_CM = 22.0
SCREEN_DPI = 96.0                # a slide is never shown larger than its pixels at 96 dpi

_IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
                ".bmp": "image/bmp", ".webp": "image/webp"}
_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_MD_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_MD_STRONG = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_EMPH = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")

NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" '
    'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
    'office:version="1.3"'
)

STYLES_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles {NS}>
 <office:font-face-decls>
  <style:font-face style:name="Arial" svg:font-family="Arial" style:font-family-generic="swiss" style:font-pitch="variable"/>
 </office:font-face-decls>
 <office:styles>
  <style:default-style style:family="paragraph">
   <style:text-properties style:font-name="Arial" fo:font-size="11pt" fo:color="#202124"/>
  </style:default-style>
  <style:style style:name="Standard" style:family="paragraph" style:class="text">
   <style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0.18cm" fo:line-height="118%"/>
  </style:style>
  <style:style style:name="Heading" style:family="paragraph" style:parent-style-name="Standard" style:next-style-name="Standard" style:class="text">
   <style:paragraph-properties fo:margin-top="0.5cm" fo:margin-bottom="0.2cm" fo:keep-with-next="always"/>
   <style:text-properties fo:font-weight="bold"/>
  </style:style>
  <style:style style:name="Heading_20_1" style:display-name="Heading 1" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="1" style:class="text">
   <style:paragraph-properties fo:margin-top="0cm" fo:margin-bottom="0.15cm"/>
   <style:text-properties fo:font-size="24pt" fo:color="#111111"/>
  </style:style>
  <style:style style:name="Heading_20_2" style:display-name="Heading 2" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="2" style:class="text">
   <style:paragraph-properties fo:margin-top="0.8cm" fo:padding-bottom="0.08cm" fo:border-bottom="0.5pt solid #D0D0D0"/>
   <style:text-properties fo:font-size="15pt" fo:color="#A31515"/>
  </style:style>
  <style:style style:name="Heading_20_3" style:display-name="Heading 3" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="3" style:class="text">
   <style:text-properties fo:font-size="13pt" fo:color="#222222"/>
  </style:style>
  <style:style style:name="Heading_20_4" style:display-name="Heading 4" style:family="paragraph" style:parent-style-name="Heading" style:default-outline-level="4" style:class="text">
   <style:text-properties fo:font-size="11.5pt" fo:color="#222222"/>
  </style:style>
  <style:style style:name="Subtitle" style:family="paragraph" style:parent-style-name="Standard" style:class="chapter">
   <style:text-properties fo:font-size="10pt" fo:color="#666666"/>
  </style:style>
  <style:style style:name="Lesson_20_Info" style:display-name="Lesson Info" style:family="paragraph" style:parent-style-name="Standard">
   <style:paragraph-properties fo:margin-bottom="0.3cm" fo:keep-with-next="always"/>
   <style:text-properties fo:font-size="9.5pt" fo:color="#666666"/>
  </style:style>
  <style:style style:name="Note_20_Time" style:display-name="Note Time" style:family="paragraph" style:parent-style-name="Standard">
   <style:paragraph-properties fo:margin-top="0.35cm" fo:margin-bottom="0.1cm" fo:keep-with-next="always"/>
  </style:style>
  <style:style style:name="Note_20_Text" style:display-name="Note Text" style:family="paragraph" style:parent-style-name="Standard">
   <style:paragraph-properties fo:margin-left="0.5cm"/>
  </style:style>
  <style:style style:name="Note_20_Bullet" style:display-name="Note Bullet" style:family="paragraph" style:parent-style-name="Standard">
   <style:paragraph-properties fo:margin-left="1.0cm" fo:text-indent="-0.45cm" fo:margin-bottom="0.1cm"/>
  </style:style>
  <style:style style:name="Slide" style:family="paragraph" style:parent-style-name="Standard">
   <style:paragraph-properties fo:text-align="center" fo:margin-top="0.15cm" fo:margin-bottom="0.3cm"/>
  </style:style>
  <style:style style:name="Time" style:family="text">
   <style:text-properties fo:font-weight="bold" fo:color="#A31515"/>
  </style:style>
  <style:style style:name="Tags" style:family="text">
   <style:text-properties fo:color="#5F6B7A" fo:font-size="9.5pt"/>
  </style:style>
  <style:style style:name="Strong_20_Emphasis" style:display-name="Strong Emphasis" style:family="text">
   <style:text-properties fo:font-weight="bold"/>
  </style:style>
  <style:style style:name="Emphasis" style:family="text">
   <style:text-properties fo:font-style="italic"/>
  </style:style>
 </office:styles>
 <office:automatic-styles>
  <style:page-layout style:name="pm1">
   <style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" style:print-orientation="portrait"
     fo:margin-top="2cm" fo:margin-bottom="2cm" fo:margin-left="2cm" fo:margin-right="2cm"/>
  </style:page-layout>
 </office:automatic-styles>
 <office:master-styles>
  <style:master-page style:name="Standard" style:page-layout-name="pm1"/>
 </office:master-styles>
</office:document-styles>
"""


def _clean(text) -> str:
    return _INVALID_XML.sub("", str(text or ""))


def _span_text(text: str) -> str:
    """Escapes text for ODF, keeping runs of spaces and tabs (ODF collapses them otherwise)."""
    out = []
    for part in re.split(r"(\t| {2,})", _clean(text)):
        if part == "\t":
            out.append("<text:tab/>")
        elif part.startswith("  ") and part.strip() == "":
            out.append(f' <text:s text:c="{len(part) - 1}"/>')
        else:
            out.append(escape(part))
    return "".join(out)


def _markdown_spans(text: str) -> str:
    """**bold** and *italic* of the notebook editor's Markdown; everything else stays literal."""
    def styled(s: str) -> str:
        pieces, last = [], 0
        for m in _MD_EMPH.finditer(s):
            pieces.append(_span_text(_MD_ESCAPE.sub(r"\1", s[last:m.start()])))
            inner = _span_text(_MD_ESCAPE.sub(r"\1", m.group(1)))
            pieces.append(f'<text:span text:style-name="Emphasis">{inner}</text:span>')
            last = m.end()
        pieces.append(_span_text(_MD_ESCAPE.sub(r"\1", s[last:])))
        return "".join(pieces)

    pieces, last = [], 0
    for m in _MD_STRONG.finditer(text):
        pieces.append(styled(text[last:m.start()]))
        pieces.append(f'<text:span text:style-name="Strong_20_Emphasis">{styled(m.group(1) or m.group(2))}</text:span>')
        last = m.end()
    pieces.append(styled(text[last:]))
    return "".join(pieces)


class _Document:
    def __init__(self):
        self.body = []
        self.images = {}          # resolved path -> (name inside the package, media type)
        self.slides_shown = 0
        self.slides_missing = 0

    def heading(self, level: int, text: str):
        level = max(1, min(4, level))
        self.body.append(f'<text:h text:style-name="Heading_20_{level}" text:outline-level="{level}">'
                         f'{_span_text(text)}</text:h>')

    def para(self, style: str, inner_xml: str):
        self.body.append(f'<text:p text:style-name="{style}">{inner_xml}</text:p>')

    def text_block(self, text: str, markdown: bool):
        """Lines become paragraphs; "- " lines become bullets; in Markdown also headings and images."""
        for line in _clean(text).replace("\r\n", "\n").split("\n"):
            if not line.strip():
                continue
            if markdown:
                m = _HEADING.match(line)
                if m:
                    self.heading(min(4, 2 + len(m.group(1))), _MD_ESCAPE.sub(r"\1", m.group(2)))
                    continue
                last = 0
                for img in database._MD_IMAGE_RE.finditer(line):
                    self._text_line(line[last:img.start()], markdown)
                    self.slide(img.group(2).strip())
                    last = img.end()
                line = line[last:]
                if not line.strip():
                    continue
            self._text_line(line, markdown)

    def _text_line(self, line: str, markdown: bool):
        if not line.strip():
            return
        if markdown:
            line = re.sub(r"^\s*\\([-*+])", r"\1", line)      # the editor writes "\- " for a literal dash
        render = _markdown_spans if markdown else _span_text
        m = _BULLET.match(line)
        if m:
            self.para("Note_20_Bullet", f"•<text:tab/>{render(m.group(1).strip())}")
        else:
            self.para("Note_20_Text", render(line.strip()))

    def slide(self, stored_path: str):
        path = database.resolve_snapshot_path(stored_path)
        size = _image_size(path) if path else None
        if not path or not size or os.path.getsize(path) > database.MAX_EMBED_IMAGE_BYTES:
            self.slides_missing += 1
            return
        if path not in self.images:
            suffix = Path(path).suffix.lower()
            self.images[path] = (f"Pictures/slide{len(self.images) + 1:04d}{suffix}", _IMAGE_TYPES.get(suffix, "image/png"))
        name = self.images[path][0]
        w_px, h_px = size
        w_cm = min(SLIDE_MAX_WIDTH_CM, w_px / SCREEN_DPI * 2.54)
        h_cm = w_cm * h_px / w_px
        if h_cm > SLIDE_MAX_HEIGHT_CM:
            w_cm, h_cm = w_cm * SLIDE_MAX_HEIGHT_CM / h_cm, SLIDE_MAX_HEIGHT_CM
        self.slides_shown += 1
        self.para("Slide",
                  f'<draw:frame draw:name="Slide {self.slides_shown}" text:anchor-type="as-char" '
                  f'svg:width="{w_cm:.2f}cm" svg:height="{h_cm:.2f}cm" draw:z-index="0">'
                  f'<draw:image xlink:href={quoteattr(name)} xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/>'
                  f'</draw:frame>')


def _image_size(path: str):
    from PyQt6.QtGui import QImageReader
    reader = QImageReader(path)
    size = reader.size()
    if not reader.canRead() or size.width() <= 0 or size.height() <= 0:
        return None
    return size.width(), size.height()


def _count(n: int, word: str) -> str:
    """"1 lesson" / "3 notes" in the player's language (word: "lesson" or "note")."""
    if word == "lesson":
        return tr_n("{n} lesson", "{n} lessons", n).format(n=n)
    return tr_n("{n} note", "{n} notes", n).format(n=n)


def _lesson_heading(index: int, title: str) -> str:
    """'Lesson 19: Power of Three Box' - a title that starts with its own number ("19-Power of
    Three Box") does not repeat it."""
    m = re.match(rf"0*{index}(?!\d)\s*[-.):_]?\s*(?=\S)", title or "")
    return tr("Lesson {n}: {title}").format(n=index, title=title[m.end():] if m else title)


def _lesson_info(v: dict, n_notes: int) -> str:
    parts = []
    if (v.get("duration_ms") or 0) > 0:
        parts.append(tr("Duration {time}").format(time=format_time(v['duration_ms'])))
    if v.get("is_completed"):
        parts.append(tr("Completed"))
    elif (v.get("progress_pct") or 0) >= 1:
        parts.append(tr("Watched {pct:.0f} %").format(pct=v['progress_pct']))
    else:
        parts.append(tr("Not watched yet"))
    parts.append(_count(n_notes, "note"))
    return "  ·  ".join(parts)


def export_course_document(playlist_id: int, target_file: str) -> dict:
    """Writes the course's notebook and lesson notes (with slides) to `target_file` (.odt).

    Returns {"path", "lessons", "notes", "slides", "slides_missing", "notebook", "extra_notebooks"}; the file is
    written next to the target first and renamed, so a failed export never leaves half a file.
    """
    playlist = database.get_playlist(playlist_id)
    if not playlist:
        raise ValueError(tr("This course no longer exists."))
    videos = database.get_videos(playlist_id)
    notes_by_video = {}
    for n in database.get_course_notes(playlist_id):
        notes_by_video.setdefault(n["video_id"], []).append(n)
    notebook = database.get_course_notebook(playlist_id) or ""

    doc = _Document()
    title = playlist["title"]
    doc.heading(1, title)
    n_notes = sum(len(v) for v in notes_by_video.values())
    lessons_with_notes = sum(1 for v in videos if notes_by_video.get(v["id"]))
    completed = sum(1 for v in videos if v.get("is_completed"))
    doc.para("Subtitle", _span_text(
        tr("Study notes exported from Study Media Player on {date}").format(date=f"{datetime.now():%Y-%m-%d}")
        + "  ·  " + tr("{lessons}, {completed} completed").format(lessons=_count(len(videos), 'lesson'),
                                                                 completed=completed)
        + "  ·  " + tr("{notes} in {lessons}").format(notes=_count(n_notes, 'note'),
                                                       lessons=_count(lessons_with_notes, 'lesson'))))

    # notebooks are read as the editor reads them (database.localize_notebook_markdown): picture
    # links of a moved library, or with a space in their folder, are pictures there too
    if notebook.strip():
        doc.heading(2, tr("Course notebook"))
        doc.text_block(database.localize_notebook_markdown(notebook), markdown=True)
    extra_books = database.extra_notebooks_with_text(playlist_id)
    for book in extra_books:
        doc.heading(2, tr("Notebook: {title}").format(title=book["title"]))
        doc.text_block(database.localize_notebook_markdown(book["note_text"]), markdown=True)

    for index, v in enumerate(videos, 1):
        lesson_notes = notes_by_video.get(v["id"])
        if not lesson_notes:
            continue
        doc.heading(2, _lesson_heading(index, v["title"]))
        doc.para("Lesson_20_Info", _span_text(_lesson_info(v, len(lesson_notes))))
        for n in sorted(lesson_notes, key=lambda n: (n["timestamp_ms"], n["id"])):
            tags = "  ".join("#" + t for t in database._tags_list(n.get("tags")))
            head = f'<text:span text:style-name="Time">{escape(format_time(n["timestamp_ms"]))}</text:span>'
            if tags:
                head += f'<text:tab/><text:span text:style-name="Tags">{_span_text(tags)}</text:span>'
            doc.para("Note_20_Time", head)
            doc.text_block(n.get("note_text") or "", markdown=False)
            raw = (n.get("snapshot_path") or "").replace("\n", "||")
            for stored in dict.fromkeys(p.strip() for p in raw.split("||") if p.strip()):
                doc.slide(stored)

    content = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NS}>'
               "<office:automatic-styles/><office:body><office:text>"
               + "".join(doc.body) + "</office:text></office:body></office:document-content>")
    meta = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-meta {NS}><office:meta>'
            f"<meta:generator>Study Media Player</meta:generator>"
            f"<dc:title>{_span_text(title)}</dc:title>"
            f"<meta:creation-date>{datetime.now():%Y-%m-%dT%H:%M:%S}</meta:creation-date>"
            "</office:meta></office:document-meta>")
    manifest = ['<?xml version="1.0" encoding="UTF-8"?>',
                '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">',
                ' <manifest:file-entry manifest:full-path="/" manifest:version="1.3" '
                'manifest:media-type="application/vnd.oasis.opendocument.text"/>']
    for part in ("content.xml", "styles.xml", "meta.xml"):
        manifest.append(f' <manifest:file-entry manifest:full-path="{part}" manifest:media-type="text/xml"/>')
    for name, media_type in doc.images.values():
        manifest.append(f" <manifest:file-entry manifest:full-path={quoteattr(name)} manifest:media-type={quoteattr(media_type)}/>")
    manifest.append("</manifest:manifest>")

    target = Path(target_file)
    if target.suffix.lower() != ".odt":
        target = target.with_name(target.name + ".odt")
    partial = target.with_name(target.name + ".partial")
    try:
        with zipfile.ZipFile(partial, "w") as z:
            # The mimetype must come first and uncompressed (ODF packaging rules)
            z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text",
                       compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/manifest.xml", "\n".join(manifest), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("content.xml", content, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("styles.xml", STYLES_XML, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("meta.xml", meta, compress_type=zipfile.ZIP_DEFLATED)
            for path, (name, _type) in doc.images.items():
                z.write(path, name, compress_type=zipfile.ZIP_STORED)   # JPEG/PNG are compressed already
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return {"path": str(target), "lessons": lessons_with_notes, "notes": n_notes,
            "slides": len(doc.images), "slides_missing": doc.slides_missing, "notebook": bool(notebook.strip()),
            "extra_notebooks": len(extra_books)}
