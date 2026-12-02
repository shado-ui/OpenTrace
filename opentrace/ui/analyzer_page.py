"""Error Analyzer page: local, rule-based explanations and fixes."""

from __future__ import annotations

import contextlib
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import REPO_URL
from ..analyzer import KNOWLEDGE, AnalysisResult, analyze
from ..events import (
    LogAnalysisSummary,
    PeDependencyReport,
    WindowsEvent,
    analyze_log_text,
    collect_recent_events,
    format_log_summary_markdown,
    inspect_pe_imports,
)
from ..verify import VerificationResult, run_verification, verification_action_for
from .widgets import Card, clear_layout, label, page_header, pill

_SEVERITY_ROLES = {
    "critical": ("pillCritical", "CRITICAL"),
    "warning": ("pillWarning", "WARNING"),
    "info": ("pillInfo", "INFO"),
}


class VerifyWorker(QThread):
    completed = Signal(object)

    def __init__(self, check_type: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._check_type = check_type

    def run(self) -> None:
        result = run_verification(self._check_type)
        if not self.isInterruptionRequested():
            self.completed.emit(result)


class EventsWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        try:
            events = collect_recent_events(limit=30)
        except Exception:
            events = ()
        if not self.isInterruptionRequested():
            self.completed.emit(events)


class ResultView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(12)
        self._copy_payload = ""
        self._copy_button: QPushButton | None = None
        self._verify_worker: VerifyWorker | None = None
        self._verify_box: QVBoxLayout | None = None
        self._verify_button: QPushButton | None = None
        self.show_placeholder()

    def _reset(self) -> None:
        clear_layout(self._layout)
        self._copy_button = None
        self._copy_payload = ""
        self._verify_box = None
        self._verify_button = None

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

        action = verification_action_for(entry.id)
        if action is not None:
            check_type, btn_text = action
            verify_row = QHBoxLayout()
            verify_btn = QPushButton(btn_text)
            verify_btn.setObjectName("primary")
            verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            verify_btn.clicked.connect(lambda _=False, ct=check_type: self._start_verify(ct))
            self._verify_button = verify_btn
            verify_row.addWidget(verify_btn)
            verify_row.addStretch(1)
            self._layout.addLayout(verify_row)
            self._verify_box = QVBoxLayout()
            self._verify_box.setSpacing(6)
            self._layout.addLayout(self._verify_box)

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

    def _start_verify(self, check_type: str) -> None:
        if self._verify_worker is not None and self._verify_worker.isRunning():
            return
        if self._verify_button is not None:
            self._verify_button.setEnabled(False)
            self._verify_button.setText("Verifying…")
        worker = VerifyWorker(check_type, self)
        worker.completed.connect(self._on_verified)
        worker.finished.connect(worker.deleteLater)
        self._verify_worker = worker
        worker.start()

    def _on_verified(self, result: object) -> None:
        self._verify_worker = None
        if self._verify_button is not None:
            self._verify_button.setEnabled(True)
            self._verify_button.setText("Verify fix again")
        if not isinstance(result, VerificationResult) or self._verify_box is None:
            return
        clear_layout(self._verify_box)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(
            pill(
                "RESOLVED" if result.resolved else "STILL FAILING",
                "pillLive" if result.resolved else "pillCritical",
            )
        )
        row.addWidget(label(result.headline, "fieldLabel"), 1)
        self._verify_box.addLayout(row)
        self._verify_box.addWidget(label(result.detail, "detail", wrap=True))

    def shutdown(self) -> None:
        if self._verify_worker is not None and self._verify_worker.isRunning():
            self._verify_worker.requestInterruption()
            self._verify_worker.quit()
            self._verify_worker.wait(2000)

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
        self.setAcceptDrops(True)
        self._events_worker: EventsWorker | None = None
        self._events: tuple[WindowsEvent, ...] = ()
        self._log_summary: LogAnalysisSummary | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(16)

        open_log_btn = QPushButton("Open .log…")
        open_log_btn.setObjectName("ghost")
        open_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_log_btn.clicked.connect(self._open_log_file)

        pe_btn = QPushButton("Check .exe DLLs…")
        pe_btn.setObjectName("ghost")
        pe_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pe_btn.clicked.connect(self._check_pe_file)

        self._events_btn = QPushButton("Load Event Viewer")
        self._events_btn.setObjectName("ghost")
        self._events_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._events_btn.clicked.connect(self._load_events)

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(8)
        controls_layout.addWidget(open_log_btn)
        controls_layout.addWidget(pe_btn)
        controls_layout.addWidget(self._events_btn)

        root.addWidget(
            page_header(
                "Error analyzer",
                "Paste stop codes, drop .log files, inspect Event Viewer errors, or check missing DLL dependencies.",
                controls,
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

        input_card = Card("Error details & log drop")
        input_card.body.addWidget(
            label(
                "Paste an error message, stop code, or drag & drop a .log / .txt file here.",
                "fieldLabel",
            )
        )
        self._input = QPlainTextEdit()
        self._input.setPlaceholderText(
            "e.g. The application was unable to start correctly (0xc000007b)\n"
            "or drag and drop a crash/application .log file"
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

        # Smart log / PE / Event Viewer card (hidden until used) -------------
        self._extra_card = Card("Log, Event Viewer & DLL Inspector")
        self._extra_body = QVBoxLayout()
        self._extra_body.setSpacing(8)
        self._extra_card.body.addLayout(self._extra_body)
        self._extra_card.hide()
        content.addWidget(self._extra_card)

        content.addStretch(1)

        shortcut_return = QShortcut(QKeySequence("Ctrl+Return"), self)
        shortcut_return.activated.connect(self.analyze)
        shortcut_enter = QShortcut(QKeySequence("Ctrl+Enter"), self)
        shortcut_enter.activated.connect(self.analyze)
        self._shortcuts = (shortcut_return, shortcut_enter)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_file():
                if path.suffix.lower() in {".exe", ".dll"}:
                    self._show_pe_report(inspect_pe_imports(path))
                else:
                    self._analyze_file(path)
                break

    def _open_log_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open log or text export",
            "",
            "Logs & Text (*.log *.txt *.xml *.csv);;All files (*.*)",
        )
        if path_str:
            self._analyze_file(Path(path_str))

    def _analyze_file(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")[:300_000]
        self._input.setPlainText(text[:8000])
        self._show_log_summary(analyze_log_text(text, source_name=path.name))
        self.analyze()

    def _check_pe_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Inspect executable or DLL dependencies",
            "",
            "Windows Binaries (*.exe *.dll)",
        )
        if path_str:
            self._show_pe_report(inspect_pe_imports(Path(path_str)))

    def _show_pe_report(self, report: PeDependencyReport) -> None:
        self._extra_card.setTitle(f"PE Dependency Check — {Path(report.target_path).name}")
        clear_layout(self._extra_body)
        if report.error:
            self._extra_body.addWidget(pill("ERROR", "pillCritical"))
            self._extra_body.addWidget(label(report.error, "resultSummary", wrap=True))
        else:
            row = QHBoxLayout()
            row.addWidget(pill(report.architecture, "pillInfo"))
            if report.missing_dlls:
                row.addWidget(pill(f"{len(report.missing_dlls)} MISSING DLL(S)", "pillCritical"))
            else:
                row.addWidget(pill("ALL IMPORTS FOUND", "pillLive"))
            row.addStretch(1)
            self._extra_body.addLayout(row)
            if report.missing_dlls:
                self._extra_body.addWidget(
                    label(
                        "Missing DLLs (install official runtime/vendor package; never download individual DLLs): "
                        + ", ".join(report.missing_dlls),
                        "fixText",
                        wrap=True,
                    )
                )
            self._extra_body.addWidget(
                label(
                    f"Imported DLLs ({len(report.imported_dlls)}): {', '.join(report.imported_dlls[:18])}",
                    "mono",
                    wrap=True,
                )
            )
        self._extra_card.show()

    def _show_log_summary(self, summary: LogAnalysisSummary) -> None:
        self._log_summary = summary
        self._extra_card.setTitle(f"Smart Log Analysis — {summary.source_name}")
        clear_layout(self._extra_body)

        top = QHBoxLayout()
        top.addWidget(
            label(
                f"{summary.total_lines} lines · {summary.error_lines} error/warning lines · "
                f"{len(summary.groups)} unique pattern(s)",
                "detail",
            ),
            1,
        )
        copy_btn = QPushButton("Copy log summary")
        copy_btn.setObjectName("ghost")
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(format_log_summary_markdown(summary))
        )
        top.addWidget(copy_btn)
        self._extra_body.addLayout(top)

        for group in summary.groups[:8]:
            row = QHBoxLayout()
            row.addWidget(
                pill(f"{group.count}x", "pillWarning" if group.count > 1 else "pillNeutral")
            )
            msg = f"{group.matched_title + ' — ' if group.matched_title else ''}{group.sample_line}"
            row.addWidget(label(msg, "causeText", wrap=True), 1)
            btn = QPushButton("Diagnose")
            btn.setObjectName("chip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, text=group.sample_line: self.run_analysis(text))
            row.addWidget(btn)
            self._extra_body.addLayout(row)
        self._extra_card.show()

    def _load_events(self) -> None:
        if self._events_worker is not None and self._events_worker.isRunning():
            return
        self._events_btn.setEnabled(False)
        self._events_btn.setText("Reading logs…")
        worker = EventsWorker(self)
        worker.completed.connect(self._on_events_loaded)
        worker.finished.connect(worker.deleteLater)
        self._events_worker = worker
        worker.start()

    def _on_events_loaded(self, events: object) -> None:
        self._events_worker = None
        self._events_btn.setEnabled(True)
        self._events_btn.setText("Load Event Viewer")
        if not isinstance(events, tuple):
            return
        self._events = events
        self._extra_card.setTitle("Recent Windows Event Viewer Errors (Click to diagnose)")
        clear_layout(self._extra_body)
        if not events:
            self._extra_body.addWidget(label("No recent Critical or Error events found.", "detail"))
        else:
            lst = QListWidget()
            lst.setObjectName("fixList")
            lst.setFixedHeight(210)
            for ev in events:
                item = QListWidgetItem(
                    f"[{ev.level}] {ev.timestamp} · {ev.log_name} #{ev.event_id} ({ev.source})\n{ev.message[:160]}"
                )
                item.setData(Qt.ItemDataRole.UserRole, ev.message)
                lst.addItem(item)
            lst.itemClicked.connect(
                lambda item: self.run_analysis(str(item.data(Qt.ItemDataRole.UserRole)))
            )
            self._extra_body.addWidget(lst)
        self._extra_card.show()

    def set_error_text(self, text: str) -> None:
        self._input.setPlainText(text)
        self._input.setFocus()

    def clear(self) -> None:
        self._input.clear()
        self._result_view.show_placeholder()
        self._extra_card.hide()
        self._input.setFocus()

    def analyze(self) -> None:
        text = self._input.toPlainText()
        if len(text.splitlines()) >= 6:
            self._show_log_summary(analyze_log_text(text, source_name="Pasted log"))
        result = analyze(text)
        self._result_view.show_result(result)

    def run_analysis(self, text: str) -> None:
        self.set_error_text(text)
        self.analyze()

    def shutdown(self) -> None:
        self._result_view.shutdown()
        if self._events_worker is not None and self._events_worker.isRunning():
            self._events_worker.requestInterruption()
            self._events_worker.quit()
            self._events_worker.wait(2000)
