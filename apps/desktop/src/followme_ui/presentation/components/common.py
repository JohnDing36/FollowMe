from math import cos, sin, pi

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget


class StateRelay(QObject):
    changed = Signal(object)


def label(text="", role="", wrap=True):
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setWordWrap(wrap)
    result.setProperty("role", role)
    result.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
    result.setMinimumWidth(0)
    return result


def badge(text="", tone="muted"):
    result = label(text, wrap=False)
    result.setObjectName("Badge")
    set_badge(result, text, tone)
    result.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return result


def set_badge(widget, text, tone="muted"):
    widget.setText(text)
    if widget.property("tone") != tone:
        widget.setProperty("tone", tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def button(text, callback=None, *, primary=False, name=""):
    result = QPushButton(text)
    if primary:
        result.setObjectName("PrimaryButton")
    if name:
        result.setAccessibleName(name)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if callback:
        result.clicked.connect(callback)
    return result


class BrandMark(QWidget):
    def __init__(self, size=32):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = self.width() / 32
        painter.scale(scale, scale)
        gradient = QLinearGradient(1, 1, 30, 30)
        gradient.setColorAt(0, QColor("#AA7BFF"))
        gradient.setColorAt(1, QColor("#5838FF"))
        painter.setBrush(gradient)
        painter.setPen(Qt.PenStyle.NoPen)
        path = QPainterPath(QPointF(16, 1))
        path.quadTo(19, 13, 31, 16)
        path.quadTo(19, 19, 16, 31)
        path.quadTo(13, 19, 1, 16)
        path.quadTo(13, 13, 16, 1)
        painter.drawPath(path)


def line_icon(kind, color="#6245F5", size=22):
    """Code-native vector glyphs; no screen or external bitmap access."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    painter.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    def poly(points):
        painter.drawPolyline(QPolygonF([QPointF(*point) for point in points]))
    if kind == "next":
        poly([(3, 5), (11, 12), (3, 19), (3, 5)])
        poly([(12, 5), (21, 12), (12, 19), (12, 5)])
    elif kind == "guide":
        poly([(2, 9), (12, 4), (22, 9), (12, 14), (2, 9)])
        poly([(7, 12), (7, 17), (12, 20), (17, 17), (17, 12)])
        painter.drawLine(22, 9, 22, 17)
    elif kind == "send":
        poly([(2, 10), (22, 2), (15, 22), (11, 14), (2, 10)])
        poly([(22, 2), (11, 14), (10, 19)])
    elif kind == "settings":
        painter.drawEllipse(QPointF(12, 12), 6.2, 6.2)
        painter.drawEllipse(QPointF(12, 12), 2.4, 2.4)
        for n in range(8):
            angle = n * pi / 4
            painter.drawLine(QPointF(12 + cos(angle) * 7, 12 + sin(angle) * 7), QPointF(12 + cos(angle) * 9.2, 12 + sin(angle) * 9.2))
    elif kind == "close":
        painter.drawLine(6, 6, 18, 18)
        painter.drawLine(6, 18, 18, 6)
    elif kind == "down":
        poly([(6, 9), (12, 15), (18, 9)])
    elif kind == "location":
        path = QPainterPath(QPointF(12, 22))
        path.cubicTo(8, 17, 4, 13, 4, 9)
        path.cubicTo(4, -1, 20, -1, 20, 9)
        path.cubicTo(20, 13, 16, 17, 12, 22)
        painter.drawPath(path)
        painter.drawEllipse(QPointF(12, 8), 2.7, 2.7)
    elif kind == "evidence":
        painter.drawRoundedRect(4, 3, 16, 18, 2, 2)
        for y in (8, 12, 16):
            painter.drawLine(8, y, 16, y)
    elif kind == "ignore":
        painter.drawEllipse(QPointF(12, 12), 9, 9)
        painter.drawLine(6, 18, 18, 6)
    elif kind == "check":
        poly([(4, 12), (9, 17), (20, 6)])
    elif kind == "warning":
        painter.setBrush(QColor("#FFB72C"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygonF([QPointF(12, 2), QPointF(23, 22), QPointF(1, 22)]))
        painter.setPen(QPen(QColor("white"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(12, 8, 12, 14)
        painter.drawPoint(12, 18)
    else:
        painter.drawEllipse(QPointF(12, 12), 8, 8)
    painter.end()
    return QIcon(pixmap)


class Card(QFrame):
    def __init__(self, title, *, compact=False, alert=False):
        super().__init__()
        self.setObjectName("AlertCard" if alert else "Card")
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(*(14, 13, 14, 13) if compact else (18, 17, 18, 17))
        self.layout_box.setSpacing(11)
        row = QHBoxLayout()
        self.heading = label(title, "heading")
        row.addWidget(self.heading, 1)
        self.source = badge("DEMO", "demo")
        row.addWidget(self.source)
        self.layout_box.addLayout(row)

    def set_source(self, mode):
        text = {"DEMO": "DEMO", "EXCEL_DEMO": "Excel 只读演示"}.get(mode, "未接入")
        set_badge(self.source, text, "demo" if mode in ("DEMO", "EXCEL_DEMO") else "muted")


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        if item.layout():
            clear_layout(item.layout())
