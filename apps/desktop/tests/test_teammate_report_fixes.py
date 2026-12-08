"""Comprehensive regression tests for all 9 bugs surfaced by teammate's v2 end-to-end report."""
from __future__ import annotations

from concurrent.futures import Future
import ctypes
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from followme_local import universal_guide
from followme_local.service import LocalTaskService
from followme_ui.e18_ui import detect_home_intent
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.task_interaction import TaskChatDialog
from test_e19_follow_along import E19Client, finish, wait
from test_local_authority import FakeCells
from test_task_interaction_gui import completion, create as create_chat_fixture


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


class _UniversalFakeClient(E19Client):
    """Fake client supporting Universal Guide ops alongside full E19 Excel ops."""

    def __init__(self, service, workbook):
        super().__init__(service, workbook)
        self.recorded_ops: list[tuple[str, dict]] = []

    def request(self, op, params=None):
        self.recorded_ops.append((op, dict(params or {})))
        if op == "ASK_UNIVERSAL":
            f = Future()
            f.set_result({
                "source": "LOCAL_MATCH",
                "answer": f"已针对「{(params or {}).get('question', '')}」定位到设置入口。",
            })
            return f
        if op == "LOCATE_WINDOW_CONTROL":
            f = Future()
            f.set_result({
                "locatable": True,
                "name": (params or {}).get("name", ""),
                "target_visible": True,
                "native_hwnd": (params or {}).get("hwnd", 101),
                "geometry": {"left": 100, "top": 120, "right": 260, "bottom": 160},
            })
            return f
        return super().request(op, params)


