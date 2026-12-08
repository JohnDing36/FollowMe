"""Explicit task and scope confirmation. No automatic workbook read."""
import json
import time
from pathlib import Path
from followme_shared.order_reconciliation import BINDING_KEYS, reconcile, selected_addresses
from PySide6.QtCore import QCoreApplication, QEasingCurve, QEvent, QObject, QPropertyAnimation, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QPushButton, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QScrollArea, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget)
from .design_system import apply_native_window_icon, brand_app_icon, set_windows_app_id, tokens
from .desktop_guardian import DesktopGuardian, load_guardian_prefs, save_guardian_prefs
from .application.task_client import LocalTaskClient
from .visual_guide import VisualGuide, GeometryInvalid, ScreenLayoutUnsupported, TargetOccluded
from .observation_changes import ObservationHistory
from .local_preferences import load_level, save_level
from .result_review import review, review_text, confirm_simple_total_omission
from .order_reconciliation import reconciliation_summary_text, reconciliation_text
from .error_cards import describe, card_text, redact, stage_label
from .e18_ui import (build_shell, continue_to_details, refresh_shell, reset_form,
                     show_page as e18_show_page_impl, show_scope_details)
from .qt_input import TaskGoalEdit
from .task_intent import TaskIntent, plan_from_intent
from .task_map import TaskMap
from .analysis_scheduler import AnalysisScheduler
from .intervention import InterventionEngine
from .guidance import GuidanceSession, GuideStep, derive_done_when, satisfied
from .ui_targets import UiTarget
from .history import HistoryStore

MODEL_OPERATIONS = ("ANALYZE", "CHAT", "UNDERSTAND")
STOPPABLE_OPERATIONS = ("READ",) + MODEL_OPERATIONS


READ_RECOVERY_HINT = (
    "恢复方法：原表仍打开时，先结束编辑并切回已确认的工作簿和工作表，再显式读取。"
    "工作簿重开后，可点击“重新选择工作簿”，重新确认读取许可。"
    "连接释放未确认时请查看错误详情。"
)


class Relay(QObject):
    result = Signal(str, object, object)


