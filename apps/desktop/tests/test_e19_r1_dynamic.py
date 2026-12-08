"""E19-R1 A: dynamic plan within the current authorization envelope + honest boundary.

The baseline permission model is a per-cell envelope (PermissionContext.excel_read_cells
and the task revision cells). Full workbook-level outside-envelope following requires
extending that model; here we narrow inside the envelope and report the boundary.
"""
import pytest

from followme_local.service import LocalTaskService


def _book_key(path):
    from pathlib import Path
    return str(Path(path).resolve()).casefold()


class DynCells:
    def __init__(self, book, sheet="Sheet1", used="A1:B2"):
        self.book = book
        self.sheet = sheet
        self.used = used
        self.book_key = _book_key(book)

    def read_cell(self, ref, stop):
        return ref.workbook, ref.sheet, dict(
            address=ref.address, cell_type="number", value=1, has_formula=False,
            formula=None, is_error=False, value2_raw=None, display_text="", error_text=None)

    def active_sheet(self):
        return self.sheet

    def active_workbook_key(self):
        return self.book_key

    def used_range(self):
        return self.used

    def close(self):
        pass


def _svc(tmp_path, cells):
    svc = LocalTaskService(cells, evidence_root=tmp_path)
    state = svc.begin_intent(goal="整理当前工作表", workbook=str(tmp_path / "book.xlsx"),
        sheet="Sheet1", observe=True, cloud=False)
    assert state["state"] == "ACTIVE"
    return svc


def _addrs(result):
    return {snap["cells"][0]["ref"]["address"] for snap in result["snapshots"]}


def _sheets(result):
    return {snap["cells"][0]["ref"]["sheet"] for snap in result["snapshots"]}


def test_plan_narrows_to_used_range_inside_envelope(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="A1:B2")
    result = _svc(tmp_path, cells).read()
    addrs = _addrs(result)
    assert addrs == {"A1", "A2", "B1", "B2"}
    assert result["scope_warning"] is None


def test_sparse_small_used_range_is_respected(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="A1:C2")
    result = _svc(tmp_path, cells).read()
    assert len(result["snapshots"]) == 6


def test_data_entirely_outside_envelope_is_reported_not_silent(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="K1:L5")   # outside A1:J20
    result = _svc(tmp_path, cells).read()
    assert len(result["snapshots"]) == 200                        # authorized subset only
    assert result["scope_warning"] and "完全在已确认观察范围之外" in result["scope_warning"]


def test_active_region_move_outside_envelope_is_reported(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="A1:B2")
    svc = _svc(tmp_path, cells)
    assert _addrs(svc.read()) == {"A1", "A2", "B1", "B2"}
    cells.used = "D30:F32"                                        # moved outside envelope
    result = svc.read()
    assert result["scope_warning"] and "完全在已确认观察范围之外" in result["scope_warning"]


def test_different_start_row_and_column_inside_envelope(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="D5:F6")   # inside A1:J20
    result = _svc(tmp_path, cells).read()
    assert _addrs(result) == {"D5", "D6", "E5", "E6", "F5", "F6"}


def test_abnormally_large_used_range_reports_boundary_without_enumeration(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), used="A1:XFD1048576")
    result = _svc(tmp_path, cells).read()
    assert len(result["snapshots"]) == 200
    assert result["scope_warning"] and "超出已确认观察范围" in result["scope_warning"]


def test_same_book_sheet_change_is_followed(tmp_path):
    cells = DynCells(str(tmp_path / "book.xlsx"), sheet="Sheet2", used="A1:B2")
    svc = _svc(tmp_path, cells)
    result = svc.read()
    assert svc._accepted.sheet == "Sheet2"
    assert _sheets(result) == {"Sheet2"}
    assert _addrs(result) == {"A1", "A2", "B1", "B2"}


def test_cross_workbook_read_is_rejected(tmp_path):
    cells = DynCells(str(tmp_path / "other.xlsx"), used="A1:B2")
    svc = _svc(tmp_path, cells)                                   # accepted book.xlsx
    with pytest.raises(ValueError) as exc:
        svc.read()
    assert "其他工作簿" in str(exc.value)
    assert svc._snapshots == ()


class IdentityFailCells(DynCells):
    def active_workbook_key(self):
        raise RuntimeError("COM 身份读取失败")


def test_identity_read_failure_stops_conservatively(tmp_path):
    cells = IdentityFailCells(str(tmp_path / "book.xlsx"))
    svc = _svc(tmp_path, cells)
    with pytest.raises(RuntimeError):
        svc.read()
    assert svc._snapshots == ()