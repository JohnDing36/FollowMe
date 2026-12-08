"""Strict timeout types must be rejected before authority or dispatch side effects."""
import math
from concurrent.futures import ThreadPoolExecutor
from threading import Event, TIMEOUT_MAX

import pytest

from followme.contracts import ScopeRevision
from followme.task_coordinator import DispatchUpdatePending, _check_timeout
from test_contracts import cell, context
from test_task_coordinator import system, issue, read


HOOKS = []


class IntMask(type):
    def __eq__(cls, other):
        HOOKS.append("int metaclass equality")
        return other is int


class FloatMask(type):
    def __eq__(cls, other):
        HOOKS.append("float metaclass equality")
        return other is float


class MaskedInt(int, metaclass=IntMask):
    pass


class MaskedFloat(float, metaclass=FloatMask):
    pass


class NumericObject:
    def __float__(self):
        HOOKS.append("float conversion")
        raise AssertionError("Untrusted conversion executed")

    def __index__(self):
        HOOKS.append("index conversion")
        raise AssertionError("Untrusted conversion executed")

    def __lt__(self, other):
        HOOKS.append("comparison")
        raise AssertionError("Untrusted comparison executed")


class FloatSubclass(float):
    def __float__(self):
        HOOKS.append("subclass conversion")
        raise AssertionError("Untrusted conversion executed")


INVALID = [
    pytest.param(True, id="true"),
    pytest.param(False, id="false"),
    pytest.param(NumericObject(), id="numeric-object"),
    pytest.param(MaskedInt(0), id="metaclass-int"),
    pytest.param(MaskedFloat(0), id="metaclass-float"),
    pytest.param(FloatSubclass(0), id="float-subclass"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="positive-infinity"),
    pytest.param(float("-inf"), id="negative-infinity"),
    pytest.param(-1, id="negative-int"),
    pytest.param(-0.1, id="negative-float"),
    pytest.param(math.nextafter(TIMEOUT_MAX, math.inf), id="over-max-float"),
    pytest.param(int(TIMEOUT_MAX) + 1, id="over-max-int"),
    pytest.param(10**10000, id="huge-int"),
]
ENTRIES = ["permissions", "review", "revision", "wait"]


def setup_update():
    co, tid, proposal, parent, _ = system()
    q = issue(co, tid)
    revision = ScopeRevision(task_id=tid, proposal_id=proposal.id,
        previous_revision_id=parent.id, cells=proposal.cells,
        result_location=cell("Z2"), result_location_source="user_direct")
    co.register_revision(tid, revision)
    confirmation = co.create_confirmation(tid, revision.id,
        review_id=co.current_state(tid)[0].review.id,
        confirmed_by="user", result_location_confirmed=True)
    return co, tid, q, proposal, parent, revision, confirmation


def invoke(entry, values, timeout, update=None):
    co, tid, q, proposal, parent, revision, confirmation = values
    if entry == "permissions":
        return co.set_permissions(tid, expected_version=q.permission_version, timeout=timeout)
    if entry == "review":
        return co.mark_proposal_reviewed(tid, proposal.id, reviewed_by="user",
            outcome="rejected", timeout=timeout)
    if entry == "revision":
        return co.activate_revision(tid, revision.id, confirmation,
            expected_previous_revision_id=parent.id, timeout=timeout)
    return update.wait(timeout=timeout)


def authority_state(co, tid):
    with co._lock:
        state = co._tasks[tid]
        update = state.dispatch_update
        return (co.current_state(tid), id(state.dispatch), update,
            None if update is None else (update.status, update._done.is_set()),
            dict(state.reviewed), dict(state.revisions), dict(state.confirmations),
            dict(state.budgets), {key: frozenset(cells) for key, cells in state.reserved.items()},
            tuple((ticket.request, ticket.status, ticket.monitoring_started, ticket.stop.is_set())
                  for ticket in co._tickets.values() if ticket.request.task.id == tid))


@pytest.mark.parametrize("value", [MaskedInt(0), MaskedFloat(0)], ids=["int", "float"])
def test_r1_attack_really_fools_old_equality_check_but_not_new_check(value):
    assert type(value) is not int and type(value) is not float
    assert type(value) in (int, float)  # Demonstrates the old defect, not a safe guard.
    assert HOOKS
    HOOKS.clear()
    with pytest.raises(ValueError, match="Timeout"):
        _check_timeout(value)
    assert HOOKS == []


