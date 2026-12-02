"""Network diagnostics page: adapter, latency, packet loss, and DNS checks."""

from __future__ import annotations

import contextlib
from datetime import datetime

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIntValidator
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
from ..network import (
    DEFAULT_DNS_TEST_HOST,
    NetworkReport,
    PortCheckResult,
    TracerouteHop,
    format_network_report,
    run_network_diagnostics,
    run_traceroute,
    test_tcp_port,
)
from .widgets import (
    Card,
    clear_layout,
    divider,
    label,
    page_header,
    pill,
    stat_pair,
)

_VERDICT_PILLS = {
    "live": ("pillLive", "●  HEALTHY"),
    "warning": ("pillWarning", "WARNING"),
    "critical": ("pillCritical", "ISSUE DETECTED"),
}


class NetworkWorker(QThread):
    completed = Signal(object)

    def __init__(self, target_host: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._target_host = target_host

    def run(self) -> None:
        try:
            report = run_network_diagnostics(
                self._target_host,
                is_cancelled=self.isInterruptionRequested,
            )
        except Exception:
            report = NetworkReport(target_host=self._target_host)
        if not self.isInterruptionRequested():
            self.completed.emit(report)


class PortWorker(QThread):
    completed = Signal(object)

    def __init__(self, host: str, port: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._host = host
        self._port = port

    def run(self) -> None:
        res = test_tcp_port(self._host, self._port)
        if not self.isInterruptionRequested():
            self.completed.emit(res)


class TracerouteWorker(QThread):
    completed = Signal(object)

    def __init__(self, host: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._host = host

    def run(self) -> None:
        hops = run_traceroute(self._host)
        if not self.isInterruptionRequested():
            self.completed.emit(hops)


class NetworkPage(QWidget):
    scan_completed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._worker: NetworkWorker | None = None
        self._port_worker: PortWorker | None = None
        self._trace_worker: TracerouteWorker | None = None
        self._report: NetworkReport | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(16)

        self._status_label = label("Ready to scan", "detail")
        self._copy_button = QPushButton("Copy report")
        self._copy_button.setObjectName("ghost")
        self._copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_button.setEnabled(False)
        self._copy_button.clicked.connect(self._copy_report)

        self._run_button = QPushButton("Run check")
        self._run_button.setObjectName("primary")
        self._run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run_button.clicked.connect(self.run_check)

        controls = QWidget()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(10)
        controls_layout.addWidget(self._status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._copy_button, 0, Qt.AlignmentFlag.AlignVCenter)
        controls_layout.addWidget(self._run_button, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(
            page_header(
                "Network diagnostics",
                "Find out whether the problem is your adapter, router, ISP, or DNS — explained in plain English.",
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

        # Target input card ---------------------------------------------------
        target_card = Card("Target & DNS test")
        target_row = QHBoxLayout()
        target_row.setSpacing(10)
        self._host_input = QLineEdit()
        self._host_input.setText(DEFAULT_DNS_TEST_HOST)
        self._host_input.setPlaceholderText("Hostname to test DNS against (e.g. example.com)")
        self._host_input.setMinimumHeight(36)
        self._host_input.returnPressed.connect(self.run_check)
        target_row.addWidget(self._host_input, 1)

        for sample in ("example.com", "github.com", "microsoft.com"):
            chip = QPushButton(sample)
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, host=sample: self._set_host_and_run(host))
            target_row.addWidget(chip)

        self._port_input = QLineEdit("443")
        self._port_input.setFixedWidth(74)
        self._port_input.setMinimumHeight(36)
        self._port_input.setValidator(QIntValidator(1, 65535, self))
        target_row.addWidget(self._port_input)

        self._port_btn = QPushButton("Test port")
        self._port_btn.setObjectName("ghost")
        self._port_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._port_btn.clicked.connect(self._run_port_test)
        target_row.addWidget(self._port_btn)

        self._trace_btn = QPushButton("Traceroute")
        self._trace_btn.setObjectName("ghost")
        self._trace_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._trace_btn.clicked.connect(self._run_traceroute)
        target_row.addWidget(self._trace_btn)

        target_card.body.addLayout(target_row)
        self._toolkit_result = label("", "mono", wrap=True)
        self._toolkit_result.hide()
        target_card.body.addWidget(self._toolkit_result)
        content.addWidget(target_card)

        # Verdict card --------------------------------------------------------
        self._verdict_card = Card("Plain-English verdict")
        self._verdict_body = QVBoxLayout()
        self._verdict_body.setSpacing(10)
        self._verdict_card.body.addLayout(self._verdict_body)
        content.addWidget(self._verdict_card)

        # Details grid --------------------------------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        content.addLayout(grid)

        self._ping_card = Card("Latency & packet loss")
        self._ping_body = QVBoxLayout()
        self._ping_body.setSpacing(10)
        self._ping_card.body.addLayout(self._ping_body)
        self._ping_card.body.addStretch(1)
        grid.addWidget(self._ping_card, 0, 0)

        self._dns_card = Card("DNS resolution")
        self._dns_body = QVBoxLayout()
        self._dns_body.setSpacing(10)
        self._dns_card.body.addLayout(self._dns_body)
        self._dns_card.body.addStretch(1)
        grid.addWidget(self._dns_card, 0, 1)

        self._adapters_card = Card("Active adapters & routing")
        self._adapters_body = QVBoxLayout()
        self._adapters_body.setSpacing(10)
        self._adapters_card.body.addLayout(self._adapters_body)
        content.addWidget(self._adapters_card)

        self._wifi_card = Card("Wi-Fi signal & active connections")
        self._wifi_body = QVBoxLayout()
        self._wifi_body.setSpacing(8)
        self._wifi_card.body.addLayout(self._wifi_body)
        content.addWidget(self._wifi_card)

        content.addStretch(1)
        self._render_empty()

    def _set_host_and_run(self, host: str) -> None:
        self._host_input.setText(host)
        self.run_check()

    def _render_empty(self) -> None:
        clear_layout(self._verdict_body)
        self._verdict_body.addWidget(label("No network check run yet", "emptyTitle"))
        self._verdict_body.addWidget(
            label(
                'Click "Run check" to inspect local adapters, ping your gateway and public resolvers, '
                "and compare Windows DNS against Cloudflare, Google, and Quad9.",
                "emptyText",
                wrap=True,
            )
        )
        clear_layout(self._ping_body)
        self._ping_body.addWidget(label("Waiting for latency sampling…", "detail"))
        clear_layout(self._dns_body)
        self._dns_body.addWidget(label("Waiting for DNS comparison…", "detail"))
        clear_layout(self._adapters_body)
        self._adapters_body.addWidget(label("Waiting for adapter inspection…", "detail"))
        clear_layout(self._wifi_body)
        self._wifi_body.addWidget(label("Waiting for Wi-Fi and socket summary…", "detail"))

    def run_check(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        host = self._host_input.text().strip() or DEFAULT_DNS_TEST_HOST
        self._run_button.setEnabled(False)
        self._run_button.setText("Checking…")
        self._status_label.setText("Pinging gateway, DNS, and adapters…")

        worker = NetworkWorker(host, self)
        worker.completed.connect(self._on_completed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_finished(self) -> None:
        self._run_button.setEnabled(True)
        self._run_button.setText("Run check")
        self._worker = None

    def _on_completed(self, report: object) -> None:
        if not isinstance(report, NetworkReport):
            return
        self.apply_report(report)
        self.scan_completed.emit()

    def apply_report(self, report: NetworkReport) -> None:
        """Render a NetworkReport into the UI (also used for deterministic screenshots/tests)."""
        self._report = report
        self._copy_button.setEnabled(True)
        self._status_label.setText(f"Checked {datetime.now().strftime('%H:%M:%S')}")

        self._render_verdict(report)
        self._render_pings(report)
        self._render_dns(report)
        self._render_adapters(report)
        self._render_wifi_and_connections(report)

    def _render_verdict(self, report: NetworkReport) -> None:
        clear_layout(self._verdict_body)
        verdict = report.verdict
        role, badge_text = _VERDICT_PILLS.get(
            verdict.severity, ("pillInfo", verdict.severity.upper())
        )

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(pill(badge_text, role))
        if report.vpn_detected:
            top.addWidget(pill("VPN ACTIVE", "pillInfo"))
        top.addStretch(1)
        self._verdict_body.addLayout(top)

        self._verdict_body.addWidget(label(verdict.title, "resultTitle", wrap=True))
        self._verdict_body.addWidget(label(verdict.summary, "resultSummary", wrap=True))

        if verdict.next_steps:
            self._verdict_body.addWidget(label("RECOMMENDED NEXT STEPS", "sectionLabel"))
            for number, step in enumerate(verdict.next_steps, start=1):
                row = QWidget()
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(12)
                badge = label(str(number), "stepBadge")
                badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                badge.setFixedSize(22, 22)
                row_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
                row_layout.addWidget(label(step, "fixText", wrap=True), 1)
                self._verdict_body.addWidget(row)

    def _render_pings(self, report: NetworkReport) -> None:
        clear_layout(self._ping_body)
        if not report.pings:
            self._ping_body.addWidget(label("No ping targets were tested.", "detail"))
            return

        for index, ping in enumerate(report.pings):
            if index:
                self._ping_body.addWidget(divider())
            header = QHBoxLayout()
            header.setSpacing(8)
            header.addWidget(label(f"{ping.label}  ·  {ping.target}", "fieldLabel"))
            header.addStretch(1)
            if ping.received == 0:
                header.addWidget(pill("UNREACHABLE", "pillCritical"))
            elif ping.loss_percent > 0:
                header.addWidget(pill(f"{ping.loss_percent:.0f}% LOSS", "pillWarning"))
            else:
                header.addWidget(pill("0% LOSS", "pillLive"))
            self._ping_body.addLayout(header)

            stats = QHBoxLayout()
            stats.setSpacing(22)
            stats.addWidget(
                stat_pair("Average", f"{ping.avg_ms:.1f} ms" if ping.avg_ms is not None else "—")
            )
            stats.addWidget(
                stat_pair(
                    "Min / Max",
                    f"{ping.min_ms:.0f} / {ping.max_ms:.0f} ms"
                    if ping.min_ms is not None and ping.max_ms is not None
                    else "—",
                )
            )
            stats.addWidget(
                stat_pair(
                    "Jitter", f"{ping.jitter_ms:.1f} ms" if ping.jitter_ms is not None else "—"
                )
            )
            stats.addWidget(stat_pair("Replies", f"{ping.received}/{ping.sent}"))
            stats.addStretch(1)
            self._ping_body.addLayout(stats)
            if ping.error:
                self._ping_body.addWidget(label(ping.error, "detail", wrap=True))

    def _render_dns(self, report: NetworkReport) -> None:
        clear_layout(self._dns_body)
        if not report.dns_checks:
            self._dns_body.addWidget(label("No DNS checks ran.", "detail"))
            return

        for index, check in enumerate(report.dns_checks):
            if index:
                self._dns_body.addWidget(divider())
            row = QHBoxLayout()
            row.setSpacing(10)
            left = QVBoxLayout()
            left.setSpacing(2)
            left.addWidget(label(f"{check.resolver_name} ({check.resolver_ip})", "fieldLabel"))
            detail_text = (
                f"Resolved to {', '.join(check.addresses[:2])}"
                if check.success
                else (check.error or "Failed")
            )
            left.addWidget(label(detail_text, "mono", wrap=True))
            row.addLayout(left, 1)

            right_pill = (
                pill(
                    f"{check.latency_ms:.0f} ms" if check.latency_ms is not None else "OK",
                    "pillLive",
                )
                if check.success
                else pill("FAILED", "pillCritical")
            )
            row.addWidget(right_pill, 0, Qt.AlignmentFlag.AlignVCenter)
            self._dns_body.addLayout(row)

    def _render_adapters(self, report: NetworkReport) -> None:
        clear_layout(self._adapters_body)
        visible = [a for a in report.adapters if a.status.lower() == "up" or a.ipv4 or a.gateways]
        if not visible:
            visible = list(report.adapters[:4])

        if not visible:
            self._adapters_body.addWidget(
                label("No network adapters reported by Windows.", "detail")
            )
            return

        for index, adapter in enumerate(visible):
            if index:
                self._adapters_body.addWidget(divider())
            top = QHBoxLayout()
            top.setSpacing(8)
            top.addWidget(label(adapter.name, "gpuName"))
            if adapter.description and adapter.description != adapter.name:
                top.addWidget(label(adapter.description, "detail", wrap=True), 1)
            else:
                top.addStretch(1)
            if adapter.is_vpn:
                top.addWidget(pill("VPN", "pillInfo"))
            elif adapter.is_virtual:
                top.addWidget(pill("VIRTUAL", "pillNeutral"))
            is_up = adapter.status.lower() == "up"
            top.addWidget(pill(adapter.status.upper(), "pillLive" if is_up else "pillNeutral"))
            self._adapters_body.addLayout(top)

            stats = QHBoxLayout()
            stats.setSpacing(24)
            stats.addWidget(stat_pair("IPv4", ", ".join(adapter.ipv4) or "—"))
            stats.addWidget(stat_pair("Gateway", ", ".join(adapter.gateways) or "—"))
            stats.addWidget(stat_pair("DNS servers", ", ".join(adapter.dns_servers) or "—"))
            stats.addWidget(stat_pair("Link speed", adapter.link_speed or "—"))
            stats.addStretch(1)
            self._adapters_body.addLayout(stats)

    def _copy_report(self) -> None:
        if self._report is None:
            return
        QGuiApplication.clipboard().setText(format_network_report(self._report))
        self._copy_button.setText("Copied")

        def restore() -> None:
            with contextlib.suppress(RuntimeError):
                self._copy_button.setText("Copy report")

        QTimer.singleShot(1600, restore)

    def _render_wifi_and_connections(self, report: NetworkReport) -> None:
        clear_layout(self._wifi_body)
        wifi = report.wifi
        conn = report.connections
        stats = QHBoxLayout()
        stats.setSpacing(24)
        if wifi.connected:
            stats.addWidget(stat_pair("Wi-Fi SSID", wifi.ssid))
            stats.addWidget(
                stat_pair(
                    "Signal", f"{wifi.signal_percent}%" if wifi.signal_percent is not None else "—"
                )
            )
            stats.addWidget(
                stat_pair("Channel / Radio", f"Ch {wifi.channel or '?'} · {wifi.radio_type or '—'}")
            )
        else:
            stats.addWidget(stat_pair("Wi-Fi", "Not connected"))
        stats.addWidget(stat_pair("Established TCP", str(conn.established)))
        stats.addWidget(stat_pair("Listening ports", str(conn.listening)))
        stats.addWidget(
            stat_pair(
                "Traffic (Rx / Tx)",
                f"{format_bytes(conn.bytes_recv)} / {format_bytes(conn.bytes_sent)}",
            )
        )
        stats.addStretch(1)
        self._wifi_body.addLayout(stats)

    def _run_port_test(self) -> None:
        if self._port_worker is not None and self._port_worker.isRunning():
            return
        host = self._host_input.text().strip() or DEFAULT_DNS_TEST_HOST
        port = int(self._port_input.text().strip() or "443")
        self._port_btn.setEnabled(False)
        self._toolkit_result.setText(f"Testing TCP {host}:{port}…")
        self._toolkit_result.show()
        worker = PortWorker(host, port, self)
        worker.completed.connect(self._on_port_result)
        worker.finished.connect(worker.deleteLater)
        self._port_worker = worker
        worker.start()

    def _on_port_result(self, result: object) -> None:
        self._port_worker = None
        self._port_btn.setEnabled(True)
        if not isinstance(result, PortCheckResult):
            return
        if result.reachable:
            self._toolkit_result.setText(
                f"TCP {result.host}:{result.port} is REACHABLE ({result.latency_ms} ms)"
            )
        else:
            self._toolkit_result.setText(f"TCP {result.host}:{result.port} FAILED ({result.error})")

    def _run_traceroute(self) -> None:
        if self._trace_worker is not None and self._trace_worker.isRunning():
            return
        host = self._host_input.text().strip() or DEFAULT_DNS_TEST_HOST
        self._trace_btn.setEnabled(False)
        self._toolkit_result.setText(f"Running traceroute to {host} (up to 12 hops)…")
        self._toolkit_result.show()
        worker = TracerouteWorker(host, self)
        worker.completed.connect(self._on_traceroute_result)
        worker.finished.connect(worker.deleteLater)
        self._trace_worker = worker
        worker.start()

    def _on_traceroute_result(self, hops: object) -> None:
        self._trace_worker = None
        self._trace_btn.setEnabled(True)
        if not isinstance(hops, tuple) or not hops:
            self._toolkit_result.setText("Traceroute returned no hops.")
            return
        lines = []
        for hop in hops:
            if not isinstance(hop, TracerouteHop):
                continue
            if hop.timed_out:
                lines.append(f"#{hop.hop}: * (timed out)")
            else:
                rtts = "/".join(f"{ms:.0f}ms" for ms in hop.rtts_ms) or "—"
                lines.append(f"#{hop.hop}: {hop.address} ({rtts})")
        self._toolkit_result.setText("  |  ".join(lines))

    def shutdown(self) -> None:
        for worker in (self._worker, self._port_worker, self._trace_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.quit()
                worker.wait(2500)