class TaskSetupWindow(QMainWindow):
    presentation_changed = Signal()

    def __init__(self, client, root):
        super().__init__()
        self.client, self.root = client, Path(root)
        self._closed = self._closing = self._busy = False
        self._close_error = None
        self.next_goal = None
        self._operation = self._stop_pending = None
        self._last_read_error = None
        self._last_operation_error = None
        self._token, self._state = None, {}
        self._advice, self._advice_step = None, -1
        self._showing_hint = False
        self._objection_context = None
        self._issues, self._ignored_issues = [], set()
        self._recheck_context = None
        self._observation_context = None
        self._waiting_for_excel_calculation = False
        self._observation_cells = {}
        self._observation_page = None
        self._pending_view_read = None
        self._last_error_card = None
        self._analysis_failure = ""
        self._chat = self._settings = None
        self._chat_messages = []
        self._pending_question = None
        self._queued_question = None
        self._help_level = load_level(self.root)
        self._read_failures = 0
        self._invitation = ""
        self._floating = None
        self._form_dirty = False
        self._observation_history = ObservationHistory()
        self.relay = Relay(self)
        self.relay.result.connect(self._done, Qt.ConnectionType.QueuedConnection)
        self._desktop_mode = False
        self._force_quit = False
        self._ending_session = False
        self._tray_hint_shown = False
        self._zero_input_mode = False
        self._window_fade_anim = None
        self._tray = None
        self._guardian = DesktopGuardian(enabled=False, idle_threshold=30)
        self._guardian_inflight = False
        self._guardian_timer = QTimer(self)
        self._guardian_timer.setInterval(2200)
        self._guardian_timer.timeout.connect(self._guardian_tick)
        self._guardian_overlay = None
        self._guardian_overlay_timer = QTimer(self)
        self._guardian_overlay_timer.setSingleShot(True)
        self._guardian_overlay_timer.setInterval(8000)
        self._guardian_overlay_timer.timeout.connect(self._stop_guardian_overlay)
        self._telemetry_snapshot = {}
        self._active_chain = None
        self._recalled_habits = []
        self._last_chain_cue_key = None
        self._last_habit_app_cat = None
        self._l2_overlay_active = False
        self._l2_dismiss_timer = QTimer(self)
        self._l2_dismiss_timer.setSingleShot(True)
        self._l2_dismiss_timer.setInterval(10000)
        self._l2_dismiss_timer.timeout.connect(self._stop_l2_overlay)
        self.setObjectName("FollowMeMain")
        self.setWindowTitle("FollowMe")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowIcon(brand_app_icon("light"))
        available = self.screen().availableGeometry()
        self.resize(min(1040, available.width() - 40), min(740, available.height() - 80))
        shell = QWidget()
        shell_layout = QVBoxLayout(shell)
        self.setCentralWidget(shell)
        self.safety_bar = QWidget()
        safety_actions = QHBoxLayout(self.safety_bar)
        safety_actions.setContentsMargins(0, 0, 0, 0)
        safety_actions.addWidget(QLabel("读取许可"))
        self.floating_toggle = QPushButton("显示悬浮窗")
        self.floating_toggle.clicked.connect(self.return_to_work)
        safety_actions.addWidget(self.floating_toggle)
        shell_layout.addWidget(self.safety_bar)
        navigation = QHBoxLayout()
        self.chat_button = QPushButton("当前任务对话")
        self.chat_button.clicked.connect(self.show_chat)
        self.settings_button = QPushButton("基础设置")
        self.settings_button.clicked.connect(self.show_settings)
        navigation.addWidget(self.chat_button)
        navigation.addWidget(self.settings_button)
        shell_layout.addLayout(navigation)
        body = QWidget()
        self.content_scroll = QScrollArea()
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setWidget(body)
        self.content_scroll.setMinimumHeight(120)
        shell_layout.addWidget(self.content_scroll, 1)
        layout = QVBoxLayout(body)
        title = QLabel("创建你的 Excel 任务")
        title.setStyleSheet("font-size:22px;font-weight:bold;color:#38236B")
        layout.addWidget(title)
        notice = QLabel("真实模型须另行配置并授权云传输；未配置时不会返回预设答案。不会自动修改Excel。\n本地读取与定位可独立使用。单显示器、普通无冻结视图。AI建议不等于任务已完成。")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        self.fields = {}
        for key, text, hint in (
            ("goal", "任务目标", "例如：检查销售表的合计和平均值"),
            ("requirements", "任务要求", "需要检查的字段和公式"),
            ("expected", "预期结果", "暂由你明确填写；尚未由AI理解"),
            ("workbook", "工作簿完整路径", "请选择已打开的合成.xlsx测试文件"),
            ("sheet", "工作表", "例如：销售明细"),
            ("area", "允许读取范围", "例如：B2:B5；初始不超过200格"),
            ("result", "结果位置", "例如：B5，须在确认范围内"),
        ):
            entry = TaskGoalEdit() if key == "goal" else QLineEdit()
            entry.setPlaceholderText(hint)
            if key != "goal":
                entry.setMaxLength(3000 if key in ("requirements", "expected") else 2048)
            entry.textChanged.connect(self._edited)
            self.fields[key] = entry
            form.addRow(text, entry)
        row = QHBoxLayout()
        pick = QPushButton("选择演示文件")
        pick.clicked.connect(self._pick)
        sample = QPushButton("填入合成练习目标（尚未授权）")
        sample.clicked.connect(self._sample)
        row.addWidget(pick)
        row.addWidget(sample)
        form.addRow(row)
        self.persist = QCheckBox("同意在本机保存本任务已获准数据的必要证据（不会上传）")
        self.persist.toggled.connect(self._edited)
        form.addRow(self.persist)
        layout.addWidget(self.form_widget)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(125)
        self.preview.setPlaceholderText("先查看范围再确认。不会先读取表格猜测内容。")
        layout.addWidget(self.preview)
        actions = QHBoxLayout()
        self.buttons = {}
        for key, text, handler in (
            ("propose", "查看待确认范围", self._propose), ("confirm", "确认并授权本范围", self._confirm),
            ("read", "读取已授权数据", self._read_current_page), ("pause", "暂停观察", lambda: self._call("PAUSE")),
            ("resume", "恢复原范围", lambda: self._call("RESUME")), ("revoke", "撤销读取", lambda: self._call("REVOKE")),
        ):
            button = QPushButton(text)
            button.clicked.connect(handler)
            self.buttons[key] = button
            if key in ("pause", "resume", "revoke"):
                safety_actions.addWidget(button)
            else:
                actions.addWidget(button)
        layout.addLayout(actions)
        visual_actions = QHBoxLayout()
        for key, text, handler in (("guide", "显示所选单元格指引", self._show_visual),
                                   ("hide_guide", "停止视觉指引", self._stop_visual)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            self.buttons[key] = button
            visual_actions.addWidget(button)
        layout.addLayout(visual_actions)
        visual_notice = QLabel("选中下方数据行，再切回Excel查看；不是AI自动选步。")
        visual_notice.setWordWrap(True)
        layout.addWidget(visual_notice)
        cloud_actions=QHBoxLayout()
        cloud_notice = QLabel("云分析/对话将发送本任务文字、获准格的地址/值/公式；提问还发送你的问题和同一观测下最多3轮对话历史。须勾选并另行点击授权；发送前请勿输入私人信息或密钥。")
        cloud_notice.setWordWrap(True)
        layout.addWidget(cloud_notice)
        self.cloud_consent=QCheckBox("同意上述云传输范围（不会自动授权）")
        self.cloud_consent.toggled.connect(lambda:self._refresh_buttons())
        layout.addWidget(self.cloud_consent)
        for key,text,handler in (("grant_cloud","单独授权云分析",self._grant_cloud),
            ("revoke_cloud","撤销云传输",lambda:self._call("SET_CLOUD",{"allow":False})),
            ("analyze","让AI分析当前观测",self._analyze)):
            button=QPushButton(text); button.clicked.connect(handler)
            self.buttons[key]=button; cloud_actions.addWidget(button)
        layout.addLayout(cloud_actions)
        advice_actions=QVBoxLayout()
        advice_row_one=QHBoxLayout()
        for key,text,handler in (("hint","提示下一步",self._show_hint),("next_step","指导下一步（AI建议）",self._next_advice)):
            button=QPushButton(text); button.clicked.connect(handler)
            self.buttons[key]=button; advice_row_one.addWidget(button)
        advice_row_two=QHBoxLayout()
        for key,text,handler in (("review_result","复核当前结果（本地）",self._review_result),
                                 ("reconcile_orders","订单退款复算（本地）",self._reconcile_orders),
                                 ("objection","对AI建议提出异议",self._show_objection)):
            button=QPushButton(text); button.clicked.connect(handler)
            self.buttons[key]=button; advice_row_two.addWidget(button)
        advice_actions.addLayout(advice_row_one)
        advice_actions.addLayout(advice_row_two)
        layout.addLayout(advice_actions)
        advice_notice = QLabel("操作后重新读取并分析；不会因点下一步而认定已完成。")
        advice_notice.setWordWrap(True)
        layout.addWidget(advice_notice)
        self.ai_panel=QTextEdit()
        self.ai_panel.setReadOnly(True)
        self.ai_panel.setMaximumHeight(125)
        self.ai_panel.setPlaceholderText("后端模型未配置时不会返回预设答案。授权云传输会使旧观测失效，请重新读取后分析。")
        self.reconciliation_panel = QTextEdit(self)
        self.reconciliation_panel.setObjectName("reconciliation_explanation")
        self.reconciliation_panel.setReadOnly(True)
        self.reconciliation_panel.hide()
        self.issue_list = QListWidget()
        self.issue_list.setMaximumHeight(76)
        self.issue_list.currentRowChanged.connect(self._issue_selected)
        self.issues_panel = QTextEdit()
        self.issues_panel.setReadOnly(True)
        self.issues_panel.setUndoRedoEnabled(False)
        self.issues_panel.setMaximumHeight(175)
        self.issues_panel.setPlaceholderText("没有当前有效分析结果；疑似问题卡片不可用。")
        issue_actions = QGridLayout()
        issue_actions.setHorizontalSpacing(6)
        issue_actions.setVerticalSpacing(6)
        for index, (key, text, handler) in enumerate((
            ("issue_evidence", "查看疑点证据", self._issue_evidence),
            ("issue_guide", "定位/指导疑点", self._issue_guide),
            ("issue_ignore", "忽略本次", self._issue_ignore),
            ("issue_objection", "对疑点提出异议", self._issue_objection),
        )):
            button = QPushButton(text)
            button.clicked.connect(handler)
            self.buttons[key] = button
            issue_actions.addWidget(button, index // 2, index % 2)
        self.issues_page = QWidget()
        issue_layout = QVBoxLayout(self.issues_page)
        self.recheck_label = QLabel("")
        self.recheck_label.setTextFormat(Qt.TextFormat.PlainText)
        self.recheck_label.setWordWrap(True)
        self.recheck_label.setMaximumHeight(84)
        self.recheck_label.hide()
        issue_layout.addWidget(self.recheck_label)
        issue_layout.addWidget(self.issue_list)
        issue_layout.addWidget(self.issues_panel)
        issue_layout.addLayout(issue_actions)
        self.changes_panel = QTextEdit()
        self.changes_panel.setReadOnly(True)
        self.changes_panel.setUndoRedoEnabled(False)
        self.changes_panel.setMaximumHeight(135)
        self.changes_panel.setPlaceholderText("修改后重新读取，可查看两次观测的差异；这里不作正确性判断。")
        self.review_panel = QTextEdit()
        self.review_panel.setReadOnly(True)
        self.review_panel.setUndoRedoEnabled(False)
        self.review_panel.setMaximumHeight(220)
        self.review_panel.setPlaceholderText("读取后点击“复核当前结果”，盘点结果格、公式引用和错误值；不判断任务完成。")
        self.analysis_tabs = QTabWidget()
        self.analysis_tabs.addTab(self.changes_panel, "读取变化")
        self.analysis_tabs.addTab(self.ai_panel, "AI建议")
        self.analysis_tabs.addTab(self.issues_page, "疑似问题")
        self.analysis_tabs.addTab(self.review_panel, "结果复核")
        layout.addWidget(self.analysis_tabs)
        self.status = QLabel("正在连接本地任务服务，尚未读取工作簿。")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        shell_layout.addWidget(self.status)
        self.error_panel = QTextEdit()
        self.error_panel.setReadOnly(True)
        self.error_panel.setUndoRedoEnabled(False)
        self.error_panel.setMaximumHeight(120)
        self.error_panel.hide()
        shell_layout.addWidget(self.error_panel)
        self.invitation = QLabel("")
        self.invitation.setTextFormat(Qt.TextFormat.PlainText)
        self.invitation.setWordWrap(True)
        self.invitation.hide()
        shell_layout.addWidget(self.invitation)
        self.observation_range_controls = QWidget()
        range_layout = QHBoxLayout(self.observation_range_controls)
        range_layout.setContentsMargins(0, 0, 0, 0)
        self.observation_range_input = QLineEdit()
        self.observation_range_input.setAccessibleName("当前工作表的读取范围")
        self.observation_range_input.setPlaceholderText("例如 A1176:H1200")
        self.observation_range_input.setMaxLength(32)
        self.observation_range_read = QPushButton("读取指定范围")
        self.observation_range_read.clicked.connect(self._read_selected_range)
        self.observation_range_input.returnPressed.connect(self._read_selected_range)
        self.observation_range_reset = QPushButton("返回默认读取")
        self.observation_range_reset.clicked.connect(self._leave_selected_range)
        range_layout.addWidget(QLabel("指定范围"))
        range_layout.addWidget(self.observation_range_input, 1)
        range_layout.addWidget(self.observation_range_read)
        range_layout.addWidget(self.observation_range_reset)
        self.observation_range_controls.hide()
        self.observation_pager = QWidget()
        pager_layout = QHBoxLayout(self.observation_pager)
        pager_layout.setContentsMargins(0, 0, 0, 0)
        self.page_label = QLabel()
        self.page_label.setTextFormat(Qt.TextFormat.PlainText)
        self.page_label.setWordWrap(True)
        self.previous_page = QPushButton("上一页")
        self.next_page = QPushButton("下一页")
        self.previous_page.clicked.connect(lambda: self._turn_page(-1))
        self.next_page.clicked.connect(lambda: self._turn_page(1))
        pager_layout.addWidget(self.page_label, 1)
        pager_layout.addWidget(self.previous_page)
        pager_layout.addWidget(self.next_page)
        self.observation_pager.hide()
        self.table = QTableWidget(0, 5)
        self.table.setMinimumHeight(150)
        self.table.setHorizontalHeaderLabels(["单元格", "类型", "值", "公式", "本次证据"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(900)
        self._ui_timer.timeout.connect(self._ui_tick)
        self._ui_locate_timeout = QTimer(self)
        self._ui_locate_timeout.setSingleShot(True)
        self._ui_locate_timeout.setInterval(5000)
        self._ui_locate_timeout.timeout.connect(self._ui_locate_timeout_hit)
        self.guide = VisualGuide(client, self)
        self.guide.message.connect(self._guide_message)
        self.guide.invalidated.connect(self._invalidate_visual)
        self.guide.observation_required.connect(self._await_fresh_observation)
        self._trace_path = Path(self.root) / ".followme-local" / "overlay-trace.jsonl"
        try:
            self._trace_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self.guide.trace.connect(self._record_trace)
        self.table.currentCellChanged.connect(self._selection_changed)
        self._e19_setup()
        self._build_e18_shell()
        self._refresh_buttons()
        self._call("STATE")

    def _e19_setup(self):
        self._intent = None
        self._probed = None
        self._e19_follow = False
        self._task_map = None
        self._analysis_token = None
        self._understanding = None
        self._understanding_attempted = False
        self._understanding_failure = None
        self._advice_signature = None
        self._advice_scope = None
        self._auto_reading = False
        self._background_read = False
        self._pending_guide = False
        self._pending_analysis = False
        self._guidance_suspended = False
        self._awaiting_first_locate = False
        self._ui_locate_serial = 0
        self._observation_signature_value = ()
        self._locate_error_type = None
        self._ui_locate_inflight = False
        self._last_locate_hwnd = None
        self._last_locate_geometry = None
        self._await_foreground = False
        self._await_foreground_kind = None
        self._foreground_serial = 0
        self._foreground_probe_inflight = False
        self._pending_archive = False
        self._history_records = []
        self._completion_result = None
        self._last_change_at = time.monotonic()
        self._blocked_attempts = {}
        self._repeated_error_count = 0
        self._error_fingerprint = ()
        self._observation_seen = False
        self._local_hint_keys = set()
        self._prev_observation_signature = None
        self._understanding_inflight = False
        self._understanding_signature = None
        self._scheduler = AnalysisScheduler(debounce=0.8, quota=20)
        self._intervention = InterventionEngine(self._help_level)
        self._guidance = GuidanceSession()
        self._local_guide_address = None
        self._history = HistoryStore(self.root,
                                     directory=Path(self.root) / ".followme-local" / "history")
        self._observe_timer = QTimer(self)
        self._observe_timer.setInterval(1000)
        self._observe_timer.timeout.connect(self._auto_observe)
        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.timeout.connect(self._schedule_auto_analysis)
        self._foreground_wait_timer = QTimer(self)
        self._foreground_wait_timer.setInterval(500)
        self._foreground_wait_timer.timeout.connect(self._foreground_wait_tick)
        self.e19_workbook_label = QLabel("尚未选择工作簿")
        self.e19_workbook_label.setWordWrap(True)
        self.e19_workbook_label.setObjectName("E18Muted")
        self.e19_pick = QPushButton("选择当前 Excel 工作簿")
        self.e19_pick.clicked.connect(self._probe_workbook)
        self.e19_observe_consent = QCheckBox("允许观察当前工作内容（仅限选定工作簿）")
        self.e19_cloud_consent = QCheckBox("允许向云端 AI 发送任务必要内容（自动按需分析，不逐次确认）")
        self.e19_begin = QPushButton("开始跟随")
        self.e19_begin.clicked.connect(self._begin_follow)
        self.e19_quiet = QLabel("")
        self.e19_quiet.setWordWrap(True)
        self.e19_quiet.setObjectName("E18Muted")
        self.e19_quiet.setTextFormat(Qt.TextFormat.PlainText)
        self.e19_understanding = QLabel("")
        self.e19_understanding.setWordWrap(True)
        self.e19_understanding.setTextFormat(Qt.TextFormat.PlainText)
        self.e19_evidence = QLabel("")
        self.e19_evidence.setWordWrap(True)
        self.e19_evidence.setTextFormat(Qt.TextFormat.PlainText)
        self.e19_usage = QLabel("")
        self.e19_usage.setObjectName("E18Muted")
        self.e19_usage.setWordWrap(True)
        self.e19_usage.setTextFormat(Qt.TextFormat.PlainText)
        self.e19_goal_done = QCheckBox("我确认当前目标已达成（系统仍需证据核验）")
        self.e19_finish = QPushButton("完成任务并归档")
        self.e19_finish.clicked.connect(self._finish_task)
        self.e19_history_button = QPushButton("任务历史")
        self.e19_history_button.clicked.connect(self._show_history)
        self.e19_history_view = QTextEdit()
        self.e19_history_view.setReadOnly(True)
        self.e19_history_view.setMaximumHeight(110)
        self.e19_history_view.setPlaceholderText("尚无真实任务记录；不会填充虚构历史。")
        self.e19_restore = QPushButton("恢复最近历史")
        self.e19_restore.clicked.connect(self._restore_history)
        self.buttons["history"] = self.e19_history_button
        self.buttons["restore"] = self.e19_restore
        self.buttons["end_guidance"] = QPushButton("结束指导")
        self.buttons["end_guidance"].clicked.connect(self._end_guidance)
        self.buttons["guide_now"] = QPushButton("指导当前小目标")
        self.buttons["guide_now"].clicked.connect(self._start_guidance)

    def _probe_workbook(self):
        if self._closing or self._busy:
            return
        if self._state.get("task_id"):
            return
        self._busy, self._operation = True, "PROBE"
        self.e19_workbook_label.setText("正在查找打开的工作簿…")
        self._refresh_buttons()
        self.status.setText("正在识别当前前台 Excel 工作簿；不会扫描磁盘。")
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            self.relay.result.emit("PROBE", payload, error)
        try:
            self.client.request("PROBE").add_done_callback(completed)
        except Exception as failure:
            self.relay.result.emit("PROBE", None, failure)

    def _begin_follow(self):
        if self._closing or self._busy or self._state.get("task_id"):
            return
        goal = self.fields["goal"].text().strip()
        if not goal:
            self.status.setText("请先用一句话描述想完成的工作；不必填写范围。")
            return
        if not self._probed:
            self.status.setText("请先选择当前 Excel 工作簿；我不会扫描磁盘。")
            return
        if not self.e19_observe_consent.isChecked():
            self.status.setText("请先勾选 Excel 读取许可，再开始跟随。")
            return
        self._e19_follow = True
        self._call("BEGIN_INTENT", dict(goal=goal, workbook=self._probed["workbook"],
            sheet=self._probed["sheet"], area=None,
            observe=True,
            cloud=self.e19_cloud_consent.isChecked(), persist=False))

    def _auto_observe(self):
        if self._closing or self._busy or self._stop_pending or self._awaiting_first_locate:
            return
        if self._state.get("state") != "ACTIVE" or not self._state.get("excel_allowed"):
            return
        if self._operation == "READ" or self._background_read:
            return
        if self._analysis_timer.isActive() and self._scheduler.due() and self._schedule_auto_analysis():
            return
        self._observe_now()

    def _schedule_auto_analysis(self):
        self._analysis_timer.stop()
        if (not self._e19_follow or self._observation_page or self._understanding is None
                or self._background_read or self._stop_pending
                or self._awaiting_first_locate or not self._can_analyze()):
            return False
        delay = self._scheduler.delay_until_due()
        if delay is None:
            return False
        if delay > 0:
            self._analysis_timer.start(int(delay * 1000) + 1)
            return True
        token = self._scheduler.begin()
        if not token:
            return False
        self._analysis_token = token["token"]
        self._trace("auto_analysis_begin", collection=self._state.get("collection"))
        self._call("ANALYZE")
        return True

    def _page_params(self, move):
        page = self._observation_page
        return dict(page_cursor=page["cursor"], page_move=move) if page else {}

    def _read_current_page(self):
        if self._background_read:
            self._request_view_read(self._page_params(0), "已收到读取请求，刷新完成后显示结果。")
            return
        self._call("READ", self._page_params(0) or None)

    def _turn_page(self, move):
        page = self._observation_page
        if (not page or not self.buttons["read"].isEnabled()
                or not 1 <= page["number"] + move <= page["count"]):
            return
        self._request_view_read(self._page_params(move), "当前读取完成后翻页。")

    def _range_scope(self):
        return {key: self._state.get(key) for key in ("task_id", "task_revision", "permission_version")}

    def _read_selected_range(self):
        if not self.observation_range_read.isEnabled():
            return
        area = self.observation_range_input.text().strip()
        if not area:
            self.status.setText("请输入单元格或连续范围，例如 C4 或 C4:F12。")
            return
        self._request_view_read(dict(read_range=area, range_scope=self._range_scope()),
                                "当前读取完成后跳转到指定范围。")

    def _leave_selected_range(self):
        if self.observation_range_reset.isEnabled():
            self._request_view_read({}, "当前读取完成后返回默认范围。")

    def _request_view_read(self, params, waiting_message):
        if self._pending_view_read is not None:
            return
        if self._background_read:
            self._pending_view_read = params
            self.status.setText(waiting_message)
            self._refresh_buttons()
            return
        self._call("READ", params)

    def _observe_now(self, *, force=False):
        if self._operation == "READ":
            return
        self._read_started_at = time.monotonic()
        self._trace("read_begin", operation="auto", guidance=self._guidance.active,
                    overlay=self.guide.overlay.isVisible())
        self._auto_reading = True
        self._background_read = True
        self._operation = "READ"
        self._refresh_buttons()
        # Keep the last confirmed UI (table / hint / guidance) visible while a
        # background refresh is in flight; do not disable interaction.
        if self._guidance.active:
            self._guidance_suspended = True
            self.guide.suspend()
        if not self._closing:
            self.status.setText("正在后台刷新观测；界面保留上一份已确认结果。")
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            self.relay.result.emit("READ", payload, error)
        try:
            params = self._page_params(0)
            if (not force and (self._understanding is not None or not self._state.get("cloud_allowed"))
                    and not self._guidance.active and not self._pending_analysis
                    and not self._pending_guide and self._current_observation_ready()):
                params["known_collection"] = self._state["collection"]
            read_with_preview = getattr(self.client, "read_with_preview", None)
            if "known_collection" in params and callable(read_with_preview):
                future = read_with_preview(params, lambda item: self.relay.result.emit("READ_PREVIEW", item, None))
            else:
                future = self.client.request("READ", params) if params else self.client.request("READ")
            future.add_done_callback(completed)
        except Exception as failure:
            self.relay.result.emit("READ", None, failure)

    def _dispatch_pending_view_read(self):
        pending, self._pending_view_read = self._pending_view_read, None
        if pending is None:
            return None
        if "page_move" in pending:
            valid = pending == self._page_params(pending["page_move"])
        else:
            valid = pending.get("range_scope", self._range_scope()) == self._range_scope()
        if valid:
            self._background_read = self._auto_reading = False
            self._call("READ", pending)
        return valid

    def _after_observation(self, payload):
        if not self._e19_follow:
            return
        warning = payload.get("scope_warning") if isinstance(payload, dict) else None
        if warning:
            self.status.setText(str(warning))
        cells = dict(self._observation_cells)
        changed = set(self._observation_history.changed_addresses)
        first_observation = not self._observation_seen
        self._observation_seen = True
        # Observed change is NOT proof of a user edit. Only an explicit, reliable
        # event source ("user_edit") may count as a failed attempt; Calculate /
        # external / unknown sources are merely "observed changes".
        change_source = payload.get("change_source") if isinstance(payload, dict) else None
        self._last_change_source = change_source
        user_edit = change_source == "user_edit"
        current_errors = {a: str(c.get("error_text") or "") for a, c in cells.items() if c.get("is_error")}
        new_attempts = {}
        for addr in current_errors:
            if not first_observation and user_edit and addr in changed:
                new_attempts[addr] = self._blocked_attempts.get(addr, 0) + 1
            elif addr in self._blocked_attempts:
                new_attempts[addr] = self._blocked_attempts[addr]
        self._blocked_attempts = new_attempts
        self._repeated_error_count = max(new_attempts.values()) if new_attempts else 0
        self._error_fingerprint = tuple(sorted(current_errors.items()))
        signature = tuple(sorted((address, str(cell.get("value")), str(cell.get("formula")),
                                  bool(cell.get("is_error"))) for address, cell in cells.items()))
        self._observation_signature_value = signature
        if self._advice is not None:
            active = self._state.get("active") or {}
            if (not self._auto_reading
                    or self._advice_signature != signature
                    or self._advice_scope != (active.get("workbook"), active.get("sheet"))):
                # Content or scope really changed: the old cards/guidance no
                # longer apply. Unchanged continuous observation keeps them.
                if isinstance(payload, dict) and payload.get("sheet") == active.get("sheet"):
                    self._finish_observed_numeric_step(cells, signature)
                self._clear_advice()
        if self._task_map is not None:
            self._task_map.update_observation(cells, changed)
        if changed:
            self._last_change_at = time.monotonic()
        self._scheduler.note_change(signature)
        blank = bool(cells) and all(
            cell.get("cell_type") == "blank" and not cell.get("formula") for cell in cells.values())
        stable = blank or (self._prev_observation_signature is not None
                           and signature == self._prev_observation_signature)
        self._prev_observation_signature = signature
        self._background_read = False
        if (self._e19_follow and not self._observation_page and stable and self._understanding is None
                and self._understanding_failure is None and not self._understanding_inflight
                and self._state.get("cloud_allowed") and not self._closing):
            # Blank sheets understand on the first read; existing sheets only after
            # two identical observations, so a half-typed table is not sent.
            self._understanding_inflight = True
            self._call("UNDERSTAND")
        if changed and not self._guidance.active:
            self.status.setText("已更新 " + "、".join(sorted(changed)[:5]) + f"（共 {len(changed)} 格）。")
        if self._guidance.active:
            local_step = (self._local_guide_address is not None and self._current_observation_ready()
                          and self._local_guide_address in cells
                          and (not self._state.get("cloud_allowed") or self._advice is None))
            if (not local_step and not self._can_use_advice()) or not self._sync_guidance_evidence():
                self._end_guidance("建议与当前观测/权限不一致，指导已撤下；需要时请重新分析。")
            else:
                if self._guidance_suspended:
                    current = self._guidance.current()
                    if current is not None and current.target.kind == "cell":
                        self.guide.resume_with(current.target.evidence_id, current.target.address)
                    self._guidance_suspended = False
                result = self._guidance.observe(cells)
                if result.get("finished"):
                    self._end_guidance("当前小目标已完成，指导已自动撤下；继续安静观察。")
                else:
                    self._render_guidance()
        self._render_e19_state()
        self._evaluate_intervention()
        self._auto_reading = False
        self._background_read = False
        if self._pending_guide:
            if self._can_use_advice():
                self._pending_guide = False
                self._start_guidance()
            elif self._advice is None:
                # Content/权限已变并清空了建议：取消待处理定位。
                self._pending_guide = False
                self.status.setText("待处理指导已取消：原建议已失效。")
            else:
                # Evidence is momentarily not ready; keep the click for a later
                # matching observation instead of dropping it.
                self.status.setText("指导点击已保留；等待有效观测后定位。")
        if self._pending_analysis:
            self._pending_analysis = False
            self._analyze()
        if self._queued_question:
            queued, self._queued_question = self._queued_question, None
            if self._can_analyze() and not self._busy:
                self.submit_question(queued)
        self._schedule_auto_analysis()
        self._refresh_buttons()
        self.presentation_changed.emit()

    def _finish_observed_numeric_step(self, cells, signature):
        step = self._guidance.current()
        if (not step or self._guidance.index != len(self._guidance.steps) - 1
                or step.target.kind != "cell" or step.done_when.get("kind") != "cell_value"
                or step.done_when.get("address") != step.target.address
                or not self._auto_reading or not self._current_observation_ready()):
            return
        active = self._state.get("active") or {}
        if (self._advice_scope != (active.get("workbook"), active.get("sheet"))
                or self._advice_signature is None
                or not (self._state.get("excel_allowed") and self._state.get("cloud_allowed"))
                or any(self._advice.get(key) != self._state.get(key)
                       for key in ("task_id", "task_revision", "permission_version"))):
            return
        address = step.target.address
        cell = cells.get(address, {})
        if (cell.get("cell_type") != "number" or cell.get("is_error")
                or not satisfied(step.done_when, cells)):
            return
        # A changed input might invalidate the expected number in the old advice.
        if tuple(row for row in self._advice_signature if row[0] != address) != tuple(
                row for row in signature if row[0] != address):
            return
        if self._guidance.observe(cells).get("finished"):
            self._end_guidance("当前小目标已完成，指导已自动撤下；继续安静观察。")

    def _await_fresh_observation(self, reason):
        if self._closing or self._stop_pending or self._state.get("state") != "ACTIVE":
            return
        self._observation_context = None
        self._pending_analysis = False
        self._clear_chat()
        self._awaiting_first_locate = False
        self._cancel_foreground_wait()
        self._guidance_suspended = self._guidance.active
        self.guide.stop(reason.lower())
        if reason == "EXCEL_BUSY":
            message = "Excel 暂时拒绝读取；编辑结束或 Excel 可用后会自动继续。"
        elif reason == "EXCEL_CALCULATION_PENDING":
            self._waiting_for_excel_calculation = True
            shown = "表格显示上次读取结果，当前待核验。" if self.table.rowCount() else "当前结果待核验。"
            resume = "重算完成后会自动重读。" if self._e19_follow else "重算完成后请重新读取。"
            message = "Excel 公式等待重算。" + shown + "手动计算模式下可按 F9。" + resume
        else:
            message = "单元格内容有变化，等待下一次读取核验。"
            if not self._e19_follow:
                self._invalidate_visual()
        if self._guidance_suspended or reason == "EXCEL_CALCULATION_PENDING":
            self.e19_quiet.setText(message)
        self.status.setText(message)
        self._refresh_buttons()
        self.presentation_changed.emit()

    def _evaluate_intervention(self):
        if self._guidance.active:
            return
        # Local, evidence-backed confirmation of a simple total-range omission.
        # This does not use cell.is_error (a normal number can still be a wrong
        # total) and only claims what the observed formula + values support.
        for issue in self._issues:
            address = issue.get("target_address")
            if address is None or address not in self._observation_cells:
                continue
            confirmed = confirm_simple_total_omission(
                address, [dict(cell) for cell in self._observation_cells.values()])
            if not confirmed:
                continue
            issue["local_confirmation"] = confirmed
            key = (confirmed["result_address"], confirmed["formula"], tuple(confirmed["uncovered"]))
            if key not in self._local_hint_keys:
                self._local_hint_keys.add(key)
                self.e19_quiet.setText(
                    "主动提醒（本地证据核对）：位置 " + confirmed["result_address"]
                    + "；依据：" + confirmed["basis"] + "影响：" + confirmed["impact"]
                    + " 可在疑点列表点“定位”查看位置；不会自动画箭头。")
            return
        important = None
        for issue in self._issues:
            cell = self._observation_cells.get(issue.get("target_address"))
            if cell and cell.get("is_error"):
                important = dict(address=issue.get("target_address"),
                                 issue_type=issue.get("issue_type"),
                                 evidence_strength="已证实")
                break
        result = self._intervention.evaluate(
            no_progress_seconds=time.monotonic() - self._last_change_at,
            repeated_invalid=self._repeated_error_count,
            problem_key=self._error_fingerprint,
            recent_feedback=bool(self._task_map and self._task_map.feedback),
            important_issue=important)
        if result.get("action") == "hint":
            self.e19_quiet.setText(result.get("text", ""))
        elif result.get("action") == "error":
            self.e19_quiet.setText("")
            self._show_error_card("ANALYZE", result.get("text", ""))
        else:
            self.e19_quiet.setText("")
        # Proactive corner whisper popup for real Excel errors when Desktop Guardian is ON
        if self._guardian.enabled:
            local_addr = self._local_error_target()
            if local_addr:
                cell = self._observation_cells.get(local_addr, {})
                err_txt = cell.get("error_text") or "公式异常"
                spec = self._guardian.ingest_excel_error(
                    local_addr,
                    err_txt,
                    guidance_active=bool(self._guidance.active),
                    popup_visible=self._corner_popup_visible(),
                )
                if spec is not None:
                    self._present_guardian_popup(spec)

    def _understanding_failure_text(self):
        failure = self._understanding_failure or {}
        label = stage_label(failure.get("diagnostic"))
        reason = "（" + label + "）" if label else ""
        return f"目标尚未理解{reason}；AI 协作暂停；本地观察、权限与错误监测不变。"

    def _render_e19_state(self):
        if self._task_map is not None:
            view = self._task_map.view()
            changes = len(self._observation_history.changed_addresses)
            if self._understanding_failure:
                self.e19_understanding.setText(self._understanding_failure_text())
                self.e19_evidence.setText(
                    f"观察证据 {len(view['evidence'])} 格；问题 —（AI 尚未分析）；不确定 —")
            else:
                if self._understanding is None:
                    self.e19_understanding.setText(
                        "已开始安静跟随；等待首次稳定观测后分析目标。" if self._state.get("cloud_allowed")
                        else "正在本地跟随，等待首次稳定观测。需要 AI 建议时，可在读取与授权中开启云分析。")
                else:
                    self.e19_understanding.setText(
                        "当前理解：" + view["goal"][:120] + "；范围：" + view["scope"]
                        + f"；证据 {len(view['evidence'])} 格"
                        + (f"；本次变化 {changes} 格" if changes else ""))
                if self._advice is None:
                    self.e19_evidence.setText(
                        f"观察证据 {len(view['evidence'])} 格；问题 —（尚无模型分析）；不确定 —")
                else:
                    self.e19_evidence.setText(
                        f"观察证据 {len(view['evidence'])} 格；问题 {len(view['issues'])} 项；"
                        f"不确定 {len(view['uncertainties'])} 项")
        elif self._understanding_failure:
            self.e19_understanding.setText(self._understanding_failure_text())
        quota = self._state.get("quota") or {}
        backend = ""
        if quota:
            backend = f"；本任务已发送的云端请求  {quota.get('used', 0)}/{quota.get('limit', 20)}" + (
                "（降级：" + str(quota.get("degraded")) + "）" if quota.get("degraded") else "")
        inflight = self._scheduler.inflight
        if self._understanding_failure:
            progress = "自动分析已暂停（目标尚未理解）；不会自动重试"
        elif self._scheduler.degraded:
            progress = "降级：" + str(self._scheduler.degraded)
        elif self._scheduler.paused:
            progress = "已暂停"
        elif inflight is not None:
            progress = f"排队 {len(self._scheduler.pending)}；在途 1"
        elif self._scheduler.pending:
            progress = f"排队 {len(self._scheduler.pending)}；在途 0"
        else:
            progress = "正在等待表格变化"
        self.e19_usage.setText(
            f"自动分析已用 {self._scheduler.used}/{self._scheduler.quota} 次 · " + progress + backend)

    def _start_guidance(self):
        if self._closing:
            return
        local_target = self._local_error_target()
        if local_target:
            self.return_to_work()
            self._show_local_error(local_target)
            row = next(i for i in range(self.table.rowCount()) if self.table.item(i, 0).text() == local_target)
            target = UiTarget.cell(local_target, self.table.item(row, 4).text())
            step = GuideStep.create(key=local_target, text=self.e19_quiet.text(), target=target,
                                    done_when=dict(kind="cell_error_clear", address=local_target))
            self._local_guide_address = local_target
            self._guidance.start("检查 Excel 公式错误", [step])
            self._show_visual(local_target)
            self._render_guidance()
            return
        if self.isVisible() and not self.isMinimized() and self._can_guide():
            self.return_to_work()
        self._trace("guide_click", background=self._background_read,
                    guidance=self._guidance.active,
                    overlay=self.guide.overlay.isVisible())
        if self._advice is None:
            self.status.setText("当前没有可指导的有效建议；需要当前观测和云许可。")
            return
        steps = self._advice.get("steps") or []
        index = max(0, self._advice_step + 1)
        step = steps[index] if index < len(steps) else {}
        label = step.get("target_address") or step.get("target_name")
        locating = f"正在定位 {label}" if label else "正在定位"
        if self._background_read or (self._busy and self._operation == "READ"):
            self._pending_guide = True
            self.status.setText(locating + "（等待当前读取完成）")
            self.presentation_changed.emit()
            return
        self._request_foreground_then_start(locating)

    def _request_foreground_then_start(self, locating):
        self.status.setText(locating)
        self.presentation_changed.emit()
        # Assign a request identity (generation) to this initial foreground check so a
        # late/superseded callback can be told apart from the current request.
        if self._foreground_probe_inflight:
            return
        self._foreground_probe_inflight = True
        self._foreground_serial += 1
        serial = self._foreground_serial
        def _stamp(payload):
            # Carry the request identity on success, exception and malformed payloads so a
            # late callback can always be recognized and discarded before any state change.
            if isinstance(payload, dict):
                return dict(payload, _fg_serial=serial)
            return {"_fg_serial": serial}
        def done(result):
            try:
                payload, error = result.result(), None
            except Exception as failure:
                payload, error = None, failure
            # Marshal to the main thread through the existing Qt relay signal.
            self.relay.result.emit("FOREGROUND", _stamp(payload), error)
        try:
            future = self.client.request("FOREGROUND")
            if future.done():
                try:
                    payload, error = future.result(), None
                except Exception as failure:
                    payload, error = None, failure
                self._done("FOREGROUND", _stamp(payload), error)
            else:
                future.add_done_callback(done)
        except Exception as failure:
            self._done("FOREGROUND", {"_fg_serial": serial}, failure)

    def _start_guidance_impl(self, *, excel_in_front):
        if self._closing:
            return
        if not self._can_guide():
            self.status.setText("当前建议只有文字方向，没有可定位目标；请按提示操作。")
            self._trace("guide_not_started", reason="no_current_target")
            return
        if self._advice is not None and self._background_read:
            self._pending_guide = True
            self.status.setText("指导点击已接收；正在后台读取，完成后用仍有效的当前证据定位。")
            return
        if not self._can_use_advice():
            if self._advice is not None and (self._busy or self._operation == "READ"):
                self._pending_guide = True
                self.status.setText("指导点击已接收；等待本次读取完成后用仍有效的当前证据定位。")
            else:
                self.status.setText("当前没有可指导的有效建议；需要当前观测和云许可。")
            return
        steps = self._advice.get("steps") or []
        if steps:
            start = max(0, self._advice_step + 1)
        else:
            # A structured issue is already bound to current evidence. Show its
            # location for review even when the model returned no action steps.
            issue = next(issue for issue in (self._advice.get("issues") or [])
                         if issue.get("target_address"))
            steps = [dict(text=f"查看 {issue['target_address']} 的疑点：{issue['issue_type']}（待核验）",
                          target_address=issue["target_address"],
                          target_evidence_id=issue["target_evidence_id"])]
            start = 0
        if start >= len(steps):
            self.status.setText("当前建议已到最后一步；不继续强推整个任务。")
            self._trace("guide_not_started", reason="no_remaining_step")
            return
        prepared = []
        for index, item in enumerate(steps[start:], start=start):
            kind = item.get("target_kind", "cell")
            address = item.get("target_address")
            if kind == "cell":
                target = UiTarget.cell(address, item.get("target_evidence_id", ""))
            else:
                target = UiTarget.ui(kind, item.get("target_name") or item.get("text", "")[:24])
            done = derive_done_when(item.get("done_when", ""), address)
            if done is None:
                done = {"kind": "manual"}          # uncertain: keep pending, no fake success
            if satisfied(done, self._observation_cells):
                continue                            # already satisfied before guiding
            prepared.append(GuideStep.create(
                key=f"{index}:{address}", text=item.get("text", ""), target=target,
                done_when=done))
        if not prepared:
            self.status.setText("当前观测已满足其余步骤的完成条件，无需重复定位。")
            self._trace("guide_not_started", reason="remaining_steps_satisfied")
            return
        if not excel_in_front and prepared[0].target.kind != "cell":
            # 5.7 foreground gate: KEEP this guidance request and wait for the bound
            # Excel to be brought to the foreground by the user; never steal focus
            # ourselves. Resume automatically once Excel itself becomes foreground.
            self._await_foreground = True
            self._await_foreground_kind = prepared[0].target.kind
            self.status.setText("请切回 Excel 查看指引")
            if not self._foreground_wait_timer.isActive():
                self._foreground_wait_timer.start()
            self._refresh_buttons()
            return
        self._guidance.start(self._advice.get("summary") or "当前小目标", prepared)
        self._trace("guide_started", target_kind=prepared[0].target.kind, steps=len(prepared))
        self._advice_step = start - 1
        current = self._guidance.current()
        if current is not None and current.target.kind != "cell":
            self._ui_locate_serial += 1
            self._ui_timer.start()
            self._locate_ui_target()
        else:
            self._ui_timer.stop()
            if not self._show_visual():
                self._awaiting_first_locate = False
        self._render_guidance()
        return True

    def _render_guidance(self):
        current = self._guidance.current()
        if current is None:
            return
        analysis_src = self._advice.get("analysis_source") if self._advice else None
        if analysis_src == "MODEL_SERVICE":
            source = "真实模型"
        elif analysis_src == "OFFLINE_SIMULATION":
            source = "离线模拟响应（非真实AI）"
        else:
            source = "离线测试响应"
        if self._local_guide_address:
            source = "本地公式检查"
        text = (f"{source} · 指导 {self._guidance.index + 1}/{len(self._guidance.steps)}"
                f" · {current.target.label}：{current.text}")
        if current.target.kind == "cell":
            text += "\n切回 Excel 查看框和箭头。"
        self.e19_quiet.setText(text)
        if hasattr(self, "e18_next_title"):
            self.e18_next_title.setText("指导中：" + current.target.label)
        if hasattr(self, "e18_next_detail"):
            self.e18_next_detail.setText(current.text + "\n实际操作后自动更新；可随时结束指导。")
        self.buttons["end_guidance"].setEnabled(True)
        self.presentation_changed.emit()

    def _stop_l2_overlay(self):
        self._l2_dismiss_timer.stop()
        if self._l2_overlay_active:
            self._l2_overlay_active = False
            self.guide.stop("l2_dismiss")
            self._refresh_buttons()

    def _end_guidance(self, message=None):
        if not isinstance(message, str):
            message = None
        self._ui_timer.stop()
        self._ui_locate_timeout.stop()
        self._l2_dismiss_timer.stop()
        self._l2_overlay_active = False
        self._cancel_foreground_wait()
        self._guidance.end()
        self._local_guide_address = None
        self._guidance_suspended = False
        self._pending_guide = False
        self._awaiting_first_locate = False
        self.guide.stop()
        self.e19_quiet.setText("")
        self.buttons["end_guidance"].setEnabled(False)
        if message is None:
            message = "指导已结束；任务、权限与独立错误监测保持不变。"
        self.status.setText(message)
        self._render_e19_state()
        self.presentation_changed.emit()

    def _cancel_foreground_wait(self):
        # Cancel any pending "waiting for Excel to become foreground" state and
        # invalidate in-flight foreground polls so a late true result cannot start
        # or re-open the overlay after end/task/authorization change.
        self._foreground_serial += 1
        self._foreground_probe_inflight = False
        self._await_foreground = False
        self._await_foreground_kind = None
        try:
            self._foreground_wait_timer.stop()
        except Exception:
            pass

    def _foreground_wait_tick(self):
        if not self._await_foreground:
            return
        if self._closing or self._stop_pending or self._state.get("state") != "ACTIVE":
            self._cancel_foreground_wait()
            return
        if self._advice is None or not self._can_use_advice():
            self._cancel_foreground_wait()
            self.status.setText("原指导建议已失效，请重新分析后再指导。")
            return
        if self._busy or self._operation == "READ" or self._background_read or self._foreground_probe_inflight:
            return
        # Only OBSERVE the real foreground window; we never activate or steal focus.
        self._foreground_probe_inflight = True
        serial = self._foreground_serial
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:  # noqa: BLE001
                payload, error = None, failure
            if isinstance(payload, dict):
                payload = dict(payload, _fg_serial=serial)
            else:
                payload = {"_fg_serial": serial}  # keep identity even on malformed payload
            self.relay.result.emit("FOREGROUND", payload, error)
        try:
            self.client.request("FOREGROUND").add_done_callback(completed)
        except Exception:  # noqa: BLE001
            self._foreground_probe_inflight = False

    def _resume_awaiting_guidance(self):
        self._foreground_wait_timer.stop()
        self._await_foreground = False
        self._await_foreground_kind = None
        self._awaiting_first_locate = True
        if not self._start_guidance_impl(excel_in_front=True):
            self._awaiting_first_locate = False
            self.presentation_changed.emit()

    def _show_history(self):
        self.e18_show_page("history")
        self._call("HISTORY")

    def _restore_history(self):
        records = getattr(self, "_history_records", [])
        if not records:
            self.status.setText("尚无历史可恢复；请先查看任务历史，不会虚构记录。")
            self._call("HISTORY")
            return
        newest = records[0].get("record_id")
        if not newest:
            self.status.setText("历史记录缺少编号，不能恢复。")
            return
        self._call("RESTORE", {"record_id": newest})

    def _finish_task(self):
        if self._task_map is None or not self._observation_cells:
            self.status.setText("没有可归档的当前观测；未判断完成。")
            return
        # Completion/archiving go through the server. A button never fabricates a
        # save/close: closing stays None, so no real closing event => PENDING_CONFIRM.
        self.e19_goal_done.setChecked(False)
        self._pending_archive = True
        self._call("EVALUATE", {"acceptance": None, "closing": None})

    def _build_e18_shell(self):
        build_shell(self)

    def _refresh_e18(self):
        if hasattr(self, "e18_stack"):
            refresh_shell(self)

    def e18_show_page(self, name):
        if hasattr(self, "e18_stack"):
            e18_show_page_impl(self, name)

    def show_chat(self, checked=False):
        if self._closing:
            return
        if self._chat is None:
            from .task_interaction import TaskChatDialog
            self._chat = TaskChatDialog(self)
        self._chat.show()
        self._chat.raise_()
        self._chat.activateWindow()

    def show_settings(self, checked=False):
        if self._closing:
            return
        if self._settings is None:
            from .task_interaction import TaskSettingsDialog
            self._settings = TaskSettingsDialog(self)
        self._settings.show()
        self._settings.raise_()

    def chat_status(self):
        if self._closing:
            return "任务正在关闭；不能发送问题。"
        if self._stop_pending:
            return "停止待确认；已发送请求无法撤回，返回内容将丢弃。"
        if self._background_read:
            return "正在更新表格，读取结束后即可发送。已输入的问题会保留。"
        if self._operation == "CHAT":
            return "问题可能已发送，正在等待模型；不会自动重试。"
        if self._busy:
            return "正在执行任务操作，请稍候。"
        if self._can_analyze():
            return "可以显式发送；仅基于最近一次读取，表格可能已变化。修改后请重新读取，回答待核验。"
        if self._understanding_failure:
            return "AI 未能理解目标。可继续本地读取，或重新选择工作簿并确认目标。"
        if self._state.get("state") == "REVOKED":
            return "读取已撤销。请重新选择工作簿并授权。"
        if self._read_failures:
            return "请打开原工作簿。若刚刚重开，请点“重新选择工作簿”恢复跟随。"
        if (self._state.get("quota") or {}).get("remaining") == 0:
            return "本次任务的云端请求次数已用完。仍可查看表格和本地复核结果。"
        if self._state.get("model_status") == "NOT_CONNECTED":
            return "MaaS尚未配置，不会返回预设答案。请在 apps/desktop 运行 Configure-AI-Backend.cmd，再从 Start-FollowMe.cmd 打开。"
        if not self._state.get("task_id"):
            ug = getattr(self, "universal_guide_page", None)
            if ug is not None and ug._selected_hwnd and ug.observe_consent.isChecked():
                return "正在结合当前桌面应用界面作答…" if ug._busy else "可直接针对当前桌面指引窗口提问；不截屏不代点。"
        if self._state.get("state") == "ACTIVE" and self._state.get("excel_allowed"):
            if not self._current_observation_ready() and not self._state.get("cloud_allowed"):
                return "已恢复读取许可。请先点「读取已授权范围」刷新表格，再在主窗口勾选授权云传输即可提问。"
            if not self._current_observation_ready():
                return "表格尚未读取（暂停恢复或切换后需刷新），请先点击「读取已授权范围」。"
            if not self._state.get("cloud_allowed"):
                return "尚未授权云传输；如需 AI 分析或提问，请在主窗口勾选并点击「单独授权云分析」。"
        return "发送前须确认任务、单独授权云传输，并重新读取当前范围。"

    def _submit_clarification(self):
        box = getattr(self, "e18_clarify_input", None)
        if box is None:
            return False
        text = box.text().strip()
        if not text:
            return False
        if self.submit_question(f"补充澄清：{text}"):
            box.clear()
            self.show_chat()
            return True
        return False

    def submit_question(self, message):
        if type(message) is not str or not message.strip() or len(message) > 1200:
            return False
        if not self._state.get("task_id") and hasattr(self, "universal_guide_page"):
            ug = self.universal_guide_page
            if ug._selected_hwnd and ug.observe_consent.isChecked() and not ug._busy:
                return ug.ask_question_text(message)
        if self._background_read:
            if self._can_analyze():
                self._queued_question = message
                self.status.setText("已收到问题，当前后台读取完成后立即发送。")
                self.presentation_changed.emit()
                return True
            return False
        if not self._can_analyze():
            return False
        if message.startswith(self._objection_prefix()):
            if not self._objection_context_valid():
                self._objection_context = None
                self.status.setText("建议上下文已变化，请重新读取并分析后再预填异议。")
                return False
        self._pending_question = message
        self._call("CHAT", {"message": message})
        return True

    @staticmethod
    def _objection_prefix():
        return "我对当前AI建议有异议"

    def _objection_context_valid(self):
        context = self._objection_context
        if not context or not self._can_use_advice():
            return False
        return (context.get("task_id") == self._advice.get("task_id")
                and context.get("task_revision") == self._state.get("task_revision")
                and context.get("permission_version") == self._state.get("permission_version")
                and context.get("collection") == self._advice.get("collection"))

    def _clear_chat(self):
        self._chat_messages.clear()
        self._pending_question = None
        self._queued_question = None
        if self._chat is not None:
            self._chat.entry.clear()
        if self._floating is not None:
            self._floating.question.clear()

    def save_help_level(self, level):
        if self._closing:
            return False
        try:
            save_level(self.root, level)
        except (OSError, ValueError, TypeError):
            return False
        self._help_level = level
        self._read_failures, self._invitation = 0, ""
        self._refresh_buttons()
        return True

    def end_session(self, reuse_goal=False):
        if self._closing:
            return
        self._ending_session = True
        self._e19_follow = False
        self._observe_timer.stop()
        self._analysis_timer.stop()
        self._guardian_timer.stop()
        self._stop_guardian_overlay()
        if hasattr(self, "universal_guide_page"):
            self.universal_guide_page.clear_session(notify=False)
        if self._guidance.active:
            self._end_guidance("当前任务已结束。")
        active = self._state.get("active") or {}
        self.next_goal = active.get("goal", "") if reuse_goal else ""
        if self._floating:
            self._floating.hide_popovers()
            self._floating.hide()
        self.showNormal()
        self.close()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        frame = getattr(self, "e18_window_frame", None)
        if frame is not None and not self.isMaximized():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            r, g, b = tokens(getattr(self, "_ui_theme", "light"))["shadow"]
            card = QRectF(frame.geometry())
            for spread, alpha in ((5, 5), (3, 9), (1, 13)):
                painter.setBrush(QColor(r, g, b, alpha))
                painter.drawRoundedRect(
                    card.adjusted(-spread, -spread + 1, spread, spread + 2),
                    14.0 + spread * 0.4,
                    14.0 + spread * 0.4,
                )
        painter.end()

    def enable_desktop_mode(self):
        """Enable real-desktop ergonomics: system tray icon, full-desktop guardian, and auto-dock."""
        self._desktop_mode = True
        prefs = load_guardian_prefs(self.root, default_enabled=True)
        self._guardian.configure(enabled=prefs["enabled"], idle_threshold=prefs["idle_seconds"])
        if self._guardian.enabled and not self._guardian_timer.isActive():
            self._guardian_timer.start()
        if self._tray is not None or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(brand_app_icon(getattr(self, "_ui_theme", "light")), self)
        tray.setToolTip("FollowMe · 全桌面安静跟随，精准指引")
        menu = QMenu()
        act_dock = menu.addAction("显示角落微胶囊")
        act_dock.triggered.connect(lambda: self.return_to_work(compact=True))
        act_main = menu.addAction("打开主窗口")
        act_main.triggered.connect(self._restore_from_background)
        act_guard = menu.addAction("切换全桌面实时守护")
        act_guard.triggered.connect(self.toggle_guardian)
        menu.addSeparator()
        act_quit = menu.addAction("彻底退出 FollowMe")
        act_quit.triggered.connect(self.quit_application)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def save_guardian_settings(self, enabled, idle_seconds):
        self._guardian.configure(enabled=bool(enabled), idle_threshold=int(idle_seconds))
        try:
            save_guardian_prefs(self.root, self._guardian.enabled, self._guardian.idle_threshold)
        except (OSError, ValueError):
            pass
        if self._guardian.enabled and not self._closing:
            if not self._guardian_timer.isActive():
                self._guardian_timer.start()
        else:
            self._guardian_timer.stop()
            self._stop_guardian_overlay()
        self.presentation_changed.emit()

    def toggle_guardian(self):
        self.save_guardian_settings(not self._guardian.enabled, self._guardian.idle_threshold)

    def _corner_popup_visible(self):
        panel = getattr(self, "_floating", None)
        if panel is None or not panel.isVisible():
            return False
        return bool(panel.whisper_popup.isVisible() or panel.clarify_popup.isVisible())

    def _guardian_tick(self):
        if self._closing or self._busy or self._guardian_inflight or not self._guardian.enabled:
            return
        self._guardian_inflight = True
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as exc:
                payload, error = None, exc
            self.relay.result.emit("WATCH_FOREGROUND", payload, error)
        try:
            self.client.request("WATCH_FOREGROUND").add_done_callback(completed)
        except Exception:
            self._guardian_inflight = False

    def _dispatch_async(self, op, params=None):
        if self._closing:
            return False

        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            self.relay.result.emit(op, payload, error)

        try:
            self.client.request(op, params or {}).add_done_callback(completed)
            return True
        except Exception as failure:
            self.relay.result.emit(op, None, failure)
            return False

    def refresh_telemetry(self):
        return self._dispatch_async("TELEMETRY", {})

    def set_routing_mode(self, mode):
        return self._dispatch_async("SET_ROUTING_MODE", {"mode": str(mode)})

    def create_chain(self, template="excel_word_browser", title="", steps=None):
        return self._dispatch_async("CHAIN_CREATE", {
            "title": str(title or ""),
            "template": str(template or "excel_word_browser"),
            "steps": list(steps or []),
        })

    def refresh_chain(self):
        return self._dispatch_async("CHAIN_STATUS", {})

    def advance_chain(self):
        return self._dispatch_async("CHAIN_ADVANCE", {})

    def skip_chain(self):
        return self._dispatch_async("CHAIN_SKIP", {})

    def reset_chain(self):
        return self._dispatch_async("CHAIN_RESET", {})

    def recall_habits(self, app_category=None, signals=()):
        return self._dispatch_async("HABIT_RECALL", {
            "app_category": app_category,
            "signals": list(signals or ()),
        })

    def record_habit(self, app_category, trigger_kind, prevention_tip):
        return self._dispatch_async("HABIT_RECORD", {
            "app_category": str(app_category),
            "trigger_kind": str(trigger_kind),
            "prevention_tip": str(prevention_tip),
        })

    def dismiss_habit(self, pattern_id):
        if not pattern_id:
            return False
        self._recalled_habits = [h for h in self._recalled_habits if h.get("pattern_id") != pattern_id]
        self.presentation_changed.emit()
        return self._dispatch_async("HABIT_DISMISS", {"pattern_id": str(pattern_id)})

    def clear_habits(self):
        self._recalled_habits = []
        self.presentation_changed.emit()
        return self._dispatch_async("HABIT_CLEAR", {})

    @staticmethod
    def _fg_app_category(win):
        if not isinstance(win, dict):
            return ""
        proc = str(win.get("process") or "").strip().lower()
        proc_map = {
            "et.exe": "excel",
            "excel.exe": "excel",
            "wps.exe": "word",
            "winword.exe": "word",
            "wpp.exe": "ppt",
            "powerpnt.exe": "ppt",
        }
        return proc_map.get(proc) or str(win.get("category") or "")

    def _evaluate_chain_handoff(self, payload):
        explicit = payload.get("chain_handoff")
        if isinstance(explicit, dict) and explicit.get("title"):
            cue_key = ("explicit", explicit.get("key") or explicit.get("title"), explicit.get("hwnd"))
            if cue_key != self._last_chain_cue_key and not self._corner_popup_visible() and not self._guidance.active:
                self._last_chain_cue_key = cue_key
                return {
                    "kind": "chain_handoff",
                    "key": f"chain:{explicit.get('key') or 'handoff'}",
                    "title": str(explicit["title"]),
                    "message": str(explicit.get("message") or explicit.get("handoff_note") or ""),
                    "can_guide": False,
                }
            return None
        chain = self._active_chain
        win = payload.get("window")
        if not isinstance(chain, dict) or chain.get("status") != "active" or not isinstance(win, dict):
            return None
        steps = chain.get("steps") or []
        idx = int(chain.get("current_index", 0) or 0)
        fg_cat = self._fg_app_category(win)
        if not fg_cat or not steps or idx >= len(steps):
            return None
        target_idx = None
        if steps[idx].get("app_category") == fg_cat:
            target_idx = idx
        elif idx + 1 < len(steps) and steps[idx + 1].get("app_category") == fg_cat:
            target_idx = idx + 1
        if target_idx is None:
            return None
        step = steps[target_idx]
        cue_key = (chain.get("chain_id"), target_idx, win.get("hwnd"), fg_cat)
        if cue_key == self._last_chain_cue_key or self._corner_popup_visible() or self._guidance.active:
            return None
        self._last_chain_cue_key = cue_key
        return {
            "kind": "chain_handoff",
            "key": f"chain:{chain.get('chain_id', 'active')}:{target_idx}",
            "title": f"跨应用接力 · 步骤 {target_idx + 1}/{len(steps)}",
            "message": str(step.get("handoff_note") or step.get("goal") or f"已切换到 {step.get('app_label', fg_cat)}"),
            "can_guide": False,
        }

    def _on_guardian_snapshot(self, payload):
        self._guardian_inflight = False
        if self._closing or not isinstance(payload, dict):
            return
        spec = self._guardian.ingest_foreground(
            payload,
            guidance_active=bool(self._guidance.active),
            popup_visible=self._corner_popup_visible(),
        )
        if spec is not None:
            self._present_guardian_popup(spec)
        else:
            handoff_spec = self._evaluate_chain_handoff(payload)
            if handoff_spec is not None:
                self._present_guardian_popup(handoff_spec)
        win = payload.get("window")
        if isinstance(win, dict) and win.get("category") and not payload.get("is_self"):
            cat = str(win.get("category"))
            if cat != self._last_habit_app_cat:
                self._last_habit_app_cat = cat
                if not getattr(self.client, "defer", False):
                    self.recall_habits(cat)
        self.presentation_changed.emit()

    def _present_guardian_popup(self, spec):
        if self._closing:
            return
        if self._floating is None or not self._floating.isVisible():
            self.show_floating(compact=True)
        if self._floating is not None:
            self._floating.show_proactive_whisper(spec)

    def _stop_guardian_overlay(self):
        self._guardian_overlay_timer.stop()
        if self._guardian_overlay is not None:
            try:
                self._guardian_overlay.hide()
            except RuntimeError:
                pass

    def _highlight_guardian_rect(self, rect, caption):
        if not rect or len(rect) != 4:
            return False
        try:
            rect_ints = [int(v) for v in rect]
        except (TypeError, ValueError):
            return False
        x1, y1, x2, y2 = rect_ints
        if x2 - x1 < 6 or y2 - y1 < 6:
            return False
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        from .visual_guide import CellOverlay, map_multiscreen_target
        if self._guardian_overlay is None:
            self._guardian_overlay = CellOverlay()
        screens = list(QGuiApplication.screens() or ())
        primary = QGuiApplication.primaryScreen()
        if primary is not None and primary not in screens:
            screens.insert(0, primary)
        mapped = None
        chosen_geo = None
        for scr in screens:
            sg = scr.geometry()
            ratio = float(scr.devicePixelRatio() or 1.0)
            try:
                mapped = map_multiscreen_target(rect_ints, sg, ratio)
                chosen_geo = sg
                break
            except ValueError:
                continue
        if mapped is None or chosen_geo is None:
            chosen_geo = primary.geometry() if primary is not None else QRect(0, 0, 1920, 1080)
            ratio = float(primary.devicePixelRatio() or 1.0) if primary is not None else 1.0
            mapped = QRect(
                round(x1 / ratio), round(y1 / ratio),
                max(6, round((x2 - x1) / ratio)), max(6, round((y2 - y1) / ratio)),
            )
            clamped = mapped.intersected(chosen_geo)
            if clamped.width() >= 6 and clamped.height() >= 6:
                mapped = clamped
        self._guardian_overlay.present(mapped, caption, chosen_geo, breathing=True)
        self._guardian_overlay_timer.start(8000)
        return True

    def _plan_corner_universal(self, window_info, goal_text):
        """Plan & directly spotlight a foreground desktop app step without popping the big window."""
        hwnd = int((window_info or {}).get("hwnd") or 0)
        if not hwnd or not goal_text:
            return False
        allow_cloud = bool(self._state.get("cloud_allowed") or self.e19_cloud_consent.isChecked())
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as exc:
                payload, error = None, exc
            self.relay.result.emit("CORNER_PLAN_UNIVERSAL", payload, error)
        try:
            self.client.request(
                "PLAN_UNIVERSAL",
                {"hwnd": hwnd, "goal": goal_text, "allow_cloud": allow_cloud},
            ).add_done_callback(completed)
            return True
        except Exception:
            return False

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isMinimized() or not self.isVisible():
                self._restore_from_background()
            else:
                self.return_to_work(compact=True)

    def quit_application(self):
        """Explicitly quit FollowMe (bypasses hide-to-tray background mode)."""
        self._force_quit = True
        self.close()

    def _stop_window_fade(self):
        if self._window_fade_anim is not None:
            try:
                self._window_fade_anim.stop()
                self._window_fade_anim.deleteLater()
            except RuntimeError:
                pass
            self._window_fade_anim = None

    def _restore_from_background(self):
        self._stop_window_fade()
        if self._floating is not None:
            self._floating.hide_popovers()
            self._floating.hide()
        if self._desktop_mode:
            self.setWindowOpacity(0.0)
            self.showNormal()
            self.show()
            self.raise_()
            self.activateWindow()
            anim = QPropertyAnimation(self, b"windowOpacity", self)
            anim.setDuration(190)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._window_fade_anim = anim
            anim.start()
        else:
            self.setWindowOpacity(1.0)
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def return_to_work(self, *, compact=True, hide_main=None):
        self._stop_window_fade()
        should_hide = bool(self._desktop_mode) if hide_main is None else bool(hide_main)
        self.show_floating(compact=compact, animate_enter=bool(self._desktop_mode))
        if should_hide:
            if self.isVisible():
                anim = QPropertyAnimation(self, b"windowOpacity", self)
                anim.setDuration(160)
                anim.setStartValue(self.windowOpacity())
                anim.setEndValue(0.0)
                anim.setEasingCurve(QEasingCurve.Type.OutCubic)

                def _finish_hide():
                    try:
                        self.hide()
                        self.setWindowOpacity(1.0)
                        self._window_fade_anim = None
                    except RuntimeError:
                        pass

                anim.finished.connect(_finish_hide)
                self._window_fade_anim = anim
                anim.start()
            else:
                self.hide()
                self.setWindowOpacity(1.0)
        else:
            self.showMinimized()

    def start_zero_input_work(self):
        """Enter zero-input autonomous companion mode: dock to corner & watch active screen."""
        self._zero_input_mode = True
        if not self._guardian.enabled:
            self._guardian.configure(enabled=True)
        if not self._guardian_timer.isActive():
            self._guardian_timer.start()
        self._guardian_tick()
        self.return_to_work(compact=True)
        if self._floating is not None and self._floating.isVisible():
            self._floating.whisper_popup.show_hint(
                "自由工作模式已开启",
                "无需输入任务，切到任意软件即可开始；随时点「提示」看实时建议，或点「引导」直接标出下一步位置。",
                can_guide=False,
                duration_ms=6500,
            )

    def showEvent(self, event):
        super().showEvent(event)
        apply_native_window_icon(self)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and not self.isMinimized():
            panel = getattr(self, "_floating", None)
            if panel is not None:
                panel.hide_popovers()
                panel.hide()

    def show_floating(self, *, compact=False, animate_enter=False):
        if self._closing:
            return
        created = False
        if self._floating is None:
            from .local_floating import LocalTaskFloatingPanel
            self._floating = LocalTaskFloatingPanel(self)
            created = True
        self._floating.set_folded(bool(compact), animate=False)
        self._floating.refresh()
        if created or compact:
            self._floating.dock_to_corner()
        else:
            screen = self._floating.screen() or self.screen()
            if screen is not None:
                available = screen.availableGeometry()
                x = max(available.left() + 8, min(self._floating.x(), available.right() - self._floating.width() - 8))
                y = max(available.top() + 8, min(self._floating.y(), available.bottom() - self._floating.height() - 8))
                self._floating.move(x, y)
        if animate_enter:
            self._floating.animate_entrance()
        else:
            self._floating.show()

    def corner_status_tone(self):
        """Quiet status dot tone for the 3-button corner icon: accent / ok / muted."""
        state = self._state.get("state", "NO_TASK")
        if self._local_error_target() or self._can_guide() or (self._issues and state == "ACTIVE"):
            return "accent"
        if state == "ACTIVE" and self._state.get("excel_allowed"):
            return "ok"
        if self._guardian.last_error_signal:
            return "accent"
        if hasattr(self, "universal_guide_page") and getattr(self.universal_guide_page, "_steps", None):
            return "accent"
        if self._guardian.enabled and self._guardian.last_window is not None:
            return "ok"
        return "muted"

    @staticmethod
    def _suggest_actions_for_window(fg_win, controls=()):
        """Generate 1-click contextual next-step actions for ANY detected foreground app."""
        if not isinstance(fg_win, dict):
            return []
        cat = str(fg_win.get("category") or "").lower()
        proc = str(fg_win.get("process") or "").lower()
        if cat == "word" or proc in ("wps.exe", "winword.exe"):
            return [
                ("导出为 PDF", "auto_guide:导出为PDF"),
                ("插入自动目录", "auto_guide:自动目录"),
                ("排版与打印", "auto_guide:页面设置或打印"),
            ]
        if cat == "excel" or proc in ("et.exe", "excel.exe"):
            return [
                ("查公式与对账", "new_task"),
                ("筛选/排序入口", "auto_guide:筛选或排序"),
                ("导出/打印表格", "auto_guide:导出或打印"),
            ]
        if cat == "browser" or proc in ("msedge.exe", "chrome.exe", "firefox.exe"):
            return [
                ("找提交/确认", "auto_guide:提交或确认按钮"),
                ("找表单输入项", "auto_guide:表单输入框"),
                ("刷新/返回", "auto_guide:刷新或返回"),
            ]
        if cat == "code" or proc in ("code.exe", "pycharm64.exe"):
            return [
                ("运行/调试入口", "auto_guide:运行或调试"),
                ("查找与替换", "auto_guide:查找"),
                ("打开终端", "auto_guide:终端"),
            ]
        if cat == "ppt" or proc in ("wpp.exe", "powerpnt.exe"):
            return [
                ("放映演示文稿", "auto_guide:从头开始放映"),
                ("导出为 PDF", "auto_guide:导出为PDF"),
                ("插入图表/图片", "auto_guide:插入"),
            ]
        # Generic desktop software: surface top real UIA controls directly!
        picked = []
        seen = set()
        for item in controls or ():
            name = str(item.get("name") or "").strip() if isinstance(item, dict) else ""
            if 1 <= len(name) <= 14 and name not in seen and name not in ("关闭", "最小化", "最大化"):
                seen.add(name)
                picked.append((f"定位「{name[:8]}」", f"auto_guide:{name}"))
                if len(picked) >= 3:
                    break
        return picked

    def corner_hint_summary(self):
        """Return (badge_title, concise_hint_text, can_guide) for lightweight Whisper Hint bubble."""
        # 1. Active local Excel formula error
        local_target = self._local_error_target()
        if local_target:
            cell = self._observation_cells.get(local_target, {})
            err = cell.get("error_text") or "公式异常"
            return (
                f"发现 {local_target} 异常",
                f"单元格 {local_target} 当前显示 {err}，建议检查公式后再继续。",
                True,
            )
        # 2. Live error signal detected on ANY foreground desktop software
        fg_err = self._guardian.last_error_signal
        if isinstance(fg_err, dict) and fg_err.get("message"):
            return (
                str(fg_err.get("title") or "检测到界面异常"),
                str(fg_err.get("message")),
                bool(fg_err.get("target_rect")),
            )
        # 3. Active AI advice hint / next step
        if self._can_use_advice() and self._advice:
            if self._advice.get("needs_clarification"):
                return ("需要你补充一点信息", str(self._advice.get("question") or "请说明下一步你想怎么做。"), False)
            steps = self._advice.get("steps") or []
            nxt = self._advice_step + 1
            if 0 <= nxt < len(steps):
                item = steps[nxt]
                addr = item.get("target_address") or item.get("target_name") or ""
                prefix = f"下一步 · {addr}" if addr else "轻量提示"
                text = str(item.get("text") or self._advice.get("hint") or "").strip()
                return (prefix, text or "建议先查看当前目标区域。", self._can_guide())
            hint_txt = str(self._advice.get("hint") or self._advice.get("summary") or "").strip()
            if hint_txt:
                return ("轻量提示", hint_txt, self._can_guide())
        # 4. Universal desktop guide step active (never leak stale steps when an Excel task owns session)
        ug = getattr(self, "universal_guide_page", None)
        excel_owns = self._state.get("state") == "ACTIVE"
        if ug is not None and getattr(ug, "_steps", None) and (not excel_owns or getattr(ug, "_guiding", False)):
            idx = getattr(ug, "_step_index", 0)
            if 0 <= idx < len(ug._steps):
                step = ug._steps[idx]
                return (
                    f"桌面指引 · 步骤 {idx + 1}/{len(ug._steps)}",
                    f"{step.get('title', '下一步')}：{step.get('instruction', '')}".strip("："),
                    bool(step.get("target_control")),
                )
        # 5. Live tracked foreground desktop software (Word / WPS / Browser / VS Code / PPT / etc.)
        fg_win = self._guardian.last_window
        if self._guardian.enabled and isinstance(fg_win, dict) and fg_win.get("title"):
            app_lbl = fg_win.get("category_label") or "桌面软件"
            controls = self._guardian.last_controls or []
            ctrl_names = [
                str(c.get("name") or "").strip()
                for c in controls
                if isinstance(c, dict) and 1 <= len(str(c.get("name") or "").strip()) <= 14
            ][:4]
            if ctrl_names:
                preview = " / ".join(ctrl_names)
                return (
                    f"已识别 · {app_lbl}",
                    f"正在查看「{fg_win['title'][:28]}」，可见入口：{preview}。点「引导」一键标出下一步位置。",
                    True,
                )
            return (
                f"已识别 · {app_lbl}",
                f"正在查看「{fg_win['title'][:32]}」。点「引导」选快捷入口，或直接点击「单次视觉扫描定位」。",
                True,
            )
        # 6. Quiet active status without specific finding yet
        state = self._state.get("state", "NO_TASK")
        if state == "ACTIVE":
            if self._observation_cells:
                return ("正在安静跟随", f"已观测 {len(self._observation_cells)} 个单元格，目前未发现明显报错。", False)
            return ("正在等待观测", "先切回 Excel 编辑或点「引导」选择要核查的位置。", False)
        if state == "PAUSED":
            return ("已暂停读取", "当前处于安全暂停状态，点图标展开后可随时恢复。", False)
        if self._zero_input_mode or self._guardian.enabled:
            return (
                "正在自动感知桌面",
                "切换到任意正在使用的软件（如 WPS、浏览器、表格）后再点「提示」或「引导」，我会自动识别界面并帮你标出位置。",
                True,
            )
        return ("FollowMe 待命中", "点左侧图标安排任务，或切到任意软件后点「引导」直接开始。", False)

    def corner_guide_action(self):
        """Attempt direct on-screen guidance from the corner pill; return status dict.

        Supports Excel cells, active Universal Guide steps, AND live foreground desktop
        software error dialogs. When no concrete target is locked, returns guided=False
        so the corner pill opens its compact Clarification Mini-Popover.
        """
        if self._closing or self._busy:
            return dict(guided=False, reason_kind="busy", reason="正在处理上一条操作，请稍候一下。", fg_window=self._guardian.last_window)
        if self.buttons["guide_now"].isEnabled():
            self.buttons["guide_now"].click()
            return dict(guided=True, reason_kind="excel_guide", reason="")
        ug = getattr(self, "universal_guide_page", None)
        excel_owns = self._state.get("state") == "ACTIVE"
        if ug is not None and getattr(ug, "_steps", None) and (not excel_owns or getattr(ug, "_guiding", False)):
            ug.highlight_current_step()
            return dict(guided=True, reason_kind="universal_guide", reason="")
        # Direct spotlight onto a detected foreground app dialog/error button!
        fg_err = self._guardian.last_error_signal
        if isinstance(fg_err, dict) and fg_err.get("target_rect"):
            caption = f"建议操作 · 点击「{fg_err.get('target_control') or '目标按钮'}」"
            if self._highlight_guardian_rect(fg_err["target_rect"], caption):
                return dict(guided=True, reason_kind="guardian_error_guide", reason="")
        fg_win = self._guardian.last_window
        state = self._state.get("state", "NO_TASK")
        if state == "ACTIVE" and self._state.get("excel_allowed"):
            return dict(
                guided=False,
                reason_kind="no_target",
                reason="暂未识别到具体要指出的单元格或按钮，你可以让我重新读取，或直接告诉我下一步想做什么。",
                fg_window=fg_win,
            )
        if isinstance(fg_win, dict) and fg_win.get("title"):
            app_lbl = fg_win.get("category_label") or "当前软件"
            suggestions = self._suggest_actions_for_window(fg_win, self._guardian.last_controls)
            return dict(
                guided=False,
                reason_kind="fg_window",
                reason=f"已自动识别「{app_lbl}」（{fg_win['title'][:24]}），可直接点选猜你想做的操作，或输入目标立即标出位置：",
                fg_window=fg_win,
                suggestions=suggestions,
            )
        return dict(
            guided=False,
            reason_kind="no_task",
            reason="切到任意软件后再点「引导」即可自动识别；你也可以直接在这里输入想做什么。",
            fg_window=None,
            suggestions=[("打开桌面指引", "universal"), ("打开主界面", "new_task")],
        )

    def corner_quick_action(self, action_key, text=""):
        """Handle compact Clarification Mini-Popover / Command Drawer quick actions."""
        text = (text or "").strip()
        if action_key == "read":
            if self.buttons["read"].isEnabled():
                self.buttons["read"].click()
                return "已开始读取当前工作簿…"
            if self._floating is not None:
                self._floating.set_folded(False)
            return "当前未授予读取许可，请先确认任务授权。"
        if action_key == "analyze":
            if self.buttons["analyze"].isEnabled():
                self.buttons["analyze"].click()
                return "正在分析当前表格以生成下一步指引…"
            return self.chat_status()
        if action_key == "universal":
            self._restore_from_background()
            if text:
                self.fields["goal"].setText(text)
            if "universal" in getattr(self, "e18_nav", {}):
                self.e18_nav["universal"].click()
            return "已切换至桌面应用通用指引。"
        if action_key == "new_task":
            self._restore_from_background()
            if text:
                self.fields["goal"].setText(text)
            self.e18_show_page("new")
            return "已打开主窗口准备新任务。"
        if action_key.startswith("auto_guide:"):
            goal_text = action_key.split(":", 1)[1].strip() or text
            fg_win = self._guardian.last_window
            if isinstance(fg_win, dict) and fg_win.get("hwnd") and goal_text:
                if self._plan_corner_universal(fg_win, goal_text):
                    return f"正在识别「{fg_win.get('category_label', '当前软件')}」并标出「{goal_text}」位置…"
            return "请先切换到目标软件窗口后再试。"
        if action_key == "vision_scan_l2":
            fg_win = self._guardian.last_window if isinstance(self._guardian.last_window, dict) else {}
            hwnd = int(fg_win.get("hwnd") or 0)
            active = self._state.get("active") or {}
            goal = (text or self.fields["goal"].text().strip()
                    or str(active.get("goal") or "").strip() or "定位当前窗口目标控件")
            allow_cloud = bool(self._state.get("cloud_allowed") or self.e19_cloud_consent.isChecked())
            self._dispatch_async("VISION_LOCATE_L2", {
                "hwnd": hwnd,
                "goal": goal,
                "confirmed": True,
                "allow_cloud": allow_cloud,
            })
            return "正在执行单次视觉扫描定位（已获显式确认）…"
        if action_key == "submit_text" and text:
            # 1. If user is inside a non-Excel foreground desktop app -> guide THAT app directly from corner!
            fg_win = self._guardian.last_window
            is_non_excel_fg = isinstance(fg_win, dict) and fg_win.get("hwnd") and fg_win.get("category") != "excel"
            if is_non_excel_fg and self._state.get("state") != "ACTIVE":
                if self._plan_corner_universal(fg_win, text):
                    return f"正在识别「{fg_win.get('category_label', '当前软件')}」界面并规划下一步位置…"
            # 2. If in an active task and Q&A is available, answer right inside the corner drawer!
            if self._state.get("state") == "ACTIVE" and self._can_analyze():
                if self.submit_question(text):
                    if self._floating is not None:
                        self._floating.set_folded(False)
                    return "已发送给 FollowMe，正在结合当前内容作答…"
            # 3. If any foreground desktop window is tracked, plan right on it without jumping to big window!
            if isinstance(fg_win, dict) and fg_win.get("hwnd"):
                if self._plan_corner_universal(fg_win, text):
                    return f"正在识别「{fg_win.get('category_label', '当前软件')}」界面并规划指引…"
            # 4. If active task with local-only mode, refresh observation
            if self._state.get("state") == "ACTIVE" and self.buttons["read"].isEnabled():
                self.buttons["read"].click()
                return "已触发最新观测；如需自然语言问答请在主窗口开启云端 AI 授权。"
            # 5. No active task or tracked window -> carry the user's goal straight into Step 2 setup
            self._restore_from_background()
            self.fields["goal"].setText(text)
            continue_to_details(self)
            return "已记录你的目标，确认工作簿后立即开始跟随。"
        return ""

    @staticmethod
    def _normalize_model_status(raw):
        if isinstance(raw, dict):
            raw = raw.get("state")
        return raw if isinstance(raw, str) and raw else None

    def floating_view(self):
        state = self._state
        known = bool(state.get("state"))
        active = state.get("active") or state.get("draft") or {}
        task = str(active.get("goal") or "尚未确认任务")
        if len(task) > 70:
            task = task[:70] + "…"
        interface = ("已授予" if state.get("excel_allowed") else "未授予") if known else "未知"
        cloud = ("已授权" if state.get("cloud_allowed") else "未授权") if known else "未知"
        if self._stop_pending in ("PAUSE", "REVOKE"):
            interface = f"变更待确认（上次{interface}）"
        if self._stop_pending in ("PAUSE", "REVOKE", "SET_CLOUD"):
            cloud = f"变更待确认（上次{cloud}）"
        model_status = self._normalize_model_status(state.get("model_status"))
        model = {"NOT_CONNECTED": "未配置", "CONFIGURED_UNVERIFIED": "已配置，未验证", "CONNECTED": "已成功调用",
                 "CONFIG_ERROR": "配置无效", "TEST_TRANSPORT": "离线测试", "SIMULATED_OFFLINE": "离线模拟"}.get(model_status, "未知")
        status = self.status.text()
        if self._close_error:
            status = "CLEANUP_UNCONFIRMED：释放未确认，请查看主窗口；不能继续读取。"
        elif self._closing:
            status = "正在停止任务；连接释放尚未确认。"
        elif not self._busy and state.get("state") == "ACTIVE" and self._analysis_failure:
            status = self._analysis_failure
        advice_text = self.ai_panel.toPlainText() if self._can_use_advice() else ""
        quiet_text = self.e19_quiet.text()
        if quiet_text and (self._guidance.active or not advice_text):
            advice_text = quiet_text
        if self._current_observation_ready():
            changed = self._observation_history.changed_addresses
            read_summary = f"已读取 {self.table.rowCount()} 格"
            if changed:
                read_summary += " · 已变化 " + "、".join(sorted(changed)[:4])
        else:
            read_summary = ""
        ug = getattr(self, "universal_guide_page", None)
        ug_state = ug.floating_state() if ug is not None else {}
        has_excel_task = bool(state.get("task_id"))
        can_chat = self._can_analyze() or (not has_excel_task and bool(ug_state.get("can_chat")))
        messages = tuple(self._chat_messages) if has_excel_task else tuple(ug_state.get("messages") or ())
        needs_clarification = bool(self._can_use_advice() and self._advice and self._advice.get("needs_clarification"))
        return dict(read_summary=read_summary, task=task, screen="画面：未采集", permissions=f"接口许可：{interface}；云传输：{cloud}\n模型：{model}",
                    advice=advice_text,
                    status=status, chat_status=self.chat_status(), can_chat=can_chat,
                    needs_clarification=needs_clarification,
                    universal_guide=ug_state,
                    invitation=self._invitation,
                    understanding=self.e19_understanding.text(),
                    evidence=self.e19_evidence.text(), usage=self.e19_usage.text(),
                    quiet=quiet_text, guidance=self._guidance.view(), messages=messages,
                    telemetry=dict(self._telemetry_snapshot),
                    chain=self._active_chain,
                    habits=list(self._recalled_habits),
                    retry_analysis=bool((state.get("quota") or {}).get("degraded") and not self._understanding_failure),
                    enabled={key: button.isEnabled() for key, button in self.buttons.items()})

    def _edited(self, *args):
        self._clear_comparison()
        self._clear_recheck()
        self._read_failures, self._invitation = 0, ""
        self._token = None
        self._form_dirty = True
        if hasattr(self, "table"):
            self.table.setRowCount(0)
        if hasattr(self, "guide"):
            self.guide.stop()
        if hasattr(self,"ai_panel"):
            self._clear_advice()
        if hasattr(self, "buttons"):
            self._refresh_buttons()

    def _selection_changed(self, *args):
        # Background refresh moves the selected row; that must not tear down a
        # cell guidance overlay. Only explicit end/hide/invalid stops it.
        current = self._guidance.current() if self._guidance.active else None
        if current is not None and current.target.kind != "cell":
            self.guide.stop()
        self._refresh_buttons()

    def _invalidate_visual(self):
        self._awaiting_first_locate = False
        if self._local_guide_address:
            self._end_guidance("单元格定位失效，请重新读取。")
        self.guide.stop()
        self._cancel_foreground_wait()
        self._clear_comparison()
        self._scheduler.invalidate_observation()
        self._read_failures, self._invitation = 0, ""
        self._clear_advice()
        self.table.setRowCount(0)
        self._refresh_buttons()

    def _ui_tick(self):
        current = self._guidance.current() if self._guidance.active else None
        if current is None or current.target.kind == "cell":
            self._ui_timer.stop()
            return
        if self._closing or self._busy or self._guidance_suspended:
            return
        self._locate_ui_target()

    def _ui_locate_timeout_hit(self):
        self._ui_locate_inflight = False
        self._awaiting_first_locate = False
        self.guide.overlay.hide()
        self.status.setText("界面定位超时，自动观察继续。")

    def _locate_ui_target(self):
        current = self._guidance.current() if self._guidance.active else None
        if current is None or current.target.kind == "cell" or self._closing or self._stop_pending:
            return
        if self._ui_locate_inflight:
            return
        self._ui_locate_inflight = True
        serial = self._ui_locate_serial
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            if isinstance(payload, dict):
                payload = dict(payload, _serial=serial)
            else:
                payload = {"_serial": serial}
            self.relay.result.emit("LOCATE_TARGET", payload, error)
        self._ui_locate_timeout.start()
        try:
            self.client.request("LOCATE_TARGET", {"kind": current.target.kind,
                                                  "name": current.target.label}).add_done_callback(completed)
        except Exception:
            self._ui_locate_timeout.stop()
            self._ui_locate_inflight = False
            self._awaiting_first_locate = False
            self.status.setText("界面定位请求失败，自动观察继续。")

    def _show_visual(self, address=None):
        if self._background_read or not self._observation_context:
            return
        current = self._guidance.current() if self._guidance.active else None
        if current is not None:
            if current.target.kind != "cell":
                return
            address = current.target.address or address
        if not address:
            row = self.table.currentRow()
            if row < 0:
                return
            address = self.table.item(row, 0).text()
        row = next((i for i in range(self.table.rowCount())
                    if self.table.item(i, 0) and self.table.item(i, 0).text() == address), -1)
        if (row >= 0 and not self._busy and not self._closing
                and self.buttons["guide"].isEnabled()):
            self.guide.start(self.table.item(row, 4).text(), address)
            return True

    def _stop_visual(self):
        self.guide.stop()
        self._guide_message("视觉指引已停止；读取许可未改变。")

    def _record_trace(self, event):
        if isinstance(event, dict) and event.get("event") == "locate_result":
            self._awaiting_first_locate = False
        try:
            with open(self._trace_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        except Exception:
            pass

    def _trace(self, event, **fields):
        payload = dict(at=time.monotonic(), event=event)
        payload.update(fields)
        self._record_trace(payload)

    def _guide_message(self, message):
        # A presentation-only action must not replace an unacknowledged stop/read.
        if not self._busy and not self._stop_pending and not self._closing:
            self.status.setText(message)
        self.presentation_changed.emit()

    def _clear_advice(self):
        self._advice, self._advice_step = None, -1
        self._showing_hint = False
        self._advice_scope = None
        self._objection_context = None
        self._issues, self._ignored_issues = [], set()
        self.ai_panel.clear()
        self._hide_reconciliation_explanation()
        if hasattr(self, "issue_list"):
            self.issue_list.blockSignals(True)
            self.issue_list.clear()
            self.issue_list.blockSignals(False)
        if hasattr(self, "issues_panel"):
            self.issues_panel.setPlainText("没有当前有效分析结果；疑似问题卡片不可用。")

    def _hide_reconciliation_explanation(self):
        index = self.analysis_tabs.indexOf(self.reconciliation_panel)
        if index >= 0:
            if self.analysis_tabs.currentWidget() is self.reconciliation_panel:
                self.analysis_tabs.setCurrentWidget(self.changes_panel)
            self.analysis_tabs.removeTab(index)
        self.reconciliation_panel.clear()
        self.reconciliation_panel.hide()

    def _show_reconciliation_explanation(self, summary, model_text):
        if summary is None:
            self._hide_reconciliation_explanation()
            return False
        try:
            local_text = reconciliation_summary_text(summary)
        except (KeyError, TypeError, ValueError):
            self._hide_reconciliation_explanation()
            return False
        self.reconciliation_panel.setPlainText(local_text + "\n\n" + model_text)
        if self.analysis_tabs.indexOf(self.reconciliation_panel) < 0:
            self.analysis_tabs.insertTab(2, self.reconciliation_panel, "对账解释")
        self.analysis_tabs.setCurrentWidget(self.reconciliation_panel)
        if hasattr(self, "content_scroll"):
            self.content_scroll.ensureWidgetVisible(self.analysis_tabs)
        return True

    def _clear_recheck_label(self):
        if hasattr(self, "recheck_label"):
            self.recheck_label.clear()
            self.recheck_label.hide()

    def _clear_recheck(self):
        self._recheck_context = None
        self._clear_recheck_label()

    def _render_recheck_pending(self):
        context = self._recheck_context
        if type(context) is not dict:
            self._clear_recheck()
            return
        rows = []
        for item in context.get("issues") or []:
            if type(item) is not dict:
                continue
            address = self._clean_inline(item.get("address"), 20)
            old_type = self._clean_inline(item.get("issue_type"), 40)
            if address:
                rows.append(f"{address}（旧摘要：{old_type or '疑点'}）")
        if not rows:
            self._clear_recheck()
            return
        self.recheck_label.setText(
            "历史对照：旧疑点位置摘要已保留但已失效，不能继续定位、发问或外发；"
            "需显式分析当前观测后显示本次对照。以下仅为历史摘要，不代表已修复或任务完成：\n"
            + "；".join(rows))
        self.recheck_label.show()

    def _render_recheck(self, rows):
        if type(rows) is not list or not rows:
            if hasattr(self, "recheck_label"):
                self.recheck_label.clear()
                self.recheck_label.hide()
            return
        lines = ["历史对照（旧疑点位置；不代表已修复，也不判定任务完成）："]
        for item in rows:
            if type(item) is not dict:
                continue
            address = self._clean_inline(item.get("address"), 20) or "未知位置"
            old_type = self._clean_inline(item.get("old_issue_type"), 40) or "疑点"
            outcome = item.get("outcome")
            reason = item.get("reason")
            if outcome == "still_reported":
                text = "该位置本次仍有疑点；不能仅凭地址认定为同一问题，仍需人工核对。"
            elif outcome == "not_reported":
                text = "本次未再报告该位置的疑点；不等于已修复，仍需人工确认。"
            else:
                detail = {"diagnostics_not_provided": "本次未提供结构化诊断",
                          "position_not_reread": "该位置未在本次读取中"}.get(reason, "本次结果不可用")
                text = f"无法判断（{detail}）；不代表已修复。"
            lines.append(f"{address}（旧摘要：{old_type}）：{text}")
        self.recheck_label.setText("\n".join(lines))
        self.recheck_label.show()

    def _render_recheck_unavailable(self, context=None):
        rows = []
        for item in (context or {}).get("issues") or []:
            if type(item) is dict:
                address = self._clean_inline(item.get("address"), 20)
                old_type = self._clean_inline(item.get("issue_type"), 40) or "疑点"
                if address:
                    rows.append(f"{address}（旧摘要：{old_type}）：无法判断（本次分析未完成或结果无效）；不代表已修复。")
        if not rows:
            self.recheck_label.setText("历史对照：无法判断（本次读取/分析未完成或结果无效）；不代表已修复，也不判定任务完成。")
            self.recheck_label.show()
            return
        self.recheck_label.setText("历史对照（旧疑点位置；不代表已修复，也不判定任务完成）：\n" + "\n".join(rows))
        self.recheck_label.show()

    def _clear_comparison(self):
        self._observation_context = None
        self._waiting_for_excel_calculation = False
        self._observation_cells = {}
        self._observation_page = self._pending_view_read = None
        self._clear_chat()
        self._observation_history.clear()
        if hasattr(self, "changes_panel"):
            self.changes_panel.clear()
        if hasattr(self, "review_panel"):
            if not self._auto_reading or self._observation_history.changed_addresses:
                self.review_panel.clear()

    def _grant_cloud(self):
        if self.cloud_consent.isChecked():
            self._call("SET_CLOUD",{"allow":True})

    def _local_error_target(self):
        if (not self._e19_follow or self._background_read
                or not self._current_observation_ready()):
            return None
        if self._state.get("cloud_allowed") and self._advice is not None:
            return None
        return next((addr for addr, cell in self._observation_cells.items() if cell.get("is_error")), None)

    def _show_local_error(self, address):
        error = self._observation_cells[address].get("error_text") or "公式错误"
        text = f"{address} 显示 {error}。选中该格，检查公式引用的单元格；修改后会自动复查。"
        self.e19_quiet.setText(text)
        self.status.setText(text)
        self._refresh_e18()
        self.presentation_changed.emit()

    @staticmethod
    def _analysis_source_label(source, *, short=False):
        if source == "MODEL_SERVICE":
            return "AI" if short else "真实模型服务"
        if source == "OFFLINE_SIMULATION":
            return "离线模拟响应（非真实AI）"
        return "离线测试" if short else "离线测试响应（非真实AI）"

    def _show_hint(self):
        local_target = self._local_error_target()
        if local_target:
            self._show_local_error(local_target)
            return
        if self._can_use_advice():
            self.analysis_tabs.setCurrentWidget(self.ai_panel)
            self.guide.stop()
            label = self._analysis_source_label(self._advice.get("analysis_source"), short=True)
            if self._advice.get("needs_clarification"):
                self.ai_panel.setPlainText(label + "需要澄清：\n" + self._advice["question"])
            else:
                self.ai_panel.setPlainText(label+"提示（待核验）：\n"+self._advice["hint"])
            self._showing_hint = True
            self._refresh_e18()
            self.presentation_changed.emit()

    def _can_use_advice(self):
        if not self._advice or not self._state.get("cloud_allowed") or not self._observation_context:
            return False
        if any(self._advice.get(key) != self._state.get(key)
               for key in ("task_id", "task_revision", "permission_version")):
            return False
        steps = self._advice.get("steps") or []
        issues = self._advice.get("issues") or []
        active = self._state.get("active") or {}
        if self._advice_scope != (active.get("workbook"), active.get("sheet")):
            return False
        if not steps and not issues:
            # Text-only advice (e.g. "add a total row"): keep the hint available
            # while the same workbook/sheet/permission/content remains; it has no
            # locatable target, so guidance stays unavailable.
            return (bool(self._advice.get("hint")) and self._advice_signature is not None
                    and self._advice_signature == self._observation_signature_value)
        if not self._current_observation_ready():
            return False
        all_noncell = bool(steps) and all(s.get("target_kind", "cell") != "cell" for s in steps)
        if all_noncell:
            # Non-cell targets need no cell evidence UUID; validity is tied to the
            # unchanged content signature, not to per-poll snapshot ids.
            return (self._advice_signature is not None
                    and self._advice_signature == self._observation_signature_value)
        active = self._state.get("active") or {}
        if self._advice_scope != (active.get("workbook"), active.get("sheet")):
            return False
        ids = {self.table.item(row, 4).text() for row in range(self.table.rowCount()) if self.table.item(row, 4)}
        if bool(ids) and set(self._advice.get("evidence_ids", [])) == ids:
            return True
        if (self._advice_signature is not None
                and self._advice_signature == self._observation_signature_value
                and self._rebind_advice_to_current(ids)):
            return True
        return False

    def _can_guide(self):
        if not self._can_use_advice() or not self._advice or self._advice.get("needs_clarification"):
            return False
        steps = self._advice.get("steps") or []
        if steps:
            return any(step.get("target_address") or step.get("target_name") for step in steps)
        return any(issue.get("target_address") for issue in (self._advice.get("issues") or []))

    def _rebind_advice_to_current(self, ids):
        """Same workbook/sheet/permission/content but new snapshot UUIDs.

        Re-point every cell target at the CURRENT evidence id for its address so
        guidance keeps working without re-analyzing. Any missing/ambiguous
        address returns False (advice invalid).
        """
        address_ids = {}
        for row in range(self.table.rowCount()):
            address = self.table.item(row, 0).text() if self.table.item(row, 0) else ""
            evidence = self.table.item(row, 4).text() if self.table.item(row, 4) else ""
            if address:
                address_ids[address] = evidence
        targets = []
        for step in self._advice.get("steps") or []:
            if step.get("target_kind", "cell") == "cell":
                targets.append(step)
        targets.extend(self._advice.get("issues") or [])
        if not targets:
            return False
        for item in targets:
            address = item.get("target_address")
            current = address_ids.get(address)
            if not address or not current or current not in ids:
                return False
        for item in targets:
            item["target_evidence_id"] = address_ids[item["target_address"]]
        self._advice["evidence_ids"] = sorted(ids)
        return True

    def _sync_guidance_evidence(self):
        address_ids = {}
        for row in range(self.table.rowCount()):
            address = self.table.item(row, 0).text() if self.table.item(row, 0) else ""
            evidence = self.table.item(row, 4).text() if self.table.item(row, 4) else ""
            if address:
                address_ids[address] = evidence
        for step in self._guidance.steps:
            if step.target.kind == "cell":
                evidence = address_ids.get(step.target.address)
                if not evidence:
                    return False
                step.target = UiTarget.cell(step.target.address, evidence)
        return True

    def _current_observation_ready(self):
        if (self._busy or self._closing or self._form_dirty or self._state.get("state") != "ACTIVE"
                or not self._observation_context):
            return False
        ids = {self.table.item(row, 4).text() for row in range(self.table.rowCount()) if self.table.item(row, 4)}
        active = self._state.get("active") or {}
        return (bool(ids) and len(ids) == self.table.rowCount()
                and ids == self._observation_context["evidence_ids"]
                and self._observation_context.get("workbook") == active.get("workbook")
                and self._observation_context.get("sheet") == active.get("sheet")
                and all(self._observation_context.get(key) is not None
                        and self._observation_context[key] == self._state.get(key)
                        for key in ("task_id", "task_revision", "permission_version")))

    def _adopt_followed_sheet(self, payload):
        """Accept a same-workbook sheet transition confirmed by the worker."""
        following = payload.get("followed_sheet_state")
        if self._form_dirty or type(following) is not dict or self._state.get("state") != "ACTIVE":
            return
        old = self._state.get("active") or {}
        active = following.get("active")
        task_id = self._state.get("task_id")
        versions = ("task_revision", "permission_version")
        if (type(active) is not dict or not old.get("workbook") or not task_id
                or active.get("workbook") != old["workbook"]
                or not active.get("sheet") or active["sheet"] == old.get("sheet")
                or active["sheet"] != payload.get("sheet")
                or following.get("state") != "ACTIVE" or following.get("excel_allowed") is not True
                or following.get("cloud_allowed") != self._state.get("cloud_allowed")
                or following.get("task_id") != task_id or payload.get("task_id") != task_id
                or following.get("collection") != payload.get("collection")
                or any(type(following.get(key)) is not int or type(self._state.get(key)) is not int
                       or following[key] <= self._state[key] or following[key] != payload.get(key)
                       for key in versions)):
            return
        self._clear_advice()
        self._clear_comparison()
        self._clear_recheck()
        self._end_guidance("已跟随当前工作表。")
        self._pending_analysis = False
        self._guidance_suspended = False
        self._scheduler.invalidate_observation()
        self._understanding = self._understanding_failure = self._understanding_signature = None
        self._prev_observation_signature = None
        self._state = following

    def _can_analyze(self, *, allow_degraded=False):
        quota = self._state.get("quota") or {}
        # A failed goal understanding pauses AI collaboration. Local observation,
        # permissions and independent error monitoring stay available.
        model_status = self._normalize_model_status(self._state.get("model_status"))
        return (self._understanding_failure is None
                and self._current_observation_ready() and self._state.get("cloud_allowed", False)
                and model_status in ("CONFIGURED_UNVERIFIED", "CONNECTED", "TEST_TRANSPORT", "SIMULATED_OFFLINE")
                and (allow_degraded or not quota.get("degraded")) and quota.get("remaining", 1) > 0)

    def _analyze(self):
        if self._can_analyze(allow_degraded=True):
            if self._background_read:
                self._pending_analysis = True
                self.status.setText("已收到分析请求，等当前读取完成后再发送。")
                self.presentation_changed.emit()
                return
            retry = bool((self._state.get("quota") or {}).get("degraded"))
            self._call("ANALYZE", {"retry": True} if retry else None)

    def _next_advice(self):
        if not self._can_use_advice() or self._advice_step+1>=len(self._advice["steps"]): return
        self._showing_hint = False
        self._advice_step+=1
        step=self._advice["steps"][self._advice_step]
        row=next((i for i in range(self.table.rowCount()) if self.table.item(i,4).text()==step["target_evidence_id"]),None)
        if row is None or step.get("target_address") != self.table.item(row, 0).text():
            self._clear_advice(); self.status.setText("建议目标地址与当前观测不一致，已丢弃；请重新读取并分析。")
        else:
            self.analysis_tabs.setCurrentWidget(self.ai_panel)
            self.table.setCurrentCell(row,0)
            label = self._analysis_source_label(self._advice.get("analysis_source"), short=True)
            self.ai_panel.setPlainText(f"{label}建议 {self._advice_step+1}/{len(self._advice['steps'])}（待核验）：\n目标单元格：{step['target_address']}\n{step['text']}\n完成后重新观察：{step['done_when']}")
            self._show_visual()
        self._refresh_buttons()

    @staticmethod
    def _clean_inline(text, limit=80):
        if type(text) is not str:
            return ""
        cleaned = "".join(" " if (ch in "\r\n\t" or ord(ch) < 32 or ord(ch) == 127) else ch for ch in text)
        return " ".join(cleaned.split())[:limit]

    @staticmethod
    def _quote_model_text(text, limit=800):
        if type(text) is not str:
            return "（无）"
        raw = text.replace("\r\n", "\n").replace("\r", "\n")
        rows = []
        for line in raw.split("\n"):
            cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) and ch != " " else ch for ch in line)
            cleaned = " ".join(cleaned.split())[:limit]
            if cleaned:
                rows.append("  | " + cleaned)
        return "\n".join(rows) if rows else "（无）"

    def _current_issue(self):
        if not self._issues:
            return None
        index = self.issue_list.currentRow()
        if not 0 <= index < len(self._issues):
            return None
        issue = self._issues[index]
        address = issue.get("target_address")
        cell = self._observation_cells.get(address) if address else None
        if cell is None:
            return None
        return index, issue, cell

    def _render_issues(self, payload):
        self._issues, self._ignored_issues = [], set()
        self.issue_list.blockSignals(True)
        self.issue_list.clear()
        self.issue_list.blockSignals(False)
        status = payload.get("diagnostics_status", "NOT_PROVIDED")
        issues = payload.get("issues")
        # Defence in depth: never show a card for a state the contract does
        # not allow, even if this is ever reached outside the _done validator.
        valid = ((status == "NOT_PROVIDED" and issues is None)
                 or (status == "EMPTY" and issues == [])
                 or (status == "PROVIDED" and type(issues) is list and bool(issues)
                     and all(type(issue) is dict for issue in issues)))
        if not valid:
            self.issues_panel.setPlainText("诊断状态无效或与疑点列表不一致；未显示任何疑似问题卡片，也不等于表格正确。")
            self._refresh_buttons()
            return
        if status == "NOT_PROVIDED":
            self.issues_panel.setPlainText("本次未提供结构化诊断；这不等于表格没有错误，也不能证明表格完全正确。")
            self._refresh_buttons()
            return
        if status == "EMPTY":
            self.issues_panel.setPlainText("模型本次未发现疑点；这不等于表格完全正确。")
            self._refresh_buttons()
            return
        for issue in issues:
            address = issue.get("target_address")
            title = f"{self._clean_inline(address, 20) or '未知位置'} · {self._clean_inline(issue.get('issue_type'), 40) or '疑点'}"
            self.issue_list.addItem(QListWidgetItem(title))
            self._issues.append(dict(issue))
        if self._issues:
            self.issue_list.setCurrentRow(0)
            self._issue_selected()
        else:
            self.issues_panel.setPlainText("本次结构化诊断没有可显示的疑点。")
            self._refresh_buttons()

    def _issue_selected(self, *args):
        current = self._current_issue()
        if current is None:
            self.issues_panel.setPlainText("没有可显示的有效疑点；请重新读取并分析。")
            self._refresh_buttons()
            return
        index, issue, cell = current
        ignored = index in self._ignored_issues
        fact = (f"值：{self._clean_inline(str(cell.get('value')), 120)}；"
                f"公式：{self._clean_inline(cell.get('formula'), 120) or '无'}；"
                f"类型：{self._clean_inline(cell.get('cell_type'), 40)}；错误："
                + ("是 " + self._clean_inline(cell.get("error_text"), 120) if cell.get("is_error") else "否"))
        lines = [f"疑点：{self._clean_inline(issue.get('issue_type'), 40)}",
                 f"位置：{self._clean_inline(issue.get('target_address'), 20)}（证据 UUID：{self._clean_inline(issue.get('target_evidence_id'), 40)}）",
                 "当前本地观测事实（非模型编写）：", fact,
                 "AI解释（模型原文引用，待核验）：", self._quote_model_text(issue.get("reason"), 800),
                 "可能影响（模型原文引用，待核验）：", self._quote_model_text(issue.get("impact"), 500),
                 "不确定性（模型原文引用，待核验）：", self._quote_model_text(issue.get("uncertainty"), 500),
                 "状态：待核验；这是疑似问题，不是已确认错误。"]
        local = issue.get("local_confirmation")
        if local:
            lines.append("本地公式范围核对（不调用模型）：")
            lines.append("  依据：" + str(local.get("basis")))
            lines.append("  影响：" + str(local.get("impact")))
        if ignored:
            lines.append("本次已忽略；仅表示用户本次不处理，不代表已修复或任务完成。")
        self.issues_panel.setPlainText("\n".join(lines))
        self._refresh_buttons()

    def _issue_evidence(self):
        current = self._current_issue()
        if current is None:
            self.status.setText("没有可定位的当前疑点证据；请重新读取并分析。")
            return
        if not (self._can_use_advice() or current[1].get("local_confirmation")):
            self.status.setText("没有可定位的当前疑点证据；请重新读取并分析。")
            return
        _, issue, _ = current
        row = next((i for i in range(self.table.rowCount())
                    if self.table.item(i, 0).text() == issue.get("target_address")), -1)
        if row < 0:
            self.status.setText("疑点证据不在当前显示；请重新读取。")
            return
        self.table.setCurrentCell(row, 0)
        self.analysis_tabs.setCurrentWidget(self.issues_page)
        self.status.setText("已定位疑点对应证据行；未修改Excel，也未判断疑点成立。")

    def _issue_guide(self):
        current = self._current_issue()
        if current is None:
            self.status.setText("没有可指导的当前疑点；请重新读取并分析。")
            return
        _, issue, _ = current
        if not (self._can_use_advice() or issue.get("local_confirmation")):
            self.status.setText("没有可指导的当前疑点；请重新读取并分析。")
            return
        row = next((i for i in range(self.table.rowCount())
                    if self.table.item(i, 0).text() == issue.get("target_address")), -1)
        if row < 0 or not self.buttons["guide"].isEnabled():
            self.status.setText("当前疑点证据不可定位；请重新读取。")
            return
        self.table.setCurrentCell(row, 0)
        self._show_visual(issue.get("target_address"))
        self.status.setText("已请求定位疑点证据；框/箭头只是位置指引，不表示疑点成立。")

    def _issue_ignore(self):
        current = self._current_issue()
        if current is None or not self._can_use_advice():
            self.status.setText("没有可忽略的当前有效疑点；请重新读取并分析。")
            self._refresh_buttons()
            return
        index, _, _ = current
        self._ignored_issues.add(index)
        self._issue_selected()
        self.status.setText("已忽略本次疑点；仅代表本次不处理，不代表已修复或任务完成。")

    def _issue_objection(self):
        current = self._current_issue()
        if current is None or not self._can_use_advice():
            self.status.setText("没有可提出异议的有效疑点。")
            return
        _, issue, _ = current
        self._objection_context = dict(task_id=self._advice.get("task_id"),
                                       task_revision=self._state.get("task_revision"),
                                       permission_version=self._state.get("permission_version"),
                                       collection=self._advice.get("collection"))
        self.show_chat()
        self._chat.entry.setText(
            f"{self._objection_prefix()}（疑点 {issue.get('target_address')} · {issue.get('issue_type')}）。我的理由：")
        self._chat.entry.setFocus()
        self.status.setText("已预填疑点异议，请补充理由后显式发送；不会自动发送。")
        self.presentation_changed.emit()

    def _review_result(self):
        if not self._current_observation_ready() or not self._observation_cells:
            self.review_panel.setPlainText("没有可复核的有效观测；请先读取当前已授权范围。")
            self.analysis_tabs.setCurrentWidget(self.review_panel)
            self.status.setText("当前没有可复核的观测；未读取、未调用模型。")
            return
        active = self._state.get("active") or {}
        result = active.get("result")
        try:
            payload = review(result, [dict(cell) for cell in self._observation_cells.values()],
                             changed=self._observation_history.changed_addresses)
            context = ["已确认任务（原文照录，未解析，不作语义判断）"]
            for label, key in (("目标", "goal"), ("要求", "requirements"), ("预期", "expected")):
                value = str(active.get(key) or "")
                context.append(f"{label}：{value[:300]}{'…' if len(value) > 300 else ''}")
            context.append(f"读取轮次：{self._state.get('collection')}（逐格观测，非原子快照）")
            self.review_panel.setPlainText("\n".join(context) + "\n\n" + review_text(payload))
        except (ValueError, TypeError, KeyError):
            if not self._auto_reading or self._observation_history.changed_addresses:
                self.review_panel.clear()
            self.status.setText("本地复核不可用；本次证据未被改写，也未判断任务完成。")
            return
        self.analysis_tabs.setCurrentWidget(self.review_panel)
        self.status.setText("已生成本地证据盘点；未判断正确性或任务完成，未调用模型。")
        self.presentation_changed.emit()

    def _reconcile_orders(self):
        if not self._current_observation_ready():
            self.status.setText("请先读取当前工作表，再复算订单和退款。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("订单退款复算")
        dialog.resize(620, 500)
        from .design_system import build_dialog_stylesheet, apply_widget_style
        dialog.setStyleSheet(build_dialog_stylesheet(getattr(self, "_ui_theme", "light")))
        apply_widget_style(dialog, getattr(self, "_ui_theme", "light"))
        form = QFormLayout(dialog)
        fields = {}
        for key, label, example in (
            ("orders", "订单范围（含表头）", "B5:F13"),
            ("refunds", "退款范围（含表头）", "B15:F23"),
            ("old_total", "旧报表结果格", "I5"),
            ("month", "订单月份", "2026-11"),
            ("region", "区域", "华东"),
        ):
            field = QLineEdit(dialog)
            field.setObjectName("reconcile_" + key)
            field.setPlaceholderText(example)
            field.setMaxLength(80)
            form.addRow(label, field)
            fields[key] = field
        note = QLabel("已完成订单按实收减成功退款。退款按流水号去重，月末之后的退款不计入，超额退款的订单待复核。")
        note.setWordWrap(True)
        form.addRow(note)
        output = QTextEdit(dialog)
        output.setObjectName("reconcile_result")
        output.setReadOnly(True)
        form.addRow(output)
        run = QPushButton("复算当前观测", dialog)
        explain = QPushButton("用 AI 解释复算", dialog)
        explain.setObjectName("reconcile_explain")
        explain.setEnabled(False)
        close = QPushButton("关闭", dialog)
        actions = QHBoxLayout()
        actions.addWidget(run)
        actions.addWidget(explain)
        actions.addWidget(close)
        form.addRow(actions)
        send_notice = "点击解释会发起一次模型分析，发送当前任务、所填口径、所选单元格和复算结果。"
        explain_note = QLabel(send_notice, dialog)
        explain_note.setWordWrap(True)
        form.addRow(explain_note)
        close.clicked.connect(dialog.reject)
        review_context = None

        def get_cells(options):
            return {address: self._observation_cells.get(address) for address in selected_addresses(**options)}

        def enable_explanation():
            explain.setEnabled(review_context is not None and self._can_analyze())

        def reset_explanation():
            nonlocal review_context
            review_context = None
            enable_explanation()

        def calculate():
            nonlocal review_context
            reset_explanation()
            if not self._current_observation_ready():
                output.setPlainText("当前观测已不可用。请返回主窗重新读取后再复算。")
                return
            options = {key: field.text().strip() for key, field in fields.items()}
            try:
                result = reconcile(self._observation_cells, **options)
            except ValueError as error:
                output.setPlainText(str(error))
                return
            review_context = ({key: self._state[key] for key in BINDING_KEYS[:-1]}, options, get_cells(options))
            active = self._state["active"]
            source = f"{active['sheet']}，第 {self._state['collection']} 轮观测"
            output.setPlainText(source + "\n\n" + reconciliation_text(result))
            explain_note.setText(send_notice)
            enable_explanation()

        def explain_current():
            if review_context is None or not self._can_analyze():
                return
            if self._background_read:
                explain_note.setText("正在刷新观测，请等当前读取完成后再点解释。")
                return
            scope, options, cells = review_context
            if any(self._state.get(key) != value for key, value in scope.items()) or get_cells(options) != cells:
                reset_explanation()
                explain_note.setText("表格证据、任务或授权已变化，请重新复算后再解释。")
                return
            binding = dict(scope, collection=self._state["collection"])
            self._call("ANALYZE", {"reconciliation": dict(options, binding=binding)})
            dialog.accept()

        for field in fields.values():
            field.textChanged.connect(reset_explanation)
        run.clicked.connect(calculate)
        run.setObjectName("reconcile_run")
        explain.clicked.connect(explain_current)
        self.presentation_changed.connect(enable_explanation)
        try:
            dialog.exec()
        finally:
            self.presentation_changed.disconnect(enable_explanation)
            dialog.deleteLater()

    def _show_objection(self):
        if not self._can_use_advice():
            self.status.setText("没有可质疑的有效AI建议；需有效观测、云许可和分析结果。")
            return
        target = "当前建议"
        steps = self._advice["steps"]
        if steps:
            index = self._advice_step if 0 <= self._advice_step < len(steps) else 0
            target = steps[index].get("target_address") or target
        self._objection_context = dict(task_id=self._advice.get("task_id"),
                                       task_revision=self._state.get("task_revision"),
                                       permission_version=self._state.get("permission_version"),
                                       collection=self._advice.get("collection"))
        self.show_chat()
        self._chat.entry.setText(f"{self._objection_prefix()}（目标 {target}）。我的理由：")
        self._chat.entry.setFocus()
        self.status.setText("已预填异议，请补充理由后显式发送；不会自动发送，发送前请核对外发范围。")
        self.presentation_changed.emit()

    def _show_error_card(self, op, message, code=None, request_sent=None, diagnostic=None):
        try:
            card = describe(op, message, code=code, request_sent=request_sent, diagnostic=diagnostic)
            text = card_text(card)
        except (ValueError, TypeError):
            card, text = None, "操作未完成；界面状态以当前显示为准，不会自动重试。"
        self._last_error_card = card
        self.error_panel.setPlainText(text)
        self.error_panel.show()

    def _clear_error_card(self):
        self._last_error_card = None
        self.error_panel.clear()
        self.error_panel.hide()

    def _sample(self):
        values = dict(goal="核对销售合计", requirements="B5须覆盖B2、B3、B4", expected="三项全部计入合计",
            workbook=str(self.root / "outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx"),
            sheet="销售明细", area="B2:B5", result="B5")
        for key, value in values.items():
            self.fields[key].setText(value)

    def _pick(self):
        selected, _ = QFileDialog.getOpenFileName(self, "选择已打开的合成测试文件", str(self.root / "outputs"), "Excel (*.xlsx)")
        if selected:
            self.fields["workbook"].setText(selected)

    def _propose(self):
        fields = {key: entry.text() for key, entry in self.fields.items()}
        fields["persist"] = self.persist.isChecked()
        self._call("PROPOSE", fields)

    def _confirm(self):
        if self._token:
            self._call("CONFIRM", {"token": self._token})

    def _call(self, op, params=None):
        if self._closing:
            return
        stop = op in ("PAUSE", "REVOKE") or op == "SET_CLOUD" and params == {"allow": False}
        if self._background_read and not stop:
            self.status.setText("正在刷新表格，读取结束后即可继续。")
            self.presentation_changed.emit()
            return
        if op != "HISTORY":
            self.guide.stop()
        if self._busy or (self._background_read and stop):
            if self._operation not in STOPPABLE_OPERATIONS or self._stop_pending or not stop:
                return
            self._stop_pending = op
            self.table.setRowCount(0)
            self.status.setText("已排队暂停/撤销；当前读取尚未结束，权限变更尚未确认。结束后丢弃本次显示并等待服务确认。")
            if self._operation in MODEL_OPERATIONS:
                self.status.setText("已排队停止；权限变更尚未确认。已发出的模型请求无法撤回，返回建议将丢弃。")
        else:
            self._operation = op
            if op != "STATE":
                self._last_operation_error = None
            if op == "READ":
                self._read_started_at = time.monotonic()
                self._trace("read_begin", operation="manual", guidance=self._guidance.active,
                            overlay=self.guide.overlay.isVisible())
                self._auto_reading = False
                self._background_read = False
                if ((params or {}).get("page_move") or (params or {}).get("read_range")
                        or (not params and (self._observation_page or {}).get("selected_range"))):
                    self._end_guidance("观测范围已切换，旧指导已撤下。")
                    self._pending_analysis = False
                    self._observation_history.clear()
                    self._scheduler.invalidate_observation()
                # A manual read is a new user operation: old cards are stale.
                # Auto observation does not pass through _call and keeps them.
                self._clear_advice()
                self._observation_context = None
                self._observation_cells = {}
                self._last_read_error = None
                self.status.setText("正在逐格读取，最多200格。可排队暂停/撤销；当前收集结束后生效，不能中断正在执行的Excel调用。")
            if op in MODEL_OPERATIONS:
                self.status.setText("正在请求模型，获准观测可能已发送；可排队停止，已经发出的请求无法撤回。")
        if op in ("PROPOSE", "CONFIRM", "PAUSE", "RESUME", "REVOKE", "SET_CLOUD", "RESTORE", "CLOSE"):
            self._cancel_foreground_wait()
            self._clear_advice()
            self._pending_guide = False
            self._pending_analysis = False
            self._guidance_suspended = False
            self.guide.stop()
            if self._guidance.active:
                self._end_guidance("权限或任务变更，指导已停止。")
        if op in ("BEGIN_INTENT", "PROPOSE", "CONFIRM", "REVOKE", "SET_CLOUD", "RESTORE", "SWITCH_SHEET"):
            self._analysis_failure = ""
        if op not in MODEL_OPERATIONS and op != "HISTORY":
            self._clear_chat()
        if op not in ("READ", "STATE", "HISTORY"):
            self._read_failures, self._invitation = 0, ""
        if op in ("READ", "ANALYZE"):
            # Never leave a previous comparison visible while a new result is pending.
            self._clear_recheck_label()
        elif op in ("PROPOSE", "CONFIRM", "PAUSE", "RESUME", "REVOKE", "SET_CLOUD", "CLOSE"):
            self._clear_recheck()
        if (op not in STOPPABLE_OPERATIONS and op != "HISTORY") or self._stop_pending:
            self._clear_comparison()
        elif op == "READ":
            self.changes_panel.clear()
        self._busy = True
        self._refresh_buttons()
        if op not in MODEL_OPERATIONS and op != "HISTORY":
            self.table.setRowCount(0)
        def completed(future):
            try:
                payload, error = future.result(), None
            except Exception as failure:
                payload, error = None, failure
            self.relay.result.emit(op, payload, error)
        try:
            self.client.request(op, params).add_done_callback(completed)
        except Exception as failure:
            self.relay.result.emit(op, None, failure)

    def _done(self, op, payload, error):
        if op == "WATCH_FOREGROUND":
            self._guardian_inflight = False
            if error is None and isinstance(payload, dict):
                self._on_guardian_snapshot(payload)
            return
        if op == "CORNER_PLAN_UNIVERSAL":
            if self._closing:
                return
            if error is not None or not isinstance(payload, dict) or not payload.get("steps"):
                if self._floating is not None and self._floating.isVisible():
                    self._floating.whisper_popup.show_hint(
                        "暂时无法直接定位",
                        "未能在当前窗口自动匹配到按钮，可点图标展开或切到桌面指引页详细选择。",
                        can_guide=False,
                    )
                return
            steps = payload["steps"]
            controls = payload.get("controls") or []
            first = steps[0]
            # Load steps into universal_guide_page too so subsequent clicks on 「引导」 continue smoothly!
            ug = getattr(self, "universal_guide_page", None)
            if ug is not None:
                ug._steps = steps
                ug._step_index = 0
                win_info = payload.get("window")
                if isinstance(win_info, dict) and win_info.get("hwnd"):
                    ug._selected_hwnd = int(win_info["hwnd"])
                    ug._selected_window = win_info
                ug.observe_consent.setChecked(True)
                if controls:
                    ug._controls = controls
                ug._render_current_step()
                ug._notify_owner()
            target_name = first.get("target_control")
            rect = None
            if target_name:
                match = next((c for c in controls if c.get("name") == target_name and c.get("rect")), None)
                if match is not None:
                    rect = match["rect"]
            if rect:
                self._highlight_guardian_rect(rect, f"步骤 1/{len(steps)} · {first.get('title', target_name)}")
            if self._floating is not None and self._floating.isVisible():
                self._floating.whisper_popup.show_hint(
                    f"步骤 1/{len(steps)} · {first.get('title', '下一步')}",
                    str(first.get("instruction") or payload.get("summary") or ""),
                    can_guide=bool(rect),
                )
            self.presentation_changed.emit()
            return
        if op == "READ_PREVIEW":
            if (self._closing or self._stop_pending or self._form_dirty or not self._background_read
                    or self._operation != "READ" or self._state.get("state") != "ACTIVE"
                    or not self._state.get("excel_allowed") or type(payload) is not dict
                    or any(payload.get(key) != self._state.get(key)
                           for key in ("task_id", "task_revision", "permission_version", "collection"))):
                return
            address, value = payload.get("address"), payload.get("value")
            affected = payload.get("affected_cell_count")
            if type(address) is str and address in self._observation_cells and type(value) is str and len(value) <= 121:
                self.status.setText(f"已优先核验 {address} = {value}。正在重新读取当前范围，表格仍显示上次结果。")
                self._trace("read_preview", address=address, collection=payload["collection"])
                self.presentation_changed.emit()
            elif type(affected) is int and 1 <= affected <= len(self._observation_cells):
                self.status.setText(f"Excel 更新通知涉及本页 {affected} 格，正在核验，表格仍显示上次结果。")
                self._trace("read_preview", affected_cell_count=affected, collection=payload["collection"])
                self.presentation_changed.emit()
            return
        if op == "TELEMETRY":
            if error is None and isinstance(payload, dict):
                self._telemetry_snapshot = dict(payload)
                if hasattr(self, "telemetry_page"):
                    self.telemetry_page.update_telemetry(self._telemetry_snapshot)
                self.presentation_changed.emit()
            return
        if op == "SET_ROUTING_MODE":
            if error is not None:
                if hasattr(self, "telemetry_page"):
                    self.telemetry_page.set_status_message(f"切换路由模式失败：{error}")
                return
            if isinstance(payload, dict):
                normalized_ms = self._normalize_model_status(payload.get("model_status"))
                if normalized_ms is not None:
                    self._state["model_status"] = normalized_ms
                    self._refresh_buttons()
                if hasattr(self, "telemetry_page"):
                    self.telemetry_page.set_status_message(f"路由模式已切换为「{payload.get('mode', '')}」。")
                if not getattr(self.client, "defer", False):
                    self.refresh_telemetry()
            return
        if op == "VISION_LOCATE_L2":
            if self._closing:
                return
            if (error is not None or not isinstance(payload, dict)
                    or not payload.get("locatable") or not isinstance(payload.get("geometry"), dict)):
                self._stop_l2_overlay()
                msg = str(error) if error is not None else str((payload or {}).get("reason") or "未能定位目标控件，请切回目标窗口后重试。")
                self.status.setText(msg)
                if self._floating is not None and self._floating.isVisible():
                    self._floating.whisper_popup.show_hint("单次视觉定位未命中", msg, can_guide=False)
                return
            label = str(payload.get("label") or "目标控件")
            caption = f"L2 视觉定位 · {label}"
            try:
                self.guide.present_rect(payload["geometry"], caption, payload.get("native_hwnd"), breathing=True)
                self._l2_overlay_active = True
                self._l2_dismiss_timer.start(10000)
                self._refresh_buttons()
                src = payload.get("analysis_source")
                src_txt = ("离线模拟响应（非真实AI）" if src == "OFFLINE_SIMULATION"
                           else "华为云 MaaS 视觉定位" if src == "MODEL_SERVICE" else "L2 视觉定位")
                self.status.setText(f"{src_txt}：已标出「{label}」，10 秒后自动收起或点「结束指导」关闭。")
                if self._floating is not None and self._floating.isVisible():
                    self._floating.whisper_popup.show_hint(
                        f"L2 视觉定位 · {label}",
                        f"{src_txt}：{payload.get('reason') or '已用暖色呼吸光环标出位置。'}",
                        can_guide=False,
                        duration_ms=7000,
                    )
            except Exception as exc:
                self._stop_l2_overlay()
                self.status.setText(f"无法绘制 L2 视觉光环：{exc}")
            if not getattr(self.client, "defer", False):
                self.refresh_telemetry()
            return
        if op in ("CHAIN_CREATE", "CHAIN_STATUS", "CHAIN_ADVANCE", "CHAIN_SKIP", "CHAIN_RESET"):
            if error is None and isinstance(payload, dict):
                chain = payload.get("chain") if "chain" in payload else payload
                self._active_chain = chain if isinstance(chain, dict) and chain.get("steps") else None
                self._last_chain_cue_key = None
                self.presentation_changed.emit()
            return
        if op == "HABIT_RECALL":
            if error is None and isinstance(payload, dict):
                habits = payload.get("habits")
                self._recalled_habits = list(habits) if isinstance(habits, list) else []
                self.presentation_changed.emit()
            return
        if op in ("HABIT_RECORD", "HABIT_DISMISS"):
            if error is None:
                self.presentation_changed.emit()
            return
        if op == "HABIT_CLEAR":
            if error is None:
                self._recalled_habits = []
                if hasattr(self, "telemetry_page"):
                    self.telemetry_page.set_status_message("已清空本地防错习惯记忆。")
                self.presentation_changed.emit()
            return
        if op == "INSPECT_WPS_WRITER":
            return
        message = str(error) if error is not None else None
        safe_message = redact(message) if message else None
        code = None if type(error) is str else getattr(error, "code", None)
        request_sent = None if type(error) is str else getattr(error, "request_sent", None)
        diagnostic = None if type(error) is str else getattr(error, "diagnostic", None)
        if op == "FOREGROUND":
            if self._closing:
                return
            serial = payload.get("_fg_serial") if isinstance(payload, dict) else None
            # Request identity (local generation) is carried on success, exception AND
            # malformed payloads. Discard any stale/expired callback BEFORE changing any
            # state: never clear the CURRENT query's inflight marker and never overwrite the
            # new round's status prompt.
            if serial is None or serial != self._foreground_serial:
                return
            self._foreground_probe_inflight = False
            if error is not None or type(payload) is not dict or type(payload.get("foreground")) is not bool:
                if self._await_foreground:
                    # A wait-poll failure: just stop this poll and keep waiting.
                    self._foreground_probe_inflight = False
                else:
                    self._pending_guide = False
                    self._awaiting_first_locate = False
                    self.status.setText("前台检查失败，请稍后重试")
                return
            if self._await_foreground:
                self._foreground_probe_inflight = False
                self._trace("guide_foreground", foreground=payload["foreground"], resumed=True)
                if payload["foreground"]:
                    self._resume_awaiting_guidance()
                return
            self._trace("guide_foreground", foreground=payload["foreground"])
            self._pending_guide = False
            self._awaiting_first_locate = True
            if not self._start_guidance_impl(excel_in_front=payload["foreground"]):
                if not self._await_foreground:
                    self._awaiting_first_locate = False
                self.presentation_changed.emit()
            return
        if op == "UNDERSTAND":
            self._understanding_inflight = False
        if op in STOPPABLE_OPERATIONS and self._stop_pending:
            self._background_read = self._auto_reading = False
            self._clear_comparison()
            # The serialized stop is queued behind READ, not an interrupt.
            # Never render the intervening collection as if observation continued.
            self.table.setRowCount(0)
            if op=="READ": self._last_read_error = (safe_message + "\n" + READ_RECOVERY_HINT) if safe_message else None
            elif safe_message:
                label = "目标理解失败" if op == "UNDERSTAND" else "模型分析失败"
                self._last_operation_error = label + "：" + safe_message
            if safe_message:
                self._show_error_card(op, safe_message, code, request_sent, diagnostic)
            discarded = {"READ": "本次读取显示已丢弃", "UNDERSTAND": "本次目标理解结果已丢弃"}.get(
                op, "本次分析结果已丢弃")
            self.status.setText(discarded+"；正在等待停止确认。权限变更尚未确认。")
            self.presentation_changed.emit()
            return
        self._busy = False
        self._operation = self._stop_pending = None
        if op == "PROBE":
            if safe_message:
                self._probed = None
                self.e19_observe_consent.setChecked(False)
                self.e19_cloud_consent.setChecked(False)
                self.e19_workbook_label.setText("请打开并激活目标 Excel 工作簿，然后重新选择。\n" + safe_message)
                self.status.setText("尚未选择工作簿。")
            else:
                self._probed = payload
                self.e19_workbook_label.setText(
                    f"{Path(payload.get('workbook', '')).name} · {payload.get('sheet', '')}")
                self.status.setText("已识别当前工作簿和工作表；请确认许可后开始跟随。")
            self._refresh_buttons()
            self.presentation_changed.emit()
            return
        if op == "HISTORY":
            if safe_message:
                self._show_error_card(op, safe_message, code, request_sent, diagnostic)
            else:
                records = payload.get("records") if isinstance(payload, dict) else None
                self._history_records = records if isinstance(records, list) else []
                labels = {"completed": "已完成", "pending_confirm": "待确认", "paused": "暂停", "in_progress": "进行中"}
                self.e19_history_view.setPlainText("\n\n".join(
                    f"{str(r.get('goal') or '')[:100]}\n"
                    f"{(r.get('updated_at') if isinstance(r.get('updated_at'), str) else '')[:19].replace('T', ' ')} · "
                    f"{labels.get(r.get('status'), '状态未知')}"
                    for r in self._history_records[:20]) or "暂无任务记录")
            self._refresh_buttons()
            return
        if op == "CLOSE":
            try:
                self.client.shutdown()
            except Exception:
                message = "本地任务进程停止未能正常确认"
                safe_message = redact(message)
                code, request_sent = "CLEANUP_UNCONFIRMED", False
            if safe_message:
                self._close_error = "CLEANUP_UNCONFIRMED"
                self._state, self._token = {}, None
                self._clear_advice()
                self.table.setRowCount(0)
                self._show_error_card("CLOSE", safe_message, code, request_sent)
                self._refresh_buttons()
                self.status.setText("CLEANUP_UNCONFIRMED：任务进程或Excel连接释放未确认，旧数据不可继续使用。再次关闭仅退出窗口，不重试释放，也不表示物理COM已释放。")
                if not self.isVisible():
                    self._restore_from_background()
                return
            self._closed = True
            self.close()
            return
        if self._closing:
            return
        if op == "READ" and (code == "EXCEL_CALCULATION_PENDING" or code == "EXCEL_BUSY" and self._e19_follow):
            self._auto_reading = self._background_read = False
            self._pending_view_read = None
            self._trace("read_failed",
                        duration=round(time.monotonic() - getattr(self, "_read_started_at", time.monotonic()), 3),
                        reason=code, guidance=self._guidance.active)
            self._await_fresh_observation(code)
            return
        keep_analysis_error = (op == "READ" and self._analysis_failure and self._last_error_card
                               and self._last_error_card.get("category") == "MODEL")
        if not safe_message and op != "STATE" and not keep_analysis_error:
            self._clear_error_card()
        if safe_message:
            self._show_error_card(op, safe_message, code, request_sent, diagnostic)
            if op == "BEGIN_INTENT":
                self._probed = None
                self.e19_workbook_label.setText("未能开始跟随，请重新选择工作簿。\n" + safe_message)
            if op == "ANALYZE":
                card = self._last_error_card or {}
                parts = [card.get("title", "本次分析未发布"), card.get("stage", "")]
                self._analysis_failure = "。".join(part for part in parts if part) + "。自动分析未重试。"
                self._trace("analysis_failed", code=code, stage=stage_label(diagnostic))
            self._clear_comparison()
            self._clear_advice()
            if op == "UNDERSTAND":
                self._understanding = None
                self._understanding_signature = None
                self._understanding_failure = dict(code=code, request_sent=request_sent,
                                                   diagnostic=diagnostic if type(diagnostic) is dict else None)
                # Goal understanding failed: stop automatic analysis explicitly
                # and drop queued signatures. Local observation, permission and
                # independent error monitoring are untouched.
                if self._guidance.active:
                    self._end_guidance("目标理解失败，指导已撤下；本地观察与权限不变。")
                self._scheduler.pause()
                self._scheduler.pending.clear()
                self._render_e19_state()
                self.e19_understanding.setText(self._understanding_failure_text())
                self.status.setText(self._understanding_failure_text() + "未发布任何理解结果。")
            if op in ("READ", "ANALYZE"):
                self._render_recheck_unavailable(self._recheck_context)
            if op == "ANALYZE" and self._analysis_token is not None:
                self._scheduler.complete(self._analysis_token, ok=False)
                self._analysis_token = None
            self.table.setRowCount(0)
            self._auto_reading = False
            self._background_read = False
            self._pending_guide = False
            self._pending_analysis = False
            self._guidance_suspended = False
            self._trace("read_failed",
                        duration=round(time.monotonic() - getattr(self, "_read_started_at", time.monotonic()), 3),
                        reason=str(code or "error"),
                        guidance=self._guidance.active,
                        overlay=self.guide.overlay.isVisible())
            self.guide.stop("read_failed")
            if self._guidance.active:
                self._end_guidance("读取失败，指导已停止；可重新选择工作簿。")
            if op != "UNDERSTAND":
                self.status.setText("本次未发布新结果："+safe_message)
            self._token = None
            self._last_operation_error = safe_message
            if op == "UNDERSTAND":
                self._last_operation_error = self._understanding_failure_text()
            if op == "READ":
                self._scheduler.invalidate_observation()
                self._read_failures += 1
                threshold = {"quiet": None, "moderate": 2, "active": 1}[self._help_level]
                if threshold and self._read_failures >= threshold:
                    self._invitation = "读取连续遇到问题。可先按恢复说明检查，也可打开任务对话；提问仍需模型、云许可与有效观测。"
                self._last_operation_error += "\n" + READ_RECOVERY_HINT
            # A failed operation is not evidence that the old ACTIVE view holds.
            self._state = {}
            if op != "STATE":
                self._call("STATE")
            else:
                self._refresh_buttons()
            return

        elif op == "CHAT":
            from .task_interaction import validate_answer
            try:
                validate_answer(payload)
                if (not self._can_analyze() or payload.get("user_message") != self._pending_question
                        or set(payload.get("current_evidence_ids", [])) != self._observation_context["evidence_ids"]
                        or not set(payload["evidence_ids"]) <= self._observation_context["evidence_ids"]
                        or any(payload.get(key) != self._state.get(key) for key in ("task_id", "task_revision", "permission_version"))):
                    raise ValueError()
                source = ("真实模型服务（待核验）" if payload["analysis_source"] == "MODEL_SERVICE"
                          else self._analysis_source_label(payload["analysis_source"]))
                references = "、".join(self.table.item(i, 0).text() for i in range(self.table.rowCount())
                                      if self.table.item(i, 4).text() in payload["evidence_ids"])
                text = source + "：\n" + payload["answer"]
                if references:
                    text += "\n当前证据位置：" + references
                if payload["needs_clarification"]:
                    text += "\n需要澄清：" + payload["question"]
                self._chat_messages.extend(["你：" + self._pending_question, text])
                self._chat_messages = self._chat_messages[-6:]
                self._pending_question = None
                self._state["model_status"] = payload["model_status"]
                self.status.setText("已收到任务回答；请核对，任务与权限未改变。")
                if not getattr(self.client, "defer", False) and not self._closing:
                    self.refresh_telemetry()
            except (ValueError, KeyError, TypeError):
                self._clear_chat()
                self.status.setText("回答与当前观测不一致，已丢弃；请重新读取。")
                self._clear_comparison()
                self.table.setRowCount(0)
        elif op=="ANALYZE":
            addresses={self.table.item(i,4).text(): self.table.item(i,0).text() for i in range(self.table.rowCount())}
            steps=payload.get("steps",[])
            # Old workers had no diagnostics key; treat that as "not provided".
            status = payload["diagnostics_status"] if "diagnostics_status" in payload else "NOT_PROVIDED"
            issues = payload.get("issues")
            issues_ok = (
                (status == "NOT_PROVIDED" and issues is None)
                or (status == "EMPTY" and issues == [])
                or (status == "PROVIDED" and type(issues) is list and bool(issues)
                    and all(type(issue) is dict
                            and issue.get("target_evidence_id") in addresses
                            and issue.get("target_address") == addresses[issue.get("target_evidence_id")]
                            for issue in issues))
            )
            if (not self._can_analyze(allow_degraded=True) or set(payload.get("evidence_ids",[]))!=set(addresses)
                    or not issues_ok
                    or any((s.get("target_kind", "cell") == "cell"
                            and (s.get("target_evidence_id") not in addresses
                                 or s.get("target_address") != addresses[s["target_evidence_id"]]))
                           or (s.get("target_kind", "cell") != "cell"
                               and not str(s.get("target_name") or "").strip())
                           for s in steps)
                    or any(payload.get(key) != self._state.get(key) for key in ("task_id", "task_revision", "permission_version"))):
                self._clear_advice()
                self._clear_comparison()
                self._render_recheck_unavailable(self._recheck_context)
                self.table.setRowCount(0)
                self.status.setText("AI建议与当前任务、权限或观测不一致，已丢弃；请重新读取。")
            else:
                self._analysis_failure = ""
                if isinstance(payload.get("quota"), dict):
                    self._state["quota"] = payload["quota"]
                    if not payload["quota"].get("degraded") and self._scheduler.degraded:
                        self._scheduler.degraded = None
                        self._scheduler.pending.clear()
                self._advice=payload
                self._showing_hint = False
                self._advice_signature = self._observation_signature_value
                active = self._state.get("active") or {}
                self._advice_scope = (active.get("workbook"), active.get("sheet"))
                if self._guidance.active and not (payload.get("steps") or []):
                    self._end_guidance("当前建议没有可定位步骤，指引已撤下。")
                self._state["model_status"]=payload["model_status"]
                source = self._analysis_source_label(payload["analysis_source"])
                details=payload["summary"]
                if payload["needs_clarification"]:
                    details+="\n需要澄清："+payload["question"]
                elif steps:
                    targets="、".join(
                        ((s.get("target_address") or "?")
                         + ("（本地派生）" if s.get("target_address_source") == "DERIVED" else ""))
                        if s.get("target_kind", "cell") == "cell"
                        else str(s.get("target_kind")) + ":" + str(s.get("target_name"))
                        for s in steps)
                    details+=f"\n建议目标：{targets}\n可选择提示下一步，或指导下一步显示目标高亮。"
                model_text = source+" · 建议待核验\n"+details
                self.ai_panel.setPlainText(model_text)
                self._render_issues(payload)
                self._render_recheck(payload.get("recheck"))
                self._recheck_context = None
                if not self._show_reconciliation_explanation(payload.get("reconciliation_summary"), model_text):
                    self.analysis_tabs.setCurrentWidget(self.ai_panel)
                if payload["needs_clarification"]:
                    self.status.setText("模型需要你补充信息，问题已显示在提示里。")
                elif payload.get("diagnostics_status")=="PROVIDED":
                    self.status.setText("已收到建议与疑似问题；均待核验，可查看“疑似问题”页；没有修改Excel或认定任务完成。")
                else:
                    self.status.setText("已收到建议；没有修改Excel或认定任务完成。")
                if self._analysis_token is not None:
                    self._trace("auto_analysis_ready", collection=payload.get("collection"),
                                guide_available=self._can_guide())
                    self._scheduler.complete(self._analysis_token, ok=True)
                    self._analysis_token = None
                self._evaluate_intervention()
                self._render_e19_state()
                if not getattr(self.client, "defer", False) and not self._closing:
                    self.refresh_telemetry()
        elif op == "READ":
            self._read_failures, self._invitation = 0, ""
            self._adopt_followed_sheet(payload)
            if self._form_dirty or any(payload.get(key) != self._state.get(key)
                    for key in ("task_id", "task_revision", "permission_version")):
                self._auto_reading = self._background_read = False
                self._clear_comparison()
                self._render_recheck_unavailable(self._recheck_context)
                self.table.setRowCount(0)
                self.status.setText("表单或授权已变化，本次读取显示已丢弃；请重新查看并确认范围。")
                self._refresh_buttons()
                return
            if payload.get("calculation_pending") is True:
                self._auto_reading = self._background_read = False
                self._pending_view_read = None
                self.table.setRowCount(0)
                self._await_fresh_observation("EXCEL_CALCULATION_PENDING")
                return
            if payload.get("refresh_deferred") is True:
                self._auto_reading = self._background_read = False
                if (payload.get("collection") != self._state.get("collection")
                        or not self._current_observation_ready() or self._pending_guide or self._pending_analysis):
                    self._observe_now(force=True)
                    return
                pending_sent = self._dispatch_pending_view_read()
                if pending_sent:
                    return
                self.status.setText("暂未收到 Excel 更改，当前显示上次读取结果，后台会定期重新读取。")
                self._trace("read_deferred", collection=payload["collection"])
                self._refresh_buttons()
                self.presentation_changed.emit()
                return
            self._waiting_for_excel_calculation = False
            page = payload.get("page")
            old_page = self._observation_page
            if (old_page or page) and (old_page or {}).get("cursor") != (page or {}).get("cursor"):
                self._clear_advice()
                if self._guidance.active or self._await_foreground:
                    self._end_guidance("观测范围已变化，旧指导已撤下。")
                self._pending_analysis = False
                self._observation_history.clear()
                self._scheduler.invalidate_observation()
                self._prev_observation_signature = None
            if not self._auto_reading:
                self.analysis_tabs.setCurrentWidget(self.changes_panel)
            try:
                self.changes_panel.setPlainText(self._observation_history.observe(payload))
            except (ValueError, KeyError, TypeError):
                self._clear_comparison()
                self._render_recheck_unavailable(self._recheck_context)
                self.changes_panel.setPlainText("本次对比不可用，请重新读取；未判断任务完成。")
                self.table.setRowCount(0)
                self.status.setText("本次读取结果未通过比较校验，已丢弃；未更新读取轮次。")
                self._refresh_buttons()
                return
            pairs = [(s, c) for s in payload["snapshots"] for c in s["cells"]]
            self.table.setRowCount(len(pairs))
            for row, (snapshot, cell) in enumerate(pairs):
                for col, value in enumerate((cell["ref"]["address"], cell["cell_type"], str(cell["value"]), cell["formula"] or "", snapshot["id"])):
                    item = QTableWidgetItem("空白" if value == "None" and col == 2 else value)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.table.setItem(row, col, item)
            self._observation_cells = {
                cell["ref"]["address"]: dict(address=cell["ref"]["address"], cell_type=cell["cell_type"],
                    value=cell["value"], formula=cell["formula"], is_error=cell["is_error"],
                    error_text=cell.get("error_text"))
                for _, cell in pairs
            }
            if not self._auto_reading or self._observation_history.changed_addresses:
                self.review_panel.clear()
            self.status.setText(f"已通过任务门禁读取{len(pairs)}格；逐格观测，非原子快照。模型分析需单独请求。")
            result = (self._state.get("active") or {}).get("result")
            target_row = next((i for i, (_, c) in enumerate(pairs) if c["ref"]["address"] == result), 0)
            if pairs:
                self.table.setCurrentCell(target_row, 0)
            self._observation_context = {key: payload.get(key) for key in ("task_id", "task_revision", "permission_version")}
            active = self._state.get("active") or {}
            self._observation_context["workbook"] = active.get("workbook")
            self._observation_context["sheet"] = active.get("sheet")
            self._observation_context["evidence_ids"] = {snapshot["id"] for snapshot, cell in pairs}
            self._state["collection"] = payload["collection"]
            self._observation_page = page
            if page and page.get("selected_range"):
                self.page_label.setText(f"指定范围 {page['selected_range']} · 本次读取 {len(pairs)} 格")
            elif page and pairs:
                first = pairs[0][1]["ref"]["address"]
                last = pairs[-1][1]["ref"]["address"]
                self.page_label.setText(
                    f"第 {page['number']}/{page['count']} 页 · 本页 {len(pairs)} 格（{first} 至 {last}）"
                    f" · 当前使用区域 {page['used_range']}，共 {page['total_cells']} 格")
            context = payload.get("recheck_context")
            if type(context) is dict and context.get("issues"):
                self._recheck_context = context
                self._render_recheck_pending()
            else:
                self._clear_recheck()
            self._trace("read_end",
                        duration=round(time.monotonic() - getattr(self, "_read_started_at", time.monotonic()), 3),
                        changed=len(self._observation_history.changed_addresses),
                        guidance=self._guidance.active,
                        overlay=self.guide.overlay.isVisible())
            pending_sent = self._dispatch_pending_view_read()
            if pending_sent:
                return
            manual_read = not self._auto_reading
            self._after_observation(payload)
            if not self._e19_follow:
                self._auto_reading = self._background_read = False
            if manual_read and self.isVisible() and not self.isMinimized():
                self.content_scroll.ensureWidgetVisible(self.table)
            if pending_sent is False:
                self.status.setText("工作表、范围或授权已变化，已取消排队的读取。")
        elif op == "UNDERSTAND":
            if (not isinstance(payload, dict)
                    or payload.get("task_id") != self._state.get("task_id")
                    or payload.get("task_revision") != self._state.get("task_revision")
                    or payload.get("permission_version") != self._state.get("permission_version")
                    or not self._state.get("cloud_allowed")):
                self.status.setText("目标理解结果已过期或上下文已变化，已丢弃。")
                self._refresh_buttons()
                return
            self._understanding = payload
            self._understanding_failure = None
            self._understanding_signature = payload.get("observation_signature")
            # A published understanding lifts the collaboration pause; queued
            # signatures from before the pause are not replayed automatically.
            self._scheduler.resume()
            self._scheduler.pending.clear()
            if self._task_map is not None and payload.get("acceptance"):
                self._task_map.acceptance = [dict(item) for item in payload["acceptance"]]
            self._render_e19_state()
            goals = payload.get("small_goals") or []
            self.e19_understanding.setText("当前理解（来自模型，待核验）：" + str(payload.get("summary", ""))[:180]
                + (f"；小目标 {len(goals)} 个" if goals else ""))
            if payload.get("questions"):
                self.status.setText("目标理解需要澄清：" + str(payload["questions"][0]))
            else:
                self.status.setText("已完成目标理解；验收条件来自目标，均待证据核验。")
            self._refresh_buttons()
            return
        elif op == "EVALUATE":
            self._completion_result = payload if isinstance(payload, dict) else None
            status = (payload or {}).get("status", "pending_confirm")
            reasons = "；".join((payload or {}).get("reasons") or [])
            self.status.setText("完成评估：" + status + ("（" + reasons + "）" if reasons else ""))
            if self._pending_archive:
                self._pending_archive = False
                self._call("ARCHIVE", {"closing": None})
            self._refresh_buttons()
            return
        elif op == "ARCHIVE":
            self._e19_follow = False
            self._observe_timer.stop()
            self._analysis_timer.stop()
            if self._guidance.active:
                self._end_guidance("任务已归档，后台跟随已停止。")
            self.status.setText("已归档：" + str((payload or {}).get("status")) + "；记录 "
                                + str((payload or {}).get("record_id"))
                                + "。后台自动读取已停止，可点「结束任务」开启新会话。")
            self._call("HISTORY")
            self._refresh_buttons()
            return
        elif op == "RESTORE":
            self._state = payload["task_state"]
            self._understanding = None
            self._understanding_attempted = False
            self._understanding_failure = None
            self._understanding_inflight = False
            self._understanding_signature = None
            self._prev_observation_signature = None
            self._task_map = None
            self._intent = None
            self._e19_follow = False
            self._observation_context = None
            self._observation_cells = {}
            self._completion_result = None
            self._scheduler = AnalysisScheduler(debounce=0.8, quota=20)
            self._analysis_token = None
            self._observation_history.clear()
            reset_form(self)
            self.cloud_consent.setChecked(False)
            self.fields["goal"].setText(payload["record"]["goal"])
            self.e18_show_page("new")
            continue_to_details(self)
            self.status.setText("已载入历史目标。请选择工作簿并重新授权后继续。")
            self._refresh_buttons()
            return
        elif op == "LOCATE_TARGET":
            serial = payload.get("_serial") if isinstance(payload, dict) else None
            if serial is not None and serial != self._ui_locate_serial:
                return
            # Only the current request may stop its timer and touch UI.
            self._ui_locate_timeout.stop()
            self._ui_locate_inflight = False
            # First non-cell locate attempt has a result (success/occluded/error),
            # so release the auto-read gate regardless of outcome.
            self._awaiting_first_locate = False
            current = self._guidance.current() if self._guidance.active else None
            if (isinstance(payload, dict) and payload.get("locatable")
                    and isinstance(payload.get("geometry"), dict)
                    and current is not None and current.target.kind == payload.get("kind")
                    and current.target.label == payload.get("name")):
                self._last_locate_hwnd = payload.get("native_hwnd")
                self._last_locate_geometry = payload.get("geometry")
                try:
                    if payload.get("target_visible") is False:
                        raise TargetOccluded("目标窗口不可见或被其他窗口遮挡")
                    self.guide.present_rect(payload["geometry"], current.target.label, payload.get("native_hwnd"))
                    self._locate_error_type = None
                    self.status.setText("已定位界面目标：" + current.target.label + "；框仅提示，不会代你点击。")
                except TargetOccluded:
                    self.guide.overlay.hide()
                    self._locate_error_type = "TARGET_OCCLUDED"
                    self.status.setText("目标当前不可见（被其他窗口遮挡或Excel最小化），指引已隐藏；返回并重新定位后恢复。")
                except GeometryInvalid:
                    self.guide.overlay.hide()
                    self._locate_error_type = "GEOMETRY_INVALID"
                    self.status.setText("定位结果几何无效，已不显示（未猜测坐标）。")
                except ScreenLayoutUnsupported:
                    self.guide.overlay.hide()
                    self._locate_error_type = "SCREEN_LAYOUT_UNSUPPORTED"
                    self.status.setText("当前屏幕布局不支持单屏定位显示，已不绘制（未猜测坐标）。")
                except Exception:
                    self.guide.overlay.hide()
                    self._locate_error_type = "INTERNAL_ERROR"
                    self.status.setText("定位显示发生内部错误，已停止显示；请重试或重新启动核对入口。")
            else:
                self.guide.overlay.hide()
                if current is not None and current.target.kind in ("menu", "dialog"):
                    # 5.7: menus/dialogs often close when the user moves focus; prompt the
                    # user to (re)open the target in Excel rather than acting for them.
                    self.status.setText("请在 Excel 中打开“" + current.target.label
                                        + "”后查看指引（该菜单/对话框可能已关闭）。")
                else:
                    self.status.setText("未能可靠定位界面目标："
                                        + str((payload or {}).get("reason") if isinstance(payload, dict) else "未知"))
            self._refresh_buttons()
            return
        else:
            if op == "STATE" and (self._advice is not None or self._guidance.active):
                previous_scope = self._state.get("active") or {}
                current_scope = payload.get("active") or {}
                if (any(self._state.get(key) != payload.get(key)
                        for key in ("state", "cloud_allowed", "excel_allowed", "task_id",
                                    "task_revision", "permission_version"))
                        or any(previous_scope.get(key) != current_scope.get(key)
                               for key in ("workbook", "sheet"))):
                    self._clear_advice()
                    self._end_guidance("权限或任务变更，指导已停止。")
            self._state = payload
            if payload.get("state") != "ACTIVE" and self._guidance.active:
                self._end_guidance("任务暂停/撤销，指导已撤下。")
            if op == "BEGIN_INTENT" and payload.get("state") == "ACTIVE":
                active = payload.get("active") or {}
                try:
                    self._intent = TaskIntent.from_goal(goal=active.get("goal", ""),
                        workbook=active.get("workbook", ""), sheet=active.get("sheet", ""),
                        area=active.get("range", "A1:J20"))
                    self._form_dirty = False
                    self._task_map = TaskMap(plan_from_intent(self._intent))
                    self._understanding, self._understanding_attempted = None, False
                    self._understanding_failure = None
                    self._understanding_inflight = False
                    self._understanding_signature = None
                    self._prev_observation_signature = None
                    self.e19_goal_done.setChecked(False)
                    self._last_change_at = time.monotonic()
                    self._render_e19_state()
                except (ValueError, KeyError, TypeError):
                    self._task_map = None
            draft = payload.get("draft")
            if op == "PROPOSE" and draft:
                self._form_dirty = False
                self._token = draft["token"]
                self.preview.setPlainText(f"目标：{draft['goal']}\n要求：{draft['requirements']}\n预期：{draft['expected']}\n文件：{draft['workbook']}\n范围：{draft['sheet']}!{draft['range']}，共{len(draft['cells'])}格；结果位置：{draft['result']}\n本机证据保存：{'同意' if draft['persist'] else '未启用'}")
                if hasattr(self, "e18_new_stack"):
                    show_scope_details(self)
            if op in ("CONFIRM", "PAUSE", "RESUME", "REVOKE"):
                self._token = None
            names = {"NO_TASK": "无任务", "AWAITING_CONFIRMATION": "待确认", "ACTIVE": "进行中", "PAUSED": "暂停", "REVOKED": "读取已撤销", "FAULTED": "故障"}
            model_names={"NOT_CONNECTED":"未配置","CONFIGURED_UNVERIFIED":"已配置，尚未验证","CONNECTED":"已成功调用","CONFIG_ERROR":"配置无效","TEST_TRANSPORT":"离线测试","SIMULATED_OFFLINE":"离线模拟"}
            ms_code = self._normalize_model_status(payload.get("model_status"))
            self.status.setText(f"状态：{names.get(payload['state'],payload['state'])}；Excel许可：{'已授予' if payload['excel_allowed'] else '未授予'}；画面未采集；云传输：{'已授权' if payload['cloud_allowed'] else '未授权'}；模型：{model_names.get(ms_code,'未验证')}。")
            if not payload["cloud_allowed"]: self.cloud_consent.setChecked(False)
            if payload.get("reader_cleanup") == "UNCONFIRMED":
                self.status.setText(self.status.text()+" Excel连接释放未确认，请重新启动。")
            if payload.get("error"):
                self.status.setText(self.status.text()+" "+redact(payload["error"]))
            if self._last_read_error and op in ("PAUSE", "REVOKE", "STATE"):
                self.status.setText(self.status.text()+" 本次读取失败："+self._last_read_error)
                self._last_read_error = None
            if op in ("STATE","PAUSE","REVOKE","SET_CLOUD") and self._last_operation_error:
                self.status.setText(self.status.text()+" 上次操作未确认："+self._last_operation_error)
        self._refresh_buttons()
        if op == "REVOKE" and payload.get("reader_cleanup") != "UNCONFIRMED":
            self.status.setText(self.status.text() + " 点击“重新选择工作簿”可重新授权。")
        if op == "RESUME" and payload.get("state") == "ACTIVE":
            self.status.setText(
                self.status.text()
                + " 下一步：请先点「读取已授权数据」刷新表格；如需 AI 分析或对话，请重新勾选并授权云传输。"
            )
        if op in ("CONFIRM", "BEGIN_INTENT") and self._state.get("state") == "ACTIVE":
            if hasattr(self, "universal_guide_page") and getattr(self.universal_guide_page, "_steps", None):
                self.universal_guide_page.clear_session(notify=False)
            self.e18_show_page("current")
            if not getattr(self.client, "defer", False) and not self._closing:
                self.recall_habits("excel")
            if op in ("CONFIRM", "BEGIN_INTENT") and getattr(self, "_desktop_mode", False):
                QTimer.singleShot(320, lambda: self.return_to_work(compact=True))
        elif op == "STATE" and self._state.get("state") in ("ACTIVE", "PAUSED", "REVOKED"):
            self.e18_show_page("current")
        elif op == "STATE" and self._state.get("state") == "AWAITING_CONFIRMATION":
            self.e18_show_page("new")
            if hasattr(self, "e18_new_stack"):
                show_scope_details(self)
        if (op in ("CONFIRM", "BEGIN_INTENT", "SET_CLOUD") and self._state.get("state") == "ACTIVE"
                and self._understanding is None and not self._understanding_failure):
            self.status.setText("已开始安静跟随；等待首次稳定观测后分析目标。" if self._state.get("cloud_allowed")
                                else "正在本地跟随。表格修改后会自动刷新。")

    def _refresh_buttons(self):
        enabled = not self._busy and not self._closing
        self.form_widget.setEnabled(enabled)
        state = self._state.get("state", "NO_TASK")
        self.buttons["propose"].setEnabled(enabled and state not in ("CLOSED", "FAULTED"))
        self.buttons["confirm"].setEnabled(enabled and self._token is not None)
        for key, allowed in (("read", state == "ACTIVE" and self._state.get("excel_allowed", False) and not self._form_dirty), ("pause", state == "ACTIVE"),
                             ("resume", state == "PAUSED"), ("revoke", self._state.get("task_id") is not None and state not in ("CLOSED", "FAULTED", "REVOKED"))):
            self.buttons[key].setEnabled(enabled and allowed)
        page = self._observation_page
        self.observation_pager.setVisible(bool(page))
        selected_range = bool(page and page.get("selected_range"))
        range_access = state == "ACTIVE" and self._state.get("excel_allowed") and not self._form_dirty
        self.observation_range_controls.setVisible(bool(range_access))
        can_change_range = self.buttons["read"].isEnabled() and self._pending_view_read is None
        self.observation_range_input.setEnabled(can_change_range)
        self.observation_range_read.setEnabled(can_change_range)
        self.observation_range_reset.setVisible(selected_range)
        self.observation_range_reset.setEnabled(can_change_range and selected_range)
        self.previous_page.setVisible(not selected_range)
        self.next_page.setVisible(not selected_range)
        can_turn = bool(page and can_change_range and self._current_observation_ready())
        self.previous_page.setEnabled(can_turn and page["number"] > 1)
        self.next_page.setEnabled(can_turn and page["number"] < page["count"])
        if self._busy and self._operation in STOPPABLE_OPERATIONS and not self._stop_pending and not self._closing:
            self.buttons["pause"].setEnabled(True)
            self.buttons["revoke"].setEnabled(True)
        self.buttons["guide"].setEnabled(enabled and state == "ACTIVE" and self._state.get("excel_allowed", False)
            and not self._form_dirty and self._observation_context is not None
            and hasattr(self, "table") and self.table.currentRow() >= 0)
        self.buttons["hide_guide"].setEnabled(not self._closing)
        cloud=self._state.get("cloud_allowed",False)
        self.cloud_consent.setEnabled(enabled)
        self.buttons["grant_cloud"].setEnabled(enabled and state=="ACTIVE" and not self._form_dirty and not cloud and self.cloud_consent.isChecked())
        queue_stop=self._busy and self._operation in STOPPABLE_OPERATIONS and not self._stop_pending and not self._closing
        self.buttons["revoke_cloud"].setEnabled(cloud and (enabled or queue_stop))
        retry_analysis = bool((self._state.get("quota") or {}).get("degraded") and not self._understanding_failure)
        self.buttons["analyze"].setText("重试分析当前观测" if retry_analysis else "分析表格，获取建议")
        self.buttons["analyze"].setToolTip(self.chat_status())
        self.buttons["analyze"].setEnabled(self._can_analyze(allow_degraded=True))
        self.buttons["review_result"].setEnabled(enabled and self._current_observation_ready())
        self.buttons["reconcile_orders"].setEnabled(enabled and self._current_observation_ready())
        advice_ready = self._can_use_advice()
        self.buttons["objection"].setEnabled(enabled and advice_ready)
        local_target = self._local_error_target()
        self.buttons["hint"].setEnabled(advice_ready or bool(local_target))
        self.buttons["next_step"].setEnabled(advice_ready and self._advice_step+1<len(self._advice["steps"]))
        issue_ready = advice_ready and self._current_issue() is not None
        self.buttons["issue_evidence"].setEnabled(enabled and issue_ready)
        self.buttons["issue_guide"].setEnabled(enabled and issue_ready and state == "ACTIVE"
                                                  and self._state.get("excel_allowed", False))
        ignored = bool(self._issues) and self.issue_list.currentRow() in self._ignored_issues
        self.buttons["issue_ignore"].setEnabled(enabled and issue_ready and not ignored)
        self.buttons["issue_objection"].setEnabled(enabled and issue_ready and self._can_analyze())
        self.floating_toggle.setEnabled(not self._closing)
        self.chat_button.setEnabled(not self._closing)
        self.settings_button.setEnabled(not self._closing)
        self.invitation.setText(self._invitation)
        self.invitation.setVisible(bool(self._invitation) and not self._closing and not self._stop_pending)
        state_active = state == "ACTIVE"
        self.e19_pick.setEnabled(enabled and not self._state.get("task_id"))
        self.e19_observe_consent.setEnabled(enabled)
        self.e19_cloud_consent.setEnabled(enabled)
        self.e19_begin.setEnabled(enabled and self._probed is not None
                                 and not self._state.get("task_id"))
        self.e19_goal_done.setEnabled(enabled and state_active)
        self.e19_finish.setEnabled(enabled and state_active and not self._waiting_for_excel_calculation)
        self.e19_history_button.setEnabled(enabled)
        self.e19_restore.setEnabled(enabled and bool(self._history_records))
        self.buttons["end_guidance"].setEnabled((self._guidance.active or self._await_foreground or self._l2_overlay_active) and not self._closing)
        self.buttons["guide_now"].setEnabled(enabled and (bool(local_target) or self._can_guide()) and not self._await_foreground)
        if (self._e19_follow and not self._closing and not self._busy and state_active
                and self._state.get("excel_allowed")):
            if not self._observe_timer.isActive():
                self._observe_timer.start()
        else:
            self._observe_timer.stop()
        self._refresh_e18()
        self.presentation_changed.emit()

    def closeEvent(self, event):
        # In real desktop mode, clicking the window's X hides into background + corner micro-dock
        # (removing the taskbar icon cleanly; right-click tray icon -> 彻底退出 FollowMe to exit).
        if (self._desktop_mode and not self._force_quit and not self._ending_session
                and not self._closing and not self._closed and not self._close_error):
            event.ignore()
            self.return_to_work(compact=True, hide_main=True)
            if not self._tray_hint_shown and self._floating is not None:
                self._tray_hint_shown = True
                self._floating.whisper_popup.show_hint(
                    "已收进右下角安静陪伴",
                    "任务栏图标已隐藏，随时点「提示」或「引导」继续；右键右下角托盘 F 图标可彻底退出。",
                    can_guide=False,
                    duration_ms=6500,
                )
            return
        self._stop_window_fade()
        self._l2_dismiss_timer.stop()
        self._l2_overlay_active = False
        self._clear_comparison()
        if hasattr(self, "universal_guide_page"):
            self.universal_guide_page.stop_spotlight()
        self.guide.stop()
        if self._closed or self._close_error:
            needs_app_quit = (
                (bool(self._force_quit or not self.isVisible()) and self.next_goal is None)
                or bool(self._desktop_mode and self._ending_session)
            )
            self._guardian_timer.stop()
            self._stop_guardian_overlay()
            if self._guardian_overlay is not None:
                self._guardian_overlay.deleteLater()
                self._guardian_overlay = None
            if getattr(self, "_tray", None) is not None:
                self._tray.hide()
                self._tray.deleteLater()
                self._tray = None
            if self._floating is not None:
                self._floating.dispose()
            self.guide.dispose()
            event.accept()
            self.deleteLater()
            if needs_app_quit:
                app_inst = QApplication.instance()
                if app_inst is not None:
                    QTimer.singleShot(0, app_inst.quit)
            return
        event.ignore()
        if self._closing:
            return
        self._closing = True
        self._refresh_buttons()
        self.status.setText("正在停止任务进程；不会关闭Excel工作簿。")
        def finished(future):
            try:
                future.result()
            except Exception:
                self.relay.result.emit("CLOSE", None, "CLEANUP_UNCONFIRMED")
            else:
                self.relay.result.emit("CLOSE", None, None)
        try:
            self.client.close().add_done_callback(finished)
        except Exception:
            self.relay.result.emit("CLOSE", None, "CLEANUP_UNCONFIRMED")


def run(root, reader_python, model_config=None, *, show_splash=True):
    set_windows_app_id("FollowMe.Desktop.Companion.1")
    app = QApplication([])
    app.setStyle("Fusion")
    app.setApplicationName("FollowMe")
    app.setWindowIcon(brand_app_icon("light"))
    goal = ""
    saved_geometry = None
    first_launch = True
    while True:
        window = TaskSetupWindow(LocalTaskClient(reader_python, root, model_config), root)
        window.enable_desktop_mode()
        if saved_geometry is not None:
            window.restoreGeometry(saved_geometry)
        if goal:
            window.fields["goal"].setText(goal)
        if first_launch and show_splash:
            from .brand_splash import FollowMeSplash
            splash = FollowMeSplash(theme=getattr(window, "_ui_theme", "light"), duration_ms=920)
            splash.finished.connect(window.show)
            splash.start()
        else:
            window.show()
        first_launch = False
        result = app.exec()
        saved_geometry = window.saveGeometry()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if window._close_error:
            return 2
        if not window._closed or window.next_goal is None:
            return result
        goal = window.next_goal
