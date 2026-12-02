"""System Health page: Disk SMART, battery wear, startup apps, services, USB, and plugins."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..hardware import format_bytes
from ..health import SystemHealthReport, collect_system_health
from ..plugins import (
    PluginCheckResult,
    default_plugins_dir,
    run_all_plugins,
    write_sample_plugin,
)
from .widgets import Card, clear_layout, divider, label, page_header, pill, stat_pair

_STATUS_PILLS = {
    "live": ("pillLive", "HEALTHY"),
    "ok": ("pillLive", "OK"),
    "warning": ("pillWarning", "WARNING"),
    "critical": ("pillCritical", "CRITICAL"),
    "info": ("pillInfo", "INFO"),
    "neutral": ("pillNeutral", "N/A"),
}


class HealthWorker(QThread):
    completed = Signal(object, object)

    def run(self) -> None:
        try:
            report = collect_system_health()
        except Exception:
            report = SystemHealthReport()
        try:
            plugins = run_all_plugins()
        except Exception:
            plugins = ()
        if not self.isInterruptionRequested():
            self.completed.emit(report, plugins)


class HealthPage(QWidget):
    scan_completed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._worker: HealthWorker | None = None
        self._report: SystemHealthReport | None = None
        self._plugins: tuple[PluginCheckResult, ...] = ()

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._status_label = label("Ready to scan", "detail")
        self._scan_button = QPushButton("Scan system health")
        self._scan_button.setObjectName("primary")
        self._scan_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_button.clicked.connect(self.scan)

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(10)
        controls_layout.addWidget(self._status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._scan_button, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(
            page_header(
                "System health",
                "Check drive SMART reliability, battery wear, boot startup apps, stopped automatic services, USB devices, and plugins.",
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

        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(14)
        top_grid.setVerticalSpacing(14)
        top_grid.setColumnStretch(0, 3)
        top_grid.setColumnStretch(1, 2)
        content.addLayout(top_grid)

        self._disk_card = Card("Disk SMART & reliability")
        self._disk_body = QVBoxLayout()
        self._disk_body.setSpacing(10)
        self._disk_card.body.addLayout(self._disk_body)
        self._disk_card.body.addStretch(1)
        top_grid.addWidget(self._disk_card, 0, 0)

        self._battery_card = Card("Battery health")
        self._battery_body = QVBoxLayout()
        self._battery_body.setSpacing(10)
        self._battery_card.body.addLayout(self._battery_body)
        self._battery_card.body.addStretch(1)
        top_grid.addWidget(self._battery_card, 0, 1)

        mid_grid = QGridLayout()
        mid_grid.setHorizontalSpacing(14)
        mid_grid.setVerticalSpacing(14)
        mid_grid.setColumnStretch(0, 1)
        mid_grid.setColumnStretch(1, 1)
        content.addLayout(mid_grid)

        self._services_card = Card("Windows services health")
        self._svc_filter = QLineEdit()
        self._svc_filter.setPlaceholderText("Filter services by name or status…")
        self._svc_filter.textChanged.connect(self._render_services)
        self._services_card.body.addWidget(self._svc_filter)
        self._services_body = QVBoxLayout()
        self._services_body.setSpacing(8)
        self._services_card.body.addLayout(self._services_body)
        self._services_card.body.addStretch(1)
        mid_grid.addWidget(self._services_card, 0, 0)

        self._startup_card = Card("Startup applications")
        self._startup_body = QVBoxLayout()
        self._startup_body.setSpacing(8)
        self._startup_card.body.addLayout(self._startup_body)
        self._startup_card.body.addStretch(1)
        mid_grid.addWidget(self._startup_card, 0, 1)

        bot_grid = QGridLayout()
        bot_grid.setHorizontalSpacing(14)
        bot_grid.setVerticalSpacing(14)
        bot_grid.setColumnStretch(0, 1)
        bot_grid.setColumnStretch(1, 1)
        content.addLayout(bot_grid)

        self._usb_card = Card("USB devices")
        self._usb_body = QVBoxLayout()
        self._usb_body.setSpacing(8)
        self._usb_card.body.addLayout(self._usb_body)
        self._usb_card.body.addStretch(1)
        bot_grid.addWidget(self._usb_card, 0, 0)

        self._plugins_card = Card("Diagnostic plugins")
        plugin_actions = QHBoxLayout()
        plugin_actions.addWidget(label(f"Folder: {default_plugins_dir()}", "detail", wrap=True), 1)
        sample_btn = QPushButton("Create sample plugin")
        sample_btn.setObjectName("ghost")
        sample_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sample_btn.clicked.connect(self._create_sample_plugin)
        plugin_actions.addWidget(sample_btn)
        self._plugins_card.body.addLayout(plugin_actions)
        self._plugins_body = QVBoxLayout()
        self._plugins_body.setSpacing(8)
        self._plugins_card.body.addLayout(self._plugins_body)
        self._plugins_card.body.addStretch(1)
        bot_grid.addWidget(self._plugins_card, 0, 1)

        content.addStretch(1)
        self._render_empty()

    def _render_empty(self) -> None:
        clear_layout(self._disk_body)
        self._disk_body.addWidget(
            label('Click "Scan system health" to read drive SMART counters.', "detail")
        )
        clear_layout(self._battery_body)
        self._battery_body.addWidget(label("Waiting for battery check…", "detail"))
        clear_layout(self._services_body)
        self._services_body.addWidget(label("Waiting for services check…", "detail"))
        clear_layout(self._startup_body)
        self._startup_body.addWidget(label("Waiting for startup scan…", "detail"))
        clear_layout(self._usb_body)
        self._usb_body.addWidget(label("Waiting for USB scan…", "detail"))
        clear_layout(self._plugins_body)
        self._plugins_body.addWidget(label("No plugins executed yet.", "detail"))

    def scan(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._scan_button.setEnabled(False)
        self._scan_button.setText("Scanning…")
        self._status_label.setText("Scanning disks, battery, services, and USB…")
        worker = HealthWorker(self)
        worker.completed.connect(self._on_completed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_finished(self) -> None:
        self._scan_button.setEnabled(True)
        self._scan_button.setText("Rescan")
        self._worker = None

    def _on_completed(self, report: object, plugins: object) -> None:
        if not isinstance(report, SystemHealthReport):
            return
        plugin_tuple = plugins if isinstance(plugins, tuple) else ()
        self.apply_report(report, plugin_tuple)
        self.scan_completed.emit()

    def apply_report(
        self,
        report: SystemHealthReport,
        plugins: tuple[PluginCheckResult, ...] = (),
    ) -> None:
        self._report = report
        self._plugins = plugins
        self._status_label.setText(f"Scanned {datetime.now().strftime('%H:%M:%S')}")
        self._render_disks(report)
        self._render_battery(report)
        self._render_services()
        self._render_startup(report)
        self._render_usb(report)
        self._render_plugins(plugins)

    def _render_disks(self, report: SystemHealthReport) -> None:
        clear_layout(self._disk_body)
        if not report.disks:
            self._disk_body.addWidget(label("No physical drives reported.", "detail"))
            return
        for index, disk in enumerate(report.disks):
            if index:
                self._disk_body.addWidget(divider())
            top = QHBoxLayout()
            top.addWidget(label(disk.name, "gpuName", wrap=True), 1)
            role, text = _STATUS_PILLS.get(disk.status, ("pillInfo", disk.health_status))
            top.addWidget(pill(disk.health_status.upper() if disk.health_status else text, role))
            self._disk_body.addLayout(top)

            stats = QHBoxLayout()
            stats.setSpacing(20)
            stats.addWidget(stat_pair("Type", f"{disk.media_type} · {disk.bus_type}"))
            stats.addWidget(stat_pair("Capacity", format_bytes(disk.size_bytes)))
            stats.addWidget(
                stat_pair(
                    "Temp", f"{disk.temperature_c} °C" if disk.temperature_c is not None else "—"
                )
            )
            stats.addWidget(
                stat_pair("Wear", f"{disk.wear_percent}%" if disk.wear_percent is not None else "—")
            )
            stats.addWidget(
                stat_pair(
                    "Hours", f"{disk.power_on_hours:,}" if disk.power_on_hours is not None else "—"
                )
            )
            stats.addStretch(1)
            self._disk_body.addLayout(stats)
            if disk.note:
                self._disk_body.addWidget(label(disk.note, "detail", wrap=True))

    def _render_battery(self, report: SystemHealthReport) -> None:
        clear_layout(self._battery_body)
        bat = report.battery
        if not bat.present:
            self._battery_body.addWidget(label("No battery detected", "gpuName"))
            self._battery_body.addWidget(
                label(
                    "This appears to be a desktop PC or an AC-only device without a smart battery.",
                    "detail",
                    wrap=True,
                )
            )
            return
        top = QHBoxLayout()
        top.addWidget(label(bat.name, "gpuName", wrap=True), 1)
        role, text = _STATUS_PILLS.get(bat.status, ("pillInfo", "ACTIVE"))
        top.addWidget(pill(text, role))
        self._battery_body.addLayout(top)

        stats = QHBoxLayout()
        stats.setSpacing(20)
        stats.addWidget(
            stat_pair("Charge", f"{bat.charge_percent}%" if bat.charge_percent is not None else "—")
        )
        stats.addWidget(
            stat_pair(
                "Health", f"{bat.health_percent:.1f}%" if bat.health_percent is not None else "—"
            )
        )
        stats.addWidget(
            stat_pair("Wear", f"{bat.wear_percent:.1f}%" if bat.wear_percent is not None else "—")
        )
        stats.addWidget(
            stat_pair("Cycles", str(bat.cycle_count) if bat.cycle_count is not None else "—")
        )
        stats.addStretch(1)
        self._battery_body.addLayout(stats)
        if bat.design_capacity_mwh and bat.full_charge_capacity_mwh:
            self._battery_body.addWidget(
                label(
                    f"Full charge {bat.full_charge_capacity_mwh:,} mWh / Design {bat.design_capacity_mwh:,} mWh · {bat.status_text}",
                    "detail",
                    wrap=True,
                )
            )

    def _render_services(self) -> None:
        clear_layout(self._services_body)
        if self._report is None:
            return
        q = self._svc_filter.text().strip().lower()
        matches = [
            s
            for s in self._report.services
            if not q or q in s.name.lower() or q in s.display_name.lower() or q in s.state.lower()
        ]
        stopped_auto = self._report.stopped_auto_services
        self._services_body.addWidget(
            label(
                f"{len(self._report.services)} services scanned · {len(stopped_auto)} automatic service(s) stopped",
                "detail",
            )
        )
        for svc in matches[:12]:
            row = QHBoxLayout()
            row.addWidget(label(f"{svc.display_name} ({svc.name})", "causeText", wrap=True), 1)
            if svc.flagged:
                row.addWidget(pill("AUTO STOPPED", "pillWarning"))
            elif svc.state.lower() == "running":
                row.addWidget(pill("RUNNING", "pillLive"))
            else:
                row.addWidget(pill(svc.state.upper(), "pillNeutral"))
            self._services_body.addLayout(row)

    def _render_startup(self, report: SystemHealthReport) -> None:
        clear_layout(self._startup_body)
        if not report.startup_items:
            self._startup_body.addWidget(label("No HKCU/HKLM Run entries detected.", "detail"))
            return
        self._startup_body.addWidget(
            label(f"{len(report.startup_items)} registry boot item(s) detected", "detail")
        )
        for item in report.startup_items[:12]:
            row = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(1)
            col.addWidget(label(item.name, "fieldLabel"))
            col.addWidget(label(item.command, "mono", wrap=True))
            row.addLayout(col, 1)
            row.addWidget(pill(item.location, "pillNeutral"), 0, Qt.AlignmentFlag.AlignTop)
            self._startup_body.addLayout(row)

    def _render_usb(self, report: SystemHealthReport) -> None:
        clear_layout(self._usb_body)
        if not report.usb_devices:
            self._usb_body.addWidget(label("No USB devices reported.", "detail"))
            return
        errored = sum(1 for d in report.usb_devices if d.error_code != 0)
        self._usb_body.addWidget(
            label(f"{len(report.usb_devices)} USB device(s) · {errored} error(s)", "detail")
        )
        for dev in report.usb_devices[:10]:
            row = QHBoxLayout()
            row.addWidget(label(dev.name, "causeText", wrap=True), 1)
            if dev.error_code:
                row.addWidget(pill(f"CODE {dev.error_code}", "pillCritical"))
            else:
                row.addWidget(pill("OK", "pillLive"))
            self._usb_body.addLayout(row)

    def _render_plugins(self, plugins: tuple[PluginCheckResult, ...]) -> None:
        clear_layout(self._plugins_body)
        if not plugins:
            self._plugins_body.addWidget(
                label(
                    "No plugins found. Click 'Create sample plugin' to drop a starter module in your plugins folder.",
                    "detail",
                    wrap=True,
                )
            )
            return
        for plugin in plugins:
            row = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(f"{plugin.name} v{plugin.version}", "fieldLabel"))
            col.addWidget(label(plugin.summary, "detail", wrap=True))
            row.addLayout(col, 1)
            role, text = _STATUS_PILLS.get(plugin.status, ("pillInfo", plugin.status.upper()))
            row.addWidget(pill(text, role), 0, Qt.AlignmentFlag.AlignTop)
            self._plugins_body.addLayout(row)

    def _create_sample_plugin(self) -> None:
        write_sample_plugin()
        self.scan()

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.quit()
            worker.wait(3000)
