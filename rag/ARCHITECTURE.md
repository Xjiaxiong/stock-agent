# RAG 架构导读

这份文档不是 API 手册，而是给你熟悉代码用的“地图”。先记住一句话：

> **离线把报告做成证据块，在线把问题变成检索，再只从命中的证据里组织答案。**

## 1. 一张总图

```text
构建面（离线）
  market/reports/*.md
        │  rag/ingest.py：切章节、切段落、保留字符偏移
        ▼
  rag/index/chunks.jsonl          ← 派生数据，可随时重建
        │
        ├──────────────► rag/retriever.py：BM25 索引
        │
        └──────────────► rag/eval_rag.py：用 gold 片段算 Recall@5 / MRR

查询面（在线）
  RagFollowUp.tsx
        │  handleSubmit()
        ▼
  frontend/lib/api.ts：askDailyReport()
        │  POST /api/rag/query {question, top_k}
        ▼
  backend/server.py：rag_query()
        │
        ▼
  rag/qa.py：answer_question()
        │
        ├─ retriever.search()：召回 Top-K 片段
        ├─ _metric_answer() / _best_sentences()：从片段取证据句
        ├─ citations_from_results()：给证据句编 [1] [2]
        └─ citation_check()：检查引用编号和覆盖率
        │
        ▼
  JSON：answer + citations + check
        │
        ▼
  RagFollowUp.tsx：渲染答案、引用 chip、原文面板
```

这里有两个重要的“面”：

- **构建面**：报告变了才需要重建索引；它不是每次提问都跑。
- **查询面**：每次提问只做检索和答案组装，不重新切报告。

## 2. 目录职责

| 路径 | 负责什么 | 不该负责什么 |
| --- | --- | --- |
| `market/reports/*.md` | 事实来源，原始报告 | 不做检索、不拼 API |
| `rag/ingest.py` | 把 Markdown 变成带来源信息的块 | 不调用 LLM、不处理 HTTP |
| `rag/index/chunks.jsonl` | 切块后的派生索引 | 不是事实源，可删除重建 |
| `rag/retriever.py` | 中文切词、BM25 打分、日期/章节加权 | 不生成自然语言答案 |
| `rag/qa.py` | 判断证据是否足够、抽句、生成引用 | 不知道前端长什么样 |
| `rag/eval_rag.py` | 用 gold 片段评估检索质量 | 不参与线上请求 |
| `backend/server.py` | HTTP 边界、参数校验、懒加载、错误码 | 不实现检索算法 |
| `frontend/lib/api.ts` | 前端与后端的类型契约、fetch 封装 | 不做业务判断 |
| `frontend/components/RagFollowUp.tsx` | 输入、loading、答案、引用交互 | 不知道 BM25 或切块细节 |

用前端熟悉的说法：

- `ingest.py` 像一次数据构建 / ETL；
- `retriever.py` 像搜索引擎；
- `qa.py` 像领域 service / presenter；
- `server.py` 像 BFF 路由；
- `RagFollowUp.tsx` 像一个纯展示 + 交互组件；
- `eval_rag.py` 像带 ground truth 的回归测试。

## 3. 一次提问的完整调用链

以“2026-10-16 的市场阶段、封板率和最高板”为例：

1. **用户输入**
   `RagFollowUp.handleSubmit()` 收起上一次结果，进入 loading。

2. **前端请求**
   `askDailyReport(question)` 发出：

   ```json
   {"question": "2026-10-16 的市场阶段、封板率和最高板分别是多少？", "top_k": 5}
   ```

3. **后端入口**
   `rag_query()` 校验问题非空，懒加载 `Retriever`；如果部署环境没有报告，
   这里返回 503，而不是让整个服务崩掉。

4. **检索**
   `Retriever.search()`：
   - `tokenize()` 把中文拆成单字 + 二元词；
   - `date_hints()` 识别 `2026-10-16`；
   - 先把候选缩小到这一天的块；
   - 用 BM25 算词频相关度；
   - 再给“封板率 / 最高板”等指标短语、章节先验加权重；
   - 输出带 `score / coverage / rank` 的 Top-K。

5. **答案组装**
   `answer_question()`：
   - 如果问题覆盖不到关键实词，返回“证据不足”；
   - 指标型问题走 `_metric_answer()`，直接找包含指标名的句子；
   - 原因/持续性类问题走 `_best_sentences()`，按问题实词和章节打分；
   - `citations_from_results()` 把每个命中块变成可展示引用；
   - `citation_check()` 检查 `[n]` 是否合法、每句话是否有引用。

6. **后端返回**
   返回 `answer / answerable / mode / citations / check`。
   `retrieved` 只在内部调试用，接口会把它去掉，避免把 5 个完整块重复发回前端。

7. **前端渲染**
   `RagFollowUp` 显示答案和引用 chip；点击 chip 时：
   - 当前日期的引用：按章节标题滚动到报告对应位置；
   - 历史日期的引用：在下方展示原文、来源文件、字符区间。

## 4. 四个数据契约

### Chunk（证据块）

由 `rag/ingest.py` 产生，代表“报告里的一段可引用文本”：

```text
chunk_id     2026-10-16-02-00
trade_date   2026-10-16
section      二、今日盘面数据（客观统计）
text         封板率 54.63% ｜ 最高 11 板 ...
char_start   428
char_end     640
source_path  market/reports/2026-10-16.md
```

`char_start / char_end` 是引用能回溯的关键。没有它们，前端只能显示“来自某份报告”，
无法定位到具体证据。

