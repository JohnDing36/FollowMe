"""Use the real dialog, worker dispatch and model serialization with no network."""
import json
from concurrent.futures import Future

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QTextEdit

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import ModelSettings
from followme_local.service import LocalTaskService
from followme_shared.order_reconciliation import BINDING_KEYS
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import app, finish
from test_local_setup_gui import wait
from test_model_analysis import completion, valid_advice, valid_understanding
from test_order_reconciliation import OPTIONS, observations
from tools.local_authority_worker import dispatch


class ReconciliationCells:
    def __init__(self):
        self.cells = observations()
        self.cells["I23"] = {"value": "unrelated observed cell"}

    def read_cell(self, ref, stop):
        observed = self.cells.get(ref.address, {})
        value, formula = observed.get("value"), observed.get("formula")
        kind = {str: "text", int: "number", type(None): "blank"}[type(value)]
        return ref.workbook, ref.sheet, dict(address=ref.address, cell_type=kind, value=value,
            has_formula=bool(formula), formula=formula, is_error=False,
            value2_raw=value, display_text="" if value is None else str(value), error_text=None)

    def close(self):
        pass


class DispatchClient:
    def __init__(self, service):
        self.service = service

    def request(self, op, params=None):
        future = Future()
        try:
            future.set_result(dispatch(self.service, op, params or {}))
        except Exception as error:
            future.set_exception(error)
        return future

    def close(self):
        return self.request("CLOSE")

    def shutdown(self):
        pass


def test_review_button_sends_authority_recalculation_and_keeps_current_evidence(app, tmp_path):
    captured = []

    def send(url, body, headers, timeout):
        messages = json.loads(body)["messages"]
        data = json.loads(messages[1]["content"])
        if "goal" in data:
            return completion(valid_understanding(data["goal"]))
        captured.append(data)
        old = next(cell for cell in data["observations"] if cell["address"] == "I5")
        return completion(valid_advice(old["evidence_id"], "I5"))

    model = OpenAICompatibleModel(ModelSettings.from_mapping({
        "MAAS_BASE_URL": "https://example.invalid/v1", "MAAS_API_KEY": "fake", "MAAS_MODEL": "offline",
    }), sender=send)
    reader = ReconciliationCells()
    service = LocalTaskService(reader, model=model)
    service.begin_intent(goal="解释订单与退款差额", workbook=str(tmp_path / "orders.xlsx"), sheet="Sheet1",
                         area="B5:I23", cloud=True)
    window = TaskSetupWindow(DispatchClient(service), tmp_path)
    window._e19_follow = True
    window._observe_timer.start = lambda: None
    window.show()
    interaction = {}
    try:
        wait(lambda: not window._busy)
        window._call("READ")
        wait(lambda: window.buttons["reconcile_orders"].isEnabled())
        state = service.state()
        binding = {key: state[key] for key in BINDING_KEYS}
        request = dict(OPTIONS, binding=binding)
        for invalid, message in [
            (dict(request, binding=dict(binding, collection=binding["collection"] + 1)), "观测已更新"),
            (dict(request, confirmed=1), "参数无效"),
            (dict(request, orders="A5:E13"), "表头不匹配"),
        ]:
            with pytest.raises(ValueError, match=message) as denied:
                dispatch(service, "ANALYZE", {"reconciliation": invalid})
            assert denied.value.request_sent is False
        assert not captured

        def operate_dialog():
            dialog = QApplication.activeModalWidget()
            try:
                explain = dialog.findChild(QPushButton, "reconcile_explain")
                run = dialog.findChild(QPushButton, "reconcile_run")
                interaction["enabled_before_review"] = explain.isEnabled()
                for key, value in OPTIONS.items():
                    dialog.findChild(QLineEdit, "reconcile_" + key).setText(value)
                run.click()
                interaction["local_result"] = dialog.findChild(QTextEdit, "reconcile_result").toPlainText()
                interaction["enabled_after_review"] = explain.isEnabled()
                interaction["sent_by_review"] = len(captured)
                old = window._observation_cells["I5"]
                window._observation_cells["I5"] = dict(old, value=1)
                explain.click()
                interaction["sent_after_cell_change"] = len(captured)
                interaction["enabled_after_cell_change"] = explain.isEnabled()
                window._observation_cells["I5"] = old
                run.click()
                explain.click()
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, operate_dialog)
        window.buttons["reconcile_orders"].click()
        wait(lambda: window._advice is not None)
        assert interaction == {
            "enabled_before_review": False, "local_result": interaction["local_result"],
            "enabled_after_review": True, "sent_by_review": 0, "sent_after_cell_change": 0,
            "enabled_after_cell_change": False,
        }
        assert "2,250.00" in interaction["local_result"] and "+170.00" in interaction["local_result"]
        assert window._advice["steps"][0]["target_address"] == "I5"
        assert window._advice["analysis_source"] == "OFFLINE_TEST"
        assert window.analysis_tabs.currentWidget() is window.reconciliation_panel
        rendered = window.reconciliation_panel.toPlainText()
        local_text, model_text = rendered.split("\n\n", 1)
        assert local_text.startswith("本地复算")
        assert "建议待核验" in model_text and "仅离线测试" in model_text
        for line in ("F10  -300.00", "F18  +50.00", "F19  +200.00", "F20  +100.00",
                     "F23  +70.00", "F9、F21  +50.00"):
            assert line in local_text and line not in model_text
        assert "整单待复核：E04" in local_text
        assert len(captured) == 1
        data = captured[0]
        report = data["reconciliation"]
        assert (report["amount_unit"], report["old"], report["confirmed"], report["delta"]) == (
            "cents", 208000, 225000, 17000,
        )
        assert report["baseline_verified"] is True and report["held"] == ["E04"]
        assert [(entry["order"], entry["net"]) for entry in report["details"]][-2:] == [("E04", None), ("E08", 0)]
        assert {address: amount for _, address, amount in report["adjustments"]} == {
            "F10": -30000, "F18": 5000, "F19": 20000, "F20": 10000,
            "F23": 7000, "F9、F21": 5000,
        }
        assert len(data["observations"]) == 91
        assert {item["address"] for item in data["observations"]} == set(observations())
        assert "binding" not in data and "workbook" not in json.dumps(data)

        window._observe_now()
        wait(lambda: not window._background_read and not window._busy)
        assert window.analysis_tabs.currentWidget() is window.reconciliation_panel
        assert window.reconciliation_panel.toPlainText() == rendered
        reader.cells["F7"] = {"value": 900}
        window._observe_now()
        wait(lambda: not window._background_read)
        assert window.analysis_tabs.indexOf(window.reconciliation_panel) == -1
        assert not window.reconciliation_panel.toPlainText()

        window._call("SET_CLOUD", {"allow": False})
        wait(lambda: not window._busy)
        with pytest.raises(ValueError):
            dispatch(service, "ANALYZE", {"reconciliation": request})
        assert len(captured) == 1
    finally:
        finish(window)
