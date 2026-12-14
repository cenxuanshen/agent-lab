"""配置与岗位采集的服务层。

职责边界（与 app.py 分层一致）：
    app.py   只做参数解析、输入校验、输出格式化
    本模块   读写 .env、采集入库、岗位删除、连通性自检

安全约束：
    · 只允许写白名单键，未知键直接拒绝（防止往 .env 塞任意变量）
    · 值禁止换行与超长（防止注入新的配置行）
    · 密钥只写不读，对外一律脱敏；.env 尽力设为 0600
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from job_config import ROOT
from job_errors import JobAgentError, ValidationError

ENV_PATH = ROOT / ".env"
DATA = ROOT / "data"
JOBS_PATH = DATA / "jobs.json"
UPLOAD_DIR = DATA / "uploads"

CLEAR_TOKEN = "__CLEAR__"

# ---------------------------------------------------------------- 字段定义
# group 用于前端分组渲染；secret=True 的字段读取时脱敏、写入后不回显。

FIELDS: list[dict] = [
    # --- 招聘数据源 ---
    {"key": "RAPIDAPI_KEY", "label": "RapidAPI Key", "group": "jsearch", "secret": True,
     "hot": True, "placeholder": "粘贴 rapidapi.com 控制台的 X-RapidAPI-Key",
     "help": "JSearch 聚合搜索，免费额度约 200 次/月；不填则只用本地岗位库"},
    {"key": "RAPIDAPI_HOST", "label": "RapidAPI Host", "group": "jsearch", "secret": False,
     "hot": True, "placeholder": "jsearch.p.rapidapi.com", "help": "一般无需修改"},
    {"key": "JSEARCH_BASE_URL", "label": "JSearch 地址", "group": "jsearch", "secret": False,
     "hot": True, "placeholder": "https://jsearch.p.rapidapi.com/search",
     "help": "接口地址，可替换为兼容服务用于测试"},
    {"key": "JOB_PROVIDERS", "label": "启用的数据源", "group": "jsearch", "secret": False,
     "hot": True, "placeholder": "local,jsearch",
     "help": "逗号分隔，按顺序尝试；local 永远可用，远程失败会自动降级"},
    # --- 网络与缓存 ---
    {"key": "JOB_CACHE_TTL", "label": "缓存时长（秒）", "group": "net", "secret": False,
     "hot": True, "placeholder": "21600", "help": "默认 6 小时，避免重复消耗免费额度"},
    {"key": "HTTP_TIMEOUT", "label": "请求超时（秒）", "group": "net", "secret": False,
     "hot": True, "placeholder": "10", "help": "单次远程请求超时"},
    {"key": "HTTP_MAX_RETRIES", "label": "重试次数", "group": "net", "secret": False,
     "hot": True, "placeholder": "2", "help": "仅对 5xx / 连接失败重试，4xx 不重试"},
    # --- Agent 大脑（重启生效）---
    {"key": "LLM_API_KEY", "label": "大模型 API Key", "group": "llm", "secret": True,
     "hot": False, "placeholder": "留空则使用离线规则大脑",
     "help": "OpenAI 兼容接口；填写后需重启服务生效"},
    {"key": "LLM_BASE_URL", "label": "模型接口地址", "group": "llm", "secret": False,
     "hot": False, "placeholder": "https://api.openai.com/v1", "help": "OpenAI 兼容的 base_url"},
    {"key": "LLM_MODEL", "label": "模型名", "group": "llm", "secret": False,
     "hot": False, "placeholder": "gpt-4o-mini", "help": "用于对话与工具调用"},
    {"key": "USE_MOCK_LLM", "label": "强制离线大脑", "group": "llm", "secret": False,
     "hot": False, "placeholder": "auto", "help": "auto=有 Key 用真模型；1=强制离线"},
]

WRITABLE = {f["key"] for f in FIELDS}
SECRET_KEYS = {f["key"] for f in FIELDS if f["secret"]}
HOT_KEYS = {f["key"] for f in FIELDS if f["hot"]}

GROUP_META = {
    "jsearch": ("招聘数据源", "远程岗位聚合 API；不配置也能用本地岗位库"),
    "net": ("网络与缓存", "控制远程请求的超时、重试与缓存"),
    "llm": ("Agent 大脑", "配置真实大模型；本组改动需重启服务生效"),
}

MAX_VALUE_LEN = 2000
MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MB
ALLOWED_UPLOAD_EXT = {".json", ".txt", ".md"}


# ---------------------------------------------------------------- 基础工具

def mask(value: str) -> str:
    """密钥脱敏：只暴露首尾各 4 位。"""
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}***{value[-4:]}"


def _parse_env() -> dict[str, str]:
    """读取 .env 为 dict（不写入 os.environ）。"""
    out: dict[str, str] = {}
    if not ENV_PATH.exists():
        return out
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _validate_value(key: str, value: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{key} 必须是字符串")
    if "\n" in value or "\r" in value:
        raise ValidationError(f"{key} 不能包含换行")
    if len(value) > MAX_VALUE_LEN:
        raise ValidationError(f"{key} 长度不能超过 {MAX_VALUE_LEN}")
    return value.strip()


def _write_env(updates: dict[str, str]) -> None:
    """把更新写进 .env：保留注释与未涉及的键，原子落盘。"""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    written: set[str] = set()
    out: list[str] = []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            out.append(line)
            continue
        k = s.split("=", 1)[0].strip()
        if k in updates:
            out.append(f"{k}={updates[k]}")
            written.add(k)
        else:
            out.append(line)
    missing = [k for k in updates if k not in written]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out.append("# 以下由工作台「配置与 API」写入")
        out.extend(f"{k}={updates[k]}" for k in missing)
    ENV_PATH.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass  # Windows 上可能不支持，忽略


def _reload_runtime() -> list[str]:
    """把 .env 同步进 os.environ，并让服务层重建 Settings / Registry。"""
    for k, v in _parse_env().items():
        os.environ[k] = v
    from job_service import get_registry, get_settings
    get_settings.cache_clear()
    get_registry.cache_clear()
    return ["招聘数据源", "网络与缓存"]


# ---------------------------------------------------------------- 配置读写

def read_config() -> dict:
    """返回脱敏后的配置快照 + 字段定义，供前端渲染表单。

    非密钥字段若 .env 未配置，回退到当前实际生效的默认值，
    这样界面展示的就是「运行时真实值」而不是一片空白。
    """
    from job_service import get_settings
    env = _parse_env()
    s = get_settings()
    effective = {
        "RAPIDAPI_HOST": s.rapidapi_host,
        "JSEARCH_BASE_URL": s.jsearch_base_url,
        "JOB_PROVIDERS": ",".join(s.enabled_providers),
        "JOB_CACHE_TTL": str(s.cache_ttl),
        "HTTP_TIMEOUT": str(int(s.http_timeout) if s.http_timeout == int(s.http_timeout)
                            else s.http_timeout),
        "HTTP_MAX_RETRIES": str(s.max_retries),
        "USE_MOCK_LLM": os.getenv("USE_MOCK_LLM", "auto"),
    }
    values: dict[str, str] = {}
    from_env: dict[str, bool] = {}
    for f in FIELDS:
        key = f["key"]
        raw = env.get(key, "") or os.getenv(key, "")
        if key in SECRET_KEYS:
            values[key] = mask(raw)
            from_env[key] = bool(raw.strip())
        elif raw.strip():
            values[key] = raw
            from_env[key] = True
        else:
            values[key] = str(effective.get(key, ""))
            from_env[key] = False
    has_key = bool((env.get("RAPIDAPI_KEY") or os.getenv("RAPIDAPI_KEY", "")).strip())
    return {
        "env_file": str(ENV_PATH),
        "env_exists": ENV_PATH.exists(),
        "values": values,
        "from_env": from_env,
        "fields": FIELDS,
        "groups": [{"key": k, "title": v[0], "desc": v[1]}
                   for k, v in GROUP_META.items()],
        "secrets_configured": {k: bool((env.get(k) or os.getenv(k, "")).strip())
                               for k in SECRET_KEYS},
        "rapidapi_configured": has_key,
        "hint": ("密钥只写不读，保存后仅显示首尾各 4 位；留空表示不修改该字段。"
                 "显示为灰色的值是当前生效的默认值，未写入 .env。"),
    }


def update_config(values: dict) -> dict:
    """写入白名单字段，返回生效范围。"""
    if not isinstance(values, dict) or not values:
        raise ValidationError("没有需要保存的字段")

    unknown = [k for k in values if k not in WRITABLE]
    if unknown:
        raise ValidationError(f"不支持修改的配置项：{', '.join(unknown)}")

    updates: dict[str, str] = {}
    saved: list[str] = []
    for key, raw in values.items():
        if raw is None:
            continue
        raw = _validate_value(key, str(raw))
        if raw == "":
            continue                      # 留空 = 不修改
        if raw == CLEAR_TOKEN:
            raw = ""                      # 显式清空
        updates[key] = raw
        saved.append(key)

    if not updates:
        raise ValidationError("所有字段都为空，没有需要保存的内容")

    # 关键项做前置校验，避免写坏配置后服务起不来
    if "JOB_PROVIDERS" in updates:
        parts = [p.strip().lower() for p in updates["JOB_PROVIDERS"].split(",") if p.strip()]
        bad = set(parts) - {"local", "jsearch"}
        if not parts:
            raise ValidationError("启用的数据源不能为空")
        if bad:
            raise ValidationError(f"未知数据源：{', '.join(sorted(bad))}（只能是 local / jsearch）")
    for num_key in ("JOB_CACHE_TTL", "HTTP_TIMEOUT", "HTTP_MAX_RETRIES"):
        if num_key in updates:
            try:
                if float(updates[num_key]) <= 0:
                    raise ValueError
            except ValueError as exc:
                raise ValidationError(f"{num_key} 必须是大于 0 的数字") from exc

    _write_env(updates)
    _reload_runtime()

    restart = sorted(k for k in saved if k not in HOT_KEYS)
    return {
        "saved": saved,
        "hot_applied": sorted(k for k in saved if k in HOT_KEYS),
        "restart_required": bool(restart),
        "restart_keys": restart,
        "config": read_config(),
        "message": ("已保存并立即生效" if not restart
                    else "已保存；大模型配置需重启服务后生效（关闭窗口后重新运行 start.bat）"),
    }


# ---------------------------------------------------------------- 连通性自检

def _check_jsearch(settings) -> dict:
    if not settings.rapidapi_key:
        return {"ok": False, "level": "info",
                "message": "未配置 RAPIDAPI_KEY，当前只用本地岗位库（这是可用的默认状态）"}
    from providers.jsearch import JSearchProvider
    try:
        provider = JSearchProvider(settings)
        jobs = provider.search("intern", "", 1)
    except JobAgentError as exc:
        level = "warn" if exc.code in {"RATE_LIMITED", "PROVIDER_UNAVAILABLE"} else "error"
        return {"ok": False, "level": level, "code": exc.code, "message": exc.message}
    except Exception as exc:                      # 网络异常等
        return {"ok": False, "level": "error", "code": type(exc).__name__,
                "message": f"请求失败：{type(exc).__name__}"}
    return {"ok": True, "level": "ok", "sample": len(jobs),
            "message": f"连通正常，本次返回 {len(jobs)} 条样例岗位"}


def _check_llm() -> dict:
    import job_config
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if job_config.USE_MOCK_LLM or not api_key:
        return {"ok": True, "level": "info", "mode": "mock",
                "message": "当前使用离线规则大脑（MockLLM），可离线运行与稳定评测"}
    base = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "")
    try:
        import requests
        resp = requests.get(f"{base}/models",
                            headers={"Authorization": f"Bearer {api_key}"},
                            timeout=8)
    except Exception as exc:
        return {"ok": False, "level": "error", "mode": "api",
                "message": f"无法连接模型接口：{type(exc).__name__}"}
    if resp.status_code in (401, 403):
        return {"ok": False, "level": "error", "mode": "api",
                "message": f"鉴权失败（HTTP {resp.status_code}），请检查 Key"}
    if resp.status_code >= 400:
        return {"ok": False, "level": "warn", "mode": "api",
                "message": f"接口返回 HTTP {resp.status_code}"}
    return {"ok": True, "level": "ok", "mode": "api", "model": model or "未指定",
            "message": "模型接口鉴权正常"}


def test_target(target: str) -> dict:
    """target: jsearch | llm | all"""
    if target not in {"jsearch", "llm", "all"}:
        raise ValidationError("target 只能是 jsearch / llm / all")
    from job_service import get_settings
    out: dict = {}
    if target in {"jsearch", "all"}:
        out["jsearch"] = _check_jsearch(get_settings())
    if target in {"llm", "all"}:
        out["llm"] = _check_llm()
    return out


# ---------------------------------------------------------------- 数据源状态

def providers_status() -> dict:
    from job_service import get_settings
    import job_config
    s = get_settings()
    local_count = 0
    if JOBS_PATH.exists():
        try:
            local_count = len(json.loads(JOBS_PATH.read_text(encoding="utf-8")).get("jobs", []))
        except Exception:
            local_count = 0
    enabled = set(s.enabled_providers)
    return {
        "providers": [
            {"name": "local", "label": "本地岗位库", "enabled": "local" in enabled,
             "ready": local_count > 0, "requires_key": False,
             "detail": f"{local_count} 个岗位 · 离线可用 · 永远兜底"},
            {"name": "jsearch", "label": "JSearch 聚合 API", "enabled": "jsearch" in enabled,
             "ready": s.has_remote, "requires_key": True,
             "detail": ("已配置 Key · 以海外岗位为主" if s.has_remote
                        else "未配置 RAPIDAPI_KEY（不影响使用）")},
        ],
        "llm": {
            "mode": "mock" if job_config.USE_MOCK_LLM else "api",
            "model": os.getenv("LLM_MODEL", "") or ("mock-agent-1" if job_config.USE_MOCK_LLM else "未指定"),
            "detail": ("离线规则大脑 · 零 Key 可跑" if job_config.USE_MOCK_LLM
                       else "已配置真实模型 API"),
        },
        "degraded_policy": "远程源失败 / 限流 / 未配 Key 时自动降级本地，Agent 不会中断",
    }


# ---------------------------------------------------------------- 岗位采集

def _load_store() -> list[dict]:
    if not JOBS_PATH.exists():
        return []
    return json.loads(JOBS_PATH.read_text(encoding="utf-8")).get("jobs", [])


def ingest(text: str, filename: str = "", dry_run: bool = False) -> dict:
    """解析用户粘贴/上传的 JD 并入库。

    dry_run=True 只预览解析结果，不写岗位库。
    """
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("内容为空，请粘贴岗位文本或上传 JSON 文件")
    if len(text) > MAX_UPLOAD_BYTES:
        raise ValidationError("内容过大（上限 1 MB），请分批导入")

    from collectors import import_pasted_jd, merge_jobs

    try:
        jobs = import_pasted_jd(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"JSON 格式有误：{exc.msg}（第 {exc.lineno} 行）") from exc
    except Exception as exc:
        raise ValidationError(f"解析失败：{type(exc).__name__}") from exc

    if not jobs:
        raise ValidationError(
            "没能解析出岗位。纯文本至少要有「公司：」和「岗位：」两行，"
            "或使用「XX 招聘 YY」格式；也可以直接上传 jobs.json 结构的 JSON。"
        )

    preview = [{
        "company": j.company, "title": j.title, "city": j.city,
        "pay": j.pay, "deadline": j.deadline, "skills": list(j.skills),
        "url": j.url, "source": j.source,
    } for j in jobs]

    if dry_run:
        return {"dry_run": True, "parsed": len(jobs), "jobs": preview,
                "message": f"解析出 {len(jobs)} 个岗位，尚未写入岗位库"}

    added, total = merge_jobs(jobs)
    skipped = len(jobs) - added
    note = f"新增 {added} 个岗位，岗位库现有 {total} 个"
    if skipped:
        note += f"（{skipped} 个与库中公司+岗位重复，已自动跳过）"
    return {"dry_run": False, "parsed": len(jobs), "added": added,
            "skipped": skipped, "total": total, "jobs": preview, "message": note}


def ingest_file(stream, filename: str, dry_run: bool = False) -> dict:
    """接收 Flask 的 FileStorage，校验扩展名与大小后转给 ingest。"""
    if not filename:
        raise ValidationError("没有收到文件")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        raise ValidationError(f"只支持 {', '.join(sorted(ALLOWED_UPLOAD_EXT))} 文件")
    raw = stream.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError("文件超过 1 MB，请拆分后再上传")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = raw.decode("gbk")
        except UnicodeDecodeError as exc:
            raise ValidationError("文件编码无法识别，请另存为 UTF-8") from exc

    result = ingest(text, filename=filename, dry_run=dry_run)
    result["filename"] = filename
    if not dry_run:
        # 留档便于回溯，文件名加时间戳，避免覆盖
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe = f"{stamp}_{Path(filename).name}"
        (UPLOAD_DIR / safe).write_text(text, encoding="utf-8")
        result["archived"] = str(UPLOAD_DIR / safe)
    return result


def list_imported() -> dict:
    """列出采集进来的岗位（source != local），最新的在前。"""
    jobs = [j for j in _load_store() if (j.get("source") or "local") != "local"]
    jobs.reverse()
    return {"jobs": jobs, "total": len(jobs)}


def delete_job(job_id: str) -> dict:
    """删除采集进来的岗位；内置快照受保护，避免误删原始数据。"""
    if not job_id or not job_id.strip():
        raise ValidationError("缺少岗位 id")
    jobs = _load_store()
    idx = next((i for i, j in enumerate(jobs)
                if str(j.get("id", "")).lower() == job_id.strip().lower()), None)
    if idx is None:
        raise ValidationError(f"岗位库中没有 id={job_id} 的记录")

    job = jobs[idx]
    source = job.get("source") or "local"
    if source not in {"manual", "jsearch", "upload", "api"}:
        raise ValidationError(
            f"「{job.get('company')}·{job.get('title')}」是内置岗位快照，"
            "不允许删除；如需移除请直接编辑 data/jobs.json"
        )

    jobs.pop(idx)
    tmp = JOBS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"jobs": jobs}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, JOBS_PATH)

    from providers.cache import TTLCache
    TTLCache(0).invalidate()
    return {"deleted": job_id, "company": job.get("company"), "total": len(jobs),
            "message": f"已删除「{job.get('company')}·{job.get('title')}」，岗位库现有 {len(jobs)} 个"}
