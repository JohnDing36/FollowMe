"""Verify the rehearsal binds ONLY its own copy while another workbook is open."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

def main():
    source = Path(os.environ["TEMP"]) / "followme-e19r1-acceptance" / "B-销售汇总-含合计问题.xlsx"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    decoy = source.with_name(source.stem + "-decoy-" + stamp + ".xlsx")
    shutil.copy2(source, decoy)
    import win32com.client, pythoncom
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = win32com.client.DispatchEx("Excel.Application"); app.Visible = True; app.DisplayAlerts = False
    book = app.Workbooks.Open(str(decoy), 0, False)
    book.Worksheets("销售汇总").Activate()
    import ctypes
    pid_out = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(int(app.Hwnd), ctypes.byref(pid_out))
    decoy_pid = pid_out.value
    report = Path(os.environ["TEMP"]) / ("replay-verify-" + stamp + ".json")
    evidence = Path(os.environ["TEMP"]) / ("replay-isolation-" + stamp + ".json")
    proc = subprocess.Popen([sys.executable, str(ROOT / "tools" / "start_e19_r1_desktop_rehearsal.py"),
                             "--verify", "--verify-report", str(report)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = None
    for _ in range(180):
        if report.exists():
            try:
                data = json.loads(report.read_text(encoding="utf-8"))
                break
            except Exception:
                pass
        time.sleep(0.5)
    time.sleep(1.0)
    alive_after = proc.poll() is None
    if alive_after:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    # Close ONLY the rehearsal's own Excel via its pid file (never by name).
    try:
        copy_path = Path((data or {}).get("copy_resolved") or "")
        pid_file = Path(str(copy_path) + ".excelpid")
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        subprocess.run(["taskkill", "/F", "/PID", str(pid), "/T"], capture_output=True)
        pid_file.unlink(missing_ok=True)
    except Exception:
        pass
    decoy_alive = None
    try:
        decoy_alive = (app.Workbooks.Count >= 1 and str(app.ActiveWorkbook.FullName) == str(decoy))
    except Exception:
        decoy_alive = False
    try:
        book.Close(False); app.Quit()
    except Exception:
        pass
    try:
        subprocess.run(["taskkill", "/F", "/PID", str(decoy_pid), "/T"], capture_output=True)
    except Exception:
        pass
    result = dict(outcome="OK" if data and data.get("outcome") == "VERIFY_OK" else "FAILED",
                  decoy=str(decoy), decoy_untouched_and_open=bool(decoy_alive),
                  report_copy=(data or {}).get("copy_resolved"),
                  probed_workbook=(data or {}).get("probed_workbook"),
                  bound_matches_copy=(data or {}).get("bound_matches_copy"),
                  formula_unchanged=(data or {}).get("formula_unchanged"),
                  reminder_shown=("主动提醒" in str((data or {}).get("reminder_text"))),
                  entry_pid=proc.pid, entry_still_alive_after_report=alive_after)
    evidence.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if (result["outcome"] == "OK" and result["decoy_untouched_and_open"]
                 and result["bound_matches_copy"] and result["reminder_shown"]) else 2

if __name__ == "__main__":
    raise SystemExit(main())
