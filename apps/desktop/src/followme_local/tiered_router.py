"""Edge-cloud tiered MaaS router, unified ProtectedModelProxy, and SimulatedMaaSModel.

Covers every cloud model path (analyze, respond, understand, vision_locate, and
direct _send / send_tiered callers such as universal_guide and document_studio).
"""
from __future__ import annotations

from dataclasses import dataclass
import inspect
import json
import re
import time
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import ValidationError

from .model_client import (
    Advice,
    TaskAnswer,
    TaskUnderstanding,
    VisionModelResponse,
    _ResponseProblem,
    _choice_content,
    _estimate_tokens,
    strict_json,
)
from .model_port import LocalRejection, ModelUnavailable
from .privacy_gateway import LocalPrivacyGateway, PrivacySession
from .telemetry import TelemetryCollector

TIER_EDGE_LOCAL = "EDGE_LOCAL"
TIER_CLOUD_FAST = "CLOUD_FAST"
TIER_CLOUD_STRONG = "CLOUD_STRONG"
TIER_CLOUD_VISION_L2 = "CLOUD_VISION_L2"

RoutingMode = Literal["auto", "force_fast", "force_strong", "edge_only"]
_VALID_ROUTING_MODES = frozenset({"auto", "force_fast", "force_strong", "edge_only"})

_FAST_TASK_KINDS = frozenset({
    "hint",
    "quick_chat",
    "understand_simple",
    "universal_quick",
    "doc_chat",
    "scene_classify",
})
_STRONG_TASK_KINDS = frozenset({
    "analyze_audit",
    "reconcile_explain",
    "document_review",
    "workflow_plan",
    "universal_plan",
})

_CELL_ADDR_RE = re.compile(r"\b[A-Z]{1,3}\d+\b")
_PRIVACY_TOKEN_RE = re.compile(r"\[PRIVACY:[A-Z_]+_\d+\]")


def _safe_preview(text: Any, limit: int) -> str:
    """Truncate text without splitting any [PRIVACY:...] placeholder token."""
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    cut = limit
    for m in _PRIVACY_TOKEN_RE.finditer(raw):
        if m.start() < cut < m.end():
            cut = m.end()
            break
    return raw[:cut]


@dataclass(frozen=True)
class RoutingDecision:
    tier: str
    model_name: str
    max_tokens: int
    reason: str
    estimated_baseline_tokens: int
    reasoning_effort: str | None = None


class TieredMaaSRouter:
    """Selects EDGE_LOCAL / CLOUD_FAST / CLOUD_STRONG / CLOUD_VISION_L2 per task."""

    def __init__(self, routing_mode: RoutingMode = "auto") -> None:
        self._routing_mode: RoutingMode = "auto"
        self.routing_mode = routing_mode

    @property
    def routing_mode(self) -> RoutingMode:
        return self._routing_mode

    @routing_mode.setter
    def routing_mode(self, value: str) -> None:
        if value not in _VALID_ROUTING_MODES:
            raise ValueError(f"Unsupported routing mode: {value}")
        self._routing_mode = value  # type: ignore[assignment]

    def select_route(
        self,
        task_kind: str,
        *,
        cell_count: int = 0,
        has_formulas: bool = False,
        has_reconciliation: bool = False,
        deep_audit: bool = False,
        model_settings: Any = None,
    ) -> RoutingDecision:
        strong_name = (
            getattr(model_settings, "model", "") or "maas-strong"
            if model_settings is not None
            else "maas-strong"
        )
        fast_name = (
            (getattr(model_settings, "fast_model", "") or strong_name)
            if model_settings is not None
            else "maas-fast"
        )
        vision_name = (
            (getattr(model_settings, "vision_model", "") or strong_name)
            if model_settings is not None
            else "maas-vision"
        )
        base_effort = (
            str(getattr(model_settings, "reasoning_effort", "") or "").strip()
            if model_settings is not None
            else ""
        )
        fast_effort_cfg = (
            str(getattr(model_settings, "fast_reasoning_effort", "") or "").strip()
            if model_settings is not None
            else ""
        )
        strong_effort_cfg = (
            str(getattr(model_settings, "strong_reasoning_effort", "") or "").strip()
            if model_settings is not None
            else ""
        )
        fast_effort = fast_effort_cfg or "none"
        strong_effort = strong_effort_cfg or (base_effort or None)
        vision_effort = "none"

        if self._routing_mode == "edge_only":
            return RoutingDecision(
                tier=TIER_EDGE_LOCAL,
                model_name="local-edge",
                max_tokens=0,
                reason="edge_only_mode",
                estimated_baseline_tokens=2048,
                reasoning_effort=None,
            )

        if task_kind == "vision_l2":
            return RoutingDecision(
                tier=TIER_CLOUD_VISION_L2,
                model_name=vision_name,
                max_tokens=1024,
                reason="l2_opt_in_vision",
                estimated_baseline_tokens=3600,
                reasoning_effort=vision_effort,
            )

        if self._routing_mode == "force_fast":
            return RoutingDecision(
                tier=TIER_CLOUD_FAST,
                model_name=fast_name,
                max_tokens=1024,
                reason="force_fast_mode",
                estimated_baseline_tokens=4096,
                reasoning_effort=fast_effort,
            )

        if self._routing_mode == "force_strong":
            return RoutingDecision(
                tier=TIER_CLOUD_STRONG,
                model_name=strong_name,
                max_tokens=4096,
                reason="force_strong_mode",
                estimated_baseline_tokens=4096,
                reasoning_effort=strong_effort,
            )

        # routing_mode == "auto"
        is_strong = (
            task_kind in _STRONG_TASK_KINDS
            or deep_audit
            or has_reconciliation
            or cell_count > 40
            or has_formulas
        )
        if is_strong:
            reason = (
                "reconciliation"
                if has_reconciliation
                else "large_or_formula_sheet"
                if (cell_count > 40 or has_formulas)
                else f"strong_task:{task_kind}"
            )
            return RoutingDecision(
                tier=TIER_CLOUD_STRONG,
                model_name=strong_name,
                max_tokens=4096,
                reason=reason,
                estimated_baseline_tokens=4096,
                reasoning_effort=strong_effort,
            )

        if task_kind in _FAST_TASK_KINDS:
            return RoutingDecision(
                tier=TIER_CLOUD_FAST,
                model_name=fast_name,
                max_tokens=1024,
                reason=f"fast_task:{task_kind}",
                estimated_baseline_tokens=3200,
                reasoning_effort=fast_effort,
            )

        return RoutingDecision(
            tier=TIER_CLOUD_STRONG,
            model_name=strong_name,
            max_tokens=4096,
            reason=f"default_strong:{task_kind}",
            estimated_baseline_tokens=4096,
            reasoning_effort=strong_effort,
        )


