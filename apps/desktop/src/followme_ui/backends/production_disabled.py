"""Exact presentation contract, with no real connection and no demo fallback."""
from pydantic import ValidationError

from ..application.dto import (
    ActiveTaskView, CommandProgressView, CommandReceipt, DeliveryView, FactView,
    INTENTS, IntentAvailability, PermissionView, TaskCatalog, UiEvent, UiSnapshot,
    new_id, parse_command, utc_now,
)
from ..application.port import SerialDelivery


class ProductionDisabledBackend(SerialDelivery):
    def __init__(self):
        super().__init__()
        self._instance, self._stream = new_id(), new_id()
        self._sequence = 0

    def open(self):
        def operation():
            self._sequence += 1
            self._deliver(UiEvent(mode="PRODUCTION", backend_instance_id=self._instance, stream_id=self._stream,
                sequence=self._sequence, event_id=new_id(), emitted_at=utc_now(), kind="DELIVERY_CHANGED",
                snapshot_revision=0, reason_code="BACKEND_UNAVAILABLE"))
        return self._schedule(operation)

    def get_snapshot(self):
        return self._schedule(self._build_snapshot)

    def _build_snapshot(self):
        unknown = FactView(knowledge="UNAVAILABLE", source_domain="production.not-connected", source_ref="unavailable",
            as_of=utc_now(), reason_code="BACKEND_UNAVAILABLE")
        return UiSnapshot(mode="PRODUCTION", backend_instance_id=self._instance, stream_id=self._stream, revision=0,
            as_of=utc_now(), delivery=DeliveryView(state="UNAVAILABLE", reason_code="BACKEND_UNAVAILABLE"),
            task_catalog=TaskCatalog(coverage="UNAVAILABLE", reason="正式任务服务尚未接入"),
            active_task=ActiveTaskView(knowledge="UNAVAILABLE"),
            permissions=tuple(PermissionView(resource_ref="unavailable", permission_kind=kind,
                permission_fact=unknown, revoke_progress=unknown, display_reason="正式后端未接入，不能确认权限")
                for kind in ("SCREEN", "EXCEL_INTERFACE", "CLOUD_TRANSFER", "PROJECT_MEMORY")),
            context=(), alerts=(), guidance=(), verifications=(),
            available_intents=tuple(IntentAvailability(kind=kind, available=False, reason_code="BACKEND_UNAVAILABLE") for kind in INTENTS),
            pending_commands=(), demo_notice=None)

    def submit(self, raw):
        def operation():
            try:
                command = parse_command(raw)
            except (ValidationError, ValueError, TypeError):
                return CommandReceipt(client_command_id="invalid-command", disposition="REJECTED", reason_code="INVALID_COMMAND", mode="PRODUCTION")
            return CommandReceipt(client_command_id=command.client_command_id, disposition="UNSUPPORTED", reason_code="BACKEND_UNAVAILABLE", mode="PRODUCTION")
        return self._schedule(operation)

    def query_command(self, command_id):
        return self._schedule(lambda: CommandProgressView(client_command_id=command_id, operation_id=None,
            status="UNSUPPORTED", reason_code="BACKEND_UNAVAILABLE"))

    def close(self):
        return self._schedule(self._close_delivery)
