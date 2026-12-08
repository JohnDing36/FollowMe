"""Cross-coordinator nesting policy. Synthetic readers only; no COM."""
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Barrier, Event, Thread, get_ident
from unittest.mock import Mock

import pytest

from followme.contracts import TaskSpec
from followme.task_coordinator import (
    DispatchUpdatePending, NestedDispatchBlocked, TaskCoordinator,
)
from test_contracts import context
from test_h1_dispatch import _another_task
from test_task_coordinator import system, issue, read


def cyclic_workers(calls):
    # A regression to blocking nested acquisition must fail with a timeout,
    # not hang pytest in ThreadPoolExecutor.__exit__ waiting on deadlocked jobs.
    workers = []
    for call in calls:
        future = Future()
        def run(function=call, outcome=future):
            try:
                outcome.set_result(function())
            except BaseException as error:
                outcome.set_exception(error)
        thread = Thread(target=run, daemon=True)
        workers.append((future, thread))
        thread.start()
    return workers


def joined(workers):
    for future, thread in workers:
        thread.join(timeout=5)
        assert not thread.is_alive()


def invoke(co, request, callback, entry):
    if entry == "read":
        return co.execute_read(request, callback)
    return co.start_monitoring(request, callback)


def result(argument, entry):
    if entry == "read":
        return argument.workbook, argument.sheet, context()


@pytest.mark.parametrize("entry", ["read", "start"])
def test_m1_a_two_instances_reject_cyclic_nested_dispatch(entry):
    pairs = [system()[:2], system()[:2]]
    outer = [issue(co, tid) for co, tid in pairs]
    nested = [issue(co, tid) for co, tid in pairs]
    entered, attempted = Barrier(2), Barrier(2)
    never = Mock()
    def callback(index, argument, stop):
        entered.wait(timeout=5)
        target, _ = pairs[1-index]
        with pytest.raises(NestedDispatchBlocked, match="Nested dispatch"):
            invoke(target, nested[1-index], never, entry)
        attempted.wait(timeout=5)  # Both target barriers remain owned here.
        return result(argument, entry)
    workers = cyclic_workers([
        lambda index=i, authority=co: invoke(authority, outer[index],
            lambda arg, stop: callback(index, arg, stop), entry)
        for i, (co, tid) in enumerate(pairs)])
    for future, thread in workers:
        future.result(timeout=5)
    joined(workers)
    never.assert_not_called()
    # Rejection consumes neither ticket and leaves no acquired target lock.
    for i, (co, tid) in enumerate(pairs):
        assert co.execute_read(nested[i], read).cells


@pytest.mark.parametrize("entry", ["read", "start"])
def test_m1_b_free_cross_instance_nesting_runs_on_calling_thread(entry):
    co_a, tid_a, *_ = system()
    co_b, tid_b, *_ = system()
    outer, nested = issue(co_a, tid_a), issue(co_b, tid_b)
    owner, order = get_ident(), []
    def inside(argument, stop):
        assert get_ident() == owner
        order.append("nested")
        assert len(co_b._dispatch_stack()) == 2
        return result(argument, entry)
    def outside(argument, stop):
        order.append("outer_start")
        invoke(co_b, nested, inside, entry)
        order.append("outer_end")
        return result(argument, entry)
    invoke(co_a, outer, outside, entry)
    assert order == ["outer_start", "nested", "outer_end"]
    assert co_a._dispatch_stack() == co_b._dispatch_stack() == []


@pytest.mark.parametrize("entry", ["read", "start"])
def test_m1_b_busy_cross_instance_target_fails_before_holder_exits(entry):
    co_a, tid_a, *_ = system()
    co_b, tid_b, *_ = system()
    active, nested, outer = issue(co_b, tid_b), issue(co_b, tid_b), issue(co_a, tid_a)
    entered, release = Event(), Event()
    never = Mock()
    def holder(ref, stop):
        entered.set()
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    def callback(ref, stop):
        with pytest.raises(NestedDispatchBlocked):
            invoke(co_b, nested, never, entry)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        holding = pool.submit(co_b.execute_read, active, holder)
        try:
            assert entered.wait(timeout=5)
            nested_attempt = pool.submit(co_a.execute_read, outer, callback)
            assert nested_attempt.result(timeout=5).cells
            assert not holding.done()  # Rejection did not wait for target exit.
        finally:
            release.set()
        assert holding.result(timeout=5).cells
    never.assert_not_called()
    assert co_b.execute_read(nested, read).cells


def test_m1_c_independent_instances_and_threads_do_not_share_active_frames():
    pairs = [system()[:2], system()[:2]]
    entered, release = Barrier(3), Event()
    def callback(co, ref, stop):
        assert len(co._dispatch_stack()) == 1
        entered.wait(timeout=5)
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(co.execute_read, issue(co, tid),
            lambda ref, stop, authority=co: callback(authority, ref, stop))
            for co, tid in pairs]
        try:
            entered.wait(timeout=5)  # Both independent callbacks are executing.
            assert all(not future.done() for future in futures)
        finally:
            release.set()
        assert all(f.result(timeout=5).cells for f in futures)
    assert pairs[0][0]._dispatch_stack() == []


