"""Tests for Ribbon-F brand icon, startup splash, frameless minimalist window,
and the 3-button corner micro-dock with Whisper Hint & Clarification mini-popovers.
"""
from pathlib import Path
import struct

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.brand_splash import FollowMeSplash
from followme_ui.design_system import brand_app_icon, brand_pixmap
from followme_ui.e18_ui import apply_theme
from followme_ui.local_setup import TaskSetupWindow
from test_local_authority import FakeCells, fields
from test_local_setup_gui import FakeClient, wait


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _finish(window):
    window.close()
    wait(lambda: window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_ribbon_f_brand_icon_and_ico_asset(app):
    px = brand_pixmap(64, theme="light", status_dot="accent")
    assert not px.isNull() and px.width() == 128 and px.height() == 128
    qicon = brand_app_icon("dark")
    assert not qicon.isNull()
    ico_path = Path(__file__).resolve().parents[1] / "assets" / "followme.ico"
    assert ico_path.is_file()
    raw = ico_path.read_bytes()
    reserved, img_type, count = struct.unpack("<HHH", raw[:6])
    assert reserved == 0 and img_type == 1 and count >= 5


def test_startup_splash_renders_and_can_skip(app):
    done = []
    splash = FollowMeSplash(theme="light", duration_ms=400)
    splash.finished.connect(lambda: done.append(True))
    splash.start()
    QTest.qWait(40)
    assert splash.isVisible()
    splash.skip()
    assert done == [True]
    assert not splash.isVisible()
    QTest.qWait(20)


def test_frameless_minimalist_shell_and_theme_sync(app, tmp_path):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert window.e18_titlebar.isVisible()
        assert window.e18_window_frame.isVisible()
        # Audit drawer hidden when idle (radical declutter)
        assert not window.e18_audit_box.isVisible()
        assert not window.safety_bar.isVisible()
        # Live light/dark theme toggle syncs cleanly
        apply_theme(window, "dark")
        assert window._ui_theme == "dark"
        apply_theme(window, "light")
        assert window._ui_theme == "light"
    finally:
        _finish(window)


def test_three_button_corner_dock_whisper_hint_and_clarify_popover(app, tmp_path):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        # Enter compact 3-button corner dock (same as clicking 角落伴侣 / 回到工作)
        window.return_to_work()
        QTest.qWait(60)
        panel = window._floating
        assert panel is not None and panel.isVisible()
        assert panel._folded is True
        assert panel.corner_pill.isVisible()
        assert not panel.surface.isVisible()
        # Strictly 3 visible buttons inside compact corner capsule
        assert panel.pill_icon_btn.isVisible()
        assert panel.pill_hint_btn.isVisible() and panel.pill_hint_btn.text() == "提示"
        assert panel.pill_guide_btn.isVisible() and panel.pill_guide_btn.text() == "引导"
        assert panel.width() <= 240 and panel.height() <= 64

        # 1. Click 「提示」 -> lightweight Whisper Hint Bubble (never opens big window)
        panel.pill_hint_btn.click()
        QTest.qWait(40)
        assert panel.whisper_popup.isVisible()
        assert not panel.clarify_popup.isVisible()
        assert panel.whisper_popup.body_label.text()
        assert window.isMinimized()

        # 2. Click 「引导」 when no target is recognized -> compact Clarification Mini-Popover
        panel.pill_guide_btn.click()
        QTest.qWait(40)
        assert not panel.whisper_popup.isVisible()
        assert panel.clarify_popup.isVisible()
        assert panel.clarify_popup.width() <= 340
        assert window.isMinimized()

        # 3. Click brand icon -> unfolds Command Drawer anchored cleanly
        panel.pill_icon_btn.click()
        QTest.qWait(40)
        assert panel._folded is False
        assert panel.surface.isVisible()
        assert not panel.corner_pill.isVisible()
        assert not panel.clarify_popup.isVisible()

        # 4. Fold back -> returns cleanly to 3-button corner micro-dock
        panel.fold_button.click()
        QTest.qWait(40)
        assert panel._folded is True
        assert panel.corner_pill.isVisible()
    finally:
        _finish(window)


def test_corner_dock_hint_shows_real_active_task_context(app, tmp_path):
    service = LocalTaskService(FakeCells())
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        window.show_floating(compact=True)
        panel = window._floating
        assert panel._folded is True
        assert window.corner_status_tone() in ("ok", "accent")
        panel.pill_hint_btn.click()
        QTest.qWait(30)
        assert panel.whisper_popup.isVisible()
        assert "4" in panel.whisper_popup.body_label.text() or "观测" in panel.whisper_popup.body_label.text()
    finally:
        _finish(window)
