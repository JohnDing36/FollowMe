"""Deterministic dispatch/revocation races; all IO is synthetic, never COM."""
import inspect
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock

import pytest

from followme.contracts import ScopeProposal, ScopeRevision, TaskSpec
from followme.excel_mapper import ExcelMapper
from followme.task_coordinator import DispatchUpdatePending, TaskCoordinator
from test_contracts import cell, context
from test_task_coordinator import system, issue, read


def _invoke(co, request, callback, entry):
    if entry == "read":
        return co.execute_read(request, callback)
    if entry == "capture":
        return co.capture_monitoring_cell(request.task.id, request.cells[0], callback)
    return ExcelMapper.start_monitoring(request, callback, coordinator=co)


def _traced_call(method, marker, paused, release, call):
    """Pause the actual source line BEFORE execution, without replacing code."""
    lines, start = inspect.getsourcelines(method)
    target = start + next(i for i, line in enumerate(lines) if marker in line)
    def trace(frame, event, arg):
        if event == "line" and frame.f_code is method.__code__ and frame.f_lineno == target:
            paused.set()
            assert release.wait(timeout=5)
        return trace
    sys.settrace(trace)
    try:
        return call()
    finally:
        sys.settrace(None)


@pytest.mark.parametrize("entry,marker,will_call", [
    ("read", "if ticket.stop.is_set():", False),
    ("read", "if len(request.cells) != 1:", True),
    ("read", "workbook, sheet, context = read_cell", True),
    ("capture", "if ticket.stop.is_set():", False),
    ("capture", "if len(request.cells) != 1:", True),
    ("capture", "workbook, sheet, context = read_cell", True),
    ("start", "if ticket.stop.is_set():", False),
    ("start", "result = start(", True),
])
def test_h1_read_wins_barrier_and_revocation_waits_through_callback(entry, marker, will_call):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    paused, resume, entered, finish = Event(), Event(), Event(), Event()
    order = []
    def callback(*args):
        order.append("callback_start")
        entered.set()
        assert finish.wait(timeout=5)
        order.append("callback_end")
        if entry in ("read", "capture"):
            ref = args[0]
            return ref.workbook, ref.sheet, context()
    def revoke():
        result = co.set_permissions(tid, expected_version=q.permission_version)
        order.append("revocation_completed")
        return result
    method = TaskCoordinator.start_monitoring if entry == "start" else TaskCoordinator._read_ticket
    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch = pool.submit(_traced_call, method, marker, paused, resume,
            lambda: _invoke(co, q, callback, entry))
        try:
            assert paused.wait(timeout=5)
            revocation = pool.submit(revoke)
            assert co.stop_event(q).wait(timeout=5)
            assert not revocation.done()  # Pause owns the task barrier, not state lock.
            resume.set()
            if will_call:
                assert entered.wait(timeout=5)
                assert not revocation.done()
            finish.set()
            with pytest.raises(ValueError, match="cancelled"):
                dispatch.result(timeout=5)
            assert revocation.result(timeout=5).excel_interface is False
        finally:
            resume.set()
            finish.set()
    assert order == (["callback_start", "callback_end", "revocation_completed"]
                     if will_call else ["revocation_completed"])


@pytest.mark.parametrize("entry", ["read", "start"])
def test_h1_revocation_wins_and_no_callback_can_start(entry):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    closed, finish = Event(), Event()
    order = []
    callback = Mock()
    def revoke():
        result = co.set_permissions(tid, expected_version=q.permission_version)
        order.append("revocation_completed")
        return result
    with ThreadPoolExecutor(max_workers=1) as pool:
        revocation = pool.submit(_traced_call, TaskCoordinator._await_dispatch_update,
            "self._try_complete_dispatch_update(state)", closed, finish, revoke)
        try:
            assert closed.wait(timeout=5)  # Entry closed, but not acknowledged yet.
            with pytest.raises(ValueError, match="cancelled"):
                _invoke(co, q, callback, entry)
            order.append("dispatch_rejected")
            callback.assert_not_called()
            assert not revocation.done()
        finally:
            finish.set()
        assert revocation.result(timeout=5).excel_interface is False
    callback.assert_not_called()
    assert order == ["dispatch_rejected", "revocation_completed"]


