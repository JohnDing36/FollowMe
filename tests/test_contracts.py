from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from followme.contracts import (
    CellData, CellRef, ExcelEvent, ExcelSnapshot, PermissionContext, ReadRequest,
    ScopeConfirmation, ScopeProposal, ScopeRevision, TaskSpec, cloud_payload,
    ProposalReview, proposal_fingerprint,
)
from followme.excel_mapper import ExcelMapper
from followme.task_coordinator import TaskCoordinator


def cell(address="A1", workbook="TestBook", sheet="Sheet1"):
    return CellRef(workbook=workbook, sheet=sheet, address=address)


def confirmed(cells=None):
    cells = cells or (cell(),)
    task = TaskSpec(instruction="检查合成数据")
    proposal = ScopeProposal(task_id=task.id, cells=cells,
                             initial_read_cells=cells[:200], result_candidates=(cell("C1"),))
    revision = ScopeRevision(task_id=task.id, proposal_id=proposal.id,
                             cells=cells, result_location=cell("C1"), result_location_source="user_direct")
    review = ProposalReview(task_id=task.id, proposal_id=proposal.id,
        proposal_fingerprint=proposal_fingerprint(proposal), reviewed_by="user")
    confirmation = ScopeConfirmation(task_id=task.id, revision_id=revision.id,
                                     revision_fingerprint=revision.fingerprint(),
                                     confirmed_by="user", result_location_confirmed=True, review_id=review.id)
    task = TaskSpec(id=task.id, instruction=task.instruction, proposal=proposal,
                    revision=revision, confirmation=confirmation, review=review)
    permissions = PermissionContext(task_id=task.id, excel_interface=True,
                                     excel_read_cells=cells)
    return task, proposal, permissions


def request(*, cells=None, phase="task_monitoring"):
    task, proposal, permissions = confirmed(cells)
    return ReadRequest(task=task, permissions=permissions, phase=phase,
                       proposal=proposal if phase == "scope_proposal" else None,
                       cells=task.revision.cells)


def context(value=1, kind="number", **kwargs):
    return dict(address="$A$1", cell_type=kind, value=value, value2_raw=value,
                has_formula=False, formula=None, is_error=False,
                display_text=str(value), error_text=None, **kwargs)


@pytest.mark.parametrize("address,expected", [("$a$1", "A1"), ("XFD1048576", "XFD1048576")])
def test_addresses(address, expected):
    assert cell(address).address == expected


@pytest.mark.parametrize("address", ["A0", "A01", "XFE1", "A1048577", "A1:B2", "A:A", "A1,B1", "Sheet1!A1"])
def test_bad_addresses(address):
    with pytest.raises(ValidationError):
        cell(address)


def test_deduplication_before_budget_and_final_scope_not_capped():
    cells = tuple(cell(f"A{n}") for n in range(1, 202))
    task, proposal, permissions = confirmed(cells)
    assert len(task.revision.cells) == 201
    ScopeProposal(task_id=task.id, cells=cells, initial_read_cells=(cell(),) * 201)
    with pytest.raises(ValidationError, match="200"):
        ScopeProposal(task_id=task.id, cells=cells, initial_read_cells=cells)
    assert len(ReadRequest(task=task, permissions=permissions,
                           phase="task_monitoring", cells=cells).cells) == 201
    with pytest.raises(ValidationError):
        ReadRequest(task=task, permissions=permissions, phase="scope_proposal",
                    proposal=proposal, cells=cells)


def test_initial_read_envelope_cannot_be_bypassed_across_batches():
    task, proposal, permissions = confirmed((cell(), cell("A2")))
    proposal = ScopeProposal(task_id=task.id, cells=proposal.cells, initial_read_cells=(cell(),))
    ReadRequest(task=task, permissions=permissions, phase="scope_proposal", proposal=proposal, cells=(cell(),))
    with pytest.raises(ValidationError):
        ReadRequest(task=task, permissions=permissions, phase="scope_proposal", proposal=proposal, cells=(cell("A2"),))


