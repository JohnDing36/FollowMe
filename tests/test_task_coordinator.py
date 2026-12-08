from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event, get_ident
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from followme.contracts import (
    CellData, ExcelSnapshot, PermissionContext, ReadRequest, ScopeConfirmation,
    ScopeProposal, ScopeRevision, TaskSpec, cloud_payload,
)
from followme.excel_mapper import ExcelMapper
from followme.task_coordinator import TaskCoordinator, DispatchUpdatePending
from test_contracts import cell, context


REVIEWS = {}
COORDINATORS = {}


def confirmation(revision):
    return COORDINATORS[revision.task_id].create_confirmation(revision.task_id, revision.id,
        review_id=REVIEWS[(revision.task_id, revision.proposal_id)].id,
        confirmed_by="synthetic user", result_location_confirmed=True)


def reviewed(coordinator, task_id, cells, candidates=()):
    proposal = ScopeProposal(task_id=task_id, cells=cells,
        initial_read_cells=cells[:200], result_candidates=candidates)
    coordinator.register_proposal(task_id, proposal)
    REVIEWS[(task_id, proposal.id)] = coordinator.mark_proposal_reviewed(
        task_id, proposal.id, reviewed_by="synthetic user")
    return proposal


def system(cells=None, *, active=True, cloud=False):
    cells = cells or (cell(),)
    coordinator = TaskCoordinator()
    task = TaskSpec(instruction="Synthetic coordinator test")
    COORDINATORS[task.id] = coordinator
    initial = coordinator.register_task(task)
    proposal = reviewed(coordinator, task.id, cells, (cell("C1"),))
    revision = ScopeRevision(task_id=task.id, proposal_id=proposal.id,
        cells=cells, result_location=cell("Z1"), result_location_source="user_direct")
    coordinator.register_revision(task.id, revision)
    if active:
        coordinator.activate_revision(task.id, revision.id, confirmation(revision),
            expected_previous_revision_id=None)
    coordinator.set_permissions(task.id, expected_version=1, excel_interface=True,
        excel_read_cells=cells, cloud_transfer=cloud)
    return coordinator, task.id, proposal, revision, initial


def issue(coordinator, task_id, cells=None):
    return coordinator.issue_request(task_id, phase="task_monitoring", cells=cells or (cell(),))


def read(ref, stop):
    assert not stop.is_set()
    data = context()
    data["address"] = ref.address
    return ref.workbook, ref.sheet, data


def test_f1_inconsistent_task_cannot_pass_public_gate():
    co, tid, _, _, _ = system()
    task, _, _ = co.current_state(tid)
    bad = task.model_copy(update={"confirmation": task.confirmation.model_copy(
        update={"revision_fingerprint": "0" * 64})})
    with pytest.raises(ValidationError):
        bad.require_monitoring()
    q = issue(co, tid)
    callback = Mock()
    with pytest.raises(ValidationError):
        ExcelMapper.start_monitoring(q.model_copy(update={"task": bad}), callback, coordinator=co)
    callback.assert_not_called()


def test_f2_wrong_task_proposal_and_unknown_proposal_rejected():
    co, tid, _, _, _ = system()
    other = TaskSpec(instruction="other")
    proposal = ScopeProposal(task_id=other.id, cells=(cell(),))
    with pytest.raises(ValueError, match="another task"):
        co.register_proposal(tid, proposal)
    revision = ScopeRevision(task_id=tid, proposal_id=proposal.id, cells=(cell(),))
    with pytest.raises(ValueError, match="unregistered"):
        co.register_revision(tid, revision)


def test_f2_exact_proposal_must_be_reviewed_not_just_registered():
    co, tid, _, _, _ = system()
    p = ScopeProposal(task_id=tid, cells=(cell("B1"),))
    co.register_proposal(tid, p)
    r = ScopeRevision(task_id=tid, proposal_id=p.id, cells=p.cells)
    with pytest.raises(ValueError, match="reviewed"):
        co.register_revision(tid, r)
    co.mark_proposal_reviewed(tid, p.id, reviewed_by="user")
    co.register_revision(tid, r)
    with pytest.raises(ValueError, match="reused"):
        co.register_proposal(tid, ScopeProposal(id=p.id, task_id=tid, cells=(cell("D1"),)))


def test_f2_expansion_requires_new_reviewed_proposal_and_new_confirmation():
    co, tid, p, parent, _ = system()
    expanded = ScopeRevision(task_id=tid, proposal_id=p.id,
        previous_revision_id=parent.id, cells=(cell(), cell("B1")),
        result_location=cell("Z1"), result_location_source="user_direct")
    with pytest.raises(ValidationError, match="exceeds"):
        co.register_revision(tid, expanded)
    new_p = reviewed(co, tid, expanded.cells)
    revised = ScopeRevision(**{**expanded.model_dump(), "proposal_id": new_p.id})
    co.register_revision(tid, revised)
    with pytest.raises(ValidationError):
        co.activate_revision(tid, revised.id, confirmation(parent), expected_previous_revision_id=parent.id)
    co.activate_revision(tid, revised.id, confirmation(revised), expected_previous_revision_id=parent.id)


