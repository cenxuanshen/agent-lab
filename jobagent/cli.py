"""JobHunter Agent 命令行入口。

用法：
    python cli.py "有哪些 S 级岗位"          # 单轮
    python cli.py "熵链科技匹配度怎么样" --trace
    python cli.py                             # 交互模式
"""
from __future__ import annotations

import argparse

from hunter import make_agent


def ask(agent, question: str, show_trace: bool = False) -> None:
    result = agent.run(question)
    print(f"\n[Agent] {result.answer}")
    print(f"[meta] steps={result.steps} tool_calls={result.tool_calls}")
    if show_trace:
        print("--- trace ---")
        for s in result.trace:
            print(f"  {s}")


def main():
    ap = argparse.ArgumentParser(description="JobHunter Agent")
    ap.add_argument("question", nargs="?")
    ap.add_argument("--trace", action="store_true")
    args = ap.parse_args()

    agent = make_agent()
    print(f"JobHunter 已启动｜工具：{', '.join(agent.registry.names())}")
    if args.question:
        ask(agent, args.question, args.trace)
        return
    print("输入问题；:trace 切换轨迹；:quit 退出。")
    show = False
    while True:
        try:
            q = input("\n你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break
        if not q:
            continue
        if q in (":quit", ":exit", "quit", "exit"):
            print("再见。")
            break
        if q == ":trace":
            show = not show
            print(f"轨迹显示：{'开' if show else '关'}")
            continue
        ask(agent, q, show)


if __name__ == "__main__":
    main()
