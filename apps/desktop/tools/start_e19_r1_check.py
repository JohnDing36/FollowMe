"""Dedicated E19-R1 check UI: real LocalTaskClient + worker (--isolated-check)."""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "vendor/baseline/FollowMe/src")]
from followme_ui.application.task_client import LocalTaskClient  # noqa: E402
from followme_ui.local_setup import TaskSetupWindow  # noqa: E402


def main():
    auto_smoke = "--auto-smoke" in sys.argv
    auto_guide = "--auto-guide-check" in sys.argv
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    client = LocalTaskClient(sys.executable, ROOT, None, worker_args=["--isolated-check"])
    window = TaskSetupWindow(client, ROOT)
    window.setWindowTitle("FollowMe E19-R1 核对（测试建议，仅验证定位）")
    window.show()
    window.show_floating()

    st = {"i": 0, "t": 0.0}
    result = {"ok": False}
    exit_code = {"v": 0}

    def finish(ok):
        result["ok"] = bool(ok)
        timer.stop()
        print(json.dumps(result, ensure_ascii=False), flush=True)
        exit_code["v"] = 0 if ok else 1
        try:
            window.close()
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass
        app.quit()

    def sample(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.05)

    def wait_cond(cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            time.sleep(0.05)
        return bool(cond())

    def tick():
        if st["i"] <= 2 and window._busy:
            return
        i = st["i"]
        try:
            if i == 0:
                window._probe_workbook()
                st["i"] = 1
            elif i == 1:
                if window._probed:
                    window.fields["goal"].setText("核对插入选项卡定位（测试建议）")
                    window.e19_observe_consent.setChecked(True)
                    window.e19_cloud_consent.setChecked(True)
                    window._form_dirty = False
                    window._begin_follow()
                    st["i"] = 2
            elif i == 2:
                if window._state.get("state") == "ACTIVE":
                    st["i"] = 3
            elif i == 3:
                if window._advice and window._can_use_advice():
                    steps = window._advice.get("steps") or []
                    result.update(title=window.windowTitle(),
                                  step_kind=steps[0].get("target_kind") if steps else None,
                                  step_name=steps[0].get("target_name") if steps else None,
                                  source=window._advice.get("analysis_source"))
                    if auto_guide:
                        window._start_guidance()
                        result["guide_active"] = bool(window._guidance.active)
                        result["end_enabled"] = bool(window.buttons["end_guidance"].isEnabled())
                        st["i"], st["t"] = 4, time.monotonic()
                    elif auto_smoke:
                        finish(True)
                    else:
                        window.status.setText("测试建议已就绪；请点“指导当前小目标”。")
                        timer.stop()
            elif i == 4:
                import win32gui
                hwnd = window._last_locate_hwnd
                if not window.guide.overlay.isVisible():
                    if hwnd and not st.get("activated"):
                        try:
                            window.hide()
                            floating = getattr(window, "_floating", None)
                            if floating is not None:
                                floating.hide()
                            st["activated"] = True
                            result["ui_hidden"] = True
                        except Exception as exc:  # noqa: BLE001
                            result["hide_error"] = type(exc).__name__
                        try:
                            win32gui.SetWindowPos(int(hwnd), 0, 0, 0, 0, 0,
                                0x0013)
                        except Exception as exc:  # noqa: BLE001
                            result["raise_error"] = type(exc).__name__
                        window._locate_ui_target()
                    if time.monotonic() - st["t"] > 20:
                        result["overlay_visible"] = False
                        result["status"] = window.status.text()
                        finish(False)
                    return
                from PySide6.QtWidgets import QWidget
                from PySide6.QtCore import Qt
                result["overlay_visible"] = True
                geom = window._last_locate_geometry or {}
                result["native_hwnd"] = hwnd
                timer.stop()
                ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0

                def raise_excel():
                    try:
                        win32gui.SetWindowPos(int(hwnd), 0, 0, 0, 0, 0,
                            0x0013)
                        return True
                    except Exception:
                        return False

                def make_cover():
                    cover = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                                    | Qt.WindowType.WindowStaysOnTopHint)
                    cover.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
                    left = int((geom.get("left", 0) - 200) / ratio)
                    top = int((geom.get("top", 0) - 200) / ratio)
                    width = int((geom.get("right", 0) - geom.get("left", 0) + 400) / ratio)
                    height = int((geom.get("bottom", 0) - geom.get("top", 0) + 400) / ratio)
                    cover.setGeometry(left, top, max(width, 200), max(height, 120))
                    cover.show()
                    return cover

                cover = make_cover()
                result["cover_hidden"] = wait_cond(lambda: not window.guide.overlay.isVisible(), 4.0)
                cover.close()
                cover.deleteLater()
                QCoreApplication.processEvents()
                raise_excel()
                window._locate_ui_target()
                result["restore_visible"] = wait_cond(lambda: window.guide.overlay.isVisible(), 6.0)
                try:
                    win32gui.ShowWindow(int(hwnd), 6)
                except Exception as exc:  # noqa: BLE001
                    result["min_error"] = type(exc).__name__
                result["min_hidden"] = wait_cond(lambda: not window.guide.overlay.isVisible(), 4.0)
                try:
                    win32gui.ShowWindow(int(hwnd), 9)
                except Exception as exc:  # noqa: BLE001
                    result["restore_error"] = type(exc).__name__
                raise_excel()
                window._locate_ui_target()
                result["min_restore"] = wait_cond(lambda: window.guide.overlay.isVisible(), 6.0)
                cover = make_cover()
                wait_cond(lambda: not window.guide.overlay.isVisible(), 4.0)
                window._end_guidance()
                cover.close()
                cover.deleteLater()
                sample(1.5)
                result["after_stop_visible"] = bool(window.guide.overlay.isVisible())
                window._done("LOCATE_TARGET", dict(locatable=True, kind="ribbon", name="插入",
                             native_hwnd=hwnd, target_visible=True,
                             geometry=dict(left=10, top=10, right=40, bottom=30)), None)
                result["late_reopen_visible"] = bool(window.guide.overlay.isVisible())
                ok = (result.get("overlay_visible") is True
                      and result.get("cover_hidden") is True
                      and result.get("restore_visible") is True
                      and result.get("min_hidden") is True
                      and result.get("min_restore") is True
                      and result.get("after_stop_visible") is False
                      and result.get("late_reopen_visible") is False)
                finish(bool(ok))
        except Exception as exc:  # noqa: BLE001
            result["error"] = type(exc).__name__
            if auto_smoke or auto_guide:
                finish(False)

    timer = QTimer(window)
    timer.setInterval(200)
    timer.timeout.connect(tick)
    timer.start()
    app.exec()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return exit_code["v"] if (auto_smoke or auto_guide) else 0


if __name__ == "__main__":
    raise SystemExit(main())