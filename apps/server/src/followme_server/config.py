"""Runtime configuration for the FollowMe cloud service.

Every value comes from the process environment so the same image runs on a
laptop, on a Flexus instance, and inside a container without edits. The API key
is never echoed back by any endpoint.
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODEL = "deepseek-v4.1-flash"
DEFAULT_REASONING_EFFORT = "none"
VALID_REASONING_EFFORTS = frozenset({"none", "low", "medium", "high", "max", "default"})


class ConfigError(ValueError):
    """Configuration that cannot be repaired at request time."""


def _text(environ, name, default=""):
    raw = environ.get(name)
    if raw is None:
        return default
    return raw.strip()


def _positive_int(environ, name, default, *, low, high):
    raw = _text(environ, name)
    if not raw:
        return default
    try:
        value = int(raw, 10)
    except ValueError:
        raise ConfigError(f"{name} 必须是整数") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} 必须在 {low}..{high} 之间")
    return value


@dataclass(frozen=True)
class ServerConfig:
    """Immutable snapshot of one process start."""

    host: str = "0.0.0.0"
    port: int = 8080
    db_path: Path = Path(".followme-server/followme.db")
    maas_base_url: str = ""
    maas_api_key: str = field(default="", repr=False)
    maas_model: str = DEFAULT_MODEL
    maas_timeout: int = 30
    maas_reasoning_effort: str = DEFAULT_REASONING_EFFORT
    max_body: int = 65536
    api_token: str = field(default="", repr=False)
    rate_limit_per_minute: int = 60
    privacy_enabled: bool = True
    version: str = "1.0.0"

    @property
    def model_ready(self):
        """True when the service can reach a model at all."""
        return bool(self.maas_base_url and self.maas_api_key and self.maas_model)

    def public_view(self):
        """Safe projection: proves configuration without leaking secrets."""
        return {
            "version": self.version,
            "model": self.maas_model,
            "model_ready": self.model_ready,
            "endpoint_host": _host_only(self.maas_base_url),
            "auth_required": bool(self.api_token),
            "rate_limit_per_minute": self.rate_limit_per_minute,
            "reasoning_effort": self.maas_reasoning_effort,
            "privacy_gateway": self.privacy_enabled,
        }


def _host_only(url):
    if not url:
        return ""
    stripped = url.split("://", 1)[-1]
    return stripped.split("/", 1)[0]


def load_config(environ=None):
    """Build a ServerConfig from a mapping (defaults to os.environ)."""
    source = os.environ if environ is None else environ
    base_url = _text(source, "MAAS_BASE_URL").rstrip("/")
    if base_url and not base_url.startswith(("http://", "https://")):
        raise ConfigError("MAAS_BASE_URL 必须以 http:// 或 https:// 开头")
    reasoning_effort = _text(source, "MAAS_REASONING_EFFORT", DEFAULT_REASONING_EFFORT).lower()
    if reasoning_effort not in VALID_REASONING_EFFORTS:
        raise ConfigError("MAAS_REASONING_EFFORT 必须是 none/low/medium/high/max/default 之一")
    return ServerConfig(
        host=_text(source, "FOLLOWME_HOST", "0.0.0.0"),
        port=_positive_int(source, "FOLLOWME_PORT", 8080, low=1, high=65535),
        db_path=Path(_text(source, "FOLLOWME_DB_PATH", ".followme-server/followme.db")),
        maas_base_url=base_url,
        maas_api_key=_text(source, "MAAS_API_KEY"),
        maas_model=_text(source, "MAAS_MODEL", DEFAULT_MODEL),
        maas_timeout=_positive_int(source, "MAAS_TIMEOUT", 30, low=1, high=120),
        maas_reasoning_effort=reasoning_effort,
        max_body=_positive_int(source, "FOLLOWME_MAX_BODY", 65536, low=1024, high=1_048_576),
        api_token=_text(source, "FOLLOWME_API_TOKEN"),
        rate_limit_per_minute=_positive_int(source, "FOLLOWME_RATE_LIMIT", 60, low=1, high=6000),
    )
