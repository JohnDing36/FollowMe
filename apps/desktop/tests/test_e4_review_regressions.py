"""Observable regressions for the independent E3 review's counterexamples."""
from pathlib import Path
import subprocess
import sys

import pytest

from test_local_authority import approved, fields

ROOT = Path(__file__).resolve().parents[1]


def test_pending_replacement_revokes_core_and_outstanding_ticket(tmp_path):
    service, reader = approved(tmp_path)
    task, _, permission = service.co.current_state(service._task_id)
    ticket = service.co.issue_request(task.id, phase="task_monitoring", cells=(task.revision.cells[0],))
    pending = service.propose(**fields(tmp_path, area="B2:B6"))
    assert pending["state"] == "AWAITING_CONFIRMATION" and not pending["excel_allowed"]
    assert pending["permission_version"] > permission.version
    with pytest.raises(ValueError):
        service.co.execute_read(ticket, reader.read_cell)
    with pytest.raises(ValueError):
        service.co.issue_request(task.id, phase="task_monitoring", cells=(task.revision.cells[0],))
    assert not reader.calls


def test_invalid_replacement_does_not_mutate_existing_authorization(tmp_path):
    service, _ = approved(tmp_path)
    before = service.state()
    for changes in (dict(area="A1:A201"), dict(expected="different task"), dict(goal="new task")):
        with pytest.raises(ValueError):
            service.propose(**fields(tmp_path, **changes))
        assert service.state() == before


def test_revoke_truthful_when_reader_cleanup_raises(tmp_path, monkeypatch):
    service, reader = approved(tmp_path)
    service.read()
    def fail():
        raise OSError("injected cleanup failure")
    monkeypatch.setattr(reader, "close", fail)
    result = service.revoke()
    assert result["state"] == "REVOKED" and not result["excel_allowed"]
    assert result["reader_cleanup"] == "UNCONFIRMED" and result["snapshot_count"] == 0
    for operation in (service.read, service.resume, lambda: service.propose(**fields(tmp_path))):
        with pytest.raises(ValueError):
            operation()
    monkeypatch.setattr(reader, "close", lambda: None)
    service.close()


def test_journal_failure_does_not_advance_publication_count_or_reuse_old_result(tmp_path, monkeypatch):
    service, reader = approved(tmp_path, persist=True)
    service.read()
    journal = Path(service.state()["evidence_file"])
    original_open = Path.open
    def deny_write(path, *args, **kwargs):
        if path == journal and args and args[0] == "a":
            raise OSError("injected disk failure")
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, "open", deny_write)
    with pytest.raises(OSError):
        service.read()
    assert len(reader.calls) == 8  # Genuine observations are not undone.
    assert service.state()["collection"] == 1 and service.state()["snapshot_count"] == 0
    assert "未发布" in service.state()["error"]
    with pytest.raises(ValueError):
        service.export_latest()
    monkeypatch.setattr(Path, "open", original_open)
    assert service.read()["collection"] == 2


def test_task_gui_imports_stay_unprivileged_with_real_owned_authority_child(tmp_path):
    script = r'''
import importlib.abc, sys
blocked = {"followme", "followme_local", "pythoncom", "win32com"}
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in blocked:
            raise AssertionError("privileged GUI import: " + fullname)
sys.meta_path.insert(0, Guard())
from followme_ui import local_setup
from followme_ui.application.task_client import TaskTransport
from pathlib import Path
root, workbook = Path(sys.argv[1]), sys.argv[2]
client = TaskTransport(sys.executable, root)
try:
    assert client.request("STATE")["state"] == "NO_TASK"
    draft = client.request("PROPOSE", dict(goal="type check", requirements="explicit", expected="typed", workbook=workbook, sheet="S", area="A1", result="A1", persist=False))
    approved = client.request("CONFIRM", {"token":draft["draft"]["token"]})
    assert approved["excel_allowed"] and approved["snapshot_count"] == 0
    assert not blocked.intersection(sys.modules)
finally:
    client.close()
assert not blocked.intersection(sys.modules)
print("boundary passed; no Excel value read")
'''
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT), str(tmp_path/"sample.xlsx")],
        capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert "boundary passed" in result.stdout


def test_environment_check_never_imports_authority_in_gui_process():
    result = subprocess.run([sys.executable, "-I", "-B", str(ROOT/"tools/check_local_environment.py")],
        capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert '"gui_core_loaded": false' in result.stdout
