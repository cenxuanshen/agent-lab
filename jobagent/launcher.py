"""JobHunter 工作台一键启动器。

用法：
    python launcher.py            # 启动服务并自动打开浏览器
    python launcher.py --no-open  # 只启动服务
    python launcher.py --port 8080

按 Ctrl+C 停止。数据全部留在本机 jobagent/data/ 下。
"""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.35)
        return s.connect_ex((HOST, port)) == 0


def wait_ready(port: int, timeout: float = 20.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if port_open(port):
            return True
        time.sleep(0.3)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="JobHunter 求职工作台启动器")
    ap.add_argument("--port", type=int, default=5001)
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()
    port = args.port
    url = f"http://{HOST}:{port}/"

    if port_open(port):
        print(f"[!] 端口 {port} 已被占用；若工作台已在运行，直接打开 {url}")
        if not args.no_open:
            webbrowser.open(url)
        return 0

    if not (ROOT / "web" / "index.html").exists():
        print("[x] 缺少 web/index.html，无法启动")
        return 1

    print("=" * 56)
    print("  JobHunter · 求职工作台")
    print("=" * 56)
    print(f"  服务地址 : {url}")
    print(f"  数据目录 : {ROOT / 'data'}")
    print("  停止服务 : 按 Ctrl+C")
    print("=" * 56)

    import os
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PORT"] = str(port)
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "app.py")],
        cwd=str(ROOT), env=env,
    )

    if not wait_ready(port):
        print("[x] 服务启动超时，请直接运行 python app.py 查看错误")
        proc.terminate()
        return 1

    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    print(f"[√] 已就绪：{url}\n")

    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\n正在停止…")
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        print("已停止。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
