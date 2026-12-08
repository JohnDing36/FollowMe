"""E19-R1: product service consumes connector events + locate_target (offline fakes)."""
import time

from followme_local.service import LocalTaskService, _norm_workbook


class Cells:
    def __init__(self, events=None, closing=None, locate=None):
        self.events = events or []
        self.closing = closing or []
        self.locate = locate
        self.book = None
        self.last_change = 0.0

    def read_cell(self, ref, stop):
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type="number", value=1, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)

    def drain_events(self):
        items, self.events = self.events, []
        return items

    def drain_closing(self):
        items, self.closing = self.closing, []
        return items

    def locate_target(self, target):
        return self.locate

    def last_change_at(self):
        return self.last_change

    def close(self):
        pass


class NoLocate(Cells):
    locate_target = None


def _svc(tmp_path, cells):
    cells.book = str(tmp_path / "book.xlsx")
    svc = LocalTaskService(cells, evidence_root=tmp_path)
    state = svc.begin_intent(goal="整理工作表", workbook=cells.book, sheet="Sheet1",
        area="A1:B2", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    return svc


def test_read_reports_event_change_source_not_user(tmp_path):
    cells = Cells(events=[{"kind": "change"}])
    svc = _svc(tmp_path, cells)
    result = svc.read()
    assert result["change_source"] == "observed_change"     # not "user_edit"
    assert result["events"][0]["kind"] == "change"


def test_read_reports_calculate(tmp_path):
    cells = Cells(events=[{"kind": "calculate"}])
    svc = _svc(tmp_path, cells)
    assert svc.read()["change_source"] == "calculate"


def test_after_save_success_supplies_closing_but_not_completion(tmp_path):
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read()
    cells.closing = [{"kind": "after_save", "success": True,
                      "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": time.monotonic() + 1}]
    verdict = svc.evaluate()                                # closing=None -> consume events
    assert verdict["closing"] == "save"
    assert verdict["status"] == "pending_confirm"           # acceptance still required


def test_before_close_alone_is_not_save_evidence(tmp_path):
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read()
    cells.closing = [{"kind": "before_close", "success": None,
                      "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": time.monotonic() + 1}]
    verdict = svc.evaluate()
    assert verdict["closing"] is None


def test_failed_after_save_is_not_success(tmp_path):
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read()
    cells.closing = [{"kind": "after_save", "success": False,
                      "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": time.monotonic() + 1}]
    assert svc.evaluate()["closing"] is None


def test_locate_target_delegates_geometry(tmp_path):
    geom = dict(left=1, top=2, right=30, bottom=40)
    cells = Cells(locate=dict(locatable=True, kind="ribbon", name="插入", source="uia", geometry=geom))
    svc = _svc(tmp_path, cells)
    out = svc.locate_target({"kind": "ribbon", "name": "插入"})
    assert out["locatable"] is True and out["geometry"] == geom


def test_locate_target_unsupported_connector(tmp_path):
    cells = NoLocate()
    svc = _svc(tmp_path, cells)
    out = svc.locate_target({"kind": "ribbon", "name": "插入"})
    assert out["locatable"] is False and out["reason"] == "unsupported_by_connector"

def test_save_before_a_later_change_is_not_closing_evidence(tmp_path):
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read()
    saved_at = time.monotonic() + 1
    cells.closing = [{"kind": "after_save", "success": True,
                      "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": saved_at}]
    cells.last_change = saved_at + 0.5      # content changed AFTER the save
    assert svc.evaluate()["closing"] is None


def test_save_after_last_change_is_closing_evidence(tmp_path):
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read()
    saved_at = time.monotonic() + 1
    cells.last_change = saved_at - 0.5      # save is newer than last change
    cells.closing = [{"kind": "after_save", "success": True,
                      "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": saved_at}]
    assert svc.evaluate()["closing"] == "save"


def test_edit_then_save_requires_new_observation_and_preserves_save_fact(tmp_path, monkeypatch):
    import followme_local.service as service_module

    clock = [100.0]
    monkeypatch.setattr(service_module, "time", type("Clock", (), {"monotonic": lambda: clock[0]}))
    cells = Cells()
    svc = _svc(tmp_path, cells)
    svc.read(addresses=["A1"])
    cells.last_change = 101.0
    cells.closing = [{"kind": "after_save", "success": True, "workbook_key": _norm_workbook(cells.book),
                      "instance": None, "at": 102.0}]
    acceptance = [dict(key="value", source="用户确认", verify=dict(kind="value_equals", address="A1", expected=1))]
    clock[0] = 103.0
    stale = svc.evaluate(acceptance=acceptance)
    assert stale["closing"] == "save" and stale["status"] == "pending_confirm"
    assert any("重新读取" in reason for reason in stale["reasons"])
    svc.read(addresses=["A1"])
    assert svc.evaluate(acceptance=acceptance)["status"] == "completed"
    cells.last_change = 104.0
    assert svc.archive()["status"] == "pending_confirm"
