"""Optimization Center: unified Scan -> Analyze -> Review -> Apply -> Verify workflow and rollback history."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..network_optimizer import (
    NetworkScanSnapshot,
    apply_network_proposal,
    rollback_network_record,
    scan_network_optimizations,
)
from ..optimizer_history import (
    OptimizationProposal,
    OptimizationRecord,
    OptimizerHistoryStore,
)
from ..system_optimizer import (
    SystemScanSnapshot,
    apply_system_proposal,
    rollback_system_record,
    scan_system_optimizations,
)
from ..verify import verify_dns
from .widgets import Card, clear_layout, divider, label, page_header, pill


class CenterScanWorker(QThread):
    completed = Signal(object, object)

    def run(self) -> None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_net = pool.submit(scan_network_optimizations)
            fut_sys = pool.submit(scan_system_optimizations)
            net = fut_net.result()
            sys_snap = fut_sys.result()
        if not self.isInterruptionRequested():
            self.completed.emit(net, sys_snap)


class OptimizationCenterPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(
        self,
        history_store: OptimizerHistoryStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = history_store or OptimizerHistoryStore()
        self._worker: CenterScanWorker | None = None
        self._net_snap: NetworkScanSnapshot | None = None
        self._sys_snap: SystemScanSnapshot | None = None
        self._proposal_checks: list[tuple[QCheckBox, OptimizationProposal]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._dry_run_cb = QCheckBox("Dry-run mode")
        self._dry_run_cb.setChecked(True)
        self._dry_run_cb.setToolTip("Preview proposed optimizations without modifying Windows.")

        self._verify_btn = QPushButton("Verify DNS && scores")
        self._verify_btn.setObjectName("ghost")
        self._verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._verify_btn.clicked.connect(self._verify_all)

        self._scan_btn = QPushButton("1. Scan all")
        self._scan_btn.setObjectName("primary")
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.clicked.connect(self.scan_all)

        controls = QWidget()
        cl = QHBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)
        cl.addWidget(self._dry_run_cb)
        cl.addWidget(self._verify_btn)
        cl.addWidget(self._scan_btn)

        root.addWidget(
            page_header(
                "Optimization center",
                "Scan → Analyze → Review → Apply → Verify. Every change is explained, risk-tagged, and reversible where supported.",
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

        # Workflow bar + 2 main score cards ----------------------------------
        workflow = Card("Workflow")
        wf_row = QHBoxLayout()
        wf_row.setSpacing(10)
        for idx, step in enumerate(
            ("1. Scan", "2. Analyze", "3. Review", "4. Apply", "5. Verify"), start=1
        ):
            wf_row.addWidget(pill(step, "pillInfo" if idx == 1 else "pillNeutral"))
        wf_row.addStretch(1)
        workflow.body.addLayout(wf_row)
        content.addWidget(workflow)

        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(14)
        top_grid.setColumnStretch(0, 1)
        top_grid.setColumnStretch(1, 1)

        net_card = Card("Network optimizer")
        self._net_score = label("—", "bigValue")
        self._net_summary = label(
            "Latency, jitter, DNS, and TCP configuration", "detail", wrap=True
        )
        net_open = QPushButton("Open Network Optimizer")
        net_open.setObjectName("ghost")
        net_open.setCursor(Qt.CursorShape.PointingHandCursor)
        net_open.clicked.connect(lambda: self.navigate_requested.emit("network_opt"))
        net_card.body.addWidget(self._net_score)
        net_card.body.addWidget(self._net_summary)
        net_card.body.addWidget(net_open, 0, Qt.AlignmentFlag.AlignLeft)
        top_grid.addWidget(net_card, 0, 0)

        sys_card = Card("System optimizer")
        self._sys_score = label("—", "bigValue")
        self._sys_summary = label(
            "Startup impact, temp storage, power plans, and RAM pressure", "detail", wrap=True
        )
        sys_open = QPushButton("Open System Optimizer")
        sys_open.setObjectName("ghost")
        sys_open.setCursor(Qt.CursorShape.PointingHandCursor)
        sys_open.clicked.connect(lambda: self.navigate_requested.emit("system_opt"))
        sys_card.body.addWidget(self._sys_score)
        sys_card.body.addWidget(self._sys_summary)
        sys_card.body.addWidget(sys_open, 0, Qt.AlignmentFlag.AlignLeft)
        top_grid.addWidget(sys_card, 0, 1)
        content.addLayout(top_grid)

        # Review queue --------------------------------------------------------
        review_card = Card("3. Review & 4. Apply recommendations")
        self._review_body = QVBoxLayout()
        self._review_body.setSpacing(10)
        review_card.body.addLayout(self._review_body)

        apply_row = QHBoxLayout()
        self._apply_btn = QPushButton("Preview / Apply selected")
        self._apply_btn.setObjectName("primary")
        self._apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_btn.setEnabled(False)
        self._apply_btn.clicked.connect(self._apply_selected)
        apply_row.addWidget(self._apply_btn)
        apply_row.addStretch(1)
        review_card.body.addLayout(apply_row)
        content.addWidget(review_card)

        # History & Rollback --------------------------------------------------
        history_card = Card("Optimization history & rollback")
        self._history_body = QVBoxLayout()
        self._history_body.setSpacing(8)
        history_card.body.addLayout(self._history_body)
        content.addWidget(history_card)
        content.addStretch(1)

        self._render_empty_review()
        self.refresh_history()

    def _render_empty_review(self) -> None:
        clear_layout(self._review_body)
        self._review_body.addWidget(
            label('Click "1. Scan all" to inspect both Network and System configuration.', "detail")
        )

    def scan_all(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._scan_btn.setEnabled(False)
        self._scan_btn.setText("Scanning…")
        worker = CenterScanWorker(self)
        worker.completed.connect(self._on_scanned)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_scanned(self, net_snap: object, sys_snap: object) -> None:
        self._worker = None
        self._scan_btn.setEnabled(True)
        self._scan_btn.setText("1. Scan all")
        if isinstance(net_snap, NetworkScanSnapshot) and isinstance(sys_snap, SystemScanSnapshot):
            self.apply_snapshots(net_snap, sys_snap)

    def apply_snapshots(self, net_snap: NetworkScanSnapshot, sys_snap: SystemScanSnapshot) -> None:
        self._net_snap = net_snap
        self._sys_snap = sys_snap
        self._net_score.setText(f"{net_snap.network_score}/100")
        adapter_name = (
            net_snap.primary_adapter.name if net_snap.primary_adapter else "No active adapter"
        )
        self._net_summary.setText(
            f"{adapter_name} · TCP Auto-Tuning: {net_snap.tcp_global.autotuning_level} · "
            f"{len(net_snap.proposals)} recommendation(s)"
        )

        self._sys_score.setText(f"{sys_snap.health_score}/100")
        self._sys_summary.setText(
            f"RAM {sys_snap.ram_percent:.0f}% · OS Drive {sys_snap.system_drive_free_pct:.0f}% free · "
            f"{len(sys_snap.proposals)} recommendation(s)"
        )

        clear_layout(self._review_body)
        self._proposal_checks.clear()
        combined = list(net_snap.proposals) + list(sys_snap.proposals)
        if not combined:
            self._apply_btn.setEnabled(False)
            self._review_body.addWidget(
                label(
                    "System and network configuration look healthy — no changes queued.",
                    "emptyTitle",
                )
            )
            return

        self._apply_btn.setEnabled(True)
        for idx, prop in enumerate(combined):
            if idx:
                self._review_body.addWidget(divider())
            row = QHBoxLayout()
            cb = QCheckBox(prop.title)
            cb.setChecked(prop.compatible)
            cb.setEnabled(prop.compatible)
            row.addWidget(cb, 1)
            row.addWidget(pill(prop.module.upper(), "pillInfo"))
            row.addWidget(
                pill(
                    f"{prop.risk.upper()} RISK", "pillLive" if prop.risk == "low" else "pillWarning"
                )
            )
            self._review_body.addLayout(row)
            self._review_body.addWidget(label(prop.explanation, "detail", wrap=True))
            self._review_body.addWidget(
                label(f"{prop.current_value} -> {prop.proposed_value}", "mono", wrap=True)
            )
            self._proposal_checks.append((cb, prop))

    def _apply_selected(self) -> None:
        selected = [prop for cb, prop in self._proposal_checks if cb.isChecked()]
        if not selected:
            QMessageBox.information(
                self, "Nothing selected", "Select at least one recommendation first."
            )
            return
        dry = self._dry_run_cb.isChecked()
        messages: list[str] = []
        for prop in selected:
            if prop.module == "network":
                outcome = apply_network_proposal(prop, self._history, dry_run=dry)
            else:
                outcome = apply_system_proposal(prop, self._history, dry_run=dry)
            messages.append(outcome.message)

        QMessageBox.information(
            self,
            "Dry-Run Preview" if dry else "Applied Changes",
            "\n\n".join(messages),
        )
        if not dry:
            self.refresh_history()
            self.scan_all()

    def _verify_all(self) -> None:
        dns_res = verify_dns()
        self.scan_all()
        QMessageBox.information(
            self,
            "5. Verification Result",
            f"{dns_res.headline}\n{dns_res.detail}\n\nRe-scanning system and network scores now.",
        )

    def refresh_history(self) -> None:
        clear_layout(self._history_body)
        records = self._history.list_history(limit=25)
        if not records:
            self._history_body.addWidget(
                label(
                    "No optimizations applied yet. Applied changes and rollback snapshots appear here.",
                    "detail",
                )
            )
            return
        for idx, rec in enumerate(records):
            if idx:
                self._history_body.addWidget(divider())
            top = QHBoxLayout()
            top.addWidget(label(rec.title, "fieldLabel", wrap=True), 1)
            top.addWidget(pill(rec.module.upper(), "pillInfo"))
            if rec.rolled_back:
                top.addWidget(pill("ROLLED BACK", "pillNeutral"))
            elif rec.reversible:
                rb_btn = QPushButton("Rollback")
                rb_btn.setObjectName("ghost")
                rb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                rb_btn.clicked.connect(lambda _=False, r=rec: self._rollback(r))
                top.addWidget(rb_btn)
            self._history_body.addLayout(top)
            self._history_body.addWidget(
                label(
                    f"{rec.applied_at}  ·  {rec.before_metric} -> {rec.after_metric}",
                    "mono",
                    wrap=True,
                )
            )

    def _rollback(self, record: OptimizationRecord) -> None:
        if record.module == "network":
            outcome = rollback_network_record(record, self._history)
        else:
            outcome = rollback_system_record(record, self._history)
        QMessageBox.information(self, "Rollback", outcome.message)
        self.refresh_history()

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.quit()
            self._worker.wait(2000)
