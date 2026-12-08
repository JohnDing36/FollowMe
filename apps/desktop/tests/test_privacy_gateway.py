"""Unit and integration tests for LocalPrivacyGateway, PrivacySession, and MaskStats."""
import json
from uuid import uuid4

from followme_local.privacy_gateway import LocalPrivacyGateway, MaskStats, PrivacySession


def test_mask_and_restore_all_five_categories():
    gw = LocalPrivacyGateway()
    raw_text = (
        "联系人：张三，手机：13800138000，座机：010-88886666，"
        "身份证：11010119900101123X，银行卡：6222 0210 0111 2223 333，"
        "实付金额：¥12,345.67（含优惠500元）。"
    )
    masked, session = gw.mask_text(raw_text)

    assert "[PRIVACY:NAME_1]" in masked
    assert "[PRIVACY:PHONE_1]" in masked
    assert "[PRIVACY:PHONE_2]" in masked
    assert "[PRIVACY:ID_1]" in masked
    assert "[PRIVACY:BANK_1]" in masked
    assert "[PRIVACY:AMT_1]" in masked
    assert "[PRIVACY:AMT_2]" in masked
    assert not gw.contains_raw_sensitive(masked, session)

    stats = session.stats()
    assert isinstance(stats, MaskStats)
    assert stats.names == 1
    assert stats.phones == 2
    assert stats.id_cards == 1
    assert stats.bank_cards == 1
    assert stats.amounts == 2
    assert stats.total_masked == 7

    restored = session.restore_text(masked)
    assert restored == raw_text
    assert session.stats().restored_count == 7


def test_labeled_latin_and_legacy_15_digit_id_and_extra_names():
    gw = LocalPrivacyGateway()
    raw = "Name: Alice Johnson, 身份证号: 110101900101123, 经办人王大锤报销RMB 2,500.00"
    masked, session = gw.mask_text(raw, extra_names=["王大锤"])

    assert "Name: [PRIVACY:NAME_2]" in masked
    assert "身份证号: [PRIVACY:ID_1]" in masked
    assert "经办人[PRIVACY:NAME_1]报销" in masked
    assert "[PRIVACY:AMT_1]" in masked
    assert not gw.contains_raw_sensitive(masked, session)
    assert session.restore_text(masked) == raw


def test_plus86_phone_is_not_misclassified_as_bank_card_and_masking_is_idempotent():
    gw = LocalPrivacyGateway()
    raw = "手机号 +86 13912345678，卡号 6228480012345678，金额 $99.50"
    masked_once, session = gw.mask_text(raw)
    assert "[PRIVACY:PHONE_1]" in masked_once
    assert "[PRIVACY:BANK_1]" in masked_once
    assert "[PRIVACY:AMT_1]" in masked_once
    assert not gw.contains_raw_sensitive(masked_once, session)

    masked_twice, _ = gw.mask_text(masked_once, session)
    assert masked_twice == masked_once
    assert session.stats().to_dict() == {
        "names": 0,
        "phones": 1,
        "id_cards": 0,
        "bank_cards": 1,
        "amounts": 1,
        "total_masked": 3,
        "restored_count": 0,
    }


def test_deduplication_across_observations_and_question():
    gw = LocalPrivacyGateway()
    ev_name = str(uuid4())
    ev_amt = str(uuid4())
    obs = [
        {"evidence_id": str(uuid4()), "address": "A1", "cell_type": "text", "value": "员工姓名", "formula": None, "is_error": False},
        {"evidence_id": str(uuid4()), "address": "B1", "cell_type": "text", "value": "实收金额", "formula": None, "is_error": False},
        {"evidence_id": ev_name, "address": "A2", "cell_type": "text", "value": "李四", "formula": None, "is_error": False},
        {"evidence_id": ev_amt, "address": "B2", "cell_type": "number", "value": 8500, "formula": None, "is_error": False},
        {"evidence_id": str(uuid4()), "address": "A3", "cell_type": "text", "value": "合计", "formula": None, "is_error": False},
        {"evidence_id": str(uuid4()), "address": "B3", "cell_type": "number", "value": 8500, "formula": "=SUM(B2:B2)", "is_error": False},
    ]
    payload, session = gw.mask_payload(
        {
            "task": "核对员工姓名：李四的实收金额",
            "observations": obs,
            "question": "为什么 8500元 没计入？",
        },
        extra_names=["李四"],
    )
    masked_obs = payload["observations"]
    assert masked_obs[0]["value"] == "员工姓名"
    assert masked_obs[1]["value"] == "实收金额"
    assert masked_obs[2]["value"] == "[PRIVACY:NAME_1]"
    assert masked_obs[3]["value"] == "[PRIVACY:AMT_1]"
    # Summary keyword "合计" must not be masked as a person name
    assert masked_obs[4]["value"] == "合计"
    # Formula and structural identifiers must remain untouched
    assert masked_obs[5]["formula"] == "=SUM(B2:B2)"
    assert masked_obs[5]["value"] == "[PRIVACY:AMT_1]"
    assert masked_obs[2]["evidence_id"] == ev_name
    assert masked_obs[3]["address"] == "B2"
    # Same name token reused in task instruction
    assert "[PRIVACY:NAME_1]" in payload["task"]
    assert "[PRIVACY:AMT_2]" in payload["question"]
    assert not gw.contains_raw_sensitive(json.dumps(payload, ensure_ascii=False), session)


