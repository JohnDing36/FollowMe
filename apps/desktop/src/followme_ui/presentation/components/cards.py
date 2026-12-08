from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from .common import Card, badge, button, label, set_badge

STATUS_LABELS = {"in_progress": "进行中", "completed": "已完成", "interrupted": "已中断", "unfinished": "未完成"}
PERMISSION_LABELS = {"SCREEN": "画面感知", "EXCEL_INTERFACE": "Excel 接口", "CLOUD_TRANSFER": "云端传输", "PROJECT_MEMORY": "项目记忆"}
MODE_LABELS = {"HINT_NEXT": "下一步提示", "GUIDE_NEXT": "下一步指导", "GUIDE_CURRENT": "本步解释", "DYNAMIC_GOAL": "动态指导"}


class ContextCard(Card):
    def __init__(self):
        super().__init__("当前工作现场")
        self.caption = label("", "small")
        self.layout_box.addWidget(self.caption)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.tiles = []
        for index in range(4):
            tile = QFrame()
            tile.setObjectName("CellTile")
            box = QVBoxLayout(tile)
            box.setContentsMargins(11, 10, 11, 10)
            target, value = label("—", "small"), label("—", "value")
            box.addWidget(target)
            box.addWidget(value)
            grid.addWidget(tile, 0, index)
            grid.setColumnStretch(index, 1)
            self.tiles.append((target, value))
        self.layout_box.addLayout(grid)

    def render(self, observations, visible, mode):
        self.set_source(mode)
        self.caption.setText("合成工作现场 · 未读取任何真实工作簿" if visible and mode == "DEMO" else "现场暂不可用；需要当前活动任务及有效状态")
        if visible and mode == "EXCEL_DEMO":
            self.caption.setText("实际 Excel 只读观测 · B2:B5 · 本地规则分析")
        for index, (target, value) in enumerate(self.tiles):
            observation = observations[index] if visible and index < len(observations) else None
            target.setText(observation.target_label if observation else "状态未知")
            value.setText(observation.display_value or "语义未确定" if observation else "—")


