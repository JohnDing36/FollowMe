"""Multi-app & Document Studio pages for FollowMe (beyond spreadsheets).

Pure Qt presentation communicating exclusively with TaskSetupWindow.client over
the existing owned local authority pipe. Zero privileged/Win32/COM/file imports.
"""
from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QSizePolicy, QTabWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

from .design_system import (
    apply_widget_style, attach_smooth_tab_transition, icon as ds_icon, tokens,
)
from .qt_input import ImeSafeLineEdit


class _AsyncRelay(QObject):
    finished = Signal(str, object, object)


def _lbl(text="", *, name="", wrap=False, muted=False, chip=False, tone=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    if name:
        w.setObjectName(name)
    if muted:
        w.setObjectName("E18Muted")
    if chip:
        w.setProperty("chip", True)
        if tone:
            w.setProperty("tone", tone)
    return w


def _btn(text, *, role="soft", icon_name="", clicked=None, theme="light"):
    b = QPushButton(text)
    b.setProperty("role", role)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        b.setProperty("icon_name", icon_name)
        t = tokens(theme)
        color = t["primary_ink"] if role == "primary" else "#FFFFFF" if role == "accent" else t["ink_secondary"]
        b.setIcon(ds_icon(icon_name, color, 15))
        b.setIconSize(QSize(15, 15))
    if clicked is not None:
        b.clicked.connect(clicked)
    return b


def _card(name=""):
    frame = QFrame()
    frame.setProperty("card", True)
    if name:
        frame.setObjectName(name)
    return frame


def _source_tag(payload, model_label, local_label):
    source = (payload or {}).get("source")
    if source == "MODEL_SERVICE":
        return model_label
    if source == "OFFLINE_SIMULATION":
        return "离线模拟响应（非真实AI）"
    return local_label


class UniversalGuidePage(QWidget):
    """Guidy-style step-by-step live guidance for ANY authorized Windows app."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self._relay = _AsyncRelay(self)
        self._relay.finished.connect(self._on_done, Qt.ConnectionType.QueuedConnection)
        self._windows = []
        self._controls = []
        self._steps = []
        self._step_index = 0
        self._selected_hwnd = None
        self._selected_window = None
        self._qa_messages = []
        self._guiding = False
        self._busy = False
        self._locate_inflight = False

        self._track_timer = QTimer(self)
        self._track_timer.setInterval(450)
        self._track_timer.timeout.connect(self._locate_current_step)

        theme = getattr(owner, "_ui_theme", "light")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        # Header
        head = QHBoxLayout()
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        head_text.addWidget(_lbl("桌面应用通用指引", name="E18TaskTitle"))
        head_text.addWidget(_lbl(
            "适用于浏览器、Word、PowerPoint、VS Code、系统设置等任意桌面软件；仅识别所选窗口控件，不截屏不代点。",
            muted=True, wrap=True,
        ))
        head.addLayout(head_text, 1)
        self.mode_badge = _lbl("全场景 UIA 指引", chip=True, tone="ok")
        head.addWidget(self.mode_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # Card 1: Window picker & explicit consent
        picker_card = _card()
        p_layout = QVBoxLayout(picker_card)
        p_layout.setContentsMargins(14, 12, 14, 12)
        p_layout.setSpacing(8)

        p_head = QHBoxLayout()
        p_head.addWidget(_lbl("1. 选择要跟随的桌面窗口", name="E18CardTitle"))
        p_head.addStretch(1)
        self.refresh_btn = _btn("刷新窗口列表", role="ghost", icon_name="refresh",
                                clicked=self.refresh_windows, theme=theme)
        self.inspect_btn = _btn("识别窗口控件", role="soft", icon_name="window",
                                clicked=self.inspect_selected, theme=theme)
        p_head.addWidget(self.refresh_btn)
        p_head.addWidget(self.inspect_btn)
        p_layout.addLayout(p_head)

        self.window_list = QListWidget()
        self.window_list.setMinimumHeight(96)
        self.window_list.setMaximumHeight(132)
        self.window_list.currentRowChanged.connect(self._window_selected)
        p_layout.addWidget(self.window_list)

        self.observe_consent = QCheckBox("允许读取所选窗口的可见界面控件名称与位置（不截屏、不自动点击）")
        self.cloud_consent = QCheckBox("允许发送目标与控件名称至云端 AI 规划分步指引（可选）")
        self.observe_consent.toggled.connect(self._sync_buttons)
        p_layout.addWidget(self.observe_consent)
        p_layout.addWidget(self.cloud_consent)
        root.addWidget(picker_card)

        # Card 2: Goal input & quick examples
        goal_card = _card()
        g_layout = QVBoxLayout(goal_card)
        g_layout.setContentsMargins(14, 12, 14, 12)
        g_layout.setSpacing(8)
        g_layout.addWidget(_lbl("2. 描述你想在该应用中完成的操作", name="E18CardTitle"))
        self.goal_input = QPlainTextEdit()
        self.goal_input.setFixedHeight(64)
        self.goal_input.setPlaceholderText("例如：帮我找到导出 PDF 的入口 / 在 Word 中插入目录 / 打开应用设置切换深色主题…")
        self.goal_input.textChanged.connect(self._sync_buttons)
        g_layout.addWidget(self.goal_input)

        ex_row = QHBoxLayout()
        ex_row.setSpacing(6)
        for sample in ("找到导出 PDF 的按钮", "打开设置并调整外观", "查找插入与保存入口"):
            chip = _btn(sample, role="example", theme=theme,
                        clicked=lambda _=False, s=sample: self.goal_input.setPlainText(s))
            ex_row.addWidget(chip)
        ex_row.addStretch(1)
        self.plan_btn = _btn("生成分步指引", role="primary", icon_name="sparkles",
                             clicked=self.generate_plan, theme=theme)
        ex_row.addWidget(self.plan_btn)
        g_layout.addLayout(ex_row)
        root.addWidget(goal_card)

        # Card 3: Guidy Interactive Step Card + On-Screen Spotlight Trigger
        step_card = _card(name="E18FocusCard")
        s_layout = QVBoxLayout(step_card)
        s_layout.setContentsMargins(14, 12, 14, 12)
        s_layout.setSpacing(8)

        s_top = QHBoxLayout()
        self.step_badge = _lbl("等待生成指引", name="E18StepBadge")
        self.step_control_chip = _lbl("尚未绑定控件", chip=True, tone="muted")
        s_top.addWidget(self.step_badge)
        s_top.addWidget(self.step_control_chip)
        s_top.addStretch(1)
        s_layout.addLayout(s_top)

        self.step_title = _lbl("选择窗口并输入目标后，FollowMe 会拆解为逐步指引并直接在目标软件上标出位置。", name="E18CardTitle", wrap=True)
        self.step_detail = _lbl("你也可以只做本地控件匹配（不勾选云端 AI），直接定位按钮位置。", muted=True, wrap=True)
        s_layout.addWidget(self.step_title)
        s_layout.addWidget(self.step_detail)

        s_actions = QHBoxLayout()
        s_actions.setSpacing(6)
        self.prev_step_btn = _btn("上一步", role="ghost", clicked=lambda: self._move_step(-1), theme=theme)
        self.next_step_btn = _btn("下一步", role="soft", clicked=lambda: self._move_step(1), theme=theme)
        self.spotlight_btn = _btn("屏幕高亮本步", role="accent", icon_name="crosshair",
                                  clicked=self.start_spotlight, theme=theme)
        self.stop_spotlight_btn = _btn("停止高亮", role="ghost", clicked=self.stop_spotlight, theme=theme)
        self.end_guide_btn = _btn("结束指引", role="danger", clicked=self.clear_session, theme=theme)
        for b in (self.prev_step_btn, self.next_step_btn, self.spotlight_btn,
                  self.stop_spotlight_btn, self.end_guide_btn):
            b.setMinimumWidth(0)
            s_actions.addWidget(b)
        s_actions.addStretch(1)
        s_layout.addLayout(s_actions)
        root.addWidget(step_card)

        # Tabs: Step list / Observed Controls / Q&A
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(210)
        self.steps_view = QTextEdit()
        self.steps_view.setReadOnly(True)
        self.steps_view.setPlaceholderText("生成分步指引后，这里显示完整步骤清单。")

        self.controls_view = QTextEdit()
        self.controls_view.setReadOnly(True)
        self.controls_view.setPlaceholderText("点击「识别窗口控件」查看目标应用中的实时 UIA 交互控件。")

        qa_page = QWidget()
        qa_layout = QVBoxLayout(qa_page)
        qa_layout.setContentsMargins(6, 6, 6, 6)
        qa_layout.setSpacing(6)
        self.qa_transcript = QTextEdit()
        self.qa_transcript.setReadOnly(True)
        self.qa_transcript.setPlaceholderText("针对当前选定的桌面应用界面随时提问…")
        qa_layout.addWidget(self.qa_transcript, 1)
        qa_bar = QHBoxLayout()
        qa_bar.setSpacing(6)
        self.qa_input = ImeSafeLineEdit()
        self.qa_input.setPlaceholderText("例如：这个窗口里哪里可以导出文件？")
        self.qa_input.returnPressed.connect(self.ask_question)
        self.qa_send = _btn("发送", role="primary", clicked=self.ask_question, theme=theme)
        qa_bar.addWidget(self.qa_input, 1)
        qa_bar.addWidget(self.qa_send)
        qa_layout.addLayout(qa_bar)

        self.tabs.addTab(self.steps_view, "分步清单")
        self.tabs.addTab(self.controls_view, "已识别控件")
        self.tabs.addTab(qa_page, "随时问我")
        attach_smooth_tab_transition(self.tabs, duration=150, slide_px=4)
        root.addWidget(self.tabs, 1)

        self.status_line = _lbl("提示：点击「刷新窗口列表」发现当前打开的桌面应用。", muted=True, wrap=True)
        root.addWidget(self.status_line)

        apply_widget_style(self, theme)
        self._sync_buttons()

    def set_goal_hint(self, text):
        if text and not self.goal_input.toPlainText().strip():
            self.goal_input.setPlainText(text)

    def _call(self, op, params=None):
        self._busy = True
        self._sync_buttons()

        def completed(future):
            try:
                payload, err = future.result(), None
            except Exception as exc:
                payload, err = None, exc
            self._relay.finished.emit(op, payload, err)

        try:
            self.owner.client.request(op, params or {}).add_done_callback(completed)
        except Exception as exc:
            self._relay.finished.emit(op, None, exc)

    def refresh_windows(self):
        if self._busy:
            return
        self.status_line.setText("正在列出当前打开的桌面窗口（不读取窗口内部内容）…")
        self._call("LIST_WINDOWS", {})

    def _notify_owner(self):
        sig = getattr(self.owner, "presentation_changed", None)
        if sig is not None:
            try:
                sig.emit()
            except RuntimeError:
                pass

    def floating_state(self):
        step = self._current_step()
        win = self._selected_window if isinstance(self._selected_window, dict) else {}
        return dict(
            active=bool(self._steps),
            goal=self.goal_input.toPlainText().strip(),
            window_title=str(win.get("title") or ""),
            hwnd=self._selected_hwnd,
            has_consent=self.observe_consent.isChecked(),
            step_index=self._step_index,
            total_steps=len(self._steps),
            title=str((step or {}).get("title") or ""),
            instruction=str((step or {}).get("instruction") or ""),
            done_when=str((step or {}).get("done_when") or ""),
            target_control=(step or {}).get("target_control"),
            guiding=bool(self._guiding),
            busy=bool(self._busy),
            can_chat=bool(self._selected_hwnd and self.observe_consent.isChecked() and not self._busy),
            messages=tuple(self._qa_messages),
        )

    def clear_session(self, *, notify=True):
        self.stop_spotlight(notify=False)
        self._steps = []
        self._step_index = 0
        self._qa_messages.clear()
        self.steps_view.clear()
        self.step_title.setText("选择窗口并输入目标后，FollowMe 会拆解为逐步指引并直接在目标软件上标出位置。")
        self.step_detail.setText("你也可以只做本地控件匹配（不勾选云端 AI），直接定位按钮位置。")
        self._render_current_step()
        self.status_line.setText("当前桌面指引已结束。")
        if notify:
            self._notify_owner()

    def _window_selected(self, row):
        self.stop_spotlight(notify=False)
        if 0 <= row < len(self._windows):
            self._selected_window = self._windows[row]
            self._selected_hwnd = self._windows[row]["hwnd"]
        else:
            self._selected_window = None
            self._selected_hwnd = None
        self._sync_buttons()
        self._notify_owner()

    def inspect_selected(self):
        if self._busy or not self._selected_hwnd:
            return
        if not self.observe_consent.isChecked():
            self.status_line.setText("请先勾选「允许读取所选窗口的可见界面控件名称与位置」。")
            return
        self.status_line.setText("正在通过 Windows UI Automation 识别窗口控件…")
        self._call("INSPECT_WINDOW", {"hwnd": int(self._selected_hwnd)})

    def generate_plan(self):
        if self._busy or not self._selected_hwnd:
            return
        if not self.observe_consent.isChecked():
            self.status_line.setText("请先勾选控件读取许可后再生成分步指引。")
            return
        goal = self.goal_input.toPlainText().strip()
        if not goal:
            self.status_line.setText("请先输入操作目标。")
            return
        self.stop_spotlight()
        self.status_line.setText("正在识别当前窗口控件并规划分步指引…")
        self._call("PLAN_UNIVERSAL", {
            "hwnd": int(self._selected_hwnd),
            "goal": goal,
            "allow_cloud": self.cloud_consent.isChecked(),
        })

    def ask_question_text(self, text):
        if self._busy or not self._selected_hwnd:
            return False
        if not self.observe_consent.isChecked():
            self.status_line.setText("提问前请先勾选窗口控件读取许可。")
            return False
        q = str(text or "").strip()
        if not q or len(q) > 1200:
            return False
        self._qa_messages.append(f"你：{q}")
        self.qa_transcript.append(f"你：{q}\n")
        self.status_line.setText("正在结合当前窗口控件回答问题…")
        self._call("ASK_UNIVERSAL", {
            "hwnd": int(self._selected_hwnd),
            "goal": self.goal_input.toPlainText().strip(),
            "question": q,
            "allow_cloud": self.cloud_consent.isChecked(),
        })
        self._notify_owner()
        return True

    def ask_question(self):
        q = self.qa_input.text().strip()
        if not q:
            return
        if self.ask_question_text(q):
            self.qa_input.clear()

    @property
    def _step_idx(self):
        return self._step_index

    @_step_idx.setter
    def _step_idx(self, value):
        self._step_index = int(value)

    def highlight_current_step(self):
        self._render_current_step()
        self.start_spotlight()
        if getattr(self.owner, "_desktop_mode", False) and self.owner.isVisible():
            QTimer.singleShot(260, lambda: self.owner.return_to_work(compact=True))

    def _current_step(self):
        if 0 <= self._step_index < len(self._steps):
            return self._steps[self._step_index]
        return None

    def _move_step(self, delta):
        if not self._steps:
            return
        nxt = max(0, min(len(self._steps) - 1, self._step_index + delta))
        if nxt != self._step_index:
            self._step_index = nxt
            self._render_current_step()
            if self._guiding:
                self._locate_current_step()
            self._notify_owner()

    def start_spotlight(self):
        step = self._current_step()
        if not step:
            self.status_line.setText("尚未生成桌面指引步骤。")
            return
        if not step.get("target_control") or not self._selected_hwnd:
            self.stop_spotlight(notify=False)
            title = f"步骤 {self._step_index + 1}/{len(self._steps)} · {step.get('title', '文字说明')}"
            body = str(step.get("instruction") or "请按步骤说明操作。")
            if step.get("done_when"):
                body += f"\n完成标志：{step['done_when']}"
            self.status_line.setText("当前步骤为文字操作说明（无单独按钮控件），已展示步骤提示。")
            floating = getattr(self.owner, "_floating", None)
            if floating is not None and floating.isVisible():
                floating.whisper_popup.show_hint(title, body, can_guide=False, duration_ms=9000)
            self._notify_owner()
            return
        self._guiding = True
        self._track_timer.start()
        self.status_line.setText(f"已开启高亮定位「{step['target_control']}」，请切回目标窗口查看暖色引导框。")
        self._locate_current_step()
        self._sync_buttons()
        self._notify_owner()

    def stop_spotlight(self, *, notify=True):
        self._guiding = False
        self._locate_inflight = False
        self._track_timer.stop()
        if hasattr(self.owner, "guide") and self.owner.guide is not None:
            self.owner.guide.overlay.hide()
        self._sync_buttons()
        if notify:
            self._notify_owner()

    def _locate_current_step(self):
        if not self._guiding or self._locate_inflight or not self._selected_hwnd:
            return
        step = self._current_step()
        if not step or not step.get("target_control"):
            self.stop_spotlight()
            return
        self._locate_inflight = True

        def completed(future):
            try:
                payload, err = future.result(), None
            except Exception as exc:
                payload, err = None, exc
            self._relay.finished.emit("LOCATE_WINDOW_CONTROL", payload, err)

        try:
            self.owner.client.request(
                "LOCATE_WINDOW_CONTROL",
                {"hwnd": int(self._selected_hwnd), "name": step["target_control"]},
            ).add_done_callback(completed)
        except Exception as exc:
            self._relay.finished.emit("LOCATE_WINDOW_CONTROL", None, exc)

    def _render_current_step(self):
        step = self._current_step()
        if not step:
            self.step_badge.setText("等待生成指引")
            self.step_control_chip.setText("尚未绑定控件")
            self.step_control_chip.setProperty("tone", "muted")
            self._sync_buttons()
            return
        self.step_badge.setText(f"步骤 {self._step_index + 1} / {len(self._steps)}")
        ctrl = step.get("target_control")
        self.step_control_chip.setText(f"目标控件：{ctrl}" if ctrl else "文字步骤（无单独控件）")
        self.step_control_chip.setProperty("tone", "ok" if ctrl else "muted")
        self.step_control_chip.style().unpolish(self.step_control_chip)
        self.step_control_chip.style().polish(self.step_control_chip)
        self.step_title.setText(step.get("title", "下一步"))
        done_when = step.get("done_when", "")
        detail = step.get("instruction", "")
        if done_when:
            detail += f"\n完成标志：{done_when}"
        self.step_detail.setText(detail)
        self._sync_buttons()

    def _on_done(self, op, payload, error):
        if op == "LOCATE_WINDOW_CONTROL":
            self._locate_inflight = False
            if not self._guiding:
                return
            if error or not isinstance(payload, dict) or not payload.get("locatable"):
                self.owner.guide.overlay.hide()
                reason = str(error) if error else (payload or {}).get("reason", "未找到控件")
                self.status_line.setText(f"等待目标可见：{reason}")
                return
            if payload.get("target_visible") is False:
                self.owner.guide.overlay.hide()
                self.status_line.setText("请切回目标桌面窗口，控件高亮会自动显示。")
                return
            step = self._current_step()
            caption = f"步骤 {self._step_index + 1}/{len(self._steps)} · {payload.get('name', '')}"
            try:
                self.owner.guide.present_rect(payload["geometry"], caption, payload.get("native_hwnd"))
                self.status_line.setText(f"正在高亮「{payload.get('name')}」— 由你亲自点击，点击「停止高亮」可随时关闭。")
            except Exception as exc:
                self.owner.guide.overlay.hide()
                self.status_line.setText(f"无法绘制高亮：{exc}")
            return

        self._busy = False
        if error is not None:
            self.status_line.setText(f"操作未完成：{error}")
            self._sync_buttons()
            return

        if op == "LIST_WINDOWS":
            self._windows = list((payload or {}).get("windows") or [])
            self.window_list.clear()
            for item in self._windows:
                tag = item.get("category_label", "应用")
                state = " [已最小化]" if item.get("minimized") else ""
                self.window_list.addItem(QListWidgetItem(f"[{tag}]  {item.get('title', '')}{state}"))
            if self._windows:
                self.window_list.setCurrentRow(0)
                self.status_line.setText(f"已发现 {len(self._windows)} 个打开的桌面窗口，请选择一个并勾选读取许可。")
            else:
                self.status_line.setText("未检测到其他可见桌面窗口；请先打开目标应用后再刷新。")
        elif op == "INSPECT_WINDOW":
            self._controls = list((payload or {}).get("controls") or [])
            lines = [f"{i + 1:2d}. [{c['control_type_zh']}] {c['name']}" for i, c in enumerate(self._controls)]
            self.controls_view.setPlainText("\n".join(lines) or "未识别到可见标准控件。")
            self.tabs.setCurrentWidget(self.controls_view)
            self.status_line.setText((payload or {}).get("note", "控件识别完成。"))
        elif op == "PLAN_UNIVERSAL":
            self._controls = list((payload or {}).get("controls") or [])
            self._steps = list((payload or {}).get("steps") or [])
            self._step_index = 0
            source_tag = _source_tag(payload, "华为云 MaaS", "本地控件匹配")
            summary = (payload or {}).get("summary", "")
            lines = [f"来源：{source_tag}", summary, ""]
            for i, s in enumerate(self._steps, 1):
                ctrl = f"  [控件：{s['target_control']}]" if s.get("target_control") else ""
                lines.append(f"{i}. {s['title']}{ctrl}\n   {s['instruction']}\n   完成标志：{s['done_when']}")
            self.steps_view.setPlainText("\n\n".join(lines))
            ctrl_lines = [f"{i + 1:2d}. [{c['control_type_zh']}] {c['name']}" for i, c in enumerate(self._controls)]
            self.controls_view.setPlainText("\n".join(ctrl_lines) or "未识别到可见标准控件。")
            self.tabs.setCurrentWidget(self.steps_view)
            self._render_current_step()
            self.status_line.setText(f"已生成 {len(self._steps)} 步指引（{source_tag}）；点击「屏幕高亮本步」即可在目标软件上显示引导框。")
            self._notify_owner()
        elif op == "ASK_UNIVERSAL":
            source_tag = _source_tag(payload, "AI 回答", "本地回复")
            answer = (payload or {}).get("answer", "")
            self._qa_messages.append(f"FollowMe（{source_tag}）：\n{answer}")
            self._qa_messages = self._qa_messages[-6:]
            self.qa_transcript.append(f"FollowMe（{source_tag}）：\n{answer}\n")
            self.tabs.setCurrentIndex(2)
            self.status_line.setText("已收到回答。")
            self._notify_owner()
        self._sync_buttons()

    def _sync_buttons(self):
        has_win = self._selected_hwnd is not None
        consented = self.observe_consent.isChecked()
        has_goal = bool(self.goal_input.toPlainText().strip())
        step = self._current_step()
        self.refresh_btn.setEnabled(not self._busy)
        self.inspect_btn.setEnabled(not self._busy and has_win and consented)
        self.plan_btn.setEnabled(not self._busy and has_win and consented and has_goal)
        self.qa_send.setEnabled(not self._busy and has_win and consented)
        self.prev_step_btn.setEnabled(bool(self._steps) and self._step_index > 0)
        self.next_step_btn.setEnabled(bool(self._steps) and self._step_index + 1 < len(self._steps))
        has_ctrl = bool(step and step.get("target_control"))
        self.spotlight_btn.setText("屏幕高亮本步" if has_ctrl or not step else "查看本步说明")
        self.spotlight_btn.setEnabled(bool(step and (has_win if has_ctrl else True)))
        self.stop_spotlight_btn.setEnabled(self._guiding)
        self.end_guide_btn.setEnabled(bool(self._steps) or self._guiding)


class DocumentStudioPage(QWidget):
    """Read-only Word / PPT / CSV / JSON / Markdown / Code review studio."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self._relay = _AsyncRelay(self)
        self._relay.finished.connect(self._on_done, Qt.ConnectionType.QueuedConnection)
        self._file_path = ""
        self._doc = None
        self._busy = False

        theme = getattr(owner, "_ui_theme", "light")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        head = QHBoxLayout()
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        head_text.addWidget(_lbl("文档与代码工作台", name="E18TaskTitle"))
        head_text.addWidget(_lbl(
            "支持 Word (.docx)、PPT (.pptx)、Markdown、CSV/TSV、JSON 与源代码只读审阅，永不自动修改原文件。",
            muted=True, wrap=True,
        ))
        head.addLayout(head_text, 1)
        self.kind_badge = _lbl("多格式只读解析", chip=True, tone="muted")
        head.addWidget(self.kind_badge, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        # Card 1: File picker & consent
        file_card = _card()
        f_layout = QVBoxLayout(file_card)
        f_layout.setContentsMargins(14, 12, 14, 12)
        f_layout.setSpacing(8)
        f_head = QHBoxLayout()
        f_head.addWidget(_lbl("1. 选择本地文档或代码文件", name="E18CardTitle"))
        f_head.addStretch(1)
        self.pick_btn = _btn("选择文件…", role="ghost", icon_name="file_text",
                             clicked=self.pick_file, theme=theme)
        self.inspect_btn = _btn("本地结构巡检", role="soft", icon_name="check_circle",
                                clicked=self.inspect_file, theme=theme)
        f_head.addWidget(self.pick_btn)
        f_head.addWidget(self.inspect_btn)
        f_layout.addLayout(f_head)

        self.file_label = _lbl("尚未选择文件（支持 .docx / .pptx / .md / .csv / .json / .py / .js / .ts / .java / .c）",
                               muted=True, wrap=True)
        f_layout.addWidget(self.file_label)

        self.read_consent = QCheckBox("允许只读解析所选文件内容（不会改写原文件）")
        self.cloud_consent = QCheckBox("允许发送文档大纲与节选至云端 AI 获取修订建议（可选）")
        self.read_consent.toggled.connect(self._sync_buttons)
        f_layout.addWidget(self.read_consent)
        f_layout.addWidget(self.cloud_consent)
        root.addWidget(file_card)

        # Card 2: Review goal
        goal_card = _card()
        g_layout = QVBoxLayout(goal_card)
        g_layout.setContentsMargins(14, 12, 14, 12)
        g_layout.setSpacing(8)
        g_layout.addWidget(_lbl("2. 描述审阅或优化目标", name="E18CardTitle"))
        self.goal_input = QPlainTextEdit()
        self.goal_input.setFixedHeight(64)
        self.goal_input.setPlaceholderText("例如：检查实验报告的待补全占位符与结构完整性 / 精简 PPT 每页文字 / 审查 Python 代码潜在问题…")
        self.goal_input.textChanged.connect(self._sync_buttons)
        g_layout.addWidget(self.goal_input)

        ex_row = QHBoxLayout()
        ex_row.setSpacing(6)
        for sample in ("检查结构与待补全占位符", "梳理 PPT 逻辑与排版精简", "审查代码语法与潜在风险"):
            ex_row.addWidget(_btn(sample, role="example", theme=theme,
                                  clicked=lambda _=False, s=sample: self.goal_input.setPlainText(s)))
        ex_row.addStretch(1)
        self.review_btn = _btn("开始审阅", role="primary", icon_name="sparkles",
                               clicked=self.run_review, theme=theme)
        ex_row.addWidget(self.review_btn)
        g_layout.addLayout(ex_row)
        root.addWidget(goal_card)

        # Tabs: Findings / Outline & Preview / Revision Plan / Q&A
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(260)

        self.findings_view = QTextEdit()
        self.findings_view.setReadOnly(True)
        self.findings_view.setPlaceholderText("点击「本地结构巡检」或「开始审阅」查看本地自动发现的问题与结构提醒。")

        self.outline_view = QTextEdit()
        self.outline_view.setReadOnly(True)
        self.outline_view.setPlaceholderText("这里展示文档大纲、幻灯片目录、CSV 列头或代码符号表及正文节选。")

        self.plan_view = QTextEdit()
        self.plan_view.setReadOnly(True)
        self.plan_view.setPlaceholderText("点击「开始审阅」后，这里展示分步修改建议（附段落/页码/行号位置）。")

        qa_page = QWidget()
        qa_layout = QVBoxLayout(qa_page)
        qa_layout.setContentsMargins(6, 6, 6, 6)
        qa_layout.setSpacing(6)
        self.qa_transcript = QTextEdit()
        self.qa_transcript.setReadOnly(True)
        self.qa_transcript.setPlaceholderText("围绕当前已授权文档内容直接提问…")
        qa_layout.addWidget(self.qa_transcript, 1)
        qa_bar = QHBoxLayout()
        qa_bar.setSpacing(6)
        self.qa_input = ImeSafeLineEdit()
        self.qa_input.setPlaceholderText("例如：第 3 页 PPT 可以怎么精简？或这份代码有没有明显 bug？")
        self.qa_input.returnPressed.connect(self.ask_question)
        self.qa_send = _btn("发送", role="primary", clicked=self.ask_question, theme=theme)
        qa_bar.addWidget(self.qa_input, 1)
        qa_bar.addWidget(self.qa_send)
        qa_layout.addLayout(qa_bar)

        self.tabs.addTab(self.findings_view, "本地发现")
        self.tabs.addTab(self.outline_view, "大纲与预览")
        self.tabs.addTab(self.plan_view, "修订建议")
        self.tabs.addTab(qa_page, "随时问我")
        attach_smooth_tab_transition(self.tabs, duration=150, slide_px=4)
        root.addWidget(self.tabs, 1)

        self.status_line = _lbl("提示：支持零依赖本地解析 Word、PPT、Markdown、CSV、JSON 与源代码。", muted=True, wrap=True)
        root.addWidget(self.status_line)

        apply_widget_style(self, theme)
        self._sync_buttons()

    def set_goal_hint(self, text):
        if text and not self.goal_input.toPlainText().strip():
            self.goal_input.setPlainText(text)

    def _call(self, op, params):
        self._busy = True
        self._sync_buttons()

        def completed(future):
            try:
                payload, err = future.result(), None
            except Exception as exc:
                payload, err = None, exc
            self._relay.finished.emit(op, payload, err)

        try:
            self.owner.client.request(op, params).add_done_callback(completed)
        except Exception as exc:
            self._relay.finished.emit(op, None, exc)

    def pick_file(self):
        filt = (
            "所有支持的文件 (*.docx *.pptx *.md *.txt *.csv *.tsv *.json *.py *.js *.ts *.java *.c *.cpp *.html *.css);;"
            "Word / PPT (*.docx *.pptx);;数据文件 (*.csv *.tsv *.json);;代码与文档 (*.py *.js *.ts *.md *.txt)"
        )
        selected, _ = QFileDialog.getOpenFileName(self, "选择要只读审阅的文档或代码文件", "", filt)
        if selected:
            self._file_path = selected
            self.file_label.setText(selected)
            self.status_line.setText("已选定文件；勾选只读许可后即可开始巡检或审阅。")
            self._sync_buttons()

    def inspect_file(self):
        if self._busy or not self._file_path or not self.read_consent.isChecked():
            return
        self.status_line.setText("正在本地只读解析文档结构…")
        self._call("INSPECT_DOCUMENT", {"path": self._file_path})

    def run_review(self):
        if self._busy or not self._file_path or not self.read_consent.isChecked():
            return
        goal = self.goal_input.toPlainText().strip()
        if not goal:
            self.status_line.setText("请先填写审阅目标。")
            return
        self.status_line.setText("正在生成文档审阅与分步修订建议…")
        self._call("REVIEW_DOCUMENT", {
            "path": self._file_path,
            "goal": goal,
            "allow_cloud": self.cloud_consent.isChecked(),
        })

    def ask_question(self):
        if self._busy or not self._file_path or not self.read_consent.isChecked():
            return
        q = self.qa_input.text().strip()
        if not q:
            return
        self.qa_input.clear()
        self.qa_transcript.append(f"你：{q}\n")
        self.status_line.setText("正在结合文档内容回答问题…")
        self._call("ASK_DOCUMENT", {
            "path": self._file_path,
            "goal": self.goal_input.toPlainText().strip(),
            "question": q,
            "allow_cloud": self.cloud_consent.isChecked(),
        })

    def _render_doc(self, doc):
        self._doc = doc
        self.kind_badge.setText(f"{doc.get('kind_label', '文档')} · {doc.get('size_kb', 0)} KB")
        self.kind_badge.setProperty("tone", "ok")
        self.kind_badge.style().unpolish(self.kind_badge)
        self.kind_badge.style().polish(self.kind_badge)
        findings = doc.get("findings") or []
        if findings:
            sev_map = {"error": "错误", "warn": "提示", "info": "说明"}
            f_lines = [
                f"• [{sev_map.get(f['severity'], '提示')}] {f['location']} — {f['issue']}\n  {f['detail']}"
                for f in findings
            ]
            self.findings_view.setPlainText(f"文件：{doc['file_name']}（{doc['stats']}）\n\n" + "\n\n".join(f_lines))
        else:
            self.findings_view.setPlainText(f"文件：{doc['file_name']}（{doc['stats']}）\n\n本地结构巡检未发现明显格式错误或待补全占位符。")
        outline = doc.get("outline") or []
        outline_txt = "【结构大纲】\n" + ("\n".join(f"• {o}" for o in outline) if outline else "（无显式标题/符号大纲）")
        preview_txt = "\n\n【内容节选】\n" + (doc.get("preview") or "（无文本预览）")
        self.outline_view.setPlainText(outline_txt + preview_txt)

    def _on_done(self, op, payload, error):
        self._busy = False
        if error is not None:
            self.status_line.setText(f"操作未完成：{error}")
            self._sync_buttons()
            return
        if op == "INSPECT_DOCUMENT":
            self._render_doc(payload)
            self.tabs.setCurrentWidget(self.findings_view)
            self.status_line.setText(f"已完成本地巡检：{payload.get('stats', '')}")
        elif op == "REVIEW_DOCUMENT":
            doc = (payload or {}).get("document")
            if doc:
                self._render_doc(doc)
            source_tag = _source_tag(payload, "华为云 MaaS", "本地结构巡检")
            lines = [f"来源：{source_tag}", (payload or {}).get("summary", ""), ""]
            for i, step in enumerate((payload or {}).get("steps") or [], 1):
                lines.append(
                    f"{i}. [{step.get('location', '全文')}] {step.get('title', '建议')}\n"
                    f"   操作：{step.get('action', '')}\n"
                    f"   验证：{step.get('done_when', '')}"
                )
            self.plan_view.setPlainText("\n\n".join(lines))
            self.tabs.setCurrentWidget(self.plan_view)
            self.status_line.setText(f"审阅完成（{source_tag}）；未修改原文件。")
        elif op == "ASK_DOCUMENT":
            source_tag = _source_tag(payload, "AI 回答", "本地检索")
            self.qa_transcript.append(f"FollowMe（{source_tag}）：\n{(payload or {}).get('answer', '')}\n")
            self.tabs.setCurrentIndex(3)
            self.status_line.setText("已收到文档问答结果。")
        self._sync_buttons()

    def _sync_buttons(self):
        ready = bool(self._file_path) and self.read_consent.isChecked()
        has_goal = bool(self.goal_input.toPlainText().strip())
        self.pick_btn.setEnabled(not self._busy)
        self.inspect_btn.setEnabled(not self._busy and ready)
        self.review_btn.setEnabled(not self._busy and ready and has_goal)
        self.qa_send.setEnabled(not self._busy and ready)


def mount_studio_pages(window):
    """Attach Universal Desktop Guide, Document Studio, and Telemetry Dashboard seamlessly into e18 shell."""
    from .e18_ui import _apply_button_icon, _button, _divider, _label, _repolish, show_page
    from .telemetry_panel import TelemetryArchitecturePage

    theme = getattr(window, "_ui_theme", "light")
    universal_page = UniversalGuidePage(window)
    document_page = DocumentStudioPage(window)
    telemetry_page = TelemetryArchitecturePage(window)
    window.universal_guide_page = universal_page
    window.document_studio_page = document_page
    window.telemetry_page = telemetry_page

    window.e18_stack.addWidget(universal_page)  # index 4
    window.e18_stack.addWidget(document_page)   # index 5
    window.e18_stack.addWidget(telemetry_page)  # index 6
    window._e18_extra_pages = {
        "universal": universal_page,
        "document": document_page,
        "telemetry": telemetry_page,
    }

    if hasattr(window, "set_routing_mode"):
        telemetry_page.routing_mode_requested.connect(window.set_routing_mode)
    if hasattr(window, "refresh_telemetry"):
        telemetry_page.refresh_requested.connect(window.refresh_telemetry)
    if hasattr(window, "clear_habits"):
        telemetry_page.clear_habits_requested.connect(window.clear_habits)

    def open_studio(key):
        typed = window.fields["goal"].text().strip()
        if key == "universal":
            universal_page.set_goal_hint(typed)
            if not universal_page._windows:
                QTimer.singleShot(40, universal_page.refresh_windows)
        elif key == "document":
            document_page.set_goal_hint(typed)
        elif key == "telemetry":
            if hasattr(window, "refresh_telemetry"):
                QTimer.singleShot(40, window.refresh_telemetry)
        show_page(window, key)

    # All-Desktop-First sidebar layout:
    # 首页 -> 桌面指引 -> 表格核对 -> 文档审阅 -> 架构遥测
    universal_slot = getattr(window, "e18_universal_nav_box", None) or window.e18_studio_nav_box
    u_btn = _button("桌面指引", role="nav", icon_name="compass", theme=theme,
                    clicked=lambda _=False: open_studio("universal"))
    window.e18_nav["universal"] = u_btn
    universal_slot.addWidget(u_btn)

    nav_box = window.e18_studio_nav_box
    for key, text, icon_name in (
        ("document", "文档审阅", "file_text"),
        ("telemetry", "架构遥测", "shield"),
    ):
        btn = _button(text, role="nav", icon_name=icon_name, theme=theme,
                      clicked=lambda _=False, k=key: open_studio(k))
        window.e18_nav[key] = btn
        nav_box.addWidget(btn)

    # Keep mode_buttons handle mapped cleanly to sidebar destinations (zero duplicate Home widgets)
    window.e18_mode_buttons = {
        "universal": window.e18_nav["universal"],
        "excel": window.e18_nav["current"],
        "document": window.e18_nav["document"],
    }
