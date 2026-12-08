"""Timeout prevalidation must leave authority/tickets untouched on rejection."""
import math
from concurrent.futures import ThreadPoolExecutor
from threading import Event, TIMEOUT_MAX

import pytest

from followme.contracts import ScopeRevision
from followme.task_coordinator import DispatchUpdatePending
from test_contracts import cell, context
from test_task_coordinator import system, issue, read


INVALID_TIMEOUTS = [
    pytest.param(math.nextafter(TIMEOUT_MAX, math.inf), id="above-platform-float"),
    pytest.param(int(TIMEOUT_MAX) + 1, id="above-platform-int"),
    pytest.param(10**10000, id="huge-integer"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="positive-infinity"),
    pytest.param(float("-inf"), id="negative-infinity"),
    pytest.param(-1, id="negative"),
    pytest.param(True, id="boolean"),
    pytest.param("0", id="text"),
]


def authority_state(co, tid):
    with co._lock:
        state = co._tasks[tid]
        tickets = tuple((ticket.request, ticket.status, ticket.monitoring_started,
                         ticket.stop.is_set()) for ticket in co._tickets.values()
                        if ticket.request.task.id == tid)
        return (co.current_state(tid), state.dispatch_update,
                dict(state.reviewed), dict(state.revisions), dict(state.confirmations), tickets)


@pytest.mark.parametrize("timeout", INVALID_TIMEOUTS)
@pytest.mark.parametrize("entry", ["permissions", "review", "revision"])
def test_l2_invalid_timeout_rejected_before_any_authority_or_ticket_change(timeout, entry):
    co, tid, proposal, parent, _ = system()
    q = issue(co, tid)
    revision = ScopeRevision(task_id=tid, proposal_id=proposal.id,
        previous_revision_id=parent.id, cells=proposal.cells,
        result_location=cell("Z2"), result_location_source="user_direct")
    co.register_revision(tid, revision)
    confirmation = co.create_confirmation(tid, revision.id,
        review_id=co.current_state(tid)[0].review.id,
        confirmed_by="user", result_location_confirmed=True)
    before = authority_state(co, tid)
    with pytest.raises(ValueError, match="Timeout"):
        if entry == "permissions":
            co.set_permissions(tid, expected_version=q.permission_version, timeout=timeout)
        elif entry == "review":
            co.mark_proposal_reviewed(tid, proposal.id, reviewed_by="user",
                outcome="rejected", timeout=timeout)
        else:
            co.activate_revision(tid, revision.id, confirmation,
                expected_previous_revision_id=parent.id, timeout=timeout)
    assert authority_state(co, tid) == before
    assert not co.stop_event(q).is_set()
    # Actual callback execution proves dispatch remained open and q was not consumed.
    assert co.execute_read(q, read).cells


def test_l2_overflow_timeout_does_not_partially_revoke_an_executing_read():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        assert not stop.is_set()
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            before = authority_state(co, tid)
            with pytest.raises(ValueError, match="Timeout"):
                co.set_permissions(tid, expected_version=q.permission_version,
                    timeout=TIMEOUT_MAX * 2)
            assert authority_state(co, tid) == before
            assert not co.stop_event(q).is_set()
            fresh = issue(co, tid)
        finally:
            release.set()
        assert reading.result(timeout=5).cells
    assert co.execute_read(fresh, read).cells


@pytest.mark.parametrize("timeout", [
    pytest.param(math.nextafter(TIMEOUT_MAX, math.inf), id="above-platform"),
    pytest.param(10**10000, id="huge-integer"),
])
def test_l2_invalid_wait_timeout_does_not_change_a_pending_update(timeout):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
            update = pending.value.update
            before = authority_state(co, tid)
            with pytest.raises(ValueError, match="Timeout"):
                update.wait(timeout=timeout)
            assert authority_state(co, tid) == before
            assert update.status == "waiting"
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            reading.result(timeout=5)
    assert update.wait(timeout=5).excel_interface is False


@pytest.mark.parametrize("timeout", [0, 0.01, TIMEOUT_MAX])
def test_l2_finite_timeout_including_platform_limit_remains_valid(timeout):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    permission = co.set_permissions(tid, expected_version=q.permission_version, timeout=timeout)
    assert permission.version == q.permission_version + 1
    assert permission.excel_interface is False
    assert co.stop_event(q).is_set()
    assert co._tasks[tid].dispatch_update is None


def test_l2_positive_finite_wait_reports_timeout_without_reopening_dispatch():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version, timeout=0.01)
            assert pending.value.status == "timed_out"
            assert pending.value.update.status == "waiting"
            assert co.stop_event(q).is_set()
            with pytest.raises(DispatchUpdatePending):
                issue(co, tid)
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            reading.result(timeout=5)
    assert pending.value.update.wait(timeout=5).excel_interface is False


def test_l2_none_waits_for_callback_exit_instead_of_reporting_early_success():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    order = []
    def callback(ref, stop):
        entered.set()
        assert stop.wait(timeout=5)
        assert release.wait(timeout=5)
        order.append("callback_exit")
        return ref.workbook, ref.sheet, context()
    def revoke():
        result = co.set_permissions(tid, expected_version=q.permission_version, timeout=None)
        order.append("revocation_completed")
        return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            revocation = pool.submit(revoke)
            assert co.stop_event(q).wait(timeout=5)
            assert not revocation.done()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            reading.result(timeout=5)
        assert revocation.result(timeout=5).excel_interface is False
    assert order == ["callback_exit", "revocation_completed"]
