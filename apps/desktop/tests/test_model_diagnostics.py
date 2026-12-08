import json
from pathlib import Path

import pytest
from urllib.error import URLError

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import ModelSettings, ModelUnavailable
from followme_local.service import LocalTaskService
from test_local_authority import FakeCells, fields

EVID = "00000000-0000-4000-8000-000000000105"
SECRET = "TEST_SECRET_VALUE"
SETTINGS = ModelSettings("https://example.invalid", "test-model", "", 10, 0, "TEST_SECRET_KEY", "")


def _observation(evidence_id=EVID, address="B5", value=300, formula="=SUM(B2:B4)", is_error=False):
    return json.dumps({"evidence_id": evidence_id, "address": address, "cell_type": "number",
                       "value": value, "formula": formula, "is_error": is_error}, ensure_ascii=False)


def _advice(**changes):
    body = {"summary": "B5为三项合计300", "hint": "核对公式范围",
            "steps": [{"text": "检查B5公式", "target_evidence_id": EVID, "done_when": "重新观察B5"}],
            "needs_clarification": False, "question": ""}
    body.update(changes)
    return json.dumps(body, ensure_ascii=False)


def _envelope(content, finish_reason="stop"):
    return json.dumps({"choices": [{"finish_reason": finish_reason,
                                     "message": {"role": "assistant", "content": content}}]},
                      ensure_ascii=False).encode("utf-8")


def _call(sender, observations=None):
    model = OpenAICompatibleModel(SETTINGS, sender=sender)
    return model.analyze(task_instruction="目标：核对合计\n要求：B5计入三项\n预期结果：300",
                         authorized_snapshot_json=observations or (_observation(),))


def _error(sender, observations=None):
    with pytest.raises(ModelUnavailable) as raised:
        _call(sender, observations)
    return raised.value


def _diagnostic(error):
    return json.dumps(error.diagnostic, ensure_ascii=False)


def test_valid_response_succeeds():
    result = _call(lambda *args: _envelope(_advice()))
    assert result["issues"] is None


def test_invalid_json_is_json_parse_without_leak():
    error = _error(lambda *args: _envelope('{"summary": "' + SECRET))
    assert error.code == "MODEL_RESPONSE_INVALID"
    assert error.request_sent is True
    assert error.diagnostic == {"stage": "json_parse"}
    assert SECRET not in str(error) and SECRET not in repr(error) and SECRET not in _diagnostic(error)


def test_invalid_response_envelope_json():
    error = _error(lambda *args: b'{"choices": [')
    assert error.diagnostic == {"stage": "response_json"}


def test_finish_reason_contract():
    error = _error(lambda *args: _envelope(_advice(), "length"))
    assert error.diagnostic == {"stage": "finish_reason"}


def test_missing_schema_field_path():
    body = json.loads(_advice())
    del body["steps"]
    error = _error(lambda *args: _envelope(json.dumps(body, ensure_ascii=False)))
    assert error.diagnostic["stage"] == "schema"
    assert any(item["path"] == "steps" for item in error.diagnostic["errors"])


def test_order_refund_reply_survives_omitted_clarification_fields(tmp_path):
    fixture = Path(__file__).with_name("fixtures") / "order_refund_analysis_missing_clarification.json"
    body = json.loads(fixture.read_text(encoding="utf-8"))
    assert "needs_clarification" not in body and "question" not in body
    step_addresses = ["G6", "G16", "H16", "H6", "I5", "I5"]
    issue_addresses = ["I5", "B17", "B23", "F21"]
    sent = []

    def sender(url, request, headers, timeout):
        sent.append(True)
        data = json.loads(json.loads(request)["messages"][1]["content"])
        evidence = {cell["address"]: cell["evidence_id"] for cell in data["observations"]}
        # Replay the original text against fresh observations, whose IDs vary
        # every time the service reads a sheet.
        reply = dict(body)
        for key, addresses in (("steps", step_addresses), ("issues", issue_addresses)):
            reply[key] = [
                dict(item, target_evidence_id=evidence[address])
                for item, address in zip(body[key], addresses, strict=True)
            ]
        return _envelope(json.dumps(reply))

    model = OpenAICompatibleModel(SETTINGS, sender=sender)
    service = LocalTaskService(FakeCells(), model=model)
    try:
        pending = service.propose(**fields(tmp_path, goal="对账订单与退款流水", area="B5:I23", result="I5"))
        service.confirm(pending["draft"]["token"])
        service.set_cloud(True)
        service.read(list(dict.fromkeys(step_addresses + issue_addresses)))
        result = service.analyze()
    finally:
        service.close()

    assert result["needs_clarification"] is False
    assert result["question"] == ""
    assert result["diagnostics_status"] == "PROVIDED"
    assert result["analysis_source"] == "OFFLINE_TEST" and result["task_completed"] is False
    assert [step["target_address"] for step in result["steps"]] == step_addresses
    assert [step["text"] for step in result["steps"]] == [step["text"] for step in body["steps"]]
    assert [issue["target_address"] for issue in result["issues"]] == issue_addresses
    assert [issue["reason"] for issue in result["issues"]] == [issue["reason"] for issue in body["issues"]]
    assert sent == [True]


