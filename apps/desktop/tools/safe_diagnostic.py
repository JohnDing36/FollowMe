"""Fixed-token allow-list for model failure diagnostics.

Only stage/check/reason/target tokens, safe field paths and error types may
leave the model boundary. Model text, request bodies, credentials and header
values are never part of a diagnostic.
"""
import re

_SAFE_STAGES = {
    "observation_json", "observation_shape", "request_shape", "envelope",
    "response_json", "finish_reason", "json_parse", "schema", "evidence",
    "transport", "http", "unexpected",
    "request_serialize", "request_url", "transport_internal",
}
_SAFE_CHECKS = {
    "raw", "envelope", "choices", "choice_count", "choice", "message", "role",
    "tool_calls", "content", "count", "item", "identity", "address", "question",
    "history",
}
_SAFE_REASONS = {"unknown_evidence", "address_mismatch"}
_SAFE_TARGETS = {"steps", "issues", "answer"}
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_.\[\]<>]{1,120}$")
_TOKEN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TYPE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")


def safe_token(value):
    return value if type(value) is str and _TOKEN.match(value) else None


def safe_diagnostic(diagnostic):
    """Keep only fixed stage/field-path/error-type tokens; never model text."""
    if type(diagnostic) is not dict:
        return None
    stage = diagnostic.get("stage")
    if type(stage) is not str or stage not in _SAFE_STAGES:
        return None
    result = {"stage": stage}
    exception_type = diagnostic.get("exception_type")
    if type(exception_type) is str and _TYPE_NAME.match(exception_type):
        result["exception_type"] = exception_type
    for key, allowed in (("check", _SAFE_CHECKS), ("reason", _SAFE_REASONS), ("target", _SAFE_TARGETS)):
        value = diagnostic.get(key)
        if type(value) is str and value in allowed:
            result[key] = value
    codes = diagnostic.get("codes")
    if type(codes) is list:
        safe_codes = [code for code in (safe_token(item) for item in codes[:8]) if code]
        if safe_codes:
            result["codes"] = safe_codes
    errors = diagnostic.get("errors")
    if type(errors) is list:
        items = []
        for item in errors[:5]:
            if type(item) is not dict:
                continue
            path, error = item.get("path"), safe_token(item.get("error"))
            if error is None or type(path) is not str or not _SAFE_PATH.match(path):
                continue
            items.append({"path": path, "error": error})
        if items:
            result["errors"] = items
    shape = diagnostic.get("shape")
    if type(shape) is dict:
        safe_shape = {}
        if type(shape.get("needs_clarification")) is bool:
            safe_shape["needs_clarification"] = shape["needs_clarification"]
        count = shape.get("step_count")
        if type(count) is int and 0 <= count <= 8:
            safe_shape["step_count"] = count
        for key in ("question_present", "question_nonempty", "question_blank"):
            if type(shape.get(key)) is bool:
                safe_shape[key] = shape[key]
        for key in ("understood",):
            if type(shape.get(key)) is bool:
                safe_shape[key] = shape[key]
        for key in ("small_goal_count", "acceptance_count", "question_count", "uncertainty_count"):
            count = shape.get(key)
            if type(count) is int and 0 <= count <= 12:
                safe_shape[key] = count
        if safe_shape:
            result["shape"] = safe_shape
    return result