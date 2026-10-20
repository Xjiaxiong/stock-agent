# RAG 检索评测（2026-10-19）

这次复跑发现 `market/reports/2026-10-16.md` 已被重新生成，原来的两个 gold 片段
（“概览里的新华传媒”“封板质量差”）已经不存在，导致两条用例的 gold 解析为空。
更新 gold 后重新评测：

- 语料：15 份报告，206 个块（评测时用户又生成了 2026-10-19 报告）
- 用例：21，其中 19 条有 gold
- Hit@5：1.0
- Recall@5：1.0
- MRR@10：0.9474
- 可答性判断准确率：1.0
- 引用覆盖率：1.0

| 用例 | 类型 | Hit@5 | Recall@5 | MRR | 可答性 | 引用覆盖 |
| --- | --- | --- | --- | --- | --- | --- |
| same-day-metrics-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |
| uptrend-reason-0921 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| seal-rate-0917 | fact | True | 1.0 | 0.500 | True | 1.0 |
| highest-board-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |
| highest-board-number-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |
| low-altitude-1016 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| divergence-0924 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| risks-0929 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| position-1012 | fact | True | 1.0 | 1.000 | True | 1.0 |
| conclusion-1008 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| compare-seal-0916-0917 | comparison | True | 1.0 | 1.000 | True | 1.0 |
| uptrend-days | metadata | True | 1.0 | 1.000 | True | 1.0 |
| stale-0921 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| seal-rate-1009 | fact | True | 1.0 | 0.500 | True | 1.0 |
| risks-1016 | reasoning | True | 1.0 | 1.000 | True | 1.0 |
| continuation-0922 | fact | True | 1.0 | 1.000 | True | 1.0 |
| compare-stage-0924-0928 | comparison | True | 1.0 | 1.000 | True | 1.0 |
| style-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |
| sectors-1009 | fact | True | 1.0 | 1.000 | True | 1.0 |
| unanswerable-northbound | unanswerable | None | None | 0.000 | False | 0.0 |
| unanswerable-policy | unanswerable | None | None | 0.000 | False | 0.0 |

## 这次学到的两个点

1. **评测 gold 也是数据契约。** 报告重新生成后，旧 gold 可能失效；评测数字会“看起来正常”，
   但 scored_cases 会从 18 掉到 16。以后每次重建索引都要先看 gold 解析数。
2. **“最高板”有两种表达。** 表格里写“最高 11 板”，核心龙头里写“新华传媒（11板）…
   身位最高”。只做短语匹配会召回表格，必须补一条“实体问题”规则。
