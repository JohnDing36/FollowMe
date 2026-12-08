"""E19-R1 conservative completion / archive / restore at the service layer.

Basic facts (non-empty result, no error values) are necessary but never sufficient.
completed requires explainable, evidence-verifiable acceptance + a real save/close fact.
"""
import json
from pathlib import Path

from followme_local.service import LocalTaskService


class MapCells:
    def __init__(self, mapping):
        self.mapping = dict(mapping)

    def read_cell(self, ref, stop):
        d = self.mapping.get(ref.address)
        if d is None:
            d = dict(cell_type="blank", value=None, has_formula=False, formula=None,
                     is_error=False, error_text=None)
        return ref.workbook, ref.sheet, dict(
            address=ref.address,
            cell_type=d.get("cell_type", "number"),
            value=d.get("value"),
            has_formula=d.get("has_formula", False),
            formula=d.get("formula"),
            is_error=d.get("is_error", False),
            value2_raw=None, display_text="",
            error_text=d.get("error_text"))

    def close(self):
        pass


def _start(tmp_path):
    cells = MapCells({})
    svc = LocalTaskService(cells, evidence_root=tmp_path)
    state = svc.begin_intent(goal="整理当前工作表并核对结果",
        workbook=str(tmp_path / "book.xlsx"), sheet="Sheet1", area="A1:C2", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    return svc, cells


def _read_with_result(svc, cells, value=7):
    addr = svc._accepted.result.address  # task-designated result cell, not hardcoded
    cells.mapping[addr] = dict(cell_type="number", value=value)
    svc.read()
    return addr


def test_basic_facts_alone_are_never_completed(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)      # non-empty result + no errors
    result = svc.evaluate()
    assert result["status"] == "pending_confirm"
    assert result["met"] is False
    assert any("验收" in r or "基础事实" in r for r in result["reasons"])


def test_natural_language_intent_has_no_designated_result(tmp_path):
    svc, cells = _start(tmp_path)
    assert svc.state()["active"]["result"] is None
    svc.read(addresses=["A1"])
    result = svc.evaluate()
    assert result["result_present"] is None
    assert not any("结果位置" in reason for reason in result["reasons"])


def test_declared_result_outside_current_observation_still_blocks_completion(tmp_path):
    svc = LocalTaskService(MapCells({"A1": dict(cell_type="number", value=7)}))
    draft = svc.propose(goal="核对结果", workbook=str(tmp_path / "book.xlsx"), sheet="Sheet1",
                        requirements="", expected="", area="A1:B1", result="B1")["draft"]
    assert draft["result"] == "B1"
    svc.confirm(draft["token"])
    svc.read(addresses=["A1"])
    acceptance = [dict(key="value", source="用户确认", verify=dict(kind="value_equals", address="A1", expected=7))]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm" and result["result_present"] is False


def test_unverified_requirement_stays_pending_confirm(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["A1"] = dict(cell_type="number", value=1)
    svc.read()
    acceptance = [{"key": "structure_ok", "source": "user_requirement",
                   "verify": {"kind": "review", "address": "A1"}}]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm"
    assert "structure_ok" in result["unverifiable"]


def test_missing_item_stays_pending_confirm(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)      # B2 remains blank
    acceptance = [{"key": "total_required", "source": "user_requirement",
                   "verify": {"kind": "cell_nonblank", "address": "B2"}}]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm"
    assert result["acceptance"][0]["status"] == "unsatisfied"


def test_duplicate_or_semantic_check_cannot_complete(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["A1"] = dict(cell_type="number", value=1)
    svc.read()
    acceptance = [{"key": "no_double_count", "source": "user_requirement",
                   "verify": {"kind": "review", "address": "A1"}}]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm"
    assert not result["met"]


def test_satisfied_acceptance_without_real_closing_is_pending(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["B2"] = dict(cell_type="number", value=5, has_formula=True, formula="=SUM(A1:A2)")
    svc.read()
    acceptance = [
        {"key": "total_present", "source": "user_requirement", "verify": {"kind": "cell_nonblank", "address": "B2"}},
        {"key": "has_formula", "source": "user_requirement", "verify": {"kind": "has_formula", "address": "B2"}},
        {"key": "no_error", "source": "user_requirement", "verify": {"kind": "not_error", "address": "B2"}},
    ]
    result = svc.evaluate(acceptance=acceptance)        # no closing fact
    assert result["status"] == "pending_confirm"
    assert result["met"] is True


def test_satisfied_acceptance_with_real_closing_completes(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["B2"] = dict(cell_type="number", value=5, has_formula=True, formula="=SUM(A1:A2)")
    svc.read()
    acceptance = [
        {"key": "total_present", "source": "user_requirement", "verify": {"kind": "cell_nonblank", "address": "B2"}},
        {"key": "has_formula", "source": "user_requirement", "verify": {"kind": "has_formula", "address": "B2"}},
        {"key": "no_error", "source": "user_requirement", "verify": {"kind": "not_error", "address": "B2"}},
    ]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "completed" and result["met"]


def test_closing_alone_cannot_complete(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    result = svc.evaluate(closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm" and not result["met"]


def test_user_end_without_acceptance_is_paused(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    result = svc.evaluate(closing={"kind": "user_end", "observed": True})
    assert result["status"] == "paused"


def test_acceptance_without_source_is_unverifiable(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["B2"] = dict(cell_type="number", value=5)
    svc.read()
    acceptance = [{"key": "x", "verify": {"kind": "cell_nonblank", "address": "B2"}}]
    result = svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    assert result["status"] == "pending_confirm"
    assert "x" in result["unverifiable"]


def test_archive_history_restore_are_minimal_and_require_reauthorization(tmp_path):
    svc, cells = _start(tmp_path)
    _read_with_result(svc, cells, value=7)
    cells.mapping["B2"] = dict(cell_type="number", value=5, has_formula=True, formula="=SUM(A1:A2)")
    svc.read()
    acceptance = [{"key": "total_present", "source": "user_requirement",
                   "verify": {"kind": "cell_nonblank", "address": "B2"}}]
    svc.evaluate(acceptance=acceptance, closing={"kind": "save", "observed": True})
    archived = svc.archive()
    assert archived["status"] == "completed"
    assert isinstance(archived["workbook_fingerprint"], str) and len(archived["workbook_fingerprint"]) == 64
    records = svc.history()
    assert len(records) == 1 and records[0]["record_id"] == archived["record_id"]
    body = json.loads(Path(archived["path"]).read_text(encoding="utf-8"))
    assert "value" not in body and "formula" not in body
    assert body["workbook_key"] == "book.xlsx"
    assert str(tmp_path) not in json.dumps(body)
    restored = svc.restore(archived["record_id"])
    assert restored["needs_authorization"] is True and restored["needs_reobserve"] is True
    assert restored["guidance"] == "NONE"
    assert restored["record"]["workbook_fingerprint"] == archived["workbook_fingerprint"]
    state = svc.state()
    assert state["excel_allowed"] is False and state["cloud_allowed"] is False


def test_empty_history_is_empty_list(tmp_path):
    svc = LocalTaskService(MapCells({}), evidence_root=tmp_path)
    assert svc.history() == []
