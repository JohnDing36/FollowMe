import json

import pytest

from followme_server.config import ConfigError, load_config
from followme_server.maas import MaasClient, ModelError


def test_config_defaults_are_safe(monkeypatch):
    for name in ("MAAS_BASE_URL", "MAAS_API_KEY", "MAAS_MODEL", "FOLLOWME_PORT",
                 "FOLLOWME_DB_PATH", "FOLLOWME_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    config = load_config({})

    assert config.port == 8080
    assert config.model_ready is False
    assert config.maas_model == "deepseek-v4.1-flash"
    assert config.max_body == 65536


def test_config_keeps_the_key_out_of_its_repr():
    config = load_config({"MAAS_BASE_URL": "https://maas.example.com/v1/",
                          "MAAS_API_KEY": "secret-value"})

    assert config.maas_base_url == "https://maas.example.com/v1"
    assert "secret-value" not in repr(config)
    assert "secret-value" not in json.dumps(config.public_view(), ensure_ascii=False)


@pytest.mark.parametrize("env, message", [
    ({"FOLLOWME_PORT": "0"}, "FOLLOWME_PORT"),
    ({"FOLLOWME_PORT": "abc"}, "FOLLOWME_PORT"),
    ({"MAAS_BASE_URL": "ftp://host"}, "MAAS_BASE_URL"),
    ({"FOLLOWME_MAX_BODY": "10"}, "FOLLOWME_MAX_BODY"),
])
def test_config_rejects_invalid_values(env, message):
    with pytest.raises(ConfigError) as caught:
        load_config(env)

    assert message in str(caught.value)


def _sender_capture(reply, status=None):
    calls = []

    def sender(url, payload, headers, timeout):
        calls.append({"url": url, "payload": json.loads(payload.decode("utf-8")),
                      "headers": dict(headers), "timeout": timeout})
        if status is not None:
            from urllib.error import HTTPError

            raise HTTPError(url, status, "error", {}, None)
        return json.dumps(reply, ensure_ascii=False).encode("utf-8")

    return sender, calls


def _client(sender):
    config = load_config({
        "MAAS_BASE_URL": "https://maas.example.com/v1",
        "MAAS_API_KEY": "sk-test",
        "MAAS_MODEL": "deepseek-v4.1-flash",
    })
    return MaasClient(config, sender=sender)


def test_client_posts_one_non_streaming_request():
    reply = {"model": "deepseek-v4.1-flash",
             "choices": [{"message": {"content": "已核对第 12 行"}}],
             "usage": {"prompt_tokens": 30, "completion_tokens": 9, "total_tokens": 39}}
    sender, calls = _sender_capture(reply)
    client = _client(sender)

    result = client.chat("核对第 12 行")

    assert result["reply"] == "已核对第 12 行"
    assert result["usage"]["total_tokens"] == 39
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://maas.example.com/v1/chat/completions"
    assert call["payload"]["stream"] is False
    assert call["payload"]["model"] == "deepseek-v4.1-flash"
    assert call["payload"]["messages"][1] == {"role": "user", "content": "核对第 12 行"}
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert call["timeout"] == 30


def test_client_maps_upstream_status_codes():
    sender, _ = _sender_capture({}, status=401)
    with pytest.raises(ModelError) as caught:
        _client(sender).chat("hi")
    assert caught.value.code == "MODEL_UNAUTHORIZED"
    assert caught.value.status == 502

    sender, _ = _sender_capture({}, status=429)
    with pytest.raises(ModelError) as caught:
        _client(sender).chat("hi")
    assert caught.value.code == "MODEL_RATE_LIMITED"
    assert caught.value.status == 429


@pytest.mark.parametrize("reply, code", [
    ({}, "MODEL_EMPTY_CHOICE"),
    ({"choices": []}, "MODEL_EMPTY_CHOICE"),
    ({"choices": [{"message": {"content": "   "}}]}, "MODEL_EMPTY_REPLY"),
])
def test_client_rejects_unusable_replies(reply, code):
    sender, _ = _sender_capture(reply)

    with pytest.raises(ModelError) as caught:
        _client(sender).chat("hi")

    assert caught.value.code == code


def test_client_refuses_to_call_when_unconfigured():
    client = MaasClient(load_config({}))

    with pytest.raises(ModelError) as caught:
        client.chat("hi")

    assert caught.value.code == "MODEL_NOT_CONFIGURED"