@pytest.mark.parametrize("fields", [
    {"steps": [], "issues": []},
    {"needs_clarification": True},
    {"question": "请确认退款截止日期"},
])
def test_ambiguous_missing_clarification_fields_still_rejected(fields):
    body = json.loads(_advice())
    del body["needs_clarification"], body["question"]
    body.update(fields)
    error = _error(lambda *args: _envelope(json.dumps(body)))
    assert error.diagnostic["stage"] == "schema"


def test_recovered_advice_still_needs_current_evidence():
    body = json.loads(_advice())
    del body["needs_clarification"], body["question"]
    body["steps"][0]["target_evidence_id"] = "00000000-0000-4000-8000-000000000999"
    error = _error(lambda *args: _envelope(json.dumps(body)))
    assert error.diagnostic == {"stage": "evidence", "reason": "unknown_evidence", "target": "steps"}


def test_schema_type_error_path():
    error = _error(lambda *args: _envelope(_advice(steps=SECRET)))
    assert error.diagnostic["stage"] == "schema"
    assert any(item["path"] == "steps" for item in error.diagnostic["errors"])
    assert SECRET not in _diagnostic(error)


def test_schema_blank_field_path():
    error = _error(lambda *args: _envelope(_advice(summary="   ")))
    assert error.diagnostic["stage"] == "schema"
    assert any(item["path"] == "summary" for item in error.diagnostic["errors"])


def test_unknown_field_is_placeholder_without_leak():
    error = _error(lambda *args: _envelope(_advice(TEST_SECRET_FIELD=SECRET)))
    assert error.diagnostic["stage"] == "schema"
    assert any("<unknown_field>" in item["path"] for item in error.diagnostic["errors"])
    assert "TEST_SECRET_FIELD" not in _diagnostic(error)
    assert SECRET not in _diagnostic(error)


def test_truncated_json_is_json_parse():
    error = _error(lambda *args: _envelope('{"summary":"x","hint":"y","steps":['))
    assert error.diagnostic == {"stage": "json_parse"}


def test_root_clarification_missing_question():
    error = _error(lambda *args: _envelope(_advice(steps=[], needs_clarification=True, question="")))
    assert error.diagnostic["stage"] == "schema"
    assert error.diagnostic["codes"] == ["clarification_missing_question"]
    assert error.diagnostic["shape"]["step_count"] == 0
    assert error.diagnostic["shape"]["question_nonempty"] is False


def test_root_clarification_with_steps_keeps_only_the_question():
    issue = {"target_evidence_id": EVID, "issue_type": "疑点",
             "reason": "r", "impact": "i", "uncertainty": "u"}
    result = _call(lambda *args: _envelope(_advice(needs_clarification=True,
                                                 question="请确认范围", issues=[issue])))
    assert result["needs_clarification"] is True
    assert result["question"] == "请确认范围"
    assert result["steps"] == [] and result["issues"] is None
    assert result["summary"] == result["hint"] == "需要先确认一个问题。"


def test_root_clarification_with_steps_and_blank_question_is_rejected():
    error = _error(lambda *args: _envelope(_advice(needs_clarification=True, question="   ")))
    assert error.diagnostic["stage"] == "schema"
    assert error.diagnostic["shape"]["step_count"] == 1
    assert error.diagnostic["shape"]["question_blank"] is True


def test_root_analysis_without_steps():
    error = _error(lambda *args: _envelope(_advice(steps=[], needs_clarification=False, question="")))
    assert error.diagnostic["stage"] == "schema"
    assert error.diagnostic["codes"] == ["analysis_without_steps"]
    assert error.diagnostic["shape"]["step_count"] == 0


