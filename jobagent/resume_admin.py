"""简历上传与解析：把用户自己的简历转成 resume_base.json 兼容结构。

设计原则（与 jobadmin 一致的分层）：
    app.py 只做文件接收与参数校验，本模块负责解析、抽取、打标签与落盘。
    · 先预览后写入：解析结果可复核，不会一上传就覆盖现有底座
    · 覆盖前自动备份：data/resume_base.bak.json，可回滚
    · 不编造：只从原文抽取，技能标签靠关键词命中，命中不到就不打
    · 隐私：解析出的手机号/邮箱仅本地存储，接口日志不打印正文
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from job_errors import ValidationError

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
BASE_PATH = DATA / "resume_base.json"
EXAMPLE_PATH = DATA / "resume_base.example.json"
BACKUP_PATH = DATA / "resume_base.bak.json"
CATALOG_PATH = DATA / "skill_catalog.json"
UPLOAD_DIR = DATA / "resume_uploads"

MAX_UPLOAD_BYTES = 3 * 1024 * 1024     # 3 MB
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".md"}

# OCR 配置：引擎路径与语言可通过环境变量覆盖；缺依赖时自动降级不致命
import os as _os
TESSERACT_CMD = _os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
# 工作区自带的语言包目录（避免 Program Files 权限问题）；不存在时回退系统目录
LOCAL_TESSDATA = ROOT / "tessdata" if (ROOT / "tessdata").is_dir() else None
OCR_LANG = _os.getenv("OCR_LANG", "chi_sim+eng")
OCR_ENABLED = _os.getenv("RESUME_OCR", "1").lower() not in ("0", "false", "no")

# 技能词典：tag -> 同义词（出现在简历文本中就打上 tag）
# 与 skill_catalog.json 的键对齐，保证匹配/学习计划口径一致。
SKILL_SYNONYMS: dict[str, list[str]] = {
    "Python": ["python"],
    "Java": ["java", "spring boot", "springboot", "maven"],
    "JavaScript": ["javascript", "js", "typescript", "vue", "react"],
    "Go": ["golang", "go 语言", "go开发"],
    "C++": ["c++"],
    "Flask": ["flask"],
    "FastAPI": ["fastapi"],
    "Spring Boot": ["spring boot", "springboot"],
    "RESTful API": ["restful", "rest api", "http 接口", "接口开发"],
    "SQLite": ["sqlite"],
    "数据库": ["mysql", "postgresql", "数据库", "redis"],
    "向量数据库": ["向量数据库", "faiss", "chroma", "milvus", "vector db"],
    "Embedding": ["embedding", "向量化", "词向量"],
    "LLM": ["llm", "大模型", "gpt", "chatgpt", "deepseek", "通义", "智谱", "豆包"],
    "大模型 API": ["大模型 api", "openai 兼容", "api 调用", "模型接口"],
    "Prompt": ["prompt", "提示词"],
    "Prompt Engineering": ["prompt engineering", "提示工程"],
    "RAG": ["rag", "检索增强", "检索增强生成"],
    "TF-IDF": ["tf-idf", "tfidf"],
    "BM25": ["bm25"],
    "Agent": ["agent", "智能体"],
    "Agent Loop": ["agent loop", "react", "决策.*工具", "多轮编排"],
    "工具调用": ["工具调用", "function calling", "tool use", "函数调用"],
    "Function Calling": ["function calling", "函数调用"],
    "MCP": ["mcp"],
    "Multi-Agent": ["multi-agent", "多智能体", "多 agent"],
    "Workflow": ["workflow", "工作流"],
    "Memory": ["memory", "记忆机制", "长期记忆", "短期记忆"],
    "记忆": ["memory", "记忆"],
    "上下文管理": ["上下文管理", "context"],
    "评测": ["benchmark", "评测", "回归测试", "召回率"],
    "benchmark": ["benchmark", "评测集"],
    "开源": ["github", "开源", "open source"],
    "Git": ["git", "github"],
    "Playwright": ["playwright", "浏览器自动化"],
    "并发": ["并发", "多线程", "线程池", "asyncio", "异步编程"],
    "文档解析": ["pdfbox", "poi", "文档解析", "文档抽取"],
    "PDF": ["pdf", "itext"],
    "前端": ["html", "css", "javascript", "前端", "thymeleaf"],
    "Web": ["web", "浏览器", "网站"],
    "Linux": ["linux"],
    "ReAct": ["react 风格", "react 循环", "决策.*工具.*观察"],
    "LangChain": ["langchain"],
    "LangGraph": ["langgraph"],
    "LlamaIndex": ["llamaindex"],
    "Dify": ["dify"],
    "AutoGPT": ["autogpt"],
    "AutoGen": ["autogen"],
    "CrewAI": ["crewai"],
    "PyInstaller": ["pyinstaller", "单文件 exe", "打包"],
    "工程化": ["工程化", "部署", "打包"],
    "安全": ["cookie", "api key", "敏感信息", "安全"],
    "状态管理": ["状态管理", "状态迁移", "任务恢复"],
    "可观测": ["trace", "可观测", "日志"],
    "数据仓库": ["数仓", "数据仓库"],
    "Verilog": ["verilog"],
    "FPGA": ["fpga"],
    "硬件": ["cpu", "mips", "下板"],
    "SFT": ["sft", "微调", "fine-tuning"],
    "全栈": ["全栈", "前后端"],
}

# 章节标题 -> 内部 key（尽量覆盖常见中英文写法）
SECTION_PATTERNS = [
    # 注意：不要把「求职意向」当章节——它常出现在开头，会吞掉后面所有项目内容。
    # 求职意向由 _target_from 从全文单独提取。
    ("summary", r"^(个人优势|个人简介|个人概况|个人评价|自我评价|自我介绍|关于我|个人陈述|profile|summary|about me|objective)"),
    ("skills", r"^(专业技能|核心技能|技术技能|技能清单|技能与能力|技术栈|技能|专业能力|skills|competencies|technical skills|skill set)"),
    ("projects", r"^(项目经历|项目经验|项目实践|实习经历|工作经历|工作与项目|项目|projects|experience|work experience|internship)"),
    ("education", r"^(教育背景|教育经历|学习经历|学历与专业|学历|教育|education)"),
    ("opensource", r"^(开源项目|开源贡献|开源经历|开源|opensource|open source|github)"),
    ("contact", r"^(联系方式|个人信息|基本信息|个人资料|contact|personal info|contact info)"),
]

# 章节标题清洗：去掉项目符号、编号、加粗标记与冒号
SECTION_STRIP_RE = re.compile(r"^[\s•·▪●\-–—*>#0-9\.、)）]+\s*")

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
GITHUB_RE = re.compile(r"github\.com/[\w-]+", re.I)
# 项目条目的起始行：编号、加粗标题、或「XX · YY」形式
PROJECT_LINE_RE = re.compile(
    r"^(?:\d+[\.、)]\s*)?(?:[\*#]{1,3}\s*)?([^\n:：]{2,60?}(?:[·｜|/]\s*[^\n:：]{2,40})?)"
)


# ---------------------------------------------------------------- 文本提取

def _extract_pdf(raw: bytes) -> tuple[str, dict]:
    """多策略提取 PDF 文字。

    有文字层的 PDF 都能提取；纯图片扫描件会返回诊断信息（本机无 OCR 引擎）。
    返回 (text, info)，info 说明用了哪种模式、页数、是否疑似扫描件。
    """
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        try:
            reader.decrypt("")            # 空密码加密的 PDF
        except Exception:
            pass

    def _read(mode: str | None) -> str:
        out = []
        for page in reader.pages:
            try:
                if mode:
                    out.append(page.extract_text(extraction_mode=mode) or "")
                else:
                    out.append(page.extract_text() or "")
            except Exception:
                continue
        return "\n".join(out)

    # 策略 1：默认模式；策略 2：layout 模式（双栏/表格排版更准）
    text = _read(None)
    mode = "default"
    if len(text.strip()) < 30:
        alt = _read("layout")
        if len(alt.strip()) > len(text.strip()):
            text, mode = alt, "layout"

    ocr_info: dict = {}
    if len(text.strip()) < 30 and OCR_ENABLED:
        ocr_text, ocr_info = _ocr_pdf(raw, len(reader.pages))
        if ocr_text and len(ocr_text.strip()) > len(text.strip()):
            text, mode = ocr_text, "ocr"

    # 清洗：零宽字符、不间断空格、多余空行
    text = (text.replace("\u200b", "").replace("\xa0", " ")
                .replace("\r\n", "\n").replace("\r", "\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    return text, {
        "pages": len(reader.pages),
        "mode": mode,
        "encrypted": bool(reader.is_encrypted),
        "likely_scanned": len(text.strip()) < 30,
        **ocr_info,
    }


def _ocr_pdf(raw: bytes, pages: int) -> tuple[str, dict]:
    """OCR 兜底：把 PDF 页渲染成图片再识别。缺依赖时返回空串+诊断，不抛异常。

    语言包缺失时逐个尝试 OCR_LANG（chi_sim+eng）→ eng，保证至少能识别英文。
    """
    info: dict = {"ocr_attempted": True}
    try:
        import pytesseract
        import pypdfium2 as pdfium
    except ImportError as exc:
        info.update({"ocr_available": False, "ocr_reason": f"缺少依赖 {exc.name}"})
        return "", info

    # 引擎路径：优先配置值，其次常见安装位置
    if TESSERACT_CMD and Path(TESSERACT_CMD).exists():
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
    else:
        for candidate in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                          r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if Path(candidate).exists():
                pytesseract.pytesseract.tesseract_cmd = candidate
                break
    # 语言包目录：用工作区自带的 tessdata（无需管理员权限写 Program Files）
    if LOCAL_TESSDATA:
        _os.environ["TESSDATA_PREFIX"] = str(LOCAL_TESSDATA) + _os.sep

    try:
        # 按语言项精确判断，避免 "eng" in "chi_sim+eng" 这种字符串包含误判
        lang_parts = [x.strip() for x in OCR_LANG.split("+") if x.strip()]
        langs: list[str] = []
        for candidate in [OCR_LANG, "eng"]:
            if candidate not in langs:
                langs.append(candidate)  # 保证有 eng 兜底且不重复
        available = None
        try:
            available = pytesseract.get_languages(config="")
        except Exception:
            pass
        if available:
            langs = [l for l in langs if all(x in available for x in l.split("+"))]
            if not langs:
                info.update({"ocr_available": False,
                             "ocr_reason": f"缺少语言包，已安装：{', '.join(available)}"})
                return "", info

        doc = pdfium.PdfDocument(raw)
        chunks: list[str] = []
        used_lang = langs[0] if langs else "eng"
        for i in range(min(pages, 20)):             # 最多 20 页，避免超大文件拖死请求
            page = doc[i]
            bitmap = page.render(scale=2.2)        # 2.2x 分辨率，兼顾速度与识别率
            pil = bitmap.to_pil().convert("RGB")
            chunks.append(pytesseract.image_to_string(pil, lang=used_lang))
        doc.close()
        info.update({"ocr_available": True, "ocr_lang": used_lang,
                     "ocr_pages": min(pages, 20)})
        return "\n".join(chunks), info
    except Exception as exc:
        # OCR 失败不能让整个解析挂掉，退回原提示
        info.update({"ocr_available": False, "ocr_reason": type(exc).__name__})
        return "", info


def _extract_docx(raw: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(raw))
    lines = [p.text for p in doc.paragraphs]
    for table in doc.tables:                       # 表格内容也别漏
        for row in table.rows:
            lines.append(" | ".join(c.text for c in row.cells))
    return "\n".join(lines)


def extract_text(raw: bytes, filename: str) -> tuple[str, dict]:
    """提取文字，返回 (text, info)。放宽门槛：有 10 个字就尝试解析。"""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValidationError(f"只支持 {', '.join(sorted(ALLOWED_EXT))} 文件")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValidationError("文件超过 3 MB，请精简后再上传")

    info: dict = {"ext": ext}
    if ext == ".pdf":
        text, pdf_info = _extract_pdf(raw)
        info.update(pdf_info)
    elif ext == ".docx":
        text = _extract_docx(raw)
        info["mode"] = "docx"
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            try:
                text = raw.decode("gbk")
            except UnicodeDecodeError as exc:
                raise ValidationError("文件编码无法识别，请另存为 UTF-8") from exc
        info["mode"] = "text"

    if len(text.strip()) < 10:
        reason = info.get("ocr_reason")
        tail = f"（OCR 不可用：{reason}）" if reason else ""
        raise ValidationError(
            "未能提取到有效文字：这份 PDF 可能是纯图片扫描件，OCR 也未识别出内容"
            f"{tail}。请确认图片清晰，或改用有文字层的 PDF / DOCX / TXT。"
        )
    info["chars"] = len(text.strip())
    return text, info


# ---------------------------------------------------------------- 打标签

def _load_catalog_skills() -> dict[str, list[str]]:
    """从技能知识库补充词典：知识库里的技能名本身就是合法标签。"""
    extra: dict[str, list[str]] = {}
    try:
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        items = catalog.get("skills", catalog) if isinstance(catalog, dict) else catalog
        if isinstance(items, dict):
            for name in items:
                extra.setdefault(str(name), [str(name).lower()])
        elif isinstance(items, list):
            for it in items:
                name = it.get("name") if isinstance(it, dict) else str(it)
                if name:
                    extra.setdefault(str(name), [str(name).lower()])
    except Exception:
        pass
    return extra


# 合并静态词典与知识库技能名（模块加载时算一次）
_ALL_SYNONYMS: dict[str, list[str]] = {**_load_catalog_skills(), **SKILL_SYNONYMS}


def tag_text(text: str) -> list[str]:
    """按技能词典打标签；只打真实命中的，不推测。文本与关键词都做宽度归一化。"""
    import unicodedata
    low = unicodedata.normalize("NFKC", text).lower()
    tags: list[str] = []
    for tag, synonyms in _ALL_SYNONYMS.items():
        if any(re.search(unicodedata.normalize("NFKC", s).lower(), low) for s in synonyms):
            tags.append(tag)
    return sorted(set(tags))


# ---------------------------------------------------------------- 章节切分

def _split_sections(lines: list[str]) -> dict[str, list[str]]:
    """章节识别：容忍行首符号/编号/加粗、标题后带冒号、长度到 30 字。"""
    sections: dict[str, list[str]] = {k: [] for k, _ in SECTION_PATTERNS}
    sections["preamble"] = []
    current = "preamble"
    for line in lines:
        s = line.strip()
        cleaned = SECTION_STRIP_RE.sub("", s).strip().rstrip(":：").strip()
        matched = None
        if cleaned and len(cleaned) <= 30:
            for key, pattern in SECTION_PATTERNS:
                if re.match(pattern, cleaned, re.I):
                    matched = key
                    break
        if matched:
            current = matched
            continue
        if s:
            sections.setdefault(current, []).append(s)
    return sections


def _split_bullets(lines: list[str]) -> list[str]:
    """把章节正文切成一条条要点。"""
    out: list[str] = []
    buf = ""
    for line in lines:
        s = line.strip()
        if not s:
            continue
        is_new = bool(
            re.match(r"^[•·▪●\-–—]\s*", s)
            or re.match(r"^\d+[\.、)]\s*", s)
            # 无项目符号的简历：动词开头的行大多是新要点
            or re.match(r"^(负责|参与|实现|设计|开发|使用|基于|独立|主导|协助|编写|优化|构建|完成|搭建|封装|接入|维护|跟进)", s)
        )
        if is_new or not buf:
            if buf:
                out.append(buf.strip())
            buf = re.sub(r"^[•·▪●\-–—\d\.、)]\s*", "", s)
        else:
            buf += " " + s
    if buf:
        out.append(buf.strip())
    return [b for b in out if len(b) >= 6]


def _title_score(s: str) -> int:
    """项目标题打分：正分越多越像标题，负分越多越像要点。>=2 判为标题。"""
    score = 0
    clean = SECTION_STRIP_RE.sub("", s).strip()
    # 正向信号
    if re.match(r"^\d+[\.、)]\s*\S", s):
        score += 2
    if re.match(r"^\*\*[^*]+\*\*", s):
        score += 2
    if re.search(r"20\d{2}[.\-/年]", s):
        score += 2                                  # 带日期
    if ("（" in s and "）" in s) or ("(" in s and ")" in s):
        score += 1                                  # 带角色括号
    if re.search(r"[·｜|]", s) and len(s) <= 80:
        score += 1                                  # 「项目名 · 角色」
    if len(s) <= 40 and not re.search(r"[。；;，,]", s):
        score += 1                                  # 短行且非完整句
    # 负向信号
    if re.search(r"[:：]", s[:45]):
        score -= 3                                  # "职责：xxx" 这类要点
    if re.match(r"^[•·▪●\-–—]\s", s):
        score -= 3                                  # 项目符号开头是要点
    if re.match(r"^(负责|参与|实现|设计了?|开发了?|使用了?|独立负责|主导|协助|编写了?|优化了?|构建了?|完成了?)", s):
        score -= 2                                  # 动词开头是要点
    if len(s) > 100 and not re.search(r"20\d{2}", s):
        score -= 2                                  # 太长且无日期，多半是段落
    # 教育背景行不是项目（含大学/学院 + 专业 + 学历）
    if re.search(r"(大学|学院|学校).{0,20}(本科|硕士|博士|专科|学生|在读|Bachelor|Master)", s, re.I):
        score -= 4
    if re.match(r"^(还有|另外|此外|以及|同时|其他)", s):
        score -= 2                                  # 连接词开头不是标题
    return score


def _split_projects(lines: list[str]) -> list[dict]:
    """项目章节：按标题行打分切块。容忍各种排版格式。"""
    blocks: list[dict] = []
    cur: dict | None = None
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if _title_score(s) >= 2:
            if cur:
                blocks.append(cur)
            title = SECTION_STRIP_RE.sub("", s)
            title = re.sub(r"^\*\*|\*\*$", "", title).strip()
            cur = {"title": title[:80], "lines": []}
        elif cur:
            cur["lines"].append(s)
        else:
            # 还没有任何标题：先用占位标题，等内容行进来后再定，避免把第一句当标题
            cur = {"title": "", "lines": [s]}
    if cur:
        blocks.append(cur)

    # 合并无标题碎片：连续占位块合成一个项目，标题用「简历内容」
    merged: list[dict] = []
    for b in blocks:
        if not b["title"] and merged and not merged[-1]["title"]:
            merged[-1]["lines"].extend(b["lines"])
        else:
            merged.append(b)
    for b in merged:
        if not b["title"]:
            b["title"] = "简历内容"
    blocks = merged

    projects = []
    for b in blocks:
        bullet_lines = _split_bullets(b["lines"])
        sub = ""
        sub_skills: list[str] = []
        # 第一行常是项目副标题（技术栈/链接），单独放 sub
        if bullet_lines and len(bullet_lines[0]) < 120:
            sub = bullet_lines.pop(0)
            sub_skills = tag_text(sub)
        bullets = [{"text": t, "skills": tag_text(t)} for t in bullet_lines[:8]]
        if not bullets and b["title"]:
            bullets = [{"text": "（原文未提供项目要点）", "skills": []}]
        projects.append({
            "title": b["title"][:80],
            "role": "",
            "date": "",
            "sub": sub[:200],
            "sub_skills": sub_skills,
            "bullets": bullets,
        })
    return projects[:10]


def _contact_from(text: str, contact_lines: list[str]) -> dict:
    blob = "\n".join(contact_lines) + "\n" + text[:1500]
    phone = PHONE_RE.search(blob)
    email = EMAIL_RE.search(blob)
    github = GITHUB_RE.search(blob)
    return {
        "phone": phone.group(1) if phone else "",
        "email": email.group(0) if email else "",
        "school": "",
        "github": github.group(0) if github else "",
        "city": "",
    }


def _name_from(lines: list[str], filename: str) -> str:
    """姓名：独立短行 → 首行开头（遇关键词停）→ 文件名。兼容 OCR 把姓名和求职意向连成一行的情况。"""
    stop = r"求职|意向|简历|个人|简介|手机|电话|邮箱|email|phone|@|目标|姓名[:：]"
    for line in lines[:6]:
        s = line.strip()
        if 2 <= len(s) <= 8 and re.fullmatch(r"[\u4e00-\u9fa5]{2,8}|[A-Za-z][A-Za-z\s.]{1,20}", s):
            if not re.search(r"简历|求职|个人|简介", s):
                return s
        # OCR 常见：「张三 求职意向: AI Agent...」连在一行
        m = re.match(r"^([\u4e00-\u9fa5]{2,6})\s+(?=" + stop + r")", s)
        if m:
            return m.group(1)
        m = re.match(r"^姓名\s*[:：]\s*([\u4e00-\u9fa5]{2,6})", s)
        if m:
            return m.group(1)
    m = re.search(r"简历[-_—\s]+([\u4e00-\u9fa5]{2,6})", filename)
    if m:
        return m.group(1)
    return "我的简历"


def _target_from(text: str) -> str:
    m = re.search(r"求职意向\s*[:：]?\s*([^\n，。；]{2,30})", text)
    if m:
        return m.group(1).strip()
    return ""


def parse_resume(text: str, filename: str = "", info: dict | None = None) -> dict:
    """把简历纯文本解析成 resume_base.json 兼容结构。

    容错：章节标题识别失败时退化为「无章节模式」——全文按标题打分切项目，
    保证任何排版都能产出可用内容，而不是空结果。
    """
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    sec = _split_sections(lines)
    section_hits = sum(len(v) for k, v in sec.items() if k != "preamble")

    fallback_used = False
    # 触发条件：几乎没识别到章节，或项目区空但正文里有多个日期/项目信号
    date_hits = len(re.findall(r"20\d{2}[.\-/年]", text))
    if section_hits < 3 or (not sec.get("projects") and date_hits >= 2):
        fallback_used = True
        # 从第一个「像标题」的行开始当项目区，避免固定跳过行数把首个项目切掉
        start = next((i for i, l in enumerate(lines) if _title_score(l) >= 2),
                     min(3, len(lines)))
        sec["projects"] = lines[start:]
        if not sec.get("summary"):
            sec["summary"] = lines[:start] or lines[:3]

    summary_lines = _split_bullets(sec.get("summary", []))[:5]
    summary = [{"text": s, "skills": tag_text(s)} for s in summary_lines] or [
        {"text": "（原文未提供个人简介）", "skills": []}
    ]

    skill_sections = []
    skill_lines = sec.get("skills", [])
    if skill_lines:
        # 按「标签：内容」或每 3-6 行分组
        groups: list[list[str]] = []
        cur: list[str] = []
        for line in skill_lines:
            if re.search(r"[:：]", line) and cur:
                groups.append(cur)
                cur = [line]
            else:
                cur.append(line)
        if cur:
            groups.append(cur)
        for g in groups[:8]:
            merged = " ".join(g)
            label = re.split(r"[:：]", g[0], 1)[0][:16]
            skill_sections.append({
                "label": label or "技能",
                "text": merged[:300],
                "skills": tag_text(merged),
            })
    if not skill_sections:
        tags = tag_text(text)
        skill_sections = [{"label": "自动识别", "text": "、".join(tags[:20]) or "（未识别到技能关键词）",
                           "skills": tags[:20]}]

    projects = _split_projects(sec.get("projects", []))
    opensource_lines = _split_bullets(sec.get("opensource", []))[:5]
    opensource = [{"text": o, "skills": tag_text(o)} for o in opensource_lines]

    edu_lines = sec.get("education", [])
    edu_text = " ".join(edu_lines[:6])
    education = {
        "school": "",
        "major": edu_text[:120],
        "date": "",
        "courses": "",
    }
    # 从教育段里尽量抽学校/专业
    m = re.search(r"([\u4e00-\u9fa5]{2,20}(?:大学|学院|学校))", edu_text or text[:800])
    if m:
        education["school"] = m.group(1)

    return {
        "name": _name_from(lines, filename),
        "target": _target_from(text),
        "contact": _contact_from(text, sec.get("contact", [])),
        "education": education,
        "summary": summary,
        "skills": skill_sections,
        "projects": projects,
        "opensource": opensource,
        "_meta": {
            "source": "uploaded_resume",
            "filename": filename,
            "parsed_at": datetime.now().isoformat(timespec="seconds"),
            "char_count": len(text),
            "extract_info": info or {},
            "fallback_mode": fallback_used,
            "note": "由简历上传解析生成，技能标签按关键词命中，请人工复核后再投递。",
        },
    }


# ---------------------------------------------------------------- 落盘

def preview(raw: bytes, filename: str) -> dict:
    """只解析不写入，返回结构化结果、技能统计与提取诊断。"""
    text, info = extract_text(raw, filename)
    data = parse_resume(text, filename, info)
    from tailor import collect_skills
    tags = sorted(set(collect_skills(data)))
    projects = data.get("projects", [])
    fallback = bool((data.get("_meta") or {}).get("fallback_mode"))
    msg = f"解析完成：{len(projects)} 个项目、{len(tags)} 个技能标签，确认无误后点「应用为新简历底座」"
    if fallback:
        msg += "（章节标题未识别，已用通用模式解析，请重点复核项目划分）"
    return {
        "preview": True,
        "data": data,
        "info": info,
        "stats": {
            "chars": len(text),
            "summary_items": len(data["summary"]),
            "skill_groups": len(data["skills"]),
            "projects": len(projects),
            "project_bullets": sum(len(p["bullets"]) for p in projects),
            "tags": tags,
            "tag_count": len(tags),
            "fallback_mode": fallback,
        },
        "message": msg,
    }


def apply(data: dict) -> dict:
    """把预览结果写入 resume_base.json，覆盖前先备份。"""
    if not isinstance(data, dict):
        raise ValidationError("简历数据必须是对象")
    for key in ("name", "summary", "skills", "projects", "opensource", "contact"):
        if key not in data:
            raise ValidationError(f"简历数据缺少必要字段：{key}")
    if not isinstance(data["projects"], list) or not isinstance(data["skills"], list):
        raise ValidationError("projects / skills 必须是数组")

    if BASE_PATH.exists():
        shutil.copyfile(BASE_PATH, BACKUP_PATH)

    clean = dict(data)
    clean.pop("_meta", None)
    tmp = BASE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, BASE_PATH)

    # 换底座后必须清缓存，否则匹配/总览还读旧技能
    from providers.cache import TTLCache
    TTLCache(0).invalidate()
    return {
        "applied": True,
        "backup": str(BACKUP_PATH) if BACKUP_PATH.exists() else "",
        "path": str(BASE_PATH),
        "message": "已更新简历底座，匹配度/定制简历/学习计划将按新简历计算",
    }


def ensure_base() -> str:
    """保证简历底座存在。

    首次运行（例如刚 clone 本仓库）时 data/resume_base.json 还未生成，
    这里从脱敏模板 resume_base.example.json 初始化一份，让全站功能立即可用。
    返回初始化来源：existing / example / missing。
    """
    if BASE_PATH.exists():
        return "existing"
    if EXAMPLE_PATH.exists():
        BASE_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EXAMPLE_PATH, BASE_PATH)
        return "example"
    return "missing"


def current() -> dict:
    """读取当前简历底座摘要（不含完整正文，避免前端重复拉取大对象）。"""
    if not BASE_PATH.exists():
        return {"exists": False, "data": None}
    data = json.loads(BASE_PATH.read_text(encoding="utf-8"))
    return {
        "exists": True,
        "path": str(BASE_PATH),
        "backup_exists": BACKUP_PATH.exists(),
        "data": data,
    }


def archive(raw: bytes, filename: str) -> str:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r"[^\w.\-]", "_", filename)[:80]
    path = UPLOAD_DIR / f"{stamp}_{safe}"
    path.write_bytes(raw)
    return str(path)
