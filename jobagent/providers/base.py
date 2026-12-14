"""统一岗位 schema 与 Provider 协议。

每个数据源把各自的返回结构规范化成 Job，服务层与工具层只认 Job。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class Job:
    company: str
    title: str
    city: str = ""
    pay: str = "未标注"
    schedule: str = "未标注"
    deadline: str = "未标注"
    grad: str = ""
    tier: str = ""
    skills: tuple[str, ...] = ()
    note: str = ""
    url: str = ""
    source: str = "local"
    raw_id: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["skills"] = list(self.skills)
        return d

    @classmethod
    def from_local(cls, d: dict) -> "Job":
        skills = d.get("skills", [])
        return cls(
            company=str(d.get("company", "")),
            title=str(d.get("title", "")),
            city=str(d.get("city", "")),
            pay=str(d.get("pay", "未标注")),
            schedule=str(d.get("schedule", "未标注")),
            deadline=str(d.get("deadline", "未标注")),
            grad=str(d.get("grad", "")),
            tier=str(d.get("tier", "")),
            skills=tuple(str(s) for s in skills),
            note=str(d.get("note", "")),
            url=str(d.get("url", "")),
            # 保留岗位来源：采集进来的岗位需与内置快照区分，才能被删除/管理
            source=str(d.get("source") or "local"),
            raw_id=str(d.get("id", "")),
        )

    @classmethod
    def from_jsearch(cls, d: dict) -> "Job":
        """JSearch 返回字段 -> 统一 schema。

        注意：JSearch 没有「截止日期 / 届别 / 分级」概念，这些字段保持未标注，
        不编造。海外岗位薪资单位是原始字符串，直接透传。
        """
        skills = d.get("job_required_skills") or []
        if isinstance(skills, str):
            skills = [s.strip() for s in skills.split(",") if s.strip()]
        city = " ".join(
            x for x in (d.get("job_city"), d.get("job_state")) if x
        ).strip()
        location = d.get("job_location") or ""
        lo, hi = d.get("job_min_salary"), d.get("job_max_salary")
        if lo and hi:
            pay = f"{lo}-{hi}"
        elif lo or hi:
            pay = str(lo or hi)
        else:
            pay = "未标注"
        return cls(
            company=str(d.get("employer_name") or ""),
            title=str(d.get("job_title") or ""),
            city=city or location,
            pay=pay,
            schedule=str(d.get("job_employment_type") or "未标注"),
            deadline="未标注",
            grad="",
            tier="",
            skills=tuple(str(s) for s in skills[:12]),
            note=(str(d.get("job_description") or "")[:180]).replace("\n", " "),
            url=str(d.get("job_apply_link") or d.get("job_google_link") or ""),
            source="jsearch",
            raw_id=str(d.get("job_id") or ""),
        )

    def searchable_text(self) -> str:
        return " ".join([self.company, self.title, self.city, self.note, *self.skills]).lower()


class JobProvider(ABC):
    """数据源协议：只做「取数 + 规范化」，不做缓存和回退。"""

    name: str = "base"

    @abstractmethod
    def search(self, query: str, city: str, limit: int) -> list[Job]:
        ...

    def health(self) -> bool:
        return True
