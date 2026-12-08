"""Local-only evidence review: no model, no Excel, no completion verdict."""
import pytest

from followme_ui.result_review import (
    canonical_address,
    formula_references,
    review,
    review_text,
)


def cell(address, value=1, cell_type="number", formula=None, is_error=False, error_text=None):
    return dict(address=address, value=value, cell_type=cell_type, formula=formula,
                is_error=is_error, error_text=error_text, has_formula=formula is not None)


def levels(payload):
    return {check["key"]: check["level"] for check in payload["checks"]}


@pytest.mark.parametrize("address", ["A1", "B5", "XFD1048576", "AA10"])
def test_valid_cell_addresses(address):
    assert canonical_address(address)


@pytest.mark.parametrize("address", ["a1", "A0", "XFE1", "A1048577", "$A$1", "A1:B2", "", "1A", "A"])
def test_invalid_cell_addresses(address):
    assert not canonical_address(address)


def test_result_review_lists_evidence_without_completion():
    payload = review("B5", [cell("B2", 120), cell("B3", 80), cell("B4", 100),
                            cell("B5", 300, formula="=SUM(B2:B4)")], changed=["B5"])
    assert payload["task_completed"] is False
    assert payload["result_address"] == "B5" and payload["observed_count"] == 4
    assert payload["result_cell"]["value"] == 300
    found = levels(payload)
    assert found["result_in_scope"] == "OK"
    assert found["result_error"] == "OK" or "result_error" not in found
    assert found["formula_references"] == "OK"
    assert found["changed_cells"] == "INFO"
    assert "未判断" in review_text(payload) or "人工确认" in review_text(payload)
    assert "未调用模型" in payload["notice"]


def test_review_without_designated_result_still_reports_observed_errors():
    payload = review(None, [cell("B8", cell_type="error", is_error=True)], changed=["B8"])
    assert levels(payload)["scope_errors"] == "ATTENTION"
    assert "任务未指定结果格" in review_text(payload)
    assert "已读取 1 格" in review_text(payload)


def test_result_review_flags_errors_and_unobserved_formula_references():
    payload = review("B5", [cell("B5", None, "error", "=SUM(B2:B4)", True, "#REF!"),
                            cell("B4", 1)], changed=[])
    found = levels(payload)
    assert found["result_error"] == "ATTENTION"
    assert found["formula_unobserved"] == "ATTENTION"
    assert found["changed_cells"] == "UNKNOWN"
    assert found["scope_errors"] == "ATTENTION"


def test_result_outside_current_scope_is_explicit():
    payload = review("B9", [cell("B2", 1)])
    found = levels(payload)
    assert found["result_in_scope"] == "ATTENTION"
    assert payload["result_cell"] is None
    assert "B9" in review_text(payload)


def test_blank_or_text_result_is_not_called_correct():
    blank = levels(review("B5", [cell("B5", None, "blank")]))
    text = levels(review("B5", [cell("B5", "ok", "text")]))
    assert blank["result_blank"] == "ATTENTION"
    assert text["result_type"] == "INFO"


def test_review_rejects_invalid_or_duplicate_evidence():
    with pytest.raises(ValueError):
        review("B5", [])
    with pytest.raises(ValueError):
        review("B5", [cell("b5", 1)])
    with pytest.raises(ValueError):
        review("B5", [cell("B5", 1), cell("B5", 2)])
    with pytest.raises(ValueError):
        review("B5", [cell("B5", 1) for _ in range(201)])


def test_formula_reference_extraction_is_presentation_only():
    assert formula_references("=SUM($B$2:$B$4)")["cells"] == ["B2", "B3", "B4"]
    assert formula_references('=A1&"B2"+"B3"')["cells"] == ["A1"]
    assert formula_references("=LOG10(A1)")["cells"] == ["A1"]
    external = formula_references("=Sheet2!B2:B4")
    assert "B2" in external["external"] and "B4" in external["external"]
    assert formula_references("")["cells"] == []
    assert formula_references(None)["cells"] == []


def test_formula_reference_overflow_is_marked_not_expanded():
    result = formula_references("=SUM(A1:XFD1048576)")
    assert result["truncated"] is True and result["cells"] == []

