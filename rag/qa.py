"""基于检索片段的问答与引用。

默认使用“抽取式回答”：直接从命中的原文句子组织答案，并给每句话打引用编号。
这样即使没有 LLM key 也能跑、能测、能复现；需要更自然的综述时再传入 llm_call。
"""

from __future__ import annotations

import re
from typing import Callable

from .retriever import Retriever, date_hints, key_terms, tokenize

_CITATION_RE = re.compile(r"\[(\d+)\]")
_SENTENCE_RE = re.compile(r"(?<=[。！？!?；;])|\n+")
_NUMBER_HINT_RE = re.compile(r"多少|几|率|家|板|比例|金额|亿|万")
_METRIC_TERMS = (
    "市场阶段",
    "封板率",
    "最高几板",
    "最高板",
    "延续率",
    "建议仓位",
    "操作手法",
    "风险提示",
    "主要风险",
    "炸板数",
    "涨停家数",
    "跌停家数",
    "风险",
    "板块",
    "仓位",
)
_SECTION_PREF = {
    "市场阶段": "概览",
    "封板率": "今日盘面数据",
    "最高几板": "今日盘面数据",
    "最高板": "概览",
    "延续率": "今日盘面数据",
    "建议仓位": "操作手法",
    "操作手法": "操作手法",
    "风险提示": "风险提示",
    "主要风险": "风险提示",
    "风险": "风险提示",
    "板块": "热点板块",
    "结论": "结论",
    "仓位": "操作手法",
}
_REASONING_HINTS = ("为什么", "原因", "持续性", "逻辑", "怎么看")
_STRONG_TERMS = ("市场阶段", "封板率", "最高板", "延续率", "建议仓位", "风险", "结论", "板块")
_STAGES = ("冰点期", "修复期", "主升期", "分化期", "退潮期")

SYSTEM_PROMPT = """你是一个只基于给定复盘报告回答问题的研究助手。

规则：
1. 只能使用提供的片段，不允许补充片段之外的事实、数字或新闻。
2. 每个包含事实的句子末尾必须带引用编号，例如 [1]；编号必须来自片段。
3. 如果片段不足以回答，直接说“证据不足”，并说明缺什么，不要猜。
4. 回答简洁，先给结论，再给依据。"""


def _query_terms(query: str) -> set[str]:
    return {term for term in tokenize(query) if len(term) >= 2}


def _asks_entity(question: str) -> bool:
    """问题是否在问“哪只/哪家/谁”，而不是只要一个统计数字。"""
    return any(
        word in question for word in ("哪只", "哪家", "什么股票", "哪家公司", "谁")
    ) or "股票" in question


def _sentences(result: dict) -> list[tuple[str, int]]:
    rows = []
    for sentence in _SENTENCE_RE.split(result["text"]):
        sentence = sentence.strip(" \n-—")
        if len(sentence) >= 8:
            rows.append((sentence, result["rank"]))
    return rows


