"""JSearch（RapidAPI）Provider：真实招聘聚合 API。

- 只处理取数与规范化；重试、缓存、回退由上层负责。
- 鉴权头从 Settings 注入，不硬编码密钥。
- 4xx 不重试；5xx / 网络错误有限重试。
"""
from __future__ import annotations

import time
from typing import Callable

import requests

from job_config import Settings
from job_errors import BadGatewayError, ProviderError, RateLimitError
from job_logging import log
from .base import Job, JobProvider


class JSearchProvider(JobProvider):
    name = "jsearch"

    def __init__(self, settings: Settings, post: Callable | None = None):
        self.settings = settings
        self._post = post or requests.post

    def search(self, query: str, city: str, limit: int) -> list[Job]:
        if not self.settings.has_remote:
            raise ProviderError("未配置 RAPIDAPI_KEY，jsearch 不可用")
        params = {
            "query": " ".join(x for x in (query, city, "intern") if x).strip() or "intern",
            "page": "1",
            "num_pages": "1",
        }
        headers = {
            "X-RapidAPI-Host": self.settings.rapidapi_host,
            "X-RapidAPI-Key": self.settings.rapidapi_key,
        }
        last_exc: Exception | None = None
        for attempt in range(1, self.settings.max_retries + 2):
            try:
                resp = self._post(
                    self.settings.jsearch_base_url,
                    headers=headers,
                    params=params,
                    timeout=self.settings.http_timeout,
                )
            except requests.RequestException as exc:
                last_exc = exc
                log("provider_network_error", "WARN", provider=self.name,
                    attempt=attempt, error=type(exc).__name__)
                if attempt <= self.settings.max_retries:
                    time.sleep(2 ** (attempt - 1))
                    continue
                raise BadGatewayError("jsearch 网络不可达", cause=exc) from exc

            if resp.status_code == 429:
                raise RateLimitError("jsearch 触发限流（429）")
            if 400 <= resp.status_code < 500:
                raise ProviderError(f"jsearch 返回 {resp.status_code}，请检查 Key 与参数")
            if resp.status_code >= 500:
                last_exc = BadGatewayError(f"jsearch 上游错误 {resp.status_code}")
                log("provider_http_error", "WARN", provider=self.name,
                    status=resp.status_code, attempt=attempt)
                if attempt <= self.settings.max_retries:
                    time.sleep(2 ** (attempt - 1))
                    continue
                raise last_exc

            try:
                payload = resp.json()
            except ValueError as exc:
                raise ProviderError("jsearch 返回非 JSON") from exc
            if str(payload.get("status", "OK")).upper() == "ERROR":
                raise ProviderError(f"jsearch 业务错误：{payload.get('error', {}).get('message', '未知')}")
            data = payload.get("data") or []
            jobs = [Job.from_jsearch(d) for d in data[:limit]]
            log("provider_success", provider=self.name, count=len(jobs))
            return jobs
        raise BadGatewayError("jsearch 重试失败", cause=last_exc)

    def health(self) -> bool:
        return self.settings.has_remote
