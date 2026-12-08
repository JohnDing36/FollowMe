"""The floating view must share the real task window's authority and lifecycle."""
from concurrent.futures import Future
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_local_authority import FakeCells, fields
from test_local_setup_gui import FakeClient, DeferredClient, wait
from test_model_analysis import service_with_model


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def create(tmp_path, *, approved=False, deferred=False):
    reader = FakeCells()
    service = LocalTaskService(reader)
    if approved:
        draft = service.propose(**fields(tmp_path))
        service.confirm(draft["draft"]["token"])
    client = (DeferredClient if deferred else FakeClient)(service)
    owner = TaskSetupWindow(client, tmp_path)
    owner.show()
    wait(lambda: not owner._busy)
    owner.show_floating()
    return owner, owner._floating, service, reader, client


def finish(owner):
    panel = owner._floating
    owner.close()
    wait(lambda: owner._closed)
    assert panel.disposed
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_initial_view_never_reads_or_claims_screen_model_or_interface(app, tmp_path):
    owner, panel, service, reader, _ = create(tmp_path)
    try:
        assert panel.isVisible() and not reader.calls
        assert panel.screen_label.text() == "画面：未采集"
        assert "接口许可：未授予" in panel.permission_label.text()
        assert "模型：未配置" in panel.permission_label.text()
        assert all(not panel.buttons[k].isEnabled() for k in ("read", "guide", "pause", "resume", "revoke", "hint", "next_step", "analyze"))
        panel.close()  # Hiding a view must not change task state.
        assert not panel.isVisible() and service.state()["state"] == "NO_TASK"
        owner.show_floating()
        assert owner._floating is panel and panel.isVisible() and not reader.calls
    finally:
        finish(owner)


def test_pointer_read_pause_resume_revoke_share_one_service_and_no_automatic_reads(app, tmp_path):
    owner, panel, service, reader, _ = create(tmp_path, approved=True)
    try:
        assert not reader.calls and "接口许可：已授予" in panel.permission_label.text()
        QTest.mouseClick(panel.buttons["read"], Qt.MouseButton.LeftButton)
        wait(lambda: owner.table.rowCount() == 4 and not owner._busy)
        assert len(reader.calls) == 4 and service.state()["collection"] == 1
        assert panel.buttons["guide"].isEnabled()
        panel.buttons["hide_guide"].click()
        assert "视觉指引已停止" in panel.status_label.text()
        assert not panel.buttons["hint"].isEnabled() and not panel.buttons["analyze"].isEnabled()
        QTest.mouseClick(panel.buttons["pause"], Qt.MouseButton.LeftButton)
        wait(lambda: service.state()["state"] == "PAUSED" and not owner._busy)
        assert owner.table.rowCount() == 0 and owner._observation_history._baseline is None
        assert "接口许可：未授予" in panel.permission_label.text()
        assert not panel.buttons["read"].isEnabled() and panel.buttons["resume"].isEnabled()
        QTest.mouseClick(panel.buttons["resume"], Qt.MouseButton.LeftButton)
        wait(lambda: service.state()["state"] == "ACTIVE" and not owner._busy)
        assert len(reader.calls) == 4 and owner.table.rowCount() == 0
        QTest.mouseClick(panel.buttons["revoke"], Qt.MouseButton.LeftButton)
        wait(lambda: service.state()["state"] == "REVOKED" and not owner._busy)
        assert not panel.buttons["read"].isEnabled() and not panel.buttons["resume"].isEnabled()
        assert not panel.buttons["revoke"].isEnabled()
        assert not owner.buttons["read"].isEnabled() and len(reader.calls) == 4
        # Recheck the actual owner control even if this view's button is made stale.
        panel.buttons["read"].setEnabled(True)
        panel.buttons["read"].click()
        assert len(reader.calls) == 4 and service.state()["state"] == "REVOKED"
    finally:
        finish(owner)


def test_pending_read_stop_does_not_publish_late_data_in_either_view(app, tmp_path):
    owner, panel, service, reader, client = create(tmp_path, approved=True, deferred=True)
    try:
        client.defer = True
        panel.buttons["read"].click()
        assert panel.buttons["pause"].isEnabled() and panel.buttons["revoke"].isEnabled()
        panel.buttons["revoke"].click()
        assert [item[0] for item in client.pending] == ["READ", "REVOKE"]
        assert "尚未确认" in panel.status_label.text()
        assert not panel.buttons["revoke"].isEnabled()
        client.complete_next()
        wait(lambda: "显示已丢弃" in panel.status_label.text())
        assert owner.table.rowCount() == 0 and owner._advice is None
        client.complete_next()
        wait(lambda: not owner._busy)
        assert service.state()["state"] == "REVOKED" and len(reader.calls) == 4
        assert "接口许可：未授予" in panel.permission_label.text()
    finally:
        finish(owner)


