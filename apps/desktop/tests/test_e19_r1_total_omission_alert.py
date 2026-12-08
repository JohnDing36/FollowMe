"""E19-R1: proactive reminder for a simple, locally verifiable total omission.

Offline only. Pure helper checks + Qt floating/main wiring. No model call, no
Excel, no MaaS. The guide-start recorder proves the click path is wired; it does
NOT prove an arrow was rendered on a real desktop.
"""
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.result_review import confirm_simple_total_omission
from local_authority_worker import ReplayAnalyzeModel
from test_e19_follow_along import E19Client, finish, wait


def cells(rows):
    return {address: dict(address=address, cell_type=kind, value=value,
                          formula=formula, is_error=False, error_text=None)
            for address, kind, value, formula in rows}


SALES = [
    ("A1", "text", "月份", None), ("B1", "text", "销售额", None),
    ("A2", "text", "1月", None), ("B2", "number", 12000, None),
    ("A3", "text", "2月", None), ("B3", "number", 9800, None),
    ("A4", "text", "3月", None), ("B4", "number", 13500, None),
    ("A5", "text", "4月", None), ("B5", "number", 11200, None),
    ("A6", "text", "5月", None), ("B6", "number", 10500, None),
    ("A7", "text", "6月", None), ("B7", "number", 12800, None),
    ("A8", "text", "合计", None), ("B8", "number", 57000, "=SUM(B2:B6)"),
]


def test_confirms_tail_omission_without_hardcoding():
    result = confirm_simple_total_omission("B8", list(cells(SALES).values()))
    assert result and result["uncovered"] == ["B7"]
    assert "B7" in result["impact"] and "少计 12800" in result["impact"]
    assert result["result_address"] == "B8"


def test_correct_total_is_not_flagged():
    data = [row for row in SALES if row[0] != "B8"] + [("B8", "number", 69800, "=SUM(B2:B7)")]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_reasonable_alternative_formula_is_not_flagged():
    data = [row for row in SALES if row[0] != "B8"] + [
        ("B8", "number", 69800, "=B2+B3+B4+B5+B6+B7")]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_unparsed_formula_stays_pending():
    data = [row for row in SALES if row[0] != "B8"] + [
        ("B8", "number", 57000, '=SUM(B2:B6)+INDIRECT("B7")')]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_gap_after_covered_range_stays_pending():
    data = [row for row in SALES if row[0] not in ("B6", "B8")] + [
        ("B6", "blank", None, None), ("B8", "number", 46000, "=SUM(B2:B5)")]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_average_is_not_treated_as_a_sum_omission():
    data = [row for row in SALES if row[0] != "B8"] + [
        ("B8", "number", 3, "=AVERAGE(B2:B3)")]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_budget_row_is_not_proven_to_be_a_detail_row():
    data = [row for row in SALES if row[0] not in ("A4", "B4", "B8")] + [
        ("A4", "text", "预算", None), ("B4", "number", 5000, None),
        ("B8", "number", 57000, "=SUM(B2:B3)")]
    assert confirm_simple_total_omission("B8", list(cells(data).values())) is None


def test_offset_column_is_handled():
    data = [
        ("B3", "text", "月份", None), ("C3", "text", "销售额", None),
        ("B4", "text", "1月", None), ("C4", "number", 100, None),
        ("B5", "text", "2月", None), ("C5", "number", 200, None),
        ("B6", "text", "3月", None), ("C6", "number", 300, None),
        ("B7", "text", "4月", None), ("C7", "number", 400, None),
        ("B8", "text", "合计", None), ("C8", "number", 600, "=SUM(C4:C6)"),
    ]
    result = confirm_simple_total_omission("C8", list(cells(data).values()))
    assert result and result["uncovered"] == ["C7"]


class Grid:
    def __init__(self, rows=()):
        self.calls = []
        self.data = cells(rows)

    def used_range(self):
        return "A1:B8"

    def read_cell(self, ref, stop):
        self.calls.append(ref.address)
        facts = dict(
            address=ref.address, cell_type="blank", value=None, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)
        facts.update(self.data.get(ref.address, {}))
        facts["has_formula"] = facts["formula"] is not None
        return ref.workbook, ref.sheet, facts

    def close(self):
        pass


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


def test_floating_proactively_shows_position_basis_impact_without_arrow(app, tmp_path, monkeypatch):
    window = make_window(tmp_path)
    started = []
    monkeypatch.setattr(window.guide, "start", lambda evid, addr: started.append((evid, addr)))
    try:
        window._observation_cells = cells(SALES)
        window._issues = [dict(target_address="B8", issue_type="合计可能漏行",
                               target_evidence_id="ev-B8", reason="模型判断",
                               impact="模型影响", uncertainty="模型不确定")]
        window._evaluate_intervention()
        text = window.e19_quiet.text()
        assert "主动提醒" in text and "B8" in text and "B7" in text and "少计" in text
        assert window._last_error_card is None      # not an error card
        assert started == []                        # no auto arrow / focus steal
        # Unchanged observation does not re-trigger an action or change the text.
        window._evaluate_intervention()
        assert window.e19_quiet.text() == text and started == []
        # Floating panel renders the reminder (advice area) without focus.
        window.show_floating()
        assert "主动提醒" in window._floating.advice_label.text()
    finally:
        finish(window)


def test_clicking_issue_guides_the_total_cell(app, tmp_path, monkeypatch):
    workbook = tmp_path / "sales.xlsx"
    service = LocalTaskService(Grid(SALES), evidence_root=tmp_path, model=ReplayAnalyzeModel())
    service.begin_intent(goal="核对销售合计", workbook=str(workbook), sheet="Sheet1", area="A1:B8",
                         observe=True, cloud=True)
    window = TaskSetupWindow(E19Client(service, workbook), tmp_path)
    window.show()
    started = []
    monkeypatch.setattr(window.guide, "start", lambda evid, addr: started.append((evid, addr)))
    try:
        wait(lambda: not window._busy)
        window.buttons["read"].click()
        wait(window._current_observation_ready)
        window.buttons["analyze"].click()
        wait(lambda: window.buttons["issue_guide"].isEnabled())
        issue = window._current_issue()[1]
        assert issue["local_confirmation"]["uncovered"] == ["B7"]
        window.table.setCurrentCell(0, 0)
        assert window.table.item(window.table.currentRow(), 0).text() == "A1"
        assert started == []
        window.buttons["issue_guide"].click()
        assert started == [(issue["target_evidence_id"], "B8")]
    finally:
        finish(window)
