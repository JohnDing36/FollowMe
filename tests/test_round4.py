"""Fourth-review regressions. All readers are synthetic, never COM."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4
from unittest.mock import Mock
from datetime import timedelta

import pytest
from pydantic import ValidationError

from followme.contracts import ScopeProposal, ScopeRevision, ScopeConfirmation
from followme.excel_mapper import ExcelMapper
from followme.task_coordinator import DispatchUpdatePending
from test_contracts import cell, context
from test_task_coordinator import system, reviewed, issue, read, confirmation, REVIEWS


@pytest.mark.parametrize("reviewed_first", [False, True])
def test_active_proposal_without_confirmation_cannot_read(reviewed_first):
    co, tid, _, _, _ = system()
    permission = co.current_state(tid)[2]
    co.set_permissions(tid, expected_version=permission.version,
        excel_interface=True, excel_read_cells=(cell(), cell("B1")))
    p = ScopeProposal(task_id=tid, cells=(cell("B1"),), initial_read_cells=(cell("B1"),))
    co.register_proposal(tid, p)
    if reviewed_first:
        co.mark_proposal_reviewed(tid, p.id, reviewed_by="user")
    callback = Mock()
    with pytest.raises(ValueError, match="confirmed scope"):
        q = co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=p.cells)
        co.execute_read(q, callback)
    callback.assert_not_called()


def test_confirmed_active_proposal_reads_only_approved_subset_all_channels():
    co, tid, _, parent, _ = system()
    p = reviewed(co, tid, (cell("B1"), cell("B2")))
    r = ScopeRevision(task_id=tid, proposal_id=p.id, previous_revision_id=parent.id,
        cells=(cell("B1"),), result_location=cell("Z1"), result_location_source="user_direct")
    co.register_revision(tid, r)
    co.activate_revision(tid, r.id, confirmation(r), expected_previous_revision_id=parent.id)
    permission = co.current_state(tid)[2]
    co.set_permissions(tid, expected_version=permission.version, excel_interface=True, excel_read_cells=p.cells)
    for phase in ("scope_proposal", "task_monitoring"):
        args = {"proposal_id": p.id} if phase == "scope_proposal" else {}
        q = co.issue_request(tid, phase=phase, cells=r.cells, **args)
        assert co.execute_read(q, read).cells[0].ref == cell("B1")
        with pytest.raises(ValueError):
            co.issue_request(tid, phase=phase, cells=(cell("B2"),), **args)
    q = co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, cells=r.cells)
    co.set_permissions(tid, expected_version=q.permission_version)
    never = Mock()
    with pytest.raises(ValueError):
        co.execute_read(q, never)
    never.assert_not_called()


def test_copied_or_forged_request_cannot_open_an_alternative_channel():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    forged = q.model_copy(update={"id": uuid4(), "phase": "scope_proposal"})
    never = Mock()
    with pytest.raises(ValueError):
        co.execute_read(forged, never)
    with pytest.raises(ValueError):
        ExcelMapper.start_monitoring(forged, never, coordinator=co)
    never.assert_not_called()
    assert co.execute_read(q, read).cells


def test_duplicate_200_cell_authorization_is_one_ledger_even_when_copied():
    cells = tuple(cell(f"A{i}") for i in range(1, 401))
    co, tid, _, _, _ = system(cells, active=False)
    params = dict(authorized_by="user", authorization_reference="approval-1",
        authorized_cells=cells, limit=200)
    first = co.authorize_exploration_extension(tid, **params)
    copied = first.model_dump(mode="json")
    second = co.authorize_exploration_extension(tid, **dict(params))
    assert str(second.id) == copied["id"]
    p = reviewed(co, tid, cells[:200])
    for ref in p.cells:
        request = co.issue_request(tid, phase="scope_proposal", proposal_id=p.id,
            budget_id=first.id, cells=(ref,))
        assert co.execute_read(request, read).cells[0].ref == ref
    third = co.authorize_exploration_extension(tid, **params)
    assert third.id == first.id and co.budget_usage(tid, third.id) == 200
    extra = reviewed(co, tid, cells[200:])
    with pytest.raises(ValueError, match="budget exceeded"):
        co.issue_request(tid, phase="scope_proposal", proposal_id=extra.id, budget_id=second.id, cells=extra.cells)


@pytest.mark.parametrize("change", [dict(limit=201), dict(authorized_by="someone else"),
                                   dict(authorized_cells=(cell("A2"),))])
def test_same_authorization_identity_rejects_parameter_conflicts(change):
    co, tid, _, _, _ = system(active=False)
    params = dict(authorized_by="user", authorization_reference="approval-1",
        authorized_cells=(cell(),), limit=200)
    co.authorize_exploration_extension(tid, **params)
    with pytest.raises(ValueError, match="conflicts"):
        co.authorize_exploration_extension(tid, **{**params, **change})


def test_concurrent_duplicate_registration_and_reservations_share_limit():
    cells = tuple(cell(f"A{i}") for i in range(1, 401))
    co, tid, _, _, _ = system(cells, active=False)
    proposals = [reviewed(co, tid, cells[i:i+100]) for i in range(0, 400, 100)]
    barrier = Barrier(4)
    def reserve(p):
        barrier.wait(timeout=5)
        b = co.authorize_exploration_extension(tid, authorized_by="user",
            authorization_reference="same-consent", authorized_cells=cells, limit=200)
        try:
            co.issue_request(tid, phase="scope_proposal", proposal_id=p.id, budget_id=b.id, cells=p.cells)
            return b.id, True
        except ValueError:
            return b.id, False
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(reserve, proposals))
    assert len({b for b, ok in results}) == 1
    assert sum(ok for b, ok in results) == 2
    assert co.budget_usage(tid, results[0][0]) == 200
    separate = co.authorize_exploration_extension(tid, authorized_by="user",
        authorization_reference="different-consent", authorized_cells=cells, limit=200)
    assert separate.id != results[0][0] and co.budget_usage(tid, separate.id) == 0


def test_missing_or_rejected_review_cannot_confirm():
    co, tid, _, _, _ = system(active=False)
    p = ScopeProposal(task_id=tid, cells=(cell("B1"),))
    co.register_proposal(tid, p)
    r = ScopeRevision(task_id=tid, proposal_id=p.id, cells=p.cells)
    with pytest.raises(ValueError):
        co.register_revision(tid, r)
    rejected = co.mark_proposal_reviewed(tid, p.id, reviewed_by="user", outcome="rejected")
    with pytest.raises(ValueError):
        co.register_revision(tid, r)
    with pytest.raises((KeyError, ValueError)):
        co.create_confirmation(tid, r.id, review_id=rejected.id, confirmed_by="user",
            result_location_confirmed=True)


def test_confirmation_binds_current_review_and_cannot_be_forged_or_predate_it():
    co, tid, p, r, _ = system(active=False)
    original = REVIEWS[(tid, p.id)]
    other = reviewed(co, tid, (cell("B1"),))
    with pytest.raises(ValueError):
        co.create_confirmation(tid, r.id, review_id=REVIEWS[(tid, other.id)].id,
            confirmed_by="user", result_location_confirmed=True)
    replaced = co.mark_proposal_reviewed(tid, p.id, reviewed_by="user")
    with pytest.raises(ValueError):
        co.create_confirmation(tid, r.id, review_id=original.id,
            confirmed_by="user", result_location_confirmed=True)
    early = ScopeConfirmation(task_id=tid, revision_id=r.id, revision_fingerprint=r.fingerprint(),
        created_at=replaced.created_at - timedelta(seconds=1), review_id=replaced.id,
        confirmed_by="user", result_location_confirmed=True)
    with pytest.raises(ValidationError, match="follow"):
        co.activate_revision(tid, r.id, early, expected_previous_revision_id=None)
    valid = co.create_confirmation(tid, r.id, review_id=replaced.id,
        confirmed_by="user", result_location_confirmed=True)
    forged = valid.model_copy(update={"id": uuid4()})
    with pytest.raises(ValueError, match="issued"):
        co.activate_revision(tid, r.id, forged, expected_previous_revision_id=None)
    duplicate = co.create_confirmation(tid, r.id, review_id=replaced.id,
        confirmed_by="user", result_location_confirmed=True)
    assert duplicate == valid
    co.activate_revision(tid, r.id, valid, expected_previous_revision_id=None)
    with pytest.raises(ValueError, match="compare-and-swap"):
        co.activate_revision(tid, r.id, duplicate, expected_previous_revision_id=None)
    assert co.current_state(tid)[1] == 1


def test_new_proposal_cannot_use_old_review_or_old_confirmation():
    co, tid, p, parent, _ = system()
    new_p = reviewed(co, tid, (cell(), cell("B1")))
    r = ScopeRevision(task_id=tid, proposal_id=new_p.id, previous_revision_id=parent.id,
        cells=new_p.cells, result_location=cell("Z1"), result_location_source="user_direct")
    co.register_revision(tid, r)
    with pytest.raises(ValueError):
        co.create_confirmation(tid, r.id, review_id=REVIEWS[(tid,p.id)].id,
            confirmed_by="user", result_location_confirmed=True)
    with pytest.raises(ValidationError):
        co.activate_revision(tid, r.id, confirmation(parent), expected_previous_revision_id=parent.id)


def test_revoke_signals_callback_checkpoint_without_waiting_for_io():
    co, tid, _, _, _ = system()
    q, queued = issue(co, tid), issue(co, tid)
    entered, checkpoint, release = Event(), Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert stop.wait(timeout=5)
        checkpoint.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            revocation = pool.submit(co.set_permissions, tid,
                expected_version=q.permission_version, timeout=0)
            with pytest.raises(DispatchUpdatePending) as pending:
                revocation.result(timeout=5)
            assert pending.value.status == "timed_out"
            assert pending.value.update.status == "waiting"
            assert checkpoint.wait(timeout=5)
            never = Mock()
            with pytest.raises(ValueError):
                co.execute_read(queued, never)
            never.assert_not_called()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            future.result(timeout=5)
        assert pending.value.update.wait(timeout=5).excel_interface is False


def test_concurrent_revokes_are_cas_consistent():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    barrier = Barrier(2)
    def revoke(_):
        barrier.wait(timeout=5)
        try:
            co.set_permissions(tid, expected_version=q.permission_version)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(revoke, range(2))) == 1
    assert co.stop_event(q).is_set()
    assert co.current_state(tid)[2].version == q.permission_version + 1


def test_new_review_invalidates_pending_reads_and_old_confirmation():
    co, tid, p, r, _ = system()
    q = issue(co, tid)
    old = confirmation(r)
    co.mark_proposal_reviewed(tid, p.id, reviewed_by="user", outcome="rejected")
    never = Mock()
    with pytest.raises(ValueError):
        co.execute_read(q, never)
    with pytest.raises(ValueError):
        issue(co, tid)
    never.assert_not_called()


def test_start_callback_cannot_block_revocation_signal():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered = Event()
    def start(request, stop):
        entered.set()
        assert stop.wait(timeout=5)
    with ThreadPoolExecutor(max_workers=2) as pool:
        starting = pool.submit(co.start_monitoring, q, start)
        assert entered.wait(timeout=5)
        revoking = pool.submit(co.set_permissions, tid, expected_version=q.permission_version)
        revoking.result(timeout=5)
        with pytest.raises(ValueError, match="cancelled"):
            starting.result(timeout=5)


def test_callback_checkpoint_stops_further_external_reads():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered = Event()
    external_read = Mock(return_value=context())
    def callback(ref, stop):
        if stop.is_set():
            raise ValueError("Cancelled before external read")
        external_read()
        entered.set()
        assert stop.wait(timeout=5)
        if stop.is_set():
            raise ValueError("Cancelled at checkpoint")
        external_read()
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        assert entered.wait(timeout=5)
        revoking = pool.submit(co.set_permissions, tid, expected_version=q.permission_version)
        revoking.result(timeout=5)
        with pytest.raises(ValueError, match="checkpoint"):
            reading.result(timeout=5)
    assert external_read.call_count == 1


@pytest.mark.parametrize("outcome", ["accepted", "rejected"])
def test_reviewing_other_proposal_does_not_break_approved_pending_read(outcome):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    p = reviewed(co, tid, (cell("B1"),))
    if outcome == "rejected":
        co.mark_proposal_reviewed(tid, p.id, reviewed_by="user", outcome=outcome)
    assert co.execute_read(q, read).cells[0].ref == cell()