def test_f3_direct_position_outside_candidates_and_read_scope_is_confirmable_not_writable():
    co, tid, p, r, _ = system()
    assert r.result_location not in p.result_candidates and r.result_location not in r.cells
    q = issue(co, tid)
    with pytest.raises(ValueError, match="read-only"):
        q.permissions.require_write()
    with pytest.raises(ValueError):
        issue(co, tid, (r.result_location,))


def test_f3_ai_position_requires_candidate_membership_and_explicit_confirmation():
    co, tid, p, parent, _ = system()
    r = ScopeRevision(task_id=tid, proposal_id=p.id, previous_revision_id=parent.id,
        cells=p.cells, result_location=cell("Z1"), result_location_source="ai_candidate")
    with pytest.raises(ValidationError, match="candidates"):
        co.register_revision(tid, r)
    r = ScopeRevision(**{**r.model_dump(), "result_location": cell("C1")})
    co.register_revision(tid, r)
    unconfirmed = ScopeConfirmation(task_id=tid, revision_id=r.id,
        revision_fingerprint=r.fingerprint(), confirmed_by="user", review_id=REVIEWS[(tid,p.id)].id)
    with pytest.raises(ValidationError, match="explicitly confirmed"):
        co.activate_revision(tid, r.id, unconfirmed, expected_previous_revision_id=parent.id)
    co.activate_revision(tid, r.id, confirmation(r), expected_previous_revision_id=parent.id)


def test_f4_multiple_proposals_share_atomic_initial_budget_and_overlap_is_deduplicated():
    cells = tuple(cell(f"A{i}") for i in range(1, 302))
    co, tid, _, _, _ = system(cells, active=False)
    first = reviewed(co, tid, cells[:200])
    overlap = reviewed(co, tid, cells[100:200])
    extra = reviewed(co, tid, cells[200:])
    co.issue_request(tid, phase="scope_proposal", proposal_id=first.id, cells=first.cells)
    co.issue_request(tid, phase="scope_proposal", proposal_id=overlap.id, cells=overlap.cells)
    assert co.budget_usage(tid) == 200
    with pytest.raises(ValueError, match="budget exceeded"):
        co.issue_request(tid, phase="scope_proposal", proposal_id=extra.id, cells=extra.cells)
    assert co.budget_usage(tid) == 200


def test_f4_concurrent_reservations_never_exceed_200():
    cells = tuple(cell(f"A{i}") for i in range(1, 401))
    co, tid, _, _, _ = system(cells, active=False)
    proposals = [reviewed(co, tid, cells[i:i+100]) for i in range(0, 400, 100)]
    barrier = Barrier(4)
    def reserve(p):
        barrier.wait(timeout=5)
        try:
            co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=p.cells)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(reserve, proposals))
    assert sum(results) == 2
    assert co.budget_usage(tid) == 200


def test_f4_extension_requires_explicit_separate_grant_and_does_not_reset_initial():
    cells = tuple(cell(f"A{i}") for i in range(1, 202))
    co, tid, p, _, _ = system(cells, active=False)
    co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=cells[:200])
    extra = reviewed(co, tid, (cells[-1],))
    with pytest.raises(ValidationError):
        co.authorize_exploration_extension(tid, authorized_by="", authorization_reference="",
            authorized_cells=extra.cells)
    budget = co.authorize_exploration_extension(tid, authorized_by="user",
        authorization_reference="explicit synthetic approval 1", authorized_cells=extra.cells, limit=1)
    co.issue_request(tid, phase="scope_proposal", proposal_id=extra.id,
        cells=extra.cells, budget_id=budget.id)
    assert co.budget_usage(tid) == 200 and co.budget_usage(tid, budget.id) == 1
    with pytest.raises(ValueError):
        co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=(cell(),), budget_id=budget.id)


def test_final_monitoring_scope_can_exceed_200_and_multicell_never_calls_reader():
    cells = tuple(cell(f"A{i}") for i in range(1, 202))
    co, tid, _, _, _ = system(cells)
    q = issue(co, tid, cells)
    callback = Mock()
    snapshot = co.execute_read(q, callback)
    callback.assert_not_called()
    assert snapshot.completeness == "unsupported"


