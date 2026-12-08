"""Isolated, programmatic Excel event check (no foreground, no user workbook).

Verifies Change, Calculate, save result, save-cancel and before-close events on a
fresh DispatchEx instance with a synthetic workbook. Programmatic triggers are
labelled as such; they are NOT user edits.
"""
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

import pythoncom
import win32com.client

EVENTS = []
CANCEL_SAVE = [False]


class Sink:
    def OnSheetChange(self, Sh, Target):
        EVENTS.append(dict(kind="change", sheet=str(Sh.Name), address=str(Target.Address),
                           source="programmatic"))

    def OnSheetCalculate(self, Sh):
        EVENTS.append(dict(kind="calculate", sheet=str(Sh.Name), source="programmatic"))

    def OnWorkbookBeforeSave(self, Wb, SaveAsUI, Cancel):
        EVENTS.append(dict(kind="before_save", save_as_ui=bool(SaveAsUI), source="programmatic"))
        if CANCEL_SAVE[0]:
            CANCEL_SAVE[0] = False
            Cancel[0] = True

    def OnWorkbookAfterSave(self, Wb, Success):
        EVENTS.append(dict(kind="after_save", success=bool(Success), source="programmatic"))

    def OnWorkbookBeforeClose(self, Wb, Cancel):
        EVENTS.append(dict(kind="before_close", source="programmatic"))


def pump(times=40, delay=0.02):
    for _ in range(times):
        pythoncom.PumpWaitingMessages()
        time.sleep(delay)


def main():
    root = Path(tempfile.mkdtemp(prefix="followme-e19r1-evt-"))
    evidence = root / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    result = dict(ok=False, steps={})
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = None
    wb = None
    try:
        raw = win32com.client.DispatchEx("Excel.Application")
        raw.Visible = False
        raw.DisplayAlerts = False
        app = win32com.client.DispatchWithEvents(raw, Sink)
        wb = app.Workbooks.Add()
        ws = wb.Worksheets(1)
        ws.Name = "Sheet1"
        ws.Range("A1").Value = 10
        pump()

        before = len(EVENTS)
        ws.Range("A2").Value = 20
        pump()
        result["steps"]["change"] = any(e["kind"] == "change" for e in EVENTS[before:])

        before = len(EVENTS)
        ws.Range("B1").Formula = "=A1+A2"
        pump()
        app.CalculateFull()
        pump()
        result["steps"]["calculate"] = any(e["kind"] == "calculate" for e in EVENTS[before:])
        result["computed_B1"] = ws.Range("B1").Value

        book_path = str(root / "followme_e19r1_events.xlsx")
        before = len(EVENTS)
        wb.SaveAs(book_path)
        pump()
        result["steps"]["save_success"] = any(
            e["kind"] == "after_save" and e["success"] for e in EVENTS[before:])

        # save cancellation: WorkbookBeforeSave sets Cancel=True once
        CANCEL_SAVE[0] = True
        before = len(EVENTS)
        try:
            wb.Save()
        except Exception as exc:  # noqa: BLE001
            result["save_cancel_exception"] = repr(exc)
        pump()
        result["steps"]["save_cancel"] = (
            any(e["kind"] == "before_save" for e in EVENTS[before:])
            and not any(e["kind"] == "after_save" for e in EVENTS[before:]))

        before = len(EVENTS)
        wb.Close(SaveChanges=False)
        pump()
        result["steps"]["before_close"] = any(e["kind"] == "before_close" for e in EVENTS[before:])
        wb = None
        result["event_count"] = len(EVENTS)
        result["events"] = EVENTS
        result["ok"] = all(result["steps"].get(k) for k in
                           ("change", "calculate", "save_success", "save_cancel", "before_close"))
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
    out = evidence / "isolated-events.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["evidence"] = str(out)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()