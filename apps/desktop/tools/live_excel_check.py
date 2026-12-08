"""Opt-in author integration check, writes only its own synthetic workbook copy.

Not part of the read-only product. Refuses to run while another Excel process
exists. Owns a fresh Excel instance and closes only that instance in finally.
"""
import argparse
from datetime import datetime, timezone
import gc
import json
from pathlib import Path
import shutil
import subprocess
import sys
import re
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def excel_pids():
    output = subprocess.check_output([
        "powershell", "-NoProfile", "-Command",
        "@(Get-Process -Name EXCEL -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id) | ConvertTo-Json -Compress",
    ], text=True, encoding="utf-8", timeout=10)
    value = json.loads(output) if output.strip() else []
    return value if isinstance(value, list) else [value]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-synthetic-checks", action="store_true", required=True)
    parser.add_argument("--run-id", default="r2")
    parser.add_argument("--include-client-kill", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", args.run_id):
        raise ValueError("Invalid run id")
    out = ROOT / "evidence" / "live-excel" / args.run_id
    out.mkdir(parents=True, exist_ok=True)
    record = {"started_at": datetime.now(timezone.utc).isoformat(), "kind": "AUTHOR_LIVE_EXCEL_INTEGRATION",
              "existing_excel_pids": excel_pids(), "checks": [], "complete": False,
              "real_modal_or_cell_edit_timeout_tested": False, "human_five_minute_rehearsal": False}
    if record["existing_excel_pids"]:
        record["blocked"] = "Existing Excel detected; no workbook was accessed."
        (out / "live-excel-check.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"blocked": record["blocked"]}))
        return 2
    import pythoncom
    import win32com.client
    import win32process
    from followme_ui.excel_demo.process_reader import ProcessReader
    from followme_ui.excel_demo.backend import ExcelDemoBackend
    from followme_ui.excel_demo.protocol import ReadFailure
    from followme_ui.application.dto import make_command

    sample = ROOT / "outputs" / "followme-excel-demo-20261120" / "FollowMe-Demo.xlsx"
    target = out / "FollowMe-E2-Live-Test.xlsx"
    if target.exists():
        raise RuntimeError("Synthetic test copy already exists; preserve prior evidence and choose a new run directory.")
    shutil.copyfile(sample, target)
    record["synthetic_test_file"] = str(target)
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = book = sheet = reader = backend = other = None
    owned_pid = None

    def check(name, passed, **facts):
        record["checks"].append(dict(name=name, passed=bool(passed), **facts))
        print(json.dumps(record["checks"][-1], ensure_ascii=False), flush=True)
        if not passed:
            raise AssertionError(name)

    def settle():
        end = monotonic() + 5
        while app.CalculationState != 0 and monotonic() < end:
            pythoncom.PumpWaitingMessages()
            sleep(.05)
        if app.CalculationState != 0:
            raise RuntimeError("Owned Excel did not finish calculating")

    def new_reader():
        return ProcessReader(target, "销售明细", sys.executable, timeout=3)

    def snapshot():
        return backend.get_snapshot().result(8)

    def submit(kind, payload=None):
        state = snapshot()
        return backend.submit(make_command(kind, state.active_task.active_task_id, payload)).result(8)

    try:
        app = win32com.client.DispatchEx("Excel.Application")
        owned_pid = win32process.GetWindowThreadProcessId(app.Hwnd)[1]
        if owned_pid in record["existing_excel_pids"]:
            owned_pid = None
            raise RuntimeError("DispatchEx returned an existing process; refusing workbook access")
        record["owned_excel_pid"] = owned_pid
        record["excel_version"] = app.Version
        app.Visible = True
        book = app.Workbooks.Open(str(target), UpdateLinks=0, ReadOnly=False)
        sheet = book.Worksheets("销售明细")
        book.Activate()
        sheet.Activate()
        settle()
        check("real_com_iserror_range_and_variant", not bool(app.WorksheetFunction.IsError(sheet.Range("B2"))),
              value2_type=type(sheet.Range("B2").Value2).__name__, calculation_state=int(app.CalculationState))
        check("real_com_workbook_identity", all(app.ActiveWorkbook._oleobj_ == book._oleobj_ for _ in range(5)))
        reader = new_reader()
        # Give Excel its normal ROT registration opportunity after becoming visible.
        first = None
        failures = []
        for _ in range(4):
            try:
                first = reader.read()
                break
            except ReadFailure as error:
                failures.append(error.code)
                pythoncom.PumpWaitingMessages()
                sleep(.25)
        check("real_child_getactiveobject_initial_read", first is not None and first.values == (120, 80, 100, 200), prior_failures=failures)
        reader.close()
        reader = None

        backend = ExcelDemoBackend(target, "销售明细", new_reader)
        backend.open().result(8)
        check("backend_real_context", len(snapshot().context) == 4)
        submit("REQUEST_GUIDE_NEXT")
        plan = snapshot().guidance[0]
        submit("REPORT_STEP_ACTION", {"guidance_id": plan.guidance_id, "step_id": plan.current_step_id})
        submit("REQUEST_VERIFICATION")
        check("self_report_real_wrong_formula_not_pass", snapshot().verifications[0].status == "FAILED")
        check("wrong_formula_cannot_finish", submit("REQUEST_TASK_END", {"requested_outcome": "FINISHED"}).disposition == "REJECTED")
        sheet.Range("B5").Formula = "=SUM(B2:B4)"
        settle()
        submit("REQUEST_VERIFICATION")
        check("real_sum_formula_pass", snapshot().verifications[0].status == "PASSED", actual_total=float(sheet.Range("B5").Value2))
        sheet.Range("B5").Formula = "=B2+B3+B4"
        settle()
        submit("REQUEST_VERIFICATION")
        check("real_alternative_formula_pass", snapshot().verifications[0].status == "PASSED")
        sheet.Range("B4").Value2 = 110
        settle()
        check("real_edit_invalidates_old_pass", snapshot().verifications[0].status != "PASSED", actual_total=float(sheet.Range("B5").Value2))
        check("real_edit_blocks_old_finish", submit("REQUEST_TASK_END", {"requested_outcome": "FINISHED"}).disposition == "REJECTED")
        submit("REQUEST_VERIFICATION")
        check("real_changed_input_reverification", snapshot().verifications[0].status == "PASSED")
        submit("REQUEST_TASK_END", {"requested_outcome": "FINISHED"})
        state = snapshot()
        check("real_finish_historical_and_reading_stopped", state.task_catalog.tasks[0].backend_product_status.value == "completed"
              and not state.context and "历史核验" in state.verifications[0].summary)
        backend.close().result(8)
        backend.shutdown()
        backend = None

        sheet.Range("B4").Value2 = 100
        sheet.Range("B5").Formula = "=SUM(B2:B3)"
        settle()
        reader = new_reader()
        check("real_reset_initial_read", reader.read().values == (120, 80, 100, 200))
        for name, value, formula in (("error", None, "=NA()"), ("text", "not a number", None),
                                     ("boolean", True, None), ("blank", None, None), ("number", 120, None)):
            if formula:
                sheet.Range("B2").Formula = formula
            else:
                sheet.Range("B2").Value2 = value
            settle()
            try:
                got = reader.read()
                code = None
            except ReadFailure as error:
                code = error.code
            check("real_value_" + name, code is None if name == "number" else code in ("CELL_ERROR", "UNSUPPORTED_VALUE"), failure_code=code)
        sheet.Range("B2").Value2 = 120
        settle()
        other = app.Workbooks.Add()
        try:
            reader.read()
            code = None
        except ReadFailure as error:
            code = error.code
        check("real_other_workbook_rejected", code == "TARGET_INACTIVE", failure_code=code)
        other.Close(SaveChanges=False)
        other = None
        book.Activate()
        sheet.Activate()
        check("real_return_to_original_recovers", reader.read().values == (120, 80, 100, 200))
        extra = book.Worksheets.Add()
        extra.Name = "边界检查"
        try:
            reader.read()
            code = None
        except ReadFailure as error:
            code = error.code
        check("real_other_sheet_rejected", code == "SHEET_MISMATCH", failure_code=code)
        sheet.Activate()
        extra = None
        book.Close(SaveChanges=False)
        sheet = book = None
        gc.collect()
        book = app.Workbooks.Open(str(target), UpdateLinks=0, ReadOnly=False)
        sheet = book.Worksheets("销售明细")
        sheet.Activate()
        settle()
        try:
            reader.read()
            code = None
        except ReadFailure as error:
            code = error.code
        check("real_same_path_reopen_rejected", code in ("TARGET_MISMATCH", "TARGET_INACTIVE", "EXCEL_UNAVAILABLE"), failure_code=code)
        reader.close()
        reader = new_reader()
        check("real_new_reader_after_reopen", reader.read().values == (120, 80, 100, 200))
        reader.close()
        reader = None
        # Real Excel + actual native Qt widgets, driven with QTest. This is an
        # author integration check, not a human usability rehearsal.
        sys.path.append(str(ROOT.parent / "FollowMe-UI-Prototype" / ".venv" / "Lib" / "site-packages"))
        from PySide6.QtCore import QElapsedTimer, Qt
        from PySide6.QtGui import QFont
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from followme_ui.composition import build_desktop
        from followme_ui.excel_demo.panel import ExcelExercisePanel
        from followme_ui.presentation.theme import STYLESHEET
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        qt.setStyle("Fusion")
        qt.setFont(QFont("Microsoft YaHei UI", 10))
        qt.setStyleSheet(STYLESHEET)
        backend = ExcelDemoBackend(target, "销售明细", new_reader)
        desktop = build_desktop(port=backend, exercise_panel=ExcelExercisePanel(backend))
        desktop.main.resize(1320, 850)
        desktop.floating.resize(380, 500)

        gui_wait_count = []
        def qt_wait(predicate):
            gui_wait_count.append(1)
            timer = QElapsedTimer()
            timer.start()
            while not predicate() and timer.elapsed() < 10000:
                QTest.qWait(10)
            if not predicate():
                current = desktop.presenter.state()
                record["gui_wait_failure"] = {"wait_number": len(gui_wait_count), "delivery": current.delivery_state,
                    "notice": current.notice, "verify_text": desktop.main.workspace.verification.result.text(),
                    "verify_enabled": desktop.main.workspace.verification.verify.isEnabled(),
                    "snapshot": current.snapshot.model_dump(mode="json") if current.snapshot else None}
                desktop.main.grab().save(str(out / "actual-excel-failure-main.png"))
                raise AssertionError("Native Qt + actual Excel state not reached at wait " + str(len(gui_wait_count)))

        def click(widget):
            desktop.main.page_scroll.ensureWidgetVisible(widget)
            QApplication.processEvents()
            qt_wait(lambda: widget.isVisible() and widget.isEnabled())
            # Activate the actual Qt button signal. Pixel click layout/focus
            # behavior is covered separately; human rehearsal remains pending.
            widget.click()

        try:
            desktop.main.show()
            desktop.floating.show()
            desktop.start()
            qt_wait(lambda: desktop.main.workspace.task_id is not None and desktop.main.workspace.verification.verify.isEnabled())
            check("native_qt_actual_excel_ready", qt.platformName() == "windows" and desktop.main.mode_badge.text() == "Excel 只读演示")
            desktop.main.grab().save(str(out / "actual-excel-initial-main.png"))
            desktop.floating.grab().save(str(out / "actual-excel-initial-floating.png"))
            click(desktop.main.workspace.quick_actions[1])
            qt_wait(lambda: desktop.main.workspace.guidance.report.isEnabled())
            click(desktop.main.workspace.guidance.report)
            click(desktop.main.workspace.verification.verify)
            qt_wait(lambda: desktop.main.workspace.verification.result.text() == "仍需调整")
            check("native_qt_actual_self_report_fails", not desktop.main.workspace.verification.finish.isEnabled())
            sheet.Range("B5").Formula = "=SUM(B2:B4)"
            settle()
            desktop.presenter.refresh()
            qt_wait(lambda: not desktop.presenter.state().snapshot.alerts
                    and desktop.main.workspace.verification.result.text() == "等待核验"
                    and desktop.main.workspace.verification.verify.isEnabled())
            click(desktop.main.workspace.verification.verify)
            qt_wait(lambda: desktop.main.workspace.verification.result.text() == "核验通过")
            check("native_qt_actual_sum_pass", desktop.main.workspace.verification.finish.isEnabled())
            desktop.main.grab().save(str(out / "actual-excel-passed-main.png"))
            sheet.Range("B5").Formula = "=B2+B3+B4"
            settle()
            desktop.presenter.refresh()
            qt_wait(lambda: desktop.main.workspace.verification.result.text() == "等待核验")
            click(desktop.main.workspace.verification.verify)
            qt_wait(lambda: desktop.main.workspace.verification.result.text() == "核验通过")
            check("native_qt_actual_alternative_pass", True)
            sheet.Range("B4").Value2 = 110
            settle()
            desktop.presenter.refresh()
            qt_wait(lambda: not desktop.main.workspace.verification.finish.isEnabled())
            check("native_qt_actual_edit_invalidates_pass", desktop.main.workspace.verification.result.text() != "核验通过")
            click(desktop.main.workspace.verification.verify)
            qt_wait(lambda: desktop.main.workspace.verification.result.text() == "核验通过")
            click(desktop.main.workspace.verification.finish)
            qt_wait(lambda: desktop.main.workspace.task_badge.text() == "已完成")
            check("native_qt_actual_task_end_historical", "历史核验" in desktop.main.workspace.verification.summary.text())
        finally:
            desktop.close()
            backend = None
            QApplication.processEvents()

        sheet.Range("B4").Value2 = 100
        sheet.Range("B5").Formula = "=SUM(B2:B3)"
        settle()
        if not args.include_client_kill:
            record["idle_real_com_client_kill_recovery_tested"] = False
            record["complete"] = True
            return 0
        # Hold a real COM reference in a deliberately stalled test client. This
        # proves process-kill recovery on an idle Excel server, not modal/edit state.
        stalled = out / "held_com_client.py"
        ready = out / "held-com.ready"
        stalled.write_text(
            "import sys,time,pathlib,pythoncom,win32com.client\n"
            "pythoncom.CoInitialize()\n"
            "excel=win32com.client.GetActiveObject('Excel.Application')\n"
            "book=excel.ActiveWorkbook\n"
            f"assert pathlib.Path(book.FullName).resolve()==pathlib.Path({str(target)!r}).resolve()\n"
            f"pathlib.Path({str(ready)!r}).write_text('holding real COM reference')\n"
            "time.sleep(30)\n", encoding="utf-8")
        readers = []
        def timeout_then_real():
            obj = ProcessReader(target, "销售明细", sys.executable, worker_path=stalled) if not readers else new_reader()
            readers.append(obj)
            return obj
        backend = ExcelDemoBackend(target, "销售明细", timeout_then_real)
        backend.open().result(8)
        check("real_com_client_timeout_retired", ready.exists() and readers[0].forced_stop and readers[0]._process.poll() is not None)
        sheet.Range("B2").Value2 = 121
        settle()
        check("owned_excel_editable_after_client_kill", sheet.Range("B2").Value2 == 121)
        backend.reset_exercise().result(8)
        state = snapshot()
        check("real_backend_reset_after_client_kill", len(state.context) == 4 and state.context[0].display_value == "121")
        backend.close().result(8)
        backend.shutdown()
        backend = None
        record["idle_real_com_client_kill_recovery_tested"] = True
        record["complete"] = True
    except Exception as error:
        record["error"] = {"type": type(error).__name__, "message": str(error)[:1000]}
        print(json.dumps(record["error"], ensure_ascii=False), flush=True)
    finally:
        try:
            if backend:
                backend.close().result(8)
                backend.shutdown()
            if reader:
                reader.close()
        except Exception as error:
            record["reader_cleanup_error"] = type(error).__name__
        try:
            if owned_pid is not None:
                if other:
                    other.Close(SaveChanges=False)
                if book:
                    book.Close(SaveChanges=False)
                other = sheet = book = None
                gc.collect()
                app.Quit()
                record["owned_excel_quit_returned"] = True
        except Exception as error:
            record["owned_excel_cleanup_error"] = type(error).__name__
        app = None
        gc.collect()
        pythoncom.CoUninitialize()
        if owned_pid is not None:
            for _ in range(4):
                if owned_pid not in excel_pids():
                    break
                sleep(.25)
            record["owned_excel_exited_before_harness_return"] = owned_pid not in excel_pids()
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        (out / "live-excel-check.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if record["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
