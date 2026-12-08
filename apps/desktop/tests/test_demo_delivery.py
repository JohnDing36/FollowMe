from fixtures.ports import Harness
from followme_ui.application.dto import make_command, ViewRef
from followme_ui.demo_controls.instance import DemoInstanceGuard


def test_demo_process_guard_conflict_and_release(tmp_path):
    first = DemoInstanceGuard(tmp_path / "demo.lock")
    second = DemoInstanceGuard(tmp_path / "demo.lock")
    assert first.acquire()
    try:
        assert not second.acquire()
    finally:
        first.release()
    assert second.acquire()
    second.release()


def test_reset_retires_old_tasks_jobs_feedback_permissions_and_commands():
    with Harness() as h:
        old = h.snapshot()
        tid = old.active_task.active_task_id
        view = ViewRef(backend_instance_id=old.backend_instance_id, stream_id=old.stream_id, revision=old.revision)
        h.backend.submit(make_command("REQUEST_VERIFICATION", tid)).result(5)
        h.scene("NEW_EVIDENCE")
        h.scene("EXCEL_DENIED")
        h.scene("STOP_STALL")
        h.scene("DISCONNECT")
        h.scene("RESET_DEMO")
        fresh = h.snapshot()
        assert fresh.backend_instance_id != old.backend_instance_id and fresh.stream_id != old.stream_id
        assert fresh.active_task.active_task_id != tid
        assert len(fresh.task_catalog.tasks) == 2
        assert fresh.delivery.state == "READY"
        assert fresh.guidance_sessions[0].state_fact.value == "IDLE"
        assert fresh.verifications[0].status == "NOT_REQUESTED"
        assert fresh.alerts[0].presentation.decision_fact.value == "PRIMARY"
        assert "100" in fresh.alerts[0].impact_text
        assert fresh.pending_commands == ()
        assert all(p.permission_fact.value == "GRANTED" for p in fresh.permissions if p.permission_kind in ("SCREEN", "EXCEL_INTERFACE"))
        stale = make_command("REQUEST_GUIDE_NEXT", tid, view=view)
        assert h.backend.submit(stale).result(5).disposition == "REJECTED"
        h.advance(30)
        assert h.snapshot().verifications[0].status == "NOT_REQUESTED"
