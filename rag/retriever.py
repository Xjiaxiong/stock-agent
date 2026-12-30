"""不依赖向量数据库的中文 BM25 检索器。

为什么先手写：
- 14 份复盘报告规模很小，BM25 足够建立可解释的基线；
- 不需要下载模型，CI 也能离线跑；
- 后续加向量召回时，可以把 BM25 作为混合排序的一路，评测口径不变。

中文按“单字 + 相邻二字”切词，日期/数字保留完整 token，并对查询中的日期做额外加权。
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Iterable

from .ingest import DEFAULT_INDEX_PATH, DEFAULT_REPORT_DIR, build_chunks, ensure_index, load_chunks

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[._%/-][a-z0-9]+)*|[\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DATE_RE = re.compile(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})")
_SHORT_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[/\-月](\d{1,2})日?")

_STOP_CHARS = set("的了是在和与也就都而及或对从到为有无不这那其中上下")
_SECTION_HINTS = {
    "风险": "风险",
    "仓位": "操作手法",
    "手法": "操作手法",
    "机会": "机会",
    "结论": "结论",
    "阶段": "概览",
    "板块": "热点",
    "龙头": "核心龙头",
    "数据": "盘面数据",
}
_PHRASE_BOOSTS = (
    "市场阶段",
    "封板率",
    "最高板",
    "延续率",
    "建议仓位",
    "风险提示",
    "操作手法",
)
_QUESTION_STOP_TERMS = {
    "什么",
    "怎么",
    "如何",
    "多少",
    "哪些",
    "哪一",
    "是否",
    "分别",
    "比较",
    "一下",
    "报告",
    "复盘",
    "今日",
    "当天",
    "这天",
    "该日",
}


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").lower()


def tokenize(text: str) -> list[str]:
    """中文单字+二元组；英文/数字/日期保留原 token。"""
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(normalize(text)):
        token = match.group(0)
        if _CJK_RE.match(token):
            chars = [char for char in token if char not in _STOP_CHARS]
            tokens.extend(chars)
            tokens.extend(
                token[index : index + 2]
                for index in range(len(token) - 1)
                if not (token[index] in _STOP_CHARS or token[index + 1] in _STOP_CHARS)
            )
        else:
            tokens.append(token)
    return tokens


def date_hints(text: str) -> list[str]:
    """从问题里提取日期线索；短日期映射成 MM-DD 后缀。"""
    normalized = normalize(text)
    hints = []
    for match in _DATE_RE.finditer(normalized):
        year, month, day = match.groups()
        hints.append(f"{int(year):04d}-{int(month):02d}-{int(day):02d}")
    # 先屏蔽完整日期，避免 "2026-12-11" 又被短日期规则识别成 "-12-11"。
    short_text = _DATE_RE.sub(" ", normalized)
    for match in _SHORT_DATE_RE.finditer(short_text):
        month, day = match.groups()
        hints.append(f"-{int(month):02d}-{int(day):02d}")
    # 去重且保持顺序
    return list(dict.fromkeys(hints))


def _index_text(chunk: dict) -> str:
    return f"{chunk['trade_date']} {chunk['section']} {chunk['text']}"


def key_terms(text: str) -> set[str]:
    """问题里的实词，用于判断检索片段是否真的覆盖了问题。"""
    return {
        term
        for term in tokenize(text)
        if len(term) >= 2 and term not in _QUESTION_STOP_TERMS and not term.isdigit()
    }


class Retriever:
    """倒排统计 + BM25 打分。"""

    def __init__(self, chunks: Iterable[dict], k1: float = 1.5, b: float = 0.75):
        self.chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self.term_frequencies: list[Counter] = []
        self.lengths: list[int] = []
        self.document_frequency: Counter = Counter()

        for chunk in self.chunks:
            counts = Counter(tokenize(_index_text(chunk)))
            self.term_frequencies.append(counts)
            self.lengths.append(sum(counts.values()))
            self.document_frequency.update(counts.keys())

        self.total = len(self.chunks)
        self.average_length = (sum(self.lengths) / self.total) if self.total else 0.0

    def _idf(self, term: str) -> float:
        frequency = self.document_frequency.get(term, 0)
        return math.log(1 + (self.total - frequency + 0.5) / (frequency + 0.5))

    def search(
        self,
        query: str,
        top_k: int = 5,
        trade_date: str | None = None,
        section: str | None = None,
    ) -> list[dict]:
        query_counts = Counter(tokenize(query))
        if not query_counts or not self.chunks:
            return []
        hints = date_hints(query)
        query_text = normalize(query)
        hinted_chunks = [
            chunk
            for chunk in self.chunks
            if not hints or any(chunk["trade_date"].endswith(hint) for hint in hints)
        ]
        # 明确写了日期时，日期是硬约束。目标日期没有已保存报告时返回空，
        # 不能退回到其他日期；否则会把 10 月的板块内容答成 12 月的结论。
        if hints and not hinted_chunks:
            return []
        candidates = hinted_chunks or self.chunks
        terms = key_terms(query)

        scored: list[dict] = []
        for chunk in candidates:
            if trade_date and chunk["trade_date"] != trade_date:
                continue
            if section and section not in chunk["section"]:
                continue

            index = self.chunks.index(chunk)
            score = 0.0
            frequencies = self.term_frequencies[index]
            length = self.lengths[index]
            norm = self.k1 * (1 - self.b + self.b * length / (self.average_length or 1))
            for term, query_frequency in query_counts.items():
                frequency = frequencies.get(term, 0)
                if frequency:
                    score += self._idf(term) * (
                        frequency * (self.k1 + 1) / (frequency + norm)
                    ) * (1 + math.log(query_frequency))

            # 日期是强约束：问题里明确写了日期，就应该优先返回那一天的段落。
            for hint in hints:
                if chunk["trade_date"].endswith(hint):
                    score += 2.5

            # 轻量的章节先验，帮助“仓位/风险/结论”这类短问题落到对应小节。
            for keyword, heading in _SECTION_HINTS.items():
                if keyword in query_text and heading in chunk["section"]:
                    score += 1.8

            # 指标短语是强信号：问“最高板”时，含“最高板”的原文应压过
            # 只出现“最高/方向”的泛化段落。
            for phrase in _PHRASE_BOOSTS:
                if phrase in query_text and phrase in f"{chunk['section']} {chunk['text']}":
                    score += 3.0

            # “有哪些板块”优先给板块表格；表格是这一问最直接的证据。
            if "板块" in query_text and chunk["text"].lstrip().startswith("| 板块"):
                score += 2.5

            # “最高板是哪只股票”要的是龙头实体，不是表格里的“最高板”列。
            # 报告更新后，最高板个股通常在“核心龙头”段落，以“身位最高 + N板”出现，
            # 不一定含“最高板”这三个字，所以单独补一条实体规则。
            asks_entity = any(
                word in query_text for word in ("哪只", "哪家", "什么股票", "哪家公司", "谁")
            ) or "股票" in query_text
            if (
                "最高板" in query_text
                and asks_entity
                and "身位最高" in chunk["text"]
                and re.search(r"\d+\s*板", chunk["text"])
            ):
                score += 8.0

            coverage = len(terms & set(frequencies)) / max(1, len(terms))
            if score <= 0:
                continue
            result = dict(chunk)
            result.update(
                {
                    "score": round(score, 4),
                    "coverage": round(coverage, 4),
                    "key_coverage": round(
                        len(terms & set(frequencies)) / max(1, len(terms)), 4
                    ),
                }
            )
            scored.append(result)

        scored.sort(key=lambda item: (-item["score"], item["trade_date"], item["chunk_id"]))
        for rank, item in enumerate(scored, 1):
            item["rank"] = rank
        return scored[:top_k]


def default_retriever(
    report_dir=DEFAULT_REPORT_DIR,
    index_path=DEFAULT_INDEX_PATH,
    rebuild: bool = False,
) -> Retriever:
    chunks = ensure_index(report_dir, index_path, rebuild=rebuild)
    if not chunks:
        chunks = build_chunks(report_dir)
    return Retriever(chunks)


def main() -> None:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="在复盘报告里检索")
    parser.add_argument("query")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()

    retriever = default_retriever(rebuild=args.rebuild)
    results = retriever.search(args.query, top_k=args.top_k)
    for result in results:
        print(
            f"[{result['rank']}] {result['trade_date']} · {result['section']} "
            f"(score={result['score']}, coverage={result['coverage']})"
        )
        print(result["text"][:220].replace("\n", " "))
        print()
    if not results:
        print("没有找到相关片段。")


if __name__ == "__main__":
    main()
