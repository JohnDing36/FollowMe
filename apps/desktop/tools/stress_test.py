"""Executable on-device stress test for FollowMe P0-P2 competition capabilities.

Exercises:
1. LocalPrivacyGateway: >= 500 randomized PII + financial payloads (0 raw leaks, 100% restoration).
2. TieredMaaSRouter + SimulatedMaaSModel + ProtectedModelProxy + TelemetryCollector.
3. VisionPerceptionService: VISION_CONSENT_REQUIRED + L2 offline fallback + proxy vision_l2.
4. TaskChainManager + HabitMemoryStore (in TemporaryDirectory) + WpsWriterAdapter.

Reports p50/p95/p99 latencies (ms), throughput (ops/sec), tracemalloc memory delta,
and overall pass/fail status (exits 0 on pass, non-zero on failure).
"""
from __future__ import annotations

import argparse
import base64
import gc
import json
import math
from pathlib import Path
import random
import sys
import tempfile
import time
import tracemalloc
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
sys.path[:0] = [
    str(ROOT / "src"),
    str(REPO_ROOT / "src"),
    str(ROOT / "tools"),
]

from followme_local.habit_memory import HabitMemoryStore
from followme_local.model_port import LocalRejection
from followme_local.privacy_gateway import LocalPrivacyGateway, PrivacySession
from followme_local.task_chains import TaskChainManager
from followme_local.telemetry import TelemetryCollector
from followme_local.tiered_router import (
    TIER_CLOUD_FAST,
    TIER_CLOUD_STRONG,
    TIER_CLOUD_VISION_L2,
    ProtectedModelProxy,
    SimulatedMaaSModel,
    TieredMaaSRouter,
)
from followme_local.vision_perception import VisionPerceptionService, _encode_bgra_to_png
from followme_local.wps_adapter import inspect_wps_writer

_SYNTHETIC_NAMES = (
    "张明哲",
    "李静雯",
    "王思远",
    "陈嘉琪",
    "刘子昂",
    "赵雅婷",
    "周宇轩",
    "吴佳怡",
    "孙浩然",
    "胡诗涵",
    "林志远",
    "郭晓峰",
    "Alice Chen",
    "Bob Zhang",
)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    pos = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, int(math.ceil(pos)))
    if lo == hi:
        return round(sorted_vals[lo], 3)
    frac = pos - lo
    val = sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac
    return round(val, 3)


def _summarize_latencies(samples_ms: list[float], wall_seconds: float, ops: int) -> dict[str, Any]:
    ordered = sorted(samples_ms)
    total = sum(ordered)
    throughput = round(ops / max(1e-6, wall_seconds), 2)
    return {
        "ops": ops,
        "wall_seconds": round(wall_seconds, 4),
        "throughput_ops_sec": throughput,
        "avg_ms": round(total / max(1, len(ordered)), 3),
        "p50_ms": _percentile(ordered, 50.0),
        "p95_ms": _percentile(ordered, 95.0),
        "p99_ms": _percentile(ordered, 99.0),
        "max_ms": round(ordered[-1], 3) if ordered else 0.0,
    }


def _gen_id_card(rng: random.Random) -> str:
    area = f"{rng.choice(['110105', '310104', '440304', '510107'])}"
    year = rng.randint(1975, 2002)
    month = rng.randint(1, 12)
    day = rng.randint(1, 28)
    seq = rng.randint(100, 999)
    chk = rng.choice("0123456789X")
    return f"{area}{year:04d}{month:02d}{day:02d}{seq:03d}{chk}"


def _gen_phone(rng: random.Random) -> str:
    prefix = rng.choice(("138", "139", "158", "186", "199"))
    return f"{prefix}{rng.randint(10000000, 99999999)}"


def _gen_bank_card(rng: random.Random) -> str:
    return f"6222 0210 0111 {rng.randint(1000, 9999)} {rng.randint(100, 999)}"


def _gen_amount_str(rng: random.Random) -> str:
    style = rng.randint(0, 2)
    whole = rng.randint(120, 88000)
    cents = rng.randint(10, 99)
    if style == 0:
        return f"¥{whole:,}.{cents:02d}"
    if style == 1:
        return f"￥{whole}.{cents:02d}元"
    return f"RMB {whole}.{cents:02d}"


