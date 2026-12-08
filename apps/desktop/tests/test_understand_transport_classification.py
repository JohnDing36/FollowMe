"""Offline regression for the real send path's failure classification.

No request may leave the machine: the real `_post` case hard-blocks the socket
layer, and every other case injects a sender. Injected exceptions are explicit
sentinels, never evidence about the earlier real failure.
"""
import socket
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools")]

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import ModelSettings, ModelUnavailable
from followme_ui.error_cards import describe, stage_label

FICTIONAL = dict(MAAS_BASE_URL="https://example.invalid/v1", MAAS_MODEL="fictional-model",
                 MAAS_API_KEY="FICTIONAL-NOT-A-REAL-KEY", MAAS_TIMEOUT="5")


class NetworkBlocked(AssertionError):
    """Sentinel: raising this proves we reached the network egress."""


def settings(**overrides):
    values = dict(FICTIONAL)
    values.update(overrides)
    return ModelSettings.from_mapping(values)


def failure(model, **request):
    with pytest.raises(ModelUnavailable) as info:
        model.understand(**request)
    return info.value


def test_real_post_with_blocked_sockets_reports_invalid_port(monkeypatch):
    def block(*args, **kwargs):
        raise NetworkBlocked("egress reached")

    monkeypatch.setattr(socket, "create_connection", block)
    monkeypatch.setattr(socket.socket, "connect", block)
    monkeypatch.setattr(socket.socket, "connect_ex", block)

    # Fictional config, non-numeric port: the connection target is rejected
    # before any socket work. No injected sender: this is the real `_post`.
    model = OpenAICompatibleModel(settings(MAAS_BASE_URL="https://example.invalid:abc/v1"))
    error = failure(model, goal="检查销售表合计", workbook_context="工作表：销售汇总（合成）")

    assert error.code == "MODEL_REQUEST_INVALID"
    assert error.request_sent is False
    assert error.diagnostic == {"stage": "request_url", "exception_type": "InvalidURL"}


def test_opaque_sender_exception_is_unknown_not_not_sent():
    def sender(url, body, headers, timeout):
        raise RuntimeError("sentinel-opaque")

    error = failure(OpenAICompatibleModel(settings(), sender=sender), goal="检查销售表合计")

    assert error.code == "MODEL_TRANSPORT"
    assert error.request_sent == "UNKNOWN"
    assert error.request_sent is not False
    assert error.diagnostic == {"stage": "transport_internal", "exception_type": "RuntimeError"}


def test_os_error_is_unknown():
    def sender(url, body, headers, timeout):
        raise OSError("sentinel-os")

    error = failure(OpenAICompatibleModel(settings(), sender=sender), goal="检查销售表合计")

    assert error.code == "MODEL_TRANSPORT"
    assert error.request_sent == "UNKNOWN"
    assert error.diagnostic == {"stage": "transport", "exception_type": "OSError"}


def test_http_error_means_a_response_was_received():
    from urllib.error import HTTPError

    def sender(url, body, headers, timeout):
        raise HTTPError(url, 503, "sentinel-status", None, None)

    error = failure(OpenAICompatibleModel(settings(), sender=sender), goal="检查销售表合计")

    assert error.code == "MODEL_HTTP_ERROR"
    assert error.request_sent is True
    assert error.diagnostic == {"stage": "http"}


def test_unencodable_request_is_not_sent_and_sender_is_never_called():
    calls = []

    def sender(url, body, headers, timeout):
        calls.append(1)
        raise AssertionError("sender must not run for a local serialization failure")

    error = failure(OpenAICompatibleModel(settings(), sender=sender),
                    goal="x\ud800", workbook_context="")

    assert calls == []
    assert error.code == "MODEL_REQUEST_INVALID"
    assert error.request_sent is False
    assert error.diagnostic == {"stage": "request_serialize", "exception_type": "UnicodeEncodeError"}


def test_safe_diagnostic_keeps_only_fixed_tokens():
    from safe_diagnostic import safe_diagnostic

    cleaned = safe_diagnostic({"stage": "transport_internal", "exception_type": "RuntimeError",
                               "message": "SECRET-BODY", "body": "SECRET"})

    assert cleaned == {"stage": "transport_internal", "exception_type": "RuntimeError"}


def test_error_card_labels_local_request_failure():
    card = describe("UNDERSTAND", "模型服务地址或端口无效，未发送",
                    code="MODEL_REQUEST_INVALID", request_sent=False,
                    diagnostic={"stage": "request_url", "exception_type": "InvalidURL"})

    assert card["title"] == "模型请求地址或内容无效，未发送"
    assert card["stage"] == "阶段：模型地址或端口无效（本地，未发送）"
    assert stage_label({"stage": "request_url"}) == "模型地址或端口无效（本地，未发送）"
    assert card["external"] == "未发送到模型服务"