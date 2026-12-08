"""Offline desktop rehearsal for the total-omission reminder chain.

Real Excel (isolated instance, temp copy), real UIA/COM cell localization and the
real Qt overlay. NO model call: the ANALYZE conclusion is replayed as a test
payload clearly labelled TEST_REPLAY and bound to this run's real evidence ids.
Formula edits are tool operations on the throw-away copy and are recorded.
"""
import argparse
import json
import shutil
import sys
import time
from concurrent.futures import Future
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.result_review import confirm_simple_total_omission
from local_excel_connector import LocalExcelConnector
import run_understand_acceptance as ua


class ReplayModel:
    def status(self):
        return dict(state="TEST_TRANSPORT", verified_call=False, model="test-replay")

    def understand(self, **kwargs):
        raise AssertionError("no understanding in this rehearsal")

    def analyze(self, **kwargs):
        raise AssertionError("no real analysis in this rehearsal")

    def respond(self, **kwargs):
        raise AssertionError("no chat in this rehearsal")


class Client:
    def __init__(self, service):
        self.service = service

    def request(self, op, params=None):
        params = params or {}
        future = Future()
        try:
            if op == "PROBE":
                result = self.service.reader.probe()
            elif op == "BEGIN_INTENT":
                result = self.service.begin_intent(**params)
            elif op == "STATE":
                result = self.service.state()
            elif op == "READ":
                result = self.service.read()
            elif op == "SET_CLOUD":
                result = self.service.set_cloud(params["allow"])
            elif op == "LOCATE":
                result = self.service.locate(params["snapshot_id"])
            elif op == "LOCATE_TARGET":
                result = self.service.locate_target(params)
            else:
                raise ValueError("unsupported op " + op)
            future.set_result(result)
        except Exception as error:
            future.set_exception(error)
        return future

    def close(self):
        future = Future()
        future.set_result(None)
        return future

    def shutdown(self):
        pass


