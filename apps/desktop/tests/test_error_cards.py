"""ErrorCardTest: fixed titles, send-state wording and redaction for model failures."""
import pytest

from followme_ui.error_cards import card_text, describe, redact, stage_label


class ErrorCardTest:
    """Tests for followme_ui.error_cards."""

    def test_redact_drops_non_text_and_truncates(self):
        assert redact(None) == ""
        assert redact("Bearer abcdef") == "Bearer <已隐藏>"
        text = redact("长" * 700)
        assert len(text) < 700 and text.endswith("…（已截断）")

    def test_stage_label_only_maps_known_stages(self):
        assert stage_label({"stage": "schema"}) == "回复结构不符合契约"
        assert stage_label({"stage": "private"}) == ""
        assert stage_label(None) == ""

    def test_understand_card_reports_stage_and_conservative_send_state(self):
        card = describe("UNDERSTAND", "模型返回的目标理解结构无效，未发布",
                        code="UNDERSTAND_INVALID", request_sent=True,
                        diagnostic={"stage": "schema"})
        assert card["title"] == "返回的目标理解结构无效，未发布" or "目标理解" in card["title"]
        assert card["stage"] == "阶段：回复结构不符合契约"
        assert card["external"] == "已发送到模型服务；已发出的请求无法撤回"
        assert "目标尚未理解：AI 协作暂停" in card["data_state"]

        unknown = describe("UNDERSTAND", "x", request_sent="UNKNOWN")
        assert unknown["external"] == "可能已发送；无法确认是否已到达模型服务"

    def test_not_sent_code_is_kept_only_when_transport_says_not_sent(self):
        card = describe("ANALYZE", "配置不可用", code="MODEL_NOT_CONFIGURED",
                        request_sent=False)
        assert card["title"] == "模型未配置，未发送"
        forced = describe("ANALYZE", "配置不可用", code="MODEL_NOT_CONFIGURED",
                          request_sent=True)
        assert forced["title"] != "模型未配置，未发送"

    def test_chat_and_confirmation_cards_never_fake_results(self):
        chat = describe("CHAT", "回答与当前观测不一致", request_sent=None)
        assert chat["title"] == "本次回答未发布"
        assert chat["external"] == "可能已发送；无法确认是否已到达模型服务"
        for op in ("PROPOSE", "CONFIRM"):
            card = describe(op, "任务确认未完成")
            assert card["title"] == "任务确认未完成"
            assert card["external"] == "未发送到模型服务"
        local = describe("UNKNOWN_OP", "x")
        assert local["title"] == "操作未完成"

    def test_card_text_requires_all_fields_and_renders_recovery(self):
        with pytest.raises(ValueError):
            card_text({"title": "t"})
        card = describe("UNDERSTAND", "结构无效", request_sent=False)
        rendered = card_text(card)
        assert rendered.startswith("本次目标理解未完成")
        assert "外发：未发送到模型服务" in rendered
        assert "恢复：" in rendered