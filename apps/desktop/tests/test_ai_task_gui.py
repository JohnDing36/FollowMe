import pytest
from PySide6.QtCore import QCoreApplication,QEvent,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication
from followme_ui.local_setup import TaskSetupWindow
from test_local_setup_gui import FakeClient,DeferredClient,wait
from test_model_analysis import service_with_model


@pytest.fixture(scope="module")
def app():
    application=QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def test_cloud_opt_in_hint_and_guidance_have_distinct_behaviors(app,tmp_path,monkeypatch):
    monkeypatch.setattr(QGuiApplication,"applicationState",lambda:Qt.ApplicationState.ApplicationActive)
    service,fixture=service_with_model(tmp_path)
    window=TaskSetupWindow(FakeClient(service),tmp_path)
    window.show()
    try:
        wait(lambda:not window._busy)
        window.buttons["read"].click(); wait(lambda:not window._busy)
        assert window.table.rowCount()==4 and not window.buttons["analyze"].isEnabled()
        assert not fixture.calls and not window.buttons["grant_cloud"].isEnabled()
        window.cloud_consent.setChecked(True)
        assert not service.state()["cloud_allowed"]  # Checkbox alone is not authority.
        window.buttons["grant_cloud"].click(); wait(lambda:not window._busy)
        assert service.state()["cloud_allowed"] and window.table.rowCount()==0
        window.buttons["read"].click(); wait(lambda:window.buttons["analyze"].isEnabled())
        window.buttons["analyze"].click(); wait(lambda:window._advice is not None)
        assert len(fixture.calls)==1 and "离线测试" in window.ai_panel.toPlainText()
        window.buttons["hint"].click()
        assert "测试提示" in window.ai_panel.toPlainText() and not window.guide.active
        window.buttons["next_step"].click()
        assert "测试建议" in window.ai_panel.toPlainText()
        assert window.guide.active and window.guide._address=="B5" and not window.guide.overlay.isVisible()
        assert len(fixture.calls)==1
        window.buttons["revoke_cloud"].click(); wait(lambda:not window._busy)
        assert not window.guide.active and window._advice is None and not service.state()["cloud_allowed"]
    finally:
        window.close(); wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_queued_cloud_revocation_discards_pending_analysis(app,tmp_path):
    service,fixture=service_with_model(tmp_path)
    service.set_cloud(True)
    client=DeferredClient(service)
    window=TaskSetupWindow(client,tmp_path)
    window.show()
    try:
        wait(lambda:not window._busy)
        window.buttons["read"].click(); wait(lambda:not window._busy)
        client.defer=True
        window.buttons["analyze"].click()
        assert window._observation_history._baseline is not None
        window.buttons["revoke_cloud"].click()
        assert window._observation_history._baseline is None and window.changes_panel.toPlainText()==""
        assert [c[0] for c in client.pending]==["ANALYZE","SET_CLOUD"]
        assert "无法撤回" in window.status.text()
        client.complete_next()
        wait(lambda:"分析结果已丢弃" in window.status.text())
        assert window._observation_history._baseline is None and window.changes_panel.toPlainText()==""
        assert window._advice is None
        client.complete_next(); wait(lambda:not window._busy)
        assert not service.state()["cloud_allowed"] and window._advice is None
        assert len(fixture.calls)==1 and window.table.rowCount()==0
    finally:
        window.close(); wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_edited_goal_cannot_analyze_old_confirmed_task_under_new_form(app,tmp_path):
    service,fixture=service_with_model(tmp_path)
    service.set_cloud(True)
    window=TaskSetupWindow(FakeClient(service),tmp_path)
    window.show()
    try:
        wait(lambda:not window._busy)
        window.buttons["read"].click(); wait(lambda:not window._busy)
        assert window.buttons["analyze"].isEnabled()
        window.fields["goal"].setText("新目标尚未确认")
        assert window._form_dirty
        for key in ("analyze","read","guide","grant_cloud"):
            assert not window.buttons[key].isEnabled()
        assert not fixture.calls and window.buttons["revoke_cloud"].isEnabled()
    finally:
        window.close(); wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