def test_root_analysis_with_question():
    question = "SECRET_QUESTION_VALUE"
    error = _error(lambda *args: _envelope(_advice(question=question, needs_clarification=False)))
    assert error.diagnostic["stage"] == "schema"
    assert error.diagnostic["codes"] == ["analysis_with_question"]
    assert error.diagnostic["shape"]["question_nonempty"] is True
    assert question not in _diagnostic(error) and question not in repr(error)


def test_root_analysis_with_blank_question():
    error = _error(lambda *args: _envelope(_advice(question="   ", needs_clarification=False)))
    assert error.diagnostic["codes"] == ["analysis_with_question"]
    assert error.diagnostic["shape"]["question_nonempty"] is True
    assert error.diagnostic["shape"]["question_blank"] is True


def test_root_clarification_with_blank_question():
    error = _error(lambda *args: _envelope(_advice(steps=[], needs_clarification=True, question="   ")))
    assert error.diagnostic["codes"] == ["clarification_missing_question"]
    assert error.diagnostic["shape"]["question_blank"] is True
    assert error.diagnostic["shape"]["question_nonempty"] is True


def test_legal_clarification_shape_succeeds():
    result = _call(lambda *args: _envelope(_advice(steps=[], needs_clarification=True, question="请确认范围")))
    assert result["needs_clarification"] is True
    assert result["steps"] == []


def test_unknown_evidence_diagnostic_without_ids():
    issue = {"target_evidence_id": "00000000-0000-4000-8000-000000000999",
             "issue_type": "疑点", "reason": "r", "impact": "i", "uncertainty": "u"}
    error = _error(lambda *args: _envelope(_advice(issues=[issue])))
    assert error.diagnostic == {"stage": "evidence", "reason": "unknown_evidence", "target": "issues"}
    assert "000000000999" not in _diagnostic(error)


def test_address_mismatch_diagnostic_without_address():
    issue = {"target_evidence_id": EVID, "target_address": "B3", "issue_type": "疑点",
             "reason": "r", "impact": "i", "uncertainty": "u"}
    error = _error(lambda *args: _envelope(_advice(issues=[issue])))
    assert error.diagnostic == {"stage": "evidence", "reason": "address_mismatch", "target": "issues"}
    assert "B3" not in _diagnostic(error)


def test_transport_unknown_is_preserved_without_secret():
    error = _error(lambda *args: (_ for _ in ()).throw(URLError(SECRET)))
    assert error.code == "MODEL_TRANSPORT"
    assert error.request_sent == "UNKNOWN"
    assert SECRET not in str(error) and SECRET not in repr(error)


def test_observation_json_fails_before_send():
    called = []
    def sender(*args):
        called.append(True)
        return b"{}"
    error = _error(sender, observations=("{bad",))
    assert error.code == "MODEL_RESPONSE_INVALID"
    assert error.request_sent is False
    assert error.diagnostic == {"stage": "observation_json"}
    assert called == []


def test_d10_observation_shape_is_accepted_with_valid_response():
    observations = (
        json.dumps({"evidence_id": "00000000-0000-4000-8000-000000000604", "address": "B4",
                    "cell_type": "number", "value": 100, "formula": None, "is_error": False}),
        json.dumps({"evidence_id": "00000000-0000-4000-8000-000000000605", "address": "B5",
                    "cell_type": "number", "value": 0, "formula": None, "is_error": False}),
        json.dumps({"evidence_id": "00000000-0000-4000-8000-000000000606", "address": "B6",
                    "cell_type": "error", "value": None, "formula": "=B4/B5", "is_error": True}),
    )
    issue = {"target_evidence_id": "00000000-0000-4000-8000-000000000606",
             "issue_type": "错误值", "reason": "B6为错误值", "impact": "比例不可计算",
             "uncertainty": "具体错误类型未导出"}
    body = _advice(steps=[{"text": "检查B6", "target_evidence_id": "00000000-0000-4000-8000-000000000606",
                           "done_when": "重新观察B6"}], issues=[issue])
    # This is a constructed valid response used only to check input shape, not D10's real response.
    result = _call(lambda *args: _envelope(body), observations)
    assert result["issues"][0]["target_evidence_id"].endswith("0606")