def test_unconfirmed_task_and_start_guard():
    task, proposal, permissions = confirmed()
    unconfirmed = TaskSpec(id=task.id, instruction=task.instruction, revision=task.revision)
    callback = Mock()
    with pytest.raises(ValidationError):
        ReadRequest(task=unconfirmed, permissions=permissions, phase="task_monitoring", cells=(cell(),))
    with pytest.raises(ValueError):
        ExcelMapper.start_monitoring(request(phase="scope_proposal"), callback, coordinator=TaskCoordinator())
    callback.assert_not_called()
    with pytest.raises(ValueError):
        ExcelMapper.start_monitoring(request(), callback, coordinator=TaskCoordinator())
    callback.assert_not_called()


def test_expansion_requires_new_confirmation_even_reusing_revision_id():
    task, _, permissions = confirmed()
    altered = task.revision.model_dump()
    altered["cells"] = (cell(), cell("B1"))
    with pytest.raises(ValidationError, match="exact revision"):
        TaskSpec(id=task.id, instruction=task.instruction,
                 revision=ScopeRevision(**altered), confirmation=task.confirmation)
    proposal = ScopeProposal(task_id=task.id, cells=altered["cells"])
    revision = ScopeRevision(task_id=task.id, proposal_id=proposal.id,
                             previous_revision_id=task.revision.id, cells=altered["cells"],
                             result_location=cell("C1"), result_location_source="user_direct")
    changed = task.revise(revision, proposal)
    assert changed.confirmation is None
    with pytest.raises(ValueError):
        changed.require_monitoring()
    with pytest.raises(ValueError):
        task.revise(task.revision)


@pytest.mark.parametrize("field,value", [("task_id", uuid4()), ("revision_id", uuid4()),
                                         ("result_location_confirmed", False),
                                         ("created_at", datetime(2000, 1, 1, tzinfo=timezone.utc))])
def test_confirmation_links_and_time(field, value):
    task, _, _ = confirmed()
    data = task.confirmation.model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        TaskSpec(id=task.id, instruction=task.instruction, revision=task.revision,
                 confirmation=ScopeConfirmation(**data))


def test_target_is_required_and_never_grants_write():
    task, _, permissions = confirmed()
    with pytest.raises(ValueError, match="read-only"):
        permissions.require_write()
    data = task.revision.model_dump()
    data["result_location"] = None
    data["result_location_source"] = None
    revision = ScopeRevision(**data)
    confirmation = ScopeConfirmation(task_id=task.id, revision_id=revision.id,
                                     revision_fingerprint=revision.fingerprint(), confirmed_by="user",
                                     review_id=task.review.id)
    task = TaskSpec(id=task.id, instruction=task.instruction, proposal=task.proposal,
                    revision=revision, confirmation=confirmation, review=task.review)
    with pytest.raises(ValueError, match="result location"):
        task.require_monitoring()


@pytest.mark.parametrize("change", [dict(excel_interface=False), dict(excel_read_cells=()), dict(task_id=uuid4())])
def test_interface_permission_is_independent_and_required(change):
    req = request()
    permissions = PermissionContext(**{**req.permissions.model_dump(), **change})
    with pytest.raises(ValidationError):
        ReadRequest(**{**req.model_dump(), "permissions": permissions})


def test_scope_and_permission_both_constrain_reads():
    req = request()
    outside = cell("B1")
    permissions = PermissionContext(task_id=req.task.id, excel_interface=True,
                                     excel_read_cells=(cell(), outside))
    with pytest.raises(ValidationError, match="task revision"):
        ReadRequest(task=req.task, permissions=permissions, phase="task_monitoring", cells=(outside,))
    for outside in (cell(workbook="Other"), cell(sheet="Other")):
        with pytest.raises(ValidationError):
            ExcelMapper.snapshot(req, workbook=outside.workbook, sheet=outside.sheet, context=context())


def test_independent_permissions_and_cloud_gate():
    req = request()
    snapshot = ExcelMapper.snapshot(req, workbook="TestBook", sheet="Sheet1", context=context())
    assert not req.permissions.screen_reading and not req.permissions.project_memory
    with pytest.raises(ValueError, match="independent"):
        req.permissions.require_cloud_transfer()
    with pytest.raises(ValueError, match="unknown"):
        cloud_payload(snapshot, req.permissions, coordinator=TaskCoordinator())
    with pytest.raises(ValueError):
        cloud_payload(snapshot, PermissionContext(task_id=uuid4(), cloud_transfer=True), coordinator=TaskCoordinator())


