"""Display projections and user intents; never authorization credentials or UDC."""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Annotated, Literal, TypeAlias
from uuid import uuid4

from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt,
    StrictStr, TypeAdapter, model_validator,
)

VERSION = "followme.ui/0.2"
Mode = Literal["DEMO", "PRODUCTION", "EXCEL_DEMO"]
Knowledge = Literal["KNOWN", "UNKNOWN", "UNAVAILABLE"]
DeliveryState = Literal["CONNECTING", "READY", "STALE", "DISCONNECTED", "UNAVAILABLE"]
PermissionKind = Literal["SCREEN", "EXCEL_INTERFACE", "CLOUD_TRANSFER", "PROJECT_MEMORY"]
IntentKind = Literal[
    "REQUEST_STOP_GUIDANCE", "DISMISS_ALERT_INTENT",
    "CREATE_TASK_INTENT", "ACTIVATE_TASK_INTENT", "RESUME_TASK_INTENT",
    "REQUEST_HINT_NEXT", "REQUEST_GUIDE_NEXT", "REQUEST_GUIDE_CURRENT",
    "REQUEST_DYNAMIC_GUIDANCE", "ASK_QUESTION", "REPORT_STEP_ACTION",
    "REQUEST_VERIFICATION", "REQUEST_TASK_END", "REQUEST_PERMISSION_FLOW",
]
INTENTS: tuple[str, ...] = (
    "REQUEST_STOP_GUIDANCE", "DISMISS_ALERT_INTENT",
    "CREATE_TASK_INTENT", "ACTIVATE_TASK_INTENT", "RESUME_TASK_INTENT",
    "REQUEST_HINT_NEXT", "REQUEST_GUIDE_NEXT", "REQUEST_GUIDE_CURRENT",
    "REQUEST_DYNAMIC_GUIDANCE", "ASK_QUESTION", "REPORT_STEP_ACTION",
    "REQUEST_VERIFICATION", "REQUEST_TASK_END", "REQUEST_PERMISSION_FLOW",
)


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("Text must not be blank")
    return value


Text = Annotated[StrictStr, Field(min_length=1, max_length=8000), AfterValidator(_not_blank)]
Id = Annotated[StrictStr, Field(min_length=1, max_length=160), AfterValidator(_not_blank)]
Counter = Annotated[StrictInt, Field(ge=0)]


