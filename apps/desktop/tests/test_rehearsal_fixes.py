"""Regression tests for real-machine MaaS & WPS rehearsal findings."""
from __future__ import annotations

import json
import sys
from types import ModuleType, SimpleNamespace
from uuid import uuid4

from PySide6.QtCore import QRect

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import ModelSettings
from followme_local.privacy_gateway import LocalPrivacyGateway
from followme_local.service import LocalTaskService
from followme_local.telemetry import TelemetryCollector
from followme_local.tiered_router import (
    ProtectedModelProxy,
    SimulatedMaaSModel,
    TieredMaaSRouter,
    _safe_preview,
)
from followme_ui.visual_guide import map_multiscreen_target
from tools import benchmark_perception
from tools.local_excel_connector import LocalExcelConnector, _infer_app_kind


def test_single_model_per_tier_reasoning_effort_and_max_tokens():
    sent_bodies: list[dict] = []

    def fake_sender(url, payload, headers, timeout):
        body = json.loads(payload.decode("utf-8"))
        sent_bodies.append(body)
        user_obj = json.loads(body["messages"][1]["content"])
        obs = user_obj["observations"]
        ev_id = obs[0]["evidence_id"]
        addr = obs[0]["address"]
        reply = {
            "summary": "已核对目标单元格",
            "hint": "检查对应数据",
            "steps": [
                {
                    "text": f"检查 {addr}",
                    "target_evidence_id": ev_id,
                    "target_kind": "cell",
                    "target_address": addr,
                    "done_when": "核对完成",
                }
            ],
            "needs_clarification": False,
            "question": "",
            "issues": [],
        }
        envelope = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(reply, ensure_ascii=False),
                    },
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
        }
        return json.dumps(envelope, ensure_ascii=False).encode("utf-8")

    settings = ModelSettings.from_mapping(
        {
            "MAAS_BASE_URL": "https://api.modelarts-maas.com/openai/v1",
            "MAAS_API_KEY": "sk-test-token",
            "MAAS_MODEL": "deepseek-v4.1-flash-1017",
            "MAAS_MODEL_FAST": "deepseek-v4.1-flash-1017",
            "MAAS_MODEL_VISION": "deepseek-v4.1-flash-1017",
            "MAAS_REASONING_EFFORT": "none",
            "MAAS_REASONING_EFFORT_FAST": "none",
            "MAAS_REASONING_EFFORT_STRONG": "default",
        }
    )
    inner = OpenAICompatibleModel(settings, sender=fake_sender)
    proxy = ProtectedModelProxy(inner, router=TieredMaaSRouter("auto"))

    simple_snap = (
        json.dumps(
            {
                "evidence_id": str(uuid4()),
                "address": "B2",
                "value": 120.0,
                "formula": None,
                "is_error": False,
            }
        ),
    )
    proxy.analyze(task_instruction="整理销售明细并给提示", authorized_snapshot_json=simple_snap)
    assert proxy.last_decision is not None
    assert proxy.last_decision.tier == "CLOUD_FAST"
    assert sent_bodies[-1]["max_tokens"] == 1024
    assert sent_bodies[-1]["reasoning_effort"] == "none"

    formula_snap = (
        json.dumps(
            {
                "evidence_id": str(uuid4()),
                "address": "B5",
                "value": 200.0,
                "formula": "=SUM(B2:B3)",
                "is_error": False,
            }
        ),
    )
    proxy.analyze(task_instruction="请做深度财务审计与核对", authorized_snapshot_json=formula_snap)
    assert proxy.last_decision is not None
    assert proxy.last_decision.tier == "CLOUD_STRONG"
    assert sent_bodies[-1]["max_tokens"] == 4096
    # "default" omits reasoning_effort so the strong tier uses native model reasoning
    assert "reasoning_effort" not in sent_bodies[-1]