def _stress_privacy_gateway(sample_count: int, rng: random.Random) -> dict[str, Any]:
    gateway = LocalPrivacyGateway()
    latencies_ms: list[float] = []
    raw_leaks = 0
    restoration_failures = 0
    protected_key_mutations = 0
    total_entities_masked = 0

    t_wall0 = time.perf_counter()
    for idx in range(sample_count):
        name = rng.choice(_SYNTHETIC_NAMES)
        phone = _gen_phone(rng)
        id_card = _gen_id_card(rng)
        bank_card = _gen_bank_card(rng)
        amount_txt = _gen_amount_str(rng)
        row_amt = rng.randint(500, 95000)

        payload = {
            "task_instruction": f"核对员工姓名：{name} 的报销与银行卡 {bank_card}",
            "question": f"请确认 {name}（手机 {phone}，身份证 {id_card}）的实发金额 {amount_txt}",
            "observations": [
                {"evidence_id": "ev_h1", "address": "A1", "cell_type": "text", "value": "姓名", "formula": "", "is_error": False},
                {"evidence_id": "ev_h2", "address": "B1", "cell_type": "text", "value": "实收金额", "formula": "", "is_error": False},
                {"evidence_id": "ev_r1", "address": "A2", "cell_type": "text", "value": name, "formula": "", "is_error": False},
                {"evidence_id": "ev_r2", "address": "B2", "cell_type": "number", "value": row_amt, "formula": "", "is_error": False},
            ],
            "target_control": "导出按钮",
        }

        t0 = time.perf_counter()
        session = PrivacySession()
        masked_payload, session = gateway.mask_payload(payload, session)
        wire_str = json.dumps(masked_payload, ensure_ascii=False, allow_nan=False)

        if gateway.contains_raw_sensitive(wire_str, session):
            raw_leaks += 1
        for raw_secret in (name, phone, id_card, bank_card, amount_txt, str(row_amt)):
            if raw_secret in wire_str:
                raw_leaks += 1

        # Simulate cloud model referencing masked placeholders in natural language
        obs_tokens = [
            masked_payload["observations"][2]["value"],
            masked_payload["observations"][3]["value"],
        ]
        simulated_cloud_reply = {
            "summary": f"已核查 {masked_payload['question']}，表格记录为 {obs_tokens[0]} / {obs_tokens[1]}。",
            "hint": f"核对对象 {masked_payload['task_instruction']}。",
            "target_address": "B2",
            "target_control": "导出按钮",
            "evidence_id": "ev_r2",
        }
        restored = gateway.restore_response(simulated_cloud_reply, session, text_fields_only=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(elapsed_ms)

        stats = session.stats()
        total_entities_masked += stats.total_masked

        restored_text = restored["summary"] + "\n" + restored["hint"]
        for expected in (name, phone, id_card, bank_card, amount_txt, str(row_amt)):
            if expected not in restored_text:
                restoration_failures += 1
        if (
            restored["target_address"] != "B2"
            or restored["target_control"] != "导出按钮"
            or restored["evidence_id"] != "ev_r2"
        ):
            protected_key_mutations += 1

    wall_s = time.perf_counter() - t_wall0
    metrics = _summarize_latencies(latencies_ms, wall_s, sample_count)
    metrics.update({
        "raw_leaks": raw_leaks,
        "restoration_failures": restoration_failures,
        "protected_key_mutations": protected_key_mutations,
        "total_entities_masked": total_entities_masked,
        "passed": raw_leaks == 0 and restoration_failures == 0 and protected_key_mutations == 0,
    })
    return metrics


def _stress_tiered_routing_and_telemetry(iterations: int, rng: random.Random) -> dict[str, Any]:
    router = TieredMaaSRouter(routing_mode="auto")
    telemetry = TelemetryCollector(routing_mode="auto")
    proxy = ProtectedModelProxy(
        SimulatedMaaSModel(),
        privacy_gateway=LocalPrivacyGateway(),
        router=router,
        telemetry=telemetry,
    )

    latencies_ms: list[float] = []
    routing_failures = 0
    leak_or_restore_failures = 0

    t_wall0 = time.perf_counter()
    for idx in range(iterations):
        name = rng.choice(_SYNTHETIC_NAMES)
        phone = _gen_phone(rng)
        ev1, ev2, ev3, ev4 = (str(uuid4()) for _ in range(4))
        obs = (
            json.dumps({"evidence_id": ev1, "address": "A1", "cell_type": "text", "value": "姓名", "formula": "", "is_error": False}, ensure_ascii=False),
            json.dumps({"evidence_id": ev2, "address": "B1", "cell_type": "text", "value": "金额", "formula": "", "is_error": False}, ensure_ascii=False),
            json.dumps({"evidence_id": ev3, "address": "A2", "cell_type": "text", "value": name, "formula": "", "is_error": False}, ensure_ascii=False),
            json.dumps({"evidence_id": ev4, "address": "B2", "cell_type": "number", "value": 15800, "formula": "=SUM(B3:B5)", "is_error": False}, ensure_ascii=False),
        )
        light_obs = (
            json.dumps({"evidence_id": ev1, "address": "A1", "cell_type": "text", "value": "项目", "formula": "", "is_error": False}, ensure_ascii=False),
            json.dumps({"evidence_id": ev2, "address": "A2", "cell_type": "text", "value": "办公耗材", "formula": "", "is_error": False}, ensure_ascii=False),
        )

        t0 = time.perf_counter()
        # 1. Lightweight hint -> CLOUD_FAST
        r1 = proxy.analyze(task_instruction="简单提示下一步", authorized_snapshot_json=light_obs)
        if proxy.last_decision is None or proxy.last_decision.tier != TIER_CLOUD_FAST:
            routing_failures += 1

        # 2. Deep reconciliation audit -> CLOUD_STRONG
        r2 = proxy.analyze(
            task_instruction=f"审计并核对联系人：{name} 的对账差异",
            authorized_snapshot_json=obs,
            reconciliation={"old": 208000, "confirmed": 225000, "delta": 17000, "old_cell": "B2"},
        )
        if proxy.last_decision is None or proxy.last_decision.tier != TIER_CLOUD_STRONG:
            routing_failures += 1
        if "summary" not in r2 or "summary" not in r1:
            leak_or_restore_failures += 1

        # 3. Quick Q&A without formulas -> CLOUD_FAST (restores masked phone/name in answer)
        qa_obs = (
            json.dumps({"evidence_id": ev1, "address": "A1", "cell_type": "text", "value": "姓名", "formula": "", "is_error": False}, ensure_ascii=False),
            json.dumps({"evidence_id": ev3, "address": "A2", "cell_type": "text", "value": name, "formula": "", "is_error": False}, ensure_ascii=False),
        )
        r3 = proxy.respond(
            task_instruction="核查联系人",
            authorized_snapshot_json=qa_obs,
            question=f"请确认手机 {phone} 对应记录",
        )
        if proxy.last_decision is None or proxy.last_decision.tier != TIER_CLOUD_FAST:
            routing_failures += 1
        if phone not in r3.get("answer", ""):
            leak_or_restore_failures += 1

        # 4. Understand
        r4 = proxy.understand(
            goal=f"协助联系人：{name} 完成月度核对",
            workbook_context=json.dumps({"state": "existing", "header": ["姓名", "金额"], "rows": [[["A2", name], ["B2", "15800"]]]}, ensure_ascii=False),
        )
        if name not in r4.get("summary", ""):
            leak_or_restore_failures += 1

        # 5. send_tiered universal_quick -> CLOUD_FAST
        b5 = proxy.send_tiered(
            "桌面工作助手",
            json.dumps({"goal": "导出文件", "controls": [{"name": "输出为PDF"}]}, ensure_ascii=False),
            1024,
            task_kind="universal_quick",
        )
        if proxy.last_decision is None or proxy.last_decision.tier != TIER_CLOUD_FAST or not b5:
            routing_failures += 1

        # 6. send_tiered document_review -> CLOUD_STRONG
        b6 = proxy.send_tiered(
            "文档与代码审阅",
            json.dumps({"goal": f"审阅联系人：{name} 的报告", "local_findings": ["待检查"]}, ensure_ascii=False),
            4096,
            task_kind="document_review",
            deep_audit=True,
        )
        if proxy.last_decision is None or proxy.last_decision.tier != TIER_CLOUD_STRONG or not b6:
            routing_failures += 1

        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    wall_s = time.perf_counter() - t_wall0
    snap = telemetry.snapshot()
    expected_requests = iterations * 6
    telemetry_ok = (
        snap["requests_total"] == expected_requests
        and snap["privacy_zero_leak_verified"] is True
        and snap["tier_counts"][TIER_CLOUD_FAST] == iterations * 4
        and snap["tier_counts"][TIER_CLOUD_STRONG] == iterations * 2
        and snap["masking_counts"]["total"] > 0
    )

    metrics = _summarize_latencies(latencies_ms, wall_s, iterations * 6)
    metrics.update({
        "cycles": iterations,
        "requests_total": snap["requests_total"],
        "tier_counts": snap["tier_counts"],
        "tokens_sent": snap["tokens_sent"],
        "tokens_saved": snap["tokens_saved"],
        "masking_total": snap["masking_counts"]["total"],
        "routing_failures": routing_failures,
        "leak_or_restore_failures": leak_or_restore_failures,
        "telemetry_ok": telemetry_ok,
        "passed": routing_failures == 0 and leak_or_restore_failures == 0 and telemetry_ok,
    })
    return metrics


def _stress_vision_l2(iterations: int) -> dict[str, Any]:
    # Pre-build a synthetic 320x180 PNG frame in memory
    w, h = 320, 180
    bgra = (b"\xf4\xf2\xef\xff\x42\x64\xc9\xff" * ((w * h) // 2))
    png_bytes, out_w, out_h = _encode_bgra_to_png(bgra, w, h, max_width=1280)
    png_b64 = base64.b64encode(png_bytes).decode("ascii")

    def _capturer(hwnd: int | None) -> dict[str, Any]:
        return {
            "hwnd": int(hwnd or 7001),
            "title": "核查报告.docx - WPS 文字",
            "process": "wps.exe",
            "rect": [100, 80, 1380, 800],
            "width": out_w,
            "height": out_h,
            "png_bytes": png_bytes,
            "png_b64": png_b64,
            "capture_method": "synthetic_stress",
        }

    svc = VisionPerceptionService(frame_capturer=_capturer)
    telemetry = TelemetryCollector(routing_mode="auto")
    proxy = ProtectedModelProxy(
        SimulatedMaaSModel(),
        privacy_gateway=LocalPrivacyGateway(),
        router=TieredMaaSRouter(routing_mode="auto"),
        telemetry=telemetry,
    )

    latencies_ms: list[float] = []
    consent_failures = 0
    locate_failures = 0

    t_wall0 = time.perf_counter()
    for _ in range(iterations):
        t0 = time.perf_counter()
        # 1. Enforce VISION_CONSENT_REQUIRED when confirmed=False
        try:
            svc.locate_with_vision(hwnd=7001, goal="输出为PDF", confirmed=False, allow_cloud=False)
            consent_failures += 1
        except LocalRejection as exc:
            if exc.code != "VISION_CONSENT_REQUIRED" or exc.request_sent is not False:
                consent_failures += 1

        # 2. Offline deterministic fallback via VisionPerceptionService
        res_off = svc.locate_with_vision(hwnd=7001, goal="输出为PDF", confirmed=True, allow_cloud=False)
        if not res_off.locatable or res_off.analysis_source != "OFFLINE_SIMULATION" or not res_off.geometry:
            locate_failures += 1

        # 3. SimulatedMaaSModel wrapped in ProtectedModelProxy triggers offline fallback in VisionPerceptionService
        res_sim_svc = svc.locate_with_vision(
            hwnd=7001,
            goal="导出为PDF",
            confirmed=True,
            allow_cloud=True,
            model=proxy,
        )
        if not res_sim_svc.locatable or res_sim_svc.analysis_source != "OFFLINE_SIMULATION" or not res_sim_svc.geometry:
            locate_failures += 1

        # 4. Direct ProtectedModelProxy.vision_locate verifies CLOUD_VISION_L2 routing, privacy masking, and telemetry
        res_proxy = proxy.vision_locate(
            goal="定位联系人：张明哲 的导出按钮",
            image_png_b64=png_b64,
            window_title="核查报告.docx - WPS 文字",
            app_label="wps.exe",
        )
        if (
            not res_proxy.get("found")
            or "张明哲" not in res_proxy.get("reason", "")
            or proxy.last_decision is None
            or proxy.last_decision.tier != TIER_CLOUD_VISION_L2
        ):
            locate_failures += 1

        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    wall_s = time.perf_counter() - t_wall0
    snap = telemetry.snapshot()
    metrics = _summarize_latencies(latencies_ms, wall_s, iterations * 4)
    metrics.update({
        "cycles": iterations,
        "consent_failures": consent_failures,
        "locate_failures": locate_failures,
        "l2_telemetry_samples": snap["l2_samples"],
        "passed": consent_failures == 0 and locate_failures == 0 and snap["l2_samples"] == iterations,
    })
    return metrics


def _stress_chains_habits_wps(iterations: int) -> dict[str, Any]:
    latencies_ms: list[float] = []
    chain_failures = 0
    habit_failures = 0
    wps_failures = 0

    fake_controls = [
        {"name": "文件", "control_type": "TabItem", "rect": [10, 30, 70, 60], "enabled": True},
        {"name": "输出为PDF", "control_type": "Button", "rect": [20, 70, 110, 100], "enabled": True},
        {"name": "自动目录", "control_type": "Button", "rect": [120, 70, 210, 100], "enabled": True},
    ]

    def _fake_uia(hwnd: int) -> dict[str, Any]:
        return {
            "window": {
                "hwnd": hwnd,
                "title": "季度核查报告.docx - WPS 文字",
                "process": "wps.exe",
                "category": "word",
                "category_label": "WPS 办公",
            },
            "controls": fake_controls,
            "note": "",
        }

    def _fake_com() -> tuple[Any, str]:
        doc = SimpleNamespace(
            Name="季度核查报告.docx",
            FullName=r"C:\Synthetic\季度核查报告.docx",
            Saved=False,
            ReadOnly=False,
            ComputeStatistics=lambda stat_id: 4 if stat_id == 2 else 1850,
        )
        return SimpleNamespace(ActiveDocument=doc), "KWPS.Application"

    t_wall0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="followme_stress_") as tmp_dir:
        chain_mgr = TaskChainManager()
        habit_store = HabitMemoryStore(evidence_root=tmp_dir)
        habit_file = Path(tmp_dir) / ".followme-local" / "habit-memory.json"

        for idx in range(iterations):
            t0 = time.perf_counter()
            # 1. TaskChainManager cycle
            created = chain_mgr.create_chain(template="excel_word_browser")
            if created["status"] != "active" or len(created["steps"]) != 3:
                chain_failures += 1
            cue1 = chain_mgr.on_foreground_window({"process": "et.exe", "hwnd": 1001, "title": "对账.xlsx - WPS 表格"})
            if not cue1 or cue1["step_number"] != 1:
                chain_failures += 1
            adv1 = chain_mgr.advance()
            if adv1["current_index"] != 1:
                chain_failures += 1
            cue2 = chain_mgr.on_foreground_window({"process": "wps.exe", "hwnd": 1002, "title": "报告.docx - WPS 文字"})
            if not cue2 or cue2["step_number"] != 2:
                chain_failures += 1
            adv2 = chain_mgr.skip()
            if adv2["current_index"] != 2:
                chain_failures += 1
            fin = chain_mgr.advance()
            if fin["status"] != "completed":
                chain_failures += 1
            rst = chain_mgr.reset()
            if not rst or rst["current_index"] != 0 or rst["status"] != "active":
                chain_failures += 1

            # 2. HabitMemoryStore cycle (verify PII/path scrubbing)
            trigger = f"sum_check_{idx % 5}"
            entry = habit_store.record(
                "excel",
                trigger,
                rf"请核对 C:\Secret\财务表.xlsx 中 13800138000 的汇总范围 {idx}",
            )
            if "13800138000" in entry["prevention_tip"] or "C:\\Secret" in entry["prevention_tip"]:
                habit_failures += 1
            recalled = habit_store.recall(app_category="excel", signals=[trigger], limit=3)
            if not recalled:
                habit_failures += 1
            if idx % 10 == 9:
                habit_store.dismiss(entry["pattern_id"])

            # 3. WpsWriterAdapter cycle (alternating COM+UIA and UIA-only)
            use_com = (idx % 2 == 0)
            wps_res = inspect_wps_writer(
                9001 + idx,
                com_getter=_fake_com if use_com else (lambda: None),
                uia_inspector=_fake_uia,
            )
            expected_src = "COM_AND_UIA" if use_com else "UIA_ONLY"
            if (
                not wps_res["is_wps"]
                or wps_res["wps_app"] != "wps_writer"
                or wps_res["source"] != expected_src
                or not wps_res["hints"]
            ):
                wps_failures += 1

            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        # Final persisted habit file zero-PII/zero-path check
        if habit_file.exists():
            raw_json = habit_file.read_text(encoding="utf-8")
            if "13800138000" in raw_json or "C:\\Secret" in raw_json:
                habit_failures += 1
        habit_store.clear()

    wall_s = time.perf_counter() - t_wall0
    metrics = _summarize_latencies(latencies_ms, wall_s, iterations * 3)
    metrics.update({
        "cycles": iterations,
        "chain_failures": chain_failures,
        "habit_failures": habit_failures,
        "wps_failures": wps_failures,
        "passed": chain_failures == 0 and habit_failures == 0 and wps_failures == 0,
    })
    return metrics


def run_stress_test(*, iterations: int = 100, privacy_samples: int | None = None, seed: int = 20261205) -> dict[str, Any]:
    if iterations < 1:
        raise ValueError("iterations must be >= 1")
    effective_privacy_samples = (
        int(privacy_samples) if privacy_samples is not None else max(500, iterations * 5)
    )
    if effective_privacy_samples < 1:
        raise ValueError("privacy_samples must be >= 1")

    rng = random.Random(seed)
    gc.collect()
    tracemalloc.start()
    start_cur, _ = tracemalloc.get_traced_memory()
    t_total0 = time.perf_counter()

    privacy_res = _stress_privacy_gateway(effective_privacy_samples, rng)
    routing_res = _stress_tiered_routing_and_telemetry(iterations, rng)
    vision_res = _stress_vision_l2(iterations)
    p2_res = _stress_chains_habits_wps(iterations)

    total_wall_s = time.perf_counter() - t_total0
    gc.collect()
    end_cur, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    all_passed = bool(
        privacy_res["passed"]
        and routing_res["passed"]
        and vision_res["passed"]
        and p2_res["passed"]
    )
    return {
        "iterations": iterations,
        "privacy_samples": effective_privacy_samples,
        "total_wall_seconds": round(total_wall_s, 4),
        "memory": {
            "start_kb": round(start_cur / 1024.0, 2),
            "end_kb": round(end_cur / 1024.0, 2),
            "retained_delta_kb": round((end_cur - start_cur) / 1024.0, 2),
            "peak_kb": round(peak_bytes / 1024.0, 2),
        },
        "stages": {
            "privacy_gateway": privacy_res,
            "tiered_routing_and_telemetry": routing_res,
            "vision_perception_l2": vision_res,
            "chains_habits_and_wps": p2_res,
        },
        "passed": all_passed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--privacy-samples", type=int, default=None)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--json-out", type=str, default=None)
    args = parser.parse_args(argv)

    report = run_stress_test(
        iterations=args.iterations,
        privacy_samples=args.privacy_samples,
        seed=args.seed,
    )

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[FollowMe On-Device Stress Test] iterations={report['iterations']} "
        f"privacy_samples={report['privacy_samples']} "
        f"wall={report['total_wall_seconds']}s passed={report['passed']}"
    )
    for name, st in report["stages"].items():
        print(
            f"  {name}: passed={st['passed']} ops={st['ops']} "
            f"p50={st['p50_ms']}ms p95={st['p95_ms']}ms p99={st['p99_ms']}ms "
            f"throughput={st['throughput_ops_sec']} ops/s"
        )
    mem = report["memory"]
    print(
        f"  memory(tracemalloc): delta={mem['retained_delta_kb']} KiB "
        f"peak={mem['peak_kb']} KiB"
    )
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
