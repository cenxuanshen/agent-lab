"""岗位库写入：原子落盘 + 去重，保证多源合并不产生重复岗位。"""
from __future__ import annotations

import json
import os
from pathlib import Path

from providers.base import Job

DATA = Path(__file__).resolve().parent.parent / "data"
JOBS_PATH = DATA / "jobs.json"


def _key(j: dict) -> tuple[str, str]:
    return (j.get("company", "").strip().lower(), j.get("title", "").strip().lower())


def merge_jobs(new_jobs: list[Job], path: Path = JOBS_PATH) -> tuple[int, int]:
    """合并进岗位库，返回 (新增数, 总数)。写临时文件后原子替换。"""
    if path.exists():
        payload = json.loads(path.read_text(encoding="utf-8"))
    else:
        payload = {"jobs": []}
    existing = payload.get("jobs", [])
    seen = {_key(d) for d in existing}
    used_ids = {str(d.get("id", "")) for d in existing}
    added = 0

    def _fresh_id() -> str:
        """生成不与现有 id 冲突的编号：多条手动导入共用 raw_id 时也不会撞车。"""
        n = len(existing) + 1
        while f"c_{n}" in used_ids:
            n += 1
        return f"c_{n}"

    for job in new_jobs:
        d = job.to_dict()
        jid = (job.raw_id or "").strip()
        # m_manual 是文本解析的占位 id，多条导入会撞车，统一改造成库内编号
        if not jid or jid in used_ids or jid == "m_manual":
            jid = _fresh_id()
        # 统一输出为本地库 schema
        local = {
            "id": jid,
            "company": d["company"], "title": d["title"], "city": d["city"],
            "pay": d["pay"], "schedule": d["schedule"], "deadline": d["deadline"],
            "grad": d["grad"], "tier": d["tier"], "skills": d["skills"],
            "note": d["note"], "url": d["url"], "source": d["source"],
        }
        k = _key(local)
        if k in seen:
            continue
        seen.add(k)
        used_ids.add(jid)
        existing.append(local)
        added += 1
    payload["jobs"] = existing
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    # 写后失效：岗位库变了必须清缓存，否则 Agent 读到旧结果
    from providers.cache import TTLCache
    TTLCache(0).invalidate()
    return added, len(existing)