def _aware(value: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("UTC metadata requires a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


Timestamp = Annotated[StrictStr, AfterValidator(_aware)]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid4())


def _check_plain(value: object, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError("DTO nesting limit exceeded")
    if type(value) in (str, bool, int, type(None)):
        return
    if type(value) is float:
        if not isfinite(value):
            raise ValueError("Non-finite data is forbidden")
        return
    if isinstance(value, UiModel) and type(value).__module__ == __name__:
        for child in value.__dict__.values():
            _check_plain(child, depth + 1)
        return
    if type(value) in (tuple, list):
        for child in value:
            _check_plain(child, depth + 1)
        return
    if type(value) is dict:
        for key, child in value.items():
            if type(key) is not str:
                raise ValueError("Only text keys are allowed")
            _check_plain(child, depth + 1)
        return
    raise ValueError("Only explicit UI DTOs and plain data are allowed")


def _detached_sequences(value):
    # A before-validator receives JSON arrays as Python lists. Normalize only
    # containers; scalar strictness and all fixed schemas remain enforced.
    if type(value) in (tuple, list):
        return tuple(_detached_sequences(child) for child in value)
    if type(value) is dict:
        return {key: _detached_sequences(child) for key, child in value.items()}
    return value


class UiModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False,
        revalidate_instances="always", validate_default=True,
    )

    @model_validator(mode="before")
    @classmethod
    def plain_data(cls, value):
        _check_plain(value)
        return _detached_sequences(value)


class FactView(UiModel):
    knowledge: Knowledge
    source_domain: Text
    source_ref: Id
    raw_code: Text | None = None
    value: StrictStr | StrictBool | None = None
    as_of: Timestamp
    reason_code: Text | None = None

    @model_validator(mode="after")
    def no_unknown_value(self):
        if self.knowledge != "KNOWN" and self.value is not None:
            raise ValueError("Unknown facts cannot assert a value")
        return self


class DeliveryView(UiModel):
    state: DeliveryState
    last_received_at: Timestamp | None = None
    reason_code: Text | None = None


class TaskView(UiModel):
    task_id: Id
    goal_text: Text
    backend_product_status: FactView
    backend_end_outcome: FactView
    progress_text: Text
    needs_reverification: FactView
    scope_summary: Text
    source_task_revision_version: Counter | None = None
    source_permission_version: Counter | None = None
    as_of: Timestamp


class TaskCatalog(UiModel):
    coverage: Literal["COMPLETE", "PARTIAL", "UNAVAILABLE"]
    tasks: tuple[TaskView, ...] = ()
    reason: Text | None = None


class ActiveTaskView(UiModel):
    knowledge: Knowledge
    active_task_id: Id | None = None

    @model_validator(mode="after")
    def unknown_is_not_active(self):
        if self.knowledge != "KNOWN" and self.active_task_id is not None:
            raise ValueError("Unknown active task must not carry an ID")
        return self


class PermissionView(UiModel):
    resource_ref: Id
    permission_kind: PermissionKind
    permission_fact: FactView
    source_permission_version: Counter | None = None
    revoke_progress: FactView
    display_reason: Text


class ObservationSummary(UiModel):
    observation_ref: Id
    result_ref: Id | None = None
    payload_kind: Literal["legacy_udc_snapshot", "value2_scalar_v1", "demo_fixture", "unsupported"]
    target_label: Text
    display_value: Text | None = None
    completeness_code: Text
    source_status: Text
    trusted_excel_source: Literal[False] | None = None
    unobserved_fields: tuple[Text, ...] = ()
    semantic_certainty: Text
    freshness_text: Text
    source_time_window: Text


class IssueRef(UiModel):
    issue_id: Id
    occurrence_id: Id


class IssueEvidenceRef(UiModel):
    issue_ref: IssueRef
    evidence_revision: Counter


class AlertContextRef(IssueEvidenceRef):
    alert_id: Id


class AlertPresentationView(UiModel):
    decision_fact: FactView
    notice_id: Id | None = None
    guidance_session_id: Id | None = None

    @model_validator(mode="after")
    def coherent(self):
        value = self.decision_fact.value
        if self.decision_fact.knowledge == "KNOWN":
            if value not in ("PRIMARY", "IN_GUIDANCE", "QUIET", "RESOLVED"):
                raise ValueError("Unknown alert decision")
            if value == "PRIMARY" and self.notice_id is None:
                raise ValueError("Primary alert needs notice")
            if value == "IN_GUIDANCE" and self.guidance_session_id is None:
                raise ValueError("Guided alert needs session")
        return self


class GuidanceSessionView(UiModel):
    task_id: Id
    session_id: Id | None
    session_revision: Counter | None
    state_fact: FactView
    end_reason_fact: FactView
    handled_issues: tuple[IssueEvidenceRef, ...] = ()

    @model_validator(mode="after")
    def coherent(self):
        if self.state_fact.knowledge == "KNOWN":
            if self.state_fact.value not in ("IDLE", "ACTIVE", "STOPPING", "STOPPED"):
                raise ValueError("Unknown guidance state")
            if self.state_fact.value != "IDLE" and (self.session_id is None or self.session_revision is None):
                raise ValueError("Session identity required")
        return self


class AlertView(UiModel):
    issue_ref: IssueRef
    evidence_revision: Counter
    presentation: AlertPresentationView
    alert_id: Id
    task_id: Id
    severity: Literal["INFO", "WARNING", "ERROR"]
    location_text: Text | None
    location_knowledge: Knowledge
    reason_text: Text
    impact_text: Text
    suggested_action_text: Text
    evidence_refs: tuple[Id, ...]
    analysis_origin: Text
    analysis_as_of: Timestamp
    evidence_scope_text: Text


class StepView(UiModel):
    step_id: Id
    title: Text
    detail: Text
    user_action_hint: Text
    verification_hint: Text
    status_fact: FactView


class GuidanceView(UiModel):
    session_id: Id | None = None
    guidance_id: Id
    task_id: Id
    mode: Literal["HINT_NEXT", "GUIDE_NEXT", "GUIDE_CURRENT", "DYNAMIC_GOAL"]
    small_goal: Text
    steps: tuple[StepView, ...]
    current_step_id: Id | None
    progress_text: Text
    status_fact: FactView
    evidence_refs: tuple[Id, ...]


class VerificationView(UiModel):
    verification_id: Id
    task_id: Id
    status: Literal["NOT_REQUESTED", "PENDING", "PASSED", "FAILED", "INCONCLUSIVE", "UNAVAILABLE"]
    summary: Text
    evidence_refs: tuple[Id, ...]
    coverage_text: Text
    checked_at: Timestamp | None
    analysis_origin: Text
    task_outcome_ref: Id | None = None


class CommandProgressView(UiModel):
    client_command_id: Id
    operation_id: Id | None
    status: Literal["RECEIVED", "WAITING", "APPLIED", "REJECTED", "UNKNOWN", "UNSUPPORTED"]
    reason_code: Text | None = None


class IntentAvailability(UiModel):
    kind: IntentKind
    available: StrictBool
    reason_code: Text | None = None


class UiSnapshot(UiModel):
    contract_version: Literal["followme.ui/0.2"] = VERSION
    guidance_sessions: tuple[GuidanceSessionView, ...] = ()
    mode: Mode
    backend_instance_id: Id
    stream_id: Id
    revision: Counter
    as_of: Timestamp
    delivery: DeliveryView
    task_catalog: TaskCatalog
    active_task: ActiveTaskView
    permissions: tuple[PermissionView, ...]
    context: tuple[ObservationSummary, ...]
    alerts: tuple[AlertView, ...]
    guidance: tuple[GuidanceView, ...]
    verifications: tuple[VerificationView, ...]
    available_intents: tuple[IntentAvailability, ...]
    pending_commands: tuple[CommandProgressView, ...]
    demo_notice: Text | None = None

    @model_validator(mode="after")
    def separate_modes(self):
        sessions = {s.session_id: s for s in self.guidance_sessions if s.session_id is not None}
        if len({s.task_id for s in self.guidance_sessions}) != len(self.guidance_sessions):
            raise ValueError("Only one current session projection per task")
        primary_tasks = set()
        for alert in self.alerts:
            decision = alert.presentation.decision_fact.value
            if decision == "PRIMARY":
                if alert.task_id in primary_tasks:
                    raise ValueError("Only one primary alert per task")
                primary_tasks.add(alert.task_id)
            if decision == "IN_GUIDANCE":
                session = sessions.get(alert.presentation.guidance_session_id)
                expected = IssueEvidenceRef(issue_ref=alert.issue_ref, evidence_revision=alert.evidence_revision)
                if not session or session.task_id != alert.task_id or session.state_fact.value != "ACTIVE" or expected not in session.handled_issues:
                    raise ValueError("Guidance must handle this exact issue and evidence")
        for guide in self.guidance:
            if guide.session_id is not None:
                session = sessions.get(guide.session_id)
                if not session or session.task_id != guide.task_id or session.state_fact.value != "ACTIVE":
                    raise ValueError("Plan must belong to active session")
        if (self.mode in ("DEMO", "EXCEL_DEMO")) != (self.demo_notice is not None):
            raise ValueError("DEMO content requires an explicit mode notice")
        if self.task_catalog.coverage == "COMPLETE":
            ids = tuple(task.task_id for task in self.task_catalog.tasks)
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate task projections")
            active = self.active_task.active_task_id
            if active is not None and active not in ids:
                raise ValueError("Active task is missing from the complete catalog")
        return self


class UiEvent(UiModel):
    contract_version: Literal["followme.ui/0.2"] = VERSION
    mode: Mode
    backend_instance_id: Id
    stream_id: Id
    sequence: Annotated[StrictInt, Field(ge=1)]
    event_id: Id
    emitted_at: Timestamp
    kind: Literal[
        "SNAPSHOT_AVAILABLE", "SNAPSHOT_INVALIDATED", "ALERT_AVAILABLE",
        "GUIDANCE_CHANGED", "VERIFICATION_AVAILABLE", "COMMAND_PROGRESS", "DELIVERY_CHANGED",
    ]
    task_id: Id | None = None
    ref_id: Id | None = None
    snapshot_revision: Counter | None = None
    correlation_id: Id | None = None
    reason_code: Text | None = None


class ViewRef(UiModel):
    backend_instance_id: Id
    stream_id: Id
    revision: Counter


class EmptyPayload(UiModel):
    pass


class GoalPayload(UiModel):
    goal_text: Text


class StepPayload(UiModel):
    step_id: Id | None = None
    origin_alert_ref: AlertContextRef | None = None


class StopPayload(UiModel):
    guidance_session_id: Id
    observed_session_revision: Counter


class DismissPayload(AlertContextRef):
    notice_id: Id
    feedback: Literal["DISMISS_CURRENT"]



class DynamicPayload(UiModel):
    small_goal_text: Text


class QuestionPayload(UiModel):
    text: Text


class ReportPayload(UiModel):
    guidance_id: Id
    step_id: Id
    report_text: Text | None = None


class VerifyPayload(UiModel):
    guidance_id: Id | None = None


class EndPayload(UiModel):
    requested_outcome: Literal["FINISHED", "INTERRUPTED", "UNFINISHED"]
    reason_text: Text | None = None


class PermissionPayload(UiModel):
    permission_kind: PermissionKind
    resource_ref: Id
    flow_kind: Literal["VIEW", "REVOKE_ONE"]


class CommandBase(UiModel):
    contract_version: Literal["followme.ui/0.2"] = VERSION
    client_command_id: Id = Field(default_factory=new_id)
    task_id: Id | None = None
    expected_view_ref: ViewRef | None = None

    @model_validator(mode="after")
    def scoped_task(self):
        if self.kind != "CREATE_TASK_INTENT" and self.task_id is None:
            raise ValueError("A task-scoped intent needs a task ID")
        if self.kind == "CREATE_TASK_INTENT" and self.task_id is not None:
            raise ValueError("Task creation does not accept a caller task ID")
        return self


class CreateCommand(CommandBase):
    kind: Literal["CREATE_TASK_INTENT"]
    payload: GoalPayload


class TaskCommand(CommandBase):
    kind: Literal["ACTIVATE_TASK_INTENT", "RESUME_TASK_INTENT", "REQUEST_HINT_NEXT", "REQUEST_GUIDE_NEXT"]
    payload: EmptyPayload = Field(default_factory=EmptyPayload)


class CurrentCommand(CommandBase):
    kind: Literal["REQUEST_GUIDE_CURRENT"]
    payload: StepPayload = Field(default_factory=StepPayload)


class DynamicCommand(CommandBase):
    kind: Literal["REQUEST_DYNAMIC_GUIDANCE"]
    payload: DynamicPayload


class AskCommand(CommandBase):
    kind: Literal["ASK_QUESTION"]
    payload: QuestionPayload


class ReportCommand(CommandBase):
    kind: Literal["REPORT_STEP_ACTION"]
    payload: ReportPayload


class VerifyCommand(CommandBase):
    kind: Literal["REQUEST_VERIFICATION"]
    payload: VerifyPayload = Field(default_factory=VerifyPayload)


class EndCommand(CommandBase):
    kind: Literal["REQUEST_TASK_END"]
    payload: EndPayload


class PermissionCommand(CommandBase):
    kind: Literal["REQUEST_PERMISSION_FLOW"]
    payload: PermissionPayload


class StopCommand(CommandBase):
    kind: Literal["REQUEST_STOP_GUIDANCE"]
    payload: StopPayload


class DismissCommand(CommandBase):
    kind: Literal["DISMISS_ALERT_INTENT"]
    payload: DismissPayload


UiCommand: TypeAlias = Annotated[
    CreateCommand | TaskCommand | CurrentCommand | DynamicCommand | AskCommand |
    ReportCommand | VerifyCommand | EndCommand | PermissionCommand | StopCommand | DismissCommand,
    Field(discriminator="kind"),
]
COMMAND_ADAPTER = TypeAdapter(UiCommand)


def parse_command(value: object) -> UiCommand:
    _check_plain(value)
    return COMMAND_ADAPTER.validate_python(value)


def make_command(kind: str, task_id: str | None = None, payload: dict | None = None,
                 view: ViewRef | None = None, command_id: str | None = None) -> UiCommand:
    return parse_command({
        "kind": kind, "task_id": task_id, "payload": payload or {},
        "expected_view_ref": view, "client_command_id": command_id or new_id(),
    })


class CommandReceipt(UiModel):
    client_command_id: Id
    operation_id: Id | None = None
    disposition: Literal["RECEIVED", "REJECTED", "UNSUPPORTED"]
    reason_code: Text | None = None
    next_query_ref: Id | None = None
    mode: Mode


class UiError(UiModel):
    code: Text
    correlation_id: Id = Field(default_factory=new_id)
    safe_display_key: Text
    retry_hint: Literal["NEVER", "QUERY_SAME_OPERATION", "AFTER_STATE_REFRESH"]
    operation_ref: Id | None = None


class PortError(RuntimeError):
    def __init__(self, error: UiError):
        self.error = error
        super().__init__(error.code)
