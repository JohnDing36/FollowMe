"""E19-R1 F: unified server-side send gate and session quota."""
from pathlib import Path

import pytest

from followme_local.service import LocalTaskService
from followme_local.model_port import ModelUnavailable


class Cells:
    def read_cell(self, ref, stop):
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type="number", value=1, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)

    def close(self):
        pass


class FakeModel:
    def __init__(self):
        self.calls = 0
        self.mode = "invalid"

    def status(self):
        return dict(state="CONNECTED", verified_call=True, model="fake")

    def analyze(self, **kw):
        self.calls += 1
        if self.mode == "false":
            raise ModelUnavailable("failed before send", request_sent=False, code="X")
        if self.mode == "true":
            raise ModelUnavailable("failed after send", request_sent=True, code="X")
        raise ValueError("invalid structure")          # request may have left -> UNKNOWN

    def respond(self, **kw):
        return self.analyze(**kw)


def _svc(tmp_path, model):
    svc = LocalTaskService(Cells(), model=model, evidence_root=tmp_path)
    state = svc.begin_intent(goal="整理当前工作表", workbook=str(tmp_path / "book.xlsx"),
        sheet="Sheet1", area="A1:A1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    svc.set_cloud(True)          # grant cloud before read (set_cloud clears observations)
    svc.read()
    return svc


def _quota(svc):
    return svc.state()["quota"]


def test_quota_exhaustion_blocks_send(tmp_path):
    model = FakeModel()
    svc = _svc(tmp_path, model)
    svc._quota_limit = 2
    for _ in range(2):
        with pytest.raises(ValueError):
            svc.analyze()                 # invalid-response (counted as sent)
    assert model.calls == 2 and _quota(svc)["used"] == 2
    with pytest.raises(ValueError, match="额度"):
        svc.analyze()                     # gate blocks before any provider call
    assert model.calls == 2               # no extra request
    assert _quota(svc)["remaining"] == 0


def test_failure_before_send_is_not_counted(tmp_path):
    model = FakeModel()
    svc = _svc(tmp_path, model)
    model.mode = "false"
    with pytest.raises(ModelUnavailable):
        svc.analyze()
    assert _quota(svc)["used"] == 0       # request_sent False must not count


def test_failure_after_send_counts_and_degrades_then_reset(tmp_path):
    model = FakeModel()
    svc = _svc(tmp_path, model)
    model.mode = "true"
    with pytest.raises(ModelUnavailable):
        svc.analyze()
    assert _quota(svc)["used"] == 1 and _quota(svc)["degraded"]
    with pytest.raises(ValueError, match="降级"):
        svc.analyze()                     # blocked until explicit reset
    svc.reset_quota()
    assert _quota(svc)["used"] == 0 and not _quota(svc)["degraded"]


def test_cloud_revoke_does_not_reset_quota(tmp_path):
    model = FakeModel()
    svc = _svc(tmp_path, model)
    svc._quota_limit = 10
    with pytest.raises(ValueError):
        svc.analyze()
    used_before = _quota(svc)["used"]
    assert used_before == 1
    svc.set_cloud(False)
    svc.set_cloud(True)
    assert _quota(svc)["used"] == used_before   # no silent reset


def test_manual_and_auto_share_the_same_gate(tmp_path):
    model = FakeModel()
    svc = _svc(tmp_path, model)
    svc._quota_limit = 1
    with pytest.raises(ValueError):
        svc.analyze()
    # any further entry (auto or manual) hits the same server gate
    with pytest.raises(ValueError, match="额度"):
        svc.ask("这个表还可以怎么改？")
    assert model.calls == 1


def test_explicit_analysis_retry_does_not_bypass_cloud_or_quota(tmp_path):
    model = FakeModel()
    model.mode = "true"
    svc = _svc(tmp_path, model)
    svc._quota_limit = 2
    with pytest.raises(ModelUnavailable):
        svc.analyze()
    svc.set_cloud(False)
    svc.read()
    with pytest.raises(ValueError, match="independent authorization"):
        svc.analyze(retry=True)
    assert model.calls == 1
    svc.set_cloud(True)
    svc.read()
    with pytest.raises(ModelUnavailable):
        svc.analyze(retry=True)
    assert model.calls == 2 and _quota(svc)["used"] == 2
    with pytest.raises(ValueError, match="额度"):
        svc.analyze(retry=True)
    assert model.calls == 2
