"""Reproducible benchmark: FollowMe Hybrid L1 COM/UIA + L2 Opt-In vs Pure-Screenshot VLM Baseline."""
from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
sys.path[:0] = [
    str(ROOT / "src"),
    str(REPO_ROOT / "src"),
    str(ROOT / "tools"),
]

from followme_local.universal_guide import _local_rank_controls, watch_foreground_desktop
from followme_local.vision_perception import _encode_bgra_to_png, capture_single_window_frame, locate_with_vision


def _build_synthetic_ui_bgra(width: int = 1280, height: int = 720) -> bytes:
    """Create a deterministic, realistic UI-like BGRA buffer (ribbon + sidebar + canvas)."""
    row_ribbon = (b"\xec\xe9\xe6\xff" * (width // 4)) + (b"\xd8\xd4\xd0\xff" * (width - width // 4))
    row_toolbar = (b"\xf8\xf6\xf4\xff" * 40 + b"\x42\x64\xc9\xff" * 80)
    row_toolbar = (row_toolbar * ((width * 4) // len(row_toolbar) + 1))[: width * 4]
    row_body = (
        b"\xf4\xf2\xef\xff" * 220
        + b"\xff\xff\xff\xff" * (width - 220)
    )
    rows = []
    for y in range(height):
        if y < 44:
            rows.append(row_ribbon)
        elif y < 108:
            rows.append(row_toolbar)
        elif y % 28 == 0:
            rows.append(b"\xe2\xdf\xdb\xff" * width)
        else:
            rows.append(row_body)
    return b"".join(rows)


_SYNTHETIC_CONTROLS = [
    {"name": "文件", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [12, 34, 72, 66], "enabled": True},
    {"name": "开始", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [74, 34, 134, 66], "enabled": True},
    {"name": "插入", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [136, 34, 196, 66], "enabled": True},
    {"name": "页面布局", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [198, 34, 276, 66], "enabled": True},
    {"name": "引用", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [278, 34, 338, 66], "enabled": True},
    {"name": "审阅", "control_type": "TabItem", "control_type_zh": "选项卡", "rect": [340, 34, 400, 66], "enabled": True},
    {"name": "输出为PDF", "control_type": "Button", "control_type_zh": "按钮", "rect": [24, 72, 118, 102], "enabled": True},
    {"name": "自动目录", "control_type": "Button", "control_type_zh": "按钮", "rect": [286, 72, 368, 102], "enabled": True},
    {"name": "字数统计", "control_type": "Button", "control_type_zh": "按钮", "rect": [372, 72, 454, 102], "enabled": True},
    {"name": "批注", "control_type": "Button", "control_type_zh": "按钮", "rect": [458, 72, 520, 102], "enabled": True},
    {"name": "修订", "control_type": "Button", "control_type_zh": "按钮", "rect": [524, 72, 586, 102], "enabled": True},
]


def _estimate_image_tokens(width: int, height: int) -> int:
    # Standard VLM patch/tile estimation (~28x28 px per visual token, min 256 tokens) + prompt overhead
    visual_tokens = max(256, int((width * height) // (28 * 28)))
    return visual_tokens + 140


def run_benchmark(*, steps: int = 20, l2_rate: float = 0.05, synthetic: bool = False) -> dict[str, Any]:
    if steps < 1:
        raise ValueError("steps must be >= 1")
    if not (0.0 <= l2_rate <= 1.0):
        raise ValueError("l2_rate must be between 0.0 and 1.0")

    l2_steps = max(1, int(round(steps * l2_rate))) if l2_rate > 0.0 else 0
    l2_steps = min(steps, l2_steps)
    l1_only_steps = steps - l2_steps

    # Prepare synthetic 1280x720 frame for fallback or --synthetic mode
    synth_w, synth_h = 1280, 720
    synth_bgra = _build_synthetic_ui_bgra(synth_w, synth_h)
    synth_png, out_w, out_h = _encode_bgra_to_png(synth_bgra, synth_w, synth_h, max_width=1280)
    synth_b64 = base64.b64encode(synth_png).decode("ascii")

    def _synthetic_capturer(_hwnd):
        png_bytes, w, h = _encode_bgra_to_png(synth_bgra, synth_w, synth_h, max_width=1280)
        return {
            "hwnd": 90001,
            "title": "答辩汇报.docx - WPS 文字",
            "process": "wps.exe",
            "rect": [0, 0, w, h],
            "width": w,
            "height": h,
            "png_bytes": png_bytes,
            "capture_method": "synthetic",
        }

    # Probe whether a real non-self foreground window is available when not forced synthetic
    live_mode = False
    live_hwnd = None
    if not synthetic:
        try:
            probe = watch_foreground_desktop(scan_timeout=0.12)
            win = probe.get("window")
            if win and win.get("hwnd") and not probe.get("is_self") and not probe.get("is_desktop"):
                live_mode = True
                live_hwnd = int(win["hwnd"])
        except Exception:
            live_mode = False

    # 1. Measure L1 COM/UIA perception steps (zero screenshots)
    l1_latencies_ms: list[float] = []
    for _ in range(steps):
        if live_mode:
            snap = watch_foreground_desktop(scan_timeout=0.15)
            l1_latencies_ms.append(float(snap.get("l1_latency_ms") or 0.0))
        else:
            t0 = time.perf_counter()
            ranked = _local_rank_controls("输出为PDF并检查自动目录", _SYNTHETIC_CONTROLS)
            _ = json.dumps(
                {"window": "wps.exe", "controls": ranked},
                ensure_ascii=False,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            # Include representative 16ms UIA tree query baseline in deterministic synthetic CI mode
            l1_latencies_ms.append(max(elapsed_ms, 16.0))

    l1_avg_latency_ms = round(sum(l1_latencies_ms) / len(l1_latencies_ms), 2)

    # 2. Measure L2 Opt-In Single-Frame Vision steps (apples-to-apples live or synthetic)
    # Reference cloud VLM roundtrip latency when using offline/synthetic vision measurement
    vlm_roundtrip_ms = 920.0
    l2_latencies_ms: list[float] = []
    l2_bytes_samples: list[int] = []
    l2_token_samples: list[int] = []

    live_capture_ok = False
    sample_count = max(1, l2_steps)
    for _ in range(sample_count):
        t0 = time.perf_counter()
        captured_frame: dict[str, Any] | None = None
        if live_mode and live_hwnd is not None:
            try:
                captured_frame = capture_single_window_frame(live_hwnd)
                res = locate_with_vision(
                    hwnd=live_hwnd,
                    goal="导出为PDF",
                    confirmed=True,
                    allow_cloud=False,
                    frame_capturer=lambda _h, _f=captured_frame: _f,
                )
                live_capture_ok = True
            except Exception:
                captured_frame = None
                res = locate_with_vision(
                    hwnd=90001,
                    goal="导出为PDF",
                    confirmed=True,
                    allow_cloud=False,
                    frame_capturer=_synthetic_capturer,
                )
        else:
            res = locate_with_vision(
                hwnd=90001,
                goal="导出为PDF",
                confirmed=True,
                allow_cloud=False,
                frame_capturer=_synthetic_capturer,
            )
        capture_and_locate_ms = (time.perf_counter() - t0) * 1000.0
        # Measure real wire size of the single-frame multimodal request
        frame_w = res.frame_width or out_w
        frame_h = res.frame_height or out_h
        if captured_frame is not None and captured_frame.get("png_bytes"):
            frame_b64_bytes = len(base64.b64encode(captured_frame["png_bytes"]))
        else:
            frame_b64_bytes = len(synth_b64.encode("ascii"))
        l2_latencies_ms.append(capture_and_locate_ms + vlm_roundtrip_ms)
        l2_bytes_samples.append(frame_b64_bytes + 320)
        l2_token_samples.append(_estimate_image_tokens(frame_w, frame_h))

    l2_avg_latency_ms = round(sum(l2_latencies_ms) / len(l2_latencies_ms), 2)
    l2_avg_bytes = sum(l2_bytes_samples) / len(l2_bytes_samples)
    l2_avg_tokens = sum(l2_token_samples) / len(l2_token_samples)

    # 3. Pure-Screenshot VLM Baseline (every single step captures & uploads the SAME window PNG)
    baseline_latencies_ms: list[float] = []
    baseline_bytes_samples: list[int] = []
    baseline_token_samples: list[int] = []
    for _ in range(min(steps, 5)):
        t0 = time.perf_counter()
        if live_capture_ok and live_hwnd is not None:
            try:
                bframe = capture_single_window_frame(live_hwnd)
                png_bytes = bframe["png_bytes"]
                bw = int(bframe["width"])
                bh = int(bframe["height"])
            except Exception:
                png_bytes, bw, bh = _encode_bgra_to_png(synth_bgra, synth_w, synth_h, max_width=1280)
        else:
            png_bytes, bw, bh = _encode_bgra_to_png(synth_bgra, synth_w, synth_h, max_width=1280)
        b64_bytes = len(base64.b64encode(png_bytes))
        enc_ms = (time.perf_counter() - t0) * 1000.0
        baseline_latencies_ms.append(enc_ms + vlm_roundtrip_ms)
        baseline_bytes_samples.append(b64_bytes + 320)
        baseline_token_samples.append(_estimate_image_tokens(bw, bh))

    baseline_avg_latency_ms = round(sum(baseline_latencies_ms) / len(baseline_latencies_ms), 2)
    baseline_bytes_per_step = round(sum(baseline_bytes_samples) / len(baseline_bytes_samples), 1)
    baseline_tokens_per_step = round(sum(baseline_token_samples) / len(baseline_token_samples), 1)

    # 4. Hybrid aggregate across N steps
    hybrid_avg_latency_ms = round(
        ((l1_only_steps * l1_avg_latency_ms) + (l2_steps * (l1_avg_latency_ms + l2_avg_latency_ms))) / steps,
        2,
    )
    hybrid_bytes_per_step = round((l2_steps * l2_avg_bytes) / steps, 1)
    hybrid_tokens_per_step = round((l2_steps * l2_avg_tokens) / steps, 1)

    privacy_exposure_pct = round((l2_steps / steps) * 100.0, 2)
    bandwidth_reduction_pct = round(
        (1.0 - (hybrid_bytes_per_step / max(1.0, baseline_bytes_per_step))) * 100.0, 2
    )
    token_savings_pct = round(
        (1.0 - (hybrid_tokens_per_step / max(1.0, baseline_tokens_per_step))) * 100.0, 2
    )
    latency_speedup_x = round(baseline_avg_latency_ms / max(0.01, hybrid_avg_latency_ms), 2)

    return {
        "mode": "live_uia" if live_mode else "synthetic_ci",
        "steps": steps,
        "l2_rate": l2_rate,
        "l1_only_steps": l1_only_steps,
        "l2_steps": l2_steps,
        "l1_avg_latency_ms": l1_avg_latency_ms,
        "l2_avg_latency_ms": l2_avg_latency_ms,
        "hybrid_avg_latency_ms": hybrid_avg_latency_ms,
        "baseline_avg_latency_ms": baseline_avg_latency_ms,
        "latency_speedup_x": latency_speedup_x,
        "hybrid_bytes_per_step": hybrid_bytes_per_step,
        "baseline_bytes_per_step": baseline_bytes_per_step,
        "bandwidth_reduction_pct": bandwidth_reduction_pct,
        "hybrid_tokens_per_step": hybrid_tokens_per_step,
        "baseline_tokens_per_step": baseline_tokens_per_step,
        "token_savings_pct": token_savings_pct,
        "privacy_exposure_pct": privacy_exposure_pct,
        "baseline_privacy_exposure_pct": 100.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=20)
    parser.add_argument("--l2-rate", type=float, default=0.05)
    parser.add_argument("--json-out", type=str, default=None)
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args(argv)

    report = run_benchmark(steps=args.steps, l2_rate=args.l2_rate, synthetic=args.synthetic)
    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[FollowMe Hybrid Perception Benchmark] mode={report['mode']} steps={report['steps']} "
        f"l2_rate={report['l2_rate']:.2%}"
    )
    print(
        f"  Latency:  hybrid={report['hybrid_avg_latency_ms']} ms "
        f"(L1={report['l1_avg_latency_ms']} ms, L2={report['l2_avg_latency_ms']} ms) "
        f"vs baseline={report['baseline_avg_latency_ms']} ms ({report['latency_speedup_x']}x faster)"
    )
    print(
        f"  Payload:  hybrid={report['hybrid_bytes_per_step']} B/step "
        f"vs baseline={report['baseline_bytes_per_step']} B/step "
        f"(-{report['bandwidth_reduction_pct']}%)"
    )
    print(
        f"  Tokens:   hybrid={report['hybrid_tokens_per_step']} tok/step "
        f"vs baseline={report['baseline_tokens_per_step']} tok/step "
        f"(-{report['token_savings_pct']}%)"
    )
    print(
        f"  Privacy:  hybrid screen exposure={report['privacy_exposure_pct']}% "
        f"vs pure-screenshot baseline={report['baseline_privacy_exposure_pct']}%"
    )
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
