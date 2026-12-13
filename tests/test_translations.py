"""The player in Turkish (i18n.py, translations/tr.json, tools/translations.py).

Every text the program wraps in tr() has a Turkish version with the same {placeholders}; no tr()
runs at import time; the language follows the setting, STUDY_PLAYER_LANGUAGE and the computer;
dates use the player's month names; and the main windows built in Turkish show no English text
that has a translation (a text shown without tr() would show up there)."""
import os
import re
import sys
from datetime import datetime

import pytest

from PyQt6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QMenu,
                             QPlainTextEdit, QTextEdit, QWidget)

import database
import i18n
from conftest import PROJECT_DIR, dispose, process_events

sys.path.insert(0, str(PROJECT_DIR / "tools"))
import translations  # noqa: E402


def test_every_text_has_a_turkish_version():
    r = translations.report("tr")
    print(len(r["texts"]), "texts")
    assert r["mistakes"] == [], r["mistakes"]
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        # Someone else's proposed change: they write their texts in English only (CONTRIBUTING.md).
        # The Turkish versions are added before it goes into main, whose own run checks them.
        pytest.skip("pull request: new texts need no Turkish version yet")
    assert r["missing"] == [], r["missing"][:20]
    assert r["unused"] == [], r["unused"][:20]
    table = translations.load("tr")
    same = [k for k, v in table.items() if v == k and re.search(r"[a-z]{4}", k)
            and "Study Media Player" not in k and not re.fullmatch(r"[\w ()*.;]+\(\*\.\w+\)", k)]
    assert same == ["Normal", "Normal (1×)"], same        # untranslated by mistake ("Normal" is Turkish too)


def test_the_checks_find_mistakes(tmp_path, monkeypatch):
    """The report really notices a tr() at import time, a text not written out and a wrong
    placeholder (on a planted module and table)."""
    (tmp_path / "planted.py").write_text(
        "from i18n import tr\nTITLE = tr('At import')\n"
        "def f(x):\n    return tr(f'{x} text'), tr('Hello {name}')\n", encoding="utf-8")
    monkeypatch.setattr(translations, "SOURCE_FOLDERS", (tmp_path,))
    monkeypatch.setattr(translations, "load", lambda lang: {"At import": "İçe aktarırken",
                                                           "Hello {name}": "Merhaba {isim}"})
    r = translations.report("tr")
    text = "\n".join(r["mistakes"])
    assert "runs at import time" in text and "placeholders differ" in text, text
    assert "Hello {name}" in r["texts"] and "At import" in r["texts"]


def test_language_choice(monkeypatch):
    monkeypatch.delenv(i18n.ENV_VARIABLE, raising=False)
    assert i18n.resolve("tr") == "tr" and i18n.resolve("en") == "en"
    assert i18n.resolve("") == i18n.system_language() == i18n.resolve("xx")
    monkeypatch.setenv(i18n.ENV_VARIABLE, "tr")
    assert i18n.resolve("en") == "tr"                     # the variable wins (screenshots, tests)
    monkeypatch.setenv(i18n.ENV_VARIABLE, "en")
    assert i18n.set_language("tr") == "en" and i18n.tr("Save Note") == "Save Note"
    monkeypatch.delenv(i18n.ENV_VARIABLE)
    assert i18n.set_language("tr") == "tr"
    assert i18n.tr("Delete Course") == "Kursu Sil"
    assert i18n.tr("A text nobody translated") == "A text nobody translated"
    assert i18n.tr_n("{n} lesson", "{n} lessons", 3).format(n=3) == "3 ders"
    assert i18n.format_date(datetime(2026, 12, 12, 9, 5), with_time=True) == "12 Ara 2026, 09:05"
    i18n.set_language("en")
    assert i18n.tr_n("{n} lesson", "{n} lessons", 1).format(n=1) == "1 lesson"
    assert i18n.tr_n("{n} lesson", "{n} lessons", 2).format(n=2) == "2 lessons"
    assert i18n.format_date(datetime(2026, 12, 12)) == "12 Dec 2026"


def test_a_missing_or_damaged_translation_file_gives_english(tmp_path, monkeypatch):
    monkeypatch.delenv(i18n.ENV_VARIABLE, raising=False)
    monkeypatch.setattr(i18n, "TRANSLATIONS_DIR", tmp_path)
    assert i18n.set_language("tr") == "tr" and i18n.tr("Delete Course") == "Delete Course"
    (tmp_path / "tr.json").write_text("{ not json", encoding="utf-8")
    i18n.set_language("tr")
    assert i18n.tr("Delete Course") == "Delete Course"


