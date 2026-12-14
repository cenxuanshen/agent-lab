"""采集命令行：把外部岗位导入本地岗位库。

用法：
    python collect.py --paste        # 粘贴 JD 文本，零风险
    python collect.py --file x.json  # 从 JSON 文件导入
    python collect.py --demo         # 用内置示例演示（不联网）
"""
from __future__ import annotations

import argparse
from pathlib import Path

from collectors import import_pasted_jd, merge_jobs
from providers.base import Job

DEMO_TEXT = """公司：示例智能科技
岗位：AI Agent 开发实习生
地点：上海
薪资：250/天
技能：Python, RAG, LangChain, Agent
截止：2027-01-20
链接：https://example.com/job/1
"""


def main():
    ap = argparse.ArgumentParser(description="招聘数据采集（合规优先）")
    ap.add_argument("--paste", action="store_true", help="从 stdin 读取粘贴的 JD")
    ap.add_argument("--file", help="JSON 文件路径")
    ap.add_argument("--demo", action="store_true", help="使用内置示例（不联网）")
    args = ap.parse_args()

    if args.file:
        raw = Path(args.file).read_text(encoding="utf-8")
    elif args.demo:
        raw = DEMO_TEXT
    elif args.paste:
        print("粘贴 JD 文本，完成后按 Ctrl+D（Windows 用 Ctrl+Z 回车）：")
        raw = ""
        try:
            while True:
                raw += input() + "\n"
        except EOFError:
            pass
    else:
        ap.error("请指定 --paste / --file / --demo 之一")

    jobs = import_pasted_jd(raw)
    if not jobs:
        print("未能从输入中解析出岗位。请检查格式（至少包含公司和岗位）。")
        return
    added, total = merge_jobs(jobs)
    print(f"导入完成：新增 {added} 条，岗位库现有 {total} 条")
    for j in jobs:
        print(f"  - {j.company}·{j.title}（{j.city}，技能 {len(j.skills)} 项）")


if __name__ == "__main__":
    main()
