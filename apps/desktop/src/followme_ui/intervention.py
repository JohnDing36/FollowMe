"""Quiet by default; intervene only on combined, evidenced signals."""

THRESHOLDS = {
    "quiet": dict(invalid=3, stall=240),
    "moderate": dict(invalid=2, stall=150),
    "active": dict(invalid=1, stall=120),
}


class InterventionEngine:
    def __init__(self, help_level="moderate"):
        self.help_level = help_level if help_level in THRESHOLDS else "moderate"
        self._last_key = None
        self._rejected = set()

    def set_help_level(self, level):
        if level in THRESHOLDS:
            self.help_level = level
            self._last_key = None

    def reject(self, key):
        if key:
            self._rejected.add(key)

    def evaluate(self, *, no_progress_seconds=0, repeated_invalid=0, recent_feedback=False,
                 important_issue=None, guidance_active=False, problem_key=None):
        if guidance_active:
            return dict(action="quiet", key=None, reason="指导进行中，抑制独立提醒以避双重弹窗")
        if important_issue and important_issue.get("evidence_strength") == "已证实":
            key = (important_issue.get("address"), important_issue.get("issue_type"))
            if key in self._rejected:
                return dict(action="quiet", key=key, reason="同一问题已被拒绝且无新证据")
            self._last_key = key
            return dict(action="error", key=key,
                        text="发现的错误：" + str(important_issue.get("issue_type") or "需核对"),
                        address=important_issue.get("address"), reason="证据充分，直接说明")
        rule = THRESHOLDS[self.help_level]
        invalid = repeated_invalid >= rule["invalid"]
        if not invalid:
            return dict(action="quiet", key=None,
                        reason="缺少真实编辑后的失败尝试；单纯停顿或轮询不构成受阻")
        if recent_feedback and repeated_invalid < rule["invalid"] + 1:
            return dict(action="quiet", key=None, reason="近期已有用户反馈，先不打扰")
        # Stable identity: the SAME unchanged problem must not re-appear on polling.
        # Only a further real failed edit (repeated_invalid grows) yields a new key.
        key = ("blocked", problem_key)
        if key in self._rejected or key == self._last_key:
            return dict(action="quiet", key=key, reason="同一未变化的受阻问题不重复打扰")
        self._last_key = key
        return dict(action="hint", key=key, text="可以先核对当前这一步的目标和输入范围，再继续。",
                    reason="同一处经多次真实编辑仍未解决")