"""Black-box end-to-end acceptance tests for FollowMe National Showcase (P0-P2).

Exercises the real authority worker pipe (`local_authority_worker.dispatch` and
`local_authority_worker.serve` JSON-line protocol) and UI smoke integration
(`TaskSetupWindow` wired through a black-box JSON-line client) with zero real
network calls, zero Excel COM dependency, and zero `%USERPROFILE%\\.followme\\server.env` access.
"""
from __future__ import annotations

from concurrent.futures import Future
import io
import json
from pathlib import Path
from queue import Queue
import struct
import sys
from threading import Thread
import zlib

import pytest
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT / "vendor/baseline/FollowMe/src") not in sys.path:
    sys.path.insert(0, str(ROOT / "vendor/baseline/FollowMe/src"))
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

from followme_local.model_client import OpenAICompatibleModel
from followme_local.model_port import LocalRejection, ModelSettings
from followme_local.service import LocalTaskService
from followme_local.vision_perception import VisionPerceptionService
from followme_ui.excel_demo.protocol import ReadFailure
from followme_ui.local_setup import TaskSetupWindow
from local_authority_worker import dispatch, serve


# ---------------------------------------------------------------------------
# Offline synthetic test doubles (strictly in-memory, zero network / COM)
# ---------------------------------------------------------------------------

class SyntheticSpreadsheetReader:
    """In-memory read-only spreadsheet double containing PII & financial data."""

    def __init__(self, workbook_path: Path, sheet: str = "报销明细") -> None:
        self.workbook_path = str(workbook_path)
        self.sheet = sheet
        self.closed = 0
        self.cells: dict[str, tuple[str, object, str | None]] = {
            "A1": ("text", "姓名", None),
            "B1": ("text", "手机号", None),
            "C1": ("text", "身份证号", None),
            "D1": ("text", "银行卡号", None),
            "E1": ("text", "实收金额", None),
            "A2": ("text", "张伟", None),
            "B2": ("text", "13812345678", None),
            "C2": ("text", "110101199003071234", None),
            "D2": ("text", "6222021001112223333", None),
            "E2": ("number", 18500, None),
        }

    def probe(self):
        return {
            "available": True,
            "workbook": self.workbook_path,
            "sheet": self.sheet,
            "sheets": [self.sheet],
            "spreadsheet_app": "excel",
        }

    def read_cell(self, ref, stop):
        assert not stop.is_set()
        cell_type, value, formula = self.cells.get(ref.address, ("blank", None, None))
        return ref.workbook, ref.sheet, {
            "address": ref.address,
            "cell_type": cell_type,
            "value": value,
            "has_formula": formula is not None,
            "formula": formula,
            "is_error": False,
            "value2_raw": value,
            "display_text": "" if value is None else str(value),
            "error_text": None,
        }

    def locate_cell(self, cell, stop):
        _, _, data = self.read_cell(cell, stop)
        return (
            self.workbook_path,
            self.sheet,
            data,
            {"visible": True, "left": 100, "top": 120, "right": 220, "bottom": 150},
        )

    def locate_target(self, target):
        return {
            "locatable": True,
            "kind": target["kind"],
            "name": target["name"],
            "source": "uia",
            "geometry": {"left": 20, "top": 30, "right": 110, "bottom": 60},
        }

    def workbook_identity(self):
        key = str(Path(self.workbook_path).resolve()).casefold()
        return {"workbook_key": key, "instance": "hwnd:9001", "stamp": "1:1"}

    def active_workbook_key(self):
        return str(Path(self.workbook_path).resolve()).casefold()

    def active_instance(self):
        return "hwnd:9001"

    def active_workbook_stamp(self):
        return "1:1"

    def active_sheet(self):
        return self.sheet

    def used_range(self):
        return "A1:E2"

    def last_change_at(self):
        return 0.0

    def drain_events(self):
        return []

    def drain_closing(self):
        return []

    def clear_events(self):
        pass

    def foreground(self):
        return True

    def close(self):
        self.closed += 1


