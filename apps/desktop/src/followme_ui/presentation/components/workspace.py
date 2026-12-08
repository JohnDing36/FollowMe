from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QMenu, QToolButton, QVBoxLayout, QWidget

from .cards import AlertCard, ContextCard, GuidanceCard, PermissionCard, QuestionCard, STATUS_LABELS, VerificationCard
from .common import badge, button, label, set_badge


class Workspace(QWidget):
    def __init__(self, presenter):
        super().__init__()
        self.presenter = presenter
        self.task_id = None
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 24)
        root.setSpacing(10)
        title_row = QHBoxLayout()
        self.goal = label("正在准备工作现场…", "title")
        title_row.addWidget(self.goal, 1)
        self.task_badge = badge("连接中")
        title_row.addWidget(self.task_badge)
        root.addLayout(title_row)
        self.stop = button("结束指导", lambda: presenter.request_stop(self.task_id))
        title_row.addWidget(self.stop)
        self.scope, self.progress = label("", "muted"), label()
        root.addWidget(self.scope)
        root.addWidget(self.progress)
        self.history_row = QWidget()
        history = QHBoxLayout(self.history_row)
        history.setContentsMargins(0, 0, 0, 0)
        self.history_note = label("", "muted")
        self.activate = button("设为活动任务", self._activate)
        self.resume = button("恢复并重新核验", self._resume)
        self.more = QToolButton()
        self.more.setText("结束任务 ▾")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more)
        menu.addAction("中断任务", lambda: self._end("INTERRUPTED"))
        menu.addAction("标记为未完成", lambda: self._end("UNFINISHED"))
        self.more.setMenu(menu)
        history.addWidget(self.history_note, 1)
        history.addWidget(self.activate)
        history.addWidget(self.resume)
        title_row.addWidget(self.more)
        root.addWidget(self.history_row)
        quick = QHBoxLayout()
        self.quick_actions = []
        for text, kind in (("提示下一步", "REQUEST_HINT_NEXT"), ("指导下一步", "REQUEST_GUIDE_NEXT"), ("指导本步", "REQUEST_GUIDE_CURRENT")):
            action = button(text, lambda _=False, k=kind: presenter.send(k, self.task_id), primary=kind == "REQUEST_GUIDE_NEXT")
            quick.addWidget(action)
            self.quick_actions.append(action)
        quick.addWidget(button("快速提问", lambda: self.question.input.setFocus()))
        quick.addStretch()
        root.addLayout(quick)
        self.grid = QGridLayout()
        self.grid.setSpacing(16)
        root.addLayout(self.grid)
        self.left, self.right = QWidget(), QWidget()
        left_box, right_box = QVBoxLayout(self.left), QVBoxLayout(self.right)
        for box in (left_box, right_box):
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(16)
        self.context = ContextCard()
        self.alert = AlertCard()
        self.ignore = button("忽略当前提醒", lambda: presenter.dismiss_alert(self._current_alert) if self._current_alert else None)
        self.alert.layout_box.addWidget(self.ignore)
        self._current_alert = None
        self.guidance = GuidanceCard(presenter.send)
        self.question = QuestionCard(presenter.send)
        for widget in (self.alert, self.guidance, self.question, self.context):
            left_box.addWidget(widget)
        left_box.addStretch()
        self.permissions = PermissionCard(presenter.send)
        self.verification = VerificationCard(self._verify, lambda: self._end("FINISHED"))
        right_box.addWidget(self.permissions)
        right_box.addWidget(self.verification)
        right_box.addWidget(label("你亲手操作，FollowMe 提供建议和核验。正确但不同的路径同样可以。", "muted"))
        right_box.addStretch()
        self._wide = None
        self._arrange(False)

    def _arrange(self, wide):
        if self._wide == wide:
            return
        self._wide = wide
        self.grid.addWidget(self.left, 0, 0)
        self.grid.addWidget(self.right, 0 if wide else 1, 1 if wide else 0)
        self.grid.setColumnStretch(0, 3)
        self.grid.setColumnStretch(1, 1 if wide else 0)
        self.right.setMaximumWidth(330 if wide else 16777215)
        self.right.setMinimumWidth(280 if wide else 0)

    def resizeEvent(self, event):
        self._arrange(self.width() >= 910)
        super().resizeEvent(event)

    def _activate(self):
        self.presenter.send("ACTIVATE_TASK_INTENT", self.task_id)

    def _resume(self):
        self.presenter.send("RESUME_TASK_INTENT", self.task_id)

    def _verify(self):
        self.presenter.send("REQUEST_VERIFICATION", self.task_id)

    def _end(self, outcome):
        self.presenter.send("REQUEST_TASK_END", self.task_id, {"requested_outcome": outcome})

    def render(self, state):
        snapshot = state.snapshot
        task = state.selected_task
        mode = snapshot.mode if snapshot else None
        self.task_id = task.task_id if task else None
        active = bool(task and snapshot and snapshot.active_task.active_task_id == task.task_id)
        visible = state.sensitive_visible
        status = task.backend_product_status.value if task and visible else None
        ended = status in ("completed", "interrupted", "unfinished")
        self.goal.setText(task.goal_text if task else "正式工作现场尚未连接" if snapshot and mode == "PRODUCTION" else "正在准备工作现场…")
        self.scope.setText(task.scope_summary if task else "连接正式服务后，任务目标与进度会在这里显示。")
        self.progress.setText(task.progress_text if task and visible else "状态不可用，不能依赖旧现场继续操作。")
        set_badge(self.task_badge, STATUS_LABELS.get(status, "状态未知"), "positive" if status == "completed" else "muted")
        self.history_note.setText("当前活动任务" if active else "正在查看历史任务" if ended else "正在查看另一个任务；查看不会切换活动任务")
        self.history_row.setVisible(bool(task and not active))
        self.activate.setVisible(bool(task and not active and not ended))
        self.activate.setEnabled(visible)
        self.resume.setVisible(bool(task and ended))
        self.resume.setEnabled(visible)
        self.more.setVisible(bool(task and active and not ended))
        self.more.setEnabled(visible)
        permissions = snapshot.permissions if snapshot else ()
        excel = next((p for p in permissions if p.resource_ref == self.task_id and p.permission_kind == "EXCEL_INTERFACE"), None)
        can_act = bool(visible and active and status == "in_progress" and excel and excel.permission_fact.value == "GRANTED")
        for action in self.quick_actions:
            action.setEnabled(can_act)
        guides = tuple(g for g in snapshot.guidance if g.task_id == self.task_id) if snapshot else ()
        plan = next((g for g in guides if g.current_step_id is not None), None)
        answers = tuple(g for g in guides if g.current_step_id is None)
        alert = next((a for a in snapshot.alerts if a.task_id == self.task_id), None) if snapshot else None
        check = next((v for v in snapshot.verifications if v.task_id == self.task_id), None) if snapshot else None
        self.context.render(snapshot.context if snapshot else (), visible and active, mode)
        self._current_alert = alert
        decision = alert.presentation.decision_fact.value if alert else None
        self.alert.render(alert, visible, mode)
        self.alert.setVisible(bool(visible and alert and decision != "IN_GUIDANCE" and (decision != "PRIMARY" or not self.presenter.floating_visible)))
        self.ignore.setVisible(decision == "PRIMARY")
        self.ignore.setEnabled(can_act)
        if alert and decision == "QUIET":
            self.alert.reason.setText("已忽略本轮提醒 · 问题仍保留\n" + alert.reason_text)
        session = self.presenter.session_for(self.task_id)
        self.stop.setVisible(bool(session and session.session_id))
        self.stop.setEnabled(bool(session and session.state_fact.value != "STOPPED"))
        self.stop.setToolTip(self.presenter.stop_caption(self.task_id))
        if plan and plan.session_id in state.suppressed_sessions:
            plan = None
        if self.presenter.stop_caption(self.task_id):
            self.progress.setText(self.progress.text() + "\n" + self.presenter.stop_caption(self.task_id))
        self.guidance.render(plan, visible, mode, can_act, self.task_id)
        self.question.render(answers, visible, mode, can_act, self.task_id)
        self.permissions.render(permissions, visible, mode, self.task_id)
        self.verification.render(check, visible, mode, can_act)
