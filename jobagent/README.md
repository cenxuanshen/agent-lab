# JobHunter Agent · 求职助手

![JobHunter 岗位库](docs/screenshots/jobs.png)

一个**真正能用来找实习的 Agent**：岗位检索、简历匹配打分、投递状态管理、打招呼文案素材。

它不是孤立项目，而是复用 `studyagent` 的 Agent 引擎（ReAct 循环、trace 可观测、LLM 客户端），只替换了「Skills」——**同一套引擎 + 不同工具集**，这正是 Agent 岗 JD 里反复提到的「Skills / MCP / 工具接入」的实战演示。

## 为什么这个项目适合写进简历

面试时你可以现场演示：
- 「我用自己写的 Agent 管理求职流程」——真实、有画面感、能被追问细节
- 它同时证明你懂：Agent Loop、Function Calling、工具 schema、Memory、可观测、评测
- 两个项目共用一套引擎，说明你**有架构抽象能力**，不是堆 demo

## 一键启动「求职工作台」（推荐）

所有功能已包装成一个本地 Web 应用：`web/index.html` 单页前端 + `app.py` REST 服务，**零外部依赖、零 CDN、数据不出本机**。

```bash
cd jobagent
双击 start.bat          # Windows：启动服务并自动打开浏览器
python launcher.py      # 跨平台，同上
python app.py           # 只启动服务，手动访问 http://127.0.0.1:5001
```

打开后是带侧边栏的 11 个视图，也可以用 URL 锚点直达（`/#jobs`、`/#resumebase`、`/#intake`、`/#settings` 等）：

| 视图 | 能做什么 |
| --- | --- |
| 总览 | 岗位数 / 已投 / 平均匹配度、45 天内临近截止、最值得投 Top5 |
| 岗位库 | 关键词 + 级别 + 城市 + **方向**筛选（Agent开发/AI应用/后端/算法/数据），卡片显示方向标签、匹配度与倒计时；点开抽屉看技能要求、命中/缺口、原招聘链接 |
| 简历匹配 | 匹配度环形图、命中技能与缺口标签、可解释结论 |
| 定制简历 | 一键生成，列出每一条改写动作，打开/下载 A4 版 HTML |
| 学习计划 | 分阶段卡片：权威资源、动手任务、达标标准、预计时长 |
| 投递管理 | 状态看板，下拉直接改状态（写回本地 JSON） |
| **我的简历** | 上传自己的 PDF/DOCX 简历 → 解析预览（项目/技能/联系方式）→ 确认后应用为新底座；全站匹配、改写、学习计划随之重算 |
| **岗位采集** | 粘贴 JD 或拖拽上传文件，先预览再导入；已导入岗位可删除，内置快照受保护 |
| **配置与 API** | 运行状态总览、白名单配置表单、一键连通性自检；密钥只写不读 |
| 对话与轨迹 | 自然语言问 Agent，逐条展示工具调用 trace |
| 关于与架构 | 分层架构图、7 个工具的 MCP schema、诚实边界 |

各视图之间的岗位选择是**联动**的：从岗位卡片点「改简历」「学习计划」会自动切页并选中该岗位。

### REST API（前端与命令行共用同一套）

```
GET    /api/overview  /api/jobs  /api/jobs/<id>  /api/state  /api/tools
GET    /api/config  /api/providers  /api/collect/imported  /api/categories
GET    /api/resume/current
POST   /api/match  /api/tailor  /api/learn  /api/state  /api/chat
POST   /api/collect  /api/collect/file  /api/config  /api/config/test
POST   /api/resume/upload  /api/resume/apply
DELETE /api/jobs/<id>
GET    /api/tailor-file  /health  /ready
```

统一输入校验、类型化错误（400/404/413/405）、结构化 JSON 响应、安全头与密钥脱敏；`/api/tailor-file` 限制在 `data/tailored/` 目录内，防路径穿越；上传限制（岗位 1 MB、简历 3 MB）且只收指定扩展名。

### 上传自己的简历（换人也能用）

工作台里点「我的简历」→ 选 PDF/DOCX/TXT → 「解析简历」，会先给出预览：识别到的姓名、联系方式、技能标签、项目与要点。确认后才点「应用为新简历底座」。覆盖前自动备份到 `data/resume_base.bak.json`。

解析用 `pypdf` / `python-docx`（requirements 里已有），技能标签靠关键词词典命中，**识别不全在预览区点标签即可移除**，不会编造没写过的技能。应用后匹配度、定制简历、学习计划全部按新简历重算——这就是为什么事实源要收敛到一份结构化 JSON。

