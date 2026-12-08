"""Fact-based external-send states and redaction for structured failure cards."""
import importlib.util
import io
import json
from pathlib import Path

from followme_local.model_port import LocalRejection, ModelUnavailable
from followme_ui.error_cards import card_text, describe


def _worker():
    path = Path(__file__).resolve().parents[1] / "tools/local_authority_worker.py"
    spec = importlib.util.spec_from_file_location("card_state_worker_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _serve(service, op, params=None):
    module = _worker()
    incoming = io.StringIO(json.dumps(dict(request_id="r1", op=op, params=params or {})) + "\n")
    outgoing = io.StringIO()
    module.serve(service, incoming, outgoing)
    outgoing.seek(0)
    return json.loads(outgoing.readline())


class _Service:
    def __init__(self, failure):
        self.failure = failure

    def analyze(self):
        raise self.failure

    def ask(self, message):
        raise self.failure

    def read(self):
        raise self.failure

    def close(self):
        return dict(state="CLOSED", reader_cleanup="CONFIRMED")


def test_worker_marks_sent_model_failure_as_sent():
    response = _serve(_Service(ModelUnavailable("模型服务返回HTTP 401", request_sent=True)), "ANALYZE")
    assert response["ok"] is False
    assert response["code"] == "MODEL_RESPONSE_REJECTED" and response["request_sent"] is True
    assert "Bearer" not in response["message"]


def test_worker_marks_interrupted_transport_as_unknown():
    response = _serve(_Service(ModelUnavailable("模型连接失败或超时", request_sent="UNKNOWN")), "CHAT",
                      {"message": "q"})
    assert response["code"] == "MODEL_TRANSPORT" and response["request_sent"] == "UNKNOWN"


def test_worker_marks_pre_send_failure_as_not_sent():
    response = _serve(_Service(ModelUnavailable("MaaS尚未启用", request_sent=False)), "ANALYZE")
    assert response["code"] == "MODEL_NOT_SENT" and response["request_sent"] is False


def test_worker_unknown_exception_does_not_echo_provider_text():
    response = _serve(_Service(RuntimeError("provider stack trace")), "ANALYZE")
    assert response["code"] == "LOCAL_UNKNOWN"
    assert response["request_sent"] == "UNKNOWN"
    assert "provider stack trace" not in response["message"]


def test_worker_non_model_read_failure_is_not_sent():
    response = _serve(_Service(ValueError("读取失败")), "READ")
    assert response["ok"] is False and response["request_sent"] is False
    assert response["code"] == "LOCAL_REJECTED"


def test_model_external_state_is_fact_based():
    assert "未发送" in describe("ANALYZE", "x", request_sent=False)["external"]
    sent = describe("ANALYZE", "x", request_sent=True)["external"]
    assert "已发送" in sent and "无法撤回" in sent
    unknown = describe("CHAT", "x", request_sent="UNKNOWN")["external"]
    assert "可能已发送" in unknown and "无法确认" in unknown
    assert "可能已发送" in describe("CHAT", "x")["external"]


def test_non_model_operations_never_claim_model_egress():
    for op in ("READ", "CLOSE", "PAUSE", "RESUME", "REVOKE", "SET_CLOUD", "PROPOSE", "CONFIRM"):
        card = describe(op, "x", request_sent=True)
        assert "已发送到模型服务" not in card["external"], op


def test_redaction_removes_headers_tokens_and_url_userinfo():
    raw = ('HTTP/1.1 401 Unauthorized {"error":"bad"} Authorization: Bearer abc123secret '
           "x-api-key: key-123456 token=abcdef123456 https://user:pass@example.invalid/v1")
    card = describe("ANALYZE", raw, request_sent=True)
    text = card_text(card)
    for secret in ("abc123secret", "key-123456", "abcdef123456", "user:pass", '"error"'):
        assert secret not in text, (secret, text)


def test_unknown_error_does_not_leak_provider_body():
    raw = "HTTP/1.1 500 Internal Server Error {\"detail\":\"provider stack\"}"
    text = card_text(describe("CHAT", raw, request_sent="UNKNOWN"))
    assert "provider stack" not in text
    assert "可能已发送" in text and "无法确认" in text


def test_legacy_two_argument_calls_stay_compatible():
    card = describe("READ", "旧调用")
    assert card["category"] == "READ" and "未发送到模型服务" in card["external"]

def test_worker_prefers_explicit_model_code_over_send_state_fallback():
    response = _serve(_Service(ModelUnavailable("配置无效", request_sent=False,
                                                code="MODEL_NOT_CONFIGURED")), "ANALYZE")
    assert response["code"] == "MODEL_NOT_CONFIGURED"
    assert response["request_sent"] is False


def test_worker_keeps_explicit_local_rejection_code():
    response = _serve(_Service(LocalRejection("没有观测", code="NO_OBSERVATION",
                                              request_sent=False)), "ANALYZE")
    assert response["code"] == "NO_OBSERVATION"
    assert response["request_sent"] is False


def test_worker_model_failure_without_code_still_uses_send_state():
    assert _serve(_Service(ModelUnavailable("x", request_sent=True)), "CHAT",
                  {"message": "q"})["code"] == "MODEL_RESPONSE_REJECTED"
    assert _serve(_Service(ModelUnavailable("x", request_sent=False)), "ANALYZE")["code"] == "MODEL_NOT_SENT"


def test_card_uses_structured_code_for_title_and_recovery():
    card = describe("ANALYZE", "x", code="NO_OBSERVATION", request_sent=False)
    assert card["title"] == "没有可分析的观测，未发送"
    assert any("读取" in action for action in card["actions"])
    assert "未发送" in card["external"]

    mismatch = describe("ANALYZE", "x", code="EVIDENCE_MISMATCH", request_sent=True)
    assert mismatch["title"] == "证据与当前观测不一致，未发布"
    assert "已发送" in mismatch["external"] and "无法撤回" in mismatch["external"]


def test_card_code_does_not_override_non_model_operation():
    card = describe("READ", "x", code="EVIDENCE_MISMATCH", request_sent=False)
    assert card["category"] == "READ" and card["title"] == "本次读取未发布"

def test_not_sent_code_with_unconfirmed_state_stays_conservative():
    card = describe("ANALYZE", "x", code="NO_OBSERVATION", request_sent="UNKNOWN")
    assert card["title"] != "没有可分析的观测，未发送"
    assert "可能已发送" in card["external"]
    assert "无法确认" in card["external"]


def test_not_sent_code_with_confirmed_state_uses_specific_title():
    card = describe("ANALYZE", "x", code="NO_OBSERVATION", request_sent=False)
    assert card["title"] == "没有可分析的观测，未发送"
    assert "未发送" in card["external"]