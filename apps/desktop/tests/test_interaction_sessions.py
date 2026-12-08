import pytest
from fixtures.ports import Harness
from followme_ui.application.dto import make_command, ViewRef


def send(h, kind, payload=None, task_id=None, cid=None, view=None):
    return h.backend.submit(make_command(kind, task_id or h.snapshot().active_task.active_task_id,
        payload, view, cid)).result(5)


def session(h):
    return next(s for s in h.snapshot().guidance_sessions if s.task_id == h.snapshot().active_task.active_task_id)


def stop_payload(h):
    s = session(h)
    return {"guidance_session_id": s.session_id, "observed_session_revision": s.session_revision}


def alert(h):
    return next(a for a in h.snapshot().alerts if a.task_id == h.snapshot().active_task.active_task_id)


def dismiss_payload(h):
    a = alert(h)
    return {"alert_id": a.alert_id, "issue_ref": a.issue_ref.model_dump(), "evidence_revision": a.evidence_revision,
        "notice_id": a.presentation.notice_id, "feedback": "DISMISS_CURRENT"}


def test_explicit_start_stop_keeps_task_permission_and_verification():
    with Harness() as h:
        assert session(h).state_fact.value == "IDLE"
        send(h, "REQUEST_HINT_NEXT")
        assert session(h).state_fact.value == "IDLE"
        send(h, "REQUEST_GUIDE_NEXT")
        assert alert(h).presentation.decision_fact.value == "IN_GUIDANCE"
        before = h.snapshot()
        send(h, "REQUEST_STOP_GUIDANCE", stop_payload(h))
        assert session(h).state_fact.value == "STOPPED"
        assert alert(h).presentation.decision_fact.value == "PRIMARY"
        after = h.snapshot()
        assert before.active_task == after.active_task
        assert [p.permission_fact.value for p in before.permissions] == [p.permission_fact.value for p in after.permissions]
        assert [v.status for v in before.verifications] == [v.status for v in after.verifications]
        assert all(t.backend_product_status.value == "in_progress" for t in after.task_catalog.tasks)


def test_late_stop_and_reports_cannot_affect_replacement_session():
    with Harness() as h:
        send(h, "REQUEST_GUIDE_NEXT")
        old = stop_payload(h)
        plan = h.snapshot().guidance[0]
        h.scene("STOP_DELAYED")
        send(h, "REQUEST_STOP_GUIDANCE", old)
        send(h, "REQUEST_GUIDE_NEXT")
        new_id = session(h).session_id
        h.advance(2)
        assert session(h).session_id == new_id and session(h).state_fact.value == "ACTIVE"
        assert send(h, "REQUEST_STOP_GUIDANCE", old).disposition == "REJECTED"
        assert send(h, "REPORT_STEP_ACTION", {"guidance_id": plan.guidance_id, "step_id": plan.current_step_id}).disposition == "REJECTED"


def test_stop_is_restrictive_control_after_read_permission_loss_and_progress():
    with Harness() as h:
        send(h, "REQUEST_GUIDE_NEXT")
        payload = stop_payload(h)
        snap = h.snapshot()
        view = ViewRef(backend_instance_id=snap.backend_instance_id, stream_id=snap.stream_id, revision=snap.revision)
        h.scene("EXCEL_DENIED")
        assert send(h, "REQUEST_STOP_GUIDANCE", payload, view=view).disposition == "RECEIVED"
        assert session(h).state_fact.value == "STOPPED"
        assert not h.snapshot().context


def test_ignore_survives_guidance_refresh_and_old_feedback_cannot_mute_new_evidence():
    with Harness() as h:
        old = dismiss_payload(h)
        send(h, "DISMISS_ALERT_INTENT", old)
        assert alert(h).presentation.decision_fact.value == "QUIET"
        h.advance(5)
        send(h, "REQUEST_GUIDE_CURRENT")
        send(h, "REQUEST_STOP_GUIDANCE", stop_payload(h))
        assert alert(h).presentation.decision_fact.value == "QUIET"
        h.scene("NEW_EVIDENCE")
        assert alert(h).presentation.decision_fact.value == "PRIMARY"
        assert send(h, "DISMISS_ALERT_INTENT", old).reason_code == "ALERT_CHANGED"
        assert alert(h).presentation.decision_fact.value == "PRIMARY"


def test_new_unhandled_risk_is_not_hidden_by_guidance():
    with Harness() as h:
        send(h, "REQUEST_GUIDE_NEXT")
        assert alert(h).presentation.decision_fact.value == "IN_GUIDANCE"
        h.scene("RISK_UPGRADE")
        assert alert(h).presentation.decision_fact.value == "PRIMARY"
        assert session(h).state_fact.value == "ACTIVE"
        send(h, "DISMISS_ALERT_INTENT", dismiss_payload(h))
        notice = alert(h).presentation.notice_id
        h.scene("RISK_UPGRADE")
        assert alert(h).presentation.notice_id == notice
        assert alert(h).presentation.decision_fact.value == "QUIET"


def test_recurrence_creates_new_occurrence_and_permission_refresh_does_not():
    with Harness() as h:
        old = dismiss_payload(h)
        send(h, "DISMISS_ALERT_INTENT", old)
        h.scene("RESTORE_PERMISSIONS")
        assert alert(h).presentation.decision_fact.value == "QUIET"
        h.scene("SUM_CORRECT")
        h.scene("ORIGINAL")
        assert alert(h).issue_ref.occurrence_id != old["issue_ref"]["occurrence_id"]
        assert alert(h).presentation.decision_fact.value == "PRIMARY"


def test_stalled_stop_is_not_confirmed_by_receipt_or_time():
    with Harness() as h:
        send(h, "REQUEST_GUIDE_NEXT")
        h.scene("STOP_STALL")
        r = send(h, "REQUEST_STOP_GUIDANCE", stop_payload(h), cid="one-stop")
        assert r.disposition == "RECEIVED"
        h.advance(30)
        assert session(h).state_fact.value == "STOPPING"
        assert h.backend.query_command("one-stop").result(5).status == "WAITING"


def test_changed_evidence_invalidates_prior_verification():
    with Harness() as h:
        h.scene("SUM_CORRECT")
        send(h, "REQUEST_VERIFICATION")
        h.advance(1)
        assert h.snapshot().verifications[0].status == "PASSED"
        h.scene("NEW_EVIDENCE")
        assert h.snapshot().verifications[0].status == "NOT_REQUESTED"
        assert send(h, "REQUEST_TASK_END", {"requested_outcome": "FINISHED"}).reason_code == "VERIFICATION_REQUIRED"
