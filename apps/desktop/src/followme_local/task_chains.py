"""Cross-application multi-step workflow handoff chains for FollowMe.

Lives strictly inside followme_local (worker/authority side). Never steals focus
or performs automated UI clicks; tracks user workflow steps across apps
(e.g., Excel/WPS 表格 -> Word/WPS 文字 -> Browser) and emits handoff cues.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

ChainStepStatus = Literal["pending", "active", "completed", "skipped"]
ChainStatus = Literal["active", "completed", "skipped"]

_PROCESS_APP_CATEGORY: dict[str, str] = {
    "excel.exe": "excel",
    "et.exe": "excel",
    "winword.exe": "word",
    "wps.exe": "word",
    "powerpnt.exe": "ppt",
    "wpp.exe": "ppt",
    "msedge.exe": "browser",
    "chrome.exe": "browser",
    "firefox.exe": "browser",
    "brave.exe": "browser",
    "code.exe": "code",
    "devenv.exe": "code",
    "idea64.exe": "code",
    "pycharm64.exe": "code",
    "notepad.exe": "editor",
    "feishu.exe": "chat",
    "wechat.exe": "chat",
    "weixin.exe": "chat",
    "qq.exe": "chat",
}

_CATEGORY_LABELS: dict[str, str] = {
    "excel": "Excel / WPS 表格",
    "word": "Word / WPS 文字",
    "ppt": "PPT / WPS 演示",
    "browser": "浏览器",
    "code": "代码编辑器",
    "editor": "文本编辑器",
    "chat": "即时通讯",
    "app": "桌面应用",
}

CHAIN_TEMPLATES: dict[str, dict[str, Any]] = {
    "excel_word_browser": {
        "title": "Excel → Word → 浏览器跨应用核对流",
        "steps": [
            {
                "app_category": "excel",
                "app_label": "Excel / WPS 表格",
                "goal": "核对表格明细、公式与汇总金额",
                "handoff_note": "在 Excel / WPS 表格完成数据核对后，切回 Word / WPS 文字整理结论。",
            },
            {
                "app_category": "word",
                "app_label": "Word / WPS 文字",
                "goal": "将核对结论写入报告并检查格式或导出 PDF",
                "handoff_note": "在 Word / WPS 文字完成排版修订或导出后，切到浏览器提交。",
            },
            {
                "app_category": "browser",
                "app_label": "浏览器",
                "goal": "在浏览器页面完成附件上传与最终确认提交",
                "handoff_note": "已到达最后一步：请在浏览器核对提交项并手动确认。",
            },
        ],
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def map_window_to_app_category(window_info: dict[str, Any] | None) -> str:
    """Resolve canonical cross-app category without stealing focus."""
    if not isinstance(window_info, dict):
        return ""
    proc = str(window_info.get("process") or "").strip().lower()
    if proc in _PROCESS_APP_CATEGORY:
        return _PROCESS_APP_CATEGORY[proc]
    cat = str(window_info.get("category") or "").strip().lower()
    if cat:
        return cat
    title = str(window_info.get("title") or "").strip().lower()
    if "wps 表格" in title or "excel" in title:
        return "excel"
    if "wps 文字" in title or "wps 办公" in title or "word" in title:
        return "word"
    if "wps 演示" in title or "powerpoint" in title:
        return "ppt"
    return ""


@dataclass
class ChainStep:
    step_id: str
    order: int
    app_category: str
    app_label: str
    goal: str
    handoff_note: str
    status: ChainStepStatus = "pending"
    matched_hwnd: int | None = None
    matched_title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TaskChain:
    chain_id: str
    title: str
    steps: list[ChainStep]
    current_index: int
    status: ChainStatus
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        completed_count = sum(1 for step in self.steps if step.status == "completed")
        skipped_count = sum(1 for step in self.steps if step.status == "skipped")
        return {
            "chain_id": self.chain_id,
            "title": self.title,
            "steps": [step.to_dict() for step in self.steps],
            "current_index": self.current_index,
            "status": self.status,
            "completed_count": completed_count,
            "skipped_count": skipped_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskChainManager:
    """Manages active cross-app workflow chains and non-intrusive handoff cues."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._chain: TaskChain | None = None

    def create_chain(
        self,
        title: str = "",
        *,
        template: str | None = None,
        steps: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        raw_steps: list[dict[str, Any]]
        effective_title = str(title or "").strip()[:120]

        if template:
            tpl = CHAIN_TEMPLATES.get(str(template).strip())
            if tpl is None:
                raise ValueError(f"未知的跨应用任务模板：{template}")
            raw_steps = list(tpl["steps"])
            if not effective_title:
                effective_title = tpl["title"]
        elif steps:
            if not isinstance(steps, list) or not 1 <= len(steps) <= 10:
                raise ValueError("跨应用任务流须包含 1 至 10 个步骤")
            raw_steps = steps
            if not effective_title:
                effective_title = "自定义跨应用任务流"
        else:
            tpl = CHAIN_TEMPLATES["excel_word_browser"]
            raw_steps = list(tpl["steps"])
            if not effective_title:
                effective_title = tpl["title"]

        parsed_steps: list[ChainStep] = []
        for idx, item in enumerate(raw_steps):
            if not isinstance(item, dict):
                raise ValueError("任务流步骤格式无效")
            cat = str(item.get("app_category") or "").strip().lower()[:32]
            if not cat:
                raise ValueError("每个任务流步骤须指定 app_category")
            label = str(item.get("app_label") or _CATEGORY_LABELS.get(cat, cat)).strip()[:60]
            goal = str(item.get("goal") or f"在 {label} 中完成当前步骤").strip()[:240]
            note = str(item.get("handoff_note") or f"请切换到 {label} 继续执行").strip()[:240]
            parsed_steps.append(
                ChainStep(
                    step_id=f"step_{idx + 1}",
                    order=idx + 1,
                    app_category=cat,
                    app_label=label,
                    goal=goal,
                    handoff_note=note,
                    status="active" if idx == 0 else "pending",
                )
            )

        now = _now_iso()
        chain = TaskChain(
            chain_id=uuid4().hex[:12],
            title=effective_title,
            steps=parsed_steps,
            current_index=0,
            status="active",
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._chain = chain
            return chain.to_dict()

    def status(self) -> dict[str, Any] | None:
        with self._lock:
            return self._chain.to_dict() if self._chain is not None else None

    def _move_to_next(self, finish_status: ChainStepStatus) -> dict[str, Any]:
        with self._lock:
            chain = self._chain
            if chain is None:
                raise ValueError("当前没有进行中的跨应用任务流")
            if chain.status in ("completed", "skipped"):
                return chain.to_dict()

            idx = chain.current_index
            if 0 <= idx < len(chain.steps):
                chain.steps[idx].status = finish_status

            next_idx = idx + 1
            while next_idx < len(chain.steps) and chain.steps[next_idx].status in ("completed", "skipped"):
                next_idx += 1

            if next_idx < len(chain.steps):
                chain.current_index = next_idx
                chain.steps[next_idx].status = "active"
                chain.status = "active"
            else:
                chain.current_index = max(0, len(chain.steps) - 1)
                chain.status = "completed" if any(s.status == "completed" for s in chain.steps) else "skipped"

            chain.updated_at = _now_iso()
            return chain.to_dict()

    def advance(self) -> dict[str, Any]:
        return self._move_to_next("completed")

    def skip(self) -> dict[str, Any]:
        return self._move_to_next("skipped")

    def reset(self) -> dict[str, Any] | None:
        with self._lock:
            chain = self._chain
            if chain is None:
                return None
            for idx, step in enumerate(chain.steps):
                step.status = "active" if idx == 0 else "pending"
                step.matched_hwnd = None
                step.matched_title = ""
            chain.current_index = 0
            chain.status = "active"
            chain.updated_at = _now_iso()
            return chain.to_dict()

    def on_foreground_window(self, window_info: dict[str, Any] | None) -> dict[str, Any] | None:
        """Return a non-intrusive handoff guidance cue if foreground app matches active/next step."""
        if not isinstance(window_info, dict):
            return None
        app_cat = map_window_to_app_category(window_info)
        if not app_cat:
            return None
        hwnd_raw = window_info.get("hwnd")
        hwnd = int(hwnd_raw) if isinstance(hwnd_raw, int) and hwnd_raw > 0 else None
        title = str(window_info.get("title") or "").strip()[:140]

        with self._lock:
            chain = self._chain
            if chain is None or chain.status != "active" or not chain.steps:
                return None

            idx = chain.current_index
            active_step = chain.steps[idx] if 0 <= idx < len(chain.steps) else None
            next_idx = idx + 1
            next_step = chain.steps[next_idx] if 0 <= next_idx < len(chain.steps) else None

            matched_idx: int | None = None
            matched_step: ChainStep | None = None
            is_next_handoff = False

            if active_step is not None and active_step.app_category == app_cat:
                matched_idx = idx
                matched_step = active_step
            elif next_step is not None and next_step.status == "pending" and next_step.app_category == app_cat:
                matched_idx = next_idx
                matched_step = next_step
                is_next_handoff = True

            if matched_step is None or matched_idx is None:
                return None

            matched_step.matched_hwnd = hwnd
            matched_step.matched_title = title
            chain.updated_at = _now_iso()

            total = len(chain.steps)
            return {
                "matched": True,
                "chain_id": chain.chain_id,
                "chain_title": chain.title,
                "step_index": matched_idx,
                "step_number": matched_idx + 1,
                "total_steps": total,
                "is_next_handoff": is_next_handoff,
                "app_category": matched_step.app_category,
                "app_label": matched_step.app_label,
                "goal": matched_step.goal,
                "title": f"跨应用接力 · 步骤 {matched_idx + 1}/{total}",
                "handoff_note": matched_step.handoff_note,
                "matched_hwnd": hwnd,
                "matched_title": title,
            }
