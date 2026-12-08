from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QInputDialog, QMainWindow, QScrollArea,
    QVBoxLayout, QWidget,
)

from .components.cards import STATUS_LABELS
from .components.common import BrandMark, badge, button, clear_layout, label, set_badge
from .components.workspace import Workspace


class MainWindow(QMainWindow):
    def __init__(self, presenter, *, demo_panel=None, panel_button="演示控制台", panel_title="FollowMe · 演示控制台（合成场景）"):
        super().__init__()
        self.presenter = presenter
        self._floating = None
        self._nav_signature = None
        self.setWindowTitle("FollowMe · 工作空间")
        self.setMinimumSize(780, 440)
        self.resize(1320, 880)
        root = QWidget()
        root.setObjectName("AppRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QFrame()
        top.setObjectName("TopBar")
        top_box = QHBoxLayout(top)
        top_box.setContentsMargins(24, 13, 24, 13)
        top_box.setSpacing(12)
        top_box.addWidget(BrandMark(34))
        wordmark = label("FollowMe", "heading", wrap=False)
        wordmark.setStyleSheet("font-size: 21px; font-weight: 700; color: #281650;")
        top_box.addWidget(wordmark)
        self.tagline = label("陪你把工作做好", "muted")
        top_box.addWidget(self.tagline)
        top_box.addStretch()
        self.mode_badge = badge("连接中")
        top_box.addWidget(self.mode_badge)
        top_box.addWidget(button("刷新状态", presenter.refresh))
        self.floating_toggle = button("悬浮面板", self._show_floating)
        top_box.addWidget(self.floating_toggle)
        if demo_panel:
            self.demo_toggle = button(panel_button, self._show_demo)
            top_box.addWidget(self.demo_toggle)
        layout.addWidget(top)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.nav = QFrame()
        self.nav.setObjectName("Nav")
        self.nav.setFixedWidth(224)
        nav_box = QVBoxLayout(self.nav)
        nav_box.setContentsMargins(16, 24, 16, 18)
        nav_box.setSpacing(14)
        nav_box.addWidget(label("我的任务", "heading"))
        self.new_task = button("＋  新任务", self._new_task, primary=True)
        nav_box.addWidget(self.new_task)
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        task_list = QWidget()
        task_list.setObjectName("TaskList")
        self.task_box = QVBoxLayout(task_list)
        self.task_box.setContentsMargins(0, 0, 0, 0)
        self.task_box.setSpacing(8)
        self.task_box.addStretch()
        nav_scroll.setWidget(task_list)
        nav_box.addWidget(nav_scroll, 1)
        self.nav_note = label("任务分别保存目标与进度。\n查看任务不会自动切换活动任务。", "small")
        nav_box.addWidget(self.nav_note)
        body.addWidget(self.nav)
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page_widget = QWidget()
        page_widget.setObjectName("AppRoot")
        page_layout = QVBoxLayout(page_widget)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        self.mode_bar = QFrame()
        self.mode_bar.setObjectName("DemoBar")
        mode_box = QHBoxLayout(self.mode_bar)
        mode_box.setContentsMargins(12, 6, 12, 6)
        self.mode_text = label("正在连接…", "muted")
        mode_box.addWidget(self.mode_text)
        margin = QVBoxLayout()
        margin.setContentsMargins(24, 16, 24, 0)
        margin.addWidget(self.mode_bar)
        page_layout.addLayout(margin)
        self.demo_panel = demo_panel
        self.demo_dialog = None
        if demo_panel:
            self.demo_dialog = QDialog(self)
            self.demo_dialog.setObjectName("AppRoot")
            self.demo_dialog.setWindowTitle(panel_title)
            self.demo_dialog.setMinimumWidth(590)
            dialog_layout = QVBoxLayout(self.demo_dialog)
            dialog_layout.setContentsMargins(12, 12, 12, 12)
            dialog_layout.addWidget(demo_panel)
            if hasattr(demo_panel, "body"):
                demo_panel.body.show()
        self.delivery_bar = QFrame()
        self.delivery_bar.setObjectName("DeliveryBar")
        warning_box = QHBoxLayout(self.delivery_bar)
        warning_box.setContentsMargins(14, 10, 14, 10)
        self.delivery_text = label()
        warning_box.addWidget(self.delivery_text, 1)
        warning_box.addWidget(button("重新获取状态", presenter.refresh))
        warning_margin = QVBoxLayout()
        warning_margin.setContentsMargins(24, 12, 24, 0)
        warning_margin.addWidget(self.delivery_bar)
        page_layout.addLayout(warning_margin)
        self.workspace = Workspace(presenter)
        page_layout.addWidget(self.workspace)
        page.setWidget(page_widget)
        self.page_scroll = page
        body.addWidget(page, 1)
        layout.addLayout(body, 1)
        self.notice = label("", "small")
        self.notice.setContentsMargins(20, 7, 20, 7)
        layout.addWidget(self.notice)

    def set_floating(self, floating):
        self._floating = floating

    def _show_floating(self):
        if self._floating:
            self._floating.show()
            self._floating.raise_()

    def _show_demo(self):
        if self.demo_dialog:
            self.demo_dialog.show()
            self.demo_dialog.raise_()

    def resizeEvent(self, event):
        if hasattr(self, "tagline"):
            self.tagline.setVisible(self.width() >= 1080)
        super().resizeEvent(event)

    def _new_task(self):
        goal, ok = QInputDialog.getText(self, "建立任务", "你希望完成什么目标？\nDEMO 新任务使用固定的合计练习场景。")
        if ok and goal.strip():
            self.presenter.send("CREATE_TASK_INTENT", payload={"goal_text": goal.strip()})

    def render(self, state):
        snapshot = state.snapshot
        demo = snapshot is not None and snapshot.mode == "DEMO"
        excel_demo = snapshot is not None and snapshot.mode == "EXCEL_DEMO"
        set_badge(self.mode_badge, "DEMO 演示" if demo else "正式后端未接入" if snapshot else "连接中", "demo" if demo else "muted")
        self.mode_text.setText("DEMO · 合成现场与预设指导，未连接真实 Excel、感知或正式业务。" if demo else "正式模式 · 后端尚未接入，任务、读取与权限状态均不可确认。" if snapshot else "正在获取工作现场…")
        if excel_demo:
            set_badge(self.mode_badge, "Excel 只读演示", "demo")
            self.mode_text.setText(snapshot.demo_notice)
        self.new_task.setEnabled(not excel_demo)
        if excel_demo:
            self.nav_note.setText("限定一个合计练习。\n重新开始请用顶部练习控制；不会改写 Excel。")
        self.delivery_bar.setVisible(not state.sensitive_visible)
        self.delivery_text.setText({
            "CONNECTING": "正在连接，请稍候。", "STALE": "状态已过期 · 旧现场与结果已遮蔽，心跳不代表重新核验。",
            "DISCONNECTED": "连接异常 · 当前状态未知，依赖现场的操作已暂停。",
            "UNAVAILABLE": "正式后端未接入 · 当前没有可执行的业务能力。",
        }.get(state.delivery_state, "正在刷新现场状态，旧结果暂不可用。"))
        self.new_task.setEnabled(state.sensitive_visible and not excel_demo)
        active = snapshot.active_task.active_task_id if snapshot else None
        tasks = snapshot.task_catalog.tasks if snapshot else ()
        signature = (state.selected_task_id, active, state.sensitive_visible, tuple((t.task_id, t.goal_text, t.backend_product_status.value) for t in tasks))
        if signature != self._nav_signature:
            self._nav_signature = signature
            clear_layout(self.task_box)
            for task in tasks:
                max_goal = 11 if excel_demo else 14
                short_goal = task.goal_text if len(task.goal_text) <= max_goal else task.goal_text[:max_goal-1] + "…"
                status = STATUS_LABELS.get(task.backend_product_status.value, "状态未知") if state.sensitive_visible else "状态未知"
                text = f"{short_goal}\n{'● 当前活动  ·  ' if task.task_id == active else ''}{status}"
                item = button(text, lambda _=False, tid=task.task_id: self.presenter.select_task(tid))
                item.setObjectName("TaskButton")
                item.setCheckable(True)
                item.setChecked(task.task_id == state.selected_task_id)
                item.setToolTip(task.goal_text)
                self.task_box.addWidget(item)
            if not tasks:
                self.task_box.addWidget(label("暂无可用任务" if not snapshot else "任务服务未接入", "muted"))
            self.task_box.addStretch()
        self.workspace.render(state)
        if self.demo_panel:
            self.demo_panel.render(state)
        self.notice.setText(state.notice)
        self.notice.setStyleSheet("color: #A57736;" if state.notice_tone == "warning" else "color: #9184A7;")

    def closeEvent(self, event):
        if self.demo_dialog:
            self.demo_dialog.close()
        if self._floating:
            self._floating.hide()
        super().closeEvent(event)