def test_h1_cooperative_exit_precedes_success_and_no_evidence_is_published(monkeypatch):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered = Event()
    order = []
    record = Mock()
    monkeypatch.setattr(co._evidence, "_record", record)
    def callback(ref, stop):
        order.append("read")
        entered.set()
        assert stop.wait(timeout=5)
        order.append("callback_exit")
        return ref.workbook, ref.sheet, context()
    def revoke():
        result = co.set_permissions(tid, expected_version=q.permission_version)
        order.append("revocation_completed")
        return result
    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        assert entered.wait(timeout=5)
        revocation = pool.submit(revoke)
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        assert revocation.result(timeout=5).excel_interface is False
    assert order == ["read", "callback_exit", "revocation_completed"]
    record.assert_not_called()


def test_h1_different_tickets_share_barrier_and_all_late_dispatch_is_blocked():
    co, tid, _, _, _ = system()
    first, queued, start_q = (issue(co, tid) for _ in range(3))
    entered, release = Event(), Event()
    never = Mock()
    def blocking(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(co.execute_read, first, blocking)
        try:
            assert entered.wait(timeout=5)
            # Stop is sent despite a blocked callback, but timeout is NOT success.
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=first.permission_version, timeout=0)
            assert pending.value.update.status == "waiting"
            read_again = pool.submit(co.execute_read, queued, never)
            start_again = pool.submit(co.start_monitoring, start_q, never)
            for future in (read_again, start_again):
                with pytest.raises(ValueError, match="cancelled"):
                    future.result(timeout=5)
            with pytest.raises(DispatchUpdatePending):
                issue(co, tid)
            never.assert_not_called()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        assert pending.value.update.wait(timeout=5).excel_interface is False
    never.assert_not_called()


def test_monitoring_block_checks_every_grant_before_any_callback():
    a1, a2 = cell("A1"), cell("A2")
    co, tid, _, _, _ = system(cells=(a1,))
    block, scalar = Mock(), Mock()
    with pytest.raises(ValueError, match="permission envelope"):
        co.capture_monitoring_block(tid, (a1, a2), block, scalar)
    block.assert_not_called()
    scalar.assert_not_called()


def test_monitoring_block_checks_every_returned_address_before_receipts(monkeypatch):
    a1, a2 = cell("A1"), cell("A2")
    co, tid, _, _, _ = system(cells=(a1, a2))
    record = Mock()
    monkeypatch.setattr(co._evidence, "_record", record)
    with pytest.raises(ValueError):
        co.capture_monitoring_block(tid, (a1, a2),
                                    lambda refs, stop: (read(a1, stop), read(a1, stop)), read)
    record.assert_not_called()


def test_monitoring_block_is_cancelled_before_publish_during_revocation(monkeypatch):
    a1, a2 = cell("A1"), cell("A2")
    co, tid, _, _, _ = system(cells=(a1, a2))
    permission = co.current_state(tid)[2]
    entered, release = Event(), Event()
    scalar, record = Mock(), Mock()
    monkeypatch.setattr(co._evidence, "_record", record)

    def block(refs, stop):
        contexts = tuple(read(ref, stop) for ref in refs)
        entered.set()
        assert stop.wait(timeout=5)
        assert release.wait(timeout=5)
        return contexts

    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatched = pool.submit(co.capture_monitoring_block, tid, (a1, a2), block, scalar)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=permission.version, timeout=0)
            assert pending.value.update.status == "waiting"
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatched.result(timeout=5)
        assert pending.value.update.wait(timeout=5).excel_interface is False
    scalar.assert_not_called()
    record.assert_not_called()


