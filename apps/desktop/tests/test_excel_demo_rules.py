from datetime import datetime, timezone
from dataclasses import replace

import pytest

from followme_ui.excel_demo.protocol import ReadFailure, evaluate, parse_evidence


def evidence(path="demo.xlsx", formula="=SUM(B2:B3)", total=200, **updates):
    raw = dict(workbook=str(path), sheet="销售明细", values=[120, 80, 100, total],
               formula=formula, has_formula=True, observed_at=datetime.now(timezone.utc).isoformat())
    raw.update(updates)
    return parse_evidence(raw, str(path), "销售明细")


@pytest.mark.parametrize("formula", ["=SUM(B2:B4)", "= B2 + B3 + B4", "=sum($B$2:$B$4)", "=B4+B2+B3"])
def test_supported_formulas_require_actual_correct_value(formula):
    assert evaluate(evidence(formula=formula, total=300))[0] == "PASSED"
    assert evaluate(evidence(formula=formula, total=200))[0] == "FAILED"


def test_constant_and_unknown_formula_never_pass():
    assert evaluate(evidence(formula="", total=300, has_formula=False))[0] == "FAILED"
    assert evaluate(evidence(formula="=300", total=300))[0] == "INCONCLUSIVE"
    assert evaluate(evidence(formula="=SUM(B2:B3)", total=200))[0] == "FAILED"
    assert evaluate(evidence(formula="=SUM(B2:B3)", total=300))[0] == "FAILED"


@pytest.mark.parametrize("bad", [True, None, "120", float("nan"), float("inf"), 1e13])
def test_unsupported_values_rejected(bad):
    with pytest.raises(ReadFailure, match="有限数值"):
        evidence(values=[bad, 80, 100, 200])


def test_wrong_target_and_missing_timestamp_rejected(tmp_path):
    e = evidence(tmp_path / "demo.xlsx")
    raw = dict(workbook=e.workbook, sheet=e.sheet, values=list(e.values), formula=e.formula,
               has_formula=e.has_formula, observed_at=e.observed_at)
    with pytest.raises(ReadFailure):
        parse_evidence(raw, str(tmp_path / "other.xlsx"), "销售明细")
    raw["observed_at"] = "yesterday"
    with pytest.raises(ReadFailure):
        parse_evidence(raw, e.workbook, e.sheet)


def test_zero_and_negative_inputs_are_supported():
    assert evaluate(evidence(formula="=SUM(B2:B4)", total=0, values=[-120, 120, 0, 0]))[0] == "PASSED"