@pytest.mark.parametrize("revoke", [False, True])
def test_f5_permission_update_or_revocation_invalidates_old_request_before_reader(revoke):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    co.set_permissions(tid, expected_version=q.permission_version,
        excel_interface=not revoke, excel_read_cells=() if revoke else q.cells)
    callback = Mock()
    with pytest.raises(ValueError):
        co.execute_read(q, callback)
    callback.assert_not_called()
    assert co.stop_event(q).is_set()
    if not revoke:
        fresh = issue(co, tid)
        assert fresh.permission_version > q.permission_version
        co.execute_read(fresh, read)


def test_f5_revision_activation_cancels_old_requests_even_if_same_cells():
    co, tid, p, parent, _ = system()
    q = issue(co, tid)
    r = ScopeRevision(task_id=tid, proposal_id=p.id, previous_revision_id=parent.id,
        cells=p.cells, result_location=cell("D1"), result_location_source="user_direct")
    co.register_revision(tid, r)
    co.activate_revision(tid, r.id, confirmation(r), expected_previous_revision_id=parent.id)
    callback = Mock()
    with pytest.raises(ValueError):
        co.execute_read(q, callback)
    callback.assert_not_called()
    assert issue(co, tid).task_revision_version == q.task_revision_version + 1


def test_f5_revoke_notifies_running_monitor_thread():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    ready = Event()
    stopped = Event()
    def monitor():
        event = ExcelMapper.start_monitoring(q, lambda request, stop: stop, coordinator=co)
        ready.set()
        assert event.wait(timeout=5)
        stopped.set()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(monitor)
        assert ready.wait(timeout=5)
        co.set_permissions(tid, expected_version=q.permission_version)
        assert stopped.wait(timeout=5)
        future.result(timeout=5)


def test_f5_guard_runs_callback_on_caller_thread_and_prevents_replay():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    owner = get_ident()
    def callback(ref, stop):
        assert get_ident() == owner
        return ref.workbook, ref.sheet, context()
    co.execute_read(q, callback)
    with pytest.raises(ValueError, match="one-shot"):
        co.execute_read(q, callback)


def test_f5_inflight_read_completes_before_revocation_and_queued_read_is_cancelled():
    co, tid, _, _, _ = system()
    q, queued = issue(co, tid), issue(co, tid)
    entered, release = Event(), Event()
    order = []
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        order.append("read")
        # An already executing external call may return after cancellation.
        # Its late data must be discarded, not registered as evidence.
        return ref.workbook, ref.sheet, context()
    def revoke():
        co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
    with ThreadPoolExecutor(max_workers=2) as executor:
        reading = executor.submit(co.execute_read, q, callback)
        assert entered.wait(timeout=5)
        revoking = executor.submit(revoke)
        try:
            with pytest.raises(DispatchUpdatePending) as pending:
                revoking.result(timeout=5)
            assert pending.value.update.status == "waiting"
            assert co.stop_event(q).is_set()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            reading.result(timeout=5)
        pending.value.update.wait(timeout=5)
        order.append("revoked")
    assert order == ["read", "revoked"]
    never = Mock()
    with pytest.raises(ValueError):
        co.execute_read(queued, never)
    never.assert_not_called()


def test_f6_concurrent_siblings_only_one_can_activate_history_is_retained():
    co, tid, p, parent, _ = system()
    revisions = [ScopeRevision(task_id=tid, proposal_id=p.id, previous_revision_id=parent.id,
        cells=p.cells, result_location=cell(address), result_location_source="user_direct")
        for address in ("D1", "E1")]
    for r in revisions:
        co.register_revision(tid, r)
    barrier = Barrier(2)
    def activate(r):
        barrier.wait(timeout=5)
        try:
            co.activate_revision(tid, r.id, confirmation(r), expected_previous_revision_id=parent.id)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(activate, revisions))
    assert sum(results) == 1
    assert co.current_state(tid)[0].revision.id == revisions[results.index(True)].id
    # Parent still exists: a historical child can be registered, but not activated over new head.
    r = ScopeRevision(task_id=tid, proposal_id=p.id, previous_revision_id=parent.id, cells=p.cells)
    co.register_revision(tid, r)


def test_f7_plain_complete_dto_is_not_controlled_or_trusted_excel_evidence():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    snapshot = ExcelMapper.snapshot(q, workbook="TestBook", sheet="Sheet1", context=context())
    assert snapshot.has_full_task_coverage
    assert co.assess_evidence(snapshot).origin == "external_dto"
    assert not co.assess_evidence(snapshot).trusted_excel_source
    assert co.assess_evidence(ExcelSnapshot.model_validate_json(snapshot.model_dump_json())).origin == "external_dto"


