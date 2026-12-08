"""Controlled regression for late FOREGROUND callbacks (foreground-gate identity).

A DeferredForegroundClient holds each FOREGROUND future so a late (true) result can be
released on demand. After the wait is cancelled (end guidance) or superseded by a new
guidance, the stale callback must NOT resume the wait, start guidance, or reopen the
overlay. Both the initial foreground check and the wait-poll carry a request identity.
"""
from concurrent.futures import Future

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from followme_local.service import LocalTaskService
from followme_ui.local_setup import TaskSetupWindow
from test_e19_follow_along import E19Client, finish, wait
from test_e19_r1_guidance_rebind import prepare
from test_e19_r1_total_omission_alert import Grid


class DeferredForegroundClient(E19Client):
    def __init__(self, service, workbook):
        super().__init__(service, workbook)
        self.foreground_futures = []

    def request(self, op, params=None):
        if op == "FOREGROUND":
            future = Future()
            self.foreground_futures.append(future)
            return future
        return super().request(op, params)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    application.setQuitOnLastWindowClosed(False)
    return application


def make_window(tmp_path):
    service = LocalTaskService(Grid(), evidence_root=tmp_path)
    client = DeferredForegroundClient(service, tmp_path / "sales.xlsx")
    window = TaskSetupWindow(client, tmp_path)
    window.show()
    wait(lambda: not window._busy)
    return window, client


def prepare_noncell(window):
    prepare(window)
    window._advice["steps"] = [dict(text="在功能区打开插入选项卡", target_kind="ribbon",
                                    target_name="插入", done_when="插入选项卡可见")]
    assert window._can_use_advice() is True
    assert window._can_guide() is True


def pump(ms=200):
    QTest.qWait(ms)


def test_late_initial_foreground_after_end_does_not_start(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        window._start_guidance()
        assert len(client.foreground_futures) == 1
        held = client.foreground_futures[-1]
        assert held.done() is False
        assert window._await_foreground is False  # initial foreground check in flight
        # User ends guidance before the foreground check returns.
        window._end_guidance()
        # The late true result arrives now: must be ignored.
        held.set_result({"foreground": True})
        pump()
        assert window._await_foreground is False
        assert window._guidance.active is False
        assert window.guide.overlay.isVisible() is False
        assert window._foreground_wait_timer.isActive() is False
    finally:
        finish(window)


def test_late_poll_after_end_does_not_resume(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        window._start_guidance()
        held_initial = client.foreground_futures[-1]
        # Initial check returns False -> enter wait (awaiting foreground).
        held_initial.set_result({"foreground": False})
        pump(150)
        assert window._await_foreground is True
        # Hold a wait-poll in flight (control polls manually, no background timer race).
        window._foreground_wait_timer.stop()
        window._foreground_wait_tick()
        held_poll = client.foreground_futures[-1]
        assert held_poll.done() is False
        # User ends guidance while the poll is in flight.
        window._end_guidance()
        # The late poll result (true) must not resume/start/reopen.
        held_poll.set_result({"foreground": True})
        pump()
        assert window._await_foreground is False
        assert window._guidance.active is False
        assert window.guide.overlay.isVisible() is False
    finally:
        finish(window)


def test_old_foreground_callback_does_not_affect_next_guidance(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        # Isolate the foreground-identity flow from real localization (this fixture does
        # not perform a real begin_intent, so a real locate would error and withdraw guidance).
        window._locate_ui_target = lambda *a, **k: None
        # Guidance A: hold its foreground check, then cancel it.
        window._start_guidance()
        held_a = client.foreground_futures[-1]
        window._end_guidance()
        # Guidance B (new): hold its own foreground check.
        window._start_guidance()
        held_b = client.foreground_futures[-1]
        assert held_b is not held_a
        # Release the OLD callback (A) as true -> must not start guidance B early.
        held_a.set_result({"foreground": True})
        pump()
        assert window._guidance.active is False
        # B's own callback -> starts guidance normally.
        held_b.set_result({"foreground": True})
        pump()
        assert window._guidance.active is True
    finally:
        finish(window)

def test_late_stale_exception_does_not_overwrite_new_status(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        window._locate_ui_target = lambda *a, **k: None
        # Guidance A: hold its foreground check, then cancel it (its identity expires).
        window._start_guidance()
        held_a = client.foreground_futures[-1]
        window._end_guidance()
        # Guidance B (new) starts a fresh foreground query.
        window._start_guidance()
        held_b = client.foreground_futures[-1]
        status_b = window.status.text()
        # The OLD query's exception arrives late -> discarded before any state change.
        held_a.set_exception(RuntimeError("late foreground failure"))
        pump()
        assert window.status.text() == status_b      # new round's status not overwritten
        assert window._guidance.active is False       # stale callback did not start guidance
        # B's own check still resolves normally.
        held_b.set_result({"foreground": True})
        pump()
        assert window._guidance.active is True
    finally:
        finish(window)


def test_old_result_while_new_poll_inflight_keeps_inflight(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        window._locate_ui_target = lambda *a, **k: None
        # Guidance A: hold its foreground check, then cancel it.
        window._start_guidance()
        held_a = client.foreground_futures[-1]
        window._end_guidance()
        # Guidance B enters the wait state, with a poll held in flight.
        window._start_guidance()
        held_b = client.foreground_futures[-1]
        held_b.set_result({"foreground": False})
        pump(150)
        assert window._await_foreground is True
        window._foreground_wait_timer.stop()
        window._foreground_wait_tick()
        held_poll = client.foreground_futures[-1]
        assert window._foreground_probe_inflight is True
        status_b = window.status.text()
        # OLD A result arrives late (success) while B's poll is inflight.
        held_a.set_result({"foreground": True})
        pump()
        assert window._foreground_probe_inflight is True   # stale must NOT clear new inflight
        assert window._await_foreground is True
        assert window._guidance.active is False
        assert window.status.text() == status_b             # new round's status not overwritten
        # B's poll completes -> resumes and starts guidance.
        held_poll.set_result({"foreground": True})
        pump()
        assert window._guidance.active is True
    finally:
        finish(window)

def test_two_clicks_share_one_pending_foreground_check(app, tmp_path):
    window, client = make_window(tmp_path)
    try:
        prepare_noncell(window)
        window._start_guidance()
        window._start_guidance()
        assert len(client.foreground_futures) == 1
        window._end_guidance()
        client.foreground_futures[0].set_result({"foreground": True})
        pump()
        assert not window._guidance.active
    finally:
        finish(window)
