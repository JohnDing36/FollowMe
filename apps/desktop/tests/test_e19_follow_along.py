"""E19: follow-along behaviour, offline and Qt presentation, no real model calls."""
from concurrent.futures import Future

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.analysis_scheduler import AnalysisScheduler
from followme_ui.completion import evaluate as evaluate_completion
from followme_ui.guidance import GuidanceSession, GuideStep
from followme_ui.history import HistoryStore
from followme_ui.intervention import InterventionEngine
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.task_intent import TaskIntent, plan_from_intent
from followme_ui.task_map import TaskMap
from followme_ui.ui_targets import UiTarget, locate
from test_local_authority import FakeCells
from test_local_setup_gui import wait


class BlankCells:
    def __init__(self):
        self.calls = []

    def read_cell(self, ref, stop):
        self.calls.append(ref.address)
        return ref.workbook, ref.sheet, dict(address=ref.address, cell_type="blank",
            value=None, has_formula=False, formula=None, is_error=False,
            value2_raw=None, display_text="", error_text=None)

    def close(self):
        pass


class E19Client:
    def __init__(self, service, workbook):
        self.service = service
        self.workbook = str(workbook)

    def request(self, op, params=None):
        future = Future()
        try:
            if op == "PROBE":
                result = dict(workbook=self.workbook, sheet="Sheet1",
                              used_range="$A$1:$J$20", workbook_open=True)
            elif op == "FOREGROUND":
                result = {"foreground": True}
            elif op == "BEGIN_INTENT":
                result = self.service.begin_intent(**params)
            elif op == "HISTORY":
                result = {"records": self.service.history()}
            elif op == "SWITCH_SHEET":
                result = self.service.switch_sheet(params["sheet"])
            else:
                methods = {"STATE": self.service.state, "READ": self.service.read,
                           "SET_CLOUD": self.service.set_cloud, "ANALYZE": self.service.analyze,
                           "PAUSE": self.service.pause, "RESUME": self.service.resume,
                           "REVOKE": self.service.revoke, "UNDERSTAND": self.service.understand,
                           "LOCATE_TARGET": self.service.locate_target,
                           "EVALUATE": self.service.evaluate, "ARCHIVE": self.service.archive,
                           "RESTORE": self.service.restore}
                result = methods[op](**(params or {}))
            future.set_result(result)
        except Exception as error:
            future.set_exception(error)
        return future

    def close(self):
        self.service.close()
        future = Future()
        future.set_result(None)
        return future

    def shutdown(self):
        pass


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def finish(window):
    window.close()
    wait(lambda: window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_intent_starts_from_one_sentence_without_technical_fields(tmp_path):
    intent = TaskIntent.from_goal(goal="我要做一个家庭开支明细表",
                                  workbook=str(tmp_path / "家庭开支.xlsx"), sheet="Sheet1")
    assert intent.area == "A1:J20"
    assert intent.requirements == "" and intent.expected == ""
    plan = plan_from_intent(intent)
    assert plan["goal"] == "我要做一个家庭开支明细表"
    assert any(item["status"] == "pending" for item in plan["acceptance"])
    with pytest.raises(ValueError):
        TaskIntent.from_goal(goal="", workbook=str(tmp_path / "a.xlsx"), sheet="S")


def test_blank_workbook_can_start_and_observation_is_bounded(tmp_path):
    reader = BlankCells()
    service = LocalTaskService(reader)
    state = service.begin_intent(goal="做一个家庭开支明细表",
        workbook=str(tmp_path / "blank.xlsx"), sheet="Sheet1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE" and state["excel_allowed"]
    result = service.read()
    assert len(result["snapshots"]) == 200
    assert len(reader.calls) == 200


def test_switch_sheet_follows_but_other_workbook_needs_new_authority(tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    state = service.begin_intent(goal="整理销售报表",
        workbook=str(tmp_path / "sales.xlsx"), sheet="Sheet1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    service.set_cloud(True)
    moved = service.switch_sheet("Sheet2")
    assert moved["state"] == "ACTIVE" and moved["active"]["sheet"] == "Sheet2"
    assert moved["cloud_allowed"] is True
    with pytest.raises(ValueError):
        service.begin_intent(goal="另一本表", workbook=str(tmp_path / "other.xlsx"),
                             sheet="Sheet1", observe=True)


def test_scheduler_debounces_single_inflight_quota_and_stale_drop():
    now = [100.0]
    scheduler = AnalysisScheduler(debounce=0.8, queue_limit=2, quota=2, clock=lambda: now[0])
    assert scheduler.note_change(("a",))
    assert not scheduler.due()
    now[0] += 0.81
    assert scheduler.due()
    first = scheduler.begin()
    assert first and not scheduler.begin()
    assert scheduler.complete(first["token"], ok=True)
    assert scheduler.complete(first["token"], ok=False) is None
    assert scheduler.note_change(("b",))
    scheduler.note_change(("c",))
    scheduler.note_change(("d",))
    assert len(scheduler.pending) == 2
    now[0] += 1
    second = scheduler.begin()
    scheduler.complete(second["token"], ok=False)
    assert scheduler.degraded is not None
    assert not scheduler.due()


def test_intervention_stays_quiet_and_requires_combined_signals():
    engine = InterventionEngine("moderate")
    quiet = engine.evaluate(no_progress_seconds=900, repeated_invalid=0)
    assert quiet["action"] == "quiet"
    hint = engine.evaluate(no_progress_seconds=60, repeated_invalid=2)
    assert hint["action"] == "hint"
    assert engine.evaluate(no_progress_seconds=60, repeated_invalid=2)["action"] == "quiet"
    engine.reject(hint["key"])
    assert engine.evaluate(no_progress_seconds=60, repeated_invalid=2)["action"] == "quiet"
    error = engine.evaluate(important_issue=dict(address="B5", issue_type="公式引用错误",
                                                 evidence_strength="已证实"))
    assert error["action"] == "error"
    assert engine.evaluate(guidance_active=True,
        important_issue=dict(address="B5", issue_type="x", evidence_strength="已证实"))["action"] == "quiet"


def test_guidance_follows_real_progress_and_ends_without_revoking():
    session = GuidanceSession()
    steps = [
        GuideStep.create("a", "先填表头", UiTarget.cell("A1", "e1"),
                         dict(kind="cell_nonblank", address="A1")),
        GuideStep.create("b", "再填合计", UiTarget.cell("B5", "e2"),
                         dict(kind="cell_nonblank", address="B5")),
    ]
    session.start("补全开支表", steps)
    assert session.current().key == "a"
    result = session.observe({"A1": dict(cell_type="text", value="项目")})
    assert result["progressed"] and session.current().key == "b"
    result = session.observe({"A1": dict(cell_type="text", value="项目"),
                              "B5": dict(cell_type="number", value=200)})
    assert result["finished"] and not session.active
    assert session.monitoring is True
    assert session.end()["monitoring"] is True


def test_ui_targets_only_locate_reliable_cells():
    target = UiTarget.cell("B5", "evidence")
    assert locate(target, dict(visible=True, rect=[1, 2, 30, 40]))["visible"] is True
    assert locate(UiTarget.cell("B5", ""), dict(visible=True))["degraded"] is True
    ribbon = UiTarget.ui("ribbon", "开始")
    assert ribbon.view()["can_locate"] is False
    assert locate(ribbon)["degraded"] is True


def test_completion_three_states_never_upgrades_empty_or_save():
    cells = {"B5": dict(cell_type="number", value=200, is_error=False)}
    pending = evaluate_completion(task=dict(acceptance=[dict(status="pending")]), cells=cells,
                                  save_seen=True)
    assert pending["status"] == "pending" and not pending["task_completed"]
    empty = evaluate_completion(task=dict(acceptance=[dict(status="pending")]), cells=cells,
                                model_empty=True, save_seen=True)
    assert empty["status"] == "pending" and not empty["task_completed"]
    proven = evaluate_completion(task=dict(acceptance=[dict(status="satisfied")]), cells=cells,
                                 save_seen=True)
    assert proven["status"] == "completed" and proven["task_completed"]
    paused = evaluate_completion(task=dict(acceptance=[dict(status="pending")]), cells=cells,
                                  close_seen=True)
    assert paused["status"] == "paused"


def test_history_is_real_atomic_and_excludes_screen_and_raw_model(tmp_path):
    store = HistoryStore(tmp_path)
    saved = store.save(dict(goal="家庭开支", workbook=str(tmp_path / "a.xlsx"), sheet="Sheet1",
        requirements=[], progress=[], issues=[], status="pending",
        screen="should-not-be-saved", raw_model_response="should-not-be-saved"))
    assert "screen" not in saved and "raw_model_response" not in saved
    listed = store.list()
    assert len(listed) == 1 and listed[0]["id"] == saved["id"]
    assert store.load(saved["id"])["goal"] == "家庭开支"


def test_task_map_separates_facts_and_feedback(tmp_path):
    intent = TaskIntent.from_goal(goal="家庭开支", workbook=str(tmp_path / "a.xlsx"), sheet="S")
    task = TaskMap(plan_from_intent(intent))
    task.update_observation({"A1": dict(cell_type="text", value="项目")}, changed=["A1"])
    view = task.view()
    assert view["evidence"][0]["address"] == "A1"
    task.record_feedback("我就是需要求和，标题稍后修改")
    assert task.view()["feedback"][-1]["text"].startswith("我就是需要求和")
    issue = task.add_issue("B5", "合计漏项", "怀疑")
    assert issue and task.mark_issue("B5", "合计漏项", "unknown")["status"] == "unknown"


def test_new_home_uses_goal_and_separate_consents_not_technical_form(app, tmp_path):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(E19Client(service, tmp_path / "home.xlsx"), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert window.e18_new_stack.currentIndex() == 0
        assert window.e18_create.isVisible() and window.fields["goal"].isVisible()
        assert not window.e19_observe_consent.isVisible()
        window.fields["goal"].setText("我要做一个家庭开支明细表")
        QTest.mouseClick(window.e18_create, Qt.MouseButton.LeftButton)
        assert window.e18_new_stack.currentIndex() == 1
        assert service.state()["state"] == "NO_TASK"
        assert window.e19_observe_consent.isVisible() and window.e19_cloud_consent.isVisible()
        assert not window.fields["area"].isVisible()
        assert not window.e19_begin.isEnabled()
        window.e19_pick.click()
        wait(lambda: not window._busy)
        assert window._probed is not None and window.e19_begin.isEnabled()
        window.e19_begin.click()
        assert service.state()["state"] == "NO_TASK"
        assert "请先勾选 Excel" in window.status.text()
        window.e19_observe_consent.setChecked(True)
        window.e19_begin.click()
        wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
        assert window.e18_stack.currentIndex() == 1
        assert window._task_map is not None
        # No cloud consent here, so understanding must wait for a stable observation
        # instead of spending a request at begin time.
        assert "等待首次稳定观测" in window.e19_understanding.text()
        assert window.e18_next_title.text() == "正在跟随当前工作簿"
    finally:
        finish(window)


def test_sidebar_history_restores_real_goal_with_new_consent(app, tmp_path):
    workbook = tmp_path / "home.xlsx"
    service = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    service.begin_intent(goal="归档的销售任务", workbook=str(workbook), sheet="Sheet1",
                         area="A1:B2", cloud=True)
    old_task_id = service.state()["task_id"]
    service.read()
    service.archive()
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        QTest.mouseClick(window.e18_nav["history"], Qt.MouseButton.LeftButton)
        wait(lambda: not window._busy)
        assert window.e18_stack.currentIndex() == 2
        assert "归档的销售任务" in window.e19_history_view.toPlainText()
        QTest.mouseClick(window.e19_restore, Qt.MouseButton.LeftButton)
        wait(lambda: not window._busy)
        assert window.e18_stack.currentIndex() == 0
        assert window.e18_new_stack.currentIndex() == 1
        assert window.fields["goal"].text() == "归档的销售任务"
        assert not service.state()["excel_allowed"] and not service.state()["cloud_allowed"]
        assert not window.e19_observe_consent.isChecked() and not window.e19_cloud_consent.isChecked()
        assert not window.e19_begin.isEnabled()
        window.e19_pick.click()
        wait(lambda: not window._busy)
        window.e19_observe_consent.setChecked(True)
        window.e19_begin.click()
        wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
        assert service.state()["task_id"] != old_task_id
        assert service.state()["excel_allowed"] and not service.state()["cloud_allowed"]
    finally:
        finish(window)


def test_floating_is_quiet_and_exposes_hint_guide_end(app, tmp_path):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(E19Client(service, tmp_path / "float.xlsx"), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    window.show_floating()
    panel = window._floating
    try:
        assert panel.buttons["hint"].isVisible()
        assert panel.buttons["guide_now"].isVisible()
        assert not panel.buttons["accept_step"].isVisible()
        assert not panel.buttons["end_guidance"].isVisible()
        assert not panel.understanding_label.isVisible()
        window._e19_follow = True
        window._intent = TaskIntent.from_goal(goal="家庭开支",
            workbook=str(tmp_path / "float.xlsx"), sheet="Sheet1")
        window._task_map = TaskMap(plan_from_intent(window._intent))
        window._understanding = dict(summary="家庭开支", small_goals=[], acceptance=[],
                                     questions=[], uncertainties=[], understood=True)
        window._observation_cells = {"A1": dict(address="A1", cell_type="text", value="项目", is_error=False)}
        window._observation_history.changed_addresses = ["A1"]
        window._after_observation({})
        assert panel.understanding_label.isVisible()
        assert "当前理解" in panel.understanding_label.text()
    finally:
        finish(window)

def test_finish_task_without_real_save_is_pending_not_completed(app, tmp_path):
    """Server-side EVALUATE->ARCHIVE must not fabricate completion without a real save/close."""
    service = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    window = TaskSetupWindow(E19Client(service, tmp_path / "finish.xlsx"), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        state = service.begin_intent(goal="整理工作表", workbook=str(tmp_path / "finish.xlsx"),
            sheet="Sheet1", observe=True, cloud=False)
        assert state["state"] == "ACTIVE"
        service.read()
        window._state = service.state()
        window._intent = TaskIntent.from_goal(goal="整理工作表",
            workbook=str(tmp_path / "finish.xlsx"), sheet="Sheet1")
        window._task_map = TaskMap(plan_from_intent(window._intent))
        window._observation_cells = {"A1": dict(address="A1", cell_type="number", value=1, is_error=False)}
        window.e19_goal_done.setChecked(True)
        window._finish_task()
        wait(lambda: not window._busy and bool(service.history()))
        records = service.history()
        assert records, "should archive a minimal task record"
        assert records[0]["status"] == "pending_confirm"
        assert "completed" not in records[0]["status"]
    finally:
        finish(window)



def test_read_failure_is_not_treated_as_user_blocked(app, tmp_path):
    """System READ failure must not be misread as 'user repeatedly wrong'."""
    import time
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(E19Client(service, tmp_path / "rd.xlsx"), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window._e19_follow = True
        window._intent = TaskIntent.from_goal(goal="家庭开支", workbook=str(tmp_path / "rd.xlsx"), sheet="Sheet1")
        window._task_map = TaskMap(plan_from_intent(window._intent))
        window._observation_cells = {"A1": dict(address="A1", cell_type="text", value="项目", is_error=False)}
        window._read_failures = 5
        window._last_change_at = time.monotonic() - 999
        window._evaluate_intervention()
        assert window.e19_quiet.text() == ""
    finally:
        finish(window)


def _window_for_intervention(app, tmp_path, name):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(E19Client(service, tmp_path / name), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    window._e19_follow = True
    window._intent = TaskIntent.from_goal(goal="整理当前工作表", workbook=str(tmp_path / name), sheet="Sheet1")
    window._task_map = TaskMap(plan_from_intent(window._intent))
    return window


def _err_cell():
    return {"A1": dict(address="A1", cell_type="error", value=None, is_error=True, error_text="#DIV/0!")}


def test_polling_unchanged_error_does_not_accumulate_blocked_attempts(app, tmp_path):
    """A poll re-reading SAME unchanged content must not become user mistakes."""
    import time
    window = _window_for_intervention(app, tmp_path, "poll.xlsx")
    try:
        window._observation_cells = _err_cell()
        window._last_change_at = time.monotonic() - 999
        window._observation_history.changed_addresses = []
        window._after_observation({})                                  # baseline frame
        window._observation_history.changed_addresses = ["A1"]
        window._after_observation({"change_source": "user_edit"})      # attempt=1
        assert window.e19_quiet.text() == ""
        for _ in range(4):
            window._observation_history.changed_addresses = []
            window._after_observation({})
        assert window.e19_quiet.text() == ""                           # 4 polls != 4 mistakes
        window._observation_history.changed_addresses = ["A1"]
        window._after_observation({"change_source": "user_edit"})      # attempt=2 -> hint
        assert "核对" in window.e19_quiet.text()
    finally:
        finish(window)


def test_calculate_or_external_change_is_not_user_edit(app, tmp_path):
    """Change produced by calculation/external/unknown is not behavior evidence."""
    import time
    window = _window_for_intervention(app, tmp_path, "calc.xlsx")
    try:
        window._observation_cells = _err_cell()
        window._last_change_at = time.monotonic() - 999
        window._observation_history.changed_addresses = []
        window._after_observation({})
        for source in ("calculate", "external", None):
            for _ in range(4):
                window._observation_history.changed_addresses = ["A1"]
                window._after_observation({} if source is None else {"change_source": source})
        assert window.e19_quiet.text() == ""
    finally:
        finish(window)


def test_ignored_problem_not_reflagged_by_repeat_count_only(app, tmp_path):
    """After dismissal, the SAME problem must not be re-alerted just because repeats grow."""
    import time
    window = _window_for_intervention(app, tmp_path, "ign.xlsx")
    try:
        window._observation_cells = _err_cell()
        window._last_change_at = time.monotonic() - 999
        window._observation_history.changed_addresses = []
        window._after_observation({})
        for _ in range(2):
            window._observation_history.changed_addresses = ["A1"]
            window._after_observation({"change_source": "user_edit"})
        assert "核对" in window.e19_quiet.text()
        window._intervention.reject(window._intervention._last_key)
        window.e19_quiet.setText("")
        for _ in range(4):
            window._observation_history.changed_addresses = []
            window._after_observation({})
        for _ in range(3):
            window._observation_history.changed_addresses = ["A1"]
            window._after_observation({"change_source": "user_edit"})
        assert window.e19_quiet.text() == ""
    finally:
        finish(window)


def test_dismissed_problem_reassessed_on_new_evidence():
    """Same problem fingerprint stays dismissed; a changed problem (new evidence) re-evaluates."""
    engine = InterventionEngine("moderate")
    old_key = ("A1", "#DIV/0!")
    assert engine.evaluate(repeated_invalid=2, problem_key=old_key)["action"] == "hint"
    engine.reject(engine._last_key)
    assert engine.evaluate(repeated_invalid=2, problem_key=old_key)["action"] == "quiet"
    assert engine.evaluate(repeated_invalid=9, problem_key=old_key)["action"] == "quiet"
    assert engine.evaluate(repeated_invalid=2, problem_key=("A1", "#VALUE!"))["action"] == "hint"


@pytest.mark.parametrize("kind,name", [("ribbon", "插入"), ("menu", "数据透视表"), ("dialog", "创建表")])
def test_guide_button_routes_noncell_target_to_overlay(app, tmp_path, kind, name):
    """Normal 指导 button -> LOCATE_TARGET -> present attempt -> stop hides.

    Injected advice is TEST INPUT, not real model output. Visible alignment is left
    to the human foreground check; here we verify the product call chain only.
    """
    from concurrent.futures import Future
    from PySide6.QtWidgets import QTableWidgetItem

    class LocateClient:
        def __init__(self):
            self.located = None
            self.state = {"state": "ACTIVE", "cloud_allowed": True, "task_id": "t1",
                          "task_revision": 1, "permission_version": 2, "excel_allowed": True,
                          "model_status": "TEST_TRANSPORT"}

        def request(self, op, params=None):
            future = Future()
            if op == "FOREGROUND":
                future.set_result({"foreground": True})
                return future
            if op == "LOCATE_TARGET":
                self.located = dict(params)
                future.set_result(dict(locatable=True, kind=params["kind"], name=params["name"],
                    source="uia", geometry=dict(left=100, top=100, right=200, bottom=160)))
            elif op == "STATE":
                future.set_result(self.state)
            else:
                future.set_exception(ValueError("unexpected op " + op))
            return future

        def close(self):
            future = Future()
            future.set_result(None)
            return future

        def shutdown(self):
            pass

    window = TaskSetupWindow(LocateClient(), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window._state = dict(window.client.state)
        workbook = str(tmp_path / "rehearsal.xlsx")
        window._state["active"] = {"workbook": workbook, "sheet": "Sheet1"}
        window._observation_context = {"task_id": "t1", "task_revision": 1,
                                       "permission_version": 2, "evidence_ids": {"ev-1"},
                                       "workbook": workbook, "sheet": "Sheet1"}
        window.table.setRowCount(1)
        window.table.setItem(0, 0, QTableWidgetItem("A1"))
        window.table.setItem(0, 4, QTableWidgetItem("ev-1"))
        window._advice = dict(summary="测试输入建议", evidence_ids=["ev-1"], task_id="t1",
            task_revision=1, permission_version=2, analysis_source="OFFLINE_TEST",
            steps=[dict(text="界面目标", target_kind=kind, target_name=name,
                        target_evidence_id=None, target_address=None, done_when="插入选项卡可见")],
            needs_clarification=False, question="", diagnostics_status="NOT_PROVIDED", issues=None)
        window._form_dirty = False
        window._observation_signature_value = (("A1", "1", "", False),)
        window._advice_signature = window._observation_signature_value
        window._advice_scope = (workbook, "Sheet1")
        window._refresh_buttons()
        window._awaiting_first_locate = True
        window.buttons["guide_now"].click()
        wait(lambda: window.client.located == {"kind": kind, "name": name})
        wait(lambda: window._locate_error_type is not None
                    or "已定位界面目标" in window.status.text())
        assert window._guidance.active, window.status.text()
        assert window.client.located == {"kind": kind, "name": name}
        # First non-cell LOCATE_TARGET result must release the auto-read gate.
        assert window._awaiting_first_locate is False
        resumed = []
        window._observe_now = lambda: resumed.append(1)
        window._auto_observe()
        assert resumed == [1]
        assert ("已定位界面目标" in window.status.text()
                or window._locate_error_type in ("SCREEN_LAYOUT_UNSUPPORTED", "TARGET_OCCLUDED",
                                                 "GEOMETRY_INVALID", "INTERNAL_ERROR")), window.status.text()
        window.buttons["end_guidance"].click()
        wait(lambda: not window._guidance.active)
        assert not window.guide.overlay.isVisible()
        window._done("LOCATE_TARGET", dict(locatable=True, kind=kind, name=name,
            geometry=dict(left=10, top=10, right=40, bottom=30)), None)
        assert not window.guide.overlay.isVisible()
    finally:
        finish(window)
