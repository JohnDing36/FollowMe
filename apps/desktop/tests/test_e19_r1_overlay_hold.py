"""CONTROLLED-GEOMETRY timing test for overlay flicker (no real Excel).

The box position is a fake LOCATE payload, so this verifies timing/lifecycle only;
actual screen position remains a human single-screen check.
"""
from concurrent.futures import Future
from uuid import uuid4

import pytest
from PySide6.QtTest import QTest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from followme_ui.visual_guide import VisualGuide


class FakeClient:
    def __init__(self):
        self.visible = True
        self.calls = 0

    def request(self, op, params):
        self.calls += 1
        future = Future()
        if self.visible:
            ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0
            future.set_result(dict(
                source_snapshot_id=params["snapshot_id"], observed_snapshot_id=params["snapshot_id"],
                ref={"address": "B8"},
                geometry={"visible": True, "rect": [100, 100, 200, 150],
                          "dpi": int(round(96 * ratio))}))
        else:
            future.set_result(dict(source_snapshot_id=params["snapshot_id"],
                                   observed_snapshot_id=None, ref={"address": "B8"},
                                   geometry={"visible": False}))
        return future


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def wait_visible(guide, timeout_ms=1500):
    elapsed = 0
    while not guide.overlay.isVisible() and elapsed < timeout_ms:
        QTest.qWait(50)
        elapsed += 50
    return guide.overlay.isVisible()


def test_five_read_cycles_keep_box_and_then_occlusion_or_end_hides(app):
    client = FakeClient()
    probe = {"visible": True}
    guide = VisualGuide(client, target_probe=lambda: probe["visible"])
    try:
        guide.start(str(uuid4()), "B8")
        assert wait_visible(guide)
        states = []
        for _ in range(5):
            before = guide.overlay.isVisible()
            guide.suspend()                 # read starts: no old LOCATE, frame kept briefly
            QTest.qWait(60)
            during = guide.overlay.isVisible()
            guide.resume_with(str(uuid4()), "B8")   # new evidence, same geometry
            QTest.qWait(60)
            after = guide.overlay.isVisible()
            states.append((before, during, after))
        assert all(all(cycle) for cycle in states)
        # Grace expires if a read does not finish -> hide (timeout rule).
        guide.suspend()
        QTest.qWait(3200)
        assert guide.overlay.isVisible() is False
        # Occlusion (LOCATE says not visible) -> hide/stop.
        client.visible = False
        probe["visible"] = False
        guide.resume_with(str(uuid4()), "B8")
        QTest.qWait(120)
        assert guide.overlay.isVisible() is False
        # User end -> hide.
        client.visible = True
        guide.start(str(uuid4()), "B8")
        assert wait_visible(guide)
        guide.stop()
        assert guide.overlay.isVisible() is False
    finally:
        guide.dispose()


class DelayedClient(FakeClient):
    """Resolve LOCATE after a controllable delay to test the handoff window."""

    def __init__(self, delay_ms=200):
        super().__init__()
        self.delay_ms = delay_ms

    def request(self, op, params):
        self.calls += 1
        future = Future()
        ratio = QApplication.primaryScreen().devicePixelRatio() or 1.0

        def resolve():
            if self.visible:
                future.set_result(dict(
                    source_snapshot_id=params["snapshot_id"], observed_snapshot_id=params["snapshot_id"],
                    ref={"address": "B8"},
                    geometry={"visible": True, "rect": [100, 100, 200, 150],
                              "dpi": int(round(96 * ratio))}))
            else:
                future.set_result(dict(source_snapshot_id=params["snapshot_id"],
                                       observed_snapshot_id=None, ref={"address": "B8"},
                                       geometry={"visible": False}))

        QTimer.singleShot(self.delay_ms, resolve)
        return future


def test_delayed_locate_response_does_not_hide_frame_for_five_rounds(app):
    # CONTROLLED GEOMETRY: response arrives 200ms after each evidence switch.
    client = DelayedClient(delay_ms=200)
    probe = {"visible": True}
    guide = VisualGuide(client, target_probe=lambda: probe["visible"])
    try:
        guide.start(str(uuid4()), "B8")
        assert wait_visible(guide)
        states = []
        for _ in range(5):
            states.append(guide.overlay.isVisible())      # before read
            guide.suspend()
            QTest.qWait(40)
            states.append(guide.overlay.isVisible())      # during read, no response yet
            guide.resume_with(str(uuid4()), "B8")
            QTest.qWait(100)                              # new LOCATE still in flight
            states.append(guide.overlay.isVisible())      # must not hide in the gap
            QTest.qWait(180)                              # response arrived, same geometry
            states.append(guide.overlay.isVisible())
        assert all(states)
        # Slow read 1.5s: the last frame must survive the whole read.
        guide.suspend()
        QTest.qWait(1500)
        assert guide.overlay.isVisible() is True
        guide.resume_with(str(uuid4()), "B8")
        QTest.qWait(350)
        assert guide.overlay.isVisible() is True
        # Occlusion / target not visible during the wait -> hide after response.
        client.visible = False
        probe["visible"] = False
        guide.suspend()
        guide.resume_with(str(uuid4()), "B8")
        QTest.qWait(320)
        assert guide.overlay.isVisible() is False
        # Timeout during a long read -> hide without any response.
        client.visible = True
        guide.start(str(uuid4()), "B8")
        assert wait_visible(guide)
        guide.suspend()
        QTest.qWait(3200)
        assert guide.overlay.isVisible() is False
    finally:
        guide.dispose()