### 解析容错（能识别的 PDF 都尽量识别）

- **PDF 双策略提取**：默认模式 + layout 排版模式自动择优；兼容空密码加密 PDF、零宽字符、CRLF 换行
- **章节识别放宽**：容忍行首项目符号/编号/加粗、中英文别名（Experience / Skills / Education 等）、标题带冒号
- **项目切分打分制**：编号、加粗、日期、角色括号都加分；冒号/项目符号/动词开头扣分；教育背景行排除
- **无章节兜底**：识别不到标准章节时自动切到通用模式，预览区会提示「请重点复核项目划分」
- **技能词典**：静态同义词表 + 从 `skill_catalog.json` 动态补充，中英文与全半角归一化
- **扫描件 OCR 兜底**：文字层提取失败时自动把 PDF 页渲染成图片（pypdfium2）交给 Tesseract 识别，走同一套解析链路；缺引擎/语言包时优雅降级为明确提示，不让服务崩溃

### OCR 安装（本机已装）

```bash
# 系统引擎（Windows，本机已装 v5.4）
winget install --id UB-Mannheim.TesseractOCR

# 中文语言包（本机已装）：chi_sim.traineddata 放到 Tesseract-OCR/tessdata/
# 若系统目录无写权限，也可放到 jobagent/tessdata/，代码会自动用 TESSDATA_PREFIX 指向它
# Python 包装器（本机已装）
pip install -r requirements.txt       # pytesseract + pypdfium2
```

环境变量：`TESSERACT_CMD`（引擎路径）、`OCR_LANG`（默认 `chi_sim+eng`，缺中文包自动退 eng）、`RESUME_OCR=0`（关闭 OCR）。前端预览会显示实际用的识别模式（default / layout / ocr）和语言。

实测：文字层 PDF 走 default；中文扫描件走 `chi_sim+eng` 能识别出姓名与技能标签；英文扫描件同样识别。OCR 只对文字层为空的 PDF 触发，不影响正常简历的解析速度。

## 快速开始（命令行）

```bash
cd jobagent
python cli.py "有哪些 S 级岗位"            # 检索岗位
python cli.py "熵链科技和我的匹配度怎么样"  # 匹配打分
python cli.py "给 j1 写个打招呼文案"        # 文案素材
python cli.py "我已经投了 j2"              # 记录投递
python cli.py "我投过哪些公司"              # 查看进度
python cli.py --trace "..."                # 看工具调用轨迹
python evaluate.py                         # 跑评测
```

无 API Key 时用内置离线大脑；配环境变量后自动切真模型（与 StudyAgent 共用配置）：

```bash
export LLM_BASE_URL="https://你的服务/v1"
export LLM_API_KEY="sk-xxx"
export LLM_MODEL="gpt-4o-mini"
export USE_MOCK_LLM=0
```

## 七个 Skills（工具）

| 工具 | 能力 | 对应 JD 关键词 |
| --- | --- | --- |
| `search_jobs` | 按关键词/城市/级别检索岗位库（多 Provider + 降级 + 缓存） | 工具调用、检索 |
| `match_resume` | 按岗位技能要求与简历做匹配打分，输出命中/缺失 | 任务规划、数据分析、可解释 |
| `mark_applied` | 更新投递状态（已投/面试中/offer/拒绝） | Memory、状态管理 |
| `list_applied` | 查看投递记录与统计 | 上下文管理、持久化 |
| `make_greeting` | 生成打招呼文案所需的匹配素材 | Prompt、内容生成 |
| `tailor_resume` | 针对岗位确定性改写简历，生成定制 HTML | 可解释改写、工程化 |
| `learning_plan` | 按岗位缺口生成分阶段学习路径 | 规划、知识库、评测 |

**口径统一**：`match_resume` / `tailor_resume` / `learning_plan` / Web 四处共用 `tailor.match_only()` 这一份纯计算匹配函数（事实源都是 `data/resume_base.json` 的技能标签），不会出现「Agent 说 55%、页面说 100%」的矛盾。

## 架构：一套引擎，两套 Skills

```
studyagent/                       jobagent/
├── agent.py  ← Agent Loop ──────→ hunter.py（定制 system prompt + 求职路由）
├── llm.py    ← LLM 客户端 ──────→ MockLLM 注入 routes/parser/synthesizer
├── tools/base.py ← 工具注册表 ──→ tools.py（7 个求职领域工具）
└── cli.py / evaluate.py           cli.py / evaluate.py
```

