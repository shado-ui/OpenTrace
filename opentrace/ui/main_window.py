"""Main window: sidebar navigation and the page stack."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import REPO_URL, __version__, theme
from ..optimizer_history import OptimizerHistoryStore
from ..report import collect_diagnostic_bundle, render_html_report
from ..search import GlobalSearchHit, global_search
from .analyzer_page import AnalyzerPage
from .drivers_page import DriversPage
from .fixes_page import FixesPage
from .health_page import HealthPage
from .network_optimizer_page import NetworkOptimizerPage
from .network_page import NetworkPage
from .optimization_center_page import OptimizationCenterPage
from .overview import OverviewPage
from .ping_page import PingOptimizerPage
from .system_optimizer_page import SystemOptimizerPage
from .widgets import LogoMark, label


class AuroraBackground(QWidget):
    """Subtle blue/teal glows behind the content area."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contentRoot")

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BACKGROUND))
        width = max(1, self.width())
        height = max(1, self.height())

        blue = QRadialGradient(width * 0.18, 0, max(width, height) * 0.62)
        blue.setColorAt(0.0, QColor(79, 124, 255, 34))
        blue.setColorAt(0.55, QColor(79, 124, 255, 10))
        blue.setColorAt(1.0, QColor(79, 124, 255, 0))
        painter.fillRect(self.rect(), blue)

        teal = QRadialGradient(width * 0.88, height * 0.12, max(width, height) * 0.5)
        teal.setColorAt(0.0, QColor(45, 212, 191, 16))
        teal.setColorAt(1.0, QColor(45, 212, 191, 0))
        painter.fillRect(self.rect(), teal)


class FullReportWorker(QThread):
    completed = Signal(str)

    def run(self) -> None:
        bundle = collect_diagnostic_bundle(include_network=True, redact_hostname=True)
        html_doc = render_html_report(bundle)
        if not self.isInterruptionRequested():
            self.completed.emit(html_doc)


