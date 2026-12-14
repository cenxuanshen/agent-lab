"""命令行入口：直接对话，支持查看 trace。

用法：
    python cli.py "RAG 是什么？"          # 单轮
    python cli.py                         # 交互模式
    python cli.py "问题" --trace          # 打印工具调用轨迹
"""
from __future__ import annotations

import argparse

from agent import Agent
from llm import MockLLM, OpenAILLM
from config import USE_MOCK_LLM
from tools import ToolRegistry


def make_agent() -> Agent:
    llm = MockLLM() if USE_MOCK_LLM else OpenAILLM()
    registry = Agent.build_tools(ToolRegistry())
    return Agent(llm=llm, registry=registry)


def ask(agent: Agent, question: str, show_trace: bool = False) -> None:
    result = agent.run(question)
    print(f"\n[Agent] {result.answer}")
    print(f"[meta] steps={result.steps} tool_calls={result.tool_calls}")
    if show_trace:
        print("--- trace ---")
        for step in result.trace:
            print(f"  {step}")


def main():
    ap = argparse.ArgumentParser(description="StudyAgent 命令行")
    ap.add_argument("question", nargs="?", help="要问的问题；留空进入交互模式")
    ap.add_argument("--trace", action="store_true", help="打印工具调用轨迹")
    args = ap.parse_args()

    agent = make_agent()
    mode = "MockLLM（离线）" if USE_MOCK_LLM else "OpenAI 兼容接口"
    print(f"StudyAgent 已启动｜大脑：{mode}｜工具：{', '.join(agent.registry.names())}")

    if args.question:
        ask(agent, args.question, args.trace)
        return

    print("输入问题开始对话；输入 :trace 切换轨迹显示，:quit 退出。")
    show = False
    while True:
        try:
            q = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break
        if not q:
            continue
        if q in (":quit", ":exit", "exit", "quit"):
            print("再见。")
            break
        if q == ":trace":
            show = not show
            print(f"轨迹显示：{'开' if show else '关'}")
            continue
        ask(agent, q, show)


if __name__ == "__main__":
    main()
