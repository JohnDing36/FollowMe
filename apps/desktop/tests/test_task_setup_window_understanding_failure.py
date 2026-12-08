"""TaskSetupWindow failure presentation after goal-understanding failure.

Offline Qt: injected model raises a classified ModelUnavailable with a safe
diagnostic. The failure must outrank the quiet default text, pause AI
collaboration, and keep local observation and permissions untouched.
"""
import pytest
from PySide6.QtWidgets import QApplication

from followme_local.model_port import ModelUnavailable
from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, finish
from test_local_authority import FakeCells
from test_local_setup_gui import wait


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


class FailingUnderstandModel:
    """Fails understanding after send; other model operations must stay paused."""

    def __init__(self):
        self.understand_calls = 0
        self.analyze_calls = 0

    def status(self):
        return {"state": "CONNECTED", "verified_call": True, "model": "offline-fail"}

    def understand(self, **request):
        self.understand_calls += 1
        raise ModelUnavailable("模型返回的目标理解结构无效，未发布", request_sent=True,
                               code="UNDERSTAND_INVALID",
                               diagnostic={"stage": "schema",
                                           "errors": [{"path": "summary",
                                                       "error": "string_type"}]})

    def analyze(self, **request):
        self.analyze_calls += 1
        raise AssertionError("analysis must stay paused after understanding failed")

    def respond(self, **request):
        raise AssertionError("chat must stay paused after understanding failed")


class SmallCells(FakeCells):
    """Bounded observation so the trigger tests stay fast."""

    def used_range(self):
        return "A1:B5"


class TaskSetupWindowTest:
    """Tests for TaskSetupWindow failure presentation."""

    def start_failing_task(self, tmp_path):
        model = FailingUnderstandModel()
        service = LocalTaskService(SmallCells(), model=model, evidence_root=tmp_path)
        window = TaskSetupWindow(E19Client(service, tmp_path / "book.xlsx"), tmp_path)
        window.show()
        wait(lambda: not window._busy)
        window.e19_pick.click()
        wait(lambda: window._probed is not None and not window._busy)
        window.fields["goal"].setText("整理家庭开支明细")
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window.e19_begin.click()
        wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
        # Understanding waits for a stable observation: drive two reads.
        for _ in range(2):
            window._observe_now()
            wait(lambda: not window._busy)
        wait(lambda: window._understanding_failure is not None and not window._busy)
        return window, model

    def test_failure_is_not_hidden_by_quiet_default_text(self, app, tmp_path):
        window, model = self.start_failing_task(tmp_path)
        try:
            assert model.understand_calls == 1
            assert "目标尚未理解" in window.e19_understanding.text()
            assert "回复结构不符合契约" in window.e19_understanding.text()
            assert window.e18_next_title.text() == "目标尚未理解，AI 协作暂停"
            assert "不会自动重试" in window.e18_next_detail.text()
            assert "本地观察、权限与错误监测继续" in window.e18_next_detail.text()
        finally:
            finish(window)

    def test_ai_collaboration_is_paused_but_observation_stays(self, app, tmp_path):
        window, model = self.start_failing_task(tmp_path)
        try:
            assert window._can_analyze() is False
            assert window.buttons["analyze"].isEnabled() is False
            assert window.buttons["hint"].isEnabled() is False
            assert window._scheduler.paused is True
            assert window._scheduler.pending == []
            assert window._scheduler.used == 0
            # Permissions and local observation are untouched.
            assert window._state.get("state") == "ACTIVE"
            assert window._state.get("excel_allowed") is True
            assert window._state.get("cloud_allowed") is True
            assert model.analyze_calls == 0
        finally:
            finish(window)

    def test_usage_never_claims_single_inflight_when_idle(self, app, tmp_path):
        window, _ = self.start_failing_task(tmp_path)
        try:
            usage = window.e19_usage.text()
            assert "自动分析已暂停（目标尚未理解）" in usage
            assert "在途 1" not in usage and "单在途" not in usage
            assert "问题 0 项" not in window.e19_evidence.text()
            assert "—（AI 尚未分析）" in window.e19_evidence.text()
            assert "—（AI 未分析）" in window.e18_nav["issues"].text()
        finally:
            finish(window)