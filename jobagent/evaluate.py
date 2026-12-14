"""JobHunter Agent benchmark：评测工具调用准确率与回答有据率。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hunter import make_agent

CASES = [
    {"q": "有哪些 S 级岗位？", "tool": "search_jobs", "kw": ["萌想", "熵链", "S"]},
    {"q": "上海有什么 Agent 岗位", "tool": "search_jobs", "kw": ["上海", "岗位"]},
    {"q": "熵链科技和我的匹配度怎么样", "tool": "match_resume", "kw": ["匹配度", "命中技能"]},
    {"q": "萌想科技适不适合我", "tool": "match_resume", "kw": ["匹配度"]},
    {"q": "我已经投了 j2", "tool": "mark_applied", "kw": ["j2", "已更新"]},
    {"q": "我投过哪些公司", "tool": "list_applied", "kw": ["记录"]},
    {"q": "给 j1 写个打招呼文案", "tool": "make_greeting", "kw": ["素材", "匹配点"]},
]


def main():
    # 评测前备份投递状态，评测后恢复，避免污染真实记录
    state = Path(__file__).parent / "data" / "apply_state.json"
    backup = state.read_text(encoding="utf-8") if state.exists() else None
    if state.exists():
        state.unlink()
    agent = make_agent()
    ok = 0
    grounded_total = 0
    print(f"{'问题':<26}{'期望':<14}{'实际':<16}{'命中'}")
    print("-" * 68)
    for c in CASES:
        r = agent.run(c["q"])
        used = {t.get("tool") for t in r.trace if t.get("action") == "tool_call"}
        tool_ok = c["tool"] in used
        hits = sum(1 for k in c["kw"] if k in r.answer)
        grounded = hits / len(c["kw"])
        ok += tool_ok
        grounded_total += grounded
        print(f"{c['q'][:24]:<26}{c['tool']:<14}{','.join(used)[:14]:<16}{hits}/{len(c['kw'])}")
    n = len(CASES)
    print("-" * 68)
    print(f"工具调用准确率：{ok/n:.0%}")
    print(f"平均回答有据率：{grounded_total/n:.0%}")
    if backup is not None:
        state.write_text(backup, encoding="utf-8")
    elif state.exists():
        state.unlink()


if __name__ == "__main__":
    main()
