"""Three-state completion. Closing or an empty model answer never completes."""


def _acceptance_met(acceptance, cells):
    if not isinstance(acceptance, list) or not acceptance:
        return False
    result = all(item.get("status") == "satisfied" for item in acceptance if isinstance(item, dict))
    return bool(result)


def evaluate(*, task, cells, save_seen=False, close_seen=False, model_empty=False,
             guidance_finished=False, paused=False):
    if not isinstance(task, dict) or not isinstance(cells, dict):
        raise ValueError("完成核验输入无效")
    reasons = []
    acceptance = task.get("acceptance") or []
    met = _acceptance_met(acceptance, cells)
    if model_empty:
        reasons.append("模型返回空或未再报告，不能作为完成证据")
    if guidance_finished:
        reasons.append("指导步骤结束只代表一个小目标结束")
    if save_seen or close_seen:
        reasons.append("保存或关闭是收尾行为，不能单独证明目标达成")
    if met and (save_seen or close_seen):
        return dict(status="completed", reasons=reasons,
                    evidence="目标、验收条件与收尾行为共同满足",
                    task_completed=True)
    if met and not (save_seen or close_seen):
        reasons.append("验收条件已满足，但缺少合理收尾，暂待确认")
        return dict(status="pending", reasons=reasons, evidence="验收满足，收尾不足",
                    task_completed=False)
    if paused or close_seen:
        reasons.append("目标未获充分证明，用户已离开或暂停")
        return dict(status="paused", reasons=reasons, evidence="目标未证明完成",
                    task_completed=False)
    return dict(status="pending", reasons=reasons or ["证据不足，无法可靠证明目标达成"],
                evidence="证据不足", task_completed=False)