import json

from conftest import decode, request
from followme_server.maas import ModelError

TOKEN = {"x-followme-token": "local-token"}


def test_chat_returns_reply_and_persists_both_turns(app, model):
    response = request(app, "POST", "/api/chat", body={"message": "核对三月运费"})

    assert response.status == 200
    body = decode(response)
    assert body["reply"] == model.reply
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["usage"]["total_tokens"] == 19
    assert body["latency_ms"] == 321
    assert model.calls == ["核对三月运费"]

    history = decode(request(app, "GET", f"/api/sessions/{body['session_id']}/messages"))
    assert [item["role"] for item in history["messages"]] == ["user", "assistant"]
    assert history["messages"][0]["content"] == "核对三月运费"


def test_chat_reuses_the_supplied_session(app):
    first = decode(request(app, "POST", "/api/chat", body={"message": "第一条"}))
    second = decode(request(app, "POST", "/api/chat",
                            body={"message": "第二条", "session_id": first["session_id"]}))

    assert second["session_id"] == first["session_id"]
    history = decode(request(app, "GET", f"/api/sessions/{first['session_id']}/messages"))
    assert len(history["messages"]) == 4


def test_chat_requires_a_message(app):
    response = request(app, "POST", "/api/chat", body={"message": "   "})

    assert response.status == 400
    assert decode(response)["error"]["code"] == "MESSAGE_REQUIRED"


def test_chat_rejects_oversized_message(app):
    response = request(app, "POST", "/api/chat", body={"message": "字" * 4001})

    assert response.status == 400
    assert decode(response)["error"]["code"] == "MESSAGE_TOO_LONG"


def test_chat_rejects_non_json_body(app):
    from followme_server.api import Request

    response = app.handle(Request(method="POST", path="/api/chat", headers={},
                                  body=b"not-json", remote="127.0.0.1"))

    assert response.status == 400
    assert decode(response)["error"]["code"] == "BAD_REQUEST"


def test_chat_token_is_enforced_when_configured(tmp_path, model):
    from conftest import make_config
    from followme_server.api import Application

    guarded = Application(make_config(tmp_path, api_token="local-token"), model=model)

    denied = request(guarded, "POST", "/api/chat", body={"message": "hi"})
    assert denied.status == 401
    assert decode(denied)["error"]["code"] == "UNAUTHORIZED"

    allowed = request(guarded, "POST", "/api/chat", body={"message": "hi"}, headers=TOKEN)
    assert allowed.status == 200


def test_rate_limit_stops_a_runaway_client(tmp_path, model):
    from conftest import make_config
    from followme_server.api import Application

    limited = Application(make_config(tmp_path, rate_limit_per_minute=2), model=model)

    assert request(limited, "POST", "/api/chat", body={"message": "1"}).status == 200
    assert request(limited, "POST", "/api/chat", body={"message": "2"}).status == 200
    blocked = request(limited, "POST", "/api/chat", body={"message": "3"})
    assert blocked.status == 429
    assert blocked.headers["Retry-After"] == "60"
    assert decode(blocked)["error"]["code"] == "RATE_LIMITED"


def test_model_failure_is_classified_not_leaked(config):
    from followme_server.api import Application
    from conftest import StubModel

    failing = StubModel(error=ModelError("模型服务鉴权失败", code="MODEL_UNAUTHORIZED",
                                        status=502, request_sent=True))
    application = Application(config, model=failing)

    response = request(application, "POST", "/api/chat", body={"message": "hi"})

    assert response.status == 502
    body = decode(response)
    assert body["error"]["code"] == "MODEL_UNAUTHORIZED"
    assert body["error"]["request_sent"] is True


def test_oversized_body_is_refused_before_parsing(app):
    from followme_server.api import Request

    huge = b"{" + b"a" * (app.config.max_body + 10)
    response = app.handle(Request(method="POST", path="/api/chat", headers={},
                                  body=huge, remote="127.0.0.1"))

    assert response.status == 413


def test_response_body_carries_utf8_not_escapes(app):
    response = request(app, "POST", "/api/chat", body={"message": "费用核对"})

    raw = response.body.decode("utf-8")
    assert "已收到" in raw
    assert "\\u" not in raw
    assert json.loads(raw)["session_id"]
