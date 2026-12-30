"""RAG 切块、检索、引用与评测的离线测试。"""

from pathlib import Path

from rag.eval_rag import resolve_gold
from rag.ingest import split_markdown
from rag.qa import answer_question, citation_check
from rag.retriever import Retriever, date_hints, tokenize


SAMPLE = """# 每日复盘与明日计划 · 2026-10-16

**市场阶段：分化期**（置信度 中）

- 封板率仅54.63%，炸板49家

## 二、今日盘面数据（客观统计）

- 涨停 59 家（首板 52、连板 7） ｜ 跌停 10 ｜ 炸板 49
- 封板率 54.63% ｜ 最高 11 板 ｜ 连板梯队：11板1只、4板1只

## 三、热点板块与持续性

| 板块 | 指数涨幅 | 涨停数 | 最高板 | 连续天数 | 龙头 |
|---|---|---|---|---|---|
| 低空经济 | 2.02% | 11 | 1 | 1 天 | 万丰奥威 |
| 人形机器人 | 1.12% | 8 | 1 | 3 天 | 大业股份 |

### 核心龙头

- **新华传媒**（复牌 · 11板 · 10cm）：09:25 首封 · 封单 9.08 亿 · 身位最高

## 七、风险提示

- 封板率仅54.63%、炸板49家，封板质量差，次日高开低走风险大
"""


def chunks_for(tmp_path: Path) -> list[dict]:
    path = tmp_path / "2026-10-16.md"
    path.write_text(SAMPLE, encoding="utf-8")
    return split_markdown(SAMPLE, path)


def test_chunks_keep_source_offsets_and_sections(tmp_path):
    chunks = chunks_for(tmp_path)

    assert len(chunks) >= 4
    assert {chunk["section"] for chunk in chunks} == {
        "概览",
        "二、今日盘面数据（客观统计）",
        "三、热点板块与持续性",
        "七、风险提示",
    }
    for chunk in chunks:
        assert SAMPLE[chunk["char_start"] : chunk["char_end"]].strip() == chunk["text"]
        assert chunk["source_path"].endswith("2026-10-16.md")


def test_table_is_kept_as_one_chunk(tmp_path):
    chunks = chunks_for(tmp_path)
    table = next(chunk for chunk in chunks if chunk["section"].startswith("三、"))

    assert "| 低空经济 |" in table["text"]
    assert "| 人形机器人 |" in table["text"]


def test_tokenizer_and_date_hints():
    assert "封板" in tokenize("2026-10-16 封板率")
    assert "2026-10-16" in date_hints("看 2026-10-16 的复盘")
    assert "-09-16" in date_hints("比较 9/16 和 9/17")
    assert date_hints("12-11日什么板块涨的最好") == ["-12-11"]
    assert date_hints("2026-12-11") == ["2026-12-11"]


def test_date_filter_returns_the_requested_day(tmp_path):
    other = tmp_path / "2026-10-15.md"
    other.write_text(SAMPLE.replace("2026-10-16", "2026-10-15").replace("54.63", "77.77"), encoding="utf-8")
    chunks = chunks_for(tmp_path) + split_markdown(other.read_text(encoding="utf-8"), other)
    retriever = Retriever(chunks)

    results = retriever.search("2026-10-16 的封板率", top_k=3)

    assert results
    assert {result["trade_date"] for result in results} == {"2026-10-16"}


def test_answer_contains_citation_and_quote(tmp_path):
    retriever = Retriever(chunks_for(tmp_path))
    result = answer_question("2026-10-16 的封板率和最高板是多少？", retriever)

    assert result["answerable"] is True
    assert "[1]" in result["answer"]
    assert result["citations"]
    assert result["citations"][0]["quote"]
    assert result["check"]["invalid_ids"] == []


def test_entity_question_prefers_the_named_leader(tmp_path):
    retriever = Retriever(chunks_for(tmp_path))
    results = retriever.search("2026-10-16 的最高板是哪只股票？", top_k=5)
    result = answer_question("2026-10-16 的最高板是哪只股票？", retriever)

    assert "**新华传媒**" in results[0]["text"]
    assert "新华传媒" in result["answer"]
    assert result["answerable"] is True


def test_number_question_extracts_the_numeric_metric(tmp_path):
    retriever = Retriever(chunks_for(tmp_path))
    result = answer_question("2026-10-16 最高几板？", retriever)

    assert "最高 11 板" in result["answer"]
    assert "环比" not in result["answer"]


def test_unanswerable_question_is_not_forced(tmp_path):
    retriever = Retriever(chunks_for(tmp_path))
    result = answer_question("2026-10-16 北向资金净流入多少？", retriever)

    assert result["answerable"] is False
    assert "证据不足" in result["answer"]
    assert result["citations"] == []


def test_missing_explicit_date_does_not_fallback_to_other_reports(tmp_path):
    """12-11 没有资料时必须拒答，不能拿 10 月/11 月的板块内容冒充。"""
    retriever = Retriever(chunks_for(tmp_path))

    results = retriever.search("12-11日什么板块涨的最好", top_k=5)
    result = answer_question("12-11日什么板块涨的最好", retriever)

    assert results == []
    assert result["answerable"] is False
    assert "12-11" in result["answer"]
    assert "不存在" in result["answer"]
    assert result["citations"] == []


def test_citation_check_flags_invalid_ids():
    check = citation_check("第一个结论成立 [1]；第二个结论成立 [9]。", [{"id": 1}])
    partial = citation_check("第一个结论成立 [1]；第二个结论没有引用。", [{"id": 1}])

    assert check["invalid_ids"] == [9]
    assert partial["citation_coverage"] == 0.5


def test_resolve_gold_uses_date_section_and_text(tmp_path):
    chunks = chunks_for(tmp_path)
    ids = resolve_gold(
        chunks,
        [{"trade_date": "2026-10-16", "section": "今日盘面数据", "contains": "封板率 54.63%"}],
    )

    assert ids
    assert ids[0].startswith("2026-10-16-")
