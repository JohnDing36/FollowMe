from dataclasses import replace
import json
from pathlib import Path
from threading import Thread

import pytest

from followme_local.scope import rectangle
from followme_local.service import LocalTaskService


class FakeCells:
    def __init__(self):
        self.calls, self.closed = [], 0
        self.fail = None

    def read_cell(self, ref, stop):
        assert not stop.is_set()
        self.calls.append(ref.address)
        if ref.address == self.fail:
            raise RuntimeError("injected cell read failure")
        formula = "=SUM(B2:B3)" if ref.address == "B5" else None
        value = {"B2": 120, "B3": 80, "B4": 100, "B5": 200}.get(ref.address, 1)
        return ref.workbook, ref.sheet, dict(address=ref.address, cell_type="number", value=value,
            has_formula=formula is not None, formula=formula, is_error=False,
            value2_raw=value, display_text=str(value), error_text=None)

    def close(self):
        self.closed += 1


def fields(tmp_path, **changes):
    result = dict(goal="核对销售合计", requirements="合计应包含三项", expected="总额正确",
                  workbook=str(tmp_path / "sample.xlsx"), sheet="销售明细", area="B2:B5", result="B5", persist=False)
    result.update(changes)
    return result


def approved(tmp_path, **changes):
    reader = FakeCells()
    service = LocalTaskService(reader, evidence_root=tmp_path / "evidence")
    state = service.propose(**fields(tmp_path, **changes))
    service.confirm(state["draft"]["token"])
    return service, reader


def test_no_read_before_proposal_or_explicit_confirmation(tmp_path):
    reader = FakeCells()
    service = LocalTaskService(reader)
    assert service.state()["state"] == "NO_TASK"
    with pytest.raises(ValueError):
        service.read()
    state = service.propose(**fields(tmp_path))
    assert state["state"] == "AWAITING_CONFIRMATION" and not state["excel_allowed"]
    with pytest.raises(ValueError):
        service.read()
    assert reader.calls == []


def test_confirmation_creates_real_co_records_and_every_read_goes_through_co(tmp_path, monkeypatch):
    service, reader = approved(tmp_path)
    task, version, permissions = service.co.current_state(service._task_id)
    task.require_monitoring()
    assert task.review and task.confirmation and permissions.excel_interface
    original = service.co._read_ticket
    entered = []
    def execute(ticket, callback, **kwargs):
        entered.append(ticket.request.id)
        return original(ticket, callback, **kwargs)
    monkeypatch.setattr(service.co, "_read_ticket", execute)
    result = service.read()
    assert len(entered) == len(reader.calls) == len(result["snapshots"]) == 4
    assert reader.calls == ["B2", "B3", "B4", "B5"]
    assert all(s["request"]["permission_version"] == permissions.version and s["completeness"] == "complete" for s in result["snapshots"])
    assert result["atomic"] is False and result["source_qualification"] == "controlled_unverified"
    assert all(not service.co.assess_evidence(s).trusted_excel_source for s in service._snapshots)


def test_out_of_scope_read_refused_before_callback(tmp_path):
    service, reader = approved(tmp_path)
    for cells in (["A1"], ["B2", "B2"], ["B2", "C2"]):
        with pytest.raises(ValueError):
            service.read(cells)
    assert not reader.calls


def test_actual_co_permission_revocation_stops_service_even_if_view_flag_stale(tmp_path):
    service, reader = approved(tmp_path)
    _, _, permission = service.co.current_state(service._task_id)
    service.co.set_permissions(service._task_id, expected_version=permission.version)
    assert service.state()["state"] == "ACTIVE" and not service.state()["excel_allowed"]
    with pytest.raises(ValueError):
        service.read()
    assert not reader.calls


def test_pause_resume_invalidates_old_ticket_and_revoke_cannot_resume(tmp_path):
    service, reader = approved(tmp_path)
    task, _, _ = service.co.current_state(service._task_id)
    ticket = service.co.issue_request(task.id, phase="task_monitoring", cells=(task.revision.cells[0],))
    service.pause()
    with pytest.raises(ValueError):
        service.read()
    service.resume()
    with pytest.raises(ValueError):
        service.co.execute_read(ticket, reader.read_cell)
    assert not reader.calls
    assert len(service.read()["snapshots"]) == 4
    service.revoke()
    with pytest.raises(ValueError):
        service.resume()
    with pytest.raises(ValueError):
        service.read()
    assert reader.closed == 1