def test_f7_receipt_only_from_guarded_capture_and_tampering_loses_receipt():
    co, tid, _, _, _ = system()
    snapshot = co.execute_read(issue(co, tid), read, simulation=True)
    assert co.assess_evidence(snapshot).origin == "controlled_simulation"
    assert not co.assess_evidence(snapshot).trusted_excel_source
    data = snapshot.cells[0].model_dump()
    data.update(value=9, value2_raw=9)
    forged = ExcelSnapshot(**{**snapshot.model_dump(), "cells": (CellData(**data),)})
    assert co.assess_evidence(forged).origin == "external_dto"
    assert not co.assess_evidence(forged).trusted_excel_source
    with pytest.raises(ValueError, match="controlled capture"):
        co._evidence._record(snapshot, "controlled_simulation", object())


def test_f8_snapshot_has_coverage_property_no_alert_input_or_source_claim():
    co, tid, _, _, _ = system()
    snapshot = co.execute_read(issue(co, tid), read)
    assert snapshot.has_full_task_coverage
    assert co.assess_evidence(snapshot).origin == "controlled_unverified"
    for extra in ({"formal_error_alert": True}, {"source": "excel"}, {"trusted_excel_source": True}):
        with pytest.raises(ValidationError):
            ExcelSnapshot(**{**snapshot.model_dump(), **extra})
    assert "formal_error_alert" not in ExcelSnapshot.model_json_schema()["properties"]


def test_cloud_export_requires_current_authority_and_independent_cloud_grant():
    co, tid, _, _, _ = system(cloud=True)
    q = issue(co, tid)
    snapshot = co.execute_read(q, read)
    assert ExcelSnapshot.model_validate_json(cloud_payload(snapshot, q.permissions, coordinator=co)) == snapshot
    co.set_permissions(tid, expected_version=q.permission_version, excel_interface=True, excel_read_cells=q.cells)
    with pytest.raises(ValueError):
        cloud_payload(snapshot, q.permissions, coordinator=co)
    fresh = issue(co, tid)
    new_snapshot = co.execute_read(fresh, read)
    with pytest.raises(ValueError, match="independent"):
        cloud_payload(new_snapshot, fresh.permissions, coordinator=co)


def test_external_requests_cannot_enter_authority_even_with_copied_versions():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    forged = ReadRequest(**{k: v for k, v in q.model_dump().items() if k != "id"})
    callback = Mock()
    with pytest.raises(ValueError, match="unknown"):
        co.execute_read(forged, callback)
    callback.assert_not_called()


@pytest.mark.parametrize("field,value", [
    ("task_id", "00000000-0000-0000-0000-000000000001"),
    ("revision_id", "00000000-0000-0000-0000-000000000002"),
    ("revision_fingerprint", "f" * 64),
    ("result_location_confirmed", False),
])
def test_f1_public_gate_revalidates_every_confirmation_link(field, value):
    co, tid, _, _, _ = system()
    task = co.current_state(tid)[0]
    data = task.confirmation.model_dump()
    data[field] = value
    altered = ScopeConfirmation(**data)
    with pytest.raises(ValidationError):
        task.model_copy(update={"confirmation": altered}).require_monitoring()


def test_f5_reentrant_revocation_discards_read_result_and_cannot_issue_receipt():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    def callback(ref, stop):
        co.set_permissions(tid, expected_version=q.permission_version)
        assert stop.is_set()
        data = context()
        return ref.workbook, ref.sheet, data
    with pytest.raises(ValueError, match="cancelled"):
        co.execute_read(q, callback)
    assert co.stop_event(q).is_set()


def test_f5_permission_cas_does_not_allow_stale_grant_to_overwrite_revocation():
    co, tid, _, _, _ = system()
    _, _, permission = co.current_state(tid)
    co.set_permissions(tid, expected_version=permission.version)
    with pytest.raises(ValueError, match="compare-and-swap"):
        co.set_permissions(tid, expected_version=permission.version,
            excel_interface=True, excel_read_cells=(cell(),))


def test_f4_cancelled_reservation_is_not_refunded_or_reset_by_permission_update():
    cells = tuple(cell(f"A{i}") for i in range(1, 202))
    co, tid, p, _, _ = system(cells, active=False)
    q = co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=cells[:200])
    co.set_permissions(tid, expected_version=q.permission_version,
        excel_interface=True, excel_read_cells=cells)
    extra = reviewed(co, tid, (cells[-1],))
    with pytest.raises(ValueError, match="budget exceeded"):
        co.issue_request(tid, phase="scope_proposal", proposal_id=extra.id, cells=extra.cells)
    assert co.budget_usage(tid) == 200


def test_failed_or_outside_capture_does_not_get_a_controlled_receipt_or_retry():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    def outside(ref, stop):
        return "OtherBook", ref.sheet, context()
    with pytest.raises(ValidationError):
        co.execute_read(q, outside)
    with pytest.raises(ValueError, match="one-shot"):
        co.execute_read(q, read)