def test_offline_simulation_keeps_routing_mode_and_never_truncates_privacy_tokens():
    # Exact pattern observed in Figure 4 where [PRIVACY:PHONE_1] crossed char 40
    raw_text = "目标：客户：[PRIVACY:NAME_1]（手机 [PRIVACY:PHONE_1]）的销售明细请帮我整理，并给出下一步建议。"
    preview = _safe_preview(raw_text, 40)
    assert "[PRIVACY:PHONE_1]" in preview
    assert not preview.endswith("[PRIVACY:PHONE")

    service = LocalTaskService(reader=SimpleNamespace())
    service.set_routing_mode("simulate_offline")
    assert service.telemetry_snapshot()["routing_mode"] == "simulate_offline"

    snap = (
        json.dumps(
            {
                "evidence_id": str(uuid4()),
                "address": "B5",
                "value": 200.0,
                "formula": "=SUM(B2:B3)",
                "is_error": False,
            }
        ),
    )
    res = service.model.analyze(
        task_instruction="目标：客户：张三（手机 13800138000）的销售明细请帮我整理，并给出下一步建议。",
        authorized_snapshot_json=snap,
    )
    # Placeholder must be cleanly restored with zero dangling [PRIVACY:* fragments
    assert "张三" in res["summary"]
    assert "13800138000" in res["summary"]
    assert "[PRIVACY:" not in res["summary"]
    # Routing mode in telemetry snapshot MUST remain simulate_offline after analyze
    assert service.telemetry_snapshot()["routing_mode"] == "simulate_offline"


def test_telemetry_record_l1_preserves_last_cloud_tier():
    tel = TelemetryCollector(routing_mode="auto")
    tel.record_cloud(
        op="analyze",
        tier="CLOUD_STRONG",
        model="deepseek-v4.1-flash-1017",
        latency_ms=1800.0,
        tokens_sent=900,
        tokens_baseline=1600,
        zero_leak=True,
    )
    tel.record_l1(14.5, op="excel_com_read", model="local-l1-com", preserve_last_cloud=True)
    snap = tel.snapshot()
    assert snap["l1_samples"] == 1
    assert snap["l1_avg_latency_ms"] == 14.5
    assert snap["last_tier"] == "CLOUD_STRONG"
    assert snap["last_model"] == "deepseek-v4.1-flash-1017"


def test_connector_detects_wps_even_when_followme_window_is_foreground(monkeypatch):
    calls: list[str] = []
    wps_app = SimpleNamespace(
        Name="WPS Spreadsheets",
        Path=r"C:\Users\Demo\AppData\Local\Kingsoft\WPS Office\office6",
        ActiveWorkbook=SimpleNamespace(FullName=r"D:\demo\sales.xlsx"),
    )

    fake_client = ModuleType("win32com.client")

    def fake_get_active(progid):
        calls.append(progid)
        if progid == "KET.Application":
            return wps_app
        raise RuntimeError("not active")

    fake_client.GetActiveObject = fake_get_active
    fake_win32com = ModuleType("win32com")
    fake_win32com.client = fake_client

    monkeypatch.setitem(sys.modules, "win32com", fake_win32com)
    monkeypatch.setitem(sys.modules, "win32com.client", fake_client)
    monkeypatch.setattr("tools.local_excel_connector._foreground_process_name", lambda: "python.exe")
    monkeypatch.setattr("tools.local_excel_connector._top_spreadsheet_process_name", lambda: "et.exe")

    conn = LocalExcelConnector()
    app, kind = conn._acquire_spreadsheet_app()
    assert app is wps_app
    assert kind == "wps_et"
    assert calls[0] == "KET.Application"
    assert _infer_app_kind(wps_app, "Excel.Application") == "wps_et"


def test_multiscreen_target_mapping_supports_extended_and_mixed_dpi_screens():
    # Primary screen 150% DPI
    r_primary = map_multiscreen_target([150, 300, 450, 360], QRect(0, 0, 1707, 1067), 1.5)
    assert r_primary == QRect(100, 200, 200, 40)

    # Extended right projector at x=2560 (native origin), 100% DPI
    r_right = map_multiscreen_target([2660, 120, 2960, 180], QRect(2560, 0, 1920, 1080), 1.0)
    assert r_right == QRect(2660, 120, 300, 60)

    # Extended left monitor at x=-1920, 100% DPI
    r_left = map_multiscreen_target([-1800, 100, -1500, 160], QRect(-1920, 0, 1920, 1080), 1.0)
    assert r_left == QRect(-1800, 100, 300, 60)