class AlertCard(Card):
    def __init__(self, compact=False):
        super().__init__("需要留意", compact=compact, alert=True)
        self.reason = label()
        self.layout_box.addWidget(self.reason)
        self.details = QWidget()
        body = QVBoxLayout(self.details)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(7)
        self.location, self.impact, self.action = label("", "muted"), label(), label()
        for widget in (self.location, self.impact, self.action):
            body.addWidget(widget)
        self.layout_box.addWidget(self.details)
        self.toggle = button("展开详情" if compact else "收起详情", self._toggle)
        self.layout_box.addWidget(self.toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self._expanded = not compact
        self._has_alert = False
        self.details.setVisible(not compact)

    def _toggle(self):
        self._expanded = not self._expanded
        self.details.setVisible(self._expanded and self._has_alert)
        self.toggle.setText("收起详情" if self._expanded else "展开详情")

    def render(self, alert, visible, mode):
        self.set_source(mode)
        self._has_alert = bool(alert and visible)
        self.details.setVisible(self._has_alert and self._expanded)
        self.reason.setText(alert.reason_text if alert and visible else "当前没有新的提醒。" if visible else "现场已暂停，不能根据旧状态判断是否有问题。")
        self.location.setText(f"位置  {alert.location_text or '尚未确定'}" if alert and visible else "")
        self.impact.setText(f"可能影响  {alert.impact_text}" if alert and visible else "")
        self.action.setText(alert.suggested_action_text if alert and visible else "")
        self.toggle.setVisible(bool(alert and visible))
        self.details.setEnabled(bool(alert and visible))


class PermissionCard(Card):
    def __init__(self, send, compact=False):
        super().__init__("感知与权限", compact=compact)
        self.send = send
        self.task_id = None
        self.rows = {}
        kinds = ("SCREEN", "EXCEL_INTERFACE") if compact else tuple(PERMISSION_LABELS)
        for kind in kinds:
            row = QHBoxLayout()
            row.addWidget(label(PERMISSION_LABELS[kind]), 1)
            state = badge("未知")
            revoke = button("撤销", lambda _=False, k=kind: self._revoke(k))
            revoke.setFixedWidth(52)
            row.addWidget(state)
            row.addWidget(revoke)
            self.layout_box.addLayout(row)
            self.rows[kind] = (state, revoke)
        self.hint = label("", "small")
        self.layout_box.addWidget(self.hint)

    def _revoke(self, kind):
        if self.task_id:
            self.send("REQUEST_PERMISSION_FLOW", self.task_id, {"permission_kind": kind, "resource_ref": self.task_id, "flow_kind": "REVOKE_ONE"})

    def render(self, permissions, visible, mode, task_id):
        self.set_source(mode)
        self.task_id = task_id
        for kind, (state, revoke) in self.rows.items():
            fact = next((p for p in permissions if p.permission_kind == kind and p.resource_ref == task_id), None)
            known = visible and fact and fact.permission_fact.knowledge == "KNOWN"
            progress = fact.revoke_progress.value if fact and visible else None
            granted = known and fact.permission_fact.value == "GRANTED"
            if progress == "DRAINING":
                text, tone = "撤权等待中", "warning"
            elif progress == "COMPLETED":
                text, tone = "已撤销", "muted"
            elif known:
                text, tone = ("模拟许可", "positive") if granted and mode == "DEMO" else ("本次只读会话", "positive") if granted and mode == "EXCEL_DEMO" else ("已授权", "positive") if granted else ("未授权 · 暂停", "muted")
            else:
                text, tone = "状态未知", "muted"
            set_badge(state, text, tone)
            revoke.setEnabled(bool(granted and progress != "DRAINING"))
            state.setToolTip(fact.display_reason if fact and visible else "没有可依赖的当前权限状态")
        self.hint.setText("画面与接口独立。模拟许可不授予真实权限。" if mode == "DEMO" else "正式后端未接入，权限状态不可确认。")
        if mode == "EXCEL_DEMO":
            self.hint.setText("仅指定文件 B2:B5；撤销即停止读取。屏幕、云端、记忆均未启用。")


class VerificationCard(Card):
    def __init__(self, verify, finish, compact=False):
        super().__init__("重新核验", compact=compact)
        self.result = badge("等待核验")
        self.summary, self.coverage = label(), label("", "small")
        self.layout_box.addWidget(self.result, alignment=Qt.AlignmentFlag.AlignLeft)
        self.layout_box.addWidget(self.summary)
        self.layout_box.addWidget(self.coverage)
        self.verify = button("重新核验", verify, primary=True, name="重新核验")
        self.finish = button("完成并结束任务", finish, name="完成并结束任务")
        self.layout_box.addWidget(self.verify)
        self.layout_box.addWidget(self.finish)

    def render(self, check, visible, mode, can_act):
        self.set_source(mode)
        status = check.status if check and visible else "UNAVAILABLE"
        text, tone = {
            "NOT_REQUESTED": ("等待核验", "muted"), "PENDING": ("正在核验…", "warning"),
            "PASSED": ("模拟核验通过" if mode == "DEMO" else "核验通过", "positive"),
            "FAILED": ("仍需调整", "warning"), "INCONCLUSIVE": ("尚不能确认", "warning"),
            "UNAVAILABLE": ("状态不可用", "muted"),
        }.get(status, ("未知状态", "muted"))
        if mode == "EXCEL_DEMO" and check and check.task_outcome_ref and status == "PASSED":
            text = "本轮历史核验通过"
        set_badge(self.result, text, tone)
        self.summary.setText(check.summary if check and visible else "当前不能确认结果，请先恢复可用状态。")
        self.coverage.setText(check.coverage_text if check and visible else "读取成功、核验通过和任务结束分别确认。")
        self.verify.setEnabled(can_act and status != "PENDING")
        self.finish.setEnabled(can_act and status == "PASSED")


class GuidanceCard(Card):
    def __init__(self, send, compact=False):
        super().__init__("一起完成下一步", compact=compact)
        self.send, self.task_id, self.plan = send, None, None
        self.compact = compact
        self.goal, self.progress = label(), label("", "small")
        self.layout_box.addWidget(self.goal)
        self.layout_box.addWidget(self.progress)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.actions = []
        for text, kind in (("提示下一步", "REQUEST_HINT_NEXT"), ("指导下一步", "REQUEST_GUIDE_NEXT"), ("指导本步", "REQUEST_GUIDE_CURRENT")):
            action = button(text, lambda _=False, k=kind: self.send(k, self.task_id))
            if compact:
                action.setStyleSheet("padding: 6px 4px; font-size: 11px;")
            actions.addWidget(action)
            self.actions.append(action)
        self.layout_box.addLayout(actions)
        if not compact:
            dynamic = QHBoxLayout()
            self.small_goal = QLineEdit()
            self.small_goal.setMaxLength(8000)
            self.small_goal.setPlaceholderText("也可以输入一个小目标，连续指导…")
            dynamic.addWidget(self.small_goal, 1)
            self.dynamic_button = button("动态指导", self._dynamic)
            dynamic.addWidget(self.dynamic_button)
            self.layout_box.addLayout(dynamic)
        self.step_widgets = []
        for index in range(3):
            frame = QFrame()
            frame.setObjectName("StepTile")
            box = QVBoxLayout(frame)
            box.setContentsMargins(12, 10, 12, 10)
            title, detail = label(), label("", "muted")
            box.addWidget(title)
            box.addWidget(detail)
            self.layout_box.addWidget(frame)
            self.step_widgets.append((frame, title, detail))
        self.report = button("我已按这一步操作", self._report)
        self.layout_box.addWidget(self.report)

    def _report(self):
        if self.plan and self.plan.current_step_id:
            self.send("REPORT_STEP_ACTION", self.task_id, {"guidance_id": self.plan.guidance_id, "step_id": self.plan.current_step_id})

    def _dynamic(self):
        if self.small_goal.text().strip():
            self.send("REQUEST_DYNAMIC_GUIDANCE", self.task_id, {"small_goal_text": self.small_goal.text().strip()})

    def render(self, plan, visible, mode, can_act, task_id):
        self.set_source(mode)
        self.task_id, self.plan = task_id, plan if visible else None
        self.goal.setText(plan.small_goal if plan and visible else "当前没有可用指导；先查看任务和连接状态。")
        self.progress.setText(f"{MODE_LABELS.get(plan.mode, '指导')} · {plan.progress_text}" if plan and visible else "你的操作路径会受到尊重，核验以具体结果为准。")
        for action in self.actions:
            action.setEnabled(can_act)
        if not self.compact:
            self.small_goal.setEnabled(can_act)
            self.dynamic_button.setEnabled(can_act)
        for index, (frame, title, detail) in enumerate(self.step_widgets):
            step = plan.steps[index] if plan and visible and index < len(plan.steps) else None
            current = bool(step and step.step_id == plan.current_step_id)
            frame.setVisible(bool(step and (not self.compact or current)))
            if step:
                title.setText(f"{'●' if current else '○'}  {step.title}")
                detail.setText(step.detail)
                detail.setVisible(current or plan.mode != "DYNAMIC_GOAL")
                if frame.property("current") != current:
                    frame.setProperty("current", current)
                    frame.style().unpolish(frame)
                    frame.style().polish(frame)
        self.report.setEnabled(bool(can_act and plan and plan.current_step_id and plan.session_id))


class QuestionCard(Card):
    def __init__(self, send, compact=False):
        super().__init__("随时问我", compact=compact)
        self.send, self.task_id = send, None
        self.input = QLineEdit()
        self.input.setObjectName("QuestionInput")
        self.input.setMaxLength(8000)
        self.input.setPlaceholderText("例如：逐项相加也可以吗？")
        self.input.returnPressed.connect(self._ask)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        self.ask = button("发送", self._ask, primary=True)
        row.addWidget(self.ask)
        self.layout_box.addLayout(row)
        self.answer = label("演示答复为预设内容，未连接真实 AI。", "muted")
        self.layout_box.addWidget(self.answer)

    def _ask(self):
        if self.input.text().strip() and self.send("ASK_QUESTION", self.task_id, {"text": self.input.text().strip()}):
            self.input.clear()

    def render(self, answers, visible, mode, can_act, task_id):
        self.set_source(mode)
        self.task_id = task_id
        self.input.setEnabled(can_act)
        self.ask.setEnabled(can_act)
        if answers and visible:
            last = answers[-1]
            self.answer.setText(f"你：{last.small_goal}\n\nFollowMe · {'本地规则' if mode == 'EXCEL_DEMO' else 'DEMO'}：{last.steps[0].detail}")
        else:
            self.answer.setText("演示答复为预设内容，未连接真实 AI。" if mode == "DEMO" else "正式问答服务尚未接入。")
            if mode == "EXCEL_DEMO":
                self.answer.setText("本地规则仅解释当前合计练习，未连接真实 AI。")
