"""岗位方向分类：按技能关键词自动归类，供岗位库筛选使用。

分类规则集中在这里，导入新岗位时也能自动套用，避免每条岗位手写。
一个岗位可属于多个方向（multi-label），前端按标签筛选。
"""
from __future__ import annotations

DIRECTIONS: dict[str, dict] = {
    "Agent 开发": {
        "desc": "智能体系统、工具调用、多智能体编排",
        "keywords": ["agent", "智能体", "mcp", "function calling", "工具调用", "langgraph", "autogen", "crewai", "workflow", "工作流"],
    },
    "AI 应用": {
        "desc": "大模型应用开发、RAG 知识库、Prompt 工程",
        "keywords": ["rag", "检索增强", "llm", "大模型", "prompt", "langchain", "llamaindex", "dify", "知识库"],
    },
    "后端开发": {
        "desc": "服务端、API、数据库与工程化（仅在 JD 以后端为主时标记）",
        # 去掉宽泛的 java/go，避免「Python/Java 任一」这类 JD 全被打上后端
        "keywords": ["后端开发", "后端工程师", "服务端开发", "spring boot 项目", "springboot 项目", "微服务", "数字金融", "全栈开发"],
    },
    "算法/模型": {
        "desc": "模型训练、微调、推理与后训练",
        # 去掉宽泛的「算法」「推理」「多模态」
        "keywords": ["大模型算法", "后训练", "fine-tuning", "微调", "sft", "reward modeling", "cuda", "triton", "post-training", "强化学习", "模型训练"],
    },
    "数据/其他": {
        "desc": "数据工程、金融科技、硬件等",
        "keywords": ["数仓", "数据仓库", "数字金融", "fpga", "verilog", "硬件", "嵌入式", "测试", "安全"],
    },
}


def classify(job: dict) -> list[str]:
    """给单个岗位打方向标签，按关键词命中；至少返回一个方向。"""
    blob = " ".join(
        [str(job.get("title", "")), str(job.get("company", "")), str(job.get("note", ""))]
        + [str(s) for s in job.get("skills", [])]
    ).lower()
    hits: list[str] = []
    for name, cfg in DIRECTIONS.items():
        if any(k in blob for k in cfg["keywords"]):
            hits.append(name)
    # 兜底：有 Agent/LLM 字样的一定算 AI 应用
    if not hits:
        hits.append("AI 应用")
    return hits


def catalog() -> list[dict]:
    return [{"name": k, "desc": v["desc"]} for k, v in DIRECTIONS.items()]


def backfill(path) -> dict:
    """给岗位库补 direction 字段（幂等，已有则不覆盖）。"""
    import json
    added = 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    for job in payload.get("jobs", []):
        if job.get("direction"):
            continue
        job["direction"] = classify(job)
        added += 1
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    import os
    os.replace(tmp, path)
    return {"updated": added, "total": len(payload.get("jobs", []))}
