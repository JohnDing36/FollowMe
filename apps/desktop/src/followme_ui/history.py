"""Minimal real task history; atomic files, no screen recording or raw model text."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

REQUIRED = ("id", "goal", "workbook", "sheet", "requirements", "progress", "issues",
            "status", "created_at", "updated_at")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _safe_id(value):
    return type(value) is str and bool(_SAFE_ID_RE.fullmatch(value))


def _valid(record):
    if not isinstance(record, dict) or any(key not in record for key in REQUIRED):
        return False
    return _safe_id(record.get("id")) \
        and all(isinstance(record[key], str) for key in ("goal", "workbook", "sheet", "status", "created_at", "updated_at")) \
        and isinstance(record.get("requirements"), list) \
        and isinstance(record.get("progress"), list) \
        and isinstance(record.get("issues"), list)


class HistoryStore:
    def __init__(self, root, *, directory=None):
        self.root = Path(directory) if directory else Path(root) / ".followme-local" / "history"

    def save(self, record):
        value = dict(record)
        value.setdefault("id", str(uuid4()))
        value.setdefault("created_at", _now())
        value["updated_at"] = _now()
        value.setdefault("requirements", [])
        value.setdefault("progress", [])
        value.setdefault("issues", [])
        value.setdefault("restore", dict(permission_restored=False, guidance_restored=False))
        value.pop("screen", None)
        value.pop("raw_model_response", None)
        if not _valid(value):
            raise ValueError("任务记录不完整")
        self.root.mkdir(parents=True, exist_ok=True)
        root_resolved = self.root.resolve()
        target = (self.root / f"{value['id']}.json").resolve()
        if target.parent != root_resolved:
            raise ValueError("任务记录编号无效")
        temp = self.root / f".{value['id']}-{uuid4().hex}.tmp"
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
            if _valid(value):
                records.append(dict(value))
        return sorted(
            records,
            key=lambda item: item["updated_at"] if isinstance(item.get("updated_at"), str) else "",
            reverse=True,
        )[:50]

    def load(self, record_id):
        if not _safe_id(record_id):
            raise ValueError("任务记录编号无效")
        root_resolved = self.root.resolve()
        path = (self.root / f"{record_id}.json").resolve()
        if path.parent != root_resolved or not path.is_file() or path.stat().st_size > 64 * 1024:
            raise ValueError("任务记录不存在或不可用")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise ValueError("任务记录损坏或不可用") from exc
        if not _valid(value) or value.get("id") != record_id:
            raise ValueError("任务记录不完整")
        return dict(value)