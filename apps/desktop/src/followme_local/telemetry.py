"""Real-time sanitized telemetry collector for FollowMe privacy, routing, and L1/L2 perception.

All stored metrics and snapshots are plain JSON-serializable aggregates and never
retain PII, API keys, cell values, or filesystem paths.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from .privacy_gateway import MaskStats

_TIERS = ("EDGE_LOCAL", "CLOUD_FAST", "CLOUD_STRONG", "CLOUD_VISION_L2")


def _safe_token(value: Any, *, max_len: int = 64, default: str = "") -> str:
    if not isinstance(value, str):
        return default
    cleaned = " ".join(value.strip().split())
    return cleaned[:max_len] or default


class TelemetryCollector:
    """Thread-safe telemetry aggregator exposed via TELEMETRY worker op."""

    def __init__(self, *, routing_mode: str = "auto") -> None:
        self._lock = Lock()
        self._requests_total: int = 0
        self._tier_counts: dict[str, int] = {tier: 0 for tier in _TIERS}
        self._last_tier: str = ""
        self._last_model: str = ""
        self._last_latency_ms: float = 0.0
        self._latency_sum_ms: float = 0.0
        self._l1_samples: int = 0
        self._l1_latency_sum_ms: float = 0.0
        self._l2_samples: int = 0
        self._l2_latency_sum_ms: float = 0.0
        self._tokens_sent: int = 0
        self._tokens_baseline: int = 0
        self._masking_counts: dict[str, int] = {
            "NAME": 0,
            "PHONE": 0,
            "ID_CARD": 0,
            "BANK_CARD": 0,
            "AMOUNT": 0,
            "total": 0,
            "restored": 0,
        }
        self._privacy_zero_leak_verified: bool = True
        self._routing_mode: str = _safe_token(routing_mode, default="auto")
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=16)

    def set_routing_mode(self, mode: str) -> None:
        with self._lock:
            self._routing_mode = _safe_token(mode, max_len=32, default="auto")

    def record_l1(
        self,
        latency_ms: float,
        *,
        op: str = "l1_perception",
        model: str = "local-l1-uia",
        preserve_last_cloud: bool = False,
    ) -> None:
        lat = max(0.0, float(latency_ms))
        model_label = _safe_token(model, max_len=64, default="local-l1-uia")
        with self._lock:
            self._l1_samples += 1
            self._l1_latency_sum_ms += lat
            self._tier_counts["EDGE_LOCAL"] += 1
            if not preserve_last_cloud or not self._last_tier:
                self._last_tier = "EDGE_LOCAL"
                self._last_model = model_label
                self._last_latency_ms = round(lat, 2)

    def record_edge(
        self,
        op: str,
        *,
        latency_ms: float = 0.0,
        tokens_baseline: int = 0,
        status: str = "ok",
    ) -> None:
        lat = max(0.0, float(latency_ms))
        base = max(0, int(tokens_baseline))
        with self._lock:
            self._requests_total += 1
            self._tier_counts["EDGE_LOCAL"] += 1
            self._last_tier = "EDGE_LOCAL"
            self._last_model = "local-edge"
            self._last_latency_ms = round(lat, 2)
            self._latency_sum_ms += lat
            self._tokens_baseline += base
            self._recent_events.append({
                "at": datetime.now(timezone.utc).isoformat(),
                "op": _safe_token(op, max_len=32, default="edge"),
                "tier": "EDGE_LOCAL",
                "model": "local-edge",
                "latency_ms": round(lat, 2),
                "tokens_sent": 0,
                "tokens_saved": base,
                "masked_count": 0,
                "status": _safe_token(status, max_len=32, default="ok"),
            })

    def record_cloud(
        self,
        *,
        op: str,
        tier: str,
        model: str,
        latency_ms: float,
        tokens_sent: int,
        tokens_baseline: int,
        mask_stats: MaskStats | dict[str, int] | None = None,
        zero_leak: bool = True,
        status: str = "ok",
    ) -> None:
        lat = max(0.0, float(latency_ms))
        sent = max(0, int(tokens_sent))
        baseline = max(sent, int(tokens_baseline))
        saved = max(0, baseline - sent)
        tier_key = tier if tier in self._tier_counts else "CLOUD_STRONG"
        model_label = _safe_token(model, max_len=64, default="maas")

        if isinstance(mask_stats, MaskStats):
            stats_dict = mask_stats.to_dict()
        elif isinstance(mask_stats, dict):
            stats_dict = {k: int(v) for k, v in mask_stats.items() if isinstance(v, (int, float))}
        else:
            stats_dict = {}

        masked_total = int(stats_dict.get("total_masked", 0))
        with self._lock:
            self._requests_total += 1
            self._tier_counts[tier_key] += 1
            self._last_tier = tier_key
            self._last_model = model_label
            self._last_latency_ms = round(lat, 2)
            self._latency_sum_ms += lat
            if tier_key == "CLOUD_VISION_L2":
                self._l2_samples += 1
                self._l2_latency_sum_ms += lat
            self._tokens_sent += sent
            self._tokens_baseline += baseline

            self._masking_counts["NAME"] += int(stats_dict.get("names", 0))
            self._masking_counts["PHONE"] += int(stats_dict.get("phones", 0))
            self._masking_counts["ID_CARD"] += int(stats_dict.get("id_cards", 0))
            self._masking_counts["BANK_CARD"] += int(stats_dict.get("bank_cards", 0))
            self._masking_counts["AMOUNT"] += int(stats_dict.get("amounts", 0))
            self._masking_counts["total"] += masked_total
            self._masking_counts["restored"] += int(stats_dict.get("restored_count", 0))

            if not zero_leak:
                self._privacy_zero_leak_verified = False

            self._recent_events.append({
                "at": datetime.now(timezone.utc).isoformat(),
                "op": _safe_token(op, max_len=32, default="cloud"),
                "tier": tier_key,
                "model": model_label,
                "latency_ms": round(lat, 2),
                "tokens_sent": sent,
                "tokens_saved": saved,
                "masked_count": masked_total,
                "status": _safe_token(status, max_len=32, default="ok"),
            })

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            avg_lat = round(self._latency_sum_ms / self._requests_total, 2) if self._requests_total else 0.0
            l1_avg = round(self._l1_latency_sum_ms / self._l1_samples, 2) if self._l1_samples else 0.0
            l2_avg = round(self._l2_latency_sum_ms / self._l2_samples, 2) if self._l2_samples else 0.0
            tokens_saved = max(0, self._tokens_baseline - self._tokens_sent)
            savings_pct = (
                round((tokens_saved / self._tokens_baseline) * 100.0, 1)
                if self._tokens_baseline > 0
                else 0.0
            )
            return {
                "requests_total": self._requests_total,
                "tier_counts": dict(self._tier_counts),
                "last_tier": self._last_tier,
                "last_model": self._last_model,
                "last_latency_ms": self._last_latency_ms,
                "avg_latency_ms": avg_lat,
                "l1_samples": self._l1_samples,
                "l1_avg_latency_ms": l1_avg,
                "l2_samples": self._l2_samples,
                "l2_avg_latency_ms": l2_avg,
                "tokens_sent": self._tokens_sent,
                "tokens_baseline": self._tokens_baseline,
                "tokens_saved": tokens_saved,
                "token_savings_pct": savings_pct,
                "masking_counts": dict(self._masking_counts),
                "privacy_zero_leak_verified": self._privacy_zero_leak_verified,
                "routing_mode": self._routing_mode,
                "recent_events": [dict(evt) for evt in self._recent_events],
            }
