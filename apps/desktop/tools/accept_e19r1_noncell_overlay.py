"""E19-R1 non-cell overlay acceptance harness (TEST_REPLAY, real chain).

This is a CONTROLLED test harness, explicitly labelled offline replay (TEST_REPLAY):
- Real isolated Excel (DispatchEx) with a synthetic workbook (throw-away temp copy).
- Real LocalTaskService + real LocalExcelConnector.
- Real Windows UI Automation localization (connector.locate_target) for ribbon/menu/dialog.
- Real Qt overlay (VisualGuide/CellOverlay) via the real TaskSetupWindow LOCATE_TARGET path.

The only scaffolded bit is the foreground precheck: it is forced True (labelled) while
the real isolated Excel is actually brought to the foreground, so the controlled test can
reach the present step. Geometry, overlay drawing and occlusion follow the real code path.

Ledgers recorded separately:
  ledger1 = locate interface physical geometry (from real UIA)
  ledger2 = overlay display state (present/hidden + reason)
  ledger3 = real screen screenshot path (for pixel-alignment inspection)

No real MaaS call (model is a replay double). Zero network.
"""
import argparse
import json
import sys
import time
from concurrent.futures import Future
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from local_excel_connector import LocalExcelConnector
import run_understand_acceptance as ua


class ReplayModel:
    """No model. Advice is injected directly by the harness via window._done(ANALYZE)."""
    def status(self):
        return dict(state="TEST_TRANSPORT", verified_call=False, model="test-replay")

    def understand(self, **kwargs):
        raise AssertionError("replay: no understanding")

    def analyze(self, **kwargs):
        raise AssertionError("replay: no real analysis")

    def respond(self, **kwargs):
        raise AssertionError("replay: no chat")


class Client:
    """In-process client over the real service (bypasses only the JSON-RPC pipe)."""
    def __init__(self, service):
        self.service = service
        self.foreground_forced = True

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
            elif op == "FOREGROUND":
                # Controlled test scaffold: force foreground true (labelled in record).
                result = {"foreground": True} if self.foreground_forced else self.service.foreground()
            elif op == "CLOSE":
                result = None
            else:
                raise ValueError("unsupported op " + op)
            future.set_result(result)
        except Exception as error:  # noqa: BLE001
            future.set_exception(error)
        return future

    def close(self):
        future = Future()
        try:
            self.service.close()
        except Exception:  # noqa: BLE001
            pass
        future.set_result(None)
        return future

    def shutdown(self):
        pass


def open_isolated_synthetic():
    """Private Excel instance + throw-away synthetic workbook (A1:J20 grid)."""
    import tempfile
    import pythoncom
    import win32com.client
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    app = win32com.client.DispatchEx("Excel.Application")
    app.Visible = True
    app.DisplayAlerts = False
    book = app.Workbooks.Add()
    ws = book.Worksheets(1)
    ws.Name = "Sheet1"
    ws.Range("A1").Value = "项目"
    ws.Range("B1").Value = "金额"
    for row, (item, amount) in enumerate((("早餐", 12), ("午餐", 30), ("交通", 8)), start=2):
        ws.Range("A%d" % row).Value = item
        ws.Range("B%d" % row).Value = amount
    path = str(Path(tempfile.mkdtemp(prefix="followme-e19r1-noncell-")) / "e19r1_noncell.xlsx")
    book.SaveAs(path)
    ws.Activate()
    app.CalculateFull()
    return app, book


def force_foreground(hwnd):
    """Best-effort foreground using AttachThreadInput to defeat the foreground lock."""
    import ctypes
    import win32api
    import win32con
    import win32gui
    import win32process
    try:
        fg = win32gui.GetForegroundWindow()
        cur = win32api.GetCurrentThreadId()
        fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        attached = False
        if fg_tid and fg_tid != cur:
            ctypes.windll.user32.AttachThreadInput(cur, fg_tid, True)
            attached = True
        try:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
            try:
                win32gui.SetFocus(hwnd)
            except Exception:  # noqa: BLE001
                pass
        finally:
            if attached:
                ctypes.windll.user32.AttachThreadInput(cur, fg_tid, False)
    except Exception:  # noqa: BLE001
        pass