def test_mask_workbook_context_preserves_non_pii_and_masks_sensitive_rows():
    gw = LocalPrivacyGateway()

    # Plain strings and empty header-only JSON must remain byte-for-byte unchanged
    plain = "家庭开支"
    out_plain, _ = gw.mask_workbook_context(plain)
    assert out_plain == plain

    header_only = json.dumps(
        {"state": "existing", "sheet": "Sheet1", "header": ["项目", "金额"], "rows": [], "candidate_total": []},
        ensure_ascii=False,
    )
    out_header_only, s1 = gw.mask_workbook_context(header_only)
    assert out_header_only == header_only
    assert s1.stats().total_masked == 0

    # Sensitive rows + candidate_total must be masked while preserving formulas & addresses
    sensitive_ctx = json.dumps(
        {
            "state": "existing",
            "sheet": "工资表",
            "header": ["姓名", "工资"],
            "rows": [[["A2", "赵敏"], ["B2", "18500"]]],
            "candidate_total": [
                {"address": "B3", "observed_formula": "=SUM(B2:B2)", "row": [["A3", "合计"], ["B3", "18500"]]}
            ],
        },
        ensure_ascii=False,
    )
    masked_ctx, s2 = gw.mask_workbook_context(sensitive_ctx)
    parsed = json.loads(masked_ctx)
    assert parsed["rows"][0][0] == ["A2", "[PRIVACY:NAME_1]"]
    assert parsed["rows"][0][1] == ["B2", "[PRIVACY:AMT_1]"]
    assert parsed["candidate_total"][0]["observed_formula"] == "=SUM(B2:B2)"
    assert parsed["candidate_total"][0]["row"][0] == ["A3", "合计"]
    assert parsed["candidate_total"][0]["row"][1] == ["B3", "[PRIVACY:AMT_1]"]
    assert not gw.contains_raw_sensitive(masked_ctx, s2)


def test_restore_response_text_fields_only_never_mutates_structural_keys():
    gw = LocalPrivacyGateway()
    session = PrivacySession()
    name_tok = session.register("NAME", "张三")
    amt_tok = session.register("AMOUNT", "¥5,000")
    ev_id = str(uuid4())

    raw_response = {
        "summary": f"发现 {name_tok} 的报销 {amt_tok} 待核验",
        "hint": f"核对 {amt_tok}",
        "steps": [
            {
                "text": f"检查 {name_tok} 对应单元格",
                "target_evidence_id": ev_id,
                "target_address": "B5",
                "target_control": name_tok,  # structural key must NEVER be mutated
                "done_when": f"确认 {amt_tok} 正确",
            }
        ],
        "geometry": {"left": 10, "top": 20, "label": name_tok},
        "formula": f"=SUM(B2:B4)",
    }
    restored = gw.restore_response(raw_response, session, text_fields_only=True)
    assert restored["summary"] == "发现 张三 的报销 ¥5,000 待核验"
    assert restored["hint"] == "核对 ¥5,000"
    assert restored["steps"][0]["text"] == "检查 张三 对应单元格"
    assert restored["steps"][0]["done_when"] == "确认 ¥5,000 正确"
    # Protected keys untouched
    assert restored["steps"][0]["target_evidence_id"] == ev_id
    assert restored["steps"][0]["target_address"] == "B5"
    assert restored["steps"][0]["target_control"] == name_tok
    assert restored["geometry"] == {"left": 10, "top": 20, "label": name_tok}
    # Input dict not mutated in place
    assert raw_response["summary"].startswith("发现 [PRIVACY:")


def test_reconciliation_aggregate_cents_preserved_when_mask_reconciliation_false():
    gw = LocalPrivacyGateway(mask_reconciliation=False)
    payload = {
        "task": "解释对账差额给联系人：张三",
        "observations": [
            {"evidence_id": str(uuid4()), "address": "F5", "cell_type": "text", "value": "订单金额", "formula": None, "is_error": False},
            {"evidence_id": str(uuid4()), "address": "F6", "cell_type": "number", "value": 1000, "formula": None, "is_error": False},
        ],
        "reconciliation": {"amount_unit": "cents", "old": 208000, "confirmed": 225000, "delta": 17000},
    }
    masked, _ = gw.mask_payload(payload)
    assert masked["reconciliation"] == {"amount_unit": "cents", "old": 208000, "confirmed": 225000, "delta": 17000}
    assert masked["observations"][1]["value"] == "[PRIVACY:AMT_1]"
    assert "[PRIVACY:NAME_1]" in masked["task"]
