"""Reference validator for the FollowMe unified data protocol v0.1."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any

SCHEMA_VERSION_PATTERN = re.compile(r"^\d+(?:\.\d+){1,2}$")
COLUMN_TYPES = ("string", "number", "integer", "boolean", "date", "any")

DATASET_REQUIRED_FIELDS = ("schema_version", "dataset_id", "name", "source", "tables")
SOURCE_REQUIRED_FIELDS = ("app", "file_name", "sheet_count", "imported_at")
TABLE_REQUIRED_FIELDS = ("name", "columns", "rows", "row_count")
COLUMN_REQUIRED_FIELDS = ("name", "type", "nullable", "description")

DATASET_FIELDS = frozenset(DATASET_REQUIRED_FIELDS)
SOURCE_FIELDS = frozenset(SOURCE_REQUIRED_FIELDS)
TABLE_FIELDS = frozenset(TABLE_REQUIRED_FIELDS)
COLUMN_FIELDS = frozenset(COLUMN_REQUIRED_FIELDS)

_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_UTC_DATETIME_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$"
)


def validate_dataset(dataset: dict) -> list[str]:
    """Validate a dataset object and return a list of errors (empty when valid)."""
    errors: list[str] = []

    if not isinstance(dataset, dict):
        return ["dataset: expected a JSON object"]

    _check_keys(dataset, "dataset", DATASET_REQUIRED_FIELDS, DATASET_FIELDS, errors)

    version = dataset.get("schema_version")
    if "schema_version" in dataset:
        if not isinstance(version, str):
            errors.append("dataset.schema_version: expected a string")
        elif not SCHEMA_VERSION_PATTERN.fullmatch(version):
            errors.append("dataset.schema_version: expected a version like '0.1'")

    _check_string_field(dataset, "dataset_id", "dataset", errors)
    _check_string_field(dataset, "name", "dataset", errors)

    if "source" in dataset:
        _validate_source(dataset["source"], "dataset.source", errors)

    if "tables" in dataset:
        tables = dataset["tables"]
        if not isinstance(tables, list):
            errors.append("dataset.tables: expected an array")
        elif not tables:
            errors.append("dataset.tables: expected at least one table")
        else:
            for index, table in enumerate(tables):
                _validate_table(table, f"dataset.tables[{index}]", errors)

    return errors


def _validate_source(source: Any, path: str, errors: list[str]) -> None:
    if not isinstance(source, dict):
        errors.append(f"{path}: expected an object")
        return

    _check_keys(source, path, SOURCE_REQUIRED_FIELDS, SOURCE_FIELDS, errors)
    _check_string_field(source, "app", path, errors)
    _check_string_field(source, "file_name", path, errors)
    _check_integer_field(source, "sheet_count", path, errors, minimum=1)

    if "imported_at" in source:
        imported_at = source["imported_at"]
        if not isinstance(imported_at, str) or not _is_iso8601_utc(imported_at):
            errors.append(
                f"{path}.imported_at: expected an ISO 8601 UTC string, "
                "for example '2026-11-13T09:30:00Z'"
            )


def _validate_table(table: Any, path: str, errors: list[str]) -> None:
    if not isinstance(table, dict):
        errors.append(f"{path}: expected an object")
        return

    _check_keys(table, path, TABLE_REQUIRED_FIELDS, TABLE_FIELDS, errors)
    _check_string_field(table, "name", path, errors)

    columns: list[dict[str, Any]] = []
    if "columns" in table:
        raw_columns = table["columns"]
        if not isinstance(raw_columns, list):
            errors.append(f"{path}.columns: expected an array")
        elif not raw_columns:
            errors.append(f"{path}.columns: expected at least one column")
        else:
            seen: set[str] = set()
            for index, column in enumerate(raw_columns):
                column_path = f"{path}.columns[{index}]"
                if not isinstance(column, dict):
                    errors.append(f"{column_path}: expected an object")
                    continue
                _validate_column(column, column_path, seen, errors)
                if isinstance(column.get("name"), str) and column["name"].strip():
                    columns.append(column)

    rows = table.get("rows")
    if "rows" in table:
        if not isinstance(rows, list):
            errors.append(f"{path}.rows: expected an array")
            rows = None

    if "row_count" in table:
        _check_integer_field(table, "row_count", path, errors, minimum=0)
        row_count = table["row_count"]
        if (
            isinstance(rows, list)
            and isinstance(row_count, int)
            and not isinstance(row_count, bool)
            and row_count >= 0
            and row_count != len(rows)
        ):
            errors.append(
                f"{path}.row_count: expected {len(rows)} to match rows, got {row_count}"
            )

    if isinstance(rows, list):
        for index, row in enumerate(rows):
            _validate_row(row, f"{path}.rows[{index}]", columns, errors)


def _validate_column(
    column: dict[str, Any],
    path: str,
    seen: set[str],
    errors: list[str],
) -> None:
    _check_keys(column, path, COLUMN_REQUIRED_FIELDS, COLUMN_FIELDS, errors)
    _check_string_field(column, "name", path, errors)

    name = column.get("name")
    if isinstance(name, str) and name.strip():
        if name in seen:
            errors.append(f"{path}.name: duplicate column name {name!r}")
        else:
            seen.add(name)

    if "type" in column:
        column_type = column["type"]
        if not isinstance(column_type, str) or column_type not in COLUMN_TYPES:
            errors.append(
                f"{path}.type: expected one of {', '.join(COLUMN_TYPES)}, "
                f"got {column_type!r}"
            )

    if "nullable" in column and not isinstance(column["nullable"], bool):
        errors.append(f"{path}.nullable: expected a boolean")

    _check_string_field(column, "description", path, errors, allow_empty=True)


def _validate_row(
    row: Any,
    path: str,
    columns: list[dict[str, Any]],
    errors: list[str],
) -> None:
    if not isinstance(row, list):
        errors.append(f"{path}: expected an array")
        return

    if len(row) != len(columns):
        errors.append(
            f"{path}: expected {len(columns)} values to match columns, got {len(row)}"
        )
        return

    for index, value in enumerate(row):
        column = columns[index]
        name = column.get("name")
        label = name if isinstance(name, str) else f"column {index}"
        cell_path = f"{path}[{index}]"

        if value is None:
            if column.get("nullable") is False:
                errors.append(
                    f"{cell_path}: null is not allowed for column {label!r} "
                    "(nullable=false)"
                )
            continue

        column_type = column.get("type")
        if column_type not in COLUMN_TYPES or column_type == "any":
            continue

        if not _cell_matches(value, column_type):
            errors.append(
                f"{cell_path}: expected {column_type} for column {label!r}, "
                f"got {_json_type(value)}"
            )


def _cell_matches(value: Any, column_type: str) -> bool:
    if column_type == "string":
        return isinstance(value, str)
    if column_type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return math.isfinite(value)
    if column_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if column_type == "boolean":
        return isinstance(value, bool)
    if column_type == "date":
        return isinstance(value, str) and (
            _is_iso8601_date(value) or _is_iso8601_utc(value)
        )
    return True


def _is_iso8601_date(value: str) -> bool:
    if not _ISO_DATE_PATTERN.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_iso8601_utc(value: str) -> bool:
    if not _ISO_UTC_DATETIME_PATTERN.fullmatch(value):
        return False
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return parsed.utcoffset() == timedelta(0)


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _check_keys(
    obj: dict[str, Any],
    path: str,
    required: tuple[str, ...],
    allowed: frozenset[str],
    errors: list[str],
) -> None:
    for key in required:
        if key not in obj:
            errors.append(f"{path}.{key}: missing required field")
    for key in sorted(set(obj) - allowed):
        errors.append(f"{path}.{key}: unknown field")


def _check_string_field(
    obj: dict[str, Any],
    key: str,
    path: str,
    errors: list[str],
    *,
    allow_empty: bool = False,
) -> None:
    if key not in obj:
        return
    value = obj[key]
    if not isinstance(value, str):
        errors.append(f"{path}.{key}: expected a string")
    elif not allow_empty and not value.strip():
        errors.append(f"{path}.{key}: expected a non-empty string")


def _check_integer_field(
    obj: dict[str, Any],
    key: str,
    path: str,
    errors: list[str],
    *,
    minimum: int | None = None,
) -> None:
    if key not in obj:
        return
    value = obj[key]
    if isinstance(value, bool) or not isinstance(value, int):
        errors.append(f"{path}.{key}: expected an integer")
    elif minimum is not None and value < minimum:
        errors.append(f"{path}.{key}: expected an integer >= {minimum}")
