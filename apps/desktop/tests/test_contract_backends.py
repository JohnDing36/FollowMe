import pytest
from pydantic import ValidationError

from followme_ui.application.dto import (
    COMMAND_ADAPTER, CommandReceipt, FactView, UiEvent, UiSnapshot,
    make_command, utc_now,
)
from followme_ui.backends.demo import DemoBackend
from followme_ui.backends.production_disabled import ProductionDisabledBackend


@pytest.fixture(params=[DemoBackend, ProductionDisabledBackend], ids=["demo", "production-disabled"])
def backend(request):
    port = request.param()
    events = []
    detach = port.subscribe(events.append)
    port.open().result(5)
    yield port, events
    detach()
    port.close().result(5)
    port.shutdown()


def test_same_port_snapshot_event_serialization_and_detach(backend):
    port, events = backend
    snapshot = port.get_snapshot().result(5)
    assert UiSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    assert events and all(UiEvent.model_validate_json(e.model_dump_json()) == e for e in events)
    assert all(e.backend_instance_id == snapshot.backend_instance_id for e in events)
    assert port.query_command("unknown").result(5).status in ("UNKNOWN", "UNSUPPORTED")
    with pytest.raises(ValidationError):
        snapshot.mode = "PRODUCTION"
    assert type(snapshot.permissions) is tuple
    assert all(type(p.permission_fact) is FactView for p in snapshot.permissions)


def test_same_command_and_receipt_contract(backend):
    port, _ = backend
    snapshot = port.get_snapshot().result(5)
    command = make_command("CREATE_TASK_INTENT", payload={"goal_text": "合成任务"})
    assert COMMAND_ADAPTER.validate_json(command.model_dump_json()) == command
    receipt = port.submit(command).result(5)
    assert CommandReceipt.model_validate_json(receipt.model_dump_json()) == receipt
    assert receipt.mode == snapshot.mode
    assert receipt.disposition == ("RECEIVED" if snapshot.mode == "DEMO" else "UNSUPPORTED")
    assert "completed" not in receipt.model_dump()
    assert "authorized" not in receipt.model_dump()


@pytest.mark.parametrize("field,value", [
    ("authorized", True), ("completed", True), ("capability", object()),
    ("consumer_epoch", 99), ("trusted", True), ("mode", "DEMO"),
])
def test_command_injection_has_no_business_effect(backend, field, value):
    port, _ = backend
    before = port.get_snapshot().result(5)
    raw = make_command("CREATE_TASK_INTENT", payload={"goal_text": "不得创建"}).model_dump()
    raw[field] = value
    receipt = port.submit(raw).result(5)
    after = port.get_snapshot().result(5)
    assert receipt.disposition == "REJECTED"
    assert tuple(t.task_id for t in after.task_catalog.tasks) == tuple(t.task_id for t in before.task_catalog.tasks)
    assert tuple(p.permission_fact.value for p in after.permissions) == tuple(p.permission_fact.value for p in before.permissions)


@pytest.mark.parametrize("payload", [{"goal_text": " "}, {"goal_text": 1}, {"goal_text": "x", "confirmed_by": "user"}])
def test_strict_input_types_and_extra_payload(backend, payload):
    port, _ = backend
    receipt = port.submit({"kind": "CREATE_TASK_INTENT", "payload": payload}).result(5)
    assert receipt.disposition == "REJECTED"


def test_unknown_fact_cannot_assert_success():
    with pytest.raises(ValidationError):
        FactView(knowledge="UNKNOWN", source_domain="fixture", source_ref="x", value=True, as_of=utc_now())


def test_nested_data_copy_cannot_mutate_authority(backend):
    port, _ = backend
    original = port.get_snapshot().result(5)
    detached = original.model_dump()
    parsed = UiSnapshot.model_validate(detached)
    detached["permissions"][0]["permission_fact"]["value"] = "GRANTED_BY_UI"
    assert parsed.permissions[0].permission_fact.value != "GRANTED_BY_UI"
    assert port.get_snapshot().result(5).permissions[0].permission_fact.value != "GRANTED_BY_UI"


def test_event_cannot_carry_read_value_or_capability(backend):
    _, events = backend
    raw = events[0].model_dump()
    raw["observation"] = {"value": 300}
    with pytest.raises(ValidationError):
        UiEvent.model_validate(raw)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, -1])
def test_revision_is_a_strict_finite_nonnegative_counter(backend, bad):
    port, _ = backend
    raw = port.get_snapshot().result(5).model_dump()
    raw["revision"] = bad
    with pytest.raises(ValidationError):
        UiSnapshot.model_validate(raw)


def test_production_disabled_has_no_success_or_demo_content():
    port = ProductionDisabledBackend()
    try:
        port.open().result(5)
        snapshot = port.get_snapshot().result(5)
        assert snapshot.mode == "PRODUCTION" and snapshot.demo_notice is None
        assert snapshot.delivery.state == "UNAVAILABLE"
        assert not snapshot.task_catalog.tasks and not snapshot.context
        assert not snapshot.guidance and not snapshot.verifications and not snapshot.alerts
        assert all(p.permission_fact.knowledge == "UNAVAILABLE" and p.permission_fact.value is None for p in snapshot.permissions)
        assert not any(i.available for i in snapshot.available_intents)
    finally:
        port.close().result(5)
        port.shutdown()
