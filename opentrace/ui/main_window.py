"""Main window: sidebar navigation and the page stack."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QRadialGradient, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import REPO_URL, __version__, theme
from .analyzer_page import AnalyzerPage
from .drivers_page import DriversPage
from .fixes_page import FixesPage
from .network_page import NetworkPage
from .overview import OverviewPage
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

        self._overview = OverviewPage()
        self._analyzer = AnalyzerPage()
        self._network = NetworkPage()
        self._drivers = DriversPage()
        self._fixes = FixesPage()
        self._drivers_auto_scanned = False

        self._pages: dict[str, QWidget] = {
            "overview": self._overview,
            "analyzer": self._analyzer,
            "network": self._network,
            "drivers": self._drivers,
            "fixes": self._fixes,
        }
        for page in self._pages.values():
            self._stack.addWidget(page)

        self._overview.diagnose_requested.connect(self.show_analysis)
        self.static_ready = self._overview.static_loaded

        self._shortcuts = [
            self._bind_nav_shortcut("Ctrl+1", "overview"),
            self._bind_nav_shortcut("Ctrl+2", "analyzer"),
            self._bind_nav_shortcut("Ctrl+3", "network"),
            self._bind_nav_shortcut("Ctrl+4", "drivers"),
            self._bind_nav_shortcut("Ctrl+5", "fixes"),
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
        self._nav_analyzer = self._add_nav(layout, "Error analyzer", "analyzer", 1, "Ctrl+2")
        self._nav_network = self._add_nav(layout, "Network diagnostics", "network", 2, "Ctrl+3")
        self._nav_drivers = self._add_nav(layout, "Driver checker", "drivers", 3, "Ctrl+4")

        layout.addSpacing(12)
        layout.addWidget(label("KNOWLEDGE", "navSection"))
        layout.addSpacing(2)
        self._nav_fixes = self._add_nav(layout, "Fix library", "fixes", 4, "Ctrl+5")

        self._nav_ids = {0: "overview", 1: "analyzer", 2: "network", 3: "drivers", 4: "fixes"}
        self._nav_group.idClicked.connect(lambda index: self._select(self._nav_ids[index]))

        layout.addStretch(1)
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
        if auto_scan and page_id == "drivers" and not self._drivers_auto_scanned:
            self._drivers_auto_scanned = True
            self._drivers.scan()

    def show_analysis(self, text: str) -> None:
        self._analyzer.run_analysis(text)
        self._select("analyzer")

    def select_page(self, page_id: str, *, auto_scan: bool = True) -> None:
        self._select(page_id, auto_scan=auto_scan)

    def analyze_error(self, text: str) -> None:
        self.show_analysis(text)

    def closeEvent(self, event) -> None:
        self._overview.shutdown()
        self._network.shutdown()
        self._drivers.shutdown()
        super().closeEvent(event)
