"""Reusable visual building blocks for the OpenTrace interface."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme


def label(
    text: str = "",
    role: str | None = None,
    *,
    wrap: bool = False,
    selectable: bool = False,
) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setObjectName(role)
    widget.setWordWrap(wrap)
    if wrap:
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return widget


def caps_label(text: str, role: str = "cardTitle") -> QLabel:
    widget = label(text.upper(), role)
    font = widget.font()
    font.setWeight(QFont.Weight.DemiBold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
    widget.setFont(font)
    return widget


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    line.setStyleSheet("background: #1c2432; border: none;")
    return line


def pill(text: str, role: str = "pillNeutral") -> QLabel:
    widget = label(text, role)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            continue
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class Card(QFrame):
    def __init__(self, title: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 18, 20, 18)
        self.body.setSpacing(10)
        self.title_label: QLabel | None = None
        if title:
            self.title_label = caps_label(title)
            self.body.addWidget(self.title_label)


class RingGauge(QWidget):
    """Circular usage gauge drawn with QPainter."""

    def __init__(
        self,
        color: str = theme.ACCENT,
        diameter: int = 108,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._value = 0.0
        self._color = QColor(color)
        self._diameter = diameter
        self.setFixedSize(diameter, diameter)

    def set_value(self, value: float, color: str | None = None) -> None:
        self._value = max(0.0, min(100.0, float(value)))
        if color:
            self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        thickness = 9.0
        margin = thickness / 2 + 2
        rect = QRectF(margin, margin, self.width() - 2 * margin, self.height() - 2 * margin)

        painter.setPen(
            QPen(QColor("#1c2532"), thickness, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        painter.drawArc(rect, 225 * 16, -270 * 16)

        if self._value > 0:
            painter.setPen(
                QPen(self._color, thickness, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            )
            painter.drawArc(rect, 225 * 16, int(-270 * 16 * self._value / 100))

        font = QFont("Segoe UI", 17)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_STRONG))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"{self._value:.0f}%")


class Meter(QWidget):
    """Thin rounded progress bar with a soft gradient."""

    def __init__(self, color: str = theme.ACCENT, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = 0.0
        self._color = QColor(color)
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: float, color: str | None = None) -> None:
        self._value = max(0.0, min(100.0, float(value)))
        if color:
            self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#1c2532"))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), 8), 4, 4)

        width = self.width() * self._value / 100
        if width > 0:
            gradient = QLinearGradient(0, 0, max(width, 1), 0)
            gradient.setColorAt(0.0, self._color)
            gradient.setColorAt(1.0, self._color.lighter(118))
            painter.setBrush(gradient)
            painter.drawRoundedRect(QRectF(0, 0, width, 8), 4, 4)


class LogoMark(QWidget):
    """Small rounded-square logo with a heartbeat trace."""

    def __init__(self, size: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, self._size, self._size)
        gradient.setColorAt(0.0, QColor(theme.ACCENT))
        gradient.setColorAt(1.0, QColor(theme.TEAL))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(0, 0, self._size, self._size), 9, 9)

        pen = QPen(QColor("#ffffff"), max(1.8, self._size / 18))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        s = self._size
        points = [
            (s * 0.22, s * 0.52),
            (s * 0.36, s * 0.52),
            (s * 0.44, s * 0.34),
            (s * 0.55, s * 0.70),
            (s * 0.63, s * 0.44),
            (s * 0.70, s * 0.52),
            (s * 0.79, s * 0.52),
        ]
        for index in range(len(points) - 1):
            painter.drawLine(
                int(points[index][0]),
                int(points[index][1]),
                int(points[index + 1][0]),
                int(points[index + 1][1]),
            )


def page_header(
    title: str,
    subtitle: str,
    right: QWidget | None = None,
) -> QWidget:
    header = QWidget()
    outer = QHBoxLayout(header)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(16)

    text_column = QVBoxLayout()
    text_column.setSpacing(4)
    text_column.addWidget(label(title, "pageTitle"))
    text_column.addWidget(label(subtitle, "pageSubtitle", wrap=True))
    outer.addLayout(text_column, 1)
    if right is not None:
        outer.addWidget(right, 0, Qt.AlignmentFlag.AlignVCenter)
    return header


def stat_pair(caption: str, value: str) -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    layout.addWidget(caps_label(caption, "sectionLabel"))
    layout.addWidget(label(value, "systemValue"))
    return widget