def wait_until(predicate, timeout=4.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QTest.qWait(int(step * 1000))
        if predicate():
            return True
    return predicate()


def build_advice(window, b8_evidence):
    addresses = {window.table.item(i, 4).text(): window.table.item(i, 0).text()
                 for i in range(window.table.rowCount())}
    return dict(
        summary="【测试回放·非真实AI】B8 合计公式 =SUM(B2:B6) 只覆盖到 5 月，漏掉 6 月 B7。",
        hint="核对合计求和范围。",
        steps=[dict(text="查看 B8 公式的求和范围", target_kind="cell",
                    target_evidence_id=b8_evidence, target_address="B8",
                    done_when="B8 公式覆盖全部明细"),
               dict(text="把 B8 公式改为覆盖全部明细", target_kind="cell",
                    target_evidence_id=b8_evidence, target_address="B8",
                    done_when="B8 公式覆盖全部明细")],
        needs_clarification=False, question="",
        evidence_ids=list(addresses),
        diagnostics_status="PROVIDED",
        issues=[dict(target_evidence_id=b8_evidence, target_address="B8",
                     issue_type="求和范围遗漏",
                     reason="公式 =SUM(B2:B6) 未包含 B7（6月）。",
                     impact="合计少计 12800。", uncertainty="需用户确认表结构。")],
        task_id=window._state["task_id"], task_revision=window._state["task_revision"],
        permission_version=window._state["permission_version"],
        model_status="TEST_TRANSPORT", analysis_source="TEST_REPLAY", task_completed=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--sheet", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--screenshot", required=True)
    args = parser.parse_args()
    source = Path(args.source)
    copy = source.with_name(source.stem + "-rehearsal-copy.xlsx")
    shutil.copy2(source, copy)

    record = dict(rehearsal="total-omission-reminder", source=str(source), copy=str(copy),
                  sheet=args.sheet, real_model_requests=0,
                  tool_operations=["复制为临时副本", "修改副本 B8 公式为 =SUM(B2:B7)"],
                  app = None, pid = None)
    app = None
    book = None
    window = None
    try:
        app, book = ua._open_isolated_excel(copy)
        book.Close(False)
        app.Workbooks.Open(str(copy), 0, False)      # read-write copy
        book = app.ActiveWorkbook
        pid = ua._excel_pid(app)
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=ReplayModel(),
                                   evidence_root=Path(copy.parent / "rehearsal-evidence"))
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        window = TaskSetupWindow(Client(service), copy.parent)
        window.show()
        wait_until(lambda: not window._busy)
        window.e19_pick.click()
        wait_until(lambda: window._probed is not None and not window._busy)
        window.fields["goal"].setText("检查这张销售表的合计是否正确，发现问题时指导我修改。")
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window.e19_begin.click()
        wait_until(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
        window._observe_now()
        wait_until(lambda: not window._busy)
        addresses = {window.table.item(i, 4).text(): window.table.item(i, 0).text()
                     for i in range(window.table.rowCount())}
        b8_evidence = next(evid for evid, addr in addresses.items() if addr == "B8")
        record["stage"] = "replay_analyze"
        window._done("ANALYZE", build_advice(window, b8_evidence), None)
        QTest.qWait(150)
        reminder = window.e19_quiet.text()
        record["reminder_text"] = reminder
        record["reminder_shown"] = "主动提醒" in reminder and "B8" in reminder and "B7" in reminder
        record["error_card"] = window._last_error_card is not None

        # Real localization requires Excel in the foreground.
        record["stage"] = "foreground"
        import win32gui
        hwnd = int(getattr(connector, "_hwnd", 0) or 0) or int(app.Hwnd)
        try:
            app.Activate()
        except Exception:
            pass
        for setter in (win32gui.SetForegroundWindow, win32gui.BringWindowToTop):
            try:
                setter(hwnd)
            except Exception:
                pass
        foreground = wait_until(lambda: int(win32gui.GetForegroundWindow()) == int(hwnd), timeout=5.0)
        record["excel_foreground"] = bool(foreground)
        if foreground:
            record["stage"] = "issue_guide"
            window.buttons["guide"].setEnabled(True)
            window._issue_guide()
            visible = wait_until(lambda: window.guide.overlay.isVisible(), timeout=4.0)
            record["overlay_visible"] = bool(visible)
            record["guide_active"] = bool(window.guide.active)
            overlay_rect = window.guide.overlay.geometry()
            record["overlay_logical_rect"] = [overlay_rect.x(), overlay_rect.y(),
                                              overlay_rect.width(), overlay_rect.height()]
            record["stage"] = "locate_expected"
            located = service.locate(b8_evidence)
            geometry = located.get("geometry") or {}
            ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0
            record["locate_visible"] = bool(geometry.get("visible"))
            record["locate_physical_rect"] = geometry.get("rect")
            if geometry.get("rect"):
                left, top, right, bottom = geometry["rect"]
                expected = [int(round(left / ratio)), int(round(top / ratio)),
                            int(round((right - left) / ratio)), int(round((bottom - top) / ratio))]
                actual = record["overlay_logical_rect"]
                record["rect_matches_locate"] = all(abs(a - b) <= 2 for a, b in zip(actual, expected))
                record["expected_logical_rect"] = expected
            record["stage"] = "screenshot"
            QApplication.primaryScreen().grabWindow(0).save(args.screenshot)
            record["screenshot"] = args.screenshot
        else:
            record["location_skipped_reason"] = "会话无法把隔离 Excel 置前台（无人值守/非交互桌面），真实定位与覆盖层未执行"
            record["overlay_visible"] = None
            record["rect_matches_locate"] = None
            record["guidance_never_started"] = True

        # Tool operation on the throw-away copy, then normal auto-observation.
        record["formula_before"] = str(book.Worksheets(args.sheet).Range("B8").Formula)
        record["stage"] = "modify_formula"
        book.Worksheets(args.sheet).Range("B8").Formula = "=SUM(B2:B7)"
        app.Calculate()
        record["stage"] = "auto_observe"
        window._observe_now()
        wait_until(lambda: not window._busy)
        QTest.qWait(200)
        record["formula_after"] = str(book.Worksheets(args.sheet).Range("B8").Formula)
        record["value_after"] = book.Worksheets(args.sheet).Range("B8").Value
        record["reminder_cleared"] = "主动提醒" not in window.e19_quiet.text()
        record["guidance_withdrawn"] = (window.guide.active is False
                                        and window.guide.overlay.isVisible() is False)
        new_cells = {addr: dict(cell) for addr, cell in window._observation_cells.items()}
        record["omission_still_confirmed"] = confirm_simple_total_omission(
            "B8", list(new_cells.values())) is not None
        record["issue_resolved_specifically"] = (record["omission_still_confirmed"] is False
                                                 and record["formula_after"].replace("$", "").upper() == "=SUM(B2:B7)")
        record["task_completed_claimed"] = False
        record["human_visual_pending"] = "框/箭头是否在人眼可见的屏幕上正确显示与移动，需真人目视确认"
    except BaseException as error:
        record["error_type"] = type(error).__name__
        record["error_stage_hint"] = record.get("stage", "unknown")
    finally:
        try:
            if window is not None:
                window.guide.stop()
                window.close()
        except Exception:
            pass
        if app is not None:
            record["excel_cleanup"] = ua._close_isolated_excel(app, book, pid)
            record["excel_owned_pid"] = pid
        Path(args.evidence).write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in record.items()
                      if k in ("reminder_shown", "overlay_visible", "rect_matches_locate",
                               "reminder_cleared", "guidance_withdrawn", "issue_resolved_specifically",
                               "error_type", "excel_cleanup")}, ensure_ascii=False))
    return 0 if record.get("issue_resolved_specifically") else 2


if __name__ == "__main__":
    raise SystemExit(main())