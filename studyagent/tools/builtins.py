"""内置工具：记忆（SQLite）、计算器、时间。"""
from __future__ import annotations

import ast
import operator
import sqlite3
from datetime import datetime

from config import DB_PATH


class MemoryStore:
    """SQLite 长期记忆：key-value + 全文匹配，Agent 可跨会话记住事实。"""

    def __init__(self, db_path=DB_PATH):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS memory ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        self.conn.commit()

    def remember(self, key: str, value: str) -> str:
        now = datetime.now().isoformat(timespec="seconds")
        self.conn.execute(
            "INSERT INTO memory(key, value, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, now),
        )
        self.conn.commit()
        return f"已记住：{key} = {value}"

    def recall(self, query: str) -> str:
        rows = self.conn.execute("SELECT key, value FROM memory").fetchall()
        if not rows:
            return "__NO_HIT__ 记忆库为空。"
        ql = query.lower()
        hits = [(k, v) for k, v in rows if k.lower() in ql or v.lower() in ql]
        if not hits:
            listing = "; ".join(f"{k}={v}" for k, v in rows)
            return f"__NO_HIT__ 未找到与「{query}」相关的记忆。现有记忆：{listing}"
        return "；".join(f"{k}={v}" for k, v in hits)

    def list_all(self) -> str:
        rows = self.conn.execute("SELECT key, value, updated_at FROM memory").fetchall()
        if not rows:
            return "记忆库为空。"
        return "\n".join(f"- {k}: {v}（{t}）" for k, v, t in rows)


_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg,
}


def _safe_eval(node) -> float:
    """只支持数字与四则/幂运算的 AST 求值，杜绝 eval 注入。"""
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("表达式包含不支持的运算")


def calculate(expression: str) -> str:
    expr = expression.replace("×", "*").replace("÷", "/").replace("（", "(").replace("）", ")")
    try:
        value = _safe_eval(ast.parse(expr, mode="eval"))
    except Exception as exc:
        return f"计算失败：{exc}"
    return f"{expr} = {value:g}"


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
