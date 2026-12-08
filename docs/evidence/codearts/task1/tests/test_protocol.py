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
