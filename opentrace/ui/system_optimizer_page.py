"""System Optimizer page: temp cleanup preview, startup impact, power plans, resource audit, and large/duplicate scan."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..hardware import format_bytes
from ..optimizer_history import OptimizationProposal, OptimizerHistoryStore
from ..system_optimizer import (
    SystemScanSnapshot,
    apply_system_proposal,
    find_duplicate_files,
    find_large_files,
    scan_system_optimizations,
)
from .widgets import Card, clear_layout, divider, label, page_header, pill

_IMPACT_PILLS = {
    "High": ("pillCritical", "HIGH"),
    "Medium": ("pillWarning", "MEDIUM"),
    "Low": ("pillInfo", "LOW"),
}


class SystemOptScanWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        snap = scan_system_optimizations()
        if not self.isInterruptionRequested():
            self.completed.emit(snap)


class SystemOptimizerPage(QWidget):
    history_changed = Signal()

    def __init__(
        self,
        history_store: OptimizerHistoryStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = history_store or OptimizerHistoryStore()
        self._worker: SystemOptScanWorker | None = None
        self._snapshot: SystemScanSnapshot | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._dry_run_cb = QCheckBox("Dry-run mode")
        self._dry_run_cb.setChecked(True)
        self._dry_run_cb.setToolTip(
            "Preview changes without deleting temp files or modifying startup/power plans."
        )

        self._scan_btn = QPushButton("Scan system")
        self._scan_btn.setObjectName("primary")
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.clicked.connect(self.scan)

        controls = QWidget()
        cl = QHBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(10)
        cl.addWidget(self._dry_run_cb)
        cl.addWidget(self._scan_btn)

        root.addWidget(
            page_header(
                "System optimizer",
                "Safe maintenance: aged temp cleanup, startup impact audit, power plans, resource audit, and storage finder.",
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

        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(14)
        for col in range(4):
            kpi_grid.setColumnStretch(col, 1)

        self._score_val = label("—", "bigValue")
        self._ram_val = label("—", "bigValue")
        self._disk_val = label("—", "bigValue")
        self._temp_val = label("—", "bigValue")

        for col, (title, w, sub) in enumerate(
            (
                ("System health score", self._score_val, "Configuration & headroom"),
                ("Memory pressure", self._ram_val, "Current RAM usage"),
                ("System drive free", self._disk_val, "Available OS volume space"),
                ("Aged temp (>=24h)", self._temp_val, "Safe reclaimable temp files"),
            )
        ):
            card = Card(title)
            card.body.addWidget(w)
            card.body.addWidget(label(sub, "detail"))
            kpi_grid.addWidget(card, 0, col)
        content.addLayout(kpi_grid)

        self._prop_card = Card("Recommended system optimizations")
        self._prop_body = QVBoxLayout()
        self._prop_body.setSpacing(10)
        self._prop_card.body.addLayout(self._prop_body)
        content.addWidget(self._prop_card)

        mid_grid = QGridLayout()
        mid_grid.setHorizontalSpacing(14)
        mid_grid.setColumnStretch(0, 1)
        mid_grid.setColumnStretch(1, 1)
        content.addLayout(mid_grid)

        self._startup_card = Card("Startup impact analyzer")
        self._startup_body = QVBoxLayout()
        self._startup_body.setSpacing(8)
        self._startup_card.body.addLayout(self._startup_body)
        self._startup_card.body.addStretch(1)
        mid_grid.addWidget(self._startup_card, 0, 0)

        self._power_card = Card("Power plans & top processes")
        self._power_body = QVBoxLayout()
        self._power_body.setSpacing(8)
        self._power_card.body.addLayout(self._power_body)
        self._power_card.body.addStretch(1)
        mid_grid.addWidget(self._power_card, 0, 1)

        storage_card = Card("Large files & duplicate finder (read-only folder scan)")
        st_row = QHBoxLayout()
        st_row.setSpacing(10)
        large_btn = QPushButton("Find large files (>100 MB)…")
        large_btn.setObjectName("ghost")
        large_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        large_btn.clicked.connect(self._scan_large_files)
        dup_btn = QPushButton("Find duplicate files…")
        dup_btn.setObjectName("ghost")
        dup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dup_btn.clicked.connect(self._scan_duplicates)
        st_row.addWidget(large_btn)
        st_row.addWidget(dup_btn)
        st_row.addStretch(1)
        storage_card.body.addLayout(st_row)
        self._storage_results = label(
            "Pick a folder (e.g. Downloads) to scan read-only without modifying files.",
            "mono",
            wrap=True,
        )
        storage_card.body.addWidget(self._storage_results)
        content.addWidget(storage_card)
        content.addStretch(1)

        self._render_empty()

    def _render_empty(self) -> None:
        clear_layout(self._prop_body)
        self._prop_body.addWidget(
            label(
                'Click "Scan system" to audit temp files, startup impact, and power plans.',
                "detail",
            )
        )
        clear_layout(self._startup_body)
        self._startup_body.addWidget(label("Waiting for startup impact scan…", "detail"))
        clear_layout(self._power_body)
        self._power_body.addWidget(label("Waiting for power plan & process audit…", "detail"))

    def scan(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._scan_btn.setEnabled(False)
        self._scan_btn.setText("Scanning…")
        worker = SystemOptScanWorker(self)
        worker.completed.connect(self._on_scanned)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_scanned(self, snap: object) -> None:
        self._worker = None
        self._scan_btn.setEnabled(True)
        self._scan_btn.setText("Rescan system")
        if isinstance(snap, SystemScanSnapshot):
            self.apply_snapshot(snap)

    def apply_snapshot(self, snap: SystemScanSnapshot) -> None:
        self._snapshot = snap
        self._score_val.setText(f"{snap.health_score}/100")
        self._ram_val.setText(f"{snap.ram_percent:.0f}%")
        self._disk_val.setText(f"{snap.system_drive_free_pct:.0f}%")
        self._temp_val.setText(format_bytes(snap.temp_summary.aged_bytes))
        self._render_proposals(snap)
        self._render_startup(snap)
        self._render_power_and_procs(snap)

    def _render_proposals(self, snap: SystemScanSnapshot) -> None:
        clear_layout(self._prop_body)
        if not snap.proposals:
            self._prop_body.addWidget(
                label("No safe maintenance actions needed right now.", "emptyTitle")
            )
            return
        for idx, prop in enumerate(snap.proposals):
            if idx:
                self._prop_body.addWidget(divider())
            top = QHBoxLayout()
            top.addWidget(label(prop.title, "fieldLabel", wrap=True), 1)
            top.addWidget(pill("LOW RISK", "pillLive"))
            top.addWidget(pill("REVERSIBLE" if prop.reversible else "TEMP CLEAN", "pillNeutral"))
            self._prop_body.addLayout(top)
            self._prop_body.addWidget(label(prop.explanation, "causeText", wrap=True))
            self._prop_body.addWidget(
                label(f"Change: {prop.current_value} -> {prop.proposed_value}", "mono", wrap=True)
            )
            btn_row = QHBoxLayout()
            btn = QPushButton(
                "Preview (Dry-Run)" if self._dry_run_cb.isChecked() else "Apply change"
            )
            btn.setObjectName("primary")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=prop: self._apply(p))
            btn_row.addWidget(btn)
            btn_row.addStretch(1)
            self._prop_body.addLayout(btn_row)

    def _render_startup(self, snap: SystemScanSnapshot) -> None:
        clear_layout(self._startup_body)
        if not snap.startup_items:
            self._startup_body.addWidget(label("No registry Run startup items detected.", "detail"))
            return
        for item in snap.startup_items[:10]:
            row = QHBoxLayout()
            row.addWidget(label(item.name, "fieldLabel", wrap=True), 1)
            role, text = _IMPACT_PILLS.get(item.impact, ("pillNeutral", item.impact.upper()))
            row.addWidget(pill(f"{text} IMPACT", role))
            row.addWidget(
                pill(
                    "ENABLED" if item.enabled else "DISABLED",
                    "pillLive" if item.enabled else "pillNeutral",
                )
            )
            self._startup_body.addLayout(row)

    def _render_power_and_procs(self, snap: SystemScanSnapshot) -> None:
        clear_layout(self._power_body)
        for plan in snap.power_plans:
            row = QHBoxLayout()
            row.addWidget(label(plan.name, "fieldLabel"), 1)
            if plan.active:
                row.addWidget(pill("ACTIVE", "pillLive"))
            else:
                btn = QPushButton("Activate")
                btn.setObjectName("chip")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, p=plan: self._switch_power_plan(p))
                row.addWidget(btn)
            self._power_body.addLayout(row)

        if snap.top_processes:
            self._power_body.addWidget(divider())
            self._power_body.addWidget(label("TOP MEMORY PROCESSES", "sectionLabel"))
            for proc in snap.top_processes[:6]:
                row = QHBoxLayout()
                row.addWidget(label(f"{proc.name} (PID {proc.pid})", "causeText"), 1)
                row.addWidget(label(f"{proc.memory_mb:.0f} MB", "mono"))
                self._power_body.addLayout(row)

    def _switch_power_plan(self, target_plan) -> None:
        assert self._snapshot is not None
        active = next((p for p in self._snapshot.power_plans if p.active), None)
        prop = OptimizationProposal(
            action_id="set_power_plan",
            module="system",
            title=f"Switch power plan to {target_plan.name}",
            risk="low",
            explanation="Switches the active Windows power scheme with full rollback support.",
            command_preview=f"powercfg /setactive {target_plan.guid}",
            reversible=True,
            current_value=active.name if active else "Current plan",
            proposed_value=target_plan.name,
            params={
                "target_guid": target_plan.guid,
                "target_name": target_plan.name,
                "previous_guid": active.guid if active else "",
                "previous_name": active.name if active else "",
            },
        )
        self._apply(prop)

    def _apply(self, proposal: OptimizationProposal) -> None:
        outcome = apply_system_proposal(
            proposal,
            self._history,
            dry_run=self._dry_run_cb.isChecked(),
        )
        QMessageBox.information(self, "System Optimizer", outcome.message)
        if outcome.success and not outcome.dry_run:
            self.history_changed.emit()
            self.scan()

    def _scan_large_files(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select folder to scan for large files (>100 MB)"
        )
        if not folder:
            return
        files = find_large_files(Path(folder), min_mb=100, limit=12)
        if not files:
            self._storage_results.setText(f"No files >= 100 MB found in {folder}.")
            return
        lines = [f"{format_bytes(f.size_bytes)}  —  {f.path}" for f in files]
        self._storage_results.setText("\n".join(lines))

    def _scan_duplicates(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select folder to scan for duplicate files")
        if not folder:
            return
        groups = find_duplicate_files(Path(folder), min_kb=256)
        if not groups:
            self._storage_results.setText(f"No duplicate files >= 256 KB found in {folder}.")
            return
        lines = [
            f"[{len(g.paths)} copies x {format_bytes(g.size_bytes)}] {g.paths[0]}  (+ {len(g.paths) - 1} more)"
            for g in groups[:8]
        ]
        self._storage_results.setText("\n".join(lines))

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.quit()
            self._worker.wait(2000)
