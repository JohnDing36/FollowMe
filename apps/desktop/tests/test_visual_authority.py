from pathlib import Path
import importlib.util
import pytest

from followme_local.service import LocalTaskService
from test_local_authority import FakeCells, fields


class LocatedCells(FakeCells):
    def foreground(self):
        return True
    def __init__(self):
        super().__init__()
        self.changed = False
        self.located = []

    def locate_cell(self, ref, stop):
        self.located.append(ref)
        workbook, sheet, data = self.read_cell(ref, stop)
        if self.changed:
            data["value"] = data["value2_raw"] = 999
        return (workbook, sheet, data), dict(visible=True, rect=[100,200,200,225], dpi=120, hwnd=1)


def ready(tmp_path):
    reader = LocatedCells()
    service = LocalTaskService(reader)
    pending = service.propose(**fields(tmp_path))
    service.confirm(pending["draft"]["token"])
    result = service.read()
    return service, reader, result["snapshots"][-1]["id"]


def test_location_is_a_fresh_real_co_callback_bound_to_published_evidence(tmp_path, monkeypatch):
    service, reader, source_id = ready(tmp_path)
    original = service.co.execute_read
    observed = []
    inside = []
    locate = reader.locate_cell
    def location(ref, stop):
        assert inside == [True]
        return locate(ref, stop)
    def execute(request, callback, **kwargs):
        inside.append(True)
        try:
            snapshot = original(request, callback, **kwargs)
            observed.append(snapshot)
            return snapshot
        finally:
            inside.pop()
    monkeypatch.setattr(service.co, "execute_read", execute)
    monkeypatch.setattr(reader, "locate_cell", location)
    result = service.locate(source_id)
    assert reader.located[-1].address == "B5"
    assert result["source_snapshot_id"] == source_id
    assert result["observed_snapshot_id"] == str(observed[0].id) != source_id
    assert service.co.assess_evidence(observed[0]).origin == "controlled_unverified"
    assert not service.co.assess_evidence(observed[0]).trusted_excel_source
    assert not service.state()["cloud_allowed"]


@pytest.mark.parametrize("invalidate", ["pause", "revoke", "read", "propose", "permission"])
def test_stale_evidence_or_authorization_cannot_locate(tmp_path, invalidate):
    service, reader, source_id = ready(tmp_path)
    if invalidate == "propose":
        service.propose(**fields(tmp_path, area="B2:B6"))
    elif invalidate == "permission":
        _, _, permission = service.co.current_state(service._task_id)
        service.co.set_permissions(service._task_id, expected_version=permission.version)
    else:
        getattr(service, invalidate)()
    with pytest.raises(ValueError):
        service.locate(source_id)
    assert not reader.located


def test_content_change_clears_old_evidence_and_requires_read(tmp_path):
    service, reader, source_id = ready(tmp_path)
    reader.changed = True
    with pytest.raises(ValueError, match="内容已变化") as changed:
        service.locate(source_id)
    assert changed.value.code == "LOCATE_CELL_CHANGED"
    assert changed.value.request_sent is False
    assert service.state()["snapshot_count"] == 0
    with pytest.raises(ValueError):
        service.locate(source_id)


def test_unknown_id_never_reaches_connector_and_probe_count_is_bounded(tmp_path):
    service, reader, source_id = ready(tmp_path)
    with pytest.raises(ValueError):
        service.locate("other-id")
    assert not reader.located
    service._locate_count = 240
    with pytest.raises(ValueError, match="上限"):
        service.locate(source_id)
    assert not reader.located and service.state()["snapshot_count"] == 0


def test_native_background_checks_never_read_or_spend_budget(tmp_path,monkeypatch):
    service,reader,source=ready(tmp_path)
    monkeypatch.setattr(reader,"foreground",lambda:False)
    before=len(reader.calls)
    for _ in range(250):
        result=service.locate(source)
        assert not result["geometry"]["visible"] and result["observed_snapshot_id"] is None
    assert service.state()["locate_count"]==0 and len(reader.calls)==before and not reader.located
    monkeypatch.setattr(reader,"foreground",lambda:True)
    assert service.locate(source)["geometry"]["visible"]
    assert service.state()["locate_count"]==1


def test_display_only_change_does_not_invalidate_same_value_and_formula(tmp_path,monkeypatch):
    service,reader,source=ready(tmp_path)
    original=reader.locate_cell
    def formatted(ref,stop):
        (book,sheet,data),geometry=original(ref,stop)
        data["display_text"]="####"
        return (book,sheet,data),geometry
    monkeypatch.setattr(reader,"locate_cell",formatted)
    assert service.locate(source)["geometry"]["visible"]
    assert service.state()["snapshot_count"]==4


def test_successful_close_is_not_repeated_but_new_confirmation_opens_new_cleanup_lifecycle(tmp_path):
    service,reader,_=ready(tmp_path)
    service.revoke()
    draft=service.propose(**fields(tmp_path))
    service.confirm(draft["draft"]["token"])
    assert service.state()["reader_cleanup"]=="NOT_REQUESTED"
    service.read()
    assert service.close()["reader_cleanup"]=="CONFIRMED"
    service.close()
    assert reader.closed==2  # Two different authorized lifecycles, one close each.


def test_close_cleanup_failure_is_reported_once_and_worker_does_not_fake_confirmation(tmp_path, monkeypatch):
    service, reader, _ = ready(tmp_path)
    def fail():
        reader.closed += 1
        raise OSError("injected close failure")
    monkeypatch.setattr(reader, "close", fail)
    service.revoke()
    assert reader.closed == 1
    path = Path(__file__).resolve().parents[1]/"tools/local_authority_worker.py"
    spec = importlib.util.spec_from_file_location("e5_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.dispatch(service, "CLOSE", {})
    assert result["state"] == "CLOSED" and result["reader_cleanup"] == "UNCONFIRMED"
    assert not result["excel_allowed"]
    service.close()
    assert reader.closed == 1  # Revoke uncertainty is never retried by close/finally.
