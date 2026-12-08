"""Deterministic, local-only review of published evidence.

This module deliberately cannot decide whether a task is correct or complete.
It lists the observed result cell, formula references and errors so the user
can compare them with their own expectation. It never calls a model, reads
Excel, changes permissions, or writes evidence.
"""
import re

from followme_shared.addresses import canonical_address, expand_range

MAX_CELLS = 200

_RANGE = re.compile(
    r"(?<![A-Z0-9_!$])(\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})"
    r":(\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})(?![A-Z0-9_(])")
_CELL = re.compile(
    r"(?<![A-Z0-9_!$])(\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})(?![A-Z0-9_(])")

# Unsupported reference shapes detected on the string-stripped formula.
_WHOLE_ROW = re.compile(r"(?<![\w$.])\$?\d+\s*:\s*\$?\d+(?![\w$.])")
_WHOLE_COLUMN = re.compile(r"(?<![\w$.])\$?[A-Z]{1,3}\s*:\s*\$?[A-Z]{1,3}(?![\w$.(])")
_SPILL = re.compile(r"(?<![\w$])\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}\s*#")
_IMPLICIT = re.compile(r"(?<![\w$])@\s*\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}")

# Structures the bounded local parser cannot reliably resolve. They never
# produce a "references are fine" conclusion; they force UNSUPPORTED/PARTIAL.
_UNSUPPORTED = (
    (re.compile(r"(?i)\bINDIRECT\s*\("), "INDIRECT 动态引用"),
    (re.compile(r"(?i)\bOFFSET\s*\("), "OFFSET 动态引用"),
    (re.compile(r"(?i)\bCELL\s*\("), "CELL 动态引用"),
    (re.compile(r"(?i)\bINFO\s*\("), "INFO 动态引用"),
    (re.compile(r"\[[^\[\]]+\]"), "结构化引用或外部工作簿"),
    (re.compile(r"(?:'[^']+'|[A-Za-z0-9_.]+)\s*:\s*(?:'[^']+'|[A-Za-z0-9_.]+)\s*!"), "3D 跨表引用"),
    (re.compile(r"#REF!"), "#REF! 错误引用"),
    (re.compile(r"#NAME\?"), "#NAME? 错误引用"),
    (re.compile(r"#VALUE!"), "#VALUE! 错误引用"),
    (re.compile(r"#DIV/0!"), "#DIV/0! 错误引用"),
    (re.compile(r"#N/A"), "#N/A 错误引用"),
    (re.compile(r"\{"), "数组常量"),
    (_WHOLE_ROW, "整行引用"),
    (_WHOLE_COLUMN, "整列引用"),
    (_SPILL, "动态数组溢出引用"),
    (_IMPLICIT, "隐式交集引用"),
)
_NAME = re.compile(r"(?<![A-Za-z0-9_.])([A-Za-z_][A-Za-z0-9_.]*)")
_FUNCTION = re.compile(r"(?i)\b[A-Za-z_][A-Za-z0-9_.]*(?=\s*\()")
_R1C1 = re.compile(r"(?i)^R\d*C\d*$")



def _strip_strings(text):
    """Replace Excel string literals (including escaped "") with a placeholder.

    Returns ``(cleaned, terminated)``. Unterminated literals are consumed to
    the end so their content can never be mistaken for a cell reference, and
    ``terminated=False`` lets the caller downgrade the result to UNKNOWN.
    """
    result = []
    index, length = 0, len(text)
    terminated = True
    while index < length:
        if text[index] != '"':
            result.append(text[index])
            index += 1
            continue
        result.append('""')
        index += 1
        closed = False
        while index < length:
            if text[index] == '"':
                if index + 1 < length and text[index + 1] == '"':
                    index += 2
                    continue
                index += 1
                closed = True
                break
            index += 1
        if not closed:
            terminated = False
    return "".join(result), terminated