def _texts(widget: QWidget) -> set:
    """Every text a user can read in `widget` and its children, menus included."""
    found = set()

    def menu_texts(menu):
        for act in menu.actions():
            found.update(filter(None, (act.text(), act.toolTip() if act.toolTip() != act.text().replace("&", "") else "")))
            if act.menu():
                menu_texts(act.menu())

    for w in [widget] + widget.findChildren(QWidget):
        found.update(filter(None, (w.toolTip(), w.windowTitle() if w.isWindow() else "")))
        if isinstance(w, (QLabel, QAbstractButton)):
            found.add(w.text())
        if isinstance(w, QGroupBox):
            found.add(w.title())
        if isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)):
            found.add(w.placeholderText())
        if isinstance(w, QComboBox):
            found.update(w.itemText(i) for i in range(w.count()))
        if isinstance(w, QMenu):
            menu_texts(w)
        if isinstance(w, QAbstractButton) and getattr(w, "menu", None) and w.menu():
            menu_texts(w.menu())
    if hasattr(widget, "menuBar"):
        for act in widget.menuBar().actions():
            found.add(act.text())
            if act.menu():
                menu_texts(act.menu())
    return {t for t in found if t}


def test_turkish_windows_show_no_english_texts(qapp, sample_library, monkeypatch):
    """The main window and its dialogs, built in Turkish: no text that has a Turkish version is
    shown in English (one shown without tr() would be)."""
    monkeypatch.delenv(i18n.ENV_VARIABLE, raising=False)
    i18n.set_language("tr")
    english = {k for k, v in translations.load("tr").items() if v != k}
    from ui.course_manager_dialog import CourseManagerDialog
    from ui.help_dialogs import AboutDialog, ShortcutsDialog
    from ui.main_window import MainWindow
    from ui.settings_dialog import SettingsDialog
    w = MainWindow(resume_last_lesson=False)
    w.resize(1440, 900)
    w.show()
    process_events(qapp, 300)
    shown = {}
    try:
        lessons = database.get_videos(70)                  # the sample library's big course
        if lessons:
            w._play_video(lessons[0], resume=False)
            process_events(qapp, 800)
        w._toggle_notes()
        process_events(qapp, 200)
        shown["main window + notes drawer"] = _texts(w)
        w._switch_to_notes_workspace()
        process_events(qapp, 400)
        shown["notes hub"] = _texts(w)
        w._switch_to_grid_view()
        process_events(qapp, 400)
        shown["course grid"] = _texts(w)
        w.subtitles.fill_menu(w.subtitles_menu, w)
        shown["subtitles menu"] = _texts(w.subtitles_menu)
        for name, make in (("settings", lambda: SettingsDialog(w)),
                           ("course library", lambda: CourseManagerDialog(w, active_playlist_id=w.course_combo.currentData())),
                           ("shortcuts", lambda: ShortcutsDialog(w)), ("about", lambda: AboutDialog(w))):
            dlg = make()
            dlg.show()
            process_events(qapp, 100)
            shown[name] = _texts(dlg)
            dispose(qapp, dlg)
    finally:
        dispose(qapp, w)                 # closing the window shuts LibVLC down (time-boxed)
        i18n.set_language("en")
    untranslated = {name: sorted(t for t in texts if t in english) for name, texts in shown.items()}
    print({name: len(texts) for name, texts in shown.items()})
    assert not any(untranslated.values()), untranslated
    assert "⚙️ Ayarlar" in shown["main window + notes drawer"]
    assert "🌐 Dil" in shown["settings"]


def test_settings_language_is_saved_and_offers_a_restart(qapp, monkeypatch):
    """Settings > Language: the choice is saved; a different language than the one shown asks
    to start again (the windows are built in one language); the same one asks nothing."""
    monkeypatch.delenv(i18n.ENV_VARIABLE, raising=False)
    from ui.custom_dialogs import DarkMessageBox
    from ui.settings_dialog import SettingsDialog
    database.initialize()
    asked, restarted = [], []
    monkeypatch.setattr(DarkMessageBox, "question", classmethod(
        lambda cls, parent, title, text, *a: asked.append(text) or DarkMessageBox.StandardButton.Yes))
    monkeypatch.setattr(SettingsDialog, "_restart_application", lambda self: restarted.append(True))
    dlg = SettingsDialog()
    try:
        codes = [dlg.language_combo.itemData(i) for i in range(dlg.language_combo.count())]
        assert codes == ["", "en", "tr"]
        assert dlg.language_combo.itemText(2) == "Türkçe" and dlg.language_combo.itemText(1) == "English"
        assert dlg.language_combo.currentData() == ""            # automatic until chosen
        dlg.language_combo.setCurrentIndex(2)
        dlg._save_settings()
    finally:
        dispose(qapp, dlg)
    assert database.get_setting(i18n.SETTING) == "tr"
    assert len(asked) == 1 and restarted == [True]
    dlg = SettingsDialog()
    try:
        assert dlg.language_combo.currentData() == "tr"
        dlg._save_settings()                                     # unchanged: no question
    finally:
        dispose(qapp, dlg)
    assert len(asked) == 1
