"""服务层：编排岗位搜索，不依赖 HTTP 请求/响应对象。

控制器（tools.py / app.py）只解析输入、调用服务、格式化输出。
"""
from __future__ import annotations

from functools import lru_cache

from job_config import Settings
from job_errors import ValidationError
from job_logging import new_request_id
from providers import ProviderRegistry, SearchOutcome, TTLCache


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()


@lru_cache(maxsize=1)
def get_registry() -> ProviderRegistry:
    s = get_settings()
    return ProviderRegistry(s, TTLCache(s.cache_ttl))


class JobService:
    def __init__(self, registry: ProviderRegistry | None = None):
        self.registry = registry or get_registry()

    @staticmethod
    def validate(query: str, city: str, tier: str, limit: int) -> None:
        if len(query) > 100:
            raise ValidationError("query 不能超过 100 字符")
        if len(city) > 30:
            raise ValidationError("city 不能超过 30 字符")
        if tier and tier.upper() not in {"S", "A", "B"}:
            raise ValidationError("tier 只能是 S / A / B")
        if not 1 <= limit <= 20:
            raise ValidationError("limit 必须在 1-20 之间")

    def search(self, query: str = "", city: str = "",
               tier: str = "", limit: int = 5) -> SearchOutcome:
        self.validate(query, city, tier, limit)
        rid = new_request_id()
        outcome = self.registry.search(query, city, limit, request_id=rid)
        if tier:
            outcome.jobs = [j for j in outcome.jobs
                            if j.tier.upper() == tier.upper()]
        return outcome