def _metric_answer(question: str, results: list[dict]) -> list[tuple[str, int]]:
    """指标型问题优先抽取直接包含指标名的句子。

    这比通用句子打分更稳：问“封板率”时不会把“延续率”当成答案，
    问“市场阶段”时也不会把某一段情绪描述当成阶段。
    """
    metrics = [metric for metric in _METRIC_TERMS if metric in question]
    if not metrics:
        return []

    hints = date_hints(question)
    dates = [hint for hint in hints]
    if not dates:
        dates = list(dict.fromkeys(result["trade_date"] for result in results))
    target_stages = [stage for stage in _STAGES if stage in question]

    selected: list[tuple[str, int]] = []
    for hint in dates:
        date_results = [result for result in results if result["trade_date"].endswith(hint)]
        for metric in metrics:
            candidates: list[tuple[float, str, int]] = []
            for result in date_results:
                if metric == "板块" and result["text"].lstrip().startswith("| 板块"):
                    lines = result["text"].splitlines()
                    table = "；".join(lines[:7])
                    candidates.append((7.0, table, result["rank"]))
                preferred = _SECTION_PREF.get(metric)
                if (
                    preferred
                    and preferred in result["section"]
                    and metric != "最高几板"
                ):
                    first = _sentences(result)
                    if first:
                        stage_ok = (
                            metric != "市场阶段"
                            or not target_stages
                            or any(stage in first[0][0] for stage in target_stages)
                        )
                        if stage_ok:
                            candidates.append((5.0, first[0][0], first[0][1]))
                for sentence, rank in _sentences(result):
                    if metric == "最高几板":
                        if not re.search(r"最高\s*板?\s*\d+\s*板", sentence):
                            continue
                    elif metric not in sentence:
                        continue
                    if metric == "市场阶段" and target_stages and not any(
                        stage in sentence for stage in target_stages
                    ):
                        continue
                    score = 1.0
                    if re.search(r"\d", sentence):
                        score += 1.0
                    if metric in ("市场阶段", "阶段") and "市场阶段" in sentence:
                        score += 2.0
                    if metric == "最高板" and re.search(r"最高\s*板?\s*\d+", sentence):
                        score += 2.0
                    if metric == "最高几板":
                        score += 3.0
                    if metric == "封板率" and re.search(r"封板率[^0-9]{0,6}\d", sentence):
                        score += 2.0
                    if "环比" in sentence:
                        score -= 1.5
                    if preferred and preferred in result["section"]:
                        score += 3.0
                    candidates.append((score, sentence, rank))
            if candidates:
                candidates.sort(key=lambda item: (-item[0], len(item[1])))
                selected.append((candidates[0][1], candidates[0][2]))

    # 同一个日期下多个指标可能命中同一句，去重但保留引用。
    unique: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for item in selected:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def excerpt(text: str, query: str = "", max_chars: int = 280) -> str:
    """截取命中词附近的原文，给前端显示可追溯的引用。"""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= max_chars:
        return text

    terms = list(_query_terms(query))
    positions = [text.find(term) for term in terms if text.find(term) >= 0]
    position = min(positions) if positions else 0
    start = max(0, position - 70)
    if start:
        # 尽量从句子开头开始，读起来不会突然断在半句话
        boundary = max(text.rfind(p, max(0, start - 40), start + 1) for p in "。！？；;\n")
        if boundary >= 0:
            start = boundary + 1
    end = min(len(text), start + max_chars)
    if end < len(text):
        boundary = max(text.rfind(p, start, end) for p in "。！？；;")
        if boundary > start + max_chars // 2:
            end = boundary + 1
    result = text[start:end].strip()
    return ("…" if start else "") + result + ("…" if end < len(text) else "")


def citations_from_results(results: list[dict], query: str) -> list[dict]:
    citations = []
    for index, result in enumerate(results, 1):
        citations.append(
            {
                "id": index,
                "chunk_id": result["chunk_id"],
                "trade_date": result["trade_date"],
                "section": result["section"],
                "quote": excerpt(result["text"], query),
                "text": result["text"],
                "source_path": result["source_path"],
                "char_start": result["char_start"],
                "char_end": result["char_end"],
            }
        )
    return citations


def _sentence_score(sentence: str, query_terms: set[str], question: str) -> float:
    score = sum(1 for term in query_terms if term in sentence)
    if _NUMBER_HINT_RE.search(question) and re.search(r"\d", sentence):
        score += 1.5
    if len(sentence) < 12:
        score -= 1
    return score


def _best_sentences(results: list[dict], question: str, max_sentences: int = 3) -> list[tuple[str, int]]:
    terms = _query_terms(question)
    candidates: list[tuple[float, str, int]] = []
    for index, result in enumerate(results, 1):
        for sentence in _SENTENCE_RE.split(result["text"]):
            sentence = sentence.strip(" \n-—")
            if len(sentence) < 10:
                continue
            score = _sentence_score(sentence, terms, question)
            if sentence.startswith("#"):
                score -= 2
            if "stale" in sentence.lower() and "stale" not in question.lower():
                score -= 3
            if "市场阶段" in sentence:
                score += 1.5
            bold_terms = re.findall(r"\*\*(.+?)\*\*", sentence)
            if any(term in question for term in bold_terms):
                score += 3.0
            candidates.append((score, sentence, index))

    candidates.sort(key=lambda item: (-item[0], len(item[1])))
    chosen: list[tuple[str, int]] = []
    used_dates: set[str] = set()
    for _, sentence, index in candidates:
        date = results[index - 1]["trade_date"]
        # 比较类问题尽量覆盖不同日期；普通问题优先取不同片段，避免重复同一句。
        if date in used_dates and len(used_dates) < min(3, len({r["trade_date"] for r in results})):
            continue
        if any(sentence == existing for existing, _ in chosen):
            continue
        chosen.append((sentence, index))
        used_dates.add(date)
        if len(chosen) >= max_sentences:
            break
    return chosen


