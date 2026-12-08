"""E18: the new visual shell must carry the real task authority, not a mock."""
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import pytest

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from followme_ui.qt_input import ImeSafeLineEdit
from test_local_authority import FakeCells, fields
from test_local_setup_gui import FakeClient, wait
from test_model_analysis import service_with_model


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def _fill(window, tmp_path):
    values = fields(tmp_path)
    for key in ("goal", "requirements", "expected", "workbook", "sheet", "area", "result"):
        window.fields[key].setText(values[key])
    window.persist.setChecked(bool(values.get("persist")))


def _create_flow(tmp_path):
    service = LocalTaskService(FakeCells())
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    _fill(window, tmp_path)
    window.buttons["propose"].click()
    wait(lambda: window.buttons["confirm"].isEnabled())
    window.buttons["confirm"].click()
    wait(lambda: window._state.get("state") == "ACTIVE" and not window._busy)
    return window, service


def _finish(window):
    window.close()
    wait(lambda: window._closed)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_default_is_new_task_and_never_reads_or_shows_fake_history(app, tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert window.e18_stack.currentIndex() == 0
        assert not reader.calls
        assert not window.buttons["read"].isEnabled()
        assert not window.buttons["analyze"].isEnabled()
        assert not window.cloud_consent.isChecked()
        assert window.e18_nav["new"].property("active") is True
        all_text = " ".join(w.text() for w in window.findChildren(QLabel))
        for forbidden in ("历史任务", "保存工作日志", "系统总结", "已完成 3 步", "任务已完成"):
            assert forbidden not in all_text
    finally:
        _finish(window)


def test_new_task_is_not_confirmed_until_range_review_and_confirm(app, tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.fields["goal"].setText("核对销售合计")
        window.e18_new_stack.setCurrentIndex(0)
        # The visible primary action on step 1 only opens details.
        primary = [b for b in window.findChildren(QPushButton) if b.text() == "创建任务"]
        assert primary
        primary[0].click()
        assert window.e18_new_stack.currentIndex() == 1
        assert service.state()["state"] == "NO_TASK" and not reader.calls
        assert not window.buttons["confirm"].isEnabled()
        assert not window.buttons["read"].isEnabled()
    finally:
        _finish(window)


def test_create_read_and_real_header_state(app, tmp_path):
    window, service = _create_flow(tmp_path)
    try:
        assert window.e18_stack.currentIndex() == 1
        assert window.e18_task_title.text() == "核对销售合计"
        assert window.e18_chip_excel.text() == "Excel：已授予"
        assert window.e18_chip_cloud.text() == "云传输：未授权"
        assert window.e18_chip_model.text() == "模型：未配置"
        assert window.e18_status_pill.text() == "进行中"
        assert window.buttons["pause"].isEnabled()
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        assert window.e18_chip_round.text() == "读取：1 轮"
        assert "读取轮次：1" in window.e18_progress.text()
        assert window.e18_next_title.text() == "正在跟随当前工作簿"
        assert window.buttons["review_result"].isEnabled()
        assert not window.buttons["analyze"].isEnabled()
    finally:
        _finish(window)


def test_sidebar_navigation_reaches_issues_and_review_tabs(app, tmp_path):
    window, _ = _create_flow(tmp_path)
    try:
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        window.resize(1000, 700)
        QTest.qWait(40)
        window.e18_nav["issues"].click()
        QTest.qWait(40)
        assert window.e18_stack.currentIndex() == 1
        assert window.analysis_tabs.currentWidget() is window.issues_page
        assert window.content_scroll.verticalScrollBar().value() > 0
        window.e18_nav["review"].click()
        QTest.qWait(40)
        assert window.analysis_tabs.currentWidget() is window.review_panel
        window.e18_nav["current"].click()
        QTest.qWait(40)
        assert window.content_scroll.verticalScrollBar().value() == 0
    finally:
        _finish(window)


def test_floating_accept_step_uses_existing_progress_not_a_new_request(app, tmp_path):
    service, fixture = service_with_model(tmp_path)
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    wait(lambda: not window._busy)
    window.show_floating()
    panel = window._floating
    try:
        window.cloud_consent.setChecked(True)
        window.buttons["grant_cloud"].click()
        wait(lambda: not window._busy)
        window.buttons["read"].click()
        wait(lambda: not window._busy)
        window.buttons["analyze"].click()
        wait(lambda: window._advice is not None and not window._busy)
        assert len(fixture.calls) == 1
        assert panel.buttons["accept_step"].isEnabled()
        panel.buttons["accept_step"].click()
        assert "建议 1/1" in window.ai_panel.toPlainText()
        assert "建议 1/1" in panel.advice_label.text()
        assert len(fixture.calls) == 1
        assert window._advice is not None and window._state.get("state") == "ACTIVE"
    finally:
        _finish(window)


def test_ime_preedit_enter_does_not_send_chat(app):
    entry = ImeSafeLineEdit()
    sent = []
    entry.returnPressed.connect(lambda: sent.append("enter"))
    entry.inputMethodEvent(QInputMethodEvent("拼", []))
    QTest.keyClick(entry, Qt.Key.Key_Return)
    assert sent == []
    entry.inputMethodEvent(QInputMethodEvent("", []))
    QTest.keyClick(entry, Qt.Key.Key_Return)
    assert sent == ["enter"]


def test_small_window_has_no_horizontal_scroll_and_key_actions_reachable(app, tmp_path):
    window, _ = _create_flow(tmp_path)
    try:
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 4 and not window._busy)
        for width, height in ((800, 600), (640, 480)):
            window.resize(width, height)
            QTest.qWait(40)
            assert window.size().width() == width
            assert window.content_scroll.horizontalScrollBar().maximum() == 0
            for key in ("read", "analyze", "review_result", "guide"):
                widget = window.buttons[key]
                window.content_scroll.ensureWidgetVisible(widget)
                QTest.qWait(30)
                assert widget.isVisible()
    finally:
        _finish(window)

def test_floating_fold_and_restore_are_presentation_only(app, tmp_path):
    window, service = _create_flow(tmp_path)
    window.show_floating()
    panel = window._floating
    try:
        state_before = service.state()
        panel.fold_button.click()
        assert panel._folded is True
        assert not panel.body.isVisible()
        assert service.state()["state"] == state_before["state"]
        panel.fold_button.click()
        assert panel._folded is False
        assert panel.body.isVisible()
        assert service.state()["state"] == state_before["state"]
    finally:
        _finish(window)
