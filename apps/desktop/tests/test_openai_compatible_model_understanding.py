"""OpenAICompatibleModel understanding: full production parse chain, offline.

Transport cases inject raw OpenAI-compatible bytes or a transport error and
exercise envelope, finish reason, JSON and schema validation. The service also
validates results from a model double. All requests are offline.
"""
import json
from urllib.error import HTTPError

import pytest

from followme_local.model_client import (
    UNDERSTAND_SYSTEM, OpenAICompatibleModel, TaskUnderstanding,
)
from followme_local.model_port import LocalRejection, ModelSettings, ModelUnavailable
from followme_local.service import LocalTaskService
from test_e19_r1_understanding_context import Grid

ENDPOINT = "https://example.invalid/openai/v1/chat/completions"


def make_settings(**overrides):
    values = dict(MAAS_BASE_URL="https://example.invalid/openai/v1",
                  MAAS_MODEL="offline-test-model",
                  MAAS_API_KEY="not-a-real-test-key")
    values.update(overrides)
    return ModelSettings.from_mapping(values)


def valid_understanding(**changes):
    payload = dict(
        understood=True,
        summary="把家庭开支明细补齐并正确合计",
        constraints=["用户自行操作 Excel"],
        small_goals=[dict(key="expense", text="补齐开支出项", acceptance_keys=["sum"])],
        acceptance=[dict(key="sum", text="合计等于明细之和", source="用户目标要求汇总开支",
                         verify_kind="has_formula", verify_address="B8")],
        questions=[],
        uncertainties=["当前工作表内容尚未观察"],
    )
    payload.update(changes)
    return payload


def reply(content, **choice_changes):
    choice = dict(finish_reason="stop", message=dict(role="assistant", content=content))
    choice.update(choice_changes)
    return json.dumps(dict(choices=[choice]), ensure_ascii=False).encode("utf-8")


def model_with(sender, **settings):
    return OpenAICompatibleModel(make_settings(**settings), sender=sender)


def recorder(result):
    calls = []
    def send(url, body, headers, timeout):
        calls.append(dict(url=url, body=json.loads(body), headers=dict(headers), timeout=timeout))
        if isinstance(result, BaseException):
            raise result
        return result
    return calls, send


def failure(callable_):
    with pytest.raises(ModelUnavailable) as info:
        callable_()
    return info.value


