"""Incrementally maintained task map. Evidence and guesses stay separated."""
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class TaskMap:
    def __init__(self, plan):
        self.goal = str(plan.get("goal") or "")
        self.scope = str(plan.get("scope") or "")
        self.constraints = list(plan.get("constraints") or [])
        self.progress = list(plan.get("progress") or [])
        self.dependencies = list(plan.get("dependencies") or [])
        self.evidence = list(plan.get("evidence") or [])
        self.issues = list(plan.get("issues") or [])
        self.uncertainties = list(plan.get("uncertainties") or [])
        self.acceptance = list(plan.get("acceptance") or [])
        self.feedback = []
        self._revision = 0

    @property
    def revision(self):
        return self._revision

    def update_observation(self, cells, changed=(), source="接口"):
        if not isinstance(cells, dict) or len(cells) > 200:
            raise ValueError("观测摘要无效")
        self._revision += 1
        facts = []
        for address in sorted(cells)[:200]:
            cell = cells[address]
            if not isinstance(cell, dict):
                continue
            facts.append(dict(address=address, cell_type=cell.get("cell_type"),
                              is_error=bool(cell.get("is_error")), changed=address in set(changed)))
        self.evidence = facts
        if changed:
            self.progress = [dict(key="observed_change", text=f"{len(set(changed))} 格发生变化",
                                  at=_now(), source=source)]
        self.uncertainties = [item for item in self.uncertainties
                              if not item.startswith("最近一次观测")]
        self.uncertainties.append(f"最近一次观测：{len(facts)} 格，逐格读取，非原子快照")
        return self

    def record_feedback(self, text):
        if type(text) is not str or not 1 <= len(text.strip()) <= 1200:
            raise ValueError("反馈须为1至1200字")
        self._revision += 1
        value = text.strip()
        self.feedback.append(dict(text=value, at=_now()))
        self.uncertainties.append("用户已补充说明，旧判断需按新说明重新评估")
        return value

    def add_issue(self, address, issue_type, evidence_strength="怀疑"):
        if type(address) is not str or type(issue_type) is not str:
            raise ValueError("问题字段无效")
        key = (address, issue_type.strip().casefold())
        if any((item.get("address"), item.get("issue_type", "").casefold()) == key for item in self.issues):
            return None
        item = dict(address=address, issue_type=issue_type.strip(), evidence_strength=evidence_strength,
                    status="open", at=_now())
        self.issues.append(item)
        self._revision += 1
        return item

    def mark_issue(self, address, issue_type, status):
        if status not in ("open", "resolved", "unresolved", "unknown"):
            raise ValueError("问题状态无效")
        for item in self.issues:
            if item.get("address") == address and item.get("issue_type") == issue_type:
                item["status"] = status
                item["updated_at"] = _now()
                self._revision += 1
                return item
        return None

    def view(self):
        return dict(goal=self.goal, scope=self.scope, constraints=list(self.constraints),
                    progress=list(self.progress), dependencies=list(self.dependencies),
                    evidence=list(self.evidence), issues=[dict(item) for item in self.issues],
                    uncertainties=list(self.uncertainties[-6:]),
                    acceptance=[dict(item) for item in self.acceptance],
                    feedback=list(self.feedback[-3:]), revision=self._revision)