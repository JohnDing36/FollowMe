"""E19-R1: bounded goal-understanding context and its triggering preconditions."""
import json
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools")]

from followme_local.model_port import LocalRejection, ModelUnavailable
from followme_local.service import LocalTaskService


class Grid:
    """Reader exposing a bounded used range and deterministic cells."""

    def __init__(self, mapping, used="A1:B8"):
        self.mapping = dict(mapping)
        self.used = used
        self.calls = 0

    def used_range(self):
        return self.used

    def read_cell(self, ref, stop):
        self.calls += 1
        data = self.mapping.get(ref.address, {})
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type=data.get("cell_type", "blank"),
            value=data.get("value"), has_formula=data.get("has_formula", False),
            formula=data.get("formula"), is_error=data.get("is_error", False),
            value2_raw=None, display_text=data.get("display_text", ""),
            error_text=data.get("error_text"))

    def close(self):
        pass


class CapturingModel:
    def __init__(self, response=None):
        self.calls = 0
        self.contexts = []
        self.response = response or dict(
            understood=True, summary="核对合计", constraints=[],
            small_goals=[], acceptance=[], questions=[], uncertainties=[])

    def status(self):
        return dict(state="CONNECTED", verified_call=True, model="fake")

    def understand(self, *, goal, workbook_context=""):
        self.calls += 1
        self.contexts.append((goal, json.loads(workbook_context)))
        return dict(self.response)

    def analyze(self, **kwargs):
        raise ModelUnavailable("not used", request_sent=False)

    def respond(self, **kwargs):
        raise ModelUnavailable("not used", request_sent=False)


SALES = {
    "A1": dict(cell_type="text", value="月份", display_text="月份"),
    "B1": dict(cell_type="text", value="销售额", display_text="销售额"),
    "A2": dict(cell_type="text", value="1月", display_text="1月"), "B2": dict(cell_type="number", value=12000),
    "A3": dict(cell_type="text", value="2月", display_text="2月"), "B3": dict(cell_type="number", value=9800),
    "A4": dict(cell_type="text", value="3月", display_text="3月"), "B4": dict(cell_type="number", value=13500),
    "A5": dict(cell_type="text", value="4月", display_text="4月"), "B5": dict(cell_type="number", value=11200),
    "A6": dict(cell_type="text", value="5月", display_text="5月"), "B6": dict(cell_type="number", value=10500),
    "A7": dict(cell_type="text", value="6月", display_text="6月"), "B7": dict(cell_type="number", value=12800),
    "A8": dict(cell_type="text", value="合计", display_text="合计"),
    "B8": dict(cell_type="number", value=57000, has_formula=True, formula="=SUM(B2:B6)"),
}


def service(tmp_path, mapping, model, cloud=True, sheet="销售汇总", used="A1:B8"):
    reader = Grid(mapping, used)
    svc = LocalTaskService(reader, model=model, evidence_root=tmp_path)
    state = svc.begin_intent(goal="检查这张销售表的合计是否正确，发现问题时指导我修改。",
                             workbook=str(tmp_path / "book.xlsx"), sheet=sheet,
                             observe=True, cloud=cloud)
    assert state["state"] == "ACTIVE"
    return svc, reader


