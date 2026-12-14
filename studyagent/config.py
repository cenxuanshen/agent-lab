"""全局配置：全部通过环境变量覆盖，默认离线可运行。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DOCS_DIR = DATA_DIR / "docs"
INDEX_PATH = DATA_DIR / "index.json"
DB_PATH = DATA_DIR / "memory.db"
EVAL_PATH = DATA_DIR / "eval.json"

# 留空即使用内置 MockLLM（离线、零成本、可复现）；填入则调用真实 OpenAI 兼容接口。
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "30"))

USE_MOCK_LLM = os.getenv("USE_MOCK_LLM", "auto").lower() in ("auto", "1", "true")
if os.getenv("USE_MOCK_LLM", "auto").lower() == "auto":
    USE_MOCK_LLM = not bool(LLM_API_KEY)

MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "8"))
MEMORY_WINDOW = int(os.getenv("MEMORY_WINDOW", "12"))
