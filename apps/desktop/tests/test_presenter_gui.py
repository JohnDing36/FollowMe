"""Native Qt tests and a subprocess layout-matrix renderer; no Windows UIA."""
import json
from pathlib import Path

import pytest
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from fixtures.ports import Harness
from followme_ui.composition import build_desktop
from followme_ui.presentation.theme import STYLESHEET

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence" / "demo-delivery-r0"
EVIDENCE.mkdir(parents=True, exist_ok=True)


def wait_for(predicate, timeout=5000):
    timer = QElapsedTimer()
    timer.start()
    while not predicate() and timer.elapsed() < timeout:
        QTest.qWait(5)
    assert predicate(), "Qt state did not reach the expected condition"


def configure(app):
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    app.setQuitOnLastWindowClosed(False)


def settle_layout(desktop):
    assert QTest.qWaitForWindowExposed(desktop.main, 5000)
    for _ in range(3):
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    style_name, font = application.style().objectName(), application.font()
    stylesheet, quit_on_close = application.styleSheet(), application.quitOnLastWindowClosed()
    configure(application)
    try:
        yield application
    finally:
        application.setStyleSheet(stylesheet)
        application.setStyle(style_name)
        application.setFont(font)
        application.setQuitOnLastWindowClosed(quit_on_close)


@pytest.fixture
def desktop(app):
    with Harness() as harness:
        desktop = build_desktop(port=harness.backend, controls=harness.controls, clock=harness.clock)
        harness.external_owner = True  # Desktop is the single delivery owner.
        desktop.main.resize(1320, 850)
        desktop.floating.setMaximumHeight(700)
        desktop.floating.resize(380, 500)
        desktop.main.show()
        desktop.floating.show()
        desktop.start()
        wait_for(lambda: desktop.presenter.state().sensitive_visible and bool(desktop.main.workspace.task_id))
        settle_layout(desktop)
        yield desktop, harness
        desktop.close()
        QApplication.processEvents()


