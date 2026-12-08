from datetime import datetime
import importlib.util
import io
import json
from pathlib import Path
from threading import Thread

import pytest

from followme_ui.excel_demo.protocol import ReadFailure

spec = importlib.util.spec_from_file_location("excel_reader_worker", Path(__file__).resolve().parents[1] / "tools" / "excel_reader_worker.py")
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class Cell:
    def __init__(self, value, formula=None):
        self.Value2 = value
        self.Formula = formula
        self.HasFormula = formula is not None
        self.error = False


class Sheet:
    Name = "销售明细"
    def __init__(self, book):
        self.Parent = book
        self.cells = dict(zip(("B2", "B3", "B4", "B5"), [Cell(120), Cell(80), Cell(100), Cell(200, "=SUM(B2:B3)")]))
        self.read_addresses = []

    def Range(self, address):
        assert address in self.cells, "Out-of-scope cell read"
        self.read_addresses.append(address)
        return self.cells[address]


class Book:
    def __init__(self, path):
        self.FullName = str(path)
        self._oleobj_ = object()


class Functions:
    @staticmethod
    def IsError(cell):
        return cell.error


class App:
    CalculationState = 0
    WorksheetFunction = Functions()

    def __init__(self, book):
        self.ActiveWorkbook = book
        self.ActiveSheet = Sheet(book)


class Runtime:
    def __init__(self, app):
        self.app = app
        self.inits = self.uninits = 0

    def initialize(self):
        self.inits += 1

    def active_excel(self):
        return self.app

    def uninitialize(self):
        self.uninits += 1


def setup(tmp_path):
    path = tmp_path / "demo.xlsx"
    app = App(Book(path))
    runtime = Runtime(app)
    return worker.ExcelReader(str(path), "销售明细", runtime), app, runtime


def test_worker_reads_only_four_cells_twice_and_releases_runtime(tmp_path):
    reader, app, runtime = setup(tmp_path)
    try:
        result = reader.read()
        assert result["values"] == [120, 80, 100, 200]
        assert app.ActiveSheet.read_addresses == ["B2", "B3", "B4", "B5"] * 2
    finally:
        reader.close()
    assert runtime.inits == runtime.uninits == 1


@pytest.mark.parametrize("kind", ["book", "sheet", "calculating"])
def test_wrong_target_rejected_before_any_cell_access(tmp_path, kind):
    reader, app, runtime = setup(tmp_path)
    sheet = app.ActiveSheet
    if kind == "book":
        app.ActiveWorkbook = Book(tmp_path / "private.xlsx")
    elif kind == "sheet":
        sheet.Name = "其他工作表"
    else:
        app.CalculationState = 1
    try:
        with pytest.raises(ReadFailure):
            reader.read()
        assert not sheet.read_addresses
    finally:
        reader.close()


def test_initial_wrong_workbook_can_retry_after_switch(tmp_path):
    reader, app, runtime = setup(tmp_path)
    correct = app.ActiveWorkbook
    app.ActiveWorkbook = Book(tmp_path / "private.xlsx")
    with pytest.raises(ReadFailure):
        reader.read()
    assert runtime.inits == runtime.uninits == 1
    app.ActiveWorkbook = correct
    assert reader.read()["values"][3] == 200
    reader.close()
    assert runtime.inits == runtime.uninits == 2


def test_reopened_same_path_does_not_silently_rebind(tmp_path):
    reader, app, runtime = setup(tmp_path)
    reader.read()
    app.ActiveSheet.read_addresses.clear()
    app.ActiveWorkbook = Book(reader.path)
    with pytest.raises(ReadFailure):
        reader.read()
    assert not app.ActiveSheet.read_addresses
    reader.close()


@pytest.mark.parametrize("kind", ["cell_error", "input_formula", "boolean"])
def test_unsupported_cell_content_never_becomes_success(tmp_path, kind):
    reader, app, runtime = setup(tmp_path)
    cell = app.ActiveSheet.cells["B2"]
    if kind == "cell_error":
        cell.error = True
    elif kind == "input_formula":
        cell.HasFormula = True
    else:
        cell.Value2 = True
    try:
        with pytest.raises(ReadFailure):
            reader.read()
    finally:
        reader.close()


def test_changed_between_observations_rejected(tmp_path):
    reader, app, runtime = setup(tmp_path)
    original = reader._sample
    calls = []
    def sample():
        calls.append(1)
        if len(calls) == 2:
            app.ActiveSheet.cells["B4"].Value2 = 110
        return original()
    reader._sample = sample
    try:
        with pytest.raises(ReadFailure, match="数据发生变化"):
            reader.read()
    finally:
        reader.close()


def test_owner_thread_is_enforced(tmp_path):
    reader, app, runtime = setup(tmp_path)
    reader.read()
    errors = []
    def cross_thread():
        try:
            reader.read()
        except ReadFailure as error:
            errors.append(error.code)
    thread = Thread(target=cross_thread)
    thread.start()
    thread.join(2)
    assert not thread.is_alive() and errors == ["WRONG_THREAD"]
    reader.close()


def test_worker_protocol_handles_invalid_ops_and_clean_close(tmp_path):
    reader, app, runtime = setup(tmp_path)
    incoming = io.StringIO('\n'.join(json.dumps(item) for item in [
        {"op": "WRITE", "request_id": "a"}, {"op": "READ", "request_id": "b"}, {"op": "CLOSE", "request_id": "c"},
    ]) + '\n')
    outgoing = io.StringIO()
    worker.serve(reader, incoming, outgoing)
    responses = [json.loads(line) for line in outgoing.getvalue().splitlines()]
    assert responses[0]["ok"] is False
    assert responses[1]["evidence"]["values"] == [120, 80, 100, 200]
    assert responses[2]["closed"] is True
    assert runtime.inits == runtime.uninits == 1
