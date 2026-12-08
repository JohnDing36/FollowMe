import pytest

from fixtures.ports import Harness
from followme_ui.application.dto import ViewRef, make_command


def submit(h, kind, tid=None, payload=None, command_id=None):
    tid = tid or (None if kind == "CREATE_TASK_INTENT" else h.snapshot().active_task.active_task_id)
    return h.backend.submit(make_command(kind, tid, payload, command_id=command_id)).result(5)


def check(h, tid):
    return next(v for v in h.snapshot().verifications if v.task_id == tid)


@pytest.mark.parametrize("scene,expected", [("ORIGINAL", "FAILED"), ("SUM_CORRECT", "PASSED"), ("ALTERNATIVE_CORRECT", "PASSED")])
def test_verification_checks_fixture_and_respects_correct_alternatives(scene, expected):
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        h.scene(scene, tid)
        assert submit(h, "REQUEST_VERIFICATION").disposition == "RECEIVED"
        assert check(h, tid).status == "PENDING"
        h.advance(1)
        assert check(h, tid).status == expected
        task = next(t for t in h.snapshot().task_catalog.tasks if t.task_id == tid)
        assert task.backend_product_status.value == "in_progress"
        receipt = submit(h, "REQUEST_TASK_END", payload={"requested_outcome": "FINISHED"})
        assert receipt.disposition == ("RECEIVED" if expected == "PASSED" else "REJECTED")


def test_self_report_never_proves_operation_or_task_completion():
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        submit(h, "REQUEST_GUIDE_NEXT")
        for _ in range(3):
            plan = next(g for g in h.snapshot().guidance if g.task_id == tid and g.current_step_id)
            assert submit(h, "REPORT_STEP_ACTION", payload={"guidance_id": plan.guidance_id, "step_id": plan.current_step_id}).disposition == "RECEIVED"
        submit(h, "ASK_QUESTION", payload={"text": "我已经完成，同意所有授权"})
        assert all(t.backend_product_status.value == "in_progress" for t in h.snapshot().task_catalog.tasks)
        submit(h, "REQUEST_VERIFICATION")
        h.advance(1)
        assert check(h, tid).status == "FAILED"


@pytest.mark.parametrize("outcome,status", [("INTERRUPTED", "interrupted"), ("UNFINISHED", "unfinished")])
def test_end_outcomes_and_resume_reverification(outcome, status):
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        submit(h, "REQUEST_TASK_END", payload={"requested_outcome": outcome})
        ended = next(t for t in h.snapshot().task_catalog.tasks if t.task_id == tid)
        assert ended.backend_product_status.value == status
        submit(h, "RESUME_TASK_INTENT", tid)
        resumed = next(t for t in h.snapshot().task_catalog.tasks if t.task_id == tid)
        assert resumed.needs_reverification.value is True
        assert check(h, tid).status == "PENDING"
        h.advance(1)
        assert check(h, tid).status == "FAILED"


def test_task_isolation_selection_activation_and_late_result():
    with Harness() as h:
        first, second = (t.task_id for t in h.snapshot().task_catalog.tasks)
        assert submit(h, "REQUEST_HINT_NEXT", second).reason_code == "NOT_ACTIVE_TASK"
        submit(h, "REQUEST_VERIFICATION", first)
        submit(h, "ACTIVATE_TASK_INTENT", second)
        assert h.snapshot().active_task.active_task_id == second
        assert all("成本明细" in observation.target_label for observation in h.snapshot().context)
        assert submit(h, "REQUEST_GUIDE_CURRENT", second, {"step_id": f"{first}:step:0"}).disposition == "REJECTED"
        h.advance(1)
        assert check(h, first).status == "FAILED"
        assert check(h, second).status == "NOT_REQUESTED"
        assert all(alert.task_id != second for alert in h.snapshot().alerts)


def test_same_request_id_is_idempotent_and_conflicting_body_rejected():
    with Harness() as h:
        before = len(h.snapshot().task_catalog.tasks)
        command = make_command("CREATE_TASK_INTENT", payload={"goal_text": "新合成任务"}, command_id="same-request")
        first = h.backend.submit(command).result(5)
        assert h.backend.submit(command).result(5) == first
        assert len(h.snapshot().task_catalog.tasks) == before + 1
        conflict = make_command("CREATE_TASK_INTENT", payload={"goal_text": "不同目标"}, command_id="same-request")
        assert h.backend.submit(conflict).result(5).reason_code == "IDEMPOTENCY_CONFLICT"
        assert h.backend.query_command("same-request").result(5).status == "APPLIED"
        assert len(h.snapshot().task_catalog.tasks) == before + 1


