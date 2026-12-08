from concurrent.futures import Future
from uuid import uuid4
import pytest
from PySide6.QtCore import QRect, Qt, QCoreApplication, QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from followme_ui.visual_guide import CellOverlay, VisualGuide, logical_target
from test_local_setup_gui import wait


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


@pytest.mark.parametrize("ratio", [1, 1.25, 1.5, 2])
def test_pixel_to_logical_mapping(ratio):
    result = logical_target(dict(visible=True, rect=[int(100*ratio),int(200*ratio),int(200*ratio),int(230*ratio)], dpi=int(96*ratio)), QRect(0,0,1920,1080), ratio)
    assert abs(result.x()-100) <= 1 and abs(result.y()-200) <= 1
    assert abs(result.width()-100) <= 1 and abs(result.height()-30) <= 1


@pytest.mark.parametrize("geometry,screen,ratio", [
    (dict(visible=True,rect=[1,2,200,30],dpi=96),QRect(0,0,1920,1080),1.25),
    (dict(visible=True,rect=[1,2,200,30],dpi=96),QRect(-1920,0,1920,1080),1),
    (dict(visible=True,rect=[1,2,2000,30],dpi=96),QRect(0,0,1920,1080),1),
    (dict(visible=True,rect=[True,2,200,30],dpi=96),QRect(0,0,1920,1080),1),
    (dict(visible=True,rect=[1,2,2,3],dpi=96),QRect(0,0,1920,1080),1),
])
def test_uncertain_geometry_is_refused(geometry, screen, ratio):
    with pytest.raises(ValueError):
        logical_target(geometry, screen, ratio)


def test_overlay_is_output_only_and_does_not_request_focus(app):
    overlay = CellOverlay()
    try:
        assert overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
        assert overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
        assert overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        overlay.present(QRect(250,300,150,30), "B5 · 请操作此处", QGuiApplication.primaryScreen().geometry())
        assert overlay.isVisible()
    finally:
        overlay.close()
        overlay.deleteLater()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


class Deferred:
    def __init__(self):
        self.calls = []
    def request(self, op, params):
        future = Future()
        self.calls.append((op,params,future))
        return future


def payload(source):
    ratio = QGuiApplication.primaryScreen().devicePixelRatio()
    return dict(source_snapshot_id=source, observed_snapshot_id=str(uuid4()), ref={"address":"B5"},
                geometry=dict(visible=True,rect=[250,375,500,400],dpi=round(96*ratio),hwnd=1))


def test_expiry_and_generation_fence_never_reshow_old_location(app, monkeypatch):
    clock=[0.0]
    client=Deferred()
    guide=VisualGuide(client, clock=lambda:clock[0])
    shown=[]
    monkeypatch.setattr(QGuiApplication,"applicationState",lambda:Qt.ApplicationState.ApplicationInactive)
    monkeypatch.setattr(guide.overlay,"present",lambda *args:shown.append(args))
    source=str(uuid4())
    try:
        guide.start(source,"B5")
        guide.timer.stop()
        assert client.calls[0][0:2] == ("LOCATE",{"snapshot_id":source})
        client.calls[0][2].set_result(payload(source))
        wait(lambda:len(shown)==1)
        clock[0]=0.7
        guide._tick()
        assert not guide.overlay.isVisible()
        guide.stop()
        client.calls[1][2].set_result(payload(source))
        QCoreApplication.processEvents()
        assert len(shown)==1
        guide.start(source,"B5")
        guide.timer.stop()
        clock[0]=1.4
        client.calls[-1][2].set_result(payload(source))
        QCoreApplication.processEvents()
        assert len(shown)==1  # Reply older than 600ms is never painted.
    finally:
        guide.dispose()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_locator_error_invalidates_display_and_stops_polling(app, monkeypatch):
    monkeypatch.setattr(QGuiApplication,"applicationState",lambda:Qt.ApplicationState.ApplicationInactive)
    client=Deferred()
    guide=VisualGuide(client)
    errors=[]
    invalidated=[]
    guide.message.connect(errors.append)
    guide.invalidated.connect(lambda:invalidated.append(True))
    try:
        guide.start(str(uuid4()),"B5")
        guide.timer.stop()
        client.calls[0][2].set_exception(ValueError("内容已变化"))
        wait(lambda:bool(invalidated))
        assert not guide.active and not guide.overlay.isVisible()
        assert "内容已变化" in errors[-1]
    finally:
        guide.dispose()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_native_visibility_overrides_stale_qt_state_without_showing_background(app, monkeypatch):
    monkeypatch.setattr(QGuiApplication,"applicationState",lambda:Qt.ApplicationState.ApplicationActive)
    client=Deferred()
    guide=VisualGuide(client)
    shown=[]
    monkeypatch.setattr(guide.overlay,"present",lambda *args:shown.append(args))
    source=str(uuid4())
    try:
        guide.start(source,"B5")
        guide.timer.stop()
        data=payload(source)
        data["geometry"]={"visible":False}
        client.calls[0][2].set_result(data)
        wait(lambda:not guide._inflight)
        assert not shown and guide.active
        guide._last_sent=-1000
        guide._tick()
        client.calls[1][2].set_result(payload(source))
        wait(lambda:bool(shown))
        assert guide.active  # Native foreground can recover despite stale Qt Active.
    finally:
        guide.dispose()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