def click(desktop, widget):
    desktop.main.page_scroll.ensureWidgetVisible(widget)
    QApplication.processEvents()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def test_native_dual_window_launch_and_initial_evidence(desktop, app):
    desktop, harness = desktop
    assert app.platformName() == "windows"
    assert desktop.main.isVisible() and desktop.floating.isVisible()
    assert desktop.main.winId() and desktop.floating.winId()
    assert desktop.main.workspace.task_id == desktop.floating._task_id
    assert "DEMO" in desktop.main.mode_text.text()
    assert desktop.main.grab().save(str(EVIDENCE / "main-demo.png"))
    assert desktop.floating.grab().save(str(EVIDENCE / "floating-demo.png"))
    metadata = {"platform": app.platformName(), "device_pixel_ratio": app.primaryScreen().devicePixelRatio(),
        "screen_logical": [app.primaryScreen().geometry().width(), app.primaryScreen().geometry().height()],
        "main_visible": True, "floating_visible": True, "backend": "DEMO"}
    (EVIDENCE / "native-gui.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


def test_ui_report_fail_then_correct_verify_then_finish(desktop):
    desktop, harness = desktop
    tid = desktop.main.workspace.task_id
    click(desktop, desktop.main.workspace.quick_actions[1])
    wait_for(lambda: desktop.main.workspace.guidance.report.isEnabled())
    click(desktop, desktop.main.workspace.guidance.report)
    wait_for(lambda: desktop.main.workspace.guidance.plan.current_step_id.endswith(":1"))
    click(desktop, desktop.main.workspace.verification.verify)
    wait_for(lambda: "正在核验" in desktop.main.workspace.verification.result.text())
    harness.advance(1)
    wait_for(lambda: desktop.main.workspace.verification.result.text() == "仍需调整")
    assert not desktop.main.workspace.verification.finish.isEnabled()
    harness.scene("SUM_CORRECT", tid)
    wait_for(lambda: desktop.main.workspace.verification.result.text() == "等待核验")
    click(desktop, desktop.main.workspace.verification.verify)
    wait_for(lambda: "正在核验" in desktop.main.workspace.verification.result.text())
    harness.advance(1)
    # The two windows receive separate queued Qt render callbacks. Wait for
    # both observable projections instead of racing the second callback.
    wait_for(lambda: desktop.main.workspace.verification.finish.isEnabled()
             and "模拟核验通过" in desktop.floating.result.text())
    assert "模拟核验通过" in desktop.main.workspace.verification.result.text()
    assert "模拟核验通过" in desktop.floating.result.text()
    desktop.main.grab().save(str(EVIDENCE / "verification-passed.png"))
    click(desktop, desktop.main.workspace.verification.finish)
    wait_for(lambda: desktop.main.workspace.task_badge.text() == "已完成"
             and desktop.floating._task_id != tid)
    assert desktop.floating._task_id != tid
    assert desktop.main.workspace.task_id == tid


def test_free_question_literal_text_and_draft_survives_refresh(desktop):
    desktop, harness = desktop
    field = desktop.main.workspace.question.input
    field.setText("尚未发送的草稿")
    harness.advance(1)
    wait_for(lambda: desktop.presenter.state().snapshot.revision == harness.snapshot().revision)
    assert field.text() == "尚未发送的草稿"
    field.setText("<b>逐项相加也可以吗？</b>")
    QTest.keyClick(field, Qt.Key.Key_Return)
    wait_for(lambda: "两种路径都可以" in desktop.main.workspace.question.answer.text())
    assert "<b>" in desktop.main.workspace.question.answer.text()
    assert desktop.main.workspace.question.answer.textFormat() == Qt.TextFormat.PlainText


def test_dynamic_goal_and_viewing_another_task_do_not_activate_it(desktop):
    desktop, harness = desktop
    first = harness.snapshot().active_task.active_task_id
    desktop.main.workspace.guidance.small_goal.setText("把三项都计入合计")
    click(desktop, desktop.main.workspace.guidance.dynamic_button)
    wait_for(lambda: desktop.main.workspace.guidance.goal.text() == "把三项都计入合计")
    second = harness.snapshot().task_catalog.tasks[1].task_id
    desktop.presenter.select_task(second)
    wait_for(lambda: desktop.main.workspace.task_id == second)
    assert harness.snapshot().active_task.active_task_id == first
    assert desktop.floating._task_id == first
    assert not desktop.main.workspace.guidance.report.isEnabled()
    click(desktop, desktop.main.workspace.activate)
    wait_for(lambda: desktop.floating._task_id == second)
    assert harness.snapshot().active_task.active_task_id == second


def test_unknown_state_masks_permission_result_and_actions(desktop):
    desktop, harness = desktop
    harness.scene("DISCONNECT")
    wait_for(lambda: desktop.main.delivery_bar.isVisible() and not desktop.main.workspace.verification.verify.isEnabled())
    assert all(row[0].text() == "状态未知" for row in desktop.main.workspace.permissions.rows.values())
    assert all(value.text() == "—" for _, value in desktop.main.workspace.context.tiles)
    assert not desktop.floating.verify.isEnabled()
    desktop.main.grab().save(str(EVIDENCE / "state-unknown.png"))
    harness.scene("RECONNECT")
    wait_for(lambda: desktop.main.workspace.verification.verify.isEnabled())


def test_floating_fold_and_pin_are_presentation_only(desktop):
    desktop, harness = desktop
    before = harness.snapshot()
    desktop.floating.fold.trigger()
    assert desktop.floating._folded and not desktop.floating.body.isVisible()
    assert "DEMO" in desktop.floating.mode_badge.text()
    desktop.floating.fold.trigger()
    assert desktop.floating.body.isVisible()
    desktop.floating.pin.trigger()
    assert not desktop.floating.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert harness.snapshot().active_task == before.active_task
    assert harness.snapshot().permissions == before.permissions


def test_compact_panel_keeps_controls_and_folded_permission_states_accessible(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    wait_for(lambda: panel.height() < 520)
    assert panel.width() == 380
    assert not panel.tools.isVisible()
    for control in (panel.hint, panel.next_guide, panel.question.input, panel.question.ask):
        position = control.mapTo(panel, QPoint(0, 0))
        assert control.isVisible()
        assert position.x() >= 0 and position.x() + control.width() <= panel.width()
        assert position.y() >= 0 and position.y() + control.height() <= panel.height()
    before = harness.snapshot()
    QTest.mouseClick(panel.fold_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.height() <= 110)
    assert panel.screen_status.isVisible() and panel.interface_status.isVisible()
    assert panel.mode_badge.isVisible() and panel.open_main_button.isVisible()
    assert not panel.notification.isVisible() and not panel.body.isVisible()
    assert harness.snapshot() == before
    panel.grab().save(str(EVIDENCE / "floating-folded.png"))
    harness.scene("DISCONNECT")
    wait_for(lambda: panel.screen_status.tone == "unknown" and panel.interface_status.tone == "unknown")
    settle_layout(desktop)
    assert panel.width() == 380 and panel.height() <= 110
    for status in (panel.screen_status, panel.interface_status):
        assert "未知" in status.text.text()
        assert status.text.width() >= status.text.fontMetrics().horizontalAdvance(status.text.text())
    panel.grab().save(str(EVIDENCE / "floating-folded-unknown.png"))
    QTest.mouseClick(panel.fold_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.body.isVisible())
    assert not panel.hint.isEnabled() and not panel.next_guide.isEnabled()


def test_long_chinese_goal_keeps_full_text_without_horizontal_overflow(desktop):
    desktop, harness = desktop
    goal = "核对销售合计与数据覆盖，并保留我习惯的操作路径。" * 8
    desktop.presenter.send("CREATE_TASK_INTENT", payload={"goal_text": goal})
    wait_for(lambda: desktop.main.workspace.goal.text() == goal)
    settle_layout(desktop)
    assert desktop.main.workspace.goal.wordWrap()
    assert desktop.main.page_scroll.horizontalScrollBar().maximum() == 0
    assert desktop.main.workspace.task_id == harness.snapshot().active_task.active_task_id


def test_floating_primary_actions_and_task_picker_use_same_port(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    QTest.mouseClick(panel.hint, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.guidance.plan is not None and panel.guidance.plan.mode == "HINT_NEXT" and panel.guidance.isVisible())
    QTest.mouseClick(panel.next_guide, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.guidance.plan is not None and panel.guidance.plan.mode == "GUIDE_NEXT")
    second = harness.snapshot().task_catalog.tasks[1].task_id
    QTest.mouseClick(panel.task_button, Qt.MouseButton.LeftButton)
    assert panel._task_popup.isVisible()
    panel._task_popup.actions()[1].trigger()
    panel._task_popup.hide()
    wait_for(lambda: panel._task_id == second)
    assert harness.snapshot().active_task.active_task_id == second


def test_floating_ignore_restore_and_evidence_are_local_presentation(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    before = harness.snapshot()
    QTest.mouseClick(panel.alert.evidence_button, Qt.MouseButton.LeftButton)
    assert panel.alert.evidence.isVisible()
    assert "依据范围" in panel.alert.evidence.text()
    QTest.mouseClick(panel.alert.ignore_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: not panel.notification.isVisible())
    assert harness.snapshot().alerts[0].presentation.decision_fact.value == "QUIET"
    assert harness.snapshot().alerts[0].reason_text == before.alerts[0].reason_text
    restore = next(a for a in panel.gear.menu().actions() if a.text() == "显示当前提醒")
    restore.trigger()
    assert not panel.notification.isVisible()
    assert harness.snapshot().revision > before.revision
    assert tuple(t.backend_product_status.value for t in harness.snapshot().task_catalog.tasks) == tuple(t.backend_product_status.value for t in before.task_catalog.tasks)


def test_floating_permission_indicator_cannot_turn_waiting_or_unknown_green(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    harness.scene("REVOKE_STALL")
    wait_for(lambda: desktop.presenter.state().snapshot.revision == harness.snapshot().revision)
    click(desktop, desktop.main.workspace.permissions.rows["SCREEN"][1])
    wait_for(lambda: panel.screen_status.tone == "waiting")
    assert panel.interface_status.tone == "granted"
    harness.advance(10)
    wait_for(lambda: panel.screen_status.tone == "waiting")
    harness.scene("DISCONNECT")
    wait_for(lambda: panel.screen_status.tone == "unknown" and panel.interface_status.tone == "unknown")
    assert not panel.hint.isEnabled() and not panel.next_guide.isEnabled()
    panel.grab().save(str(EVIDENCE / "floating-unknown.png"))


def test_floating_paper_plane_question_shows_demo_response(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    panel.question.input.setText("<b>逐项相加也可以吗？</b>")
    QTest.mouseClick(panel.question.ask, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.response.isVisible() and "两种路径都可以" in panel.question.answer.text())
    assert "<b>" in panel.question.answer.text()
    assert panel.question.answer.textFormat() == Qt.TextFormat.PlainText
    assert "DEMO" in panel.question.answer.text()


def test_stop_in_folded_panel_waits_for_backend_and_preserves_task(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    QTest.mouseClick(panel.next_guide, Qt.MouseButton.LeftButton)
    wait_for(lambda: panel.stop.isVisible())
    harness.scene("STOP_DELAYED")
    before = harness.snapshot()
    QTest.mouseClick(panel.fold_button, Qt.MouseButton.LeftButton)
    assert panel.stop.isVisible()
    QTest.mouseClick(panel.stop, Qt.MouseButton.LeftButton)
    wait_for(lambda: "待确认" in desktop.presenter.stop_caption(panel._task_id))
    assert not panel.guidance.isVisible()
    wait_for(lambda: any(s.state_fact.value == "STOPPING" for s in harness.snapshot().guidance_sessions))
    harness.advance(2)
    wait_for(lambda: "已结束" in desktop.presenter.stop_caption(panel._task_id))
    assert harness.snapshot().active_task == before.active_task
    assert [p.permission_fact.value for p in harness.snapshot().permissions] == [p.permission_fact.value for p in before.permissions]
    panel.fold_button.click()
    wait_for(lambda: panel.notification.isVisible())
    panel.grab().save(str(EVIDENCE / "guidance-stopped.png"))


def test_stop_unknown_keeps_display_suppressed_after_reconnect(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    panel.next_guide.click()
    wait_for(lambda: panel.guidance.plan is not None and panel.stop.isVisible())
    harness.scene("STOP_STALL")
    panel.stop.click()
    harness.advance(10)
    desktop.presenter.check_health()
    wait_for(lambda: "待确认" in desktop.presenter.stop_caption(panel._task_id))
    harness.scene("DISCONNECT")
    wait_for(lambda: not desktop.presenter.state().sensitive_visible)
    harness.scene("RECONNECT")
    wait_for(lambda: desktop.presenter.state().sensitive_visible)
    wait_for(lambda: not panel.guidance.isVisible())
    assert "已结束" not in desktop.presenter.stop_caption(panel._task_id)
    panel.grab().save(str(EVIDENCE / "guidance-stop-unknown.png"))


@pytest.mark.parametrize("bottom", [False, True], ids=["top-down", "bottom-up"])
def test_popup_direction_preserves_shell_anchor_and_fits_work_area(desktop, bottom):
    desktop, harness = desktop
    panel = desktop.floating
    area = QRect(80, 60, 900, 780)
    panel._available_geometry = lambda anchor: area
    height = panel.shell.sizeHint().height()
    target = QPoint(140, area.bottom() - height - 35 if bottom else area.top() + 20)
    before = harness.snapshot()
    panel._move_anchor(target)
    wait_for(lambda: panel._expands_up == bottom and panel.shell.mapToGlobal(QPoint()) == target)
    settle_layout(desktop)
    assert area.contains(panel.geometry())
    assert panel.bubble_arrow.points_down == bottom
    assert (panel.tail_scroll.y() < panel.shell.y()) == bottom
    for _ in range(4):
        panel._fit_height()
    assert panel.shell.mapToGlobal(QPoint()) == target
    assert harness.snapshot() == before
    panel.grab().save(str(EVIDENCE / ("bottom-up.png" if bottom else "top-down.png")))


def test_guidance_fold_and_drag_repositions_details_without_moving_anchor(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    area = QRect(80, 60, 900, 780)
    panel._available_geometry = lambda anchor: area
    anchor = QPoint(140, area.bottom() - panel.shell.sizeHint().height() - 60)
    panel._move_anchor(anchor)
    wait_for(lambda: panel._expands_up)
    panel.next_guide.click()
    wait_for(lambda: panel.guidance.isVisible() and panel._expands_up)
    settle_layout(desktop)
    assert panel.shell.mapToGlobal(QPoint()) == anchor
    assert area.contains(panel.geometry())
    panel.grab().save(str(EVIDENCE / "guidance-above.png"))
    panel.fold_button.click()
    wait_for(lambda: not panel.tail_scroll.isVisible() and panel.height() <= 110)
    assert panel.shell.mapToGlobal(QPoint()) == anchor
    panel.fold_button.click()
    wait_for(lambda: panel._expands_up and panel.guidance.isVisible())
    panel._move_anchor(QPoint(140, area.top() + 20))
    wait_for(lambda: not panel._expands_up)
    assert area.contains(panel.geometry())


def test_negative_monitor_coordinates_and_limited_height_scroll(desktop):
    desktop, harness = desktop
    panel = desktop.floating
    area = QRect(-1000, -700, 900, 400)
    panel._available_geometry = lambda anchor: area
    panel._move_anchor(QPoint(-800, area.bottom() - panel.shell.sizeHint().height() - 20))
    wait_for(lambda: panel._expands_up)
    settle_layout(desktop)
    assert area.contains(panel.geometry())
    assert panel.tail_scroll.verticalScrollBar().maximum() > 0


@pytest.mark.parametrize("guiding", [False, True], ids=["alert", "guidance"])
def test_repeated_direction_changes_preserve_pixels_layout_and_backend(desktop, guiding):
    desktop, harness = desktop
    panel = desktop.floating
    if guiding:
        panel.next_guide.click()
        wait_for(lambda: panel.guidance.isVisible())
    area = QRect(80, 60, 900, 780)
    panel._available_geometry = lambda anchor: area
    top = QPoint(140, area.top() + 20)
    bottom = QPoint(140, area.bottom() - panel.shell.sizeHint().height() - 50)
    panel._move_anchor(bottom)
    wait_for(lambda: panel._expands_up)
    settle_layout(desktop)
    before = harness.snapshot()
    reference = panel.grab().toImage().copy()
    for index in range(200):
        target = top if index % 2 == 0 else bottom
        panel._move_anchor(target)
        panel._fit_height()
        QApplication.processEvents()
        assert panel.shell.mapToGlobal(QPoint()) == target
        assert area.contains(panel.geometry())
        assert panel.layout().count() == 2
        assert panel.notification.layout().count() == 2
        assert panel.tail.layout().count() == 4
        assert not panel.shell.geometry().intersects(panel.tail_scroll.geometry())
    settle_layout(desktop)
    result = panel.grab().toImage().copy()
    assert result == reference, "Repeated flips changed rendering at the same anchor and state"
    assert harness.snapshot() == before
    # Repaint onto an uncleared surface: transparent margins must erase old pixels.
    image = QImage(panel.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("magenta"))
    QWidget.render(panel, image)
    assert image.pixelColor(0, 0).alpha() == 0
    result.save(str(EVIDENCE / ("stress-guidance.png" if guiding else "stress-alert.png")))


def test_demo_controls_open_in_dedicated_dialog(desktop):
    desktop, harness = desktop
    before = harness.snapshot()
    QTest.mouseClick(desktop.main.demo_toggle, Qt.MouseButton.LeftButton)
    assert desktop.main.demo_dialog.isVisible()
    assert desktop.main.demo_panel.body.isVisible()
    desktop.main.demo_dialog.close()
    assert harness.snapshot().revision == before.revision


def test_demo_reset_refreshes_both_windows_and_retires_stop_tracking(desktop):
    desktop, harness = desktop
    old = harness.snapshot()
    desktop.floating.next_guide.click()
    wait_for(lambda: desktop.floating.stop.isVisible())
    harness.scene("STOP_STALL")
    desktop.floating.stop.click()
    wait_for(lambda: desktop.presenter._suppressed_sessions)
    harness.scene("DISCONNECT")
    wait_for(lambda: not desktop.presenter.state().sensitive_visible)
    desktop.main.demo_toggle.click()
    desktop.main.demo_panel.reset.click()
    wait_for(lambda: desktop.presenter.state().sensitive_visible and desktop.floating._task_id != old.active_task.active_task_id)
    wait_for(lambda: desktop.main.workspace.task_id == desktop.floating._task_id)
    assert not desktop.presenter._stop_requests and not desktop.presenter._suppressed_sessions
    assert not desktop.floating.stop.isVisible()
    assert desktop.floating.notification.isVisible()
    assert desktop.main.demo_panel.reset.isEnabled()
    assert harness.snapshot().backend_instance_id != old.backend_instance_id


def test_same_windows_render_production_unavailable(app):
    desktop = build_desktop("production")
    try:
        desktop.main.resize(1180, 780)
        desktop.main.show()
        desktop.floating.show()
        desktop.start()
        wait_for(lambda: desktop.presenter.state().snapshot is not None)
        wait_for(lambda: "正式后端" in desktop.main.mode_badge.text())
        settle_layout(desktop)
        assert desktop.main.demo_panel is None
        assert not desktop.main.new_task.isEnabled()
        assert not desktop.floating.verify.isEnabled()
        assert not desktop.presenter.state().snapshot.task_catalog.tasks
        desktop.main.grab().save(str(EVIDENCE / "production-disabled.png"))
    finally:
        desktop.close()
        QApplication.processEvents()


def render_matrix(width, height, expected_scale, prefix):
    app = QApplication([])
    configure(app)
    ratio = app.primaryScreen().devicePixelRatio()
    assert abs(ratio - expected_scale) < 0.02, (ratio, expected_scale)
    with Harness() as harness:
        desktop = build_desktop(port=harness.backend, controls=harness.controls, clock=harness.clock)
        harness.external_owner = True
        logical_width, logical_height = int(width / ratio) - 40, int(height / ratio) - 45
        desktop.main.resize(logical_width, logical_height)
        desktop.floating.setMaximumHeight(logical_height)
        desktop.floating.resize(380, logical_height)
        desktop.main.show()
        desktop.floating.show()
        desktop.start()
        wait_for(lambda: desktop.presenter.state().sensitive_visible and bool(desktop.main.workspace.task_id))
        settle_layout(desktop)
        quick = desktop.main.workspace.quick_actions[1]
        quick_position = quick.mapTo(desktop.main.page_scroll.viewport(), QPoint(0, quick.height()))
        report = {"physical_viewport": [width, height], "qt_scale": ratio,
            "main_logical": [desktop.main.width(), desktop.main.height()],
            "floating_logical": [desktop.floating.width(), desktop.floating.height()],
            "main_fits": desktop.main.width() <= logical_width and desktop.main.height() <= logical_height,
            "floating_fits": desktop.floating.height() <= logical_height and desktop.floating.width() <= logical_width,
            "main_visible": desktop.main.isVisible(), "floating_visible": desktop.floating.isVisible(),
            "quick_guidance_visible": quick_position.y() <= desktop.main.page_scroll.viewport().height(),
            "horizontal_overflow": desktop.main.page_scroll.horizontalScrollBar().maximum()}
        desktop.main.grab().save(str(EVIDENCE / f"{prefix}-main.png"))
        desktop.floating.grab().save(str(EVIDENCE / f"{prefix}-floating.png"))
        (EVIDENCE / f"{prefix}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        desktop.close()
        print(json.dumps(report))
        assert report["main_fits"] and report["floating_fits"] and report["quick_guidance_visible"] and report["horizontal_overflow"] == 0, report


if __name__ == "__main__":
    import sys
    render_matrix(int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), sys.argv[4])