def test_benchmark_live_mode_uses_apples_to_apples_frame_bytes(monkeypatch):
    fake_png = b"\x89PNG\r\n\x1a\n" + (b"X" * 90000)

    def fake_watch(scan_timeout=0.15):
        return {
            "window": {"hwnd": 12345, "title": "demo.docx - WPS 文字", "process": "wps.exe"},
            "is_self": False,
            "is_desktop": False,
            "l1_latency_ms": 18.0,
        }

    def fake_capture(hwnd):
        return {
            "hwnd": hwnd,
            "title": "demo.docx - WPS 文字",
            "process": "wps.exe",
            "rect": [0, 0, 1280, 800],
            "width": 1280,
            "height": 800,
            "png_bytes": fake_png,
            "capture_method": "PrintWindow",
        }

    monkeypatch.setattr(benchmark_perception, "watch_foreground_desktop", fake_watch)
    monkeypatch.setattr(benchmark_perception, "capture_single_window_frame", fake_capture)

    report = benchmark_perception.run_benchmark(steps=20, l2_rate=0.05, synthetic=False)
    assert report["mode"] == "live_uia"
    # Apples-to-apples: 1 L2 frame out of 20 steps vs 20/20 baseline frames => 95.0% reduction
    assert report["bandwidth_reduction_pct"] >= 94.5
    assert report["token_savings_pct"] >= 94.5
    assert report["privacy_exposure_pct"] == 5.0


