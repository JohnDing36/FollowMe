"""Local non-sensitive error-prevention habit memory store.

Stores strictly sanitized, non-PII, path-free prevention tips under
`<evidence_root>/.followme-local/habit-memory.json` using atomic write-and-replace
with symlink/reparse point protection. Every `record(...)` runs
`LocalPrivacyGateway` plus path-pattern sanitization/rejection so zero PII,
cell values, or full filesystem paths are ever persisted.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
from threading import Lock
from typing import Any, Iterable
from uuid import uuid4

from .privacy_gateway import LocalPrivacyGateway

MAX_HABIT_ENTRIES = 100

_FULLWIDTH_TRANS = str.maketrans(
    "０１２３４５６７８９"
    "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ"
    "ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"
    "＋－：／＼．＄\u3000",
    "0123456789"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "+-:/\\.$ ",
)

_WINDOWS_DRIVE_PATH_RE = re.compile(r"[A-Za-zＡ-Ｚａ-ｚ]:[/\\][^\s\"'<>|，。、；！？）」』】》]*")
_UNC_PATH_RE = re.compile(r"\\\\[^\s\"'<>|，。、；！？）」』】》]*")
_TRAVERSAL_PATH_RE = re.compile(
    r"(?:[^\s\"'<>|/\\，。、；！？）」』】》]*[/\\])*\.\.[/\\][^\s\"'<>|，。、；！？）」』】》]*"
    r"|(?:^|(?<=[\s\"'(<\[{（:]))\.[/\\][^\s\"'<>|，。、；！？）」』】》]+"
)
_POSIX_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_:/\\])/(?:Users|home|etc|var|tmp|opt|usr|bin|sbin|lib|root|mnt|media|proc|sys|dev|srv|boot|run|private|Applications|Library|System|Volumes)(?:/[^\s\"'<>|，。、；！？）」』】》]*)?"
    r"|(?:^|(?<=[\s\"'(<\[{（])|(?<=:)(?!/))/[A-Za-z0-9._\u4e00-\u9fff-]+(?:/[^\s\"'<>|，。、；！？）」』】》]*)+"
)
_ANY_BACKSLASH_PATH_RE = re.compile(
    r"(?:^|(?<=[\s\"'(<\[{（:]))[^\s\"'<>|/\\，。、；！？）」』】》]*\\[^\s\"'<>|，。、；！？）」』】》]*"
)
_REL_SLASH_FILE_PATH_RE = re.compile(
    r"(?:^|(?<=[\s\"'(<\[{（:]))(?:"
    r"[A-Za-z_\u4e00-\u9fff][A-Za-z0-9._\u4e00-\u9fff-]*(?:/[^\s\"'<>|/，。、；！？）」』】》]+){2,}"
    r"|[A-Za-z_\u4e00-\u9fff][A-Za-z0-9._\u4e00-\u9fff-]*(?:/[^\s\"'<>|/，。、；！？）」』】》]+)+\.[A-Za-z]{1,8}(?=$|[\s\"')>\]}），。、；;,.!?！？])"
    r")"
)
_PRIVACY_TOKEN_RE = re.compile(r"\[PRIVACY:(?:NAME|PHONE|ID|BANK|AMT)_\d+\]")

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

DEFAULT_PREVENTION_TIPS: dict[tuple[str, str], str] = {
    ("excel", "sum_range_omission"): "新增明细行后，请复核合计公式（SUM）的起止范围是否覆盖末行。",
    ("excel", "formula_error"): "出现 #REF!、#DIV/0! 或 #VALUE! 时，先检查引用单元格与除数是否为空。",
    ("excel", "calculation_pending"): "修改公式后若启用手动重算，请先按 F9 完成重算再核验结果。",
    ("excel", "merged_cells"): "关键统计列避免合并单元格，以免影响筛选、汇总与定位。",
    ("word", "export_pdf_check"): "输出为 PDF 前，请先更新自动目录并预览分页与页眉页脚。",
    ("word", "unsaved_revision"): "完成审阅修订与批注核对后，记得手动保存文档并确认非只读状态。",
    ("browser", "form_precheck"): "在网页表单提交前，先核对导出附件版本与关键字段是否齐全。",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    return False


def _normalize_fullwidth(text: str) -> str:
    translated = text.translate(_FULLWIDTH_TRANS)
    return re.sub(r"(?<=\d)[，](?=\d)", ",", translated)


def _contains_path_fragment(text: str) -> bool:
    if not text:
        return False
    norm = _normalize_fullwidth(text)
    return bool(
        _WINDOWS_DRIVE_PATH_RE.search(norm)
        or _UNC_PATH_RE.search(norm)
        or _TRAVERSAL_PATH_RE.search(norm)
        or _POSIX_PATH_RE.search(norm)
        or _ANY_BACKSLASH_PATH_RE.search(norm)
        or _REL_SLASH_FILE_PATH_RE.search(norm)
    )


def _sanitize_token(value: str, *, field_name: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} 不能为空")
    cleaned = _normalize_fullwidth(" ".join(value.strip().split()))
    if _contains_path_fragment(cleaned) or "\\" in cleaned or "/" in cleaned:
        raise ValueError(f"{field_name} 不能包含文件路径")
    gw = LocalPrivacyGateway(mask_all_numbers=True)
    masked, sess = gw.mask_text(cleaned)
    if sess.stats().total_masked > 0 or "[PRIVACY:" in masked:
        raise ValueError(f"{field_name} 不能包含敏感信息或具体数值")
    return cleaned.lower()[:max_len]


def _sanitize_tip(tip: str, *, gateway: LocalPrivacyGateway) -> str:
    raw = _normalize_fullwidth(" ".join(str(tip or "").strip().split()))
    if not raw:
        raise ValueError("习惯防错提示内容不能为空")

    # Strip/replace any filesystem path fragments before persistence
    cleaned = _WINDOWS_DRIVE_PATH_RE.sub("[本地路径]", raw)
    cleaned = _UNC_PATH_RE.sub("[本地路径]", cleaned)
    cleaned = _TRAVERSAL_PATH_RE.sub("[本地路径]", cleaned)
    cleaned = _POSIX_PATH_RE.sub("[本地路径]", cleaned)
    cleaned = _ANY_BACKSLASH_PATH_RE.sub("[本地路径]", cleaned)
    cleaned = _REL_SLASH_FILE_PATH_RE.sub("[本地路径]", cleaned)
    cleaned = cleaned.replace("\\", "/")
    cleaned = " ".join(cleaned.split())

    # Run LocalPrivacyGateway so zero PII or financial figures ever survive
    masked, session = gateway.mask_text(cleaned)
    if gateway.contains_raw_sensitive(masked, session):
        raise ValueError("习惯提示未通过本地脱敏检查，拒绝持久化")

    # Replace opaque privacy tokens with neutral non-sensitive wording
    sanitized = _PRIVACY_TOKEN_RE.sub("[已脱敏项]", masked)
    sanitized = " ".join(sanitized.split())[:180]
    if not sanitized or _contains_path_fragment(sanitized):
        raise ValueError("习惯提示包含无效路径或敏感信息")
    if len(sanitized.replace("[本地路径]", "").replace("[已脱敏项]", "").strip()) < 4:
        raise ValueError("习惯提示仅包含路径或敏感值，已拒绝记录")
    return sanitized


class HabitMemoryStore:
    """Atomic, privacy-scrubbed local habit memory store (max 100 entries)."""

    def __init__(self, evidence_root: Path | str | None = None) -> None:
        self._lock = Lock()
        self._gateway = LocalPrivacyGateway(mask_all_numbers=False)
        self._root = Path(evidence_root) if evidence_root is not None else None
        self._dir: Path | None = (self._root / ".followme-local") if self._root is not None else None
        self._file: Path | None = (self._dir / "habit-memory.json") if self._dir is not None else None
        self._entries: list[dict[str, Any]] = []
        if self._file is not None:
            self._load_locked()

    def _validate_storage_safety(self) -> None:
        if self._root is not None and _is_reparse_or_symlink(self._root):
            raise ValueError("证据目录为符号链接或重解析点，拒绝读写习惯记忆")
        if self._dir is not None and _is_reparse_or_symlink(self._dir):
            raise ValueError("习惯记忆目录为符号链接或重解析点，拒绝读写")
        if self._file is not None and _is_reparse_or_symlink(self._file):
            raise ValueError("习惯记忆文件为符号链接或重解析点，拒绝读写")

    def _load_locked(self) -> None:
        if self._file is None or not self._file.exists():
            self._entries = []
            return
        self._validate_storage_safety()
        try:
            if self._file.stat().st_size > 256 * 1024:
                self._entries = []
                return
            loaded = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            self._entries = []
            return
        if not isinstance(loaded, list):
            self._entries = []
            return
        clean: list[dict[str, Any]] = []
        for item in loaded[:MAX_HABIT_ENTRIES]:
            if (
                isinstance(item, dict)
                and isinstance(item.get("pattern_id"), str)
                and isinstance(item.get("app_category"), str)
                and isinstance(item.get("trigger_kind"), str)
                and isinstance(item.get("prevention_tip"), str)
            ):
                if _contains_path_fragment(item["prevention_tip"]):
                    continue
                clean.append(dict(item))
        self._entries = clean

    def _save_locked(self) -> None:
        if self._dir is None or self._file is None:
            return
        self._validate_storage_safety()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._validate_storage_safety()
        tmp = self._dir / f".habit-memory-{uuid4().hex}.tmp"
        try:
            with tmp.open("x", encoding="utf-8") as handle:
                json.dump(self._entries[:MAX_HABIT_ENTRIES], handle, ensure_ascii=False, allow_nan=False, indent=2)
            os.replace(tmp, self._file)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def record(
        self,
        app_category: str,
        trigger_kind: str,
        prevention_tip: str = "",
    ) -> dict[str, Any]:
        clean_cat = _sanitize_token(app_category, field_name="app_category", max_len=32)
        clean_trigger = _sanitize_token(trigger_kind, field_name="trigger_kind", max_len=64)

        raw_tip = str(prevention_tip or "").strip()
        if not raw_tip:
            raw_tip = DEFAULT_PREVENTION_TIPS.get((clean_cat, clean_trigger), "")
        clean_tip = _sanitize_tip(raw_tip, gateway=self._gateway)
        now = _now_iso()

        with self._lock:
            existing = next(
                (
                    item
                    for item in self._entries
                    if item["app_category"] == clean_cat and item["trigger_kind"] == clean_trigger
                ),
                None,
            )
            if existing is not None:
                existing["prevention_tip"] = clean_tip
                existing["count"] = int(existing.get("count", 1)) + 1
                existing["last_seen_at"] = now
                existing["dismissed"] = False
                entry = dict(existing)
            else:
                entry = {
                    "pattern_id": f"{clean_cat}:{clean_trigger}",
                    "app_category": clean_cat,
                    "trigger_kind": clean_trigger,
                    "prevention_tip": clean_tip,
                    "count": 1,
                    "dismissed": False,
                    "created_at": now,
                    "last_seen_at": now,
                }
                self._entries.append(entry)
                if len(self._entries) > MAX_HABIT_ENTRIES:
                    # Evict dismissed/oldest entries first to stay strictly <= 100
                    self._entries.sort(
                        key=lambda it: (not bool(it.get("dismissed")), int(it.get("count", 1)), it.get("last_seen_at", "")),
                        reverse=True,
                    )
                    self._entries = self._entries[:MAX_HABIT_ENTRIES]
            self._save_locked()
            return dict(entry)

    def recall(
        self,
        app_category: str | None = None,
        signals: Iterable[str] = (),
        limit: int = 3,
        *,
        include_defaults: bool = False,
    ) -> list[dict[str, Any]]:
        cat_norm = str(app_category or "").strip().lower()
        sig_tokens = [
            str(s).strip().lower()
            for s in (signals or ())
            if isinstance(s, str) and str(s).strip()
        ]
        max_items = max(1, min(int(limit or 3), 20))

        with self._lock:
            candidates = [
                dict(item)
                for item in self._entries
                if not item.get("dismissed") and (not cat_norm or item.get("app_category") == cat_norm)
            ]

        def _score(item: dict[str, Any]) -> tuple[int, int, str]:
            trig = str(item.get("trigger_kind") or "").lower()
            tip = str(item.get("prevention_tip") or "").lower()
            sig_hits = sum(1 for tok in sig_tokens if tok in trig or tok in tip)
            return (sig_hits, int(item.get("count", 1)), str(item.get("last_seen_at") or ""))

        candidates.sort(key=_score, reverse=True)
        out = candidates[:max_items]

        if include_defaults and len(out) < max_items:
            seen_ids = {item["pattern_id"] for item in out}
            for (d_cat, d_trig), d_tip in DEFAULT_PREVENTION_TIPS.items():
                if cat_norm and d_cat != cat_norm:
                    continue
                pid = f"{d_cat}:{d_trig}"
                if pid in seen_ids:
                    continue
                out.append(
                    {
                        "pattern_id": pid,
                        "app_category": d_cat,
                        "trigger_kind": d_trig,
                        "prevention_tip": d_tip,
                        "count": 0,
                        "dismissed": False,
                        "default_catalog": True,
                    }
                )
                if len(out) >= max_items:
                    break
        return out

    def dismiss(self, pattern_id: str) -> bool:
        pid = str(pattern_id or "").strip()
        if not pid:
            return False
        with self._lock:
            found = False
            for item in self._entries:
                if item.get("pattern_id") == pid:
                    item["dismissed"] = True
                    item["last_seen_at"] = _now_iso()
                    found = True
                    break
            if found:
                self._save_locked()
            return found

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            if self._file is not None:
                self._validate_storage_safety()
                if self._file.exists():
                    self._file.unlink()

    def list_all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._entries]