class SimulatedMaaSModel:
    """Deterministic offline MaaS simulator for unconfigured demos & automated tests."""

    def __init__(self) -> None:
        self._settings = SimpleNamespace(
            model="maas-strong-sim",
            fast_model="maas-fast-sim",
            vision_model="maas-vision-sim",
        )
        self._last_usage: dict[str, Any] | None = None

    def status(self) -> dict[str, Any]:
        return {
            "state": "SIMULATED_OFFLINE",
            "verified_call": False,
            "model": "maas-strong-sim",
            "fast_model": "maas-fast-sim",
            "vision_model": "maas-vision-sim",
        }

    def last_usage(self) -> dict[str, Any] | None:
        return dict(self._last_usage) if self._last_usage is not None else None

    def _record_sim_usage(self, prompt_obj: Any, completion_obj: Any) -> dict[str, Any]:
        pt = _estimate_tokens(prompt_obj)
        ct = _estimate_tokens(completion_obj)
        usage = {
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": pt + ct,
            "estimated": True,
        }
        self._last_usage = usage
        return usage

    def analyze(
        self,
        *,
        task_instruction: str,
        authorized_snapshot_json: tuple[str, ...],
        reconciliation: dict[str, Any] | None = None,
        model_override: str | None = None,
    ) -> dict[str, Any]:
        observations = [json.loads(s) for s in authorized_snapshot_json]
        if not observations:
            result = {
                "summary": "离线模拟分析：当前暂无已授权单元格观测。",
                "hint": "请先读取当前已授权范围，再进行模拟分析。",
                "steps": [],
                "needs_clarification": True,
                "question": "请先读取当前工作表中的已授权观测单元格。",
            }
            self._record_sim_usage(task_instruction, result)
            return result

        target = next((o for o in observations if o.get("formula")), observations[-1])
        ev_id = target["evidence_id"]
        addr = target["address"]

        if reconciliation is not None:
            old_yuan = reconciliation.get("old", 0) / 100.0
            conf_yuan = reconciliation.get("confirmed", 0) / 100.0
            delta_yuan = reconciliation.get("delta", 0) / 100.0
            old_cell_addr = reconciliation.get("old_cell", addr)
            match_cell = next((o for o in observations if o.get("address") == old_cell_addr), target)
            ev_id = match_cell["evidence_id"]
            addr = match_cell["address"]
            summary = (
                f"离线模拟对账解释（非真实AI）：旧报表净额 {old_yuan:.2f} 元，"
                f"本地复算可确认净额 {conf_yuan:.2f} 元，差额 {delta_yuan:+.2f} 元。"
            )
            hint = "请对照本地复算逐笔调整明细核对旧报表公式范围。"
        else:
            val_preview = _safe_preview(target.get("value", ""), 40)
            inst_preview = _safe_preview(task_instruction, 40)
            summary = f"离线模拟分析（非真实AI）：针对「{inst_preview}」检查单元格 {addr}（值：{val_preview}）。"
            hint = f"建议优先核对 {addr} 的输入或公式口径，修改后重新读取确认。"

        result = {
            "summary": summary,
            "hint": hint,
            "steps": [
                {
                    "text": f"手动检查并核对单元格 {addr} 的数值与引用范围",
                    "target_evidence_id": ev_id,
                    "target_kind": "cell",
                    "target_address": addr,
                    "done_when": f"确认 {addr} 口径无误并重新读取观测",
                }
            ],
            "needs_clarification": False,
            "question": "",
            "issues": [],
        }
        self._record_sim_usage({"task": task_instruction, "observations": observations}, result)
        return result

    def respond(
        self,
        *,
        task_instruction: str,
        authorized_snapshot_json: tuple[str, ...],
        question: str,
        history: tuple[dict[str, str], ...] = (),
        model_override: str | None = None,
    ) -> dict[str, Any]:
        observations = [json.loads(s) for s in authorized_snapshot_json]
        if not observations:
            result = {
                "answer": "离线模拟回答（非真实AI）：当前暂无已读取的单元格观测。",
                "evidence_ids": [],
                "needs_clarification": True,
                "question": "请先读取已授权单元格后再提问。",
            }
            self._record_sim_usage(question, result)
            return result

        first = observations[0]
        last = observations[-1]
        focus = next(
            (o for o in observations if "[PRIVACY:" in str(o.get("value", ""))),
            last,
        )
        refs = [focus["evidence_id"]]
        if last["evidence_id"] != focus["evidence_id"]:
            refs.append(last["evidence_id"])
        sample_val = _safe_preview(focus.get("value", ""), 60)
        q_preview = _safe_preview(question, 40)
        result = {
            "answer": (
                f"离线模拟回答（非真实AI）：已基于 {focus['address']}（内容：{sample_val}）"
                f"等 {len(observations)} 个观测回答「{q_preview}」。"
            ),
            "evidence_ids": refs,
            "needs_clarification": False,
            "question": "",
        }
        self._record_sim_usage({"q": question, "obs": observations}, result)
        return result

    def understand(
        self,
        *,
        goal: str,
        workbook_context: str = "",
        model_override: str | None = None,
    ) -> dict[str, Any]:
        clean_goal = str(goal or "").strip() or "整理工作表"
        result = {
            "understood": True,
            "summary": f"离线模拟理解（非真实AI）：{_safe_preview(clean_goal, 120)}",
            "constraints": ["仅基于已授权观测分析，用户手动操作"],
            "small_goals": [
                {
                    "key": "goal_1",
                    "text": f"按目标「{_safe_preview(clean_goal, 80)}」核对并完善当前工作表",
                    "acceptance_keys": ["acc_review"],
                }
            ],
            "acceptance": [
                {
                    "key": "acc_review",
                    "text": "人工核验目标结果与关键单元格无误",
                    "source": f"源自用户目标「{_safe_preview(clean_goal, 40)}」",
                    "verify_kind": "review",
                    "verify_address": None,
                }
            ],
            "questions": [],
            "uncertainties": ["离线模拟模式：未连接真实云端大模型"],
        }
        self._record_sim_usage({"goal": clean_goal, "context": workbook_context}, result)
        return result

    def vision_locate(
        self,
        *,
        goal: str,
        image_png_b64: str,
        window_title: str = "",
        app_label: str = "",
        model_override: str | None = None,
    ) -> dict[str, Any]:
        clean_goal = str(goal or "").strip() or "目标控件"
        goal_preview = _safe_preview(clean_goal, 40)
        result = {
            "found": True,
            "label": goal_preview,
            "bbox_norm": [300, 220, 700, 380],
            "confidence": 0.86,
            "reason": f"离线模拟视觉定位（非真实AI）：针对「{goal_preview}」返回模拟定位区域",
        }
        self._record_sim_usage(clean_goal, result)
        return result

    def _send(
        self,
        system: str,
        content: Any,
        max_tokens: int,
        *,
        model_override: str | None = None,
    ) -> bytes:
        parsed: dict[str, Any] = {}
        if isinstance(content, str):
            try:
                loaded = json.loads(content)
                if isinstance(loaded, dict):
                    parsed = loaded
            except Exception:
                parsed = {}

        if "should_bubble" in system or ("window_title" in parsed and "process" in parsed and "controls" in parsed):
            title_low = str(parsed.get("window_title") or "").casefold()
            proc_low = str(parsed.get("process") or "").casefold()
            leisure_hints = (
                "抖音", "douyin", "bilibili", "哔哩哔哩", "youtube", "爱奇艺", "腾讯视频", "优酷",
                "直播", "音乐", "游戏", "steam", "小红书", "微博", "淘宝", "京东", "拼多多", "小说", "漫画",
            )
            is_leisure = any(k in title_low or k in proc_low for k in leisure_hints)
            reply_obj = {
                "scene": "leisure" if is_leisure else "work",
                "should_bubble": not is_leisure,
                "confidence": 0.92 if is_leisure else 0.78,
                "reason": "离线模拟识别为休闲娱乐场景，保持静默" if is_leisure else "离线模拟识别为办公/学习场景",
            }
            out_text = json.dumps(reply_obj, ensure_ascii=False)
        elif "target_control" in system or ("controls" in parsed and "question" not in parsed):
            controls = parsed.get("controls") or []
            goal = _safe_preview(parsed.get("goal") or "完成当前操作", 40)
            chosen_ctrl = controls[0]["name"] if controls and isinstance(controls[0], dict) else None
            reply_obj: Any = {
                "summary": f"离线模拟桌面指引（非真实AI）：围绕「{goal}」检查当前界面。",
                "steps": [
                    {
                        "title": "定位目标功能入口",
                        "instruction": f"在窗口中查看并点击「{chosen_ctrl or '主菜单'}」以执行「{goal}」。",
                        "target_control": chosen_ctrl,
                        "done_when": "目标界面或功能面板已展开",
                    }
                ],
            }
            out_text = json.dumps(reply_obj, ensure_ascii=False)
        elif "桌面工作助手" in system or ("controls" in parsed and "question" in parsed):
            controls = parsed.get("controls") or []
            q = _safe_preview(parsed.get("question") or "", 40)
            names = "、".join(c["name"] for c in controls[:3] if isinstance(c, dict) and c.get("name"))
            out_text = f"离线模拟桌面问答（非真实AI）：针对「{q}」，可先查看可见控件：{names or '主工具栏'}。"
        elif "local_findings" in parsed or "文档与代码审阅" in system:
            goal = str(parsed.get("goal") or "审阅文档")
            reply_obj = {
                "summary": f"离线模拟文档审阅（非真实AI）：已完成对「{_safe_preview(goal, 40)}」的结构化审阅建议。",
                "steps": [
                    {
                        "location": "全文重点段落",
                        "title": "核对关键表述与待完善项",
                        "action": f"结合目标「{_safe_preview(goal, 50)}」逐段检查占位符与逻辑衔接。",
                        "done_when": "确认修订后文本完整清晰",
                    }
                ],
            }
            out_text = json.dumps(reply_obj, ensure_ascii=False)
        elif "文档与代码问答" in system or ("excerpt" in parsed and "question" in parsed):
            q = _safe_preview(parsed.get("question") or "", 40)
            out_text = f"离线模拟文档问答（非真实AI）：针对「{q}」，请核对文档大纲及节选对应位置。"
        elif "bbox_norm" in system:
            goal = str(parsed.get("goal") or "目标")
            out_text = json.dumps(self.vision_locate(goal=goal, image_png_b64="sim"), ensure_ascii=False)
        elif "small_goals" in system or ("goal" in parsed and "workbook_context" in parsed):
            out_text = json.dumps(
                self.understand(
                    goal=str(parsed.get("goal") or ""),
                    workbook_context=str(parsed.get("workbook_context") or ""),
                ),
                ensure_ascii=False,
            )
        elif "evidence_ids" in system or "question" in parsed:
            obs = parsed.get("observations") or []
            snap = tuple(json.dumps(o, ensure_ascii=False) for o in obs)
            out_text = json.dumps(
                self.respond(
                    task_instruction=str(parsed.get("task") or ""),
                    authorized_snapshot_json=snap,
                    question=str(parsed.get("question") or ""),
                ),
                ensure_ascii=False,
            )
        else:
            obs = parsed.get("observations") or []
            snap = tuple(json.dumps(o, ensure_ascii=False) for o in obs)
            out_text = json.dumps(
                self.analyze(
                    task_instruction=str(parsed.get("task") or ""),
                    authorized_snapshot_json=snap,
                    reconciliation=parsed.get("reconciliation"),
                ),
                ensure_ascii=False,
            )

        usage = self._record_sim_usage(content, out_text)
        envelope = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": out_text},
                }
            ],
            "usage": usage,
        }
        return json.dumps(envelope, ensure_ascii=False).encode("utf-8")


