"""UI tests for Milestone M4: TelemetryArchitecturePage, Clarify L2 opt-in,
breathing halo, chain/habit drawer, SIMULATED_OFFLINE UI, and UniversalGuidePage alignment.
"""
from concurrent.futures import Future

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.e18_ui import toggle_theme
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.visual_guide import CellOverlay, VisualGuide
from test_local_authority import FakeCells, fields
from test_local_setup_gui import FakeClient, wait
from test_model_analysis import service_with_model


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _finish(window):
    window.close()
    wait(lambda: window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


class M4FakeClient(FakeClient):
    """FakeClient extended with M3/M4 async ops for isolated UI verification."""

    def __init__(self, service):
        super().__init__(service)
        self.calls = []
        self.mode = "auto"
        self.chain = None
        self.habits = [
            {
                "pattern_id": "hab-1",
                "app_category": "excel",
                "trigger_kind": "sum_range",
                "prevention_tip": "核对 SUM 公式是否遗漏新增行",
            }
        ]
        self.telemetry_snapshot = {
            "requests_total": 3,
            "tier_counts": {"EDGE_LOCAL": 1, "CLOUD_FAST": 1, "CLOUD_STRONG": 1, "CLOUD_VISION_L2": 0},
            "last_tier": "CLOUD_FAST",
            "last_model": "maas-fast-sim",
            "last_latency_ms": 18.5,
            "avg_latency_ms": 22.0,
            "l1_samples": 4,
            "l1_avg_latency_ms": 12.0,
            "l2_samples": 0,
            "l2_avg_latency_ms": 0.0,
            "tokens_sent": 580,
            "tokens_baseline": 1000,
            "tokens_saved": 420,
            "token_savings_pct": 42.0,
            "masking_counts": {
                "NAME": 2,
                "PHONE": 1,
                "ID_CARD": 0,
                "BANK_CARD": 0,
                "AMOUNT": 2,
                "total": 5,
                "restored": 4,
            },
            "privacy_zero_leak_verified": True,
            "routing_mode": "auto",
            "recent_events": [
                {
                    "at": "2026-12-05T05:30:00+00:00",
                    "op": "ANALYZE",
                    "tier": "CLOUD_FAST",
                    "model": "maas-fast-sim",
                    "latency_ms": 18.5,
                    "tokens_sent": 580,
                    "tokens_saved": 420,
                    "masked_count": 5,
                    "status": "ok",
                }
            ],
        }
        self.vision_error = None
        self.vision_payload = None
        self.located_controls = []

    def request(self, op, params=None):
        self.calls.append((op, dict(params or {})))
        future = Future()
        try:
            if op == "TELEMETRY":
                snap = dict(self.telemetry_snapshot)
                snap["routing_mode"] = self.mode
                future.set_result(snap)
                return future
            if op == "SET_ROUTING_MODE":
                self.mode = str((params or {}).get("mode") or "auto")
                status = "SIMULATED_OFFLINE" if self.mode == "simulate_offline" else "CONNECTED"
                future.set_result({
                    "mode": self.mode,
                    "model_status": {"state": status, "verified_call": False, "model": "maas-sim"},
                })
                return future
            if op == "VISION_LOCATE_L2":
                if self.vision_error is not None:
                    raise self.vision_error
                if self.vision_payload is not None:
                    future.set_result(dict(self.vision_payload))
                    return future
                ratio = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0
                future.set_result({
                    "locatable": True,
                    "source": "OFFLINE_SIMULATION",
                    "analysis_source": "OFFLINE_SIMULATION",
                    "label": "导出为 PDF",
                    "confidence": 0.91,
                    "reason": "离线模拟定位到菜单按钮",
                    "native_hwnd": 4242,
                    "geometry": {
                        "visible": True,
                        "left": int(140 * ratio),
                        "top": int(120 * ratio),
                        "right": int(280 * ratio),
                        "bottom": int(160 * ratio),
                    },
                    "bbox_norm": [140, 120, 280, 160],
                    "window": {"hwnd": 4242, "title": "演示窗口"},
                    "l2_latency_ms": 45.0,
                    "bytes_sent": 1024,
                    "frame_width": 1280,
                    "frame_height": 720,
                    "capture_method": "PrintWindow",
                })
                return future
            if op == "CHAIN_CREATE":
                self.chain = {
                    "chain_id": "chain-1",
                    "title": "Excel→Word→浏览器流",
                    "current_index": 0,
                    "status": "active",
                    "steps": [
                        {"step_id": "s1", "order": 1, "app_category": "excel", "app_label": "Excel / WPS 表格",
                         "goal": "核对数据", "handoff_note": "先完成表格数据汇总", "status": "active"},
                        {"step_id": "s2", "order": 2, "app_category": "word", "app_label": "Word / WPS 文字",
                         "goal": "写入报告", "handoff_note": "请把汇总结果贴入报告", "status": "pending"},
                        {"step_id": "s3", "order": 3, "app_category": "browser", "app_label": "浏览器",
                         "goal": "上传提交", "handoff_note": "切回浏览器上传最终文档", "status": "pending"},
                    ],
                }
                future.set_result({"chain": dict(self.chain)})
                return future
            if op == "CHAIN_STATUS":
                future.set_result({"chain": self.chain})
                return future
            if op in ("CHAIN_ADVANCE", "CHAIN_SKIP"):
                if self.chain is not None:
                    nxt = min(len(self.chain["steps"]), self.chain["current_index"] + 1)
                    self.chain["current_index"] = nxt
                    if nxt >= len(self.chain["steps"]):
                        self.chain["status"] = "completed"
                future.set_result({"chain": self.chain})
                return future
            if op == "CHAIN_RESET":
                self.chain = None
                future.set_result({"chain": None})
                return future
            if op == "HABIT_RECALL":
                cat = (params or {}).get("app_category")
                items = [h for h in self.habits if not cat or h.get("app_category") == cat]
                future.set_result({"habits": items})
                return future
            if op == "HABIT_DISMISS":
                pid = (params or {}).get("pattern_id")
                self.habits = [h for h in self.habits if h.get("pattern_id") != pid]
                future.set_result({"dismissed": True})
                return future
            if op == "HABIT_CLEAR":
                self.habits = []
                future.set_result({"cleared": True})
                return future
            if op == "PLAN_UNIVERSAL":
                future.set_result({
                    "source": "LOCAL",
                    "summary": "在演示窗口中找到导出入口",
                    "window": {"hwnd": 777, "title": "WPS 文字", "category": "word", "category_label": "WPS 办公"},
                    "controls": [{"name": "输出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [100, 100, 220, 140]}],
                    "steps": [{"title": "点击「输出为PDF」", "instruction": "在工具栏点击输出为PDF。", "target_control": "输出为PDF", "done_when": "弹出保存对话框"}],
                })
                return future
            if op == "LOCATE_WINDOW_CONTROL":
                self.located_controls.append(dict(params or {}))
                ratio = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0
                future.set_result({
                    "locatable": True,
                    "target_visible": True,
                    "name": (params or {}).get("name", ""),
                    "native_hwnd": 777,
                    "geometry": {"left": int(100 * ratio), "top": int(100 * ratio),
                                 "right": int(220 * ratio), "bottom": int(140 * ratio)},
                })
                return future
        except Exception as exc:
            future.set_exception(exc)
            return future
        return super().request(op, params)


def test_telemetry_page_navigation_kpis_routing_and_theme(app, tmp_path):
    service = LocalTaskService(FakeCells())
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert "telemetry" in window.e18_nav
        assert window.e18_nav["telemetry"].text() == "架构遥测"

        window.e18_nav["telemetry"].click()
        wait(lambda: window._telemetry_snapshot.get("requests_total") == 3)
        page = window.telemetry_page
        assert window.e18_stack.currentWidget() is page
        assert "12.0ms" in page.kpi_latency_val.text()
        assert "42.0%" in page.kpi_tokens_val.text()
        assert "脱敏 5 项" in page.kpi_mask_val.text()
        assert "零泄露" in page.kpi_leak_val.text()
        assert page.audit_table.rowCount() == 1
        assert page.audit_table.item(0, 1).text() == "ANALYZE"

        # Paint ArchitectureFlowCanvas cleanly in both light and dark themes
        page.flow_canvas.repaint()
        toggle_theme(window)
        page.flow_canvas.repaint()
        assert page._theme == "dark"
        toggle_theme(window)
        assert page._theme == "light"

        # Switch routing mode -> dispatches SET_ROUTING_MODE -> updates model_status chip
        idx = page.routing_combo.findData("simulate_offline")
        assert idx >= 0
        page.routing_combo.setCurrentIndex(idx)
        wait(lambda: window._state.get("model_status") == "SIMULATED_OFFLINE")
        assert window.e18_chip_model.text() == "模型：离线模拟"

        # Clear habits button dispatches HABIT_CLEAR
        page.clear_habits_btn.click()
        wait(lambda: any(op == "HABIT_CLEAR" for op, _ in client.calls))
        assert client.habits == []
    finally:
        _finish(window)


def test_clarify_popover_vision_scan_button_visible_and_not_clipped(app, tmp_path):
    service = LocalTaskService(FakeCells())
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.return_to_work()
        QTest.qWait(40)
        panel = window._floating
        assert panel is not None
        panel.pill_guide_btn.click()
        QTest.qWait(40)
        pop = panel.clarify_popup
        assert pop.isVisible()
        assert pop.width() == 326
        btn = pop.vision_scan_btn
        assert btn.isVisible() and btn.text() == "单次视觉扫描定位"
        assert btn.width() > 200 and btn.height() >= 24

        # Ensure zero clipping inside surface and zero overlap with chips_row / input
        btn_rect = QRect(btn.mapTo(pop.surface, QPoint(0, 0)), btn.size())
        assert pop.surface.rect().contains(btn_rect), (btn_rect, pop.surface.rect())
        for chip in pop._chip_buttons:
            chip_rect = QRect(chip.mapTo(pop.surface, QPoint(0, 0)), chip.size())
            assert not chip_rect.intersects(btn_rect)
        input_rect = QRect(pop.input.mapTo(pop.surface, QPoint(0, 0)), pop.input.size())
        assert not input_rect.intersects(btn_rect)

        # Trigger L2 scan with no tracked fg_window (hwnd=0) -> async VISION_LOCATE_L2 + breathing halo
        pop.input.setText("导出 PDF")
        btn.click()
        wait(lambda: any(op == "VISION_LOCATE_L2" for op, _ in client.calls))
        l2_calls = [p for op, p in client.calls if op == "VISION_LOCATE_L2"]
        assert l2_calls[-1]["hwnd"] == 0
        assert l2_calls[-1]["confirmed"] is True
        assert l2_calls[-1]["goal"] == "导出 PDF"
        wait(lambda: window.guide.overlay.isVisible())
        assert window.guide.overlay._breathing is True
        assert window.guide.overlay._pulse.loopCount() == -1
        assert window.buttons["end_guidance"].isEnabled()
        assert "离线模拟响应（非真实AI）" in window.status.text()

        # Stop via 结束指导
        window._end_guidance()
        assert not window.guide.overlay.isVisible()
        assert window._l2_overlay_active is False
    finally:
        _finish(window)


def test_l2_error_never_clears_state_or_table(app, tmp_path):
    service = LocalTaskService(FakeCells())
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        window.show_floating(compact=True)
        client.vision_error = ValueError("请先切回目标桌面窗口，再点击「单次视觉扫描定位」")
        window.corner_quick_action("vision_scan_l2", "导出")
        wait(lambda: window._floating.whisper_popup.isVisible())
        assert window._state.get("state") == "ACTIVE"
        assert window.table.rowCount() == 4
        assert "单次视觉扫描定位" in window._floating.whisper_popup.body_label.text()
    finally:
        _finish(window)


def test_visual_guide_breathing_vs_default_single_pulse(app):
    overlay = CellOverlay()
    screen = QGuiApplication.primaryScreen().geometry()
    try:
        overlay.present(QRect(120, 120, 140, 40), "默认单次脉冲", screen)
        assert overlay._breathing is False
        assert overlay._pulse.loopCount() == 1
        overlay.present(QRect(120, 120, 140, 40), "L2 呼吸光环", screen, breathing=True)
        assert overlay._breathing is True
        assert overlay._pulse.loopCount() == -1
    finally:
        overlay.close()
        overlay.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    class DummyClient:
        def request(self, op, params=None):
            return Future()

    guide = VisualGuide(DummyClient())
    ratio = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0
    try:
        guide.present_rect(
            {"left": int(100 * ratio), "top": int(100 * ratio), "right": int(240 * ratio), "bottom": int(140 * ratio)},
            "L2 视觉定位 · 导出",
            breathing=True,
        )
        assert guide.overlay.isVisible()
        assert guide.overlay._breathing is True
        assert guide.overlay._pulse.loopCount() == -1
    finally:
        guide.dispose()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_floating_drawer_telemetry_minibar_chain_and_habits(app, tmp_path):
    service = LocalTaskService(FakeCells())
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.show_floating(compact=False)
        panel = window._floating
        assert panel.telemetry_bar.text() == "脱敏 0 项 · 省 0% Token · L1 —"

        window.refresh_telemetry()
        wait(lambda: "脱敏 5 项" in panel.telemetry_bar.text())
        assert "省 42% Token" in panel.telemetry_bar.text()
        assert "L1 12ms" in panel.telemetry_bar.text()

        # Recall habits -> shows habit banner, dismiss hides it
        window.recall_habits("excel")
        wait(lambda: panel.habit_banner.isVisible())
        assert "核对 SUM 公式" in panel.habit_label.text()
        panel.habit_dismiss_btn.click()
        wait(lambda: not panel.habit_banner.isVisible())

        # Start chain -> advance -> watch_foreground handoff -> skip -> reset
        panel.chain_start_btn.click()
        wait(lambda: window._active_chain is not None)
        assert "步骤 1/3" in panel.chain_status_label.text()
        assert panel.chain_advance_btn.isEnabled()

        # Simulate foreground switch to WPS Writer matching step 2 -> WhisperHintBubble cue (deduped)
        window.save_guardian_settings(True, 30)
        window._guardian_timer.stop()
        wps_win = {"hwnd": 808, "title": "报告.docx - WPS 文字", "process": "wps.exe", "category": "word", "category_label": "WPS 办公"}
        window._on_guardian_snapshot({"is_self": False, "is_desktop": False, "idle_seconds": 0.5, "window": wps_win, "error_signal": None, "quick_controls": []})
        QTest.qWait(40)
        assert panel.whisper_popup.isVisible()
        assert "跨应用接力" in panel.whisper_popup.title_label.text()
        panel.whisper_popup._on_dismiss()
        # Same snapshot does not re-pop immediately
        window._on_guardian_snapshot({"is_self": False, "is_desktop": False, "idle_seconds": 0.5, "window": wps_win, "error_signal": None, "quick_controls": []})
        QTest.qWait(20)
        assert not panel.whisper_popup.isVisible()

        panel.chain_advance_btn.click()
        wait(lambda: "步骤 2/3" in panel.chain_status_label.text())
        panel.chain_skip_btn.click()
        wait(lambda: "步骤 3/3" in panel.chain_status_label.text())
        panel.chain_reset_btn.click()
        wait(lambda: window._active_chain is None)
        assert panel.chain_start_btn.isVisible()
    finally:
        _finish(window)


def test_simulated_offline_status_and_responses(app, tmp_path):
    service, fixture = service_with_model(tmp_path)
    service.set_cloud(True)

    class SimOfflineClient(M4FakeClient):
        def request(self, op, params=None):
            if op == "STATE":
                f = Future()
                st = dict(self.service.state())
                st["model_status"] = "SIMULATED_OFFLINE"
                f.set_result(st)
                return f
            if op == "ANALYZE":
                f = Future()
                res = dict(self.service.analyze(**(params or {})))
                res["model_status"] = "SIMULATED_OFFLINE"
                res["analysis_source"] = "OFFLINE_SIMULATION"
                f.set_result(res)
                return f
            if op == "CHAT":
                f = Future()
                res = dict(self.service.ask(**(params or {})))
                res["model_status"] = "SIMULATED_OFFLINE"
                res["analysis_source"] = "OFFLINE_SIMULATION"
                f.set_result(res)
                return f
            return super().request(op, params)

    client = SimOfflineClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert window.e18_chip_model.text() == "模型：离线模拟"
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        assert window._can_analyze() is True
        window.buttons["analyze"].click()
        wait(lambda: window._advice is not None and not window._busy)
        assert "离线模拟响应（非真实AI）" in window.ai_panel.toPlainText()
        window._show_hint()
        assert "离线模拟响应（非真实AI）" in window.ai_panel.toPlainText()
        assert "离线模拟" in window.floating_view()["permissions"]

        assert window.submit_question("合计应该怎么算？") is True
        wait(lambda: len(window._chat_messages) >= 2 and not window._busy)
        assert "离线模拟响应（非真实AI）" in window._chat_messages[-1]

        window._start_guidance_impl(excel_in_front=True)
        wait(lambda: window._guidance.active)
        assert "离线模拟响应（非真实AI）" in window.e19_quiet.text()
        window._end_guidance()
    finally:
        _finish(window)


def test_universal_guide_corner_plan_spotlight_alignment(app, tmp_path):
    service = LocalTaskService(FakeCells())
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window._guardian.last_window = {
            "hwnd": 777,
            "title": "WPS 文字",
            "process": "wps.exe",
            "category": "word",
            "category_label": "WPS 办公",
        }
        msg = window.corner_quick_action("submit_text", "输出为PDF")
        assert "WPS 办公" in msg
        wait(lambda: len(window.universal_guide_page._steps) == 1)
        ug = window.universal_guide_page
        assert ug._step_index == 0 and ug._step_idx == 0
        assert ug._selected_hwnd == 777
        res = window.corner_guide_action()
        assert res["guided"] is True and res["reason_kind"] == "universal_guide"
        wait(lambda: len(client.located_controls) >= 1)
        assert client.located_controls[0] == {"hwnd": 777, "name": "输出为PDF"}
    finally:
        _finish(window)


def test_studio_pages_offline_simulation_source_labels(app, tmp_path):
    service = LocalTaskService(FakeCells())
    client = M4FakeClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        ug = window.universal_guide_page
        ug._on_done(
            "PLAN_UNIVERSAL",
            {
                "source": "OFFLINE_SIMULATION",
                "summary": "模拟规划摘要",
                "controls": [],
                "steps": [{"title": "步骤一", "instruction": "点击导出", "done_when": "弹窗出现"}],
            },
            None,
        )
        assert "离线模拟响应（非真实AI）" in ug.steps_view.toPlainText()
        assert "离线模拟响应（非真实AI）" in ug.status_line.text()

        ug._on_done(
            "ASK_UNIVERSAL",
            {"source": "OFFLINE_SIMULATION", "answer": "模拟通用问答"},
            None,
        )
        assert "FollowMe（离线模拟响应（非真实AI））：" in ug.qa_transcript.toPlainText()

        doc_page = window.document_studio_page
        doc_page._on_done(
            "REVIEW_DOCUMENT",
            {
                "source": "OFFLINE_SIMULATION",
                "summary": "模拟文档审阅摘要",
                "steps": [{"location": "第1段", "title": "补全内容", "action": "填写数值", "done_when": "无占位符"}],
            },
            None,
        )
        assert "离线模拟响应（非真实AI）" in doc_page.plan_view.toPlainText()
        assert "离线模拟响应（非真实AI）" in doc_page.status_line.text()

        doc_page._on_done(
            "ASK_DOCUMENT",
            {"source": "OFFLINE_SIMULATION", "answer": "模拟文档问答"},
            None,
        )
        assert "FollowMe（离线模拟响应（非真实AI））：" in doc_page.qa_transcript.toPlainText()
    finally:
        _finish(window)
