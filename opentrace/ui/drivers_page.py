"""Driver checker page: read-only inventory, error flags, and report export."""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..drivers import (
    DriverEntry,
    DriverReport,
    collect_drivers,
    format_drivers_report,
    vendor_support_url,
)
from ..verify import verify_drivers
from .widgets import Card, clear_layout, label, page_header, pill, stat_pair

_STATUS_COLORS = {
    "critical": theme.RED,
    "warning": theme.AMBER,
    "info": theme.ACCENT,
    "ok": theme.TEAL,
}

_STATUS_PILLS = {
    "critical": ("pillCritical", "ERROR"),
    "warning": ("pillWarning", "CHECK"),
    "info": ("pillInfo", "AGED"),
    "ok": ("pillLive", "OK"),
}


class DriverWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        try:
            report = collect_drivers()
        except Exception:
            report = DriverReport()
        if not self.isInterruptionRequested():
            self.completed.emit(report)


class DriversPage(QWidget):
    scan_completed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._worker: DriverWorker | None = None
        self._report: DriverReport | None = None
        self._filtered: list[DriverEntry] = []
        self._category_filter = "All"
        self._filter_buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._status_label = label("Ready to scan", "detail")
        self._copy_button = QPushButton("Copy report")
        self._copy_button.setObjectName("ghost")
        self._copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_button.setEnabled(False)
        self._copy_button.clicked.connect(self._copy_report)

        self._export_button = QPushButton("Export…")
        self._export_button.setObjectName("ghost")
        self._export_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._export_button.setEnabled(False)
        self._export_button.clicked.connect(self._export_report)

        self._scan_button = QPushButton("Scan drivers")
        self._scan_button.setObjectName("primary")
        self._scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_button.clicked.connect(self.scan)

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(10)
        controls_layout.addWidget(self._status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._export_button, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._scan_button, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(
            page_header(
                "Driver checker",
                "Read-only inventory of signed PnP drivers, Device Manager error codes, and aging flags.",
                controls,
            )
        )

        # Summary metrics row -------------------------------------------------
        summary_grid = QGridLayout()
        summary_grid.setHorizontalSpacing(14)
        for col in range(4):
            summary_grid.setColumnStretch(col, 1)

        self._total_val = label("—", "bigValue")
        self._flagged_val = label("—", "bigValue")
        self._errors_val = label("—", "bigValue")
        self._unsigned_val = label("—", "bigValue")

        for col, (title, widget, note) in enumerate(
            (
                ("Drivers scanned", self._total_val, "Installed PnP devices"),
                ("Needs attention", self._flagged_val, "Errors, unsigned, or old"),
                ("Device errors", self._errors_val, "Non-zero ConfigManager code"),
                ("Unsigned", self._unsigned_val, "Missing WHQL signature"),
            )
        ):
            card = Card(title)
            card.body.addWidget(widget)
            card.body.addWidget(label(note, "detail"))
            summary_grid.addWidget(card, 0, col)
        root.addLayout(summary_grid)

        # Filter & table card -------------------------------------------------
        table_card = Card("Installed drivers")
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText(
            "Filter by device name, manufacturer, version, or INF…"
        )
        self._search_input.setMinimumHeight(34)
        self._search_input.textChanged.connect(self._apply_filters)
        filter_row.addWidget(self._search_input, 1)

        for cat in ("All", "Attention", "GPU", "Network", "Storage", "Audio", "USB & Chipset"):
            btn = QPushButton(cat.replace("&", "&&"))
            btn.setObjectName("chip")
            btn.setCheckable(True)
            btn.setChecked(cat == "All")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=cat: self._select_category(c))
            self._filter_buttons[cat] = btn
            filter_row.addWidget(btn)
        table_card.body.addLayout(filter_row)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(
            ["Status", "Device", "Category", "Version", "Date", "Manufacturer"]
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(False)
        self._table.setShowGrid(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        table_card.body.addWidget(self._table, 1)
        root.addWidget(table_card, 1)

        # Detail inspector card -----------------------------------------------
        self._detail_card = Card("Selected driver")
        self._detail_body = QVBoxLayout()
        self._detail_body.setSpacing(8)
        self._detail_card.body.addLayout(self._detail_body)
        root.addWidget(self._detail_card)

        self._render_empty_detail()

    def _render_empty_detail(self) -> None:
        clear_layout(self._detail_body)
        text = (
            'Click "Scan drivers" to inventory installed drivers.'
            if self._report is None
            else "Select any driver row above to inspect its INF file, signer, device ID, and notes."
        )
        self._detail_body.addWidget(label(text, "detail", wrap=True))

    def scan(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._scan_button.setEnabled(False)
        self._scan_button.setText("Scanning…")
        self._status_label.setText("Querying Windows PnP drivers…")

        worker = DriverWorker(self)
        worker.completed.connect(self._on_completed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_finished(self) -> None:
        self._scan_button.setEnabled(True)
        self._scan_button.setText("Rescan")
        self._worker = None

    def _on_completed(self, report: object) -> None:
        if not isinstance(report, DriverReport):
            return
        self.apply_report(report)
        self.scan_completed.emit()

    def apply_report(self, report: DriverReport) -> None:
        """Populate the page from a DriverReport (also used by tests/screenshots)."""
        self._report = report
        self._copy_button.setEnabled(True)
        self._export_button.setEnabled(True)
        self._status_label.setText(f"Scanned {datetime.now().strftime('%H:%M:%S')}")

        self._total_val.setText(str(report.total_count))
        self._flagged_val.setText(str(report.flagged_count))
        self._errors_val.setText(str(report.error_count))
        self._unsigned_val.setText(str(report.unsigned_count))
        self._apply_filters()

    def _select_category(self, category: str) -> None:
        self._category_filter = category
        for name, btn in self._filter_buttons.items():
            btn.setChecked(name == category)
        self._apply_filters()

    def _apply_filters(self) -> None:
        if self._report is None:
            return
        query = self._search_input.text().strip().lower()
        cat = self._category_filter
        filtered: list[DriverEntry] = []
        for entry in self._report.drivers:
            if cat == "Attention" and entry.status == "ok":
                continue
            if cat not in {"All", "Attention"} and entry.category != cat:
                continue
            if query:
                haystack = " ".join(
                    (
                        entry.name,
                        entry.manufacturer,
                        entry.provider,
                        entry.version,
                        entry.inf_name,
                        entry.flag_reason,
                    )
                ).lower()
                if query not in haystack:
                    continue
            filtered.append(entry)

        self._filtered = filtered
        self._populate_table()

    def _populate_table(self) -> None:
        self._table.setRowCount(len(self._filtered))
        for row, entry in enumerate(self._filtered):
            _, status_label = _STATUS_PILLS.get(entry.status, ("pillNeutral", entry.status.upper()))
            status_item = QTableWidgetItem(status_label)
            status_item.setForeground(QColor(_STATUS_COLORS.get(entry.status, theme.TEXT)))
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            items = (
                status_item,
                QTableWidgetItem(entry.name),
                QTableWidgetItem(entry.category),
                QTableWidgetItem(entry.version),
                QTableWidgetItem(entry.driver_date),
                QTableWidgetItem(entry.manufacturer),
            )
            for col, item in enumerate(items):
                self._table.setItem(row, col, item)
            self._table.setRowHeight(row, 34)

        if self._filtered:
            self._table.selectRow(0)
        else:
            self._render_empty_detail()

    def _on_selection_changed(self) -> None:
        selected = self._table.selectionModel().selectedRows()
        if not selected:
            self._render_empty_detail()
            return
        row = selected[0].row()
        if row < 0 or row >= len(self._filtered):
            return
        self._render_detail(self._filtered[row])

    def _render_detail(self, entry: DriverEntry) -> None:
        clear_layout(self._detail_body)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label(entry.name, "gpuName", wrap=True), 1)
        role, badge_text = _STATUS_PILLS.get(entry.status, ("pillNeutral", entry.status.upper()))
        top.addWidget(pill(badge_text, role))
        if entry.is_signed is True:
            top.addWidget(pill("SIGNED", "pillNeutral"))
        elif entry.is_signed is False:
            top.addWidget(pill("UNSIGNED", "pillWarning"))
        self._detail_body.addLayout(top)

        if entry.flag_reason:
            self._detail_body.addWidget(label(entry.flag_reason, "resultSummary", wrap=True))
        if entry.recommendation:
            self._detail_body.addWidget(
                label(f"Suggested action: {entry.recommendation}", "fixText", wrap=True)
            )

        meta = QHBoxLayout()
        meta.setSpacing(24)
        meta.addWidget(stat_pair("Version", entry.version))
        meta.addWidget(stat_pair("Date", entry.driver_date))
        meta.addWidget(stat_pair("INF", entry.inf_name or "—"))
        meta.addWidget(stat_pair("Signer", entry.signer or entry.provider or "—"))
        meta.addStretch(1)
        self._detail_body.addLayout(meta)

        if entry.device_id:
            self._detail_body.addWidget(
                label(f"Device ID: {entry.device_id}", "mono", wrap=True, selectable=True)
            )

        actions = QHBoxLayout()
        actions.setSpacing(8)
        vendor = vendor_support_url(entry.manufacturer, entry.name)
        if vendor is not None:
            vendor_label, vendor_url = vendor
            vendor_btn = QPushButton(f"Official downloads: {vendor_label}")
            vendor_btn.setObjectName("ghost")
            vendor_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            vendor_btn.clicked.connect(
                lambda _=False, u=vendor_url: QDesktopServices.openUrl(QUrl(u))
            )
            actions.addWidget(vendor_btn)

        verify_btn = QPushButton("Verify device status")
        verify_btn.setObjectName("ghost")
        verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        verify_result = label("", "detail", wrap=True)
        verify_btn.clicked.connect(
            lambda _=False, target=entry.device_id or entry.name, out=verify_result: (
                self._verify_selected(target, out)
            )
        )
        actions.addWidget(verify_btn)
        actions.addStretch(1)
        self._detail_body.addLayout(actions)
        self._detail_body.addWidget(verify_result)

    def _verify_selected(self, target: str, output_label) -> None:
        res = verify_drivers(target)
        prefix = "RESOLVED" if res.resolved else "STILL FAILING"
        output_label.setText(f"[{prefix}] {res.headline} — {res.detail}")

    def _copy_report(self) -> None:
        if self._report is None:
            return
        QGuiApplication.clipboard().setText(format_drivers_report(self._report))
        self._copy_button.setText("Copied")

        def restore() -> None:
            with contextlib.suppress(RuntimeError):
                self._copy_button.setText("Copy report")

        QTimer.singleShot(1600, restore)

    def _export_report(self) -> None:
        if self._report is None:
            return
        default_name = f"opentrace-drivers-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Driver Report",
            default_name,
            "Markdown (*.md);;Text files (*.txt)",
        )
        if not path_str:
            return
        Path(path_str).write_text(format_drivers_report(self._report), encoding="utf-8")

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.quit()
            worker.wait(3000)
