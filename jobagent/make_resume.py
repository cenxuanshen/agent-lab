"""针对岗位生成定制简历（命令行）。

    python make_resume.py j1        # 按萌想科技岗位改简历
    python make_resume.py 熵链科技   # 按公司名改
    python make_resume.py --list    # 列出可用岗位
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tailor import tailor

DATA = Path(__file__).resolve().parent / "data"


def main():
    ap = argparse.ArgumentParser(description="针对岗位定制简历")
    ap.add_argument("target", nargs="?", help="岗位 id 或公司名")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    jobs = json.loads((DATA / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    if args.list:
        for j in jobs:
            print(f"{j['id']:>4}  {j['company']:<16} {j['title']}")
        return
    if not args.target:
        ap.error("请指定岗位 id 或公司名，或用 --list 查看")

    job = next((j for j in jobs if j["id"].lower() == args.target.lower()
                or args.target in j["company"]), None)
    if job is None:
        print(f"未找到岗位：{args.target}")
        return
    result = tailor(job)
    print(result.report())


if __name__ == "__main__":
    main()
