"""Plain-data error cards for the local task window.

Cards describe what failed, whether a request may already have left the
machine, and which manual recovery steps apply. They never retry, never call a
model, and never turn a failure into an optimistic success message.
"""
import re

MAX_DETAIL = 600

_SECRET_PATTERNS = (
    (re.compile(r"(?i)HTTP/\d+(?:\.\d+)?\s+\d{3}[^\r\n]{0,120}"), "HTTP <已隐藏响应状态行>"),
    (re.compile(r"\{[^{}\r\n]{1,800}\}"), "{<已隐藏响应正文>}"),
    (re.compile(r"(?i)\bbearer\s+\S+"), "Bearer <已隐藏>"),
    (re.compile(r"(?i)\bauthorization\s*[=:]\s*[^\s,;]+(?:\s+[^\s,;]+)?"), "Authorization: <已隐藏>"),
    (re.compile(r"(?i)\b(?:x-)?api[-_]?key\s*[=:]\s*[^\s,;]+"), "api-key: <已隐藏>"),
    (re.compile(r"(?i)\b(?:access_)?token\s*[=:]\s*[^\s,;&]+"), "token=<已隐藏>"),
    (re.compile(r"(?i)\b(MAAS_(?:API_)?KEY\s*[=:]\s*)\S+"), r"\1<已隐藏>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "<已隐藏>"),
    (re.compile(r"(?i)\b(https?://)[^\s/@:]+:[^\s/@]+@"), r"\1<已隐藏>@"),
    (re.compile(r"\b[A-Fa-f0-9]{32,}\b"), "<已隐藏>"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"), "<已隐藏>"),
)


def redact(message):
    """Remove obvious credential echoes and bound display length."""
    if type(message) is not str:
        return ""
    text = message.strip()
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    if len(text) > MAX_DETAIL:
        text = text[:MAX_DETAIL] + "…（已截断）"
    return text


READ_ACTIONS = (
    "结束 Excel 单元格编辑并切回已确认的工作簿和工作表",
    "再次显式点击读取；不会自动重读",
    "工作簿关闭或重开后，先撤销读取，再查看范围并重新确认",
)
MODEL_ACTIONS = (
    "确认本机模型配置有效，且云传输已在主窗口单独授权",
    "显式重新读取后再发送；不会自动重试或切换备用模型",
    "需要改变任务目标或范围时，新建任务而不是沿用旧确认",
)
CHAT_ACTIONS = (
    "重新读取当前范围会建立新的对话上下文",
    "检查本机模型配置、云许可和观测是否仍有效",
    "再次发送由你显式点击；已发送的请求无法撤回",
)
UNDERSTAND_ACTIONS = (
    "确认本机模型配置有效，且云传输已单独授权",
    "需要时显式重新执行目标理解；不会自动重试或切换备用模型",
    "目标或范围变化时新建任务，而不是沿用未完成的旧理解",
)

# Fixed labels for local diagnostic stages. Diagnostics carry only these stage
# tokens, safe field paths and error types - never model text or request bytes.
_STAGE_LABELS = {
    "transport": "传输失败或超时",
    "transport_internal": "传输层内部异常（是否已发送未知）",
    "http": "HTTP 状态错误",
    "request_serialize": "请求内容无法序列化（本地，未发送）",
    "request_url": "模型地址或端口无效（本地，未发送）",
    "envelope": "响应信封结构无效",
    "response_json": "响应 JSON 无法解析",
    "finish_reason": "生成未正常结束（finish_reason）",
    "json_parse": "回复内容 JSON 无法解析",
    "schema": "回复结构不符合契约",
    "evidence": "证据引用不一致",
    "unexpected": "未分类异常",
}

# Stable codes supplied by the point where the failure is unambiguous. They
# only refine the fixed title/recovery text for model operations.
_CODE_TITLES = {
    "MODEL_NOT_CONFIGURED": "模型未配置，未发送",
    "MODEL_NOT_SENT": "模型请求未发送",
    "MODEL_INPUT_TOO_LARGE": "输入过大，未发送",
    "NO_OBSERVATION": "没有可分析的观测，未发送",
    "INVALID_REQUEST": "请求无效，未发送",
    "MODEL_HTTP_ERROR": "模型服务返回错误，未发布",
    "MODEL_TRANSPORT": "模型连接失败或超时，未发布",
    "MODEL_RESPONSE_INVALID": "模型返回结构无效，未发布",
    "MODEL_RESPONSE_TOO_LARGE": "模型响应过大，未发布",
    "MODEL_RESPONSE_REJECTED": "模型结果未通过校验，未发布",
    "MODEL_REQUEST_INVALID": "模型请求地址或内容无效，未发送",
    "UNDERSTAND_INVALID": "模型返回的目标理解结构无效，未发布",
    "UNDERSTAND_UNSUPPORTED": "当前模型端口不支持目标理解",
    "INVALID_GOAL": "目标无效，未发送",
    "NO_TASK": "尚未确认任务，未发送",
    "QUOTA_EXCEEDED": "会话模型额度已用尽，未发送",
    "MODEL_DEGRADED": "模型调用已降级，未发送",

    "MODEL_UNCONFIRMED": "模型请求状态无法确认",
    "EVIDENCE_MISMATCH": "证据与当前观测不一致，未发布",
    "OBSERVATION_CHANGED": "观测已变化，旧结果未发布",
    "PERMISSION_CHANGED": "任务或权限已变化，未发布",
}
_CODE_ACTIONS = {
    "MODEL_NOT_CONFIGURED": ("在本机重新配置模型后端", "配置后重新读取并显式发送；不会自动重试"),
    "NO_OBSERVATION": ("先读取当前已授权范围", "读取后再显式请求分析；不会后台发送"),
    "INVALID_REQUEST": ("检查当前输入长度和任务状态", "修正后再显式发送"),
    "EVIDENCE_MISMATCH": ("重新读取当前范围", "再次分析；不会放宽证据UUID、任务或权限校验"),
    "OBSERVATION_CHANGED": ("确认当前观测仍为最新读取", "重新分析；不会把旧证据贴到新轮次"),
    "PERMISSION_CHANGED": ("重新查看当前任务和许可", "按需重新确认范围；不会沿用旧建议"),
    "MODEL_REQUEST_INVALID": ("确认本机模型地址（含端口）格式正确、请求内容可编码",
                              "修正后重新显式发送；未进入发送，不会自动重试"),
}


# Codes that may only claim "not sent" when the transport observed False.
# With True/UNKNOWN/None the card keeps its conservative default title.
_NOT_SENT_CODES = {
    "MODEL_NOT_CONFIGURED", "MODEL_NOT_SENT", "MODEL_INPUT_TOO_LARGE",
    "NO_OBSERVATION", "INVALID_REQUEST", "INVALID_GOAL", "NO_TASK",
    "UNDERSTAND_UNSUPPORTED", "QUOTA_EXCEEDED", "MODEL_DEGRADED",
    "MODEL_REQUEST_INVALID",
}



def _apply_code(card, op, code, request_sent):
    if op not in ("ANALYZE", "CHAT", "UNDERSTAND") or code not in _CODE_TITLES:
        return card
    if code in _NOT_SENT_CODES and request_sent is not False:
        return card
    card["title"] = _CODE_TITLES[code]
    if code in _CODE_ACTIONS:
        card["actions"] = list(_CODE_ACTIONS[code])
    return card


def _model_external(op, request_sent):
    """Return fact-based external text for model operations, else None."""
    if op not in ("ANALYZE", "CHAT", "UNDERSTAND"):
        return None
    if request_sent is False:
        return "未发送到模型服务"
    if request_sent is True:
        return "已发送到模型服务；已发出的请求无法撤回"
    return "可能已发送；无法确认是否已到达模型服务"


def stage_label(diagnostic):
    """Return a fixed Chinese label for a safe diagnostic stage, else ""."""
    if type(diagnostic) is not dict:
        return ""
    return _STAGE_LABELS.get(diagnostic.get("stage"), "")


def _stage_label(diagnostic):
    if type(diagnostic) is not dict:
        return ""
    return "阶段：" + (stage_label(diagnostic) or "未分类")


def describe(op, message, *, code=None, request_sent=None, diagnostic=None):
    """Map an operation failure to a bounded card dictionary.

    ``request_sent`` is transport-observed and only trusted for model
    operations. Unknown/unconfirmed values stay explicitly ambiguous.
    ``diagnostic`` may only refine a fixed local stage label.
    """
    detail = redact(message)
    model_external = _model_external(op, request_sent)
    if op == "READ":
        return dict(category="READ", title="本次读取未发布", detail=detail,
                    external="未发送到模型服务", data_state="表格、比较起点和旧建议已清空",
                    actions=list(READ_ACTIONS),
                    note="读取失败不等于任务或 Excel 连接仍健康。")
    if op == "ANALYZE":
        card = _apply_code(dict(category="MODEL", title="本次分析未发布", detail=detail,
                    external=model_external,
                    data_state="旧建议和比较显示已清空",
                    actions=list(MODEL_ACTIONS),
                    note="没有新建议被展示；不会用预设回答补齐。"), op, code, request_sent)
        stage = _stage_label(diagnostic)
        if stage:
            card["stage"] = stage
        return card
    if op == "CHAT":
        return _apply_code(dict(category="CHAT", title="本次回答未发布", detail=detail,
                    external=model_external,
                    data_state="对话历史和当前观测显示已清空",
                    actions=list(CHAT_ACTIONS),
                    note="不会自动重发问题，也不会把旧回答当成本次结果。"), op, code, request_sent)
    if op == "UNDERSTAND":
        card = _apply_code(dict(category="MODEL", title="本次目标理解未完成", detail=detail,
                    external=model_external,
                    data_state="目标尚未理解：AI 协作暂停；本地观察、权限与错误监测未改变",
                    actions=list(UNDERSTAND_ACTIONS),
                    note="没有发布任何理解结果；不会自动重试、切换备用模型或用关键词模板补齐。"),
                    op, code, request_sent)
        stage = _stage_label(diagnostic)
        if stage:
            card["stage"] = stage
        return card
    if op == "CLOSE":
        return dict(category="CLOSE", title="任务释放未确认", detail=detail or "本地任务进程或 Excel 连接释放未确认",
                    external="不涉及模型请求",
                    data_state="旧数据不可继续使用；再次关闭只退出窗口",
                    actions=["关闭 FollowMe 窗口后重新启动",
                             "不沿用旧数据，也不重试原生 COM 释放",
                             "检查是否仍有本进程或 Excel 对话框占用"],
                    note="这不表示物理 COM 已释放，也不表示任务已完成。")
    if op in ("PAUSE", "RESUME", "REVOKE", "SET_CLOUD"):
        return dict(category="PERMISSION", title="权限变更未确认", detail=detail,
                    external="不涉及新的模型请求",
                    data_state="等待服务确认；界面不得当作权限已改变",
                    actions=["重新查看当前许可和任务状态",
                             "必要时重新读取；不要重复假设旧许可有效"],
                    note="读取期间只能排队，不能中断正在执行的 Excel 调用。")
    if op in ("PROPOSE", "CONFIRM"):
        return dict(category="TASK", title="任务确认未完成", detail=detail,
                    external="未发送到模型服务",
                    data_state="没有建立或扩大读取范围",
                    actions=["检查任务目标、范围、结果位置和文件路径",
                             "重新查看待确认范围，再显式确认"],
                    note="未确认前不会读取工作簿。")
    return dict(category="LOCAL", title="操作未完成", detail=detail,
                external="是否外发未知；请按当前界面状态判断",
                data_state="以界面当前显示为准，不沿用旧结果",
                actions=["重新获取任务状态", "必要时关闭窗口后重新启动"],
                note="本卡片不判断任务完成或数据正确性。")


def card_text(card):
    """Format a card for a plain-text widget."""
    if type(card) is not dict:
        raise ValueError("错误卡片无效")
    required = ("title", "detail", "external", "data_state", "actions", "note")
    if any(key not in card for key in required):
        raise ValueError("错误卡片无效")
    lines = [card["title"]]
    if card["detail"]:
        lines.append("原因：" + str(card["detail"]))
    if card.get("stage"):
        lines.append(str(card["stage"]))
    lines.append("外发：" + str(card["external"]))
    lines.append("数据：" + str(card["data_state"]))
    if card["actions"]:
        lines.append("恢复：")
        for index, action in enumerate(card["actions"], 1):
            lines.append(f"  {index}. {action}")
    lines.append(str(card["note"]))
    return "\n".join(lines)