def _accepts_kwarg(fn: Any, kwarg_name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == kwarg_name:
            return True
    return False


def _strip_structural_for_leak_check(text: str) -> str:
    return _CELL_ADDR_RE.sub("", text)


def _extract_observation_check_text(observations: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for cell in observations:
        if not isinstance(cell, dict):
            continue
        val = cell.get("value")
        if val is not None:
            parts.append(str(val))
        disp = cell.get("display_text")
        if isinstance(disp, str) and disp:
            parts.append(disp)
    return "\n".join(parts)


class ProtectedModelProxy:
    """Unified cloud wrapper enforcing privacy masking, tiered routing, schema-first validation, and telemetry."""

    def __init__(
        self,
        inner: Any,
        *,
        privacy_gateway: LocalPrivacyGateway | None = None,
        router: TieredMaaSRouter | None = None,
        telemetry: TelemetryCollector | None = None,
        display_routing_mode: str | None = None,
    ) -> None:
        self.inner = inner
        self.privacy_gateway = privacy_gateway or LocalPrivacyGateway()
        self.router = router or TieredMaaSRouter()
        self._display_routing_mode: str | None = display_routing_mode
        self.telemetry = telemetry or TelemetryCollector(
            routing_mode=display_routing_mode or self.router.routing_mode
        )
        self.last_decision: RoutingDecision | None = None
        self._last_usage: dict[str, Any] | None = None

    @property
    def _verified(self) -> bool:
        return bool(getattr(self.inner, "_verified", False))

    @_verified.setter
    def _verified(self, value: bool) -> None:
        if isinstance(self.inner, SimulatedMaaSModel):
            return
        try:
            setattr(self.inner, "_verified", bool(value))
        except Exception:
            pass

    def status(self) -> dict[str, Any]:
        st = self.inner.status()
        return dict(st) if isinstance(st, dict) else {"state": "UNKNOWN", "verified_call": False}

    def last_usage(self) -> dict[str, Any] | None:
        inner_last = getattr(self.inner, "last_usage", None)
        if callable(inner_last):
            val = inner_last()
            if val is not None:
                return val
        return dict(self._last_usage) if self._last_usage is not None else None

    def _model_settings(self) -> Any:
        settings = getattr(self.inner, "_settings", None)
        if settings is not None:
            return settings
        st = self.status()
        return SimpleNamespace(
            model=st.get("model") or "maas-strong",
            fast_model=st.get("fast_model") or st.get("model") or "maas-fast",
            vision_model=st.get("vision_model") or st.get("model") or "maas-vision",
        )

    def _enforce_not_edge_only(self, op: str, *, baseline_tokens: int = 1024) -> None:
        if self.router.routing_mode == "edge_only":
            self.telemetry.set_routing_mode("edge_only")
            self.telemetry.record_edge(op, latency_ms=0.0, tokens_baseline=baseline_tokens, status="blocked_edge_only")
            raise LocalRejection(
                "当前处于「仅本地边缘」模式，已阻止向云端发送数据",
                code="EDGE_ONLY_MODE",
                request_sent=False,
            )

    def _verify_zero_leak(self, check_text: str, session: PrivacySession) -> bool:
        sanitized = _strip_structural_for_leak_check(check_text)
        leaked = self.privacy_gateway.contains_raw_sensitive(sanitized, session)
        if leaked:
            raise LocalRejection(
                "本地脱敏自检未通过，已阻止外发未脱敏敏感信息",
                code="PRIVACY_LEAK_DETECTED",
                request_sent=False,
            )
        return True

    def _compute_usage_and_record(
        self,
        *,
        op: str,
        decision: RoutingDecision,
        prompt_obj: Any,
        response_obj: Any,
        elapsed_ms: float,
        session: PrivacySession,
        status: str = "ok",
    ) -> None:
        usage = None
        inner_last = getattr(self.inner, "last_usage", None)
        if callable(inner_last):
            usage = inner_last()
        if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
            tokens_sent = int(usage["total_tokens"])
            self._last_usage = dict(usage)
        else:
            pt = _estimate_tokens(prompt_obj)
            ct = _estimate_tokens(response_obj)
            tokens_sent = pt + ct
            self._last_usage = {
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "total_tokens": tokens_sent,
                "estimated": True,
            }
        if decision.tier in (TIER_CLOUD_FAST, TIER_CLOUD_VISION_L2):
            tokens_baseline = max(tokens_sent, decision.estimated_baseline_tokens)
        else:
            tokens_baseline = max(tokens_sent, int(tokens_sent * 1.15))

        self.telemetry.set_routing_mode(self._display_routing_mode or self.router.routing_mode)
        self.telemetry.record_cloud(
            op=op,
            tier=decision.tier,
            model=decision.model_name,
            latency_ms=elapsed_ms,
            tokens_sent=tokens_sent,
            tokens_baseline=tokens_baseline,
            mask_stats=session.stats(),
            zero_leak=True,
            status=status,
        )

    def analyze(
        self,
        *,
        task_instruction: str,
        authorized_snapshot_json: tuple[str, ...],
        reconciliation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._enforce_not_edge_only("analyze", baseline_tokens=2048)

        parsed_obs = [json.loads(item) for item in authorized_snapshot_json]
        cell_count = len(parsed_obs)
        has_formulas = any(bool(c.get("formula")) for c in parsed_obs if isinstance(c, dict))
        has_rec = reconciliation is not None
        low_inst = str(task_instruction or "").lower()
        deep_audit = any(kw in low_inst for kw in ("审计", "异常", "核对", "对账", "audit", "reconcile"))
        task_kind = (
            "reconcile_explain"
            if has_rec
            else "analyze_audit"
            if (cell_count > 40 or has_formulas or deep_audit)
            else "hint"
        )
        decision = self.router.select_route(
            task_kind,
            cell_count=cell_count,
            has_formulas=has_formulas,
            has_reconciliation=has_rec,
            deep_audit=deep_audit,
            model_settings=self._model_settings(),
        )
        self.last_decision = decision

        session = PrivacySession()
        masked_obs, _ = self.privacy_gateway.mask_observations(parsed_obs, session)
        observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
        observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
        masked_instruction, _ = self.privacy_gateway.mask_text(
            task_instruction,
            session,
            extra_names=observed_names,
            extra_amounts=observed_amounts,
        )
        masked_reconciliation = reconciliation
        if reconciliation is not None and self.privacy_gateway.mask_reconciliation:
            observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
            observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
            masked_reconciliation, _ = self.privacy_gateway.mask_payload(
                reconciliation,
                session,
                extra_names=observed_names,
                extra_amounts=observed_amounts,
            )

        check_str = masked_instruction + "\n" + _extract_observation_check_text(masked_obs)
        self._verify_zero_leak(check_str, session)

        masked_snapshots = tuple(json.dumps(c, ensure_ascii=False, allow_nan=False) for c in masked_obs)
        kwargs: dict[str, Any] = {
            "task_instruction": masked_instruction,
            "authorized_snapshot_json": masked_snapshots,
        }
        if masked_reconciliation is not None:
            kwargs["reconciliation"] = masked_reconciliation
        if _accepts_kwarg(self.inner.analyze, "model_override"):
            kwargs["model_override"] = decision.model_name
        if decision.reasoning_effort is not None and _accepts_kwarg(self.inner.analyze, "reasoning_effort_override"):
            kwargs["reasoning_effort_override"] = decision.reasoning_effort
        if decision.max_tokens and _accepts_kwarg(self.inner.analyze, "max_tokens_override"):
            kwargs["max_tokens_override"] = decision.max_tokens

        t0 = time.perf_counter()
        raw_response = self.inner.analyze(**kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # Validate schema BEFORE restoring any [PRIVACY:...] tokens
        try:
            Advice.model_validate(raw_response, context={"allow_text_only_advice": True})
        except ValidationError:
            raise LocalRejection(
                "模型返回的建议结构无效，未发布",
                code="MODEL_RESPONSE_INVALID",
                request_sent=True,
            ) from None

        restored = self.privacy_gateway.restore_response(raw_response, session, text_fields_only=True)
        self._compute_usage_and_record(
            op="analyze",
            decision=decision,
            prompt_obj={"task": masked_instruction, "observations": masked_obs},
            response_obj=raw_response,
            elapsed_ms=elapsed_ms,
            session=session,
        )
        return restored

    def respond(
        self,
        *,
        task_instruction: str,
        authorized_snapshot_json: tuple[str, ...],
        question: str,
        history: tuple[dict[str, str], ...] = (),
    ) -> dict[str, Any]:
        self._enforce_not_edge_only("respond", baseline_tokens=1800)

        parsed_obs = [json.loads(item) for item in authorized_snapshot_json]
        cell_count = len(parsed_obs)
        has_formulas = any(bool(c.get("formula")) for c in parsed_obs if isinstance(c, dict))
        decision = self.router.select_route(
            "quick_chat",
            cell_count=cell_count,
            has_formulas=has_formulas,
            model_settings=self._model_settings(),
        )
        self.last_decision = decision

        session = PrivacySession()
        masked_obs, _ = self.privacy_gateway.mask_observations(parsed_obs, session)
        observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
        observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
        masked_instruction, _ = self.privacy_gateway.mask_text(
            task_instruction,
            session,
            extra_names=observed_names,
            extra_amounts=observed_amounts,
        )
        observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
        observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
        masked_question, _ = self.privacy_gateway.mask_text(
            question,
            session,
            extra_names=observed_names,
            extra_amounts=observed_amounts,
        )
        observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
        observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
        masked_history = tuple(
            {
                "role": item["role"],
                "content": self.privacy_gateway.mask_text(
                    item["content"],
                    session,
                    extra_names=observed_names,
                    extra_amounts=observed_amounts,
                )[0],
            }
            if isinstance(item, dict) and "role" in item and "content" in item
            else item
            for item in history
        )

        check_parts = [
            masked_instruction,
            masked_question,
            _extract_observation_check_text(masked_obs),
            *(m.get("content", "") for m in masked_history if isinstance(m, dict)),
        ]
        self._verify_zero_leak("\n".join(check_parts), session)

        masked_snapshots = tuple(json.dumps(c, ensure_ascii=False, allow_nan=False) for c in masked_obs)
        kwargs: dict[str, Any] = {
            "task_instruction": masked_instruction,
            "authorized_snapshot_json": masked_snapshots,
            "question": masked_question,
            "history": masked_history,
        }
        if _accepts_kwarg(self.inner.respond, "model_override"):
            kwargs["model_override"] = decision.model_name
        if decision.reasoning_effort is not None and _accepts_kwarg(self.inner.respond, "reasoning_effort_override"):
            kwargs["reasoning_effort_override"] = decision.reasoning_effort
        if decision.max_tokens and _accepts_kwarg(self.inner.respond, "max_tokens_override"):
            kwargs["max_tokens_override"] = decision.max_tokens

        t0 = time.perf_counter()
        raw_response = self.inner.respond(**kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        try:
            TaskAnswer.model_validate(raw_response)
        except ValidationError:
            raise LocalRejection(
                "模型返回的回答结构无效，未发布",
                code="MODEL_RESPONSE_INVALID",
                request_sent=True,
            ) from None

        restored = self.privacy_gateway.restore_response(raw_response, session, text_fields_only=True)
        self._compute_usage_and_record(
            op="respond",
            decision=decision,
            prompt_obj={"task": masked_instruction, "q": masked_question, "obs": masked_obs},
            response_obj=raw_response,
            elapsed_ms=elapsed_ms,
            session=session,
        )
        return restored

    def understand(self, *, goal: str, workbook_context: str = "") -> dict[str, Any]:
        self._enforce_not_edge_only("understand", baseline_tokens=2048)

        ctx_str = str(workbook_context or "")
        task_kind = "workflow_plan" if len(ctx_str) > 1200 else "understand_simple"
        decision = self.router.select_route(
            task_kind,
            model_settings=self._model_settings(),
        )
        self.last_decision = decision

        session = PrivacySession()
        masked_context, _ = self.privacy_gateway.mask_workbook_context(ctx_str, session)
        observed_names = [raw for (cat, raw) in session._raw_to_token if cat == "NAME"]
        observed_amounts = [raw for (cat, raw) in session._raw_to_token if cat == "AMOUNT"]
        masked_goal, _ = self.privacy_gateway.mask_text(
            goal,
            session,
            extra_names=observed_names,
            extra_amounts=observed_amounts,
        )

        self._verify_zero_leak(masked_goal + "\n" + masked_context, session)

        kwargs: dict[str, Any] = {
            "goal": masked_goal,
            "workbook_context": masked_context,
        }
        if _accepts_kwarg(self.inner.understand, "model_override"):
            kwargs["model_override"] = decision.model_name
        if decision.reasoning_effort is not None and _accepts_kwarg(self.inner.understand, "reasoning_effort_override"):
            kwargs["reasoning_effort_override"] = decision.reasoning_effort
        if decision.max_tokens and _accepts_kwarg(self.inner.understand, "max_tokens_override"):
            kwargs["max_tokens_override"] = decision.max_tokens

        t0 = time.perf_counter()
        raw_response = self.inner.understand(**kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        try:
            TaskUnderstanding.model_validate(raw_response)
        except ValidationError:
            raise LocalRejection(
                "模型返回的目标理解结构无效，未发布",
                code="MODEL_RESPONSE_INVALID",
                request_sent=True,
            ) from None

        restored = self.privacy_gateway.restore_response(raw_response, session, text_fields_only=True)
        self._compute_usage_and_record(
            op="understand",
            decision=decision,
            prompt_obj={"goal": masked_goal, "workbook_context": masked_context},
            response_obj=raw_response,
            elapsed_ms=elapsed_ms,
            session=session,
        )
        return restored

    def vision_locate(
        self,
        *,
        goal: str,
        image_png_b64: str,
        window_title: str = "",
        app_label: str = "",
        model_override: str | None = None,
    ) -> dict[str, Any]:
        self._enforce_not_edge_only("vision_locate", baseline_tokens=3600)

        vision_fn = getattr(self.inner, "vision_locate", None)
        if not callable(vision_fn):
            raise ModelUnavailable(
                "当前模型端口不支持 L2 视觉定位",
                request_sent=False,
                code="VISION_UNSUPPORTED",
            )

        decision = self.router.select_route(
            "vision_l2",
            model_settings=self._model_settings(),
        )
        if model_override:
            decision = RoutingDecision(
                tier=decision.tier,
                model_name=model_override,
                max_tokens=decision.max_tokens,
                reason=decision.reason,
                estimated_baseline_tokens=decision.estimated_baseline_tokens,
            )
        self.last_decision = decision

        session = PrivacySession()
        masked_goal, _ = self.privacy_gateway.mask_text(goal, session)
        masked_title, _ = self.privacy_gateway.mask_text(window_title, session)
        self._verify_zero_leak(masked_goal + "\n" + masked_title, session)

        kwargs: dict[str, Any] = {
            "goal": masked_goal,
            "image_png_b64": image_png_b64,
            "window_title": masked_title,
            "app_label": app_label,
        }
        if _accepts_kwarg(vision_fn, "model_override"):
            kwargs["model_override"] = decision.model_name
        if decision.reasoning_effort is not None and _accepts_kwarg(vision_fn, "reasoning_effort_override"):
            kwargs["reasoning_effort_override"] = decision.reasoning_effort

        t0 = time.perf_counter()
        raw_response = vision_fn(**kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        try:
            VisionModelResponse.model_validate(raw_response)
        except ValidationError:
            raise LocalRejection(
                "视觉模型返回的结构无效，未发布定位",
                code="MODEL_RESPONSE_INVALID",
                request_sent=True,
            ) from None

        restored = self.privacy_gateway.restore_response(raw_response, session, text_fields_only=True)
        self._compute_usage_and_record(
            op="vision_l2",
            decision=decision,
            prompt_obj={"goal": masked_goal, "window_title": masked_title, "has_image": True},
            response_obj=raw_response,
            elapsed_ms=elapsed_ms,
            session=session,
        )
        return restored

    def send_tiered(
        self,
        system: str,
        content: Any,
        max_tokens: int,
        *,
        task_kind: str = "universal_quick",
        deep_audit: bool = False,
        model_override: str | None = None,
    ) -> bytes:
        self._enforce_not_edge_only(task_kind, baseline_tokens=2048)

        inner_send = getattr(self.inner, "_send", None)
        if not callable(inner_send):
            raise ModelUnavailable(
                "MaaS 尚未配置，不能向云端发送请求",
                request_sent=False,
                code="MODEL_NOT_CONFIGURED",
            )

        parsed_content = None
        if isinstance(content, str):
            stripped = content.strip()
            if stripped.startswith("{") and stripped.endswith("}"):
                try:
                    loaded = json.loads(content)
                    if isinstance(loaded, dict):
                        parsed_content = loaded
                except Exception:
                    parsed_content = None

        decision = self.router.select_route(
            task_kind,
            deep_audit=deep_audit,
            model_settings=self._model_settings(),
        )
        if model_override:
            decision = RoutingDecision(
                tier=decision.tier,
                model_name=model_override,
                max_tokens=decision.max_tokens,
                reason=decision.reason,
                estimated_baseline_tokens=decision.estimated_baseline_tokens,
            )
        self.last_decision = decision

        session = PrivacySession()
        if parsed_content is not None:
            masked_obj, _ = self.privacy_gateway.mask_payload(parsed_content, session)
            outbound_content: Any = json.dumps(masked_obj, ensure_ascii=False, allow_nan=False)
            check_str = outbound_content
        elif isinstance(content, str):
            outbound_content, _ = self.privacy_gateway.mask_text(content, session)
            check_str = outbound_content
        else:
            masked_obj, _ = self.privacy_gateway.mask_payload(content, session)
            outbound_content = masked_obj
            check_str = json.dumps(masked_obj, ensure_ascii=False, allow_nan=False)

        self._verify_zero_leak(check_str, session)

        chosen_max_tokens = decision.max_tokens or max_tokens
        kwargs: dict[str, Any] = {}
        if _accepts_kwarg(inner_send, "model_override"):
            kwargs["model_override"] = decision.model_name
        if decision.reasoning_effort is not None and _accepts_kwarg(inner_send, "reasoning_effort_override"):
            kwargs["reasoning_effort_override"] = decision.reasoning_effort

        t0 = time.perf_counter()
        raw_bytes = inner_send(system, outbound_content, chosen_max_tokens, **kwargs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        # Validate OpenAI envelope FIRST before restoring tokens
        try:
            assistant_text = _choice_content(raw_bytes)
        except _ResponseProblem as problem:
            raise ModelUnavailable(
                "模型返回结构无效，未发布",
                request_sent=True,
                code="MODEL_RESPONSE_INVALID",
                diagnostic=problem.diagnostic,
            ) from None

        # Restore tokens only on natural-language text fields
        restored_text = assistant_text
        try:
            parsed_reply = strict_json(assistant_text)
        except Exception:
            parsed_reply = None

        if isinstance(parsed_reply, (dict, list)):
            restored_reply = self.privacy_gateway.restore_response(
                parsed_reply, session, text_fields_only=True
            )
            restored_text = json.dumps(restored_reply, ensure_ascii=False, allow_nan=False)
        else:
            restored_text = session.restore_text(assistant_text)

        # Re-pack envelope bytes with restored text
        envelope = strict_json(raw_bytes.decode("utf-8"))
        envelope["choices"][0]["message"]["content"] = restored_text
        out_bytes = json.dumps(envelope, ensure_ascii=False, allow_nan=False).encode("utf-8")

        self._compute_usage_and_record(
            op=task_kind,
            decision=decision,
            prompt_obj=outbound_content,
            response_obj=restored_text,
            elapsed_ms=elapsed_ms,
            session=session,
        )
        return out_bytes

    def _send(
        self,
        system: str,
        content: Any,
        max_tokens: int,
        *,
        model_override: str | None = None,
        task_kind: str | None = None,
    ) -> bytes:
        inferred_kind = task_kind
        deep_audit = False
        if inferred_kind is None:
            parsed: dict[str, Any] = {}
            if isinstance(content, str):
                try:
                    loaded = json.loads(content)
                    if isinstance(loaded, dict):
                        parsed = loaded
                except Exception:
                    parsed = {}
            if "local_findings" in parsed or "文档与代码审阅" in system:
                inferred_kind = "document_review"
                deep_audit = True
            elif "文档与代码问答" in system or ("excerpt" in parsed and "question" in parsed):
                inferred_kind = "doc_chat"
            elif "controls" in parsed and "question" not in parsed:
                controls = parsed.get("controls") or []
                goal_len = len(str(parsed.get("goal") or ""))
                inferred_kind = "universal_plan" if (len(controls) > 15 or goal_len > 120) else "universal_quick"
            elif "controls" in parsed and "question" in parsed:
                inferred_kind = "universal_quick"
            else:
                inferred_kind = "universal_quick"

        return self.send_tiered(
            system,
            content,
            max_tokens,
            task_kind=inferred_kind,
            deep_audit=deep_audit,
            model_override=model_override,
        )
