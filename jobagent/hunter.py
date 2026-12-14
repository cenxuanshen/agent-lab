"""JobHunter Agent：复用 StudyAgent 的 Agent Loop + LLM 客户端，换成求职领域工具。

这是「同一引擎 + 不同 Skills」的示例：
- agent.Agent 提供 ReAct 循环、trace、短期记忆
- llm.MockLLM 提供离线决策，这里注入求职路由与汇总器
- tools.py 提供岗位检索/匹配/投递记录/打招呼素材四个技能
"""
from __future__ import annotations

import sys
from pathlib import Path

import importlib.util

ROOT = Path(__file__).resolve().parent
STUDY = ROOT.parent / "studyagent"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 两个项目有同名模块（tools/config/llm）。加载引擎时临时把 studyagent 置顶，
# 让 agent.py 内部的 from tools/config/llm import 解析到 studyagent 的正确文件；
# 加载后 sys.modules 已缓存这些模块，恢复路径不会影响 jobagent 自己的模块。
sys.path.insert(0, str(STUDY))
try:
    import config as _study_config
    import tools as _study_tools_pkg
    import llm as _study_llm
    import agent as _study_agent
finally:
    if str(STUDY) in sys.path:
        sys.path.remove(str(STUDY))

Agent, AgentResult = _study_agent.Agent, _study_agent.AgentResult
MockLLM, OpenAILLM = _study_llm.MockLLM, _study_llm.OpenAILLM
Tool, ToolRegistry = _study_tools_pkg.Tool, _study_tools_pkg.ToolRegistry

from job_config import USE_MOCK_LLM

# 本目录的 tools.py 用独立模块名加载，彻底避开 studyagent 的 tools 包
_spec = importlib.util.spec_from_file_location("job_tools", ROOT / "tools.py")
jt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jt)

SYSTEM_PROMPT = """你是一个求职 Agent，帮助用户找实习、评估岗位、管理投递进度。可用工具：
- search_jobs(query, city, tier): 在岗位库检索岗位；问「有哪些岗位/能投什么」时必须调用。
- match_resume(job_id, company): 计算岗位与简历的匹配度，输出命中/缺失技能。
- mark_applied(job_id, status, note): 更新投递状态（已投/面试中/offer/拒绝/放弃）。
- list_applied(status): 查看投递记录。
- make_greeting(job_id, company): 生成打招呼文案所需的匹配素材。
- tailor_resume(job_id, company): 针对岗位改写简历（重排真实经历、生成定制 HTML），不编造技能。
- learning_plan(job_id, company, weeks): 根据岗位缺口生成学习路径（资源/动手任务/达标标准）。

规则：
1. 用户问岗位、匹配、投递记录、打招呼、改简历、学什么/怎么准备/学习建议时，先调用对应工具。
2. 匹配度与技能缺口必须引用 match_resume 的真实输出，不要自己估算。
3. 不要编造岗位、薪资、截止日期或用户没有的经历。
4. 用户说「投了 X」「已投 X」时，用 mark_applied 记录；说「我投过什么」时用 list_applied。
"""

# 路由表：(工具名, 触发关键词)。顺序即优先级。
JOB_ROUTES = [
    ("mark_applied", ("已投", "投了", "投递了", "标记", "记一下已投")),
    ("list_applied", ("投过什么", "投过哪些", "投递记录", "投了哪些", "记录", "进度", "状态")),
    ("tailor_resume", ("改简历", "改一份", "针对性修改", "定制简历", "重写简历", "按岗位改", "生成简历")),
    ("learning_plan", ("学习", "学什么", "怎么准备", "学习建议", "学习计划", "补缺口", "怎么补", "路线",
                       "补什么", "缺什么", "要补", "技能缺口", "还差", "需要学")),
    ("match_resume", ("匹配", "匹配度", "适配", "合不合适", "适不适合", "能不能投", "打分", "差距", "缺口")),
    ("make_greeting", ("打招呼", "求职信", "文案", "开场白", "怎么跟")),
    ("search_jobs", ("岗位", "有哪些", "能投", "找", "检索", "S级", "A级", "B级", "推荐", "截止")),
]


def _parse_args(query: str, name: str) -> dict:
    """从中文问题里抽取工具参数（规则版，真实 LLM 由模型自行抽取）。"""
    jobs = jt.load_jobs()
    if name in ("match_resume", "make_greeting", "tailor_resume"):
        for j in jobs:
            if j["id"].lower() in query.lower() or j["company"] in query:
                return {"job_id": j["id"]}
        # 尝试取公司名关键词
        for j in jobs:
            if any(part in query for part in j["company"].split() if len(part) >= 2):
                return {"company": j["company"]}
        return {}
    if name == "mark_applied":
        for j in jobs:
            if j["id"].lower() in query.lower() or j["company"] in query:
                status = "面试中" if "面试" in query else "已投"
                return {"job_id": j["id"], "status": status}
        return {}
    if name == "learning_plan":
        a = _parse_args(query, "match_resume")  # 复用岗位定位逻辑
        m = __import__("re").search(r"(\d+)\s*周", query)
        if m:
            a["weeks"] = min(12, max(1, int(m.group(1))))
        return a
    if name == "search_jobs":
        args = {}
        # 城市从岗位库动态收集，避免硬编码列表漏掉新导入的城市
        cities = sorted({j.get("city", "") for j in jobs if j.get("city")}, key=len, reverse=True)
        for city in cities:
            if city in query:
                args["city"] = city
                break
        for tier in ("S", "A", "B"):
            import re as _re
            if _re.search(rf"\b{tier}\s*级", query, _re.I) or f"{tier}级" in query:
                args["tier"] = tier
                break
        # 抽一个技能/方向关键词，让检索更聚焦（「北京的 Agent 实习」→ query=Agent）
        for kw in ("Agent", "RAG", "大模型", "LLM", "算法", "后端", "Java", "Python", "数据"):
            if kw.lower() in query.lower():
                args["query"] = kw
                break
        args["limit"] = 8
        return args
    return {}


