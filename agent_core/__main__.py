"""Local demo: ``python -m agent_core --date 2026-10-16``.

The default demo uses a deterministic model so it works without an API key.
Use ``--live`` to call DeepSeek with tool calling.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .llm import DeepSeekToolModel, ScriptedModel
from .loop import AgentLoop
from .tools import build_default_registry
from .types import AssistantMessage, ToolCall


def make_demo_model(trade_date: str):
    """A deterministic model that still consumes real tool observations."""

    def demo_model(messages: list[dict], tools: list[dict]):
        tool_messages = [m for m in messages if m.get("role") == "tool"]
        if not any(m.get("name") == "get_market_snapshot" for m in tool_messages):
            return AssistantMessage(
                content="先读取交易日快照。",
                tool_calls=[
                    ToolCall(
                        id="demo_snapshot",
                        name="get_market_snapshot",
                        arguments={"trade_date": trade_date},
                    )
                ],
            )
        if not any(m.get("name") == "search_reports" for m in tool_messages):
            return AssistantMessage(
                content="再检索一条相关复盘证据。",
                tool_calls=[
                    ToolCall(
                        id="demo_search",
                        name="search_reports",
                        arguments={"query": f"{trade_date} 市场阶段", "top_k": 3},
                    )
                ],
            )
        snapshot = next(
            (
                json.loads(message["content"]).get("result", {})
                for message in tool_messages
                if message.get("name") == "get_market_snapshot"
            ),
            {},
        )
        reports = next(
            (
                json.loads(message["content"]).get("result", [])
                for message in tool_messages
                if message.get("name") == "search_reports"
            ),
            [],
        )
        emotion = snapshot.get("emotion") or {}
        report_stage = ""
        if reports:
            text = reports[0].get("text", "")
            if "市场阶段：" in text:
                report_stage = (
                    text.split("市场阶段：", 1)[1]
                    .splitlines()[0]
                    .strip(" *")
                    .replace("**", "")
                )
        return AssistantMessage(
            content=(
                f"{trade_date} 快照：涨停 {emotion.get('limit_up_count')} 家、"
                f"封板率 {emotion.get('seal_rate_pct')}%、"
                f"最高 {emotion.get('max_consecutive_board')} 板；"
                f"历史报告判断为{report_stage or '已检索到相关阶段'}。"
                "两条证据可以一起用于下一步比较。"
            )
        )

    return demo_model


def main() -> None:
    parser = argparse.ArgumentParser(description="手写 Agent Loop demo")
    parser.add_argument("--live", action="store_true", help="使用 DeepSeek 真实模型")
    parser.add_argument("--date", default="2026-10-16")
    parser.add_argument("--trace", default="/tmp/stock-agent-trace.jsonl")
    parser.add_argument("--full", action="store_true", help="打印完整 messages/trace")
    args = parser.parse_args()

    demo_model = make_demo_model(args.date)
    model = DeepSeekToolModel() if args.live else ScriptedModel(
        [demo_model, demo_model, demo_model]
    )
    loop = AgentLoop(
        model,
        build_default_registry(),
        system_prompt="你是投研 Agent。需要证据时先调用工具，不要编造数字。",
        trace_path=args.trace,
    )
    result = loop.run(f"分析 {args.date} 的盘面，并找一条历史证据。")
    if args.full:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(result.answer)
        print(
            f"steps={result.steps} tool_calls={result.tool_calls} "
            f"stop_reason={result.stop_reason}"
        )
    print(f"trace: {Path(args.trace)}")


if __name__ == "__main__":
    main()