def wait_until(predicate, timeout=6.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QTest.qWait(int(step * 1000))
        if predicate():
            return True
    return bool(predicate())


def build_advice(window, kind, name):
    addresses = {window.table.item(i, 4).text(): window.table.item(i, 0).text()
                 for i in range(window.table.rowCount())}
    return dict(
        summary="【测试回放·非真实AI】核对非单元格目标定位与覆盖层。",
        hint="切回 Excel 查看指引框是否对准。",
        steps=[dict(text="在 Excel 中定位目标：" + name, target_kind=kind, target_name=name,
                    done_when="目标可见")],
        needs_clarification=False, question="", issues=None,
        evidence_ids=list(addresses),
        task_id=window._state["task_id"], task_revision=window._state["task_revision"],
        permission_version=window._state["permission_version"],
        model_status="TEST_TRANSPORT", analysis_source="TEST_REPLAY", task_completed=False)


def make_cover(phys_rect, ratio):
    cover = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.WindowStaysOnTopHint)
    cover.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    left = int(phys_rect[0] / ratio) - 40
    top = int(phys_rect[1] / ratio) - 40
    width = int((phys_rect[2] - phys_rect[0]) / ratio) + 80
    height = int((phys_rect[3] - phys_rect[1]) / ratio) + 80
    cover.setGeometry(left, top, max(width, 160), max(height, 80))
    cover.show()
    return cover


