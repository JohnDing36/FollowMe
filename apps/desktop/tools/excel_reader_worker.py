"""Explicitly launched read-only STA worker. Never opens/writes/closes Excel files."""
import argparse
from datetime import datetime, timezone
import gc
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from followme_ui.excel_demo.protocol import ReadFailure, normalized_path, parse_evidence


class ExcelReader:
    def __init__(self, workbook, sheet, runtime=None):
        self.path, self.sheet = normalized_path(workbook), sheet
        self.runtime = runtime
        self.app = self.book = None
        self.owner = None
        self.initialized = False

    def _check_owner(self):
        if self.owner != threading.get_ident():
            raise ReadFailure("WRONG_THREAD", "Excel 读取线程不一致，已停止。")

    def _bind(self):
        self.owner = threading.get_ident()
        if self.runtime is None:
            self.runtime = ComRuntime()
        self.runtime.initialize()
        self.initialized = True
        self.app = self.runtime.active_excel()
        active = self.app.ActiveWorkbook
        if active is None or normalized_path(active.FullName) != self.path:
            raise ReadFailure("TARGET_MISMATCH", "请先在 Excel 打开并激活指定的演示文件，再刷新。")
        self.book = active

    def _check_target(self):
        self._check_owner()
        if self.book is None or normalized_path(self.book.FullName) != self.path:
            raise ReadFailure("TARGET_MISMATCH", "绑定文件已关闭或改名，请停止后重新连接。")
        active = self.app.ActiveWorkbook
        if (active is None or normalized_path(active.FullName) != self.path
                or active._oleobj_ != self.book._oleobj_):
            raise ReadFailure("TARGET_INACTIVE", "演示文件未处于 Excel 活动状态；本次未读取单元格。")
        sheet = self.app.ActiveSheet
        if sheet.Name != self.sheet or normalized_path(sheet.Parent.FullName) != self.path:
            raise ReadFailure("SHEET_MISMATCH", "请切回指定的销售明细工作表；本次未读取单元格。")
        if self.app.CalculationState != 0:
            raise ReadFailure("CALCULATING", "Excel 仍在计算，请稍后刷新。")
        return sheet

    def _sample(self):
        sheet = self._check_target()
        # Bounded per-cell access only. No UsedRange, selection, other sheets or formulas evaluated here.
        cells = [sheet.Range(address) for address in ("B2", "B3", "B4", "B5")]
        for cell in cells:
            if bool(self.app.WorksheetFunction.IsError(cell)):
                raise ReadFailure("CELL_ERROR", "B2:B5 中存在 Excel 错误值，不能核验。")
        if any(bool(cell.HasFormula) for cell in cells[:3]):
            raise ReadFailure("INPUT_FORMULA", "本练习的 B2:B4 须直接填写数值，不支持输入项公式。")
        values = [cell.Value2 for cell in cells]
        has_formula = bool(cells[3].HasFormula)
        formula = cells[3].Formula if has_formula else ""
        self._check_target()
        return {"workbook": str(Path(self.path)), "sheet": self.sheet, "values": values,
                "formula": formula, "has_formula": has_formula,
                "observed_at": datetime.now(timezone.utc).isoformat()}

    def read(self):
        if not self.initialized:
            try:
                self._bind()
            except Exception:
                self.close()
                raise
        first, second = self._sample(), self._sample()
        first_view = parse_evidence(first, self.path, self.sheet)
        second_view = parse_evidence(second, self.path, self.sheet)
        if first_view.fingerprint != second_view.fingerprint:
            raise ReadFailure("UNSTABLE_READ", "两次读取间数据发生变化，请暂停编辑后重试。")
        # Two matching observations reduce edit races; they are not an atomic Excel snapshot.
        return second

    def close(self):
        if self.initialized:
            self._check_owner()
            self.book = self.app = None
            gc.collect()
            self.runtime.uninitialize()
            self.initialized = False


class ComRuntime:
    def initialize(self):
        import pythoncom
        self.com = pythoncom
        self.com.CoInitializeEx(self.com.COINIT_APARTMENTTHREADED)

    def active_excel(self):
        import win32com.client
        return win32com.client.GetActiveObject("Excel.Application")

    def uninitialize(self):
        self.com.CoUninitialize()


def serve(reader, incoming, outgoing):
    try:
        for line in incoming:
            request_id = None
            try:
                if len(line) > 4096:
                    raise ReadFailure("INVALID_REQUEST", "读取请求过长。")
                request = json.loads(line)
                if type(request) is not dict or set(request) != {"op", "request_id"}:
                    raise ReadFailure("INVALID_REQUEST", "读取请求格式错误。")
                request_id = request["request_id"]
                if type(request_id) is not str or not 1 <= len(request_id) <= 160:
                    raise ReadFailure("INVALID_REQUEST", "读取请求编号错误。")
                if request["op"] == "CLOSE":
                    reader.close()
                    outgoing.write(json.dumps({"request_id": request_id, "ok": True, "closed": True}) + "\n")
                    outgoing.flush()
                    break
                if request["op"] != "READ":
                    raise ReadFailure("INVALID_REQUEST", "仅支持明确读取和停止。")
                response = {"request_id": request_id, "ok": True, "evidence": reader.read()}
            except ReadFailure as error:
                response = {"request_id": request_id, "ok": False, "code": error.code, "message": error.message}
            except Exception:
                response = {"request_id": request_id, "ok": False, "code": "EXCEL_UNAVAILABLE",
                            "message": "Excel 连接或读取失败。请退出单元格编辑、切回演示文件后刷新；仍失败请重新启动读取。"}
            outgoing.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
            outgoing.flush()
    finally:
        reader.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", required=True)
    parser.add_argument("--sheet", default="销售明细")
    args = parser.parse_args()
    serve(ExcelReader(args.workbook, args.sheet), sys.stdin, sys.stdout)


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    main()