class GlobalSearchDialog(QDialog):
    def __init__(self, fixes_page: FixesPage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Search OpenTrace")
        self.setMinimumSize(540, 400)
        self._fixes_page = fixes_page
        self.selected_hit: GlobalSearchHit | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Search error codes, symptoms, and fix guides…")
        self._input.textChanged.connect(self._update_results)
        layout.addWidget(self._input)

        self._list = QListWidget()
        self._list.setObjectName("fixList")
        self._list.itemActivated.connect(self._choose_item)
        layout.addWidget(self._list, 1)

    def _update_results(self, query: str) -> None:
        self._list.clear()
        for hit in global_search(query, library=self._fixes_page._library):
            item = QListWidgetItem(f"{hit.title}\n{hit.subtitle}")
            item.setData(Qt.ItemDataRole.UserRole, hit)
            self._list.addItem(item)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def _choose_item(self, item: QListWidgetItem) -> None:
        hit = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(hit, GlobalSearchHit):
            self.selected_hit = hit
            self.accept()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("OpenTrace — PC Diagnostics")
        self.resize(1220, 830)
        self.setMinimumSize(1040, 700)

        central = QWidget()
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self._nav_buttons: dict[str, QPushButton] = {}
        shell.addWidget(self._build_sidebar())

        content = AuroraBackground()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self._stack = QStackedWidget()
        content_layout.addWidget(self._stack)
        shell.addWidget(content, 1)

        self._history_store = OptimizerHistoryStore()
        self._overview = OverviewPage()
        self._health = HealthPage()
        self._analyzer = AnalyzerPage()
        self._network = NetworkPage()
        self._drivers = DriversPage()
        self._opt_center = OptimizationCenterPage(self._history_store)
        self._network_opt = NetworkOptimizerPage(self._history_store)
        self._ping_opt = PingOptimizerPage()
        self._system_opt = SystemOptimizerPage(self._history_store)
        self._fixes = FixesPage()
        self._drivers_auto_scanned = False
        self._health_auto_scanned = False
        self._report_worker: FullReportWorker | None = None

        self._pages: dict[str, QWidget] = {
            "overview": self._overview,
            "health": self._health,
            "analyzer": self._analyzer,
            "network": self._network,
            "drivers": self._drivers,
            "opt_center": self._opt_center,
            "network_opt": self._network_opt,
            "ping_opt": self._ping_opt,
            "system_opt": self._system_opt,
            "fixes": self._fixes,
        }
        for page in self._pages.values():
            self._stack.addWidget(page)

        self._overview.diagnose_requested.connect(self.show_analysis)
        self._opt_center.navigate_requested.connect(self._select)
        self._network_opt.history_changed.connect(self._opt_center.refresh_history)
        self._system_opt.history_changed.connect(self._opt_center.refresh_history)
        self.static_ready = self._overview.static_loaded

        search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        search_shortcut.activated.connect(self._open_search)
        self._shortcuts = [
            self._bind_nav_shortcut("Ctrl+1", "overview"),
            self._bind_nav_shortcut("Ctrl+2", "health"),
            self._bind_nav_shortcut("Ctrl+3", "analyzer"),
            self._bind_nav_shortcut("Ctrl+4", "network"),
            self._bind_nav_shortcut("Ctrl+5", "drivers"),
            self._bind_nav_shortcut("Ctrl+6", "opt_center"),
            self._bind_nav_shortcut("Ctrl+7", "network_opt"),
            self._bind_nav_shortcut("Ctrl+8", "ping_opt"),
            self._bind_nav_shortcut("Ctrl+9", "system_opt"),
            self._bind_nav_shortcut("Ctrl+0", "fixes"),
            search_shortcut,
        ]

        self._select("overview")

    def _bind_nav_shortcut(self, sequence: str, page_id: str) -> QShortcut:
        shortcut = QShortcut(QKeySequence(sequence), self)
        shortcut.activated.connect(lambda pid=page_id: self._select(pid))
        return shortcut

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(236)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 20, 16, 18)
        layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.addWidget(LogoMark(34), 0, Qt.AlignmentFlag.AlignVCenter)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(label("OpenTrace", "brandName"))
        meta = label("SYSTEM DIAGNOSTICS", "brandMeta")
        font = meta.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        meta.setFont(font)
        brand_text.addWidget(meta)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)
        layout.addSpacing(16)

        layout.addWidget(label("DIAGNOSTICS", "navSection"))
        layout.addSpacing(2)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)

        self._nav_overview = self._add_nav(layout, "Overview", "overview", 0, "Ctrl+1")
        self._nav_health = self._add_nav(layout, "System health", "health", 1, "Ctrl+2")
        self._nav_analyzer = self._add_nav(layout, "Error analyzer", "analyzer", 2, "Ctrl+3")
        self._nav_network = self._add_nav(layout, "Network diagnostics", "network", 3, "Ctrl+4")
        self._nav_drivers = self._add_nav(layout, "Driver checker", "drivers", 4, "Ctrl+5")

        layout.addSpacing(10)
        layout.addWidget(label("OPTIMIZER", "navSection"))
        layout.addSpacing(2)
        self._nav_opt_center = self._add_nav(
            layout, "Optimization center", "opt_center", 5, "Ctrl+6"
        )
        self._nav_network_opt = self._add_nav(
            layout, "Network optimizer", "network_opt", 6, "Ctrl+7"
        )
        self._nav_ping_opt = self._add_nav(layout, "Ping optimizer", "ping_opt", 7, "Ctrl+8")
        self._nav_system_opt = self._add_nav(layout, "System optimizer", "system_opt", 8, "Ctrl+9")

        layout.addSpacing(10)
        layout.addWidget(label("KNOWLEDGE", "navSection"))
        layout.addSpacing(2)
        self._nav_fixes = self._add_nav(layout, "Fix library", "fixes", 9, "Ctrl+0")

        self._nav_ids = {
            0: "overview",
            1: "health",
            2: "analyzer",
            3: "network",
            4: "drivers",
            5: "opt_center",
            6: "network_opt",
            7: "ping_opt",
            8: "system_opt",
            9: "fixes",
        }
        self._nav_group.idClicked.connect(lambda index: self._select(self._nav_ids[index]))

        layout.addStretch(1)

        search_btn = QPushButton("Search  (Ctrl+K)")
        search_btn.setObjectName("ghost")
        search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        search_btn.clicked.connect(self._open_search)
        layout.addWidget(search_btn)

        self._report_btn = QPushButton("Full HTML report")
        self._report_btn.setObjectName("primary")
        self._report_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._report_btn.clicked.connect(self._export_full_report)
        layout.addWidget(self._report_btn)
        layout.addSpacing(6)
        layout.addWidget(self._line())
        layout.addSpacing(6)
        note = label(
            "All diagnostics run on this PC.\nNo accounts, no telemetry.",
            "sidebarNote",
            wrap=True,
        )
        layout.addWidget(note)
        layout.addSpacing(6)

        link = QLabel(
            f'<a style="color:#8b97aa; text-decoration:none;" href="{REPO_URL}">GitHub</a>'
        )
        link.setObjectName("githubLink")
        link.setOpenExternalLinks(True)
        link.setTextFormat(Qt.TextFormat.RichText)
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(link)
        layout.addWidget(label(f"v{__version__} · MIT License", "versionTag"))
        return sidebar

    def _line(self) -> QWidget:
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #1c2432;")
        return line

    def _add_nav(
        self,
        layout: QVBoxLayout,
        text: str,
        page_id: str,
        index: int,
        shortcut_hint: str = "",
    ) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("nav")
        button.setCheckable(True)
        button.setAccessibleName(text)
        if shortcut_hint:
            button.setToolTip(f"{text} ({shortcut_hint})")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_group.addButton(button, index)
        self._nav_buttons[page_id] = button
        layout.addWidget(button)
        return button

    def _select(self, page_id: str, *, auto_scan: bool = True) -> None:
        page = self._pages.get(page_id)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        button = self._nav_buttons.get(page_id)
        if button is not None:
            button.setChecked(True)
        if auto_scan and page_id == "health" and not self._health_auto_scanned:
            self._health_auto_scanned = True
            self._health.scan()
        if auto_scan and page_id == "drivers" and not self._drivers_auto_scanned:
            self._drivers_auto_scanned = True
            self._drivers.scan()

    def _open_search(self) -> None:
        dialog = GlobalSearchDialog(self._fixes, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_hit is not None:
            hit = dialog.selected_hit
            if hit.kind == "error":
                self.show_analysis(hit.title)
            else:
                self._fixes.reload(select_id=hit.item_id)
                self._select("fixes")

    def _export_full_report(self) -> None:
        if self._report_worker is not None and self._report_worker.isRunning():
            return
        self._report_btn.setEnabled(False)
        self._report_btn.setText("Building report…")
        worker = FullReportWorker(self)
        worker.completed.connect(self._on_report_ready)
        worker.finished.connect(worker.deleteLater)
        self._report_worker = worker
        worker.start()

    def _on_report_ready(self, html_doc: str) -> None:
        self._report_worker = None
        self._report_btn.setEnabled(True)
        self._report_btn.setText("Full HTML report")
        default_name = f"opentrace-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.html"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Save One-Click Diagnostic Report",
            default_name,
            "HTML Report (*.html)",
        )
        if path_str:
            Path(path_str).write_text(html_doc, encoding="utf-8")
            QMessageBox.information(
                self,
                "Diagnostic report saved",
                f"Shareable HTML diagnostic report written to:\n{path_str}",
            )

    def show_analysis(self, text: str) -> None:
        self._analyzer.run_analysis(text)
        self._select("analyzer")

    def select_page(self, page_id: str, *, auto_scan: bool = True) -> None:
        self._select(page_id, auto_scan=auto_scan)

    def analyze_error(self, text: str) -> None:
        self.show_analysis(text)

    def closeEvent(self, event) -> None:
        self._overview.shutdown()
        self._health.shutdown()
        self._analyzer.shutdown()
        self._network.shutdown()
        self._drivers.shutdown()
        self._opt_center.shutdown()
        self._network_opt.shutdown()
        self._ping_opt.shutdown()
        self._system_opt.shutdown()
        if self._report_worker is not None and self._report_worker.isRunning():
            self._report_worker.requestInterruption()
            self._report_worker.quit()
            self._report_worker.wait(2500)
        super().closeEvent(event)
