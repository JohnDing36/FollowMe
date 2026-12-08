"""Reversible outbound privacy shield for FollowMe cloud service.

Masks high-risk personal and financial entities before any text is sent to
Huawei Cloud MaaS or written to SQLite, then restores placeholders locally in
the response returned to the caller. Pure Python standard library only.
"""
import re

# Specificity-first ordering: longer / more specific entities match first so
# phone or amount rules never split an ID card or bank card number.
_ID_CARD_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_BANK_CARD_RE = re.compile(r"(?<!\d)(?:62|4\d|5[1-5])\d{14,17}(?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])")
_AMOUNT_RE = re.compile(
    r"(?:[¥￥$€]\s?\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*(?:\.\d{1,2})?\s?(?:万元|亿元|元|RMB|CNY|USD))"
)
_LABELED_NAME_RE = re.compile(
    r"(?P<prefix>(?:联系人|姓名|客户|负责人|收件人|经办人|员工|经理)\s*[:：]?\s*)(?P<name>[\u4e00-\u9fff]{2,4})"
)

_TOKEN_RE = re.compile(r"\[PRIVACY:(?:ID|CARD|PHONE|EMAIL|AMT|NAME)_\d+\]")

_CATEGORY_LABELS = {
    "ID": "身份证号",
    "CARD": "银行卡号",
    "PHONE": "手机号",
    "EMAIL": "邮箱",
    "AMT": "金额",
    "NAME": "姓名",
}


class PrivacyShield:
    """Single-request reversible entity masker (zero raw PII stored or logged)."""

    def mask(self, text):
        if not text:
            return text, {}, []
        mapping = {}
        reverse = {}
        counts = {}
        items = []

        def register(tag, raw_value):
            existing = reverse.get((tag, raw_value))
            if existing is not None:
                return existing
            counts[tag] = counts.get(tag, 0) + 1
            token = f"[PRIVACY:{tag}_{counts[tag]}]"
            mapping[token] = raw_value
            reverse[(tag, raw_value)] = token
            items.append({"token": token, "category": _CATEGORY_LABELS[tag]})
            return token

        masked = text
        for tag, pattern in (
            ("ID", _ID_CARD_RE),
            ("CARD", _BANK_CARD_RE),
            ("PHONE", _PHONE_RE),
            ("EMAIL", _EMAIL_RE),
            ("AMT", _AMOUNT_RE),
        ):
            masked = pattern.sub(lambda m, t=tag: register(t, m.group(0)), masked)

        masked = _LABELED_NAME_RE.sub(
            lambda m: m.group("prefix") + register("NAME", m.group("name")),
            masked,
        )
        return masked, mapping, items

    @staticmethod
    def restore(text, mapping):
        if not text or not mapping:
            return text, 0
        restored_hits = 0

        def replace(match):
            nonlocal restored_hits
            token = match.group(0)
            if token in mapping:
                restored_hits += 1
                return mapping[token]
            return token

        return _TOKEN_RE.sub(replace, text), restored_hits