def test_scope_change_needs_new_exact_confirmation(tmp_path):
    service, reader = approved(tmp_path)
    old = service._accepted.token
    pending = service.propose(**fields(tmp_path, area="B2:B6"))
    with pytest.raises(ValueError):
        service.read()
    with pytest.raises(ValueError):
        service.confirm(old)
    assert not reader.calls
    service.confirm(pending["draft"]["token"])
    assert len(service.read()["snapshots"]) == 5 and reader.calls[-1] == "B6"


@pytest.mark.parametrize("uncertain", [False, True])
def test_repeated_revoke_is_idempotent_and_never_retries_native_cleanup(tmp_path, monkeypatch, uncertain):
    service, reader = approved(tmp_path)
    calls = []
    def close():
        calls.append("close")
        if uncertain:
            raise OSError("injected uncertain native cleanup")
    monkeypatch.setattr(reader, "close", close)
    first = service.revoke()
    second = service.revoke()
    assert calls == ["close"] and first == second
    assert not second["excel_allowed"] and second["state"] == "REVOKED"
    assert second["reader_cleanup"] == ("UNCONFIRMED" if uncertain else "CONFIRMED")
    service.close()
    assert calls == ["close"]


@pytest.mark.parametrize("area", ["A1:A201", "A1:XFD1048576", "B5:B2", "A1,B2", "A0", "XFE1"])
def test_invalid_or_oversized_initial_envelope_rejected(tmp_path, area):
    reader = FakeCells()
    service = LocalTaskService(reader)
    with pytest.raises(ValueError):
        service.propose(**fields(tmp_path, area=area))
    assert service.state()["state"] == "NO_TASK" and not reader.calls


def test_initial_200_unique_cells_allowed_and_missing_result_not_inferred(tmp_path):
    cells = rectangle(str(tmp_path / "s.xlsx"), "S", "A1:T10")
    assert len(set(cells)) == 200
    for change in ({"result": ""}, {"result": "C5"}, {"workbook": "relative.xlsx"}):
        with pytest.raises(ValueError):
            LocalTaskService(FakeCells()).propose(**fields(tmp_path, **change))


def test_partial_collection_or_failed_read_never_publishes_prior_snapshots(tmp_path):
    service, reader = approved(tmp_path)
    service.read()
    reader.fail = "B4"
    with pytest.raises(RuntimeError):
        service.read()
    assert service.state()["snapshot_count"] == 0
    with pytest.raises(ValueError):
        service.export_latest()


def test_local_read_does_not_grant_cloud_export(tmp_path):
    service, _ = approved(tmp_path)
    service.read()
    assert not service.state()["cloud_allowed"]
    with pytest.raises(ValueError, match="independent authorization"):
        service.export_latest()


def test_evidence_persistence_requires_optin_and_is_scope_limited(tmp_path):
    service, _ = approved(tmp_path)
    service.read()
    assert not (tmp_path / "evidence").exists()
    saved, _ = approved(tmp_path, persist=True)
    saved.read()
    journal = Path(saved.state()["evidence_file"])
    record = json.loads(journal.read_text(encoding="utf-8").splitlines()[0])
    assert len(record["snapshots"]) == 4
    assert {s["cells"][0]["ref"]["address"] for s in record["snapshots"]} == {"B2", "B3", "B4", "B5"}


def test_evidence_directory_failure_leaves_permissions_disabled(tmp_path):
    bad = tmp_path / "not_a_directory"
    bad.write_text("file")
    service = LocalTaskService(FakeCells(), evidence_root=bad)
    pending = service.propose(**fields(tmp_path, persist=True))
    with pytest.raises(OSError):
        service.confirm(pending["draft"]["token"])
    assert service.state()["state"] == "FAULTED" and not service.state()["excel_allowed"]


def test_owner_thread_is_enforced_and_close_fences_reads(tmp_path):
    service, reader = approved(tmp_path)
    failures = []
    def other():
        try:
            service.read()
        except ValueError as error:
            failures.append(str(error))
    thread = Thread(target=other)
    thread.start()
    thread.join(2)
    assert failures and not reader.calls
    service.close()
    with pytest.raises(ValueError):
        service.read()

