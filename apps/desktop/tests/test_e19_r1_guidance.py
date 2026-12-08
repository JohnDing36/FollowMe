"""E19-R1 C: guidance post-conditions, equivalence (any_of), conservative manual."""
from followme_ui.guidance import derive_done_when, satisfied


def test_formula_post_condition():
    done = derive_done_when("结果格应有公式", "B5")
    assert done["kind"] == "cell_has_formula" and done["address"] == "B5"
    assert satisfied(done, {"B5": dict(cell_type="number", value=5, has_formula=True)}) is True
    assert satisfied(done, {"B5": dict(cell_type="number", value=5, has_formula=False)}) is False


def test_formula_correctness_cannot_be_inferred_from_presence():
    old_cells = {"B8": dict(cell_type="number", value=57000, formula="=SUM(B2:B6)", has_formula=True)}
    for condition in ("B8 的公式已修正且覆盖 B2:B7", "输入正确的求和公式", "确认 B8 的合计值无错误"):
        assert not satisfied(derive_done_when(condition, "B8"), old_cells)


def test_literal_numeric_condition_does_not_match_other_cells_or_partial_numbers():
    done = derive_done_when("B8 的合计值等于 69,800。", "B8")
    assert done == dict(kind="cell_value", address="B8", value=69800)
    assert satisfied(done, {"B8": dict(cell_type="number", value=69800)})
    assert not satisfied(done, {"B8": dict(cell_type="number", value=69)})
    assert derive_done_when("B7=69800", "B8") is None
    assert derive_done_when("B8=100+200", "B8") is None


def test_nonblank_post_condition():
    done = derive_done_when("填入日期", "A2")
    assert done["kind"] == "cell_nonblank"
    assert satisfied(done, {"A2": dict(cell_type="text", value="2026-11-28")}) is True
    assert satisfied(done, {"A2": dict(cell_type="blank", value=None)}) is False


def test_error_cleared_post_condition():
    done = derive_done_when("错误值应消失", "C3")
    assert done["kind"] == "cell_error_clear"
    assert satisfied(done, {"C3": dict(cell_type="number", value=1, is_error=False)}) is True
    assert satisfied(done, {"C3": dict(cell_type="error", is_error=True)}) is False


def test_equivalent_correct_methods_are_accepted_any_of():
    # "填入结果或使用公式" -> either a non-empty value or a formula is acceptable
    done = derive_done_when("填入结果或用公式计算", "D4")
    assert done["kind"] == "any_of"
    assert satisfied(done, {"D4": dict(cell_type="number", value=9, has_formula=False)}) is True
    assert satisfied(done, {"D4": dict(cell_type="number", value=9, has_formula=True)}) is True
    assert satisfied(done, {"D4": dict(cell_type="blank", value=None)}) is False


def test_vague_condition_is_not_auto_completed():
    done = derive_done_when("与预期保持一致", "E5")
    assert done is None                      # caller keeps it manual/pending
    assert satisfied({"kind": "manual", "address": "E5"},
                     {"E5": dict(cell_type="number", value=1)}) is False


def test_satisfied_before_guiding_is_detected():
    # Used by the UI to skip steps whose post-condition already holds.
    done = derive_done_when("填入日期", "A2")
    assert satisfied(done, {"A2": dict(cell_type="text", value="x")}) is True