def _minimal_png_bytes() -> bytes:
    """Create a valid 2x2 RGB PNG strictly in memory (zero disk writes)."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    raw_rows = b"\x00\xff\x00\x00\x00\xff\x00\x00\x00\x00\xff\xff\xff\xff"
    ihdr = struct.pack("!IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw_rows)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _fake_vision_service() -> VisionPerceptionService:
    png = _minimal_png_bytes()

    def capturer(hwnd):
        return {
            "hwnd": int(hwnd or 5555),
            "title": "WPS 文字 - 汇报材料",
            "process": "wps.exe",
            "rect": [100, 100, 900, 600],
            "width": 800,
            "height": 500,
            "png_bytes": png,
            "capture_method": "injected_test_frame",
        }

    return VisionPerceptionService(frame_capturer=capturer)


def _make_base_model(captured_wire: list[dict]):
    """Configured OpenAICompatibleModel with an offline wire-recording sender."""
    settings = ModelSettings.from_mapping({
        "MAAS_BASE_URL": "https://example.invalid/v1",
        "MAAS_API_KEY": "test-only-dummy-key",
        "MAAS_MODEL": "deepseek-v3-strong",
        "MAAS_MODEL_FAST": "qwen2.5-7b-fast",
        "MAAS_MODEL_VISION": "qwen2.5-vl-72b",
    })

    def sender(url, body, headers, timeout):
        req = json.loads(body)
        captured_wire.append(req)
        payload = json.loads(req["messages"][1]["content"])
        obs = payload.get("observations") or []
        name_cell = next((o for o in obs if o.get("address") == "A2"), obs[0])
        amt_cell = next((o for o in obs if o.get("address") == "E2"), obs[-1])
        if "question" in payload:
            reply = {
                "answer": f"已核对 {name_cell['value']} 的金额 {amt_cell['value']}。",
                "evidence_ids": [amt_cell["evidence_id"]],
                "needs_clarification": False,
                "question": "",
            }
        else:
            reply = {
                "summary": f"已审计 {name_cell['value']} 的报销记录，金额 {amt_cell['value']}。",
                "hint": f"核对 {amt_cell['address']} 金额 {amt_cell['value']}。",
                "steps": [
                    {
                        "text": f"确认 {name_cell['value']} 金额 {amt_cell['value']}",
                        "target_evidence_id": amt_cell["evidence_id"],
                        "target_address": amt_cell["address"],
                        "done_when": f"{amt_cell['address']} 已核验",
                    }
                ],
                "needs_clarification": False,
                "question": "",
                "issues": [],
            }
        return json.dumps({
            "choices": [{
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)},
            }],
            "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
        }).encode("utf-8")

    return OpenAICompatibleModel(settings, sender=sender)


def _run_json_pipe(service: LocalTaskService, requests: list[tuple[str, str, dict]]) -> dict[str, dict]:
    """Run a batch of requests black-box through `local_authority_worker.serve`."""
    incoming = io.StringIO()
    outgoing = io.StringIO()
    for rid, op, params in requests:
        incoming.write(json.dumps({"request_id": rid, "op": op, "params": params}, ensure_ascii=False) + "\n")
    incoming.seek(0)
    serve(service, incoming, outgoing)
    outgoing.seek(0)
    responses = [json.loads(line) for line in outgoing.read().splitlines() if line.strip()]
    return {item["request_id"]: item for item in responses}


# ---------------------------------------------------------------------------
# P0: Privacy Gateway + Tiered Routing + Telemetry E2E (via JSON Pipe)
# ---------------------------------------------------------------------------

def test_p0_privacy_tiered_routing_and_telemetry_e2e_via_json_pipe(tmp_path):
    workbook = tmp_path / "sensitive_payroll.xlsx"
    reader = SyntheticSpreadsheetReader(workbook)
    captured_wire: list[dict] = []
    base_model = _make_base_model(captured_wire)
    service = LocalTaskService(
        reader,
        evidence_root=tmp_path / "evidence",
        model=base_model,
        vision_service=_fake_vision_service(),
    )

    pii_values = ("张伟", "13812345678", "110101199003071234", "6222021001112223333", "18500")

    # Phase 1: Offline simulation mode + privacy + tiered routing
    res1 = _run_json_pipe(service, [
        ("r_sim", "SET_ROUTING_MODE", {"mode": "simulate_offline"}),
        ("r_begin", "BEGIN_INTENT", {
            "goal": "核对并审计客户：张伟 手机 13812345678 身份证 110101199003071234 银行卡 6222021001112223333 实收 ¥18,500",
            "workbook": str(workbook),
            "sheet": "报销明细",
            "area": "A1:E2",
            "observe": True,
            "cloud": True,
            "persist": False,
        }),
        ("r_read", "READ", {}),
        ("r_analyze", "ANALYZE", {}),
        ("r_chat", "CHAT", {
            "message": "请确认张伟（13812345678，卡号 6222021001112223333）的实收金额 ¥18,500",
        }),
        ("r_tel1", "TELEMETRY", {}),
    ])

    assert res1["r_sim"]["ok"] is True
    assert res1["r_sim"]["payload"]["mode"] == "simulate_offline"
    assert res1["r_sim"]["payload"]["model_status"]["state"] == "SIMULATED_OFFLINE"

    assert res1["r_begin"]["ok"] is True
    assert res1["r_read"]["ok"] is True
    assert len(res1["r_read"]["payload"]["snapshots"]) == 10

    assert res1["r_analyze"]["ok"] is True
    analyze_payload = res1["r_analyze"]["payload"]
    assert analyze_payload["analysis_source"] == "OFFLINE_SIMULATION"
    assert analyze_payload["model_status"] == "SIMULATED_OFFLINE"
    assert analyze_payload["steps"]
    assert len(captured_wire) == 0  # Base network sender never touched in simulate_offline

    assert res1["r_chat"]["ok"] is True
    chat_payload = res1["r_chat"]["payload"]
    assert chat_payload["analysis_source"] == "OFFLINE_SIMULATION"
    assert "张伟" in chat_payload["answer"] or "18500" in chat_payload["answer"]

    # Telemetry checks: masking counts, zero-leak, token savings, fast vs strong tiers
    assert res1["r_tel1"]["ok"] is True
    tel1 = res1["r_tel1"]["payload"]
    counts = tel1["masking_counts"]
    assert counts["NAME"] > 0
    assert counts["PHONE"] > 0
    assert counts["ID_CARD"] > 0
    assert counts["BANK_CARD"] > 0
    assert counts["AMOUNT"] > 0
    assert counts["total"] > 0
    assert counts["restored"] > 0
    assert tel1["privacy_zero_leak_verified"] is True
    assert tel1["tokens_saved"] > 0
    assert tel1["tier_counts"]["CLOUD_STRONG"] >= 1  # from ANALYZE (deep audit)
    assert tel1["tier_counts"]["CLOUD_FAST"] >= 1    # from CHAT (quick_chat)
    tel1_json = json.dumps(tel1, ensure_ascii=False)
    for secret in pii_values:
        assert secret not in tel1_json

    # Phase 2: edge_only blocks cloud calls with EDGE_ONLY_MODE and request_sent=False
    # Re-create service pipe preserving same active task? Note: serve() calls service.close() in finally,
    # so run edge_only + auto in a continuous single serve() batch using dispatch/serve cleanly:
    res2 = _run_json_pipe(
        LocalTaskService(
            SyntheticSpreadsheetReader(workbook),
            evidence_root=tmp_path / "evidence",
            model=base_model,
            vision_service=_fake_vision_service(),
        ),
        [
            ("r_sim", "SET_ROUTING_MODE", {"mode": "simulate_offline"}),
            ("r_begin", "BEGIN_INTENT", {
                "goal": "核对并审计客户：张伟 手机 13812345678 身份证 110101199003071234 银行卡 6222021001112223333 实收 ¥18,500",
                "workbook": str(workbook),
                "sheet": "报销明细",
                "area": "A1:E2",
                "observe": True,
                "cloud": True,
                "persist": False,
            }),
            ("r_read", "READ", {}),
            ("r_edge", "SET_ROUTING_MODE", {"mode": "edge_only"}),
            ("r_edge_analyze", "ANALYZE", {}),
            ("r_edge_chat", "CHAT", {"message": "edge_only 下不应发送"}),
        ],
    )
    assert res2["r_edge"]["ok"] is True
    assert res2["r_edge_analyze"]["ok"] is False
    assert res2["r_edge_analyze"]["code"] == "EDGE_ONLY_MODE"
    assert res2["r_edge_analyze"]["request_sent"] is False
    assert res2["r_edge_chat"]["ok"] is False
    assert res2["r_edge_chat"]["code"] == "EDGE_ONLY_MODE"
    assert res2["r_edge_chat"]["request_sent"] is False
    assert len(captured_wire) == 0

    # Phase 3: simulate_offline -> edge_only -> auto restores base OpenAICompatibleModel & masks wire
    res3 = _run_json_pipe(
        LocalTaskService(
            SyntheticSpreadsheetReader(workbook),
            evidence_root=tmp_path / "evidence",
            model=base_model,
            vision_service=_fake_vision_service(),
        ),
        [
            ("r_sim", "SET_ROUTING_MODE", {"mode": "simulate_offline"}),
            ("r_begin", "BEGIN_INTENT", {
                "goal": "核对并审计客户：张伟 手机 13812345678 身份证 110101199003071234 银行卡 6222021001112223333 实收 ¥18,500",
                "workbook": str(workbook),
                "sheet": "报销明细",
                "area": "A1:E2",
                "observe": True,
                "cloud": True,
                "persist": False,
            }),
            ("r_read", "READ", {}),
            ("r_edge", "SET_ROUTING_MODE", {"mode": "edge_only"}),
            ("r_auto", "SET_ROUTING_MODE", {"mode": "auto"}),
            ("r_base_analyze", "ANALYZE", {}),
            ("r_tel2", "TELEMETRY", {}),
            ("r_close", "CLOSE", {}),
        ],
    )
    assert res3["r_auto"]["ok"] is True
    assert res3["r_auto"]["payload"]["mode"] == "auto"
    assert res3["r_auto"]["payload"]["model_status"]["state"] == "TEST_TRANSPORT"

    assert res3["r_base_analyze"]["ok"] is True
    base_payload = res3["r_base_analyze"]["payload"]
    assert base_payload["analysis_source"] == "OFFLINE_TEST"
    assert base_payload["model_status"] == "TEST_TRANSPORT"
    assert len(captured_wire) == 1
    wire_str = json.dumps(captured_wire[0], ensure_ascii=False)
    for secret in pii_values:
        assert secret not in wire_str
    assert "[PRIVACY:" in wire_str
    # Restored locally after schema validation
    assert "张伟" in base_payload["summary"]
    assert "18500" in base_payload["summary"]

    assert res3["r_tel2"]["ok"] is True
    assert res3["r_tel2"]["payload"]["privacy_zero_leak_verified"] is True
    assert res3["r_close"]["ok"] is True


# ---------------------------------------------------------------------------
# P1: L1/L2 Consent & Vision E2E (via JSON Pipe)
# ---------------------------------------------------------------------------

def test_p1_l2_vision_consent_and_telemetry_e2e_via_json_pipe(tmp_path):
    reader = SyntheticSpreadsheetReader(tmp_path / "book.xlsx")
    service = LocalTaskService(
        reader,
        evidence_root=tmp_path / "evidence",
        simulate_offline=True,
        vision_service=_fake_vision_service(),
    )

    res = _run_json_pipe(service, [
        ("v_denied", "VISION_LOCATE_L2", {
            "hwnd": 5555,
            "goal": "输出为PDF",
            "confirmed": False,
            "allow_cloud": False,
        }),
        ("t_before", "TELEMETRY", {}),
        ("v_ok", "VISION_LOCATE_L2", {
            "hwnd": 5555,
            "goal": "输出为PDF",
            "confirmed": True,
            "allow_cloud": False,
        }),
        ("t_after", "TELEMETRY", {}),
        ("v_close", "CLOSE", {}),
    ])

    assert res["v_denied"]["ok"] is False
    assert res["v_denied"]["code"] == "VISION_CONSENT_REQUIRED"
    assert res["v_denied"]["request_sent"] is False
    assert res["t_before"]["payload"]["l2_samples"] == 0

    assert res["v_ok"]["ok"] is True
    vis = res["v_ok"]["payload"]
    assert vis["locatable"] is True
    assert vis["analysis_source"] == "OFFLINE_SIMULATION"
    assert vis["native_hwnd"] == 5555
    geom = vis["geometry"]
    assert set(geom) == {"left", "top", "right", "bottom"}
    assert geom["right"] > geom["left"] >= 100
    assert geom["bottom"] > geom["top"] >= 100
    assert len(vis["bbox_norm"]) == 4

    tel = res["t_after"]["payload"]
    assert tel["l2_samples"] == 1
    assert tel["tier_counts"]["CLOUD_VISION_L2"] == 1
    assert res["v_close"]["ok"] is True


# ---------------------------------------------------------------------------
# P2: Cross-App Chain + Habit Memory + WPS Writer E2E (via JSON Pipe)
# ---------------------------------------------------------------------------

def test_p2_chains_habits_and_wps_adapter_e2e_via_json_pipe(tmp_path, monkeypatch):
    reader = SyntheticSpreadsheetReader(tmp_path / "book.xlsx")
    service = LocalTaskService(reader, evidence_root=tmp_path / "evidence", simulate_offline=True)

    # Also test INSPECT_WPS_WRITER with safe fallback hwnd (non-existent -> clean error)
    # and mocked UIA fallback window for wps.exe
    res_missing_hwnd = dispatch(
        LocalTaskService(reader, evidence_root=tmp_path / "ev2"),
        "STATE",
        {},
    )
    assert res_missing_hwnd["state"] == "NO_TASK"

    res_pipe = _run_json_pipe(service, [
        ("c_empty", "CHAIN_STATUS", {}),
        ("c_create", "CHAIN_CREATE", {"title": "", "template": "excel_word_browser", "steps": None}),
        ("c_status", "CHAIN_STATUS", {}),
        ("c_adv", "CHAIN_ADVANCE", {}),
        ("c_skip", "CHAIN_SKIP", {}),
        ("c_rst", "CHAIN_RESET", {}),
        ("h_clean", "HABIT_RECORD", {
            "app_category": "excel",
            "trigger_kind": "sum_range_omission",
            "prevention_tip": "新增明细行后核对 SUM 起止范围",
        }),
        ("h_dirty", "HABIT_RECORD", {
            "app_category": "word",
            "trigger_kind": "export_pdf_check",
            "prevention_tip": r"联系人：张伟 13812345678 核对 C:\Users\demo\report.docx 金额 ¥9,800 再导出PDF",
        }),
        ("h_bad_cat", "HABIT_RECORD", {
            "app_category": r"C:\secret",
            "trigger_kind": "bad",
            "prevention_tip": "不应记录路径类别",
        }),
        ("h_recall_excel", "HABIT_RECALL", {"app_category": "excel", "signals": ["sum"]}),
        ("h_recall_word", "HABIT_RECALL", {"app_category": "word", "signals": ["pdf"]}),
        ("h_invalid_hwnd", "INSPECT_WPS_WRITER", {"hwnd": 99999999}),
        ("c_close", "CLOSE", {}),
    ])

    # Cross-app chain transitions
    assert res_pipe["c_empty"]["payload"] == {"chain": None}
    created = res_pipe["c_create"]["payload"]
    assert created["status"] == "active"
    assert created["current_index"] == 0
    assert [s["app_category"] for s in created["steps"]] == ["excel", "word", "browser"]

    assert res_pipe["c_status"]["payload"]["chain"]["chain_id"] == created["chain_id"]

    adv = res_pipe["c_adv"]["payload"]["chain"]
    assert adv["current_index"] == 1
    assert adv["steps"][0]["status"] == "completed"
    assert adv["steps"][1]["status"] == "active"

    skipped = res_pipe["c_skip"]["payload"]["chain"]
    assert skipped["current_index"] == 2
    assert skipped["steps"][1]["status"] == "skipped"
    assert skipped["steps"][2]["status"] == "active"

    reset = res_pipe["c_rst"]["payload"]["chain"]
    assert reset["current_index"] == 0
    assert [s["status"] for s in reset["steps"]] == ["active", "pending", "pending"]

    # Habit memory scrubbing & blocking
    assert res_pipe["h_clean"]["ok"] is True
    clean_pid = res_pipe["h_clean"]["payload"]["entry"]["pattern_id"]

    assert res_pipe["h_dirty"]["ok"] is True
    dirty_tip = res_pipe["h_dirty"]["payload"]["entry"]["prevention_tip"]
    for forbidden in ("张伟", "13812345678", "9,800", r"C:\Users\demo\report.docx"):
        assert forbidden not in dirty_tip
    assert "[本地路径]" in dirty_tip or "[已脱敏项]" in dirty_tip

    assert res_pipe["h_bad_cat"]["ok"] is False

    excel_habits = res_pipe["h_recall_excel"]["payload"]["habits"]
    assert any(h["pattern_id"] == clean_pid for h in excel_habits)

    word_habits = res_pipe["h_recall_word"]["payload"]["habits"]
    assert len(word_habits) == 1
    assert "13812345678" not in json.dumps(word_habits, ensure_ascii=False)

    # Non-existent HWND returns clean pipe rejection
    assert res_pipe["h_invalid_hwnd"]["ok"] is False
    assert res_pipe["h_invalid_hwnd"]["request_sent"] is False

    # Dismiss and clear via dispatch on a fresh service pointing at same evidence_root
    svc2 = LocalTaskService(reader, evidence_root=tmp_path / "evidence")
    assert dispatch(svc2, "HABIT_DISMISS", {"pattern_id": clean_pid}) == {"dismissed": True}
    recalled_after_dismiss = dispatch(svc2, "HABIT_RECALL", {"app_category": "excel", "signals": []})
    assert all(h["pattern_id"] != clean_pid for h in recalled_after_dismiss["habits"])
    assert dispatch(svc2, "HABIT_CLEAR", {}) == {"cleared": True}
    assert dispatch(svc2, "HABIT_RECALL", {"app_category": None, "signals": []}) == {"habits": []}

    # INSPECT_WPS_WRITER with safe fallback UIA window mock through worker dispatch
    import followme_local.universal_guide as ug
    import followme_local.wps_adapter as wps_mod

    monkeypatch.setattr(
        ug,
        "inspect_window_controls",
        lambda hwnd: {
            "window": {
                "hwnd": hwnd,
                "title": "年度报告.docx - WPS 文字",
                "process": "wps.exe",
                "category": "word",
                "category_label": "WPS 办公",
                "minimized": False,
            },
            "controls": [
                {"name": "输出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [50, 40, 140, 70]},
            ],
            "note": "mocked UIA",
        },
    )
    monkeypatch.setattr(wps_mod, "_default_writer_com_getter", lambda: None)

    wps_res = dispatch(svc2, "INSPECT_WPS_WRITER", {"hwnd": 4321})
    assert wps_res["wps_app"] == "wps_writer"
    assert wps_res["is_wps"] is True
    assert wps_res["source"] == "UIA_ONLY"
    assert any("PDF" in h["title"] for h in wps_res["hints"])
    svc2.close()


# ---------------------------------------------------------------------------
# UI Smoke Integration via Black-Box JSON-Line Pipe (No followme_local in UI)
# ---------------------------------------------------------------------------

class _LinePipeIn:
    def __init__(self, queue: Queue[str]) -> None:
        self._queue = queue

    def readline(self, limit: int = -1) -> str:
        return self._queue.get()


class _LinePipeOut:
    def __init__(self, queue: Queue[str]) -> None:
        self._queue = queue

    def write(self, data: str) -> int:
        self._queue.put(data)
        return len(data)

    def flush(self) -> None:
        pass


class _WorkerPipeClient:
    """Black-box JSON-line pipe client running `local_authority_worker.serve` on an authority thread."""

    def __init__(self, service_factory) -> None:
        self._in_q: Queue[str] = Queue()
        self._out_q: Queue[str] = Queue()
        self._seq = 0
        self._closed = False

        def _worker():
            service = service_factory()
            serve(service, _LinePipeIn(self._in_q), _LinePipeOut(self._out_q))

        self._thread = Thread(target=_worker, name="e2e-authority-worker", daemon=True)
        self._thread.start()

    def request(self, op: str, params: dict | None = None) -> Future:
        future: Future = Future()
        if self._closed:
            future.set_exception(ReadFailure("READING_STOPPED", "closed", request_sent=False))
            return future
        self._seq += 1
        rid = f"req-{self._seq}"
        line = json.dumps({"request_id": rid, "op": op, "params": params or {}}, ensure_ascii=False) + "\n"
        self._in_q.put(line)
        resp_line = self._out_q.get(timeout=10)
        resp = json.loads(resp_line)
        if not resp.get("ok"):
            future.set_exception(
                ReadFailure(
                    resp.get("code") or "LOCAL_UNKNOWN",
                    resp.get("message") or "worker error",
                    request_sent=resp.get("request_sent"),
                    diagnostic=resp.get("diagnostic"),
                )
            )
        else:
            future.set_result(resp["payload"])
        return future

    def close(self) -> Future:
        if self._closed:
            f: Future = Future()
            f.set_result(None)
            return f
        fut = self.request("CLOSE", {})
        self._closed = True
        self._thread.join(timeout=5)
        return fut

    def shutdown(self) -> None:
        if not self._closed:
            self._in_q.put("")
            self._closed = True
            self._thread.join(timeout=5)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def _wait_ui(condition, timeout_ms: int = 5000) -> None:
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < timeout_ms:
        QTest.qWait(10)
    assert condition()


def test_ui_smoke_integration_through_worker_json_pipe(qt_app, tmp_path):
    workbook = tmp_path / "ui_smoke.xlsx"
    captured_wire: list[dict] = []

    def make_service():
        return LocalTaskService(
            SyntheticSpreadsheetReader(workbook),
            evidence_root=tmp_path / "evidence",
            model=_make_base_model(captured_wire),
            vision_service=_fake_vision_service(),
        )

    client = _WorkerPipeClient(make_service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        _wait_ui(lambda: not window._busy)
        window._guardian_timer.stop()

        # 1. Switch routing mode to simulate_offline via TelemetryArchitecturePage -> real worker pipe
        window.e18_nav["telemetry"].click()
        _wait_ui(lambda: isinstance(window._telemetry_snapshot, dict) and "masking_counts" in window._telemetry_snapshot)
        sim_idx = window.telemetry_page.routing_combo.findData("simulate_offline")
        assert sim_idx >= 0
        window.telemetry_page.routing_combo.setCurrentIndex(sim_idx)
        _wait_ui(lambda: window._state.get("model_status") == "SIMULATED_OFFLINE")
        assert window.e18_chip_model.text() == "模型：离线模拟"

        # 2. Propose, confirm, enable cloud, read, analyze & ask via UI -> OFFLINE_SIMULATION
        window.e18_nav["new"].click()
        window.fields["goal"].setText("核对并审计客户：张伟 13812345678 实收金额 ¥18,500")
        window.fields["requirements"].setText("核对姓名与实收金额")
        window.fields["expected"].setText("金额准确无误")
        window.fields["workbook"].setText(str(workbook))
        window.fields["sheet"].setText("报销明细")
        window.fields["area"].setText("A1:E2")
        window.fields["result"].setText("E2")
        window.buttons["propose"].click()
        _wait_ui(lambda: window.buttons["confirm"].isEnabled() and not window._busy)
        window.buttons["confirm"].click()
        _wait_ui(lambda: window.buttons["read"].isEnabled() and not window._busy)
        window.cloud_consent.setChecked(True)
        window.buttons["grant_cloud"].click()
        _wait_ui(lambda: window._state.get("cloud_allowed") is True and not window._busy)
        window.buttons["read"].click()
        _wait_ui(lambda: window.table.rowCount() == 10 and not window._busy)

        window.buttons["analyze"].click()
        _wait_ui(lambda: window._advice is not None and not window._busy)
        assert window._advice["analysis_source"] == "OFFLINE_SIMULATION"
        assert "离线模拟响应（非真实AI）" in window.ai_panel.toPlainText()

        assert window.submit_question("张伟的实收金额 ¥18,500 是多少？") is True
        _wait_ui(lambda: len(window._chat_messages) >= 2 and not window._busy)
        assert "离线模拟响应（非真实AI）" in window._chat_messages[-1]

        # 3. Telemetry page updates cleanly from real worker
        window.refresh_telemetry()
        _wait_ui(lambda: window._telemetry_snapshot.get("requests_total", 0) >= 2)
        assert window._telemetry_snapshot["privacy_zero_leak_verified"] is True
        assert window._telemetry_snapshot["masking_counts"]["total"] > 0

        # 4. Corner ClarifyMiniPopover L2 vision scan -> real worker VISION_LOCATE_L2 -> breathing halo
        window.return_to_work()
        QTest.qWait(30)
        panel = window._floating
        assert panel is not None
        panel.pill_guide_btn.click()
        QTest.qWait(30)
        panel.clarify_popup.input.setText("输出为PDF")
        panel.clarify_popup.vision_scan_btn.click()
        _wait_ui(lambda: window.guide.overlay.isVisible() and window._l2_overlay_active)
        assert window.guide.overlay._breathing is True
        assert window.guide.overlay._pulse.loopCount() == -1
        window._end_guidance()

        # 5. Cross-app chain controls in floating drawer -> real worker CHAIN_* ops
        window.show_floating(compact=False)
        panel.chain_start_btn.click()
        _wait_ui(lambda: window._active_chain is not None)
        assert "步骤 1/3" in panel.chain_status_label.text()
        panel.chain_advance_btn.click()
        _wait_ui(lambda: window._active_chain and window._active_chain["current_index"] == 1)
        assert "步骤 2/3" in panel.chain_status_label.text()
        panel.chain_skip_btn.click()
        _wait_ui(lambda: window._active_chain and window._active_chain["current_index"] == 2)
        panel.chain_reset_btn.click()
        _wait_ui(lambda: window._active_chain and window._active_chain["current_index"] == 0)
    finally:
        window.close()
        _wait_ui(lambda: window._closed)
        client.shutdown()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
