# StudyAgent · 带工具调用与记忆的学习 Agent

一个**真正能运行**的 Agent 项目：能检索你的文档、记住你说过的话、做计算、看时间，并把每一步工具调用完整记录下来。默认内置离线大脑（MockLLM），**零 API Key、零额外依赖也能跑通**；配置环境变量后即可切换到任意 OpenAI 兼容大模型。

## 为什么做这个项目

面向 AI Agent 开发实习岗，用一个项目覆盖 JD 里的核心能力点：

| 岗位要求 | 本项目对应实现 |
| --- | --- |
| Agent Loop / ReAct | `agent.py` 的「决策 → 工具执行 → 观察 → 再决策」循环，带最大步数与 trace |
| 工具调用 / Function Calling | `tools/base.py` 把工具导出为 OpenAI / MCP 风格 JSON Schema，模型输出结构化参数 |
| MCP / Skills 机制 | 工具注册表按 schema 统一接入，新增工具只需 `register(Tool(...))` |
| RAG 检索增强生成 | `tools/rag.py` 纯 Python BM25（k1/b 可调）+ 文档切分 + 可插拔 `EmbeddingRetriever` 向量插槽 |
| Memory 上下文管理 | 短期会话窗口（`MEMORY_WINDOW`）+ SQLite 长期记忆（`remember`/`recall`） |
| 可观测 / 读 trace | 每次 run 返回逐步骤 trace（工具名、参数、结果摘要），Web UI 可视化 |
| 评测 / benchmark | `evaluate.py` 7 条用例，量化工具调用准确率与回答有据率 |
| 工程化 | CLI + Flask Web + 文档导入 + 配置文件 + 测试 |

## 快速开始

```bash
cd studyagent
pip install -r requirements.txt        # 离线最小运行其实可不装

# 1. 导入示例文档，建立检索索引
python ingest.py

# 2. 命令行对话
python cli.py "什么是 Agent？" --trace   # 带工具轨迹
python cli.py "计算 12*(3+4)"
python cli.py                            # 进入交互模式，:quit 退出

# 3. 跑评测
python evaluate.py

# 4. Web 界面（浏览器打开 http://127.0.0.1:5000）
python app.py

# 5. 冒烟测试（10 条，不联网、不需要 Key）
python -m unittest discover -s tests -v
```

## 接入真实大模型（可选）

默认使用内置 MockLLM。设置环境变量后用真实模型替换大脑，其余代码不变：

```bash
export LLM_BASE_URL="https://你的服务/v1"
export LLM_API_KEY="sk-xxx"
export LLM_MODEL="gpt-4o-mini"
export USE_MOCK_LLM=0
python cli.py "RAG 和 BM25 有什么区别？"
```

真实模式下 Agent 使用标准 function calling 协议，任何兼容 `/chat/completions` 的服务都能接入。

## 换成向量检索（可选）

`EmbeddingRetriever` 已留出接口，注入任意 `embed(text) -> list[float]` 即可把 BM25 换成向量召回，无需改动 Agent：

```python
from tools import EmbeddingRetriever
retriever = EmbeddingRetriever(embed=my_embed_fn)   # 例如 text2vec / OpenAI embeddings
retriever.build(docs)
```

## 项目结构

```
studyagent/
├── agent.py           # Agent Loop 核心 + trace 可观测
├── llm.py             # OpenAI 兼容客户端 + 离线 MockLLM
├── config.py          # 环境变量配置
├── tools/
│   ├── base.py        # Tool 定义 + 注册表 + MCP 风格 schema
│   ├── rag.py         # BM25 / Embedding 检索 + 文档切分
│   └── builtins.py    # SQLite 长期记忆 / 安全计算器 / 时间
├── ingest.py          # 文档导入与索引构建
├── evaluate.py        # benchmark 评测
├── cli.py             # 命令行入口
├── app.py             # Flask Web UI
└── data/
    ├── docs/          # 示例知识库（可替换成你自己的课程资料）
    ├── eval.json      # 评测用例
    ├── index.json     # 运行 ingest.py 后生成
    └── memory.db      # 运行时生成的长期记忆库
```

## 已验证结果

- `python ingest.py`：2 个文档切分为 5 个片段并建索引
- `python evaluate.py`：**工具调用准确率 100%，平均回答有据率 100%**（7 条用例）
- CLI：知识问答 / 计算 / 记忆写入与检索均通过，trace 正常输出
- Web：`/` 首页 200，`/api/chat`、`/api/tools` 正常响应

## 写进简历的示例文案（按真实实现，可按需截取）

> **StudyAgent · 带工具调用与长期记忆的 Agent 系统**（独立开发，开源）
> - 实现 ReAct 风格 Agent Loop，将工具导出为 MCP 风格 JSON Schema，支持通过环境变量无缝切换 OpenAI 兼容模型与离线大脑，并保留逐步可观测 trace。
> - 纯 Python 实现 BM25 段落检索与文档切分，预留 Embedding 向量检索插槽，构建 RAG 问答链路。
> - 设计短期会话窗口 + SQLite 长期记忆的 Memory 机制，支持跨会话记住与检索用户事实。
> - 编写 benchmark 评测集（7 条用例），量化工具调用准确率与回答有据率，两项均达 100%；提供 CLI 与 Flask Web 两种交互方式。

## 已知边界（诚实说明）

- 默认 MockLLM 是规则大脑，用于离线跑通链路和稳定评测，不是通用对话模型；真实效果请接入真实大模型。
- BM25 是稀疏检索，语义召回弱于向量模型；需要语义检索时走 `EmbeddingRetriever` 插槽。
- 回答有据率按「期望关键词是否出现在回答中」近似计算，是工程代理指标，不是人工语义判定。
