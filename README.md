# Stock Research Agent

**A 股 AI 投研 Agent｜Next.js + FastAPI + LangGraph + 自研 RAG（引用/评测）+ 手写 Agent Loop + 可恢复 SSE + 预测核验闭环｜77 tests + CI**

> 输入公司名或交易日，Agent 自动取数、计算指标、调用 LLM 做定性判断，产出可分享的研究报告与每日复盘卡片。**数字由代码计算，判断由模型完成，结论可回到原文复核。**

[在线演示](https://xjiaxiong.github.io/demo/) · [演示 GIF](assets/readme/demo-flow.gif) · [架构](#架构) · [评测与失败案例](#评测与失败案例) · [本地运行](#本地开发)

<p align="center">
  <a href="https://xjiaxiong.github.io/demo/">
    <img src="assets/readme/demo-flow.gif" alt="Stock Research Agent 演示" width="84%">
  </a>
  <br>
  <sub>每日复盘 → RAG 追问 → 可恢复 Agent Run</sub>
</p>

| 5.7k 行 | 21 条诊断集 | 77 测试 |
| ---: | ---: | ---: |
| 产品代码，不含测试 | RAG 检索评测 | pytest + GitHub Actions CI |

## 架构

```text
┌────────────────────────────────────────────────────────────┐
│ Next.js 16 / React 19 / Tailwind 4                         │
│  /analysis       个股研究 + 7 节点进度                      │
│  /daily          每日复盘 + 分享卡片 + RAG 追问              │
│  /agent          可取消 / 可重连 / 可重放 Agent Run Console  │
└──────────────────────────┬─────────────────────────────────┘
                           │ fetch + 手写 SSE 解析
┌──────────────────────────▼─────────────────────────────────┐
│ FastAPI :8000                                               │
│  /api/analysis          LangGraph：取数 → 分析 → 风险 → 报告  │
│  /api/daily-review      快照 → 指标 → LLM 判断 → 报告/卡片    │
│  /api/rag/query         BM25 召回 → 证据抽取 → 引用校验       │
│  /api/agent/runs        事件持久化 + 断线重连 + 重新生成       │
│  /api/strategy          预测核验 → 周/月方向与操作方针         │
└───────────┬──────────────────────────┬─────────────────────┘
            │                          │
┌───────────▼──────────┐    ┌──────────▼─────────────────────┐
│ market/              │    │ rag/                           │
│ 同花顺取数           │    │ 切块 → BM25 → 引用 / 评测       │
│ 指标 / 校验 / 报告   │    │ 可替换为 BM25 + 向量混合召回     │
└───────────┬──────────┘    └────────────────────────────────┘
            │
            ▼
   同花顺金融数据 API + DeepSeek API
```

核心原则是**计算与判断分层**：指标和数字由确定性代码计算，LLM 只负责解释、归因和策略表述；输出侧再用快照回查数字，避免模型把“看起来合理”的数字写进报告。

## 演示

### 在线演示

https://xjiaxiong.github.io/demo/

### 产品截图

| 每日复盘与分享卡片 | RAG 追问与引用 |
| --- | --- |
| ![每日复盘页面](assets/readme/demo-poster.jpg) | ![每日复盘 RAG 入口](assets/readme/daily-review.png) |

### 可恢复 Agent Run

![Agent Run Console](assets/readme/agent-console.png)

Agent Run 支持停止、模拟断线、从最后一个事件重连和重新生成。每次运行的事件会写入本地 SQLite，客户端用 `after=<last event id>` 从断点重放，不重复、不丢事件。

## 产品链路

### 个股研究

```text
公司名
  → company / stock / news / financial 取数
  → analysis / risk 两次 LLM 判断
  → report 模板组装 10 章节
  → SSE 推送 7 个节点进度
```

### 每日复盘

```text
交易日
  → snapshot：采集盘面数据并校验数据就绪
  → indicators：情绪 / 广度 / 风格 / 题材 / 核心龙头
  → review：LLM 定性判断
  → 八节 Markdown 报告 + 分享卡片数据
```

### RAG 追问

```text
历史报告 Markdown
  → 按章节/段落切块，保留 source_path + 字符区间
  → BM25 词法召回
  → 证据句抽取或可选 LLM 综述
  → answerable / citations / citation_check
```

当前实现是纯 Python BM25，适合小语料、可离线运行和可解释评测。项目文档中已记录下一步：加入中文向量召回后，用 RRF 融合 BM25 与向量候选，再比较 Recall@5、MRR 和引用质量。

### 预测核验闭环

```text
每日复盘
  → 结构化明日预测（方向 / 情景 / 板块 / 触发条件 / 仓位）
  → 下一次收盘快照
  → 客观核验（方向命中 / 板块命中 / 情绪信号 / 分数）
  → 校准下一日提示词
  → 按周 / 月聚合操作方针
```

预测会写入 `market/forecasts/`；账号没有提供消息面数据时，系统会明确标注“未提供”，
用户可以在页面补充新闻/政策/事件预期，系统不会把未提供的内容当作事实。

## 关键设计决策

1. **算数字和做判断彻底分层**：`market/indicators.py` 不调用 LLM，LLM 只拿指标做定性推理。
2. **数据就绪校验**：涨停池接口可能静默回退到上一交易日，`daily_snapshot.py` 先校验再落盘，并记录上游实际可用日期。
3. **输出侧数字校验**：`market/verify.py` 把报告里的家 / % / 亿 / 万 / pct 回指标快照核对，并附上 `fact_check`。
4. **可解释的规则层**：板块强度、核心龙头、特征词都由可复算规则产生，而不是把全量判断交给 LLM。
5. **流式交互按真实阶段推送**：`progress` 表示阶段开始，因为采集盘面数据本身可能需要 20~40 秒。
6. **检索和回答分开评测**：召回到的块、能抽出的答案、引用是否合法，是三个独立问题。

## 目录结构

```text
backend/          FastAPI + LangGraph 个股研究链路 + 工具层
market/           同花顺取数 / 指标 / 复盘 / 校验 / LLM 客户端
market/forecast.py 预测账本：方向 / 板块 / 次日核验 / 周月策略
rag/              报告切块 / BM25 / 引用 / 21 条诊断集 / 评测报告
agent_core/       手写 Agent Loop：注册 / 循环 / 终止 / 错误回填 / trace
frontend/         Next.js 前端、分享卡片引擎、类型契约
api/index.py      Vercel 后端入口
tests/            pytest：77 个离线用例
mcp-server/       独立 MCP 演示模块
docs/learning/    7 天学习过程（代码、理论、learning log）
assets/readme/    README 演示截图与 GIF
```

`.gitignore` 继续忽略个人文档与运行期产物；`docs/learning/` 单独保留为可追踪的学习归档。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Next.js 16 / React 19 / TypeScript / Tailwind 4 / react-markdown |
| 后端 | Python 3.12 / FastAPI / uvicorn / LangGraph |
| Agent | DeepSeek（OpenAI 兼容 API，原生 Function Calling） |
| 数据 | 同花顺金融数据 API（行情 / 财务 / 新闻 / 涨停池 / 概念指数） |
| 分享卡片 | 自研 Canvas 排版引擎（1080 宽 × 2 倍图） |
| 检索 | 纯 Python BM25 + 章节/日期规则；向量混合检索为后续增强 |
| 质量 | pytest（77 用例）+ GitHub Actions（pytest / tsc / eslint） |

## 本地开发

```bash
# 1. 安装依赖
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-dev.txt   # 跑完整测试和 MCP 模块
cd frontend && pnpm install && cd ..

# 2. 配置环境变量
cp .env.example .env
# 填 DEEPSEEK_API_KEY 和 HITHINK_FINANCE_API_KEY

# 3. 启动后端
.venv/bin/python -m uvicorn backend.server:app --host 127.0.0.1 --port 8000

# 4. 启动前端
cd frontend && pnpm dev
```

打开 http://localhost:3000。页面入口：

- `/analysis`：个股研究
- `/daily`：每日复盘、分享卡片、RAG 追问
- `/agent`：可恢复 Agent Run Console

每日复盘页面可以补充盘后消息/政策/事件预期；预测账本默认写入
`market/forecasts/`，可用 `FORECAST_DIR` 指向其他可写目录。

### 测试

```bash
.venv/bin/python -m pytest
cd frontend && pnpm exec tsc --noEmit && pnpm lint
```

### 命令行复盘

```bash
.venv/bin/python market/daily_snapshot.py --date 2026-09-16 --show
.venv/bin/python market/daily_review.py --date 2026-09-16
```

### RAG 索引与评测

```bash
.venv/bin/python -m rag.ingest --rebuild
.venv/bin/python -m rag.eval_rag --rebuild \
  --json /tmp/rag-eval.json \
  --markdown /tmp/rag-eval.md
```

## 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/analysis` | 个股研究，SSE 推送 7 个节点进度 |
| `POST` | `/api/daily-review` | 每日复盘，SSE：`meta` → 3 阶段 → `report + card + forecast` |
| `GET` | `/api/daily-review/latest` | 当前可复盘的最新交易日 |
| `POST` | `/api/rag/query` | 追问历史复盘，返回答案、引用原文与字符区间 |
| `GET` | `/api/rag/stats` | RAG 索引状态 |
| `GET` | `/api/strategy?period=week` / `month` | 聚合预测核验，返回周/月策略和操作方针 |
| `POST` | `/api/agent/runs` | 创建可恢复 Agent Run |
| `GET` | `/api/agent/runs/{id}/events?after=N` | 从断点重放并继续订阅事件 |
| `POST` | `/api/agent/runs/{id}/cancel` | 请求取消当前 Run |
| `POST` | `/api/agent/runs/{id}/regenerate` | 基于原问题创建新 Run |
| `GET` | `/api/metrics` | LLM 调用次数、成功率、耗时、token、最近调用 |
| `GET` | `/health` | 健康检查 |

## 评测与失败案例

### 诊断集结果

当前语料为 15 份复盘报告、206 个块，评测集为 21 条问题，覆盖事实、比较、原因、元数据和不可回答类型。

| 指标 | 结果 |
| --- | ---: |
| Hit@5 | 1.0 |
| Recall@5 | 1.0 |
| MRR@10 | 0.9474 |
| 可答性准确率 | 1.0 |
| 引用覆盖率 | 1.0 |

这是小语料上的诊断性结果，不是开放域 benchmark；它能定位失败和比较改动，不代表系统在所有问答上都达到 100%。

### 三个真实失败案例

| 失败 | 根因 | 修复 |
| --- | --- | --- |
| 切块从半句话开始，例如 `3946 万 · 身位最高…` | 按字符回退制造重叠，没有尊重句子边界 | 只在句号、换行等边界后重叠；找不到边界就不重叠 |
| 问 `2026-10-16 最高板是哪只股票`，召回其他日期的“最高板”段落 | 词法相似但日期不同，且表格和实体段落表达不同 | 日期作为强约束；指标短语加权；补充“身位最高 + N板”的实体规则 |
| 问 `2026-10-16 北向资金净流入多少`，系统拿板块资金段落硬答 | 报告里出现“资金流入”，但没有北向资金数据 | 增加问题实词覆盖率和强信号判断；证据不足时返回 `answerable=false` |

对应的完整实验、失败分析和逐条评测见 [`rag/README.md`](rag/README.md) 与 [`rag/eval_report-2026-10-19.md`](rag/eval_report-2026-10-19.md)。

### 下一步混合检索

如果加入向量召回，推荐链路是：

```text
BM25 Top 20 + 向量 Top 20
  → 按 chunk_id 去重
  → RRF 融合
  → cross-encoder / LLM rerank
  → 取最终 Top 5
  → 最高相关性低于阈值则返回“证据不足”
```

数字不能直接把 BM25 分数和余弦相似度相加，因为量纲不同；优先使用按名次的 RRF。混合检索必须在当前 21 条之外增加同义改写、日期冲突和不可回答用例，证明不是只把系统变复杂。

## 质量保障

| 手段 | 位置 | 覆盖什么 |
| --- | --- | --- |
| 单元测试 | `tests/`（77 用例） | 指标公式、报告/卡片契约、RAG 检索与引用、预测核验与周/月策略、Agent Loop、Run Store/SSE、事实校验、用量汇总 |
| CI | `.github/workflows/ci.yml` | push / PR 跑 pytest + 前端 `tsc --noEmit` + `eslint` |
| 数字校验 | `market/verify.py` | LLM 正文里的盘面数字必须能在快照中复现 |
| 用量观测 | `market/llm_client.py`、`/api/metrics` | 调用次数、成功率、耗时、token、失败原因 |
| 排版自检 | `frontend/scripts/card-audit.py` | 分享卡片压字 / 越界 / 最小字号 |

## 部署

### 前端（Vercel）

Root Directory 选 `frontend`，配置 `NEXT_PUBLIC_API_URL` 指向后端域名。

### 后端（Vercel，推荐）

仓库根部的 `api/index.py` 是薄入口，`vercel.json` 设置函数时长并包含 `market/**`。Root Directory 保持仓库根，不要指向 `backend/`；否则 `market/` 可能不会进入函数包。

需要配置：

```text
DEEPSEEK_API_KEY
HITHINK_FINANCE_API_KEY
CORS_ORIGINS=https://<前端域名>
MARKET_DATA_DIR=/tmp/snapshots
DAILY_REPORT_DIR=/tmp/reports
```

部署后先验证：

```bash
curl https://<后端域名>/health
```

### 其他平台

- Render：`render.yaml`（`rootDir: backend`）。
- Docker：`backend/Dockerfile`。
- 其他路径需要把 `market/` 随代码一起带入运行环境。

## 数据边界与合规

- 同花顺公开能力不提供分钟 K / tick、海外行情、宏观数据、新闻公告原文和研报原文。
- 历史交易日的全市场涨跌分布可能带 `is_stale=True`，报告中会明确提示，不可当作当日分布使用。
- 个股所属行业和概念没有稳定的官方反查接口，板块归属只能从涨停原因与概念指数成分反向推断。
- 本项目仅供个人研究，输出不构成投资建议。

## 背景：7 天从零构建

这个项目最初用 7 天完成从 Agent 基础概念到产品化 MVP 的连续实战：Tool Calling、记忆、LangGraph、MCP、RAG、SSE 和部署。学习资料已归档到：

- [7 天构建计划](docs/learning/AGENTS-7DAY.md)
- [day1–day5 学习代码](docs/learning/README.md)
- [learning log](docs/learning/learning-log/)

最终保留在根目录的是产品代码、测试、部署入口和演示资源；学习过程与产品实现分开，方便面试官和开发者先看结果，再按兴趣查看构建过程。

## Roadmap

- [x] 个股研究链路：LangGraph 7 节点 + SSE 流式 + 10 章节报告
- [x] 真实数据接入：行情 / 财务 / 新闻 / 涨停池 / 概念指数
- [x] 每日盘面复盘：指标层 + LLM 判断 + 报告 + 分享卡片
- [x] RAG 追问：切块 + BM25 + 引用 + 21 条诊断集
- [x] Agent Run：取消 / 断线重连 / 重放 / 重新生成
- [ ] 新闻源扩展和公告解析
- [ ] BM25 + 向量混合检索与 RRF 评测
- [ ] MCP 接入产品主链路