@pytest.mark.parametrize("timeout", INVALID)
@pytest.mark.parametrize("entry", ENTRIES)
def test_r1_invalid_timeout_leaves_all_authority_and_ticket_state_unchanged(timeout, entry):
    values = setup_update()
    co, tid, q, *_ = values
    # A completed handle must validate too, rather than shortcut its return path.
    update = co._tasks[tid].dispatch_update
    if entry == "wait":
        captured = []
        def callback(ref, stop):
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version)
            captured.append(pending.value.update)
            return ref.workbook, ref.sheet, context()
        with pytest.raises(ValueError, match="cancelled"):
            co.execute_read(q, callback)
        update = captured.pop()
        assert update.status == "completed"
        permission = co.current_state(tid)[2]
        co.set_permissions(tid, expected_version=permission.version,
            excel_interface=True, excel_read_cells=values[3].cells)
        q = issue(co, tid)
        values = (co, tid, q, *values[3:])
    before = authority_state(co, tid)
    handle_before = None if update is None else (update.status, update._done.is_set())
    HOOKS.clear()
    with pytest.raises(ValueError, match="Timeout"):
        invoke(entry, values, timeout, update)
    assert HOOKS == []
    assert authority_state(co, tid) == before
    assert (None if update is None else (update.status, update._done.is_set())) == handle_before
    with co._lock:
        barrier = co._tasks[tid].dispatch
    assert barrier.acquire(blocking=False)
    barrier.release()
    calls = []
    assert co.execute_read(q, lambda ref, stop: (calls.append(ref) or read(ref, stop))).cells
    assert calls == list(q.cells)


@pytest.mark.parametrize("timeout", INVALID)
def test_r1_invalid_wait_preserves_pending_update_and_busy_barrier(timeout):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
            update = pending.value.update
            before = authority_state(co, tid)
            HOOKS.clear()
            with pytest.raises(ValueError, match="Timeout"):
                update.wait(timeout)
            assert HOOKS == []
            assert authority_state(co, tid) == before
            assert update.status == "waiting"
            assert not co._tasks[tid].dispatch.acquire(blocking=False)
            with pytest.raises(DispatchUpdatePending):
                issue(co, tid)
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            reading.result(5)
    assert update.wait(5).excel_interface is False
    assert update.wait(None).version == q.permission_version + 1


@pytest.mark.parametrize("timeout", [None, 0, 1, 0.0, 0.01, -0.0, int(TIMEOUT_MAX), TIMEOUT_MAX])
@pytest.mark.parametrize("entry", ["permissions", "review", "revision"])
def test_r1_native_valid_values_remain_accepted_by_all_mutators(timeout, entry):
    result = invoke(entry, setup_update(), timeout)
    assert result is not None


@pytest.mark.parametrize("timeout", [None, 0, 1, 0.0, 0.01, -0.0, int(TIMEOUT_MAX), TIMEOUT_MAX])
def test_r1_native_valid_wait_values_return_same_completed_record(timeout):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    captured = []
    def callback(ref, stop):
        with pytest.raises(DispatchUpdatePending) as pending:
            co.set_permissions(tid, expected_version=q.permission_version)
        captured.append(pending.value.update)
        return ref.workbook, ref.sheet, context()
    with pytest.raises(ValueError, match="cancelled"):
        co.execute_read(q, callback)
    update = captured.pop()
    assert update.wait(timeout) is update.wait(None)
    assert update.status == "completed"


@pytest.mark.parametrize("timeout", [MaskedInt(0), MaskedFloat(0)], ids=["int", "float"])
def test_r1_metaclass_attack_cannot_cancel_an_inflight_read_or_change_its_barrier(timeout):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    calls = []
    def callback(ref, stop):
        calls.append(ref)
        entered.set()
        assert release.wait(5)
        assert not stop.is_set()
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(5)
            before = authority_state(co, tid)
            HOOKS.clear()
            with pytest.raises(ValueError, match="Timeout"):
                co.set_permissions(tid, expected_version=q.permission_version, timeout=timeout)
            assert HOOKS == []
            assert authority_state(co, tid) == before
            assert not co._tasks[tid].dispatch.acquire(blocking=False)
            fresh = issue(co, tid)
        finally:
            release.set()
        assert reading.result(5).cells
    assert calls == list(q.cells)
    assert co.execute_read(fresh, read).cells
