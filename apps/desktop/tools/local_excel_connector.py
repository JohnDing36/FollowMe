"""COM connector called only by the worker's TaskCoordinator read callback."""
from dataclasses import asdict
import collections
import gc
import time
from pathlib import Path
from threading import get_ident
from types import SimpleNamespace

from followme.cell_reader import read_single_cell
from followme_local.model_port import LocalRejection
from followme_shared.addresses import is_ordered_rectangle


def path_key(value):
    return str(Path(value).resolve()).casefold()


def _sheet_name(sheet):
    try:
        return sheet.Name
    except AttributeError:
        # Dynamic dispatch can mask Excel's temporary COM rejection as
        # AttributeError. Retry the property access directly to keep its code.
        ole = getattr(sheet, "_oleobj_", None)
        if ole is None:
            raise
        from pythoncom import DISPATCH_PROPERTYGET
        return ole.Invoke(ole.GetIDsOfNames(0, "Name"), 0, DISPATCH_PROPERTYGET, True)


def _block_items(value, rows, columns):
    if not isinstance(value, (tuple, list)):
        raise ValueError("Expected an Excel array")
    if (rows == 1 or columns == 1) and len(value) == rows * columns:
        if all(not isinstance(item, (tuple, list)) for item in value):
            return tuple(value)
    if (len(value) != rows or any(not isinstance(row, (tuple, list)) or len(row) != columns
                                 for row in value)):
        raise ValueError("Excel returned an unexpected array shape")
    return tuple(item for row in value for item in row)


def _is_ready(app):
    try:
        return bool(getattr(app, "Ready", True))
    except Exception:
        return True


def _calc_state(app):
    try:
        val = getattr(app, "CalculationState", 0)
        return 0 if val is None else int(val)
    except Exception:
        return 0


def _enable_events(app):
    try:
        return bool(getattr(app, "EnableEvents", True))
    except Exception:
        return True


def _count_large(obj):
    try:
        val = getattr(obj, "CountLarge", None)
        if val is not None:
            return int(val)
        return int(getattr(obj, "Count", 0))
    except Exception:
        return 0


class _CellCountProxy:
    def __init__(self, cell):
        self._cell = cell

    @property
    def CountLarge(self):
        return _count_large(self._cell)

    def __getattr__(self, name):
        return getattr(self._cell, name)


def _foreground_process_name():
    try:
        import os
        import win32api
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return ""
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            return os.path.basename(win32process.GetModuleFileNameEx(handle, 0)).lower()
        finally:
            win32api.CloseHandle(handle)
    except Exception:
        return ""


def _top_spreadsheet_process_name():
    """Return 'et.exe' or 'excel.exe' by foreground first, then top visible window Z-order."""
    fg = _foreground_process_name()
    if fg in ("et.exe", "excel.exe"):
        return fg
    try:
        import os
        import win32api
        import win32con
        import win32gui
        import win32process

        found = []

        def _cb(hwnd, _):
            if found:
                return False
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if not pid:
                    return True
                handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                try:
                    proc = os.path.basename(win32process.GetModuleFileNameEx(handle, 0)).lower()
                finally:
                    win32api.CloseHandle(handle)
                if proc in ("et.exe", "excel.exe"):
                    found.append(proc)
                    return False
            except Exception:
                return True
            return True

        try:
            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return found[0] if found else fg
    except Exception:
        return fg


def _infer_app_kind(app, progid):
    if progid in ("KET.Application", "ET.Application"):
        return "wps_et"
    try:
        name = str(getattr(app, "Name", "") or "").lower()
        path = str(getattr(app, "Path", "") or "").lower()
        if "wps" in name or "kingsoft" in path or "\\wps office\\" in path:
            return "wps_et"
    except Exception:
        pass
    return "excel"


def _block_fields(sheet, area, address, rows, columns):
    if (area.Parent._oleobj_ != sheet._oleobj_ or area.Address.replace("$", "").upper() != address
            or _count_large(area) != rows * columns):
        raise ValueError("Excel block moved or changed shape")
    values = (area.Value2, area.Value, area.Formula,
              sheet.Evaluate(f"ISERROR({address})"), sheet.Evaluate(f"ISFORMULA({address})"))
    return tuple(_block_items(value, rows, columns) for value in values)


def _uia_hit_matches(win32gui, excel_root, target_root, hit_root, *, allow_popup):
    if not excel_root or not target_root or not hit_root:
        return False
    if not allow_popup:
        return excel_root == target_root == hit_root
    if target_root != excel_root and target_root != hit_root:
        return False
    # A virtual menu item can report the workbook as its native root while
    # hit-testing reaches an Excel-owned top-level popup. Check the owner
    # chain, never just a process name or window class.
    for _ in range(8):
        if hit_root == excel_root:
            return True
        hit_root = win32gui.GetWindow(hit_root, 4)  # GW_OWNER
        if not hit_root:
            return False
    return False