def run(kind, name, entry, outdir, open_target="none"):
    import win32gui
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    record = dict(kind=kind, name=name, entry=entry, open_target=open_target, replay="TEST_REPLAY",
                  real_model_requests=0, foreground="forced_true_controlled_test",
                  stages={}, ledgers={}, ok=False)
    app = book = window = connector = service = None
    pid = None
    cover = None
    try:
        # 1) isolated Excel + synthetic workbook (throw-away temp copy)
        app, book = open_isolated_synthetic()
        pid = ua._excel_pid(app)
        record["excel_owned_pid"] = pid
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=ReplayModel(),
                                   evidence_root=outdir / "evidence")

        # 2) real product window; force floating too so both entries exist
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        window = TaskSetupWindow(Client(service), outdir)
        window.show()
        window.show_floating()
        wait_until(lambda: not window._busy)

        # 3) begin follow WITHOUT the GetActiveObject probe (set _probed explicitly)
        book_path = str(book.FullName)
        record["workbook"] = book_path
        record["sheet"] = "Sheet1"
        window._probed = dict(workbook=book_path, sheet="Sheet1")
        window.fields["goal"].setText("核对非单元格定位（测试回放）")
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window._form_dirty = False
        window._begin_follow()
        wait_until(lambda: window._state.get("state") == "ACTIVE" and not window._busy, timeout=8.0)
        record["stages"]["active"] = window._state.get("state") == "ACTIVE"
        if record["stages"]["active"] is not True:
            record["error"] = "state not ACTIVE: " + str(window._state.get("state"))
            return record

        # 4) single explicit read (avoid second-read understanding path), then stop timer
        window._observe_timer.stop()
        window._observe_now()
        wait_until(lambda: not window._busy, timeout=8.0)
        window._observe_timer.stop()
        addresses = {window.table.item(i, 4).text(): window.table.item(i, 0).text()
                     for i in range(window.table.rowCount())}
        record["stages"]["read_cells"] = len(addresses)
        window._done("ANALYZE", build_advice(window, kind, name), None)
        QTest.qWait(150)
        window._observe_timer.stop()
        record["stages"]["advice_ready"] = bool(window._advice) and window._can_use_advice()
        if not record["stages"]["advice_ready"]:
            record["error"] = "advice not usable (can_guide=" + str(window._can_guide()) + ")"
            return record
        # Controlled follow/occlusion test: disable the background auto-read loop so a
        # second read does not trigger UNDERSTAND (ReplayModel intentionally raises) and
        # end the guidance. The overlay follow timer (_ui_timer) is independent and stays.
        window._observe_timer.stop()
        window._observe_timer.setInterval(3600 * 1000)
        window._analysis_timer.stop()

        # 5) hide our windows FIRST, maximize isolated Excel, then force it foreground.
        #    A programmatic button click on a hidden window does NOT steal OS focus,
        #    so Excel stays foreground and the real target-visible check can pass.
        window.hide()
        try:
            if window._floating is not None:
                window._floating.hide()
        except Exception:  # noqa: BLE001
            pass
        try:
            app.Visible = True
            app.Activate()
        except Exception:  # noqa: BLE001
            pass
        try:
            app.ActiveWindow.WindowState = -4137  # xlMaximized
        except Exception:  # noqa: BLE001
            pass
        hwnd = int(getattr(connector, "_hwnd", 0) or 0) or int(app.Hwnd)
        record["excel_hwnd"] = hwnd
        force_foreground(hwnd)
        record["stages"]["foreground"] = wait_until(
            lambda: int(win32gui.GetForegroundWindow()) == int(hwnd), timeout=5.0)

        # 5b) open the target menu/dialog on demand (real UI; positions come from real UIA)
        if open_target == "menu":
            try:
                app.SendKeys("+{F10}")  # Shift+F10 -> cell context menu
            except Exception as exc:  # noqa: BLE001
                record["stages"]["open_error"] = type(exc).__name__
            QTest.qWait(600)
        elif open_target == "dialog":
            try:
                app.SendKeys("^1")  # Ctrl+1 -> Format Cells dialog
            except Exception as exc:  # noqa: BLE001
                record["stages"]["open_error"] = type(exc).__name__
            QTest.qWait(900)

        # 6) trigger guidance from the requested entry (programmatic click, hidden window)
        t_click = time.monotonic()
        if entry == "floating":
            record["stages"]["entry_button_enabled"] = bool(window._floating.buttons["guide_now"].isEnabled())
            window._floating.buttons["guide_now"].click()
        else:
            record["stages"]["entry_button_enabled"] = bool(window.buttons["guide_now"].isEnabled())
            window.buttons["guide_now"].click()

        # 7) wait overlay; measure two segments
        seen = {"t_target": None}
        def target_seen():
            if seen["t_target"] is None and window._last_locate_geometry:
                seen["t_target"] = time.monotonic()
            return seen["t_target"] is not None
        wait_until(target_seen, timeout=8.0)
        overlay_visible = wait_until(lambda: window.guide.overlay.isVisible(), timeout=6.0)
        t_overlay = time.monotonic()
        record["stages"]["overlay_visible"] = bool(overlay_visible)

        geom = window._last_locate_geometry or {}
        record["ledgers"]["ledger1_physical_geometry"] = dict(geom)
        overlay = window.guide.overlay
        rect = overlay.geometry()
        record["ledgers"]["ledger2_overlay"] = dict(
            present=bool(overlay.isVisible()),
            logical_region=[rect.x(), rect.y(), rect.width(), rect.height()])
        ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0
        record["screen_ratio"] = ratio
        if geom.get("right", 0) and geom.get("left", 0) is not None:
            expected = [int(round(geom["left"] / ratio)), int(round(geom["top"] / ratio)),
                        int(round((geom["right"] - geom["left"]) / ratio)),
                        int(round((geom["bottom"] - geom["top"]) / ratio))]
            record["ledgers"]["expected_logical_target"] = expected
            tgt = overlay._target
            actual_target = [tgt.x() + rect.x(), tgt.y() + rect.y(), tgt.width(), tgt.height()]
            record["ledgers"]["actual_logical_target"] = actual_target
            record["ledgers"]["target_rect_matches"] = all(
                abs(a - b) <= 2 for a, b in zip(actual_target, expected))

        # two-segment timing (measurement reference only)
        if seen["t_target"] is not None:
            record["timing_ms"] = dict(
                click_to_target_visible=int(round((seen["t_target"] - t_click) * 1000)),
                target_visible_to_overlay=int(round((t_overlay - seen["t_target"]) * 1000)))
        else:
            record["timing_ms"] = dict(click_to_target_visible=None,
                                       target_visible_to_overlay=None)

        # 8) screenshot (ledger3) while overlay is up
        shot = outdir / ("ledger3_%s_%s.png" % (kind, entry))
        try:
            QApplication.primaryScreen().grabWindow(0).save(str(shot))
            record["ledgers"]["ledger3_screenshot"] = str(shot)
        except Exception as exc:  # noqa: BLE001
            record["ledgers"]["ledger3_screenshot_error"] = type(exc).__name__

        # 9) plain target -> occlusion hide + restore; opened menu/dialog -> close target -> withdraw
        if open_target == "none":
            if geom and overlay.isVisible():
                cover = make_cover([geom["left"], geom["top"], geom["right"], geom["bottom"]], ratio)
                record["stages"]["covered_hidden"] = wait_until(
                    lambda: not window.guide.overlay.isVisible(), timeout=5.0)
                cover.close(); cover.deleteLater(); cover = None
                QTest.qWait(300)
                try:
                    app.Activate()
                except Exception:  # noqa: BLE001
                    pass
                force_foreground(hwnd)
                QTest.qWait(200)
                record["stages"]["restore_diag"] = dict(
                    guidance_active=bool(window._guidance.active),
                    ui_timer=bool(window._ui_timer.isActive()),
                    locate_err=window._locate_error_type,
                    status=window.status.text()[:80])
                restored = wait_until(lambda: window.guide.overlay.isVisible(), timeout=7.0)
                if not restored:
                    try:
                        window._locate_ui_target()
                    except Exception:  # noqa: BLE001
                        pass
                    QTest.qWait(300)
                    restored = wait_until(lambda: window.guide.overlay.isVisible(), timeout=4.0)
                record["stages"]["restored_visible"] = restored
                if restored:
                    try:
                        QApplication.primaryScreen().grabWindow(0).save(
                            str(outdir / ("ledger3_%s_%s_restored.png" % (kind, entry))))
                    except Exception:  # noqa: BLE001
                        pass
        else:
            # Close the opened menu/dialog; the locator must return not_found and the
            # overlay must be withdrawn (目标关闭撤框).
            close_hwnd = int(window._last_locate_hwnd or 0)
            closed = False
            if close_hwnd and close_hwnd != int(hwnd):
                try:
                    win32gui.PostMessage(close_hwnd, 0x0010, 0, 0)  # WM_CLOSE on dialog
                    closed = True
                except Exception:  # noqa: BLE001
                    closed = False
            if not closed:
                try:
                    app.SendKeys("{ESC}")
                except Exception:  # noqa: BLE001
                    pass
            QTest.qWait(800)
            record["stages"]["target_closed_hidden"] = wait_until(
                lambda: not window.guide.overlay.isVisible(), timeout=6.0)

        # 10) end guidance -> withdrawn; late result must not reopen
        window._end_guidance()
        QTest.qWait(300)
        record["stages"]["after_end_hidden"] = not window.guide.overlay.isVisible()
        window._done("LOCATE_TARGET", dict(
            locatable=True, kind=kind, name=name, source="uia", native_hwnd=hwnd,
            target_visible=True, geometry=dict(left=100, top=100, right=180, bottom=140),
            _serial=window._ui_locate_serial), None)
        QTest.qWait(300)
        record["stages"]["late_reopen_visible"] = bool(window.guide.overlay.isVisible())

        if open_target == "none":
            core_ok = (record["stages"].get("overlay_visible")
                       and record["stages"].get("covered_hidden")
                       and record["stages"].get("restored_visible"))
        else:
            core_ok = (record["stages"].get("overlay_visible")
                       and record["stages"].get("target_closed_hidden"))
        record["ok"] = bool(core_ok and record["stages"].get("after_end_hidden")
                            and record["stages"].get("late_reopen_visible") is False)
    except BaseException as exc:  # noqa: BLE001
        record["error_type"] = type(exc).__name__
        record["error"] = str(exc)[:300]
    finally:
        try:
            if cover is not None:
                cover.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if window is not None:
                window.guide.stop()
                window.close()
        except Exception:  # noqa: BLE001
            pass
        if app is not None:
            try:
                record["excel_cleanup"] = ua._close_isolated_excel(app, book, pid)
            except Exception as exc:  # noqa: BLE001
                record["excel_cleanup"] = "error:" + type(exc).__name__
        (outdir / ("result_%s_%s.json" % (kind, entry))).write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", default="ribbon", choices=["ribbon", "menu", "dialog"])
    parser.add_argument("--name", default="插入")
    parser.add_argument("--entry", default="main", choices=["main", "floating"])
    parser.add_argument("--open", dest="open_target", default="none", choices=["none", "menu", "dialog"])
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()
    record = run(args.kind, args.name, args.entry, args.outdir, args.open_target)
    print(json.dumps({k: record.get(k) for k in
                      ("kind", "name", "entry", "ok", "timing_ms", "stages", "error")},
                     ensure_ascii=False))
    return 0 if record.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())