"""Notes drawer and workspace layout on a copy of the real library.

Before 2026-11-21 a note with several slides laid them out in one row, so the notes list in a
320-750 px drawer became wider than the drawer (652 px in a 318 px viewport for the 4-slide note
below): a horizontal scrollbar appeared, the note text was cut off and the Edit button was out
of view. These tests measure the real widgets: the list is exactly as wide as its viewport, Edit
sits on the left of every card, slides stay inside their card, cards do not overlap, and the
drawer's Saved Bookmarks list shows the note written last first.
"""
import os
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint

import database
from conftest import dispose, process_events

EDIT_MAX_X = 160   # the Edit button must start within this many pixels of the list's left edge


def _shot(widget, name):
    folder = os.environ.get("VERIFY_SHOT_DIR")
    if folder:
        widget.grab().save(str(Path(folder) / name), "PNG")


def _slide_count(note) -> int:
    return len([p for p in database.resolve_all_snapshot_paths(note["snapshot_path"] or "")
                if os.path.exists(p)])


def _note_with_most_slides():
    with database.get_connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM notes WHERE snapshot_path LIKE '%||%'")]
    return max(rows, key=_slide_count)


def _open_drawer(app, video_id, width, height=1000):
    from ui.notes_widget import NotesWidget
    from ui.styles import DARK_THEME
    drawer = NotesWidget()
    drawer.setStyleSheet(DARK_THEME)          # the theme MainWindow applies (button padding etc.)
    drawer.resize(width, height)
    drawer.show()
    drawer.set_video(video_id)
    process_events(app, 30)
    return drawer


def _cards(container):
    from ui.smart_notes_workspace import NoteCardWidget
    return sorted((c for c in container.findChildren(NoteCardWidget) if c.isVisible()), key=lambda c: c.y())


def _layout_problems(scroll, container) -> list[str]:
    from ui.smart_notes_workspace import SlideThumbnail
    vp = scroll.viewport()
    problems = []
    if container.width() > vp.width():
        problems.append(f"list {container.width()} px wider than its viewport {vp.width()} px")
    if scroll.horizontalScrollBar().isVisible():
        problems.append("horizontal scrollbar visible")
    prev_bottom = -1
    for card in _cards(container):
        nid = card.note["id"]
        x0 = card.edit_btn.mapTo(vp, QPoint(0, 0)).x()
        if x0 > EDIT_MAX_X or x0 + card.edit_btn.width() > vp.width():
            problems.append(f"note {nid}: Edit at x={x0}..{x0 + card.edit_btn.width()}")
        if card.mapTo(vp, QPoint(card.width(), 0)).x() > vp.width():
            problems.append(f"note {nid}: card reaches past the viewport")
        for thumb in card.findChildren(SlideThumbnail):
            if thumb.isVisible():
                corner = thumb.mapTo(card, QPoint(thumb.width(), thumb.height()))
                if corner.x() > card.width() or corner.y() > card.height():
                    problems.append(f"note {nid}: a slide reaches outside its card")
        if card.y() <= prev_bottom:
            problems.append(f"note {nid}: overlaps the card above")
        if card.height() < card.heightForWidth(card.width()):
            problems.append(f"note {nid}: {card.height()} px tall, needs {card.heightForWidth(card.width())}")
        prev_bottom = card.y() + card.height() - 1
    return problems


def _glyph_pixels(button) -> int:
    """Pixels clearly brighter than the dark card: 0 means the button's text is not drawn."""
    img = button.grab().toImage()
    return sum(1 for x in range(img.width()) for y in range(img.height())
               if img.pixelColor(x, y).lightness() > 90)


@pytest.mark.parametrize("width, columns", [(320, 2), (340, 2), (500, 3), (750, 4)])
def test_note_with_many_slides_never_widens_the_drawer(qapp, notes_library, width, columns):
    note = _note_with_most_slides()
    slides = _slide_count(note)
    assert slides >= 4
    drawer = _open_drawer(qapp, note["video_id"], width)
    try:
        problems = _layout_problems(drawer.notes_scroll, drawer.notes_container)
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == note["id"])
        cols, tile_w = card.snaps_layout.columns_and_tile_width(card.snaps_container.width())
        print(f"drawer {width} px: viewport {drawer.notes_scroll.viewport().width()}, list "
              f"{drawer.notes_container.width()}, note {note['id']} with {slides} slides -> "
              f"{cols} columns of {tile_w} px, card {card.width()}x{card.height()}, Edit at x="
              f"{card.edit_btn.mapTo(drawer.notes_scroll.viewport(), QPoint(0, 0)).x()}")
        assert problems == []
        assert cols == columns
        # the ✕ buttons are drawn (the theme's button padding used to leave no room for them)
        assert _glyph_pixels(card.del_btn) > 5 and _glyph_pixels(drawer.close_btn) > 5
        _shot(drawer, f"notes_drawer_{slides}_slides_{width}px.png")
    finally:
        dispose(qapp, drawer)


