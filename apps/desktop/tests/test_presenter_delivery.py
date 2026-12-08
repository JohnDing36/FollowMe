from fixtures.ports import Harness, ManualClock, ReplayPort
from followme_ui.application.dto import CommandReceipt, TaskCatalog, UiEvent, new_id, utc_now
from followme_ui.application.presenter import Presenter


def event(snapshot, sequence, kind="SNAPSHOT_AVAILABLE", **kwargs):
    data = dict(mode=snapshot.mode, backend_instance_id=snapshot.backend_instance_id, stream_id=snapshot.stream_id,
        sequence=sequence, event_id=new_id(), emitted_at=utc_now(), kind=kind, snapshot_revision=snapshot.revision)
    data.update(kwargs)
    return UiEvent(**data)


def setup(snapshot):
    clock, port = ManualClock(), ReplayPort()
    presenter = Presenter(port, clock=clock)
    presenter.start()
    port.snapshots[0].set_result(snapshot)
    return presenter, port, clock


def test_view_selection_does_not_activate_task():
    with Harness() as h:
        snapshot = h.snapshot()
        presenter, port, _ = setup(snapshot)
        second = snapshot.task_catalog.tasks[1].task_id
        presenter.select_task(second)
        assert presenter.state().selected_task_id == second
        assert presenter.state().snapshot.active_task.active_task_id == snapshot.active_task.active_task_id
        assert not port.submissions


def test_receipt_and_timeout_cannot_create_business_success_or_resubmit():
    with Harness() as h:
        presenter, port, clock = setup(h.snapshot())
        task_id = presenter.state().selected_task_id
        cid = presenter.send("REQUEST_TASK_END", task_id, {"requested_outcome": "FINISHED"})
        clock.value = 3.1
        presenter.check_health()
        presenter.check_health()
        assert not presenter.state().sensitive_visible
        assert port.queries == [cid]
        assert len(port.submissions) == 1
        port.submissions[0][1].set_result(CommandReceipt(client_command_id=cid, disposition="RECEIVED", mode="DEMO"))
        assert presenter.state().selected_task.backend_product_status.value == "in_progress"
        assert presenter.state().snapshot.verifications[0].status == "NOT_REQUESTED"


def test_heartbeat_does_not_refresh_business_projection():
    with Harness() as h:
        snapshot = h.snapshot()
        presenter, port, clock = setup(snapshot)
        clock.value = 6
        port.emit(event(snapshot, 1, "DELIVERY_CHANGED", reason_code="HEARTBEAT"))
        presenter.check_health()
        assert presenter.state().delivery_state == "STALE"
        assert not presenter.state().sensitive_visible
        assert presenter.send("REQUEST_HINT_NEXT", snapshot.active_task.active_task_id) is None


def test_invalidation_and_late_response_require_new_projection():
    with Harness() as h:
        old = h.snapshot()
        presenter, port, _ = setup(old)
        presenter.refresh()
        late = port.snapshots[-1]
        h.scene("SUM_CORRECT")
        current = h.snapshot()
        port.emit(event(current, 1, "SNAPSHOT_INVALIDATED"))
        assert not presenter.state().sensitive_visible
        late.set_result(old)
        assert not presenter.state().sensitive_visible
        port.snapshots[-1].set_result(current)
        assert presenter.state().sensitive_visible
        assert presenter.state().snapshot.revision == current.revision


def test_duplicate_and_out_of_order_notifications_are_ignored_gap_refreshes():
    with Harness() as h:
        snapshot = h.snapshot()
        presenter, port, _ = setup(snapshot)
        first = event(snapshot, 1)
        port.emit(first)
        port.snapshots[-1].set_result(snapshot)
        count = len(port.snapshots)
        port.emit(first)
        assert len(port.snapshots) == count
        port.emit(event(snapshot, 4))
        assert not presenter.state().sensitive_visible
        assert len(port.snapshots) == count + 1
        port.snapshots[-1].set_result(snapshot)


def test_retired_stream_cannot_restore_old_tasks_or_values():
    with Harness() as first, Harness() as second:
        old, fresh = first.snapshot(), second.snapshot()
        presenter, port, _ = setup(old)
        port.emit(event(fresh, 1))
        assert presenter.state().snapshot is None
        port.snapshots[-1].set_result(fresh)
        assert presenter.state().snapshot.backend_instance_id == fresh.backend_instance_id
        port.emit(event(old, 999))
        assert presenter.state().snapshot.backend_instance_id == fresh.backend_instance_id


def test_protocol_error_and_disconnection_mask_retained_projection():
    with Harness() as h:
        presenter, port, _ = setup(h.snapshot())
        raw = event(h.snapshot(), 1).model_dump()
        raw["kind"] = "UNKNOWN_SUCCESS"
        port.emit(raw)
        assert presenter.state().delivery_state == "UNAVAILABLE"
        assert not presenter.state().sensitive_visible
        presenter.refresh()
        port.snapshots[-1].set_exception(ConnectionError("private detail not for UI"))
        assert presenter.state().delivery_state == "DISCONNECTED"
        assert "private detail" not in presenter.state().notice


def test_partial_task_catalog_does_not_delete_local_selection():
    with Harness() as h:
        snapshot = h.snapshot()
        presenter, port, _ = setup(snapshot)
        second = snapshot.task_catalog.tasks[1].task_id
        presenter.select_task(second)
        partial = snapshot.model_copy(update={"revision": snapshot.revision + 1,
            "task_catalog": TaskCatalog(coverage="PARTIAL", tasks=(snapshot.task_catalog.tasks[0],))})
        presenter.refresh()
        port.snapshots[-1].set_result(partial)
        assert presenter.state().selected_task_id == second
        assert presenter.state().selected_task is None


def test_read_complete_and_stopped_source_labels_do_not_complete_task():
    with Harness() as h:
        snapshot = h.snapshot()
        sample = snapshot.context[0].model_copy(update={"completeness_code": "complete", "source_status": "STOPPED"})
        snapshot = snapshot.model_copy(update={"context": (sample,)})
        presenter, _, _ = setup(snapshot)
        assert presenter.state().selected_task.backend_product_status.value == "in_progress"


def test_bad_receipt_masks_existing_projection_instead_of_accepting_success():
    with Harness() as h:
        presenter, port, _ = setup(h.snapshot())
        cid = presenter.send("REQUEST_HINT_NEXT", presenter.state().selected_task_id)
        port.submissions[0][1].set_result({"client_command_id": cid, "disposition": "RECEIVED", "mode": "DEMO", "authorized": True})
        assert not presenter.state().sensitive_visible
        assert presenter.state().selected_task.backend_product_status.value == "in_progress"
