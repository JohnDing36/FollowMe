"""Model contract edge cases and envelope classification (offline, no send).

These cases cover the local validation rules that must reject malformed model
output instead of repairing it: addresses, step kinds, advice/task-answer shape,
and the OpenAI-compatible envelope checks.
"""
import json

import pytest
from pydantic import ValidationError

from followme_local.model_client import (
    Advice, Issue, Step, TaskAnswer, _ResponseProblem, _choice_content,
    _schema_diagnostic, canonical_address,
)


def envelope(content="{}", **choice_changes):
    choice = dict(finish_reason="stop", message=dict(role="assistant", content=content))
    choice.update(choice_changes)
    return json.dumps(dict(choices=[choice]), ensure_ascii=False).encode("utf-8")


def envelope_problem(raw):
    with pytest.raises(_ResponseProblem) as info:
        _choice_content(raw)
    return info.value.diagnostic


class CanonicalAddressTest:
    def test_rejects_invalid_or_out_of_bounds_addresses(self):
        assert canonical_address("B8") == "B8"
        for value in ("b8", "A0", "XFE1", "A1048577", "B8!", 8, ""):
            with pytest.raises(ValueError):
                canonical_address(value)


class StepTest:
    def test_cell_step_requires_evidence_and_no_target_name(self):
        with pytest.raises(ValidationError):
            Step(text="t", done_when="d")
        with pytest.raises(ValidationError):
            Step(text="t", target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                 target_name="插入", done_when="d")

    def test_ui_step_requires_target_name_and_no_evidence(self):
        with pytest.raises(ValidationError):
            Step(text="t", target_kind="ribbon", done_when="d")
        with pytest.raises(ValidationError):
            Step(text="t", target_kind="ribbon", target_name="插入",
                 target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11", done_when="d")
        assert Step(text="t", target_kind="ribbon", target_name="插入",
                    done_when="d").target_kind == "ribbon"

    def test_unknown_kind_and_explicit_empty_address_are_rejected(self):
        with pytest.raises(ValidationError):
            Step(text="t", target_kind="shape", target_name="插入", done_when="d")
        with pytest.raises(ValidationError):
            Step(text="t", target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                 target_address=None, done_when="d")
        with pytest.raises(ValidationError):
            Step(text="t", target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                 target_address="b8", done_when="d")


class IssueTest:
    def test_blank_text_and_invalid_address_are_rejected(self):
        base = dict(target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                    issue_type="漏项", reason="r", impact="i", uncertainty="u")
        assert Issue(**base).issue_type == "漏项"
        with pytest.raises(ValidationError):
            Issue(**{**base, "issue_type": "  "})
        with pytest.raises(ValidationError):
            Issue(**{**base, "target_address": "b8"})


class AdviceTest:
    def test_clarification_and_steps_are_mutually_exclusive(self):
        step = dict(text="t", target_evidence_id="0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                    done_when="d")
        with pytest.raises(ValidationError):
            Advice(summary="s", hint="h", steps=[step], needs_clarification=True, question="q")
        with pytest.raises(ValidationError):
            Advice(summary="s", hint="h", steps=[], needs_clarification=False, question="")
        with pytest.raises(ValidationError):
            Advice(summary="s", hint="h", steps=[], needs_clarification=False, question="q")
        assert Advice(summary="s", hint="h", steps=[],
                      needs_clarification=True, question="q").needs_clarification is True

    def test_root_shape_error_keeps_safe_codes(self):
        with pytest.raises(ValidationError) as info:
            Advice.model_validate(dict(summary="s", hint="h", steps=[], needs_clarification=False,
                                       question="q"))
        diagnostic = _schema_diagnostic(info.value, dict(summary="s", hint="h", steps=[],
                                                         needs_clarification=False, question="q"))
        assert diagnostic["stage"] == "schema"
        assert diagnostic["codes"] == ["analysis_without_steps", "analysis_with_question"]
        assert diagnostic["shape"]["question_nonempty"] is True


class TaskAnswerTest:
    def test_grounded_answer_rules(self):
        with pytest.raises(ValidationError):
            TaskAnswer(answer="a", evidence_ids=[], needs_clarification=True, question="")
        with pytest.raises(ValidationError):
            TaskAnswer(answer="a", evidence_ids=[], needs_clarification=False, question="")
        with pytest.raises(ValidationError):
            TaskAnswer(answer="a", evidence_ids=["0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11",
                                                 "0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11"],
                       needs_clarification=False, question="")
        valid = TaskAnswer(answer="a", evidence_ids=["0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11"],
                           needs_clarification=False, question="")
        assert valid.evidence_ids == ["0b7f2f4e-5b3a-4b64-9a3e-3f5f1d7a2c11"]


class ModelEnvelopeTest:
    def test_raw_must_be_bounded_bytes(self):
        assert envelope_problem("text") == {"stage": "envelope", "check": "raw"}
        assert envelope_problem(b"x" * (512 * 1024 + 1)) == {"stage": "envelope", "check": "raw"}

    def test_choices_and_message_envelope(self):
        assert envelope_problem(json.dumps([]).encode()) == {"stage": "envelope", "check": "envelope"}
        assert envelope_problem(json.dumps({}).encode()) == {"stage": "envelope", "check": "choices"}
        assert envelope_problem(json.dumps({"choices": []}).encode()) == {
            "stage": "envelope", "check": "choice_count"}
        assert envelope_problem(json.dumps({"choices": [1]}).encode()) == {
            "stage": "envelope", "check": "choice"}
        assert envelope_problem(envelope(message="x")) == {
            "stage": "envelope", "check": "message"}
        assert envelope_problem(envelope(message=dict(role="user", content="{}"))) == {
            "stage": "envelope", "check": "role"}
        assert envelope_problem(envelope(content=1)) == {"stage": "envelope", "check": "content"}

    def test_finish_reason_and_success(self):
        assert envelope_problem(envelope(finish_reason="length")) == {"stage": "finish_reason"}
        assert _choice_content(envelope(content='{"a":1}')) == '{"a":1}'