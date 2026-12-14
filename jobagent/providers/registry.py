"""Provider 编排：按配置顺序尝试、失败降级、结果去重合并。

契约：无论远程源是否可用，search() 都返回结果（可能来自 local），
并把降级信息放进 SearchOutcome 供上层展示——绝不把外部故障抛给用户。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from job_config import Settings
from job_errors import JobAgentError
from job_logging import log
from .base import Job
from .cache import TTLCache, cached_search
from .jsearch import JSearchProvider
from .local import LocalProvider


@dataclass
class SearchOutcome:
    jobs: list[Job]
    providers_used: list[str] = field(default_factory=list)
    degraded: bool = False
    errors: list[str] = field(default_factory=list)
    cache_hits: list[str] = field(default_factory=list)


class ProviderRegistry:
    def __init__(self, settings: Settings, cache: TTLCache | None = None):
        self.settings = settings
        self.cache = cache or TTLCache(settings.cache_ttl)
        self._providers = {
            "local": LocalProvider(),
            "jsearch": JSearchProvider(settings),
        }

    def _ordered(self) -> list:
        return [self._providers[n] for n in self.settings.enabled_providers
                if n in self._providers]

    @staticmethod
    def dedupe(jobs: list[Job]) -> list[Job]:
        seen, out = set(), []
        for j in jobs:
            key = (j.company.strip().lower(), j.title.strip().lower())
            if key in seen:
                continue
            seen.add(key)
            out.append(j)
        return out

    def search(self, query: str = "", city: str = "", limit: int = 5,
               request_id: str = "") -> SearchOutcome:
        outcome = SearchOutcome(jobs=[])
        for provider in self._ordered():
            try:
                jobs, hit = cached_search(self.cache, provider, query, city, limit)
            except JobAgentError as exc:
                outcome.degraded = True
                outcome.errors.append(f"{provider.name}: {exc.message}")
                log("provider_fallback", "WARN", request_id=request_id,
                    provider=provider.name, reason=exc.code)
                continue
            except Exception as exc:  # 第三方异常兜底，不让 Agent 崩溃
                outcome.degraded = True
                outcome.errors.append(f"{provider.name}: {type(exc).__name__}")
                log("provider_unexpected", "ERROR", request_id=request_id,
                    provider=provider.name, error=type(exc).__name__)
                continue
            if not jobs:
                continue
            outcome.providers_used.append(provider.name)
            if hit:
                outcome.cache_hits.append(provider.name)
            outcome.jobs.extend(jobs)
            # 本地源已能填满则停止，避免无谓消耗 API 额度
            if len(outcome.jobs) >= limit:
                break
        outcome.jobs = self.dedupe(outcome.jobs)[:limit]
        if not outcome.providers_used:
            outcome.degraded = True
            outcome.errors.append("所有 provider 均无结果")
        log("search_complete", request_id=request_id,
            providers=outcome.providers_used, count=len(outcome.jobs),
            degraded=outcome.degraded, cache_hits=outcome.cache_hits)
        return outcome
