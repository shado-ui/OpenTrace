"""Application bootstrap."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication

from . import __app_name__, __version__, theme
from .ui.main_window import MainWindow


def build_icon(size: int = 256) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor(theme.ACCENT))
    gradient.setColorAt(1.0, QColor(theme.TEAL))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    radius = size * 0.22
    painter.drawRoundedRect(0, 0, size, size, radius, radius)

    pen = QPen(QColor("#ffffff"), max(2.0, size / 20))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    points = [
        (0.22, 0.52),
        (0.36, 0.52),
        (0.44, 0.33),
        (0.55, 0.70),
        (0.63, 0.43),
        (0.70, 0.52),
        (0.79, 0.52),
    ]
    for index in range(len(points) - 1):
        painter.drawLine(
            int(points[index][0] * size),
            int(points[index][1] * size),
            int(points[index + 1][0] * size),
            int(points[index + 1][1] * size),
        )
    painter.end()
    return QIcon(pixmap)


def create_application(argv: list[str] | None = None) -> QApplication:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("OpenTrace")
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 9)
    app.setFont(font)
    app.setStyleSheet(theme.STYLESHEET)
    app.setWindowIcon(build_icon())
    return app


def apply_dark_title_bar(window) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        dwm = ctypes.windll.dwmapi
        enabled = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(enabled), ctypes.sizeof(enabled))
        caption = ctypes.c_int(0x00140E0B)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
        text = ctypes.c_int(0x00F7EEE8)
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
    except Exception:
        pass


def main() -> int:
    app = create_application()
    window = MainWindow()
    window.show()
    apply_dark_title_bar(window)
    return app.exec()