def test_all_desktop_home_navigation_and_smart_intent_routing(tmp_path):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from followme_ui.design_system import brand_app_icon, brand_ico_path, set_windows_app_id
    from followme_ui.e18_ui import detect_home_intent
    from followme_ui.local_setup import TaskSetupWindow
    from test_local_authority import FakeCells
    from test_local_setup_gui import FakeClient, wait

    assert brand_ico_path() is not None
    assert set_windows_app_id("FollowMe.Desktop.Companion.1") is True

    assert detect_home_intent("在 WPS 文字导出 PDF") == "universal"
    assert detect_home_intent("审阅季度报告排版与缺漏") == "document"
    assert detect_home_intent("核对销售合计与公式错误") == "excel"

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    assert not brand_app_icon("light").isNull()
    service = LocalTaskService(FakeCells())
    win = TaskSetupWindow(FakeClient(service), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        assert win.e18_nav["new"].text() == "首页"
        assert win.e18_nav["universal"].text() == "桌面指引"
        assert win.e18_nav["current"].text() == "表格核对"
        assert win.e18_nav["document"].text() == "文档审阅"
        assert win.e18_nav["telemetry"].text() == "架构遥测"
        # Specialized tools drawer starts collapsed for ultra-clean startup sidebar
        assert win.e18_tools_toggle.text() == "更多工具"
        assert not win.e18_tools_items.isVisible()
        assert not hasattr(win, "e18_quick_corner")
        assert not hasattr(win, "e18_scenario_cards")

        # 1. Universal app goal routes automatically to Desktop Guide
        win.fields["goal"].setText("在 WPS 文字导出 PDF")
        win.e18_create.click()
        assert win.e18_stack.currentWidget() is win.universal_guide_page
        assert "WPS" in win.universal_guide_page.goal_input.toPlainText()

        # 2. Document review goal routes automatically to Document Studio & expands tools drawer
        win.e18_nav["new"].click()
        win.fields["goal"].setText("审阅季度报告排版与缺漏")
        win.e18_create.click()
        assert win.e18_stack.currentWidget() is win.document_studio_page
        assert win.e18_tools_items.isVisible()
        assert "季度报告" in win.document_studio_page.goal_input.toPlainText()

        # 3. Spreadsheet goal routes to Step 1 workbook selection
        win.e18_nav["new"].click()
        win.fields["goal"].setText("核对销售合计与公式")
        win.e18_create.click()
        assert win.e18_stack.currentIndex() == 0
        assert win.e18_new_stack.currentIndex() == 1
    finally:
        win.close()
        wait(lambda: win._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_zero_input_work_mode_close_to_background_and_auto_suggestions(tmp_path):
    from concurrent.futures import Future
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    from followme_ui.local_setup import TaskSetupWindow
    from test_local_authority import FakeCells
    from test_local_setup_gui import FakeClient, wait

    class WatchFakeClient(FakeClient):
        def __init__(self, service):
            super().__init__(service)
            self.ops: list[tuple[str, dict]] = []

        def request(self, op, params=None):
            self.ops.append((op, dict(params or {})))
            if op == "WATCH_FOREGROUND":
                f = Future()
                f.set_result({
                    "is_self": False,
                    "is_desktop": False,
                    "idle_seconds": 1.0,
                    "window": {
                        "hwnd": 77889,
                        "title": "季度总结.docx - WPS 文字",
                        "process": "wps.exe",
                        "category": "word",
                        "category_label": "WPS 办公",
                    },
                    "quick_controls": [
                        {"name": "文件", "control_type": "TabItem"},
                        {"name": "开始", "control_type": "TabItem"},
                        {"name": "输出为PDF", "control_type": "Button"},
                    ],
                    "error_signal": None,
                    "l1_latency_ms": 14.2,
                })
                return f
            if op == "PLAN_UNIVERSAL":
                f = Future()
                f.set_result({
                    "summary": "已定位导出入口",
                    "steps": [
                        {
                            "title": "导出为 PDF",
                            "instruction": "点击工具栏中的输出为PDF按钮",
                            "target_control": "输出为PDF",
                            "rect": [120, 80, 220, 112],
                            "done_when": "弹出导出对话框",
                        }
                    ],
                })
                return f
            return super().request(op, params)

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    service = LocalTaskService(FakeCells())
    client = WatchFakeClient(service)
    win = TaskSetupWindow(client, tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        # No 「清空」 button on composer; 「直接开始工作」 is present
        composer_btns = [b.text() for b in win.e18_composer.findChildren(QPushButton)]
        assert "清空" not in composer_btns
        assert win.e18_direct_start.text() == "直接开始工作"

        # Enable desktop mode (close hides main window to background, no taskbar clutter)
        win._desktop_mode = True
        win.close()
        QTest.qWait(230)
        assert not win._closed
        assert not win.isVisible()
        assert win._floating is not None and win._floating.isVisible()
        assert win._floating._folded is True

        # Restore main window, then launch zero-input autonomous mode via 「直接开始工作」
        win._restore_from_background()
        QTest.qWait(220)
        assert win.isVisible()
        win.e18_direct_start.click()
        wait(lambda: win._guardian.last_window is not None)
        QTest.qWait(230)
        assert win._zero_input_mode is True
        assert not win.isVisible()
        assert win._floating.isVisible()

        # Zero-input Hint shows recognized foreground app & real visible controls
        title, body, can_guide = win.corner_hint_summary()
        assert "WPS" in title and "输出为PDF" in body and can_guide is True

        # Zero-input Guide populates 1-click contextual suggestions & triggers PLAN_UNIVERSAL
        guide_res = win.corner_guide_action()
        assert guide_res["guided"] is False
        assert guide_res["reason_kind"] == "fg_window"
        suggestions = guide_res.get("suggestions") or []
        assert any(k == "auto_guide:导出为PDF" for _, k in suggestions)

        msg = win.corner_quick_action("auto_guide:导出为PDF", "")
        assert "导出为PDF" in msg
        wait(lambda: any(op == "PLAN_UNIVERSAL" for op, _ in client.ops))
        assert not win.isVisible()

        # Smooth fold/unfold animation works cleanly
        win._floating.set_folded(False, animate=True)
        QTest.qWait(260)
        assert win._floating._folded is False
        win._floating.set_folded(True, animate=True)
        QTest.qWait(260)
        assert win._floating._folded is True
    finally:
        win.quit_application()
        wait(lambda: win._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
