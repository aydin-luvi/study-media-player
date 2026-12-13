"""Picture links in notebooks (Markdown text): written so that they survive any folder name, and
read back in every form a notebook may hold.

A notebook stores a picture as ![alt](target). Markdown ends the target at the first space or
unbalanced parenthesis, so a plain path such as /Users/me/Library/Application Support/... (the
standard library folder on every Mac) or C:/Users/student name/... was not a picture at all: the
notebook showed the raw text, and Qt wrote it back split over two lines. Such paths are written
as file URLs now (file:///Users/me/Library/Application%20Support/...), which Qt displays and
writes back unchanged. Paths without such characters stay plain, as the player always wrote them.

Standard library only (library_location.py uses it before Qt or the database are loaded).
"""
import re
from urllib.parse import quote, unquote, urlsplit

# ![alt](target) or ![alt](<target>); the target never spans lines
IMAGE_LINK_RE = re.compile(r'!\[([^\]\n]*)\]\((<[^>\n]*>|[^)\n]+)\)')

# Characters that end or change a Markdown link target, or a URL's path (# ? %), or that Qt's
# Markdown writer may break a line at (whitespace)
_UNSAFE = re.compile(r'[\s()<>\[\]#?%\\`"\']|[\x00-\x1f\x7f]')
_WINDOWS_ABSOLUTE = re.compile(r'^[A-Za-z]:[\\/]')


def image_link_target(path: str) -> str:
    """The link target to write for the picture file `path` (absolute)."""
    windows = bool(_WINDOWS_ABSOLUTE.match(path)) or path.startswith("\\\\")
    plain = path.replace("\\", "/") if windows else path
    if not _UNSAFE.search(plain):
        return plain
    if plain.startswith("//"):                         # \\server\share\x.png
        host, _, rest = plain[2:].partition("/")
        return f"file://{host}/{quote(rest, safe='/')}"
    if windows:                                        # C:/Users/student name/x.png
        return "file:///" + quote(plain, safe="/:")
    if plain.startswith("/"):
        return "file://" + quote(plain, safe="/")
    return plain                                       # not absolute: the player never writes it


def image_link(path: str, alt: str = "Screenshot") -> str:
    """![alt](target) for the picture file `path`."""
    return f"![{alt}]({image_link_target(path)})"


def local_path(target: str) -> str:
    """The file path a stored link target names: a plain path as it is, <path> without its
    brackets, a file URL decoded (file:///C:/x -> C:/x; file://server/share/x -> //server/share/x,
    which database.picture_reference_allowed() refuses)."""
    t = (target or "").strip()
    if t.startswith("<") and t.endswith(">"):
        t = t[1:-1].strip()
    if t[:5].lower() != "file:":
        return t
    parts = urlsplit(t)
    path = unquote(parts.path)
    host = parts.netloc
    if host and host.lower() != "localhost":
        return f"//{host}{path}"
    if re.match(r"^/[A-Za-z]:[/\\]", path):
        path = path[1:]
    return path