def test_proposal_snapshot_never_alerts():
    snapshot = ExcelMapper.snapshot(request(phase="scope_proposal"), workbook="TestBook", sheet="Sheet1", context=context())
    assert snapshot.completeness == "complete"
    assert not snapshot.has_full_task_coverage
    with pytest.raises(ValidationError):
        ExcelSnapshot(**{**snapshot.model_dump(), "formal_error_alert": True})


def test_partial_unsupported_and_request_subset_cannot_claim_full_evidence():
    req = request(cells=(cell(), cell("B1")))
    partial = ExcelMapper.snapshot(req, workbook="TestBook", sheet="Sheet1", context=context())
    assert partial.completeness == "partial" and not partial.has_full_task_coverage
    unsupported = ExcelMapper.snapshot(req, context=context_multi())
    assert unsupported.completeness == "unsupported" and unsupported.cells == ()
    for snapshot in (partial, unsupported):
        with pytest.raises(ValidationError):
            ExcelSnapshot(**{**snapshot.model_dump(), "formal_error_alert": True})
        with pytest.raises(ValidationError):
            ExcelSnapshot(**{**snapshot.model_dump(), "completeness": "complete"})
    narrow = ReadRequest(**{**req.model_dump(), "cells": (cell(),)})
    snapshot = ExcelMapper.snapshot(narrow, workbook="TestBook", sheet="Sheet1", context=context())
    assert snapshot.completeness == "complete" and not snapshot.has_full_task_coverage


def context_multi():
    return {"address": "$A$1:$B$1"}


def test_full_task_coverage_is_structural_and_duplicate_evidence_is_invalid():
    snapshot = ExcelMapper.snapshot(request(), workbook="TestBook", sheet="Sheet1", context=context())
    assert snapshot.has_full_task_coverage
    with pytest.raises(ValidationError):
        ExcelSnapshot(**{**snapshot.model_dump(), "formal_error_alert": True})
    with pytest.raises(ValidationError):
        ExcelSnapshot(**{**snapshot.model_dump(), "cells": snapshot.cells * 2})


@pytest.mark.parametrize("value,kind", [(None, "blank"), (True, "boolean"), (-2146826281, "number"),
                                      ("中文", "text"), ("2026-11-13T01:30:00", "date_time")])
def test_cell_values_roundtrip(value, kind):
    snapshot = ExcelMapper.snapshot(request(), workbook="TestBook", sheet="Sheet1", context=context(value, kind))
    assert ExcelSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_error_cell_is_distinct_from_blank():
    data = context(None, "error")
    data.update(is_error=True, error_text="#DIV/0!", value2_raw=-2146826281)
    snapshot = ExcelMapper.snapshot(request(), workbook="TestBook", sheet="Sheet1", context=data)
    assert snapshot.cells[0].is_error


@pytest.mark.parametrize("changes", [dict(value=True), dict(value=float("nan")), dict(formula="=1"),
                                     dict(is_error=True), dict(value=object()), dict(extra="bad")])
def test_invalid_cell_data(changes):
    data = context()
    data.update(changes)
    with pytest.raises(ValueError):
        ExcelMapper.snapshot(request(), workbook="TestBook", sheet="Sheet1", context=data)


def test_com_is_rejected_without_touching_attributes():
    class ComTrap:
        def __getattribute__(self, name):
            raise AssertionError("COM attribute access is forbidden")
    with pytest.raises(ValidationError):
        CellData(ref=cell(), **{k: v for k, v in context().items() if k != "address"}, extra=ComTrap())
    with pytest.raises(ValueError):
        ExcelMapper.event({"context": ComTrap()}, request())


def test_all_public_records_roundtrip_schema_utc_immutability():
    task, proposal, permissions = confirmed()
    req = request()
    snapshot = ExcelMapper.snapshot(req, workbook="TestBook", sheet="Sheet1", context=context())
    event = ExcelEvent(request=req, session_id=uuid4(), sequence=1, captured_at="2026-11-13T08:00:00+08:00",
                       event="SheetChange", state="LISTENING", context_role="changed_cell", snapshot=snapshot)
    for model in (task, proposal, task.revision, task.confirmation, permissions, req, snapshot, event):
        assert type(model).model_validate_json(model.model_dump_json()) == model
        assert type(model).model_json_schema()["properties"]["schema_version"]["const"] == "0.1"
        with pytest.raises(ValidationError):
            model.schema_version = "0.2"
    assert event.captured_at.utcoffset() == timedelta(0)
    with pytest.raises(ValidationError):
        ExcelEvent(**{**event.model_dump(), "captured_at": "2026-11-13T08:00:00"})