def _norm_uia_label(text):
    import re
    raw = str(text or "").strip()
    raw = re.sub(r"\(&[A-Za-z0-9]\)|\([A-Za-z0-9]\)", "", raw)
    raw = raw.replace("&", "").rstrip(".…")
    return "".join(raw.casefold().split())


def _same_pid_popup_hwnds(hwnd):
    """Find visible same-PID owned/popup menu windows (e.g. WPS Office Qt menus)."""
    try:
        import win32gui
        import win32process
        _, target_pid = win32process.GetWindowThreadProcessId(int(hwnd))
        if not target_pid:
            return []
        root_hwnd = win32gui.GetAncestor(int(hwnd), 2) or int(hwnd)
        popups = []

        def _cb(candidate, _):
            if candidate == int(hwnd) or candidate == root_hwnd:
                return True
            try:
                if not win32gui.IsWindowVisible(candidate) or win32gui.IsIconic(candidate):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(candidate)
                if pid != target_pid:
                    return True
                l, t, r, b = win32gui.GetWindowRect(candidate)
                if r - l < 40 or b - t < 24:
                    return True
                owner = win32gui.GetWindow(candidate, 4)  # GW_OWNER
                cls = (win32gui.GetClassName(candidate) or "").lower()
                title = (win32gui.GetWindowText(candidate) or "").strip()
                if owner == root_hwnd or owner == int(hwnd) or not title or any(
                    k in cls for k in ("popup", "menu", "#32768", "netui", "qt", "qwindow", "shadow")
                ):
                    popups.append(int(candidate))
            except Exception:
                pass
            return True

        win32gui.EnumWindows(_cb, None)
        return popups[:6]
    except Exception:
        return []


