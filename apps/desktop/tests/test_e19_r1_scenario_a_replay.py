"""Zero-MaaS scenario A replay tests (family expense)."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools")]

from local_authority_worker import ReplayAnalyzeModel
from followme_local.service import LocalTaskService
from followme_ui.excel_demo.protocol import ReadFailure
from followme_ui.guidance import derive_done_when, satisfied
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, app, finish, wait
from test_e19_r1_understanding_context import Grid


def snap(rows):
    cells = []
    for index, (address, kind, value, formula) in enumerate(rows, start=1):
        cells.append(dict(evidence_id="00000000-0000-4000-8000-%012d" % index,
                          address=address, cell_type=kind, value=value,
                          formula=formula, is_error=False))
    return [json.dumps(cell, ensure_ascii=False) for cell in cells]


BASIC = [
    ("A1", "text", "日期", None), ("B1", "text", "金额", None),
    ("A2", "text", "1日", None), ("B2", "number", 100, None),
    ("A3", "text", "2日", None), ("B3", "number", 100, None),
    ("A4", "text", "3日", None), ("B4", "number", 100, None),
]


def test_blank_gives_table_building_direction():
    model = ReplayAnalyzeModel("family")
    advice = model.analyze(task_instruction="家庭开支", authorized_snapshot_json=snap([("A1", "blank", None, None)]))
    assert advice["steps"]
    assert "表头" in (advice["summary"] + advice["hint"])


def _total(formula, value):
    cells = list(BASIC) + [("A5", "text", "合计", None), ("B5", "number", value, formula)]
    return ReplayAnalyzeModel("family").analyze(task_instruction="家庭开支",
                                               authorized_snapshot_json=snap(cells))


def test_sum_and_itemized_correct_totals_both_withdraw_guidance():
    sum_advice = _total("=SUM(B2:B4)", 300)
    item_advice = _total("=B2+B3+B4", 300)
    assert sum_advice["steps"] == [] and sum_advice["issues"] == []
    assert item_advice["steps"] == [] and item_advice["issues"] == []


def test_wrong_total_stays_pending_and_meets_numeric_condition():
    wrong = _total("=SUM(B2:B3)", 200)
    assert wrong["issues"] and wrong["steps"]
    done = derive_done_when(wrong["steps"][0]["done_when"], "B5")
    cells = {"B5": dict(address="B5", cell_type="number", value=300)}
    assert satisfied(done, cells) is True
    wrong_cells = {"B5": dict(address="B5", cell_type="number", value=200)}
    assert satisfied(done, wrong_cells) is False


def test_one_detail_without_total_row_gives_only_add_total_hint():
    rows = [("A1", "text", "日期", None), ("B1", "text", "金额", None),
            ("A2", "text", "1日", None), ("B2", "number", 100, None)]
    advice = ReplayAnalyzeModel("family").analyze(task_instruction="家庭开支",
                                                  authorized_snapshot_json=snap(rows))
    assert advice["steps"] == [] and advice["issues"] == []
    assert "在明细下方新增合计行" in advice["hint"]
    assert "合计数值与明细相符" not in advice["summary"]


def test_two_details_without_total_row_gives_only_add_total_hint():
    rows = [("A1", "text", "日期", None), ("B1", "text", "金额", None),
            ("A2", "text", "1日", None), ("B2", "number", 100, None),
            ("A3", "text", "2日", None), ("B3", "number", 100, None)]
    advice = ReplayAnalyzeModel("family").analyze(task_instruction="家庭开支",
                                                  authorized_snapshot_json=snap(rows))
    assert advice["steps"] == [] and advice["issues"] == []
    assert "在明细下方新增合计行" in advice["hint"]
    assert not any(item.get("target_evidence_id") for item in advice["steps"] + advice["issues"])


def test_family_automatic_analysis_publishes_and_recovers_guidance(app, tmp_path, monkeypatch):
    grid = Grid({}, used="A1")
    service = LocalTaskService(grid, evidence_root=tmp_path, model=ReplayAnalyzeModel("family"),
                               allow_text_only_advice=True)
    window = TaskSetupWindow(E19Client(service, tmp_path / "family.xlsx"), tmp_path)
    window.show()
    window._observe_timer.setInterval(10_000)
    try:
        wait(lambda: not window._busy)
        window.fields["goal"].setText("我要做一个家庭开支明细表")
        window.e19_pick.click()
        wait(lambda: window._probed is not None)
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window.e19_begin.click()
        wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)

        window._auto_observe()
        wait(lambda: window._understanding is not None and not window._busy)

        grid.used = "A1:C3"
        grid.mapping.update(
            A1={"cell_type": "text", "value": "日期"},
            B1={"cell_type": "text", "value": "项目"},
            C1={"cell_type": "text", "value": "金额"},
            C2={"cell_type": "number", "value": 30},
            C3={"cell_type": "number", "value": 20},
        )
        window._auto_observe()
        wait(lambda: window._advice is not None or window._scheduler.degraded is not None)
        assert window._scheduler.degraded is None
        assert window.buttons["hint"].isEnabled()
        assert not window.buttons["guide_now"].isEnabled()
        window.buttons["hint"].click()
        assert "在明细下方新增合计行。" in window.ai_panel.toPlainText()

        previous_collection = window._state["collection"]
        grid.used = "A1:C4"
        grid.mapping["A4"] = {"cell_type": "text", "value": "合计"}
        window._auto_observe()
        wait(lambda: window.buttons["guide_now"].isEnabled())
        assert window._state["collection"] == previous_collection + 1
        assert [step["target_address"] for step in window._advice["steps"]] == ["C4"]

        signature = window._observation_signature_value
        analysis_count = window._scheduler.used

        def reject_read(ref, stop):
            raise RuntimeError("Excel is temporarily unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(grid, "read_cell", reject_read)
            window._auto_observe()
            wait(lambda: window._read_failures > 0 and not window._busy)
            assert window._advice is None
            assert not window.buttons["hint"].isEnabled()
            assert not window.buttons["guide_now"].isEnabled()

        window._auto_observe()
        wait(lambda: window.buttons["guide_now"].isEnabled())
        assert window._observation_signature_value == signature
        assert window._scheduler.used == analysis_count + 1
        assert [step["target_address"] for step in window._advice["steps"]] == ["C4"]

        resumed = []
        monkeypatch.setattr(window.guide, "start",
                            lambda source, address: window.guide.trace.emit({"event": "locate_result"}))
        monkeypatch.setattr(window.guide, "resume_with", lambda source, address: resumed.append((source, address)))
        window.buttons["guide_now"].click()
        assert window._guidance.active
        step = window._guidance.current()
        old_id = step.target.evidence_id

        def excel_busy(ref, stop):
            raise ReadFailure("EXCEL_BUSY", "Excel 正忙", False)

        with monkeypatch.context() as patch:
            patch.setattr(grid, "read_cell", excel_busy)
            window._auto_observe()
            wait(lambda: window._guidance_suspended and not window._background_read)
            assert window._guidance.current() is step
            assert not window._guidance.finished
            assert not window.guide.overlay.isVisible()
            assert not window._current_observation_ready()
            assert not window._can_use_advice()

        window._auto_observe()
        wait(lambda: bool(resumed))
        assert window._guidance.current() is step
        assert resumed == [(step.target.evidence_id, "C4")]
        assert step.target.evidence_id != old_id

        grid.mapping["C4"] = {"cell_type": "number", "value": 50, "formula": "=C2+C3", "has_formula": True}
        # A fast commit can be noticed by LOCATE before the next full READ.
        # That response hides the frame and waits for qualified current evidence.
        window.guide.active = True
        generation = window.guide._generation
        window.guide._done((generation, 0, None, ReadFailure("LOCATE_CELL_CHANGED", "已变化", False)))
        assert window._guidance.active
        assert not window._guidance.finished
        assert not window._current_observation_ready()
        window._auto_observe()
        wait(lambda: window._guidance.finished)
        assert not window._guidance.active
        assert not window.guide.overlay.isVisible()
        assert window._state["state"] == "ACTIVE"
    finally:
        finish(window)
