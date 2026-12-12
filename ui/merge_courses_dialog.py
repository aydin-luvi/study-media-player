"""Merge one course into another (Course Manager → 🔀 Merge Into…).

For a course that holds some lessons of a bigger course: its notes and watch progress go to the
bigger course's copies of those lessons (database.merge_courses). The dialog shows what will
happen before anything is written; course titles are user data and shown as plain text.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

import database
from ui.custom_dialogs import DarkMessageBox, apply_dark_title_bar
from i18n import tr, tr_n


def describe_merge(plan: dict, remove_source: bool) -> list[str]:
    """The preview: one sentence per kind of data (lessons, notes, progress, notebook, course).
    Whole sentences are translated (tr / tr_n), never pieced together from parts."""
    src, tgt = plan['source_title'], plan['target_title']
    total, matched = plan["lessons"], plan["matched"]
    lines = []
    if total == 0:
        lines.append(tr("“{src}” has no lessons.").format(src=src))
    elif matched == total:
        lines.append(tr_n("The {n} lesson of “{src}” is in “{tgt}”.",
                          "All {n} lessons of “{src}” are in “{tgt}”.", total).format(n=total, src=src, tgt=tgt))
    else:
        lines.append(tr_n("{matched} of the {n} lesson of “{src}” are in “{tgt}”.",
                          "{matched} of the {n} lessons of “{src}” are in “{tgt}”.", total).format(
                              matched=matched, n=total, src=src, tgt=tgt))
    if plan.get("listed_twice"):
        lines.append(tr_n("“{src}” lists {n} video more than once; their notes and progress are combined.",
                          "“{src}” lists {n} videos more than once; their notes and progress are combined.",
                          plan['listed_twice']).format(src=src, n=plan['listed_twice']))
    if plan["added"]:
        lines.append(tr_n("{n} lesson not in “{tgt}”: added at its end.",
                          "{n} lessons not in “{tgt}”: added at its end.", plan['added']).format(
                              n=plan['added'], tgt=tgt))
        if plan["ambiguous"]:
            lines.append(tr("{n} of them because “{tgt}” has that file name more than once.").format(
                n=plan['ambiguous'], tgt=tgt))
        if plan["notes_with_added_lessons"]:
            lines.append(tr_n("Their {n} note comes with them.", "Their {n} notes come with them.",
                              plan['notes_with_added_lessons']).format(n=plan['notes_with_added_lessons']))

    moved, dup = plan["notes_moved"], plan["notes_duplicate"]
    if moved or dup:
        if not moved:
            text = tr("Notes: none to add")
        elif remove_source:
            text = tr_n("Notes: {n} moves to the matching lessons", "Notes: {n} move to the matching lessons",
                        moved).format(n=moved)
        else:
            text = tr_n("Notes: {n} is copied to the matching lessons", "Notes: {n} are copied to the matching lessons",
                        moved).format(n=moved)
        if dup:
            text += tr_n("; {n} is already there and not duplicated", "; {n} are already there and not duplicated",
                         dup).format(n=dup)
        lines.append(text + ".")
    elif not plan["notes_with_added_lessons"]:
        lines.append(tr("Notes: “{src}” has none.").format(src=src))

    if plan["progress_forward"]:
        lines.append(tr_n("Progress: {n} lesson moves forward in “{tgt}”. Progress is never lowered.",
                          "Progress: {n} lessons move forward in “{tgt}”. Progress is never lowered.",
                          plan["progress_forward"]).format(n=plan["progress_forward"], tgt=tgt))
    elif matched:
        lines.append(tr("Progress: “{tgt}” is already as far or further on every shared lesson.").format(tgt=tgt))

    if plan["notebook"]:
        lines.append(tr("Course notebook: added at the end of the notebook of “{tgt}”, under its own heading.").format(tgt=tgt))
    if plan.get("extra_notebooks"):
        lines.append(tr("Other notebooks: {n} become notebooks of “{tgt}”.").format(n=plan['extra_notebooks'], tgt=tgt))
    lines.append((tr("“{src}” is then removed.") if remove_source else tr("“{src}” stays as it is.")).format(src=src))
    return lines


def merge_summary(res: dict) -> str:
    """Message shown after a merge."""
    src, tgt = res['source_title'], res['target_title']
    lines = [tr("“{src}” was merged into “{tgt}”.").format(src=src, tgt=tgt), ""]
    notes = (tr("• Notes moved: {n}") if res["removed_source"] else tr("• Notes copied: {n}")).format(n=res['notes_moved'])
    if res["notes_duplicate"]:
        notes += " " + tr("({n} already there)").format(n=res['notes_duplicate'])
    lines.append(notes)
    lines.append(tr("• Lessons whose progress moved forward: {n}").format(n=res['progress_forward']))
    if res["added"]:
        added = tr("• Lessons added at the end: {n}").format(n=res['added'])
        if res["notes_with_added_lessons"]:
            added += " " + tr("(with {n} notes)").format(n=res['notes_with_added_lessons'])
        lines.append(added)
    if res["notebook"]:
        lines.append(tr("• Course notebook: appended"))
    if res.get("extra_notebooks"):
        lines.append(tr("• Other notebooks: {n} added").format(n=res['extra_notebooks']))
    lines.append((tr("• “{src}” removed") if res["removed_source"] else tr("• “{src}” kept as it was")).format(src=src))
    lines += ["", tr("Safety backup taken before the merge (Settings → Data Safety → Restore Backup… undoes it).")]
    return "\n".join(lines)


class MergeCoursesDialog(QDialog):
    """`exec()` returns Accepted after a successful merge; the outcome is in `result_info`."""

    def __init__(self, parent, source_id: int):
        super().__init__(parent)
        self.source_id = source_id
        self.result_info = None
        source = database.get_playlist(source_id)
        self.source_title = source["title"] if source else "?"
        self.setWindowTitle(tr("Merge Courses"))
        self.setMinimumWidth(640)
        apply_dark_title_bar(self)
        self.setStyleSheet("""
            QDialog { background-color: #0F0F0F; color: #FFFFFF; }
            QLabel { color: #DDDDDD; font-size: 13px; }
            QLabel#titleLabel { color: #FFFFFF; font-size: 18px; font-weight: bold; }
            QLabel#hintLabel { color: #999999; font-size: 12px; }
            QFrame#previewFrame { background-color: #181818; border: 1px solid #2E2E2E; border-radius: 8px; }
            QLabel#previewLabel { color: #E6E6E6; font-size: 13px; }
            QCheckBox { color: #FFFFFF; font-size: 13px; spacing: 10px; }
            QCheckBox::indicator { width: 18px; height: 18px; border-radius: 4px;
                                   border: 1px solid #666666; background-color: #2A2A2A; }
            QCheckBox::indicator:checked { background-color: #E50914; border: 1px solid #E50914; }
            QPushButton { background-color: #272727; color: #F1F1F1; border: 1px solid #383838;
                          border-radius: 6px; padding: 7px 18px; font-weight: 500; }
            QPushButton:hover { background-color: #383838; color: #FFFFFF; }
            QPushButton#primaryButton { background-color: #CC0000; color: #FFFFFF; border: none; font-weight: bold; }
            QPushButton#primaryButton:hover { background-color: #FF0000; }
            QPushButton#primaryButton:disabled { background-color: #4A2020; color: #999999; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        title = self._label(tr("🔀 Merge “{title}” into another course").format(title=self.source_title), "titleLabel")
        layout.addWidget(title)
        layout.addWidget(self._label(
            tr("For a course that holds lessons of a bigger course: its notes and watch progress go to "
               "the bigger course's copies of those lessons."), "hintLabel"))

        row = QHBoxLayout()
        row.addWidget(self._label(tr("Into:")))
        self.target_combo = QComboBox()
        for c in database.merge_candidates(source_id):
            self.target_combo.addItem(tr_n("{title}   ({n} lesson in common)", "{title}   ({n} lessons in common)",
                                           c['shared']).format(title=c['title'], n=c['shared']), c["id"])
        row.addWidget(self.target_combo, stretch=1)
        layout.addLayout(row)

        frame = QFrame()
        frame.setObjectName("previewFrame")
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(14, 12, 14, 12)
        self.preview_label = self._label("", "previewLabel")
        frame_layout.addWidget(self.preview_label)
        layout.addWidget(frame)

        self.remove_cb = QCheckBox(tr("Remove “{source_title}” after merging").format(
                                       source_title=self.source_title))
        self.remove_cb.setChecked(True)
        layout.addWidget(self.remove_cb)
        self.remove_hint = self._label("", "hintLabel")
        self.remove_hint.setContentsMargins(28, 0, 0, 0)
        layout.addWidget(self.remove_hint)

        layout.addWidget(self._label(
            tr("A safety backup of your library is taken first: Settings → Data Safety → Restore Backup… "
               "undoes the merge."), "hintLabel"))

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.merge_btn = QPushButton(tr("🔀 Merge"))
        self.merge_btn.setObjectName("primaryButton")
        self.merge_btn.clicked.connect(self._merge)
        buttons.addWidget(self.merge_btn)
        layout.addLayout(buttons)

        self.target_combo.currentIndexChanged.connect(self._refresh)
        self.remove_cb.toggled.connect(self._refresh)
        self._refresh()

    @staticmethod
    def _label(text: str, name: str = "") -> QLabel:
        lbl = QLabel(text)
        lbl.setTextFormat(Qt.TextFormat.PlainText)   # course titles are user data
        lbl.setWordWrap(True)
        if name:
            lbl.setObjectName(name)
        return lbl

    def _refresh(self):
        target_id = self.target_combo.currentData()
        if target_id is None:
            self.preview_label.setText(tr("There is no other course to merge into."))
            self.remove_hint.setText("")
            self.merge_btn.setEnabled(False)
            return
        plan = database.plan_course_merge(self.source_id, target_id)
        remove = self.remove_cb.isChecked()
        self.preview_label.setText("\n".join("• " + line for line in describe_merge(plan, remove)))
        tgt = plan['target_title']
        self.remove_hint.setText(
            (tr("Everything in it will then be in “{tgt}”.") if remove else
             tr("Both courses are kept: “{tgt}” gets copies of the notes, and notes you add later stay "
                "in the course you add them to.")).format(tgt=tgt))
        self.merge_btn.setEnabled(True)
        self.adjustSize()

    def _merge(self):
        target_id = self.target_combo.currentData()
        if target_id is None:
            return
        self.merge_btn.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = database.merge_courses(self.source_id, target_id, remove_source=self.remove_cb.isChecked())
        except Exception as e:   # validation, backup or database failure: the transaction rolled back
            QApplication.restoreOverrideCursor()
            DarkMessageBox.warning(self, tr("Merge Not Done"), tr("Nothing was changed.\n\n{e}").format(e=e))
            self.merge_btn.setEnabled(True)
            return
        QApplication.restoreOverrideCursor()
        self.result_info = result
        self.accept()