关键点：`studyagent/agent.py` 新增了 `system_prompt` 参数，`llm.py` 新增了路由/解析器/汇总器注入点——**引擎零硬编码领域逻辑**。这是「可复用 Agent 框架」的证据，比单项目更有说服力。

## 已验证结果

- `python evaluate.py`：**工具调用准确率 100%，平均回答有据率 100%**（7 条用例）
- 实测：S 级岗位过滤、城市过滤、匹配打分、投递记录、打招呼素材均正常
- trace 逐步输出，可观测每一步工具调用
- 工作台：8 个视图逐页渲染检查通过；12 个 REST 端点与 4 类错误边界全部冒烟通过；路径穿越防护返回 404
- 编译 `py_compile` 全通过，接入工作台后原评测 100% 不退化

## 接真实招聘 API（JSearch）

国内平台（BOSS直聘 / 实习僧 / 智联）**没有面向公众的职位搜索 API**，所以本项目的远程源选了合法的聚合 API：

```bash
cp .env.example .env
# 编辑 .env，填入 RAPIDAPI_KEY（JSearch 免费层 200 次/月，免信用卡）
python cli.py "有哪些 Agent 岗位"
```

配置后 `search_jobs` 会同时查本地库和 JSearch，结果去重合并，并标注 `来源:local / 来源:jsearch`。未配置 Key 或 API 限流时**自动降级到本地**，Agent 照样能跑——这是关键设计：外部服务永远不是单点故障。

### 分层架构（全栈规范）

```
控制器  tools.py / app.py   解析输入 → 调服务 → 格式化输出（不写业务逻辑）
   ↓
服务层  job_service.py       输入校验 + 编排搜索，不依赖 HTTP 对象
   ↓
Provider 层  providers/
  ├─ base.py       统一 Job schema + Provider 协议
  ├─ local.py      本地岗位库（永远可用的兜底）
  ├─ jsearch.py    RapidAPI 聚合源（鉴权/重试/规范化）
  ├─ cache.py      TTL 缓存（6 小时，写后失效）
  └─ registry.py   按序尝试 + 失败降级 + 去重合并
```

- **配置**：全部走环境变量，`Settings.from_env()` 启动时校验、快速失败；`.env.example` 只放占位，真实密钥在 `.gitignore` 的 `.env` 里
- **错误**：类型化错误体系（`RateLimitError` / `BadGatewayError` / `ValidationError`…），4xx 不重试、5xx 指数退避最多 2 次
- **日志**：结构化 JSON，携带 `request_id`，密钥字段自动脱敏，不记录隐私
- **健康**：`/health` 存活探针、`/ready` 就绪探针（返回脱敏配置），安全头 `nosniff` / `DENY` / `no-referrer`

### 故障注入验证结果

| 场景 | 结果 |
| --- | --- |
| 429 限流 | `RateLimitError` → 自动降级本地，`degraded=true` |
| 上游 500 | `BadGatewayError` → 重试后降级 |
| 未配置 Key | 跳过 jsearch，仅用 local |
| 相同查询二次调用 | 命中 TTL 缓存，不消耗 API 额度 |
| 编译 / 评测 / 健康端点 | 全部通过，原评测 100% 不退化 |

## 岗位匹配 → 针对性改简历（核心闭环）

这是本项目的主功能，形成一个完整闭环：

```bash
python make_resume.py j1          # 按萌想科技岗位改简历
python make_resume.py 熵链科技
python make_resume.py --list      # 列出所有岗位
```

也可以在 Agent 里直接说：**「给 j1 针对改一份简历」**，或在 Web UI 选岗位点「生成定制简历」。

### 改写做了什么（实测 j1：11/11 命中，匹配度 100%）

1. **项目顺序重排**：命中岗位关键词最多的 StudyAgent 前置
2. **项目内要点重排**：命中技能的 bullet 排到最前（如工具调用、benchmark）
3. **个人优势精简**：只保留与岗位相关的真实条目
4. **技能栏分组重排**：最相关的分组前置
5. **顶部求职意向定制**：用真实命中技能生成针对性表述
6. **命中关键词高亮**：在原有句子里加视觉强调，不改语义
7. **生成可投递 HTML**：A4 排版、自包含，路径 `data/tailored/resume_公司名.html`

### 绝不编造（硬约束）

