"""JobHunter 工作台 · Web 服务

    python app.py        -> http://127.0.0.1:5001
    python launcher.py   -> 启动并自动打开浏览器

分层：控制器（本文件，只解析输入/格式化输出）→ 服务层/工具层 → Provider 层。
所有业务数据经统一 API 输出，前端单页应用零外部依赖、可离线运行。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

from hunter import make_agent, jt
import jobadmin
import resume_admin
import categories as job_categories
from job_config import Settings
from job_errors import JobAgentError, ValidationError
from job_service import get_settings

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
TAILORED_DIR = ROOT / "data" / "tailored"

app = Flask(__name__, static_folder=None)
# 请求体上限 4 MB：岗位文件业务上限 1 MB、简历 3 MB，各自在服务层再校验
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
agent = make_agent()

TODAY = date.today()


# ---------------------------------------------------------------- 基础设施

@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(JobAgentError)
def handle_domain_error(exc: JobAgentError):
    return jsonify({"error": exc.message, "code": type(exc).__name__}), 400


@app.errorhandler(404)
def handle_404(_exc):
    return jsonify({"error": "资源不存在", "code": "NotFound"}), 404


@app.errorhandler(413)
def handle_413(_exc):
    return jsonify({"error": "请求体过大，文件上限 1 MB", "code": "PayloadTooLarge"}), 413


@app.errorhandler(405)
def handle_405(_exc):
    return jsonify({"error": "该接口不支持此请求方法", "code": "MethodNotAllowed"}), 405


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("请求体必须是 JSON 对象")
    return data


def _find_job(job_id: str = "", company: str = "") -> dict | None:
    jobs = jt.load_jobs()
    if job_id:
        hit = next((j for j in jobs if j["id"].lower() == job_id.lower()), None)
        if hit:
            return hit
    if company:
        return next((j for j in jobs if company.lower() in j["company"].lower()), None)
    return None


def _days_left(deadline: str) -> int | None:
    if not deadline or deadline == "未标注":
        return None
    try:
        return (date.fromisoformat(deadline) - TODAY).days
    except ValueError:
        return None


def _decorate(job: dict, state: dict | None = None) -> dict:
    """给岗位附上投递状态、剩余天数与匹配度（统一用 resume_base 口径）。"""
    from tailor import score_job, collect_skills

    state = state if state is not None else jt.load_state()
    base = json.loads((ROOT / "data" / "resume_base.json").read_text(encoding="utf-8"))
    m = score_job(job, collect_skills(base))
    info = state.get(job["id"], {})
    out = dict(job)
    out["status"] = info.get("status", "未投")
    out["status_note"] = info.get("note", "")
    out["days_left"] = _days_left(job.get("deadline", ""))
    out["match_ratio"] = m.ratio
    out["hit"] = m.hit
    out["missing"] = m.missing
    return out


def _base_cache() -> dict:
    """避免每条岗位重复读盘。"""
    from tailor import collect_skills
    return {"skills": collect_skills(
        json.loads((ROOT / "data" / "resume_base.json").read_text(encoding="utf-8")))}


# ---------------------------------------------------------------- 页面与状态

@app.get("/")
def index():
    page = WEB_DIR / "index.html"
    if not page.exists():
        return Response("前端文件缺失：web/index.html", status=503, mimetype="text/plain")
    return Response(page.read_text(encoding="utf-8"), mimetype="text/html; charset=utf-8")


@app.get("/static/<path:name>")
def static_file(name: str):
    # send_from_directory 自带路径穿越防护
    if not (WEB_DIR / name).is_file():
        abort(404)
    return send_from_directory(WEB_DIR, name)


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/ready")
def ready():
    try:
        s: Settings = get_settings()
        return jsonify({"status": "ready", "config": s.redacted()})
    except Exception as exc:
        return jsonify({"status": "not_ready", "error": str(exc)}), 503


@app.get("/api/config")
def api_config():
    """配置快照：密钥脱敏 + 字段定义（前端据此渲染表单）。"""
    s: Settings = get_settings()
    detail = jobadmin.read_config()
    return jsonify({**detail,
                    "config": s.redacted(), "today": TODAY.isoformat(),
                    "llm_mode": "mock" if __import__("job_config").USE_MOCK_LLM else "api"})


@app.post("/api/config")
def api_config_save():
    """写入 .env 白名单字段；返回哪些热生效、哪些需重启。"""
    data = _json_body()
    values = data.get("values")
    if not isinstance(values, dict):
        raise ValidationError("values 必须是对象，如 {\"RAPIDAPI_KEY\": \"xxx\"}")
    return jsonify(jobadmin.update_config(values))


@app.post("/api/config/test")
def api_config_test():
    """连通性自检：jsearch / llm / all。真实发起一次轻量请求。"""
    data = request.get_json(silent=True) or {}
    target = str(data.get("target") or "all").strip().lower()
    return jsonify({"target": target, "results": jobadmin.test_target(target)})


@app.get("/api/providers")
def api_providers():
    """数据源与大脑的实时状态，供「配置与 API」页展示。"""
    return jsonify(jobadmin.providers_status())


@app.get("/api/tools")
def api_tools():
    """导出 MCP / OpenAI 兼容的工具 schema，供「关于」页展示架构。"""
    return jsonify({"tools": agent.registry.openai_tools(),
                    "count": len(agent.registry.names())})


# ---------------------------------------------------------------- 岗位

@app.get("/api/overview")
def api_overview():
    from tailor import score_job

    jobs = jt.load_jobs()
    state = jt.load_state()
    skills = _base_cache()["skills"]
    decorated = []
    for j in jobs:
        d = dict(j)
        m = score_job(j, skills)
        info = state.get(j["id"], {})
        d["status"] = info.get("status", "未投")
        d["days_left"] = _days_left(j.get("deadline", ""))
        d["match_ratio"] = m.ratio
        decorated.append(d)

    ratios = [d["match_ratio"] for d in decorated]
    tiers = {t: sum(1 for d in decorated if d["tier"] == t) for t in ("S", "A", "B")}
    statuses: dict[str, int] = {}
    for d in decorated:
        statuses[d["status"]] = statuses.get(d["status"], 0) + 1

    urgent = sorted(
        [d for d in decorated if d["days_left"] is not None and 0 <= d["days_left"] <= 45],
        key=lambda d: d["days_left"],
    )[:6]
    top = sorted(decorated, key=lambda d: (-d["match_ratio"], d["tier"]))[:5]

    return jsonify({
        "total": len(decorated),
        "tiers": tiers,
        "applied": sum(1 for d in decorated if d["status"] != "未投"),
        "avg_match": round(sum(ratios) / len(ratios)) if ratios else 0,
        "statuses": statuses,
        "urgent": [{k: d[k] for k in ("id", "company", "title", "city", "deadline", "days_left", "tier")}
                   for d in urgent],
        "top": [{k: d[k] for k in ("id", "company", "title", "tier", "match_ratio", "city")}
                for d in top],
        "updated": json.loads((ROOT / "data" / "jobs.json").read_text(encoding="utf-8")).get("updated", ""),
        "today": TODAY.isoformat(),
    })


@app.get("/api/categories")
def api_categories():
    """岗位方向分类目录 + 各方向岗位数。"""
    jobs = jt.load_jobs()
    counts: dict[str, int] = {}
    for j in jobs:
        for d in j.get("direction") or []:
            counts[d] = counts.get(d, 0) + 1
    out = job_categories.catalog()
    for c in out:
        c["count"] = counts.get(c["name"], 0)
    return jsonify({"categories": out, "total_jobs": len(jobs)})


@app.get("/api/jobs")
def api_jobs():
    from tailor import score_job

    query = (request.args.get("query") or "").strip()
    city = (request.args.get("city") or "").strip()
    tier = (request.args.get("tier") or "").strip().upper()
    direction = (request.args.get("direction") or "").strip()
    limit = int(request.args.get("limit") or 50)
    if len(query) > 100 or len(city) > 30:
        raise ValidationError("query/city 过长")
    if tier and tier not in {"S", "A", "B"}:
        raise ValidationError("tier 只能是 S / A / B")
    if direction and direction not in job_categories.DIRECTIONS:
        raise ValidationError(f"direction 只能是 {', '.join(job_categories.DIRECTIONS)}")
    if not 1 <= limit <= 100:
        raise ValidationError("limit 必须在 1-100 之间")

    state = jt.load_state()
    skills = _base_cache()["skills"]
    out = []
    for j in jt.load_jobs():
        hay = (j["company"] + j["title"] + " ".join(j["skills"]) + j.get("note", "")).lower()
        if query and not (query.lower() in hay or any(t in hay for t in query.lower().split())):
            continue
        if city and city not in j["city"]:
            continue
        if tier and j["tier"].upper() != tier:
            continue
        if direction and direction not in (j.get("direction") or []):
            continue
        d = dict(j)
        m = score_job(j, skills)
        info = state.get(j["id"], {})
        d.update({"status": info.get("status", "未投"), "status_note": info.get("note", ""),
                  "days_left": _days_left(j.get("deadline", "")),
                  "match_ratio": m.ratio, "hit": m.hit, "missing": m.missing})
        out.append(d)
    out.sort(key=lambda d: ({"S": 0, "A": 1, "B": 2}.get(d["tier"], 3), -d["match_ratio"]))
    return jsonify({"jobs": out[:limit], "total": len(out), "filters":
                    {"query": query, "city": city, "tier": tier, "direction": direction}})


@app.get("/api/jobs/<job_id>")
def api_job_detail(job_id: str):
    job = _find_job(job_id=job_id)
    if not job:
        abort(404)
    return jsonify({"job": _decorate(job)})


# ---------------------------------------------------------------- 岗位采集

@app.post("/api/collect")
def api_collect():
    """粘贴 JD 文本导入：默认写入岗位库，dry_run=true 仅预览解析结果。"""
    data = _json_body()
    text = data.get("text")
    if not isinstance(text, str):
        raise ValidationError("text 必须是字符串")
    dry = bool(data.get("dry_run"))
    return jsonify(jobadmin.ingest(text, filename="pasted.txt", dry_run=dry))


@app.post("/api/collect/file")
def api_collect_file():
    """上传 .json / .txt / .md（上限 1 MB）导入岗位库。"""
    if "file" not in request.files:
        raise ValidationError("没有收到文件（表单字段名应为 file）")
    f = request.files["file"]
    dry = str(request.form.get("dry_run", "")).lower() in {"1", "true", "yes"}
    return jsonify(jobadmin.ingest_file(f.stream, f.filename or "", dry_run=dry))


@app.get("/api/collect/imported")
def api_collect_imported():
    """采集进来的岗位列表（不受搜索结果 limit 截断）。"""
    return jsonify(jobadmin.list_imported())


@app.delete("/api/jobs/<job_id>")
def api_job_delete(job_id: str):
    """删除采集进来的岗位；内置快照受保护。"""
    return jsonify(jobadmin.delete_job(job_id))


# ---------------------------------------------------------------- 我的简历

@app.get("/api/resume/current")
def api_resume_current():
    """当前简历底座（匹配/改写/学习计划的事实源）。"""
    return jsonify(resume_admin.current())


@app.post("/api/resume/upload")
def api_resume_upload():
    """上传简历 PDF/DOCX/TXT：只解析预览，不覆盖底座。"""
    if "file" not in request.files:
        raise ValidationError("没有收到文件（表单字段名应为 file）")
    f = request.files["file"]
    raw = f.read(resume_admin.MAX_UPLOAD_BYTES + 1)
    filename = f.filename or "resume"
    result = resume_admin.preview(raw, filename)
    result["filename"] = filename
    result["archived"] = resume_admin.archive(raw, filename)
    return jsonify(result)


@app.post("/api/resume/apply")
def api_resume_apply():
    """确认预览结果，写入 resume_base.json（覆盖前备份）。"""
    data = _json_body()
    if "resume" not in data:
        raise ValidationError("缺少 resume 字段（应为 /api/resume/upload 的 preview.data）")
    return jsonify(resume_admin.apply(data["resume"]))


# ---------------------------------------------------------------- 匹配 / 改写 / 学习

@app.post("/api/match")
def api_match():
    data = _json_body()
    job = _find_job(str(data.get("job_id") or "").strip(), str(data.get("company") or "").strip())
    if not job:
        return jsonify({"error": "未找到岗位，请给出 job_id 或公司名"}), 404
    from tailor import match_only
    m = match_only(job)
    level = "高匹配，建议优先投" if m.ratio >= 75 else (
        "中等匹配，可投，补一下缺口更好" if m.ratio >= 50 else "低匹配，谨慎投")
    return jsonify({"job": _decorate(job), "match_ratio": m.ratio,
                    "hit": m.hit, "missing": m.missing, "required": m.required,
                    "level": level, "report": jt.match_resume(job["id"])})


@app.post("/api/tailor")
def tailor_api():
    data = _json_body()
    job = _find_job(str(data.get("job_id") or "").strip(), str(data.get("company") or "").strip())
    if not job:
        return jsonify({"error": "未找到岗位，请给出 job_id 或公司名"}), 404
    try:
        from tailor import tailor
        result = tailor(job)
        return jsonify({"report": result.report(), "html_path": result.html_path,
                        "match_ratio": result.match_ratio, "hit": result.hit,
                        "missing": result.missing, "changes": result.changes,
                        "company": result.company, "title": result.title})
    except Exception as exc:
        return jsonify({"error": f"改写失败：{exc}"}), 500


@app.get("/api/tailor-file")
def tailor_file():
    raw = (request.args.get("path") or "").strip()
    root = TAILORED_DIR.resolve()
    try:
        p = Path(raw).resolve()
    except Exception:
        abort(400)
    if root not in p.parents or p.suffix.lower() != ".html" or not p.is_file():
        abort(404)
    return Response(p.read_text(encoding="utf-8"), mimetype="text/html; charset=utf-8")


@app.post("/api/learn")
def learn_api():
    data = _json_body()
    job = _find_job(str(data.get("job_id") or "").strip(), str(data.get("company") or "").strip())
    if not job:
        return jsonify({"error": "未找到岗位，请给出 job_id 或公司名"}), 404
    try:
        weeks = max(1, min(int(data.get("weeks") or 4), 12))
    except (TypeError, ValueError):
        raise ValidationError("weeks 必须是 1-12 的整数")
    try:
        from learning import build_plan
        plan = build_plan(job, weeks=weeks)
        return jsonify({"report": plan.report(), "match_ratio": plan.match_ratio,
                        "total_hours": plan.total_hours, "gaps": plan.gaps,
                        "already_strong": plan.already_strong, "phases": plan.phases,
                        "company": plan.company, "title": plan.title})
    except Exception as exc:
        return jsonify({"error": f"生成失败：{exc}"}), 500


# ---------------------------------------------------------------- 投递管理

@app.get("/api/state")
def api_state():
    from tailor import score_job
    state = jt.load_state()
    skills = _base_cache()["skills"]
    jobs = []
    for j in jt.load_jobs():
        if j["id"] not in state:
            continue
        d = dict(j)
        m = score_job(j, skills)
        d.update({"status": state[j["id"]].get("status", "未投"),
                  "note": state[j["id"]].get("note", ""),
                  "days_left": _days_left(j.get("deadline", "")), "match_ratio": m.ratio})
        jobs.append(d)
    return jsonify({"jobs": jobs, "statuses": ["未投", "已投", "面试中", "已offer", "已拒", "放弃"]})


@app.post("/api/state")
def api_state_update():
    data = _json_body()
    jid = str(data.get("job_id") or "").strip()
    status = str(data.get("status") or "已投").strip()
    note = str(data.get("note") or "").strip()[:200]
    if not jid:
        raise ValidationError("job_id 必填")
    allowed = {"未投", "已投", "面试中", "已offer", "已拒", "放弃"}
    if status not in allowed:
        raise ValidationError("status 不在允许范围内")
    result = jt.mark_applied(jid, status, note)
    if result.startswith("__NO_HIT__"):
        return jsonify({"error": result.replace("__NO_HIT__ ", "")}), 404
    return jsonify({"message": result})


# ---------------------------------------------------------------- Agent 对话

@app.post("/api/chat")
def chat():
    data = _json_body()
    q = str(data.get("question") or "").strip()
    if not q:
        raise ValidationError("question 不能为空")
    if len(q) > 300:
        raise ValidationError("question 不能超过 300 字符")
    return jsonify(agent.run(q).to_dict())


if __name__ == "__main__":
    import os
    _src = resume_admin.ensure_base()
    if _src == "example":
        print("[init] 未找到 data/resume_base.json，已用脱敏模板初始化。"
              "请在网页「我的简历」上传自己的简历以替换。")
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5001")), debug=False)
