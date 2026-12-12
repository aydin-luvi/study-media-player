"""The player's own texts in the user's language: English or Turkish.

Texts are written in English in the code and wrapped where they are shown:

    tr("Save Note")                                     a text
    tr("Delete “{title}”?").format(title=title)         names and numbers go in as {placeholders}
    tr_n("{n} lesson", "{n} lessons", n).format(n=n)    a text that depends on a count
    tr_later("Small")                                   only marks a text kept in a list; tr() it
                                                        where it is shown

(Not the usual gettext name "_": the code uses "_" for values it ignores, and such a local "_"
would hide the function.)

The Turkish texts are in translations/tr.json, keyed by the English text. tools/translations.py
lists texts without a Turkish version; tests/test_translations.py fails on one, on different
{placeholders}, and on a tr() that runs at import time.

The language is chosen before the first window is built: STUDY_PLAYER_LANGUAGE, else the
"ui_language" setting ("" = the computer's language), else the computer's language. A change in
Settings applies after a restart: windows are built with the texts of one language, never
relabelled while open. tr() is only called when a text is shown, so tests can build windows in
either language.

Standard library only at import time (Qt is imported inside the functions that need it).
"""
import json
import os
from datetime import datetime
from pathlib import Path

SETTING = "ui_language"
ENV_VARIABLE = "STUDY_PLAYER_LANGUAGE"
# The choices in Settings; each language is named in itself (a user who cannot read the current
# language still finds their own)
LANGUAGES = (("", "Automatic"), ("en", "English"), ("tr", "Türkçe"))
SUPPORTED = tuple(code for code, _ in LANGUAGES if code)     # a new language: a line above + its .json
TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"

_language = "en"
_table = {}
_qt_translators = []        # kept alive while installed (Qt does not own them)

_MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "tr": ("Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"),
}


def system_language() -> str:
    """The computer's language if the player has it, else English. Reads the user's first
    preferred language from Qt (Windows, macOS and Linux settings), the environment as a
    fallback before Qt is loaded."""
    tags = []
    try:
        from PyQt6.QtCore import QLocale
        tags = list(QLocale.system().uiLanguages())
    except ImportError:
        pass
    if not tags:
        for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
            if os.environ.get(var):
                tags = [os.environ[var].split(":")[0]]
                break
    first = (tags[0] if tags else "").replace("_", "-").lower().split("-")[0]
    return first if first in SUPPORTED else "en"


def resolve(choice: str = "") -> str:
    """The language to use for a setting value ("" = automatic)."""
    forced = (os.environ.get(ENV_VARIABLE) or "").strip().lower()
    if forced in SUPPORTED:
        return forced
    choice = (choice or "").strip().lower()
    return choice if choice in SUPPORTED else system_language()


def load_table(code: str) -> dict:
    """The translations of a language (English: none). A missing or damaged file gives English
    texts, never a failure."""
    if code == "en":
        return {}
    try:
        with open(TRANSLATIONS_DIR / f"{code}.json", encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str) and v}
    except (OSError, ValueError):
        return {}


def set_language(choice: str = "") -> str:
    """Chooses the language for the texts shown from now on; returns it ("en" or "tr")."""
    global _language, _table
    code = resolve(choice)
    _table = load_table(code)
    _language = code
    return code


def language() -> str:
    return _language


def tr(text: str) -> str:
    """`text` in the current language (the English text when there is no translation)."""
    return _table.get(text, text) if _table else text


def tr_n(singular: str, plural: str, n: int) -> str:
    """The text for a count. Turkish has one form after a number ("3 ders"): its translation is
    stored under the singular text."""
    if not _table:
        return singular if n == 1 else plural
    return _table.get(singular) or _table.get(plural) or (singular if n == 1 else plural)


def tr_later(text: str) -> str:
    """Marks a text for translation without translating it (it is translated where shown)."""
    return text


def format_date(when: datetime, with_time: bool = False) -> str:
    """"12 Dec 2026" / "12 Ara 2026" (", 14:05" with the time): month names of the player's
    language, not of the computer's (strftime's %b), so a Turkish window never shows "Dec"."""
    month = _MONTHS.get(_language, _MONTHS["en"])[when.month - 1]
    text = f"{when.day:02d} {month} {when.year}"
    return f"{text}, {when.hour:02d}:{when.minute:02d}" if with_time else text


def install_qt_translations(app) -> bool:
    """Qt's own texts (buttons of file dialogs, the right-click menu of text fields) in the
    player's language, when this Qt installation has them. True when installed."""
    from PyQt6.QtCore import QLibraryInfo, QTranslator
    for old in _qt_translators:
        app.removeTranslator(old)
    _qt_translators.clear()
    if _language == "en":
        return False
    folders = [QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)]
    try:
        import PyQt6
        folders.append(str(Path(PyQt6.__file__).parent / "Qt6" / "translations"))
    except (ImportError, TypeError):
        pass
    for folder in folders:
        translator = QTranslator()
        if folder and translator.load(f"qtbase_{_language}", folder):
            app.installTranslator(translator)
            _qt_translators.append(translator)
            return True
    return False
