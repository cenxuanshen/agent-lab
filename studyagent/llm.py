"""LLM 客户端。

两种模式：
1. OpenAILLM —— 调用任何 OpenAI 兼容的 /chat/completions（含 function calling）。
2. MockLLM —— 离线规则实现，零成本、可复现，用于无 API Key 时跑通完整 Agent 链路和评测。
   MockLLM 不是真大模型，但会真实地走「选工具 -> 执行 -> 汇总」的流程，
   保证项目在没有外部服务时依然可运行、可演示、可评测。
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

import requests

from config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT


class OpenAILLM:
    """OpenAI 兼容接口客户端，支持 tools / function calling。"""

    def __init__(self, base_url: str = LLM_BASE_URL, api_key: str = LLM_API_KEY,
                 model: str = LLM_MODEL, timeout: float = LLM_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """返回 assistant message dict，可能含 tool_calls。"""
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]


class MockLLM:
    """离线可复现的 Agent 大脑：用规则模拟「是否调用工具 + 选哪个 + 汇总答案」。

    它让整个项目在没有 API Key 的环境下也能端到端跑起来，并让评测结果稳定可复现。
    """

    # 触发不同工具的关键词；顺序即优先级（recall 必须早于 remember，
    # 否则「回想我的名字」会被 remember 抢走）。
    ROUTES = [
        ("calculate", ("计算", "等于", "算一下", "求和", "×", "÷")),
        ("now", ("现在", "几点", "当前时间", "今天", "日期")),
        ("recall", ("记得", "回想", "之前", "我说过", "告诉过", "查记忆")),
        ("remember", ("记住", "记一下", "记下", "保存到记忆", "我的名字是", "我叫")),
        ("search_docs", ("是什么", "什么用", "什么含义", "什么是", "怎么", "如何", "为什么",
                         "文档", "资料", "知识库", "检索", "查一下", "找一下", "介绍")),
    ]

    def __init__(self, model: str = "mock-agent-1", routes: list[tuple] | None = None,
                 synthesizer=None, parser=None, fallback=None):
        self.model = model
        # 允许子类/外部替换路由表、参数解析器、答案汇总器与兜底话术，便于复用到其他领域 Agent。
        if routes is not None:
            self.ROUTES = list(routes)
        self._synthesizer = synthesizer
        self._parser = parser
        self._fallback = fallback

    @staticmethod
    def _last_user(messages: list[dict]) -> str:
        for m in reversed(messages):
            if m.get("role") == "user":
                return str(m.get("content", ""))
        return ""

    @staticmethod
    def _last_tool_result(messages: list[dict]) -> dict | None:
        for m in reversed(messages):
            if m.get("role") == "tool":
                return m
        return None

    def _choose_tool(self, query: str) -> tuple[str, dict] | None:
        # 外部解析器优先（用于其他领域 Agent）
        if self._parser is not None:
            return self._parser(query, self.ROUTES)
        for name, kws in self.ROUTES:
            if any(k in query for k in kws):
                if name == "calculate":
                    expr = self._extract_expr(query)
                    return ("calculate", {"expression": expr}) if expr else None
                if name == "remember":
                    return ("remember", self._parse_remember(query))
                if name == "recall":
                    return ("recall", {"query": query})
                if name == "now":
                    return ("now", {})
                if name == "search_docs":
                    return ("search_docs", {"query": query, "top_k": 4})
        return None

    @staticmethod
    def _extract_expr(query: str) -> str | None:
        # 优先取「计算/等于」后面的表达式，否则取含运算符的片段。
        m = re.search(r"(?:计算|算一下|等于)\s*([0-9+\-*/×÷().\s]+)", query)
        if m:
            return m.group(1).strip()
        m = re.search(r"([0-9]+(?:\s*[+\-*/×÷]\s*[0-9()]+)+)", query)
        return m.group(1).strip() if m else None

    @staticmethod
    def _parse_remember(query: str) -> dict:
        # 支持「记住 X 是 Y」「我叫 X」「我的名字是 X」
        for pat in (r"(?:记住|记一下|记下|保存到记忆)\s*(.+?)\s*(?:是|=|:|：)\s*(.+)$",
                    r"我的名字是\s*(.+)$", r"我叫\s*(.+)$"):
            m = re.search(pat, query)
            if m:
                if "名字" in pat or "我叫" in pat:
                    return {"key": "名字", "value": m.group(1).strip("。.!！")}
                return {"key": m.group(1).strip(), "value": m.group(2).strip("。.!！")}
        return {"key": "笔记", "value": query}

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        query = self._last_user(messages)
        # 若已有工具结果，进入汇总阶段：基于工具输出生成有据回答。
        tool_msg = self._last_tool_result(messages)
        if tool_msg is not None:
            synthesize = self._synthesizer or self._synthesize
            return {
                "role": "assistant",
                "content": synthesize(query, str(tool_msg.get("content", ""))),
            }
        # 否则进入决策阶段：发出一个真实的 function call。
        choice = self._choose_tool(query)
        if choice and tools:
            name, args = choice
            if any(t.get("function", {}).get("name") == name for t in tools):
                return {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": f"call_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
                    }],
                }
        return {"role": "assistant", "content": (self._fallback or self._default_fallback)(query)}

    @staticmethod
    def _synthesize(query: str, result: str) -> str:
        if result.startswith("__NO_HIT__"):
            return ("我在知识库里没有找到与你的问题足够相关的片段，因此不编造答案。"
                    "你可以：(1) 换一种问法；(2) 用 ingest.py 导入更多文档；(3) 配置真实 LLM 以启用更强的语义理解。")
        return (f"根据检索与工具执行结果，回答如下：\n\n{result}\n\n"
                "以上结论均来自工具返回的内容；如需更精确的答案，可补充文档或配置真实大模型。")

    @staticmethod
    def _default_fallback(query: str) -> str:
        return ("我是一个带工具调用能力的 Agent。当前问题没有匹配到可用工具。"
                "你可以让我「检索文档」「计算表达式」「记住某事」或「回想之前的记忆」。")
