"""Isolated, zero-model Excel check using a DispatchEx instance and a synthetic copy.

Only the workbook created here is opened/closed; the user's Excel instances and
workbooks are never enumerated, read or closed.
"""
import json
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE.parents[0]))


def main():
    root = Path(tempfile.mkdtemp(prefix="followme-e19r1-iso-"))
    evidence = root / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    result = dict(steps=[], ok=False)
    import pythoncom
    import win32com.client
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        wb = app.Workbooks.Add()
        ws = wb.Worksheets(1)
        ws.Name = "Sheet1"
        for row in range(1, 11):
            for col in range(1, 6):
                ws.Cells(row, col).Value = row * 10 + col
        ws2 = wb.Worksheets.Add(After=wb.Worksheets(wb.Worksheets.Count))
        ws2.Name = "Sheet2"
        ws2.Range("A1:B2").Value = ((1, 2), (3, 4))
        book_path = str(root / "followme_e19r1_synthetic.xlsx")
        wb.SaveAs(book_path)
        ws.Activate()
        app.CalculateFull()

        from local_excel_connector import LocalExcelConnector
        from followme_local.service import LocalTaskService

        conn = LocalExcelConnector()
        result["attach"] = conn.attach(app, wb)
        svc = LocalTaskService(conn, evidence_root=evidence)
        state = svc.begin_intent(goal="合成表检查：确认读取当前使用区域",
            workbook=book_path, sheet="Sheet1", observe=True, cloud=False)
        result["begin"] = dict(state=state.get("state"), excel_allowed=state.get("excel_allowed"))

        r1 = svc.read()
        a1 = [c["ref"]["address"] for s in r1["snapshots"] for c in s["cells"]]
        result["read_sheet1"] = dict(count=len(a1), first=min(a1), last=max(a1),
            sheets=sorted({c["ref"]["sheet"] for s in r1["snapshots"] for c in s["cells"]}),
            scope_warning=r1.get("scope_warning"))

        ws2.Activate()
        r2 = svc.read()
        a2 = [c["ref"]["address"] for s in r2["snapshots"] for c in s["cells"]]
        result["read_sheet2"] = dict(count=len(a2), addresses=sorted(a2),
            sheets=sorted({c["ref"]["sheet"] for s in r2["snapshots"] for c in s["cells"]}),
            scope_warning=r2.get("scope_warning"))

        result["ok"] = (result["begin"].get("state") == "ACTIVE"
                        and result["read_sheet1"]["count"] == 50
                        and result["read_sheet2"]["count"] == 4
                        and result["read_sheet2"]["sheets"] == ["Sheet2"])
    except Exception as exc:  # noqa: BLE001 - report the real failure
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

    out = evidence / "isolated-excel.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["evidence"] = str(out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()