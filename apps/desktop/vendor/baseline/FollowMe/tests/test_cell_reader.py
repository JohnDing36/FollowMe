from datetime import datetime, timezone, timedelta
import unittest
from support import Obj, cell, make_app
from followme.cell_reader import read_single_cell
from followme.models import SkipRead


class CellReaderTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.sheet = self.app.ActiveSheet

    def read(self, target):
        return read_single_cell(target, self.app.WorksheetFunction)

    def test_boolean_is_not_number(self):
        result = self.read(cell(self.sheet, "$B$1", True, "=TRUE()"))
        self.assertEqual(result.cell_type, "boolean")
        self.assertIs(result.value, True)

    def test_excel_date_preserves_clock_without_timezone_conversion(self):
        value = datetime(2026, 11, 13, 1, 30, tzinfo=timezone(timedelta(hours=8)))
        result = self.read(cell(self.sheet, "$C$1", value, raw=46339.0625))
        self.assertEqual(result.value, "2026-11-13T01:30:00")
        self.assertEqual(result.cell_type, "date_time")
        self.assertEqual(result.value2_raw, 46339.0625)

    def test_error_payload_is_not_confused_with_numeric_cell(self):
        target = cell(self.sheet, "$D$1", -2146826281, "=1/0", error=True)
        target.Text = "#DIV/0!"
        error = self.read(target)
        number = self.read(cell(self.sheet, "$E$1", -2146826281))
        self.assertEqual(error.cell_type, "error")
        self.assertIsNone(error.value)
        self.assertEqual(error.error_text, "#DIV/0!")
        self.assertEqual(number.cell_type, "number")

    def test_blank_and_empty_text_formula_remain_distinct(self):
        blank = self.read(cell(self.sheet, "$A$1", None))
        empty_text = self.read(cell(self.sheet, "$A$2", "", '=IF(TRUE,"",1)'))
        self.assertEqual(blank.cell_type, "blank")
        self.assertEqual(empty_text.cell_type, "text")
        self.assertNotEqual(blank.value_signature(), empty_text.value_signature())

    def test_multi_cell_skip_does_not_require_value_properties(self):
        target = Obj(CountLarge=3, Address="$A$1:$C$1")
        with self.assertRaises(SkipRead):
            self.read(target)

    def test_unicode_text_round_trips(self):
        self.assertEqual(self.read(cell(self.sheet, "$A$1", "FollowMe测试")).value, "FollowMe测试")

    def test_nonnumeric_cells_do_not_query_typed_excel_value(self):
        for value, kind in [(None, "blank"), (True, "boolean"), ("文本", "text")]:
            with self.subTest(kind=kind):
                target = cell(self.sheet, "$A$1", value)
                del target.Value
                observation = self.read(target)
                self.assertEqual(observation.cell_type, kind)
                self.assertEqual(observation.value, value)

    def test_iserror_single_cell_arrays_preserve_long_text_and_real_errors(self):
        text = "长文本" * 1200
        target = cell(self.sheet, "$A$1", text)
        for response in ([False], ((False,),)):
            with self.subTest(response=response):
                self.app.WorksheetFunction.IsError = lambda cell: response
                observation = self.read(target)
                self.assertEqual(observation.cell_type, "text")
                self.assertEqual(observation.value, text)

        self.app.WorksheetFunction.IsError = lambda cell: [True]
        target = cell(self.sheet, "$B$1", -2146826281, "=1/0", error=True)
        target.Text = "#DIV/0!"
        self.assertEqual(self.read(target).error_text, "#DIV/0!")

    def test_iserror_rejects_an_ambiguous_array(self):
        self.app.WorksheetFunction.IsError = lambda cell: [False, True]
        with self.assertRaisesRegex(TypeError, "single boolean"):
            self.read(cell(self.sheet, "$A$1", "文本"))