# ---------------------------------------------------------------------------
# Bug 1 (P0): end_session() actually closes in desktop mode; ARCHIVE stops follow polling
# ---------------------------------------------------------------------------
def test_bug1_desktop_mode_end_session_closes_instead_of_hiding_and_archive_stops_polling(app, tmp_path):
    book = tmp_path / "lifecycle.xlsx"
    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    win = TaskSetupWindow(_UniversalFakeClient(svc, book), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        win._desktop_mode = True
        win._e19_follow = True
        svc.begin_intent(goal="核对销售表", workbook=str(book), sheet="Sheet1", observe=True, cloud=False)
        svc.read()
        win._state = svc.state()
        win._observation_cells = {"A1": dict(address="A1", cell_type="number", value=10, is_error=False)}
        win._refresh_buttons()
        assert win._observe_timer.isActive()

        # Clicking X in desktop mode hides to corner pill (does NOT close)
        win.close()
        QTest.qWait(220)
        assert not win._closed
        assert not win.isVisible()

        # Simulating ARCHIVE stops _e19_follow & _observe_timer immediately
        win._done("ARCHIVE", {"status": "pending_confirm", "record_id": "rec-1"}, None)
        wait(lambda: not win._busy)
        assert win._e19_follow is False
        assert not win._observe_timer.isActive()
        assert "后台自动读取已停止" in win.status.text()

        # end_session() MUST bypass hide-to-tray and truly close the window with next_goal=""
        win._e19_follow = True
        win._observe_timer.start()
        win.end_session(reuse_goal=False)
        assert win._e19_follow is False
        assert not win._observe_timer.isActive()
        wait(lambda: win._closed)
        assert win._closed is True
        assert win.next_goal == ""
    finally:
        if not win._closed:
            win.quit_application()
            wait(lambda: win._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------------------
# Bug 2 (P0): Corner pill 「引导」 never crashes; 「提示」/「引导」 never leak stale Universal Guide
# ---------------------------------------------------------------------------
def test_bug2_corner_pill_guide_and_hint_use_step_index_and_isolate_excel_from_stale_ug(app, tmp_path):
    book = tmp_path / "isolate.xlsx"
    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    client = _UniversalFakeClient(svc, book)
    win = TaskSetupWindow(client, tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        ug = win.universal_guide_page
        ug._selected_hwnd = 4242
        ug._selected_window = {"hwnd": 4242, "title": "main.py - Visual Studio Code"}
        ug._steps = [
            {"title": "打开设置", "instruction": "点击左下角齿轮图标", "target_control": "管理", "done_when": "菜单展开"},
            {"title": "选择主题", "instruction": "在列表中选择配色方案", "target_control": None, "done_when": "主题切换"},
        ]
        ug._step_index = 1
        ug._render_current_step()

        # Without active Excel task, corner hint reads _step_index=1 accurately
        title, body, can_guide = win.corner_hint_summary()
        assert "步骤 2/2" in title
        assert "选择主题" in body
        assert can_guide is False  # text-only step has no clickable control

        # Corner guide calls highlight_current_step cleanly without AttributeError
        win.show_floating(compact=True)
        res = win.corner_guide_action()
        assert res["guided"] is True
        assert res["reason_kind"] == "universal_guide"
        assert win._floating.whisper_popup.isVisible()
        assert "选择主题" in win._floating.whisper_popup.title_label.text()

        # Now start a real Excel task via BEGIN_INTENT -> stale VS Code steps must be cleared!
        win._done(
            "BEGIN_INTENT",
            svc.begin_intent(goal="核对季度表", workbook=str(book), sheet="Sheet1", observe=True, cloud=False),
            None,
        )
        assert ug._steps == []

        # Even if ug._steps were populated externally while Excel is ACTIVE (not guiding),
        # corner hint/guide must NEVER leak stale Universal Guide steps over the active Excel task!
        ug._steps = [{"title": "旧VSCode步骤", "instruction": "不要泄漏", "target_control": "管理"}]
        ug._step_index = 0
        ug._guiding = False
        hint_title, hint_body, _ = win.corner_hint_summary()
        assert "旧VSCode步骤" not in hint_title and "不要泄漏" not in hint_body
        guide_res = win.corner_guide_action()
        assert guide_res["reason_kind"] != "universal_guide"
    finally:
        finish(win)


# ---------------------------------------------------------------------------
# Bug 3 (P0): DPI awareness context (-4) wraps UIA CurrentBoundingRectangle reads
# ---------------------------------------------------------------------------
def test_bug3_universal_guide_enables_per_monitor_dpi_aware_before_uia_rect_reads(monkeypatch):
    events: list[str] = []

    class _FakeRect:
        left, top, right, bottom = 300, 150, 540, 210

    class _FakeElem:
        CurrentIsOffscreen = False
        CurrentControlType = 50000
        CurrentName = "名称框"
        CurrentNativeWindowHandle = 999

        @property
        def CurrentBoundingRectangle(self):
            events.append("read_rect")
            return _FakeRect()

    class _FakeFound:
        Length = 1

        def GetElement(self, idx):
            return _FakeElem()

    class _FakeRoot:
        def FindAll(self, scope, cond):
            return _FakeFound()

    class _FakeUia:
        def CreatePropertyCondition(self, pid, val):
            return (pid, val)

        def ElementFromHandle(self, hwnd):
            return _FakeRoot()

    fake_uia_mod = SimpleNamespace(UIA_NamePropertyId=30005, TreeScope_Descendants=4)

    class _FakeSetCtx:
        argtypes = None
        restype = None

        def __call__(self, ctx):
            val = ctx.value if isinstance(ctx, ctypes.c_void_p) else ctx
            events.append(f"dpi:{val}")
            return ctypes.c_void_p(777)

    class _FakeUser32:
        def __init__(self):
            self.SetThreadDpiAwarenessContext = _FakeSetCtx()

    fake_user32 = _FakeUser32()
    fake_win32gui = ModuleType("win32gui")
    fake_win32gui.IsWindow = lambda h: True
    fake_win32gui.IsIconic = lambda h: False
    fake_win32gui.GetAncestor = lambda h, f: h
    fake_win32gui.IsWindowVisible = lambda h: True
    fake_win32gui.WindowFromPoint = lambda pt: 999

    fake_win32process = ModuleType("win32process")
    fake_win32process.GetWindowThreadProcessId = lambda h: (1, 100)

    monkeypatch.setattr(universal_guide, "_get_uia", lambda: (fake_uia_mod, _FakeUia()))
    monkeypatch.setattr(universal_guide, "_same_pid_popup_hwnds", lambda h: [])
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **kw: fake_user32)
    monkeypatch.setitem(sys.modules, "win32gui", fake_win32gui)
    monkeypatch.setitem(sys.modules, "win32process", fake_win32process)

    result = universal_guide.locate_window_control(999, "名称框")
    assert result["locatable"] is True
    assert result["target_visible"] is True
    assert result["geometry"] == {"left": 300, "top": 150, "right": 540, "bottom": 210}
    # Critical invariant: DPI context -4 MUST be entered BEFORE CurrentBoundingRectangle is read,
    # and restored (777) AFTER WindowFromPoint finishes!
    assert events[0] == f"dpi:{ctypes.c_void_p(-4).value}"
    assert "read_rect" in events
    assert events.index("read_rect") > 0
    assert events[-1] == "dpi:777"


# ---------------------------------------------------------------------------
# Bug 4 (P0): needs_clarification=True displays inline reply bar and sends clarification
# ---------------------------------------------------------------------------
def test_bug4_needs_clarification_shows_inline_reply_box_and_sends_reply(app, tmp_path, monkeypatch):
    owner, _, service, fixture = create_chat_fixture(tmp_path)
    question = "这份数据周报需要展示哪些核心指标？"

    def sender(url, body, headers, timeout):
        payload = json.loads(json.loads(body)["messages"][1]["content"])
        if "history" in payload:
            ev_id = payload["observations"][0]["evidence_id"]
            return completion(dict(
                answer="好的，已按你的要求重点关注销售额合计与毛利率。",
                evidence_ids=[ev_id],
                needs_clarification=False,
                question="",
            ))
        return completion(dict(
            summary="请先明确展示指标",
            hint="补充周报关注字段",
            steps=[],
            needs_clarification=True,
            question=question,
        ))

    monkeypatch.setattr(fixture.model, "_sender", sender)
    try:
        assert not owner.e18_clarify_box.isVisible()
        owner.buttons["analyze"].click()
        wait(lambda: not owner._busy and owner._advice is not None)
        assert owner.e18_clarify_box.isVisible()
        assert question in owner.e18_next_detail.text()
        assert not owner.e18_clarify_send.isEnabled()

        owner.e18_clarify_input.setText("重点展示销售额合计与毛利率")
        assert owner.e18_clarify_send.isEnabled()
        owner.e18_clarify_send.click()
        wait(lambda: not owner._busy and len(owner._chat_messages) == 2)
        assert "补充澄清：重点展示销售额合计与毛利率" in owner._chat_messages[0]
        assert "销售额合计与毛利率" in owner._chat_messages[1]
        assert owner._chat is not None and owner._chat.isVisible()
        assert owner.e18_clarify_input.text() == ""
    finally:
        finish(owner)


# ---------------------------------------------------------------------------
# Bug 5 (P1): Universal Guide synced to Floating Drawer + prev/next/end + Q&A
# ---------------------------------------------------------------------------
def test_bug5_universal_guide_syncs_with_floating_drawer_controls_and_qa(app, tmp_path):
    book = tmp_path / "ug_sync.xlsx"
    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    client = _UniversalFakeClient(svc, book)
    win = TaskSetupWindow(client, tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        win.show_floating(compact=False)
        panel = win._floating
        assert not panel.ug_card.isVisible()

        ug = win.universal_guide_page
        ug._windows = [{"hwnd": 555, "title": "settings.json - Visual Studio Code", "category_label": "VS Code"}]
        ug._selected_window = ug._windows[0]
        ug._selected_hwnd = 555
        ug.observe_consent.setChecked(True)
        ug.goal_input.setPlainText("为 VS Code 更换代码配色主题")
        ug._on_done("PLAN_UNIVERSAL", {
            "source": "LOCAL_MATCH",
            "summary": "打开颜色主题选择器",
            "controls": [{"name": "管理", "control_type_zh": "按钮", "rect": [10, 800, 50, 840]}],
            "steps": [
                {"title": "打开管理菜单", "instruction": "点击左下角齿轮图标", "target_control": "管理", "done_when": "菜单出现"},
                {"title": "选择配色主题", "instruction": "按方向键预览并回车确认", "target_control": None, "done_when": "配色生效"},
            ],
        }, None)

        assert panel.ug_card.isVisible()
        assert panel.ug_step_badge.text() == "步骤 1/2"
        assert "打开管理菜单" in panel.ug_step_title.text()
        assert not panel.ug_prev_btn.isEnabled()
        assert panel.ug_next_btn.isEnabled()

        # Advance step directly from floating drawer
        panel.ug_next_btn.click()
        assert ug._step_index == 1
        assert panel.ug_step_badge.text() == "步骤 2/2"
        assert panel.ug_spotlight_btn.text() == "查看本步说明"

        # Ask a question directly from floating drawer composer -> routes to ASK_UNIVERSAL!
        panel.question.setText("快捷键是什么？")
        assert panel.send_question.isEnabled()
        panel.send_question.click()
        wait(lambda: not ug._busy and len(ug._qa_messages) == 2)
        assert any(op == "ASK_UNIVERSAL" for op, _ in client.recorded_ops)
        assert panel.messages_layout.count() == 2

        # End Universal Guide directly from floating drawer
        panel.ug_end_btn.click()
        assert ug._steps == []
        assert not panel.ug_card.isVisible()
        assert not ug.end_guide_btn.isEnabled()
    finally:
        finish(win)


# ---------------------------------------------------------------------------
# Bug 6 (P1): TaskChatDialog read-only transcript placeholder clearly points to bottom entry
# ---------------------------------------------------------------------------
def test_bug6_chat_dialog_transcript_placeholder_not_misleading(app, tmp_path):
    svc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    win = TaskSetupWindow(_UniversalFakeClient(svc, tmp_path / "c.xlsx"), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        dlg = TaskChatDialog(win)
        assert dlg.transcript.isReadOnly()
        ph = dlg.transcript.placeholderText()
        assert "下方输入框" in ph
        assert "在这里向 FollowMe 提问" not in ph
        dlg.close()
    finally:
        finish(win)


# ---------------------------------------------------------------------------
# Bug 7 (P1): PAUSE -> RESUME provides clear recovery guidance without silent auto-read
# ---------------------------------------------------------------------------
def test_bug7_resume_shows_clear_recovery_guidance_and_preserves_no_auto_read(app, tmp_path):
    from followme_local.tiered_router import SimulatedMaaSModel

    book = tmp_path / "pause_resume.xlsx"
    reader = FakeCells()
    svc = LocalTaskService(reader, evidence_root=tmp_path, model=SimulatedMaaSModel())
    win = TaskSetupWindow(_UniversalFakeClient(svc, book), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        svc.begin_intent(goal="核对合计", workbook=str(book), sheet="Sheet1", area="A1:A2", observe=True, cloud=True)
        win._state = svc.state()
        win._refresh_buttons()

        win.buttons["pause"].click()
        wait(lambda: not win._busy and win._state.get("state") == "PAUSED")
        win.buttons["resume"].click()
        wait(lambda: not win._busy and win._state.get("state") == "ACTIVE")

        assert "读取已授权数据" in win.status.text()
        assert "云传输" in win.status.text()
        assert "读取已授权范围" in win.chat_status()
        assert len(reader.calls) == 0  # safety invariant: RESUME never silently reads
    finally:
        finish(win)


# ---------------------------------------------------------------------------
# Bug 8 (P1): Floating drawer chat_status_label stays steady during background polls (zero bounce)
# ---------------------------------------------------------------------------
def test_bug8_floating_drawer_chat_status_stable_during_background_read(app, tmp_path):
    owner, _, _, _ = create_chat_fixture(tmp_path)
    try:
        panel = owner._floating
        panel.show()
        QTest.qWait(40)
        steady_text = panel.chat_status_label.text()
        steady_min_h = panel.chat_status_label.minimumHeight()
        assert steady_min_h >= 40
        assert steady_text

        # Simulate background observation poll toggling _background_read=True
        owner._background_read = True
        panel.refresh()
        assert panel.chat_status_label.text() == steady_text
        owner._background_read = False
        panel.refresh()
        assert panel.chat_status_label.text() == steady_text
    finally:
        finish(owner)


# ---------------------------------------------------------------------------
# Bug 9 (P1): Homepage intent router routes VS Code theme/style goals to Universal Guide
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("goal,expected", [
    ("我想为我的vscode更换一个代码呈现样式", "universal"),
    ("怎么在 VS Code 里更换深色主题和代码字体", "universal"),
    ("在 WPS 文字导出 PDF", "universal"),
    ("帮我找到 Chrome 浏览器清除缓存的设置入口", "universal"),
    ("审阅季度报告排版与缺漏", "document"),
    ("帮我审阅这份 Python 源代码是否有安全漏洞", "document"),
    ("核对销售合计与公式错误", "excel"),
    ("检查单元格内的数据是否有错误", "excel"),
])
def test_bug9_home_intent_routing_handles_vscode_style_and_keeps_core_routes(goal, expected):
    assert detect_home_intent(goal) == expected
