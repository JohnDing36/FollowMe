#!/usr/bin/env python3
"""FollowMe v2 RDS + DCS Redis 存储适配层（纯 Python 标准库）。

设计目标
--------
1. 与 FollowMe ``apps/server/store.py`` 的 KV 接口约定保持兼容::

       store.put(namespace, key, value: dict) -> bool
       store.get(namespace, key) -> dict | None
       store.delete(namespace, key) -> bool
       store.list_keys(namespace) -> list[str]

2. 组合 RDS（持久层）+ DCS Redis（缓存层）的「写穿透 / 读回填」模式。

3. 落库前强制执行「零明文隐私守卫」：拒绝未脱敏的
   手机号 / 身份证 / 邮箱 / 银行卡，仅允许 ``[PRIVACY:*]`` 占位符。

说明
----
真实 RDS / Redis 驱动依赖第三方库（如 psycopg2、redis），本模块刻意仅依赖
标准库，因此内置 ``MemoryRdsBackend`` / ``MemoryRedisBackend`` 作为本地 Mock
后端，用于开发与自动化测试。生产环境可注入基于华为云 RDS / DCS 的等价实现，
二者接口保持一致即可无缝替换。
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "PrivacyViolation",
    "PrivacyGuard",
    "PersistenceBackend",
    "MemoryRdsBackend",
    "MemoryRedisBackend",
    "FollowMeStore",
    "create_store",
]


class PrivacyViolation(ValueError):
    """检测到未脱敏敏感信息时抛出，阻止数据落库。"""

    def __init__(self, categories: List[str]) -> None:
        self.categories = list(categories)
        super().__init__(
            "检测到未脱敏敏感信息 [" + ", ".join(self.categories) + "]"
            "，禁止落库；请改用 [PRIVACY:PHONE] 等占位符"
        )


class PrivacyGuard:
    """零明文隐私守卫。

    仅允许 ``[PRIVACY:XXX]`` 形式的占位符；一旦发现真实 PII 明文即拒绝。
    """

    # 合法占位符，例如 [PRIVACY:PHONE] / [PRIVACY:ID_CARD]
    PLACEHOLDER_RE = re.compile(r"\[PRIVACY:[A-Z0-9_]+\]")

    # (类别, 正则)；顺序仅影响报告顺序，不影响到拦截结果
    RULES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
        ("PHONE", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
        ("ID_CARD", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
        ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")),
        ("BANK_CARD", re.compile(r"(?<!\d)(?:62\d{14,17}|4\d{15}|5[1-5]\d{14})(?!\d)")),
    )

    def _to_text(self, value: Any) -> str:
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, default=str)

    def detect(self, value: Any) -> List[str]:
        """返回命中的敏感信息类别列表（已剔除合法占位符）。

        参数可以是字符串，也可以是任意可 JSON 序列化的对象（会深度扫描）。
        """
        text = self._to_text(value)
        scrubbed = self.PLACEHOLDER_RE.sub(" ", text)
        hits = [name for name, pattern in self.RULES if pattern.search(scrubbed)]
        return hits

    def enforce(self, value: Any) -> None:
        """校验 value 不含明文 PII；命中则抛出 :class:`PrivacyViolation`。"""
        hits = self.detect(value)
        if hits:
            raise PrivacyViolation(sorted(set(hits)))

    @staticmethod
    def is_placeholder(text: str) -> bool:
        """判断字符串是否为纯占位符（不含其它内容）。"""
        return bool(PrivacyGuard.PLACEHOLDER_RE.fullmatch(text.strip()))


class PersistenceBackend:
    """持久层接口约定（RDS 实现需与此保持一致）。"""

    def put(self, namespace: str, key: str, value: Dict[str, Any]) -> bool:
        raise NotImplementedError

    def get(self, namespace: str, key: str) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def delete(self, namespace: str, key: str) -> bool:
        raise NotImplementedError

    def list_keys(self, namespace: str) -> List[str]:
        raise NotImplementedError


class MemoryRdsBackend(PersistenceBackend):
    """本地 Mock RDS（关系型持久层）。

    生产环境替换为基于华为云 RDS（PostgreSQL / MySQL）的等价实现即可。
    """

    def __init__(self) -> None:
        self._rows: Dict[Tuple[str, str], str] = {}
        self._lock = threading.Lock()

    def put(self, namespace: str, key: str, value: Dict[str, Any]) -> bool:
        with self._lock:
            self._rows[(namespace, key)] = json.dumps(value, ensure_ascii=False)
        return True

    def get(self, namespace: str, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            raw = self._rows.get((namespace, key))
        return json.loads(raw) if raw is not None else None

    def delete(self, namespace: str, key: str) -> bool:
        with self._lock:
            return self._rows.pop((namespace, key), None) is not None

    def list_keys(self, namespace: str) -> List[str]:
        with self._lock:
            return sorted(k for (ns, k) in self._rows if ns == namespace)


class MemoryRedisBackend:
    """本地 Mock DCS Redis 缓存层（带 TTL 与命中统计）。"""

    def __init__(self, ttl: int = 300) -> None:
        self.ttl = ttl
        self._data: Dict[Tuple[str, str], Tuple[str, Optional[float]]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def set(self, namespace: str, key: str, value: Dict[str, Any]) -> bool:
        expire_at = (time.time() + self.ttl) if self.ttl else None
        raw = json.dumps(value, ensure_ascii=False)
        with self._lock:
            self._data[(namespace, key)] = (raw, expire_at)
        return True

    def get(self, namespace: str, key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            item = self._data.get((namespace, key))
            if item is None:
                self.misses += 1
                return None
            raw, expire_at = item
            if expire_at is not None and now >= expire_at:
                self._data.pop((namespace, key), None)
                self.misses += 1
                return None
            self.hits += 1
        return json.loads(raw)

    def invalidate(self, namespace: str, key: str) -> bool:
        with self._lock:
            return self._data.pop((namespace, key), None) is not None


class FollowMeStore:
    """FollowMe 存储适配层：RDS 持久 + Redis 缓存 + 零明文守卫。

    写路径：PrivacyGuard 强校验 -> 穿透写 RDS -> 回填 Redis 缓存。
    读路径：优先命中 Redis 缓存 -> 未命中回源 RDS 并回填缓存。
    """

    def __init__(
        self,
        rds: Optional[PersistenceBackend] = None,
        redis: Optional[MemoryRedisBackend] = None,
        guard: Optional[PrivacyGuard] = None,
        cache_ttl: int = 300,
    ) -> None:
        self.rds: PersistenceBackend = rds if rds is not None else MemoryRdsBackend()
        self.redis: MemoryRedisBackend = (
            redis if redis is not None else MemoryRedisBackend(cache_ttl)
        )
        self.guard: PrivacyGuard = guard if guard is not None else PrivacyGuard()

    def put(self, namespace: str, key: str, value: Dict[str, Any]) -> bool:
        # 1) 落库前强制执行零明文隐私守卫
        self.guard.enforce(value)
        # 2) 写穿透到 RDS 持久层
        ok = self.rds.put(namespace, key, value)
        # 3) 回填 / 更新 Redis 缓存
        if ok:
            self.redis.set(namespace, key, value)
        return ok

    def get(self, namespace: str, key: str) -> Optional[Dict[str, Any]]:
        cached = self.redis.get(namespace, key)
        if cached is not None:
            return cached
        value = self.rds.get(namespace, key)
        if value is not None:
            self.redis.set(namespace, key, value)
        return value

    def delete(self, namespace: str, key: str) -> bool:
        removed = self.rds.delete(namespace, key)
        self.redis.invalidate(namespace, key)
        return removed

    def list_keys(self, namespace: str) -> List[str]:
        return self.rds.list_keys(namespace)


def create_store(cache_ttl: int = 300) -> FollowMeStore:
    """工厂函数：返回一个使用本地 Mock 后端的 FollowMeStore（测试/开发用）。"""
    return FollowMeStore(cache_ttl=cache_ttl)
