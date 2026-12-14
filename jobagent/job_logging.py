"""结构化 JSON 日志：不记录密钥、令牌与隐私字段。"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone

SENSITIVE_KEYS = {"key", "token", "secret", "authorization", "api_key", "rapidapi_key"}


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def _clean(obj):
    if isinstance(obj, dict):
        return {k: ("***" if k.lower() in SENSITIVE_KEYS else _clean(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def log(event: str, level: str = "INFO", request_id: str = "", **fields) -> None:
    record = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "level": level,
        "event": event,
        "request_id": request_id,
        **_clean(fields),
    }
    print(json.dumps(record, ensure_ascii=False), file=sys.stderr)
