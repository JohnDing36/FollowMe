import threading
import unittest
from unittest.mock import patch
from support import Obj, Runtime, cell, make_app
from followme.controller import Controller
from followme.excel_client import ExcelConnection
from followme.models import State


class ControllerTests(unittest.TestCase):
    def setup_controller(self, runtime=None, output=None, cache_limit=64):
        self.runtime = runtime if runtime is not None else Runtime()
        self.events = []
        self.connection = ExcelConnection(self.runtime)
        self.controller = Controller(self.connection, self.events.append if output is None else output, cache_limit)
        self.addCleanup(self.controller.finish)
        return self.controller

    def test_edit_target_does_not_replace_current_selection(self):
        c = self.setup_controller()
        c.start("TestBook")
        initial = c.current_context
        app = self.runtime.app
        a1 = cell(app.ActiveSheet, "$A$1", 10.0)
        app.Selection = cell(app.ActiveSheet, "$A$2", None)
        self.runtime.handler.OnSheetChange(app.ActiveSheet, a1)
        self.assertEqual(self.events[-1]["context"]["address"], "$A$1")
        self.assertEqual(self.events[-1]["context_role"], "changed_cell")
        self.assertEqual(c.current_context, initial)

    def test_pause_blocks_all_read_callbacks_then_resumes(self):
        c = self.setup_controller()
        c.start("TestBook")
        self.runtime.handler.OnDeactivate()
        with patch.object(self.connection, "read_context", side_effect=AssertionError("Unexpected read")):
            self.runtime.handler.OnSheetCalculate(None)
            self.runtime.handler.OnSheetChange(None, None)
            self.runtime.handler.OnSheetSelectionChange(None, None)
        self.assertEqual(c.state, State.PAUSED)
        self.assertIsNone(c.current_context)
        self.runtime.handler.OnActivate()
        self.assertEqual(c.state, State.LISTENING)
        self.assertEqual(self.events[-1]["event"], "ScopeResume")

    def test_before_close_preserves_cancel_and_blocks_late_callbacks(self):
        c = self.setup_controller()
        c.start("TestBook")
        handler = self.runtime.handler
        self.assertIs(handler.OnBeforeClose(True), True)
        with patch.object(self.connection, "read_context", side_effect=AssertionError("Read after close request")):
            handler.OnSheetCalculate(None)
            handler.OnActivate()
        c.finish()
        self.assertEqual(c.state, State.STOPPED)
        self.assertEqual(c.stop_reason, "workbook_before_close")
        self.assertIsNone(handler.owner)
        handler.OnSheetCalculate(None)
        c.finish()
        self.assertEqual(self.runtime.closes, 1)

    def test_selected_formula_result_is_refreshed(self):
        c = self.setup_controller()
        c.start("TestBook")
        app = self.runtime.app
        app.Selection.Value2 = app.Selection.Value = 7.0
        self.runtime.handler.OnSheetCalculate(app.ActiveSheet)
        self.assertEqual(self.events[-1]["previous_value"], 3.0)
        self.assertTrue(self.events[-1]["value_changed"])
        self.assertEqual(c.current_context.value, 7.0)

    def test_two_different_errors_are_changes_even_with_null_values(self):
        app = make_app()
        app.Selection = cell(app.ActiveSheet, "$D$1", -1, "=1/0", error=True)
        app.Selection.Text = "#DIV/0!"
        c = self.setup_controller(Runtime(app))
        c.start("TestBook")
        app.Selection.Text = "#N/A"
        app.Selection.Value2 = -2
        self.runtime.handler.OnSheetCalculate(app.ActiveSheet)
        self.assertIsNone(self.events[-1]["context"]["value"])
        self.assertTrue(self.events[-1]["value_changed"])

    def test_history_eviction_does_not_invent_a_previous_value(self):
        c = self.setup_controller(cache_limit=2)
        c.start("TestBook")
        app = self.runtime.app
        for address in ("$A$1", "$A$2", "$C$1"):
            app.Selection = cell(app.ActiveSheet, address, 3.0)
            self.runtime.handler.OnSheetSelectionChange(app.ActiveSheet, app.Selection)
        self.assertIsNone(self.events[-1]["value_changed"])

    def test_multi_cell_selection_clears_current_context_without_values(self):
        c = self.setup_controller()
        c.start("TestBook")
        app = self.runtime.app
        app.Selection = Obj(CountLarge=3, Parent=app.ActiveSheet, Address="$A$1:$C$1")
        self.runtime.handler.OnSheetSelectionChange(app.ActiveSheet, app.Selection)
        self.assertEqual(self.events[-1]["event"], "Skipped")
        self.assertIsNone(c.current_context)

    def test_cleanup_failure_is_error_and_is_not_retried(self):
        runtime = Runtime(close_error=RuntimeError("Simulated Unadvise failure"))
        c = self.setup_controller(runtime)
        self.assertEqual(c.run("TestBook"), 1)
        self.assertFalse(c.cleanup_succeeded)
        self.assertEqual(c.state, State.ERROR)
        self.assertEqual(runtime.uninits, 1)
        self.assertIsNone(runtime.handler.owner)
        c.finish()
        self.assertEqual(runtime.closes, 1)

    def test_unavailable_excel_is_reported_once_and_cleaned_up(self):
        class ComError(Exception):
            hresult = -2147221021
        runtime = Runtime(attach_error=ComError("操作无法使用"))
        c = self.setup_controller(runtime)
        self.assertEqual(c.run("TestBook"), 1)
        self.assertEqual(c.last_error["hresult_hex"], "0x800401E3")
        self.assertEqual((runtime.attaches, runtime.subscribes, runtime.uninits), (1, 0, 1))

    def test_ctrl_c_releases_event_connection(self):
        def interrupt(handler, app):
            raise KeyboardInterrupt()
        c = self.setup_controller(Runtime(actions=[interrupt]))
        self.assertEqual(c.run("TestBook"), 0)
        self.assertEqual(c.stop_reason, "ctrl_c")
        self.assertEqual(self.runtime.closes, 1)

    def test_timeout_releases_event_connection(self):
        c = self.setup_controller()
        with patch("followme.controller.time.monotonic", side_effect=[0, 1]):
            self.assertEqual(c.run("TestBook", timeout=0.5), 0)
        self.assertEqual(c.stop_reason, "timeout")
        self.assertEqual(self.runtime.closes, 1)

    def test_output_failure_does_not_leave_connection_open(self):
        def broken_output(event):
            raise BrokenPipeError("Output closed")
        c = self.setup_controller(output=broken_output)
        self.assertEqual(c.run("TestBook"), 1)
        self.assertTrue(c.output_failed)
        self.assertEqual(self.runtime.closes, 1)
        self.assertEqual(self.runtime.uninits, 1)

    def test_new_controller_gets_fresh_session_and_history(self):
        first = self.setup_controller()
        first.start("TestBook")
        first.finish()
        second = self.setup_controller()
        second.start("TestBook")
        self.assertNotEqual(first.session_id, second.session_id)
        self.assertIsNone(self.events[-1]["value_changed"])


