"""Real Qt widgets with injected fake read source, never a real Excel acceptance."""
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_ui.composition import build_desktop
from followme_ui.excel_demo.backend import ExcelDemoBackend
from followme_ui.excel_demo.panel import ExcelExercisePanel
from followme_ui.excel_demo.protocol import ReadFailure
from followme_ui.presentation.theme import STYLESHEET
from test_excel_demo_backend import FakeReader


def wait(predicate, timeout=5000):
    elapsed = QElapsedTimer()
    elapsed.start()
    while not predicate() and elapsed.elapsed() < timeout:
        QTest.qWait(10)
    assert predicate(), "UI did not reach expected state"


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    style_name, font = app.style().objectName(), app.font()
    stylesheet, quit_on_close = app.styleSheet(), app.quitOnLastWindowClosed()
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLESHEET)
    app.setQuitOnLastWindowClosed(False)
    try:
        yield app
    finally:
        app.setStyleSheet(stylesheet)
        app.setStyle(style_name)
        app.setFont(font)
        app.setQuitOnLastWindowClosed(quit_on_close)


@pytest.fixture
def desktop(app, tmp_path):
    reader = FakeReader(tmp_path / "demo.xlsx")
    port = ExcelDemoBackend(tmp_path / "demo.xlsx", "销售明细", lambda: reader)
    desktop = build_desktop(port=port, exercise_panel=ExcelExercisePanel(port))
    desktop.main.resize(1320, 850)
    desktop.floating.resize(380, 500)
    desktop.main.show()
    desktop.floating.show()
    desktop.start()
    wait(lambda: desktop.presenter.state().sensitive_visible and desktop.main.workspace.task_id is not None)
    QTest.qWait(100)
    yield desktop, port, reader
    desktop.close()
    QApplication.processEvents()


def click(desktop, widget):
    desktop.main.page_scroll.ensureWidgetVisible(widget)
    QApplication.processEvents()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def test_excel_mode_captions_and_existing_components_render(desktop):
    desktop, port, reader = desktop
    assert desktop.main.mode_badge.text() == "Excel 只读演示"
    assert desktop.floating.mode_badge.text() == "Excel 只读演示"
    assert "实际 Excel" in desktop.main.workspace.context.caption.text()
    assert "未接入真实 AI" in desktop.main.mode_text.text()
    assert not desktop.main.new_task.isEnabled()
    assert desktop.main.demo_toggle.text() == "练习控制"
    assert desktop.main.workspace.verification.verify.isEnabled()
    assert desktop.main.page_scroll.horizontalScrollBar().maximum() == 0
    out = Path(__file__).resolve().parents[1] / "evidence" / "excel-demo"
    out.mkdir(parents=True, exist_ok=True)
    assert desktop.main.grab().save(str(out / "qt-fake-reader-main.png"))
    assert desktop.floating.grab().save(str(out / "qt-fake-reader-floating.png"))


def test_widget_wrong_report_correct_verify_and_finish(desktop):
    desktop, port, reader = desktop
    click(desktop, desktop.main.workspace.quick_actions[1])
    wait(lambda: desktop.main.workspace.guidance.report.isEnabled())
    click(desktop, desktop.main.workspace.guidance.report)
    click(desktop, desktop.main.workspace.verification.verify)
    wait(lambda: desktop.main.workspace.verification.result.text() == "仍需调整")
    assert not desktop.main.workspace.verification.finish.isEnabled()
    reader.evidence = replace(reader.evidence, formula="=SUM(B2:B4)", values=(120, 80, 100, 300))
    # First refresh invalidates the old view, as on an actual edit before clicking.
    desktop.presenter.refresh()
    wait(lambda: not desktop.presenter.state().snapshot.alerts)
    click(desktop, desktop.main.workspace.verification.verify)
    wait(lambda: desktop.main.workspace.verification.result.text() == "核验通过")
    assert desktop.main.workspace.verification.finish.isEnabled()
    click(desktop, desktop.main.workspace.verification.finish)
    wait(lambda: desktop.main.workspace.task_badge.text() == "已完成")
    assert reader.closes == 1


def test_read_failure_clears_view_and_disables_success_actions(desktop):
    desktop, port, reader = desktop
    reader.error = ReadFailure("TARGET_INACTIVE", "请切回演示文件")
    desktop.presenter.refresh()
    wait(lambda: not desktop.presenter.state().snapshot.context and not desktop.main.workspace.verification.verify.isEnabled())
    assert not desktop.main.workspace.verification.verify.isEnabled()
    assert not desktop.main.workspace.verification.finish.isEnabled()
    assert "切回" in desktop.main.workspace.progress.text()


def test_stopping_reads_clears_floating_current_view_and_keeps_stop_guidance_available(desktop):
    desktop, port, reader = desktop
    click(desktop, desktop.main.workspace.quick_actions[1])
    wait(lambda: desktop.main.workspace.stop.isVisible())
    port.stop_reading().result(5)
    desktop.presenter.refresh()
    wait(lambda: not desktop.floating.verify.isEnabled() and "读取" in desktop.floating.connection.text())
    assert "核验通过" not in desktop.floating.result.text()
    assert desktop.main.workspace.stop.isEnabled()
    count = reader.reads
    desktop.presenter.refresh()
    QTest.qWait(50)
    assert reader.reads == count


def test_completed_pass_is_explicitly_historical_in_both_windows(desktop):
    desktop, port, reader = desktop
    reader.evidence = replace(reader.evidence, formula="=SUM(B2:B4)", values=(120, 80, 100, 300))
    desktop.presenter.refresh()
    wait(lambda: not desktop.presenter.state().snapshot.alerts)
    click(desktop, desktop.main.workspace.verification.verify)
    wait(lambda: desktop.main.workspace.verification.finish.isEnabled())
    click(desktop, desktop.main.workspace.verification.finish)
    # The two views render through separate queued Qt slots. Wait for both
    # terminal projections before asserting their historical captions.
    wait(lambda: desktop.main.workspace.verification.result.text() == "本轮历史核验通过"
         and "历史核验" in desktop.floating.result.text())
    assert "历史核验" in desktop.main.workspace.verification.summary.text()
    assert "历史核验" in desktop.floating.result.text()
    assert not desktop.floating.verify.isEnabled()
    assert not desktop.main.workspace.verification.finish.isEnabled()


def test_stale_projection_masks_success_actions_in_both_windows(desktop):
    desktop, port, reader = desktop
    desktop.timer.stop()
    desktop.presenter._health.last_projection -= 10
    desktop.presenter.check_health()
    wait(lambda: desktop.main.delivery_bar.isVisible() and not desktop.floating.verify.isEnabled())
    assert not desktop.main.workspace.verification.verify.isEnabled()
    assert "未知" in desktop.floating.result.text()