def formula_references(formula):
    """Extract same-sheet references from formula text without evaluation.

    Quoted strings, sheet-qualified references and function-like tokens are not
    treated as verified same-sheet cells. This is presentation data only.

    ``analysis`` is one of EMPTY / PARSED / PARTIAL / UNSUPPORTED. Any dynamic
    reference, structured reference, defined name, 3D/external link, error
    literal or array constant downgrades the result and must not be reported as
    "references are fine".
    """
    if type(formula) is not str or not formula:
        return dict(cells=[], ranges=[], external=[], truncated=False,
                    unsupported=[], analysis="EMPTY")
    stripped, strings_ok = _strip_strings(formula)
    unsupported = []

    def note(label):
        if label not in unsupported:
            unsupported.append(label)

    if not strings_ok:
        note("未闭合字符串字面量")

    # Inspect the string-cleaned formula before reference text is replaced.
    for pattern, label in _UNSUPPORTED:
        if pattern.search(stripped):
            note(label)

    cells, ranges, external = [], [], []
    truncated = False

    def take_external(match):
        nonlocal truncated
        tail = match.group(0).split("!", 1)[1].replace("$", "")
        if ":" in tail:
            start, end = tail.split(":", 1)
            expanded, cut = expand_range(start, end)
            truncated = truncated or cut
            for address in expanded or [start, end]:
                if address not in external:
                    external.append(address)
        elif tail not in external:
            external.append(tail)
        return " "

    stripped = re.sub(
        r"(?:'[^']+'|[A-Za-z0-9_.]+)?!\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}"
        r"(?::\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6})?", take_external, stripped)
    for match in _RANGE.finditer(stripped):
        start, end = match.group(1).replace("$", ""), match.group(2).replace("$", "")
        expanded, cut = expand_range(start, end)
        truncated = truncated or cut
        ranges.append(f"{start}:{end}")
        for address in expanded:
            if address not in cells:
                cells.append(address)
    remaining = _RANGE.sub(" ", stripped)
    for match in _CELL.finditer(remaining):
        address = match.group(1).replace("$", "")
        if canonical_address(address) and address not in cells:
            cells.append(address)

    # Bare defined names: strip function names and already-consumed addresses,
    # then flag remaining identifiers that are not TRUE/FALSE or R1C1 style.
    leftover = _CELL.sub(" ", remaining)
    leftover = _FUNCTION.sub(" ", leftover)
    for match in _NAME.finditer(leftover):
        token = match.group(1)
        if token.upper() in ("TRUE", "FALSE"):
            continue
        if _R1C1.fullmatch(token):
            note("R1C1 风格地址")
            continue
        note(f"未解析名称 {token}")

    if not formula.strip():
        analysis = "EMPTY"
    elif unsupported:
        analysis = "PARTIAL" if (cells or ranges or external) else "UNSUPPORTED"
    else:
        analysis = "PARSED"
    return dict(cells=cells, ranges=ranges, external=external, truncated=truncated,
                unsupported=unsupported, analysis=analysis)


def _split_address(address):
    match = re.fullmatch(r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})", str(address or "").upper())
    if not match:
        raise ValueError("地址无效")
    column = 0
    for ch in match.group(1):
        column = column * 26 + (ord(ch) - 64)
    return column, int(match.group(2))


def _column_text(column):
    text = ""
    while column > 0:
        column, rest = divmod(column - 1, 26)
        text = chr(65 + rest) + text
    return text


