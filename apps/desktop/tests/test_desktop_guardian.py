"""End-to-end tests for Full-Desktop Real-Time Guardian (foreground monitoring,
error auto-popups, prolonged inactivity care popups, and cross-app corner guidance).
"""
from concurrent.futures import Future

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_local.universal_guide import (
    detect_error_signal,
    get_idle_seconds,
    watch_foreground_desktop,
)
from followme_ui.desktop_guardian import (
    DesktopGuardian,
    load_guardian_prefs,
    save_guardian_prefs,
)
from followme_ui.local_setup import TaskSetupWindow
from test_local_authority import FakeCells
from test_local_setup_gui import FakeClient, wait
from tools.local_authority_worker import dispatch


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _finish(window):
    window.close()
    wait(lambda: window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_real_windows_idle_and_foreground_watcher_smoke():
    idle = get_idle_seconds()
    assert isinstance(idle, float) and idle >= 0.0
    snap = watch_foreground_desktop(scan_timeout=0.12)
    assert isinstance(snap, dict)
    assert "idle_seconds" in snap and "window" in snap and "error_signal" in snap
    # Verify worker IPC dispatch accepts WATCH_FOREGROUND cleanly
    svc = LocalTaskService(FakeCells())
    via_ipc = dispatch(svc, "WATCH_FOREGROUND", {})
    assert isinstance(via_ipc, dict) and "idle_seconds" in via_ipc


def test_detect_error_signal_catches_real_errors_and_ignores_benign_titles():
    # Real Word save failure modal dialog
    win = dict(hwnd=9001, title="Microsoft Word", category_label="Word 文档", is_dialog=True)
    controls = [dict(name="重试", control_type="Button", control_type_zh="按钮", rect=[400, 300, 480, 336])]
    sig = detect_error_signal(win, ["无法保存文件：目标磁盘权限不足。"], controls)
    assert sig is not None
    assert sig["severity"] == "error"
    assert sig["target_control"] == "重试"
    assert sig["target_rect"] == [400, 300, 480, 336]

    # Benign VS Code editing a file named test_error_cards.py must NOT false-alarm
    benign_win = dict(hwnd=9002, title="test_error_cards.py - Visual Studio Code", category_label="VS Code", is_dialog=False)
    assert detect_error_signal(benign_win, ["错误检查", "test_error_cards.py"], []) is None


def test_guardian_state_machine_error_idle_dedup_and_rearm():
    g = DesktopGuardian(enabled=True, idle_threshold=10)
    word_win = dict(hwnd=501, title="答辩稿.docx - Microsoft Word", category="word", category_label="Word 文档")

    # 1. Error signal triggers popup immediately, then deduplicates after dismiss
    err_snap = dict(
        is_self=False, is_desktop=False, idle_seconds=1.2, window=word_win,
        error_signal=dict(key="501:save_fail", severity="error", title="检测到 Word 文档 异常提示",
                          message="无法保存文件", target_control="重试", target_rect=[100, 100, 180, 134]),
        quick_controls=[],
    )
    pop1 = g.ingest_foreground(err_snap, now=100.0)
    assert pop1 is not None and pop1["kind"] == "error"
    g.dismiss(pop1["key"])
    assert g.ingest_foreground(err_snap, now=105.0) is None

    # 2. Prolonged inactivity triggers gentle care popup, deduplicates after dismiss, re-arms after user moves!
    idle_snap = dict(is_self=False, is_desktop=False, idle_seconds=12.5, window=word_win, error_signal=None, quick_controls=[])
    pop_idle = g.ingest_foreground(idle_snap, now=120.0)
    assert pop_idle is not None and pop_idle["kind"] == "idle"
    assert "Word 文档" in pop_idle["title"]
    g.dismiss(pop_idle["key"])
    assert g.ingest_foreground(idle_snap, now=130.0) is None

    # User resumes activity (idle < 3s), then stalls again later -> cleanly re-armed!
    active_snap = dict(is_self=False, is_desktop=False, idle_seconds=0.5, window=word_win, error_signal=None, quick_controls=[])
    assert g.ingest_foreground(active_snap, now=135.0) is None
    pop_idle_again = g.ingest_foreground(idle_snap, now=150.0)
    assert pop_idle_again is not None and pop_idle_again["kind"] == "idle"


def test_guardian_prefs_roundtrip_without_touching_help_level_file(tmp_path):
    save_guardian_prefs(tmp_path, True, 10)
    loaded = load_guardian_prefs(tmp_path)
    assert loaded == {"enabled": True, "idle_seconds": 10}
    assert not (tmp_path / "ui-preferences.local.json").exists()


def test_gui_guardian_auto_popups_for_any_app_error_idle_and_corner_plan(app, tmp_path):
    svc = LocalTaskService(FakeCells())

    class GuardianClient(FakeClient):
        def request(self, op, params=None):
            if op == "PLAN_UNIVERSAL":
                f = Future()
                f.set_result(dict(
                    source="LOCAL",
                    summary="已定位 Word 导出入口",
                    window=dict(hwnd=888, title="答辩稿.docx - Microsoft Word", category="word", category_label="Word 文档"),
                    controls=[dict(name="导出", control_type="ListItem", control_type_zh="菜单项", rect=[120, 420, 260, 460])],
                    steps=[dict(title="点击「导出」", instruction="在左侧导航栏点击导出生成 PDF。", target_control="导出", done_when="出现 PDF 选项")],
                ))
                return f
            return super().request(op, params)

    win = TaskSetupWindow(GuardianClient(svc), tmp_path)
    win.show()
    try:
        wait(lambda: not win._busy)
        win.save_guardian_settings(True, 10)
        win._guardian_timer.stop()  # Drive snapshots deterministically in test
        win.showMinimized()
        QTest.qWait(40)

        word_win = dict(hwnd=888, title="答辩稿.docx - Microsoft Word", category="word", category_label="Word 文档")

        # 1. Foreground Word error dialog automatically wakes corner pill + Whisper Hint Bubble!
        win._on_guardian_snapshot(dict(
            is_self=False, is_desktop=False, idle_seconds=0.8, window=word_win,
            error_signal=dict(key="888:err", severity="error", title="检测到 Word 文档 异常提示",
                              message="保存失败：文档处于只读状态", target_control="确定", target_rect=[320, 280, 400, 316]),
            quick_controls=[dict(name="确定", control_type="Button", control_type_zh="按钮", rect=[320, 280, 400, 316])],
        ))
        QTest.qWait(40)
        panel = win._floating
        assert panel is not None and panel.isVisible() and panel._folded is True
        assert panel.whisper_popup.isVisible()
        assert "Word 文档" in panel.whisper_popup.title_label.text()
        assert win.isMinimized()  # Never yanks big window back up!

        # Clicking 标出位置/引导 directly highlights the detected Word dialog button!
        res = win.corner_guide_action()
        assert res["guided"] is True and res["reason_kind"] == "guardian_error_guide"
        assert win._guardian_overlay is not None and win._guardian_overlay.isVisible()
        win._stop_guardian_overlay()
        panel.whisper_popup._on_dismiss()
        QTest.qWait(30)

        # 2. Prolonged inactivity (>10s) on Word automatically pops gentle care whisper!
        win._guardian._last_popup_at -= 10.0  # Simulate cooldown elapsed since prior error popup
        win._on_guardian_snapshot(dict(
            is_self=False, is_desktop=False, idle_seconds=15.0, window=word_win,
            error_signal=None, quick_controls=[],
        ))
        QTest.qWait(40)
        assert panel.whisper_popup.isVisible()
        assert "停留了一会儿" in panel.whisper_popup.title_label.text()
        panel.whisper_popup.dismiss_btn.click()  # Dismisses so it doesn't spam!
        QTest.qWait(20)
        assert not panel.whisper_popup.isVisible()

        # 3. User types "导出 PDF" directly in corner Clarify popover -> plans on Word WITHOUT opening big window!
        msg = win.corner_quick_action("submit_text", "导出 PDF")
        assert "Word 文档" in msg
        wait(lambda: panel.whisper_popup.isVisible() and "导出" in panel.whisper_popup.title_label.text())
        assert win.isMinimized()
    finally:
        _finish(win)