def test_adding_slides_and_resizing_keep_the_card_inside(qapp, notes_library):
    note = _note_with_most_slides()
    used = {os.path.basename(p) for p in database.resolve_all_snapshot_paths(note["snapshot_path"])}
    import config
    extra = sorted(p for p in config.SNAPSHOT_DIR.iterdir() if p.is_file() and p.name not in used)[:3]
    for p in extra:
        database.add_snapshot_to_note(note["id"], str(p))
    drawer = _open_drawer(qapp, note["video_id"], 340)
    try:
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == note["id"])
        assert _slide_count(card.note) == 7
        assert _layout_problems(drawer.notes_scroll, drawer.notes_container) == []
        for width in (750, 320, 420):            # dragging the splitter wider and narrower
            drawer.resize(width, 1000)
            process_events(qapp, 30)
            assert _layout_problems(drawer.notes_scroll, drawer.notes_container) == [], width
        _shot(drawer, "notes_drawer_7_slides_420px.png")
    finally:
        dispose(qapp, drawer)


def test_long_words_and_many_tags_do_not_widen_the_card(qapp, notes_library):
    note = _note_with_most_slides()
    url = "https://example.com/chart/" + "x" * 300
    tags = ", ".join(f"#tag{i}" for i in range(14))
    long_id = database.add_note(note["video_id"], 5000, f"Link:\n{url}\nend", tags=tags)
    drawer = _open_drawer(qapp, note["video_id"], 320)
    try:
        assert _layout_problems(drawer.notes_scroll, drawer.notes_container) == []
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == long_id)
        one_tag = card.tags_layout.itemAt(0).sizeHint().height()
        print(f"14 tags wrap to {card.tags_container.height()} px (one line: {one_tag} px)")
        assert card.tags_container.height() >= 2 * one_tag          # wrapped onto more lines
    finally:
        dispose(qapp, drawer)


def test_saved_bookmarks_show_the_newest_note_first(qapp, notes_library):
    with database.get_connection() as conn:
        vid = conn.execute("SELECT video_id FROM notes GROUP BY video_id "
                           "HAVING COUNT(DISTINCT created_at) >= 2 ORDER BY COUNT(*) DESC, video_id "
                           "LIMIT 1").fetchone()[0]
        expected = [r[0] for r in conn.execute(
            "SELECT id FROM notes WHERE video_id = ? ORDER BY created_at DESC, id DESC", (vid,))]
    drawer = _open_drawer(qapp, vid, 340)
    try:
        shown = [c.note["id"] for c in _cards(drawer.notes_container)]
        print(f"lesson {vid}: notes shown {shown}, label {drawer.notes_label.text()!r}")
        assert shown == expected and len(shown) >= 2
        assert "newest first" in drawer.notes_label.text()

        # A note written now at the very start of the video still comes first: the order is the
        # order of writing, not the position in the video
        drawer.set_current_time(1000)
        drawer.note_edit.setPlainText("written last, at 00:01")
        drawer._on_save_note()
        process_events(qapp, 30)
        cards = _cards(drawer.notes_container)
        assert cards[0].note["note_text"] == "written last, at 00:01"
        assert [c.note["id"] for c in cards[1:]] == expected
        assert drawer.notes_scroll.verticalScrollBar().value() == 0
        # exports keep the order of the video
        stamps = [n["timestamp_ms"] for n in database.get_notes(vid)]
        assert stamps == sorted(stamps)
        _shot(drawer, "notes_drawer_newest_first.png")
    finally:
        dispose(qapp, drawer)


def test_deleting_a_note_asks_first(qapp, notes_library, monkeypatch):
    import ui.smart_notes_workspace as snw
    note = _note_with_most_slides()
    asked = []
    answer = [False]
    monkeypatch.setattr(snw.DarkMessageBox, "confirm_danger",
                        classmethod(lambda cls, parent, title, text, action, *a: asked.append((text, action)) or answer[0]))
    drawer = _open_drawer(qapp, note["video_id"], 340)
    try:
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == note["id"])
        card.del_btn.click()
        process_events(qapp, 30)
        assert database.get_note_by_id(note["id"]) is not None          # Cancel keeps the note
        first_line = note["note_text"].strip().splitlines()[0]
        assert len(asked) == 1 and first_line[:40] in asked[0][0] and asked[0][1] == "Delete Note"
        assert "slide link" in asked[0][0]                               # the note has slides

        answer[0] = True
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == note["id"])
        card.del_btn.click()
        process_events(qapp, 30)
        assert database.get_note_by_id(note["id"]) is None
        assert note["id"] not in [c.note["id"] for c in _cards(drawer.notes_container)]
    finally:
        dispose(qapp, drawer)