def confirm_simple_total_omission(result_address, cells, formula=None):
    """Confirm ONLY a simple, fully observed SUM-range omission.

    False-positive guards:
      * the formula must actually be a SUM(...) function, and
      * the rows just after the covered range must be provably the same batch
        of detail rows (a text label whose shape matches the covered rows and
        is not a budget/plan/subtotal marker).

    Returns plain data on success, else None so the issue stays pending. It never
    decides that a total is correct: covering every row only means this one
    omission is absent.
    """
    try:
        observed = _normalized_cells(cells)
        column, result_row = _split_address(result_address)
    except ValueError:
        return None
    target = observed.get(result_address)
    if target is None:
        return None
    shown = formula if formula is not None else target.get("formula")
    if type(shown) is not str:
        return None
    cleaned_formula = shown.strip()
    pure_sum = re.fullmatch(r"=\s*SUM\s*\(([^()]+)\)", cleaned_formula, re.IGNORECASE)
    if not pure_sum or re.search(r"[*/+-]", pure_sum.group(1)):
        return None
    normalized_sum = "=SUM(" + re.sub(r"\s+", "", pure_sum.group(1)).upper() + ")"
    references = formula_references(normalized_sum)
    if references["analysis"] != "PARSED" or references["truncated"] or references["external"]:
        return None

    covered = set()
    for span in references["ranges"]:
        try:
            start, end = span.split(":", 1)
            start_column, start_row = _split_address(start)
            end_column, end_row = _split_address(end)
        except ValueError:
            continue
        if start_column == end_column == column:
            covered.update(range(min(start_row, end_row), max(start_row, end_row) + 1))
    for address in references["cells"]:
        try:
            cell_column, cell_row = _split_address(address)
        except ValueError:
            continue
        if cell_column == column:
            covered.add(cell_row)
    if not covered:
        return None

    data_rows, labels = {}, {}
    result_row_labels = []
    for address, cell in observed.items():
        try:
            cell_column, cell_row = _split_address(address)
        except ValueError:
            continue
        if cell_row == result_row and cell_column < column and cell.get("cell_type") == "text":
            txt = str(cell.get("value") or "").strip()
            if txt:
                result_row_labels.append(txt.casefold())
        if cell_row >= result_row:
            continue
        if cell_column == column and cell.get("cell_type") == "number" and cell.get("value") is not None:
            data_rows[cell_row] = cell.get("value")
        elif cell_column < column and cell.get("cell_type") == "text":
            text = str(cell.get("value") or "").strip()
            if text and (cell_row not in labels or cell_column > labels[cell_row][0]):
                labels[cell_row] = (cell_column, text)
    NON_TOTAL_RESULT_WORDS = ("平均", "均值", "avg", "mean", "占比", "比率", "增长率", "方差", "标准差")
    if any(word in lbl for lbl in result_row_labels for word in NON_TOTAL_RESULT_WORDS):
        return None
    if not data_rows:
        return None

    STOPWORDS = ("预算", "计划", "目标", "小计", "合计", "总计", "累计", "备注", "说明", "预测", "上限")

    def shape(text):
        return re.sub(r"[0-9]+", "#", text)

    last_row = max(data_rows)
    covered_max = max(covered)
    if last_row <= covered_max:
        return None
    tail = list(range(covered_max + 1, last_row + 1))
    if any(row not in data_rows for row in tail):
        return None                      # blank/non-numeric gap: insufficient basis
    covered_shapes = {shape(labels[row][1]) for row in sorted(covered)
                      if row in data_rows and row in labels and row < result_row}
    if not covered_shapes:
        return None                      # no labels on covered rows: cannot compare batches
    for row in tail:
        if row not in labels:
            return None                  # tail has no label: cannot prove same batch
        text = labels[row][1]
        if any(word in text for word in STOPWORDS) or shape(text) not in covered_shapes:
            return None                  # looks like budget/plan/other batch
    uncovered = [_column_text(column) + str(row) for row in tail]
    omitted_total = sum(data_rows[row] for row in tail)
    letter = _column_text(column)
    return dict(confirmed=True, result_address=result_address, formula=shown,
                covered_range=f"{letter}{min(covered)}:{letter}{covered_max}",
                data_last=f"{letter}{last_row}", uncovered=uncovered,
                omitted_total=omitted_total,
                basis=f"公式 {shown} 只累加到 {letter}{covered_max}，而观测到 {letter}{last_row} 仍是同一批明细（标签与已覆盖行同形）。",
                impact=f"可能漏算 {len(tail)} 行（{'、'.join(uncovered)}），据此合计可能少计 {omitted_total}。"
                       "这只是公式范围核对，不等于合计一定错误，也不等于其他计算正确。")


def _normalized_cells(cells):
    result = {}
    for cell in cells:
        address = cell.get("address")
        if not canonical_address(address) or address in result:
            raise ValueError("证据地址无效或重复")
        result[address] = cell
    if not 0 < len(result) <= MAX_CELLS:
        raise ValueError("证据格数无效")
    return result


def _cell_text(cell):
    if cell is None:
        return "未观测"
    value = cell.get("value")
    if cell.get("is_error"):
        detail = cell.get("error_text")
        return "错误值" + (f"（{detail}）" if detail else "")
    if cell.get("cell_type") == "blank" or value is None:
        return "空白"
    if cell.get("cell_type") == "text":
        return "文本“" + str(value) + "”"
    if cell.get("cell_type") == "boolean":
        return "布尔：" + ("真" if value else "假")
    return "值 " + str(value)


