# RAG 检索评测（2026-10-18）

> 历史基线：之后 `2026-10-16.md` 被重新生成，部分 gold 片段发生漂移；
> 当前结果请看 [`eval_report-2026-10-19.md`](eval_report-2026-10-19.md)。

语料：`market/reports/*.md` 14 份，192 个块；评测集：`rag/eval_cases.json` 20 条。

## 汇总

- 用例：20
- 有 gold 的用例：18
- Hit@5：1.0
- Recall@5：1.0
- MRR@10：0.9028
- 可答性判断准确率：1.0
- 引用覆盖率：1.0

> 这是小语料上的诊断性评测，不是开放域 benchmark。保留此文件是为了让每次改动都有
> 可比较的基线，而不是用“感觉更准了”代替证据。

## 逐条结果

| 用例 | 类型 | Hit@5 | Recall@5 | MRR | 可答性 | 引用覆盖 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| same-day-metrics-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |  |
| uptrend-reason-0921 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| seal-rate-0917 | fact | True | 1.0 | 0.500 | True | 1.0 |  |
| highest-board-1016 | fact | True | 1.0 | 0.250 | True | 1.0 |  |
| low-altitude-1016 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| divergence-0924 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| risks-0929 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| position-1012 | fact | True | 1.0 | 1.000 | True | 1.0 |  |
| conclusion-1008 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| compare-seal-0916-0917 | comparison | True | 1.0 | 1.000 | True | 1.0 |  |
| uptrend-days | metadata | True | 1.0 | 1.000 | True | 1.0 |  |
| stale-0921 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| seal-rate-1009 | fact | True | 1.0 | 0.500 | True | 1.0 |  |
| risks-1016 | reasoning | True | 1.0 | 1.000 | True | 1.0 |  |
| continuation-0922 | fact | True | 1.0 | 1.000 | True | 1.0 |  |
| compare-stage-0924-0928 | comparison | True | 1.0 | 1.000 | True | 1.0 |  |
| style-1016 | fact | True | 1.0 | 1.000 | True | 1.0 |  |
| sectors-1009 | fact | True | 1.0 | 1.000 | True | 1.0 |  |
| unanswerable-northbound | unanswerable | None | None | 0.000 | False | 0.0 |  |
| unanswerable-policy | unanswerable | None | None | 0.000 | False | 0.0 |  |

## 结果说明

- 三个 MRR 非 1.0 的用例都是同一类：表格行或概览段落都在 Top5 内，
  但第一条命中不是人工标注的那一块。Recall@5 仍然是 1.0，说明“找得到”没问题，
  “第一眼排序”还有提升空间。
- 两条不可回答用例（北向资金、央行降准）都返回了“证据不足”，
  没有把报告里出现的“资金流入”误当成答案。
