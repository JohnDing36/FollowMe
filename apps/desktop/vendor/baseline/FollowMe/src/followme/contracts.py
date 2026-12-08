"""Unified Data Contract v0.1. No Excel/COM dependencies or side effects."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import (
    AfterValidator, AwareDatetime, BaseModel, BeforeValidator, ConfigDict,
    Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator,
    model_validator,
)


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


def _timestamp_input(value):
    if type(value) not in (str, datetime):
        raise ValueError("Timestamps must be aware ISO 8601 text or datetime")
    return value


Timestamp = Annotated[AwareDatetime, BeforeValidator(_timestamp_input), AfterValidator(_utc)]
Text = Annotated[StrictStr, Field(min_length=1), AfterValidator(
    lambda value: value if value.strip() else _invalid_text())]


def _invalid_text():
    raise ValueError("Text must not be blank")


def _plain(value):
    """Reject unknown objects without inspecting attributes or calling str()."""
    if type(value) in (str, bool, int, float, type(None), UUID, datetime):
        return value
    if issubclass(type(value), Contract):
        return value
    if type(value) in (tuple, list):
        for item in value:
            _plain(item)
        return value
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("Only string dictionary keys are allowed")
            _plain(item)
        return value
    raise ValueError("Only protocol models and plain data are allowed; COM is forbidden")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False,
                              revalidate_instances="always", validate_default=True)
    schema_version: Literal["0.1"] = "0.1"

    @model_validator(mode="before")
    @classmethod
    def plain_only(cls, value):
        return _plain(value)


class Record(Contract):
    id: UUID = Field(default_factory=uuid4)
    created_at: Timestamp = Field(default_factory=lambda: datetime.now(timezone.utc))


class CellRef(Contract):
    """Session-bound names, not persistent Excel document identity."""
    workbook: Text
    sheet: Text
    address: StrictStr

    @field_validator("address")
    @classmethod
    def a1(cls, value):
        match = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})", value)
        if match is None:
            raise ValueError("Only a single A1 cell address is supported")
        letters, row = match.groups()
        column = 0
        for char in letters.upper():
            column = column * 26 + ord(char) - 64
        if column > 16384 or int(row) > 1048576:
            raise ValueError("Address exceeds Excel worksheet bounds")
        return f"{letters.upper()}{row}"


def _deduplicate(cells):
    return tuple(sorted(set(cells), key=lambda c: (c.workbook, c.sheet, c.address)))


Cells = Annotated[tuple[CellRef, ...], AfterValidator(_deduplicate)]
NonemptyCells = Annotated[Cells, AfterValidator(
    lambda cells: cells if cells else _empty_scope())]


def _empty_scope():
    raise ValueError("At least one cell is required")


class ScopeProposal(Record):
    task_id: UUID
    cells: NonemptyCells
    # Fixed read envelope for this proposal, shared by ALL its reads/snapshots.
    initial_read_cells: Cells = ()
    result_candidates: Cells = ()

    @model_validator(mode="after")
    def budget(self):
        if len(self.initial_read_cells) > 200:
            raise ValueError("Initial proposal reads may cover at most 200 unique cells")
        if not set(self.initial_read_cells) <= set(self.cells):
            raise ValueError("Proposal reads must be within proposed scope")
        return self


class ScopeRevision(Record):
    task_id: UUID
    proposal_id: UUID
    previous_revision_id: UUID | None = None
    cells: NonemptyCells
    result_location: CellRef | None = None
    result_location_source: Literal["user_direct", "ai_candidate"] | None = None

    @model_validator(mode="after")
    def location_source(self):
        if (self.result_location is None) != (self.result_location_source is None):
            raise ValueError("Result location and explicit source must be supplied together")
        return self

    def fingerprint(self) -> str:
        data = self.model_dump(mode="json")
        return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":")).encode("utf-8")).hexdigest()


class ProposalReview(Record):
    task_id: UUID
    proposal_id: UUID
    proposal_fingerprint: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    reviewed_by: Text
    outcome: Literal["accepted", "rejected"] = "accepted"


class ScopeConfirmation(Record):
    task_id: UUID
    revision_id: UUID
    revision_fingerprint: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    confirmed_by: Text
    # Confirmation covers the selected result location, never permission to write.
    result_location_confirmed: StrictBool = False
    review_id: UUID | None = None


class TaskSpec(Record):
    instruction: Text
    proposal: ScopeProposal | None = None
    revision: ScopeRevision | None = None
    confirmation: ScopeConfirmation | None = None
    review: ProposalReview | None = None

    @model_validator(mode="after")
    def linked(self):
        revision, confirmation = self.revision, self.confirmation
        if self.review is not None:
            review = self.review
            if (self.proposal is None or review.task_id != self.id
                    or review.proposal_id != self.proposal.id
                    or review.proposal_fingerprint != proposal_fingerprint(self.proposal)
                    or review.outcome != "accepted"):
                raise ValueError("An accepted review must bind the exact proposal")
            if confirmation is not None and (
                    confirmation.review_id != review.id or confirmation.created_at < review.created_at):
                raise ValueError("Confirmation must follow and bind the exact accepted review")
        if self.proposal is not None:
            if self.proposal.task_id != self.id:
                raise ValueError("Proposal belongs to another task")
            if revision is not None:
                if revision.proposal_id != self.proposal.id:
                    raise ValueError("Revision must reference the attached proposal")
                if not set(revision.cells) <= set(self.proposal.cells):
                    raise ValueError("Revision exceeds the reviewed proposal scope")
                if (revision.result_location_source == "ai_candidate"
                        and revision.result_location not in self.proposal.result_candidates):
                    raise ValueError("AI result location must be one of the reviewed candidates")
        if revision is not None and revision.task_id != self.id:
            raise ValueError("Revision belongs to another task")
        if confirmation is not None:
            if (revision is None or confirmation.task_id != self.id
                    or confirmation.revision_id != revision.id
                    or confirmation.revision_fingerprint != revision.fingerprint()):
                raise ValueError("Confirmation must bind the exact revision content")
            if confirmation.created_at < revision.created_at:
                raise ValueError("Confirmation predates revision")
            if revision.result_location is not None and not confirmation.result_location_confirmed:
                raise ValueError("Selected result location must be explicitly confirmed")
        return self

    def require_monitoring(self):
        # Public checks must also reject unchecked model_copy/model_construct data.
        TaskSpec.model_validate(self)._require_monitoring_fields()

    def _require_monitoring_fields(self):
        # Only for a TaskSpec already validated by Pydantic in this operation.
        if self.proposal is None:
            raise ValueError("Task monitoring requires the actual reviewed proposal")
        if self.review is None:
            raise ValueError("Task monitoring requires the accepted review record")
        if self.revision is None or self.confirmation is None:
            raise ValueError("Task monitoring requires a confirmed ScopeRevision")
        if self.revision.result_location is None:
            raise ValueError("Propose and confirm a result location before monitoring")

    def revise(self, revision: ScopeRevision, proposal: ScopeProposal | None = None) -> TaskSpec:
        if self.revision is not None and (
                revision.id == self.revision.id or
                revision.previous_revision_id != self.revision.id):
            raise ValueError("A change requires a new linked revision")
        return TaskSpec(id=self.id, created_at=self.created_at,
                        instruction=self.instruction, revision=revision,
                        proposal=proposal or self.proposal)


class PermissionContext(Record):
    task_id: UUID
    version: Annotated[StrictInt, Field(ge=1)] = 1
    excel_interface: StrictBool = False
    excel_read_cells: Cells = ()
    # Optional workbook-scoped authorization (outer layer). When all three are set,
    # reads are allowed for any cell of this exact work object; identity must include
    # a live instance and a file stamp so same-name/another-instance/replaced files are
    # NOT accepted. When absent, the strict per-cell envelope above applies unchanged.
    excel_workbook_key: StrictStr | None = None
    excel_workbook_instance: StrictStr | None = None
    excel_workbook_stamp: StrictStr | None = None
    screen_reading: StrictBool = False
    cloud_transfer: StrictBool = False
    project_memory: StrictBool = False

    def require_cloud_transfer(self):
        if not self.cloud_transfer:
            raise ValueError("Cloud transfer requires independent authorization")

    def require_write(self):
        raise ValueError("Excel is read-only; result confirmation never permits writing")


class ReadRequest(Record):
    task: TaskSpec
    permissions: PermissionContext
    phase: Literal["scope_proposal", "task_monitoring"]
    proposal: ScopeProposal | None = None
    cells: NonemptyCells
    task_revision_version: Annotated[StrictInt, Field(ge=0)] = 0
    permission_version: Annotated[StrictInt, Field(ge=1)] = 1
    exploration_budget_id: UUID | None = None

    @model_validator(mode="after")
    def authorized(self):
        if self.permissions.task_id != self.task.id:
            raise ValueError("Permissions belong to another task")
        if self.permission_version != self.permissions.version:
            raise ValueError("Request permission version disagrees with permission context")
        if not self.permissions.excel_interface:
            raise ValueError("Excel interface permission is required")
        wb = (self.permissions.excel_workbook_key,
              self.permissions.excel_workbook_instance,
              self.permissions.excel_workbook_stamp)
        if any(v is not None for v in wb) and not all(v is not None for v in wb):
            raise ValueError("Incomplete workbook scope must be rejected")
        workbook_scoped = all(v is not None for v in wb)
        if workbook_scoped:
            from pathlib import Path as _P
            def _norm(value):
                try:
                    return str(_P(value).resolve()).casefold()
                except Exception:
                    return str(value).casefold()
            if any(_norm(cell.workbook) != self.permissions.excel_workbook_key
                   for cell in self.cells):
                raise ValueError("Read outside authorized workbook")
        else:
            if not set(self.cells) <= set(self.permissions.excel_read_cells):
                raise ValueError("Read exceeds Excel permission envelope")
        if self.phase == "task_monitoring":
            # Nested TaskSpec validation (including linked) already ran here.
            self.task._require_monitoring_fields()
            if self.proposal is not None:
                raise ValueError("Monitoring must reference revision, not proposal")
            if workbook_scoped:
                if self.task.revision is None:
                    raise ValueError("Workbook read requires a confirmed revision")
            elif not set(self.cells) <= set(self.task.revision.cells):
                raise ValueError("Read exceeds the task revision or proposal read envelope")
        else:
            if self.proposal is None or self.proposal.task_id != self.task.id:
                raise ValueError("Proposal reads require a task-linked proposal")
            if not set(self.cells) <= set(self.proposal.initial_read_cells):
                raise ValueError("Read exceeds the task revision or proposal read envelope")
        return self


Scalar = StrictStr | StrictBool | StrictInt | StrictFloat | None


class CellData(Contract):
    ref: CellRef
    cell_type: Literal["blank", "text", "boolean", "number", "date_time", "error"]
    value: Scalar
    has_formula: StrictBool
    formula: StrictStr | None
    is_error: StrictBool
    error_text: StrictStr | None = None
    value2_raw: Scalar
    display_text: StrictStr

    @model_validator(mode="after")
    def consistent(self):
        kind, value = self.cell_type, self.value
        valid = {"blank": value is None, "error": value is None,
                 "text": type(value) is str, "boolean": type(value) is bool,
                 "number": type(value) in (int, float), "date_time": type(value) is str}
        if not valid[kind] or self.is_error != (kind == "error"):
            raise ValueError("Cell type and value/error flag disagree")
        if (self.error_text is not None) != self.is_error:
            raise ValueError("Error text must be present exactly for error cells")
        if self.has_formula != (self.formula is not None):
            raise ValueError("Formula flag and text disagree")
        if kind == "date_time":
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as error:
                raise ValueError("Invalid Excel date/time") from error
            if parsed.tzinfo is not None:
                raise ValueError("Excel dates preserve wall clock without timezone")
        return self


class ExcelSnapshot(Record):
    request: ReadRequest
    cells: tuple[CellData, ...] = ()
    completeness: Literal["complete", "partial", "unsupported"]
    reason: Text | None = None

    @model_validator(mode="after")
    def evidence(self):
        refs = tuple(cell.ref for cell in self.cells)
        if len(set(refs)) != len(refs) or not set(refs) <= set(self.request.cells):
            raise ValueError("Snapshot contains duplicate or unrequested cells")
        exact = set(refs) == set(self.request.cells)
        if self.completeness == "complete" and not exact:
            raise ValueError("Complete snapshot must cover every requested cell")
        if self.completeness == "unsupported" and self.cells:
            raise ValueError("Unsupported snapshot cannot contain cell data")
        if self.completeness == "partial" and (not self.cells or exact):
            raise ValueError("Partial snapshot must contain a strict nonempty subset")
        if self.completeness != "complete" and self.reason is None:
            raise ValueError("Incomplete evidence requires a reason")
        return self

    @property
    def has_full_task_coverage(self) -> bool:
        return (self.request.phase == "task_monitoring"
                and self.completeness == "complete"
                and set(self.request.cells) == set(self.request.task.revision.cells))


class AdapterError(Contract):
    type: Text
    message: StrictStr
    args: StrictStr
    hresult: StrictInt | None = None
    hresult_hex: StrictStr | None = None


class ExcelEvent(Record):
    request: ReadRequest
    session_id: UUID
    sequence: Annotated[StrictInt, Field(ge=1)]
    captured_at: Timestamp
    event: Literal["Started", "InitialSelection", "SheetSelectionChange", "SheetChange",
                   "SheetCalculate", "ScopePaused", "ScopeResumed", "ScopeResume",
                   "StopRequested", "Stopped", "Skipped", "Error"]
    state: Literal["IDLE", "LISTENING", "PAUSED", "STOPPED", "ERROR"]
    context_role: Literal["current_selection", "changed_cell"] | None = None
    snapshot: ExcelSnapshot | None = None
    source_event: StrictStr | None = None
    reason: StrictStr | None = None
    previous_value: Scalar = None
    value_changed: StrictBool | None = None
    workbook_name: StrictStr | None = None
    cleanup_succeeded: StrictBool | None = None
    details: AdapterError | None = None

    @model_validator(mode="after")
    def role(self):
        if self.snapshot is not None:
            if self.snapshot.request != self.request:
                raise ValueError("Event and snapshot must use the same read request")
            if self.event not in ("InitialSelection", "SheetSelectionChange", "SheetChange",
                                  "SheetCalculate", "ScopeResume", "Skipped"):
                raise ValueError("Status events cannot contain cell snapshots")
            source = self.source_event if self.event == "Skipped" else self.event
            expected = "changed_cell" if source == "SheetChange" else "current_selection"
            if self.context_role != expected:
                raise ValueError("Cell event has inconsistent context role")
        return self


class ExplorationBudget(Record):
    task_id: UUID
    kind: Literal["initial", "extension"] = "initial"
    limit: Annotated[StrictInt, Field(ge=1)] = 200
    authorized_cells: Cells = ()
    authorized_by: Text | None = None
    authorization_reference: Text | None = None

    @model_validator(mode="after")
    def explicit_extension(self):
        if self.kind == "initial" and (self.limit != 200 or self.authorized_cells):
            raise ValueError("Initial exploration has a fixed 200-cell task budget")
        if self.kind == "extension" and (
                not self.authorized_by or not self.authorization_reference
                or not self.authorized_cells):
            raise ValueError("Extension requires explicit user authorization and cell envelope")
        return self


class EvidenceAssessment(Contract):
    snapshot_id: UUID
    origin: Literal["external_dto", "controlled_unverified", "controlled_simulation"]
    # No verified Excel backend exists in this version.
    trusted_excel_source: Literal[False] = False


def cloud_payload(snapshot: ExcelSnapshot, permissions: PermissionContext, *, coordinator) -> str:
    """Delegate to current authoritative state; serialize only, never transmit."""
    return coordinator.export_snapshot(snapshot, permissions)


def proposal_fingerprint(proposal: ScopeProposal) -> str:
    return sha256(proposal.model_dump_json().encode("utf-8")).hexdigest()
