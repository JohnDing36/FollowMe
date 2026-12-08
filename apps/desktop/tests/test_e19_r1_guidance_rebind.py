"""Guidance stays usable across unchanged-content auto observation, targets advice cell."""
import pytest
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, finish, wait
from test_e19_r1_total_omission_alert import Grid, SALES, cells


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def make_window(tmp_path):
    service = LocalTaskService(Grid(), evidence_root=tmp_path)
    window = TaskSetupWindow(E19Client(service, tmp_path / "sales.xlsx"), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    return window


def prepare(window):
    window._e19_follow = True
    window._form_dirty = False
    window._state = dict(state="ACTIVE", task_id="t1", task_revision=1, permission_version=1,
                         excel_allowed=True, cloud_allowed=True, model_status="TEST_TRANSPORT",
                         active=dict(workbook="C:/w.xlsx", sheet="销售汇总", goal="核对合计"))
    window._observation_cells = cells(SALES)
    addresses = [(row[0], "00000000-0000-4000-8000-%012d" % index)
                 for index, row in enumerate(SALES)]
    window.table.setRowCount(len(addresses))
    for index, (address, evid) in enumerate(addresses):
        window.table.setItem(index, 0, QTableWidgetItem(address))
        window.table.setItem(index, 4, QTableWidgetItem(evid))
    window._observation_context = dict(task_id="t1", task_revision=1, permission_version=1,
                                       workbook="C:/w.xlsx", sheet="销售汇总",
                                       evidence_ids={evid for _, evid in addresses})
    signature = tuple(sorted((address, str(cell.get("value")), str(cell.get("formula")),
                              bool(cell.get("is_error")))
                             for address, cell in window._observation_cells.items()))
    window._observation_signature_value = signature
    window._advice_signature = signature
    window._advice_scope = ("C:/w.xlsx", "销售汇总")
    window._advice = dict(summary="核对合计", hint="h", needs_clarification=False, question="",
                          task_id="t1", task_revision=1, permission_version=1,
                          analysis_source="TEST_REPLAY",
                          evidence_ids=[evid for _, evid in addresses],
                          steps=[dict(text="把 B8 公式改为覆盖全部明细", target_kind="cell",
                                      target_evidence_id="00000000-0000-4000-8000-000000000015", target_address="B8",
                                      done_when="人工确认合计范围")],
                          issues=[])
    return signature


def test_same_content_new_ids_keeps_advice_and_targets_b8(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        assert window._can_use_advice() is True
        assert window._advice["steps"][0]["target_evidence_id"] == "00000000-0000-4000-8000-000000000015"
        started = []
        monkeypatch.setattr(window.guide, "start", lambda evid, addr: started.append((evid, addr)))
        # UI selection is A1, but guidance must target the advised B8.
        window.table.setCurrentCell(next(i for i in range(window.table.rowCount())
                                         if window.table.item(i, 0).text() == "A1"), 0)
        window.buttons["guide"].setEnabled(True)
        window._start_guidance()
        assert started and started[-1] == ("00000000-0000-4000-8000-000000000015", "B8")
        assert window.guide.active is True or window._guidance.active is True
    finally:
        finish(window)


def test_content_change_invalidates_and_withdraws(app, tmp_path):
    window = make_window(tmp_path)
    try:
        prepare(window)
        window.buttons["guide"].setEnabled(True)
        window._start_guidance()
        assert window._guidance.active is True
        # Simulate a real content change arriving via normal observation.
        new_cells = cells(SALES)
        new_cells["B8"] = dict(address="B8", cell_type="number", value=69800,
                               formula="=SUM(B2:B7)", is_error=False, error_text=None)
        window._observation_cells = new_cells
        # A real auto read also produces new snapshot UUIDs.
        new_ids = {"00000000-0000-4000-9000-%012d" % index
                   for index in range(window.table.rowCount())}
        for index in range(window.table.rowCount()):
            window.table.setItem(index, 4, QTableWidgetItem(
                "00000000-0000-4000-9000-%012d" % index))
        window._observation_context["evidence_ids"] = new_ids
        window._after_observation({})
        assert window._guidance.active is False
        assert window.e19_quiet.text() == ""
        assert window._can_use_advice() is False
    finally:
        finish(window)


@pytest.mark.parametrize("issue_only", [False, True])
def test_floating_guidance_locates_wrong_total_even_with_existing_formula(app, tmp_path, monkeypatch, issue_only):
    window = make_window(tmp_path)
    try:
        prepare(window)
        step = window._advice["steps"][0]
        evidence = step["target_evidence_id"]
        if issue_only:
            window._advice["steps"] = []
            window._advice["issues"] = [dict(target_address="B8", target_evidence_id=evidence,
                                             issue_type="求和范围遗漏")]
        else:
            step["done_when"] = "B8 的公式已修正，覆盖 B2:B7 且合计正确"
        started = []
        monkeypatch.setattr(window.guide, "start", lambda evid, addr: started.append((evid, addr)))
        window.table.setCurrentCell(0, 0)
        window._refresh_buttons()
        window.show_floating()
        button = window._floating.buttons["guide_now"]
        assert button.isEnabled()
        button.click()
        assert started == [(evidence, "B8")]
        assert window._guidance.current().done_when == {"kind": "manual"}
    finally:
        finish(window)


def test_scope_change_invalidates(app, tmp_path):
    window = make_window(tmp_path)
    try:
        prepare(window)
        assert window._can_use_advice() is True
        window._state["active"]["sheet"] = "其他表"
        assert window._can_use_advice() is False
    finally:
        finish(window)


def test_guide_click_during_read_is_queued_then_targets_b8(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        started = []
        monkeypatch.setattr(window.guide, "start", lambda evid, addr: started.append((evid, addr)))
        window._busy = True
        window._operation = "READ"
        window._auto_reading = True
        window._background_read = True
        window._start_guidance()
        assert window._pending_guide is True
        # Read completes; the click must be honoured with current evidence.
        window._busy = False
        window._operation = None
        window.table.setCurrentCell(next(i for i in range(window.table.rowCount())
                                         if window.table.item(i, 0).text() == "B8"), 0)
        window.buttons["guide"].setEnabled(True)
        window._after_observation({})
        assert started and started[-1] == ("00000000-0000-4000-8000-000000000015", "B8")
        assert window._guidance.active is True
    finally:
        finish(window)


def test_background_read_keeps_table_and_never_busy(app, tmp_path):
    window = make_window(tmp_path)
    try:
        prepare(window)
        before = window.table.rowCount()
        window._observe_now()
        assert window.table.rowCount() == before
        assert window._busy is False
        assert window._background_read is True
    finally:
        finish(window)


def test_selection_change_does_not_stop_cell_guidance(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        monkeypatch.setattr(window.guide, "start", lambda evid, addr: None)
        window.buttons["guide"].setEnabled(True)
        window._start_guidance()
        assert window._guidance.active is True
        window._selection_changed()
        # Background row-selection churn must not tear down cell guidance.
        assert window._guidance.active is True
    finally:
        finish(window)


def test_guide_click_waits_for_excel_to_return_without_a_second_click(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        window.buttons["guide"].setEnabled(True)
        from concurrent.futures import Future
        visible = False

        def request(op, params=None):
            future = Future()
            if op == "FOREGROUND":
                future.set_result({"foreground": False})
            elif op == "LOCATE":
                dpi = int(round(96 * app.primaryScreen().devicePixelRatio()))
                geometry = {"visible": True, "rect": [100, 100, 200, 150], "dpi": dpi}
                future.set_result({
                    "source_snapshot_id": params["snapshot_id"],
                    "ref": {"address": "B8"},
                    "geometry": geometry if visible else {"visible": False},
                })
            else:
                future.set_exception(RuntimeError("unsupported"))
            return future

        monkeypatch.setattr(window.client, "request", request)
        window._start_guidance()
        wait(lambda: window._guidance.active and not window._awaiting_first_locate)
        assert window.guide.active
        window._evaluate_intervention()
        assert "切回 Excel 查看框和箭头" in window.floating_view()["advice"]
        assert not window.guide.overlay.isVisible()

        visible = True
        wait(window.guide.overlay.isVisible)
        assert window.guide._address == "B8"
    finally:
        finish(window)


def test_read_click_waits_current_round_and_gates_next_auto_read(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        monkeypatch.setattr(window.guide, "start", lambda evid, addr: None)
        window.buttons["guide"].setEnabled(True)
        window._busy = True
        window._operation = "READ"
        window._background_read = True
        window._start_guidance()
        assert window._pending_guide is True
        assert "正在定位 B8" in window.status.text()
        # Read finishes; foreground accepted, first locate still pending.
        from concurrent.futures import Future
        def request(op, params=None):
            future = Future()
            future.set_result({"foreground": True} if op == "FOREGROUND" else {"ok": True})
            return future
        monkeypatch.setattr(window.client, "request", request)
        window._busy = False
        window._operation = None
        window._background_read = False
        window._auto_reading = True
        window._after_observation({})
        from PySide6.QtTest import QTest
        QTest.qWait(80)
        assert window._guidance.active is True
        assert window._awaiting_first_locate is True
        called = []
        monkeypatch.setattr(window, "_observe_now", lambda: called.append(1))
        window._auto_observe()
        assert called == []
        # First LOCATE result arrives -> next auto read may resume.
        window._record_trace({"event": "locate_result", "reason": "presented"})
        assert window._awaiting_first_locate is False
        window._auto_observe()
        assert called == [1]
    finally:
        finish(window)


def test_stale_locate_target_callback_cannot_stop_new_request(app, tmp_path):
    window = make_window(tmp_path)
    try:
        prepare(window)
        window._ui_locate_serial = 2
        window._awaiting_first_locate = True
        window._ui_locate_inflight = True
        window._ui_locate_timeout.start()
        window.status.setText("新请求进行中")
        # Old request's late reply must be ignored completely.
        window._done("LOCATE_TARGET", {"_serial": 1, "locatable": False}, None)
        assert window._awaiting_first_locate is True
        assert window._ui_locate_timeout.isActive() is True
        assert window.status.text() == "新请求进行中"
        # Current request releases the gate and stops its timer.
        window._done("LOCATE_TARGET", {"_serial": 2, "locatable": False}, None)
        assert window._awaiting_first_locate is False
        assert window._ui_locate_timeout.isActive() is False
    finally:
        finish(window)


def test_text_only_hint_survives_auto_observation_and_guide_is_unavailable(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        window._understanding = {"understood": True}
        # Replace the advice with a text-only family-expense hint.
        window._advice = dict(summary="家庭开支", hint="在明细下方新增合计行。",
                              steps=[], issues=[], evidence_ids=[],
                              task_id="t1", task_revision=1, permission_version=1,
                              analysis_source="TEST_REPLAY")
        window._advice_signature = window._observation_signature_value
        window._advice_scope = ("C:/w.xlsx", "销售汇总")
        calls = []
        def request(op, params=None):
            calls.append(op)
            from concurrent.futures import Future
            future = Future(); future.set_exception(RuntimeError("should not be called")); return future
        monkeypatch.setattr(window.client, "request", request)
        # Two unchanged auto observations with new evidence UUIDs.
        for index in range(2):
            for row in range(window.table.rowCount()):
                window.table.setItem(row, 4, QTableWidgetItem("00000000-0000-4000-9000-%012d" % (index * 100 + row)))
            window._observation_context["evidence_ids"] = {
                window.table.item(r, 4).text() for r in range(window.table.rowCount())}
            window._auto_reading = True
            window._after_observation({})
        window._refresh_buttons()
        assert window.buttons["hint"].isEnabled() is True
        assert window.buttons["guide_now"].isEnabled() is False
        window._show_hint()
        assert window.e18_next_title.text() == "当前提示"
        assert "在明细下方新增合计行" in window.e18_next_detail.text()
        assert "在明细下方新增合计行" in window.ai_panel.toPlainText()
        assert "LOCATE" not in calls
    finally:
        finish(window)


def test_local_formula_guide_follows_fresh_evidence_until_error_clears(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    try:
        prepare(window)
        window._state["cloud_allowed"] = False
        window._clear_advice()
        cell = window._observation_cells["B8"]
        cell.update(cell_type="error", is_error=True, error_text="#DIV/0!")
        window.table.setCurrentCell(0, 0)
        window._refresh_buttons()
        locations = []
        monkeypatch.setattr(window.guide, "start", lambda evidence, addr: locations.append((evidence, addr)))
        monkeypatch.setattr(window.guide, "resume_with", lambda evidence, addr: locations.append((evidence, addr)))
        window.buttons["guide_now"].click()
        assert window._guidance.active and locations[-1][1] == "B8"

        row = next(i for i in range(window.table.rowCount()) if window.table.item(i, 0).text() == "B8")
        previous_id = window.table.item(row, 4).text()
        next_id = "00000000-0000-4000-9000-000000000123"
        window.table.setItem(row, 4, QTableWidgetItem(next_id))
        ids = window._observation_context["evidence_ids"]
        ids.remove(previous_id)
        ids.add(next_id)
        window._guidance_suspended = True
        window._after_observation({})
        assert window._guidance.active and locations[-1] == (next_id, "B8")

        cell.update(cell_type="number", value=2, is_error=False, error_text=None)
        window._after_observation({})
        assert not window._guidance.active and window._local_guide_address is None
        assert window._state["state"] == "ACTIVE" and not window._state["cloud_allowed"]
    finally:
        finish(window)
