"""Author integration check on an owned synthetic copy and fresh Excel instance."""
import gc
import json
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.append(str(ROOT.parent / "FollowMe-UI-Prototype/.venv/Lib/site-packages"))


def main():
    out = ROOT / "evidence/e3-live"
    out.mkdir(parents=True, exist_ok=True)
    existing = subprocess.check_output(["powershell", "-NoProfile", "-Command",
        "@(Get-Process -Name EXCEL -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id) | ConvertTo-Json -Compress"], text=True)
    if existing.strip() and json.loads(existing):
        raise RuntimeError("Existing Excel detected; no workbook accessed")
    target = out / "E3-Synthetic-Test.xlsx"
    if target.exists():
        raise RuntimeError("Preserve existing test copy; choose a new run directory")
    shutil.copyfile(ROOT / "outputs/followme-excel-demo-20261120/FollowMe-Demo.xlsx", target)
    import pythoncom
    import win32com.client
    import win32process
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QCoreApplication, QEvent, QElapsedTimer
    from PySide6.QtTest import QTest
    from followme_ui.application.task_client import LocalTaskClient
    from followme_ui.local_setup import TaskSetupWindow
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    record = dict(checks=[], completed=False, started_at=datetime.now(timezone.utc).isoformat(), model_calls=0)
    excel = book = window = client = None
    def check(name, value):
        record["checks"].append(dict(name=name, passed=bool(value)))
        if not value:
            raise AssertionError(name)
    def wait(predicate):
        elapsed = QElapsedTimer()
        elapsed.start()
        while not predicate() and elapsed.elapsed() < 20000:
            QTest.qWait(10)
        if not predicate():
            raise AssertionError("UI transition timeout: " + window.status.text())
    try:
        excel = win32com.client.DispatchEx("Excel.Application")
        record["owned_excel_pid"] = win32process.GetWindowThreadProcessId(excel.Hwnd)[1]
        excel.Visible = True
        book = excel.Workbooks.Open(str(target), UpdateLinks=0, ReadOnly=False)
        book.Worksheets("销售明细").Activate()
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        client = LocalTaskClient(sys.executable, ROOT)
        window = TaskSetupWindow(client, ROOT)
        window.show()
        wait(lambda: not window._busy)
        check("startup_no_task_no_read", window._state["state"] == "NO_TASK" and window.table.rowCount() == 0)
        values = dict(goal="检查销售合计", requirements="三项都要包含", expected="合计正确", workbook=str(target),
                      sheet="销售明细", area="B2:B5", result="B5")
        for key, value in values.items():
            window.fields[key].setText(value)
        window.buttons["propose"].click()
        wait(lambda: window.buttons["confirm"].isEnabled())
        check("preview_before_grant", not window._state["excel_allowed"] and window.table.rowCount() == 0)
        window.buttons["confirm"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        check("confirm_does_not_auto_read", window.table.rowCount() == 0 and window._state["snapshot_count"] == 0)
        window.buttons["read"].click()
        wait(lambda: not window._busy)
        check("real_authorized_cells", window.table.rowCount() == 4 and window.table.item(3, 2).text() == "200.0")
        check("real_formula_preserved", window.table.item(3, 3).text() == "=SUM(B2:B3)")
        window.grab().save(str(out / "e3-real-authorized-window.png"))
        window.buttons["pause"].click()
        wait(lambda: window.buttons["resume"].isEnabled())
        check("paused_view_cleared", window.table.rowCount() == 0 and not window.buttons["read"].isEnabled())
        try:
            client.request("READ").result(5)
            blocked = False
        except ValueError:
            blocked = True
        check("paused_worker_refuses_read", blocked)
        window.buttons["resume"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        book.Worksheets("销售明细").Range("B5").Formula = "=SUM(B2:B4)"
        window.buttons["read"].click()
        wait(lambda: not window._busy)
        check("resumed_fresh_values", window.table.rowCount() == 4 and window.table.item(3, 2).text() == "300.0")
        window.fields["area"].setText("B2:B6")
        window.buttons["propose"].click()
        wait(lambda: window.buttons["confirm"].isEnabled())
        check("expansion_pending_not_reading", window.table.rowCount() == 0 and not window.buttons["read"].isEnabled())
        window.buttons["confirm"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        window.buttons["read"].click()
        wait(lambda: not window._busy)
        check("expanded_only_after_confirmation", window.table.rowCount() == 5 and window.table.item(4, 1).text() == "blank")
        window.buttons["revoke"].click()
        wait(lambda: not window._busy)
        check("revoked_no_resume_or_read", not window.buttons["read"].isEnabled() and not window.buttons["resume"].isEnabled())
        check("no_cloud_or_screen_grant", not window._state["cloud_allowed"] and not window._state["screen_active"])
        record["completed"] = True
    except Exception as error:
        record["error"] = dict(type=type(error).__name__, message=str(error)[:1000])
    finally:
        if window:
            window.close()
            wait(lambda: window._closed)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        elif client:
            client.close().result(20)
            client.shutdown()
        if book:
            book.Close(SaveChanges=False)
        book = None
        gc.collect()
        if excel:
            excel.Quit()
        excel = None
        gc.collect()
        pythoncom.CoUninitialize()
        (out / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False))
    return 0 if record["completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
