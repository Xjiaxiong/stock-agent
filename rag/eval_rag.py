"""RAG 检索评测：Recall@5 / MRR@10 / 引用覆盖率。

评测集里的 gold 用“日期 + 章节 + 原文片段”描述，脚本会先解析成 chunk_id，
这样报告切块策略变化时，不用手工维护一堆脆弱的块编号。

用法：
    .venv/bin/python -m rag.eval_rag
    .venv/bin/python -m rag.eval_rag --json /tmp/rag-eval.json --markdown /tmp/rag-eval.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .ingest import DEFAULT_INDEX_PATH, DEFAULT_REPORT_DIR, ensure_index
from .qa import answer_question
from .retriever import Retriever

CASES_PATH = Path(__file__).resolve().parent / "eval_cases.json"


def load_cases(path: Path | str = CASES_PATH) -> list[dict]:
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def resolve_gold(chunks: list[dict], gold: list[dict]) -> list[str]:
    """把评测集里的 gold 描述解析成具体 chunk_id。"""
    ids: list[str] = []
    for item in gold:
        matches = [
            chunk
            for chunk in chunks
            if chunk["trade_date"] == item["trade_date"]
            and item.get("section", "") in chunk["section"]
            and item.get("contains", "") in chunk["text"]
        ]
        if matches:
            ids.append(matches[0]["chunk_id"])
    return ids


def evaluate(cases: list[dict], retriever: Retriever, top_k: int = 5,
             with_answers: bool = True) -> dict:
    rows = []
    for case in cases:
        gold_ids = resolve_gold(retriever.chunks, case.get("gold", []))
        results = retriever.search(case["question"], top_k=top_k)
        top_ids = [result["chunk_id"] for result in results]
        gold_set = set(gold_ids)
        hit = bool(gold_set & set(top_ids)) if gold_set else None
        recall = (
            len(gold_set & set(top_ids)) / len(gold_set)
            if gold_set
            else None
        )
        first_rank = next(
            (rank for rank, chunk_id in enumerate(top_ids, 1) if chunk_id in gold_set),
            None,
        )
        mrr = (1 / first_rank) if first_rank else 0.0

        answer = answer_question(case["question"], retriever, top_k=top_k) if with_answers else None
        answerable_correct = (
            (answer["answerable"] == case["answerable"]) if answer is not None else None
        )
        rows.append(
            {
                "id": case["id"],
                "type": case.get("type", "unknown"),
                "question": case["question"],
                "gold_ids": gold_ids,
                "top_ids": top_ids,
                "hit_at_5": hit,
                "recall_at_5": recall,
                "mrr_at_10": mrr,
                "answerable": answer["answerable"] if answer else None,
                "expected_answerable": case["answerable"],
                "answerable_correct": answerable_correct,
                "citation_coverage": (
                    answer["check"]["citation_coverage"] if answer else None
                ),
                "miss_reason": (
                    "gold 未解析" if case.get("gold") and not gold_ids
                    else "未召回 gold" if gold_set and not hit
                    else ""
                ),
            }
        )

    scored = [row for row in rows if row["recall_at_5"] is not None]
    answerable_rows = [row for row in rows if row["answerable_correct"] is not None]
    summary = {
        "cases": len(rows),
        "scored_cases": len(scored),
        "hit_at_5": round(sum(1 for row in scored if row["hit_at_5"]) / len(scored), 4)
        if scored
        else None,
        "recall_at_5": round(
            sum(row["recall_at_5"] for row in scored) / len(scored), 4
        )
        if scored
        else None,
        "mrr_at_10": round(sum(row["mrr_at_10"] for row in scored) / len(scored), 4)
        if scored
        else None,
        "answerable_accuracy": round(
            sum(1 for row in answerable_rows if row["answerable_correct"])
            / len(answerable_rows),
            4,
        )
        if answerable_rows
        else None,
        "citation_coverage": round(
            sum(
                row["citation_coverage"] or 0
                for row in rows
                if row["expected_answerable"]
            )
            / max(1, sum(1 for row in rows if row["expected_answerable"])),
            4,
        ),
    }
    return {"summary": summary, "rows": rows}


def render_markdown(result: dict) -> str:
    summary = result["summary"]
    lines = [
        "# RAG 检索评测",
        "",
        f"- 用例：{summary['cases']}",
        f"- 有 gold 的用例：{summary['scored_cases']}",
        f"- Hit@5：{summary['hit_at_5']}",
        f"- Recall@5：{summary['recall_at_5']}",
        f"- MRR@10：{summary['mrr_at_10']}",
        f"- 可答性判断准确率：{summary['answerable_accuracy']}",
        f"- 引用覆盖率：{summary['citation_coverage']}",
        "",
        "| 用例 | 类型 | Hit@5 | Recall@5 | MRR | 可答性 | 引用覆盖 | 说明 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in result["rows"]:
        lines.append(
            f"| {row['id']} | {row['type']} | {row['hit_at_5']} | "
            f"{row['recall_at_5']} | {row['mrr_at_10']:.3f} | "
            f"{row['answerable']} | {row['citation_coverage']} | {row['miss_reason']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG 检索评测")
    parser.add_argument("--cases", default=str(CASES_PATH))
    parser.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR))
    parser.add_argument("--index", default=str(DEFAULT_INDEX_PATH))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--json", dest="json_path")
    parser.add_argument("--markdown", dest="markdown_path")
    parser.add_argument("--no-answers", action="store_true")
    args = parser.parse_args()

    chunks = ensure_index(args.report_dir, args.index, rebuild=args.rebuild)
    result = evaluate(
        load_cases(args.cases),
        Retriever(chunks),
        top_k=args.top_k,
        with_answers=not args.no_answers,
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if args.markdown_path:
        Path(args.markdown_path).write_text(render_markdown(result), encoding="utf-8")


if __name__ == "__main__":
    main()
