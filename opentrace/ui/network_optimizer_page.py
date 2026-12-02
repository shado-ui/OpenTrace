"""Network Optimizer page: DNS benchmark/switcher, cache, TCP/MTU inspector, profiles, and dry-run."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..network_optimizer import (
    DNS_PROVIDERS,
    NETWORK_PROFILES,
    NetworkScanSnapshot,
    SpeedTestResult,
    apply_dns_provider,
    apply_network_proposal,
    run_speed_test,
    scan_network_optimizations,
)
from ..optimizer_history import OptimizationProposal, OptimizerHistoryStore
from .widgets import Card, clear_layout, divider, label, page_header, pill, stat_pair

_RISK_PILLS = {
    "low": ("pillLive", "LOW RISK"),
    "medium": ("pillWarning", "MEDIUM RISK"),
    "high": ("pillCritical", "HIGH RISK"),
}


class NetworkOptScanWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        snap = scan_network_optimizations()
        if not self.isInterruptionRequested():
            self.completed.emit(snap)


class SpeedTestWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        res = run_speed_test()
        if not self.isInterruptionRequested():
            self.completed.emit(res)


class NetworkOptimizerPage(QWidget):
    history_changed = Signal()

    def __init__(
        self,
        history_store: OptimizerHistoryStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = history_store or OptimizerHistoryStore()
        self._scan_worker: NetworkOptScanWorker | None = None
        self._speed_worker: SpeedTestWorker | None = None
        self._snapshot: NetworkScanSnapshot | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._dry_run_cb = QCheckBox("Dry-run mode")
        self._dry_run_cb.setChecked(True)
        self._dry_run_cb.setToolTip(
            "Preview exact commands and before/after values without modifying Windows."
        )

        self._speed_btn = QPushButton("Speed test")
        self._speed_btn.setObjectName("ghost")
        self._speed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._speed_btn.clicked.connect(self._run_speed_test)

        self._scan_btn = QPushButton("Scan network")
        self._scan_btn.setObjectName("primary")
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.clicked.connect(self.scan)

        controls = QWidget()
        cl = QHBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)
        cl.addWidget(self._dry_run_cb)
        cl.addWidget(self._speed_btn)
        cl.addWidget(self._scan_btn)

        root.addWidget(
            page_header(
                "Network optimizer",
                "Inspect DNS performance, cache, TCP Auto-Tuning, MTU, and apply reversible network profiles.",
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

        # Profiles + Quick DNS Switcher ---------------------------------------
        profile_card = Card("Profiles & DNS switcher")
        prof_row = QHBoxLayout()
        prof_row.setSpacing(10)
        self._profile_combo = QComboBox()
        for key, title, _ in NETWORK_PROFILES:
            self._profile_combo.addItem(title, key)
        prof_row.addWidget(self._profile_combo, 1)

        apply_prof_btn = QPushButton("Apply profile")
        apply_prof_btn.setObjectName("primary")
        apply_prof_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_prof_btn.clicked.connect(self._apply_selected_profile)
        prof_row.addWidget(apply_prof_btn)
        profile_card.body.addLayout(prof_row)

        self._profile_desc = label(NETWORK_PROFILES[0][2], "detail", wrap=True)
        self._profile_combo.currentIndexChanged.connect(
            lambda idx: self._profile_desc.setText(NETWORK_PROFILES[idx][2])
        )
        profile_card.body.addWidget(self._profile_desc)

        dns_row = QHBoxLayout()
        dns_row.setSpacing(8)
        dns_row.addWidget(label("Switch primary adapter DNS:", "fieldLabel"))
        for key, (title, _) in DNS_PROVIDERS.items():
            btn = QPushButton(title)
            btn.setObjectName("chip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._switch_dns(k))
            dns_row.addWidget(btn)
        dns_row.addStretch(1)
        profile_card.body.addLayout(dns_row)
        content.addWidget(profile_card)

        # Grid: DNS Benchmark + TCP/MTU/Cache --------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        content.addLayout(grid)

        self._dns_card = Card("DNS benchmark")
        self._dns_body = QVBoxLayout()
        self._dns_body.setSpacing(8)
        self._dns_card.body.addLayout(self._dns_body)
        self._dns_card.body.addStretch(1)
        grid.addWidget(self._dns_card, 0, 0)

        self._tcp_card = Card("TCP, MTU & DNS cache")
        self._tcp_body = QVBoxLayout()
        self._tcp_body.setSpacing(8)
        self._tcp_card.body.addLayout(self._tcp_body)
        self._tcp_card.body.addStretch(1)
        grid.addWidget(self._tcp_card, 0, 1)

        # Proposals -----------------------------------------------------------
        self._prop_card = Card("Recommended network optimizations")
        self._prop_body = QVBoxLayout()
        self._prop_body.setSpacing(10)
        self._prop_card.body.addLayout(self._prop_body)
        content.addWidget(self._prop_card)
        content.addStretch(1)

        self._render_empty()

    def _render_empty(self) -> None:
        clear_layout(self._dns_body)
        self._dns_body.addWidget(
            label('Click "Scan network" to benchmark DNS resolvers.', "detail")
        )
        clear_layout(self._tcp_body)
        self._tcp_body.addWidget(label("Waiting for TCP / MTU / DNS cache inspection…", "detail"))
        clear_layout(self._prop_body)
        self._prop_body.addWidget(label("No proposals generated yet.", "detail"))

    def scan(self) -> None:
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return
        self._scan_btn.setEnabled(False)
        self._scan_btn.setText("Scanning…")
        worker = NetworkOptScanWorker(self)
        worker.completed.connect(self._on_scanned)
        worker.finished.connect(worker.deleteLater)
        self._scan_worker = worker
        worker.start()

    def _on_scanned(self, snap: object) -> None:
        self._scan_worker = None
        self._scan_btn.setEnabled(True)
        self._scan_btn.setText("Rescan network")
        if isinstance(snap, NetworkScanSnapshot):
            self.apply_snapshot(snap)

    def apply_snapshot(self, snap: NetworkScanSnapshot) -> None:
        self._snapshot = snap
        self._render_dns(snap)
        self._render_tcp_mtu(snap)
        self._render_proposals(snap)

    def _render_dns(self, snap: NetworkScanSnapshot) -> None:
        clear_layout(self._dns_body)
        for check in snap.dns_benchmarks:
            row = QHBoxLayout()
            row.addWidget(label(f"{check.resolver_name} ({check.resolver_ip})", "fieldLabel"), 1)
            row.addWidget(
                pill(f"{check.latency_ms:.0f} ms", "pillLive")
                if check.success and check.latency_ms is not None
                else pill("FAILED", "pillCritical")
            )
            self._dns_body.addLayout(row)

    def _render_tcp_mtu(self, snap: NetworkScanSnapshot) -> None:
        clear_layout(self._tcp_body)
        stats = QHBoxLayout()
        stats.setSpacing(20)
        stats.addWidget(stat_pair("TCP Auto-Tuning", snap.tcp_global.autotuning_level))
        stats.addWidget(stat_pair("RSS", snap.tcp_global.rss))
        stats.addWidget(stat_pair("DNS Cache", f"{snap.dns_cache.entry_count} names"))
        stats.addStretch(1)
        self._tcp_body.addLayout(stats)

        if snap.mtu_interfaces:
            self._tcp_body.addWidget(divider())
            for iface in snap.mtu_interfaces[:4]:
                row = QHBoxLayout()
                row.addWidget(label(iface.name, "causeText"), 1)
                row.addWidget(label(f"MTU {iface.mtu}", "mono"))
                row.addWidget(
                    pill(
                        iface.state.upper(),
                        "pillLive" if iface.state.lower() == "connected" else "pillNeutral",
                    )
                )
                self._tcp_body.addLayout(row)

    def _render_proposals(self, snap: NetworkScanSnapshot) -> None:
        clear_layout(self._prop_body)
        if not snap.proposals:
            self._prop_body.addWidget(
                label("Network configuration already looks optimal.", "emptyTitle")
            )
            return
        for idx, prop in enumerate(snap.proposals):
            if idx:
                self._prop_body.addWidget(divider())
            top = QHBoxLayout()
            top.addWidget(label(prop.title, "fieldLabel", wrap=True), 1)
            role, rtext = _RISK_PILLS.get(prop.risk, ("pillInfo", prop.risk.upper()))
            top.addWidget(pill(rtext, role))
            top.addWidget(pill("REVERSIBLE" if prop.reversible else "CACHE CLEAR", "pillNeutral"))
            self._prop_body.addLayout(top)
            self._prop_body.addWidget(label(prop.explanation, "causeText", wrap=True))
            self._prop_body.addWidget(
                label(
                    f"Change: {prop.current_value} -> {prop.proposed_value}  |  {prop.command_preview}",
                    "mono",
                    wrap=True,
                )
            )
            btn_row = QHBoxLayout()
            btn = QPushButton(
                "Preview (Dry-Run)" if self._dry_run_cb.isChecked() else "Apply change"
            )
            btn.setObjectName("primary" if prop.compatible else "ghost")
            btn.setEnabled(prop.compatible)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=prop: self._apply_proposal(p))
            btn_row.addWidget(btn)
            if not prop.compatible and prop.compatibility_note:
                btn_row.addWidget(label(prop.compatibility_note, "detail", wrap=True), 1)
            btn_row.addStretch(1)
            self._prop_body.addLayout(btn_row)

    def _apply_proposal(self, proposal: OptimizationProposal) -> None:
        outcome = apply_network_proposal(
            proposal,
            self._history,
            dry_run=self._dry_run_cb.isChecked(),
        )
        QMessageBox.information(self, "Network Optimizer", outcome.message)
        if outcome.success and not outcome.dry_run:
            self.history_changed.emit()
            self.scan()

    def _switch_dns(self, provider_key: str) -> None:
        if self._snapshot is None or self._snapshot.primary_adapter is None:
            QMessageBox.information(
                self,
                "Scan required",
                'Click "Scan network" first so OpenTrace detects your primary adapter.',
            )
            return
        adapter = self._snapshot.primary_adapter
        outcome = apply_dns_provider(
            adapter.name,
            provider_key,
            adapter.dns_servers,
            self._history,
            dry_run=self._dry_run_cb.isChecked(),
        )
        QMessageBox.information(self, "DNS Switcher", outcome.message)
        if outcome.success and not outcome.dry_run:
            self.history_changed.emit()
            self.scan()

    def _apply_selected_profile(self) -> None:
        key = str(self._profile_combo.currentData())
        if self._snapshot is None:
            QMessageBox.information(self, "Scan required", 'Click "Scan network" first.')
            return
        if key == "default":
            self._switch_dns("dhcp")
        elif key in {"dns", "low_latency", "wifi_stability", "ethernet"}:
            self._switch_dns("cloudflare")

    def _run_speed_test(self) -> None:
        if self._speed_worker is not None and self._speed_worker.isRunning():
            return
        self._speed_btn.setEnabled(False)
        self._speed_btn.setText("Testing…")
        worker = SpeedTestWorker(self)
        worker.completed.connect(self._on_speed_done)
        worker.finished.connect(worker.deleteLater)
        self._speed_worker = worker
        worker.start()

    def _on_speed_done(self, res: object) -> None:
        self._speed_worker = None
        self._speed_btn.setEnabled(True)
        self._speed_btn.setText("Speed test")
        if not isinstance(res, SpeedTestResult):
            return
        if res.success:
            QMessageBox.information(
                self,
                "Download Speed Test",
                f"Measured download throughput: {res.download_mbps} Mbps "
                f"({res.bytes_fetched // 1024} KB in {res.elapsed_sec} s).",
            )
        else:
            QMessageBox.warning(self, "Speed test failed", res.error)

    def shutdown(self) -> None:
        for worker in (self._scan_worker, self._speed_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.quit()
                worker.wait(2000)