def _job_parser(query: str, routes: list[tuple]) -> tuple[str, dict] | None:
    """求职路由解析器：按关键词选工具，再按工具抽取参数。

    优先级修正：问题里没有指向具体公司或岗位 id 时（例如「帮我找北京的 Agent 实习，
    看下匹配度」），即使出现「匹配」等词，也应先做岗位检索，
    而不是硬走 match_resume 再回一句「未找到岗位」。
    """
    jobs = jt.load_jobs()
    has_target = any(
        j["id"].lower() in query.lower() or j["company"] in query for j in jobs
    )
    if not has_target:
        for name, kws in routes:
            if name == "search_jobs" and any(k in query for k in kws):
                return ("search_jobs", _parse_args(query, "search_jobs"))
    for name, kws in routes:
        if any(k in query for k in kws):
            return (name, _parse_args(query, name))
    return None


def _synthesize(query: str, result: str) -> str:
    if result.startswith("__NO_HIT__"):
        return result.replace("__NO_HIT__ ", "") + "\n可以换个说法，或用 search_jobs 看看岗位库里有什么。"
    return result + "\n\n（以上来自岗位库与简历事实，截止日期请投递前到官方页面再次核实。）"


def _fallback(query: str) -> str:
    """没命中任何工具时的引导话术（求职领域版，避免落到通用引擎兜底文案）。"""
    return ("这个问题我暂时没对上合适的工具。可以这样问我：\n"
            "· 「北京有哪些 Agent 岗位」——按城市/方向检索\n"
            "· 「萌想科技我匹配多少」——看命中与缺口\n"
            "· 「熵链科技要补什么」——按缺口出学习计划\n"
            "· 「按奥迪改一份简历」——只重排真实经历，不新增技能")


def build_tools() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(Tool(
        name="search_jobs",
        description="检索岗位库；问有哪些岗位/能投什么/推荐岗位时调用。支持 query、city、tier 过滤。",
        parameters={"type": "object", "properties": {
            "query": {"type": "string", "description": "公司/岗位/技能关键词"},
            "city": {"type": "string", "description": "城市过滤"},
            "tier": {"type": "string", "description": "S/A/B 级别过滤"},
            "limit": {"type": "integer", "description": "返回数量", "default": 5},
        }},
        func=jt.search_jobs,
    ))
    reg.register(Tool(
        name="match_resume",
        description="计算某岗位与简历的匹配度，输出命中/缺失技能。需 job_id 或 company。",
        parameters={"type": "object", "properties": {
            "job_id": {"type": "string", "description": "岗位 id，如 j2"},
            "company": {"type": "string", "description": "公司名"},
        }},
        func=jt.match_resume,
    ))
    reg.register(Tool(
        name="learning_plan",
        description="根据目标岗位的技能缺口生成学习路径：为什么学、权威资源、动手任务、达标标准、预计时长。",
        parameters={"type": "object", "properties": {
            "job_id": {"type": "string", "description": "岗位 id"},
            "company": {"type": "string", "description": "公司名"},
            "weeks": {"type": "integer", "description": "计划周数，1-12", "default": 4},
        }},
        func=jt.learning_plan,
    ))
    reg.register(Tool(
        name="tailor_resume",
        description="针对目标岗位改写简历：按岗位关键词重排真实经历、生成定制 HTML。绝不编造技能。需 job_id 或 company。",
        parameters={"type": "object", "properties": {
            "job_id": {"type": "string", "description": "岗位 id"},
            "company": {"type": "string", "description": "公司名"},
        }},
        func=jt.tailor_resume,
    ))
    reg.register(Tool(
        name="mark_applied",
        description="更新投递状态：已投/面试中/offer/拒绝/放弃。需 job_id。",
        parameters={"type": "object", "properties": {
            "job_id": {"type": "string", "description": "岗位 id"},
            "status": {"type": "string", "description": "状态"},
            "note": {"type": "string", "description": "备注"},
        }, "required": ["job_id"]},
        func=jt.mark_applied,
    ))
    reg.register(Tool(
        name="list_applied",
        description="查看投递记录与进度，可按 status 过滤。",
        parameters={"type": "object", "properties": {
            "status": {"type": "string", "description": "状态过滤"},
        }},
        func=jt.list_applied,
    ))
    reg.register(Tool(
        name="make_greeting",
        description="生成打招呼文案的匹配素材（岗位关注点+你的匹配技能+可引用项目）。",
        parameters={"type": "object", "properties": {
            "job_id": {"type": "string", "description": "岗位 id"},
            "company": {"type": "string", "description": "公司名"},
        }},
        func=jt.make_greeting,
    ))
    return reg


def make_agent() -> Agent:
    if USE_MOCK_LLM:
        llm = MockLLM(model="job-hunter-mock", routes=JOB_ROUTES,
                      synthesizer=_synthesize, parser=_job_parser, fallback=_fallback)
    else:
        llm = OpenAILLM()
    return Agent(llm=llm, registry=build_tools(), system_prompt=SYSTEM_PROMPT)
