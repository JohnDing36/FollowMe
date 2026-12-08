"""Tests for privacy gateway, multi-turn history, reasoning_effort, dual auth, and web UI."""
import json

import pytest

from conftest import StubModel, decode, make_config, request
from followme_server.api import Application
from followme_server.config import ConfigError, load_config
from followme_server.maas import MaasClient, ModelError
from followme_server.privacy import PrivacyShield


def test_privacy_shield_masks_all_categories_and_restores_locally():
    shield = PrivacyShield()
    raw = (
        "联系人张三 13800138000，身份证 110101199001011234，"
        "银行卡 6222021234567890123，邮箱 demo@example.com，总额 ¥9,800.50"
    )
    masked, mapping, items = shield.mask(raw)

    for forbidden in (
        "张三",
        "13800138000",
        "110101199001011234",
        "6222021234567890123",
        "demo@example.com",
        "9,800.50",
    ):
        assert forbidden not in masked

    categories = {item["category"] for item in items}
    assert categories == {"姓名", "手机号", "身份证号", "银行卡号", "邮箱", "金额"}
    assert all(token in masked for token in mapping)

    reply_from_cloud = "请核对 [PRIVACY:NAME_1]（[PRIVACY:PHONE_1]）的 [PRIVACY:AMT_1] 汇总公式。"
    restored, hits = shield.restore(reply_from_cloud, mapping)
    assert hits == 3
    assert "张三" in restored
    assert "13800138000" in restored
    assert "¥9,800.50" in restored
    assert "[PRIVACY:" not in restored


def test_chat_masks_pii_outbound_and_in_sqlite_then_restores_reply(tmp_path):
    seen = []

    class EchoModel:
        def chat(self, message, *, history=None, **kwargs):
            seen.append({"message": message, "history": history})
            return {
                "reply": "已核对联系人 [PRIVACY:NAME_1] 的 [PRIVACY:AMT_1]，请将 B5 改为 `=SUM(B2:B4)`。",
                "model": "deepseek-v4.1-flash-1017",
                "usage": {"prompt_tokens": 20, "completion_tokens": 18, "total_tokens": 38},
                "latency_ms": 120,
            }

    app = Application(make_config(tmp_path), model=EchoModel())
    resp = request(
        app,
        "POST",
        "/api/chat",
        body={"message": "帮我检查：联系人张三 13800138000，B5总额¥9,800公式=SUM(B2:B3)"},
    )
    assert resp.status == 200
    body = decode(resp)

    # 1. Outbound message sent to model has zero raw PII
    outbound = seen[0]["message"]
    for raw_pii in ("张三", "13800138000", "9,800"):
        assert raw_pii not in outbound

    # 2. Reply returned to caller is restored locally
    assert "张三" in body["reply"]
    assert "¥9,800" in body["reply"]
    assert body["privacy"]["enabled"] is True
    assert body["privacy"]["masked_count"] == 3
    assert body["privacy"]["restored_count"] == 2
    assert "张三" not in body["privacy"]["masked_preview"]

    # 3. Persisted SQLite history contains zero raw PII
    hist = decode(request(app, "GET", f"/api/sessions/{body['session_id']}/messages"))
    stored_text = json.dumps(hist, ensure_ascii=False)
    for raw_pii in ("张三", "13800138000", "9,800"):
        assert raw_pii not in stored_text

    # 4. Overview counter tracks privacy masking
    overview = decode(request(app, "GET", "/api/overview"))
    assert overview["privacy_gateway"] is True
    assert overview["counters"]["privacy_masked"] == 3


