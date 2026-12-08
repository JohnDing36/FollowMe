"""E19-R1 B: goal -> structured task map via the model port (offline injected)."""
from pathlib import Path

import pytest

from followme_local.service import LocalTaskService
from followme_local.model_port import ModelUnavailable, LocalRejection


class Cells:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    def used_range(self):
        return "A1:B6"

    def read_cell(self, ref, stop):
        d = self.mapping.get(ref.address)
        if d is None:
            d = dict(cell_type="blank", value=None, has_formula=False, formula=None,
                     is_error=False, error_text=None)
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type=d.get("cell_type", "number"), value=d.get("value"),
            has_formula=d.get("has_formula", False), formula=d.get("formula"),
            is_error=d.get("is_error", False), value2_raw=None, display_text="",
            error_text=d.get("error_text"))

    def close(self):
        pass


class UnderstandModel:
    def __init__(self):
        self.calls = 0
        self.last_goal = None
        self.mode = "ok"

    def status(self):
        return dict(state="CONNECTED", verified_call=True, model="fake")

    def understand(self, *, goal, workbook_context=""):
        self.calls += 1
        self.last_goal = goal
        if self.mode == "raise_true":
            raise ModelUnavailable("failed after send", request_sent=True, code="X")
        kind = "sales" if "销售" in goal else "expense"
        return dict(understood=True, summary="目标：" + goal, constraints=["用户自行操作 Excel"],
            small_goals=[dict(key=kind, text="小目标：" + goal, acceptance_keys=["a1"])],
            acceptance=[dict(key="a1", text="结果使用公式", source="user_goal",
                             verify_kind="has_formula", verify_address="B5")],
            questions=[], uncertainties=["待观察当前表"])

    def analyze(self, **kw):
        raise ModelUnavailable("not used", request_sent=False, code="X")

    def respond(self, **kw):
        raise ModelUnavailable("not used", request_sent=False, code="X")


class NoUnderstandModel:
    def status(self):
        return dict(state="CONNECTED", verified_call=True)

    def analyze(self, **kw):
        raise ModelUnavailable("x", request_sent=False)

    def respond(self, **kw):
        raise ModelUnavailable("x", request_sent=False)


def _svc(tmp_path, goal, model, mapping=None):
    svc = LocalTaskService(Cells(mapping), model=model, evidence_root=tmp_path)
    state = svc.begin_intent(goal=goal, workbook=str(tmp_path / "book.xlsx"),
        sheet="Sheet1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    svc.set_cloud(True)      # grant cloud before read (set_cloud clears observations)
    svc.read()               # understanding requires a bounded authorized observation
    return svc


def test_understand_uses_model_and_feeds_acceptance(tmp_path):
    model = UnderstandModel()
    svc = _svc(tmp_path, "整理家庭开支明细表", model,
               mapping={"B5": dict(cell_type="number", value=7, has_formula=True, formula="=SUM(B2:B4)")})
    svc.read()
    result = svc.understand()
    assert model.calls == 1 and model.last_goal == "整理家庭开支明细表"
    assert result["small_goals"][0]["key"] == "expense"
    assert svc.state()["understanding"]["acceptance"][0]["source"] == "user_goal"
    # completion now derives acceptance from the goal understanding, not a fixed template
    verdict = svc.evaluate()
    assert verdict["acceptance"][0]["kind"] == "has_formula"
    assert verdict["acceptance"][0]["status"] == "satisfied"
    assert verdict["status"] == "pending_confirm"      # no real save/close fact yet


def test_different_goals_are_model_driven(tmp_path):
    m1 = UnderstandModel()
    svc1 = _svc(tmp_path / "a", "整理销售报表", m1)
    r1 = svc1.understand()
    m2 = UnderstandModel()
    svc2 = _svc(tmp_path / "b", "整理家庭开支", m2)
    r2 = svc2.understand()
    assert r1["small_goals"][0]["key"] == "sales"
    assert r2["small_goals"][0]["key"] == "expense"   # not a single local template


def test_understand_counts_quota(tmp_path):
    model = UnderstandModel()
    svc = _svc(tmp_path, "整理家庭开支", model)
    svc._quota_limit = 1
    svc.understand()
    assert svc.state()["quota"]["used"] == 1
    # A meaningful context change (different observed formula) is not deduped, so
    # the second attempt reaches the send gate and hits the quota.
    svc.reader.mapping["B5"] = dict(cell_type="number", value=8, has_formula=True,
                                    formula="=SUM(B2:B3)")
    svc.read()
    with pytest.raises(ValueError, match="额度"):
        svc.understand()
    assert model.calls == 1


def test_understand_failure_after_send_degrades(tmp_path):
    model = UnderstandModel()
    model.mode = "raise_true"
    svc = _svc(tmp_path, "整理家庭开支", model)
    with pytest.raises(ModelUnavailable):
        svc.understand()
    assert svc.state()["quota"]["used"] == 1 and svc.state()["quota"]["degraded"]


def test_disconnected_model_does_not_send(tmp_path):
    svc = _svc(tmp_path, "整理家庭开支", None)
    with pytest.raises(ModelUnavailable):
        svc.understand()                       # DisconnectedModel.understand -> not configured
    assert svc.state()["quota"]["used"] == 0


def test_unsupported_port_is_rejected_without_send(tmp_path):
    svc = _svc(tmp_path, "整理家庭开支", NoUnderstandModel())
    with pytest.raises(ValueError):
        svc.understand()
    assert svc.state()["quota"]["used"] == 0
    assert svc.state()["understanding"] is None