@pytest.mark.parametrize("entry", ["read", "start", "capture"])
def test_h1_ticket_resolved_before_revocation_cannot_dispatch_after_success(entry):
    co, tid, _, _, _ = system()
    first, queued = issue(co, tid), issue(co, tid)
    entered, finish, resolved, attempt = Event(), Event(), Event(), Event()
    never = Mock()
    def callback(ref, stop):
        entered.set()
        assert finish.wait(timeout=5)
        return ref.workbook, ref.sheet, context()

    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(co.execute_read, first, callback)
        try:
            assert entered.wait(timeout=5)
            waiting = pool.submit(_traced_call, TaskCoordinator._dispatch.__wrapped__,
                "if not state.dispatch.acquire(", resolved, attempt,
                lambda: _invoke(co, queued, never, entry))
            assert resolved.wait(timeout=5)  # Old request passed preliminary checks.
            revocation = pool.submit(co.set_permissions, tid, expected_version=first.permission_version)
            assert co.stop_event(first).wait(timeout=5)
            assert not revocation.done()
            finish.set()
            with pytest.raises(ValueError, match="cancelled"):
                dispatch.result(timeout=5)
            assert revocation.result(timeout=5).excel_interface is False
            attempt.set()  # Try acquiring dispatch only AFTER successful revocation.
            with pytest.raises(ValueError, match="cancelled"):
                waiting.result(timeout=5)
        finally:
            finish.set()
            attempt.set()
    never.assert_not_called()


def test_h1_cooperative_check_to_io_gap_cannot_outlive_successful_revocation():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    paused, release = Event(), Event()
    order = []
    def external_io():
        order.append("actual_io")
    def callback(ref, stop):
        if stop.is_set():
            raise ValueError("cancelled")
        external_io()
        order.append("callback_end")
        return ref.workbook, ref.sheet, context()
    def revoke():
        value = co.set_permissions(tid, expected_version=q.permission_version)
        order.append("revocation_completed")
        return value
    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch = pool.submit(_traced_call, callback, "external_io()", paused, release,
            lambda: co.execute_read(q, callback))
        try:
            assert paused.wait(timeout=5)
            revocation = pool.submit(revoke)
            assert co.stop_event(q).wait(timeout=5)
            assert not revocation.done()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        revocation.result(timeout=5)
    assert order == ["actual_io", "callback_end", "revocation_completed"]


def test_h1_noncooperative_callback_timeout_stays_closed_until_exit():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)  # Deliberately does not cooperate with stop.
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
            assert pending.value.status == "timed_out"
            update = pending.value.update
            assert update.status == "waiting"
            with pytest.raises(DispatchUpdatePending) as retry:
                update.wait(timeout=0)
            assert retry.value.status == "timed_out"
            permission = co.current_state(tid)[2]
            assert permission.version == q.permission_version + 1
            with pytest.raises(ValueError, match="compare-and-swap"):
                co.set_permissions(tid, expected_version=q.permission_version)
            with pytest.raises(DispatchUpdatePending):
                co.set_permissions(tid, expected_version=permission.version,
                    excel_interface=True, excel_read_cells=q.cells)
            with pytest.raises(DispatchUpdatePending):
                issue(co, tid)
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        assert update.wait(timeout=5) == permission
        assert update.status == "completed"
    # Only an explicit NEW permission update may authorize a new request.
    co.set_permissions(tid, expected_version=permission.version,
        excel_interface=True, excel_read_cells=q.cells)
    assert co.execute_read(issue(co, tid), read).cells
    with pytest.raises(ValueError, match="cancelled"):
        co.execute_read(q, read)


def test_h1_state_queries_and_stop_signal_do_not_wait_for_callback_barrier():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert stop.wait(timeout=5)
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            revocation = pool.submit(co.set_permissions, tid, expected_version=q.permission_version)
            assert co.stop_event(q).wait(timeout=5)
            assert not revocation.done()
            # Separate thread: this would deadlock if the callback OR waiting
            # revoker held the global state lock.
            assert pool.submit(co.current_state, tid).result(timeout=5)[2].excel_interface is False
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        revocation.result(timeout=5)


