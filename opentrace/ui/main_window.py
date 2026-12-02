"""Main window: sidebar navigation and the page stack."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QRadialGradient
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
from .overview import OverviewPage
from .placeholder import PlaceholderPage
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

        shell.addWidget(self._build_sidebar())

        content = AuroraBackground()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self._stack = QStackedWidget()
        content_layout.addWidget(self._stack)
        shell.addWidget(content, 1)

        self._overview = OverviewPage()
        self._analyzer = AnalyzerPage()
        network = PlaceholderPage(
            "Network diagnostics",
            "Find out whether the problem is DNS, connectivity, latency, or the remote service.",
            "A guided network check that runs ping, DNS resolution, traceroute, and adapter "
            "inspection, then explains the results in plain language.",
            (
                "DNS resolution and cache checks against multiple resolvers",
                "Packet loss and latency sampling over a short window",
                "Gateway, adapter, and VPN detection",
                "Plain-English verdict with the next step to try",
            ),
        )
        drivers = PlaceholderPage(
            "Driver checker",
            "Spot drivers that are old, failing, or known to cause instability.",
            "A read-only inventory of installed drivers with versions and dates, compared "
            "against vendor release information to highlight likely candidates.",
            (
                "Inventory of GPU, chipset, network, and storage drivers",
                "Driver date and version comparison against vendor releases",
                "Flags for devices reporting errors in Device Manager",
                "Exportable report for support threads",
            ),
        )
        fixes = PlaceholderPage(
            "Fix library",
            "Community-submitted troubleshooting guides, organized by symptom.",
            "A searchable library of fixes contributed through pull requests. Each entry "
            "links the symptom, the cause, and the steps that actually worked.",
            (
                "Search by error code, symptom, or device",
                "Reviewed entries with a clear cause and step-by-step fix",
                'Upvotes and "this worked for me" feedback',
                "Submit a fix through a pull request or issue form",
            ),
            milestone="v0.3",
        )

        self._pages = {
            "overview": self._overview,
            "analyzer": self._analyzer,
            "network": network,
            "drivers": drivers,
            "fixes": fixes,
        }
        for page in self._pages.values():
            self._stack.addWidget(page)

        self._overview.diagnose_requested.connect(self.show_analysis)
        self.static_ready = self._overview.static_loaded
        self._select("overview")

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

        layout.addWidget(label("WORKSPACE", "navSection"))
        layout.addSpacing(2)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)

        self._nav_overview = self._add_nav(layout, "Overview", "overview", 0)
        self._nav_analyzer = self._add_nav(layout, "Error analyzer", "analyzer", 1)

        layout.addSpacing(14)
        layout.addWidget(label("COMING NEXT", "navSection"))
        layout.addSpacing(2)
        self._add_nav(layout, "Network diagnostics", "network", 2, soon=True)
        self._add_nav(layout, "Driver checker", "drivers", 3, soon=True)
        self._add_nav(layout, "Fix library", "fixes", 4, soon=True)

        self._nav_group.idClicked.connect(lambda index: self._select(self._nav_ids[index]))
        self._nav_ids = {0: "overview", 1: "analyzer", 2: "network", 3: "drivers", 4: "fixes"}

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
        soon: bool = False,
    ) -> QPushButton:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        button = QPushButton(text)
        button.setObjectName("nav")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav_group.addButton(button, index)
        row_layout.addWidget(button, 1)
        if soon:
            tag = label("SOON", "soonTag")
            tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row_layout.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(row)
        return button

    def _select(self, page_id: str) -> None:
        page = self._pages.get(page_id)
        if page is None:
            return
        self._stack.setCurrentWidget(page)
        buttons = {
            "overview": self._nav_overview,
            "analyzer": self._nav_analyzer,
        }
        button = buttons.get(page_id)
        if button is not None:
            button.setChecked(True)
        else:
            self._nav_group.setExclusive(False)
            for nav in self._nav_group.buttons():
                nav.setChecked(False)
            self._nav_group.setExclusive(True)

    def show_analysis(self, text: str) -> None:
        self._analyzer.run_analysis(text)
        self._select("analyzer")
        self._nav_analyzer.setChecked(True)

    def select_page(self, page_id: str) -> None:
        self._select(page_id)

    def analyze_error(self, text: str) -> None:
        self.show_analysis(text)

    def closeEvent(self, event) -> None:
        self._overview.shutdown()
        super().closeEvent(event)
