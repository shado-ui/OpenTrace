"""Placeholder pages for the features on the roadmap."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from .. import REPO_URL
from .widgets import Card, label, page_header, pill


class PlaceholderPage(QWidget):
    def __init__(
        self,
        title: str,
        subtitle: str,
        description: str,
        features: tuple[str, ...],
        milestone: str = "v0.2",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(16)
        root.addWidget(page_header(title, subtitle))

        card = Card()
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(pill("PLANNED", "pillInfo"))
        top.addWidget(pill(milestone.upper(), "pillNeutral"))
        top.addStretch(1)
        card.body.addLayout(top)

        card.body.addWidget(label("On the roadmap", "resultTitle"))
        card.body.addWidget(label(description, "resultSummary", wrap=True))

        card.body.addWidget(label("PLANNED CAPABILITIES", "sectionLabel"))
        for feature in features:
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(10)
            dot = label("•")
            dot.setStyleSheet("color: #2dd4bf; font-size: 14px;")
            dot.setFixedWidth(8)
            layout.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
            layout.addWidget(label(feature, "causeText", wrap=True), 1)
            card.body.addWidget(row)

        card.body.addWidget(
            label(
                "This page is a placeholder in the first public build. The scanner, analyzer, and "
                "hardware overview are the working core; these modules come next.",
                "footnote",
                wrap=True,
            )
        )
        root.addWidget(card)

        footer = label(
            f'Want to help? <a style="color:#7ea6ff;" href="{REPO_URL}/issues">Pick an issue</a> '
            "or open a pull request.",
            "footnote",
            wrap=True,
        )
        footer.setOpenExternalLinks(True)
        footer.setTextFormat(Qt.TextFormat.RichText)
        root.addWidget(footer)
        root.addStretch(1)