@pytest.mark.parametrize("entry", ["read", "start"])
def test_h1_callback_reentrant_revocation_reports_waiting_until_it_exits(entry):
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    updates = []
    def callback(argument, stop):
        with pytest.raises(DispatchUpdatePending) as pending:
            co.set_permissions(tid, expected_version=q.permission_version)
        update = pending.value.update
        updates.append(update)
        assert pending.value.status == "waiting" and update.status == "waiting"
        assert stop.is_set()
        with pytest.raises(DispatchUpdatePending) as wait:
            update.wait(timeout=0)
        assert wait.value.status == "waiting"  # Cannot wait for our own callback.
        if entry == "read":
            return argument.workbook, argument.sheet, context()
    with pytest.raises(ValueError, match="cancelled"):
        _invoke(co, q, callback, entry)
    assert updates[0].status == "completed"
    assert updates[0].wait(timeout=0).excel_interface is False


def _another_task(co):
    task = TaskSpec(instruction="Second task for shared coordinator dispatch test")
    co.register_task(task)
    p = ScopeProposal(task_id=task.id, cells=(cell(),), initial_read_cells=(cell(),))
    co.register_proposal(task.id, p)
    review = co.mark_proposal_reviewed(task.id, p.id, reviewed_by="user")
    r = ScopeRevision(task_id=task.id, proposal_id=p.id, cells=p.cells,
        result_location=cell("Z1"), result_location_source="user_direct")
    co.register_revision(task.id, r)
    confirmed = co.create_confirmation(task.id, r.id, review_id=review.id,
        confirmed_by="user", result_location_confirmed=True)
    co.activate_revision(task.id, r.id, confirmed, expected_previous_revision_id=None)
    co.set_permissions(task.id, expected_version=1, excel_interface=True, excel_read_cells=p.cells)
    return task.id


def test_h1_other_task_can_dispatch_while_first_task_drains():
    co, tid, _, _, _ = system()
    other = _another_task(co)
    q = issue(co, tid)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
            assert pool.submit(co.execute_read, issue(co, other), read).result(timeout=5).cells
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        pending.value.update.wait(timeout=5)


def test_h1_nested_cross_task_dispatch_cannot_form_lock_cycle():
    co, tid, _, _, _ = system()
    other = _another_task(co)
    requests = [issue(co, tid), issue(co, other)]
    nested = [issue(co, tid), issue(co, other)]
    enter, attempted = Barrier(2), Barrier(2)
    never = Mock()
    def callback(index, ref, stop):
        enter.wait(timeout=5)
        with pytest.raises(ValueError, match="Nested dispatch"):
            co.execute_read(nested[1-index], never)
        attempted.wait(timeout=5)  # Keep BOTH barriers owned until both attempts.
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(co.execute_read, q,
            lambda ref, stop, index=i: callback(index, ref, stop)) for i, q in enumerate(requests)]
        assert all(f.result(timeout=5).cells for f in futures)
    never.assert_not_called()


def test_h1_callbacks_revoking_each_others_tasks_cannot_deadlock():
    co, tid, _, _, _ = system()
    other = _another_task(co)
    requests = [issue(co, tid), issue(co, other)]
    enter, attempted = Barrier(2), Barrier(2)
    updates = []
    def callback(index, ref, stop):
        target = requests[1-index]
        enter.wait(timeout=5)
        with pytest.raises(DispatchUpdatePending) as pending:
            co.set_permissions(target.task.id, expected_version=target.permission_version)
        assert pending.value.status == "waiting"
        updates.append(pending.value.update)
        attempted.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(co.execute_read, q,
            lambda ref, stop, index=i: callback(index, ref, stop)) for i, q in enumerate(requests)]
        for future in futures:
            with pytest.raises(ValueError, match="cancelled"):
                future.result(timeout=5)
    assert len(updates) == 2
    assert all(update.wait(timeout=0).excel_interface is False for update in updates)


def test_h1_nested_same_task_revocation_does_not_complete_before_outer_exit():
    co, tid, _, _, _ = system()
    outer, inner = issue(co, tid), issue(co, tid)
    updates = []
    def inner_callback(ref, stop):
        with pytest.raises(DispatchUpdatePending) as pending:
            co.set_permissions(tid, expected_version=outer.permission_version)
        updates.append(pending.value.update)
        return ref.workbook, ref.sheet, context()
    def outer_callback(ref, stop):
        with pytest.raises(ValueError, match="cancelled"):
            co.execute_read(inner, inner_callback)
        assert updates[0].status == "waiting"
        return ref.workbook, ref.sheet, context()
    with pytest.raises(ValueError, match="cancelled"):
        co.execute_read(outer, outer_callback)
    assert updates[0].wait(timeout=0).excel_interface is False