def test_existing_sheet_context_has_header_and_total_formula(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    svc.read()
    svc.understand()
    goal, context = model.contexts[0]
    assert context["state"] == "existing"
    assert context["sheet"] == "销售汇总"
    assert "月份" in context["header"] and "销售额" in context["header"]
    totals = context["candidate_total"]
    assert totals[0]["address"] == "B8" and totals[0]["observed_formula"] == "=SUM(B2:B6)"
    assert "不代表应当计入的正确范围" in context["note"]
    # representative data row values are present but bounded
    assert any("12000" in [value for _, value in row] for row in context["rows"])


def test_blank_sheet_is_explicit_and_can_understand(tmp_path):
    model = CapturingModel(response=dict(
        understood=True, summary="从空白表建家庭开支", constraints=[],
        small_goals=[], acceptance=[], questions=[], uncertainties=[]))
    svc, _ = service(tmp_path, {}, model, sheet="家庭开支")
    svc.reader.used = "A1"
    svc.read()
    svc.understand()
    _, context = model.contexts[0]
    assert context["state"] == "blank" and context["sheet"] == "家庭开支"


def test_no_cloud_permission_does_not_send(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model, cloud=False)
    svc.read()
    with pytest.raises(LocalRejection) as info:
        svc.understand()
    assert info.value.code == "NO_CLOUD_CONSENT"
    assert model.calls == 0 and svc.state()["quota"]["used"] == 0


def test_no_observation_does_not_send(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    with pytest.raises(LocalRejection) as info:
        svc.understand()
    assert info.value.code == "NO_OBSERVATION"
    assert model.calls == 0


def test_unchanged_context_is_not_resent_but_meaningful_change_is(tmp_path):
    model = CapturingModel()
    svc, reader = service(tmp_path, SALES, model)
    svc.read()
    first = svc.understand()
    svc.read()                       # identical content: same meaningful signature
    same = svc.understand()
    assert model.calls == 1 and same["skipped"] == "no_change"
    assert first["observation_signature"] == same["observation_signature"]
    # A changed total formula is a meaningful context change, so it may be sent.
    reader.mapping["B8"] = dict(cell_type="number", value=69800, has_formula=True,
                                formula="=SUM(B2:B7)")
    svc.read()
    svc.understand()
    assert model.calls == 2
    assert model.contexts[1][1]["candidate_total"][0]["observed_formula"] == "=SUM(B2:B7)"


def test_stale_observation_after_permission_version_bump_is_rejected(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    svc.read()
    task, _, permission = svc.co.current_state(svc._task_id)
    svc.co.set_permissions(svc._task_id, expected_version=permission.version,
                           excel_interface=permission.excel_interface,
                           excel_read_cells=permission.excel_read_cells,
                           cloud_transfer=True)
    with pytest.raises(LocalRejection) as info:
        svc.understand()
    assert info.value.code == "OBSERVATION_STALE"
    assert model.calls == 0


def test_worker_entry_forwards_the_same_bounded_context(tmp_path):
    from local_authority_worker import dispatch

    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    svc.read()
    result = dispatch(svc, "UNDERSTAND", {})
    assert result["observation_signature"]
    assert model.contexts[0][1]["candidate_total"][0]["address"] == "B8"


def test_revoke_discards_understanding(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    svc.read()
    svc.understand()
    assert svc.state()["understanding"] is not None
    svc.revoke()
    assert svc.state()["understanding"] is None
    with pytest.raises(ValueError):
        svc.understand()

def test_full_six_rows_include_total_formula_and_tail_detail(tmp_path):
    model = CapturingModel()
    svc, _ = service(tmp_path, SALES, model)
    svc.read()
    svc.understand()
    context = model.contexts[0][1]
    assert context["candidate_total"][0]["address"] == "B8"
    assert context["candidate_total"][0]["observed_formula"] == "=SUM(B2:B6)"
    addresses = {cell[0] for row in context["rows"] for cell in row}
    assert "B7" in addresses          # the detail row directly above the total
    assert "B8" not in addresses      # the total itself stays in candidate_total
    assert context["sampling"]["detail_rows_total"] == 6
    assert context["sampling"]["detail_rows_omitted"] >= 1
    assert context["sampling"]["complete"] is False


def test_offset_start_row_and_column_still_sampled(tmp_path):
    mapping = {
        "B3": dict(cell_type="text", value="月份", display_text="月份"),
        "C3": dict(cell_type="text", value="销售额", display_text="销售额"),
        "B4": dict(cell_type="text", value="1月", display_text="1月"), "C4": dict(cell_type="number", value=100),
        "B5": dict(cell_type="text", value="2月", display_text="2月"), "C5": dict(cell_type="number", value=200),
        "B6": dict(cell_type="text", value="3月", display_text="3月"), "C6": dict(cell_type="number", value=300),
        "B7": dict(cell_type="text", value="4月", display_text="4月"), "C7": dict(cell_type="number", value=400),
        "B8": dict(cell_type="text", value="5月", display_text="5月"), "C8": dict(cell_type="number", value=500),
        "B9": dict(cell_type="text", value="6月", display_text="6月"), "C9": dict(cell_type="number", value=600),
        "B10": dict(cell_type="text", value="合计", display_text="合计"),
        "C10": dict(cell_type="number", value=1500, has_formula=True, formula="=SUM(C4:C9)"),
    }
    model = CapturingModel()
    svc, _ = service(tmp_path, mapping, model, used="B3:C10")
    svc.read()
    svc.understand()
    context = model.contexts[0][1]
    assert "月份" in context["header"] and "销售额" in context["header"]
    assert context["candidate_total"][0] == dict(
        address="C10", observed_formula="=SUM(C4:C9)",
        row=context["candidate_total"][0]["row"])
    addresses = {cell[0] for row in context["rows"] for cell in row}
    assert "C9" in addresses
