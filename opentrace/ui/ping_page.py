"""Ping Optimizer page: continuous ping monitor, live latency chart, target comparison, and baseline delta."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..network import collect_adapters
from ..ping_optimizer import (
    PingSample,
    PingSessionStats,
    TargetComparisonRow,
    compare_baseline,
    compare_targets,
    compute_ping_stats,
    ping_once,
)
from .widgets import Card, clear_layout, label, page_header, pill, stat_pair


class LatencyChart(QWidget):
    """QPainter-drawn live latency history graph with timeout markers."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples: list[PingSample] = []
        self.setMinimumHeight(150)

    def set_samples(self, samples: list[PingSample]) -> None:
        self._samples = samples[-45:]
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(4, 8, -4, -8)
        painter.setPen(QPen(QColor("#1c2432"), 1))
        painter.setBrush(QColor("#0c1119"))
        painter.drawRoundedRect(rect, 10, 10)

        if not self._samples:
            painter.setPen(QColor(theme.FAINT))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter, "Start monitor to plot RTT history"
            )
            return

        rtts = [s.rtt_ms for s in self._samples if not s.timed_out and s.rtt_ms is not None]
        max_rtt = max(rtts) if rtts else 50.0
        scale_max = max(20.0, max_rtt * 1.25)

        plot = rect.adjusted(14, 14, -14, -18)
        n = len(self._samples)
        step_x = plot.width() / max(1, n - 1) if n > 1 else 0.0

        # Subtle grid lines
        painter.setPen(QPen(QColor("#18202d"), 1, Qt.PenStyle.DashLine))
        for frac in (0.25, 0.5, 0.75):
            y = plot.top() + plot.height() * frac
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

        points: list[QPointF] = []
        timeouts: list[float] = []
        for idx, sample in enumerate(self._samples):
            x = plot.left() + (idx * step_x if n > 1 else plot.width() / 2)
            if sample.timed_out or sample.rtt_ms is None:
                timeouts.append(x)
                continue
            ratio = min(1.0, max(0.0, sample.rtt_ms / scale_max))
            y = plot.bottom() - ratio * plot.height()
            points.append(QPointF(x, y))

        if len(points) >= 2:
            fill_path = QPainterPath()
            fill_path.moveTo(points[0].x(), plot.bottom())
            for pt in points:
                fill_path.lineTo(pt)
            fill_path.lineTo(points[-1].x(), plot.bottom())
            fill_path.closeSubpath()

            grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
            grad.setColorAt(0.0, QColor(91, 140, 255, 70))
            grad.setColorAt(1.0, QColor(91, 140, 255, 0))
            painter.fillPath(fill_path, grad)

            line_path = QPainterPath(points[0])
            for pt in points[1:]:
                line_path.lineTo(pt)
            painter.setPen(QPen(QColor(theme.ACCENT), 2.2))
            painter.drawPath(line_path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.TEAL))
        for pt in points:
            painter.drawEllipse(pt, 3.0, 3.0)

        painter.setBrush(QColor(theme.RED))
        for tx in timeouts:
            painter.drawEllipse(QPointF(tx, plot.top() + 4), 3.5, 3.5)

        painter.setPen(QColor(theme.MUTED))
        painter.drawText(
            plot.adjusted(2, -2, -2, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
            f"Scale 0-{scale_max:.0f} ms ({n} samples)",
        )


class SinglePingWorker(QThread):
    sampled = Signal(object)

    def __init__(self, target: str, seq: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._target = target
        self._seq = seq

    def run(self) -> None:
        sample = ping_once(self._target, seq=self._seq)
        if not self.isInterruptionRequested():
            self.sampled.emit(sample)


class CompareWorker(QThread):
    completed = Signal(object)

    def __init__(self, custom_target: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._custom = custom_target

    def run(self) -> None:
        targets: list[tuple[str, str]] = []
        try:
            adapters = collect_adapters()
            gw = next(
                (a.gateways[0] for a in adapters if a.status.lower() == "up" and a.gateways),
                None,
            )
            if gw:
                targets.append((gw, "Router Gateway"))
        except Exception:
            pass
        targets.extend([("1.1.1.1", "Cloudflare"), ("8.8.8.8", "Google")])
        if self._custom and all(t[0] != self._custom for t in targets):
            targets.append((self._custom, "Custom target"))
        rows = compare_targets(targets, count=4)
        if not self.isInterruptionRequested():
            self.completed.emit(rows)


class PingOptimizerPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._samples: list[PingSample] = []
        self._baseline: PingSessionStats | None = None
        self._running = False
        self._seq = 0
        self._ping_worker: SinglePingWorker | None = None
        self._cmp_worker: CompareWorker | None = None

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        self._baseline_btn = QPushButton("Save baseline")
        self._baseline_btn.setObjectName("ghost")
        self._baseline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._baseline_btn.clicked.connect(self._save_baseline)

        self._compare_btn = QPushButton("Compare targets")
        self._compare_btn.setObjectName("ghost")
        self._compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compare_btn.clicked.connect(self._run_compare)

        self._toggle_btn = QPushButton("Start monitor")
        self._toggle_btn.setObjectName("primary")
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.clicked.connect(self.toggle_monitor)

        controls = QWidget()
        cl = QHBoxLayout(controls)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        cl.addWidget(self._baseline_btn)
        cl.addWidget(self._compare_btn)
        cl.addWidget(self._toggle_btn)

        root.addWidget(
            page_header(
                "Ping optimizer",
                "Measure real latency, RFC-style jitter, packet loss, and before/after stability — without fake ping claims.",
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

        target_card = Card("Target host")
        tr = QHBoxLayout()
        tr.setSpacing(8)
        self._target_input = QLineEdit("1.1.1.1")
        self._target_input.setPlaceholderText("IP or hostname (e.g. 1.1.1.1, 8.8.8.8, example.com)")
        tr.addWidget(self._target_input, 1)
        for sample in ("1.1.1.1", "8.8.8.8", "9.9.9.9"):
            chip = QPushButton(sample)
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, v=sample: self._select_target(v))
            tr.addWidget(chip)
        clear_btn = QPushButton("Reset samples")
        clear_btn.setObjectName("ghost")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._reset_samples)
        tr.addWidget(clear_btn)
        target_card.body.addLayout(tr)
        content.addWidget(target_card)

        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(14)
        for c in range(4):
            kpi_grid.setColumnStretch(c, 1)

        self._score_val = label("—", "bigValue")
        self._score_note = label("Start monitor to score", "detail")
        self._avg_val = label("—", "bigValue")
        self._minmax_note = label("Min / Max: —", "detail")
        self._jitter_val = label("—", "bigValue")
        self._loss_val = label("—", "bigValue")

        for col, (title, main_lbl, sub_lbl) in enumerate(
            (
                ("Stability score", self._score_val, self._score_note),
                ("Average RTT", self._avg_val, self._minmax_note),
                ("Jitter", self._jitter_val, label("Consecutive RTT delta", "detail")),
                ("Packet loss", self._loss_val, label("Timed-out probes", "detail")),
            )
        ):
            card = Card(title)
            card.body.addWidget(main_lbl)
            card.body.addWidget(sub_lbl)
            kpi_grid.addWidget(card, 0, col)
        content.addLayout(kpi_grid)

        chart_card = Card("Latency history")
        self._chart = LatencyChart()
        chart_card.body.addWidget(self._chart)
        chart_card.body.addWidget(
            label(
                "Note: Physical distance and ISP routing determine base ping; focus on minimizing packet loss and jitter.",
                "footnote",
                wrap=True,
            )
        )
        content.addWidget(chart_card)

        self._baseline_card = Card("Before / after comparison")
        self._baseline_body = QVBoxLayout()
        self._baseline_body.setSpacing(6)
        self._baseline_card.body.addLayout(self._baseline_body)
        self._baseline_body.addWidget(
            label(
                'Run a few samples and click "Save baseline" before making DNS/network changes to compare results.',
                "detail",
                wrap=True,
            )
        )
        content.addWidget(self._baseline_card)

        self._compare_card = Card("Target comparison")
        self._compare_body = QVBoxLayout()
        self._compare_body.setSpacing(8)
        self._compare_card.body.addLayout(self._compare_body)
        self._compare_body.addWidget(
            label(
                'Click "Compare targets" to benchmark your router gateway against public resolvers.',
                "detail",
            )
        )
        content.addWidget(self._compare_card)
        content.addStretch(1)

    def _select_target(self, target: str) -> None:
        self._target_input.setText(target)
        self._reset_samples()

    def _reset_samples(self) -> None:
        self._samples.clear()
        self._seq = 0
        self._update_metrics()

    def toggle_monitor(self) -> None:
        if self._running:
            self._running = False
            self._timer.stop()
            self._toggle_btn.setText("Start monitor")
        else:
            self._running = True
            self._toggle_btn.setText("Stop monitor")
            self._tick()
            self._timer.start()

    def _tick(self) -> None:
        if not self._running:
            return
        if self._ping_worker is not None and self._ping_worker.isRunning():
            return
        target = self._target_input.text().strip() or "1.1.1.1"
        self._seq += 1
        worker = SinglePingWorker(target, self._seq, self)
        worker.sampled.connect(self._on_sample)
        worker.finished.connect(worker.deleteLater)
        self._ping_worker = worker
        worker.start()

    def _on_sample(self, sample: object) -> None:
        self._ping_worker = None
        if not isinstance(sample, PingSample):
            return
        self._samples.append(sample)
        self._update_metrics()

    def apply_samples(self, target: str, samples: list[PingSample]) -> None:
        """Populate samples deterministically (used for tests/screenshots)."""
        self._target_input.setText(target)
        self._samples = list(samples)
        self._update_metrics()

    def _update_metrics(self) -> None:
        target = self._target_input.text().strip() or "1.1.1.1"
        stats = compute_ping_stats(target, self._samples)
        self._chart.set_samples(self._samples)

        if stats.sent == 0:
            self._score_val.setText("—")
            self._score_note.setText("Start monitor to score")
            self._avg_val.setText("—")
            self._minmax_note.setText("Min / Max: —")
            self._jitter_val.setText("—")
            self._loss_val.setText("—")
            return

        self._score_val.setText(f"{stats.stability_score}/100")
        self._score_note.setText(f"{stats.grade} ({stats.sent} samples)")
        self._avg_val.setText(f"{stats.avg_ms:.1f} ms" if stats.avg_ms is not None else "—")
        self._minmax_note.setText(
            f"Min {stats.min_ms:.0f} ms · Max {stats.max_ms:.0f} ms"
            if stats.min_ms is not None and stats.max_ms is not None
            else "No replies"
        )
        self._jitter_val.setText(
            f"{stats.jitter_ms:.1f} ms" if stats.jitter_ms is not None else "—"
        )
        self._loss_val.setText(f"{stats.loss_percent:.1f}%")

        if self._baseline is not None:
            self._render_baseline_delta(stats)

    def _save_baseline(self) -> None:
        target = self._target_input.text().strip() or "1.1.1.1"
        self._baseline = compute_ping_stats(target, self._samples)
        clear_layout(self._baseline_body)
        self._baseline_body.addWidget(
            label(
                f"Baseline saved for {target}: score {self._baseline.stability_score}/100, "
                f"avg {self._baseline.avg_ms} ms, jitter {self._baseline.jitter_ms} ms, "
                f"loss {self._baseline.loss_percent}%.",
                "fieldLabel",
                wrap=True,
            )
        )

    def _render_baseline_delta(self, current: PingSessionStats) -> None:
        assert self._baseline is not None
        cmp = compare_baseline(self._baseline, current)
        clear_layout(self._baseline_body)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(24)
        stats_row.addWidget(stat_pair("Baseline score", f"{cmp.before.stability_score}/100"))
        stats_row.addWidget(
            stat_pair("Current score", f"{cmp.after.stability_score}/100 ({cmp.score_delta:+d})")
        )
        stats_row.addWidget(
            stat_pair(
                "Avg delta", f"{cmp.avg_delta_ms:+.1f} ms" if cmp.avg_delta_ms is not None else "—"
            )
        )
        stats_row.addWidget(
            stat_pair(
                "Jitter delta",
                f"{cmp.jitter_delta_ms:+.1f} ms" if cmp.jitter_delta_ms is not None else "—",
            )
        )
        stats_row.addWidget(stat_pair("Loss delta", f"{cmp.loss_delta_pct:+.1f}%"))
        stats_row.addStretch(1)
        self._baseline_body.addLayout(stats_row)
        self._baseline_body.addWidget(label(cmp.verdict, "resultSummary", wrap=True))

    def _run_compare(self) -> None:
        if self._cmp_worker is not None and self._cmp_worker.isRunning():
            return
        self._compare_btn.setEnabled(False)
        self._compare_btn.setText("Comparing…")
        worker = CompareWorker(self._target_input.text().strip(), self)
        worker.completed.connect(self._on_compared)
        worker.finished.connect(worker.deleteLater)
        self._cmp_worker = worker
        worker.start()

    def _on_compared(self, rows: object) -> None:
        self._cmp_worker = None
        self._compare_btn.setEnabled(True)
        self._compare_btn.setText("Compare targets")
        if not isinstance(rows, tuple):
            return
        clear_layout(self._compare_body)
        for row in rows:
            if not isinstance(row, TargetComparisonRow):
                continue
            s = row.stats
            line = QHBoxLayout()
            line.addWidget(label(f"{row.label} ({row.target})", "fieldLabel"), 1)
            avg = f"{s.avg_ms:.1f} ms" if s.avg_ms is not None else "n/a"
            jit = f"{s.jitter_ms:.1f} ms" if s.jitter_ms is not None else "n/a"
            line.addWidget(label(f"Avg {avg} · Jitter {jit} · Loss {s.loss_percent:.0f}%", "mono"))
            role = (
                "pillLive"
                if s.stability_score >= 80
                else ("pillWarning" if s.stability_score >= 55 else "pillCritical")
            )
            line.addWidget(pill(f"{s.stability_score}/100 {s.grade.upper()}", role))
            self._compare_body.addLayout(line)

    def shutdown(self) -> None:
        self._running = False
        self._timer.stop()
        for worker in (self._ping_worker, self._cmp_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.quit()
                worker.wait(2000)