@pytest.mark.parametrize("operation,stop", [("READ", "PAUSE"), ("READ", "REVOKE"), ("ANALYZE", "PAUSE"), ("ANALYZE", "REVOKE")])
def test_nonpermission_stop_keeps_pending_ack_visible_before_and_after_result(app, tmp_path, operation, stop):
    if operation == "ANALYZE":
        service, fixture = service_with_model(tmp_path)
        service.set_cloud(True)
    else:
        service = LocalTaskService(FakeCells())
        draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    client = DeferredClient(service)
    owner = TaskSetupWindow(client, tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        if operation == "ANALYZE":
            panel.buttons["read"].click(); wait(lambda:not owner._busy)
        client.defer = True
        panel.buttons["read" if operation == "READ" else "analyze"].click()
        panel.buttons[stop.lower()].click()
        assert [entry[0] for entry in client.pending] == [operation, stop]
        for phase in ("before_work_result", "after_work_result"):
            if phase == "after_work_result":
                client.complete_next()
                expected = "读取显示已丢弃" if operation == "READ" else "分析结果已丢弃"
                wait(lambda: expected in owner.status.text())
            panel.buttons["hide_guide"].click()
            # Defense-in-depth: inject a delayed presentation signal. Ordinary
            # _call already stops the guide and fences old LOCATE generations.
            for message in ("本次视觉显示已到期；读取许可未因此改变。", "视觉指引已停止：模拟迟到定位失败"):
                owner.guide.message.emit(message)
            assert "尚未确认" in owner.status.text() and "尚未确认" in panel.status_label.text()
            assert "读取许可未改变" not in panel.status_label.text()
            assert "接口许可：变更待确认" in panel.permission_label.text()
            assert owner.table.rowCount() == 0 and not panel.advice_label.text()
        client.complete_next(); wait(lambda:not owner._busy)
        assert service.state()["state"] == ("PAUSED" if stop == "PAUSE" else "REVOKED")
        assert "接口许可：未授予" in panel.permission_label.text()
        assert not panel.buttons["read"].isEnabled()
    finally:
        finish(owner)


def test_active_overlay_stop_hides_overlay_and_updates_both_views(app, tmp_path):
    from test_visual_guide import payload
    reader = FakeCells(); service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    class LocatorFixture(FakeClient):
        def request(self, op, params=None):
            if op == "LOCATE":
                self.locate = Future()
                return self.locate
            return super().request(op, params)
    client = LocatorFixture(service)
    owner = TaskSetupWindow(client, tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        panel.buttons["guide"].click(); owner.guide.timer.stop()
        assert owner.guide.active
        client.locate.set_result(payload(owner.guide._source))
        wait(lambda:owner.guide.overlay.isVisible())
        panel.buttons["hide_guide"].click()
        assert not owner.guide.active and not owner.guide.overlay.isVisible()
        assert "已停止" in owner.status.text() and "已停止" in panel.status_label.text()
    finally:
        finish(owner)


@pytest.mark.parametrize("change", [{"cloud_allowed":False}, {"state":"PAUSED"}, {"state":None},
                                   {"permission_version":99999}, {"task_revision":99999}])
def test_advice_controls_and_handlers_require_current_authorized_context(app, tmp_path, change):
    service, fixture = service_with_model(tmp_path); service.set_cloud(True)
    owner = TaskSetupWindow(FakeClient(service), tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        panel.buttons["analyze"].click(); wait(lambda:not owner._busy)
        assert panel.buttons["hint"].isEnabled()
        before = owner.ai_panel.toPlainText()
        owner._state.update(change); owner._refresh_buttons()
        assert not owner.buttons["hint"].isEnabled() and not panel.buttons["next_step"].isEnabled()
        assert not panel.buttons["analyze"].isEnabled()
        assert not panel.advice_label.text()
        owner._show_hint(); owner._next_advice(); owner._analyze()
        assert owner.ai_panel.toPlainText() == before and owner._advice_step == -1
        assert len(fixture.calls) == 1
    finally:
        finish(owner)


def test_state_refresh_discards_old_advice_after_out_of_band_cloud_revocation(app, tmp_path):
    service, fixture = service_with_model(tmp_path); service.set_cloud(True)
    owner = TaskSetupWindow(FakeClient(service), tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        panel.buttons["analyze"].click(); wait(lambda:not owner._busy)
        assert owner._advice is not None
        service.set_cloud(False)
        owner._call("STATE"); wait(lambda:not owner._busy)
        assert owner._advice is None and not owner.ai_panel.toPlainText()
        assert owner.table.rowCount() == 0 and not panel.buttons["analyze"].isEnabled()
        assert not panel.advice_label.text() and not panel.buttons["hint"].isEnabled()
        assert len(fixture.calls) == 1
    finally:
        finish(owner)


def test_new_operation_stops_guide_and_ignores_old_locate_failure(app, tmp_path):
    reader = FakeCells(); service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path)); service.confirm(draft["draft"]["token"])
    class LateLocatorClient(DeferredClient):
        def request(self, op, params=None):
            if op == "LOCATE":
                self.locate = Future(); return self.locate
            return super().request(op, params)
    client = LateLocatorClient(service)
    owner = TaskSetupWindow(client, tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        panel.buttons["guide"].click()
        assert owner.guide.active and owner.guide.timer.isActive()
        generation = owner.guide._generation
        client.defer = True
        panel.buttons["read"].click(); panel.buttons["revoke"].click()
        assert not owner.guide.active and not owner.guide.timer.isActive()
        assert owner.guide._generation != generation
        status = owner.status.text()
        client.locate.set_exception(ValueError("old LOCATE failure"))
        QTest.qWait(20)
        assert owner.status.text() == status and "尚未确认" in panel.status_label.text()
        client.complete_next(); wait(lambda:"显示已丢弃" in owner.status.text())
        client.complete_next(); wait(lambda:not owner._busy)
        assert service.state()["state"] == "REVOKED"
    finally:
        finish(owner)


def test_analyze_needs_current_observation_but_does_not_need_previous_advice(app, tmp_path):
    from PySide6.QtWidgets import QTableWidgetItem
    service, fixture = service_with_model(tmp_path); service.set_cloud(True)
    owner = TaskSetupWindow(FakeClient(service), tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        assert owner._advice is None and panel.buttons["analyze"].isEnabled()
        owner.table.setItem(0, 4, QTableWidgetItem("stale-id")); owner._refresh_buttons()
        assert not panel.buttons["analyze"].isEnabled()
        owner._analyze(); assert not fixture.calls
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        assert panel.buttons["analyze"].isEnabled()
        panel.buttons["analyze"].click(); wait(lambda:not owner._busy)
        assert len(fixture.calls) == 1
    finally:
        finish(owner)


def test_state_version_refresh_clears_observation_and_requires_fresh_read(app, tmp_path):
    service, fixture = service_with_model(tmp_path); service.set_cloud(True)
    owner = TaskSetupWindow(FakeClient(service), tmp_path); owner.show(); wait(lambda:not owner._busy)
    owner.show_floating(); panel = owner._floating
    try:
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        assert panel.buttons["analyze"].isEnabled()
        old = owner._state["permission_version"]
        service.set_cloud(True)
        owner._call("STATE"); wait(lambda:not owner._busy)
        assert owner._state["permission_version"] != old
        assert owner.table.rowCount() == 0 and owner._observation_context is None
        assert not panel.buttons["analyze"].isEnabled()
        owner._analyze(); assert not fixture.calls
        panel.buttons["read"].click(); wait(lambda:not owner._busy)
        panel.buttons["analyze"].click(); wait(lambda:not owner._busy)
        assert len(fixture.calls) == 1
    finally:
        finish(owner)


def test_minimized_floating_revoke_failure_keeps_navigation_without_retry(app, tmp_path, monkeypatch):
    owner, panel, service, reader, _ = create(tmp_path, approved=True)
    calls = []
    def fail_close():
        calls.append("close"); raise OSError("injected release uncertainty")
    monkeypatch.setattr(reader, "close", fail_close)
    try:
        owner.showMinimized(); QTest.qWait(20)
        panel.buttons["pause"].click(); wait(lambda:not owner._busy)
        assert service.state()["state"] == "PAUSED" and panel.isVisible()
        panel.buttons["revoke"].click(); wait(lambda:not owner._busy)
        assert service.state()["reader_cleanup"] == "UNCONFIRMED"
        assert not panel.buttons["revoke"].isEnabled() and calls == ["close"]
        assert "释放未确认" in panel.status_label.text()
        assert panel.open_main.isEnabled()
        panel.open_main.click()
        assert not owner.isMinimized() and calls == ["close"] and not reader.calls
    finally:
        finish(owner)


def test_unknown_state_and_read_failure_do_not_claim_interface_health(app, tmp_path):
    owner, panel, _, reader, client = create(tmp_path, approved=True, deferred=True)
    try:
        reader.fail = "B4"
        panel.buttons["read"].click()
        wait(lambda: not owner._busy)
        assert owner.table.rowCount() == 0 and "恢复方法" in panel.status_label.text()
        client.defer = True
        owner._state = {}
        owner._call("STATE")
        assert "接口许可：未知" in panel.permission_label.text()
        assert not panel.buttons["read"].isEnabled()
        client.complete_next()
        wait(lambda: not owner._busy)
    finally:
        finish(owner)


def test_close_failure_remains_visible_and_final_exit_disposes_floating(app, tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    class CloseFailure(FakeClient):
        close_calls = 0
        def close(self):
            self.close_calls += 1
            result = Future()
            result.set_exception(RuntimeError("owned close unconfirmed"))
            return result
    owner = TaskSetupWindow(CloseFailure(service), tmp_path)
    owner.show()
    wait(lambda: not owner._busy)
    owner.show_floating()
    panel = owner._floating
    owner.close()
    wait(lambda: owner._close_error is not None)
    assert panel.isVisible() and "CLEANUP_UNCONFIRMED" in panel.status_label.text()
    assert all(not b.isEnabled() for b in panel.buttons.values())
    assert "接口许可：未知" in panel.permission_label.text()
    assert panel.open_main.isEnabled()  # Navigation exposes the failure; no task action.
    panel.open_main.click()
    assert owner._closing and owner._close_error and owner.client.close_calls == 1
    assert all(not b.isEnabled() for b in panel.buttons.values())
    owner.close()
    assert panel.disposed and not panel.isVisible()
    service.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("width,height", [(320, 420), (360, 480), (360, 580)])
def test_safety_controls_remain_visible_and_text_is_plain(app, tmp_path, width, height):
    owner, panel, _, reader, _ = create(tmp_path, approved=True)
    try:
        panel.resize(width, height)
        owner._state["active"]["goal"] = "<img src='https://invalid.test/image'>" + "练习" * 100
        owner._refresh_buttons()
        QTest.qWait(30)
        assert panel.task_label.textFormat() == Qt.TextFormat.PlainText
        assert panel.screen_label.textFormat() == Qt.TextFormat.PlainText
        assert panel.permission_label.textFormat() == Qt.TextFormat.PlainText
        assert panel.status_label.textFormat() == Qt.TextFormat.PlainText
        assert panel.width() == width and panel.height() == height
        for key in ("pause", "resume", "revoke"):
            button = panel.buttons[key]
            assert panel.rect().contains(QRect(button.mapTo(panel, QPoint(0, 0)), button.size()))
            assert panel.childAt(button.mapTo(panel, button.rect().center())) is button
        before = len(reader.calls)
        owner.showMinimized()
        QTest.qWait(30)
        assert panel.isVisible()
        panel.open_main.click()
        assert not owner.isMinimized() and len(reader.calls) == before
        panel.resize(width, 260)
        QTest.qWait(20)
        assert panel.height() >= 420
    finally:
        finish(owner)


def test_ai_actions_require_existing_analysis_and_keep_offline_fixture_label(app, tmp_path):
    service, model_fixture = service_with_model(tmp_path)
    owner = TaskSetupWindow(FakeClient(service), tmp_path)
    owner.show()
    wait(lambda: not owner._busy)
    owner.show_floating()
    panel = owner._floating
    try:
        assert not panel.buttons["hint"].isEnabled() and not model_fixture.calls
        owner.cloud_consent.setChecked(True)
        owner.buttons["grant_cloud"].click(); wait(lambda: not owner._busy)
        panel.buttons["read"].click(); wait(lambda: not owner._busy)
        panel.buttons["analyze"].click(); wait(lambda: not owner._busy)
        assert len(model_fixture.calls) == 1 and "离线测试" in panel.permission_label.text()
        assert "离线测试" in panel.advice_label.text() and panel.advice_label.isVisible()
        panel.buttons["hint"].click()
        assert "测试提示" in owner.ai_panel.toPlainText() and not owner.guide.active
        assert "测试提示" in panel.advice_label.text()
        panel.buttons["next_step"].click()
        assert "测试建议" in panel.advice_label.text()
        assert "离线测试" in panel.advice_label.text()
        owner.buttons["revoke_cloud"].click(); wait(lambda: not owner._busy)
        assert not panel.buttons["hint"].isEnabled() and not panel.buttons["next_step"].isEnabled()
        assert not panel.advice_label.text() and not panel.advice_label.isVisible()
        assert len(model_fixture.calls) == 1
    finally:
        finish(owner)
