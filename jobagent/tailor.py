"""简历针对性改写引擎。

输入：目标岗位 + 结构化简历底座（resume_base.json）
输出：定制版简历数据 + 改写 diff 报告 + HTML

核心原则（不可违反）：
1. 只用简历底座里已有的事实句子，不新造经历、不编造技能、不改数字。
2. 岗位要求的技能若简历里没有，只能记入「缺口」，绝不写进简历。
3. 改写手段只有三种：排序（把最相关的放前面）、筛选（低相关的后置/精简）、
   措辞强调（在真实句子里给命中关键词加视觉高亮，不改语义）。
"""
from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE_PATH = ROOT / "data" / "resume_base.json"
OUT_DIR = ROOT / "data" / "tailored"


@dataclass
class TailorResult:
    company: str
    title: str
    match_ratio: int
    hit: list[str]
    missing: list[str]
    changes: list[str] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    html_path: str = ""

    def report(self) -> str:
        lines = [
            f"简历针对改写｜{self.company}·{self.title}",
            f"匹配度：{self.match_ratio}%（命中 {len(self.hit)}/{len(self.hit)+len(self.missing)} 项）",
            f"命中：{'、'.join(self.hit) if self.hit else '无'}",
            f"缺口（不会写进简历）：{'、'.join(self.missing) if self.missing else '无'}",
            "",
            "改写动作：",
        ]
        lines.extend(f"  {i+1}. {c}" for i, c in enumerate(self.changes))
        if self.html_path:
            lines.append(f"\n定制简历已生成：{self.html_path}")
        if self.missing:
            lines.append("\n提醒：缺口技能不能编进简历；只能通过真实项目说明相关经验，或在投递前补做 demo。")
        return "\n".join(lines)


def _norm(s: str) -> str:
    return s.lower().replace(" ", "").replace("/", "").replace(".", "")


def _hits(text_skills: list[str], required: list[str]) -> list[str]:
    owned = {_norm(s) for s in text_skills}
    out = []
    for r in required:
        rn = _norm(r)
        if any(rn in o or o in rn for o in owned if o):
            out.append(r)
    return out


def score_items(items: list[dict], required: list[str]) -> list[tuple[int, dict, list[str]]]:
    """给每个可排序条目打分：命中的岗位技能越多分越高。"""
    scored = []
    for it in items:
        h = _hits(it.get("skills", []), required)
        scored.append((len(h), it, h))
    return scored


def collect_skills(base: dict) -> list[str]:
    """简历底座里所有真实写着的技能标签，作为唯一匹配依据。"""
    all_skills: list[str] = []
    for sec in base.get("skills", []):
        all_skills.extend(sec.get("skills", []))
    for section in ("summary", "opensource"):
        for item in base.get(section, []):
            all_skills.extend(item.get("skills", []))
    for p in base.get("projects", []):
        all_skills.extend(p.get("sub_skills", []))
        for b in p.get("bullets", []):
            all_skills.extend(b.get("skills", []))
    return all_skills


@dataclass
class MatchResult:
    hit: list[str]
    missing: list[str]
    ratio: int
    required: list[str]


def _load_base(base_path: Path) -> dict:
    """读取简历底座；首次运行缺失时从脱敏模板初始化，避免直接抛 FileNotFoundError。"""
    if not base_path.exists():
        from resume_admin import ensure_base
        ensure_base()
    return json.loads(base_path.read_text(encoding="utf-8"))


def match_only(job: dict, base_path: Path = BASE_PATH) -> MatchResult:
    """纯计算匹配，无副作用（不写 HTML）。全站统一口径入口。"""
    base = _load_base(base_path)
    return score_job(job, collect_skills(base))


def score_job(job: dict, all_skills: list[str]) -> MatchResult:
    required = job.get("skills", [])
    hit = _hits(all_skills, required)
    missing = [r for r in required if r not in hit]
    ratio = round(len(hit) / len(required) * 100) if required else 0
    return MatchResult(hit=hit, missing=missing, ratio=ratio, required=required)


