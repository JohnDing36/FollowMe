"""Task-bound presentation dialogs styled with the FollowMe Studio Design System."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTextEdit,
    QVBoxLayout,
)

from .design_system import apply_widget_style, build_dialog_stylesheet
from .desktop_guardian import IDLE_PRESETS
from .e18_ui import apply_theme as apply_window_theme
from .local_preferences import LEVELS
from .qt_input import ImeSafeLineEdit


def validate_answer(payload):
    """Plain-data display check; UI must never import backend/model transport."""
    answer, ids, clarify, question = (payload[key] for key in ("answer", "evidence_ids", "needs_clarification", "question"))
    if (type(answer) is not str or not 1 <= len(answer) <= 2000 or not answer.strip()
            or type(ids) is not list or len(ids) > 200 or any(type(item) is not str for item in ids)
            or len(ids) != len(set(ids)) or type(clarify) is not bool
            or type(question) is not str or len(question) > 600
            or (clarify and not question.strip()) or (not clarify and (question or not ids))):
        raise ValueError("Invalid task answer")


def label(text, *, name=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    if name:
        widget.setObjectName(name)
    return widget


class TaskChatDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("FollowMe · 当前任务对话")
        self.resize(600, min(600, self.screen().availableGeometry().height() - 80))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.addWidget(label("当前任务对话", name="E18TaskTitle"))
        header.addStretch(1)
        layout.addLayout(header)

        banner = QFrame()
        banner.setObjectName("DialogBanner")
        banner_layout = QVBoxLayout(banner)
        banner_layout.setContentsMargins(12, 10, 12, 10)
        banner_layout.setSpacing(4)
        banner_layout.addWidget(label(
            "发送会外发：任务文字、当前获准观测、你的问题和同一观测下最多3轮历史。请勿输入密钥或私人信息。回答不修改任务、权限或Excel。",
            name="E18Muted",
        ))
        self.freshness = label(
            "仅基于最近一次读取；对话不会重新读取Excel，表格可能已变化。修改后请显式重新读取再提问。",
            name="E18Muted",
        )
        banner_layout.addWidget(self.freshness)
        layout.addWidget(banner)

        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setUndoRedoEnabled(False)
        self.transcript.setPlaceholderText("对话记录将显示在这里；请在下方输入框输入问题并发送。")
        layout.addWidget(self.transcript, 1)

        self.status = label("", name="E18Muted")
        layout.addWidget(self.status)

        composer_row = QHBoxLayout()
        composer_row.setSpacing(8)
        self.entry = ImeSafeLineEdit()
        self.entry.setMaxLength(1200)
        self.entry.setMinimumHeight(36)
        self.entry.setPlaceholderText("对当前任务提问、补充或指出建议的问题")
        self.entry.textChanged.connect(
            lambda: self.send.setEnabled(self.owner._can_analyze() and bool(self.entry.text().strip()))
        )
        composer_row.addWidget(self.entry, 1)

        self.send = QPushButton("发送当前问题")
        self.send.setProperty("role", "primary")
        self.send.setMinimumHeight(36)
        self.send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send.clicked.connect(self.submit)
        self.entry.returnPressed.connect(self.submit)
        composer_row.addWidget(self.send)
        layout.addLayout(composer_row)

        self.apply_theme(getattr(owner, "_ui_theme", "light"))
        owner.presentation_changed.connect(self.refresh)
        self.refresh()

    def apply_theme(self, theme="light"):
        self.setStyleSheet(build_dialog_stylesheet(theme))
        apply_widget_style(self, theme)

    def submit(self):
        if self.owner.submit_question(self.entry.text()):
            self.entry.clear()

    def refresh(self):
        pending_items = []
        if self.owner._pending_question:
            pending_items.append("你（等待回答）：" + self.owner._pending_question)
        if getattr(self.owner, "_queued_question", None):
            pending_items.append("你（排队中）：" + self.owner._queued_question)
        self.transcript.setPlainText("\n\n".join(self.owner._chat_messages + pending_items))
        self.status.setText(self.owner.chat_status())
        self.send.setEnabled(self.owner._can_analyze() and bool(self.entry.text().strip()))
        self.entry.setEnabled(not self.owner._closing and not self.owner._busy)

    def showEvent(self, event):
        self.apply_theme(getattr(self.owner, "_ui_theme", "light"))
        self.refresh()
        if self.entry.isEnabled():
            self.entry.setFocus()
        super().showEvent(event)


class TaskSettingsDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("FollowMe · 基础设置")
        self.resize(476, 460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        layout.addWidget(label("基础设置", name="E18TaskTitle"))

        # Help level card
        level_card = QFrame()
        level_card.setObjectName("DialogCard")
        level_layout = QVBoxLayout(level_card)
        level_layout.setContentsMargins(16, 14, 16, 14)
        level_layout.setSpacing(8)
        level_layout.addWidget(label("帮助强度", name="E18CardTitle"))
        level_layout.addWidget(label(
            "帮助强度只控制读取失败后的本地邀请：安静不主动邀请；适中连续失败2次；积极失败1次。不会因停留时间自动打扰，也不会自动请求模型。错误和授权状态始终显示。",
            name="E18Muted",
        ))
        self.level = QComboBox()
        for key, text in LEVELS.items():
            self.level.addItem(text, key)
        self.level.setCurrentIndex(self.level.findData(owner._help_level))
        level_layout.addWidget(self.level)
        layout.addWidget(level_card)

        # Appearance card
        theme_card = QFrame()
        theme_card.setObjectName("DialogCard")
        theme_layout = QHBoxLayout(theme_card)
        theme_layout.setContentsMargins(16, 12, 16, 12)
        theme_layout.setSpacing(10)
        theme_info = QVBoxLayout()
        theme_info.setSpacing(2)
        theme_info.addWidget(label("界面外观", name="E18CardTitle"))
        theme_info.addWidget(label("支持浅色暖白与深色炭黑主题实时切换", name="E18Muted"))
        theme_layout.addLayout(theme_info, 1)
        self.theme_box = QComboBox()
        self.theme_box.addItem("浅色暖白（默认）", "light")
        self.theme_box.addItem("深色炭黑", "dark")
        current_theme = getattr(owner, "_ui_theme", "light")
        self.theme_box.setCurrentIndex(0 if current_theme == "light" else 1)
        self.theme_box.currentIndexChanged.connect(self._apply_selected_theme)
        theme_layout.addWidget(self.theme_box)
        layout.addWidget(theme_card)

        # Full-desktop proactive guardian card (explicit opt-in/off + idle threshold)
        guardian_card = QFrame()
        guardian_card.setObjectName("DialogCard")
        g_layout = QVBoxLayout(guardian_card)
        g_layout.setContentsMargins(16, 12, 16, 12)
        g_layout.setSpacing(8)
        g_layout.addWidget(label("全桌面主动守护", name="E18CardTitle"))
        from PySide6.QtWidgets import QCheckBox
        self.guardian_enabled = QCheckBox("开启全桌面实时守护（自动感知任意前台软件报错与卡顿，零截屏不代点）")
        guardian = getattr(owner, "_guardian", None)
        self.guardian_enabled.setChecked(bool(guardian and guardian.enabled))
        g_layout.addWidget(self.guardian_enabled)

        idle_row = QHBoxLayout()
        idle_row.setSpacing(8)
        idle_row.addWidget(label("长时间无操作提醒时机", name="E18Muted"), 1)
        self.idle_box = QComboBox()
        for sec, text in IDLE_PRESETS:
            self.idle_box.addItem(text, sec)
        cur_idle = guardian.idle_threshold if guardian is not None else 30
        idle_idx = self.idle_box.findData(cur_idle)
        self.idle_box.setCurrentIndex(idle_idx if idle_idx >= 0 else 1)
        idle_row.addWidget(self.idle_box)
        g_layout.addLayout(idle_row)
        layout.addWidget(guardian_card)

        self.status = label("仅保存帮助强度与守护偏好；不保存聊天、表格内容或密钥。", name="E18Muted")
        layout.addWidget(self.status)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.save = QPushButton("保存设置")
        self.save.setProperty("role", "primary")
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(self._save)
        footer.addWidget(self.save)
        layout.addLayout(footer)

        self.apply_theme(current_theme)
        owner.presentation_changed.connect(self.refresh)

    def _apply_selected_theme(self):
        chosen = self.theme_box.currentData()
        if chosen in ("light", "dark"):
            apply_window_theme(self.owner, chosen)

    def apply_theme(self, theme="light"):
        self.setStyleSheet(build_dialog_stylesheet(theme))
        apply_widget_style(self, theme)
        idx = 0 if theme == "light" else 1
        if self.theme_box.currentIndex() != idx:
            self.theme_box.blockSignals(True)
            self.theme_box.setCurrentIndex(idx)
            self.theme_box.blockSignals(False)

    def _save(self):
        if hasattr(self.owner, "save_guardian_settings"):
            self.owner.save_guardian_settings(
                self.guardian_enabled.isChecked(),
                int(self.idle_box.currentData()),
            )
        if self.owner.save_help_level(self.level.currentData()):
            self.status.setText("帮助强度与全桌面守护设置已保存在本机；权限未改变。")
        else:
            self.status.setText("设置未保存，请检查本机目录权限。")

    def refresh(self):
        self.save.setEnabled(not self.owner._closing)

    def showEvent(self, event):
        self.apply_theme(getattr(self.owner, "_ui_theme", "light"))
        super().showEvent(event)
