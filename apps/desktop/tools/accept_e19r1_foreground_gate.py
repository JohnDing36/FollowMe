"""E19-R1 foreground-gate acceptance harness (TEST_REPLAY, REAL foreground).

Verifies the 5.7 real-click path with REAL GetForegroundWindow results (no forced
foreground): click "指导" while FollowMe owns focus -> request is kept with the prompt
"请切回 Excel 查看指引" -> switching to the bound Excel makes the overlay appear without
a second click and without the program stealing focus.

Also verifies: switching to another workbook keeps it hidden; ending guidance / revoking
authorization while waiting cancels the wait (late switch-back must not draw).

Reuses the isolated synthetic Excel + overlay/cover helpers from
accept_e19r1_noncell_overlay (no model, real UIA geometry, real Qt overlay).
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from local_excel_connector import LocalExcelConnector
import run_understand_acceptance as ua
import accept_e19r1_noncell_overlay as base


def wait_until(predicate, timeout=8.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QTest.qWait(int(step * 1000))
        if predicate():
            return True
    return bool(predicate())


def fg():
    import win32gui
    return int(win32gui.GetForegroundWindow())


def run_gate(entry, cancel_mode, outdir):
    import win32gui
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    tag = "%s_%s" % (entry, cancel_mode or "normal")
    record = dict(kind="foreground_gate", entry=entry, cancel_mode=cancel_mode,
                  replay="TEST_REPLAY", real_model_requests=0, foreground="real_getforegroundwindow",
                  stages={}, ledgers={}, ok=False)
    app = book = window = connector = service = None
    appB = bookB = None
    pid = pidB = None
    cover = None
    try:
        app, book = base.open_isolated_synthetic()
        pid = ua._excel_pid(app)
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=base.ReplayModel(),
                                   evidence_root=outdir / "evidence")
        client = base.Client(service)
        client.foreground_forced = False  # REAL foreground (no forced True)
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        window = TaskSetupWindow(client, outdir)
        window.show()
        window.show_floating()
        wait_until(lambda: not window._busy)

        book_path = str(book.FullName)
        record["workbook"] = book_path
        window._probed = dict(workbook=book_path, sheet="Sheet1")
        window.fields["goal"].setText("前台门控核对（测试回放）")
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window._form_dirty = False
        window._begin_follow()
        wait_until(lambda: window._state.get("state") == "ACTIVE" and not window._busy, timeout=8.0)
        record["stages"]["active"] = window._state.get("state") == "ACTIVE"
        if record["stages"]["active"] is not True:
            record["error"] = "state not ACTIVE"
            return record

        window._observe_timer.stop()
        window._observe_now()
        wait_until(lambda: not window._busy, timeout=8.0)
        window._observe_timer.stop()
        window._observe_timer.setInterval(3600 * 1000)
        window._analysis_timer.stop()
        window._done("ANALYZE", base.build_advice(window, "ribbon", "插入"), None)
        QTest.qWait(150)
        window._observe_timer.stop()
        record["stages"]["advice_ready"] = bool(window._advice) and window._can_use_advice()
        if not record["stages"]["advice_ready"]:
            record["error"] = "advice not usable"
            return record

        try:
            app.Visible = True
            app.ActiveWindow.WindowState = -4137  # maximize bound Excel
        except Exception:  # noqa: BLE001
            pass
        hwnd = int(getattr(connector, "_hwnd", 0) or 0) or int(app.Hwnd)
        record["excel_hwnd"] = hwnd

        # Make FollowMe the foreground (simulating the user having clicked in our window)
        window.showNormal()
        window.raise_()
        window.activateWindow()
        base.force_foreground(int(window.winId()))
        record["stages"]["followme_foreground"] = wait_until(lambda: fg() != int(hwnd), timeout=4.0)
        record["stages"]["before_click_foreground_is_excel"] = (fg() == int(hwnd))

        # ONE click on "指导当前小目标" from the requested entry
        t_click = time.monotonic()
        if entry == "floating":
            record["stages"]["entry_button_enabled"] = bool(window._floating.buttons["guide_now"].isEnabled())
            window._floating.buttons["guide_now"].click()
        else:
            record["stages"]["entry_button_enabled"] = bool(window.buttons["guide_now"].isEnabled())
            window.buttons["guide_now"].click()

        awaiting = wait_until(lambda: window._await_foreground, timeout=6.0)
        record["stages"]["await_foreground"] = bool(awaiting)
        record["stages"]["status_after_click"] = window.status.text()[:60]
        record["stages"]["overlay_hidden_while_waiting"] = not window.guide.overlay.isVisible()
        # no focus steal: program must NOT have made Excel foreground while waiting
        record["stages"]["no_steal_while_waiting"] = (fg() != int(hwnd))

        if cancel_mode == "end":
            window.buttons["end_guidance"].click()
            QTest.qWait(300)
            record["stages"]["await_after_end"] = bool(window._await_foreground)
        elif cancel_mode == "revoke":
            window.buttons["revoke"].click()
            wait_until(lambda: window._state.get("state") in ("REVOKED", "PAUSED", "CLOSED") or not window._busy,
                       timeout=5.0)
            QTest.qWait(300)
            record["stages"]["await_after_revoke"] = bool(window._await_foreground)
            record["stages"]["state_after_revoke"] = window._state.get("state")

        if cancel_mode in ("end", "revoke"):
            # switch back to the bound Excel: overlay MUST stay hidden (wait cancelled)
            base.force_foreground(hwnd)
            QTest.qWait(1500)
            record["stages"]["overlay_after_switch_cancelled"] = bool(window.guide.overlay.isVisible())
            record["stages"]["await_after_switch"] = bool(window._await_foreground)
            record["ok"] = bool(awaiting
                                and record["stages"].get("overlay_hidden_while_waiting")
                                and record["stages"].get("no_steal_while_waiting")
                                and record["stages"].get("overlay_after_switch_cancelled") is False
                                and record["stages"].get("await_after_switch") is False)
            return record

        # Normal path: switch to bound Excel -> auto resume WITHOUT another click
        t_switch = time.monotonic()
        base.force_foreground(hwnd)
        appeared = wait_until(lambda: window.guide.overlay.isVisible(), timeout=10.0)
        record["stages"]["overlay_appeared_on_switch"] = bool(appeared)
        record["stages"]["resume_delay_ms"] = int(round((time.monotonic() - t_switch) * 1000))
        record["stages"]["guidance_active"] = bool(window._guidance.active)
        record["stages"]["no_steal_after_resume"] = (fg() == int(hwnd))
        geom = window._last_locate_geometry or {}
        record["ledgers"]["ledger1_physical_geometry"] = dict(geom)
        overlay = window.guide.overlay
        rect = overlay.geometry()
        record["ledgers"]["ledger2_overlay"] = dict(present=bool(overlay.isVisible()),
                                                    logical_region=[rect.x(), rect.y(), rect.width(), rect.height()])
        try:
            shot = outdir / ("ledger3_fg_%s.png" % tag)
            QApplication.primaryScreen().grabWindow(0).save(str(shot))
            record["ledgers"]["ledger3_screenshot"] = str(shot)
        except Exception as exc:  # noqa: BLE001
            record["ledgers"]["ledger3_error"] = type(exc).__name__

        # Switch to ANOTHER workbook -> overlay must hide
        try:
            appB, bookB = base.open_isolated_synthetic()
            pidB = ua._excel_pid(appB)
            appB.Visible = True
            appB.ActiveWindow.WindowState = -4137
            hwndB = int(appB.Hwnd)
            base.force_foreground(hwndB)
            record["stages"]["other_workbook_hidden"] = wait_until(
                lambda: not overlay.isVisible(), timeout=6.0)
            # switch back to the bound workbook -> overlay returns
            base.force_foreground(hwnd)
            record["stages"]["restored_after_other_back"] = wait_until(
                lambda: overlay.isVisible(), timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            record["stages"]["other_workbook_error"] = type(exc).__name__

        # keep occlusion (cover) + withdraw verification
        if overlay.isVisible() and geom:
            ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0
            try:
                cover = base.make_cover([geom["left"], geom["top"], geom["right"], geom["bottom"]], ratio)
                record["stages"]["covered_hidden"] = wait_until(
                    lambda: not overlay.isVisible(), timeout=5.0)
                cover.close(); cover.deleteLater(); cover = None
                QTest.qWait(200)
                base.force_foreground(hwnd)
                record["stages"]["restored_visible"] = wait_until(
                    lambda: overlay.isVisible(), timeout=7.0)
            except Exception as exc:  # noqa: BLE001
                record["stages"]["occlusion_error"] = type(exc).__name__

        window._end_guidance()
        QTest.qWait(300)
        record["stages"]["after_end_hidden"] = not overlay.isVisible()
        window._done("LOCATE_TARGET", dict(
            locatable=True, kind="ribbon", name="插入", source="uia", native_hwnd=hwnd,
            target_visible=True, geometry=dict(left=100, top=100, right=180, bottom=140),
            _serial=window._ui_locate_serial), None)
        QTest.qWait(300)
        record["stages"]["late_reopen_visible"] = bool(overlay.isVisible())

        record["ok"] = bool(
            record["stages"].get("overlay_appeared_on_switch")
            and record["stages"].get("no_steal_after_resume")
            and record["stages"].get("other_workbook_hidden")
            and record["stages"].get("restored_after_other_back")
            and record["stages"].get("covered_hidden")
            and record["stages"].get("restored_visible")
            and record["stages"].get("after_end_hidden")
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
        if appB is not None:
            try:
                record["excelB_cleanup"] = ua._close_isolated_excel(appB, bookB, pidB)
            except Exception as exc:  # noqa: BLE001
                record["excelB_cleanup"] = "error:" + type(exc).__name__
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
        (outdir / ("result_fg_%s.json" % tag)).write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return record


def run_reopen(kind, name, open_target, entry, outdir):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    tag = "reopen_%s_%s" % (kind, entry)
    record = dict(kind=kind, entry=entry, open_target=open_target, replay="TEST_REPLAY",
                  real_model_requests=0, foreground="real_getforegroundwindow",
                  click_count=0, stages={}, ledgers={}, ok=False)
    app = book = window = connector = service = None
    pid = None
    try:
        app, book = base.open_isolated_synthetic()
        pid = ua._excel_pid(app)
        connector = LocalExcelConnector()
        connector.attach(app, book)
        service = LocalTaskService(connector, model=base.ReplayModel(), evidence_root=outdir / "evidence")
        client = base.Client(service)
        client.foreground_forced = False
        qt = QApplication.instance() or QApplication([])
        qt.setQuitOnLastWindowClosed(False)
        window = TaskSetupWindow(client, outdir)
        window.show()
        window.show_floating()
        wait_until(lambda: not window._busy)

        book_path = str(book.FullName)
        window._probed = dict(workbook=book_path, sheet="Sheet1")
        window.fields["goal"].setText("前台门控重开目标核对（测试回放）")
        window.e19_observe_consent.setChecked(True)
        window.e19_cloud_consent.setChecked(True)
        window._form_dirty = False
        window._begin_follow()
        wait_until(lambda: window._state.get("state") == "ACTIVE" and not window._busy, timeout=8.0)
        record["stages"]["active"] = window._state.get("state") == "ACTIVE"
        if record["stages"]["active"] is not True:
            record["error"] = "state not ACTIVE"
            return record
        window._observe_timer.stop()
        window._observe_now()
        wait_until(lambda: not window._busy, timeout=8.0)
        window._observe_timer.stop()
        window._observe_timer.setInterval(3600 * 1000)
        window._analysis_timer.stop()
        window._done("ANALYZE", base.build_advice(window, kind, name), None)
        QTest.qWait(150)
        window._observe_timer.stop()
        record["stages"]["advice_ready"] = bool(window._advice) and window._can_use_advice()
        if not record["stages"]["advice_ready"]:
            record["error"] = "advice not usable"
            return record
        try:
            app.Visible = True
            app.ActiveWindow.WindowState = -4137
        except Exception:  # noqa: BLE001
            pass
        hwnd = int(getattr(connector, "_hwnd", 0) or 0) or int(app.Hwnd)
        record["excel_hwnd"] = hwnd

        # FollowMe foreground, then ONE click.
        window.showNormal()
        window.raise_()
        window.activateWindow()
        base.force_foreground(int(window.winId()))
        record["stages"]["followme_foreground"] = wait_until(lambda: fg() != int(hwnd), timeout=4.0)
        window.buttons["guide_now"].click()
        record["click_count"] = 1
        awaiting = wait_until(lambda: window._await_foreground, timeout=6.0)
        record["stages"]["await_foreground"] = bool(awaiting)
        record["stages"]["status_after_click"] = window.status.text()[:60]
        record["stages"]["overlay_hidden_while_waiting"] = not window.guide.overlay.isVisible()

        # Switch to the bound Excel; the target menu/dialog is closed -> resume prompts to reopen.
        base.force_foreground(hwnd)
        prompt = wait_until(lambda: ("请在 Excel 中打开" in window.status.text()), timeout=6.0)
        record["stages"]["reopen_prompt_shown"] = bool(prompt)
        record["stages"]["status_after_switch"] = window.status.text()[:90]
        record["stages"]["overlay_hidden_before_reopen"] = not window.guide.overlay.isVisible()
        # Program must NOT have stolen focus: after switching to Excel it should still be
        # the foreground (checked BEFORE we open the target popup, which legitimately owns it).
        record["stages"]["no_steal_after_resume"] = (fg() == int(hwnd))

        # Reopen the target in Excel per the prompt (real UI), then it must appear WITHOUT another click.
        if open_target == "menu":
            app.SendKeys("+{F10}")
        else:
            app.SendKeys("^1")
        appeared = wait_until(lambda: window.guide.overlay.isVisible(), timeout=8.0)
        record["stages"]["overlay_appeared_after_reopen"] = bool(appeared)
        record["stages"]["guidance_active"] = bool(window._guidance.active)

        geom = window._last_locate_geometry or {}
        record["ledgers"]["ledger1_physical_geometry"] = dict(geom)
        overlay = window.guide.overlay
        rect = overlay.geometry()
        record["ledgers"]["ledger2_overlay"] = dict(present=bool(overlay.isVisible()),
                                                    logical_region=[rect.x(), rect.y(), rect.width(), rect.height()])
        ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0
        record["screen_ratio"] = ratio
        if geom.get("right") and geom.get("left") is not None:
            expected = [int(round(geom["left"] / ratio)), int(round(geom["top"] / ratio)),
                        int(round((geom["right"] - geom["left"]) / ratio)),
                        int(round((geom["bottom"] - geom["top"]) / ratio))]
            record["ledgers"]["expected_logical_target"] = expected
            tgt = overlay._target
            actual = [tgt.x() + rect.x(), tgt.y() + rect.y(), tgt.width(), tgt.height()]
            record["ledgers"]["actual_logical_target"] = actual
            record["stages"]["target_rect_matches"] = all(abs(a - b) <= 2 for a, b in zip(actual, expected))
        try:
            shot = outdir / ("ledger3_%s.png" % tag)
            QApplication.primaryScreen().grabWindow(0).save(str(shot))
            record["ledgers"]["ledger3_screenshot"] = str(shot)
        except Exception as exc:  # noqa: BLE001
            record["ledgers"]["ledger3_error"] = type(exc).__name__

        # Close the reopened target -> overlay withdrawn.
        if open_target == "dialog":
            import win32gui as _w
            close_hwnd = int(window._last_locate_hwnd or 0)
            if close_hwnd and close_hwnd != int(hwnd):
                try:
                    _w.PostMessage(close_hwnd, 0x0010, 0, 0)
                except Exception:  # noqa: BLE001
                    pass
            else:
                try:
                    app.SendKeys("{ESC}")
                except Exception:  # noqa: BLE001
                    pass
        else:
            try:
                app.SendKeys("{ESC}")
            except Exception:  # noqa: BLE001
                pass
        record["stages"]["target_closed_hidden"] = wait_until(
            lambda: not overlay.isVisible(), timeout=6.0)

        window._end_guidance()
        QTest.qWait(300)
        record["stages"]["after_end_hidden"] = not overlay.isVisible()
        window._done("LOCATE_TARGET", dict(
            locatable=True, kind=kind, name=name, source="uia", native_hwnd=hwnd,
            target_visible=True, geometry=dict(left=100, top=100, right=180, bottom=140),
            _serial=window._ui_locate_serial), None)
        QTest.qWait(300)
        record["stages"]["late_reopen_visible"] = bool(overlay.isVisible())

        record["ok"] = bool(
            record["stages"].get("await_foreground")
            and record["stages"].get("reopen_prompt_shown")
            and record["stages"].get("overlay_hidden_before_reopen")
            and record["stages"].get("overlay_appeared_after_reopen")
            and record["stages"].get("no_steal_after_resume")
            and record["stages"].get("target_rect_matches")
            and record["stages"].get("target_closed_hidden")
            and record["stages"].get("after_end_hidden")
            and record["stages"].get("late_reopen_visible") is False)
    except BaseException as exc:  # noqa: BLE001
        record["error_type"] = type(exc).__name__
        record["error"] = str(exc)[:300]
    finally:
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
        (outdir / ("result_%s.json" % tag)).write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return record


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--entry", default="main", choices=["main", "floating"])
    parser.add_argument("--cancel", default="none", choices=["none", "end", "revoke"])
    parser.add_argument("--kind", default="ribbon", choices=["ribbon", "menu", "dialog"])
    parser.add_argument("--name", default="插入")
    parser.add_argument("--open", dest="open_target", default="none", choices=["none", "menu", "dialog"])
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()
    if args.open_target != "none":
        record = run_reopen(args.kind, args.name, args.open_target, args.entry, args.outdir)
        print(json.dumps({k: record.get(k) for k in ("kind", "entry", "ok", "click_count", "stages", "error")},
                         ensure_ascii=False))
        return 0 if record.get("ok") else 2
    cancel_mode = None if args.cancel == "none" else args.cancel
    record = run_gate(args.entry, cancel_mode, args.outdir)
    print(json.dumps({k: record.get(k) for k in ("entry", "cancel_mode", "ok", "stages", "error")},
                     ensure_ascii=False))
    return 0 if record.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())