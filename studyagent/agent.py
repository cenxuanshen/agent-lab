"""Agent 核心：带工具调用的可观测 ReAct 循环。

一次 run 会记录完整 trace（每一步的决策/工具/参数/结果），
对应 Agent 岗JD里的「可观测、读 trace、分析失败步骤」。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from config import MAX_AGENT_STEPS, MEMORY_WINDOW
from llm import MockLLM, OpenAILLM
from tools import ToolRegistry
from tools.base import Tool

SYSTEM_PROMPT = """你是一个具备工具调用能力的智能 Agent。你可以调用以下工具来解决用户问题：
- search_docs(query, top_k): 在知识库中检索相关文档片段，回答知识类问题必须先检索。
- remember(key, value): 把用户明确要求记住的事实写入长期记忆。
- recall(query): 从长期记忆中查找用户之前告诉过你的信息。
- calculate(expression): 计算数学表达式。
- now(): 获取当前时间。

规则：
1. 回答知识类问题前，先调用 search_docs 获取依据，不要凭空编造。
2. 用户要求记住信息时调用 remember；询问之前说过的信息时调用 recall。
3. 计算类问题调用 calculate；时间类问题调用 now。
4. 拿到工具结果后，基于结果给出简洁、有据的最终回答。
5. 如果检索无结果，如实说明，不要虚构内容。
"""


@dataclass
class AgentResult:
    answer: str
    trace: list[dict] = field(default_factory=list)
    steps: int = 0
    tool_calls: int = 0

    def to_dict(self) -> dict:
        return {"answer": self.answer, "trace": self.trace,
                "steps": self.steps, "tool_calls": self.tool_calls}


class Agent:
    """最小但完整的 Agent Loop：决策 -> 工具执行 -> 观察 -> 再决策。"""

    def __init__(self, llm, registry: ToolRegistry,
                 max_steps: int = MAX_AGENT_STEPS, memory_window: int = MEMORY_WINDOW,
                 system_prompt: str | None = None):
        self.llm = llm
        self.registry = registry
        self.max_steps = max_steps
        self.memory_window = memory_window
        self.system_prompt = system_prompt or SYSTEM_PROMPT
        self.history: list[dict] = []  # 会话短期记忆

    @staticmethod
    def build_tools(registry: ToolRegistry) -> ToolRegistry:
        """工厂：集中注册工具（MCP 风格 schema 由 registry 导出）。"""
        from tools import BM25Index, RagTool
        from tools.builtins import MemoryStore, calculate, now
        from config import INDEX_PATH

        index = BM25Index()
        index.load(INDEX_PATH)  # 索引不存在时使用空库，RagTool 会返回 __NO_HIT__
        rag = RagTool(index)
        store = MemoryStore()

        registry.register(Tool(
            name="search_docs",
            description="在知识库中检索相关文档片段；回答知识问题前必须先调用。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词或问题"},
                    "top_k": {"type": "integer", "description": "返回片段数量", "default": 4},
                },
                "required": ["query"],
            },
            func=rag.search,
        ))
        registry.register(Tool(
            name="remember",
            description="把用户明确要求记住的事实写入长期记忆。",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "记忆键，如 名字、偏好"},
                    "value": {"type": "string", "description": "要记住的内容"},
                },
                "required": ["key", "value"],
            },
            func=store.remember,
        ))
        registry.register(Tool(
            name="recall",
            description="从长期记忆中查找用户之前告诉过的信息。",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string", "description": "要查找的内容"}},
                "required": ["query"],
            },
            func=store.recall,
        ))
        registry.register(Tool(
            name="calculate",
            description="计算四则运算与幂运算表达式。",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "如 12*(3+4)"}},
                "required": ["expression"],
            },
            func=calculate,
        ))
        registry.register(Tool(
            name="now",
            description="获取当前日期和时间。",
            parameters={"type": "object", "properties": {}},
            func=now,
        ))
        return registry

    def run(self, user_input: str) -> AgentResult:
        messages: list[dict] = [{"role": "system", "content": self.system_prompt}]
        messages.extend(self.history[-self.memory_window:])
        messages.append({"role": "user", "content": user_input})

        trace: list[dict] = []
        tools = self.registry.openai_tools()
        answer = ""
        tool_calls_total = 0

        for step in range(1, self.max_steps + 1):
            msg = self.llm.chat(messages, tools=tools)
            calls = msg.get("tool_calls") or []

            if not calls:
                answer = msg.get("content") or ""
                trace.append({"step": step, "action": "final_answer", "content": answer})
                break

            # 记录 assistant 的决策消息，供下一轮 LLM 看到已有工具调用
            messages.append({
                "role": "assistant",
                "content": msg.get("content") or "",
                "tool_calls": calls,
            })

            for call in calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                result = self.registry.call(name, args)
                tool_calls_total += 1
                trace.append({
                    "step": step, "action": "tool_call", "tool": name,
                    "arguments": args, "result_preview": result[:200],
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id", f"call_{step}"),
                    "content": result,
                })
        else:
            answer = "达到最大推理步数，未能给出最终答案。请简化问题或检查工具配置。"
            trace.append({"step": self.max_steps, "action": "max_steps_reached", "content": answer})

        # 更新会话短期记忆
        self.history.extend([
            {"role": "user", "content": user_input},
            {"role": "assistant", "content": answer},
        ])
        self.history = self.history[-self.memory_window:]

        return AgentResult(answer=answer, trace=trace,
                           steps=len(trace), tool_calls=tool_calls_total)