@pytest.mark.parametrize("change", ["review", "revision"])
def test_h1_scope_invalidation_also_waits_for_its_dispatch(change):
    co, tid, proposal, parent, _ = system()
    q = issue(co, tid)
    if change == "revision":
        revision = ScopeRevision(task_id=tid, proposal_id=proposal.id,
            previous_revision_id=parent.id, cells=proposal.cells,
            result_location=cell("Z2"), result_location_source="user_direct")
        co.register_revision(tid, revision)
        confirmed = co.create_confirmation(tid, revision.id,
            review_id=co.current_state(tid)[0].review.id,
            confirmed_by="user", result_location_confirmed=True)
    entered, release = Event(), Event()
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            with pytest.raises(DispatchUpdatePending) as pending:
                if change == "review":
                    co.mark_proposal_reviewed(tid, proposal.id, reviewed_by="user",
                        outcome="rejected", timeout=0)
                else:
                    co.activate_revision(tid, revision.id, confirmed,
                        expected_previous_revision_id=parent.id, timeout=0)
            assert pending.value.update.status == "waiting"
            assert co.stop_event(q).is_set()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        pending.value.update.wait(timeout=5)


def test_h1_concurrent_repeated_revocations_have_one_pending_transition():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release, compete = Event(), Event(), Barrier(2)
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    def revoke():
        compete.wait(timeout=5)
        try:
            co.set_permissions(tid, expected_version=q.permission_version, timeout=0)
        except DispatchUpdatePending as pending:
            return pending.update
        except ValueError as error:
            assert "compare-and-swap" in str(error)
            return None
        pytest.fail("Cannot report success with a blocked callback")
    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            competitors = [pool.submit(revoke) for _ in range(2)]
            updates = [f.result(timeout=5) for f in competitors]
            assert sum(u is not None for u in updates) == 1
            assert co.current_state(tid)[2].version == q.permission_version + 1
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        next(u for u in updates if u is not None).wait(timeout=5)


def test_h1_concurrent_grant_and_revoke_cannot_replace_a_draining_transition():
    co, tid, _, _, _ = system()
    q = issue(co, tid)
    entered, release, compete = Event(), Event(), Barrier(2)
    def callback(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    def update(grant):
        compete.wait(timeout=5)
        try:
            co.set_permissions(tid, expected_version=q.permission_version, timeout=0,
                excel_interface=grant, excel_read_cells=q.cells if grant else ())
        except DispatchUpdatePending as pending:
            return grant, pending.update
        except ValueError as error:
            assert "compare-and-swap" in str(error)
            return grant, None
        pytest.fail("Cannot report completion while callback is blocked")
    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(co.execute_read, q, callback)
        try:
            assert entered.wait(timeout=5)
            competitors = [pool.submit(update, grant) for grant in (False, True)]
            outcomes = [f.result(timeout=5) for f in competitors]
            assert sum(operation is not None for grant, operation in outcomes) == 1
            with pytest.raises(DispatchUpdatePending):
                issue(co, tid)
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            dispatch.result(timeout=5)
        grant, operation = next((g, op) for g, op in outcomes if op is not None)
        permission = operation.wait(timeout=5)
        assert permission.excel_interface is grant
    assert co.set_permissions(tid, expected_version=permission.version).excel_interface is False


@pytest.mark.parametrize("timeout", [-1, float("inf"), float("nan"), "0", True])
def test_h1_invalid_timeout_does_not_apply_permission_change(timeout):
    co, tid, _, _, _ = system()
    before = co.current_state(tid)
    with pytest.raises(ValueError, match="Timeout"):
        co.set_permissions(tid, expected_version=before[2].version, timeout=timeout)
    assert co.current_state(tid) == before
