"""Only this optional DEMO panel receives the separate scenario-control port."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ..presentation.components.common import badge, button, label


class _Relay(QObject):
    feedback = Signal(str)


class DemoControlPanel(QFrame):
    def __init__(self, controls):
        super().__init__()
        self.setObjectName("Card")
        self._controls, self._task_id = controls, None
        self._relay = _Relay(self)
        self._relay.feedback.connect(self._feedback)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        row = QHBoxLayout()
        toggle = button("演示控制台 ▾", self._toggle)
        row.addWidget(toggle)
        row.addWidget(badge("只改变合成现场", "demo"))
        row.addStretch()
        self.reset = button("重置全部 DEMO", lambda: self._apply("RESET_DEMO"))
        self.reset.setToolTip("重建所有合成任务并清除演示故障；不操作真实 Excel 或权限。未发送草稿和窗口位置保留。")
        row.addWidget(self.reset)
        layout.addLayout(row)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 8, 0, 0)
        self.target = label("", "muted")
        body.addWidget(self.target)
        row = QHBoxLayout()
        self.scene = QComboBox()
        for title, value in (
            ("原始漏项：SUM(B2:B3)", "ORIGINAL"),
            ("模拟亲手修正：SUM(B2:B4)", "SUM_CORRECT"),
            ("模拟另一正确路径：B2+B3+B4", "ALTERNATIVE_CORRECT"),
        ):
            self.scene.addItem(title, value)
        row.addWidget(self.scene, 1)
        row.addWidget(button("应用模拟操作", lambda: self._apply(self.scene.currentData()), primary=True))
        body.addLayout(row)
        row = QHBoxLayout()
        self.fault = QComboBox()
        for title, value in (
            ("新证据：漏项金额变化", "NEW_EVIDENCE"),
            ("风险升级", "RISK_UPGRADE"),
            ("停止确认延迟", "STOP_DELAYED"),
            ("停止一直待确认", "STOP_STALL"),
            ("画面未授权（接口不变）", "SCREEN_DENIED"),
            ("接口未授权（画面不变）", "EXCEL_DENIED"),
            ("恢复两类模拟许可", "RESTORE_PERMISSIONS"),
            ("断开演示连接", "DISCONNECT"), ("恢复演示连接", "RECONNECT"),
            ("让业务状态过期（仍有心跳）", "FREEZE"), ("恢复新鲜状态", "RESTORE_FRESHNESS"),
            ("下次撤权保持排空等待", "REVOKE_STALL"),
        ):
            self.fault.addItem(title, value)
        row.addWidget(self.fault, 1)
        row.addWidget(button("应用状态场景", lambda: self._apply(self.fault.currentData())))
        body.addLayout(row)
        self.feedback = label("先模拟你亲手操作，再回到指导区报告并请求核验。这里不修改真实 Excel。", "small")
        body.addWidget(self.feedback)
        layout.addWidget(self.body)
        self.body.hide()

    def _toggle(self):
        self.body.setVisible(not self.body.isVisible())

    def _feedback(self, text):
        self.feedback.setText(text)

    def _apply(self, scene):
        future = self._controls.apply(scene, self._task_id)
        def done(completed):
            try:
                completed.result()
                text = "全部 DEMO 已重置，回到初始合成场景。" if scene == "RESET_DEMO" else "DEMO 场景已更新；核验结论仍需重新请求。"
            except Exception:
                text = "无法应用场景；请先选择或恢复一个活动任务。"
            self._relay.feedback.emit(text)
        future.add_done_callback(done)

    def render(self, state):
        snapshot = state.snapshot
        self._task_id = snapshot.active_task.active_task_id if snapshot else None
        # During disconnect a historical target is safe only for fixed DEMO
        # reconnect fixtures. The backend resolves any scene's actual target.
        active = next((t for t in snapshot.task_catalog.tasks if t.task_id == self._task_id), None) if snapshot else None
        self.target.setText(f"模拟目标：{active.goal_text}" if active else "连接/状态场景可用于恢复；合成现场修改需要活动任务。")
