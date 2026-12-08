"""Regression tests for smooth Apple-style transitions, sidebar/page declutter,
and adaptive context-aware floating drawer presentation."""
from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QTabWidget, QVBoxLayout, QWidget

import pytest

from followme_local.service import LocalTaskService
from followme_ui.design_system import SmoothPageStack, attach_smooth_tab_transition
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


def test_smooth_page_stack_crossfade_glide_and_clean_teardown(app):
    stack = SmoothPageStack(duration=120, slide_axis="x", slide_px=18)
    stack.resize(400, 300)
    p0 = QWidget()
    QVBoxLayout(p0).addWidget(QLabel("Page Zero"))
    p1 = QWidget()
    QVBoxLayout(p1).addWidget(QLabel("Page One"))
    stack.addWidget(p0)
    stack.addWidget(p1)
    stack.show()
    QTest.qWait(30)
    try:
        stack.setCurrentIndex(1)
        # Index switches synchronously; linear dissolve overlay activates with ZERO QGraphicsOpacityEffect on live pages
        assert stack.currentIndex() == 1
        assert stack.currentWidget() is p1
        assert stack._anim is not None
        assert stack._out_overlay is not None
        assert p0.graphicsEffect() is None
        assert p1.graphicsEffect() is None
        assert p1.pos() == QPoint(0, 0)

        # Small scrollbar-sized resize (~14px) must NOT abort transition mid-flight
        stack.resize(412, 300)
        QTest.qWait(10)
        assert stack._anim is not None

        # Rapid interruption cleans up prior animation cleanly
        stack.setCurrentIndex(0)
        assert stack.currentIndex() == 0
        assert stack._anim is not None

        # Wait for animation to finish; overlay detaches completely
        wait(lambda: stack._anim is None)
        assert stack._out_overlay is None
        assert p0.graphicsEffect() is None
        assert p1.graphicsEffect() is None
        assert p0.pos() == QPoint(0, 0)

        # Genuine user window resize (>36px) snaps cleanly without orphaned overlay
        stack.setCurrentIndex(1)
        assert stack._anim is not None
        stack.resize(480, 360)
        QTest.qWait(20)
        assert stack._anim is None
        assert stack._out_overlay is None
        assert p1.graphicsEffect() is None
        assert p1.pos() == QPoint(0, 0)
    finally:
        stack.close()
        stack.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_smooth_tab_transition_cleans_up_on_completion(app):
    tabs = QTabWidget()
    tabs.resize(360, 220)
    a = QLabel("Tab A")
    b = QLabel("Tab B")
    tabs.addTab(a, "A")
    tabs.addTab(b, "B")
    attach_smooth_tab_transition(tabs, duration=90, slide_px=6)
    tabs.show()
    QTest.qWait(25)
    try:
        tabs.setCurrentIndex(1)
        assert tabs.currentWidget() is b
        wait(lambda: b.graphicsEffect() is None)
        assert b.pos() == QPoint(0, 0)
    finally:
        tabs.close()
        tabs.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_sidebar_and_excel_page_declutter_defaults(app, tmp_path):
    service = LocalTaskService(FakeCells())
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert window.e18_stack.currentIndex() == 1
        # Redundant sidebar audit drawer & duplicate bottom floating toggle stay hidden even during active Excel task
        assert not window.e18_audit_box.isVisible()
        assert not window.floating_toggle.isVisible()
        # Duplicate end-guide & inactive hide-guide buttons stay hidden
        assert not window.e18_end_guide.isVisible()
        assert not window.buttons["hide_guide"].isVisible()
        # Verbose telemetry/understanding lines sit inside collapsible details drawer (collapsed by default)
        assert window.e18_details_toggle.isVisible()
        assert not window.e18_details_box.isVisible()
        window.e18_details_toggle.click()
        wait(lambda: window.e18_details_box.isVisible())
        assert window._e18_details_open is True
    finally:
        _finish(window)


def test_floating_drawer_adapts_cleanly_to_universal_vs_excel_context_and_morphs(app, tmp_path):
    # 1. Universal (no Excel task): Excel-only controls hidden, compact chain bar
    service_idle = LocalTaskService(FakeCells())
    win_idle = TaskSetupWindow(FakeClient(service_idle), tmp_path)
    win_idle.show()
    try:
        wait(lambda: not win_idle._busy)
        win_idle.show_floating(compact=False)
        panel = win_idle._floating
        QTest.qWait(30)
        assert panel.task_label.text() == "全桌面随行伴侣"
        assert not panel.safety_widget.isVisible()
        assert not panel.excel_tools_widget.isVisible()
        assert not panel.open_chat.isVisible()
        assert not panel.screen_label.isVisible()
        assert not panel.permission_label.isVisible()
        assert not panel.status_label.isVisible()
        # Compact chain card: single-row bar with start button visible and verbose status hidden
        assert panel.chain_start_btn.isVisible()
        assert not panel.chain_status_label.isVisible()
        assert not panel.chain_btns_widget.isVisible()

        # Animated fold -> unfold detaches opacity effect cleanly
        panel.set_folded(True, animate=True)
        assert panel._folded is True
        wait(lambda: panel._fold_anim is None)
        assert panel._fold_effect_target is None
        assert panel.corner_pill.graphicsEffect() is None

        panel.set_folded(False, animate=True)
        assert panel._folded is False
        wait(lambda: panel._fold_anim is None)
        assert panel._fold_effect_target is None
        assert panel.expanded.graphicsEffect() is None
    finally:
        _finish(win_idle)

    # 2. Active Excel task: full Excel safety & spreadsheet controls appear cleanly
    service_xl = LocalTaskService(FakeCells())
    draft = service_xl.propose(**fields(tmp_path))
    service_xl.confirm(draft["draft"]["token"])
    win_xl = TaskSetupWindow(FakeClient(service_xl), tmp_path)
    win_xl.show()
    try:
        wait(lambda: not win_xl._busy)
        win_xl.show_floating(compact=False)
        panel = win_xl._floating
        QTest.qWait(30)
        assert panel.task_label.text() == "核对销售合计"
        assert panel.safety_widget.isVisible()
        assert panel.excel_tools_widget.isVisible()
        assert panel.open_chat.isVisible()
        assert panel.screen_label.isVisible()
        assert panel.permission_label.isVisible()
    finally:
        _finish(win_xl)
