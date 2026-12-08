"""In-memory comparison of published observations; no reads or correctness verdicts."""
import json


def display_literal(encoded, field):
    value = json.loads(encoded)
    if value is None:
        return {"公式": "无公式", "错误文本": "无错误文本"}.get(field, "空白")
    if type(value) is bool:
        return ("是" if value else "否") if field in ("是否有公式", "是否为错误值") else ("真" if value else "假")
    if type(value) is str:
        if field == "类型":
            return {"number":"数值", "text":"文本", "boolean":"布尔", "blank":"空白", "error":"错误值"}.get(value, value)
        return "文本“" + value + "”" if field == "值" else value
    return encoded


class ObservationHistory:
    def __init__(self):
        self.clear()

    def clear(self):
        self._baseline = None
        self.changed_addresses = []

    def observe(self, payload):
        # Clear first: malformed or interrupted comparisons cannot preserve data.
        previous, self._baseline = self._baseline, None
        self.changed_addresses = []
        scope = (payload["task_id"], payload["task_revision"], payload["permission_version"])
        collection = payload["collection"]
        if (not isinstance(scope[0], str) or not scope[0]
                or any(type(v) is not int or v < 1 for v in (*scope[1:], collection))):
            raise ValueError("Invalid observation context")
        cells = {}
        for snapshot in payload["snapshots"]:
            if snapshot["completeness"] != "complete":
                raise ValueError("Incomplete observation")
            for cell in snapshot["cells"]:
                ref = cell["ref"]
                key = (ref["workbook"], ref["sheet"], ref["address"])
                if any(type(v) is not str or not v for v in key) or key in cells:
                    raise ValueError("Ambiguous observation identity")
                # Canonical JSON distinguishes numbers, booleans, blanks and text.
                cells[key] = tuple(json.dumps(cell.get(name) if name == "error_text" else cell[name], ensure_ascii=False,
                                             sort_keys=True, allow_nan=False)
                                   for name in ("value", "formula", "cell_type", "has_formula", "is_error", "error_text"))
        if not 0 < len(cells) <= 200:
            raise ValueError("Invalid observation size")
        current = (scope, collection, cells)
        if previous is None or previous[0] != scope or previous[2].keys() != cells.keys():
            self._baseline = current
            return "已建立本次比较起点。再次读取同一任务、许可和范围后，可查看值与公式变化。"
        if collection <= previous[1]:
            raise ValueError("Observation collection did not advance")
        changes = []
        changed_addresses = []
        labels = ("值", "公式", "类型", "是否有公式", "是否为错误值", "错误文本")
        for key, values in cells.items():
            before = previous[2][key]
            differences = [f"{label}：{display_literal(old, label)} → {display_literal(new, label)}" for label, old, new in zip(labels, before, values)
                           if old != new]
            if differences:
                changes.append(f"{key[1]}!{key[2]}\n" + "；".join(differences))
                changed_addresses.append(key[2])
        self._baseline = current
        self.changed_addresses = changed_addresses
        heading = (f"与上次读取相比，{len(changes)} 格的字面记录不同。" if changes
                   else "与上次读取相比，值、公式、类型、公式标记、错误标记与错误文本的字面记录未见变化。")
        return (f"第{collection}次与第{previous[1]}次读取对比：" + heading
                + "\n按原字面与类型比较，不判断数值或公式语义等价。两次均为逐格观测，非原子快照；变化不代表错误已修复或任务已完成。"
                + ("\n\n" + "\n\n".join(changes) if changes else ""))
