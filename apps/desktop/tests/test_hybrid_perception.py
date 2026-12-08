"""Comprehensive tests for Milestone M2: Hybrid L1+L2 Perception, Vision Fallback,
Tiered Model Routing hooks in Universal Guide & Document Studio, and Benchmark.
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import types
import zlib
from pathlib import Path

import pytest

from followme_local.document_studio import ask_document, review_document
from followme_local.model_port import DisconnectedModel, LocalRejection, ModelUnavailable
from followme_local.universal_guide import (
    ask_universal,
    locate_window_control,
    plan_universal_guidance,
    watch_foreground_desktop,
)
from followme_local.vision_perception import (
    VisionPerceptionService,
    VisionTargetResult,
    _clamp_rect_to_monitor,
    _encode_bgra_to_png,
    _is_uniform_or_black_bgra,
    capture_single_window_frame,
    locate_with_vision,
)


def _sample_bgra(width: int = 80, height: int = 60, *, uniform: bool = False) -> bytes:
    if uniform:
        return b"\x00\x00\x00\xff" * (width * height)
    rows = []
    for y in range(height):
        if y < 20:
            rows.append(b"\x20\x40\xc0\xff" * width)
        else:
            rows.append(b"\xf0\xf2\xf5\xff" * width)
    return b"".join(rows)


def _synthetic_frame_capturer(width: int = 1000, height: int = 600):
    bgra = _sample_bgra(width, height, uniform=False)
    png_bytes, out_w, out_h = _encode_bgra_to_png(bgra, width, height)

    def _cap(hwnd):
        return {
            "hwnd": int(hwnd or 7777),
            "title": "测试文档 - WPS 文字",
            "process": "wps.exe",
            "rect": [100, 50, 100 + width, 50 + height],
            "width": out_w,
            "height": out_h,
            "png_bytes": png_bytes,
            "capture_method": "injected",
        }

    return _cap


def test_l1_default_zero_screenshots_and_records_latency(monkeypatch):
    def _forbid_capture(*_a, **_kw):
        raise AssertionError("L1 default perception must NEVER capture screenshots")

    monkeypatch.setattr("followme_local.vision_perception.capture_single_window_frame", _forbid_capture)

    snap = watch_foreground_desktop(scan_timeout=0.10)
    assert isinstance(snap, dict)
    assert isinstance(snap.get("l1_latency_ms"), float)
    assert snap["l1_latency_ms"] >= 0.0

    loc = locate_window_control(0, "")
    assert loc["locatable"] is False
    assert isinstance(loc.get("l1_latency_ms"), float)
    assert loc["l1_latency_ms"] >= 0.0


def test_wps_bilingual_synonyms_and_send_tiered_routing(tmp_path):
    win = dict(hwnd=202, title="答辩报告.docx - WPS 文字", process="wps.exe", category="word", category_label="WPS 办公")
    controls = [
        dict(name="文件", control_type="TabItem", control_type_zh="选项卡", rect=[0, 0, 50, 30], enabled=True),
        dict(name="输出为PDF", control_type="Button", control_type_zh="按钮", rect=[10, 40, 90, 70], enabled=True),
        dict(name="自动目录", control_type="Button", control_type_zh="按钮", rect=[100, 40, 180, 70], enabled=True),
        dict(name="修订", control_type="Button", control_type_zh="按钮", rect=[190, 40, 240, 70], enabled=True),
        dict(name="批注", control_type="Button", control_type_zh="按钮", rect=[250, 40, 300, 70], enabled=True),
        dict(name="字数统计", control_type="Button", control_type_zh="按钮", rect=[310, 40, 380, 70], enabled=True),
    ]

    for goal, expected in (
        ("帮我输出为pdf", "输出为PDF"),
        ("插入自动目录", "自动目录"),
        ("开启修订模式", "修订"),
        ("添加批注", "批注"),
        ("查看字数统计", "字数统计"),
    ):
        plan = plan_universal_guidance(goal, win, controls, allow_cloud=False)
        assert plan["source"] == "LOCAL"
        assert any(s["target_control"] == expected for s in plan["steps"]), (goal, plan)

    class TieredStub:
        def __init__(self):
            self.calls = []
            self._verified = False

        def status(self):
            return {"state": "CONFIGURED_UNVERIFIED", "verified_call": False}

        def send_tiered(self, system, content, max_tokens, *, task_kind):
            self.calls.append((task_kind, max_tokens))
            if task_kind in ("universal_quick", "universal_plan"):
                body = {
                    "summary": "测试指引",
                    "steps": [{"title": "导出", "instruction": "点击输出为PDF", "target_control": "输出为PDF", "done_when": "弹出保存框"}],
                }
                msg = json.dumps(body, ensure_ascii=False)
            elif task_kind == "document_review":
                body = {
                    "summary": "审阅完成",
                    "steps": [{"location": "第1行", "title": "补充", "action": "补全 TODO", "done_when": "无待办"}],
                }
                msg = json.dumps(body, ensure_ascii=False)
            else:
                msg = "这是基于上下文的回答。"
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": msg}}]
            }, ensure_ascii=False).encode("utf-8")

    stub = TieredStub()
    # <= 15 controls and short goal -> universal_quick
    res_quick = plan_universal_guidance("输出为pdf", win, controls, model=stub, allow_cloud=True)
    assert res_quick["source"] == "MODEL_SERVICE"
    assert stub.calls[-1][0] == "universal_quick"

    # > 15 controls -> universal_plan
    many_controls = controls + [
        dict(name=f"按钮{i}", control_type="Button", control_type_zh="按钮", rect=[0, 0, 20, 20], enabled=True)
        for i in range(15)
    ]
    res_plan = plan_universal_guidance("输出为pdf", win, many_controls, model=stub, allow_cloud=True)
    assert res_plan["source"] == "MODEL_SERVICE"
    assert stub.calls[-1][0] == "universal_plan"

    qa_univ = ask_universal("导出", win, controls, "怎么导出？", model=stub, allow_cloud=True)
    assert qa_univ["source"] == "MODEL_SERVICE"
    assert stub.calls[-1][0] == "universal_quick"

    md_file = tmp_path / "doc.md"
    md_file.write_text("# 标题\n\nTODO 补充数据\n", encoding="utf-8")
    rev = review_document(md_file, "检查问题", model=stub, allow_cloud=True)
    assert rev["source"] == "MODEL_SERVICE"
    assert stub.calls[-1][0] == "document_review"

    qa_doc = ask_document(md_file, "检查问题", "有哪些待办？", model=stub, allow_cloud=True)
    assert qa_doc["source"] == "MODEL_SERVICE"
    assert stub.calls[-1][0] == "doc_chat"

    # Legacy _send-only model still works unchanged
    class LegacySendStub:
        def __init__(self):
            self.called = 0
            self._verified = False

        def _send(self, system, content, max_tokens):
            self.called += 1
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "旧接口兼容回答"}}]
            }, ensure_ascii=False).encode("utf-8")

    legacy = LegacySendStub()
    qa_legacy = ask_document(md_file, "检查", "总结", model=legacy, allow_cloud=True)
    assert qa_legacy["answer"] == "旧接口兼容回答"
    assert qa_legacy["source"] == "MODEL_SERVICE"
    assert legacy.called == 1

    # Simulated offline model must strictly report OFFLINE_SIMULATION (Truth-in-UI)
    class SimulatedStub(TieredStub):
        def status(self):
            return {"state": "SIMULATED_OFFLINE", "verified_call": False}

    sim_stub = SimulatedStub()
    assert plan_universal_guidance("输出为pdf", win, controls, model=sim_stub, allow_cloud=True)["source"] == "OFFLINE_SIMULATION"
    assert ask_universal("导出", win, controls, "怎么导出？", model=sim_stub, allow_cloud=True)["source"] == "OFFLINE_SIMULATION"
    assert review_document(md_file, "检查问题", model=sim_stub, allow_cloud=True)["source"] == "OFFLINE_SIMULATION"
    assert ask_document(md_file, "检查问题", "有哪些待办？", model=sim_stub, allow_cloud=True)["source"] == "OFFLINE_SIMULATION"


def test_l2_consent_gate_and_no_target_window_rejection(monkeypatch):
    called = False

    def _fail_if_called(_hwnd):
        nonlocal called
        called = True
        return {}

    with pytest.raises(LocalRejection) as exc_info:
        locate_with_vision(hwnd=1234, goal="导出", confirmed=False, frame_capturer=_fail_if_called)
    assert exc_info.value.code == "VISION_CONSENT_REQUIRED"
    assert exc_info.value.request_sent is False
    assert called is False

    # hwnd=0 when foreground window is desktop (Progman) or 0 -> NO_TARGET_WINDOW
    import win32gui

    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 0)
    with pytest.raises(LocalRejection) as exc_no_win:
        locate_with_vision(hwnd=0, goal="导出", confirmed=True)
    assert exc_no_win.value.code == "NO_TARGET_WINDOW"
    assert exc_no_win.value.request_sent is False


def test_maximized_dwm_rect_clamping_and_png_encoding(monkeypatch):
    import win32api

    monkeypatch.setattr(win32api, "MonitorFromWindow", lambda hwnd, flags: 99)
    monkeypatch.setattr(win32api, "GetMonitorInfo", lambda hmon: {"Monitor": (0, 0, 1920, 1080)})

    clamped = _clamp_rect_to_monitor(1234, (-8, -8, 1928, 1088))
    assert clamped == [0, 0, 1920, 1080]

    # Verify PNG encoding in memory + downscaling > 1280
    wide_w, wide_h = 1600, 900
    bgra = _sample_bgra(wide_w, wide_h, uniform=False)
    png_bytes, out_w, out_h = _encode_bgra_to_png(bgra, wide_w, wide_h, max_width=1280)
    assert out_w == 1280 and out_h == 720
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    # Parse IHDR chunk to verify dimensions
    ihdr_len, ihdr_tag = struct.unpack("!I4s", png_bytes[8:16])
    assert ihdr_tag == b"IHDR" and ihdr_len == 13
    pw, ph = struct.unpack("!II", png_bytes[16:24])
    assert (pw, ph) == (1280, 720)
    assert _is_uniform_or_black_bgra(_sample_bgra(40, 40, uniform=True)) is True
    assert _is_uniform_or_black_bgra(_sample_bgra(40, 40, uniform=False)) is False


def test_win32_gdi_cleanup_order_and_printwindow_bitblt_fallback(monkeypatch):
    import ctypes
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32ui

    ops: list[str] = []
    real_bgra = _sample_bgra(64, 48, uniform=False)
    black_bgra = _sample_bgra(64, 48, uniform=True)

    class FakeBitmap:
        def __init__(self):
            self.bits = black_bgra

        def CreateCompatibleBitmap(self, _dc, _w, _h):
            ops.append("CreateCompatibleBitmap")

        def GetHandle(self):
            return 555

        def GetBitmapBits(self, _as_bytes):
            return self.bits

    class FakeSaveDC:
        def SelectObject(self, obj):
            if obj == "OLD_BMP":
                ops.append("SelectObject(old_bmp)")
                return None
            ops.append("SelectObject(bitmap)")
            return "OLD_BMP"

        def GetSafeHdc(self):
            return 888

        def BitBlt(self, dst, size, src_dc, src_xy, rop):
            ops.append(f"BitBlt{src_xy}")
            assert rop == win32con.SRCCOPY
            fake_bmp.bits = real_bgra

        def DeleteDC(self):
            ops.append("save_dc.DeleteDC")

    class FakeMfcDC:
        def CreateCompatibleDC(self):
            ops.append("CreateCompatibleDC")
            return fake_save_dc

        def DeleteDC(self):
            ops.append("mfc_dc.DeleteDC")

    fake_bmp = FakeBitmap()
    fake_save_dc = FakeSaveDC()
    fake_mfc_dc = FakeMfcDC()

    monkeypatch.setattr(win32gui, "IsWindow", lambda h: h == 4321)
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda h: h == 4321)
    monkeypatch.setattr(win32gui, "IsIconic", lambda h: False)
    monkeypatch.setattr(win32gui, "GetWindowText", lambda h: "WPS 文字")
    monkeypatch.setattr(win32gui, "GetWindowRect", lambda h: (-8, -8, 56, 40))
    monkeypatch.setattr(win32api, "MonitorFromWindow", lambda h, f: 1)
    monkeypatch.setattr(win32api, "GetMonitorInfo", lambda m: {"Monitor": (0, 0, 1920, 1080)})
    monkeypatch.setattr(win32process, "GetWindowThreadProcessId", lambda h: (1, 999999))
    monkeypatch.setattr("followme_local.vision_perception._get_process_name", lambda pid: "wps.exe")

    monkeypatch.setattr(win32gui, "GetWindowDC", lambda h: 777)
    monkeypatch.setattr(win32ui, "CreateDCFromHandle", lambda wdc: fake_mfc_dc)
    monkeypatch.setattr(win32ui, "CreateBitmap", lambda: fake_bmp)
    monkeypatch.setattr(win32gui, "DeleteObject", lambda handle: ops.append(f"DeleteObject({handle})"))
    monkeypatch.setattr(win32gui, "ReleaseDC", lambda h, wdc: ops.append(f"ReleaseDC({h},{wdc})"))

    class FakeUser32:
        class _Fn:
            def __init__(self, fn):
                self._fn = fn
                self.argtypes = None
                self.restype = None

            def __call__(self, *a):
                return self._fn(*a)

        def __init__(self):
            self.SetThreadDpiAwarenessContext = self._Fn(lambda _ctx: 1)
            self.PrintWindow = self._Fn(lambda _hwnd, _hdc, _flags: 1)  # returns 1 but black buffer!

    monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=True: FakeUser32())

    frame = capture_single_window_frame(4321)
    # PrintWindow yielded uniform black frame -> fell back to BitBlt with clamped src offset (8, 8)!
    assert frame["capture_method"] == "BitBlt"
    assert frame["rect"] == [0, 0, 56, 40]
    assert frame["png_bytes"].startswith(b"\x89PNG\r\n\x1a\n")

    # Verify exact reverse cleanup order (NEVER DeleteDC on GetWindowDC!)
    cleanup_ops = ops[ops.index("SelectObject(old_bmp)"):]
    assert cleanup_ops == [
        "SelectObject(old_bmp)",
        "DeleteObject(555)",
        "save_dc.DeleteDC",
        "mfc_dc.DeleteDC",
        "ReleaseDC(4321,777)",
    ]


def test_truth_in_ui_fallback_policy_and_live_error_propagation():
    cap = _synthetic_frame_capturer(1000, 600)
    svc = VisionPerceptionService(frame_capturer=cap)

    # 1. Offline fallback ONLY runs for allow_cloud=False / None / DisconnectedModel / SIMULATED_OFFLINE / MODEL_NOT_CONFIGURED
    res_no_cloud = svc.locate_with_vision(hwnd=7777, goal="导出为PDF", confirmed=True, allow_cloud=False)
    assert isinstance(res_no_cloud, VisionTargetResult)
    assert res_no_cloud.source == "VISION_L2_OFFLINE"
    assert res_no_cloud.analysis_source == "OFFLINE_SIMULATION"
    assert res_no_cloud.locatable is True
    assert res_no_cloud.geometry["left"] >= 100 and res_no_cloud.geometry["right"] <= 1100

    res_none = svc.locate_with_vision(hwnd=7777, goal="搜索", confirmed=True, allow_cloud=True, model=None)
    assert res_none.source == "VISION_L2_OFFLINE" and res_none.analysis_source == "OFFLINE_SIMULATION"

    res_disc = svc.locate_with_vision(hwnd=7777, goal="目录", confirmed=True, allow_cloud=True, model=DisconnectedModel())
    assert res_disc.source == "VISION_L2_OFFLINE" and res_disc.analysis_source == "OFFLINE_SIMULATION"

    class SimModel:
        def status(self):
            return {"state": "SIMULATED_OFFLINE", "verified_call": False}

    res_sim = svc.locate_with_vision(hwnd=7777, goal="设置", confirmed=True, allow_cloud=True, model=SimModel())
    assert res_sim.source == "VISION_L2_OFFLINE" and res_sim.analysis_source == "OFFLINE_SIMULATION"

    class NotConfiguredModel:
        def status(self):
            return {"state": "CONFIGURED_UNVERIFIED", "verified_call": False}

        def vision_locate(self, **_kw):
            raise ModelUnavailable("未配置", request_sent=False, code="MODEL_NOT_CONFIGURED")

    res_unconf = svc.locate_with_vision(hwnd=7777, goal="确定", confirmed=True, allow_cloud=True, model=NotConfiguredModel())
    assert res_unconf.source == "VISION_L2_OFFLINE"

    # 2. Live configured errors MUST raise ModelUnavailable and NEVER fall back to synthetic boxes!
    for code in ("MODEL_HTTP_ERROR", "MODEL_TRANSPORT", "MODEL_RESPONSE_INVALID"):
        class FailingLiveModel:
            def __init__(self, err_code):
                self.err_code = err_code

            def status(self):
                return {"state": "CONFIGURED_UNVERIFIED", "verified_call": False}

            def vision_locate(self, **_kw):
                raise ModelUnavailable("云端调用失败", request_sent=True, code=self.err_code)

        with pytest.raises(ModelUnavailable) as err:
            svc.locate_with_vision(hwnd=7777, goal="导出", confirmed=True, allow_cloud=True, model=FailingLiveModel(code))
        assert err.value.code == code

    # Invalid schema from live model must raise MODEL_RESPONSE_INVALID (no synthetic fallback)
    class BadSchemaModel:
        def status(self):
            return {"state": "CONNECTED", "verified_call": True}

        def vision_locate(self, **_kw):
            return {"found": True, "label": "导出", "bbox_norm": [500, 100, 200, 300], "confidence": 0.9, "reason": "bad box"}

    with pytest.raises(ModelUnavailable) as bad_err:
        svc.locate_with_vision(hwnd=7777, goal="导出", confirmed=True, allow_cloud=True, model=BadSchemaModel())
    assert bad_err.value.code == "MODEL_RESPONSE_INVALID"

    # 3. Valid live response produces pixel-accurate geometry and real analysis_source
    class GoodLiveModel:
        def status(self):
            return {"state": "CONNECTED", "verified_call": True}

        def vision_locate(self, **_kw):
            return {
                "found": True,
                "label": "输出为PDF",
                "bbox_norm": [100, 200, 300, 400],
                "confidence": 0.94,
                "reason": "左上角文件导出区域",
            }

    ok_res = svc.locate_with_vision(hwnd=7777, goal="输出为PDF", confirmed=True, allow_cloud=True, model=GoodLiveModel())
    assert ok_res.locatable is True
    assert ok_res.source == "VISION_L2"
    assert ok_res.analysis_source == "MODEL_SERVICE"
    assert ok_res.geometry == {"left": 200, "top": 170, "right": 400, "bottom": 290}
    assert ok_res.bytes_sent > 0


def test_benchmark_perception_cli_and_metrics(tmp_path):
    from tools.benchmark_perception import run_benchmark

    report = run_benchmark(steps=20, l2_rate=0.05, synthetic=True)
    assert report["steps"] == 20
    assert report["l2_steps"] == 1
    assert report["privacy_exposure_pct"] <= 5.0
    assert report["baseline_privacy_exposure_pct"] == 100.0
    assert report["hybrid_avg_latency_ms"] < report["baseline_avg_latency_ms"]
    assert report["hybrid_bytes_per_step"] < report["baseline_bytes_per_step"]
    assert report["hybrid_tokens_per_step"] < report["baseline_tokens_per_step"]

    json_out = tmp_path / "bench.json"
    desktop_root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(desktop_root / "tools" / "benchmark_perception.py"),
            "--steps",
            "20",
            "--l2-rate",
            "0.05",
            "--synthetic",
            "--json-out",
            str(json_out),
        ],
        cwd=desktop_root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    loaded = json.loads(json_out.read_text(encoding="utf-8"))
    assert loaded["privacy_exposure_pct"] <= 5.0
    assert loaded["bandwidth_reduction_pct"] > 90.0
