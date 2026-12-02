"""Error Analyzer page: local, rule-based explanations and fixes."""

from __future__ import annotations

import contextlib

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import REPO_URL
from ..analyzer import KNOWLEDGE, AnalysisResult, analyze
from .widgets import Card, clear_layout, label, page_header, pill

_SEVERITY_ROLES = {
    "critical": ("pillCritical", "CRITICAL"),
    "warning": ("pillWarning", "WARNING"),
    "info": ("pillInfo", "INFO"),
}


class ResultView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(12)
        self._copy_payload = ""
        self._copy_button: QPushButton | None = None
        self.show_placeholder()

    def _reset(self) -> None:
        clear_layout(self._layout)
        self._copy_button = None
        self._copy_payload = ""

    def show_placeholder(self) -> None:
        self._reset()
        empty = QWidget()
        layout = QVBoxLayout(empty)
        layout.setContentsMargins(0, 22, 0, 22)
        layout.setSpacing(6)
        glyph = label("◎", "emptyGlyph")
        glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = label("Ready when you are", "emptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text = label(
            "Paste an error message above, or pick one of the examples, to see what it means and how to fix it.",
            "emptyText",
            wrap=True,
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(glyph)
        layout.addWidget(title)
        layout.addWidget(text)
        self._layout.addWidget(empty)

    def _add_section(self, title: str) -> None:
        section = label(title.upper(), "sectionLabel")
        font = section.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        section.setFont(font)
        self._layout.addWidget(section)

    def _add_bullet(self, text: str) -> None:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        dot = label("•")
        dot.setStyleSheet("color: #5b8cff; font-size: 14px;")
        dot.setFixedWidth(8)
        layout.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label(text, "causeText", wrap=True), 1)
        self._layout.addWidget(row)

    def _add_fix(self, number: int, text: str) -> None:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        badge = label(str(number), "stepBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(22, 22)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label(text, "fixText", wrap=True), 1)
        self._layout.addWidget(row)

    def _add_top_row(self, result: AnalysisResult) -> None:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        if result.entry:
            role, text = _SEVERITY_ROLES.get(
                result.entry.severity, ("pillInfo", result.entry.severity.upper())
            )
            layout.addWidget(pill(text, role))
            layout.addWidget(pill(f"{result.confidence.upper()} CONFIDENCE", "pillNeutral"))
        else:
            layout.addWidget(pill("NO MATCH YET", "pillNeutral"))
        layout.addStretch(1)

        if result.entry:
            copy_button = QPushButton("Copy fixes")
            copy_button.setObjectName("ghost")
            copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_button.clicked.connect(self._copy)
            self._copy_button = copy_button
            layout.addWidget(copy_button)
        self._layout.addWidget(row)

    def show_result(self, result: AnalysisResult | None) -> None:
        self._reset()
        if result is None:
            self.show_placeholder()
            return

        self._add_top_row(result)
        if result.entry:
            self._render_match(result)
        else:
            self._render_fallback(result)

    def _render_match(self, result: AnalysisResult) -> None:
        entry = result.entry
        assert entry is not None
        self._layout.addWidget(label(entry.title, "resultTitle", wrap=True))
        self._layout.addWidget(label(entry.summary, "resultSummary", wrap=True))

        if result.codes:
            codes = ", ".join(result.codes)
            self._layout.addWidget(label(f"Detected: {codes}", "mono"))

        self._add_section("Likely causes")
        for cause in entry.causes:
            self._add_bullet(cause)

        self._add_section("Recommended fixes")
        for number, fix in enumerate(entry.fixes, start=1):
            self._add_fix(number, fix)

        self._layout.addWidget(
            label(
                "Guidance only. Back up important data before making changes, and undo one change at a time.",
                "footnote",
                wrap=True,
            )
        )

        lines = [entry.title, "", entry.summary, "", "Likely causes:"]
        lines += [f"- {cause}" for cause in entry.causes]
        lines += ["", "Recommended fixes:"]
        lines += [f"{number}. {fix}" for number, fix in enumerate(entry.fixes, start=1)]
        self._copy_payload = "\n".join(lines)

    def _render_fallback(self, result: AnalysisResult) -> None:
        self._layout.addWidget(label("No exact match in the library", "resultTitle", wrap=True))
        self._layout.addWidget(
            label(
                f"OpenTrace currently ships with {len(KNOWLEDGE)} built-in error guides. "
                "Your message is not in it yet, so here is how to narrow it down.",
                "resultSummary",
                wrap=True,
            )
        )
        if result.codes:
            self._layout.addWidget(label(f"Detected: {', '.join(result.codes)}", "mono"))

        self._add_section("General next steps")
        steps = (
            (
                "Write down the exact code and when it started. A new driver, update, or hardware change "
                "is the most useful clue."
            ),
            "Run sfc /scannow, then DISM /Online /Cleanup-Image /RestoreHealth in an elevated terminal.",
            "Open Event Viewer > Windows Logs > System and check for errors at the same timestamp.",
            "Update the driver or app mentioned in the message, and undo the most recent change.",
            "Submit the error to the OpenTrace issue tracker so it can be added to the library.",
        )
        for number, step in enumerate(steps, start=1):
            self._add_fix(number, step)

        footer = label(
            f'Missing an error? <a style="color:#7ea6ff;" href="{REPO_URL}/issues/new">Open an issue</a> '
            "and include the exact message.",
            "footnote",
            wrap=True,
        )
        footer.setOpenExternalLinks(True)
        footer.setTextFormat(Qt.TextFormat.RichText)
        self._layout.addWidget(footer)

    def _copy(self) -> None:
        if not self._copy_payload:
            return
        QGuiApplication.clipboard().setText(self._copy_payload)
        if self._copy_button is not None:
            button = self._copy_button
            button.setText("Copied")

            def restore() -> None:
                with contextlib.suppress(RuntimeError):
                    button.setText("Copy fixes")

            QTimer.singleShot(1600, restore)


class AnalyzerPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(16)

        root.addWidget(
            page_header(
                "Error analyzer",
                "Turn cryptic Windows errors into a plain-English explanation and a short list of fixes.",
            )
        )

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        scroll.setWidget(container)
        root.addWidget(scroll, 1)

        content = QVBoxLayout(container)
        content.setContentsMargins(0, 0, 6, 6)
        content.setSpacing(14)

        input_card = Card("Error details")
        input_card.body.addWidget(
            label("Paste the exact error message or stop code.", "fieldLabel")
        )
        self._input = QPlainTextEdit()
        self._input.setPlaceholderText(
            "e.g. The application was unable to start correctly (0xc000007b)\n"
            "or a stop code such as IRQL_NOT_LESS_OR_EQUAL"
        )
        self._input.setFixedHeight(112)
        input_card.body.addWidget(self._input)

        examples = QHBoxLayout()
        examples.setSpacing(8)
        examples.addWidget(label("Examples:", "detail"))
        for sample in (
            "0xc0000005",
            "IRQL_NOT_LESS_OR_EQUAL",
            "0x80070005",
            "DNS_PROBE_FINISHED_NXDOMAIN",
        ):
            chip = QPushButton(sample)
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, value=sample: self.set_error_text(value))
            examples.addWidget(chip)
        examples.addStretch(1)
        input_card.body.addLayout(examples)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addWidget(label("Ctrl+Enter to analyze", "detail"))
        actions.addStretch(1)
        clear_button = QPushButton("Clear")
        clear_button.setObjectName("ghost")
        clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_button.clicked.connect(self.clear)
        analyze_button = QPushButton("Analyze error")
        analyze_button.setObjectName("primary")
        analyze_button.setCursor(Qt.CursorShape.PointingHandCursor)
        analyze_button.clicked.connect(self.analyze)
        actions.addWidget(clear_button)
        actions.addWidget(analyze_button)
        input_card.body.addLayout(actions)
        content.addWidget(input_card)

        result_card = Card("Diagnosis")
        self._result_view = ResultView()
        result_card.body.addWidget(self._result_view)
        content.addWidget(result_card)
        content.addStretch(1)

        shortcut_return = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut_return.activated.connect(self.analyze)
        shortcut_enter = QShortcut(QKeySequence("Ctrl+Enter"), self)
        shortcut_enter.activated.connect(self.analyze)
        self._shortcuts = (shortcut_return, shortcut_enter)

    def set_error_text(self, text: str) -> None:
        self._input.setPlainText(text)
        self._input.setFocus()

    def clear(self) -> None:
        self._input.clear()
        self._result_view.show_placeholder()
        self._input.setFocus()

    def analyze(self) -> None:
        result = analyze(self._input.toPlainText())
        self._result_view.show_result(result)

    def run_analysis(self, text: str) -> None:
        self.set_error_text(text)
        self.analyze()
