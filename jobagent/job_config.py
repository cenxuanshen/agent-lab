"""集中配置：全部来自环境变量，启动时校验、快速失败。

真实密钥只放环境变量 / .env，绝不写入代码库。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 是否使用离线大脑：auto/1/true => 未配置 Key 时自动用 Mock
_use_mock_raw = os.getenv("USE_MOCK_LLM", "auto").lower()
if _use_mock_raw == "auto":
    USE_MOCK_LLM = not bool(os.getenv("LLM_API_KEY", "").strip())
else:
    USE_MOCK_LLM = _use_mock_raw in ("1", "true")


def _load_dotenv() -> None:
    """极简 .env 加载器（无第三方依赖）；已存在的环境变量优先。"""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


_load_dotenv()


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数，收到 {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} 不能小于 {minimum}")
    return value


class ConfigError(Exception):
    """配置错误：启动时快速失败。"""


@dataclass(frozen=True)
class Settings:
    rapidapi_key: str
    rapidapi_host: str
    jsearch_base_url: str
    cache_ttl: int
    http_timeout: float
    max_retries: int
    enabled_providers: tuple[str, ...]

    @property
    def has_remote(self) -> bool:
        return bool(self.rapidapi_key) and "jsearch" in self.enabled_providers

    @classmethod
    def from_env(cls) -> "Settings":
        raw_providers = os.getenv("JOB_PROVIDERS", "local,jsearch")
        providers = tuple(p.strip().lower() for p in raw_providers.split(",") if p.strip())
        allowed = {"local", "jsearch"}
        unknown = set(providers) - allowed
        if unknown:
            raise ConfigError(f"JOB_PROVIDERS 含未知 provider：{', '.join(sorted(unknown))}")
        if not providers:
            raise ConfigError("JOB_PROVIDERS 不能为空")
        timeout_raw = os.getenv("HTTP_TIMEOUT", "10")
        try:
            timeout = float(timeout_raw)
        except ValueError as exc:
            raise ConfigError(f"HTTP_TIMEOUT 必须是数字") from exc
        if timeout <= 0:
            raise ConfigError("HTTP_TIMEOUT 必须大于 0")
        return cls(
            rapidapi_key=os.getenv("RAPIDAPI_KEY", "").strip(),
            rapidapi_host=os.getenv("RAPIDAPI_HOST", "jsearch.p.rapidapi.com").strip(),
            jsearch_base_url=os.getenv(
                "JSEARCH_BASE_URL", "https://jsearch.p.rapidapi.com/search"
            ).strip(),
            cache_ttl=_int("JOB_CACHE_TTL", 6 * 3600),
            http_timeout=timeout,
            max_retries=_int("HTTP_MAX_RETRIES", 2),
            enabled_providers=providers,
        )

    def redacted(self) -> dict:
        """日志/展示用：密钥脱敏。"""
        key = self.rapidapi_key
        masked = f"{key[:4]}***{key[-4:]}" if len(key) > 8 else ("***" if key else "")
        return {
            "has_remote": self.has_remote,
            "rapidapi_key": masked,
            "providers": list(self.enabled_providers),
            "cache_ttl": self.cache_ttl,
            "http_timeout": self.http_timeout,
        }
