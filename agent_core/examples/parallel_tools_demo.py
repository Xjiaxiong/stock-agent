"""Exercise: one model turn can produce multiple tool calls.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.parallel_tools_demo
"""

import json

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


def lookup(date: str) -> dict:
    return {"date": date, "status": "ok"}


def main() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="lookup",
            description="读取一个交易日的摘要",
            parameters={
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "required": ["date"],
                "additionalProperties": False,
            },
            handler=lookup,
        )
    )

    # 第 1 轮模型一次性发起两个工具调用；第 2 轮给最终答案。
    model = ScriptedModel(
        [
            AssistantMessage(
                content="同时读取两天，方便比较。",
                tool_calls=[
                    ToolCall(
                        id="lookup_16",
                        name="lookup",
                        arguments={"date": "2026-10-16"},
                    ),
                    ToolCall(
                        id="lookup_17",
                        name="lookup",
                        arguments={"date": "2026-10-17"},
                    ),
                    ToolCall(
                        id="lookup_18",
                        name="lookup",
                        arguments={"date": "2026-10-18"},
                    ),
                ],
            ),
            AssistantMessage(content="两天的数据都已读取，可以开始比较。"),
        ]
    )
    result = AgentLoop(model, registry, parallel_tool_calls=True).run(
        "同时查 10 月 16 日和 17 日和 18 日"
    )
    tool_messages = [message for message in result.messages if message["role"] == "tool"]
    payloads = [json.loads(message["content"]) for message in tool_messages]

    assert result.steps == 2
    assert result.tool_calls == 3
    assert result.stop_reason == "no_tool_call"
    assert [item["result"]["date"] for item in payloads] == [
        "2026-10-16",
        "2026-10-17",
        "2026-10-18",
    ]

    print("answer:", result.answer)
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)
    print("stop_reason:", result.stop_reason)
    print("tool results:")
    for item in payloads:
        print(" ", item["result"])
    print("trace:")
    for row in result.trace:
        print(f"  step={row['step']} kind={row['kind']} tool={row.get('tool')}")


if __name__ == "__main__":
    main()
