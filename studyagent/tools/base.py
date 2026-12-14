"""工具注册表：统一定义、schema 导出（MCP 风格）、统一调用与错误处理。"""
from __future__ import annotations

import json
from typing import Any, Callable


class Tool:
    """一个可被 Agent 调用的工具。"""

    def __init__(self, name: str, description: str, parameters: dict,
                 func: Callable[..., str]):
        self.name = name
        self.description = description
        self.parameters = parameters
        self.func = func

    def schema(self) -> dict:
        """OpenAI / MCP 兼容的 function 定义。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def openai_tools(self) -> list[dict]:
        """导出为 OpenAI / MCP 兼容的 tools 列表，供 LLM 决策。"""
        return [t.schema() for t in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def call(self, name: str, arguments: str | dict | None) -> str:
        if name not in self._tools:
            return (f"错误：不存在名为 {name} 的工具。"
                    f"可用工具：{', '.join(self.names())}")
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
        except json.JSONDecodeError as exc:
            return f"工具 {name} 参数不是合法 JSON：{exc}"
        tool = self._tools[name]
        try:
            return str(tool.func(**args))
        except TypeError as exc:
            return f"工具 {name} 参数错误：{exc}"
        except Exception as exc:  # 工具异常回传给 LLM，不使 Agent 崩溃
            return f"工具 {name} 执行失败：{exc}"
