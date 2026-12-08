"""UI-level trigger check: understanding waits for a stable observation.

Drives the real TaskSetupWindow against a real LocalTaskService with a reader and
a capturing model, verifying the request the sender actually receives.
"""
import json
from concurrent.futures import Future

import pytest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, finish, wait


class Grid:
    def __init__(self, mapping, used="A1:B8"):
        self.mapping = mapping
        self.used = used

    def used_range(self):
        return self.used

    def read_cell(self, ref, stop):
        data = self.mapping.get(ref.address, {})
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type=data.get("cell_type", "blank"),
            value=data.get("value"), has_formula=data.get("has_formula", False),
            formula=data.get("formula"), is_error=False, value2_raw=None,
            display_text=data.get("display_text", ""), error_text=None)

    def close(self):
        pass


class CapturingModel:
    def __init__(self):
        self.contexts = []

    def status(self):
        return dict(state="CONNECTED", verified_call=True, model="fake")

    def understand(self, *, goal, workbook_context=""):
        self.contexts.append(json.loads(workbook_context))
        return dict(understood=True, summary="核对合计", constraints=[], small_goals=[],
                    acceptance=[], questions=[], uncertainties=[])

    def analyze(self, **kwargs):
        raise AssertionError("no analysis expected")

    def respond(self, **kwargs):
        raise AssertionError("no chat expected")


SALES = {
    "A1": dict(cell_type="text", value="月份", display_text="月份"),
    "B1": dict(cell_type="text", value="销售额", display_text="销售额"),
    "A2": dict(cell_type="text", value="1月", display_text="1月"),
    "B2": dict(cell_type="number", value=12000),
    "A8": dict(cell_type="text", value="合计", display_text="合计"),
    "B8": dict(cell_type="number", value=57000, has_formula=True, formula="=SUM(B2:B6)"),
}


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def start(app, tmp_path, mapping, used="A1:B8", *, cloud=True, client=E19Client):
    model = CapturingModel()
    service = LocalTaskService(Grid(mapping, used), model=model, evidence_root=tmp_path)
    window = TaskSetupWindow(client(service, tmp_path / "book.xlsx"), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    window.e19_pick.click()
    wait(lambda: not window._busy)
    window.fields["goal"].setText("检查这张销售表的合计是否正确，发现问题时指导我修改。")
    window.e19_observe_consent.setChecked(True)
    window.e19_cloud_consent.setChecked(cloud)
    window.e19_begin.click()
    wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
    # Deterministic observation count: disable the 2s auto timer in this module.
    window._observe_timer.stop()
    window._observe_timer.start = lambda *args, **kwargs: None
    return window, model


def observe_once(window):
    before = window._state.get("collection")
    if window._operation != "READ" and not getattr(window, "_background_read", False):
        window._observe_now()
    wait(lambda: window._operation != "READ"
         and not getattr(window, "_background_read", False)
         and window._state.get("collection") != before)


def test_existing_sheet_understanding_waits_for_a_second_matching_observation(app, tmp_path):
    window, model = start(app, tmp_path, SALES)
    try:
        assert model.contexts == []           # nothing sent at begin time
        observe_once(window)
        assert model.contexts == []           # first observation is not "stable" yet
        observe_once(window)
        assert len(model.contexts) == 1       # second identical observation triggers once
        context = model.contexts[0]
        assert context["state"] == "existing" and "月份" in context["header"]
        assert context["candidate_total"][0]["observed_formula"] == "=SUM(B2:B6)"
        observe_once(window)                  # unchanged content: no further send
        assert len(model.contexts) == 1
    finally:
        finish(window)


def test_blank_sheet_understands_on_the_first_observation(app, tmp_path):
    window, model = start(app, tmp_path, {}, used="A1")
    try:
        observe_once(window)
        assert len(model.contexts) == 1
        assert model.contexts[0]["state"] == "blank"
    finally:
        finish(window)


def test_cloud_grant_uses_first_fresh_unchanged_observation_after_understanding(app, tmp_path):
    window, model = start(app, tmp_path, SALES, cloud=False)
    try:
        observe_once(window)
        assert model.contexts == [] and window._current_observation_ready()
        old_version = window._state["permission_version"]
        old_collection = window._state["collection"]
        old_ids = window._observation_context["evidence_ids"]
        window.cloud_consent.setChecked(True)
        window.buttons["grant_cloud"].click()
        wait(lambda: not window._busy and window._state["cloud_allowed"])
        assert window._state["permission_version"] > old_version
        assert not window.buttons["reconcile_orders"].isEnabled()
        assert model.contexts == []
        observe_once(window)
        wait(lambda: not window._busy and window._understanding is not None)
        assert len(model.contexts) == 1
        assert window._state["collection"] == old_collection + 1
        assert window.buttons["reconcile_orders"].isEnabled()
        assert window._can_analyze()
        assert window._observation_context["permission_version"] == window._state["permission_version"]
        assert window._observation_context["evidence_ids"].isdisjoint(old_ids)
    finally:
        finish(window)


def test_queued_cloud_revocation_discards_inflight_understanding(app, tmp_path):
    class DelayedClient(E19Client):
        def __init__(self, *args):
            super().__init__(*args)
            self.delayed = {}

        def request(self, op, params=None):
            completed = super().request(op, params)
            if op == "UNDERSTAND" or (op == "SET_CLOUD" and params == {"allow": False}):
                pending = Future()
                self.delayed[op] = (pending, completed.result())
                return pending
            return completed

        def publish(self, op):
            future, value = self.delayed.pop(op)
            future.set_result(value)

    window, model = start(app, tmp_path, SALES, client=DelayedClient)
    try:
        observe_once(window)
        window._observe_now()
        wait(lambda: window._understanding_inflight and "UNDERSTAND" in window.client.delayed)
        assert len(model.contexts) == 1
        assert window.buttons["revoke_cloud"].isEnabled()
        window.buttons["revoke_cloud"].click()
        assert window._stop_pending == "SET_CLOUD"
        window.client.publish("UNDERSTAND")
        wait(lambda: not window._understanding_inflight)
        assert window._understanding is None
        assert window._busy and window._stop_pending == "SET_CLOUD"
        window.client.publish("SET_CLOUD")
        wait(lambda: not window._busy and not window._state["cloud_allowed"])
        assert not window._can_analyze()
        assert not window.table.rowCount()
    finally:
        finish(window)
