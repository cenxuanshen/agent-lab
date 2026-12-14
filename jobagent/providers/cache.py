"""TTL 缓存：写后失效语义，避免浪费 API 免费额度。

- key = provider + 规范化查询参数
- 命中返回深拷贝，避免调用方污染缓存
- 过期或校验失败自动回源
"""
from __future__ import annotations

import hashlib
import json
import time
from copy import deepcopy
from pathlib import Path

from .base import Job

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"


class TTLCache:
    def __init__(self, ttl: int, root: Path = CACHE_DIR):
        self.ttl = ttl
        self.root = root

    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self.root / f"{digest}.json"

    @staticmethod
    def make_key(provider: str, query: str, city: str, limit: int) -> str:
        return json.dumps(
            {"p": provider, "q": query.strip().lower(),
             "c": city.strip().lower(), "n": limit},
            ensure_ascii=False, sort_keys=True,
        )

    def get(self, key: str) -> list[Job] | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - payload["ts"] > self.ttl:
                path.unlink(missing_ok=True)
                return None
            return [Job(**d) for d in payload["jobs"]]
        except (ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)
            return None

    def set(self, key: str, jobs: list[Job]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {"ts": time.time(), "jobs": [j.to_dict() for j in jobs]}
        self._path(key).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def invalidate(self, provider: str | None = None) -> None:
        """provider=None 清空全部；写操作后调用，保证写后失效。"""
        if not self.root.exists():
            return
        for f in self.root.glob("*.json"):
            f.unlink(missing_ok=True)


def cached_search(cache: TTLCache, provider, query: str, city: str, limit: int) -> tuple[list[Job], bool]:
    """返回 (jobs, hit_cache)。"""
    key = TTLCache.make_key(provider.name, query, city, limit)
    hit = cache.get(key)
    if hit is not None:
        return deepcopy(hit), True
    jobs = provider.search(query, city, limit)
    cache.set(key, jobs)
    return deepcopy(jobs), False
