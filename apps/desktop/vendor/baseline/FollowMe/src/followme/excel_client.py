import gc
import threading

from .cell_reader import read_single_cell
from .excel_events import handler_class
from .models import SkipRead


class PyWin32Runtime:
    def __init__(self):
        import pythoncom
        import win32com.client
        self.com = pythoncom
        self.client = win32com.client

    def initialize(self):
        self.com.CoInitialize()

    def uninitialize(self):
        self.com.CoUninitialize()

    def get_active(self):
        return self.client.GetActiveObject("Excel.Application")

    def with_events(self, workbook, handlers):
        return self.client.WithEvents(workbook, handlers)

    def pump(self):
        return bool(self.com.PumpWaitingMessages())


class ExcelConnection:
    def __init__(self, runtime=None):
        self.runtime = runtime
        self.app = self.workbook = self.subscription = None
        self.expected_name = None
        self._owner = None
        self._initialized = False

    def _check_thread(self):
        if self._owner != threading.get_ident():
            raise RuntimeError("COM operations must use the connection's owning thread.")

    def open(self, expected_name):
        if not expected_name or not expected_name.strip():
            raise ValueError("An explicit test workbook name is required.")
        if self._initialized:
            raise RuntimeError("Connection is already open.")
        self._owner = threading.get_ident()
        if self.runtime is None:
            self.runtime = PyWin32Runtime()
        self.runtime.initialize()
        self._initialized = True
        self.expected_name = expected_name
        self.app = self.runtime.get_active()
        self.workbook = self.app.ActiveWorkbook
        if self.workbook is None or self.workbook.Name != expected_name:
            raise RuntimeError("Active workbook does not match the confirmed test workbook; no cells read.")
        if not self.app.EnableEvents:
            raise RuntimeError("Excel EnableEvents is False; no setting was changed.")

    def subscribe(self, owner):
        self._check_thread()
        self.subscription = self.runtime.with_events(self.workbook, handler_class(owner))

    def read_context(self, event_sheet=None, changed_target=None):
        self._check_thread()
        if self.workbook.Name != self.expected_name:
            raise RuntimeError("Bound workbook was renamed; stopping.")
        active = self.app.ActiveWorkbook
        if active is None or active.Name != self.expected_name:
            raise SkipRead("Confirmed test workbook is not active; no cells read.")
        sheet = self.app.ActiveSheet
        if sheet.Parent.Name != self.expected_name:
            raise SkipRead("Active sheet is outside the confirmed test workbook.")
        if event_sheet is not None:
            if event_sheet.Parent.Name != self.expected_name or event_sheet.Name != sheet.Name:
                raise SkipRead("Event sheet is not the active test sheet.")
        target = changed_target if changed_target is not None else self.app.Selection
        try:
            count = target.CountLarge
        except AttributeError:
            raise SkipRead("Selection is not a cell range.") from None
        if target.Parent.Parent.Name != self.expected_name or target.Parent.Name != sheet.Name:
            raise SkipRead("Range is outside the active test sheet.")
        if count != 1:
            raise SkipRead(f"Multiple cells ({target.Address}); values and formulas skipped.")
        return sheet.Name, read_single_cell(target, self.app.WorksheetFunction)

    def pump(self):
        self._check_thread()
        return self.runtime.pump()

    def close(self):
        if not self._initialized:
            return
        self._check_thread()
        subscription, self.subscription = self.subscription, None
        try:
            if subscription is not None:
                subscription.close()
        finally:
            if subscription is not None:
                subscription.owner = None
            subscription = None
            self.app = self.workbook = None
            gc.collect()
            try:
                self.runtime.uninitialize()
            finally:
                self._initialized = False
                self._owner = None