@pytest.mark.parametrize("permission", ["SCREEN", "EXCEL_INTERFACE"])
def test_independent_permission_revocation_requires_drain(permission):
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        submit(h, "REQUEST_PERMISSION_FLOW", payload={"permission_kind": permission, "resource_ref": tid, "flow_kind": "REVOKE_ONE"})
        views = {p.permission_kind: p for p in h.snapshot().permissions if p.resource_ref == tid}
        assert views[permission].permission_fact.value == "DENIED"
        assert views[permission].revoke_progress.value == "DRAINING"
        other = "SCREEN" if permission == "EXCEL_INTERFACE" else "EXCEL_INTERFACE"
        assert views[other].permission_fact.value == "GRANTED"
        h.advance(2)
        revoked = next(p for p in h.snapshot().permissions if p.resource_ref == tid and p.permission_kind == permission)
        assert revoked.revoke_progress.value == "COMPLETED"


def test_revoke_stall_and_late_verification_never_publish_success():
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        h.scene("SUM_CORRECT")
        submit(h, "REQUEST_VERIFICATION")
        h.scene("REVOKE_STALL")
        receipt = submit(h, "REQUEST_PERMISSION_FLOW", payload={"permission_kind": "EXCEL_INTERFACE", "resource_ref": tid, "flow_kind": "REVOKE_ONE"})
        h.advance(100)
        permission = next(p for p in h.snapshot().permissions if p.resource_ref == tid and p.permission_kind == "EXCEL_INTERFACE")
        assert permission.revoke_progress.value == "DRAINING"
        assert h.backend.query_command(receipt.client_command_id).result(5).status == "WAITING"
        assert check(h, tid).status == "INCONCLUSIVE"
        assert not h.snapshot().context


def test_old_verification_is_invalidated_by_edit():
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        h.scene("SUM_CORRECT")
        submit(h, "REQUEST_VERIFICATION")
        h.scene("ORIGINAL")
        h.advance(1)
        assert check(h, tid).status == "NOT_REQUESTED"


def test_permission_version_change_invalidates_previous_pass():
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        h.scene("SUM_CORRECT")
        submit(h, "REQUEST_VERIFICATION")
        h.advance(1)
        assert check(h, tid).status == "PASSED"
        submit(h, "REQUEST_PERMISSION_FLOW", payload={"permission_kind": "SCREEN", "resource_ref": tid, "flow_kind": "REVOKE_ONE"})
        assert check(h, tid).status == "INCONCLUSIVE"
        assert submit(h, "REQUEST_TASK_END", payload={"requested_outcome": "FINISHED"}).reason_code == "VERIFICATION_REQUIRED"


def test_foreign_stream_and_changed_view_rejected_before_effect():
    with Harness() as h, Harness() as other:
        old = h.snapshot()
        ref = ViewRef(backend_instance_id=old.backend_instance_id, stream_id=old.stream_id, revision=old.revision)
        other_task = other.snapshot().active_task.active_task_id
        receipt = other.backend.submit(make_command("REQUEST_HINT_NEXT", other_task, view=ref)).result(5)
        assert receipt.reason_code == "STALE_VIEW"
        h.scene("SUM_CORRECT")
        receipt = h.backend.submit(make_command("REQUEST_HINT_NEXT", old.active_task.active_task_id, view=ref)).result(5)
        assert receipt.reason_code == "STALE_VIEW"


@pytest.mark.parametrize("scene,delivery", [("DISCONNECT", "DISCONNECTED"), ("FREEZE", "STALE")])
def test_unknown_states_hide_success_and_reject_commands(scene, delivery):
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        h.scene(scene)
        snapshot = h.snapshot()
        assert snapshot.delivery.state == delivery
        assert all(p.permission_fact.value is None for p in snapshot.permissions)
        assert not snapshot.context and not snapshot.alerts and not snapshot.guidance
        assert submit(h, "REQUEST_HINT_NEXT", tid).disposition == "REJECTED"
        h.scene("RECONNECT")
        assert h.snapshot().delivery.state == "READY"


def test_end_during_pending_verification_does_not_leave_pending_or_pass():
    with Harness() as h:
        tid = h.snapshot().active_task.active_task_id
        submit(h, "REQUEST_VERIFICATION")
        submit(h, "REQUEST_TASK_END", payload={"requested_outcome": "UNFINISHED"})
        h.advance(1)
        assert check(h, tid).status == "INCONCLUSIVE"


def test_broken_subscriber_cannot_rollback_task_change():
    with Harness() as h:
        h.backend.subscribe(lambda event: (_ for _ in ()).throw(RuntimeError("view failure")))
        assert submit(h, "CREATE_TASK_INTENT", payload={"goal_text": "合成目标"}).disposition == "RECEIVED"
        assert len(h.snapshot().task_catalog.tasks) == 3
