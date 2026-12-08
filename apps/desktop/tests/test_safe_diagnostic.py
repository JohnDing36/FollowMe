"""SafeDiagnosticTest: fixed-token allow-list never passes model text through."""
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from safe_diagnostic import safe_diagnostic  # noqa: E402


class SafeDiagnosticTest:
    """Tests for tools/safe_diagnostic.safe_diagnostic."""

    def test_non_dict_and_unknown_stage_are_dropped(self):
        assert safe_diagnostic(None) is None
        assert safe_diagnostic({"stage": "model_text_here"}) is None
        assert safe_diagnostic({"stage": "schema", "message": "PRIVATE"}) == {"stage": "schema"}

    def test_allowed_tokens_are_kept_and_others_dropped(self):
        result = safe_diagnostic(dict(stage="evidence", check="raw", reason="unknown_evidence",
                                      target="steps", message="PRIVATE", raw="PRIVATE"))
        assert result == {"stage": "evidence", "check": "raw", "reason": "unknown_evidence",
                          "target": "steps"}

    def test_codes_are_filtered_and_bounded(self):
        result = safe_diagnostic(dict(stage="schema", codes=[
            "unknown_acceptance_key", "Bad-Code", "UPPER", "", "x" * 65,
            "c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8", "c9"]))
        assert result["codes"] == ["unknown_acceptance_key", "c1", "c2", "c3"]
        assert safe_diagnostic({"stage": "schema", "codes": ["BAD!", 1]}) == {"stage": "schema"}

    def test_field_paths_and_error_types_are_filtered(self):
        result = safe_diagnostic(dict(stage="schema", errors=[
            {"path": "acceptance.[].verify_address", "error": "value_error"},
            {"path": "PRIVATE MODEL TEXT", "error": "value_error"},
            {"path": "summary", "error": "Bad Error"},
            {"path": "steps", "error": "string_type", "msg": "PRIVATE"},
            "not-a-dict"]))
        assert result["errors"] == [
            {"path": "acceptance.[].verify_address", "error": "value_error"},
            {"path": "steps", "error": "string_type"}]

    def test_shape_keeps_only_bounded_local_counts(self):
        result = safe_diagnostic(dict(stage="schema", shape=dict(
            needs_clarification=True, step_count=9, understood=False,
            small_goal_count=3, acceptance_count=2, question_count=1, uncertainty_count=0,
            question_nonempty="PRIVATE", extra="PRIVATE")))
        assert result["shape"] == {"needs_clarification": True, "understood": False,
                                   "small_goal_count": 3, "acceptance_count": 2,
                                   "question_count": 1, "uncertainty_count": 0}
        assert safe_diagnostic(dict(stage="schema", shape=dict(step_count=-1, x="y"))) == {
            "stage": "schema"}

    def test_no_model_text_survives_anywhere(self):
        diagnostic = dict(stage="schema",
                          codes=["PRIVATE"],
                          errors=[{"path": "PRIVATE TEXT", "error": "PRIVATE"}],
                          shape={"needs_clarification": True, "step_count": 1},
                          raw="PRIVATE", message="PRIVATE")
        rendered = str(safe_diagnostic(diagnostic))
        assert "PRIVATE" not in rendered