"""Product-path isolated check: connector events consumed by service + UIA locate.

Uses a fresh DispatchEx instance and a synthetic workbook only. Zero model calls.
"""
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE.parents[0]))


def main():
    root = Path(tempfile.mkdtemp(prefix="followme-e19r1-prod-iso-"))
    evidence = root / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    result = dict(ok=False)
    import pythoncom
    import win32com.client
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = True
        app.DisplayAlerts = False
        wb = app.Workbooks.Add()
        ws = wb.Worksheets(1)
        ws.Name = "Sheet1"
        ws.Range("A1").Value = 10
        ws.Range("A2").Value = 20
        book_path = str(root / "followme_e19r1_prod.xlsx")
        wb.SaveAs(book_path)
        ws.Activate()
        app.CalculateFull()

        from local_excel_connector import LocalExcelConnector
        from followme_local.service import LocalTaskService

        conn = LocalExcelConnector()
        conn.attach(app, wb)
        svc = LocalTaskService(conn, evidence_root=evidence)
        state = svc.begin_intent(goal="合成表：确认读取与事件消费", workbook=book_path,
            sheet="Sheet1", observe=True, cloud=False)
        result["begin"] = state.get("state")
        r0 = svc.read()
        result["read0"] = dict(count=len(r0["snapshots"]), change_source=r0.get("change_source"))

        ws.Range("A1").Value = 777
        conn.pump_once()
        time.sleep(0.05)
        conn.pump_once()
        r1 = svc.read()
        result["read1"] = dict(change_source=r1.get("change_source"),
            event_kinds=sorted({e.get("kind") for e in (r1.get("events") or [])}))

        wb.Save()                                  # triggers AfterSave success
        conn.pump_once()
        time.sleep(0.05)
        conn.pump_once()
        verdict = svc.evaluate()                   # consumes closing facts from connector
        result["evaluate"] = dict(status=verdict.get("status"), closing=verdict.get("closing"),
                                   met=verdict.get("met"), reasons=verdict.get("reasons"))

        located = {}
        for name in ("插入", "Insert", "开始", "Home", "文件", "File"):
            loc = svc.locate_target({"kind": "ribbon", "name": name})
            located[name] = loc
            if loc.get("locatable"):
                break
        result["locate_ribbon"] = located

        result["ok"] = (result["begin"] == "ACTIVE"
                        and result["read1"].get("change_source") == "observed_change"
                        and result["evaluate"].get("closing") == "save"
                        and result["evaluate"].get("status") == "pending_confirm")
    except Exception as exc:  # noqa: BLE001
        result["error"] = repr(exc)
        result["trace"] = traceback.format_exc()
    finally:
        try:
            if wb is not None:
                wb.Close(SaveChanges=False)
        except Exception as exc:  # noqa: BLE001
            result.setdefault("cleanup_errors", []).append("wb.Close:" + repr(exc))
        try:
            if app is not None:
                app.Quit()
        except Exception as exc:  # noqa: BLE001
            result.setdefault("cleanup_errors", []).append("app.Quit:" + repr(exc))
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
    out = evidence / "product-isolated.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["evidence"] = str(out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()