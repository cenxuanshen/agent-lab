"""按岗位生成学习路径。

    python learn.py j2            # 熵链科技岗位的学习计划
    python learn.py j5 --weeks 6  # 指定周期
    python learn.py --list
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from learning import build_plan

DATA = Path(__file__).resolve().parent / "data"


def main():
    ap = argparse.ArgumentParser(description="岗位导向学习路径规划")
    ap.add_argument("target", nargs="?")
    ap.add_argument("--weeks", type=int, default=4)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    jobs = json.loads((DATA / "jobs.json").read_text(encoding="utf-8"))["jobs"]
    if args.list:
        for j in jobs:
            print(f"{j['id']:>4}  {j['company']:<16} 缺口见 evaluate")
        return
    job = next((j for j in jobs if j["id"].lower() == (args.target or "").lower()
                or (args.target and args.target in j["company"])), None)
    if not job:
        print("未找到岗位")
        return
    print(build_plan(job, weeks=args.weeks).report())


if __name__ == "__main__":
    main()
