# AI Agent 实践：一套引擎，两个真实场景

[![tests](https://github.com/cenxuanshen/agent-lab/actions/workflows/tests.yml/badge.svg)](https://github.com/cenxuanshen/agent-lab/actions/workflows/tests.yml)

![JobHunter 岗位库](jobagent/docs/screenshots/jobs.png)

两个能直接跑起来的 Agent 项目，共用同一个 ReAct 引擎：

- **StudyAgent** —— 通用 Agent 引擎本体：ReAct 循环、MCP 风格工具注册、BM25 检索、SQLite 长期记忆、逐步骤 trace、benchmark 评测
- **JobHunter** —— 把同一套引擎接上求职工具集，做成一个真能用的求职工作台（岗位检索 / 简历匹配 / 定制改写 / 学习计划 / 投递看板 / 简历上传解析）

> 想验证「引擎是真的、不是 demo 拼接」：两个项目共用 `agent.py` / `llm.py` / `tools/base.py`，差别只在 system prompt 与工具注册表。

---

## 界面

<table>
<tr>
<td width="50%"><img src="jobagent/docs/screenshots/overview.png" alt="总览"><br><sub><b>总览</b>：岗位数、已投、平均匹配度、临近截止与最值得投</sub></td>
<td width="50%"><img src="jobagent/docs/screenshots/match.png" alt="简历匹配"><br><sub><b>简历匹配</b>：命中技能与缺口分开列，缺口明确标注「不会写进简历」</sub></td>
</tr>
<tr>
<td><img src="jobagent/docs/screenshots/chat.png" alt="对话与轨迹"><br><sub><b>对话与轨迹</b>：自然语言提问 → 工具调用 → 逐步 trace</sub></td>
<td><img src="jobagent/docs/screenshots/about.png" alt="架构与边界"><br><sub><b>架构与边界</b>：分层结构、7 个工具 schema、写清「没做什么」</sub></td>
</tr>
</table>

---

## 目录结构

```
.
├── studyagent/           # 通用 Agent 引擎 + 学习场景
│   ├── agent.py          # ReAct 主循环（决策 → 工具 → 观察 → 再决策），带 trace 与步数上限
│   ├── llm.py            # LLM 客户端，可注入 MockLLM（离线可跑）/ 任意 OpenAI 兼容接口
│   ├── tools/            # 工具注册表 base.py + 内置工具 + BM25 RAG
│   ├── ingest.py         # 文档导入与索引构建
│   ├── evaluate.py       # 7 条用例的 benchmark
│   ├── cli.py / app.py   # 命令行 / Flask Web
│   └── tests/
│
├── jobagent/             # 求职 Agent 工作台（复用上面的引擎）
│   ├── hunter.py         # 按文件路径加载引擎，换 prompt + 换工具集
│   ├── tools.py          # 7 个求职工具（检索/匹配/改写/学习/投递…）
│   ├── tailor.py         # 匹配打分纯函数（匹配/改写/学习/Web 四处共用同一口径）
│   ├── resume_admin.py   # 简历上传解析（PDF 双策略 + OCR 兜底 + 章节容错）
│   ├── providers/        # 可插拔岗位源：local 快照 + JSearch，TTL 缓存与失败降级
│   ├── collectors/       # JD 粘贴 / 文件导入 / CDP 采集
│   ├── web/index.html    # 11 个视图的单页工作台（零 CDN）
│   ├── app.py            # REST 服务
│   └── launcher.py       # 一键启动 + 自动开浏览器
│
└── resume-output/        # 本地产物，不入库
```

---

## 架构：为什么是「一套引擎 + 多个工具集」

```
                 ┌──────────────────────────────┐
                 │   Agent Loop (agent.py)      │
                 │   决策 → 工具调用 → 观察 → 再决策 │
                 │   最大步数 / trace / 异常兜底    │
                 └──────────────┬───────────────┘
                                │
        ┌───────────────────────┼───────────────────────┐
        │                       │                       │
 ┌──────▼──────┐        ┌───────▼───────┐       ┌───────▼───────┐
 │  LLM Client │        │ Tool Registry │       │   Memory      │
 │ Mock 离线可跑 │        │ MCP 风格 Schema│       │ 短期窗口+SQLite│
 └─────────────┘        └───────┬───────┘       └───────────────┘
                                │
              ┌─────────────────┴─────────────────┐
              │                                   │
      ┌───────▼────────┐                  ┌───────▼────────┐
      │ 学习工具集      │                  │ 求职工具集      │
      │ RAG / 计算 / 时间│                  │ 检索/匹配/改写/ │
      │ remember/recall│                  │ 学习/投递       │
      └────────────────┘                  └────────────────┘
```

新增一个场景 = 写一个工具模块 + 换一段 system prompt，引擎、trace、记忆、评测都不用动。

---

## 快速开始

### 1. StudyAgent（零 API Key 也能跑）

```bash
cd studyagent
pip install -r requirements.txt

python ingest.py                        # 导入示例文档，建索引
python cli.py "Agent 和 RAG 是什么关系？" --trace
python app.py                           # Web UI: http://127.0.0.1:5000
python evaluate.py                      # benchmark
```

默认走内置 `MockLLM`（规则版决策器），**不联网、不花钱就能完整跑通工具调用链路**。接真实模型只需设环境变量：

```bash
# .env 或系统环境变量
LLM_API_KEY=sk-xxxx
LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
LLM_MODEL=glm-4-flash
```

### 2. JobHunter（本地求职工作台）

```bash
cd jobagent
pip install -r requirements.txt

python launcher.py        # 或双击 start.bat；服务在 http://127.0.0.1:5001
```

首次运行前，把脱敏模板复制成自己的简历数据：

```bash
cp data/resume_base.example.json data/resume_base.json
```

然后在网页「我的简历」里直接上传自己的 PDF/DOCX 简历 —— 解析预览 → 确认应用，匹配度、定制简历、学习计划会全部按新简历重算。

---

## 技术要点

| 能力 | 落地方式 |
| --- | --- |
| Agent Loop / ReAct | 手写循环，最大步数保护，每步 trace 可回放 |
| 工具调用 / MCP 风格 Schema | 工具统一导出 JSON Schema，模型输出结构化参数后由注册表分发 |
| RAG | 纯 Python BM25（k1/b 可调）+ 文档切分，预留 Embedding 向量插槽 |
| Memory | 短期会话窗口 + SQLite 长期记忆（`remember` / `recall`） |
| 可观测 | 每次 run 返回逐步 trace，Web 端可视化 |
| 评测 | `evaluate.py` 量化工具调用准确率与回答有据率 |
| 可插拔数据源 | Provider 抽象 + TTL 缓存 + 失败自动降级（`degraded=true`） |
| 工程化 | 统一输入校验、类型化错误响应、上传体积与扩展名限制、路径穿越防护 |
| 前端 | 单文件 `index.html`，零 CDN、零构建，11 个视图 |

---

## 诚实边界（面试可以直接这么讲）

写清楚"没做什么"，比夸大更有说服力：

- **默认大脑是规则版 MockLLM**：演示链路完整，但"理解力"来自规则与关键词，接真实 API 后才具备通用语义能力。
- **岗位库是内置快照 + 可选联网**：内置数据为静态快照，不代表实时在招；联网源用的是 JSearch（RapidAPI 免费额度），以海外岗位为主。
- **匹配度是近似值**：由技能标签覆盖率加权计算，不是语义匹配，也不代表 HR 的真实判断。
- **定制简历只做三件事**：排序、筛选、高亮。绝不新增你没写过的技能。
- **OCR 依赖系统引擎**：Tesseract 与中文语言包不入库（约 17MB），缺失时优雅降级为明确提示。

---

## License

MIT
