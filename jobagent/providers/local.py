"""本地岗位源：零依赖、永远可用，作为兜底。"""
from __future__ import annotations

import json
from pathlib import Path

from .base import Job, JobProvider

DATA = Path(__file__).resolve().parent.parent / "data"


class LocalProvider(JobProvider):
    name = "local"

    def __init__(self, path: Path | None = None):
        self.path = path or (DATA / "jobs.json")

    def load(self) -> list[Job]:
        if not self.path.exists():
            return []
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        return [Job.from_local(d) for d in payload.get("jobs", [])]

    def search(self, query: str, city: str, limit: int) -> list[Job]:
        jobs = self.load()
        q = (query or "").lower()
        terms = [t for t in q.split() if t]
        out = []
        for j in jobs:
            if terms and not all(t in j.searchable_text() for t in terms):
                continue
            if city and city not in j.city:
                continue
            out.append(j)
        return out[:limit]

    def health(self) -> bool:
        return self.path.exists()
