"""Fix library page: SQLite-backed searchable troubleshooting guides."""

from __future__ import annotations

import contextlib

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import REPO_URL
from ..fix_library import CATEGORIES, FixEntry, FixLibrary, format_pr_markdown
from .widgets import Card, clear_layout, label, page_header, pill


class AddFixDialog(QDialog):
    """Modal dialog for adding a local troubleshooting fix to SQLite."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add local fix")
        self.setMinimumWidth(540)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        root.addWidget(label("Title", "fieldLabel"))
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("e.g. Fix USB-C dock dropping Ethernet after wake")
        root.addWidget(self.title_input)

        row = QHBoxLayout()
        row.setSpacing(10)
        cat_col = QVBoxLayout()
        cat_col.addWidget(label("Category", "fieldLabel"))
        self.category_combo = QComboBox()
        self.category_combo.addItems([c for c in CATEGORIES if c not in {"All", "My Fixes"}])
        cat_col.addWidget(self.category_combo)
        row.addLayout(cat_col, 1)

        code_col = QVBoxLayout()
        code_col.addWidget(label("Error codes (comma-separated)", "fieldLabel"))
        self.codes_input = QLineEdit()
        self.codes_input.setPlaceholderText("e.g. 0xc0000005, Code 43")
        code_col.addWidget(self.codes_input)
        row.addLayout(code_col, 1)
        root.addLayout(row)

        root.addWidget(label("Tags (comma-separated)", "fieldLabel"))
        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("e.g. usb-c, dock, ethernet, sleep")
        root.addWidget(self.tags_input)

        root.addWidget(label("Symptom", "fieldLabel"))
        self.symptom_input = QLineEdit()
        self.symptom_input.setPlaceholderText("What happens from the user's perspective?")
        root.addWidget(self.symptom_input)

        root.addWidget(label("Root cause", "fieldLabel"))
        self.cause_input = QLineEdit()
        self.cause_input.setPlaceholderText("Why does it happen?")
        root.addWidget(self.cause_input)

        root.addWidget(label("Fix steps (one step per line)", "fieldLabel"))
        self.steps_input = QPlainTextEdit()
        self.steps_input.setPlaceholderText(
            "Open Device Manager > Network adapters\n"
            "Disable Energy-Efficient Ethernet\n"
            "Reboot to confirm stability"
        )
        self.steps_input.setFixedHeight(110)
        root.addWidget(self.steps_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _validate_and_accept(self) -> None:
        if not self.title_input.text().strip():
            QMessageBox.warning(self, "Missing title", "Please enter a short title for this fix.")
            self.title_input.setFocus()
            return
        steps = [
            line.strip() for line in self.steps_input.toPlainText().splitlines() if line.strip()
        ]
        if not steps:
            QMessageBox.warning(self, "Missing steps", "Please enter at least one fix step.")
            self.steps_input.setFocus()
            return
        self.accept()

    def values(self) -> dict:
        return {
            "title": self.title_input.text().strip(),
            "category": self.category_combo.currentText(),
            "symptom": self.symptom_input.text().strip(),
            "cause": self.cause_input.text().strip(),
            "steps": [
                line.strip() for line in self.steps_input.toPlainText().splitlines() if line.strip()
            ],
            "tags": [t.strip() for t in self.tags_input.text().split(",") if t.strip()],
            "error_codes": [c.strip() for c in self.codes_input.text().split(",") if c.strip()],
        }


class FixesPage(QWidget):
    def __init__(self, library: FixLibrary | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._library = library or FixLibrary()
        self._category = "All"
        self._entries: list[FixEntry] = []
        self._selected_id: str | None = None
        self._cat_buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._stats_label = label("", "detail")
        github_btn = QPushButton("Submit via GitHub")
        github_btn.setObjectName("ghost")
        github_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        github_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"{REPO_URL}/issues/new")))

        add_btn = QPushButton("+ Add fix")
        add_btn.setObjectName("primary")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.clicked.connect(self._open_add_dialog)

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(10)
        controls_layout.addWidget(self._stats_label, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(github_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(add_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(
            page_header(
                "Fix library",
                "Local SQLite database of verified troubleshooting guides, searchable by symptom or error code.",
                controls,
            )
        )

        # Search + category chips ---------------------------------------------
        search_card = Card()
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText(
            "Search fixes by error code, symptom, device, or keyword (e.g. 0xc000007b, wifi, ddu)…"
        )
        self._search_input.setMinimumHeight(36)
        self._search_input.textChanged.connect(self.reload)
        search_card.body.addWidget(self._search_input)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        for cat in CATEGORIES:
            btn = QPushButton(cat.replace("&", "&&"))
            btn.setObjectName("chip")
            btn.setCheckable(True)
            btn.setChecked(cat == "All")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=cat: self._select_category(c))
            self._cat_buttons[cat] = btn
            chips_row.addWidget(btn)
        chips_row.addStretch(1)
        search_card.body.addLayout(chips_row)
        root.addWidget(search_card)

        # Master-detail split -------------------------------------------------
        split = QHBoxLayout()
        split.setSpacing(14)

        list_card = Card("Matching fixes")
        self._list = QListWidget()
        self._list.setObjectName("fixList")
        self._list.setWordWrap(True)
        self._list.currentRowChanged.connect(self._on_row_changed)
        list_card.body.addWidget(self._list, 1)
        split.addWidget(list_card, 4)

        detail_card = Card("Fix details")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_container = QWidget()
        self._detail_layout = QVBoxLayout(detail_container)
        self._detail_layout.setContentsMargins(0, 0, 6, 0)
        self._detail_layout.setSpacing(10)
        scroll.setWidget(detail_container)
        detail_card.body.addWidget(scroll, 1)
        split.addWidget(detail_card, 6)

        root.addLayout(split, 1)
        self.reload()

    def _select_category(self, category: str) -> None:
        self._category = category
        for name, btn in self._cat_buttons.items():
            btn.setChecked(name == category)
        self.reload()

    def reload(self, select_id: str | None = None) -> None:
        target_id = select_id or self._selected_id
        total, local_count, worked_sum = self._library.stats()
        self._stats_label.setText(
            f"{total} guides · {local_count} local · {worked_sum} confirmations"
        )

        self._entries = self._library.search(self._search_input.text(), self._category)
        self._list.blockSignals(True)
        self._list.clear()
        selected_row = 0 if self._entries else -1
        for index, entry in enumerate(self._entries):
            codes = f"  [{', '.join(entry.error_codes[:2])}]" if entry.error_codes else ""
            item = QListWidgetItem(
                f"{entry.title}\n"
                f"{entry.category}{codes}  ·  ✓ {entry.worked_count} worked  ·  ▲ {entry.upvotes}"
            )
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            self._list.addItem(item)
            if target_id and entry.id == target_id:
                selected_row = index
        self._list.blockSignals(False)

        if selected_row >= 0:
            self._list.setCurrentRow(selected_row)
            self._show_entry(self._entries[selected_row])
        else:
            self._selected_id = None
            self._show_empty()

    def _on_row_changed(self, row: int) -> None:
        if 0 <= row < len(self._entries):
            self._show_entry(self._entries[row])

    def _show_empty(self) -> None:
        clear_layout(self._detail_layout)
        self._detail_layout.addWidget(label("No matching fixes", "emptyTitle"))
        self._detail_layout.addWidget(
            label(
                "Try clearing the search query, switching categories, or adding your own local fix.",
                "emptyText",
                wrap=True,
            )
        )
        self._detail_layout.addStretch(1)

    def _show_entry(self, entry: FixEntry) -> None:
        self._selected_id = entry.id
        clear_layout(self._detail_layout)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(pill(entry.category.upper(), "pillInfo"))
        if entry.source == "local":
            top.addWidget(pill("LOCAL", "pillWarning"))
        elif entry.verified:
            top.addWidget(pill("VERIFIED", "pillLive"))
        if entry.created_at:
            top.addWidget(label(entry.created_at, "detail"))
        top.addStretch(1)
        self._detail_layout.addLayout(top)

        self._detail_layout.addWidget(label(entry.title, "resultTitle", wrap=True))

        if entry.error_codes:
            self._detail_layout.addWidget(
                label(f"Error codes: {', '.join(entry.error_codes)}", "mono", wrap=True)
            )
        if entry.tags:
            self._detail_layout.addWidget(
                label(f"Tags: {', '.join(entry.tags)}", "detail", wrap=True)
            )

        self._detail_layout.addWidget(label("SYMPTOM", "sectionLabel"))
        self._detail_layout.addWidget(label(entry.symptom, "resultSummary", wrap=True))

        self._detail_layout.addWidget(label("ROOT CAUSE", "sectionLabel"))
        self._detail_layout.addWidget(label(entry.cause, "causeText", wrap=True))

        self._detail_layout.addWidget(label("STEPS", "sectionLabel"))
        for number, step in enumerate(entry.steps, start=1):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(12)
            badge = label(str(number), "stepBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(22, 22)
            row_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addWidget(label(step, "fixText", wrap=True), 1)
            self._detail_layout.addWidget(row)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        upvote_btn = QPushButton(f"▲ Upvote ({entry.upvotes})")
        upvote_btn.setObjectName("primary" if entry.user_voted else "ghost")
        upvote_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        upvote_btn.clicked.connect(lambda: self._toggle_upvote(entry.id))
        actions.addWidget(upvote_btn)

        worked_btn = QPushButton(f"✓ This worked ({entry.worked_count})")
        worked_btn.setObjectName("primary" if entry.user_worked else "ghost")
        worked_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        worked_btn.clicked.connect(lambda: self._toggle_worked(entry.id))
        actions.addWidget(worked_btn)

        copy_btn = QPushButton("Copy PR markdown")
        copy_btn.setObjectName("ghost")
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(lambda: self._copy_markdown(copy_btn, entry))
        actions.addWidget(copy_btn)

        if entry.source == "local":
            del_btn = QPushButton("Delete")
            del_btn.setObjectName("ghost")
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.clicked.connect(lambda: self._delete_fix(entry.id))
            actions.addWidget(del_btn)

        actions.addStretch(1)
        self._detail_layout.addLayout(actions)
        self._detail_layout.addStretch(1)

    def _toggle_upvote(self, fix_id: str) -> None:
        self._library.toggle_upvote(fix_id)
        self.reload(select_id=fix_id)

    def _toggle_worked(self, fix_id: str) -> None:
        self._library.toggle_worked(fix_id)
        self.reload(select_id=fix_id)

    def _copy_markdown(self, button: QPushButton, entry: FixEntry) -> None:
        QGuiApplication.clipboard().setText(format_pr_markdown(entry))
        button.setText("Copied")

        def restore() -> None:
            with contextlib.suppress(RuntimeError):
                button.setText("Copy PR markdown")

        QTimer.singleShot(1600, restore)

    def _delete_fix(self, fix_id: str) -> None:
        self._library.delete_local_fix(fix_id)
        self._selected_id = None
        self.reload()

    def _open_add_dialog(self) -> None:
        dialog = AddFixDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            created = self._library.add_fix(**dialog.values())
            self.reload(select_id=created.id)
