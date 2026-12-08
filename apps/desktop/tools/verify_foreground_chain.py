"""Zero-MaaS real chain: LocalTaskClient -> worker (FOREGROUND, then READ, then LOCATE)."""
import json, os, shutil, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]
from followme_ui.application.runtime import console_python
from followme_ui.application.task_client import LocalTaskClient

def wait(future, timeout=90):
    return future.result(timeout=timeout)

def main():
    source = Path(os.environ["TEMP"]) / "followme-e19r1-acceptance" / "B-销售汇总-含合计问题.xlsx"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = source.with_name(source.stem + "-fg-" + stamp + ".xlsx")
    shutil.copy2(source, copy)
    locate_log = Path(str(copy) + ".locatelog")
    client = LocalTaskClient(console_python(), ROOT, None, worker_args=[
        "--replay-analyze", "--replay-workbook", str(copy), "--replay-sheet", "销售汇总",
        "--locate-log", str(locate_log)])
    record = dict(copy=str(copy), worker="LocalTaskClient/worker replay (no model)", real_model_requests=0)
    try:
        probe = wait(client.request("PROBE"))
        record["probe_sheet"] = probe.get("sheet")
        state = wait(client.request("BEGIN_INTENT", dict(
            goal="检查这张销售表的合计是否正确，发现问题时指导我修改。",
            workbook=str(copy), sheet="销售汇总", area=probe.get("used_range"),
            observe=True, cloud=True, persist=False)))
        record["begin_state"] = state.get("state")
        try:
            import win32gui, win32con
            target = copy.name.casefold()
            windows = []
            def collect(hwnd, _):
                if target in win32gui.GetWindowText(hwnd).casefold():
                    windows.append(hwnd)
            win32gui.EnumWindows(collect, None)
            for hwnd in windows:
                try:
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass
            time.sleep(0.4)
            record["attempted_foreground_hwnds"] = windows
        except Exception:
            pass
        fg = wait(client.request("FOREGROUND"))
        record["foreground_response"] = fg
        record["foreground_is_bool"] = bool(isinstance(fg, dict) and type(fg.get("foreground")) is bool)
        first = wait(client.request("READ"))
        cells = [(s.get("id"), c.get("ref", {}).get("address"))
                 for s in first.get("snapshots", []) for c in s.get("cells", [])]
        record["read1_cells"] = len(cells)
        b8 = next((sid for sid, address in cells if address == "B8"), None)
        record["read1_b8_present"] = b8 is not None
        second = wait(client.request("READ"))
        record["read2_ok"] = len(second.get("snapshots", [])) > 0
        latest_cells = [(s.get("id"), c.get("ref", {}).get("address"))
                        for s in second.get("snapshots", []) for c in s.get("cells", [])]
        latest_b8 = next((sid for sid, address in latest_cells if address == "B8"), None)
        record["read2_b8_present"] = latest_b8 is not None
        if latest_b8:
            located = wait(client.request("LOCATE", {"snapshot_id": latest_b8}))
            record["locate_response_present"] = isinstance(located, dict)
            record["locate_source_matches_b8"] = bool(
                isinstance(located, dict) and located.get("source_snapshot_id") == latest_b8
                and (located.get("ref") or {}).get("address") == "B8")
            record["locate_visible"] = bool((located.get("geometry") or {}).get("visible"))
    except Exception as exc:
        record["error"] = type(exc).__name__
    finally:
        try:
            client.close()
        except Exception:
            pass
        record["outcome"] = ("OK" if record.get("begin_state") == "ACTIVE"
                             and record.get("read2_ok") and record.get("locate_source_matches_b8")
                             else "FAILED")
        out = Path(os.environ["TEMP"]) / ("foreground-chain-" + stamp + ".json")
        out.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(record, ensure_ascii=False))
        return 0 if record["outcome"] == "OK" else 2

if __name__ == "__main__":
    raise SystemExit(main())