def tailor(job: dict, base_path: Path = BASE_PATH) -> TailorResult:
    base = _load_base(base_path)
    required = job.get("skills", [])
    m = score_job(job, collect_skills(base))
    hit, missing, ratio = m.hit, m.missing, m.ratio

    changes: list[str] = []
    data = json.loads(json.dumps(base))  # deep copy

    # 1) 项目按命中数重排
    scored_projects = score_items(data["projects"], required)
    scored_projects.sort(key=lambda x: -x[0])
    old_order = [p["title"] for p in data["projects"]]
    data["projects"] = [p for _, p, _ in scored_projects]
    new_order = [p["title"] for p in data["projects"]]
    if old_order != new_order:
        changes.append(f"项目顺序调整：{new_order[0]} 前置（原第 {old_order.index(new_order[0])+1} 位），因命中岗位关键词最多")

    # 2) 每个项目内部 bullet 按命中数重排
    for p in data["projects"]:
        scored_b = score_items(p["bullets"], required)
        scored_b.sort(key=lambda x: -x[0])
        b_old = [b["text"][:18] for b in p["bullets"]]
        p["bullets"] = [b for _, b, _ in scored_b]
        b_new = [b["text"][:18] for b in p["bullets"]]
        if b_old != b_new:
            changes.append(f"{p['title']}：要点重排，命中「{'、'.join(scored_b[0][2]) or '岗位关键词'}」的条目前置")

    # 3) summary 只保留命中岗位的条目并前置；无命中时保留全部
    summary_scored = score_items(data["summary"], required)
    summary_scored.sort(key=lambda x: -x[0])
    top = [item for score, item, _ in summary_scored if score > 0]
    data["summary"] = top or [item for _, item, _ in summary_scored]
    if len(data["summary"]) < len(base["summary"]):
        changes.append(f"个人优势精简为 {len(data['summary'])} 条，只保留与岗位相关的真实经历")
    else:
        changes.append("个人优势按岗位相关性重排，命中技能的条目前置")

    # 4) 技能分组按命中数重排（措辞一字不改）
    skill_scored = score_items(data["skills"], required)
    skill_scored.sort(key=lambda x: -x[0])
    data["skills"] = [s for _, s, _ in skill_scored]
    changes.append(f"技能栏分组重排，「{data['skills'][0]['label']}」前置（与该岗位最相关）")

    # 5) 生成针对岗位的求职意向句（只用真实事实）
    top_hit = hit[:4]
    if top_hit:
        first_project = data["projects"][0]["title"]
        data["target_line"] = (
            f"求职意向：{job.get('title', '实习')}。"
            f"具备{'、'.join(top_hit)}等实战经验，代表项目：{first_project}。"
        )
        changes.append(f"顶部求职意向改为针对性表述，突出 {'、'.join(top_hit)}")

    data["_meta"] = {
        "company": job.get("company", ""), "title": job.get("title", ""),
        "match_ratio": ratio, "hit": hit, "missing": missing,
        "generated_from": "resume_base.json", "no_fabrication": True,
    }

    result = TailorResult(
        company=job.get("company", ""), title=job.get("title", ""),
        match_ratio=ratio, hit=hit, missing=missing,
        changes=changes, data=data,
    )
    result.html_path = render_html(result)
    return result


def _esc(s: str) -> str:
    return html.escape(str(s))


def _highlight(text: str, hit: list[str]) -> str:
    """只给命中关键词加视觉高亮，不改文字内容。"""
    out = text
    for kw in sorted(hit, key=len, reverse=True):
        if not kw or len(kw) < 2:
            continue
        if kw in out:
            out = out.replace(kw, f"<b class='m'>{kw}</b>", 1)
    return out