def test_workspace_note_list_stays_within_its_viewport(qapp, notes_library):
    from ui.smart_notes_workspace import SmartNotesWorkspace
    from ui.styles import DARK_THEME
    note = _note_with_most_slides()
    ws = SmartNotesWorkspace()
    ws.setStyleSheet(DARK_THEME)
    ws.resize(900, 900)
    ws.show()
    ws.set_active_video(note["video_id"])          # course scope: every note of the course
    try:
        # the first screenful of cards appears at once, the rest is added between events
        first = len(_cards(ws.notes_container))
        process_events(qapp, 30)
        for _ in range(100):
            if not ws.card_list.building():
                break
            process_events(qapp, 20)
        print(f"cards right away: {first}, after the list finished building: {len(_cards(ws.notes_container))}")
        assert not ws.card_list.building() and first <= ws.card_list.FIRST_BATCH
        cards = _cards(ws.notes_container)
        print(f"workspace: {len(cards)} cards, viewport {ws.scroll_area.viewport().width()}, "
              f"list {ws.notes_container.width()}")
        assert len(cards) >= 30
        assert _layout_problems(ws.scroll_area, ws.notes_container) == []
        ws.resize(560, 900)
        process_events(qapp, 30)
        assert _layout_problems(ws.scroll_area, ws.notes_container) == []
        ws.scroll_area.ensureWidgetVisible(
            next(c for c in cards if c.note["id"] == note["id"]))
        process_events(qapp, 30)
        _shot(ws, "notes_workspace_560px.png")
    finally:
        dispose(qapp, ws)


def test_drawer_inside_the_main_window_at_its_default_width(qapp, notes_library):
    """The drawer as the user sees it: third column of the player page's splitter."""
    from ui.main_window import MainWindow
    note = _note_with_most_slides()
    win = MainWindow()
    win.resize(1600, 900)
    win.show()
    process_events(qapp, 50)
    try:
        win._toggle_notes()
        win.notes_widget.set_video(note["video_id"])
        process_events(qapp, 50)
        drawer = win.notes_widget
        print(f"main window 1600 px: splitter sizes {win.player_splitter.sizes()}, drawer {drawer.width()} px, "
              f"list {drawer.notes_container.width()} / viewport {drawer.notes_scroll.viewport().width()}")
        assert drawer.isVisible()
        assert _layout_problems(drawer.notes_scroll, drawer.notes_container) == []
        _shot(win, "main_window_notes_drawer.png")
    finally:
        dispose(qapp, win)


def test_a_slide_alone_is_a_note(qapp, notes_library, monkeypatch):
    """Audit (2026-12-07): Save did nothing when only a slide was staged, and clearing a note's
    text in Edit silently threw away every change (tags, slides). A slide alone is a note now;
    a note with neither text nor slide is refused with a message instead."""
    from PyQt6.QtGui import QImage
    import config
    from ui import smart_notes_workspace as snw
    from ui.custom_dialogs import DarkMessageBox
    told = []
    monkeypatch.setattr(DarkMessageBox, "information", classmethod(lambda cls, *a, **k: told.append(a[1:]) or 0))
    slide = config.SNAPSHOT_DIR / "slide_only.png"
    QImage(160, 90, QImage.Format.Format_RGB32).save(str(slide), "PNG")
    vid = database.get_videos(database.get_all_playlists()[0]["id"])[0]["id"]
    drawer = _open_drawer(qapp, vid, 400)
    try:
        before = {n["id"] for n in database.get_notes(vid)}
        drawer._on_save_note()                                  # empty form: nothing is saved
        assert {n["id"] for n in database.get_notes(vid)} == before
        drawer.set_staged_snapshot(str(slide))
        drawer._on_save_note()
        process_events(qapp, 30)
        new = [n for n in database.get_notes(vid) if n["id"] not in before]
        assert len(new) == 1 and new[0]["note_text"] == ""
        assert database.resolve_all_snapshot_paths(new[0]["snapshot_path"]) == [str(slide.resolve())]
        card = next(c for c in _cards(drawer.notes_container) if c.note["id"] == new[0]["id"])
        assert card.body_lbl.isHidden()

        # Edit: clearing the text keeps the slide; clearing both is refused, the dialog stays open
        dlg = snw.EditNoteDialog("some text", "#tag", note_id=new[0]["id"], snapshot_path=str(slide))
        dlg.text_edit.setPlainText("")
        dlg.accept()
        assert dlg.result() == dlg.DialogCode.Accepted and not told
        dlg = snw.EditNoteDialog("", "", note_id=new[0]["id"], snapshot_path=str(slide))
        dlg._remove_slide(dlg.snapshots[0])
        dlg.show()
        dlg.accept()
        assert dlg.isVisible() and dlg.result() != dlg.DialogCode.Accepted and "text or a slide" in told[0][1]
        dispose(qapp, dlg)

        # the card's Edit: text cleared, new tags and the slide kept are saved
        class Edited:
            def __init__(self, *a, **k):
                pass

            def exec(self):
                return snw.QDialog.DialogCode.Accepted

            def get_data(self):
                return "", "#kept", str(slide)

        written = database.add_note(vid, 5000, "text that will be cleared", snapshot_path=str(slide))
        card = snw.NoteCardWidget(database.get_note_by_id(written))
        monkeypatch.setattr(snw, "EditNoteDialog", Edited)
        card._on_edit_note()
        stored = database.get_note_by_id(written)
        assert stored["note_text"] == "" and "kept" in stored["tags"] and stored["snapshot_path"]
        assert card.body_lbl.isHidden()
        dispose(qapp, card)
    finally:
        dispose(qapp, drawer)
