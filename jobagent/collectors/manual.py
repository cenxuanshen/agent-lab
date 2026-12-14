"""手动导入：用户复制 JD 文本或 JSON 后本地解析。零网络请求、零合规风险。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from providers.base import Job


def import_json(raw: str) -> list[Job]:
    """导入 JSON（单个对象或数组）。"""
    data = json.loads(raw)
    items = data if isinstance(data, list) else data.get("jobs", [data])
    out = []
    for i, d in enumerate(items, 1):
        if isinstance(d, Job):
            out.append(d)
        elif isinstance(d, dict):
            d = dict(d)
            d.setdefault("id", f"m_{i}")
            d.setdefault("source", "manual")
            out.append(Job.from_local(d))
    return out


def import_text(text: str) -> list[Job]:
    """从粘贴的 JD 文本里抽取字段。

    支持常见格式：
      公司：XXX
      岗位：XXX
      地点：XXX
      薪资：XXX
      技能：Python, RAG, Agent
      链接：https://...
    也兼容「XXX 招聘 AI Agent 实习生」这类单行描述。
    """
    text = text.strip()
    if not text:
        return []
    field_map = {
        "company": ("公司", "企业", "公司名"),
        "title": ("岗位", "职位", "title"),
        "city": ("地点", "城市", "location"),
        "pay": ("薪资", "待遇", "salary"),
        "deadline": ("截止", "截止日期", "deadline"),
        "url": ("链接", "投递", "url"),
    }
    found: dict[str, str] = {}
    skills: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if any(line.startswith(k) for k in ("技能", "要求", "skills")):
            val = re.split(r"[:：]", line, maxsplit=1)[-1]
            skills = [s.strip() for s in re.split(r"[,，、/]", val) if s.strip()]
            continue
        for key, names in field_map.items():
            for n in names:
                if line.startswith(n):
                    found[key] = re.split(r"[:：]", line, maxsplit=1)[-1].strip()
                    break
    if not found.get("company") or not found.get("title"):
        # 兜底：尝试从首行「XX 招聘 YY」解析
        m = re.search(r"(.{1,20})招聘(.{1,30})", text.splitlines()[0])
        if m:
            found.setdefault("company", m.group(1).strip())
            found.setdefault("title", m.group(2).strip())
    if not found.get("company") and not found.get("title"):
        return []
    return [Job(
        company=found.get("company", "未知公司"),
        title=found.get("title", "未知岗位"),
        city=found.get("city", ""),
        pay=found.get("pay", "未标注"),
        deadline=found.get("deadline", "未标注"),
        skills=tuple(skills),
        note=text[:180].replace("\n", " "),
        url=found.get("url", ""),
        source="manual",
        raw_id="m_manual",
    )]


def import_pasted_jd(raw: str) -> list[Job]:
    """自动判断 JSON 还是纯文本。"""
    stripped = raw.strip()
    if stripped.startswith(("{", "[")):
        try:
            return import_json(stripped)
        except json.JSONDecodeError:
            pass
    return import_text(stripped)