class OpenAICompatibleModelTest:
    """Tests for OpenAICompatibleModel.understand."""

    def test_shared_request_shape_includes_reasoning_effort(self):
        calls, send = recorder(reply(json.dumps(valid_understanding(), ensure_ascii=False)))
        model = model_with(send, MAAS_REASONING_EFFORT="high")
        result = model.understand(goal="整理家庭开支", workbook_context="家庭开支")

        assert result["understood"] is True
        assert result["acceptance"][0]["verify_address"] == "B8"
        assert model.status()["state"] == "TEST_TRANSPORT"
        assert len(calls) == 1
        call = calls[0]
        assert call["url"] == ENDPOINT
        assert call["body"]["max_tokens"] == 4096
        assert call["body"]["stream"] is False
        assert call["body"]["reasoning_effort"] == "high"
        assert call["body"]["messages"][0]["content"] == UNDERSTAND_SYSTEM
        assert call["timeout"] == 30
        request = json.loads(call["body"]["messages"][1]["content"])
        assert request == {"goal": "整理家庭开支", "workbook_context": "家庭开支"}
        assert "not-a-real-test-key" not in json.dumps(result)

    def test_without_configured_effort_no_effort_field_is_sent(self):
        calls, send = recorder(reply(json.dumps(valid_understanding(), ensure_ascii=False)))
        model_with(send).understand(goal="整理家庭开支")
        assert "reasoning_effort" not in calls[0]["body"]

    def test_goal_and_context_are_bounded(self):
        calls, send = recorder(reply(json.dumps(valid_understanding(), ensure_ascii=False)))
        model_with(send).understand(goal="整理开支", workbook_context="表" * 2500)
        request = json.loads(calls[0]["body"]["messages"][1]["content"])
        assert request["workbook_context"] == "表" * 2000

        for invalid_goal in ("   ", "目" * 2001):
            mark = failure(lambda: model_with(send).understand(goal=invalid_goal))
            assert mark.code == "INVALID_GOAL" and mark.request_sent is False
        assert len(calls) == 1          # invalid goal is rejected before send

    def test_missing_field_is_rejected_as_schema(self):
        payload = valid_understanding()
        payload.pop("summary")
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.code == "UNDERSTAND_INVALID"
        assert error.request_sent is True
        assert error.diagnostic["stage"] == "schema"
        paths = [item["path"] for item in error.diagnostic["errors"]]
        assert "summary" in paths

    def test_wrong_type_is_rejected_as_schema(self):
        payload = valid_understanding(understood="yes")
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.diagnostic["stage"] == "schema"
        assert any(item["path"] == "understood" for item in error.diagnostic["errors"])

    def test_truncated_finish_reason_is_reported(self):
        model = model_with(recorder(reply(json.dumps(valid_understanding()),
                                          finish_reason="length"))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.code == "UNDERSTAND_INVALID" and error.request_sent is True
        assert error.diagnostic == {"stage": "finish_reason"}

    def test_oversized_content_is_rejected_by_envelope(self):
        model = model_with(recorder(reply("x" * 14001))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.diagnostic == {"stage": "envelope", "check": "content"}

    def test_invalid_reply_json_is_reported(self):
        model = model_with(recorder(reply("not-a-json-object"))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.diagnostic == {"stage": "json_parse"}

    def test_invalid_envelope_json_is_reported(self):
        model = model_with(recorder(b"{not json")[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.diagnostic == {"stage": "response_json"}

    def test_tool_calls_in_message_are_rejected(self):
        message = dict(role="assistant", content=json.dumps(valid_understanding()),
                       tool_calls=[{"id": "x"}])
        model = model_with(recorder(reply("", message=message))[1])
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.diagnostic == {"stage": "envelope", "check": "tool_calls"}

    def test_transport_failure_is_classified_without_retry(self):
        calls, send = recorder(TimeoutError("no route"))
        model = model_with(send)
        error = failure(lambda: model.understand(goal="整理家庭开支"))
        assert error.code == "MODEL_TRANSPORT" and error.request_sent == "UNKNOWN"
        assert error.diagnostic == {"stage": "transport", "exception_type": "TimeoutError"}
        assert len(calls) == 1          # no automatic retry

    def test_http_error_is_classified(self):
        calls, send = recorder(HTTPError(ENDPOINT, 503, "unavailable", hdrs=None, fp=None))
        error = failure(lambda: model_with(send).understand(goal="整理家庭开支"))
        assert error.code == "MODEL_HTTP_ERROR" and error.request_sent is True
        assert len(calls) == 1

    def test_unknown_acceptance_key_and_address_are_not_published_as_structured_truth(self):
        # Referential integrity is not enforced at parse time (a partial map is
        # still inspectable); downstream completion can never verify it.
        payload = valid_understanding()
        payload["small_goals"][0]["acceptance_keys"] = ["missing"]
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        result = model.understand(goal="整理家庭开支")
        assert result["small_goals"][0]["acceptance_keys"] == ["missing"]

    def test_unclear_goal_requires_a_question(self):
        payload = valid_understanding(understood=False, questions=[])
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        error = failure(lambda: model.understand(goal="帮我看看"))
        assert {"path": "<root>", "error": "unclear_goal_requires_question"} in error.diagnostic["errors"]

    def test_unclear_goal_with_question_is_accepted(self):
        payload = valid_understanding(understood=False, questions=["要汇总哪些列？"])
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        result = model.understand(goal="帮我看看")
        assert result["understood"] is False
        assert result["questions"] == ["要汇总哪些列？"]

    def test_diagnostic_never_echoes_model_text_input_or_key(self):
        payload = dict(understood="yes", summary="PRIVATE_MODEL_TEXT_ABC",
                       constraints=[], small_goals=[], acceptance=[],
                       questions=[], uncertainties=[])
        model = model_with(recorder(reply(json.dumps(payload), ensure_ascii=False))[1])
        error = failure(lambda: model.understand(goal="PRIVATE_GOAL_XYZ"))
        rendered = json.dumps(error.diagnostic, ensure_ascii=False)
        assert "PRIVATE_MODEL_TEXT_ABC" not in rendered
        assert "PRIVATE_GOAL_XYZ" not in rendered
        assert "not-a-real-test-key" not in rendered
        assert set(error.diagnostic) == {"stage", "errors"}

    def test_task_understanding_contract_is_strict(self):
        with pytest.raises(Exception):
            TaskUnderstanding.model_validate(dict(valid_understanding(), extra_field=1))
        parsed = TaskUnderstanding.model_validate(valid_understanding())
        assert parsed.acceptance[0].verify_address == "B8"


class UnderstandingServiceChainTest:
    """Full service chain: injected sender -> parse -> publish (or stay unpublished)."""

    def service(self, tmp_path, model):
        reader = Grid({"A1": {"cell_type": "text", "value": "项目"},
                       "B1": {"cell_type": "text", "value": "金额"}}, used="A1:B1")
        service = LocalTaskService(reader, model=model, evidence_root=tmp_path)
        service.begin_intent(goal="整理家庭开支", workbook=str(tmp_path / "book.xlsx"),
                             sheet="Sheet1", area="A1:B1", observe=True, cloud=True)
        service.read()
        return service

    def test_publishes_only_after_full_parse_chain(self, tmp_path):
        calls, send = recorder(reply(json.dumps(valid_understanding(), ensure_ascii=False)))
        service = self.service(tmp_path, model_with(send))
        reads = service.reader.calls
        result = service.understand()
        assert result["small_goals"][0]["key"] == "expense"
        assert result["acceptance"][0]["verify"]["kind"] == "has_formula"
        assert result["acceptance"][0]["weak"] is True
        assert service.state()["understanding"]["summary"].startswith("把家庭开支")
        assert service.state()["quota"]["used"] == 1
        assert len(calls) == 1
        assert service.reader.calls == reads == 2
        request = json.loads(calls[0]["body"]["messages"][1]["content"])
        assert json.loads(request["workbook_context"])["header"] == ["项目", "金额"]

    def test_invalid_response_never_becomes_understanding(self, tmp_path):
        payload = valid_understanding()
        payload.pop("acceptance")
        model = model_with(recorder(reply(json.dumps(payload)))[1])
        service = self.service(tmp_path, model)
        with pytest.raises(ModelUnavailable) as info:
            service.understand()
        assert info.value.code == "UNDERSTAND_INVALID"
        assert service.state()["understanding"] is None
        assert service.state()["quota"]["used"] == 1
        assert service.state()["quota"]["degraded"]

    def test_response_from_model_double_is_still_revalidated(self, tmp_path):
        class DictDouble:
            def __init__(self, response):
                self.response = response

            def status(self):
                return {"state": "TEST_TRANSPORT", "verified_call": False}

            def understand(self, **request):
                return self.response

        service = self.service(tmp_path, DictDouble(valid_understanding(extra_field=True)))
        with pytest.raises(LocalRejection) as failure:
            service.understand()
        assert failure.value.code == "MODEL_RESPONSE_INVALID"
        assert service.state()["understanding"] is None