def test_chat_forwards_prior_history_on_multi_turn_session(tmp_path):
    recorded = []

    class RecordingModel:
        def chat(self, message, *, history=None, **kwargs):
            recorded.append({"message": message, "history": history})
            return {
                "reply": f"收到：{message}",
                "model": "deepseek-v4.1-flash-1017",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                "latency_ms": 50,
            }

    app = Application(make_config(tmp_path), model=RecordingModel())
    turn1 = decode(request(app, "POST", "/api/chat", body={"message": "第一轮：B5 公式错误"}))
    turn2 = decode(
        request(
            app,
            "POST",
            "/api/chat",
            body={"message": "第二轮：怎么改成 SUM(B2:B4)", "session_id": turn1["session_id"]},
        )
    )
    assert turn2["session_id"] == turn1["session_id"]
    assert recorded[0]["history"] is None
    assert recorded[1]["history"] == [
        {"role": "user", "content": "第一轮：B5 公式错误"},
        {"role": "assistant", "content": "收到：第一轮：B5 公式错误"},
    ]


def test_failed_model_call_does_not_persist_orphan_user_message(config):
    failing = StubModel(error=ModelError("模型超时", code="MODEL_UNREACHABLE", status=504, request_sent=True))
    app = Application(config, model=failing)

    resp = request(app, "POST", "/api/chat", body={"message": "触发超时"})
    assert resp.status == 504
    overview = decode(request(app, "GET", "/api/overview"))
    assert overview["stats"]["sessions"] == 0
    assert overview["stats"]["messages"] == 0
    assert overview["counters"]["model_errors"] == 1


def test_authorization_bearer_and_custom_token_headers_both_work(tmp_path, model):
    guarded = Application(make_config(tmp_path, api_token="secret-demo-token"), model=model)

    assert request(guarded, "POST", "/api/chat", body={"message": "hi"}).status == 401
    assert (
        request(
            guarded,
            "POST",
            "/api/chat",
            body={"message": "hi"},
            headers={"authorization": "Bearer wrong-token"},
        ).status
        == 401
    )
    assert (
        request(
            guarded,
            "POST",
            "/api/chat",
            body={"message": "hi"},
            headers={"authorization": "Bearer secret-demo-token"},
        ).status
        == 200
    )
    assert (
        request(
            guarded,
            "POST",
            "/api/chat",
            body={"message": "hi"},
            headers={"x-followme-token": "secret-demo-token"},
        ).status
        == 200
    )


def test_maas_client_sends_reasoning_effort_and_history():
    calls = []

    def sender(url, payload, headers, timeout):
        calls.append(json.loads(payload.decode("utf-8")))
        return json.dumps(
            {
                "model": "deepseek-v4.1-flash-1017",
                "choices": [{"message": {"content": "好的，请核对 B5。"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
            ensure_ascii=False,
        ).encode("utf-8")

    cfg_none = load_config(
        {
            "MAAS_BASE_URL": "https://maas.example.com/v1",
            "MAAS_API_KEY": "sk-test",
            "MAAS_MODEL": "deepseek-v4.1-flash-1017",
        }
    )
    MaasClient(cfg_none, sender=sender).chat(
        "第二句",
        history=[{"role": "user", "content": "第一句"}, {"role": "assistant", "content": "第一句回复"}],
    )
    assert calls[0]["reasoning_effort"] == "none"
    assert [m["role"] for m in calls[0]["messages"]] == ["system", "user", "assistant", "user"]

    cfg_default = load_config(
        {
            "MAAS_BASE_URL": "https://maas.example.com/v1",
            "MAAS_API_KEY": "sk-test",
            "MAAS_REASONING_EFFORT": "default",
        }
    )
    MaasClient(cfg_default, sender=sender).chat("测试默认思考")
    assert "reasoning_effort" not in calls[1]

    with pytest.raises(ConfigError):
        load_config({"MAAS_REASONING_EFFORT": "ultra"})


def test_web_console_fixes_layout_renders_markdown_and_uses_no_cdn(app):
    html = request(app, "GET", "/").body.decode("utf-8")
    assert "FollowMe 云端服务" in html
    assert "white-space: nowrap;" in html
    assert "flex-shrink: 0;" in html
    assert "function renderMarkdown(" in html
    assert 'href="/healthz"' in html
    assert 'href="/api/overview"' in html
    assert "隐私脱敏 + SUM 漏算纠错" in html
    assert "https://" not in html
    assert "http://" not in html