def test_m1_d_nested_callback_exception_unwinds_both_instance_contexts():
    co_a, tid_a, *_ = system()
    co_b, tid_b, *_ = system()
    def fail(ref, stop):
        raise RuntimeError("synthetic nested callback failure")
    def outer(ref, stop):
        return co_b.execute_read(issue(co_b, tid_b), fail)
    with pytest.raises(RuntimeError, match="synthetic nested"):
        co_a.execute_read(issue(co_a, tid_a), outer)
    assert co_a._dispatch_stack() == co_b._dispatch_stack() == []
    assert co_a.execute_read(issue(co_a, tid_a), read).cells
    assert co_b.execute_read(issue(co_b, tid_b), read).cells


def test_m1_d_cross_instance_pending_update_finishes_when_target_callback_exits():
    co_a, tid_a, *_ = system()
    co_b, tid_b, *_ = system()
    active = issue(co_b, tid_b)
    entered, release = Event(), Event()
    handles = []
    def holder(ref, stop):
        entered.set()
        assert stop.wait(timeout=5)
        assert release.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    def callback(ref, stop):
        with pytest.raises(DispatchUpdatePending) as pending:
            co_b.set_permissions(tid_b, expected_version=active.permission_version)
        assert pending.value.status == "waiting"
        handles.append(pending.value.update)
        with pytest.raises(DispatchUpdatePending) as waiting:
            pending.value.update.wait()  # Must not wait for another callback.
        assert waiting.value.status == "waiting"
        return ref.workbook, ref.sheet, context()
    with ThreadPoolExecutor(max_workers=2) as pool:
        holding = pool.submit(co_b.execute_read, active, holder)
        try:
            assert entered.wait(timeout=5)
            operation = pool.submit(co_a.execute_read, issue(co_a, tid_a), callback)
            assert operation.result(timeout=5).cells
            assert handles[0].status == "waiting"
            assert co_b.stop_event(active).is_set()
        finally:
            release.set()
        with pytest.raises(ValueError, match="cancelled"):
            holding.result(timeout=5)
    assert handles[0].wait(timeout=5).excel_interface is False
    assert co_b._tasks[tid_b].dispatch_update is None
    permission = co_b.current_state(tid_b)[2]
    co_b.set_permissions(tid_b, expected_version=permission.version,
        excel_interface=True, excel_read_cells=active.cells)
    assert co_b.execute_read(issue(co_b, tid_b), read).cells


def test_m1_e_three_instances_six_tasks_do_not_create_wait_cycles_or_orphans():
    pairs = []
    for _ in range(3):
        co, tid, *_ = system()
        pairs.extend([(co, tid), (co, _another_task(co))])
    outer = [issue(co, tid) for co, tid in pairs]
    nested = [issue(co, tid) for co, tid in pairs]
    entered, stopped = Barrier(6), Barrier(6)
    handles, never = [], Mock()
    def callback(index, ref, stop):
        target_index = (index + 2) % len(pairs)
        target, tid = pairs[target_index]
        entered.wait(timeout=5)
        with pytest.raises(NestedDispatchBlocked):
            target.execute_read(nested[target_index], never)
        with pytest.raises(DispatchUpdatePending) as pending:
            target.set_permissions(tid, expected_version=outer[target_index].permission_version)
        handles.append(pending.value.update)
        stopped.wait(timeout=5)
        return ref.workbook, ref.sheet, context()
    workers = cyclic_workers([
        lambda index=i, authority=co: authority.execute_read(outer[index],
            lambda ref, stop: callback(index, ref, stop))
        for i, (co, tid) in enumerate(pairs)])
    for future, thread in workers:
        with pytest.raises(ValueError, match="cancelled"):
            future.result(timeout=5)
    joined(workers)
    never.assert_not_called()
    assert len(handles) == 6
    assert all(handle.wait(timeout=5).excel_interface is False for handle in handles)
    assert all(co._tasks[tid].dispatch_update is None for co, tid in pairs)


def test_m1_context_tracks_barrier_identity_not_just_task_uuid():
    co_a, tid_a, *_ = system()
    co_b = TaskCoordinator()
    # An isolated draft authority with an equal UUID must not look like the
    # currently held A barrier, or B's update would have no owner to finish it.
    co_b.register_task(TaskSpec(id=tid_a, instruction="Isolated equal-UUID draft"))
    def callback(ref, stop):
        permission = co_b.set_permissions(tid_a, expected_version=1)
        assert permission.version == 2
        assert co_b._tasks[tid_a].dispatch_update is None
        return ref.workbook, ref.sheet, context()
    assert co_a.execute_read(issue(co_a, tid_a), callback).cells
