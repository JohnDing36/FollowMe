"""Tests for TaskChainManager, HabitMemoryStore, and all 13 new worker/service IPC ops."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from followme_local.habit_memory import DEFAULT_PREVENTION_TIPS, HabitMemoryStore, MAX_HABIT_ENTRIES
from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import DisconnectedModel, LocalRejection, ModelSettings, ModelUnavailable
from followme_local.service import LocalTaskService
from followme_local.task_chains import TaskChainManager, map_window_to_app_category
from followme_local.vision_perception import VisionPerceptionService, _encode_bgra_to_png
from test_local_authority import FakeCells
from tools.local_authority_worker import dispatch


def _fake_vision_service():
    bgra = (b"\x20\x40\xc0\xff" * 80 * 20) + (b"\xf0\xf2\xf5\xff" * 80 * 40)
    png_bytes, w, h = _encode_bgra_to_png(bgra, 80, 60)

    def _cap(hwnd):
        return {
            "hwnd": int(hwnd or 5555),
            "title": "报销单 - WPS 文字",
            "process": "wps.exe",
            "rect": [100, 50, 1100, 650],
            "width": w,
            "height": h,
            "png_bytes": png_bytes,
            "capture_method": "injected",
        }

    return VisionPerceptionService(frame_capturer=_cap)


def test_task_chain_preset_transitions_and_wps_process_mapping():
    mgr = TaskChainManager()
    assert mgr.status() is None

    chain = mgr.create_chain(template="excel_word_browser")
    assert chain["status"] == "active"
    assert chain["current_index"] == 0
    assert [s["app_category"] for s in chain["steps"]] == ["excel", "word", "browser"]
    assert chain["steps"][0]["status"] == "active"
    assert chain["steps"][1]["status"] == "pending"

    # Mapping et.exe -> excel, wps.exe -> word, wpp.exe -> ppt
    assert map_window_to_app_category({"process": "et.exe"}) == "excel"
    assert map_window_to_app_category({"process": "wps.exe"}) == "word"
    assert map_window_to_app_category({"process": "wpp.exe"}) == "ppt"

    # Foreground et.exe matches active step 1 (excel) without stealing focus
    cue1 = mgr.on_foreground_window({"hwnd": 101, "title": "月度销售.xlsx - WPS 表格", "process": "et.exe"})
    assert cue1 is not None
    assert cue1["matched"] is True
    assert cue1["step_index"] == 0
    assert cue1["is_next_handoff"] is False

    # Foreground wps.exe matches immediate next step 2 (word) -> handoff cue
    cue2 = mgr.on_foreground_window({"hwnd": 202, "title": "汇报.docx - WPS 文字", "process": "wps.exe"})
    assert cue2 is not None
    assert cue2["step_index"] == 1
    assert cue2["is_next_handoff"] is True
    assert "步骤 2/3" in cue2["title"]

    # Advance -> step 1 completed, step 2 active
    after_adv = mgr.advance()
    assert after_adv["current_index"] == 1
    assert after_adv["steps"][0]["status"] == "completed"
    assert after_adv["steps"][1]["status"] == "active"

    # Skip step 2 -> step 2 skipped, step 3 (browser) active
    after_skip = mgr.skip()
    assert after_skip["current_index"] == 2
    assert after_skip["steps"][1]["status"] == "skipped"
    assert after_skip["steps"][2]["status"] == "active"

    # Advance final step -> completed
    after_done = mgr.advance()
    assert after_done["status"] == "completed"
    assert after_done["steps"][2]["status"] == "completed"

    # Reset -> returns to step 0 active
    reset_chain = mgr.reset()
    assert reset_chain["status"] == "active"
    assert reset_chain["current_index"] == 0
    assert reset_chain["steps"][0]["status"] == "active"
    assert all(s["status"] == "pending" for s in reset_chain["steps"][1:])


def test_task_chain_custom_steps_and_ppt_mapping():
    mgr = TaskChainManager()
    chain = mgr.create_chain(
        title="表格到演示流",
        steps=[
            {"app_category": "excel", "goal": "核对数据"},
            {"app_category": "ppt", "goal": "粘贴图表到 WPS 演示"},
        ],
    )
    assert chain["title"] == "表格到演示流"
    mgr.advance()
    cue = mgr.on_foreground_window({"hwnd": 303, "title": "答辩.pptx - WPS 演示", "process": "wpp.exe"})
    assert cue is not None and cue["app_category"] == "ppt" and cue["step_number"] == 2


def test_habit_memory_sanitizes_pii_paths_enforces_limit_and_dismiss_clear(tmp_path):
    assert ("excel", "sum_range_omission") in DEFAULT_PREVENTION_TIPS
    store = HabitMemoryStore(tmp_path)

    # Record with accidental PII + Windows/POSIX/UNC paths -> scrubbed before persistence
    entry = store.record(
        "excel",
        "sum_range_omission",
        r"核对 C:\Users\Alice\秘密报表.xlsx 中 联系人：张三 手机：13800138000 金额 ¥9,800.00 的 SUM 范围",
    )
    habit_file = tmp_path / ".followme-local" / "habit-memory.json"
    assert habit_file.is_file()
    raw_disk = habit_file.read_text(encoding="utf-8")

    for forbidden in ("张三", "13800138000", "9,800", r"C:\Users", "Alice", "秘密报表.xlsx"):
        assert forbidden not in raw_disk
        assert forbidden not in entry["prevention_tip"]

    # Reject pure path or PII in category/trigger
    with pytest.raises(ValueError):
        store.record("excel", r"C:\bad\path", "检查公式")
    with pytest.raises(ValueError):
        store.record("excel", "only_path", r"C:\Users\Bob\only.xlsx")

    # Recall & signal matching
    recalled = store.recall("excel", signals=["sum_range"])
    assert len(recalled) == 1
    assert recalled[0]["pattern_id"] == "excel:sum_range_omission"

    # Dismiss hides from recall
    assert store.dismiss("excel:sum_range_omission") is True
    assert store.recall("excel") == []
    assert len(store.list_all()) == 1

    # Max 100 entries cap
    for idx in range(110):
        store.record("excel", f"rule_{idx}", f"通用防错提示序号 {idx}：请先核对公式口径")
    assert len(store.list_all()) <= MAX_HABIT_ENTRIES

    # Clear removes entries and storage file
    store.clear()
    assert store.list_all() == []
    assert store.recall("excel") == []
    assert not habit_file.exists()


def test_habit_memory_blocks_symlink_or_reparse_point(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    store = HabitMemoryStore(tmp_path)
    # Deterministic reparse-point check (works even without Windows SeCreateSymbolicLinkPrivilege)
    real_lstat = os.lstat

    def fake_lstat(path):
        if str(path).endswith(".followme-local"):
            return SimpleNamespace(st_mode=0o040755, st_file_attributes=0x0400)
        return real_lstat(path)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    with pytest.raises(ValueError, match="符号链接|重解析点"):
        store.record("excel", "sum_range_omission", "核对合计公式范围")


def test_worker_cli_simulate_maas_flag(tmp_path, monkeypatch):
    import io
    import sys
    import tools.local_authority_worker as worker

    incoming = io.StringIO(
        json.dumps({"request_id": "1", "op": "STATE", "params": {}}) + "\n"
        + json.dumps({"request_id": "2", "op": "TELEMETRY", "params": {}}) + "\n"
        + json.dumps({"request_id": "3", "op": "CLOSE", "params": {}}) + "\n"
    )
    outgoing = io.StringIO()
    with monkeypatch.context() as mp:
        mp.setattr(sys, "argv", ["worker", "--evidence-root", str(tmp_path), "--simulate-maas"])
        mp.setattr(sys, "stdin", incoming)
        mp.setattr(sys, "stdout", outgoing)
        worker.main()

    replies = [json.loads(line) for line in outgoing.getvalue().splitlines() if line.strip()]
    assert len(replies) == 3 and all(r["ok"] for r in replies)
    assert replies[0]["payload"]["model_status"] == "SIMULATED_OFFLINE"
    assert replies[0]["payload"]["routing_mode"] == "simulate_offline"
    assert replies[1]["payload"]["routing_mode"] == "simulate_offline"


def test_service_routing_mode_preserves_base_model_and_simulation_source(tmp_path):
    # 1. With DisconnectedModel: default fails closed, simulate_offline uses SimulatedMaaSModel, auto restores fail-closed
    svc_disc = LocalTaskService(FakeCells(), evidence_root=tmp_path)
    svc_disc.begin_intent(
        goal="核对合计",
        workbook=str(tmp_path / "book.xlsx"),
        sheet="Sheet1",
        area="B2:B5",
        observe=True,
        cloud=True,
    )
    svc_disc.read()
    with pytest.raises(ModelUnavailable) as err_before:
        svc_disc.analyze()
    assert err_before.value.code == "MODEL_NOT_CONFIGURED"

    sim_res = dispatch(svc_disc, "SET_ROUTING_MODE", {"mode": "simulate_offline"})
    assert sim_res["mode"] == "simulate_offline"
    assert sim_res["model_status"]["state"] == "SIMULATED_OFFLINE"

    analyzed = svc_disc.analyze()
    assert analyzed["analysis_source"] == "OFFLINE_SIMULATION"
    assert analyzed["model_status"] == "SIMULATED_OFFLINE"

    chatted = svc_disc.ask("B5 为什么是 200？")
    assert chatted["analysis_source"] == "OFFLINE_SIMULATION"

    # Toggle back to auto -> original DisconnectedModel restored and fails closed again
    auto_res = dispatch(svc_disc, "SET_ROUTING_MODE", {"mode": "auto"})
    assert auto_res["mode"] == "auto"
    assert auto_res["model_status"]["state"] == "NOT_CONNECTED"
    with pytest.raises(ModelUnavailable):
        svc_disc.analyze()

    # 2. With OpenAICompatibleModel: edge_only blocks cloud without network, auto restores base model
    sent_calls = []

    def sender(url, body, headers, timeout):
        sent_calls.append(json.loads(body))
        data = json.loads(json.loads(body)["messages"][1]["content"])
        ev = data["observations"][-1]["evidence_id"]
        addr = data["observations"][-1]["address"]
        reply = {
            "summary": "测试完成",
            "hint": "检查合计",
            "steps": [{"text": "检查", "target_evidence_id": ev, "target_address": addr, "done_when": "完成"}],
            "needs_clarification": False,
            "question": "",
            "issues": [],
        }
        return json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(reply)}}],
        }).encode("utf-8")

    live_like = OpenAICompatibleModel(
        ModelSettings.from_mapping({
            "MAAS_BASE_URL": "https://example.invalid/v1",
            "MAAS_API_KEY": "fake-key",
            "MAAS_MODEL": "deepseek-v3",
            "MAAS_MODEL_FAST": "qwen-fast",
        }),
        sender=sender,
    )
    svc_live = LocalTaskService(FakeCells(), evidence_root=tmp_path, model=live_like)
    svc_live.begin_intent(
        goal="核对合计",
        workbook=str(tmp_path / "book2.xlsx"),
        sheet="Sheet1",
        area="B2:B5",
        observe=True,
        cloud=True,
    )
    svc_live.read()

    dispatch(svc_live, "SET_ROUTING_MODE", {"mode": "edge_only"})
    with pytest.raises(LocalRejection) as edge_err:
        svc_live.analyze()
    assert edge_err.value.code == "EDGE_ONLY_MODE"
    assert not sent_calls

    dispatch(svc_live, "SET_ROUTING_MODE", {"mode": "force_fast"})
    res_fast = svc_live.analyze()
    assert res_fast["steps"][0]["target_address"] == "B5"
    assert sent_calls[0]["model"] == "qwen-fast"


def test_worker_dispatch_all_13_new_ops_and_watch_foreground_wiring(tmp_path, monkeypatch):
    svc = LocalTaskService(
        FakeCells(),
        evidence_root=tmp_path,
        simulate_offline=True,
        vision_service=_fake_vision_service(),
    )

    # 1. TELEMETRY & SET_ROUTING_MODE
    tel0 = dispatch(svc, "TELEMETRY", {})
    assert tel0["routing_mode"] == "simulate_offline"
    mode_res = dispatch(svc, "SET_ROUTING_MODE", {"mode": "simulate_offline"})
    assert mode_res["model_status"]["state"] == "SIMULATED_OFFLINE"

    # 2. VISION_LOCATE_L2 requires confirmed=True, then records L2 telemetry
    with pytest.raises(LocalRejection) as v_err:
        dispatch(svc, "VISION_LOCATE_L2", {"hwnd": 5555, "goal": "输出为PDF", "confirmed": False, "allow_cloud": False})
    assert v_err.value.code == "VISION_CONSENT_REQUIRED"

    v_res = dispatch(svc, "VISION_LOCATE_L2", {"hwnd": 5555, "goal": "输出为PDF", "confirmed": True, "allow_cloud": False})
    assert v_res["locatable"] is True
    assert v_res["analysis_source"] == "OFFLINE_SIMULATION"
    tel1 = dispatch(svc, "TELEMETRY", {})
    assert tel1["l2_samples"] == 1

    # 3. CHAIN_CREATE / CHAIN_STATUS / CHAIN_ADVANCE / CHAIN_SKIP / CHAIN_RESET
    assert dispatch(svc, "CHAIN_STATUS", {}) == {"chain": None}
    c_created = dispatch(svc, "CHAIN_CREATE", {"title": "", "template": "excel_word_browser", "steps": None})
    assert c_created["current_index"] == 0
    assert dispatch(svc, "CHAIN_STATUS", {})["chain"]["chain_id"] == c_created["chain_id"]
    c_adv = dispatch(svc, "CHAIN_ADVANCE", {})["chain"]
    assert c_adv["current_index"] == 1
    c_skip = dispatch(svc, "CHAIN_SKIP", {})["chain"]
    assert c_skip["current_index"] == 2
    c_rst = dispatch(svc, "CHAIN_RESET", {})["chain"]
    assert c_rst["current_index"] == 0

    # 4. HABIT_RECORD / HABIT_RECALL / HABIT_DISMISS / HABIT_CLEAR
    h_rec = dispatch(svc, "HABIT_RECORD", {
        "app_category": "excel",
        "trigger_kind": "sum_range_omission",
        "prevention_tip": "新增行后请检查 SUM 公式范围",
    })
    pid = h_rec["entry"]["pattern_id"]
    h_recalled = dispatch(svc, "HABIT_RECALL", {"app_category": "excel", "signals": ["sum"]})
    assert len(h_recalled["habits"]) == 1

    # WATCH_FOREGROUND integration injects chain_handoff + habit_tips + records L1 telemetry
    monkeypatch.setattr(
        "followme_local.universal_guide.watch_foreground_desktop",
        lambda: {
            "is_self": False,
            "is_desktop": False,
            "idle_seconds": 1.0,
            "window": {
                "hwnd": 7001,
                "title": "销售明细.xlsx - WPS 表格",
                "process": "et.exe",
                "category": "excel",
                "category_label": "WPS 表格",
            },
            "error_signal": None,
            "quick_controls": [],
            "l1_latency_ms": 14.2,
        },
    )
    fg = dispatch(svc, "WATCH_FOREGROUND", {})
    assert fg["chain_handoff"]["matched"] is True
    assert fg["habit_tips"][0]["pattern_id"] == pid
    tel2 = dispatch(svc, "TELEMETRY", {})
    assert tel2["l1_samples"] >= 1

    assert dispatch(svc, "HABIT_DISMISS", {"pattern_id": pid}) == {"dismissed": True}
    assert dispatch(svc, "HABIT_RECALL", {"app_category": "excel", "signals": []}) == {"habits": []}
    assert dispatch(svc, "HABIT_CLEAR", {}) == {"cleared": True}

    # 5. INSPECT_WPS_WRITER
    monkeypatch.setattr(
        "followme_local.wps_adapter.inspect_wps_writer",
        lambda hwnd: {"hwnd": hwnd, "wps_app": "wps_writer", "source": "UIA_ONLY", "hints": []},
    )
    wps_info = dispatch(svc, "INSPECT_WPS_WRITER", {"hwnd": 8888})
    assert wps_info["hwnd"] == 8888 and wps_info["wps_app"] == "wps_writer"