@pytest.mark.parametrize("formula,expected", [
    ('=INDIRECT("B"&A1)', "PARTIAL"),
    ("=OFFSET(A1,1,1)", "PARTIAL"),
    ("=SUM(Table1[金额])", "UNSUPPORTED"),
    ("=Rate*B5", "PARTIAL"),
    ("=Sheet1:Sheet3!A1", "PARTIAL"),
    ("=#REF!", "UNSUPPORTED"),
    ("=#NAME?", "UNSUPPORTED"),
    ("={1,2,3}", "UNSUPPORTED"),
])
def test_unsupported_formula_structures_are_downgraded(formula, expected):
    result = formula_references(formula)
    assert result["analysis"] == expected, (formula, result)
    assert result["unsupported"]


@pytest.mark.parametrize("formula", [
    '=INDIRECT("B"&A1)', "=SUM(Table1[金额])", "=Rate*B5", "=#REF!", "=Sheet1:Sheet3!A1",
])
def test_review_never_reports_ok_for_unparsed_formulas(formula):
    payload = review("B5", [cell("A1", 1), cell("B5", 3, formula=formula)], changed=[])
    found = levels(payload)
    assert found.get("formula_references") != "OK"
    assert found.get("formula_support") == "UNKNOWN"


def test_constant_formula_is_info_not_ok_or_unknown():
    payload = review("B5", [cell("B5", 3, formula="=1+2")])
    found = levels(payload)
    assert "formula_references" not in found
    assert found.get("formula_support") == "INFO"


def test_review_still_marks_ok_for_fully_observed_sum():
    payload = review("B5", [cell("B2", 1), cell("B3", 1), cell("B4", 1),
                            cell("B5", 3, formula="=SUM(B2:B4)")])
    found = levels(payload)
    assert found["formula_references"] == "OK"
    assert "formula_support" not in found

@pytest.mark.parametrize("formula", [
    "=SUM(1:1)", "=SUM(1:3)", "=SUM($1:$3)",
    "=SUM(A:C)", "=SUM($A:$C)",
    "=SUM(A1#)", "=SUM($A$1#)", "=SUM(A1#:B5)",
    "=SUM(@A1)", "=A1+@B2",
])
def test_whole_row_column_spill_and_implicit_are_unsupported(formula):
    result = formula_references(formula)
    assert result["analysis"] in ("PARTIAL", "UNSUPPORTED"), (formula, result)
    assert result["unsupported"]


@pytest.mark.parametrize("formula", [
    "=SUM(1:1)", "=SUM(A:C)", "=SUM(A1#)", "=SUM(@A1)",
])
def test_review_does_not_claim_no_references_or_ok_for_unsupported_shapes(formula):
    payload = review("B5", [cell("A1", 1), cell("B5", 3, formula=formula)], changed=[])
    found = levels(payload)
    assert found.get("formula_references") != "OK"
    assert found.get("formula_support") == "UNKNOWN"
    assert "公式不含单元格引用" not in review_text(payload)
    assert payload["task_completed"] is False


def test_string_literals_with_escaped_quotes_are_not_references():
    result = formula_references('="1:1""A1#"')
    assert result["cells"] == []
    assert result["unsupported"] == []
    assert result["analysis"] == "PARSED"


def test_unterminated_string_literal_is_unknown_not_parsed():
    result = formula_references('=SUM("A1#')
    assert result["cells"] == []
    assert result["analysis"] == "UNSUPPORTED"
    assert result["unsupported"]


def test_constant_and_supported_sum_keep_their_previous_conclusions():
    constant = formula_references("=1+2")
    assert constant["analysis"] == "PARSED" and constant["cells"] == []
    normal = formula_references("=SUM(B2:B4)")
    assert normal["analysis"] == "PARSED" and normal["cells"] == ["B2", "B3", "B4"]


def test_review_formula_check_keys_are_unique():
    payload = review("B5", [cell("B5", 3, formula="=SUM(A1:XFD1048576)+C9")])
    keys = [check["key"] for check in payload["checks"]]
    assert len(keys) == len(set(keys)), keys
    found = levels(payload)
    assert found.get("formula_truncated") == "UNKNOWN" or found.get("formula_unobserved") == "ATTENTION"
