"""Overview page: live CPU/RAM, storage, GPU, Windows details, quick check."""

from __future__ import annotations

import time
from datetime import datetime

import psutil
from PySide6.QtCore import Qt, QThread, QTimer, Signal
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
from ..hardware import (
    StaticSystemInfo,
    collect_static_info,
    cpu_color,
    format_bytes,
    format_uptime,
    memory_color,
)
from .widgets import (
    Card,
    Meter,
    RingGauge,
    clear_layout,
    divider,
    label,
    page_header,
    pill,
    stat_pair,
)


class StaticInfoWorker(QThread):
    loaded = Signal(object)

    def run(self) -> None:
        try:
            info = collect_static_info()
        except Exception:
            info = StaticSystemInfo()
        self.loaded.emit(info)


class OverviewPage(QWidget):
    diagnose_requested = Signal(str)
    static_loaded = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._info = StaticSystemInfo()
        self._worker: StaticInfoWorker | None = None
        self._first_load_done = False
        self._refresh_pending = False

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(16)

        self._updated_label = label("Detecting hardware…", "detail")
        self._live_pill = pill("●  LIVE", "pillLive")
        self._refresh_button = QPushButton("Refresh")
        self._refresh_button.setObjectName("ghost")
        self._refresh_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_button.clicked.connect(self.refresh)

        right = QWidget()
        right_layout = QHBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)
        right_layout.addWidget(self._updated_label, 0, Qt.AlignmentFlag.AlignVCenter)
        right_layout.addWidget(self._live_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        right_layout.addWidget(self._refresh_button, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(
            page_header(
                "System overview",
                "A live look at this PC. Everything is measured locally — nothing is uploaded.",
                right,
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

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        content.addLayout(grid)

        # CPU -----------------------------------------------------------------
        cpu_card = Card("Processor")
        cpu_row = QHBoxLayout()
        cpu_row.setSpacing(16)
        self._cpu_gauge = RingGauge(theme.ACCENT, 108)
        cpu_row.addWidget(self._cpu_gauge, 0, Qt.AlignmentFlag.AlignVCenter)
        cpu_text = QVBoxLayout()
        cpu_text.setSpacing(4)
        self._cpu_name = label("Detecting processor…", "gpuName", wrap=True)
        self._cpu_detail = label("Reading core count and clock speed…", "detail", wrap=True)
        cpu_text.addWidget(self._cpu_name)
        cpu_text.addWidget(self._cpu_detail)
        cpu_text.addStretch(1)
        self._cpu_load_note = label("Live load across all cores", "detail")
        cpu_text.addWidget(self._cpu_load_note)
        cpu_row.addLayout(cpu_text, 1)
        cpu_card.body.addLayout(cpu_row)
        grid.addWidget(cpu_card, 0, 0)

        # Memory --------------------------------------------------------------
        memory_card = Card("Memory")
        self._memory_value = label("—", "bigValue")
        self._memory_unit = label("of —", "valueUnit")
        memory_row = QHBoxLayout()
        memory_row.setSpacing(6)
        memory_row.addWidget(self._memory_value, 0, Qt.AlignmentFlag.AlignBottom)
        memory_row.addWidget(self._memory_unit, 0, Qt.AlignmentFlag.AlignBottom)
        memory_row.addStretch(1)
        memory_card.body.addLayout(memory_row)
        self._memory_meter = Meter(theme.TEAL)
        memory_card.body.addWidget(self._memory_meter)
        self._memory_detail = label("Waiting for memory data…", "detail", wrap=True)
        memory_card.body.addWidget(self._memory_detail)
        memory_card.body.addStretch(1)
        grid.addWidget(memory_card, 0, 1)

        # Storage -------------------------------------------------------------
        storage_card = Card("Storage")
        self._storage_value = label("—", "bigValue")
        self._storage_unit = label("of —", "valueUnit")
        storage_row = QHBoxLayout()
        storage_row.setSpacing(6)
        storage_row.addWidget(self._storage_value, 0, Qt.AlignmentFlag.AlignBottom)
        storage_row.addWidget(self._storage_unit, 0, Qt.AlignmentFlag.AlignBottom)
        storage_row.addStretch(1)
        storage_card.body.addLayout(storage_row)
        self._storage_meter = Meter(theme.AMBER)
        storage_card.body.addWidget(self._storage_meter)
        self._storage_detail = label("Scanning volumes…", "detail", wrap=True)
        storage_card.body.addWidget(self._storage_detail)
        storage_card.body.addStretch(1)
        grid.addWidget(storage_card, 0, 2)

        # GPU -----------------------------------------------------------------
        self._gpu_card = Card("Graphics")
        self._gpu_body = QVBoxLayout()
        self._gpu_body.setSpacing(8)
        self._gpu_card.body.addLayout(self._gpu_body)
        self._gpu_card.body.addStretch(1)
        grid.addWidget(self._gpu_card, 1, 0, 1, 2)

        # Windows -------------------------------------------------------------
        system_card = Card("Windows")
        self._system_grid = QGridLayout()
        self._system_grid.setContentsMargins(0, 0, 0, 0)
        self._system_grid.setHorizontalSpacing(12)
        self._system_grid.setVerticalSpacing(9)
        self._system_grid.setColumnStretch(1, 1)
        system_card.body.addLayout(self._system_grid)
        self._system_placeholder = label("Reading Windows details…", "detail")
        system_card.body.addWidget(self._system_placeholder)
        system_card.body.addStretch(1)
        grid.addWidget(system_card, 1, 2)

        # Quick diagnostic ----------------------------------------------------
        quick_card = Card("Quick diagnostic")
        quick_text = label(
            "Paste a Windows error code or crash message to get a plain-English explanation.",
            "detail",
            wrap=True,
        )
        quick_card.body.addWidget(quick_text)
        quick_row = QHBoxLayout()
        quick_row.setSpacing(10)
        self._quick_input = QLineEdit()
        self._quick_input.setPlaceholderText("e.g. 0xc0000005 or IRQL_NOT_LESS_OR_EQUAL")
        self._quick_input.setMinimumHeight(38)
        self._quick_input.returnPressed.connect(self._on_quick_diagnose)
        quick_button = QPushButton("Diagnose")
        quick_button.setObjectName("primary")
        quick_button.setCursor(Qt.CursorShape.PointingHandCursor)
        quick_button.clicked.connect(self._on_quick_diagnose)
        quick_row.addWidget(self._quick_input, 1)
        quick_row.addWidget(quick_button, 0)
        quick_card.body.addLayout(quick_row)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        chips_row.addWidget(label("Try:", "detail"))
        for sample in ("0xc0000005", "IRQL_NOT_LESS_OR_EQUAL", "DNS_PROBE_FINISHED_NXDOMAIN"):
            chip = QPushButton(sample)
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, value=sample: self._fill_quick(value))
            chips_row.addWidget(chip)
        chips_row.addStretch(1)
        quick_card.body.addLayout(chips_row)
        content.addWidget(quick_card)
        content.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

        QTimer.singleShot(0, self.refresh)

    # Data -------------------------------------------------------------------
    def refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._refresh_pending = True
            return
        self._refresh_button.setEnabled(False)
        self._refresh_button.setText("Scanning…")
        self._updated_label.setText("Scanning hardware…")
        worker = StaticInfoWorker(self)
        worker.loaded.connect(self._on_static_loaded)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_worker_finished(self) -> None:
        self._refresh_button.setEnabled(True)
        self._refresh_button.setText("Refresh")
        if self._refresh_pending:
            self._refresh_pending = False
            self._worker = None
            QTimer.singleShot(0, self.refresh)
        else:
            self._worker = None

    def _on_static_loaded(self, info: object) -> None:
        if not isinstance(info, StaticSystemInfo):
            return
        self._info = info
        self._updated_label.setText(f"Updated {datetime.now().strftime('%H:%M:%S')}")
        self._apply_static()
        if not self._first_load_done:
            self._first_load_done = True
            self.static_loaded.emit()

    def _apply_static(self) -> None:
        info = self._info

        self._cpu_name.setText(
            info.cpu_name[: -len(" Processor")]
            if info.cpu_name.lower().endswith(" processor")
            else info.cpu_name
        )
        pieces: list[str] = []
        if info.physical_cores:
            pieces.append(f"{info.physical_cores} cores")
        if info.logical_cores:
            pieces.append(f"{info.logical_cores} threads")
        if info.max_freq_mhz:
            pieces.append(f"{info.max_freq_mhz / 1000:.2f} GHz")
        self._cpu_detail.setText(" · ".join(pieces) if pieces else "Core details unavailable")

        total_ram = info.ram_total or 0
        self._memory_unit.setText(f"of {format_bytes(total_ram)}")
        self._memory_detail.setText("Live physical memory usage")

        disks = info.disks
        if disks.total:
            percent = disks.used / disks.total * 100
            self._storage_value.setText(format_bytes(disks.used))
            self._storage_unit.setText(f"of {format_bytes(disks.total)}")
            self._storage_meter.set_value(percent, theme.ACCENT)
            self._storage_detail.setText(
                f"{disks.count} volume{'s' if disks.count != 1 else ''} · "
                f"{percent:.0f}% used · {format_bytes(disks.free)} free"
            )
        else:
            self._storage_value.setText("—")
            self._storage_unit.setText("of —")
            self._storage_detail.setText("No fixed volumes were reported")

        self._render_gpus()
        self._render_system()
        self._tick()

    def _render_gpus(self) -> None:
        clear_layout(self._gpu_body)
        gpus = self._info.gpus
        if not gpus:
            self._gpu_body.addWidget(label("No display adapter detected", "gpuName"))
            self._gpu_body.addWidget(
                label(
                    "Windows did not report a GPU. If this is a virtual machine, that is expected.",
                    "detail",
                    wrap=True,
                )
            )
            return

        for index, gpu in enumerate(gpus):
            if index:
                self._gpu_body.addWidget(divider())
            self._gpu_body.addWidget(label(gpu.name, "gpuName", wrap=True))

            stats = QHBoxLayout()
            stats.setSpacing(26)
            stats.addWidget(stat_pair("Driver", gpu.driver_version))
            vram = f"{gpu.vram_gb:.0f} GB" if gpu.vram_gb else "Shared / unknown"
            if gpu.vram_gb and gpu.vram_gb < 1:
                vram = f"{gpu.vram_gb * 1024:.0f} MB"
            stats.addWidget(stat_pair("VRAM", vram))
            stats.addWidget(stat_pair("Driver date", gpu.driver_date))
            stats.addStretch(1)
            healthy = gpu.status.strip().lower() in {"ok", ""}
            stats.addWidget(
                pill("●  OK" if healthy else gpu.status, "pillLive" if healthy else "pillWarning"),
                0,
                Qt.AlignmentFlag.AlignVCenter,
            )
            self._gpu_body.addLayout(stats)

    def _render_system(self) -> None:
        clear_layout(self._system_grid)
        self._system_placeholder.hide()
        info = self._info
        rows: list[tuple[str, str]] = [
            ("Edition", info.os_name or "Windows"),
            (
                "Version",
                " · ".join(
                    part
                    for part in (
                        info.os_version,
                        f"build {info.os_build}" if info.os_build else "",
                    )
                    if part
                )
                or "Unknown",
            ),
            ("Architecture", info.architecture),
            ("Device", info.hostname),
            ("Uptime", format_uptime(time.time() - info.boot_time) if info.boot_time else "—"),
        ]
        for row, (caption, value) in enumerate(rows):
            self._system_grid.addWidget(label(caption, "detail"), row, 0)
            value_label = label(value, "systemValue", wrap=True)
            value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._system_grid.addWidget(value_label, row, 1)

    # Live metrics -----------------------------------------------------------
    def _tick(self) -> None:
        try:
            cpu = psutil.cpu_percent(interval=None)
            memory = psutil.virtual_memory()
        except Exception:
            return

        self._cpu_gauge.set_value(cpu, cpu_color(cpu))
        self._cpu_load_note.setText(
            f"Live load across {self._info.logical_cores or 'all'} logical cores"
        )

        used = memory.total - memory.available
        percent = memory.percent
        self._memory_value.setText(format_bytes(used))
        self._memory_unit.setText(f"of {format_bytes(memory.total)}")
        self._memory_meter.set_value(percent, memory_color(percent))
        self._memory_detail.setText(
            f"{percent:.0f}% used · {format_bytes(memory.available)} available"
        )

        if self._info.boot_time:
            self._set_system_value("Uptime", format_uptime(time.time() - self._info.boot_time))

    def _set_system_value(self, caption: str, value: str) -> None:
        for row in range(self._system_grid.rowCount()):
            item = self._system_grid.itemAtPosition(row, 0)
            if item and item.widget() and item.widget().text() == caption:
                value_item = self._system_grid.itemAtPosition(row, 1)
                if value_item and value_item.widget():
                    value_item.widget().setText(value)
                return

    # Actions ----------------------------------------------------------------
    def _fill_quick(self, value: str) -> None:
        self._quick_input.setText(value)
        self._quick_input.setFocus()

    def _on_quick_diagnose(self) -> None:
        text = self._quick_input.text().strip()
        if not text:
            self._quick_input.setFocus()
            return
        self.diagnose_requested.emit(text)

    def shutdown(self) -> None:
        self._timer.stop()
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.quit()
            worker.wait(3000)
