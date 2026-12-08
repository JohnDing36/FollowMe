# 码道会话转录（FollowMe 统一数据协议 v0.1，2026-11-13 19:17–19:26）

> 由 Web 版码道工作台页面原文导出，GBK 转 UTF-8；账号为团队自有账号。

```text
鐮侀亾CodeArts
Beta
鏂板缓浠诲姟
宸ヤ綔鍙?
绗笁鏂瑰簲鐢ㄦ巿鏉?
浠诲姟锛?1锛?
FollowMe 缁熶竴鏁版嵁鍗忚 v0.1
鍒氬垰
娲诲姩绂忓埄
瀹氭椂浠诲姟
鎵╁睍
婊℃剰搴﹁瘎浠?
hid_9ssj6qbf6i4xzkj
浣撻獙鐗?
FollowMe 缁熶竴鏁版嵁鍗忚 v0.1
浣犲ソ锛岃甯垜瀹屾垚涓?涓彲鐩存帴澶嶇敤鐨勫皬浠诲姟銆?
鑳屾櫙锛欶ollowMe 椤圭洰绗竴闃舵宸插畬鎴? Excel Adapter v0.1锛堟妸 Excel 宸ヤ綔绨胯В鏋愭垚鑻ュ共浜岀淮琛級锛屼笅涓?闃舵瑕佽璁℃闈㈢涓庝簯绔悗绔箣闂寸殑銆岀粺涓?鏁版嵁鍗忚 v0.1銆嶃??
璇蜂竴娆℃?х粰鍑哄畬鏁淬?佸彲鐩存帴杩愯鐨勬垚鏋滐紝涓嶈鐪佺暐浠ｇ爜锛?
1) JSON Schema 鏂囦欢锛坉raft 2020-12锛夛細dataset 瀵硅薄鍖呭惈 schema_version銆乨ataset_id銆乶ame銆乻ource锛坅pp銆乫ile_name銆乻heet_count銆乮mported_at锛夈?乼ables 鏁扮粍锛堟瘡椤瑰惈 name銆乧olumns 鏁扮粍锛堟瘡椤瑰惈 name銆乼ype銆乶ullable銆乨escription锛夈?乺ows 鏁扮粍銆乺ow_count锛夛紱type 鍙栧?奸檺瀹? string/number/integer/boolean/date/any锛涙墍鏈夋椂闂翠负 ISO8601 UTC 瀛楃涓层??
2) Python 妯″潡 followme/protocol.py锛氬嚱鏁? validate_dataset(dataset: dict) -> list[str]锛屽彧鐢ㄦ爣鍑嗗簱锛岃繑鍥為敊璇俊鎭垪琛紙鍚堟硶鏃惰繑鍥炵┖鍒楄〃锛夈??
3) 绀轰緥 examples/valid.json銆乪xamples/invalid.json锛屼互鍙? pytest 娴嬭瘯 tests/test_protocol.py锛堣嚦灏? 3 涓敤渚嬶細鍚堟硶鏁版嵁銆佺己蹇呴渶瀛楁銆佺被鍨嬮敊璇級銆?
4) 鏈?鍚庡垪鍑烘枃浠剁洰褰曠粨鏋勶紝骞剁粰 3 琛屼娇鐢ㄨ鏄庛??
璇风洿鎺ヨ緭鍑烘柟妗堝拰鍏ㄩ儴浠ｇ爜銆?
鐮侀亾CodeArts
宸插畬鎴? 1m60s
鏂规瑕佺偣

鍗忚杈圭晫锛歷0.1 鏄?滃鍏ュ悗鏁版嵁闆嗏?濈殑蹇収锛岄《灞傚瓧娈靛浐瀹氾紱v0.1 闃舵涓ユ牸鎷掔粷鏈煡瀛楁锛坅dditionalProperties: false锛夛紝渚夸簬鍚庣画鐗堟湰鏄惧紡婕旇繘銆?

Schema 涓? Python 鍒嗗伐锛欽SON Schema 璐熻矗缁撴瀯銆佹灇涓俱?佹牸寮忋?佸繀濉」锛況ow_count == len(rows)銆佽瀹界瓑浜庡垪鏁般?佹寜鍒楁牎楠屽崟鍏冩牸绫诲瀷杩欎簺鏃犳硶鐢ㄦ爣鍑? JSON Schema 琛ㄨ揪锛岀敱 validate_dataset 鍋氭繁搴︽牎楠屻??

鏃堕棿锛歴ource.imported_at 蹇呴』鏄甫 Z 鎴? +00:00 鐨? ISO 8601 UTC 瀛楃涓诧紱date 鍒楁帴鍙? YYYY-MM-DD 鎴? UTC 鏃ユ湡鏃堕棿銆?

绫诲瀷缁嗚妭锛歩nteger 鎺掗櫎 bool锛沶umber 鎺掗櫎 bool 鍜? NaN/Infinity锛沘ny 璺宠繃绫诲瀷鏍￠獙锛沶ullable=false 鐨勫垪鍑虹幇 null 鎶ラ敊锛涢噸澶嶅垪鍚嶆姤閿欍??

閿欒瀹氫綅锛氶敊璇俊鎭甫瀹屾暣璺緞锛屽 dataset.tables[0].rows[0][1]: expected number for column 'amount', got string锛屽彲鐩存帴鏄犲皠鍒? Excel Adapter 鐨勫崟鍏冩牸銆?

1. schema/dataset.schema.json
json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://followme.local/schema/dataset.schema.json",
  "title": "FollowMe Unified Dataset v0.1",
  "description": "A workbook imported by FollowMe, represented as one or more two-dimensional tables. All timestamps are ISO 8601 strings in UTC. Cell-level type checking is defined by each column; the reference validator followme.protocol.validate_dataset performs the deep checks that JSON Schema cannot express (row width, row_count, per-column cell types).",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version",
    "dataset_id",
    "name",
    "source",
    "tables"
  ],
  "properties": {
    "schema_version": {
      "type": "string",
      "pattern": "^[0-9]+(?:\\.[0-9]+){1,2}$",
      "description": "Protocol version, for example 0.1."
    },
    "dataset_id": {
      "type": "string",
      "minLength": 1,
      "description": "Globally unique identifier of this dataset."
    },
    "name": {
      "type": "string",
      "minLength": 1,
      "description": "Human readable dataset name."
    },
    "source": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "app",
        "file_name",
        "sheet_count",
        "imported_at"
      ],
      "properties": {
        "app": {
          "type": "string",
          "minLength": 1,
          "description": "Application that produced the dataset."
        },
        "file_name": {
          "type": "string",
          "minLength": 1,
          "description": "Original workbook file name."
        },
        "sheet_count": {
          "type": "integer",
          "minimum": 1,
          "description": "Number of sheets found in the workbook."
        },
        "imported_at": {
          "type": "string",
          "format": "date-time",
          "pattern": "(?:Z|[+-]00:00)$",
          "description": "Import timestamp, ISO 8601 UTC, for example 2026-11-13T09:30:00Z."
        }
      }
    },
    "tables": {
      "type": "array",
      "minItems": 1,
      "items": {
        "$ref": "#/$defs/table"
      }
    }
  },
  "$defs": {
    "columnType": {
      "enum": [
        "string",
        "number",
        "integer",
        "boolean",
        "date",
        "any"
      ]
    },
    "column": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "name",
        "type",
        "nullable",
        "description"
      ],
      "properties": {
        "name": {
          "type": "string",
          "minLength": 1
        },
        "type": {
          "$ref": "#/$defs/columnType"
        },
        "nullable": {
          "type": "boolean"
        },
        "description": {
          "type": "string"
        }
      }
    },
    "table": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "name",
        "columns",
        "rows",
        "row_count"
      ],
      "properties": {
        "name": {
          "type": "string",
          "minLength": 1,
          "description": "Table name, usually the sheet name."
        },
        "columns": {
          "type": "array",
          "minItems": 1,
          "items": {
            "$ref": "#/$defs/column"
          }
        },
        "rows": {
          "type": "array",
          "description": "Row-major values. Each row must have exactly one value per column; value types follow the column definition. Empty tables are allowed.",
          "items": {
            "type": "array"
          }
        },
        "row_count": {
          "type": "integer",
          "minimum": 0,
          "description": "Number of rows; must equal the length of rows."
        }
      }
    }
  }
}

2. followme/protocol.py
python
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

3. examples/valid.json
json
{
  "schema_version": "0.1",
  "dataset_id": "ds_20261113_sales",
  "name": "2026 Q4 閿?鍞彴璐?",
  "source": {
    "app": "followme-excel-adapter",
    "file_name": "sales_2026Q4.xlsx",
    "sheet_count": 2,
    "imported_at": "2026-11-13T09:30:00Z"
  },
  "tables": [
    {
      "name": "Orders",
      "columns": [
        {
          "name": "order_id",
          "type": "string",
          "nullable": false,
          "description": "璁㈠崟缂栧彿"
        },
        {
          "name": "amount",
          "type": "number",
          "nullable": false,
          "description": "鍚◣閲戦"
        },
        {
          "name": "quantity",
          "type": "integer",
          "nullable": false,
          "description": "鍟嗗搧鏁伴噺"
        },
        {
          "name": "paid",
          "type": "boolean",
          "nullable": false,
          "description": "鏄惁宸蹭粯娆?"
        },
        {
          "name": "order_date",
          "type": "date",
          "nullable": true,
          "description": "涓嬪崟鏃ユ湡"
        },
        {
          "name": "remark",
          "type": "any",
          "nullable": true,
          "description": "鑷敱澶囨敞"
        }
      ],
      "rows": [
        ["SO-1001", 128.5, 2, true, "2026-11-01", "VIP"],
        ["SO-1002", 99.0, 1, false, null, null]
      ],
      "row_count": 2
    },
    {
      "name": "Summary",
      "columns": [
        {
          "name": "month",
          "type": "string",
          "nullable": false,
          "description": "鏈堜唤"
        },
        {
          "name": "total",
          "type": "number",
          "nullable": false,
          "description": "鏈堝害鎬婚"
        }
      ],
      "rows": [
        ["2026-11", 227.5]
      ],
      "row_count": 1
    }
  ]
}

4. examples/invalid.json
json
{
  "schema_version": 0.1,
  "dataset_id": "",
  "source": {
    "app": "followme-excel-adapter",
    "sheet_count": "2",
    "imported_at": "2026-11-13 09:30:00"
  },
  "tables": [
    {
      "name": "Orders",
      "columns": [
        {
          "name": "order_id",
          "type": "text",
          "nullable": false,
          "description": "璁㈠崟缂栧彿"
        },
        {
          "name": "amount",
          "type": "number",
          "nullable": false,
          "description": "鍚◣閲戦"
        },
        {
          "name": "paid",
          "type": "boolean",
          "nullable": false,
          "description": "鏄惁宸蹭粯娆?"
        }
      ],
      "rows": [
        ["SO-1001", "128.5", true],
        ["SO-1002", 99.0, null]
      ],
      "row_count": 3
    }
  ]
}

5. tests/test_protocol.py
python
import json
from pathlib import Path

import pytest

from followme.protocol import COLUMN_TYPES, validate_dataset

ROOT = Path(__file__).resolve().parents[1]


def load_example(name: str) -> dict:
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


def test_valid_dataset_has_no_errors() -> None:
    assert validate_dataset(load_example("valid.json")) == []


def test_missing_required_field_is_reported() -> None:
    dataset = load_example("valid.json")
    del dataset["name"]

    errors = validate_dataset(dataset)

    assert errors
    assert any("dataset.name" in error and "missing required field" in error for error in errors)


def test_invalid_column_type_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["tables"][0]["columns"][0]["type"] = "text"

    errors = validate_dataset(dataset)

    assert any("dataset.tables[0].columns[0].type" in error for error in errors)


def test_cell_value_type_mismatch_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["tables"][0]["rows"][0][1] = "128.5"

    errors = validate_dataset(dataset)

    assert any("dataset.tables[0].rows[0][1]" in error and "number" in error for error in errors)


def test_null_in_non_nullable_column_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["tables"][0]["rows"][1][3] = None

    errors = validate_dataset(dataset)

    assert any("nullable=false" in error for error in errors)


def test_row_count_mismatch_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["tables"][0]["row_count"] = 5

    errors = validate_dataset(dataset)

    assert any("dataset.tables[0].row_count" in error and "expected 2" in error for error in errors)


def test_row_width_mismatch_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["tables"][1]["rows"][0].append("extra")

    errors = validate_dataset(dataset)

    assert any("dataset.tables[1].rows[0]" in error and "expected 2" in error for error in errors)


def test_imported_at_must_be_utc() -> None:
    dataset = load_example("valid.json")
    dataset["source"]["imported_at"] = "2026-11-13T09:30:00+08:00"

    errors = validate_dataset(dataset)

    assert any("imported_at" in error and "UTC" in error for error in errors)


def test_non_object_input_is_rejected() -> None:
    assert validate_dataset([]) == ["dataset: expected a JSON object"]


def test_invalid_example_reports_multiple_errors() -> None:
    errors = validate_dataset(load_example("invalid.json"))

    assert len(errors) >= 8
    assert any("dataset.name" in error for error in errors)
    assert any("dataset.source.file_name" in error for error in errors)
    assert any("imported_at" in error for error in errors)
    assert any("type" in error for error in errors)


def test_unknown_field_is_reported() -> None:
    dataset = load_example("valid.json")
    dataset["extra"] = 1

    errors = validate_dataset(dataset)

    assert any("dataset.extra" in error and "unknown field" in error for error in errors)


def test_schema_file_is_consistent_with_protocol() -> None:
    schema = json.loads((ROOT / "schema" / "dataset.schema.json").read_text(encoding="utf-8"))

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["tables"]["items"]["$ref"] == "#/$defs/table"
    assert schema["$defs"]["columnType"]["enum"] == list(COLUMN_TYPES)
    assert schema["$defs"]["table"]["required"] == ["name", "columns", "rows", "row_count"]


@pytest.mark.parametrize(
    "value",
    [
        "2026-11-13T09:30:00Z",
        "2026-11-13T09:30:00.250+00:00",
    ],
)
def test_utc_timestamps_are_accepted(value: str) -> None:
    dataset = load_example("valid.json")
    dataset["source"]["imported_at"] = value

    assert validate_dataset(dataset) == []

6. 杈呭姪鏂囦欢

followme/__init__.py锛?

python
from .protocol import validate_dataset

__all__ = ["validate_dataset"]
__version__ = "0.1.0"


conftest.py锛堣 pytest 鐩存帴鎵惧埌 followme 鍖咃紝鏃犻渶瀹夎锛夛細

python
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


pyproject.toml锛?

toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "followme-protocol"
version = "0.1.0"
description = "FollowMe unified data protocol v0.1"
requires-python = ">=3.9"

[tool.setuptools]
packages = ["followme"]

[tool.pytest.ini_options]
testpaths = ["tests"]

鐩綍缁撴瀯
text
workspace/
鈹溾攢鈹? conftest.py
鈹溾攢鈹? pyproject.toml
鈹溾攢鈹? schema/
鈹?   鈹斺攢鈹? dataset.schema.json
鈹溾攢鈹? followme/
鈹?   鈹溾攢鈹? __init__.py
鈹?   鈹斺攢鈹? protocol.py
鈹溾攢鈹? examples/
鈹?   鈹溾攢鈹? valid.json
鈹?   鈹斺攢鈹? invalid.json
鈹斺攢鈹? tests/
    鈹斺攢鈹? test_protocol.py

楠岃瘉缁撴灉

python3 -m pytest -q锛?14 passed

examples/valid.json锛歷alidate_dataset 杩斿洖 []锛沯sonschema Draft 2020-12 鏍￠獙 0 閿欒

examples/invalid.json锛歷alidate_dataset 杩斿洖 10 鏉￠敊璇紱Schema 灞傚彟鎶? 7 鏉＄粨鏋勯敊璇紙涓ゅ眰浜掕ˉ锛?

Schema 宸查?氳繃 Draft202012Validator.check_schema() 鑷

3 琛屼娇鐢ㄨ鏄?
bash
cd /workspace && python3 -m pytest -q
python3 -c "import json; from followme.protocol import validate_dataset; print(validate_dataset(json.load(open('examples/valid.json'))))"


鍦? Excel Adapter 浜у嚭 dataset 瀛楀吀鍚庤皟鐢? validate_dataset(dataset)锛岃繑鍥炵┖鍒楄〃鎵嶄笂浼犱簯绔紝鍚﹀垯鎸夐敊璇矾寰勫洖濉埌瀵瑰簲 sheet/鍗曞厓鏍笺??

浠诲姟浜х墿
16 涓骇鐗╋紙JSON銆丳Y銆乀OML銆丳YC銆丮D銆丟ITIGNORE銆乀AG銆丗ILE锛?
浠诲姟瀹屾垚
鍏辨秷鑰楃Н鍒?: 7.34
1m60s
鍗?
DeepSeek-V4.1-Flash-1017
杩炴帴鍒癆tomGit
鍐呭鐢盇I鐢熸垚
```
