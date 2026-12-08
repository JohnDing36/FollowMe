"""Service-side minimal task history: atomic files; no cell values, raw model text or full paths."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

FIELDS = ("record_id", "goal", "workbook_key", "workbook_fingerprint", "sheet", "requirements",
          "progress_state", "issues_summary", "status", "source", "recovery", "created_at", "updated_at")
STATUSES = ("completed", "pending_confirm", "paused", "in_progress")
_SAFE_RECORD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _safe_record_id(record_id):
    return type(record_id) is str and bool(_SAFE_RECORD_ID_RE.fullmatch(record_id))


def _valid_record(value):
    if not isinstance(value, dict):
        return False
    if not _safe_record_id(value.get("record_id")):
        return False
    if not isinstance(value.get("goal"), str) or not value["goal"].strip():
        return False
    if "updated_at" in value and not isinstance(value.get("updated_at"), str):
        return False
    if "created_at" in value and value.get("created_at") is not None and not isinstance(value.get("created_at"), str):
        return False
    if "status" in value and value.get("status") not in STATUSES:
        return False
    if "workbook_key" in value and value.get("workbook_key") is not None and not isinstance(value.get("workbook_key"), str):
        return False
    if "sheet" in value and value.get("sheet") is not None and not isinstance(value.get("sheet"), str):
        return False
    for list_key in ("requirements", "progress_state", "issues_summary"):
        if list_key in value and value.get(list_key) is not None and not isinstance(value.get(list_key), list):
            return False
    return True


def _sort_timestamp(item):
    value = item.get("updated_at")
    return value if isinstance(value, str) else ""


class TaskHistoryStore:
    def __init__(self, root):
        self.root = Path(root)

    def archive(self, record):
        value = {key: record.get(key) for key in FIELDS}
        for key in ("requirements", "progress_state", "issues_summary"):
            value[key] = list(value.get(key) or [])
        if not value.get("record_id"):
            value["record_id"] = str(uuid4())
        if not value.get("created_at"):
            value["created_at"] = _now()
        if not value.get("source"):
            value["source"] = "local"
        if not value.get("recovery"):
            value["recovery"] = "needs_authorization"
        value["updated_at"] = _now()
        if (not _safe_record_id(value.get("record_id"))
                or not isinstance(value.get("goal"), str) or not value["goal"].strip()
                or value.get("status") not in STATUSES
                or not isinstance(value.get("workbook_key"), str)
                or not isinstance(value.get("sheet"), str)):
            raise ValueError("任务记录不完整")
        self.root.mkdir(parents=True, exist_ok=True)
        root_resolved = self.root.resolve()
        target = (self.root / f"{value['record_id']}.json").resolve()
        if target.parent != root_resolved:
            raise ValueError("任务记录编号无效")
        temp = self.root / f".{value['record_id']}-{uuid4().hex}.tmp"
        try:
            with temp.open("x", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False, allow_nan=False)
            os.replace(temp, target)
        finally:
            if temp.exists():
                temp.unlink()
        return dict(value)

    def list(self):
        if not self.root.exists():
            return []
        records = []
        for path in sorted(self.root.glob("*.json")):
            try:
                if path.stat().st_size > 64 * 1024:
                    continue
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if _valid_record(value):
                records.append(dict(value))
        return sorted(records, key=_sort_timestamp, reverse=True)[:50]

    def load(self, record_id):
        if not _safe_record_id(record_id):
            raise ValueError("任务记录编号无效")
        root_resolved = self.root.resolve()
        path = (self.root / f"{record_id}.json").resolve()
        if path.parent != root_resolved or not path.is_file() or path.stat().st_size > 64 * 1024:
            raise ValueError("任务记录不存在或不可用")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError("任务记录损坏或不可用") from exc
        if not _valid_record(value) or value.get("record_id") != record_id:
            raise ValueError("任务记录不完整")
        return dict(value)