def extractive_answer(question: str, results: list[dict]) -> str:
    if "最高板" in question and _asks_entity(question):
        # 最高板个股的证据通常写成“身位最高 + N板”，不一定出现“最高板”三个字。
        chosen = []
        for result in results:
            for sentence, rank in _sentences(result):
                if "身位最高" in sentence and re.search(r"\d+\s*板", sentence):
                    chosen = [(sentence, rank)]
                    break
            if chosen:
                break
    elif any(hint in question for hint in _REASONING_HINTS):
        chosen = _best_sentences(results, question)
    else:
        chosen = _metric_answer(question, results) or _best_sentences(results, question)
    if not chosen:
        return "证据不足：检索到了片段，但没有提取到能回答问题的完整句子。"
    metadata_question = any(
        hint in question for hint in ("哪些交易日", "哪几天", "哪些日期")
    )
    body_parts = []
    for sentence, index in chosen:
        prefix = f"{results[index - 1]['trade_date']}：" if metadata_question else ""
        body_parts.append(
            f"{prefix}{sentence.rstrip('。！？!?；;')} [{index}]"
        )
    body = "；".join(body_parts)
    return f"根据复盘报告：{body}。"


def build_llm_messages(question: str, results: list[dict]) -> list[dict]:
    context = []
    for index, result in enumerate(results, 1):
        context.append(
            f"[{index}] 交易日：{result['trade_date']}\n"
            f"章节：{result['section']}\n"
            f"原文：{result['text']}"
        )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": "问题：" + question + "\n\n可用片段：\n\n" + "\n\n".join(context),
        },
    ]


def citation_check(answer: str, citations: list[dict]) -> dict:
    """检查引用编号是否合法、多少句子带引用。"""
    valid_ids = {citation["id"] for citation in citations}
    used_ids = {int(value) for value in _CITATION_RE.findall(answer)}
    invalid = sorted(used_ids - valid_ids)
    sentences: list[str] = []
    for sentence in _SENTENCE_RE.split(answer):
        sentence = sentence.strip()
        if len(sentence) < 8:
            continue
        # 表格被拆成多行时，把它当成一个引用单元，避免每一行都被算成“没引用”。
        if sentence.startswith("|") and sentences and sentences[-1].startswith("|"):
            sentences[-1] += "；" + sentence
        else:
            sentences.append(sentence)
    table_units = [sentence for sentence in sentences if "|" in sentence]
    if len(table_units) > 1:
        # 表头、分隔行、数据行本质上是同一个回答单元，不能按行扣“未引用”。
        sentences = [sentence for sentence in sentences if "|" not in sentence]
        sentences.append("；".join(table_units))
    cited = [
        sentence for sentence in sentences if _CITATION_RE.search(sentence)
    ]
    return {
        "used_ids": sorted(used_ids),
        "invalid_ids": invalid,
        "sentence_count": len(sentences),
        "cited_sentence_count": len(cited),
        "citation_coverage": round(len(cited) / len(sentences), 4) if sentences else 0.0,
    }


def answer_question(
    question: str,
    retriever: Retriever,
    top_k: int = 5,
    llm_call: Callable[[list[dict]], str] | None = None,
    min_coverage: float = 0.4,
) -> dict:
    question = (question or "").strip()
    requested_dates = date_hints(question)
    results = retriever.search(question, top_k=top_k)
    top = results[0] if results else {}
    strong_hit = any(
        term in question and term in f"{top.get('section', '')} {top.get('text', '')}"
        for term in _STRONG_TERMS
    )
    if "最高板" in question and _asks_entity(question):
        strong_hit = strong_hit or (
            "身位最高" in top.get("text", "")
            and bool(re.search(r"\d+\s*板", top.get("text", "")))
        )
    coverage_ok = bool(
        top and top.get("key_coverage", top.get("coverage", 0)) >= min_coverage
    )
    if not top or not (coverage_ok or strong_hit):
        if requested_dates and not results:
            labels = "、".join(
                hint[1:] if hint.startswith("-") else hint for hint in requested_dates
            )
            answer = (
                f"证据不足：已保存的复盘报告中不存在 {labels} 的资料，"
                "无法查询该日的板块表现。"
            )
        else:
            answer = "证据不足：当前复盘语料中找不到足够依据回答这个问题。"
        return {
            "question": question,
            "answer": answer,
            "answerable": False,
            "mode": "insufficient",
            "citations": [],
            "retrieved": results,
            "check": {"citation_coverage": 0.0, "invalid_ids": []},
        }

    mode = "extractive"
    if llm_call is not None:
        answer = llm_call(build_llm_messages(question, results)).strip()
        mode = "llm"
    else:
        answer = extractive_answer(question, results)

    citations = citations_from_results(results, question)
    check = citation_check(answer, citations)
    return {
        "question": question,
        "answer": answer,
        "answerable": True,
        "mode": mode,
        "citations": citations,
        "retrieved": results,
        "check": check,
    }


def main() -> None:
    import argparse
    import json

    from .retriever import default_retriever

    parser = argparse.ArgumentParser(description="对复盘报告提问")
    parser.add_argument("question")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    result = answer_question(args.question, default_retriever(), top_k=args.top_k)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
