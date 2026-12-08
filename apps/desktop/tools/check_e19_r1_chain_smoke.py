"""Smoke: real worker subprocess + isolated Excel + injected check advice (zero MaaS)."""
import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
WORKER = str(ROOT / "tools" / "local_authority_worker.py")


def main():
    evidence = Path(tempfile.mkdtemp(prefix="followme-e19r1-smoke-"))
    proc = subprocess.Popen(
        [PY, "-I", "-B", WORKER, "--evidence-root", str(evidence), "--isolated-check"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        encoding="utf-8", errors="strict", bufsize=1)
    lines = queue.Queue()

    def reader():
        try:
            while True:
                line = proc.stdout.readline()
                if not line:
                    break
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=reader, daemon=True).start()
    result = dict(ok=False)
    seq = []

    def send(rid, op, params):
        proc.stdin.write(json.dumps({"request_id": rid, "op": op, "params": params},
                                    ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def recv(timeout=90):
        line = lines.get(timeout=timeout)
        if not line:
            raise RuntimeError("worker closed")
        return json.loads(line)

    try:
        send("1", "PROBE", {})
        probe = recv()
        result["probe"] = probe.get("payload")
        book = probe["payload"]["workbook"]
        sheet = probe["payload"]["sheet"]
        send("2", "BEGIN_INTENT", {"goal": "核对插入选项卡定位", "workbook": book, "sheet": sheet,
            "area": "A1:J20", "observe": True, "cloud": False, "persist": False})
        result["begin"] = recv()["payload"]["state"]
        send("3", "SET_CLOUD", {"allow": True})
        recv()
        send("4", "READ", {})
        read = recv()
        result["read_count"] = len(read["payload"]["snapshots"])
        send("5", "ANALYZE", {})
        analyze = recv()
        steps = analyze["payload"]["steps"]
        result["analyze_step"] = dict(kind=steps[0].get("target_kind"),
                                      name=steps[0].get("target_name"),
                                      address=steps[0].get("target_address"))
        send("6", "LOCATE_TARGET", {"kind": "ribbon", "name": "插入"})
        locate = recv()
        result["locate"] = locate["payload"]
        send("7", "CLOSE", {})
        recv()
        result["ok"] = (result["begin"] == "ACTIVE"
                        and result["read_count"] >= 1
                        and result["analyze_step"]["kind"] == "ribbon"
                        and result["analyze_step"]["name"] == "插入"
                        and locate["payload"].get("locatable") is True)
    except Exception as exc:  # noqa: BLE001
        result["error"] = repr(exc)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=30)
        except Exception:
            proc.kill()
        out = evidence / "smoke-chain.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        result["evidence"] = str(out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()