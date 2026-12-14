"""类型化错误体系：客户端只见规范化信息，内部细节只进日志。"""
from __future__ import annotations


class JobAgentError(Exception):
    """基类。"""

    code = "INTERNAL_ERROR"

    def __init__(self, message: str, *, cause: Exception | None = None):
        super().__init__(message)
        self.message = message
        self.cause = cause

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


class ConfigError(JobAgentError):
    code = "CONFIG_ERROR"


class ValidationError(JobAgentError):
    code = "INVALID_INPUT"


class ProviderError(JobAgentError):
    code = "PROVIDER_ERROR"


class RateLimitError(ProviderError):
    code = "RATE_LIMITED"


class ProviderUnavailableError(ProviderError):
    code = "PROVIDER_UNAVAILABLE"


class BadGatewayError(ProviderError):
    code = "UPSTREAM_ERROR"