class LocalExcelConnector:
    def __init__(self):
        self._owner = get_ident()
        self._com = self._app = self._book = None
        self._app_kind = None
        self._owns_com_initialization = True
        self._path = None
        self._hwnd = None
        self._instance = None
        self._events = collections.deque(maxlen=256)
        self._closing = collections.deque(maxlen=64)
        self._sink = None
        self._uia = None
        self._last_event_at = 0.0
        self._events_unreliable_at = 0.0

    def _owner_check(self):
        if get_ident() != self._owner:
            raise ValueError("Excel只能由连接器拥有线程读取")

    def _acquire_spreadsheet_app(self, *, preferred_workbook=None):
        import win32com.client

        top_proc = _top_spreadsheet_process_name()
        if top_proc == "et.exe":
            progids = ("KET.Application", "ET.Application", "Excel.Application")
        else:
            progids = ("Excel.Application", "KET.Application", "ET.Application")
        preferred_key = path_key(preferred_workbook) if preferred_workbook else None
        fallback = None
        for progid in progids:
            try:
                app = win32com.client.GetActiveObject(progid)
            except Exception:
                app = None
            if app is None:
                continue
            kind = _infer_app_kind(app, progid)
            if preferred_key is None:
                self._app_kind = kind
                return app, self._app_kind
            try:
                book = app.ActiveWorkbook
                if book is not None and path_key(book.FullName) == preferred_key:
                    self._app_kind = kind
                    return app, self._app_kind
            except Exception:
                pass
            if fallback is None:
                fallback = (app, kind)
        if fallback is not None:
            self._app_kind = fallback[1]
            return fallback[0], self._app_kind
        raise ValueError("没有找到已打开的 Excel 或 WPS 表格；请先打开工作簿，我不会代为启动")

    def probe(self):
        self._owner_check()
        if self._com is None:
            import pythoncom
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
            self._com = pythoncom
            try:
                self._app, _ = self._acquire_spreadsheet_app()
            except Exception:
                self.close()
                raise
        try:
            book = self._app.ActiveWorkbook
        except Exception:
            self.close()
            raise ValueError("Excel 连接已断开，请打开目标工作簿并重新选择。") from None
        if book is None:
            self.close()
            raise ValueError("请先在 Excel 打开目标工作簿")
        sheet = self._app.ActiveSheet
        if sheet is None:
            raise ValueError("请先在 Excel 选择目标工作表")
        import win32gui
        self._book, self._path = book, path_key(book.FullName)
        active_win = getattr(self._app, "ActiveWindow", None)
        raw_hwnd = getattr(active_win, "Hwnd", None) if active_win is not None else getattr(self._app, "Hwnd", 0)
        self._hwnd = win32gui.GetAncestor(int(raw_hwnd), 2) if raw_hwnd else None
        self._register_events()
        app_kind = self._app_kind or "excel"
        source = "当前前台WPS表格；未扫描磁盘" if app_kind == "wps_et" else "当前前台Excel；未扫描磁盘"
        return dict(workbook=str(book.FullName), sheet=str(sheet.Name),
                    used_range=str(sheet.UsedRange.Address),
                    workbook_open=True, spreadsheet_app=app_kind, source=source)

    def read_cell(self, ref, stop):
        self._owner_check()
        if stop.is_set():
            raise ValueError("读取票据已取消")
        if self._com is None:
            import pythoncom
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
            self._com = pythoncom
            try:
                app, _ = self._acquire_spreadsheet_app(preferred_workbook=ref.workbook)
                book = app.ActiveWorkbook
                if book is None or path_key(book.FullName) != path_key(ref.workbook):
                    raise ValueError("请先在Excel激活已确认的工作簿；没有读取单元格")
                self._app, self._book, self._path = app, book, path_key(ref.workbook)
                import win32gui
                active_win = getattr(app, "ActiveWindow", None)
                raw_hwnd = getattr(active_win, "Hwnd", None) if active_win is not None else getattr(app, "Hwnd", 0)
                self._hwnd = win32gui.GetAncestor(int(raw_hwnd), 2) if raw_hwnd else None
                self._register_events()
            except Exception:
                self.close()
                raise
        # Compare identities before accessing any properties of a book that
        # may have been closed and reopened. Only the live object is queried.
        active = self._app.ActiveWorkbook
        if (path_key(ref.workbook) != self._path or active is None
                or active._oleobj_ != self._book._oleobj_ or path_key(active.FullName) != self._path):
            raise ValueError("已确认工作簿不是当前原绑定对象；请切回或重新创建任务")
        sheet = self._app.ActiveSheet
        if sheet is None or _sheet_name(sheet) != ref.sheet or sheet.Parent._oleobj_ != active._oleobj_:
            raise ValueError("活动工作表不在本次确认目标中；没有读取单元格")
        if stop.is_set():
            raise ValueError("读取票据已取消")
        if self.calculation_pending():
            raise LocalRejection("Excel 公式等待重算，请重算后再核验。",
                                 code="EXCEL_CALCULATION_PENDING", request_sent=False)
        cell = sheet.Range(ref.address)
        # Parent identity checks pin the exact sheet and workbook without
        # repeatedly traversing and resolving their paths. Recheck live names
        # here before values are read, in case of a rename or Save As.
        if (_count_large(cell) != 1 or cell.Parent._oleobj_ != sheet._oleobj_
                or _sheet_name(sheet) != ref.sheet or path_key(active.FullName) != self._path):
            raise ValueError("实际单元格不属于确认的工作对象")
        if stop.is_set():
            raise ValueError("读取票据已取消")
        if getattr(cell, "CountLarge", None) is None:
            ws_fn = SimpleNamespace(IsError=lambda _c: self._app.WorksheetFunction.IsError(cell))
            context = asdict(read_single_cell(_CellCountProxy(cell), ws_fn))
        else:
            context = asdict(read_single_cell(cell, self._app.WorksheetFunction))
        if stop.is_set():
            raise ValueError("读取后票据已失效")
        return ref.workbook, ref.sheet, context

    def read_block(self, refs, stop):
        """Return a checked rectangle, or let the authority retry each cell."""
        self._owner_check()
        if not 2 <= len(refs) <= 200 or self._sink is None or self._app is None or stop.is_set():
            return None
        first = refs[0]
        addresses = tuple(ref.address for ref in refs)
        if (not is_ordered_rectangle(addresses)
                or any((ref.workbook, ref.sheet) != (first.workbook, first.sheet) for ref in refs)):
            return None
        address = f"{addresses[0]}:{addresses[-1]}"
        try:
            self.pump_once()
            observed_event = self._last_event_at
            app = self._app
            active = app.ActiveWorkbook
            if (path_key(first.workbook) != self._path or not self._is_bound_workbook(active)
                    or not _enable_events(app) or not _is_ready(app) or _calc_state(app) != 0):
                return None
            sheet = app.ActiveSheet
            if (sheet is None or _sheet_name(sheet) != first.sheet
                    or sheet.Parent._oleobj_ != active._oleobj_):
                return None
            area = sheet.Range(address)
            rows, columns = int(area.Rows.Count), int(area.Columns.Count)
            if (area.Parent._oleobj_ != sheet._oleobj_ or area.Address.replace("$", "").upper() != address
                    or rows * columns != len(refs) or _count_large(area) != len(refs) or stop.is_set()):
                return None
            fields = _block_fields(sheet, area, address, rows, columns)
            raw, typed, formulas, errors, has_formulas = fields
            if any(type(flag) is not bool for flag in (*errors, *has_formulas)):
                return None
            contexts = []
            batch_functions = SimpleNamespace(IsError=lambda cell: cell.is_error)
            for ref, value, type_value, formula, is_error, has_formula in zip(
                    refs, raw, typed, formulas, errors, has_formulas, strict=True):
                if stop.is_set():
                    return None
                cell = SimpleNamespace(CountLarge=1, Address=ref.address, Value2=value, Value=type_value,
                                       Text=sheet.Range(ref.address).Text, Formula=formula,
                                       HasFormula=has_formula, is_error=is_error)
                if type(cell.Text) is not str:
                    return None
                contexts.append((ref.workbook, ref.sheet, asdict(read_single_cell(cell, batch_functions))))
            # Take the matrices again around the per-cell display reads. This
            # catches a value/formula edit even if Excel missed its notification.
            repeated = _block_fields(sheet, area, address, rows, columns)
            if any(type(before) is not type(after) or before != after
                   for old, new in zip(fields, repeated, strict=True)
                   for before, after in zip(old, new, strict=True)):
                return None
            self.pump_once()
            active_sheet = app.ActiveSheet
            if (stop.is_set() or self._last_event_at != observed_event or not _enable_events(app)
                    or not _is_ready(app) or _calc_state(app) != 0 or not self._is_bound_workbook(app.ActiveWorkbook)
                    or active_sheet is None or active_sheet._oleobj_ != sheet._oleobj_
                    or _sheet_name(active_sheet) != first.sheet):
                return None
            return tuple(contexts)
        except Exception:
            # A speculative bulk read is never published on a COM/shape error.
            # The coordinator's per-cell path applies its normal error handling.
            return None

    def close(self):
        self._owner_check()
        sink, self._sink = self._sink, None
        if sink is not None:
            close_sink = getattr(sink, "close", None)
            if callable(close_sink):
                try:
                    close_sink()
                except Exception:
                    pass
        self._events.clear()
        self._closing.clear()
        self._book = self._app = None
        self._app_kind = None
        self._path = None
        self._hwnd = None
        self._instance = None
        self._last_event_at = 0.0
        self._events_unreliable_at = 0.0
        gc.collect()
        if self._com:
            com, self._com = self._com, None
            if self._owns_com_initialization:
                com.CoUninitialize()
        self._owns_com_initialization = True

    def foreground(self):
        """Cached native window identity only: no COM/value read or budget use."""
        self._owner_check()
        import win32gui
        return bool(self._hwnd and win32gui.IsWindow(self._hwnd) and not win32gui.IsIconic(self._hwnd)
                    and win32gui.GetForegroundWindow()==self._hwnd)

    def active_sheet(self):
        self._owner_check()
        if self._app is None:
            return None
        sheet = self._app.ActiveSheet
        return str(_sheet_name(sheet)) if sheet is not None else None

    def active_workbook_key(self):
        self._owner_check()
        if self._app is None:
            return None
        book = self._app.ActiveWorkbook
        return path_key(book.FullName) if book is not None else None

    def used_range(self):
        self._owner_check()
        if self._app is None:
            return None
        sheet = self._app.ActiveSheet
        if sheet is None:
            return None
        return str(sheet.UsedRange.Address)

    def workbook_identity(self):
        self._owner_check()
        if self._app is None or self._book is None:
            return None
        import os
        path = str(self._book.FullName)
        instance = self._identity_instance()
        if instance is None:
            return None
        try:
            info = os.stat(path)
            stamp = f"{info.st_size}:{info.st_mtime_ns}"
        except OSError:
            return None
        return dict(workbook_key=path_key(path), instance=instance, stamp=stamp)

    def active_instance(self):
        self._owner_check()
        return self._identity_instance()

    def active_workbook_stamp(self):
        self._owner_check()
        if self._app is None:
            return None
        book = self._app.ActiveWorkbook
        if book is None:
            return None
        import os
        try:
            info = os.stat(str(book.FullName))
            return f"{info.st_size}:{info.st_mtime_ns}"
        except OSError:
            return None

    def attach(self, app, book, *, initialize_com=True, app_kind="excel"):
        """Bind an explicitly-authorized Excel.Application/workbook (e.g. DispatchEx
        isolated instance). With initialize_com=False, the caller owns the apartment."""
        self._owner_check()
        import pythoncom
        if initialize_com:
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        self._owns_com_initialization = initialize_com
        self._com = pythoncom
        self._app, self._book = app, book
        self._app_kind = app_kind
        self._instance = None
        self._path = path_key(book.FullName)
        try:
            import win32gui
            window = app.ActiveWindow
            self._hwnd = win32gui.GetAncestor(int(window.Hwnd), 2) if window is not None else None
        except Exception:
            self._hwnd = None
        self._register_events()
        return dict(workbook=str(book.FullName), sheet=str(app.ActiveSheet.Name))

    def _identity_instance(self):
        # Application.Hwnd can follow the active SDI workbook window. Capture
        # it once for the held COM application and use current HWNDs for visuals.
        if self._instance is None and self._app is not None:
            try:
                self._instance = "hwnd:" + str(int(self._app.Hwnd))
            except Exception:
                return None
        return self._instance

    def _record_event(self, kind, sheet=None, address=None):
        # Event facts are observations only; Excel does not tell us "user" vs
        # "programmatic", so no source attribution beyond the event kind.
        moment = time.monotonic()
        self._last_event_at = moment
        self._events.append(dict(kind=kind, sheet=sheet, address=address,
                                 at=moment, workbook_key=self._path,
                                 instance=self._identity_instance()))

    def _record_closing(self, kind, success=None):
        self._closing.append(dict(kind=kind, success=success, at=time.monotonic(),
                                  workbook_key=self._path,
                                  instance=self._identity_instance(), source="excel_event"))

    def _is_bound_workbook(self, book):
        try:
            return bool(self._book is not None and book._oleobj_ == self._book._oleobj_
                        and path_key(book.FullName) == self._path)
        except Exception:
            return False

    def _register_events(self):
        if self._app is None or self._sink is not None:
            return
        connector = self
        try:
            import win32com.client
            class _Sink:
                _owner = connector
                def OnSheetActivate(self, Sh):
                    pass
                def OnSheetDeactivate(self, Sh):
                    pass
                def OnSheetChange(self, Sh, Target):
                    if _Sink._owner._is_bound_workbook(Sh.Parent):
                        _Sink._owner._record_event("change", str(Sh.Name), str(Target.Address))
                def OnSheetCalculate(self, Sh):
                    if _Sink._owner._is_bound_workbook(Sh.Parent):
                        _Sink._owner._record_event("calculate", str(Sh.Name))
                def OnWorkbookBeforeSave(self, Wb, SaveAsUI, Cancel):
                    if _Sink._owner._is_bound_workbook(Wb):
                        _Sink._owner._record_closing("before_save")
                def OnWorkbookAfterSave(self, Wb, Success):
                    if _Sink._owner._is_bound_workbook(Wb):
                        _Sink._owner._record_closing("after_save", bool(Success))
                def OnWorkbookBeforeClose(self, Wb, Cancel):
                    if _Sink._owner._is_bound_workbook(Wb):
                        _Sink._owner._record_closing("before_close")
            # Prefer WithEvents so the sink does NOT inherit Excel._Application's
            # legacy OnSheetActivate/OnSheetDeactivate properties (which return None
            # and raise TypeError on every sheet switch under DispatchWithEvents).
            binder = getattr(win32com.client, "WithEvents", None)
            if callable(binder):
                self._sink = binder(self._app, _Sink)
            else:
                self._sink = win32com.client.DispatchWithEvents(self._app, _Sink)
        except Exception:
            self._sink = None

    def pump_once(self):
        self._owner_check()
        if self._com is not None:
            self._com.PumpWaitingMessages()
        if self._app is not None and not _enable_events(self._app):
            self._events_unreliable_at = time.monotonic()

    def events_reliable(self, since=None):
        """Verify live Excel event subscription & EnableEvents health."""
        self._owner_check()
        if self._app is None or self._book is None or self._sink is None:
            return False
        try:
            self.pump_once()
            if (not _enable_events(self._app) or not _is_ready(self._app)
                    or not self._is_bound_workbook(self._app.ActiveWorkbook)):
                self._events_unreliable_at = time.monotonic()
                return False
            if since is not None and self._events_unreliable_at >= float(since):
                return False
            return True
        except Exception:
            self._events_unreliable_at = time.monotonic()
            return False

    def workbook_saved(self):
        """Return live Workbook.Saved boolean when bound, or None if unavailable."""
        self._owner_check()
        if self._app is None or self._book is None:
            return None
        try:
            active = self._app.ActiveWorkbook
            if not self._is_bound_workbook(active):
                return None
            saved = getattr(active, "Saved", None)
            return bool(saved) if isinstance(saved, bool) else None
        except Exception:
            return None

    def last_change_at(self):
        self._owner_check()
        return self._last_event_at

    def calculation_pending(self):
        self._owner_check()
        return self._app is not None and _calc_state(self._app) != 0

    def refresh_quiet_since(self, workbook, sheet_name, used_range, started_at):
        """Check whether a background read may wait until the next full poll."""
        self._owner_check()
        if self._sink is None or self._app is None:
            return False
        try:
            self.pump_once()
            if (self._last_event_at >= started_at or not _enable_events(self._app)
                    or not _is_ready(self._app) or _calc_state(self._app) != 0
                    or path_key(workbook) != self._path
                    or not self._is_bound_workbook(self._app.ActiveWorkbook)):
                return False
            sheet = self._app.ActiveSheet
            if (_sheet_name(sheet) != sheet_name or not self._is_bound_workbook(sheet.Parent)
                    or str(sheet.UsedRange.Address) != used_range):
                return False
            self.pump_once()
            return self._last_event_at < started_at
        except Exception:
            # If event or COM status is uncertain, use the guarded full read.
            return False

    def drain_events(self):
        self._owner_check()
        items = list(self._events)
        self._events.clear()
        return items

    def pending_cell_changes(self, since):
        self._owner_check()
        try:
            self.pump_once()
        except Exception:
            return ()
        if len(self._events) == self._events.maxlen:
            return ()
        return tuple(event for event in self._events if event["kind"] == "change" and event["at"] > since)

    def drain_closing(self):
        self._owner_check()
        items = list(self._closing)
        self._closing.clear()
        return items

    def clear_events(self):
        self._owner_check()
        self._events.clear()
        self._closing.clear()

    def locate_target(self, target):
        """Runtime UIAutomation localization for ribbon/menu/dialog; never guesses."""
        self._owner_check()
        if type(target) is not dict:
            return dict(locatable=False, reason="invalid_target")
        kind, name = target.get("kind"), target.get("name")
        if kind not in ("ribbon", "menu", "dialog") or type(name) is not str or not name.strip():
            return dict(locatable=False, reason="invalid_target")
        if self._app is None:
            return dict(locatable=False, reason="no_excel_bound")
        try:
            hwnd = self._hwnd or int(self._app.Hwnd)
        except Exception:
            return dict(locatable=False, reason="no_hwnd")
        try:
            import comtypes.client
            if getattr(self, "_uia", None) is None:
                comtypes.client.GetModule("UIAutomationCore.dll")
                from comtypes.gen import UIAutomationClient as UIA
                self._uia = (UIA, comtypes.client.CreateObject(UIA.CUIAutomation))
            UIA, uia = self._uia
            search_hwnds = (_same_pid_popup_hwnds(hwnd) if kind in ("menu", "dialog") else []) + [hwnd]
            cond = uia.CreatePropertyCondition(UIA.UIA_NamePropertyId, name.strip())
            allow = {"ribbon": {50019, 50000}, "menu": {50011, 50000, 50007, 50031, 50020, 50025},
                     "dialog": {50000, 50032, 50033}}[kind]
            candidates = []
            matched_root_hwnd = hwnd
            for search_hwnd in search_hwnds:
                try:
                    root = uia.ElementFromHandle(search_hwnd)
                    found = root.FindAll(UIA.TreeScope_Descendants, cond)
                except Exception:
                    continue
                for index in range(found.Length):
                    candidate = found.GetElement(index)
                    try:
                        ctype = int(candidate.CurrentControlType)
                    except Exception:
                        ctype = 0
                    if ctype not in allow:
                        continue
                    candidates.append((candidate, search_hwnd))
                if candidates:
                    break
            if not candidates:
                want_norm = _norm_uia_label(name)
                walker = uia.ControlViewWalker
                for search_hwnd in search_hwnds:
                    try:
                        root = uia.ElementFromHandle(search_hwnd)
                    except Exception:
                        continue
                    queue = [(root, 0)]
                    visited = 0
                    while queue and visited < 350:
                        elem, depth = queue.pop(0)
                        visited += 1
                        if depth > 0:
                            try:
                                ctype = int(elem.CurrentControlType)
                                ename = (elem.CurrentName or "").strip()
                                if ctype in allow and ename and _norm_uia_label(ename) == want_norm:
                                    candidates.append((elem, search_hwnd))
                            except Exception:
                                pass
                        if depth < 8:
                            try:
                                ch = walker.GetFirstChildElement(elem)
                                cnt = 0
                                while ch is not None and cnt < 50:
                                    queue.append((ch, depth + 1))
                                    ch = walker.GetNextSiblingElement(ch)
                                    cnt += 1
                            except Exception:
                                pass
                    if candidates:
                        break
            if not candidates:
                return dict(locatable=False, reason="not_found", kind=kind, name=name.strip())
            if len(candidates) > 1:
                return dict(locatable=False, reason="ambiguous", kind=kind, name=name.strip(),
                            candidates=len(candidates))
            element, matched_root_hwnd = candidates[0]
            offscreen = bool(element.CurrentIsOffscreen)
            rect = element.CurrentBoundingRectangle
            try:
                left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
            except Exception:
                left, top, right, bottom = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
            if offscreen or right <= left or bottom <= top:
                return dict(locatable=False, reason="offscreen", kind=kind, name=name.strip())
            try:
                native_hwnd = int(element.CurrentNativeWindowHandle)
                # Menu items and dialog controls often have no HWND of their
                # own. Resolve their nearest native UIA ancestor when available.
                if not native_hwnd and kind != "ribbon":
                    walker = uia.RawViewWalker
                    ancestor = element
                    for _ in range(8):
                        ancestor = walker.GetParentElement(ancestor)
                        if not ancestor:
                            break
                        native_hwnd = int(ancestor.CurrentNativeWindowHandle)
                        if native_hwnd:
                            break
            except Exception:
                native_hwnd = 0
            if not native_hwnd:
                native_hwnd = matched_root_hwnd or hwnd
            target_visible = False
            try:
                import ctypes
                import win32gui
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
                user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
                previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
                try:
                    excel_root = win32gui.GetAncestor(hwnd, 2)
                    root = win32gui.GetAncestor(native_hwnd, 2)
                    if (previous and excel_root and root and not win32gui.IsIconic(excel_root)
                            and win32gui.IsWindowVisible(excel_root) and win32gui.IsWindowVisible(root)):
                        hit = win32gui.WindowFromPoint(((left + right) // 2, (top + bottom) // 2))
                        hit_root = win32gui.GetAncestor(hit, 2) if hit else 0
                        target_visible = _uia_hit_matches(win32gui, excel_root, root, hit_root,
                                                          allow_popup=kind != "ribbon")
                        if (not target_visible and self._app_kind == "wps_et" and kind != "ribbon"
                                and matched_root_hwnd and matched_root_hwnd != hwnd
                                and hit_root == win32gui.GetAncestor(matched_root_hwnd, 2)):
                            target_visible = True
                finally:
                    if previous:
                        user32.SetThreadDpiAwarenessContext(previous)
            except Exception:
                target_visible = False
            return dict(locatable=True, kind=kind, name=name.strip(), source="uia",
                        native_hwnd=native_hwnd, target_visible=target_visible,
                        geometry=dict(left=left, top=top, right=right, bottom=bottom))
        except Exception as exc:  # noqa: BLE001
            return dict(locatable=False, reason="uia_unavailable", detail=str(exc)[:200])

    def locate_cell(self, ref, stop):
        import ctypes
        # The GUI uses per-monitor physical pixels. Match the owning worker
        # thread before Win32/Excel coordinate calls to avoid DPI virtualization.
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        if not previous:
            raise ValueError("无法建立可靠的原生DPI坐标上下文")
        try:
            return self._locate_in_native_pixels(ref, stop, user32)
        finally:
            user32.SetThreadDpiAwarenessContext(previous)

    def _locate_in_native_pixels(self, ref, stop, user32):
        import win32gui
        # Binding/scope/stop/value checks are exactly the normal read path.
        context = self.read_cell(ref, stop)
        window = self._app.ActiveWindow
        hwnd = win32gui.GetAncestor(int(window.Hwnd), 2)
        if win32gui.IsIconic(hwnd) or win32gui.GetForegroundWindow() != hwnd:
            return context, dict(visible=False)
        if not _is_ready(self._app):
            raise ValueError("当前表格视图或编辑状态不支持可靠定位，请结束编辑并使用普通无冻结视图")
        if self._app_kind == "wps_et":
            view_val = getattr(window, "View", 1)
            panes = getattr(window, "Panes", None)
            panes_count = getattr(panes, "Count", 1) if panes is not None else 1
            freeze = getattr(window, "FreezePanes", False)
            if (view_val is not None and view_val != 1) or (panes_count is not None and panes_count != 1) or bool(freeze):
                raise ValueError("当前WPS表格视图或编辑状态不支持可靠定位，请结束编辑并使用普通无冻结视图")
        else:
            if window.View != 1 or window.Panes.Count != 1 or window.FreezePanes:
                raise ValueError("当前Excel视图或编辑状态不支持可靠定位，请结束编辑并使用普通无冻结视图")
        if self._app.ActiveWorkbook._oleobj_ != self._book._oleobj_ or self.active_sheet() != ref.sheet:
            raise ValueError("定位期间工作对象变化，请重新读取")
        cell = self._book.Worksheets(ref.sheet).Range(ref.address)
        win_rect = win32gui.GetWindowRect(hwnd)
        placement = (getattr(window, "Zoom", 100), getattr(window, "ScrollRow", 1), getattr(window, "ScrollColumn", 1), win_rect)
        if cell.MergeCells or cell.EntireRow.Hidden or cell.EntireColumn.Hidden:
            raise ValueError("合并或隐藏单元格暂不支持定位")
        if self._app.Intersect(cell, window.VisibleRange) is None:
            raise ValueError("目标不在可见范围，请滚动到目标后重新读取")
        pane = window.ActivePane
        left = int(pane.PointsToScreenPixelsX(round(cell.Left)))
        top = int(pane.PointsToScreenPixelsY(round(cell.Top)))
        right = int(pane.PointsToScreenPixelsX(round(cell.Left + cell.Width)))
        bottom = int(pane.PointsToScreenPixelsY(round(cell.Top + cell.Height)))
        if right-left < 6 or bottom-top < 6:
            raise ValueError("目标单元格过小，无法可靠定位")
        self._geometry_debug = dict(rect=[left,top,right,bottom], dpi=int(user32.GetDpiForWindow(hwnd)),
            points=[cell.Left,cell.Top,cell.Width,cell.Height], zoom=getattr(window, "Zoom", 100), hits=[])
        # VisibleRange includes partially visible edge cells. Round-trip the
        # corners through Excel so clipped cells or bad coordinates fail closed.
        # On WPS ET, if RangeFromPoint is unavailable/fails, fall back to verifying
        # PointsToScreenPixelsX/Y bounds against GetWindowRect(hwnd).
        if self._app_kind == "wps_et":
            try:
                for x, y in ((left+2, top+2), (right-2, top+2), (left+2, bottom-2), (right-2, bottom-2)):
                    hit = window.RangeFromPoint(x, y)
                    self._geometry_debug["hits"].append(dict(point=[x,y], address=hit.Address if hit is not None else None))
                    if (hit is None or _count_large(hit) != 1 or hit.Address != cell.Address or hit.Parent.Name != ref.sheet
                            or hit.Parent.Parent._oleobj_ != self._book._oleobj_):
                        raise ValueError("目标坐标未通过WPS表格反查")
            except ValueError:
                raise
            except Exception:
                w_left, w_top, w_right, w_bottom = (int(v) for v in win_rect)
                if not (w_left <= left < right <= w_right and w_top <= top < bottom <= w_bottom):
                    raise ValueError("目标单元格超出当前 WPS 表格窗口可视区域，请滚动后重新读取")
                self._geometry_debug["range_from_point_fallback"] = True
        else:
            for x, y in ((left+2, top+2), (right-2, top+2), (left+2, bottom-2), (right-2, bottom-2)):
                hit = window.RangeFromPoint(x, y)
                self._geometry_debug["hits"].append(dict(point=[x,y], address=hit.Address if hit is not None else None))
                if (hit is None or _count_large(hit) != 1 or hit.Address != cell.Address or hit.Parent.Name != ref.sheet
                        or hit.Parent.Parent._oleobj_ != self._book._oleobj_):
                    raise ValueError("目标坐标未通过Excel反查，请确保完整显示后重新读取")
        if stop.is_set() or win32gui.GetForegroundWindow() != hwnd:
            return context, dict(visible=False)
        current_placement = (getattr(window, "Zoom", 100), getattr(window, "ScrollRow", 1), getattr(window, "ScrollColumn", 1), win32gui.GetWindowRect(hwnd))
        self._geometry_debug["recheck"] = dict(book_equal=self._app.ActiveWorkbook._oleobj_ == self._book._oleobj_,
            sheet_equal=self.active_sheet() == ref.sheet,
            hwnd_equal=int(self._app.ActiveWindow.Hwnd) == int(window.Hwnd),
            placement_before=placement, placement_after=current_placement)
        if (self._app.ActiveWorkbook._oleobj_ != self._book._oleobj_ or self.active_sheet() != ref.sheet
                or int(self._app.ActiveWindow.Hwnd) != int(window.Hwnd) or placement != current_placement):
            raise ValueError("定位期间窗口或工作对象变化，请重新读取")
        dpi = int(user32.GetDpiForWindow(hwnd))
        return context, dict(visible=True, rect=[left, top, right, bottom], dpi=dpi, hwnd=hwnd)
