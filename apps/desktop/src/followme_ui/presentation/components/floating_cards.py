"""Presentation-only status indicators and detached-looking notification bubble."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from .common import badge, button, label, line_icon, set_badge


def shadow(widget, blur=24, offset=6):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, offset)
    effect.setColor(QColor(46, 36, 87, 38))
    widget.setGraphicsEffect(effect)


class PermissionIndicator(QWidget):
    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        self.dot = QLabel()
        self.dot.setFixedSize(9, 9)
        self.text = label(caption, wrap=False)
        self.text.setStyleSheet("color: #27213D; font-size: 13px;")
        row.addWidget(self.dot)
        row.addWidget(self.text)
        self.tone = "unknown"
        self.render(None, False, None)

    def render(self, permission, visible, mode):
        # Colors format backend facts only. This indicator cannot grant access.
        known = bool(visible and permission and permission.permission_fact.knowledge == "KNOWN")
        progress = permission.revoke_progress.value if permission and visible else None
        granted = known and permission.permission_fact.value == "GRANTED"
        if progress == "DRAINING":
            self.tone, text, color = "waiting", self.caption + "撤权中", "#F1B449"
        elif granted:
            self.tone, text, color = "granted", self.caption, "#67CD30"
        elif known:
            self.tone, text, color = "denied", self.caption + "暂停", "#B7B0C6"
        else:
            self.tone, text, color = "unknown", self.caption + "未知", "#B7B0C6"
        self.dot.setStyleSheet(f"background: {color}; border-radius: 4px;")
        self.text.setText(text)
        self.setToolTip(("DEMO · " if mode == "DEMO" else "") +
            (permission.display_reason if permission and visible else "当前状态未知，不能确认授权"))


class BubbleArrow(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(13)
        self.points_down = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        center = self.width() / 2
        base, tip = (0, 13) if self.points_down else (13, 0)
        painter.drawPolygon(QPolygonF([QPointF(center - 12, base), QPointF(center, tip), QPointF(center + 12, base)]))


class FloatingAlertBubble(QFrame):
    def __init__(self, guide, dismiss):
        super().__init__()
        self.setObjectName("FloatingAlert")
        self._alert = None
        self._expanded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 11)
        layout.setSpacing(7)
        header = QHBoxLayout()
        header.setSpacing(6)
        warning = QLabel()
        warning.setPixmap(line_icon("warning", size=22).pixmap(22, 22))
        warning.setFixedSize(22, 22)
        header.addWidget(warning)
        self.title = label("这里可能需要检查")
        self.title.setObjectName("AlertTitle")
        header.addWidget(self.title, 1)
        self.source = badge("DEMO", "demo")
        header.addWidget(self.source)
        self.close_button = QToolButton()
        self.close_button.setObjectName("IconButton")
        self.close_button.setIcon(line_icon("close", "#888099", 18))
        self.close_button.setToolTip("收起这条提醒，不会将问题标记为已解决")
        self.close_button.clicked.connect(dismiss)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        pill = QFrame()
        pill.setStyleSheet("QFrame { background: #F0EFF6; border: none; border-radius: 12px; }")
        pill_box = QHBoxLayout(pill)
        pill_box.setContentsMargins(8, 4, 10, 4)
        pill_box.setSpacing(6)
        marker = QLabel()
        marker.setPixmap(line_icon("location", "#80778F", 15).pixmap(15, 15))
        pill_box.addWidget(marker)
        self.location = label("", wrap=True)
        self.location.setStyleSheet("font-size: 12px; color: #6E657F;")
        pill_box.addWidget(self.location)
        layout.addWidget(pill, alignment=Qt.AlignmentFlag.AlignLeft)
        self.reason = label()
        self.reason.setStyleSheet("font-size: 13px; color: #28223B;")
        self.impact = label("", "muted")
        self.suggestion = label()
        self.suggestion.setStyleSheet("font-size: 12px; color: #55496E;")
        layout.addWidget(self.reason)
        layout.addWidget(self.impact)
        layout.addWidget(self.suggestion)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.guide_button = button("指导修改", guide, primary=True)
        self.guide_button.setIcon(line_icon("guide", "white", 19))
        self.evidence_button = button("查看依据", self._toggle_evidence)
        self.evidence_button.setIcon(line_icon("evidence", "#827792", 17))
        self.ignore_button = button("忽略", dismiss)
        self.ignore_button.setIcon(line_icon("ignore", "#827792", 17))
        for widget in (self.guide_button, self.evidence_button, self.ignore_button):
            widget.setStyleSheet("font-size: 12px; padding: 4px 5px;")
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.evidence = label("", "small")
        self.evidence.hide()
        layout.addWidget(self.evidence)

    def _toggle_evidence(self):
        self._expanded = not self._expanded
        self.evidence.setVisible(self._expanded and self._alert is not None)

    def render(self, alert, visible, mode, can_act):
        self._alert = alert if visible else None
        set_badge(self.source, "DEMO" if mode == "DEMO" else "来源待确认", "demo" if mode == "DEMO" else "muted")
        if mode == "EXCEL_DEMO":
            set_badge(self.source, "本地规则", "demo")
        self.location.setText("位置：" + (alert.location_text or "尚未确定") if alert and visible else "位置：未知")
        self.reason.setText(alert.reason_text if alert and visible else "现场状态不可用，不能继续依赖旧提醒。")
        self.impact.setText("可能影响：" + alert.impact_text if alert and visible else "")
        self.suggestion.setText(alert.suggested_action_text if alert and visible else "")
        self.evidence.setText("依据范围：" + alert.evidence_scope_text if alert and visible else "")
        self.evidence.setVisible(self._expanded and self._alert is not None)
        self.guide_button.setEnabled(can_act)
        self.evidence_button.setEnabled(bool(alert and visible))
