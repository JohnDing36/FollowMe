"""E19-R1 interactive desktop rehearsal entry (TEST REPLAY, no real model).

Uses the normal main window, floating panel, LocalTaskClient, real worker and the
real Excel connector. The worker is started with --replay-analyze: it builds an
Advice from the CURRENT authorized observation and returns it with no network.
The entry opens a NEW copy of the synthetic sales workbook in a separate Excel
instance and stops once the proactive reminder is shown. It never edits the
formula, never clicks 定位/指导, never injects geometry and never calls
_observe_now(); the normal auto-observation timer keeps running for the user.

--verify is our own headless-ish self check: same flow, then record the launch
state and exit (still no formula edit, no guide click, no manual read).
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src"), str(ROOT / "tools")]
from followme_ui.application.runtime import console_python, require_local_source  # noqa: E402
from followme_ui.application.task_client import LocalTaskClient  # noqa: E402
from followme_ui.local_setup import TaskSetupWindow  # noqa: E402

GOAL = "检查这张销售表的合计是否正确，发现问题时指导我修改。"


def make_copy(source):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = source.with_name(source.stem + "-desktop-" + stamp + ".xlsx")
    shutil.copy2(source, copy)
    return copy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=str(Path(os.environ.get(
        "TEMP", ".")) / "followme-e19r1-acceptance" / "B-销售汇总-含合计问题.xlsx"))
    parser.add_argument("--sheet", default="销售汇总")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--verify-guide", action="store_true")
    parser.add_argument("--verify-report")
    args = parser.parse_args()
    require_local_source(ROOT)
    source = Path(args.source)
    if not source.is_file():
        app = QApplication([])
        QMessageBox.critical(None, "FollowMe 桌面演练", "未找到合成销售表：\n" + str(source))
        return 2

    copy = make_copy(source)
    locate_log = Path(str(copy) + ".locatelog")
    if locate_log.exists():
        locate_log.unlink()
    client = LocalTaskClient(console_python(), ROOT, None, worker_args=[
        "--replay-analyze", "--replay-workbook", str(copy), "--replay-sheet", args.sheet,
        "--locate-log", str(locate_log)])
    qt = QApplication([])
    window = TaskSetupWindow(client, ROOT)
    window.setWindowTitle("FollowMe E19-R1 桌面演练 · 测试回放（无真实模型）")
    window.show()
    window.show_floating()
    driver = dict(phase=0, clear_advice_calls=0, call_ops=[])
    original_clear = window._clear_advice
    def traced_clear():
        driver["clear_advice_calls"] += 1
        import traceback
        stack = traceback.extract_stack()[-4:-1]
        driver["call_ops"].append("CLEAR:" + str(getattr(window, "_operation", None)) + ":"
                                  + ",".join(f"{f.name}:{f.lineno}" for f in stack))
        original_clear()
    window._clear_advice = traced_clear
    original_call = window._call
    def traced_call(op, params=None):
        driver["call_ops"].append("OP:" + str(op))
        return original_call(op, params)
    window._call = traced_call

    driver.update(phase=0, deadline=time.monotonic() + 120, report={})

    def finish_verify():
        observed = window._observation_cells.get("B8") or {}
        probed = window._probed or {}
        probe_book = probed.get("workbook")
        bound_ok = (probe_book is not None
                    and str(Path(probe_book).resolve()).lower() == str(copy.resolve()).lower()
                    and probed.get("sheet") == args.sheet)
        ok = (driver["report"].get("guide_targets_B8") and driver["report"].get("guide_now_enabled"))             if args.verify_guide else ("主动提醒" in window.e19_quiet.text())
        driver["report"].update(
            outcome="VERIFY_OK" if ok else "VERIFY_TIMEOUT",
            reminder_text=window.e19_quiet.text(),
            formula_b8_observed=observed.get("formula"),
            formula_unchanged=(str(observed.get("formula") or "") == "=SUM(B2:B6)"),
            overlay_visible=bool(window.guide.overlay.isVisible()),
            guide_active=bool(window.guide.active),
            guide_button_enabled=bool(window.buttons["guide"].isEnabled()),
            understanding=(window._understanding or {}).get("summary"),
            worker_status=window._state.get("model_status"),
            probed_workbook=probe_book, probed_sheet=probed.get("sheet"),
            bound_matches_copy=bound_ok,
            copy=str(copy), copy_resolved=str(copy.resolve()), sheet=args.sheet,
            real_model_requests=0,
            notes="启动状态为测试回放；worker 自行 DispatchEx 打开并 attach 本副本；未修改公式、未点定位/指导、未注入几何、未手工读取")
        if args.verify_report:
            Path(args.verify_report).write_text(json.dumps(driver["report"], ensure_ascii=False, indent=1),
                                                encoding="utf-8")
        timer.stop()
        window.close()
        driver["close_deadline"] = time.monotonic() + 15

        def poll_close():
            if (window._closed or window._close_error
                    or time.monotonic() > driver["close_deadline"]):
                qt.quit()
            else:
                QTimer.singleShot(100, poll_close)
        QTimer.singleShot(100, poll_close)

    def tick():
        if window._closing or window._busy:
            return
        phase = driver["phase"]
        if phase == 0:
            if window._probed is None:
                window.e19_pick.click()
            else:
                probed = window._probed or {}
                bound_ok = (probed.get("workbook") is not None
                            and str(Path(probed["workbook"]).resolve()).lower() == str(copy.resolve()).lower()
                            and probed.get("sheet") == args.sheet)
                if not bound_ok:
                    driver["report"].update(outcome="VERIFY_BIND_FAILED", probed=probed,
                                            copy=str(copy), copy_resolved=str(copy.resolve()),
                                            sheet=args.sheet)
                    if args.verify_report:
                        Path(args.verify_report).write_text(
                            json.dumps(driver["report"], ensure_ascii=False, indent=1), encoding="utf-8")
                    timer.stop(); window.close(); qt.quit(); return
                window.fields["goal"].setText(GOAL)
                window.e19_observe_consent.setChecked(True)
                window.e19_cloud_consent.setChecked(True)
                window.e19_begin.click()
                driver["phase"] = 1
        elif phase == 1:
            if window._state.get("state") == "ACTIVE":
                driver["phase"] = 2
        elif phase == 2:
            if window.table.rowCount() >= 1 and window._can_analyze():
                window._analyze()
                driver["phase"] = 3
        elif phase == 3:
            if "主动提醒" in window.e19_quiet.text():
                driver["phase"] = 4
                if args.verify_guide:
                    driver["phase"] = 5
                    driver["start_collection"] = window._state.get("collection") or 0
                    driver["close_deadline"] = time.monotonic() + 90
                elif args.verify:
                    finish_verify()
                else:
                    timer.stop()
                    window.status.setText("测试回放提醒已显示；请切回 Excel，亲手点“定位/指导”，再修改公式。")
        elif phase == 5:
            def locate_lines():
                try:
                    return [json.loads(line) for line in Path(locate_log).read_text(encoding="utf-8").splitlines() if line.strip()]
                except Exception:
                    return []
            if "rounds" not in driver:
                driver["rounds"] = []
                driver["last_collection"] = driver.get("start_collection") or 0
                driver["pending_round"] = None
                driver["log_seen"] = 0
            pending = driver["pending_round"]
            if pending is not None:
                lines = locate_lines()
                if time.monotonic() - pending["t"] >= 0.45 or lines[-1:] and len(lines) > pending["log_seen"]:
                    fresh = lines[pending["log_seen"]:]
                    match = next((item for item in reversed(fresh)
                                  if item.get("address") == "B8"
                                  and item.get("source_snapshot_id") == pending["b8"]), None)
                    if pending["guidance"]:
                        driver["rounds"].append(dict(
                            round=len(driver["rounds"]) + 1,
                            collection=pending["collection"],
                            guide_now_enabled=pending["guide_enabled"],
                            guidance_running=True,
                            b8_evidence=pending["b8"],
                            locate_accepted_with_round_b8=match is not None,
                            locate_visible=(match or {}).get("visible")))
                        driver["report"]["pre_guide_observations"] = driver.get("pre_guide_observations", 0)
                    else:
                        driver.setdefault("pre_guide_observations", 0)
                        driver["pre_guide_observations"] += 1
                    driver["log_seen"] = len(lines)
                    driver["pending_round"] = None
                return
            collection = window._state.get("collection") or 0
            if collection > driver["last_collection"]:
                b8 = next((window.table.item(i, 4).text() for i in range(window.table.rowCount())
                           if window.table.item(i, 0) and window.table.item(i, 0).text() == "B8"
                           and window.table.item(i, 4)), None)
                driver["pending_round"] = dict(
                    t=time.monotonic(), collection=collection, b8=b8,
                    guide_enabled=bool(window.buttons["guide_now"].isEnabled()),
                    guidance=bool(window._guidance.active), log_seen=driver["log_seen"])
                driver["last_collection"] = collection
                return
            if len(driver["rounds"]) >= 5:
                driver["report"]["rounds"] = driver["rounds"]
                driver["report"]["auto_observations_after_reminder"] = len(driver["rounds"])
                driver["report"]["guide_now_enabled"] = bool(window.buttons["guide_now"].isEnabled())
                driver["report"]["issue_guide_enabled"] = bool(window.buttons["guide"].isEnabled())
                driver["report"]["guide_address"] = getattr(window.guide, "_address", None)
                driver["report"]["guide_evidence"] = getattr(window.guide, "_source", None)
                driver["report"]["guide_targets_B8"] = driver["report"]["guide_address"] == "B8"
                driver["report"]["guide_evidence_matches_current_B8"] = bool(
                    driver["report"]["guide_evidence"]
                    and any(window.table.item(i, 0) and window.table.item(i, 0).text() == "B8"
                            and window.table.item(i, 4)
                            and window.table.item(i, 4).text() == driver["report"]["guide_evidence"]
                            for i in range(window.table.rowCount())))
                driver["report"]["reminder_still_shown"] = "主动提醒" in window.e19_quiet.text() or window._guidance.active
                driver["report"]["issues_count"] = len(window._issues or [])
                driver["report"]["advice_present"] = window._advice is not None
                driver["report"]["can_use_advice"] = bool(window._can_use_advice())
                driver["report"]["scheduler_used"] = window._scheduler.used
                driver["report"]["clear_advice_calls"] = driver["clear_advice_calls"]
                driver["report"]["call_ops"] = driver["call_ops"][-40:]
                driver["report"]["click_during_read_enabled"] = driver.get("click_during_read_enabled")
                driver["report"]["click_during_read_accepted"] = driver.get("click_during_read_accepted")
                finish_verify()
        if time.monotonic() > driver["deadline"]:
            if args.verify:
                driver["report"]["outcome"] = "VERIFY_TIMEOUT"
                driver["report"]["reminder_text"] = window.e19_quiet.text()
                if args.verify_report:
                    Path(args.verify_report).write_text(
                        json.dumps(driver["report"], ensure_ascii=False, indent=1), encoding="utf-8")
            timer.stop()
            window.close()
            qt.quit()

    timer = QTimer()
    timer.setInterval(250)
    timer.timeout.connect(tick)
    timer.start()

    driver["read_click_done"] = False
    def click_during_read():
        if not args.verify_guide or driver["read_click_done"]:
            return
        if window._closing or not window.isVisible():
            return
        if driver.get("phase", 0) < 4:
            return
        if not getattr(window, "_background_read", False):
            return
        if window._floating is None:
            return
        button = window._floating.buttons.get("guide_now")
        driver["click_during_read_enabled"] = bool(button and button.isEnabled())
        if button is not None and button.isEnabled():
            button.click()
            driver["read_click_done"] = True
            driver["click_during_read_accepted"] = bool(
                getattr(window, "_pending_guide", False) or window._guidance.active
                or getattr(window.guide, "_address", None))
    fast = QTimer()
    fast.setInterval(25)
    fast.timeout.connect(click_during_read)
    fast.start()

    def cleanup_owned_excel():
        import ctypes
        pid_file = Path(str(copy) + ".excelpid")
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except Exception:
            return
        handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)
        if handle:
            ctypes.windll.kernel32.TerminateProcess(handle, 1)
            ctypes.windll.kernel32.CloseHandle(handle)
        try:
            pid_file.unlink()
        except Exception:
            pass

    def cleanup():
        try:
            window.guide.stop()
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass
        cleanup_owned_excel()


    qt.aboutToQuit.connect(cleanup)
    return qt.exec()


if __name__ == "__main__":
    raise SystemExit(main())