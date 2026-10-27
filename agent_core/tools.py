"""Real, read-only tools exposed to the hand-written agent."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .registry import ToolRegistry, ToolSpec

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_DIR = Path(os.environ.get("MARKET_DATA_DIR", ROOT / "market" / "snapshots"))
REPORT_DIR = Path(os.environ.get("DAILY_REPORT_DIR", ROOT / "market" / "reports"))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_DATE_SCHEMA = {"type": "string", "description": "交易日，格式 YYYY-MM-DD"}


def _check_date(value: str) -> str:
    if not DATE_RE.fullmatch(value or ""):
        raise ValueError("日期格式必须是 YYYY-MM-DD")
    return value


def get_market_snapshot(trade_date: str) -> dict:
    """读取已保存的交易日快照，不触发联网。"""
    date = _check_date(trade_date)
    path = SNAPSHOT_DIR / f"{date}.json"
    if not path.exists():
        raise FileNotFoundError(f"没有 {date} 的快照：{path}")
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    indicators = data.get("indicators") or {}
    return {
        "trade_date": data.get("trade_date"),
        "data_source": data.get("data_source"),
        # 工具结果给模型看，不把完整原始快照塞进上下文。
        "emotion": indicators.get("emotion"),
        "breadth": indicators.get("breadth"),
        "style": indicators.get("style"),
        "hot_sectors": (indicators.get("hot_sectors") or [])[:5],
        "chain_leaders": (indicators.get("chain_leaders") or [])[:3],
        "concept_strength": {
            "top_by_change": ((indicators.get("concept_strength") or {}).get("top_by_change") or [])[:5],
            "hot_concepts": ((indicators.get("concept_strength") or {}).get("hot_concepts") or [])[:5],
        },
    }


def get_report(trade_date: str) -> dict:
    """读取复盘 Markdown；返回长度受限的正文，避免一次塞满上下文。"""
    date = _check_date(trade_date)
    path = REPORT_DIR / f"{date}.md"
    if not path.exists():
        raise FileNotFoundError(f"没有 {date} 的复盘报告：{path}")
    text = path.read_text(encoding="utf-8")
    limit = 12000
    return {
        "trade_date": date,
        "report": text[:limit],
        "truncated": len(text) > limit,
        "source_path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
    }


def search_reports(query: str, top_k: int = 5) -> list[dict]:
    """用现有 RAG 检索器查历史复盘报告。"""
    from rag.retriever import default_retriever

    retriever = default_retriever()
    results = retriever.search(query, top_k=max(1, min(int(top_k), 10)))
    return [
        {
            "chunk_id": item["chunk_id"],
            "trade_date": item["trade_date"],
            "section": item["section"],
            "score": item["score"],
            "text": item["text"][:800],
            "source_path": item["source_path"],
        }
        for item in results
    ]


def refresh_snapshot(trade_date: str) -> dict:
    """写操作占位：P0-2 只演示审批/失败回填，不在这里触发真实取数。"""
    _check_date(trade_date)
    raise RuntimeError("P0-2 demo: refresh_snapshot 需要人工审批且未启用真实取数")


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="get_market_snapshot",
            description="读取某个交易日已保存的盘面指标快照",
            parameters={
                "type": "object",
                "properties": {"trade_date": _DATE_SCHEMA},
                "required": ["trade_date"],
                "additionalProperties": False,
            },
            handler=get_market_snapshot,
            read_only=True,
            timeout_s=3,
        )
    )
    registry.register(
        ToolSpec(
            name="get_report",
            description="读取某个交易日的复盘报告 Markdown",
            parameters={
                "type": "object",
                "properties": {"trade_date": _DATE_SCHEMA},
                "required": ["trade_date"],
                "additionalProperties": False,
            },
            handler=get_report,
            read_only=True,
            timeout_s=3,
        )
    )
    registry.register(
        ToolSpec(
            name="search_reports",
            description="在历史复盘报告中检索相关证据",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题或关键词"},
                    "top_k": {"type": "integer", "description": "返回条数，1-10"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=search_reports,
            read_only=True,
            timeout_s=5,
        )
    )
    registry.register(
        ToolSpec(
            name="refresh_snapshot",
            description="重新采集盘面数据；写操作，需要人工审批",
            parameters={
                "type": "object",
                "properties": {"trade_date": _DATE_SCHEMA},
                "required": ["trade_date"],
                "additionalProperties": False,
            },
            handler=refresh_snapshot,
            read_only=False,
            sensitive=True,
            timeout_s=3,
        )
    )
    return registry