def test_mapper_real_controller_payload_and_status_roundtrip():
    from support import Runtime
    from followme.controller import Controller
    from followme.excel_client import ExcelConnection
    raw = []
    controller = Controller(ExcelConnection(Runtime()), raw.append)
    controller.start("TestBook")
    controller.finish()
    req = request(cells=(cell("C1"),))
    mapped = [ExcelMapper.event(item, req) for item in raw]
    assert mapped[1].snapshot.cells[0].value == 3.0
    assert mapped[1].snapshot.cells[0].formula == "=A1+B1"
    assert all(ExcelEvent.model_validate_json(item.model_dump_json()) == item for item in mapped)
    assert mapped[-1].cleanup_succeeded is True


@pytest.mark.parametrize("changes", [dict(schema_version="0.2"), dict(id="bad-id"),
                                     dict(created_at="2026-11-13T00:00:00"),
                                     dict(created_at=123), dict(instruction="  "),
                                     dict(unknown="field")])
def test_invalid_record_envelope(changes):
    with pytest.raises(ValidationError):
        TaskSpec(**{**TaskSpec(instruction="test").model_dump(), **changes})


def test_empty_scopes_and_proposal_reads_outside_scope():
    task = TaskSpec(instruction="test")
    with pytest.raises(ValidationError):
        ScopeProposal(task_id=task.id, cells=())
    with pytest.raises(ValidationError):
        ScopeProposal(task_id=task.id, cells=(cell(),), initial_read_cells=(cell("B1"),))
    with pytest.raises(ValidationError):
        PermissionContext(task_id=task.id, excel_interface="true")


def test_current_revocation_blocks_cloud_even_for_previously_valid_snapshot():
    req = request()
    snapshot = ExcelMapper.snapshot(req, workbook="TestBook", sheet="Sheet1", context=context())
    revoked = PermissionContext(task_id=req.task.id, cloud_transfer=True)
    with pytest.raises(ValueError):
        cloud_payload(snapshot, revoked, coordinator=TaskCoordinator())


def test_skipped_change_and_adapter_error_metadata():
    req = request()
    base = dict(session_id=str(uuid4()), sequence=2, captured_at="2026-11-13T00:00:00Z")
    skipped = ExcelMapper.event(dict(**base, event="Skipped", state="LISTENING",
                                      source_event="SheetChange", context_role="changed_cell",
                                      reason="Multiple cells"), req)
    assert skipped.snapshot.completeness == "unsupported"
    error = ExcelMapper.event(dict(**base, event="Error", state="ERROR",
                                    details=dict(type="ComError", message="synthetic",
                                                 args="()", hresult=-2147221021,
                                                 hresult_hex="0x800401E3")), req)
    assert error.details.hresult_hex == "0x800401E3"


def test_boundary_revalidates_unchecked_model_copies():
    req = request()
    invalid = req.model_copy(update={"phase": "task_monitoring",
                                    "task": TaskSpec(instruction="unconfirmed")})
    callback = Mock()
    with pytest.raises(ValidationError):
        ExcelMapper.start_monitoring(invalid, callback, coordinator=TaskCoordinator())
    callback.assert_not_called()


def test_snapshot_invariants_and_event_request_consistency():
    req = request()
    snapshot = ExcelMapper.snapshot(req, workbook="TestBook", sheet="Sheet1", context=context())
    for changes in (dict(completeness="partial"), dict(completeness="unsupported"),
                    dict(cells=()), dict(cells=(), completeness="unsupported", reason=None)):
        with pytest.raises(ValidationError):
            ExcelSnapshot(**{**snapshot.model_dump(), **changes})
    with pytest.raises(ValidationError):
        ExcelEvent(request=request(), session_id=uuid4(), sequence=1,
                   captured_at="2026-11-13T00:00:00Z", event="SheetChange", state="LISTENING",
                   context_role="changed_cell", snapshot=snapshot)
