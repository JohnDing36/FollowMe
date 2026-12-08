import importlib.util
import io
import json
import hashlib
from pathlib import Path
from followme.contracts import ExcelSnapshot
from followme_local.service import LocalTaskService
from followme_shared.task_wire import FRAME_LIMIT
from test_local_authority import FakeCells, fields


def test_200_cell_wire_response_reconstructs_original_snapshot_contract(tmp_path):
    path = Path(__file__).resolve().parents[1] / "tools/local_authority_worker.py"
    spec = importlib.util.spec_from_file_location("authority_wire_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    service = LocalTaskService(FakeCells())
    pending = service.propose(**fields(tmp_path, area="A1:T10", result="T10"))
    service.confirm(pending["draft"]["token"])
    wire = module.dispatch(service, "READ", {})
    assert len(wire["snapshots"]) == 200
    assert len(json.dumps(wire, ensure_ascii=False).encode("utf-8")) < 2*1024*1024
    for snapshot, original in zip(wire["snapshots"], service._snapshots, strict=True):
        restored = dict(snapshot, request={**wire["request_context"], **snapshot["request"]})
        parsed = ExcelSnapshot.model_validate_json(json.dumps(restored))
        assert parsed.completeness == "complete"
        assert parsed.request.permissions.excel_interface
        assert parsed.id == original.id and parsed.created_at == original.created_at
        assert parsed.request.id == original.request.id and parsed.cells == original.cells
        assert parsed.model_dump_json() == original.model_dump_json()
        assert hashlib.sha256(parsed.model_dump_json().encode()).digest() == hashlib.sha256(original.model_dump_json().encode()).digest()
        assessment = service.co.assess_evidence(parsed)
        assert assessment == service.co.assess_evidence(original)
        assert not assessment.trusted_excel_source
    assert not service.state()["cloud_allowed"]


def test_worker_refuses_results_over_current_read_cap_or_non_read_frame(monkeypatch):
    from types import SimpleNamespace
    from tools import local_authority_worker as worker

    calls = []
    oversized = {"text": "X" * FRAME_LIMIT}

    def dispatch(service, op, params):
        calls.append(op)
        return oversized

    monkeypatch.setattr(worker, "dispatch", dispatch)
    monkeypatch.setattr(worker, "READ_RESULT_LIMIT", FRAME_LIMIT)
    incoming = io.StringIO("".join(json.dumps(dict(request_id=op, op=op, params={})) + "\n"
                                  for op in ("READ", "STATE")))
    outgoing = io.StringIO()
    worker.serve(SimpleNamespace(close=lambda: None), incoming, outgoing)
    frames = [json.loads(line) for line in outgoing.getvalue().splitlines()]
    assert calls == ["READ", "STATE"]
    assert [frame["request_id"] for frame in frames] == calls
    assert all(frame["ok"] is False and frame["code"] == "RESULT_TOO_LARGE" for frame in frames)
