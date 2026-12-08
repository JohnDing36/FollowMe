from concurrent.futures import Future
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QCoreApplication, QElapsedTimer, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_local_authority import FakeCells, fields


class FakeClient:
    def __init__(self, service):
        self.service = service

    def request(self, op, params=None):
        future = Future()
        try:
            methods = {"STATE": self.service.state, "PROPOSE": self.service.propose,
                       "CONFIRM": self.service.confirm, "READ": self.service.read,
                       "PAUSE": self.service.pause, "RESUME": self.service.resume, "REVOKE": self.service.revoke,
                       "SET_CLOUD":self.service.set_cloud,"ANALYZE":self.service.analyze,"LOCATE":self.service.locate,"CHAT":self.service.ask,
                       "UNDERSTAND":self.service.understand}
            future.set_result(methods[op](**(params or {})))
        except Exception as error:
            future.set_exception(error)
        return future

    def close(self):
        self.service.close()
        future = Future()
        future.set_result(None)
        return future

    def shutdown(self):
        pass


def wait(condition):
    timer = QElapsedTimer()
    timer.start()
    while not condition() and timer.elapsed() < 4000:
        QTest.qWait(10)
    assert condition()


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def test_task_form_never_reads_before_confirm_and_tracks_pause_and_revoke(app, tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        assert not window.buttons["read"].isEnabled()
        window._sample()
        assert not reader.calls
        window.buttons["propose"].click()
        wait(lambda: window.buttons["confirm"].isEnabled())
        window.fields["area"].setText("B2:B6")
        assert not window.buttons["confirm"].isEnabled()
        window.buttons["propose"].click()
        wait(lambda: window.buttons["confirm"].isEnabled())
        assert not reader.calls and "5格" in window.preview.toPlainText()
        window.buttons["confirm"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        assert not reader.calls
        window.buttons["read"].click()
        wait(lambda: window.table.rowCount() == 5)
        window.buttons["pause"].click()
        wait(lambda: window.buttons["resume"].isEnabled())
        assert window.table.rowCount() == 0 and not window.buttons["read"].isEnabled()
        window.buttons["resume"].click()
        wait(lambda: window.buttons["read"].isEnabled())
        window.buttons["revoke"].click()
        wait(lambda: not window._busy)
        assert not window.buttons["read"].isEnabled() and not window.buttons["resume"].isEnabled()
        assert "未授予" in window.status.text()
    finally:
        window.close()
        wait(lambda: window._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("width,height", [(1536, 760), (1228, 650), (1024, 550), (800, 600), (640, 480)])
def test_small_window_keeps_permission_controls_visible_during_scroll(app, tmp_path, width, height):
    reader = FakeCells()
    service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.resize(width, height)
    window.show()
    try:
        wait(lambda: not window._busy)
        QTest.qWait(40)
        assert window.size().width() == width
        assert window.size().height() == height
        assert window.content_scroll.horizontalScrollBar().maximum() == 0
        for position in (0, window.content_scroll.verticalScrollBar().maximum()):
            window.content_scroll.verticalScrollBar().setValue(position)
            QTest.qWait(20)
            for key in ("pause", "resume", "revoke"):
                button = window.buttons[key]
                bounds = QRect(button.mapTo(window, QPoint(0, 0)), button.size())
                assert window.rect().contains(bounds), (key, bounds, window.rect())
                assert button.visibleRegion().contains(button.rect())
                assert window.childAt(button.mapTo(window, button.rect().center())) is button
        # Use a pointer event on the visible control, rather than QPushButton.click().
        QTest.mouseClick(window.buttons["pause"], Qt.MouseButton.LeftButton)
        wait(lambda: window._state["state"] == "PAUSED" and not window._busy)
        QTest.mouseClick(window.buttons["resume"], Qt.MouseButton.LeftButton)
        wait(lambda: window._state["state"] == "ACTIVE" and not window._busy)
        QTest.mouseClick(window.buttons["revoke"], Qt.MouseButton.LeftButton)
        wait(lambda: window._state["state"] == "REVOKED" and not window._busy)
        assert not reader.calls
        assert not window.buttons["read"].isEnabled()
        assert not window.buttons["resume"].isEnabled()
    finally:
        window.close()
        wait(lambda: window._closed)


class DeferredClient(FakeClient):
    def __init__(self, service):
        super().__init__(service)
        self.defer = False
        self.pending = []

    def request(self, op, params=None):
        if not self.defer:
            return super().request(op, params)
        future = Future()
        self.pending.append((op, params, future))
        return future

    def complete_next(self):
        op, params, future = self.pending.pop(0)
        try:
            future.set_result(super().request(op, params).result())
        except Exception as error:
            future.set_exception(error)


@pytest.mark.parametrize("stop, terminal", [("pause", "PAUSED"), ("revoke", "REVOKED")])
def test_busy_read_accepts_one_queued_stop_and_discards_intervening_display(app, tmp_path, stop, terminal):
    reader = FakeCells()
    service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    client = DeferredClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        client.defer = True
        window.buttons["read"].click()
        assert window.buttons[stop].isEnabled()
        window.buttons[stop].click()
        assert [item[0] for item in client.pending] == ["READ", stop.upper()]
        assert "尚未确认" in window.status.text()
        assert not window.buttons["resume"].isEnabled()
        assert not window.buttons["pause"].isEnabled() and not window.buttons["revoke"].isEnabled()
        client.complete_next()
        wait(lambda: "显示已丢弃" in window.status.text())
        assert len(reader.calls) == 4 and service.state()["state"] == "ACTIVE"
        assert window._busy and window.table.rowCount() == 0
        client.complete_next()
        wait(lambda: not window._busy)
        assert window._state["state"] == terminal and not window._state["excel_allowed"]
        assert window.table.rowCount() == 0
    finally:
        window.close()
        wait(lambda: window._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_cleanup_failure_displays_revoked_authority_separately(app, tmp_path, monkeypatch):
    reader = FakeCells()
    service = LocalTaskService(reader)
    draft = service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    def fail():
        raise OSError("injected close failure")
    monkeypatch.setattr(reader, "close", fail)
    window = TaskSetupWindow(FakeClient(service), tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.buttons["revoke"].click()
        wait(lambda: not window._busy)
        assert window._state["state"] == "REVOKED" and not window._state["excel_allowed"]
        assert "未授予" in window.status.text() and "释放未确认" in window.status.text()
        assert not window.buttons["read"].isEnabled()
    finally:
        monkeypatch.setattr(reader, "close", lambda: None)
        window.close()
        wait(lambda: window._closed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_failed_read_diagnostic_survives_queued_pause_ack(app, tmp_path):
    reader=FakeCells()
    service=LocalTaskService(reader)
    draft=service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    client=DeferredClient(service)
    window=TaskSetupWindow(client,tmp_path)
    window.show()
    try:
        wait(lambda:not window._busy)
        reader.fail="B4"
        client.defer=True
        window.buttons["read"].click()
        window.buttons["pause"].click()
        client.complete_next()
        wait(lambda:window._last_read_error is not None)
        client.complete_next()
        wait(lambda:not window._busy)
        assert window._state["state"]=="PAUSED"
        assert "本次读取失败" in window.status.text() and "injected" in window.status.text()
    finally:
        window.close()
        wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_stop_future_failure_refreshes_authority_without_claiming_revoked(app,tmp_path):
    service=LocalTaskService(FakeCells())
    draft=service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    client=DeferredClient(service)
    window=TaskSetupWindow(client,tmp_path)
    window.show()
    try:
        wait(lambda:not window._busy)
        client.defer=True
        window.buttons["read"].click()
        window.buttons["revoke"].click()
        client.complete_next()
        wait(lambda:"显示已丢弃" in window.status.text())
        _,_,future=client.pending.pop(0)
        future.set_exception(ValueError("停止失败，未确认"))
        wait(lambda:bool(client.pending))
        assert client.pending[0][0]=="STATE"
        assert window._state=={} and not window.buttons["read"].isEnabled()
        client.complete_next()
        wait(lambda:not window._busy)
        assert window._state["state"]=="ACTIVE" and window._state["excel_allowed"]
        assert "停止失败" in window.status.text() and "读取已撤销" not in window.status.text()
    finally:
        window.close()
        wait(lambda:window._closed)
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("failure", ["future", "synchronous", "shutdown"])
def test_close_failure_stays_visible_and_never_retries_native_cleanup(app, tmp_path, failure):
    service = LocalTaskService(FakeCells())
    class FailingCloseClient(FakeClient):
        close_calls = 0
        def close(self):
            self.close_calls += 1
            if failure == "synchronous":
                raise RuntimeError("injected close submission failure")
            future = Future()
            if failure == "future":
                future.set_exception(RuntimeError("injected cleanup not confirmed"))
            else:
                future.set_result(None)
            return future
        def shutdown(self):
            if failure == "shutdown":
                raise RuntimeError("injected shutdown failure")
    client = FailingCloseClient(service)
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    try:
        wait(lambda: not window._busy)
        window.close()
        wait(lambda: window._close_error is not None)
        assert window.isVisible() and not window._closed and window._closing
        assert "CLEANUP_UNCONFIRMED" in window.status.text()
        assert window.table.rowCount() == 0
        assert all(not button.isEnabled() for button in window.buttons.values())
        window.close()  # Acknowledges window exit, not physical cleanup success.
        assert client.close_calls == 1 and not window._closed
        assert window._close_error == "CLEANUP_UNCONFIRMED"
    finally:
        service.close()
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
