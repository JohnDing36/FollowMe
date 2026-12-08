"""Bounded same-sheet Excel address helpers."""
import re

MAX_FORMULA_REFERENCES = 400

_ADDRESS = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}$")


def canonical_address(address):
    """True for an upper-case A1 address inside Excel's real bounds."""
    if type(address) is not str or not _ADDRESS.fullmatch(address):
        return False
    column, row = _position(address)
    return column <= 16384 and row <= 1048576


def _position(address):
    index = 0
    for char in address:
        if "A" <= char <= "Z":
            index += 1
        else:
            break
    letters, digits = address[:index], address[index:]
    column = 0
    for char in letters:
        column = column * 26 + ord(char) - 64
    return column, int(digits)


def _column_name(column):
    name = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        name = chr(65 + remainder) + name
    return name


def expand_range(start, end):
    """Expand a same-sheet A1:B2 range; return (cells, truncated)."""
    start, end = start.replace("$", ""), end.replace("$", "")
    if not canonical_address(start) or not canonical_address(end):
        return [], False
    left, top = _position(start)
    right, bottom = _position(end)
    left, right = min(left, right), max(left, right)
    top, bottom = min(top, bottom), max(top, bottom)
    count = (right - left + 1) * (bottom - top + 1)
    if count > MAX_FORMULA_REFERENCES:
        return [], True
    return [_column_name(column) + str(row)
            for row in range(top, bottom + 1)
            for column in range(left, right + 1)], False


def is_ordered_rectangle(addresses):
    """Whether the sequence fills one rectangle in row-major order."""
    if not addresses:
        return False
    expected, _ = expand_range(addresses[0], addresses[-1])
    return tuple(expected) == tuple(addresses)


