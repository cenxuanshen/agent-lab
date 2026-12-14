"""Benchmark 评测：量化 Agent 的工具调用准确率、检索命中率与回答有据率。

用法：
    python evaluate.py
    python evaluate.py --report report.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent import Agent
from cli import make_agent
from config import EVAL_PATH


def load_cases(path=EVAL_PATH) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["cases"]


def evaluate(agent: Agent, cases: list[dict]) -> dict:
    details = []
    for c in cases:
        result = agent.run(c["question"])
        used = {t.get("tool") for t in result.trace if t.get("action") == "tool_call"}
        expect_tool = c.get("expect_tool")
        tool_ok = (expect_tool in used) if expect_tool else bool(used)
        answer = result.answer
        keywords = c.get("expect_keywords", [])
        keyword_hits = sum(1 for k in keywords if k in answer)
        # 有据率：回答中出现的期望关键词比例（无关键词用例则看是否调用了工具）
        grounded = (keyword_hits / len(keywords)) if keywords else (1.0 if used else 0.0)
        details.append({
            "question": c["question"],
            "expect_tool": expect_tool,
            "tools_used": sorted(t for t in used if t),
            "tool_call_correct": tool_ok,
            "keyword_hits": f"{keyword_hits}/{len(keywords)}",
            "groundedness": round(grounded, 2),
            "steps": result.steps,
        })
    n = len(details)
    summary = {
        "total_cases": n,
        "tool_call_accuracy": round(sum(d["tool_call_correct"] for d in details) / n, 3),
        "avg_groundedness": round(sum(d["groundedness"] for d in details) / n, 3),
    }
    return {"summary": summary, "details": details}


def main():
    ap = argparse.ArgumentParser(description="运行 Agent benchmark 评测")
    ap.add_argument("--cases", default=str(EVAL_PATH))
    ap.add_argument("--report", default="", help="可选：把结果写入 JSON")
    args = ap.parse_args()

    agent = make_agent()
    report = evaluate(agent, load_cases(args.cases))
    print(f"\n评测用例：{report['summary']['total_cases']}")
    print(f"工具调用准确率：{report['summary']['tool_call_accuracy']:.0%}")
    print(f"平均回答有据率：{report['summary']['avg_groundedness']:.0%}\n")
    print(f"{'问题':<28}{'期望工具':<14}{'实际工具':<18}{'命中'}")
    print("-" * 74)
    for d in report["details"]:
        print(f"{d['question'][:26]:<28}{str(d['expect_tool']):<14}"
              f"{','.join(d['tools_used'])[:16]:<18}{d['keyword_hits']}")
    if args.report:
        Path(args.report).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n报告已写入 {args.report}")


if __name__ == "__main__":
    main()
