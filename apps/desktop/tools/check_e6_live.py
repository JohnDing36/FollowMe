"""Author integration check on an owned synthetic copy and fresh Excel instance."""
import gc
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]
from followme_ui.application.runtime import console_python, require_local_source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default="e6-live-r6")
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    require_local_source(ROOT)
    import followme_ui
    runtime = dict(interpreter=sys.executable, console_python=str(console_python()),
                   desktop_source=str(Path(followme_ui.__file__).resolve()),
                   author_script=__file__, qt_platform=None)
    if args.preflight:
        from PySide6 import __version__
        print(json.dumps(dict(runtime, preflight_only=True, qt_version=__version__,
                              excel_reads=0, model_calls=0)))
        return 0
    if not args.run_id.replace("-", "").isalnum():
        raise ValueError("Invalid run id")
    out = ROOT / "evidence" / args.run_id
    out.mkdir(parents=True, exist_ok=True)
    existing = subprocess.check_output(["powershell", "-NoProfile", "-Command",
        "@(Get-Process -Name EXCEL -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id) | ConvertTo-Json -Compress"], text=True)
    if existing.strip() and json.loads(existing):
        raise RuntimeError("Existing Excel detected; no workbook accessed")
    target = out / "E6-Synthetic-Test.xlsx"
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
    record = dict(checks=[], completed=False, started_at=datetime.now(timezone.utc).isoformat(), model_calls=0,
                  runtime=runtime)
    excel = book = window = client = service = None
    def check(name, value):
        record["checks"].append(dict(name=name, passed=bool(value)))
        (out / "progress.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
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
        excel.WindowState = -4137
        book = excel.Workbooks.Open(str(target), UpdateLinks=0, ReadOnly=False)
        excel.ActiveWindow.WindowState = -4137
        from followme_local.service import LocalTaskService
        from local_excel_connector import LocalExcelConnector
        from local_authority_worker import dispatch
        from followme.contracts import ExcelSnapshot
        from hashlib import sha256
        sheet = book.Worksheets.Add()
        sheet.Name = "类型核验"
        sheet.Range("A1").Value2 = -2146826281
        sheet.Range("A2").Formula = "=1/0"
        sheet.Range("A3").ClearContents()
        sheet.Range("A4").Value2 = "本地合成文本"
        # Build the Excel wall-clock date inside Excel; assigning naive Python
        # datetime through pywin32 applies local-time conversion to VT_DATE.
        sheet.Range("A5").Formula = "=DATE(2026,11,21)+TIME(10,30,0)"
        sheet.Range("A5").NumberFormat = "yyyy-mm-dd hh:mm"
        sheet.Range("A6").Value2 = True
        sheet.Activate()
        excel.CalculateFull()
        child = subprocess.run([sys.executable, "-I", "-B", str(ROOT/"tools/e6_type_probe.py"), str(target)],
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if child.returncode:
            raise RuntimeError("Type child failed: " + child.stderr[:1000])
        probe = json.loads(child.stdout)
        check("types_before_confirm_no_grant", not probe["before_confirm_excel_allowed"])
        expected = ("number", "error", "blank", "text", "date_time", "boolean")
        record["type_observations"] = []
        for n, (proof, kind) in enumerate(zip(probe["snapshots"], expected, strict=True), 1):
            cell = sheet.Range(f"A{n}")
            is_error = bool(excel.WorksheetFunction.IsError(cell))
            raw, value = cell.Value2, cell.Value
            data = proof["serialized"]
            check(f"actual_type_{kind}", data["cell_type"] == kind and data["is_error"] == is_error)
            check(f"range_iserror_{kind}", is_error == (kind == "error"))
            same_object = book._oleobj_ == excel.ActiveWorkbook._oleobj_
            check(f"ole_identity_{kind}", same_object)
            check(f"wire_origin_{kind}", proof["bytes_equal"] and proof["origin"] == "controlled_unverified"
                and not proof["trusted_excel_source"] and proof["original_digest"] == proof["restored_digest"])
            record["type_observations"].append(dict(address=f"A{n}", cell_type=kind,
                iserror_range=is_error, value2_type=type(raw).__name__, value2=raw,
                value_type=type(value).__name__, value=str(value), ole_identity_equal=same_object, **proof))
            cell = None
        check("error_like_integer_remains_number", probe["snapshots"][0]["serialized"]["value"] == -2146826281)
        check("date_iso_preserved", probe["snapshots"][4]["serialized"]["value"].startswith("2026-11-21T10:30"))
        sheet = None
        book.Worksheets("销售明细").Activate()
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        client = LocalTaskClient(sys.executable, ROOT)
        window = TaskSetupWindow(client, ROOT)
        window.move(0,0)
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
        window.grab().save(str(out / "e6-real-authorized-window.png"))

        import win32gui
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import QPoint
        owned_hwnd = win32gui.GetAncestor(int(excel.ActiveWindow.Hwnd), 2)
        def request_foreground(hwnd, name):
            if win32gui.GetForegroundWindow() != hwnd:
                print("FOCUS_REQUEST " + name, flush=True)
                timer = QElapsedTimer()
                timer.start()
                while win32gui.GetForegroundWindow() != hwnd and timer.elapsed() < 60000:
                    QTest.qWait(50)
                if win32gui.GetForegroundWindow() != hwnd:
                    raise AssertionError("Foreground handoff not completed: " + name)
            QTest.qWait(100)
        def foreground_excel():
            request_foreground(owned_hwnd, "EXCEL")
        def start_visual():
            foreground_excel()
            window.buttons["guide"].click()
            wait(lambda: window.guide.overlay.isVisible())
        def target_rect():
            overlay = window.guide.overlay
            point = overlay.mapToGlobal(overlay._target.topLeft())
            return [point.x(),point.y(),overlay._target.width(),overlay._target.height()]
        start_visual()
        record["visual_rect_initial"] = initial = target_rect()
        check("real_overlay_visible_for_B5", window.guide._address == "B5" and window.guide.overlay.isVisible())
        check("overlay_does_not_steal_focus", win32gui.GetForegroundWindow() == owned_hwnd)
        guide_hwnd = int(window.guide.overlay.winId())
        styles = win32gui.GetWindowLong(guide_hwnd,-20)
        check("overlay_native_input_transparent", bool(styles & 0x20) and bool(styles & 0x08000000))
        screen = QGuiApplication.primaryScreen()
        record["display"] = dict(screen_count=len(QGuiApplication.screens()),ratio=screen.devicePixelRatio(),logical_size=[screen.geometry().width(),screen.geometry().height()])
        ratio = screen.devicePixelRatio()
        center = (round((initial[0]+initial[2]/2)*ratio),round((initial[1]+initial[3]/2)*ratio))
        import ctypes
        user32=ctypes.WinDLL("user32",use_last_error=True)
        user32.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
        old_dpi=user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        try:
            hits=[]
            hit_timer=QElapsedTimer(); hit_timer.start()
            while True:
                hit_hwnd = win32gui.GetAncestor(win32gui.WindowFromPoint(center),2)
                hits.append(dict(hwnd=hit_hwnd,window_class=win32gui.GetClassName(hit_hwnd)))
                if hit_hwnd==owned_hwnd or hit_timer.elapsed()>5000: break
                QTest.qWait(100)
            record["native_hit_test"]=dict(physical_center=center,hit_hwnd=hit_hwnd,expected_hwnd=owned_hwnd,
                hit_class=win32gui.GetClassName(hit_hwnd),foreground=win32gui.GetForegroundWindow(),
                transient_hits=hits,wait_ms=hit_timer.elapsed())
        finally:
            user32.SetThreadDpiAwarenessContext(old_dpi)
        check("native_hit_test_passes_to_excel", hit_hwnd == owned_hwnd)
        bounds=win32gui.GetWindowRect(owned_hwnd)
        image=screen.grabWindow(0)
        from PySide6.QtCore import QRect
        crop=QRect(bounds[0],bounds[1],bounds[2]-bounds[0],bounds[3]-bounds[1]).intersected(image.rect())
        image.copy(crop).save(str(out/"e6-excel-highlight-and-arrow.png"))
        request_foreground(int(window.winId()), "FOLLOWME")
        wait(lambda:not window.guide.overlay.isVisible())
        before_count=client.request("STATE").result(5)["locate_count"]
        QTest.qWait(700)
        after_count=client.request("STATE").result(5)["locate_count"]
        check("real_followme_foreground_hides_overlay", win32gui.GetForegroundWindow()==int(window.winId()) and not window.guide.overlay.isVisible())
        check("real_followme_foreground_no_poll_budget", before_count==after_count)
        foreground_excel()
        wait(lambda:window.guide.overlay.isVisible())
        check("real_return_excel_restores_fresh_guide", window.guide.active)
        original_width=book.Worksheets("销售明细").Columns("B").ColumnWidth
        original_text=book.Worksheets("销售明细").Range("B5").Text
        book.Worksheets("销售明细").Columns("B").ColumnWidth=4
        wait(lambda:window.guide.overlay.isVisible() and target_rect()[2]<initial[2])
        check("display_text_change_keeps_semantically_same_guidance", window.guide.active and book.Worksheets("销售明细").Range("B5").Text!=original_text)
        book.Worksheets("销售明细").Columns("B").ColumnWidth=original_width
        wait(lambda:window.guide.overlay.isVisible() and target_rect()[2]==initial[2])
        excel.ActiveWindow.Zoom = 125
        wait(lambda:window.guide.overlay.isVisible() and target_rect()[2] > initial[2])
        record["visual_rect_zoom125"] = zoomed = target_rect()
        check("zoom_repositions_highlight", zoomed[2] > initial[2])
        excel.ActiveWindow.ScrollRow = 2
        wait(lambda:window.guide.overlay.isVisible() and target_rect()[1] < zoomed[1])
        record["visual_rect_scrollrow2"] = target_rect()
        check("scroll_repositions_highlight", target_rect()[1] < zoomed[1])
        excel.ActiveWindow.ScrollRow = 30
        wait(lambda:not window.guide.active)
        check("offscreen_target_stops_overlay_and_clears_evidence_view", not window.guide.overlay.isVisible() and window.table.rowCount()==0)
        excel.ActiveWindow.ScrollRow = 1
        excel.ActiveWindow.Zoom = 100
        window.buttons["read"].click()
        wait(lambda:not window._busy)
        start_visual()
        book.Worksheets("销售明细").Range("B5").Formula = "=SUM(B2:B4)"
        wait(lambda:not window.guide.active)
        check("changed_cell_stops_old_guidance", not window.guide.overlay.isVisible() and window.table.rowCount()==0)
        book.Worksheets("销售明细").Range("B5").Formula = "=SUM(B2:B3)"
        window.buttons["read"].click()
        wait(lambda:not window._busy)
        excel.ActiveWindow.SplitRow=1
        excel.ActiveWindow.FreezePanes=True
        window.buttons["guide"].click()
        wait(lambda:not window.guide.active)
        check("freeze_view_refuses_visual_location", not window.guide.overlay.isVisible() and window.table.rowCount()==0)
        excel.ActiveWindow.FreezePanes=False
        excel.ActiveWindow.SplitRow=0
        window.buttons["read"].click()
        wait(lambda:not window._busy)
        book.Worksheets("销售明细").Range("B5:C5").Merge()
        window.buttons["guide"].click()
        wait(lambda:not window.guide.active)
        check("merged_cell_refuses_visual_location", not window.guide.overlay.isVisible() and window.table.rowCount()==0)
        book.Worksheets("销售明细").Range("B5:C5").UnMerge()
        window.buttons["read"].click()
        wait(lambda:not window._busy)
        start_visual()

        window.buttons["pause"].click()
        check("pause_immediately_hides_overlay", not window.guide.overlay.isVisible())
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
        window.buttons["read"].click()
        window.buttons["pause"].click()
        check("real_read_pause_queued", window._stop_pending == "PAUSE" and "尚未确认" in window.status.text())
        wait(lambda: not window._busy)
        check("real_queued_pause_ack", window._state["state"] == "PAUSED" and not window._state["excel_allowed"] and window.table.rowCount() == 0)
        window.buttons["resume"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        window.buttons["revoke"].click()
        wait(lambda: not window._busy)
        check("revoked_no_resume_or_read", not window.buttons["read"].isEnabled() and not window.buttons["resume"].isEnabled())
        check("no_cloud_or_screen_grant", not window._state["cloud_allowed"] and not window._state["screen_active"])
        record["model_calls"] = 0
        record["diagnostic_probe_during_gui"] = False
        record["completed"] = True
    except Exception as error:
        record["error"] = dict(type=type(error).__name__, message=str(error)[:1000])
        if window and client:
            record["visual_debug"] = dict(active=window.guide.active,inflight=window.guide._inflight,
                qt_state=str(qt.applicationState()),last_sent=window.guide._last_sent,last_visible=window.guide._last_visible)
            try: record["worker_state_on_failure"]=client.request("STATE").result(5)
            except Exception: record["worker_state_on_failure"]="Unavailable"
    finally:
        record["cleanup_errors"] = []
        def cleanup(name, action):
            try:
                action()
            except Exception as error:
                record["cleanup_errors"].append(dict(step=name, type=type(error).__name__, message=str(error)[:500]))
        if service:
            cleanup("type_service_close", service.close)
            service = None
        if window:
            cleanup("window_close", window.close)
            cleanup("window_close_ack", lambda: wait(lambda: window._closed))
            cleanup("deferred_delete", lambda: QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete))
        elif client:
            cleanup("client_close", lambda: client.close().result(20))
            cleanup("client_shutdown", client.shutdown)
        if book is not None:
            cleanup("owned_book_close", lambda: book.Close(SaveChanges=False))
        book = None
        gc.collect()
        if excel is not None:
            cleanup("owned_excel_quit", excel.Quit)
        excel = None
        gc.collect()
        cleanup("author_apartment_uninitialize", pythoncom.CoUninitialize)
        if record["cleanup_errors"]:
            record["completed"] = False
        (out / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(completed=record["completed"], checks=len(record["checks"]),
        failed=[c["name"] for c in record["checks"] if not c["passed"]],
        owned_excel_pid=record.get("owned_excel_pid"), error=record.get("error"))))
    return 0 if record["completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