- 改写引擎的**唯一事实源**是 `data/resume_base.json`，里面每条 bullet 都带真实技能标签
- 岗位要求里你没有的技能（如 Go、LangChain）**只出现在「缺口」报告里，绝不写进简历**
- 生成的 HTML 底部有声明："全部内容来自本人真实经历，未添加未掌握的技能"
- 实测校验：j1 命中 11/11，缺口为空；j2 命中 7/10，缺口 Go / AI Coding / LangChain 均未进入简历

### 为什么这比"AI 帮你改简历"强

它是**可解释的确定性改写**：每一步改了什么、为什么改（命中了哪个岗位关键词）都列在报告里。面试时能讲清楚算法逻辑，而不是"让大模型改写一下"。

## 选岗位 → 学什么（学习路径规划）

```bash
python learn.py j2              # 熵链科技岗位的学习计划
python learn.py j5 --weeks 6    # 指定周期
```
Agent 里直接问「熵链科技这个岗位我需要学什么」，或 Web 选岗位点「生成学习计划」。

### 它怎么工作
1. 调 `tailor` 算出岗位匹配度与缺口
2. **只针对缺口**生成计划：已掌握的技能标为"无需重复学"，不占主线
3. 每项技能给四件套：**为什么学**（结合你的背景）、**权威资源**（官方文档，已核验链接）、**动手任务**（基于你已有项目）、**达标标准**（可自测）
4. 按优先级 + 时长排序：核心硬技能先学、短周期先见效；知识库外的缺口如实标"需自行查证"，不编造资源

### 实测（熵链科技，匹配 70%）
- 缺口：Go / AI Coding / LangChain；已覆盖：Python、Java、API、数据库、RAG、向量数据库、Agent
- 阶段一（6h）LangChain：用 `create_agent` 把你 StudyAgent 的工具注册一遍，对比自研循环差异
- 阶段二 AI Coding（3h）→ 阶段三 Go（20h）
- 总计约 29 小时，每项都有官方文档链接与达标标准

关键设计：**计划是建议，时长是估计，不承诺结果**；每项都要求做进真实项目，而不是只写"了解"。

## 自己采集岗位（合规优先）

三种入口，任选：

| 入口 | 操作 |
| --- | --- |
| 工作台界面 | 侧栏「岗位采集」→ 粘贴 JD 或拖拽文件 → 解析预览 → 导入 |
| 命令行 | `python collect.py --paste` / `--file x.json` / `--demo` |
| HTTP API | `POST /api/collect`（文本）、`POST /api/collect/file`（上传） |

```bash
python collect.py --demo            # 内置示例，不联网
python collect.py --paste           # 粘贴 JD 文本（公司/岗位/技能/截止/链接）
python collect.py --file jobs.json  # 从 JSON 文件导入
```

导入后自动去重、原子落盘、**缓存写后失效**，Agent 立刻能检索到新岗位。界面上还能看到「已导入的岗位」清单并逐条删除——内置的 13 个岗位快照受保护，防止误删原始数据。

### 三种采集方式的边界

| 方式 | 状态 | 说明 |
| --- | --- | --- |
| 手动导入 / 粘贴 JD | ✅ 启用 | 零网络请求、零风险，推荐 |
| RSS / 聚合 API | 需 Key | JSearch / Techmap 免费层，见上一节 |
| CDP 站点采集 | ⚠️ 默认关闭 | 见 `collectors/cdp_scraper.py` 顶部合规说明 |

**关于爬 BOSS直聘等平台**：国内平台没有公开职位 API，薪资在页面上是**字体加密**的，直接抓 DOM 会得到错乱文本；社区做法是复用已登录浏览器会话读取页面自身的 JSON 接口。但这条路有登录态、风控、封号风险，且要遵守网站服务条款。本项目的 CDP 模块因此**默认关闭**（`JOB_SCRAPING_ENABLED=1` 才启用），强制低频限速、禁止并发、只采公开岗位信息、不自动打招呼。它只是给你一个受控的框架，是否使用由你自己判断——**不建议把它当成简历上的"稳定数据源"来写**。

## 在界面里配置 Key（不用手改文件）

侧栏「配置与 API」把 `.env` 的读写做成了图形界面，三组配置：

| 分组 | 字段 | 生效方式 |
| --- | --- | --- |
| 招聘数据源 | `RAPIDAPI_KEY` / `RAPIDAPI_HOST` / `JSEARCH_BASE_URL` / `JOB_PROVIDERS` | **保存即生效**（重建 Provider Registry） |
| 网络与缓存 | `JOB_CACHE_TTL` / `HTTP_TIMEOUT` / `HTTP_MAX_RETRIES` | 保存即生效 |
| Agent 大脑 | `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL` / `USE_MOCK_LLM` | 需重启服务 |

