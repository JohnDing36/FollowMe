"""Unit and integration tests for TieredMaaSRouter, ProtectedModelProxy, SimulatedMaaSModel, TelemetryCollector, and ModelClient extensions."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from followme_local.document_studio import ask_document, review_document
from followme_local.model_client import OpenAICompatibleModel, VisionModelResponse
from followme_local.model_port import LocalRejection, ModelSettings, ModelUnavailable
from followme_local.privacy_gateway import LocalPrivacyGateway
from followme_local.telemetry import TelemetryCollector
from followme_local.tiered_router import (
    ProtectedModelProxy,
    SimulatedMaaSModel,
    TIER_CLOUD_FAST,
    TIER_CLOUD_STRONG,
    TIER_CLOUD_VISION_L2,
    TIER_EDGE_LOCAL,
    TieredMaaSRouter,
)
from followme_local.universal_guide import ask_universal, plan_universal_guidance


def _settings():
    return ModelSettings.from_mapping({
        "MAAS_BASE_URL": "https://example.invalid/v1",
        "MAAS_API_KEY": "not-a-real-key-12345",
        "MAAS_MODEL": "deepseek-v3-strong",
        "MAAS_MODEL_FAST": "qwen2.5-7b-fast",
        "MAAS_MODEL_VISION": "qwen2.5-vl-72b",
    })


def test_model_settings_vision_model_and_env_example():
    settings = _settings()
    assert settings.vision_model == "qwen2.5-vl-72b"
    status = settings.public_status()
    assert status["vision_model"] == "qwen2.5-vl-72b"
    assert "not-a-real-key-12345" not in json.dumps(status)

    env_example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
    assert "MAAS_MODEL_VISION=" in env_example
    assert "MAAS_MODEL_FAST=" in env_example


def test_router_auto_force_and_edge_only_modes():
    settings = _settings()
    router = TieredMaaSRouter("auto")

    # Lightweight tasks -> CLOUD_FAST
    for kind in ("hint", "quick_chat", "understand_simple", "universal_quick", "doc_chat"):
        d = router.select_route(kind, cell_count=10, model_settings=settings)
        assert d.tier == TIER_CLOUD_FAST
        assert d.model_name == "qwen2.5-7b-fast"
        assert d.max_tokens == 1024

    # Deep / complex / large / formula / reconciliation -> CLOUD_STRONG
    for kind in ("analyze_audit", "reconcile_explain", "document_review", "workflow_plan", "universal_plan"):
        d = router.select_route(kind, cell_count=5, model_settings=settings)
        assert d.tier == TIER_CLOUD_STRONG
        assert d.model_name == "deepseek-v3-strong"
        assert d.max_tokens == 4096

    assert router.select_route("hint", cell_count=41, model_settings=settings).tier == TIER_CLOUD_STRONG
    assert router.select_route("hint", cell_count=5, has_formulas=True, model_settings=settings).tier == TIER_CLOUD_STRONG
    assert router.select_route("hint", cell_count=5, has_reconciliation=True, model_settings=settings).tier == TIER_CLOUD_STRONG
    assert router.select_route("hint", cell_count=5, deep_audit=True, model_settings=settings).tier == TIER_CLOUD_STRONG

    # L2 vision -> CLOUD_VISION_L2
    vd = router.select_route("vision_l2", model_settings=settings)
    assert vd.tier == TIER_CLOUD_VISION_L2
    assert vd.model_name == "qwen2.5-vl-72b"

    # Override modes
    router.routing_mode = "force_fast"
    assert router.select_route("analyze_audit", model_settings=settings).tier == TIER_CLOUD_FAST
    assert router.select_route("vision_l2", model_settings=settings).tier == TIER_CLOUD_VISION_L2

    router.routing_mode = "force_strong"
    assert router.select_route("hint", model_settings=settings).tier == TIER_CLOUD_STRONG

    router.routing_mode = "edge_only"
    ed = router.select_route("hint", model_settings=settings)
    assert ed.tier == TIER_EDGE_LOCAL
    assert ed.max_tokens == 0


def test_openai_compatible_model_override_usage_and_vision_locate():
    captured = []

    def sender(url, body, headers, timeout):
        parsed = json.loads(body)
        captured.append(parsed)
        if parsed["model"] == "qwen2.5-vl-72b":
            reply = {"found": True, "label": "导出按钮", "bbox_norm": [120, 40, 260, 95], "confidence": 0.92, "reason": "右上角工具栏"}
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(reply)}}],
                "usage": {"prompt_tokens": 600, "completion_tokens": 45, "total_tokens": 645},
            }).encode("utf-8")
        reply = {
            "understood": True,
            "summary": "快速理解",
            "constraints": [],
            "small_goals": [{"key": "g1", "text": "核对", "acceptance_keys": ["a1"]}],
            "acceptance": [{"key": "a1", "text": "人工核对", "source": "目标", "verify_kind": "review", "verify_address": None}],
            "questions": [],
            "uncertainties": [],
        }
        return json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(reply)}}],
        }).encode("utf-8")

    model = OpenAICompatibleModel(_settings(), sender=sender)
    res = model.understand(goal="快速整理", model_override="qwen2.5-7b-fast")
    assert res["understood"] is True
    assert captured[0]["model"] == "qwen2.5-7b-fast"
    usage1 = model.last_usage()
    assert usage1 is not None and usage1["estimated"] is True and usage1["total_tokens"] > 0

    vis = model.vision_locate(goal="点击导出", image_png_b64="iVBORw0KGgoAAAANSUhEUg==", window_title="WPS")
    assert vis["found"] is True and vis["bbox_norm"] == [120, 40, 260, 95]
    assert captured[1]["model"] == "qwen2.5-vl-72b"
    parts = captured[1]["messages"][1]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert model.last_usage() == {"prompt_tokens": 600, "completion_tokens": 45, "total_tokens": 645, "estimated": False}

    # VisionModelResponse rejects out-of-range bbox
    with pytest.raises(Exception):
        VisionModelResponse.model_validate({"found": True, "label": "X", "bbox_norm": [0, 0, 1200, 50], "confidence": 0.5, "reason": "bad"})


def test_protected_model_proxy_masks_routes_validates_before_restore_and_records_telemetry():
    captured_requests = []

    def sender(url, body, headers, timeout):
        req = json.loads(body)
        captured_requests.append(req)
        user_msg = req["messages"][1]["content"]
        data = json.loads(user_msg)
        obs = data["observations"]
        # Echo masked tokens back from model to test Validate-Then-Restore
        name_tok = obs[2]["value"]
        amt_tok = obs[3]["value"]
        reply = {
            "summary": f"核对 {name_tok} 的金额 {amt_tok}",
            "hint": f"检查 {amt_tok}",
            "steps": [
                {
                    "text": f"确认 {name_tok} 的付款 {amt_tok}",
                    "target_evidence_id": obs[3]["evidence_id"],
                    "target_address": "B2",
                    "done_when": f"确认 {amt_tok} 无误",
                }
            ],
            "needs_clarification": False,
            "question": "",
            "issues": [],
        }
        return json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 180, "completion_tokens": 60, "total_tokens": 240},
        }).encode("utf-8")

    inner = OpenAICompatibleModel(_settings(), sender=sender)
    telemetry = TelemetryCollector()
    proxy = ProtectedModelProxy(inner, privacy_gateway=LocalPrivacyGateway(), router=TieredMaaSRouter("auto"), telemetry=telemetry)

    ev_name = str(uuid4())
    ev_amt = str(uuid4())
    snaps = (
        json.dumps({"evidence_id": str(uuid4()), "address": "A1", "cell_type": "text", "value": "姓名", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": str(uuid4()), "address": "B1", "cell_type": "text", "value": "实收金额", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": ev_name, "address": "A2", "cell_type": "text", "value": "张敏", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": ev_amt, "address": "B2", "cell_type": "number", "value": 9850, "formula": None, "is_error": False}),
    )

    # Lightweight hint -> routes to CLOUD_FAST
    res = proxy.analyze(task_instruction="给联系人：张敏一个简单提示，手机：13800138000", authorized_snapshot_json=snaps)
    assert proxy.last_decision is not None and proxy.last_decision.tier == TIER_CLOUD_FAST
    assert captured_requests[0]["model"] == "qwen2.5-7b-fast"

    # Outbound request has ZERO raw sensitive values
    outbound_str = json.dumps(captured_requests[0], ensure_ascii=False)
    assert "张敏" not in outbound_str
    assert "13800138000" not in outbound_str
    assert "9850" not in outbound_str
    assert "[PRIVACY:NAME_1]" in outbound_str

    # Locally restored response has original values in text fields, structural IDs/addresses intact
    assert "张敏" in res["summary"]
    assert "9850" in res["summary"]
    assert res["steps"][0]["target_evidence_id"] == ev_amt
    assert res["steps"][0]["target_address"] == "B2"

    # Deep audit with formula -> routes to CLOUD_STRONG
    snaps_formula = snaps[:-1] + (
        json.dumps({"evidence_id": ev_amt, "address": "B2", "cell_type": "number", "value": 9850, "formula": "=SUM(B1:B1)", "is_error": False}),
    )
    proxy.analyze(task_instruction="审计异常数据", authorized_snapshot_json=snaps_formula)
    assert proxy.last_decision.tier == TIER_CLOUD_STRONG
    assert captured_requests[1]["model"] == "deepseek-v3-strong"

    snap = telemetry.snapshot()
    assert snap["requests_total"] == 2
    assert snap["tier_counts"][TIER_CLOUD_FAST] == 1
    assert snap["tier_counts"][TIER_CLOUD_STRONG] == 1
    assert snap["tokens_sent"] == 480
    assert snap["tokens_saved"] > 0
    assert snap["masking_counts"]["total"] >= 4
    assert snap["masking_counts"]["restored"] > 0
    assert snap["privacy_zero_leak_verified"] is True
    assert len(snap["recent_events"]) == 2
    # Must be strictly JSON-serializable and contain zero PII or secret keys
    rendered_snap = json.dumps(snap, ensure_ascii=False)
    assert "张敏" not in rendered_snap
    assert "13800138000" not in rendered_snap
    assert "not-a-real-key" not in rendered_snap


def test_validate_then_restore_blocks_invalid_schema_before_restoration():
    def bad_sender(url, body, headers, timeout):
        # Missing required steps & needs_clarification=False -> schema invalid
        bad_reply = {"summary": "bad [PRIVACY:NAME_1]", "hint": "bad", "steps": [], "needs_clarification": False, "question": ""}
        return json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(bad_reply)}}]
        }).encode("utf-8")

    proxy = ProtectedModelProxy(OpenAICompatibleModel(_settings(), sender=bad_sender))
    snaps = (json.dumps({"evidence_id": str(uuid4()), "address": "A1", "cell_type": "text", "value": "姓名：王五", "formula": None, "is_error": False}),)
    with pytest.raises(ModelUnavailable):
        proxy.analyze(task_instruction="测试", authorized_snapshot_json=snaps)

    # Also test inner double returning malformed dict directly
    class BadDouble:
        def status(self):
            return {"state": "TEST_TRANSPORT", "verified_call": False, "model": "bad"}
        def analyze(self, **kw):
            return {"summary": "[PRIVACY:NAME_1]", "hint": "h", "steps": [], "needs_clarification": False, "question": ""}

    proxy2 = ProtectedModelProxy(BadDouble())
    with pytest.raises(LocalRejection) as exc_info:
        proxy2.analyze(task_instruction="联系人：赵六", authorized_snapshot_json=snaps)
    assert exc_info.value.code == "MODEL_RESPONSE_INVALID"


def test_edge_only_mode_blocks_cloud_calls_with_zero_network():
    called = []

    def sender(*args):
        called.append(args)
        raise AssertionError("Network sender must not be called in edge_only mode")

    telemetry = TelemetryCollector()
    proxy = ProtectedModelProxy(
        OpenAICompatibleModel(_settings(), sender=sender),
        router=TieredMaaSRouter("edge_only"),
        telemetry=telemetry,
    )
    snaps = (json.dumps({"evidence_id": str(uuid4()), "address": "A1", "cell_type": "text", "value": "ok", "formula": None, "is_error": False}),)
    with pytest.raises(LocalRejection) as err:
        proxy.analyze(task_instruction="检查", authorized_snapshot_json=snaps)
    assert err.value.code == "EDGE_ONLY_MODE"
    assert err.value.request_sent is False
    assert not called
    assert telemetry.snapshot()["tier_counts"][TIER_EDGE_LOCAL] == 1


def test_simulated_maas_model_and_universal_and_document_direct_send_interception(tmp_path):
    sim = SimulatedMaaSModel()
    assert sim.status()["state"] == "SIMULATED_OFFLINE"
    assert sim.status()["verified_call"] is False

    telemetry = TelemetryCollector()
    proxy = ProtectedModelProxy(sim, telemetry=telemetry)

    # Universal guide & ask via _send interception
    win = {"hwnd": 100, "title": "联系人：张三的报销单", "process": "excel.exe", "category": "excel", "category_label": "Excel 表格"}
    ctrls = [{"name": "导出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [0, 0, 50, 20]}]
    ug = plan_universal_guidance("帮联系人：张三导出 5000元 报表", win, ctrls, model=proxy, allow_cloud=True)
    assert ug["source"] == "OFFLINE_SIMULATION"
    assert "张三" in ug["summary"]
    assert ug["steps"][0]["target_control"] == "导出为PDF"
    # SimulatedMaaSModel must remain unverified even after universal_guide sets _verified
    assert proxy.status()["state"] == "SIMULATED_OFFLINE"
    assert proxy.status()["verified_call"] is False

    ua = ask_universal("导出", win, ctrls, "手机：13800138000 的按钮在哪里？", model=proxy, allow_cloud=True)
    assert ua["source"] == "OFFLINE_SIMULATION"
    assert "13800138000" in ua["answer"]

    # Document studio review & ask via _send interception
    doc_file = tmp_path / "memo.md"
    doc_file.write_text("# 报销清单\n联系人：李四\n手机：13900139000\n金额：¥3,200\n", encoding="utf-8")
    dr = review_document(str(doc_file), "核对联系人：李四的报销", model=proxy, allow_cloud=True)
    assert dr["source"] == "OFFLINE_SIMULATION"
    assert dr["steps"]
    assert "李四" in dr["summary"]

    da = ask_document(str(doc_file), "核对", "金额 ¥3,200 在哪里？", model=proxy, allow_cloud=True)
    assert da["source"] == "OFFLINE_SIMULATION"
    assert "¥3,200" in da["answer"]

    # L2 vision_locate on SimulatedMaaSModel
    vl = proxy.vision_locate(goal="点击保存按钮", image_png_b64="aGVsbG8=")
    assert vl["found"] is True and len(vl["bbox_norm"]) == 4

    snap = telemetry.snapshot()
    assert snap["requests_total"] == 5
    assert snap["masking_counts"]["total"] >= 4
    assert snap["tier_counts"][TIER_CLOUD_VISION_L2] == 1
    assert snap["l2_samples"] == 1
    assert snap["privacy_zero_leak_verified"] is True


def test_local_task_service_with_protected_simulated_model(tmp_path):
    from followme_local.service import LocalTaskService

    class SimpleCells:
        def __init__(self):
            self.cells = {
                "A1": {"cell_type": "text", "value": "姓名"},
                "B1": {"cell_type": "text", "value": "实收金额"},
                "A2": {"cell_type": "text", "value": "陈小花"},
                "B2": {"cell_type": "number", "value": 12800},
            }

        def read_cell(self, ref, stop):
            c = self.cells.get(ref.address, {"cell_type": "blank", "value": None})
            return ref.workbook, ref.sheet, {
                "address": ref.address,
                "cell_type": c["cell_type"],
                "value": c["value"],
                "has_formula": False,
                "formula": None,
                "is_error": False,
                "value2_raw": c["value"],
                "display_text": "" if c["value"] is None else str(c["value"]),
                "error_text": None,
            }

        def close(self):
            pass

    telemetry = TelemetryCollector()
    proxy = ProtectedModelProxy(SimulatedMaaSModel(), telemetry=telemetry)
    service = LocalTaskService(SimpleCells(), model=proxy, evidence_root=tmp_path)
    service.begin_intent(
        goal="核对联系人：陈小花的实收金额 12800元",
        workbook=str(tmp_path / "payroll.xlsx"),
        sheet="Sheet1",
        area="A1:B2",
        observe=True,
        cloud=True,
    )
    service.read()
    understanding = service.understand()
    assert understanding["understood"] is True
    assert "陈小花" in understanding["summary"]

    advice = service.analyze()
    assert advice["model_status"] == "SIMULATED_OFFLINE"
    assert advice["steps"]

    answer = service.ask("12800元 是谁的金额？")
    assert "陈小花" in answer["answer"]

    snap = telemetry.snapshot()
    assert snap["requests_total"] == 3
    assert snap["masking_counts"]["total"] >= 4
    assert snap["privacy_zero_leak_verified"] is True
    assert "陈小花" not in json.dumps(snap, ensure_ascii=False)


def test_unlabeled_question_and_goal_mask_observed_table_names_and_restore():
    captured_requests = []

    def sender(url, body, headers, timeout):
        req = json.loads(body)
        captured_requests.append(req)
        data = json.loads(req["messages"][1]["content"])
        if "goal" in data:
            reply = {
                "understood": True,
                "summary": f"理解目标：{data['goal']}",
                "constraints": [],
                "small_goals": [{"key": "g1", "text": f"核对{data['goal']}", "acceptance_keys": ["a1"]}],
                "acceptance": [{"key": "a1", "text": "人工核验", "source": "目标", "verify_kind": "review", "verify_address": None}],
                "questions": [],
                "uncertainties": [],
            }
        elif "question" in data:
            obs = data["observations"]
            reply = {
                "answer": f"已核对 {data['question']}，对应单元格值为 {obs[3]['value']}",
                "evidence_ids": [obs[2]["evidence_id"], obs[3]["evidence_id"]],
                "needs_clarification": False,
                "question": "",
            }
        else:
            obs = data["observations"]
            reply = {
                "summary": f"分析任务 {data['task']}",
                "hint": f"核对 {obs[2]['value']}",
                "steps": [{
                    "text": f"检查 {obs[2]['value']} 的金额 {obs[3]['value']}",
                    "target_evidence_id": obs[3]["evidence_id"],
                    "target_address": "B2",
                    "done_when": "核对完成",
                }],
                "needs_clarification": False,
                "question": "",
                "issues": [],
            }
        return json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)}}],
        }).encode("utf-8")

    proxy = ProtectedModelProxy(OpenAICompatibleModel(_settings(), sender=sender))
    snaps = (
        json.dumps({"evidence_id": str(uuid4()), "address": "A1", "cell_type": "text", "value": "姓名", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": str(uuid4()), "address": "B1", "cell_type": "text", "value": "销售额", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": str(uuid4()), "address": "A2", "cell_type": "text", "value": "张伟", "formula": None, "is_error": False}),
        json.dumps({"evidence_id": str(uuid4()), "address": "B2", "cell_type": "number", "value": 42000, "formula": None, "is_error": False}),
    )

    # Unlabeled bare name "张伟" in task_instruction, question, and history
    analyzed = proxy.analyze(task_instruction="核对张伟的销售额", authorized_snapshot_json=snaps)
    assert "张伟" not in json.dumps(captured_requests[0], ensure_ascii=False)
    assert "张伟" in analyzed["summary"] and "42000" in analyzed["steps"][0]["text"]

    answered = proxy.respond(
        task_instruction="核对张伟的销售额",
        authorized_snapshot_json=snaps,
        question="请确认张伟的销售额",
        history=({"role": "user", "content": "之前查过张伟"},),
    )
    outbound_respond = json.dumps(captured_requests[1], ensure_ascii=False)
    assert "张伟" not in outbound_respond
    assert "42000" not in outbound_respond
    assert "[PRIVACY:NAME_1]" in outbound_respond
    assert "张伟" in answered["answer"]
    assert "42000" in answered["answer"]

    ctx = json.dumps({
        "state": "existing",
        "sheet": "销售表",
        "header": ["姓名", "销售额"],
        "rows": [[["A2", "张伟"], ["B2", "42000"]]],
        "candidate_total": [],
    }, ensure_ascii=False)
    understood = proxy.understand(goal="核对张伟的数据", workbook_context=ctx)
    outbound_understand = json.dumps(captured_requests[2], ensure_ascii=False)
    assert "张伟" not in outbound_understand
    assert "42000" not in outbound_understand
    assert "张伟" in understood["summary"]


