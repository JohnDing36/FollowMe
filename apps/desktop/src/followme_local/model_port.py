"""Provider-neutral contract and configuration; transport lives in the backend."""
from dataclasses import dataclass, field
from typing import Mapping, Protocol
from urllib.parse import urlsplit


class ModelUnavailable(RuntimeError):
    """Model call failure carrying a transport-observed send state.

    ``request_sent`` is set only by the transport layer:
    False = failed before sending; True = a response was received (or the
    request was fully handed to the sender); "UNKNOWN" = transfer interrupted.
    UI must never infer or upgrade this value.

    ``code`` is an optional stable category supplied at the point where the
    failure is unambiguous; UI maps it to a fixed title/recovery text.
    """

    def __init__(self, message, *, request_sent=None, code=None, diagnostic=None):
        self.request_sent = request_sent
        self.code = code
        self.diagnostic = diagnostic
        super().__init__(message)


class LocalRejection(ValueError):
    """An explicit local rejection with a stable code and send state.

    Used only where the authority knows the failure category; it does not
    replace the existing exception model elsewhere.
    """

    def __init__(self, message, *, code="LOCAL_REJECTED", request_sent=False):
        self.code = code
        self.request_sent = request_sent
        super().__init__(message)


@dataclass(frozen=True)
class ModelSettings:
    base_url: str
    model: str
    fast_model: str
    timeout: float
    max_retries: int
    _api_key: str = field(repr=False)
    reasoning_effort: str = ""
    vision_model: str = ""
    fast_reasoning_effort: str = ""
    strong_reasoning_effort: str = ""

    @classmethod
    def from_mapping(cls, values: Mapping[str, str]):
        required = ("MAAS_BASE_URL", "MAAS_MODEL", "MAAS_API_KEY")
        if any(not values.get(key, "").strip() for key in required):
            raise ModelUnavailable("真实模型尚未配置；本地任务与读取可继续使用",
                                   request_sent=False, code="MODEL_NOT_CONFIGURED")
        url = values["MAAS_BASE_URL"].strip().rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("模型地址须为不含凭据的明确HTTPS地址")
        timeout = float(values.get("MAAS_TIMEOUT", "30"))
        # Retain bounded legacy config compatibility; this transport never retries.
        retries = int(values.get("MAAS_MAX_RETRIES", "0"))
        if not 0 < timeout <= 120 or not 0 <= retries <= 3:
            raise ValueError("模型超时或重试上限无效")
        effort = values.get("MAAS_REASONING_EFFORT", "").strip()
        fast_effort = values.get("MAAS_REASONING_EFFORT_FAST", "").strip()
        strong_effort = values.get("MAAS_REASONING_EFFORT_STRONG", "").strip()
        key = values["MAAS_API_KEY"].strip()
        valid_efforts = ("", "none", "low", "medium", "high", "max")
        valid_tier_efforts = ("", "default", "none", "low", "medium", "high", "max")
        if (
            effort not in valid_efforts
            or fast_effort not in valid_tier_efforts
            or strong_effort not in valid_tier_efforts
            or len(key) > 8192
            or any(c in key for c in "\r\n")
        ):
            raise ValueError("模型配置格式无效")
        return cls(
            url,
            values["MAAS_MODEL"].strip(),
            values.get("MAAS_MODEL_FAST", "").strip(),
            timeout,
            retries,
            key,
            effort,
            values.get("MAAS_MODEL_VISION", "").strip(),
            fast_effort,
            strong_effort,
        )

    def public_status(self):
        return {"configured": True, "network_connected": False, "verified_call": False,
                "model": self.model, "fast_model": self.fast_model, "vision_model": self.vision_model,
                "timeout": self.timeout,
                "max_retries": 0, "legacy_requested_max_retries": self.max_retries,
                "retry_policy": "NO_AUTOMATIC_RETRY"}


class ModelPort(Protocol):
    def analyze(self, *, task_instruction: str, authorized_snapshot_json: tuple[str, ...],
                reconciliation: dict | None = None) -> dict: ...
    def respond(self, *, task_instruction: str, authorized_snapshot_json: tuple[str, ...], question: str, history: tuple[dict, ...]) -> dict: ...
    def understand(self, *, goal: str, workbook_context: str = "") -> dict: ...


class DisconnectedModel:
    def status(self):
        return {"state":"NOT_CONNECTED", "verified_call":False}

    def analyze(self, **request):
        raise ModelUnavailable("MaaS尚未启用，本批没有真实AI分析；不会使用预设答复冒充",
                               request_sent=False, code="MODEL_NOT_CONFIGURED")

    def respond(self, **request):
        raise ModelUnavailable("MaaS尚未启用，不能回答任务问题；不会返回预设聊天答案",
                               request_sent=False, code="MODEL_NOT_CONFIGURED")

    def understand(self, **request):
        raise ModelUnavailable("MaaS尚未启用，不能进行目标理解；不会用关键词模板冒充理解",
                               request_sent=False, code="MODEL_NOT_CONFIGURED")