def review(result_address, cells, changed=None, formula=None):
    """Return a bounded, plain-data evidence review.

    ``cells`` entries use address/cell_type/value/formula/is_error/error_text.
    ``formula`` may override the result cell formula for display, but the
    observed cell remains the authority for value and error state.
    """
    observed = _normalized_cells(cells)
    if result_address is not None and not canonical_address(result_address):
        raise ValueError("结果位置无效")
    changed = sorted({address for address in (changed or [])
                      if canonical_address(address)})
    result_cell = observed.get(result_address)
    checks = []

    def add(key, level, title, detail):
        checks.append(dict(key=key, level=level, title=title, detail=detail))

    if result_address is None:
        add("result_not_designated", "INFO", "任务未指定结果格",
            "本次盘点已读取范围内的错误值和单元格变化。")
    elif result_cell is None:
        add("result_in_scope", "ATTENTION", "结果位置不在本次已读取范围",
            f"{result_address} 不在当前 {len(observed)} 格观测中；未读取就无法核对。")
    else:
        add("result_in_scope", "OK", "结果位置在本次已读取范围",
            f"{result_address} 已逐格读取。")
        add("result_value", "INFO", "结果格当前内容",
            _cell_text(result_cell))
        if result_cell.get("is_error"):
            add("result_error", "ATTENTION", "结果格是错误值",
                "错误值可能来自公式或输入；请自行修正后重新读取。")
        else:
            add("result_error", "OK", "结果格不是错误值",
                "错误标记来自本次逐格读取，不代表公式或数值符合任务预期。")
        if result_cell.get("cell_type") == "blank":
            add("result_blank", "ATTENTION", "结果格为空白",
                "空白不代表计算结果正确；请核对预期后再决定。")
        elif result_cell.get("cell_type") not in ("number", "boolean"):
            add("result_type", "INFO", "结果格不是数值或布尔",
                "这里只显示已读取的类型，不判断是否符合任务预期。")
        else:
            add("result_type", "OK", "结果格是数值或布尔",
                "类型本身不证明数值正确。")

        shown_formula = formula if formula is not None else result_cell.get("formula")
        references = formula_references(shown_formula)
        if shown_formula:
            missing = [address for address in references["cells"] if address not in observed]
            add("result_formula", "INFO", "结果格公式文本",
                str(shown_formula))
            unsupported = references["analysis"] in ("UNSUPPORTED", "PARTIAL")
            if unsupported:
                detail = ("公式含本地不能可靠解析的结构："
                          + "、".join(references["unsupported"][:8]) + "。")
                if references["analysis"] == "PARTIAL":
                    detail += "已识别的同表引用只作陈列，不能据此认为引用完整或正确。"
                else:
                    detail += "没有可用于核对的可靠同表引用。"
                add("formula_support", "UNKNOWN", "公式引用不支持/未解析", detail)
            if references["truncated"]:
                add("formula_truncated", "UNKNOWN", "公式引用范围过大",
                    "公式中的范围超过本地展开上限，未逐项核对。")
            elif references["external"]:
                add("formula_external", "UNKNOWN", "公式含跨表或限定引用",
                    "已隐藏跨表引用：" + "、".join(references["external"][:8])
                    + "；本机未观察这些单元格。")
            if missing:
                add("formula_unobserved", "ATTENTION", "公式引用了未观测的单元格",
                    "未在本次范围：" + "、".join(missing[:12])
                    + ("等。" if len(missing) > 12 else "。") + "无法核对这些引用。")
            elif not unsupported and not references["truncated"] and not references["external"]:
                if references["cells"]:
                    add("formula_references", "OK", "公式引用的单元格都在本次范围",
                        "引用：" + "、".join(references["cells"][:12])
                        + ("等。" if len(references["cells"]) > 12 else "。")
                        + "这只说明已读取，不代表引用关系正确。")
                else:
                    add("formula_support", "INFO", "公式不含单元格引用",
                        "本地未识别到同表单元格引用；这不判断公式语义或计算结果。")
        else:
            add("result_formula", "INFO", "结果格没有公式",
                "常量值也可能符合任务预期；本地不做语义判断。")

    errors = [address for address, cell in observed.items() if cell.get("is_error")]
    if errors:
        add("scope_errors", "ATTENTION", "已读取范围内存在错误值",
            "、".join(errors[:12]) + ("等。" if len(errors) > 12 else "。"))
    else:
        add("scope_errors", "OK", "已读取范围内没有错误值",
            "错误标记来自本次逐格读取。")

    if changed:
        add("changed_cells", "INFO", "与上次读取不同的单元格",
            "、".join(changed[:12]) + ("等。" if len(changed) > 12 else "。")
            + " 字面变化不代表任务完成或错误已修复。")
    else:
        add("changed_cells", "UNKNOWN", "没有可用的上次读取对比",
            "首次读取、范围变化或已清空比较起点时无法对比。")

    add("not_completed", "INFO", "结论",
        "以上仅为已读取证据盘点。系统没有判断公式语义、数值预期或任务完成；"
        "是否完成必须由你对照任务要求人工确认。")
    return dict(result_address=result_address, result_cell=dict(result_cell) if result_cell else None,
                checks=checks, changed=changed, observed_count=len(observed),
                task_completed=False,
                notice="本地证据盘点，未判定任务完成；未调用模型、未读取新单元格、未修改任务。")


def review_text(payload):
    """Format a review for a plain-text panel; no HTML interpretation."""
    if type(payload) is not dict:
        raise ValueError("复核结果无效")
    address = payload.get("result_address")
    checks = payload.get("checks")
    if (address is not None and not canonical_address(address)) or type(checks) is not list:
        raise ValueError("复核结果无效")
    levels = {"OK": "通过", "ATTENTION": "需注意", "UNKNOWN": "未验证", "INFO": "信息"}
    title = f"结果位置 {address}" if address else "已授权范围盘点"
    lines = [f"{title} · 已读取 {payload.get('observed_count', 0)} 格"]
    for check in checks:
        if type(check) is not dict or check.get("level") not in levels:
            raise ValueError("复核检查项无效")
        lines.append(f"[{levels[check['level']]}] {check.get('title', '')}")
        if check.get("detail"):
            lines.append("  " + str(check["detail"]))
    lines.append("")
    lines.append(payload.get("notice", ""))
    return "\n".join(lines)
