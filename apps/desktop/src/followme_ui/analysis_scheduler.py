"""Debounce, single in-flight analysis, bounded queue, quota and stale-drop."""
from time import monotonic


class AnalysisScheduler:
    def __init__(self, *, debounce=0.8, queue_limit=2, quota=20, clock=monotonic):
        if not 0 < debounce <= 5 or not 1 <= queue_limit <= 5 or not 1 <= quota <= 200:
            raise ValueError("调度参数无效")
        self.debounce = float(debounce)
        self.queue_limit = queue_limit
        self.quota = quota
        self.clock = clock
        self.used = 0
        self.inflight = None
        self.pending = []
        self.last_change = None
        self.last_signature = None
        self.paused = False
        self.degraded = None
        self.tokens = 0

    @property
    def remaining(self):
        return max(0, self.quota - self.used)

    @property
    def available(self):
        return not self.paused and self.degraded is None and self.remaining > 0

    def note_change(self, signature, now=None):
        if signature is None:
            return False
        if signature == self.last_signature:
            return False
        self.last_signature = signature
        self.last_change = self.clock() if now is None else now
        self.pending.append(signature)
        if len(self.pending) > self.queue_limit:
            self.pending = self.pending[-self.queue_limit:]
        return True

    def invalidate_observation(self):
        self.pending.clear()
        self.last_signature = None
        self.last_change = None

    def due(self, now=None):
        return self.delay_until_due(now) == 0

    def delay_until_due(self, now=None):
        if not self.available or self.inflight is not None or not self.pending or self.last_change is None:
            return None
        moment = self.clock() if now is None else now
        return max(0.0, self.debounce - (moment - self.last_change))

    def begin(self, now=None):
        if not self.available:
            return None
        if self.inflight is not None or not self.pending:
            return None
        self.tokens += 1
        self.inflight = dict(token=self.tokens, signature=self.pending.pop(0),
                             started=self.clock() if now is None else now)
        self.used += 1
        return self.inflight

    def complete(self, token, *, ok):
        if self.inflight is None or token != self.inflight["token"]:
            return None
        finished = self.inflight
        self.inflight = None
        if not ok:
            self.degrade("模型调用失败，已停止自动分析；不会自动重试，也不会切换备用模型")
        return finished

    def is_current(self, token):
        return self.inflight is not None and token == self.inflight["token"]

    def degrade(self, reason):
        self.degraded = str(reason or "自动分析已降级")

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def reset_quota(self):
        self.used = 0
        self.degraded = None

    def view(self):
        return dict(used=self.used, quota=self.quota, remaining=self.remaining,
                    inflight=bool(self.inflight), queued=len(self.pending),
                    paused=self.paused, degraded=self.degraded,
                    policy="单在途 / 有界队列 / 无自动重试 / 无备用模型")
