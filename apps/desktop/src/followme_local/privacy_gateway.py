"""Local reversible privacy masking gateway for FollowMe cloud MaaS payloads.

Lives strictly inside followme_local (worker/authority side). Ephemeral
PrivacySession mappings stay in memory for a single request->response round trip
and are never written to disk, logs, or telemetry.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Iterable, Literal

PrivacyCategory = Literal["NAME", "PHONE", "ID_CARD", "BANK_CARD", "AMOUNT"]

_CATEGORY_PREFIX: dict[str, str] = {
    "NAME": "NAME",
    "PHONE": "PHONE",
    "ID_CARD": "ID",
    "BANK_CARD": "BANK",
    "AMOUNT": "AMT",
}

_PRIVACY_TOKEN_RE = re.compile(r"\[PRIVACY:(?:NAME|PHONE|ID|BANK|AMT)_\d+\]")

# Ordered longest / most-specific first inside mask_text()
_ID_18_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_ID_15_LABELED_RE = re.compile(
    r"(身份证(?:号|号码)?\s*[:：]?\s*)([1-9]\d{14})(?!\d)"
)
_BANK_CARD_RE = re.compile(
    r"(?<![A-Za-z0-9-])(?:\d[ -]?){12,18}\d(?![A-Za-z0-9-])"
)
_PHONE_MOBILE_RE = re.compile(
    r"(?<!\d)(?:\+?86[- ]?)?(1[3-9]\d{9})(?!\d)"
)
_PHONE_LANDLINE_RE = re.compile(
    r"(?<!\d)(0\d{2,3}[- ]\d{7,8})(?!\d)"
)
_CURRENCY_PREFIX_RE = re.compile(
    r"(?:¥|￥|RMB\s*|CNY\s*|USD\s*|\$)\s*-?\d[\d,]*(?:\.\d+)?(?:\s*[万千百亿]?元?)?"
)
_CURRENCY_SUFFIX_RE = re.compile(
    r"-?\d[\d,]*(?:\.\d+)?\s*(?:万元|亿元|元)"
)
_STANDALONE_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_:\[])-?\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9_\]])"
)
_LABELED_NAME_RE = re.compile(
    r"((?:姓名|联系人|客户姓名|客户|负责人|收款人|付款人|制表人|经办人|员工|Name|Contact)\s*[:：]\s*)"
    r"((?:[\u4e00-\u9fff·](?<![的了着过吗呢吧啊和与及并或把被给向从请已未])){2,6}|[A-Za-z]+(?:\s+[A-Za-z]+){1,2})"
)

_FINANCIAL_HEADERS = frozenset({
    "金额", "销售额", "实收", "实收金额", "退款", "退款金额", "单价", "总价",
    "合计", "总计", "工资", "薪资", "成本", "利润", "预算", "收入", "支出",
    "余额", "amount", "price", "salary", "revenue", "total",
})
_NAME_HEADERS = frozenset({
    "姓名", "员工", "员工姓名", "客户", "客户姓名", "联系人", "负责人",
    "收款人", "付款人", "制表人", "name", "contact",
})
_SUMMARY_KEYWORDS = frozenset({
    "合计", "总计", "小计", "空白", "平均", "均值", "未知", "待定",
    "待补充", "待确认", "total", "subtotal",
})

DEFAULT_PROTECTED_KEYS: frozenset[str] = frozenset({
    "evidence_id",
    "target_evidence_id",
    "evidence_ids",
    "address",
    "target_address",
    "verify_address",
    "cell_type",
    "is_error",
    "formula",
    "observed_formula",
    "target_control",
    "target_kind",
    "target_name",
    "geometry",
    "bbox_norm",
    "native_hwnd",
    "hwnd",
    "key",
    "acceptance_keys",
    "verify_kind",
    "role",
    "type",
    "control_type",
    "control_type_zh",
    "process",
    "category",
    "category_label",
})

_NON_TEXT_PAYLOAD_KEYS: frozenset[str] = frozenset({
    "evidence_id",
    "address",
    "cell_type",
    "is_error",
    "formula",
    "observed_formula",
    "target_control",
    "target_kind",
    "target_name",
    "geometry",
    "bbox_norm",
    "native_hwnd",
    "hwnd",
    "rect",
    "role",
    "type",
    "control_type",
    "control_type_zh",
    "process",
    "category",
    "category_label",
    "image_png_b64",
    "image_url",
})


@dataclass(frozen=True)
class MaskStats:
    names: int = 0
    phones: int = 0
    id_cards: int = 0
    bank_cards: int = 0
    amounts: int = 0
    total_masked: int = 0
    restored_count: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "names": self.names,
            "phones": self.phones,
            "id_cards": self.id_cards,
            "bank_cards": self.bank_cards,
            "amounts": self.amounts,
            "total_masked": self.total_masked,
            "restored_count": self.restored_count,
        }


class PrivacySession:
    """Ephemeral in-memory mapping for a single outbound->inbound round trip."""

    def __init__(self) -> None:
        self._raw_to_token: dict[tuple[str, str], str] = {}
        self._token_to_raw: dict[str, str] = {}
        self._counters: dict[str, int] = {k: 0 for k in _CATEGORY_PREFIX}
        self._counts: dict[str, int] = {k: 0 for k in _CATEGORY_PREFIX}
        self._restored_count: int = 0

    def register(self, category: str, raw_value: str) -> str:
        if category not in _CATEGORY_PREFIX:
            raise ValueError(f"Unsupported privacy category: {category}")
        raw = str(raw_value)
        if not raw or _PRIVACY_TOKEN_RE.fullmatch(raw):
            return raw
        key = (category, raw)
        existing = self._raw_to_token.get(key)
        if existing is not None:
            return existing
        self._counters[category] += 1
        self._counts[category] += 1
        prefix = _CATEGORY_PREFIX[category]
        token = f"[PRIVACY:{prefix}_{self._counters[category]}]"
        self._raw_to_token[key] = token
        self._token_to_raw[token] = raw
        return token

    def restore_text(self, text: str) -> str:
        if not isinstance(text, str) or "[PRIVACY:" not in text:
            return text

        def _repl(match: re.Match[str]) -> str:
            token = match.group(0)
            raw = self._token_to_raw.get(token)
            if raw is None:
                return token
            self._restored_count += 1
            return raw

        return _PRIVACY_TOKEN_RE.sub(_repl, text)

    def restore_structure(
        self,
        obj: Any,
        *,
        protected_keys: frozenset[str] = DEFAULT_PROTECTED_KEYS,
    ) -> Any:
        if isinstance(obj, str):
            return self.restore_text(obj)
        if isinstance(obj, list):
            return [self.restore_structure(item, protected_keys=protected_keys) for item in obj]
        if isinstance(obj, tuple):
            return tuple(self.restore_structure(item, protected_keys=protected_keys) for item in obj)
        if isinstance(obj, dict):
            out: dict[Any, Any] = {}
            for k, v in obj.items():
                if isinstance(k, str) and k in protected_keys:
                    out[k] = v
                else:
                    out[k] = self.restore_structure(v, protected_keys=protected_keys)
            return out
        return obj

    def stats(self) -> MaskStats:
        names = self._counts["NAME"]
        phones = self._counts["PHONE"]
        id_cards = self._counts["ID_CARD"]
        bank_cards = self._counts["BANK_CARD"]
        amounts = self._counts["AMOUNT"]
        return MaskStats(
            names=names,
            phones=phones,
            id_cards=id_cards,
            bank_cards=bank_cards,
            amounts=amounts,
            total_masked=names + phones + id_cards + bank_cards + amounts,
            restored_count=self._restored_count,
        )


def _split_token_segments(text: str) -> list[tuple[bool, str]]:
    """Split text into (is_token, segment) pairs so tokens are never re-masked."""
    if "[PRIVACY:" not in text:
        return [(False, text)]
    segments: list[tuple[bool, str]] = []
    pos = 0
    for match in _PRIVACY_TOKEN_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            segments.append((False, text[pos:start]))
        segments.append((True, match.group(0)))
        pos = end
    if pos < len(text):
        segments.append((False, text[pos:]))
    return segments


def _sub_outside_tokens(
    text: str,
    pattern: re.Pattern[str],
    repl: Any,
) -> str:
    if not text:
        return text
    out: list[str] = []
    for is_token, segment in _split_token_segments(text):
        if is_token:
            out.append(segment)
        else:
            out.append(pattern.sub(repl, segment))
    return "".join(out)


def _parse_cell_address(address: str) -> tuple[str, int] | None:
    match = re.fullmatch(r"([A-Z]+)([1-9]\d*)", str(address or "").upper())
    if not match:
        return None
    return match.group(1), int(match.group(2))


def _is_financial_header(header_text: Any) -> bool:
    if not isinstance(header_text, str):
        return False
    norm = header_text.strip().casefold()
    if not norm:
        return False
    if norm in _FINANCIAL_HEADERS:
        return True
    for kw in _FINANCIAL_HEADERS:
        if not kw.isascii() and kw in norm:
            return True
        if kw.isascii() and re.search(rf"\b{re.escape(kw)}\b", norm):
            return True
    return False


def _is_name_header(header_text: Any) -> bool:
    if not isinstance(header_text, str):
        return False
    norm = header_text.strip().casefold()
    if not norm:
        return False
    if norm in _NAME_HEADERS:
        return True
    for kw in _NAME_HEADERS:
        if not kw.isascii() and kw in norm:
            return True
        if kw.isascii() and re.search(rf"\b{re.escape(kw)}\b", norm):
            return True
    return False


def _looks_like_name(text: str) -> bool:
    s = text.strip()
    if not s or s.casefold() in _SUMMARY_KEYWORDS:
        return False
    if re.fullmatch(r"[\u4e00-\u9fff·]{2,4}", s):
        return True
    if re.fullmatch(r"[A-Za-z]{2,20}(?:\s+[A-Za-z]{2,20}){1,2}", s):
        return True
    return False


def _looks_like_numeric_text(text: str) -> bool:
    return bool(re.fullmatch(r"-?\d[\d,]*(?:\.\d+)?", text.strip()))


_SHORT_BARE_INT_RE = re.compile(r"-?\d{1,3}")
_PURE_NUMBER_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


class LocalPrivacyGateway:
    """Reversible local privacy masking gateway with Validate-Then-Restore."""

    def __init__(
        self,
        *,
        mask_all_numbers: bool = False,
        mask_reconciliation: bool = False,
    ) -> None:
        self.mask_all_numbers = bool(mask_all_numbers)
        self.mask_reconciliation = bool(mask_reconciliation)

    def mask_text(
        self,
        text: str,
        session: PrivacySession | None = None,
        *,
        extra_names: Iterable[str] = (),
        extra_amounts: Iterable[str] = (),
    ) -> tuple[str, PrivacySession]:
        sess = session or PrivacySession()
        if not isinstance(text, str) or not text:
            return text, sess

        result = text

        # 1. ID_CARD (18-digit and labeled 15-digit legacy)
        result = _sub_outside_tokens(
            result,
            _ID_18_RE,
            lambda m: sess.register("ID_CARD", m.group(0)),
        )
        result = _sub_outside_tokens(
            result,
            _ID_15_LABELED_RE,
            lambda m: m.group(1) + sess.register("ID_CARD", m.group(2)),
        )

        # 2. BANK_CARD (13-19 digits with optional space/dash, excluding +86/86 mobile numbers)
        def _bank_repl(m: re.Match[str]) -> str:
            raw = m.group(0)
            digits = re.sub(r"[ -]", "", raw)
            if not (13 <= len(digits) <= 19):
                return raw
            if re.fullmatch(r"(?:86)?1[3-9]\d{9}", digits):
                return raw
            return sess.register("BANK_CARD", raw)

        result = _sub_outside_tokens(result, _BANK_CARD_RE, _bank_repl)

        # 3. PHONE (mobile & landline)
        result = _sub_outside_tokens(
            result,
            _PHONE_MOBILE_RE,
            lambda m: sess.register("PHONE", m.group(0)),
        )
        result = _sub_outside_tokens(
            result,
            _PHONE_LANDLINE_RE,
            lambda m: sess.register("PHONE", m.group(0)),
        )

        # 4. AMOUNT (currency-prefixed/suffixed; observed extra_amounts; optional all-numbers mode)
        result = _sub_outside_tokens(
            result,
            _CURRENCY_PREFIX_RE,
            lambda m: sess.register("AMOUNT", m.group(0)),
        )
        result = _sub_outside_tokens(
            result,
            _CURRENCY_SUFFIX_RE,
            lambda m: sess.register("AMOUNT", m.group(0)),
        )
        cleaned_amounts = sorted(
            {
                str(a).strip()
                for a in extra_amounts
                if isinstance(a, str) and a.strip() and not _SHORT_BARE_INT_RE.fullmatch(a.strip())
            },
            key=len,
            reverse=True,
        )
        for amt in cleaned_amounts:
            pat = re.compile(rf"(?<![A-Za-z0-9_.\[]){re.escape(amt)}(?![A-Za-z0-9_.\]])")
            result = _sub_outside_tokens(
                result,
                pat,
                lambda m: sess.register("AMOUNT", m.group(0)),
            )
        if self.mask_all_numbers:
            result = _sub_outside_tokens(
                result,
                _STANDALONE_NUMBER_RE,
                lambda m: sess.register("AMOUNT", m.group(0)),
            )

        # 5. NAME (explicit extra_names first, then labeled names)
        cleaned_extra = sorted(
            {str(n).strip() for n in extra_names if isinstance(n, str) and len(n.strip()) >= 2},
            key=len,
            reverse=True,
        )
        for name in cleaned_extra:
            if name.casefold() in _SUMMARY_KEYWORDS:
                continue
            pat = re.compile(re.escape(name))
            result = _sub_outside_tokens(
                result,
                pat,
                lambda m: sess.register("NAME", m.group(0)),
            )

        def _name_repl(m: re.Match[str]) -> str:
            label_part, candidate = m.group(1), m.group(2)
            if candidate.strip().casefold() in _SUMMARY_KEYWORDS:
                return m.group(0)
            return label_part + sess.register("NAME", candidate)

        result = _sub_outside_tokens(result, _LABELED_NAME_RE, _name_repl)

        return result, sess

    def mask_observations(
        self,
        observations: list[dict[str, Any]],
        session: PrivacySession | None = None,
        *,
        extra_names: Iterable[str] = (),
        extra_amounts: Iterable[str] = (),
    ) -> tuple[list[dict[str, Any]], PrivacySession]:
        sess = session or PrivacySession()
        if not observations:
            return [], sess

        # Infer column headers from earliest row per column
        col_cells: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for item in observations:
            if not isinstance(item, dict):
                continue
            parsed = _parse_cell_address(item.get("address", ""))
            if parsed is None:
                continue
            col, row = parsed
            col_cells.setdefault(col, []).append((row, item))

        financial_cols: dict[str, int] = {}
        name_cols: dict[str, int] = {}
        for col, entries in col_cells.items():
            entries.sort(key=lambda pair: pair[0])
            for row, cell in entries:
                val = cell.get("value")
                disp = cell.get("display_text")
                header_candidate = val if isinstance(val, str) else (disp if isinstance(disp, str) else None)
                if isinstance(header_candidate, str) and header_candidate.strip():
                    if _is_financial_header(header_candidate):
                        financial_cols[col] = row
                    elif _is_name_header(header_candidate):
                        name_cols[col] = row
                    break

        masked_list: list[dict[str, Any]] = []
        for item in observations:
            if not isinstance(item, dict):
                masked_list.append(item)
                continue
            new_item = dict(item)
            parsed = _parse_cell_address(item.get("address", ""))
            col, row = parsed if parsed is not None else ("", 0)
            val = item.get("value")
            cell_type = item.get("cell_type")

            fin_header_row = financial_cols.get(col)
            name_header_row = name_cols.get(col)
            in_fin_data = fin_header_row is not None and row > fin_header_row
            in_name_data = name_header_row is not None and row > name_header_row

            masked_val = val
            if in_fin_data and not isinstance(val, bool):
                if isinstance(val, (int, float)) or cell_type == "number":
                    if val is not None:
                        masked_val = sess.register("AMOUNT", str(val))
                elif isinstance(val, str) and val.strip() and _looks_like_numeric_text(val):
                    masked_val = sess.register("AMOUNT", val.strip())
                elif isinstance(val, str):
                    masked_val, _ = self.mask_text(
                        val, sess, extra_names=extra_names, extra_amounts=extra_amounts
                    )
            elif in_name_data and isinstance(val, str) and _looks_like_name(val):
                masked_val = sess.register("NAME", val.strip())
            elif isinstance(val, str):
                masked_val, _ = self.mask_text(
                    val, sess, extra_names=extra_names, extra_amounts=extra_amounts
                )
            elif self.mask_all_numbers and isinstance(val, (int, float)) and not isinstance(val, bool):
                masked_val = sess.register("AMOUNT", str(val))

            new_item["value"] = masked_val

            if "display_text" in item and isinstance(item["display_text"], str):
                disp = item["display_text"]
                if in_fin_data and disp.strip():
                    if isinstance(val, (int, float)) and disp.strip() == str(val):
                        new_item["display_text"] = masked_val
                    elif _looks_like_numeric_text(disp):
                        new_item["display_text"] = sess.register("AMOUNT", disp.strip())
                    else:
                        new_item["display_text"], _ = self.mask_text(
                            disp, sess, extra_names=extra_names, extra_amounts=extra_amounts
                        )
                elif in_name_data and _looks_like_name(disp):
                    new_item["display_text"] = sess.register("NAME", disp.strip())
                else:
                    new_item["display_text"], _ = self.mask_text(
                        disp, sess, extra_names=extra_names, extra_amounts=extra_amounts
                    )

            masked_list.append(new_item)

        return masked_list, sess

    def mask_workbook_context(
        self,
        context_str: str,
        session: PrivacySession | None = None,
        *,
        extra_names: Iterable[str] = (),
        extra_amounts: Iterable[str] = (),
    ) -> tuple[str, PrivacySession]:
        sess = session or PrivacySession()
        if not isinstance(context_str, str) or not context_str:
            return context_str, sess

        stripped = context_str.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(context_str)
            except Exception:
                parsed = None
            if isinstance(parsed, dict):
                changed = False
                new_ctx = dict(parsed)
                headers = parsed.get("header")
                fin_indices: set[int] = set()
                name_indices: set[int] = set()
                if isinstance(headers, list):
                    for idx, h in enumerate(headers):
                        if _is_financial_header(h):
                            fin_indices.add(idx)
                        elif _is_name_header(h):
                            name_indices.add(idx)

                def _mask_row_cells(row_cells: Any) -> Any:
                    nonlocal changed
                    if not isinstance(row_cells, list):
                        return row_cells
                    out_row = []
                    for idx, pair in enumerate(row_cells):
                        if not (isinstance(pair, list) and len(pair) == 2 and isinstance(pair[1], str)):
                            out_row.append(pair)
                            continue
                        addr, val = pair[0], pair[1]
                        if val.startswith("="):
                            out_row.append([addr, val])
                            continue
                        new_val = val
                        if idx in fin_indices and _looks_like_numeric_text(val):
                            new_val = sess.register("AMOUNT", val.strip())
                        elif idx in name_indices and _looks_like_name(val):
                            new_val = sess.register("NAME", val.strip())
                        else:
                            new_val, _ = self.mask_text(
                                val, sess, extra_names=extra_names, extra_amounts=extra_amounts
                            )
                        if new_val != val:
                            changed = True
                        out_row.append([addr, new_val])
                    return out_row

                rows = parsed.get("rows")
                if isinstance(rows, list) and rows:
                    new_ctx["rows"] = [_mask_row_cells(r) for r in rows]

                totals = parsed.get("candidate_total")
                if isinstance(totals, list) and totals:
                    new_totals = []
                    for t in totals:
                        if isinstance(t, dict) and "row" in t:
                            nt = dict(t)
                            nt["row"] = _mask_row_cells(t["row"])
                            new_totals.append(nt)
                        else:
                            new_totals.append(t)
                    new_ctx["candidate_total"] = new_totals

                for text_key in ("sheet", "note"):
                    if isinstance(parsed.get(text_key), str):
                        masked_field, _ = self.mask_text(
                            parsed[text_key],
                            sess,
                            extra_names=extra_names,
                            extra_amounts=extra_amounts,
                        )
                        if masked_field != parsed[text_key]:
                            changed = True
                            new_ctx[text_key] = masked_field

                if not changed:
                    return context_str, sess
                return json.dumps(new_ctx, ensure_ascii=False, allow_nan=False), sess

        return self.mask_text(
            context_str, sess, extra_names=extra_names, extra_amounts=extra_amounts
        )

    def mask_payload(
        self,
        payload: Any,
        session: PrivacySession | None = None,
        *,
        extra_names: Iterable[str] = (),
        extra_amounts: Iterable[str] = (),
    ) -> tuple[Any, PrivacySession]:
        sess = session or PrivacySession()
        if isinstance(payload, str):
            return self.mask_text(
                payload, sess, extra_names=extra_names, extra_amounts=extra_amounts
            )
        if isinstance(payload, list):
            return [
                self.mask_payload(
                    item, sess, extra_names=extra_names, extra_amounts=extra_amounts
                )[0]
                for item in payload
            ], sess
        if isinstance(payload, tuple):
            return tuple(
                self.mask_payload(
                    item, sess, extra_names=extra_names, extra_amounts=extra_amounts
                )[0]
                for item in payload
            ), sess
        if isinstance(payload, dict):
            out: dict[Any, Any] = {}
            merged_extra = list(extra_names)
            merged_amounts = list(extra_amounts)
            if "observations" in payload and isinstance(payload["observations"], list):
                out["observations"], _ = self.mask_observations(
                    payload["observations"],
                    sess,
                    extra_names=merged_extra,
                    extra_amounts=merged_amounts,
                )
                for cat, raw in sess._raw_to_token:
                    if cat == "NAME" and raw not in merged_extra:
                        merged_extra.append(raw)
                    elif cat == "AMOUNT" and raw not in merged_amounts:
                        merged_amounts.append(raw)
            if "workbook_context" in payload and isinstance(payload["workbook_context"], str):
                out["workbook_context"], _ = self.mask_workbook_context(
                    payload["workbook_context"],
                    sess,
                    extra_names=merged_extra,
                    extra_amounts=merged_amounts,
                )
                for cat, raw in sess._raw_to_token:
                    if cat == "NAME" and raw not in merged_extra:
                        merged_extra.append(raw)
                    elif cat == "AMOUNT" and raw not in merged_amounts:
                        merged_amounts.append(raw)
            for k, v in payload.items():
                if k in ("observations", "workbook_context") and k in out:
                    continue
                elif k == "reconciliation" and not self.mask_reconciliation:
                    out[k] = v
                elif isinstance(k, str) and k in _NON_TEXT_PAYLOAD_KEYS:
                    out[k] = v
                else:
                    out[k], _ = self.mask_payload(
                        v,
                        sess,
                        extra_names=merged_extra,
                        extra_amounts=merged_amounts,
                    )
            return out, sess
        return payload, sess

    def restore_response(
        self,
        response: Any,
        session: PrivacySession,
        *,
        text_fields_only: bool = True,
    ) -> Any:
        if text_fields_only:
            return session.restore_structure(response, protected_keys=DEFAULT_PROTECTED_KEYS)
        return session.restore_structure(response, protected_keys=frozenset())

    @staticmethod
    def contains_raw_sensitive(payload_str: Any, session: PrivacySession) -> bool:
        if not isinstance(payload_str, str):
            rendered = json.dumps(payload_str, ensure_ascii=False, allow_nan=False)
        else:
            rendered = payload_str
        for cat, raw in session._raw_to_token:
            if cat == "AMOUNT" and _PURE_NUMBER_RE.fullmatch(raw):
                if _SHORT_BARE_INT_RE.fullmatch(raw):
                    continue
                if re.search(rf"(?<![\d.]){re.escape(raw)}(?![\d.])", rendered):
                    return True
            else:
                if len(raw) >= 2 and raw in rendered:
                    return True
        return False
