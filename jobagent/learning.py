"""学习路径规划引擎。

输入：目标岗位 + 简历底座（已有技能）+ 技能目录
输出：只针对「岗位要求但简历没有」的技能，按优先级生成分阶段学习计划。

原则：
1. 不学岗位没要求的；已经会的跳过（可标「巩固」但不占主线）。
2. 每项必须有：为什么学、权威资源、动手任务、验证标准、大致时长。
3. 按「优先级 + 岗位出现频率」排序，先学投入产出比最高的。
4. 计划是建议，时长是估计；不承诺结果。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG_PATH = ROOT / "data" / "skill_catalog.json"
BASE_PATH = ROOT / "data" / "resume_base.json"

from tailor import _norm


@dataclass
class LearningPlan:
    company: str
    title: str
    match_ratio: int
    gaps: list[str]
    phases: list[dict] = field(default_factory=list)
    total_hours: int = 0
    already_strong: list[str] = field(default_factory=list)

    def report(self) -> str:
        lines = [
            f"学习计划｜{self.company} · {self.title}",
            f"当前匹配 {self.match_ratio}%，待补 {len(self.gaps)} 项；预计投入约 {self.total_hours} 小时",
            "",
        ]
        if self.already_strong:
            lines.append(f"已覆盖（无需重复学）：{'、'.join(self.already_strong)}")
            lines.append("")
        for i, phase in enumerate(self.phases, 1):
            lines.append(f"【阶段 {i}｜约 {phase['hours']}h】{phase['goal']}")
            for item in phase["items"]:
                lines.append(f"  · {item['skill']}（约{item['hours']}h）— {item['why']}")
                for r in item["resources"]:
                    lines.append(f"      资源：{r['name']} {r['url']}")
                for t in item["tasks"]:
                    lines.append(f"      动手：{t}")
                lines.append(f"      达标：{item['verify']}")
            lines.append("")
        lines.append("建议：先完成阶段 1 再投同类岗位；每完成一项就更新进简历项目，而不是只写“了解”。")
        return "\n".join(lines)


def _owned_skills(base: dict) -> set[str]:
    out: set[str] = set()
    for sec in base["skills"]:
        out.update(_norm(s) for s in sec.get("skills", []))
    for p in base.get("projects", []):
        out.update(_norm(s) for s in p.get("sub_skills", []))
        for b in p.get("bullets", []):
            out.update(_norm(s) for s in b.get("skills", []))
    for section in ("summary", "opensource"):
        for it in base.get(section, []):
            out.update(_norm(s) for s in it.get("skills", []))
    return out


def _is_owned(skill: str, owned: set[str]) -> bool:
    from tailor import _norm
    n = _norm(skill)
    return any(n in o or o in n for o in owned if o)


def build_plan(job: dict, weeks: int = 4,
               catalog_path: Path = CATALOG_PATH, base_path: Path = BASE_PATH) -> LearningPlan:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))["skills"]
    base = json.loads(base_path.read_text(encoding="utf-8"))
    from tailor import match_only
    matched = match_only(job, base_path)
    owned = _owned_skills(base)

    gaps = []
    strong = []
    for req in job.get("skills", []):
        if _is_owned(req, owned):
            strong.append(req)
            continue
        gaps.append(req)

    # 只保留知识库里有的技能；库外的缺口转成「自选」提示而不是编造资源
    known: list[str] = []
    unknown: list[str] = []
    for g in gaps:
        key = None
        for k, c in catalog.items():
            aliases = [k] + c.get("aliases", [])
            if any(_is_owned(g, {_norm(a)}) for a in aliases):
                key = k
                break
        if key:
            known.append(key)
        else:
            unknown.append(g)
    known = list(dict.fromkeys(known))  # 去重保序

    # 按优先级排，其次按预计时长（短优先，快速见效）
    known.sort(key=lambda k: (catalog[k]["priority"], catalog[k]["hours"]))

    # 分阶段：优先级 1 为阶段一，其余按周数平均分配
    phase1 = [k for k in known if catalog[k]["priority"] == 1]
    rest = [k for k in known if catalog[k]["priority"] > 1]
    n_phase = max(1, min(weeks, 4))
    buckets = [[] for _ in range(n_phase)]
    for i, k in enumerate(rest):
        buckets[i % n_phase].append(k)

    phases = []
    if phase1:
        phases.append(_make_phase("打底：补齐岗位核心硬技能", phase1, catalog))
    for i, bucket in enumerate(buckets):
        if bucket:
            phases.append(_make_phase(f"进阶与加分项 · 第 {i+1} 轮", bucket, catalog))
    if unknown:
        phases.append({
            "goal": "岗位特有要求（需自行确认资源）", "hours": 0,
            "items": [{"skill": u, "why": "该技能不在通用知识库中，建议按岗位 JD 原文自行查证",
                       "resources": [], "tasks": ["根据 JD 原文找一份官方教程并做小 demo"],
                       "verify": "能用自己的话解释该技能在此岗位的作用", "hours": 0} for u in unknown],
        })

    return LearningPlan(
        company=job.get("company", ""), title=job.get("title", ""),
        match_ratio=matched.ratio, gaps=gaps, phases=phases,
        total_hours=sum(p["hours"] for p in phases), already_strong=strong,
    )


def _make_phase(goal: str, keys: list[str], catalog: dict) -> dict:
    items = []
    for k in keys:
        c = catalog[k]
        items.append({
            "skill": k, "why": c["why"], "resources": c["resources"],
            "tasks": c["tasks"], "verify": c["verify"], "hours": c["hours"],
        })
    return {"goal": goal, "hours": sum(i["hours"] for i in items), "items": items}
