from PySide6.QtCore import QPoint, QRectF, QSize, QTimer, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QMenu, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from .components.cards import GuidanceCard, QuestionCard
from .components.common import BrandMark, badge, button, label, line_icon, set_badge
from .components.floating_cards import BubbleArrow, FloatingAlertBubble, PermissionIndicator


class _DetailsScrollArea(QScrollArea):
    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        # A transparent viewport must not leave copied pixels from its old position.
        self.viewport().update()
        self.window().update()


class _DragHeader(QFrame):
    def __init__(self, panel):
        super().__init__()
        self.panel, self._offset = panel, None
        self.setObjectName("AssistHeader")
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = event.globalPosition().toPoint() - self.panel.shell.mapToGlobal(QPoint())

    def mouseMoveEvent(self, event):
        if self._offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.panel._move_anchor(event.globalPosition().toPoint() - self._offset)

    def mouseReleaseEvent(self, event):
        self._offset = None


class FloatingPanel(QWidget):
    def __init__(self, presenter, open_main):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("FollowMe · 悬浮面板")
        self.presenter, self._open_main = presenter, open_main
        self._task_id, self._state, self._alert_key = None, None, None
        self._stop_task_id = None
        self._ignored = set()
        self._folded, self._details_open = False, False
        self._last_answer = None
        self._focus_part = None
        self._anchor = None
        self._placing = False
        self._expands_up = False
        self.setMinimumSize(380, 72)
        self.resize(380, 500)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 12)
        root.setSpacing(0)
        self.shell = QFrame()
        self.shell.setObjectName("AssistShell")
        shell_box = QVBoxLayout(self.shell)
        shell_box.setContentsMargins(0, 0, 0, 0)
        shell_box.setSpacing(0)

        header = _DragHeader(self)
        header_box = QVBoxLayout(header)
        header_box.setContentsMargins(12, 7, 10, 6)
        header_box.setSpacing(1)
        bar = QHBoxLayout()
        bar.setSpacing(5)
        bar.addWidget(BrandMark(21))
        wordmark = label("FollowMe", wrap=False)
        wordmark.setStyleSheet("color: #201052; font-size: 18px; font-weight: 700;")
        bar.addWidget(wordmark)
        self.mode_badge = badge("未连接")
        bar.addWidget(self.mode_badge)
        bar.addStretch(1)
        self.fold_button = QToolButton()
        self.fold_button.setObjectName("IconButton")
        self.fold_button.setFixedSize(25, 25)
        self.fold_button.setText("−")
        self.fold_button.setToolTip("收起助手；不停止指导、任务或观察")
        self.fold_button.setAccessibleName("收起助手")
        self.fold_button.clicked.connect(self._fold)
        bar.addWidget(self.fold_button)
        self.gear = QToolButton()
        self.gear.setObjectName("IconButton")
        self.gear.setIcon(line_icon("settings", "#4D416D", 21))
        self.gear.setToolTip("设置、权限详情与窗口选项")
        self.gear.setFixedSize(25, 25)
        self.gear.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.gear)
        menu.addAction("打开主界面 / 权限详情", open_main)
        menu.addAction("刷新状态", presenter.refresh)
        menu.addAction("展开 / 收起指导步骤", self._toggle_details)
        self.pin = menu.addAction("始终置顶")
        self.pin.setCheckable(True)
        self.pin.setChecked(True)
        self.pin.triggered.connect(self._pin)
        self.fold = menu.addAction("收起助手")
        self.fold.triggered.connect(self._fold)
        menu.addAction("显示当前提醒", self._restore_alert)
        menu.addSeparator()
        menu.addAction("隐藏悬浮面板", self.hide)
        self.gear.setMenu(menu)
        bar.addWidget(self.gear)
        header_box.addLayout(bar)
        status_row = QHBoxLayout()
        status_row.setSpacing(12)
        self.screen_status = PermissionIndicator("画面")
        self.interface_status = PermissionIndicator("接口")
        status_row.addWidget(self.screen_status)
        status_row.addWidget(self.interface_status)
        status_row.addStretch()
        self.stop = button("结束指导", lambda: presenter.request_stop(self._stop_task_id))
        self.stop.setObjectName("TextButton")
        status_row.addWidget(self.stop)
        self.open_main_button = button("主界面 ↗", open_main)
        self.open_main_button.setObjectName("TextButton")
        self.open_main_button.setToolTip("打开共享任务上下文的完整工作空间")
        status_row.addWidget(self.open_main_button)
        header_box.addLayout(status_row)
        shell_box.addWidget(header)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(12, 2, 12, 8)
        body.setSpacing(7)
        self.task_button = QPushButton()
        self.task_button.setObjectName("TaskPicker")
        self.task_button.clicked.connect(self._task_menu)
        picker = QHBoxLayout(self.task_button)
        picker.setContentsMargins(10, 4, 9, 4)
        picker.setSpacing(2)
        caption = label("当前任务：", wrap=False)
        caption.setStyleSheet("font-size: 12px; color: #4D4069;")
        self.task_label = label("正在连接…", wrap=False)
        self.task_label.setStyleSheet("font-size: 12px; color: #29203F; font-weight: 600;")
        from PySide6.QtWidgets import QLabel
        chevron = QLabel()
        chevron.setPixmap(line_icon("down", "#7C7095", 17).pixmap(17, 17))
        for widget in (caption, self.task_label, chevron):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        picker.addWidget(caption)
        picker.addWidget(self.task_label, 1)
        picker.addWidget(chevron)
        body.addWidget(self.task_button)

        quick = QHBoxLayout()
        quick.setSpacing(8)
        self.hint = button("提示下一步", lambda: self._guide("REQUEST_HINT_NEXT"))
        self.hint.setObjectName("FloatHint")
        self.hint.setIcon(line_icon("next", "#6D45FF", 20))
        self.hint.setIconSize(QSize(20, 20))
        self.next_guide = button("指导下一步", lambda: self._guide("REQUEST_GUIDE_NEXT"))
        self.next_guide.setObjectName("FloatGuide")
        self.next_guide.setIcon(line_icon("guide", "white", 21))
        self.next_guide.setIconSize(QSize(21, 21))
        quick.addWidget(self.hint, 1)
        quick.addWidget(self.next_guide, 1)
        body.addLayout(quick)

        self.question = QuestionCard(presenter.send, compact=True)
        self.question.setObjectName("FloatComposer")
        self.question.heading.hide()
        self.question.source.hide()
        self.question.layout_box.setContentsMargins(0, 0, 5, 0)
        self.question.layout_box.setSpacing(0)
        self.question.input.setPlaceholderText("有什么想问的？")
        self.question.ask.setText("")
        self.question.ask.setObjectName("FloatSend")
        self.question.ask.setIcon(line_icon("send", "#6744FC", 23))
        self.question.ask.setIconSize(QSize(23, 23))
        self.question.ask.setFixedSize(32, 35)
        self.question.ask.setToolTip("发送提问（DEMO 预设答复）")
        self.question.layout_box.removeWidget(self.question.answer)
        body.addWidget(self.question)

        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(7)
        self.current = button("指导本步", lambda: self._guide("REQUEST_GUIDE_CURRENT"))
        self.verify = button("重新核验", lambda: presenter.send("REQUEST_VERIFICATION", self._task_id))
        self.show_steps = button("展开步骤 ▾", self._toggle_details)
        for widget in (self.current, self.verify, self.show_steps):
            widget.setObjectName("TextButton")
            tools.addWidget(widget)
        tools.addStretch()
        body.addWidget(self.tools)
        self.connection = label("", "small")
        body.addWidget(self.connection)
        self.result = label("", "small")
        self.result.setWordWrap(True)
        body.addWidget(self.result)
        shell_box.addWidget(self.body)
        root.addWidget(self.shell)

        self.tail_scroll = _DetailsScrollArea()
        self.tail_scroll.setWidgetResizable(True)
        self.tail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tail_scroll.setMinimumHeight(35)
        self.tail_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.tail_scroll.viewport().setAutoFillBackground(False)
        self.tail_scroll.viewport().setObjectName("FloatingViewport")
        self.tail_scroll.viewport().setStyleSheet("#FloatingViewport { background: transparent; }")
        self.tail = QWidget()
        self.tail.setObjectName("FloatingTail")
        self.tail.setStyleSheet("#FloatingTail { background: transparent; }")
        tail_box = QVBoxLayout(self.tail)
        tail_box.setContentsMargins(6, 0, 6, 6)
        tail_box.setSpacing(8)
        self.notification = QWidget()
        notification_box = QVBoxLayout(self.notification)
        notification_box.setContentsMargins(0, 0, 0, 4)
        notification_box.setSpacing(0)
        self.bubble_arrow = BubbleArrow()
        notification_box.addWidget(self.bubble_arrow)
        self.alert = FloatingAlertBubble(lambda: self._guide("REQUEST_GUIDE_CURRENT", True), self._dismiss_alert)
        self.alert.evidence_button.clicked.connect(self._queue_fit)
        self.alert.close_button.clicked.disconnect()
        self.alert.close_button.clicked.connect(self._close_alert)
        notification_box.addWidget(self.alert)
        tail_box.addWidget(self.notification)
        self.guidance = GuidanceCard(presenter.send, compact=True)
        for action in self.guidance.actions:
            action.hide()
        tail_box.addWidget(self.guidance)
        self.response = QFrame()
        self.response.setObjectName("Response")
        response_box = QVBoxLayout(self.response)
        response_box.setContentsMargins(15, 13, 15, 13)
        self.response_caption = label("FollowMe · DEMO 预设答复", "small")
        response_box.addWidget(self.response_caption)
        response_box.addWidget(self.question.answer)
        tail_box.addWidget(self.response)
        tail_box.addStretch()
        self.tail_scroll.setWidget(self.tail)
        root.addWidget(self.tail_scroll, 1)
        self._task_popup = None
        self._fit_pending = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._fit_height)

    def _pin(self, checked):
        position = self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        self.show()
        self.move(position)

    def _fold(self):
        self._folded = not self._folded
        self.body.setVisible(not self._folded)
        self.fold.setText("展开助手" if self._folded else "收起助手")
        self.fold_button.setText("＋" if self._folded else "−")
        self.fold_button.setAccessibleName("展开助手" if self._folded else "收起助手")
        self.fold_button.setToolTip("展开助手" if self._folded else "收起助手；不停止指导、任务或观察")
        self._update_tail()
        self._queue_fit()

    def _guide(self, kind, from_alert=False):
        payload = None
        if from_alert and self._state and self._state.snapshot:
            alert = next((a for a in self._state.snapshot.alerts if a.task_id == self._task_id), None)
            if alert:
                payload = {"origin_alert_ref": {"alert_id": alert.alert_id, "issue_ref": alert.issue_ref.model_dump(), "evidence_revision": alert.evidence_revision}}
        if self.presenter.send(kind, self._task_id, payload):
            self._details_open = True
            self._focus_part = "guidance"
            self._update_tail()
            self._queue_fit()

    def _toggle_details(self):
        self._details_open = not self._details_open
        self._focus_part = "guidance" if self._details_open else None
        self._update_tail()
        self._queue_fit()

    def _dismiss_alert(self):
        if self._state and self._state.snapshot:
            alert = next((a for a in self._state.snapshot.alerts if a.task_id == self._task_id), None)
            if alert:
                self.presenter.dismiss_alert(alert)
        self._update_tail()
        self._queue_fit()

    def _close_alert(self):
        if self._alert_key:
            self._ignored.add(self._alert_key)
        self._update_tail()
        self._queue_fit()

    def showEvent(self, event):
        super().showEvent(event)
        self.presenter.floating_visible = True
        self.presenter._emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.presenter.floating_visible = False
        self.presenter._emit()

    def _restore_alert(self):
        if self._alert_key:
            self._ignored.discard(self._alert_key)
        self._update_tail()
        self._queue_fit()

    def _task_menu(self):
        state = self._state
        if not state or not state.snapshot or not state.sensitive_visible:
            return
        menu = QMenu(self.task_button)
        for task in state.snapshot.task_catalog.tasks:
            goal = task.goal_text[:32].replace("&", "&&")
            ended = task.backend_product_status.value in ("completed", "interrupted", "unfinished")
            action = menu.addAction(("恢复  " if ended else "") + goal)
            action.setCheckable(True)
            action.setChecked(task.task_id == self._task_id)
            action.setToolTip(task.goal_text)
            kind = "RESUME_TASK_INTENT" if ended else "ACTIVATE_TASK_INTENT"
            action.triggered.connect(lambda checked=False, tid=task.task_id, command=kind: self.presenter.send(command, tid))
        self._task_popup = menu
        menu.popup(self.task_button.mapToGlobal(self.task_button.rect().bottomLeft()))

    def _queue_fit(self):
        if not self._fit_pending:
            self._fit_pending = True
            self._fit_timer.start(0)

    def moveEvent(self, event):
        super().moveEvent(event)
        if not self._placing and hasattr(self, "_fit_timer"):
            self._anchor = self.pos() + self.shell.pos()
            self._queue_fit()

    def _move_anchor(self, anchor):
        self._anchor = QPoint(anchor)
        self._placing = True
        try:
            self.move(anchor - self.shell.pos())
        finally:
            self._placing = False
        self._queue_fit()

    def _available_geometry(self, anchor):
        screen = QGuiApplication.screenAt(anchor) or self.screen()
        return screen.availableGeometry().adjusted(8, 8, -8, -8)

    def _set_direction(self, upwards):
        if upwards == self._expands_up:
            return
        self._expands_up = upwards
        direction = QBoxLayout.Direction.BottomToTop if upwards else QBoxLayout.Direction.TopToBottom
        # Keep every layout item and parent stable across repeated flips.
        self.layout().setDirection(direction)
        self.notification.layout().setDirection(direction)
        self.tail.layout().setDirection(direction)
        self.bubble_arrow.points_down = upwards
        self.bubble_arrow.update()
        self.tail.layout().setContentsMargins(6, 6 if upwards else 0, 6, 0 if upwards else 6)

    def paintEvent(self, event):
        # Explicitly clear old pixels in the Windows layered-window backing store.
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        # Paint a lightweight shadow directly; no moving QGraphicsEffect caches.
        for spread in range(8, 0, -1):
            painter.setBrush(QColor(0, 0, 0, 3))
            rect = QRectF(self.shell.geometry()).adjusted(-spread, -spread + 3, spread, spread + 3)
            painter.drawRoundedRect(rect, 18 + spread, 18 + spread)

    def _fit_height(self):
        self._fit_pending = False
        if self._anchor is None:
            self._anchor = self.pos() + self.shell.pos()
        self.shell.layout().activate()
        shell_height = self.shell.sizeHint().height()
        parts = [widget for widget in (self.notification, self.guidance, self.response) if not widget.isHidden()]
        tail_height = 0
        if not self._folded and parts:
            for widget in parts:
                layout = widget.layout()
                layout.invalidate()
                layout.activate()
                height = layout.totalHeightForWidth(max(300, self.width() - 36))
                tail_height += height if height > 0 else widget.sizeHint().height()
            tail_height = min(tail_height + 8 * (len(parts) - 1) + 10, 300)
        anchor = QPoint(self._anchor)
        area = self._available_geometry(anchor)
        anchor.setX(max(area.left() + 10, min(anchor.x(), area.right() - self.width() + 11)))
        anchor.setY(max(area.top() + 10, min(anchor.y(), area.bottom() - shell_height - 11)))
        below = max(0, area.bottom() - anchor.y() - shell_height - 11)
        above = max(0, anchor.y() - area.top() - 10)
        upwards = bool(tail_height and below < tail_height and above > below)
        space = above if upwards else below
        tail_height = min(tail_height, space, max(0, self.maximumHeight() - shell_height - 22))
        desired = shell_height + tail_height + 22
        updates_enabled = self.updatesEnabled()
        self._placing = True
        if updates_enabled:
            self.setUpdatesEnabled(False)
        try:
            self._set_direction(upwards)
            self.resize(self.width(), desired)
            self.layout().activate()
            self.move(anchor - self.shell.pos())
            self._anchor = anchor
            self.tail.layout().activate()
            if self._focus_part:
                target = self.guidance if self._focus_part == "guidance" else self.response
                self.tail_scroll.ensureWidgetVisible(target)
                self._focus_part = None
        finally:
            self._placing = False
            if updates_enabled:
                self.setUpdatesEnabled(True)
                self.tail_scroll.viewport().update()
                self.update()

    def _update_tail(self):
        state = self._state
        visible = bool(state and state.sensitive_visible and not self._folded)
        show_alert = bool(visible and self._alert_key and self._alert_key not in self._ignored)
        self.notification.setVisible(show_alert)
        show_guidance = bool(visible and self._details_open and self.guidance.plan is not None)
        self.guidance.setVisible(show_guidance)
        self.tools.setVisible(bool(visible and self._details_open))
        answers = tuple(g for g in state.snapshot.guidance if g.task_id == self._task_id and g.current_step_id is None) if state and state.snapshot else ()
        show_response = bool(visible and answers)
        self.response.setVisible(show_response)
        self.tail_scroll.setVisible(show_alert or show_guidance or show_response)
        self.show_steps.setText("收起步骤 ▴" if self._details_open else "展开步骤 ▾")

    def render(self, state):
        self._state = state
        snapshot = state.snapshot
        mode = snapshot.mode if snapshot else None
        self._task_id = snapshot.active_task.active_task_id if snapshot else None
        if self._task_id is not None:
            self._stop_task_id = self._task_id
        task = next((t for t in snapshot.task_catalog.tasks if t.task_id == self._task_id), None) if snapshot else None
        visible = state.sensitive_visible
        set_badge(self.mode_badge, "DEMO" if mode == "DEMO" else "未接入", "demo" if mode == "DEMO" else "muted")
        if mode == "EXCEL_DEMO":
            set_badge(self.mode_badge, "Excel 只读演示", "demo")
        self.response_caption.setText("FollowMe · 本地规则答复" if mode == "EXCEL_DEMO" else "FollowMe · DEMO 预设答复")
        self.question.ask.setToolTip("发送提问（本地合计规则，非 AI）" if mode == "EXCEL_DEMO" else "发送提问（DEMO 预设答复）")
        permissions = snapshot.permissions if snapshot else ()
        screen = next((p for p in permissions if p.resource_ref == self._task_id and p.permission_kind == "SCREEN"), None)
        excel = next((p for p in permissions if p.resource_ref == self._task_id and p.permission_kind == "EXCEL_INTERFACE"), None)
        self.screen_status.render(screen, visible, mode)
        self.interface_status.render(excel, visible, mode)
        goal = task.goal_text if task else "选择一个任务" if visible else "状态未知"
        available_width = max(100, self.width() - 159)
        self.task_label.setText(self.task_label.fontMetrics().elidedText(goal, Qt.TextElideMode.ElideRight, available_width))
        self.task_button.setToolTip(goal)
        self.task_button.setEnabled(bool(visible and snapshot and snapshot.task_catalog.tasks))
        can_act = bool(visible and task and task.backend_product_status.value == "in_progress" and excel and excel.permission_fact.value == "GRANTED")
        for action in (self.hint, self.next_guide, self.current):
            action.setEnabled(can_act)
        alert = next((a for a in snapshot.alerts if a.task_id == self._task_id), None) if snapshot else None
        self._alert_key = (snapshot.backend_instance_id, self._task_id, alert.presentation.notice_id, alert.evidence_revision) if snapshot and task and alert and visible and alert.presentation.decision_fact.value == "PRIMARY" else None
        guides = tuple(g for g in snapshot.guidance if g.task_id == self._task_id) if snapshot else ()
        plan = next((g for g in guides if g.current_step_id is not None), None)
        if plan and plan.session_id in state.suppressed_sessions:
            plan = None
        session = self.presenter.session_for(self._stop_task_id)
        self.stop.setVisible(bool(session and session.session_id))
        self.stop.setEnabled(bool(session and session.state_fact.value != "STOPPED"))
        self.stop.setToolTip(self.presenter.stop_caption(self._stop_task_id))
        answers = tuple(g for g in guides if g.current_step_id is None)
        if answers and answers[-1].guidance_id != self._last_answer:
            self._last_answer = answers[-1].guidance_id
            self._focus_part = "response"
        self.alert.render(alert, visible, mode, can_act)
        self.guidance.render(plan, visible, mode, can_act, self._task_id)
        self.question.render(answers, visible, mode, can_act, self._task_id)
        self.connection.setText("DEMO · 合成场景，未连接真实 Excel" if visible and mode == "DEMO" else "状态未知或未接入 · 现场操作已暂停")
        if visible and mode == "EXCEL_DEMO":
            self.connection.setText("实际 Excel 只读 · 本地规则 · B2:B5")
        caption = self.presenter.stop_caption(self._stop_task_id)
        if caption:
            self.connection.setText(caption)
        if visible and mode == "EXCEL_DEMO" and (not excel or excel.permission_fact.value != "GRANTED"):
            self.connection.setText("读取已暂停或不可用 · 请查看练习控制")
        check = next((v for v in snapshot.verifications if v.task_id == self._task_id), None) if snapshot else None
        self.result.setText(("DEMO · " if mode == "DEMO" else "") + check.summary if check and visible else "核验结果未知，不依赖旧结果。")
        self.result.setToolTip(check.coverage_text if check and visible else "当前状态不可用")
        self.result.setVisible(bool(visible and check and check.status not in ("NOT_REQUESTED",)))
        self.result.setMaximumHeight(52)
        self.verify.setEnabled(can_act and (not check or check.status != "PENDING"))
        self._update_tail()
        self._queue_fit()
