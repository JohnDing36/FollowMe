# 码道会话转录（FollowMe 统一数据协议 v0.1，2026-11-13 19:17–19:26）

> 由 Web 版码道工作台页面原文导出；账号为团队自有账号，机主路径已替换为 `<user>`。

```text
码道CodeArts
Beta
新建任务
工作台
第三方应用授权
任务（1）
FollowMe 统一数据协议 v0.1
刚刚
活动福利
定时任务
扩展
满意度评价
hid_9ssj6qbf6i4xzkj
体验版
FollowMe 统一数据协议 v0.1
你好，请帮我完成一个可直接复用的小任务。
背景：FollowMe 项目第一阶段已完成 Excel Adapter v0.1（把 Excel 工作簿解析成若干二维表），下一阶段要设计桌面端与云端后端之间的「统一数据协议 v0.1」。
请一次性给出完整、可直接运行的成果，不要省略代码：
1) JSON Schema 文件（draft 2020-12）：dataset 对象包含 schema_version、dataset_id、name、source（app、file_name、sheet_count、imported_at）、tables 数组（每项含 name、columns 数组（每项含 name、type、nullable、description）、rows 数组、row_count）；type 取值限定 string/number/integer/boolean/date/any；所有时间为 ISO8601 UTC 字符串。
2) Python 模块 followme/protocol.py：函数 validate_dataset(dataset: dict) -> list[str]，只用标准库，返回错误信息列表（合法时返回空列表）。
3) 示例 examples/valid.json、examples/invalid.json，以及 pytest 测试 tests/test_protocol.py（至少 3 个用例：合法数据、缺必需字段、类型错误）。
4) 最后列出文件目录结构，并给 3 行使用说明。
请直接输出方案和全部代码。
码道CodeArts
已完成 1m60s
方案要点

协议边界：v0.1 是“导入后数据集”的快照，顶层字段固定；v0.1 阶段严格拒绝未知字段（additionalProperties: false），便于后续版本显式演进。

Schema 与 Python 分工：JSON Schema 负责结构、枚举、格式、必填项；row_count == len(rows)、行宽等于列数、按列校验单元格类型这些无法用标准 JSON Schema 表达，由 validate_dataset 做深度校验。

时间：source.imported_at 必须是带 Z 或 +00:00 的 ISO 8601 UTC 字符串；date 列接受 YYYY-MM-DD 或 UTC 日期时间。

类型细节：integer 排除 bool；number 排除 bool 和 NaN/Infinity；any 跳过类型校验；nullable=false 的列出现 null 报错；重复列名报错。

错误定位：错误信息带完整路径，如 dataset.tables[0].rows[0][1]: expected number for column 'amount', got string，可直接映射到 Excel Adapter 的单元格。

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
  "name": "2026 Q4 销售台账",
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
          "description": "订单编号"
        },
        {
          "name": "amount",
          "type": "number",
          "nullable": false,
          "description": "含税金额"
        },
        {
          "name": "quantity",
          "type": "integer",
          "nullable": false,
          "description": "商品数量"
        },
        {
          "name": "paid",
          "type": "boolean",
          "nullable": false,
          "description": "是否已付款"
        },
        {
          "name": "order_date",
          "type": "date",
          "nullable": true,
          "description": "下单日期"
        },
        {
          "name": "remark",
          "type": "any",
          "nullable": true,
          "description": "自由备注"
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
          "description": "月份"
        },
        {
          "name": "total",
          "type": "number",
          "nullable": false,
          "description": "月度总额"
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
          "description": "订单编号"
        },
        {
          "name": "amount",
          "type": "number",
          "nullable": false,
          "description": "含税金额"
        },
        {
          "name": "paid",
          "type": "boolean",
          "nullable": false,
          "description": "是否已付款"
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

6. 辅助文件

followme/__init__.py：

python
from .protocol import validate_dataset

__all__ = ["validate_dataset"]
__version__ = "0.1.0"


conftest.py（让 pytest 直接找到 followme 包，无需安装）：

python
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


pyproject.toml：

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

目录结构
text
workspace/
├── conftest.py
├── pyproject.toml
├── schema/
│   └── dataset.schema.json
├── followme/
│   ├── __init__.py
│   └── protocol.py
├── examples/
│   ├── valid.json
│   └── invalid.json
└── tests/
    └── test_protocol.py

验证结果

python3 -m pytest -q：14 passed

examples/valid.json：validate_dataset 返回 []；jsonschema Draft 2020-12 校验 0 错误

examples/invalid.json：validate_dataset 返回 10 条错误；Schema 层另报 7 条结构错误（两层互补）

Schema 已通过 Draft202012Validator.check_schema() 自检

3 行使用说明
bash
cd /workspace && python3 -m pytest -q
python3 -c "import json; from followme.protocol import validate_dataset; print(validate_dataset(json.load(open('examples/valid.json'))))"


在 Excel Adapter 产出 dataset 字典后调用 validate_dataset(dataset)，返回空列表才上传云端，否则按错误路径回填到对应 sheet/单元格。

任务产物
16 个产物（JSON、PY、TOML、PYC、MD、GITIGNORE、TAG、FILE）
任务完成
共消耗积分: 7.34
1m60s
华
DeepSeek-V4.1-Flash-1017
连接到AtomGit
内容由AI生成
```