class ScopeTests(unittest.TestCase):
    def test_wrong_workbook_is_rejected_before_subscription(self):
        runtime = Runtime(make_app("Other"))
        c = Controller(ExcelConnection(runtime), lambda event: None)
        self.assertEqual(c.run("TestBook"), 1)
        self.assertEqual(runtime.subscribes, 0)
        self.assertEqual(runtime.uninits, 1)

    def test_scope_guard_does_not_access_outside_sheet_or_selection(self):
        runtime = Runtime()
        events = []
        connection = ExcelConnection(runtime)
        c = Controller(connection, events.append)
        c.start("TestBook")
        class OutsideApp:
            ActiveWorkbook = Obj(Name="Other")
            def __getattr__(self, name):
                raise AssertionError("Outside scope accessed: " + name)
        connection.app = OutsideApp()
        c.capture("SheetCalculate")
        self.assertEqual(events[-1]["event"], "Skipped")
        c.finish()

    def test_foreign_changed_range_is_rejected_before_values(self):
        runtime = Runtime()
        connection = ExcelConnection(runtime)
        events = []
        c = Controller(connection, events.append)
        c.start("TestBook")
        foreign_sheet = Obj(Name="Sheet1", Parent=Obj(Name="Other"))
        target = Obj(CountLarge=1, Parent=foreign_sheet)
        c.capture("SheetChange", runtime.app.ActiveSheet, target)
        self.assertEqual(events[-1]["event"], "Skipped")
        c.finish()

    def test_other_thread_cannot_read_com_context(self):
        connection = ExcelConnection(Runtime())
        connection.open("TestBook")
        errors = []
        def other_thread():
            try:
                connection.read_context()
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=other_thread)
        thread.start()
        thread.join()
        self.assertEqual(len(errors), 1)
        self.assertIn("owning thread", str(errors[0]))
        connection.close()