页面顶部的「运行状态」是**实时读取当前进程配置**，不是硬编码：本地岗位库（几个岗位）、JSearch（是否已配 Key）、Agent 大脑（离线规则 / 真实模型）一目了然。可以一键测试连通性：

```bash
curl -X POST http://127.0.0.1:5001/api/config/test -H "Content-Type: application/json" -d '{"target":"all"}'
```

```bash
# 保存配置（只写白名单键）
curl -X POST http://127.0.0.1:5001/api/config \
  -H "Content-Type: application/json" \
  -d '{"values":{"RAPIDAPI_KEY":"你的key","HTTP_TIMEOUT":"12"}}'
```

### 配置模块的安全设计（面试可讲）

- **白名单写入**：只接受 `jobadmin.FIELDS` 里声明的键，`{"EVIL":"x"}` 直接 400，防止往 `.env` 塞任意环境变量
- **防注入**：值禁止换行（否则可伪造新的配置行）、长度上限 2000
- **密钥只写不读**：接口返回一律 `sk-1***abcd`；留空表示不修改，`__CLEAR__` 表示清除
- **写前校验**：`JOB_PROVIDERS` 只允许 `local/jsearch`，数字项必须 > 0，避免写坏配置导致服务起不来
- **原子落盘**：保留注释与未涉及的键，临时文件 + `os.replace`
- **权限**：尽力 `chmod 600`；`.env` 已在 `.gitignore` 中

## 数据文件（可换成你自己的）

- `data/jobs.json` — 13 个真实在招寒假实习岗位（采集于 2026-12-12，投递前请核实）
- `data/profile.json` — 简历技能与项目事实（打招呼素材使用）
- `data/resume_base.json` — **结构化简历底座**，每条 bullet 带真实技能标签，是匹配/改写/学习计划的唯一事实源（可在「我的简历」页替换）
- `data/resume_base.bak.json` — 替换简历前的自动备份
- `data/resume_uploads/` — 上传简历的留档（带时间戳）
- `resume_admin.py` — 简历解析服务层（PDF/DOCX 提取、章节切分、关键词打标签、安全落盘）
- `categories.py` — 岗位方向分类规则（关键词自动归类，导入新岗位自动套用）
- `data/skill_catalog.json` — 技能学习知识库（权威资源、动手任务、达标标准）
- `data/apply_state.json` — 投递状态（运行时原子写入，可手动清空）
- `data/tailored/` — 针对各岗位生成的定制简历 HTML
- `data/uploads/` — 上传文件的留档（带时间戳，便于回溯）
- `.env` — 本机配置（由「配置与 API」页写入，已在 `.gitignore` 中）
- `jobadmin.py` — 配置读写、采集入库、岗位删除、连通性自检的服务层

## 写进简历的示例文案

> **JobHunter Agent · 求职领域智能助手**（独立开发，开源）
> - 基于自研 Agent 引擎构建求职助手，通过注入领域路由与工具 schema 复用 ReAct 循环，实现「一套引擎、多个领域」的可扩展架构。
> - 实现 7 类工具：岗位检索、简历匹配打分（技能命中率量化 + 缺口分析）、投递状态持久化、打招呼素材、确定性简历改写、岗位导向学习路径规划。
> - 编写 7 条 benchmark，工具调用准确率与回答有据率均达 100%；支持离线规则大脑与 OpenAI 兼容模型无缝切换。
> - 设计可插拔 Provider 层（本地兜底 + 聚合 API + TTL 缓存 + 失败降级 + 字段规范化），并落地 Flask 单页工作台与 REST API（输入校验、类型化错误、健康检查、安全头）。
> - 落地配置与数据治理：`.env` 白名单读写（密钥只写不读、防注入、热生效与重启分级）、JD 采集入库（去重 + 原子落盘 + 缓存写后失效）、上传校验与内置数据删除保护。
> - 两个 Agent 项目共用一套引擎，验证了工具注册、Memory 与可观测 trace 的通用性。

## 已知边界（诚实说明）

- MockLLM 是规则大脑，路由基于关键词；真实语义理解需接入大模型。
- 岗位库是静态快照，不会自动抓取；真实使用需定期更新 `jobs.json` 或接招聘 API。
- 匹配度是关键词覆盖率近似，不是语义匹配；面试时如实说明这是可解释的工程代理指标。
