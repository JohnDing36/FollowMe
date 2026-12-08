"""真实调用华为云 MaaS，并把请求/响应的元数据落成可复核的证据。

走的是交付版本自己的代码路径：(apps/desktop/src/followme_local/model_client.py)
→ load_backend_model(~/.followme/server.env) → ChatCompletionsModel，
不是在证据脚本里另写一套 HTTP。

用法：
    python docs/evidence/maas/run_live_evidence.py
产物：
    docs/evidence/maas/maas-live-call.json

安全约束：只记录 URL / 请求形状 / 响应元数据，**不记录 Authorization 头**，
API Key 不会出现在任何产物里。
"""
import json
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DESKTOP = REPO / "apps" / "desktop"
sys.path[:0] = [
    str(DESKTOP / "src"),
    str(DESKTOP / "vendor" / "baseline" / "FollowMe" / "src"),
    str(DESKTOP / "tools"),
]

import followme_local.model_client as mc  # noqa: E402

ORIGINAL_POST = mc._post
RECORDED = []


def recording_post(url, body, headers, timeout):
    """包住真实传输层：先记元数据，再原样交给产品自己的 _post。"""
    entry = {
        "url": url,
        "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "timeout_s": timeout,
        "header_names": sorted(k for k in headers if k.lower() != "authorization"),
    }
    try:
        parsed = json.loads(body.decode("utf-8"))
        entry["request"] = {k: v for k, v in parsed.items() if k != "messages"}
        entry["request"]["messages"] = [
            {"role": m.get("role"), "chars": len(str(m.get("content", "")))}
            for m in parsed.get("messages", [])
        ]
    except Exception:
        entry["request"] = {"unparsed": True}

    started = time.time()
    raw = ORIGINAL_POST(url, body, headers, timeout)
    entry["elapsed_ms"] = int((time.time() - started) * 1000)
    entry["response_bytes"] = len(raw)
    try:
        decoded = json.loads(raw.decode("utf-8"))
        choice = (decoded.get("choices") or [{}])[0]
        entry["response"] = {
            "id": decoded.get("id"),
            "model": decoded.get("model"),
            "created": decoded.get("created"),
            "usage": decoded.get("usage"),
            "finish_reason": choice.get("finish_reason"),
            "content_head": (choice.get("message") or {}).get("content", "")[:600],
        }
    except Exception:
        entry["response"] = {"unparsed": True}
    RECORDED.append(entry)
    return raw


mc._post = recording_post


def cell(address, value, formula=None, cell_type="number"):
    """一格一条 JSON 字符串——产品契约就是这样逐个消费观测的。"""
    evidence_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "followme-evidence:" + address))
    return json.dumps(
        dict(evidence_id=evidence_id, address=address, cell_type=cell_type,
             value=value, formula=formula, is_error=False),
        ensure_ascii=False,
    )


def main():
    config_path = Path.home() / ".followme" / "server.env"
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "config_path": r"C:\Users\<user>\.followme\server.env",
        "endpoint": None,
        "model": None,
        "calls": [],
    }

    model = mc.load_backend_model(config_path)
    out["endpoint"] = model._settings.base_url
    out["model"] = model._settings.model
    out["status_before"] = model.status()

    snapshot = tuple(
        cell(addr, value, cell_type=("text" if isinstance(value, str) else "number"))
        for addr, value in [
            ("A1", "月份"), ("B1", "销售额"),
            ("A2", "1月"), ("B2", 12000),
            ("A3", "2月"), ("B3", 9800),
            ("A4", "3月"), ("B4", 13500),
        ]
    )

    started = time.time()
    try:
        understanding = model.understand(goal="在销售表里算出三个月销售额合计，并说明用了哪些单元格")
        out["calls"].append({"stage": "understand", "ok": True,
                             "elapsed_ms": int((time.time() - started) * 1000),
                             "usage": model.last_usage(), "status": model.status(),
                             "result": understanding})
    except Exception as exc:  # 失败也要留证据
        out["calls"].append({"stage": "understand", "ok": False,
                             "elapsed_ms": int((time.time() - started) * 1000),
                             "error": type(exc).__name__, "message": str(exc)[:300]})

    started = time.time()
    try:
        advice = model.analyze(
            task_instruction="把三个月销售额加总，告诉我合计是多少、写在哪一格",
            authorized_snapshot_json=snapshot,
        )
        out["calls"].append({"stage": "analyze", "ok": True,
                             "elapsed_ms": int((time.time() - started) * 1000),
                             "usage": model.last_usage(), "status": model.status(),
                             "result": advice})
    except Exception as exc:
        out["calls"].append({"stage": "analyze", "ok": False,
                             "elapsed_ms": int((time.time() - started) * 1000),
                             "error": type(exc).__name__, "message": str(exc)[:300]})

    out["status_after"] = model.status()
    out["transport_log"] = RECORDED

    dest = Path(__file__).resolve().parent / "maas-live-call.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print("endpoint:", out["endpoint"])
    print("model:", out["model"])
    for call in out["calls"]:
        print(f'  {call["stage"]:<10} ok={call["ok"]} {call["elapsed_ms"]}ms '
              f'usage={call.get("usage")} err={call.get("message", "")[:120]}')
    for entry in RECORDED:
        print(f'  HTTP {entry["url"].split("/v1")[-1]} -> {entry["response_bytes"]}B '
              f'{entry["elapsed_ms"]}ms usage={entry["response"].get("usage")}')
    print("written:", dest)


if __name__ == "__main__":
    main()
