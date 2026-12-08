"""Lightweight, restrained startup splash animation for FollowMe desktop."""
from PySide6.QtCore import (
    QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from .design_system import paint_ribbon_f, tokens


class FollowMeSplash(QWidget):
    """~950ms translucent frameless launch card with Ribbon-F breathing reveal."""

    finished = Signal()

    def __init__(self, theme="light", duration_ms=950, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.SplashScreen
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._theme = "dark" if theme == "dark" else "light"
        self._duration_ms = max(240, int(duration_ms))
        self._progress = 0.0
        self._done = False
        self.setObjectName("FollowMeSplash")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setFixedSize(336, 224)

        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.center().x() - self.width() // 2,
                geo.center().y() - self.height() // 2 - 20,
            )

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(self._duration_ms)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.finished.connect(self._finish)

    def start(self):
        self._done = False
        self._progress = 0.0
        self.show()
        self._anim.start()

    def skip(self):
        if self._anim.state() == QVariantAnimation.State.Running:
            self._anim.stop()
        self._finish()

    def mousePressEvent(self, event):
        self.skip()
        super().mousePressEvent(event)

    def _on_tick(self, value):
        self._progress = float(value)
        self.update()

    def _finish(self):
        if self._done:
            return
        self._done = True
        self.hide()
        self.finished.emit()
        QTimer.singleShot(0, self.deleteLater)

    def paintEvent(self, event):
        p = self._progress
        t = tokens(self._theme)

        # Smooth entrance (0..0.18) and serene fade-out (0.80..1.0)
        if p < 0.18:
            master_alpha = min(1.0, p / 0.18)
        elif p > 0.80:
            master_alpha = max(0.0, (1.0 - p) / 0.20)
        else:
            master_alpha = 1.0

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(master_alpha)

        card = QRectF(14.0, 14.0, self.width() - 28.0, self.height() - 28.0)

        # Soft layered shadow
        sr, sg, sb = t["shadow"]
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, a in ((10, 6), (6, 11), (3, 16)):
            painter.setBrush(QColor(sr, sg, sb, a))
            painter.drawRoundedRect(
                card.adjusted(-spread, -spread + 3, spread, spread + 4),
                20.0 + spread * 0.5,
                20.0 + spread * 0.5,
            )

        # Card surface + 1px refined hairline border
        painter.setBrush(QColor(t["bg_card"]))
        painter.setPen(QPen(QColor(t["border_strong"]), 1.1))
        painter.drawRoundedRect(card, 18.0, 18.0)

        # Logo gentle scale-in (0.80 -> 1.0) + soft terracotta halo ripple
        logo_t = min(1.0, p / 0.36)
        logo_ease = 1.0 - (1.0 - logo_t) ** 3
        logo_size = 54.0 * (0.82 + 0.18 * logo_ease)
        cx = self.width() / 2.0
        logo_cy = card.top() + 62.0

        if 0.08 < p < 0.72:
            ring_p = (p - 0.08) / 0.64
            ring_r = 28.0 + 24.0 * ring_p
            ring_alpha = int(78 * (1.0 - ring_p) ** 1.6)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            accent = QColor(t["accent"])
            accent.setAlpha(ring_alpha)
            painter.setPen(QPen(accent, 1.8))
            painter.drawEllipse(QPointF(cx, logo_cy), ring_r, ring_r)

        paint_ribbon_f(
            painter,
            QRectF(cx - logo_size / 2.0, logo_cy - logo_size / 2.0, logo_size, logo_size),
            theme=self._theme,
        )

        # Wordmark + concise subtitle gliding gently up
        text_t = max(0.0, min(1.0, (p - 0.14) / 0.34))
        text_ease = 1.0 - (1.0 - text_t) ** 3
        dy = (1.0 - text_ease) * 8.0

        painter.save()
        painter.setOpacity(master_alpha * text_ease)
        title_font = QFont("Segoe UI Variable Text", 17)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(t["ink"]))
        painter.drawText(
            QRectF(card.left(), card.top() + 98.0 + dy, card.width(), 28.0),
            Qt.AlignmentFlag.AlignCenter,
            "FollowMe",
        )

        sub_font = QFont("Microsoft YaHei UI", 9)
        painter.setFont(sub_font)
        painter.setPen(QColor(t["ink_muted"]))
        painter.drawText(
            QRectF(card.left(), card.top() + 128.0 + dy, card.width(), 22.0),
            Qt.AlignmentFlag.AlignCenter,
            "安静跟随 · 精准指引",
        )
        painter.restore()

        # Minimal terracotta shimmer bar at bottom of splash card
        bar_w = 96.0
        bar_x = cx - bar_w / 2.0
        bar_y = card.bottom() - 22.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t["divider"]))
        painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 3.0), 1.5, 1.5)
        fill_p = min(1.0, max(0.0, (p - 0.08) / 0.72))
        fill_ease = 1.0 - (1.0 - fill_p) ** 2
        if fill_ease > 0.01:
            painter.setBrush(QColor(t["accent"]))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w * fill_ease, 3.0), 1.5, 1.5)

        painter.end()