### RetrievalResult（检索结果）

Chunk 加上本次查询的临时字段：

```text
score        BM25 + 规则加权后的分数
coverage     问题实词被这个块覆盖的比例
key_coverage 去掉问句停用词后的覆盖率
rank         本次查询中的排名
```

`rank` 是“这一次查询”的属性，不应该写回索引。

### RagAnswer（接口返回）

```text
question     原始问题
answer       最终答案
answerable   是否有足够证据
mode         extractive / llm / insufficient
citations    引用数组
check        引用编号与覆盖率检查
```

### Citation（引用）

```text
id           答案里的 [1]
chunk_id     指回具体块
trade_date   报告日期
section      章节
quote        截取后的原文
text         完整块文本
char_start   原文起点
char_end     原文终点
```

## 5. 推荐阅读顺序（45~60 分钟）

不要从 `server.py` 第一行开始读。按“数据 → 检索 → 组装 → 接口 → 页面”的顺序：

### 第 1 段（10 分钟）：先看结果和契约

读 `rag/README.md` 和本文件第 3、4 节。目标不是记代码，而是能回答：

- 报告什么时候变成块？
- 一次提问经过哪几个函数？
- 引用为什么能定位到字符区间？

### 第 2 段（15 分钟）：切块

读 `rag/ingest.py` 的 `_sections()`、`_blocks()`、`_split_long_text()`、
`split_markdown()`。重点看：

- 为什么先按 `##` 切；
- 为什么表格单独处理；
- 为什么重叠只在句子边界发生。

过关问题：**如果把 `max_chars` 从 520 改成 200，Recall 可能怎么变？为什么？**

### 第 3 段（15 分钟）：检索

读 `rag/retriever.py` 的 `tokenize()`、`date_hints()`、`Retriever.search()`。
重点看：

- `Counter` 在统计什么；
- `_idf()` 为什么稀有词权重大；
- 日期过滤为什么是 BM25 之前的硬过滤，而不是“找不到再回退全量”；
- `coverage` 和 `key_coverage` 的区别。

过关问题：**为什么“最高板”问题只靠 BM25 会召回其他日期的段落？**

### 第 4 段（15 分钟）：答案与引用

读 `rag/qa.py` 的 `answer_question()`、`_metric_answer()`、`_best_sentences()`、
`citations_from_results()`、`citation_check()`。

过关问题：**“检索到了”与“能回答”为什么是两个判断？**

### 第 5 段（10 分钟）：接口与页面

读 `backend/server.py` 的 `_get_rag_retriever()`、`rag_query()`，
再看 `frontend/lib/api.ts` 的 `askDailyReport()` 和
`frontend/components/RagFollowUp.tsx` 的 `handleSubmit()` / `locate()`。

过关问题：**为什么 `retrieved` 不返回给前端？**

## 6. 四个动手实验

### 实验 A：看一次检索的排名

```bash
.venv/bin/python - <<'PY'
from rag.retriever import default_retriever

r = default_retriever()
for item in r.search("2026-10-16 的最高板是哪只股票？", top_k=5):
    print(item["rank"], item["trade_date"], item["section"],
          item["score"], item["key_coverage"])
PY
```

观察：正确块排第几？它的 `key_coverage` 为什么可能不高？

### 实验 B：改变 top_k

```bash
.venv/bin/python - <<'PY'
from rag.retriever import default_retriever
from rag.qa import answer_question

r = default_retriever()
for k in (1, 3, 5):
    result = answer_question("比较 2026-09-16 和 2026-09-17 的封板率", r, top_k=k)
    print("k =", k, "| citations =", len(result["citations"]), "| answer =", result["answer"])
PY
```

观察：`top_k` 变小后，比较题还能不能同时拿到两天的证据？

### 实验 C：跑一次评测

```bash
.venv/bin/python -m rag.eval_rag --rebuild
```

然后打开 `rag/eval_report-2026-10-18.md`，找三个 MRR 不是 1.0 的用例。
问自己：**它们到底是“没召回”，还是“召回了但排序不理想”？**

### 实验 D：制造一个“证据不足”

```bash
.venv/bin/python -m rag.qa "2026-10-16 北向资金净流入多少？"
```

观察 `answerable`、`answer` 和 `citations`。然后问：
**如果只用“报告里出现过资金流入”就回答，会造成什么产品问题？**

## 7. 你最容易混淆的三件事

1. **索引不是事实源。** `rag/index/chunks.jsonl` 可以删掉重建；
   `market/reports/*.md` 才是事实源。
2. **检索分数不是答案置信度。** BM25 分数只表示词面相关；
   `coverage` 和 `answerable` 才负责“有没有证据”。
3. **引用编号不是装饰。** 每个 `[n]` 必须能映射回 `chunk_id`，
   再映射回 `source_path + char_start/char_end`；断掉任何一层，溯源就失效。

## 8. 面试时的 3 分钟讲法

> 我把 RAG 拆成构建面和查询面。构建面按报告章节切块，保留字符偏移，表格不拆；
> 查询面先按日期和指标短语缩小候选，再用 BM25 召回，最后从证据句组装答案并强制带引用。
> 我用 20 条自建问题做回归，Recall@5 从 94% 提到 100%，引用覆盖率 100%；
> 这套评测是小语料诊断，不是开放域 benchmark。下一步我会加向量召回做混合排序，
> 并用同一套 Recall 指标判断是否真的变好。

讲的时候按“问题 → 取舍 → 数字 → 失败与修复”组织，不要按文件顺序讲。
