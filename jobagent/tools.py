"""求职领域工具集。

每个工具都是标准 MCP 风格 schema，可直接注册进通用 Agent Loop。
工具本身不生成内容，只返回结构化事实/分数，答案由 LLM 汇总。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JOBS_PATH = ROOT / "data" / "jobs.json"
PROFILE_PATH = ROOT / "data" / "profile.json"
STATE_PATH = ROOT / "data" / "apply_state.json"
TODAY = date.today()   # 倒计时基准必须是当天；硬编码日期会让剩余天数随时间长年失真


def load_jobs() -> list[dict]:
    return json.loads(JOBS_PATH.read_text(encoding="utf-8"))["jobs"]


def load_profile() -> dict:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    """原子落盘，避免写入中断损坏投递记录。"""
    import os
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def days_left(deadline: str) -> int | None:
    if not deadline or deadline == "未标注":
        return None
    try:
        return (date.fromisoformat(deadline) - TODAY).days
    except ValueError:
        return None


def search_jobs(query: str = "", city: str = "", tier: str = "", limit: int = 5) -> str:
    """检索岗位：经服务层编排多 Provider（本地 + 远程 API），带降级与缓存。"""
    from job_service import JobService
    from job_errors import JobAgentError

    try:
        outcome = JobService().search(query, city, tier, limit)
    except JobAgentError as exc:
        return f"__NO_HIT__ {exc.message}"

    state = load_state()
    out = []
    for j in outcome.jobs:
        dl = days_left(j.deadline)
        flag = f"剩{dl}天" if dl is not None and dl >= 0 else ("已截止" if dl is not None else "未标注")
        status = state.get(j.raw_id, {}).get("status", "未投")
        out.append(
            f"[{j.tier or 'API'}] {j.company}·{j.title}｜{j.city}｜{j.pay}｜"
            f"{j.deadline}({flag})｜状态:{status}｜来源:{j.source}"
        )
    if not out:
        return "__NO_HIT__ 没有符合条件的岗位。"
    header = f"找到 {len(out)} 个岗位："
    if outcome.cache_hits:
        header += f"（命中缓存：{','.join(outcome.cache_hits)}）"
    if outcome.degraded:
        header += "（部分数据源不可用，已自动降级到本地岗位库）"
    return header + "\n" + "\n".join(out)


def match_resume(job_id: str = "", company: str = "") -> str:
    """按岗位技能要求与简历技能做匹配打分，输出命中/缺失和具体建议。"""
    jobs = load_jobs()
    target = None
    if job_id:
        target = next((j for j in jobs if j["id"].lower() == job_id.lower()), None)
    if target is None and company:
        target = next((j for j in jobs if company.lower() in j["company"].lower()), None)
    if target is None:
        ids = "、".join(f"{j['id']}={j['company']}" for j in jobs[:6])
        return ("__NO_HIT__ 没听出你要问哪家公司或岗位。可以说「萌想科技这个岗位我匹配多少」，"
                "或先问「北京有哪些 Agent 岗位」。"
                f"（岗位库示例：{ids} …）")

    # 与 tailor.py / learning.py 共用同一事实源（resume_base.json 的技能标签），
    # 保证 Agent、Web、定制简历、学习计划四处的匹配度口径完全一致。
    from tailor import match_only
    result = match_only(target)
    hit, miss, ratio = result.hit, result.missing, result.ratio
    required = result.required
    if ratio >= 75:
        level = "高匹配，建议优先投"
    elif ratio >= 50:
        level = "中等匹配，可投，补一下缺口更好"
    else:
        level = "低匹配，谨慎投"

    lines = [
        f"岗位：{target['company']}·{target['title']}（{target['tier']}级）",
        f"匹配度：{ratio}%（{len(hit)}/{len(required)} 项技能命中）— {level}",
        f"命中技能：{'、'.join(hit) if hit else '无'}",
        f"缺失技能：{'、'.join(miss) if miss else '无'}",
        f"投递状态：{load_state().get(target['id'], {}).get('status', '未投')}",
    ]
    if miss:
        lines.append("建议：在简历/面试中重点补强缺失项，或说明项目中相关经验；不要虚构没做过的工具。")
    return "\n".join(lines)


def learning_plan(job_id: str = "", company: str = "", weeks: int = 4) -> str:
    """根据目标岗位缺口生成学习路径：学什么/资源/动手任务/达标标准。"""
    from learning import build_plan

    jobs = load_jobs()
    target = None
    if job_id:
        target = next((j for j in jobs if j["id"].lower() == job_id.lower()), None)
    if target is None and company:
        target = next((j for j in jobs if company.lower() in j["company"].lower()), None)
    if target is None:
        return "__NO_HIT__ 未找到岗位，请给出 job_id 或公司名。"
    weeks = max(1, min(weeks, 12))
    return build_plan(target, weeks=weeks).report()


def tailor_resume(job_id: str = "", company: str = "") -> str:
    """针对目标岗位改写简历：重排真实经历 + 生成定制 HTML，绝不编造技能。"""
    from tailor import tailor as run_tailor

    jobs = load_jobs()
    target = None
    if job_id:
        target = next((j for j in jobs if j["id"].lower() == job_id.lower()), None)
    if target is None and company:
        target = next((j for j in jobs if company.lower() in j["company"].lower()), None)
    if target is None:
        return "__NO_HIT__ 未找到岗位，请给出 job_id 或公司名。"
    result = run_tailor(target)
    return result.report()


def mark_applied(job_id: str, status: str = "已投", note: str = "") -> str:
    """更新投递状态。status 可选：已投/面试中/已offer/已拒/放弃。"""
    jobs = load_jobs()
    if job_id not in {j["id"] for j in jobs}:
        return f"__NO_HIT__ 岗位 id {job_id} 不存在。"
    state = load_state()
    state.setdefault(job_id, {}).update({"status": status, "note": note})
    save_state(state)
    name = next(j["company"] for j in jobs if j["id"] == job_id)
    return f"已更新：{name}（{job_id}）状态 = {status}" + (f"，备注：{note}" if note else "")


def list_applied(status: str = "") -> str:
    """查看投递记录与统计。"""
    jobs = load_jobs()
    state = load_state()
    if not state:
        return "__NO_HIT__ 还没有投递记录。"
    by_id = {j["id"]: j for j in jobs}
    out = []
    for jid, info in state.items():
        j = by_id.get(jid, {})
        if status and info.get("status") != status:
            continue
        out.append(f"{j.get('company', jid)}：{info.get('status', '未投')}"
                   + (f"（{info['note']}）" if info.get("note") else ""))
    if not out:
        return f"__NO_HIT__ 没有状态为「{status}」的记录。"
    return f"共 {len(out)} 条记录：\n" + "\n".join(out)


def make_greeting(job_id: str = "", company: str = "") -> str:
    """生成打招呼文案所需的素材（岗位画像 + 简历匹配点），不编造内容。"""
    jobs = load_jobs()
    target = None
    if job_id:
        target = next((j for j in jobs if j["id"].lower() == job_id.lower()), None)
    if target is None and company:
        target = next((j for j in jobs if company.lower() in j["company"].lower()), None)
    if target is None:
        return "__NO_HIT__ 未找到该岗位，请给出 job_id 或公司名。"
    profile = load_profile()
    owned = [s.lower() for s in profile["skills"]]
    hit = [s for s in target["skills"] if any(s.lower() in o or o in s.lower() for o in owned)]
    return (
        f"打招呼文案素材｜{target['company']} {target['title']}\n"
        f"岗位关注：{'、'.join(target['skills'])}\n"
        f"你的匹配点：{'、'.join(hit)}\n"
        f"可引用的项目：{profile['projects'][0]}\n"
        "要求：一段话，先说匹配点，再给一个可验证的项目证据，最后表达意愿；不要编造经历与指标。"
    )
