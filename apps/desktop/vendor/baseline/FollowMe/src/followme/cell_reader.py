from datetime import datetime

from .models import CellContext, SkipRead


def read_single_cell(cell, worksheet_function):
    if cell.CountLarge != 1:
        raise SkipRead(f"Multiple cells ({cell.Address}); values and formulas skipped.")
    # Use Excel's ISERROR on the reference, not a guessed HRESULT integer range.
    is_error = worksheet_function.IsError(cell)
    # Excel may return a one-cell array for a reference, including long text.
    while isinstance(is_error, (list, tuple)) and len(is_error) == 1:
        is_error = is_error[0]
    if type(is_error) is not bool:
        raise TypeError("Excel ISERROR did not return a single boolean")
    raw = cell.Value2
    has_formula = bool(cell.HasFormula)
    text = cell.Text
    formula = cell.Formula if has_formula else None
    error_text = None
    if is_error:
        kind, value, error_text = "error", None, text
    elif raw is None:
        kind, value = "blank", None
    elif isinstance(raw, bool):
        kind, value = "boolean", raw
    elif isinstance(raw, str):
        kind, value = "text", raw
    elif isinstance(raw, (int, float)):
        # Excel's Value2 returns dates as serial numbers. Only numeric values
        # need the typed Value call, which can distinguish an Excel datetime.
        typed = cell.Value
        if isinstance(typed, datetime):
            kind, value = "date_time", typed.replace(tzinfo=None).isoformat()
        else:
            kind, value = "number", raw
    else:
        raise TypeError(f"Unsupported cell value type: {type(raw).__name__}")
    return CellContext(cell.Address, kind, value, has_formula, formula,
                       is_error, raw, text, error_text)