def render_html(result: TailorResult) -> str:
    """生成定制简历 HTML（自包含，可打印）。"""
    d = result.data
    meta = d["_meta"]
    c = d["contact"]
    hit = meta["hit"]

    parts = ["""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>""" + _esc(d["name"]) + " · " + _esc(meta["title"]) + """</title>
<style>
:root{--ink:#1c1917;--mut:#6b6359;--line:#ddd5c8;--acc:#9a3b1f;--bg:#fff}
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,"Microsoft YaHei",sans-serif;color:var(--ink);line-height:1.6;background:var(--bg);font-size:13px}
.page{max-width:790px;margin:24px auto;padding:28px 34px}
h1{font-size:30px;margin:0}.target{color:var(--acc);font-weight:600;margin:8px 0 0}
.contact{color:var(--mut);font-size:12px;margin:6px 0 18px}
h2{font-size:14px;border-bottom:2px solid var(--ink);padding-bottom:5px;margin:20px 0 9px}
ul{margin:0;padding-left:17px}li{margin:4px 0}
.m{color:var(--acc);font-weight:700}
.item{margin:11px 0;break-inside:avoid}.item h3{margin:0;font-size:13.5px}
.sub{color:var(--mut);font-size:11.8px;margin:2px 0}
.skill{display:grid;grid-template-columns:80px 1fr;gap:8px;margin:3px 0}
.skill b{color:var(--ink)}
.note{margin-top:22px;padding:10px 12px;background:#f7f3ec;font-size:11px;color:var(--mut)}
@page{size:A4;margin:12mm}@media print{body{font-size:11px}.page{margin:0;padding:0}}
</style></head><body><main class="page">"""]

    parts.append(f"<h1>{_esc(d['name'])}</h1>")
    target_line = d.get("target_line") or ("求职意向：" + str(meta.get("title", "")))
    parts.append(f"<p class='target'>{_esc(target_line)}</p>")
    parts.append(f"<p class='contact'>{_esc(c['phone'])} · {_esc(c['email'])} · {_esc(c['school'])} · {_esc(c['github'])}</p>")

    parts.append("<h2>个人优势</h2><ul>")
    for it in d["summary"]:
        parts.append(f"<li>{_highlight(_esc(it['text']), hit)}</li>")
    parts.append("</ul>")

    parts.append("<h2>核心技能</h2>")
    for s in d["skills"]:
        parts.append(f"<div class='skill'><b>{_esc(s['label'])}</b><span>{_highlight(_esc(s['text']), hit)}</span></div>")

    parts.append("<h2>项目经历</h2>")
    for p in d["projects"]:
        parts.append(f"<div class='item'><h3>{_esc(p['title'])} <span style='color:var(--mut);font-weight:400'>· {_esc(p['role'])}</span></h3>")
        parts.append(f"<div class='sub'>{_esc(p['date'])} {_esc(p['sub'])}</div><ul>")
        for b in p["bullets"]:
            parts.append(f"<li>{_highlight(_esc(b['text']), hit)}</li>")
        parts.append("</ul></div>")

    parts.append("<h2>教育背景</h2>")
    e = d["education"]
    parts.append(f"<div class='item'><h3>{_esc(e['school'])} · {_esc(e['major'])}</h3><div class='sub'>{_esc(e['date'])}｜主修：{_esc(e['courses'])}</div></div>")

    parts.append("<h2>开源与工程实践</h2><ul>")
    for o in d["opensource"]:
        parts.append(f"<li>{_highlight(_esc(o['text']), hit)}</li>")
    parts.append("</ul>")

    parts.append(f"<div class='note'>本简历由 JobHunter Agent 针对「{_esc(meta['company'])}·{_esc(meta['title'])}」做顺序与措辞高亮调整；"
                 f"全部内容来自本人真实经历，未添加未掌握的技能。匹配度 {meta['match_ratio']}%。</div>")
    parts.append("</main></body></html>")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(ch for ch in meta["company"] if ch.isalnum() or ch in "-_")[:20] or "job"
    path = OUT_DIR / f"resume_{safe}.html"
    path.write_text("\n".join(parts), encoding="utf-8")
    return str(path)
